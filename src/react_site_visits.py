"""Workspace-scoped Site Visit planning and completion."""
from datetime import date
from io import BytesIO
import json
from uuid import UUID

import pandas as pd
from sqlalchemy import select, text

from src.react_undo import track_operation
from src.exports import csv_bytes, excel_bytes
from src.models import AuditLog, SiteVisit, Store
from src.pdf_reports import build_pdf_document
from src.react_territories import TerritoryConflict
from src.react_workflows import managed_workspace_frame, report_order
from src.site_visit_planning import plan_visit_dates, visits_needed_per_week

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
VISIT_TYPES = ("Site Visit", "Lot Striping", "Landscaping Audit", "Equipment Audit", "Full Store Audit", "Other")
STATUSES = ("Completed", "In Progress", "Needs Follow-Up", "Cancelled")
CONDITIONS = ("Not Checked", "Good", "Needs Attention", "Critical")
CHECKLIST = {"lot_striping": CONDITIONS, "landscaping": CONDITIONS, "equipment_audit": CONDITIONS,
             "pest_issues": ("Not Checked", "No Issue", "Issue Found", "Critical"),
             "fire_extinguishers": ("Not Checked", "Current", "Out of Date", "Missing", "Issue Found")}
STORE_COVERAGE = """
    select s.id, s.store_number, s.address, s.city, s.state,
           max(case when sv.status = 'Completed' then sv.visit_date end) as last_completed_visit,
           min(case when sv.status = 'Planned' and sv.scheduled_date >= :today then sv.scheduled_date end) as next_planned_visit
    from stores s
    left join site_visits sv on sv.store_id = s.id
    where s.active is true
    group by s.id, s.store_number, s.address, s.city, s.state
"""
VISIT_LIST = """
    select sv.id, sv.scheduled_date, sv.visit_date, sv.status, sv.visit_type,
           s.store_number, s.address, s.city, s.state,
           sv.lot_striping, sv.landscaping, sv.equipment_audit, sv.pest_issues,
           sv.fire_extinguishers, sv.comments, sv.next_action
    from site_visits sv
    join stores s on s.id = sv.store_id
"""


def year_dates(today):
    return {"year_start": date(today.year, 1, 1), "year_end": date(today.year, 12, 31), "today": today}


def managed_queue(engine, accounts, user_id, query, params):
    from src.site_visit_planning import MANAGED_VISITS

    bounds = year_dates(date.today())
    visits, unavailable = managed_workspace_frame(engine, accounts, user_id, MANAGED_VISITS, {"site_visits", "stores"}, bounds)
    stores, _ = managed_workspace_frame(engine, accounts, user_id,
                                        "select store_number from stores where active is true", {"stores"})
    totals = {
        "areas": int(stores["Managed Area"].nunique()) if not stores.empty else 0,
        "active_stores": len(stores),
        "completed": int(visits["status"].eq("Completed").sum()) if not visits.empty else 0,
        "planned": int(visits["status"].eq("Planned").sum()) if not visits.empty else 0,
        "unavailable": unavailable,
    }
    if query and not visits.empty:
        fields = ["Managed Area", "store_number", "address", "city", "state", "status", "visit_type", "comments", "followup_needed"]
        matches = visits[fields].fillna("").apply(lambda column: column.astype(str).str.contains(query, case=False, regex=False))
        visits = visits.loc[matches.any(axis=1)]
    return visits, totals, {}


def annual_metrics(session, today):
    bounds = year_dates(today)
    metrics = dict(session.execute(text("""
        select
            (select count(*) from stores where active is true) as active_stores,
            count(distinct sv.store_id) filter (where sv.status = 'Completed'
                and sv.visit_date between :year_start and :year_end) as visited,
            count(*) filter (where sv.status = 'Planned' and sv.scheduled_date >= :today) as planned_future
        from site_visits sv join stores s on s.id=sv.store_id and s.active is true
    """), bounds).mappings().one())
    metrics["remaining"] = max(metrics["active_stores"] - metrics["visited"], 0)
    metrics["needed_per_week"] = f"{visits_needed_per_week(metrics['remaining'], today, bounds['year_end']):.1f}"
    return metrics


def read_report(session, today, coverage, query, page, kind, order=""):
    if coverage:
        source, ordering = STORE_COVERAGE, "last_completed_visit nulls first, store_number, id"
        columns = "store_number, address, city, state"
    else:
        source, ordering = VISIT_LIST, "coalesce(visit_date, scheduled_date) desc nulls last, store_number, id"
        columns = "store_number, address, city, state, status, visit_type, comments, next_action"
    additional = ("last_completed_visit", "next_planned_visit") if coverage else ("scheduled_date", "visit_date", *CHECKLIST)
    fields = (*columns.split(", "), *additional)
    ordering = report_order(order, fields, ordering)
    scope = f"from ({source}) report where strpos(lower(concat_ws(' ', {', '.join(fields)})), lower(:query)) > 0"
    params = {"today": today, "query": query, "offset": ((page or 1) - 1) * 25, "size": 25 if page is not None else None}
    sql = f"select * {scope} order by {ordering}"
    if kind:
        result = session.execute(text(sql), params)
        frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        if kind == "pdf":
            destination = BytesIO()
            build_pdf_document(destination, "Site Visits", frame, max_rows=None)
            return destination.getvalue()
        safe = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
        return excel_bytes(safe) if kind == "xlsx" else csv_bytes(safe)
    result = session.execute(text(sql + " limit :size offset :offset"), params)
    data = {"rows": [dict(row) for row in result.mappings()],
            "total": session.scalar(text(f"select count(*) {scope}"), params)}
    if coverage:
        data["metrics"] = annual_metrics(session, today)
    return data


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
    plans = session.execute(select(SiteVisit.id, SiteVisit.status, SiteVisit.scheduled_date, SiteVisit.updated_at, Store.store_number)
                            .join(Store).where(SiteVisit.status.in_(("Planned", "In Progress")))
                            .order_by(SiteVisit.scheduled_date, Store.store_number, SiteVisit.id))
    stores = session.execute(select(Store.id, Store.store_number, Store.city).where(Store.active.is_(True))
                             .order_by(Store.store_number, Store.id))
    return {"today": today, "visits": [dict(row) for row in plans.mappings()], "stores": [dict(row) for row in stores.mappings()],
            "types": VISIT_TYPES, "statuses": STATUSES, "checklist": CHECKLIST}


def editable_visit(session, identifier):
    columns = [SiteVisit.id, Store.store_number, SiteVisit.updated_at, SiteVisit.scheduled_date,
               SiteVisit.visit_date, SiteVisit.visit_type, SiteVisit.status,
               SiteVisit.comments, SiteVisit.next_action, *(getattr(SiteVisit, key) for key in CHECKLIST)]
    row = session.execute(select(*columns).join(Store).where(
        SiteVisit.id == identifier, SiteVisit.status.in_(("Planned", "In Progress")))).mappings().one_or_none()
    return dict(row) if row else None


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError("Choose a valid visit date.")
    return date.fromisoformat(value)


def create_plan(session, data, actor, today, *, owner_id=None):
    start = parse_date(data.get("start"))
    per_day, days, workdays = data.get("visits_per_day"), data.get("days"), data.get("workdays")
    if type(per_day) is not int or not 1 <= per_day <= 20 or type(days) is not int or not 1 <= days <= 260:
        raise ValueError("Choose 1 to 20 visits per day and 1 to 260 work days.")
    if not isinstance(workdays, list) or not workdays or any(day not in WEEKDAYS for day in workdays):
        raise ValueError("Select at least one work day.")
    receipt = None
    if "request_id" in data:
        try:
            identifier = UUID(str(data["request_id"]))
        except ValueError:
            raise ValueError("Reload the visit planner before saving.") from None
        if not owner_id:
            raise ValueError("Sign in again before planning visits.")
        receipt = f"visit plan receipt {owner_id} {identifier}"
        inputs = [start.isoformat(), per_day, days, sorted(set(workdays))]
        # Scope both the lock and the receipt to the authenticated workspace.
        # The receipt commits with the appointments and survives later edits.
        if not session.scalar(text("""
            select pg_try_advisory_xact_lock(hashtext(current_schema()), hashtext(:receipt))
        """), {"receipt": receipt}):
            raise TerritoryConflict("This visit plan is still saving. Check Visit list before retrying.")
        previous = session.scalar(select(AuditLog.description).where(
            AuditLog.table_name == "site_visits", AuditLog.action_type == receipt))
        if previous:
            saved = json.loads(previous)
            if saved["inputs"] != inputs:
                raise TerritoryConflict("This attempt used different settings. Review Visit list before planning again.")
            return {"count": saved["count"], "replayed": True}
    try:
        dates = plan_visit_dates(start, workdays, days)
    except OverflowError:
        raise ValueError("Choose an earlier start date.") from None
    stores = candidates(session, today)[:per_day * len(dates)]
    if stores:
        track_operation(session, "site_visits", "Create site visit plan")
    session.add_all(SiteVisit(store_id=row["id"], scheduled_date=dates[index // per_day], status="Planned",
                              visit_type="Site Visit") for index, row in enumerate(stores))
    if stores:
        session.add(AuditLog(action_type="site visit plan created", table_name="site_visits",
                             description=f"{len(stores)} visits planned by {actor}."))
    if receipt:
        session.add(AuditLog(action_type=receipt, table_name="site_visits",
                             description=json.dumps({"inputs": inputs, "count": len(stores)})))
    return {"count": len(stores)}


def locked_open_visit(session, data):
    selected = data.get("visit_id")
    if type(selected) is not int or not 1 <= selected <= 2147483647:
        raise ValueError("Select a planned visit.")
    visit = session.scalar(select(SiteVisit).where(SiteVisit.id == selected).with_for_update())
    if (visit is None or visit.status not in ("Planned", "In Progress")
            or not visit.updated_at or visit.updated_at.isoformat() != data.get("version")):
        raise TerritoryConflict("The planned visit changed. Reload the visit list before saving.")
    return visit


def reschedule(session, data, actor):
    if data.get("confirmed") is not True:
        raise ValueError("Confirm the new scheduled date.")
    when = parse_date(data.get("scheduled_date"))
    visit = locked_open_visit(session, data)
    previous = visit.scheduled_date
    if previous == when:
        raise ValueError("Choose a different scheduled date.")
    track_operation(session, "site_visits", "Reschedule site visit")
    visit.scheduled_date = when
    session.add(AuditLog(action_type="site visit rescheduled", table_name="site_visits", record_id=visit.id,
                         description=f"{previous or 'Unscheduled'} to {when}. Saved by {actor}."))
    return {"id": visit.id}


def save_visit(session, data, actor):
    when = parse_date(data.get("visit_date"))
    selected, store_id = data.get("visit_id"), data.get("store_id")
    if selected is not None:
        visit = locked_open_visit(session, data)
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
    track_operation(session, "site_visits", "Save site visit")
    session.flush()
    session.add(AuditLog(action_type="site visit saved", table_name="site_visits", record_id=visit.id,
                         description=f"{visit.comments[:160]} Saved by {actor}."))
    return {"id": visit.id}
