"""Workspace PMT release review. Decisions never edit schedules or equipment snapshots."""
from collections import Counter, defaultdict
from calendar import monthrange
from datetime import date
from hashlib import sha256
import json

import pandas as pd
from sqlalchemy import text

from src.equipment_reporting import OPEN, store_number
from src.models import AuditLog
from src.pmt_evidence import cycle_for, group_sources, release_evidence, sources, summarize
from src.pmt_schedule_reader import PMT_CANCELED_STATUSES, PMT_CURRENT_ITEMS_SQL, normalize_schedule_status, pmt_inactive_source, month_only_visit
from src.react_territories import TerritoryConflict


def installed(session):
    return session.scalar(text("select to_regclass('pmt_equipment_review') is not null"))


def events(session, source):
    if not installed(session):
        return []
    return session.execute(text("""
        select d.*, s.as_of from pmt_equipment_review d
        join equipment_reporting_snapshots s on s.id=d.snapshot_id
        -- A later upload can describe an earlier cutoff. Keep later outcomes out of its review.
        where s.id<=:id and s.as_of<=:date and s.scope_kind=:scope and s.scope_label=:label
          and replace(s.cycle,'-H',' H')=:cycle
        order by d.id
    """), source).mappings().all()


def latest_decisions(records, *, include_detached=False):
    finals, decisions = {}, {}
    for event in records:
        period = event.release_month.isoformat()[:7]
        if event.action == "Final":
            finals[period, event.run_id] = event
        elif event.details.get("resolved") and not (include_detached and event.action=="Combine"):
            decisions.pop((period,event.store_id), None)
        else:
            decisions[period, event.store_id] = event
    return finals, decisions


def action_labels(session, source, records=None):
    finals, decisions = latest_decisions(events(session, source) if records is None else records)
    labels = {}
    for (period, store), record in decisions.items():
        final = finals.get((period,record.run_id))
        current = final and record.details.get("final") == final.id and record.snapshot_id == source["id"]
        label = {"Deferred":"Deferred", "Return":"Approved return", "Combine":"Already planned",
                 "Investigate":"Check evidence"}[record.action] if current else "Review correction"
        if current and record.details.get("applied"):
            label = "Already planned"
        for wo in record.details["orders"]:
            labels[store, period, wo] = label
    return {key for key, event in finals.items() if event.snapshot_id == source["id"]}, labels


def visit_date(visit):
    monthly = month_only_visit(visit.schedule_mode, visit.schedule_source)
    return visit.schedule_date.isoformat()[:7 if monthly else 10]


def review_data(session, run, identifier, month):
    from src.react_workflows import json_records
    from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows

    options = sources(session, run)
    group = next((g for g in group_sources(options) if any(s["id"] == identifier for s in g)), None)
    if not group:
        raise ValueError("Choose a validated snapshot for the selected cycle.")
    index = next(i for i,s in enumerate(group) if s["id"] == identifier)
    source = group[index]
    if cycle_for(month) != source["cycle"] or month.day != 1:
        raise ValueError("Choose a release month within the selected report cycle.")
    period = month.isoformat()[:7]
    coverage = month.replace(day=monthrange(month.year,month.month)[1])
    evidence, incomplete = release_evidence(session, group[index:])
    records = events(session, source)
    finals, decisions = latest_decisions(records)
    history = [dict(recorded=r.recorded_at.isoformat(), actor=r.actor, action=r.details.get("resolved") or r.action, snapshot=r.snapshot_id,
                    run=r.run_id, store=r.details.get("store"), orders=", ".join(r.details.get("orders", [])),
                    reason=r.details.get("reason"), responsible=r.details.get("responsible"),
                    review_date=r.details.get("review_date"), target=r.details.get("target"),
                    destination=(r.details.get("applied") or {}).get("run"))
               for r in reversed(records) if r.release_month == month]
    final = finals.get((period,run["id"]))
    current = index == 0
    is_final = final is not None and final.snapshot_id == identifier and final.run_id == run["id"]
    saved = installed(session)
    validation = session.scalar(text("select validation from equipment_reporting_snapshots where id=:id"), {"id":identifier}) or {}
    stops = get_current_active_pmt_schedule_rows(run["id"], include_completed=True, deduplicate=False, session=session)
    fields = ["schedule_source","store_id","store_number","schedule_item_id","technician","schedule_date","assigned_technician","status","original_schedule_date"]
    schedule = json_records(stops.reindex(columns=fields))
    directory = defaultdict(list)
    for identity, raw in session.execute(text("select id, store_number from stores")):
        directory[store_number(raw)].append(identity)
    mode = session.scalar(text("select schedule_mode from pmt_schedule_runs where id=:run"),{"run":run["id"]})
    # A monthly visit has no missed day until the report covers the entire month.
    schedule = [r for r in schedule if cycle_for(date.fromisoformat(r["schedule_date"][:10])) == source["cycle"]]
    for stop in schedule:
        scheduled = date.fromisoformat(stop["schedule_date"][:10])
        stop["monthly"] = month_only_visit(mode, stop["schedule_source"])
        if stop["monthly"]:
            scheduled = scheduled.replace(day=monthrange(scheduled.year, scheduled.month)[1])
        stop["covered"] = scheduled <= source["date"]
    counts = Counter(r["store_id"] for r in schedule if r["covered"])
    targets = {}
    linked_targets = {d.details.get("target") for d in decisions.values() if d.details.get("applied")}
    release_end = date(month.year,6,30) if month.month<=6 else date(month.year,12,31)
    next_end = date(month.year,12,31) if month.month<=6 else date(month.year+1,6,30)
    future = defaultdict(list)
    next_cycle = defaultdict(list)
    for visit in session.execute(text(f"""
        select i.id, i.store_id, i.status, i.schedule_date, i.employee_id, i.schedule_source,
               e.full_name, e.active, r.id as run, r.status as state, r.schedule_mode
        from {PMT_CURRENT_ITEMS_SQL} i join pmt_schedule_runs r on i.pmt_schedule_run_id=r.id
        left join employees e on e.id=i.employee_id
        where i.work_type='PMT' and i.schedule_date>=:first
          and lower(trim(r.status)) in ('published','imported','current','active','draft')
        order by i.schedule_date, i.id
    """), {"first":month}).mappings():
        if not pmt_inactive_source(visit.schedule_source) and normalize_schedule_status(visit.status) not in PMT_CANCELED_STATUSES:
            if cycle_for(visit.schedule_date) == source["cycle"] or visit.id in linked_targets:
                future[visit.store_id].append(visit)
                targets[visit.id] = visit
            elif release_end < visit.schedule_date <= next_end:
                # A recurrence can block another stop without covering the older orders.
                targets[visit.id] = visit
                next_cycle[visit.store_id].append(dict(id=visit.id, run=visit.run, date=visit_date(visit),
                    technician=visit.full_name, status=visit.status, state=visit.state.strip()))
    needs_receiving = any(r["store_id"] in next_cycle for r in schedule)
    has_link = any(d.details.get("next_match") for d in decisions.values())
    receiving_history = [s for s in sources(session, dict(cycle_start=next_end, cycle_end=next_end))
                         if s["scope"] == source["scope"] and s["label"] == source["label"]] if needs_receiving or has_link else []
    receiving_orders, invalid = release_evidence(session, receiving_history) if receiving_history and needs_receiving else ({}, True)
    backlog = set(session.scalars(text("""
        select store_id from pmt_schedule_backlog where pmt_schedule_run_id=:run and status='Not Scheduled'
    """), {"run":run["id"]}))
    rows, matched = [], set()
    for stop in schedule:
        store = stop["store_id"]
        if counts[store] and not stop["covered"]:
            continue  # Shown under the original visit as subsequent coverage.
        number = store_number(stop["store_number"])
        reliable = bool(number and len(directory[number]) == 1)
        if reliable:
            matched.add(number)
        items = [o for o in evidence.get(number, {}).values() if o["release"] in (period, None)] if reliable else []
        day = stop["schedule_date"][:10]
        original = (stop["original_schedule_date"] or day)[:10]
        reason = None
        if not reliable:
            reason = "Unmapped or conflicting store"
        elif incomplete:
            reason = "Incomplete snapshot"
        elif counts[store] > 1:
            reason = "Multiple visits need an order link"
        elif not items:
            reason = "No Reporting Data"
        elif day[:7] < period or cycle_for(date.fromisoformat(original)) != source["cycle"]:
            reason = "Check schedule and release dates"
        summary = summarize(items, reason)
        outstanding = sorted((o for o in items if o["status"] in OPEN), key=lambda o:o["wo"])
        visits = []
        for v in future[store]:
            day_key = visit_date(v)
            precision = 7 if stop["monthly"] else len(day_key)
            if v.id == stop["schedule_item_id"] or day_key[:precision] < day[:precision]:
                continue
            available = (v.active and v.state.strip().lower() == "published"
                         and day_key > source["date"].isoformat()[:len(day_key)]
                         and day_key >= date.today().isoformat()[:len(day_key)]
                         and normalize_schedule_status(v.status) in ("scheduled","rescheduled"))
            visits.append(dict(id=v.id, date=day_key, run=v.run, technician=v.full_name, status=v.status,
                               available=bool(available)))
        for visit in visits:
            # A combined stop keeps its own release. Never infer coverage for intervening months.
            receiving = visit["date"][:7]
            if receiving > day[:7]:
                visit["retained"] = sorted(o["wo"] for o in evidence.get(number,{}).values()
                                           if o["release"] == receiving and o["status"] in OPEN)
        category = ("Awaiting evidence" if summary["reason"] else "Excluded" if not summary["eligible"] else
                    "Complete" if not outstanding else "Scheduled but unfinished" if stop["covered"]
                    else "Future visit")
        match = None
        if (not invalid and category == "Scheduled but unfinished" and not visits and len(next_cycle[store]) == 1):
            candidate = next_cycle[store][0]
            target = targets[candidate["id"]]
            when = candidate["date"]
            own = receiving_orders.get(number, {})
            retained = sorted(o["wo"] for o in own.values() if o["status"] in OPEN)
            if (target.active and candidate["state"].lower() == "published"
                    and normalize_schedule_status(target.status) in ("scheduled","rescheduled")
                    and when >= date.today().isoformat()[:len(when)]
                    and when > source["date"].isoformat()[:len(when)]
                    and retained and not summarize(list(own.values()))["reason"]
                    and all(own[wo]["release"] == when[:7] and not own[wo].get("reopened") for wo in retained)
                    and not set(own).intersection(evidence[number])):
                match = dict(candidate, retained=retained, snapshot=receiving_history[0]["id"],
                             as_of=str(receiving_history[0]["date"]))
        prior = decisions.get((period,store))
        action = prior.action if prior else None
        orders = [o["wo"] for o in outstanding]
        applied = prior.details.get("applied") if prior else None
        target = targets.get(prior.details.get("target")) if applied else None
        linked = bool(target and target.schedule_source == prior.details["marker"]
                      and target.schedule_date.isoformat() == applied["date"] and target.store_id == store
                      and target.run == applied["run"] and target.state.strip().lower()=="published"
                      and target.employee_id == applied["employee"]
                      and len(visits) == 1 and visits[0]["id"] == target.id)
        # Earlier approvals kept the internal day for month-only visits.
        prior_visits = prior.details.get("visits") if prior else None
        if prior_visits and prior_visits != visits:
            anchored = [dict(v, date=targets[v["id"]].schedule_date.isoformat()) for v in visits]
            if prior_visits == anchored:
                prior_visits = visits
        stale = bool(prior and (not current or not is_final or prior.details["final"] != final.id
                     or prior.details["orders"] != orders or prior.details["visit"] != stop["schedule_item_id"]
                     or prior.details.get("scheduled") != day or prior.details.get("owner") != stop["assigned_technician"]
                     or prior.details.get("technician") != stop["technician"]
                     or (not linked if applied else prior_visits != visits or
                         "next_match" in prior.details and prior.details["next_match"] != match)))
        decision = ("Review correction" if stale else "Scheduled orders" if linked else {"Deferred":"Deferred","Investigate":"Awaiting evidence",
                    "Return":"Approved carryover","Combine":"Add to existing visit"}.get(action,category))
        correction = None
        if (stale and linked and prior.run_id == run["id"] and prior.details["visit"] == stop["schedule_item_id"]
                and prior.details["scheduled"] == day and is_final and visits[0]["available"]
                and not summary["reason"] and set(prior.details["orders"]) <= {o["wo"] for o in items}):
            if not orders and category in ("Complete", "Excluded"):
                if not applied["existing"]:
                    correction = "Withdraw return"
                elif "prior_source" in prior.details:
                    correction = "Remove order link"
            elif orders and set(orders).issubset(prior.details["orders"]):
                correction = "Reconfirm orders"
        other_run = prior.run_id if prior and prior.run_id != run["id"] else None
        if other_run:
            decision = "Review original run"
        due = prior.details.get("review_date") if prior else None
        rows.append(dict(**summary, store_id=store, store=stop["store_number"], technician=stop["technician"],
                         owner=stop["assigned_technician"], visit=stop["schedule_item_id"], scheduled=day,
                         original=original, monthly=stop["monthly"], next_cycle_visits=next_cycle[store], next_match=match,
                         released=len(items), orders=orders, outstanding=outstanding,
                         unknown_orders=[o["wo"] for o in items if o["status"] in ("Missing","Other","Check identity")],
                         reopened=sum(bool(o.get("reopened")) for o in outstanding),
                         category=category, decision=decision, visits=visits, stale=stale, correction=correction, original_run=other_run,
                         receiving_snapshot=receiving_history[0]["id"] if receiving_history and applied and applied.get("receiving_snapshot") else None,
                         previous=prior.details if prior else None, actor=prior.actor if prior else None,
                         due=bool(due and due <= date.today().isoformat() and not stale),
                         last=prior.id if prior else None))
    from src.react_pmt_guards import bounds
    first, last = bounds(month)
    known = set(session.scalars(text("""
        select distinct store_id from schedule_items where work_type='PMT'
          and schedule_date between :first and :last
    """),dict(first=first,last=last)))
    unmatched = []
    released = {}
    for number, entries in evidence.items():
        store_id = directory[number][0] if number and len(directory[number]) == 1 else None
        existing = future.get(store_id, [])
        scheduled = [visit for visit in existing if visit.state.strip().lower() != "draft"]
        category = ("Unmapped or conflicting store" if not store_id else
                    "Scheduled in another run" if scheduled else
                    "Did not fit" if store_id in backlog else
                    "Check schedule history" if store_id in known else "Never scheduled")
        for item in entries.values():
            if item["release"] == period:
                released[item["wo"]] = item
            if number not in matched and item["release"] in (period,None):
                unmatched.append(dict(store=number,wo=item["wo"],equipment=item["equipment"],status=item["status"],
                                      category=category,run=scheduled[0].run if scheduled else None,
                                      date=visit_date(scheduled[0]) if scheduled else None))
    totals = summarize(list(released.values()), "Incomplete snapshot" if incomplete else None)
    unmatched.sort(key=lambda r:(r["store"],r["wo"]))
    unknown = sum(not o["release"] for values in evidence.values() for o in values.values())
    matched_dates = any(o["release"] == period for values in evidence.values() for o in values.values())
    warnings = []
    if not saved:
        warnings.append("Decision storage is unavailable. Review is read-only.")
    if not current:
        warnings.append("A newer report covers this scope. Review corrections before making decisions.")
    if source["date"] < coverage:
        warnings.append("Report cutoff precedes the end of the release month.")
    if incomplete or not matched_dates:
        warnings.append("Release coverage is missing or incomplete.")
    if validation.get("conflicting_duplicates") or validation.get("invalid_rows"):
        warnings.append("Source validation needs review.")
    revision = sha256(json.dumps([run,source,period,rows,history,unmatched,sorted(backlog),sorted(v.id for v in finals.values()),group[0]["id"]],
                                 default=str,sort_keys=True).encode()).hexdigest()
    destinations = [dict(id=r.id,name=r.run_name,monthly=r.schedule_mode=="Monthly store list only",
                         start=r.cycle_start,end=min(r.cycle_end,next_end)) for r in session.execute(text("""
        select id,run_name,schedule_mode,cycle_start,cycle_end from pmt_schedule_runs
        where lower(trim(status))='published' and cycle_end>:cutoff and cycle_start<=:last
        order by cycle_start,id
    """),dict(cutoff=source["date"],last=next_end))]
    return dict(source=source, release_end=release_end, destinations=destinations, monthly=mode=="Monthly store list only", cycle_end=run["cycle_end"], run=run["id"], period=period, revision=revision, final=is_final,
                final_id=final.id if final else None, current=current, warnings=warnings,
                duplicates=validation.get("identical_duplicates",0), unknown_release=unknown,
                rows=rows, history=history, unmatched=unmatched, totals=totals,
                backlog=len(backlog), missing=sum(r["reason"]=="No Reporting Data" for r in rows))


def save(session, review, data, actor):
    if data.get("confirm") is not True or data.get("revision") != review["revision"] or review["warnings"]:
        raise TerritoryConflict("Refresh the report and confirm its current coverage.")
    action = data.get("action")
    store = None
    details = {}
    if action == "Final":
        if review["final"]:
            raise TerritoryConflict("This source is already final.")
    else:
        store = data.get("store")
        row = next((r for r in review["rows"] if r["store_id"] == store),None)
        if type(store) is not int or not review["final"] or not row:
            raise ValueError("Choose a scheduled store and a confirmed final source.")
        if row["original_run"]:
            raise TerritoryConflict("Review the original run before changing this decision.")
        if row["decision"] == "Scheduled orders" or (row["previous"] or {}).get("applied") and row["visits"]:
            raise TerritoryConflict("Resolve the existing linked visit before changing this decision.")
        if action not in ("Investigate","Deferred","Combine","Return"):
            raise ValueError("Choose a review decision.")
        if action != "Investigate" and row["category"] != "Scheduled but unfinished":
            raise ValueError("Only confirmed unfinished scheduled work is eligible.")
        reason = data.get("reason")
        if not isinstance(reason,str) or not 1 <= len(reason.strip()) <= 1000:
            raise ValueError("Enter a review reason of up to 1,000 characters.")
        details = dict(reason=reason.strip(), orders=row["orders"], visit=row["visit"], visits=row["visits"],
                       final=review["final_id"], original=row["original"], scheduled=row["scheduled"], owner=row["owner"],
                       store=row["store"], technician=row["technician"])
        if action == "Deferred":
            responsible = data.get("responsible")
            review_date = data.get("review_date")
            if (not isinstance(responsible,str) or not 1 <= len(responsible.strip()) <= 160
                    or not isinstance(review_date,str) or date.fromisoformat(review_date) < date.today()):
                raise ValueError("Enter a responsible person and a review date today or later.")
            details.update(responsible=responsible.strip(), review_date=review_date)
        if action == "Combine":
            if row["next_match"] and data.get("target") == row["next_match"]["id"]:
                details.update(target=data["target"], next_match=row["next_match"])
            elif len(row["visits"]) != 1 or not row["visits"][0]["available"]:
                raise TerritoryConflict("Review competing visits and availability before combining.")
            else:
                details["target"] = row["visits"][0]["id"]
        if action == "Return" and row["visits"]:
            raise TerritoryConflict("Check existing coverage before requesting a separate return.")
    session.execute(text("""
        insert into pmt_equipment_review(release_month,snapshot_id,run_id,store_id,action,details,actor)
        values (:month,:snapshot,:run,:store,:action,cast(:details as jsonb),:actor)
    """), dict(month=date.fromisoformat(review["period"]+"-01"),snapshot=review["source"]["id"],
               run=review["run"],store=store,action=action,details=json.dumps(details),actor=actor))
    session.add(AuditLog(action_type="PMT equipment review",table_name="pmt_equipment_review",
                         description=f"{actor} · {action} · {review['period']} · source #{review['source']['id']} · store {store}"))


def export_review(review):
    source = review["source"]
    context = (f"PMT · Run #{review['run']} · {review['period']} · {source['label']} · {source['file']} "
               f"#{source['id']} as of {source['date']} · " + ("Final" if review["final"] else "Provisional"))
    rows = []
    for r in review["rows"]:
        if r["decision"] == "Complete":
            continue
        prior = r["previous"] or {}
        for order in r["outstanding"] or [{}]:
            rows.append(dict(store=r["store"], original=r["original"][:7 if r["monthly"] else 10], technician=r["technician"], owner=r["owner"],
                             decision=r["decision"], wo=order.get("wo"), equipment=order.get("equipment"),
                             reason=prior.get("reason") or r["reason"], responsible=prior.get("responsible"),
                             review_date=prior.get("review_date"), actor=r["actor"],
                             destination=(prior.get("applied") or {}).get("run"), target=prior.get("target")))
    tables = {
        "Remaining orders": pd.DataFrame(rows, columns="store original technician owner decision wo equipment reason responsible review_date actor destination target".split()),
        "Decision history": pd.DataFrame(review["history"], columns="recorded actor action snapshot run store orders reason responsible review_date target destination".split()),
        "Unmatched": pd.DataFrame(review["unmatched"], columns=["store", "wo", "equipment", "status","category","run","date"]),
        "Release totals": pd.DataFrame([{k:review["totals"][k] for k in ("closed","eligible","open","cancelled","unknown","completion")}]),
    }
    upcoming = [dict(store=r["store"], **visit) for r in review["rows"] if r["decision"] != "Complete"
                for visit in r["next_cycle_visits"]]
    if upcoming:
        tables["Next cycle visits"] = pd.DataFrame(upcoming).drop_duplicates().rename(
            columns={"id":"visit", "state":"run status", "status":"visit status"})
    return context, tables
