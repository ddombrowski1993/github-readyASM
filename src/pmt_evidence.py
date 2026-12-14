"""Read-only PMT evidence. Resolve the full population before applying display filters."""
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache

from sqlalchemy import inspect, select, text

from src.equipment_reporting import CANCELLED, CLOSED, OPEN, store_number
from src.equipment_reporting_models import EquipmentSnapshot, EquipmentWorkOrder
from src.equipment_reporting_schedule import release_month
from src.pmt_schedule_reader import distinguish_technicians, get_current_active_pmt_schedule_rows


def cycle_for(day):
    return f"{day.year} H{1 if day.month <= 6 else 2}"


def sources(session, run):
    if not inspect(session.connection()).has_table(EquipmentSnapshot.__tablename__):
        return []
    cycles = {cycle_for(run["cycle_start"]), cycle_for(run["cycle_end"])}
    snapshots = session.scalars(select(EquipmentSnapshot).where(
        EquipmentSnapshot.status == "Validated",
        EquipmentSnapshot.cycle.in_(cycles | {cycle.replace(" H", "-H") for cycle in cycles}),
    ).order_by(EquipmentSnapshot.as_of.desc(), EquipmentSnapshot.id.desc()))
    return [dict(id=s.id, cycle=s.cycle.replace("-H", " H"), scope=s.scope_kind, label=s.scope_label,
                 date=s.as_of, uploaded=s.imported_at, file=s.filename, count=s.row_count) for s in snapshots]


def group_sources(options):
    groups = defaultdict(list)
    for source in options:
        groups[source["cycle"], source["scope"], source["label"]].append(source)
    return list(groups.values())


def release_evidence(session, history):
    """Keep disappeared orders visible and never backfill a missing outcome from an older report."""
    current = history[0]
    # A late backfill cannot revise what was known when this version was accepted.
    history = [s for s in history if s["id"] <= current["id"]]
    ids = [s["id"] for s in history]
    order = EquipmentWorkOrder
    query = select(order.snapshot_id, order.store, order.wo, order.dispatched, order.status,
                   order.equipment, order.technician).where(order.snapshot_id.in_(ids))
    by_store = defaultdict(dict)
    identities = defaultdict(set)
    versions = {identifier: i for i, identifier in enumerate(ids)}
    observed = Counter()

    @lru_cache(maxsize=512)
    def month(value):
        result = release_month(value, current["cycle"])
        return result.isoformat()[:7] if result else None

    for snapshot, raw, wo, dispatched, status, equipment, technician in session.execute(query).yield_per(5000):
        observed[snapshot] += 1
        number = store_number(raw)
        period = month(dispatched)
        identities[wo].add((number, period))
        orders = by_store[number]
        if wo not in orders or versions[snapshot] < versions[orders[wo]["source"]]:
            orders[wo] = dict(wo=wo, release=period, equipment=equipment, technician=technician,
                              source=snapshot, status=status if snapshot == current["id"] else "Missing")
    incomplete = any(observed[s["id"]] != s["count"] for s in history)
    for orders in by_store.values():
        for wo, item in orders.items():
            if len(identities[wo]) > 1 or not item["release"]:
                item["status"] = "Check identity"
    return by_store, incomplete


def summarize(orders, reason=None):
    closed = sum(item["status"] == CLOSED for item in orders)
    opened = sum(item["status"] in OPEN for item in orders)
    cancelled = sum(item["status"] == CANCELLED for item in orders)
    eligible = closed + opened
    unknown = len(orders) - eligible - cancelled
    if not orders:
        reason = reason or "No reporting data"
    if unknown:
        reason = reason or "Missing outcome, release or conflicting identity"
    state = ("Check evidence" if reason else "No applicable work" if not eligible else
             "Complete" if not opened else "Partly complete" if closed else "No completions")
    return dict(progress=state, closed=closed, eligible=eligible, open=opened, cancelled=cancelled,
                unknown=unknown, reason=reason, releases=sorted({o["release"] for o in orders if o["release"]}),
                completion=closed / eligible if eligible and not reason else None)


def schedule_evidence(session, run, history):
    from src.react_workflows import json_records

    frame = get_current_active_pmt_schedule_rows(run["id"], include_completed=True,
                                                deduplicate=False, session=session)
    columns = "schedule_item_id schedule_date sequence_number store_id store_number address city state status employee_id technician assigned_technician latitude longitude original_schedule_date".split()
    rows = json_records(distinguish_technicians(frame).reindex(columns=columns))
    directory = Counter(store_number(n) for n in session.scalars(text("select store_number from stores")))
    visits = Counter(row["store_id"] for row in rows)
    evidence, incomplete = release_evidence(session, history)
    for row in rows:
        number = store_number(row["store_number"])
        orders = sorted(evidence.get(number, {}).values(), key=lambda o: o["wo"]) if number else []
        day = (row["original_schedule_date"] or row["schedule_date"])[:10]
        reason = None
        if not number or directory[number] != 1:
            reason = "Missing or ambiguous store identity"
            orders = []
        elif incomplete:
            reason = "Report row count differs from validation"
        elif cycle_for(date.fromisoformat(day)) != history[0]["cycle"]:
            reason = "Outside selected release cycle"
            orders = []
        elif visits[row["store_id"]] > 1:
            reason = "Multiple visits need an explicit order link"
        row.update(summarize(orders, reason))
        row["outstanding"] = [o for o in orders if o["status"] not in (CANCELLED, CLOSED)]
    linked = {store_number(row["store_number"]) for row in rows}
    unmatched = {key: evidence[key] for key in sorted(evidence) if key not in linked or directory[key] != 1}
    return rows, unmatched


def import_progress(session, snapshot_id):
    snapshot = session.get(EquipmentSnapshot, snapshot_id)
    cycle = snapshot.cycle.replace("-H", " H")
    first = date(int(cycle[:4]), 1 if cycle.endswith("1") else 7, 1)
    options = sources(session, {"cycle_start": first, "cycle_end": first})
    group = next(group for group in group_sources(options) if any(s["id"] == snapshot_id for s in group))
    if group[0]["id"] != snapshot_id:
        return {"active": group[0]["id"], "historical": True}
    stores, incomplete = release_evidence(session, group)
    counts = Counter(summarize(list(orders.values()), "Incomplete" if incomplete else None)["progress"]
                     for orders in stores.values())
    return {"active": snapshot_id, "stores": dict(counts), "previous": group[1]["id"] if len(group) > 1 else None}


def manager_checklist(run, source, rows, unmatched, start, end, employee):
    import pandas as pd

    groups = defaultdict(list)
    for row in rows:
        day = row["schedule_date"][:10]
        if (start and day < start.isoformat()) or (end and day > end.isoformat()):
            continue
        if employee and str(row["employee_id"]) != employee:
            continue
        if row["progress"] == "Complete":
            continue
        group = ("Review exceptions" if row["reason"] else "No applicable work" if not row["eligible"]
                 else "Confirmed open work")
        for item in row["outstanding"] or [{}]:
            groups[group].append(dict(store=row["store_number"], technician=row["technician"],
                                      date=day, stop=row["sequence_number"], visit=row["schedule_item_id"],
                                      progress=row["progress"], release=item.get("release"), wo=item.get("wo"),
                                      equipment=item.get("equipment"), outcome=item.get("status"),
                                      reason=row["reason"], source=item.get("source", source["id"])))
    if not employee:
        for number, orders in unmatched.items():
            for item in sorted(orders.values(), key=lambda o: o["wo"]):
                if item["status"] not in (CLOSED, CANCELLED):
                    groups["Unmatched to run"].append(dict(store=number, assignee=item["technician"],
                        release=item["release"], wo=item["wo"], equipment=item["equipment"],
                        outcome=item["status"], source=item["source"]))
    context = (f"PMT #{run['id']} · {run['run_name']} · {source['cycle']} · {source['label']} · "
               f"As of {source['date']} · {source['file']} #{source['id']} uploaded {source['uploaded']} · "
               f"Visits {start or run['cycle_start']} to {end or run['cycle_end']} · "
               + (f"Technician #{employee} · Unmatched records available in team report" if employee else
                  "Team · Unmatched orders cover the full release cycle"))
    tables = {name: pd.DataFrame(group) for name, group in groups.items()}
    return context, tables or {"Review": pd.DataFrame(columns=["store", "reason"])}
