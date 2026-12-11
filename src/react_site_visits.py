"""Workspace-scoped Site Visit planning and completion."""
from datetime import date

from sqlalchemy import select, text

from src.models import AuditLog, SiteVisit, Store
from src.react_territories import TerritoryConflict
from src.site_visit_planning import plan_visit_dates

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
VISIT_TYPES = ("Site Visit", "Lot Striping", "Landscaping Audit", "Equipment Audit", "Full Store Audit", "Other")
STATUSES = ("Completed", "In Progress", "Needs Follow-Up", "Cancelled")
CONDITIONS = ("Not Checked", "Good", "Needs Attention", "Critical")
CHECKLIST = {"lot_striping": CONDITIONS, "landscaping": CONDITIONS, "equipment_audit": CONDITIONS,
             "pest_issues": ("Not Checked", "No Issue", "Issue Found", "Critical"),
             "fire_extinguishers": ("Not Checked", "Current", "Out of Date", "Missing", "Issue Found")}


def year_dates(today):
    return {"year_start": date(today.year, 1, 1), "year_end": date(today.year, 12, 31), "today": today}


def candidates(session, today):
    rows = session.execute(text("""
        select s.id, s.store_number, s.address, s.city, s.state from stores s
        where s.active is true and not exists (
            select 1 from site_visits sv where sv.store_id = s.id and sv.status = 'Completed'
              and sv.visit_date between :year_start and :year_end
        )
        order by s.city, s.store_number, s.id
    """), year_dates(today))
    return [dict(row) for row in rows.mappings()]


def planning_options(session, today):
    rows = candidates(session, today)
    return {"today": today, "rows": rows[:100], "total": len(rows), "workdays": WEEKDAYS}


def completion_options(session, today):
    plans = session.execute(select(SiteVisit.id, SiteVisit.scheduled_date, SiteVisit.updated_at, Store.store_number)
                            .join(Store).where(SiteVisit.status.in_(("Planned", "In Progress")))
                            .order_by(SiteVisit.scheduled_date, Store.store_number, SiteVisit.id))
    stores = session.execute(select(Store.id, Store.store_number, Store.city).where(Store.active.is_(True))
                             .order_by(Store.store_number, Store.id))
    return {"today": today, "visits": [dict(row) for row in plans.mappings()], "stores": [dict(row) for row in stores.mappings()],
            "types": VISIT_TYPES, "statuses": STATUSES, "checklist": CHECKLIST}


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError("Choose a valid visit date.")
    return date.fromisoformat(value)


def create_plan(session, data, actor, today):
    start = parse_date(data.get("start"))
    per_day, days, workdays = data.get("visits_per_day"), data.get("days"), data.get("workdays")
    if type(per_day) is not int or not 1 <= per_day <= 20 or type(days) is not int or not 1 <= days <= 260:
        raise ValueError("Choose 1 to 20 visits per day and 1 to 260 work days.")
    if not isinstance(workdays, list) or not workdays or any(day not in WEEKDAYS for day in workdays):
        raise ValueError("Select at least one work day.")
    try:
        dates = plan_visit_dates(start, workdays, days)
    except OverflowError:
        raise ValueError("Choose an earlier start date.") from None
    stores = candidates(session, today)[:per_day * len(dates)]
    session.add_all(SiteVisit(store_id=row["id"], scheduled_date=dates[index // per_day], status="Planned",
                              visit_type="Site Visit") for index, row in enumerate(stores))
    if stores:
        session.add(AuditLog(action_type="site visit plan created", table_name="site_visits",
                             description=f"{len(stores)} visits planned by {actor}."))
    return {"count": len(stores)}


def save_visit(session, data, actor):
    when = parse_date(data.get("visit_date"))
    selected, store_id = data.get("visit_id"), data.get("store_id")
    if selected is not None:
        if type(selected) is not int:
            raise ValueError("Select a planned visit.")
        visit = session.scalar(select(SiteVisit).where(SiteVisit.id == selected).with_for_update())
        if (visit is None or visit.status not in ("Planned", "In Progress")
                or visit.updated_at.isoformat() != data.get("version")):
            raise TerritoryConflict("The planned visit changed. Reload the visit list before saving.")
    else:
        store = session.get(Store, store_id) if type(store_id) is int else None
        if not store or not store.active:
            raise ValueError("Choose an active store for the unscheduled visit.")
        visit = SiteVisit(store_id=store.id, scheduled_date=when)
        session.add(visit)
    for field, choices in {"visit_type": VISIT_TYPES, "status": STATUSES, **CHECKLIST}.items():
        value = data.get(field)
        if value not in choices:
            raise ValueError(f"Select a valid {field.replace('_', ' ')}.")
        setattr(visit, field, value)
    for field in ("comments", "next_action"):
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > 8000:
            raise ValueError(f"Enter valid {field.replace('_', ' ')} text.")
        setattr(visit, field, value)
    visit.visit_date = when
    session.flush()
    session.add(AuditLog(action_type="site visit saved", table_name="site_visits", record_id=visit.id,
                         description=f"{visit.comments[:160]} Saved by {actor}."))
    return {"id": visit.id}
