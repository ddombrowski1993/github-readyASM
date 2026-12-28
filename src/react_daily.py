"""Small read-only summaries for the selected workspace. Caller checks directory access."""
from collections import Counter
from datetime import date

from sqlalchemy import inspect, text

from src import equipment_reporting as metrics, personal_schema, react_workflows
from src.schedule_views import CURRENT_SCHEDULE

# Include shared team work separately. A teammate's own route is not a direct assignment.
EMPLOYEE_WORK = """(si.employee_id=:id or
    (si.employee_id is null and si.team_id=(select team_id from employees where id=:id)))"""
UPCOMING = """si.status in ('Scheduled','Rescheduled','In Progress','Needs Rescheduled','Delayed')"""


def impact(session, employee, start, end):
    rows = session.execute(text(f"""
        select si.schedule_date,si.work_type,si.employee_id is null as shared,count(*) as stops
        from schedule_items si
        where {EMPLOYEE_WORK} and {UPCOMING} and si.schedule_date between :start and :end
        {CURRENT_SCHEDULE}
        group by 1,2,3 order by 1,2,3
    """), dict(id=employee, start=start, end=end)).mappings()
    return [dict(row) for row in rows]


def equipment(session, stores):
    """Match normalized store numbers only when they identify one inventory row."""
    if not inspect(session.connection()).has_table("equipment_reporting_work_orders"):
        return None
    snapshots = react_workflows.reporting_snapshots(session)
    if not snapshots:
        return None
    snapshot = snapshots[0]
    keys = {row["store_id"]: metrics.store_number(row["store_number"]) for row in stores}
    frequency = Counter(metrics.store_number(n) for n in session.scalars(text("select store_number from stores")))
    counts = dict(session.execute(text("""
        select store,count(*) from equipment_reporting_work_orders where snapshot_id=:snapshot
        and status in (:accepted,:wip) group by store
    """), dict(snapshot=snapshot["id"], accepted=metrics.ACCEPTED, wip=metrics.WIP)).all())
    return dict(day=snapshot["date"], counts={i: counts.get(key, 0) for i, key in keys.items()
                                             if key and frequency[key] == 1})


def summary(session, schema, owner, modules, identifier, *, store):
    args = dict(id=identifier, owner=owner, today=date.today())
    result = {}
    if modules.get("View Schedule"):
        condition = "si.store_id=:id" if store else EMPLOYEE_WORK
        row = session.execute(text(f"""
            select min(schedule_date) filter (where {UPCOMING} and schedule_date>=:today) as upcoming,
                   max(schedule_date) filter (where si.status='Completed' and schedule_date<=:today) as completed,
                   count(*) filter (where {UPCOMING} and schedule_date=:today) as today
            from schedule_items si where {condition} {CURRENT_SCHEDULE}
        """), args).mappings().one()
        result["schedule"] = dict(row)
    if modules.get("Follow-Ups"):
        field = "store_id" if store else "assigned_employee_id"
        result["followups"] = session.scalar(text(f"""
            select count(*) from followups where {field}=:id and status not in ('Completed','Cancelled')
        """), args)
    if not store:
        if modules.get("Stores"):
            result["assignments"] = session.scalar(text("""
                select count(*) from stores where active and
                (:id in (assigned_pmt_employee_id, assigned_brand_employee_id, assigned_calibration_employee_id)
                 or (select team_id from employees where id=:id) in
                 (assigned_pmt_team_id, assigned_brand_team_id, assigned_calibration_team_id))
            """), args)
        if modules.get("Call-Off & PTO"):
            from src.react_attendance import countable_attendance_events, events
            result["off"] = not countable_attendance_events(events(
                session, args["today"], args["today"], identifier)).empty
        return result
    result["files"] = session.scalar(text("""
        select count(*) from uploaded_files where related_table='stores' and related_id=:id
    """), args)
    if modules.get("Site Visits"):
        result["last_visit"] = session.scalar(text("""
            select max(visit_date) from site_visits where status='Completed' and store_id=:id
        """), args)
        if personal_schema.ready(session, schema):
            result["mine"] = session.scalar(text("""
                select max(v.visit_date) from site_visits v join personal_checkins c on c.visit_id=v.id
                where c.owner_id=:owner and v.store_id=:id and v.status='Completed'
            """), args)
    if modules.get("Landscaping") and inspect(session.connection()).has_table("store_landscaping_assignments"):
        result["vendor"] = session.scalar(text("""
            select v.vendor_name from store_landscaping_assignments a join landscaping_vendors v
              on v.id=a.landscaping_vendor_id where a.store_id=:id and a.active and v.active
        """), args)
    if modules.get("equipment"):
        number = session.scalar(text("select store_number from stores where id=:id"), args)
        info = equipment(session, [dict(store_id=identifier, store_number=number)])
        if info and identifier in info["counts"]:
            result["equipment"] = dict(day=info["day"], orders=info["counts"][identifier])
    return result


def trip_choices(session, owner, modules):
    """Extra selection filters are loaded only when the planner opens the finder."""
    rows = session.execute(text("""
        with mine as (
            select v.store_id, max(v.visit_date) as last_visit
            from personal_checkins c join site_visits v on v.id=c.visit_id
            where c.owner_id=:owner and v.status='Completed' group by v.store_id
        ), planned as (
            select distinct store_id from site_visits where status in ('Planned','In Progress')
        )
        select s.id as store_id, s.market, s.district, s.area, mine.last_visit,
               planned.store_id is not null as planned, s.store_number
        from stores s left join mine on mine.store_id=s.id left join planned on planned.store_id=s.id
        where s.active
    """), {"owner": owner}).mappings()
    stores = [dict(row) for row in rows]
    equipment_info = equipment(session, stores) if modules.get("equipment") else None
    if modules.get("Follow-Ups"):
        pending = set(session.scalars(text("""
            select distinct store_id from followups where status not in ('Completed','Cancelled')
        """)))
        for row in stores:
            row["followup"] = row["store_id"] in pending
    return dict(stores=stores, equipment=equipment_info)
