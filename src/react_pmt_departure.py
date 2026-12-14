"""Review the departing technician's published PMT obligations without rebuilding other routes."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json

from sqlalchemy import select, text

from src.models import AuditLog, ScheduleItem
from src.equipment_reporting import OPEN, store_number
from src.pmt_evidence import group_sources, release_evidence, sources, summarize, cycle_for
from src.pmt_schedule_reader import normalize_schedule_status, PMT_CANCELED_STATUSES, PMT_COMPLETED_STATUSES
from src.pmt_schedule_writes import create_pmt_reconciliation_snapshots, published_targets
from src.react_undo import track_schedule_changes
from src.territory_assignments import employee_role_matches


def departure_review(session, run, departing, effective, selected):
    year = run.cycle_start.year
    start, end = date(year, 1, 1), date(run.cycle_end.year, 12, 31)
    stops = session.execute(text("""
        select i.id, i.employee_id, i.store_id, i.schedule_date, i.sequence_number, i.status,
               i.pmt_schedule_run_id as run, r.status as run_status, r.run_name, r.schedule_mode,
               s.store_number, s.active as store_active, s.service_type, s.assigned_pmt_employee_id as owner,
               s.assigned_pmt_team_id as team_id, e.full_name as technician, e.active, a.full_name as replacement,
               a.active as receiver_active, a.role, a.monthly_pmt_store_target as target,
               i.updated_at, i.planned_start_time, i.planned_end_time
        from schedule_items i left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
        left join stores s on s.id=i.store_id left join employees e on e.id=i.employee_id
        left join employees a on a.id=s.assigned_pmt_employee_id
        where i.work_type='PMT' and i.schedule_date between :start and :end
        and lower(trim(coalesce(r.status,''))) not in
        ('archived','historical','snapshot','deleted','superseded','voided','canceled','cancelled')
        order by i.schedule_date, i.sequence_number, i.id
    """), {"start": start, "end": end}).mappings().all()
    by_store = defaultdict(list)
    capacity, last = Counter(), Counter()
    staff = {}
    for row in stops:
        if normalize_schedule_status(row.status) in PMT_CANCELED_STATUSES:
            continue
        if row.run == run.id and row.employee_id:
            staff[row.employee_id] = row.technician
        by_store[row.store_id, cycle_for(row.schedule_date)].append(row)
        key = row.employee_id, row.schedule_date.strftime("%Y-%m")
        if (row.run_status or "").lower() != "draft":
            capacity[key] += 1
            if row.run == run.id:
                last[key] = max(last[key], row.sequence_number or 0)
    if departing not in staff:
        raise ValueError("Choose a technician with visits in this run.")
    directory = Counter(store_number(n) for n in session.scalars(text("select store_number from stores")))
    options = sources(session, {"cycle_start":start, "cycle_end":end})
    evidence = defaultdict(list)
    for history in group_sources(options):
        orders, incomplete = release_evidence(session, history)
        for number, items in orders.items():
            evidence[history[0]["cycle"], number].append((history[0]["id"], items, incomplete))
    targets = published_targets(run.notes)
    unavailable = defaultdict(list)
    for employee, first, final in session.execute(text("""
        select employee_id, event_date, coalesce(end_date,event_date) from calloff_pto
        where lower(trim(coalesce(status,''))) not in ('denied','cancelled','canceled')
          and event_date <= :end and coalesce(end_date,event_date) >= :start
    """), {"start":start,"end":end}):
        unavailable[employee].append((first,final))
    selected = set(selected)
    reviewed, changes = [], []
    for (store, cycle), visits in by_store.items():
        own = [v for v in visits if v.employee_id == departing and v.run == run.id]
        if not own:
            continue
        old = own[0]
        number = store_number(old.store_number)
        other = [v for v in visits if v.id != old.id]
        sources_here = evidence.get((cycle,number), [])
        source, items, incomplete = sources_here[0] if len(sources_here)==1 else (None,{},True)
        info = summarize(list(items.values()), "Check report coverage" if incomplete else None)
        month = old.schedule_date.strftime("%Y-%m")
        key = old.owner, month
        limit = targets.get(str(old.owner), run.default_monthly_target or old.target or 10)
        monthly = old.schedule_mode == "Monthly store list only"
        past = month < effective.strftime("%Y-%m") if monthly else old.schedule_date < effective
        reason = ""
        if not number or directory[number] != 1 or not run.cycle_start <= old.schedule_date <= run.cycle_end:
            state = "Missing evidence"
            reason = "Unreliable store identity"
        elif info["progress"] == "Complete" or normalize_schedule_status(old.status) in PMT_COMPLETED_STATUSES:
            state = "Completed"
        elif other:
            valid = [v for v in other if v.active and v.employee_id != departing and v.employee_id == old.owner
                     and (v.run_status or "").lower() in ("published","active","current","imported")
                     and v.schedule_date >= effective and normalize_schedule_status(v.status) in ("scheduled","rescheduled")]
            state = "Already scheduled" if len(valid)==len(other)==1 and info["open"] and not info["reason"] else "Possible duplicate"
            reason = "Keep existing stop" if state == "Already scheduled" else "Check competing visits before moving work"
        elif past or old.schedule_date < date.today() and not monthly:
            state = "Earlier unfinished" if info["open"] and not info["reason"] else "Missing evidence"
            reason = "Review return decision" if state == "Earlier unfinished" else "Past visit without reliable outcome"
        elif not sources_here and old.schedule_date <= max(effective, date.today()):
            state = "Missing evidence"
            reason = "Check release coverage"
        elif sources_here and (info["reason"] or not info["open"]):
            state = "Missing evidence"
            reason = info["reason"] or "No applicable work"
        elif (not old.store_active or (old.service_type or "Standard") != "Standard" or not old.receiver_active
              or old.owner == departing or not employee_role_matches(old.role,"PMT")):
            state = "Needs reassignment"
            reason = "Choose an active PMT owner in Areas & Assignments"
        elif (normalize_schedule_status(old.status) not in ("scheduled","rescheduled") or
              any(period > month for period in info["releases"]) or
              (not monthly and any(first <= old.schedule_date <= final for first,final in unavailable[old.owner]))):
            state = "Conflicting dates"
            reason = "Check status, release and availability"
        elif capacity[key] >= limit:
            state = "Capacity exceeded"
            reason = f"Monthly target {limit} reached"
        else:
            state = "Ready to schedule"
            reason = "Move existing stop" if items else "Future planning · no released orders"
        record = dict(id=old.id, store=old.store_number, technician=old.technician, replacement=old.replacement,
                      owner=old.owner, team=old.team_id, date=old.schedule_date.isoformat(), stop=old.sequence_number,
                      month=month, state=state, reason=reason, source=source, open=info["open"] if items else None,
                      orders=sorted(o["wo"] for o in items.values() if o["status"] in OPEN),
                      other=[f"Run #{v.run} · {v.technician} · {v.schedule_date} · {v.status}" for v in other],
                      before=capacity[key], target=limit)
        if old.id in selected and state == "Ready to schedule":
            capacity[key] += 1
            last[key] += 1
            record.update(proposed_stop=last[key], after=capacity[key])
            changes.append(record)
        reviewed.append(record)
    if len(changes) != len(selected):
        raise ValueError("The selected visits no longer fit or need review. Scan again.")
    signature = sha256(json.dumps([run.id, departing, effective, reviewed, [s["id"] for s in options],
                                   [r.updated_at for r in stops if r.run == run.id]],
                                  default=str,sort_keys=True).encode()).hexdigest()
    return dict(rows=reviewed, changes=changes, signature=signature)


def apply_departure(session, run, review, actor, effective):
    changes = review["changes"]
    ids = [row["id"] for row in changes]
    track_schedule_changes(session, "Reassign remaining PMT work", pmt_run=[run.id])
    create_pmt_reconciliation_snapshots(session, ids, f"Effective {effective}", actor=actor)
    items = {item.id:item for item in session.scalars(select(ScheduleItem).where(ScheduleItem.id.in_(ids)))}
    for row in changes:
        item = items[row["id"]]
        item.employee_id = row["owner"]
        item.team_id = row["team"]
        item.sequence_number = row["proposed_stop"]
        session.add(AuditLog(action_type="PMT remaining work reassigned",table_name="schedule_items",record_id=item.id,
            description=json.dumps(dict(actor=actor, effective=str(effective), run=run.id, decision=row))))
    session.flush()
    return {"moved":len(ids), "run":run.id}

