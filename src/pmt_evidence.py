"""Read-only PMT evidence. Resolve the full population before applying display filters."""
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
import json

from sqlalchemy import inspect, select, text

from src.equipment_reporting import CANCELLED, CLOSED, OPEN, store_number
from src.equipment_reporting_models import EquipmentSnapshot, EquipmentWorkOrder
from src.equipment_reporting_schedule import release_month
from src.pmt_schedule_reader import (
    PMT_ACTIVE_STATUSES, PMT_CANCELED_STATUSES, PMT_COMPLETED_STATUSES, PMT_CURRENT_ITEMS_SQL,
    distinguish_technicians,
    get_current_active_pmt_schedule_rows, month_only_visit, normalize_schedule_status, pmt_inactive_source,
)


def cycle_for(day):
    return f"{day.year} H{1 if day.month <= 6 else 2}"


def sources(session, run):
    if not inspect(session.connection()).has_table(EquipmentSnapshot.__tablename__):
        return []
    # A year starting in spring or fall intersects three half-year releases.
    start, end = run["cycle_start"], run["cycle_end"]
    cycles = {cycle_for(start)}
    cycles.update(cycle_for(date(year,month,1)) for year in range(start.year,end.year+1)
                  for month in (1,7) if start < date(year,month,1) <= end)
    snapshots = session.scalars(select(EquipmentSnapshot).where(
        EquipmentSnapshot.status == "Validated",
        EquipmentSnapshot.cycle.in_(cycles | {cycle.replace(" H", "-H") for cycle in cycles}),
    ).order_by(EquipmentSnapshot.as_of.desc(), EquipmentSnapshot.id.desc()))
    return [dict(id=s.id, cycle=s.cycle.replace("-H", " H"), scope=s.scope_kind, label=s.scope_label,
                 date=s.as_of, uploaded=s.imported_at, file=s.filename, count=s.row_count) for s in snapshots]


def prior_return_sources(session, run, options):
    """Offer the original report series only for specifically linked prior-cycle returns."""
    from src.pmt_equipment_review import installed
    if not installed(session):
        return []
    links = session.execute(text(f"""
        select i.id, d.release_month, s.scope_kind, s.scope_label,
               d.details->'applied'->>'receiving_snapshot' as receiving
        from {PMT_CURRENT_ITEMS_SQL} i join pmt_equipment_review d
          on d.details->>'target'=i.id::text and d.details->>'marker'=i.schedule_source
        join equipment_reporting_snapshots s on s.id=d.snapshot_id
        where i.pmt_schedule_run_id=:run and i.work_type='PMT'
          and d.details->'applied'->>'prior_release' is not null
          and lower(trim(i.status)) in ('scheduled','rescheduled','needs rescheduled','rain delay','not completed')
    """),dict(run=run["id"]))
    series = defaultdict(set)
    combined = set()
    for link in links:
        cycle = cycle_for(link.release_month)
        if cycle < cycle_for(run["cycle_start"]):
            key = cycle, link.scope_kind, link.scope_label
            if link.receiving:
                combined.add(key)
            else:
                series[key].add(link.id)
    if not series and not combined:
        return []
    first = run["cycle_start"]
    previous = date(first.year-1,12,31) if first.month <= 6 else date(first.year,6,30)
    result = []
    for source in sources(session,dict(cycle_start=previous,cycle_end=previous)):
        key = source["cycle"], source["scope"], source["label"]
        if key in combined:
            # Monitor linked evidence without offering a second dispatch for the same visit.
            for option in options:
                if (option["scope"],option["label"]) == key[1:] and option["cycle"] == cycle_for(first):
                    option.setdefault("linked_snapshot",source["id"])
            combined.remove(key)
        ids = series.get(key)
        if ids:
            result.append(dict(source,prior_returns=sorted(ids)))
    return result


def group_sources(options):
    groups = defaultdict(list)
    for source in options:
        groups[source["cycle"], source["scope"], source["label"]].append(source)
    return list(groups.values())


def release_evidence(session, history):
    orders, mismatches = release_evidence_details(session, history)
    return orders, bool(mismatches)


def release_evidence_details(session, history):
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
    previously_closed = set()

    @lru_cache(maxsize=512)
    def month(value):
        result = release_month(value, current["cycle"])
        return result.isoformat()[:7] if result else None

    for snapshot, raw, wo, dispatched, status, equipment, technician in session.execute(query).yield_per(5000):
        observed[snapshot] += 1
        if snapshot != current["id"] and status == CLOSED:
            previously_closed.add(wo)
        number = store_number(raw)
        period = month(dispatched)
        identities[wo].add((number, period))
        orders = by_store[number]
        if wo not in orders or versions[snapshot] < versions[orders[wo]["source"]]:
            orders[wo] = dict(wo=wo, release=period, equipment=equipment, technician=technician,
                              source=snapshot, status=status if snapshot == current["id"] else "Missing")
    mismatches = [dict(id=s["id"], date=str(s["date"]), expected=s["count"], observed=observed[s["id"]])
                  for s in history if observed[s["id"]] != s["count"]]
    for orders in by_store.values():
        for wo, item in orders.items():
            if len(identities[wo]) > 1 or not item["release"]:
                item["status"] = "Check identity"
            elif item["status"] in OPEN and wo in previously_closed:
                item["reopened"] = True
    return by_store, mismatches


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


def incoming_combined(session, run, rows, source):
    """Recheck the older final and both endpoints before bringing orders into a later cycle."""
    from src.pmt_equipment_review import events, latest_decisions

    targets = {r["schedule_item_id"]:r for r in rows if (r["schedule_source"] or "").startswith("PMT combined #")
               and cycle_for(date.fromisoformat(r["schedule_date"][:10])) == source["cycle"]}
    if not targets:
        return {}
    year = int(source["cycle"][:4])
    prior = date(year-1,12,31) if source["cycle"].endswith("1") else date(year,6,30)
    history = [s for s in sources(session, dict(cycle_start=prior,cycle_end=prior))
               if s["scope"] == source["scope"] and s["label"] == source["label"]]
    if not history:
        return {}
    current = history[0]
    records = events(session,current)
    finals, decisions = latest_decisions(records)
    approvals = {(e.id,e.run_id,e.release_month,e.snapshot_id) for e in records if e.action == "Final"}
    dates = {s["id"]:str(s["date"]) for s in history}
    pending = {}
    for (period,store), event in decisions.items():
        details = event.details
        plan = details.get("applied") or {}
        target = targets.get(details.get("target"))
        final = finals.get((period,event.run_id))
        if (not target or not plan.get("receiving_snapshot") or plan["receiving_snapshot"] > source["id"]
                or event.snapshot_id not in dates or not final or plan["run"] != run["id"]
                or (details["final"],event.run_id,event.release_month,event.snapshot_id) not in approvals
                or target["store_id"] != store or target["schedule_source"] != details["marker"]
                or target["schedule_date"][:10] != plan["date"] or target["employee_id"] != plan["employee"]
                or target["sequence_number"] != plan["stop"]):
            continue
        pending[details["visit"]] = (event,period,final)
    if not pending:
        return {}
    evidence, incomplete = release_evidence(session,history)
    if incomplete:
        return {}
    result = {}
    for original in session.execute(text(f"""
        select i.id,i.store_id,i.employee_id,i.schedule_date,i.status,i.schedule_source,r.id as run
        from {PMT_CURRENT_ITEMS_SQL} i join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
        where i.id=any(:ids) and i.work_type='PMT' and lower(trim(r.status))='published'
          and i.schedule_date between r.cycle_start and r.cycle_end
    """),dict(ids=list(pending))):
        event,period,final = pending[original.id]
        details = event.details
        target = targets[details["target"]]
        if (original.store_id != event.store_id or original.run != event.run_id
                or original.employee_id != details["applied"]["original_employee"]
                or original.schedule_date.isoformat() != details["scheduled"]
                or pmt_inactive_source(original.schedule_source)
                or normalize_schedule_status(original.status) not in PMT_ACTIVE_STATUSES | PMT_COMPLETED_STATUSES):
            continue
        orders = evidence.get(store_number(target["store_number"]),{})
        linked = [dict(orders[wo],last_seen=dates[orders[wo]["source"]]) for wo in details["orders"]
                  if wo in orders]
        if not linked or len(linked) != len(details["orders"]):
            continue
        # Keep a verified link visible for review even after its dispatch approval expires.
        confirmed = final.snapshot_id == current["id"]
        issue = None
        if (not confirmed or final.id != details["final"] or event.snapshot_id != current["id"]
                or any(o["release"] != period or o["status"] not in OPEN for o in linked)):
            outcomes = ", ".join(f"{o['wo']} ({o['status']})" for o in linked)
            issue = (f"Review linked {period} orders in run #{event.run_id} · "
                     f"Report #{current['id']} as of {current['date']} · {outcomes}")
        report = dict(id=current["id"], date=str(current["date"]), cycle=current["cycle"])
        result[details["target"]] = (details,linked,issue,confirmed,report)
    return result


def schedule_evidence(session, run, history, show_review=True):
    from src.pmt_equipment_review import action_labels, events, latest_decisions
    from src.react_workflows import json_records

    frame = get_current_active_pmt_schedule_rows(run["id"], include_completed=True,
                                                deduplicate=False, session=session)
    columns = "schedule_source schedule_item_id schedule_date sequence_number store_id store_number address city state status employee_id technician assigned_pmt_employee_id assigned_technician latitude longitude original_schedule_date".split()
    rows = json_records(distinguish_technicians(frame).reindex(columns=columns))
    prior_returns = set(history[0].get("prior_returns",[]))
    if prior_returns:
        rows = [row for row in rows if row["schedule_item_id"] in prior_returns]
    directory = Counter(store_number(n) for n in session.scalars(text("select store_number from stores")))
    visits = Counter(row["store_id"] for row in rows if cycle_for(date.fromisoformat(
        (row["original_schedule_date"] or row["schedule_date"])[:10])) == history[0]["cycle"])
    evidence, incomplete = release_evidence(session, history)
    dates = {s["id"]: str(s["date"]) for s in history}
    for orders in evidence.values():
        for order in orders.values():
            order["last_seen"] = dates[order["source"]]
    records = events(session, history[0])
    finals, labels = action_labels(session, history[0], records)
    confirmed, decisions = latest_decisions(records, include_detached=True)
    incoming = incoming_combined(session,run,rows,history[0]) if show_review else {}
    links = {}
    by_id = {r["schedule_item_id"]:r for r in rows}
    # Resolve linked originals in one scoped read. A marker by itself never grants dispatch.
    remote_ids = []
    for event in decisions.values():
        destination = (event.details.get("applied") or {}).get("run")
        if destination and destination != event.run_id:
            if destination == run["id"]:
                remote_ids.append(event.details["visit"])
            elif event.run_id == run["id"]:
                remote_ids.append(event.details["target"])
    remote = {}
    if remote_ids:
        remote = {item.id:item for item in session.execute(text(f"""
            select i.id, i.store_id, i.employee_id, i.schedule_date::text as schedule_date, r.id as run,
                   i.schedule_source, i.status
            from {PMT_CURRENT_ITEMS_SQL} i join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
            where i.id=any(:ids) and i.work_type='PMT' and lower(trim(r.status))='published'
              and i.schedule_date between r.cycle_start and r.cycle_end
        """),{"ids":remote_ids}).mappings()
                  if not pmt_inactive_source(item.schedule_source)
                  and normalize_schedule_status(item.status) in PMT_ACTIVE_STATUSES | PMT_COMPLETED_STATUSES}
    for (period,store), event in decisions.items():
        details = event.details
        proposal = details.get("applied")
        if not proposal or run["id"] not in (event.run_id, proposal["run"]):
            continue
        local = event.run_id == run["id"]
        receiving = proposal["run"] == run["id"]
        target = (by_id if receiving else remote).get(details.get("target"))
        original = (by_id if local else remote).get(details["visit"])
        if (not target or not original or visits[store] != (2 if local and receiving and not proposal.get("receiving_snapshot") else 1)
                or event.snapshot_id != history[0]["id"]
                or not receiving and target["run"] != proposal["run"]
                or not local and original["run"] != event.run_id
                or proposal.get("original_employee",original["employee_id"]) != original["employee_id"]
                or (period,event.run_id) not in finals or details["final"] != confirmed[period,event.run_id].id
                or target["schedule_source"] != (details.get("prior_source") if details.get("resolved") else details["marker"])
                or target["store_id"] != store
                or original["store_id"] != store or target["employee_id"] != proposal["employee"]
                or target["schedule_date"][:10] != proposal["date"]
                or original["schedule_date"][:10] != details["scheduled"]):
            continue
        if receiving and not proposal.get("receiving_snapshot"):
            links[details["target"]] = details
        if local:
            links[details["visit"]] = details
    for row in rows:
        number = store_number(row["store_number"])
        orders = sorted(evidence.get(number, {}).values(), key=lambda o: o["wo"]) if number else []
        store_orders = orders
        link = links.get(row["schedule_item_id"])
        extra = incoming.get(row["schedule_item_id"])
        receiving_issue = prior_issue = None
        prior_final = False
        if extra and not link and visits[row["store_id"]] == 1:
            prior, attached_orders, issue, confirmed_prior, report = extra
            if not set(prior["orders"]).intersection(o["wo"] for o in orders):
                prior_issue, prior_final = issue, confirmed_prior
                # Uncertain receiving evidence holds dispatch, but cannot erase a verified prior order.
                receiving_issue = summarize(orders)["reason"]
                if not set(prior["applied"]["retained"]).issubset(o["wo"] for o in orders):
                    receiving_issue = "Check missing orders from the receiving visit"
                link = prior
                row["prior_cycle"] = cycle_for(date.fromisoformat(prior["scheduled"]))
                row["linked_report"] = report
                orders = store_orders = orders + attached_orders
        targeted = link and row["schedule_item_id"] == link["target"]
        if link and show_review and not link.get("resolved"):
            row["return_link"] = dict(original=link["visit"], target=link["target"], date=link["scheduled"])
        if targeted:
            attached = set() if link.get("resolved") else set(link["orders"])
            retained = set(link["applied"].get("retained", []))
            # The receiving stop's own release remains distinct from the approved return.
            # An unrelated open order cannot inherit approval from a different release.
            receiving = row["schedule_date"][:7]
            combined = link["applied"]["existing"] and receiving > link["scheduled"][:7]
            selected = []
            for order in orders:
                if combined and order["wo"] in retained and order["release"] != receiving:
                    # Retain the reviewed identity even when the original report is no longer available.
                    order = dict(order, status="Check identity", expected_release=receiving)
                    receiving_issue = f"Check receiving orders approved for {receiving} against the reported release"
                if order["wo"] in attached or combined and (order["release"] == receiving or order["wo"] in retained):
                    selected.append(order)
            orders = selected
            row["covered_visit"] = link["visit"]
        elif link and link["applied"]["existing"] and link["applied"]["date"][:7] > link["scheduled"][:7]:
            orders = [o for o in orders if o["release"] != link["applied"]["date"][:7]]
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
        elif not link and (row["schedule_source"] or "").startswith(("PMT targeted return #","PMT combined #")):
            reason = "Check linked orders against current evidence"
        elif visits[row["store_id"]] > 1 and not link:
            reason = "Multiple visits need an explicit order link"
        row["month_only"] = month_only_visit(run.get("schedule_mode"), row.pop("schedule_source", None))
        issues = " · ".join(filter(None, (prior_issue, receiving_issue)))
        row.update(summarize(orders, reason or issues or None))
        # Keep linked visit evidence separate from work elsewhere at the same store.
        # Never pass this context to the dispatch order list.
        if link and not reason and len(store_orders) != len(orders):
            own = {o["wo"] for o in orders}
            outside = [o for o in store_orders if o["wo"] not in own]
            other = [o for o in outside if o["status"] not in (CLOSED, CANCELLED)]
            if other:
                row["other_work"] = other
                row["store_progress"] = summarize(store_orders)["progress"]
                if not targeted:
                    destination = link["applied"]
                    row["receiving_visit"] = dict(run=destination["run"], date=destination["date"][:7 if destination.get("monthly") else 10],
                                                  technician=destination["technician"], id=link["target"])
        periods = defaultdict(list)
        for order in orders:
            periods[order["release"] or "Unknown"].append(order)
        row["periods"] = []
        for month,group in sorted(periods.items()):
            totals = summarize(group,reason)
            row["periods"].append(dict(month=month,progress=totals["progress"],closed=totals["closed"],
                                       eligible=totals["eligible"],open=totals["open"],unknown=totals["unknown"]))
        row["outstanding"] = []
        row["final_periods"] = []
        if show_review:
            for period in row["releases"]:
                decision = decisions.get((period,row["store_id"]))
                original_run = decision.run_id if targeted and decision and decision.details.get("target") == row["schedule_item_id"] else run["id"]
                if (period,original_run) in finals or prior_final and period == link["applied"].get("prior_release"):
                    row["final_periods"].append(period)
        for order in orders:
            if order["status"] in (CANCELLED, CLOSED):
                continue
            action = labels.get((row["store_id"], order["release"], order["wo"]))
            if action == "Already planned" and not link:
                event = decisions[order["release"],row["store_id"]]
                action = "Review correction" if event.details.get("applied") else "Proposed link"
            if targeted and order["wo"] in attached and (action == "Already planned" or extra):
                action = "Review correction" if prior_issue else None
            elif order.get("reopened") and not action:
                action = "Review correction"
            elif targeted and not action and order["wo"] not in attached | retained:
                action = "Review receiving release"
            if action and not show_review:
                action = "Held for review"
            row["outstanding"].append({**order, "action":action} if action else order)
        owner = row.pop("assigned_pmt_employee_id")
        row["actions"] = sorted({o["action"] for o in row["outstanding"] if o.get("action")})
        if row["open"] and (not owner or owner != row["employee_id"]):
            row["actions"].append("Needs reassignment")
    linked = {store_number(row["store_number"]) for row in rows}
    unmatched = {key: evidence[key] for key in sorted(evidence) if key not in linked or directory[key] != 1}
    return rows, {} if prior_returns else unmatched


def dispatch_version(session, run, today, schedule):
    """Only fingerprint availability outcomes, never the underlying leave records."""
    from hashlib import sha256
    from src.react_pmt_guards import WORKSPACE_DRAFTS, availability_check

    available = availability_check(session, run["cycle_start"], run["cycle_end"],
                                   effective=today, hold_pending_dates=True)
    unavailable = []
    stores = set()
    for visit in session.execute(text("""
        select id, store_id, employee_id, schedule_date, schedule_source
        from schedule_items where pmt_schedule_run_id=:run and work_type='PMT' order by id
    """), {"run": run["id"]}):
        stores.add(visit.store_id)
        monthly = month_only_visit(run["schedule_mode"], visit.schedule_source)
        reason = available(visit.employee_id, visit.schedule_date, monthly)
        if reason:
            unavailable.append((visit.id, reason))

    # Avoid replaying old planners on a focus check. A legacy draft edit needs a
    # fresh preview, where dispatch_review performs full coverage verification.
    drafts = []
    for coverage, version in session.execute(text("""
        select metadata_value::jsonb->'coverage', xmin::text
    """ + WORKSPACE_DRAFTS)):
        if coverage is None:
            drafts.append(("legacy", version))
        else:
            drafts.extend((str(store), period) for store, period in coverage if store in stores)
    payload = (schedule, today.isoformat(), unavailable, sorted(drafts))
    return sha256(json.dumps(payload).encode()).hexdigest()[:32]


def progress_version(session, run, show_review, today):
    """Detect schedule edits without loading order history on every focus or timer tick."""
    from src.pmt_equipment_review import installed

    decisions = ""
    if show_review and installed(session):
        decisions = """
            union all
            select 'review', d.id, d.xmin::text from pmt_equipment_review d
            where d.run_id=:run or d.store_id in (select store_id from visits)
        """
    # Include other PMT visits at the same stores, since those can cover or conflict
    # with this route. Hash row versions so same-count edits and removals both register.
    schedule = session.scalar(text(f"""
        with visits as (
            select store_id, employee_id from schedule_items where pmt_schedule_run_id=:run
        ), changes(kind, id, version) as (
            select 'run', id, xmin::text from pmt_schedule_runs where id=:run
            union all
            select 'visit', i.id, concat_ws('/', i.xmin, r.xmin, s.xmin)
            from schedule_items i
            left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
            left join schedules s on s.id=i.schedule_id
            where i.pmt_schedule_run_id=:run or (
                i.work_type='PMT' and i.store_id in (select store_id from visits)
                and lower(trim(coalesce(r.status,''))) not in ('snapshot','archived','historical'))
            union all
            select 'store', s.id, concat_ws('/', s.xmin, e.xmin)
            from stores s left join employees e on e.id=s.assigned_pmt_employee_id
            where s.id in (select store_id from visits)
            union all
            select 'technician', id, xmin::text from employees where id in (select employee_id from visits)
            {decisions}
        )
        select md5(string_agg(concat_ws('/', kind, id, version), ',' order by kind, id))
        from changes
    """), {"run": run["id"]})
    return dispatch_version(session, run, today, schedule)


def visit_context(session, run, rows, today, *, show_history=False):
    """Resolve dated and month-only obligations before any display filter is applied."""

    future = defaultdict(list)
    origins = {}
    moves = defaultdict(list)
    if rows:
        # Historical names come only from recorded departure decisions, never from today's roster.
        for audit in session.execute(text("""
            select record_id,description from audit_log
            where action_type='PMT remaining work reassigned' and table_name='schedule_items'
              and record_id=any(:ids) order by id
        """),dict(ids=[r["schedule_item_id"] for r in rows])):
            try:
                event = json.loads(audit.description)
                decision = event["decision"]
                if event["run"] != run["id"] or decision["id"] != audit.record_id:
                    continue
                origins.setdefault(audit.record_id, decision["technician"])
                if show_history:
                    # Only display recorded scheduling fields. Audit descriptions also contain account data.
                    fields = ("technician", "departing", "replacement", "owner", "stop", "proposed_stop",
                              "source", "source_date")
                    move = {field: decision.get(field) for field in fields}
                    move.update(effective=event.get("effective"), snapshot_run=event.get("snapshot_run"),
                                snapshot_visit=event.get("snapshot_visit"))
                    if all(value is None or type(value) in (str, int) for value in move.values()):
                        moves[audit.record_id].append(move)
            except (TypeError,ValueError,KeyError):
                continue
        for visit in session.execute(text(f"""
            select i.id,i.store_id,i.schedule_date,i.status,i.schedule_source,r.id as run,r.schedule_mode,e.full_name
            from {PMT_CURRENT_ITEMS_SQL} i join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
            left join employees e on e.id=i.employee_id
            where i.work_type='PMT' and lower(trim(r.status)) in ('published','imported','active','current')
              and i.store_id=any(:ids) and i.schedule_date>=:start
              and i.schedule_date between r.cycle_start and r.cycle_end
            order by i.schedule_date,i.id
        """),dict(ids=list({r["store_id"] for r in rows if r["store_id"]}),start=today.replace(day=1))):
            unit = month_only_visit(visit.schedule_mode, visit.schedule_source)
            if (pmt_inactive_source(visit.schedule_source)
                    or normalize_schedule_status(visit.status) not in PMT_ACTIVE_STATUSES
                    or not unit and visit.schedule_date < today):
                continue
            future[visit.store_id].append(dict(id=visit.id,run=visit.run,technician=visit.full_name,
                date=visit.schedule_date.isoformat()[:7 if unit else 10]))
    for row in rows:
        day = row["schedule_date"][:10]
        row["prior_technician"] = origins.get(row["schedule_item_id"])
        if row["schedule_item_id"] in moves:
            row["reassignments"] = moves[row["schedule_item_id"]]
        row["due"] = day[:7] <= today.isoformat()[:7] if row["month_only"] else day <= today.isoformat()
        row["earlier"] = day[:7] < today.isoformat()[:7]
        row["next_visit"] = next((v for v in future[row["store_id"]] if v["id"]!=row["schedule_item_id"]
                                  and v["date"]>=day[:len(v["date"])]),None)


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


def visit_in_range(row, start, end, employee):
    length = 7 if row["month_only"] else 10
    day = row["schedule_date"][:length]
    return ((not start or day >= start.isoformat()[:length])
            and (not end or day <= end.isoformat()[:length])
            and (not employee or str(row["employee_id"]) == employee))


def manager_checklist(run, source, rows, unmatched, start, end, employee):
    import pandas as pd

    groups = defaultdict(list)
    selected = [row for row in rows if visit_in_range(row, start, end, employee)]
    # Show each linked order once when both visits are selected. The original
    # still shows its coverage when the receiving visit is outside this view.
    covered = {(r["covered_visit"], item["release"], item["wo"])
               for r in selected if r.get("covered_visit") for item in r["outstanding"]}
    represented = {(r["store_id"], o["wo"]) for r in selected for o in r["outstanding"]}
    for row in selected:
        for item in row.get("other_work", []):
            key = row["store_id"], item["wo"]
            if key in represented:
                continue
            represented.add(key)
            receiving = row.get("receiving_visit", {})
            groups["Other work at store"].append(dict(
                store=row["store_number"], wo=item["wo"], release=item["release"], equipment=item["equipment"],
                outcome=item["status"], reported_assignee=item["technician"], source=item["source"],
                last_seen=item["last_seen"], receiving_run=receiving.get("run"), receiving_visit=receiving.get("id"),
                receiving_date=receiving.get("date"), receiving_technician=receiving.get("technician"),
                reason="Outside selected visit scope. Review separately before dispatch."))
        day = row["schedule_date"][:7 if row["month_only"] else 10]
        if row["progress"] == "Complete":
            continue
        group = ("Review exceptions" if row["reason"] else "No applicable work" if not row["eligible"]
                 else "Confirmed open work")
        for item in row["outstanding"] or [{}]:
            if (row["schedule_item_id"], item.get("release"), item.get("wo")) in covered:
                continue
            action = item.get("action")
            section = action if action in ("Deferred", "Already planned", "Approved return") else (
                "Review exceptions" if action else group)
            groups[section].append(dict(store=row["store_number"], technician=row["technician"],
                                      date=day, stop=row["sequence_number"], visit=row["schedule_item_id"],
                                      progress=row["progress"], release=item.get("release"), wo=item.get("wo"),
                                      equipment=item.get("equipment"), outcome=item.get("status"),
                                      reason=action or row["reason"], source=item.get("source", source["id"]),
                                      prior_technician=row.get("prior_technician"), current_owner=row["assigned_technician"],
                                      next_visit=(row.get("next_visit") or {}).get("date"),
                                      original_visit=row.get("covered_visit"),
                                      next_technician=(row.get("next_visit") or {}).get("technician"),
                                      next_run=(row.get("next_visit") or {}).get("run"),
                                      last_seen=item.get("last_seen")))
            if item.get("expected_release"):
                groups[section][-1]["approved_release"] = item["expected_release"]
    if not employee:
        for number, orders in unmatched.items():
            for item in sorted(orders.values(), key=lambda o: o["wo"]):
                if item["status"] not in (CLOSED, CANCELLED):
                    groups["Unmatched to run"].append(dict(store=number, assignee=item["technician"],
                        release=item["release"], wo=item["wo"], equipment=item["equipment"],
                        outcome=item["status"], source=item["source"], last_seen=item.get("last_seen")))
    context = (f"PMT #{run['id']} · {run['run_name']} · Review {run['revision']} · {source['cycle']} · {source['label']} · "
               f"As of {source['date']} · {source['file']} #{source['id']} uploaded {source['uploaded'].isoformat(timespec='seconds')} · "
               f"Visits {start or run['cycle_start']} to {end or run['cycle_end']} · "
               + (f"Technician #{employee} · Unmatched records available in team report" if employee else
                  "Team · Unmatched orders cover the full release cycle"))
    tables = {name: pd.DataFrame(group) for name, group in groups.items()}
    return context, tables or {"Review": pd.DataFrame(columns=["store", "reason"])}


def dispatch_review(session, run, source, rows, start, end, employee, today):
    """Filter only actionable PMT visits. No optimization, schedule writes or inferred completion."""
    import pandas as pd

    from src.territory_assignments import employee_role_matches
    assignments = session.execute(text("""
        select s.id, e.id, e.role from stores s join employees e on e.id=s.assigned_pmt_employee_id
        where s.active and e.active and coalesce(s.service_type,'Standard')='Standard'
    """))
    eligible = {(store, tech) for store, tech, role in assignments if employee_role_matches(role, "PMT")}
    year = int(source["cycle"][:4])
    first_half = source["cycle"].endswith("1")
    from src.react_pmt_guards import availability_check, bounds, draft_coverage
    cutoff = date(year, 6, 30) if first_half else date(year, 12, 31)
    latest = max((date.fromisoformat(r["schedule_date"][:10]) for r in rows if r.get("covered_visit")), default=cutoff)
    first = date(year, 1 if first_half else 7, 1)
    earliest = bounds(first - date.resolution)[0] if any(r.get("prior_cycle") for r in rows) else first
    last = max(cutoff, bounds(latest)[1])
    availability = availability_check(session, run["cycle_start"], run["cycle_end"],
                                      effective=today, hold_pending_dates=True)
    drafts = draft_coverage(session)
    competing = defaultdict(list)
    for visit in session.execute(text(f"""
        select i.id, i.store_id, i.status, i.schedule_source, i.schedule_date, r.id as run, r.status as state
        from {PMT_CURRENT_ITEMS_SQL} i left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
        where i.work_type='PMT' and i.schedule_date between :first and :last
        and lower(trim(coalesce(r.status,''))) not in ('deleted','archived','historical','snapshot','superseded','void','voided','cancelled','canceled')
    """), {"first": earliest,
            "last": last}):
        if not pmt_inactive_source(visit.schedule_source) and normalize_schedule_status(visit.status) not in PMT_CANCELED_STATUSES:
            competing[visit.store_id].append(visit)
    excluded = []
    visits = []
    records = []
    sequences = Counter()
    ordered = sorted(rows, key=lambda r: (r["employee_id"] or 0, r["schedule_date"][:7],
                     r["sequence_number"] or 0, r["schedule_date"], r["schedule_item_id"]))
    for row in ordered:
        day = date.fromisoformat(row["schedule_date"][:10])
        monthly = row["month_only"]
        if not visit_in_range(row, start, end, employee):
            continue
        visit = row["schedule_item_id"]
        others = [item for item in competing[row["store_id"]] if item.id != visit and item.id != row.get("covered_visit")
                  and (row.get("prior_cycle") or item.schedule_date >= first)
                  and (day > cutoff or item.schedule_date <= cutoff)]
        reason = row["reason"]
        held = [o for o in row["outstanding"] if o.get("action")]
        actionable = [o for o in row["outstanding"] if o["status"] in OPEN and not o.get("action")]
        hold_reason = ", ".join(sorted({o["action"] for o in held}))
        if not reason and held and not actionable:
            reason = hold_reason
        if not reason and not row["open"]:
            reason = row["progress"]
        if not reason and normalize_schedule_status(row["status"]) not in ("scheduled", "rescheduled"):
            reason = "Visit requires review or return decision"
        if not reason and (day.replace(day=1) < today.replace(day=1) if monthly else day < today):
            reason = "Past visit needs a return decision"
        if not reason and any((row["store_id"], cycle) in drafts
                              for cycle in (cycle_for(day), source["cycle"], row.get("prior_cycle")) if cycle):
            reason = "Review a competing saved route draft"
        if not reason and others:
            reason = "Check competing PMT visit " + ", ".join(f"#{item.id} ({item.state or 'unlinked'})" for item in others)
        if not reason and (row["store_id"], row["employee_id"]) not in eligible:
            reason = "Check active assignment and PMT eligibility"
        if not reason:
            reason = availability(row["employee_id"], day, monthly)
        if not reason and (not row["sequence_number"] or any(period > day.isoformat()[:7] for period in row["releases"])):
            reason = "Check stop order and release window"
        base = dict(visit=visit, store=row["store_number"], technician=row["technician"],
                    scheduled=day.isoformat()[:7] if monthly else day.isoformat(), original_stop=row["sequence_number"])
        if reason:
            excluded.append({**base, "reason":reason})
            continue
        group = (row["employee_id"],day.year,day.month)
        sequences[group] += 1
        base.update(remaining_stop=sequences[group], address=", ".join(filter(None,[row["address"],row["city"],row["state"]])))
        # A partial hold excludes orders, never the entire receiving visit.
        visits.append({**base, "orders":len(actionable),
                       "included":[dict(wo=o["wo"], equipment=o["equipment"]) for o in actionable],
                       "held":[dict(wo=o["wo"], equipment=o["equipment"], reason=o["action"]) for o in held]})
        for order in actionable:
            record = {**base, "release":order["release"], "wo":order["wo"], "equipment":order["equipment"]}
            if earliest < first:
                record.update(source=order["source"], as_of=order["last_seen"])
            records.append(record)
    context = (f"PMT #{run['id']} · {run['run_name']} · Review {run['revision']} · {source['label']} · {source['cycle']} · "
               f"As of {source['date']} · {source['file']} #{source['id']} · "
               f"{start or run['cycle_start']} to {end or run['cycle_end']} · "
               f"{len(visits)} visits · {len(records)} orders · Original order preserved. Travel has not been recalculated.")
    return context, {"Remaining route":pd.DataFrame(records)}, visits, excluded
