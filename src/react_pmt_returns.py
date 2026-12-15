"""Preview and confirm order-specific PMT revisions."""
from datetime import date
from hashlib import sha256
import json

from sqlalchemy import text

from src.models import AuditLog, PMTScheduleRun, ScheduleItem
from src.pmt_schedule_reader import (PMT_CANCELED_STATUSES, PMT_CURRENT_ITEMS_SQL, month_only_visit,
                                     normalize_schedule_status, pmt_inactive_source, revised_visit_source)
from src.pmt_schedule_writes import create_pmt_reconciliation_snapshots, published_targets
from src.react_territories import TerritoryConflict
from src.react_undo import track_schedule_changes
from src.territory_assignments import employee_role_matches


def revision(session, review, data, actor):
    store = data.get("store")
    row = next((r for r in review["rows"] if r["store_id"] == store), None)
    correction = data.get("correction")
    if (type(store) is not int or not row or review["warnings"] or not review["final"]
            or review["revision"] != data.get("revision") or correction != row["correction"]
            or not correction and (row["stale"] or row["decision"] not in ("Approved carryover", "Add to existing visit")
                                   or row["category"] != "Scheduled but unfinished" or not row["orders"])):
        raise TerritoryConflict("Refresh the final report and approve current outstanding orders first.")
    source_run = session.get(PMTScheduleRun, review["run"])
    details = row["previous"]
    original = session.get(ScheduleItem, row["visit"])
    if (not original or original.deferred_work_order_id or any(label in (original.schedule_source or "").lower()
            for label in ("locked", "return", "combined", "split"))):
        raise TerritoryConflict("Check the original visit and its protections.")
    target = session.get(ScheduleItem, details["target"]) if details.get("target") else None
    if correction:
        reason = data.get("reason")
        if not isinstance(reason,str) or not 1 <= len(reason.strip()) <= 1000:
            raise ValueError("Enter the reason for this correction.")
        applied = details["applied"]
        if (not target or target.completion_notes or target.deferred_work_order_id or target.rain_delay
                or target.schedule_id != applied["schedule"] or target.sequence_number != applied["stop"]
                or target.team_id != applied["team"] or original.employee_id != applied["original_employee"]
                or target.rescheduled_from_item_id != (None if applied["existing"] else original.id)
                or target.schedule_source != details["marker"]):
            raise TerritoryConflict("Check the revised visit and its protections.")
        details = dict(details, final=review["final_id"], reason=reason.strip(), prior_review=row["last"])
    destination = target.pmt_schedule_run_id if target else data.get("destination",source_run.id)
    if type(destination) is not int or destination not in {r["id"] for r in review["destinations"]}:
        raise TerritoryConflict("Choose a published destination covering the return period.")
    run = session.get(PMTScheduleRun,destination)
    if not run or run.status.strip().lower() != "published":
        raise TerritoryConflict("Choose a current published destination schedule.")
    source = details.get("prior_source") if correction else target.schedule_source if target else None
    monthly = month_only_visit(run.schedule_mode, source)
    match = details.get("next_match")
    if match and not correction:
        if (not target or row["next_match"] != match or target.id != match["id"]
                or target.store_id != store or data.get("carry_forward") is not True):
            raise TerritoryConflict("Review both releases before combining these orders.")
        day = target.schedule_date
    elif correction or row["decision"] == "Add to existing visit":
        if (not target or len(row["visits"]) != 1 or not row["visits"][0]["available"]
                or row["visits"][0]["id"] != target.id or target.store_id != store):
            raise TerritoryConflict("Choose an eligible existing visit in a published schedule.")
        day = target.schedule_date
    else:
        if row["visits"]:
            raise TerritoryConflict("Check existing visits before scheduling a return.")
        try:
            day = date.fromisoformat(str(data.get("month",""))+"-01" if monthly else str(data.get("date","")))
        except ValueError:
            raise ValueError("Choose the return month or workday for this schedule.") from None
    cutoff = max(review["source"]["date"], original.schedule_date)
    unit = (lambda d:d.replace(day=1)) if monthly else (lambda d:d)
    if (unit(day) <= unit(cutoff) or unit(day) < unit(date.today()) or not run.cycle_start <= day <= run.cycle_end):
        raise TerritoryConflict("Use a remaining period of this run after the report cutoff.")
    if correction in ("Withdraw return","Remove order link"):
        return resolve_closed(session, review, row, target, run, details, data, actor)
    owner = session.execute(text("""
        select e.id, e.full_name, e.role, s.assigned_pmt_team_id as team, e.monthly_pmt_store_target as capacity
        from stores s join employees e on e.id=s.assigned_pmt_employee_id
        where s.id=:store and e.active and s.active and coalesce(s.service_type,'Standard')='Standard'
    """), {"store":store}).mappings().first()
    if not owner or not employee_role_matches(owner.role, "PMT"):
        raise TerritoryConflict("Assign an eligible active PMT before revising the route.")
    if target and (target.employee_id != owner.id or target.deferred_work_order_id or target.completion_notes
                   or not correction and (target.rescheduled_from_item_id or any(word in (target.schedule_source or "").lower()
                       for word in ("locked","return","split","carryover","combined")))):
        raise TerritoryConflict("Check target ownership, prior links and visit protections.")
    from src.react_pmt_guards import availability_check, bounds, draft_coverage, cycle_for
    carry_forward = day > review["release_end"]
    start = bounds(original.schedule_date)[0]
    end = bounds(day)[1]
    issue = availability_check(session, start, end, effective=date.today())(owner.id, day, monthly)
    if issue:
        raise TerritoryConflict(issue)
    if carry_forward:
        if row["next_cycle_visits"] and not match and not correction:
            raise TerritoryConflict("Review the next cycle visits before scheduling another return.")
        destination_info = next(d for d in review["destinations"] if d["id"] == run.id)
        if (day > destination_info["end"] or target and not correction and not match
                or not correction and data.get("carry_forward") is not True):
            raise TerritoryConflict("Explicitly review the separate return in the following release cycle.")
    drafts = draft_coverage(session)
    if (store,cycle_for(day)) in drafts or (store,cycle_for(original.schedule_date)) in drafts:
        raise TerritoryConflict("Review a competing saved route draft.")
    visits = session.execute(text(f"""
        select i.id, i.store_id, i.employee_id, i.sequence_number, i.pmt_schedule_run_id as run,
               i.schedule_date, i.status, i.schedule_source, r.status as state, r.schedule_mode
        from {PMT_CURRENT_ITEMS_SQL} i left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
        where i.work_type='PMT' and (i.store_id=:store or i.employee_id=:owner)
          and i.schedule_date between :start and :end
          and lower(trim(coalesce(r.status,''))) not in
            ('deleted','historical','archived','superseded','snapshot','void','voided','canceled','cancelled')
        order by i.id
    """), dict(store=store,owner=owner.id,start=start,end=end)).mappings()
    month = []
    for item in visits:
        if pmt_inactive_source(item.schedule_source) or normalize_schedule_status(item.status) in PMT_CANCELED_STATUSES:
            continue
        if item.store_id == store and item.id not in (original.id, target.id if target else None):
            raise TerritoryConflict("Another visit or draft needs review before this revision.")
        if (item.employee_id == owner.id and item.schedule_date.month == day.month
                and item.schedule_date.year == day.year and (item.state or "").lower() != "draft"):
            month.append(item)
    capacity = published_targets(run.notes).get(str(owner.id), run.default_monthly_target or owner.capacity or 10)
    if len(month) + int(not target) > capacity:
        raise TerritoryConflict("This month exceeds the receiver's PMT target.")
    if not monthly:
        from functools import partial
        from src.pmt_planning import limited_workdays, workdays
        from src.pmt_schedule_reader import read_query
        query = partial(read_query,session=session)
        first = day.replace(day=1)
        calendar = limited_workdays(run.schedule_mode,first,owner.id,query=query)
        dates = calendar[1] if calendar else workdays(first,True,True,owner.id,True,query=query)
        if day not in dates:
            raise TerritoryConflict("Choose an available PMT workday without another service assignment.")
        from src.react_pmt_guards import DailyStops
        daily = DailyStops()
        for item in month:
            if item.schedule_date == day and not month_only_visit(item.schedule_mode, item.schedule_source):
                daily.add(owner.id, day, item.schedule_mode)
        if issue := daily.conflict(owner.id, day, run.schedule_mode, int(not target)):
            raise TerritoryConflict(issue)
        if not target and any(i.run==run.id and i.schedule_date>day for i in month):
            raise TerritoryConflict("Choose a date after the last planned stop to preserve route order.")
    if correction:
        details.update(orders=row["orders"], owner=row["owner"], technician=row["technician"])
    sequence = target.sequence_number if target else 1 + max(
        (i.sequence_number or 0 for i in month if i.run == run.id), default=0)
    anchor = target or original
    if not target and run.id != source_run.id:
        anchors = session.execute(text("""
            select min(i.id), i.schedule_id
            from schedule_items i join schedules s on s.id=i.schedule_id
            where i.work_type='PMT' and i.pmt_schedule_run_id=:run
              and lower(trim(s.status))='published' and :day between s.start_date and s.end_date
              and lower(trim(i.status)) in ('scheduled','completed','rescheduled')
            group by i.schedule_id
        """),dict(run=run.id,day=day)).all()
        if len(anchors)!=1:
            raise TerritoryConflict("Choose a destination with one active published schedule for this date.")
        anchor = session.get(ScheduleItem,anchors[0][0])
    proposal = dict(run=run.id, schedule=anchor.schedule_id, mode=run.schedule_mode, source_run=source_run.id, monthly=monthly, original=original.id,
                    original_employee=original.employee_id, store=row["store"], orders=row["orders"],
                    employee=owner.id, technician=owner.full_name, team=owner.team, date=day.isoformat(),
                    before=len(month), after=len(month)+int(not target), limit=capacity, stop=sequence,
                    existing=applied["existing"] if correction else target.id if target else None, decision=row["last"], reason=details["reason"])
    if carry_forward:
        proposal["prior_release"] = review["period"]
    if match:
        proposal.update(retained=match["retained"], receiving_snapshot=match["snapshot"])
    elif proposal["existing"]:
        proposal["retained"] = row["visits"][0].get("retained", [])
    signature = sha256(json.dumps([review["revision"], proposal, [dict(i) for i in month]],
                                  default=str,sort_keys=True).encode()).hexdigest()
    if data.get("confirm") is not True:
        return dict(proposal=proposal, signature=signature)
    if data.get("signature") != signature:
        raise TerritoryConflict("The proposed revision changed. Preview it again.")
    track_schedule_changes(session, "Revise PMT outstanding orders", pmt_run=[run.id])
    count = create_pmt_reconciliation_snapshots(session, [anchor.id],
                                                details["reason"], purpose="PMT return", actor=actor)
    if count != 1:
        raise TerritoryConflict("Could not preserve the destination schedule. Refresh the review.")
    action = "Combine" if proposal["existing"] else "Return"
    marker = f"PMT {'combined' if proposal['existing'] else 'targeted return'} #{row['last']}"
    marker = revised_visit_source(source, marker)
    if target and not correction:
        details = dict(details, prior_source=target.schedule_source)
    if target:
        target.schedule_source = marker
    else:
        target = ScheduleItem(schedule_id=anchor.schedule_id, schedule_date=day, sequence_number=sequence,
            store_id=store, employee_id=owner.id, team_id=owner.team, work_type="PMT", schedule_source=marker,
            pmt_schedule_run_id=run.id, cycle_label=anchor.cycle_label, status="Scheduled",
            original_schedule_date=original.schedule_date, rescheduled_from_item_id=original.id)
        session.add(target)
    session.flush()
    applied = dict(details, target=target.id, applied=proposal, marker=marker)
    session.execute(text("""
        insert into pmt_equipment_review(release_month,snapshot_id,run_id,store_id,action,details,actor)
        values (:month,:snapshot,:run,:store,:action,cast(:details as jsonb),:actor)
    """), dict(month=review["period"]+"-01", snapshot=review["source"]["id"],run=source_run.id, store=store,
               action=action,details=json.dumps(applied),actor=actor))
    session.add(AuditLog(action_type="PMT outstanding orders linked", table_name="schedule_items",record_id=target.id,
                         description=json.dumps(dict(actor=actor, **proposal))))
    return dict(saved=True, target=target.id)


def resolve_closed(session, review, row, target, run, details, data, actor):
    """Retire only the reviewed link. An existing visit retains its original purpose."""
    withdraw = row["correction"] == "Withdraw return"
    proposal = dict(run=run.id, source_run=review["run"], store=row["store"], target=target.id,
                    date=target.schedule_date.isoformat(), technician=details["applied"]["technician"],
                    stop=target.sequence_number, orders=details["orders"], reason=details["reason"],
                    monthly=details["applied"]["monthly"], correction=row["correction"], snapshot=review["source"]["id"],
                    retained=[] if withdraw else row["visits"][0].get("retained",[]))
    signature = sha256(json.dumps([review["revision"], proposal, str(target.updated_at), str(run.updated_at)],
                                  sort_keys=True).encode()).hexdigest()
    if data.get("confirm") is not True:
        return dict(proposal=proposal, signature=signature)
    if data.get("signature") != signature:
        raise TerritoryConflict("The correction changed. Preview it again.")
    track_schedule_changes(session, "Resolve corrected PMT orders", pmt_run=[run.id])
    if create_pmt_reconciliation_snapshots(session,[target.id],details["reason"],purpose="PMT correction",actor=actor) != 1:
        raise TerritoryConflict("Could not preserve the destination schedule.")
    if withdraw:
        target.status = "Superseded"
    else:
        target.schedule_source = details["prior_source"]
    session.execute(text("""
        insert into pmt_equipment_review(release_month,snapshot_id,run_id,store_id,action,details,actor)
        values (:month,:snapshot,:run,:store,:action,cast(:details as jsonb),:actor)
    """),dict(month=review["period"]+"-01",snapshot=review["source"]["id"],run=review["run"],
              store=row["store_id"],action="Return" if withdraw else "Combine",
              details=json.dumps(dict(details,resolved=row["correction"],
                                     applied=dict(details["applied"], retained=proposal["retained"]))),actor=actor))
    session.add(AuditLog(action_type="PMT return corrected",table_name="schedule_items",record_id=target.id,
                         description=json.dumps(dict(actor=actor,**proposal))))
    return dict(saved=True,target=target.id)
