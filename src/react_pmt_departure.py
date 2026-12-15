"""Review the departing technician's published PMT obligations without rebuilding other routes."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json

from sqlalchemy import select, text

from src.models import AuditLog, ScheduleItem
from src.equipment_reporting import CANCELLED, CLOSED, OPEN, store_number
from src.pmt_evidence import group_sources, release_evidence_details, schedule_evidence, sources, summarize, cycle_for
from src.pmt_schedule_reader import month_only_visit, pmt_inactive_source, normalize_schedule_status, PMT_CANCELED_STATUSES, PMT_COMPLETED_STATUSES
from src.pmt_schedule_writes import create_pmt_reconciliation_snapshots, published_targets
from src.react_undo import track_schedule_changes
from src.territory_assignments import employee_role_matches


def route_impact(run, groups, changes, departing, staff, initial, targets):
    """Compare the actual retained and proposed stop orders, never inferred road travel."""
    from src.pmt_carryover import coordinates_available
    from src.scheduler import haversine_miles

    changed = {row["id"]:row for row in changes}
    before, after = defaultdict(list), defaultdict(list)
    touched = set()
    for visits in groups.values():
        for item in visits:
            if item.run != run.id:
                continue
            month = item.schedule_date.strftime("%Y-%m")
            key = item.employee_id,month
            day = month if month_only_visit(item.schedule_mode, item.schedule_source) else item.schedule_date.isoformat()
            stop = (day,item.sequence_number or 0,item.id,item)
            before[key].append(stop)
            row = changed.get(item.id)
            if not row:
                after[key].append(stop)
                continue
            touched.add((departing,month))
            if row["action"] == "Move visit":
                receiver = row["owner"],month
                staff[row["owner"]] = row["replacement"]
                touched.add(receiver)
                after[receiver].append((day,row["proposed_stop"],item.id,item))

    def distance(stops):
        ordered = sorted(stops)
        total = 0
        for left,right in zip(ordered,ordered[1:]):
            if left[0] != right[0]:
                continue
            a,b = left[3],right[3]
            if not coordinates_available(a) or not coordinates_available(b):
                return None
            total += haversine_miles(a.latitude,a.longitude,b.latitude,b.longitude)
        return round(total,1)

    result = []
    for person,month in sorted(touched):
        key = person,month
        old,new = before[key],after[key]
        delta = len(new)-len(old)
        prior,miles = distance(old),distance(new)
        result.append(dict(employee=person,technician=staff[person],month=month,
                           before=len(old),after=len(new),all_before=initial[key],all_after=initial[key]+delta,
                           target=targets.get(str(person),run.default_monthly_target),
                           prior_miles=prior,miles=miles,
                           change=round(miles-prior,1) if None not in (prior,miles) else None))
    return result


def backlog_review(session, departing, start, end, by_store, evidence, directory):
    """Keep unresolved backlog references separate from scheduled visits and dispatch totals."""
    from src.pmt_schedule_writes import PMT_BACKLOG_OPEN_STATUSES
    related = {store for (store,_),group in by_store.items()
               if any(v.employee_id==departing for v in group)}
    groups = {}
    for b in session.execute(text("""
        select b.id, b.store_id, b.cycle_start, b.pmt_schedule_run_id as run, b.status, b.reason,
               s.store_number, a.full_name as owner, e.full_name as technician
        from pmt_schedule_backlog b
        left join pmt_schedule_runs r on r.id=b.pmt_schedule_run_id
        left join stores s on s.id=b.store_id
        left join employees a on a.id=s.assigned_pmt_employee_id
        left join employees e on e.id=b.employee_id
        where b.cycle_start between :first and :last and b.status=any(:statuses)
          and (b.employee_id=:employee or b.store_id=any(cast(:related as integer[])))
          and (b.pmt_schedule_run_id is null or lower(trim(r.status)) in ('published','current','active','imported'))
        order by b.cycle_start,b.id
    """),dict(first=start,last=end,employee=departing,related=list(related),statuses=PMT_BACKLOG_OPEN_STATUSES)).mappings():
        cycle = cycle_for(b.cycle_start)
        key = b.store_id,cycle
        if key not in groups:
            number = store_number(b.store_number)
            matches = evidence.get((cycle,number),[]) if number and directory[number]==1 else []
            items = list(matches[0][1].values()) if len(matches)==1 and not matches[0][2] else []
            visits = by_store.get(key,[])
            groups[key] = dict(id=b.id,store=b.store_number,cycle=cycle,owner=b.owner,
                               progress=summarize(items)["progress"],
                               orders=sorted(o["wo"] for o in items if o["status"] in OPEN),
                               visits=[f"#{v.id} · {v.schedule_date} · {v.technician}" for v in visits],
                               references=[])
        groups[key]["references"].append(dict(id=b.id,month=b.cycle_start.strftime("%Y-%m"),
                                               run=b.run,technician=b.technician,status=b.status,reason=b.reason))
    return list(groups.values())


def departure_review(session, run, departing, effective, selected, withdraw=(), earlier=False, *, protected=(),
                     carryover=False, explain_capacity=False):
    def month_only(visit):
        return month_only_visit(visit.schedule_mode, visit.schedule_source)

    year = run.cycle_start.year
    start, end = date(year, 1, 1), date(run.cycle_end.year, 12, 31)
    if earlier and run.cycle_start.month <= 6:
        start = date(year-1, 7, 1)
    stops = session.execute(text("""
        select i.id, i.employee_id, i.store_id, i.schedule_date, i.original_schedule_date, i.sequence_number, i.status,
               i.pmt_schedule_run_id as run, r.status as run_status, r.run_name, r.schedule_mode,
               s.store_number, s.latitude, s.longitude, s.active as store_active, s.service_type, s.assigned_pmt_employee_id as owner,
               s.assigned_pmt_team_id as team_id, e.full_name as technician, e.active, a.full_name as replacement,
               a.active as receiver_active, a.role, a.monthly_pmt_store_target as target,
               i.updated_at, i.planned_start_time, i.planned_end_time, i.deferred_work_order_id,
               i.schedule_source, i.rescheduled_from_item_id, r.cycle_start, r.cycle_end, r.updated_at as run_version,
               i.completion_notes, sch.status as schedule_status
        from schedule_items i join schedules sch on sch.id=i.schedule_id left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
        left join stores s on s.id=i.store_id left join employees e on e.id=i.employee_id
        left join employees a on a.id=s.assigned_pmt_employee_id
        where i.work_type='PMT' and i.schedule_date between :start and :end
        and lower(trim(coalesce(r.status,''))) not in
        ('archived','historical','snapshot','deleted','superseded','void','voided','canceled','cancelled')
        order by i.schedule_date, i.sequence_number, i.id
    """), {"start": start, "end": end}).mappings().all()
    by_store = defaultdict(list)
    from src.react_pmt_guards import DailyStops
    capacity, last, daily = Counter(), Counter(), DailyStops()
    staff = {}
    for row in stops:
        if (pmt_inactive_source(row.schedule_source)
                or normalize_schedule_status(row.status) in PMT_CANCELED_STATUSES | {"void","voided"}
                or normalize_schedule_status(row.schedule_status) in PMT_CANCELED_STATUSES | {"snapshot","historical","voided"}):
            continue
        if row.run == run.id and row.employee_id:
            staff[row.employee_id] = row.technician
        by_store[row.store_id, cycle_for(row.schedule_date)].append(row)
        key = row.employee_id, row.schedule_date.strftime("%Y-%m")
        if "draft" not in ((row.run_status or "").strip().lower(), (row.schedule_status or "").strip().lower()):
            capacity[key] += 1
            if not month_only(row):
                daily.add(row.employee_id, row.schedule_date, row.schedule_mode)
            if row.run == run.id:
                last[key] = max(last[key], row.sequence_number or 0)
    if departing not in staff:
        raise ValueError("Choose a technician with visits in this run.")
    directory = Counter(store_number(n) for n in session.scalars(text("select store_number from stores")))
    options = sources(session, {"cycle_start":start, "cycle_end":end})
    prior = {}
    if carryover and any(v.run == run.id and v.employee_id == departing and
                         (v.schedule_source or "").startswith("PMT targeted return #") for v in stops):
        from src.pmt_evidence import prior_return_sources
        prior = {s["id"]:s for s in prior_return_sources(session, dict(id=run.id, cycle_start=run.cycle_start), [])}
        known = {s["id"] for s in options}
        options.extend({k:v for k,v in s.items() if k != "prior_returns"}
                       for key,s in prior.items() if key not in known)
    from src.pmt_equipment_review import action_labels
    holds, finals = {}, {}
    dates = {s["id"]:str(s["date"]) for s in options}
    cycles = {s["cycle"] for s in options}
    coverage = []
    evidence = defaultdict(list)
    histories = {history[0]["id"]: history for history in group_sources(options)}
    incomplete_cycles = set()
    for history in histories.values():
        orders, mismatches = release_evidence_details(session, history)
        incomplete = bool(mismatches)
        current = history[0]
        if incomplete:
            incomplete_cycles.add(current["cycle"])
        finals[current["id"]], holds[current["id"]] = action_labels(session, current)
        coverage.append(dict(current, incomplete=incomplete, mismatches=mismatches,
                             prior_count=sum(s["id"] < current["id"] for s in history)))
        for number, items in orders.items():
            evidence[history[0]["cycle"], number].append((history[0]["id"], items, incomplete))
    backlog = (backlog_review(session,departing,start,min(end,effective),by_store,evidence,directory)
               if earlier and carryover else None)
    targets = published_targets(run.notes)
    cutoff = max(date.today(), effective)

    def future(visit):
        if month_only(visit):
            return visit.schedule_date.replace(day=1) >= cutoff.replace(day=1)
        return visit.schedule_date >= cutoff

    def ordinary(visit):
        source = (visit.schedule_source or "").lower()
        return (normalize_schedule_status(visit.status) in ("scheduled", "rescheduled")
                and not visit.deferred_work_order_id and not visit.completion_notes
                and not any(word in source for word in ("return", "combined", "split", "locked", "carryover")))

    from functools import lru_cache, partial
    from src.pmt_planning import limited_workdays
    from src.pmt_schedule_reader import read_query

    calendar = lru_cache(maxsize=None)(partial(limited_workdays,query=partial(read_query,session=session)))

    def date_conflict(visit,person,additional):
        issue = available(person, visit.schedule_date, month_only(visit))
        if issue or month_only(visit):
            return issue
        day = visit.schedule_date
        settings = calendar(visit.schedule_mode,day.replace(day=1),person)
        if settings and day not in settings[1]:
            return "Date excluded by the published calendar"
        return daily.conflict(person, day, visit.schedule_mode, additional)

    @lru_cache(maxsize=None)
    def linked_visits(run_id, mode, source):
        # Resolve approved order scope once per run and report, exactly as on the route.
        history = histories[source]
        if run_id == run.id and source in prior:
            history = [prior[source], *history[1:]]
        rows, _ = schedule_evidence(session, dict(id=run_id, schedule_mode=mode), history)
        return {row["schedule_item_id"]: row for row in rows if "return_link" in row}

    def return_marker(visit):
        return (visit.schedule_source or "").startswith(("PMT combined #", "PMT targeted return #"))

    initial = capacity.copy()
    selected = set(selected)
    withdraw = set(withdraw)
    from src.react_pmt_guards import draft_coverage, availability_check
    available = availability_check(session,start,end,effective=cutoff,hold_pending_dates=True)
    drafts = draft_coverage(session)
    reviewed, changes = [], []
    for (store, cycle), visits in by_store.items():
        own = [v for v in visits if v.employee_id == departing and v.run == run.id]
        earlier_only = not own
        if earlier_only and earlier:
            own = [v for v in visits if v.employee_id == departing and v.schedule_date < run.cycle_start
                   and (v.run_status or "").lower() in ("published","active","current","imported")]
        if not own:
            continue
        old = own[0]
        # Keep the scheduled return visible even when a correction invalidates its
        # approval. Only schedule_evidence can verify the link and its orders.
        if len(own) == 2 and own[1].run == old.run and return_marker(own[1]) and not return_marker(old):
            old = own[1]
        if (old.id in selected or old.id in withdraw) and old.owner in protected:
            raise ValueError(f"Store {old.store_number} has a protected receiving technician. Scan again.")
        number = store_number(old.store_number)
        evidence_cycle = cycle
        if carryover and old.original_schedule_date and (old.schedule_source or "").startswith("PMT targeted return #"):
            evidence_cycle = cycle_for(old.original_schedule_date)
        sources_here = evidence.get((evidence_cycle,number), [])
        if evidence_cycle != cycle and old.run == run.id and old.original_schedule_date < run.cycle_start:
            sources_here = [s for s in sources_here if old.id in prior.get(s[0], {}).get("prior_returns", [])]
        missing_history = not sources_here and evidence_cycle in incomplete_cycles
        source, items, incomplete = sources_here[0] if len(sources_here)==1 else (None,{},True)
        info = summarize(list(items.values()), "Check report coverage" if incomplete else None)
        marked = return_marker(old)
        linked = None
        if carryover and source and directory[number] == 1 and any(map(return_marker, visits)):
            linked = linked_visits(old.run, old.schedule_mode, source).get(old.id)
        other = [v for v in visits if v.id != old.id]
        link = linked["return_link"] if linked else {}
        if marked or linked:
            # A receiving report alone cannot close work from another release.
            items = {o["wo"]:o for o in linked["outstanding"]} if linked else {}
            info = linked or summarize([], "Check linked orders against current evidence")
        month = old.schedule_date.strftime("%Y-%m")
        key = old.owner, month
        limit = targets.get(str(old.owner), run.default_monthly_target or old.target or 10)
        monthly = month_only(old)
        past = not future(old)
        survivor = None
        reason = ""
        if not number or directory[number] != 1 or not old.cycle_start <= old.schedule_date <= old.cycle_end:
            state = "Missing evidence"
            reason = "Unreliable store identity"
        elif (marked or linked) and info["reason"]:
            state, reason = "Missing evidence", info["reason"]
        elif info["progress"] == "Complete":
            state = "Completed"
        elif normalize_schedule_status(old.status) in PMT_COMPLETED_STATUSES:
            state = "Protected"
            reason = ("Visit marked complete but orders remain open" if info["open"] else
                      "Visit marked complete without confirmed order coverage")
        elif linked:
            state = "Protected"
            reason = f"Approved return · Original visit #{link['original']} · Return visit #{link['target']}. Review linked orders before reassignment"
        elif not ordinary(old):
            state = "Protected"
            reason = "Review the visit status, locks and existing order links"
        elif any(holds.get(source, {}).get((store,o["release"],o["wo"])) == "Deferred"
                 for o in items.values() if o["status"] in OPEN):
            state, reason = (("Deferred", "Review deferred orders before moving this visit")
                             if carryover else ("Missing evidence","Hold for review"))
        elif any(o.get("reopened") or (old.store_id, o["release"], o["wo"]) in holds.get(source, {})
                 for o in items.values() if o["status"] in OPEN):
            state = "Missing evidence"
            reason = "Resolve outstanding order review before moving this visit"
        elif (store, cycle) in drafts:
            state, reason = "Possible duplicate", "Review a competing saved route draft"
        elif earlier_only:
            if other:
                state, reason = "Possible duplicate", "Review earlier visits in their original run"
            elif info["open"] and not info["reason"]:
                state, reason = "Earlier unfinished", "Check the original release and later coverage before a return"
            else:
                state, reason = "Missing evidence", info["reason"] or "Check the original run"
        elif other:
            valid = [v for v in other if v.active and v.employee_id != departing and v.employee_id == old.owner
                     and (v.run_status or "").strip().lower() in ("published","active","current","imported")
                     and v.cycle_start <= v.schedule_date <= v.cycle_end and future(v) and ordinary(v)
                     and old.store_active and (old.service_type or "Standard") == "Standard"
                     and employee_role_matches(old.role, "PMT")
                     and not date_conflict(v,v.employee_id,0)
                     and all(period <= v.schedule_date.strftime("%Y-%m") for period in info["releases"])]
            covered = (len(valid) == len(other) == 1 and info["open"] and not info["reason"]
                       and len(info["releases"]) == 1 and ordinary(old))
            state = "Already scheduled" if covered else "Possible duplicate"
            reason = "Keep existing stop" if covered else "Check competing visits before moving work"
            if covered and not past:
                survivor = valid[0]
        elif past:
            state = "Earlier unfinished" if info["open"] and not info["reason"] else "Missing evidence"
            reason = "Review return decision" if state == "Earlier unfinished" else "Past visit without reliable outcome"
        elif missing_history:
            state, reason = "Missing evidence", "Check report row counts before treating this visit as unreleased"
        elif not sources_here and (old.schedule_date <= cutoff or any(
                s['cycle']==cycle and s['date'] >= old.schedule_date for s in options)):
            state = "Missing evidence"
            reason = "Check release coverage"
        elif sources_here and (info["reason"] or not info["open"]):
            state = "Missing evidence"
            reason = info["reason"] or "No applicable work"
        elif (not old.store_active or (old.service_type or "Standard") != "Standard" or not old.receiver_active
              or old.owner == departing or not employee_role_matches(old.role,"PMT")):
            state = "Needs reassignment"
            reason = "Choose an active PMT owner in Areas & Assignments"
        elif any(period > month for period in info["releases"]):
            state = "Conflicting dates"
            reason = "Check status, release and availability"
        elif issue := date_conflict(old,old.owner,1):
            state = "Capacity exceeded" if issue.startswith("Daily limit") else "Conflicting dates"
            reason = issue
        elif capacity[key] >= limit:
            state = "Capacity exceeded"
            reason = f"Monthly target {limit} reached"
        else:
            state = "Ready to schedule"
            reason = "Move existing stop" if items else "Future planning · no released orders"
        unverified = [dict(wo=o["wo"],status=o["status"],source=o["source"],date=o.get("last_seen") or dates.get(o["source"]))
                      for o in sorted(items.values(),key=lambda o:o["wo"])
                      if o["status"] not in OPEN and o["status"] not in (CANCELLED,CLOSED)]
        if not number or directory[number] != 1:
            basis = "Unreliable store identity"
            unverified = []
        elif missing_history:
            basis = "Incomplete report history"
        elif not sources_here:
            basis = "No matching store" if evidence_cycle in cycles else "No report for cycle"
        elif len(sources_here) > 1:
            basis = "Multiple reports"
        elif incomplete:
            basis = "Incomplete report history"
        elif marked and not linked:
            basis = "Unverified visit link"
        elif unverified:
            basis = "Unverified orders"
        else:
            basis = "Matched"
        final_periods = [p for p in info["releases"] if (p,old.run) in finals.get(source,())] if carryover else None
        if linked:
            final_periods = linked["final_periods"]
        record = dict(id=old.id, run=old.run, cycle=cycle, evidence_cycle=evidence_cycle, original=link.get("date") or (old.original_schedule_date or old.schedule_date).isoformat(),
                      original_visit=link.get("original"), return_visit=link.get("target"),
                      earlier=earlier_only, store=old.store_number, technician=old.technician, departing=old.employee_id, replacement=old.replacement,
                      owner=old.owner, receiver_protected=old.owner in protected, team=old.team_id,
                      date=old.schedule_date.isoformat(), stop=old.sequence_number,
                      month=month, month_only=monthly, state=state, reason=reason, source=source, open=info["open"] if items or linked else None,
                      linked_report=linked.get("linked_report") if linked else None,
                      coverage=basis, source_date=dates.get(source), matching_sources=[s[0] for s in sources_here],
                      final_periods=final_periods, unverified=unverified,
                      orders=sorted(o["wo"] for o in items.values() if o["status"] in OPEN),
                      other=[f"Run #{v.run} · Visit #{v.id} · {v.technician} · {str(v.schedule_date)[:7] if month_only(v) else v.schedule_date} · {v.status}" for v in other],
                      survivor=survivor.id if survivor else None, releases=info["releases"],
                      before=capacity[key], target=limit)
        if old.id in withdraw and survivor:
            record.update(action="Withdraw duplicate", retained_date=survivor.schedule_date.isoformat(),
                          retained_month_only=month_only(survivor), proposed_stop=survivor.sequence_number,
                          receiving_run=survivor.run, receiving_visit=survivor.id,
                          receiving_status=survivor.run_status.strip().lower())
            changes.append(record)
        if old.id in selected and state == "Ready to schedule":
            if not monthly:
                daily.add(old.owner, old.schedule_date, old.schedule_mode)
            capacity[key] += 1
            last[key] += 1
            record.update(action="Move visit", proposed_stop=last[key], after=capacity[key],
                          receiving_run=run.id, receiving_visit=old.id, receiving_status="published")
            changes.append(record)
        reviewed.append(record)
    if len(changes) != len(selected) + len(withdraw):
        missing = selected.union(withdraw).difference(row["id"] for row in changes)
        if explain_capacity and missing and missing <= selected:
            blocked = [r for r in reviewed if r["id"] in missing and r["state"] == "Capacity exceeded"]
            if len(blocked) == len(missing):
                # No signature for a partial selection. The manager must preview a revised set.
                return dict(blocked=blocked, fits=changes)
        reasons = [f"Store {r['store']} · {r['reason'] or r['state']}" for r in reviewed if r["id"] in missing]
        raise ValueError("The selected visits no longer fit or need review. Scan again. " + " | ".join(reasons[:8]))
    if selected:
        # An unselected stop may have been scanned before the last slot was taken.
        by_id = {visit.id: visit for visit in stops}
        for row in reviewed:
            if row["state"] != "Ready to schedule" or row["id"] in selected:
                continue
            load = capacity[row["owner"], row["month"]]
            issue = date_conflict(by_id[row["id"]], row["owner"], 1)
            if issue or load >= row["target"]:
                row.update(state="Capacity exceeded", before=load,
                           reason=issue or f"Monthly target {row['target']} reached")
    for row in reviewed:
        if row["receiver_protected"] and row["state"] == "Ready to schedule":
            row.update(state="Protected", ready_reason=row["reason"],
                       reason="Receiving technician protected in this review · " + row["reason"])
    # A retained stop can belong to a different month and published plan.
    retained_runs = {c["receiving_run"] for c in changes if c["survivor"]}
    if retained_runs:
        limits = {r.id: (published_targets(r.notes), r.default_monthly_target) for r in session.execute(text("""
            select id, notes, default_monthly_target from pmt_schedule_runs where id=any(:ids)
        """), {"ids": sorted(retained_runs)})}
        for change in changes:
            if change["survivor"]:
                key = change["owner"], change["retained_date"][:7]
                overrides, default = limits[change["receiving_run"]]
                change.update(before=initial[key], after=capacity[key], target=overrides.get(str(key[0]), default))
    impact = route_impact(run, by_store, changes, departing, staff, initial, targets) if changes else []
    untouched = sorted(name for person,name in staff.items() if person not in {r["employee"] for r in impact})
    survivors = {c["survivor"] for c in changes}
    reviewed_cycles = {r["evidence_cycle"] for r in reviewed}
    coverage = [s for s in coverage if s["cycle"] in reviewed_cycles]
    signature = sha256(json.dumps([session.scalar(text("select current_schema()")), run.id, departing, effective, earlier, protected, backlog, reviewed, coverage, impact, untouched, [s["id"] for s in options],
                                   [(r.id, r.updated_at, r.run_version) for r in stops if r.run == run.id or r.id in survivors]],
                                  default=str,sort_keys=True).encode()).hexdigest()
    return dict(rows=reviewed, changes=changes, signature=signature,backlog=backlog,coverage=coverage,
                impact=impact, untouched=untouched)


def departure_workbook(review, effective):
    import pandas as pd
    from src.pmt_reconciliation import comparison_workbook

    def visit(day, monthly):
        return day[:7] + " · Month only" if monthly else day

    changes = []
    visits = []
    orders = []
    unverified = []
    for row in review["rows"]:
        common = {"Preview effective": str(effective), "Run": row["run"], "Visit": row["id"],
                  "Store": row["store"], "From": row["technician"],
                  "Scheduled": visit(row["date"], row["month_only"]), "Old stop": row["stop"]}
        evidence = {"Release": ", ".join(row["releases"]), "Open orders": ", ".join(row["orders"]),
                    "Coverage": row["coverage"], "Reports": ", ".join(map(str, row["matching_sources"])),
                    "As of": row["source_date"], "Linked report": (row["linked_report"] or {}).get("id"),
                    "Final periods": "Unavailable" if row["final_periods"] is None else
                    ", ".join(row["final_periods"]) or ("Provisional" if row["source"] else None)}
        visits.append({**common, "Original date": visit(row["original"], row["month_only"]),
                       "Current owner": row["replacement"], "Receiver protected": "Yes" if row["receiver_protected"] else "No",
                       "Decision": row["state"], "Reason": row["reason"],
                       "Action": row.get("action", "Unchanged"), **evidence})
        for number in row["orders"]:
            orders.append({"Run": row["run"], "Visit": row["id"], "Store": row["store"], "Order": number})
        for order in row["unverified"]:
            unverified.append({"Run": row["run"], "Visit": row["id"], "Store": row["store"],
                               "Order": order["wo"], "Status": order["status"],
                               "Last seen": order["date"], "Report": order["source"]})
        if row.get("action"):
            changes.append({**common, "Action": row["action"], "To": row["replacement"],
                            "Receiving run": row["receiving_run"], "Receiving visit": row["receiving_visit"],
                            "Receiving date": visit(row["retained_date"], row["retained_month_only"])
                            if row["survivor"] else common["Scheduled"],
                            "New stop": row["proposed_stop"], "Receiver before": row["before"],
                            "Receiver after": row["after"], "Monthly target": row["target"], **evidence})

    impact = pd.DataFrame(review["impact"]).rename(columns={
        "employee": "Employee ID", "technician": "Technician", "month": "Month",
        "before": "Run before", "after": "Run after", "all_before": "All PMT before",
        "all_after": "All PMT after", "target": "Monthly target", "prior_miles": "Straight-line miles before",
        "miles": "Straight-line miles after", "change": "Change in miles"})
    return comparison_workbook({
        "Compare Old vs New": pd.DataFrame(changes),
        "Monthly impact": impact.astype(object).where(impact.notna(), "Unavailable"),
        "All reviewed visits": pd.DataFrame(visits),
        "Open orders": pd.DataFrame(orders, columns=["Run", "Visit", "Store", "Order"]),
        **({"Unverified orders": pd.DataFrame(unverified)} if unverified else {}),
        "Untouched technicians": pd.DataFrame({"Technician": review["untouched"]}),
    })


def apply_departure(session, run, review, actor, effective):
    changes = review["changes"]
    ids = [row["id"] for row in changes]
    track_schedule_changes(session, "Reassign remaining PMT work", pmt_run=[run.id])
    copies = {}
    snapshots = create_pmt_reconciliation_snapshots(session, ids, f"Effective {effective}", actor=actor,
                                                     selected_copies=copies)
    session.flush()
    if snapshots != 1 or set(copies) != set(ids):
        raise ValueError("Could not preserve the published schedule. No changes were saved.")
    snapshot = {"run": copies[ids[0]].pmt_schedule_run_id, "visits": {key: item.id for key, item in copies.items()}}
    items = {item.id:item for item in session.scalars(select(ScheduleItem).where(ScheduleItem.id.in_(ids)))}
    withdrawn = 0
    for row in changes:
        item = items[row["id"]]
        if row["action"] == "Withdraw duplicate":
            item.status = "Superseded"
            withdrawn += 1
            action = "PMT duplicate withdrawn"
        else:
            item.employee_id = row["owner"]
            item.team_id = row["team"]
            item.sequence_number = row["proposed_stop"]
            action = "PMT remaining work reassigned"
        session.add(AuditLog(action_type=action, table_name="schedule_items", record_id=item.id,
            description=json.dumps(dict(actor=actor, effective=str(effective), run=run.id, decision=row,
                                        snapshot_run=snapshot["run"], snapshot_visit=snapshot["visits"][item.id]))))
    session.flush()
    return {"moved": len(ids) - withdrawn, "withdrawn": withdrawn, "run": run.id, "snapshot": snapshot}
