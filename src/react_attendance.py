"""Authorized workspace attendance reads, reports, and guarded editing."""
from collections import Counter
from datetime import date, timedelta
from io import BytesIO

import pandas as pd
from sqlalchemy import Date, Integer, bindparam, inspect, select, text

from src.attendance import EVENT_TYPES, EVENT_STATUSES, add_event_days, countable_attendance_events, event_days_total
from src.react_undo import track_operation
from src.exports import csv_bytes, excel_bytes
from src.manager_rollup import _account_label, _rollup_manager_label
from src.models import AuditLog, CalloffPTO, Employee
from src.pdf_reports import build_pdf_document
from src.react_territories import TerritoryConflict
from src.react_workflows import json_records, workspace_session

FIELDS = {
    "employee": "Employee", "event_type": "Event type", "event_date": "Start date", "end_date": "End date",
    "status": "Status", "approved_by": "Approved by", "notes": "Notes", "days": "Days",
}


def date_input(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("Choose valid dates.") from None


def bounds(params):
    today = date.today()
    start = date_input(params.get("start", today.replace(day=1).isoformat()))
    end = date_input(params.get("end", today.isoformat()))
    if start > end:
        raise ValueError("End date cannot be before the start date.")
    if (end - start).days > 370:
        raise ValueError("Select a date range up to one year.")
    return start, end


def employees(session):
    rows = session.execute(select(Employee.id, Employee.full_name, Employee.active,
                                  Employee.employee_number, Employee.role).order_by(Employee.full_name, Employee.id)).all()
    names = Counter(row.full_name.strip().casefold() for row in rows)
    sequence = Counter()
    directory = []
    for row in rows:
        label = row.full_name
        key = label.strip().casefold()
        if names[key] > 1:
            sequence[key] += 1
            number = (row.employee_number or "").strip()
            label += " · " + (number or f"{row.role or 'Employee'} ({sequence[key]} of {names[key]})")
        directory.append({"id": row.id, "full_name": label, "active": row.active})
    return directory


def label_events(frame, directory):
    # An employee may share a name with someone outside the current filter.
    labels = {entry["id"]: entry["full_name"] for entry in directory}
    frame["employee"] = frame["employee_id"].map(labels).fillna(frame["employee"])
    return frame


def events(session, start=None, end=None, employee=None, category="", status="", *, managed=False):
    identity = ", e.employee_number, e.active" if managed else ""
    stmt = f"""
        select c.id, e.full_name as employee, e.id as employee_id, t.team_name, c.event_type,
               c.event_date, c.end_date, c.status, c.approved_by, c.notes, c.updated_at{identity}
        from calloff_pto c
        join employees e on e.id = c.employee_id left join teams t on t.id = e.team_id
        where (cast(:start as date) is null or coalesce(c.end_date, c.event_date) >= :start)
          and (cast(:end as date) is null or c.event_date <= :end)
          and (cast(:employee as integer) is null or e.id = :employee)
          and (:category = '' or c.event_type = :category)
          and (:status = '' or c.status = :status or
               (:status in ('Cancelled','Canceled') and lower(trim(c.status)) in ('cancelled','canceled')))
        order by c.event_date desc, e.full_name, c.id desc
    """
    SQL = text(stmt).bindparams(bindparam("start", type_=Date()), bindparam("end", type_=Date()),
                               bindparam("employee", type_=Integer()))
    return pd.read_sql_query(SQL, session.connection(), params={
        "start": start, "end": end, "employee": employee, "category": category, "status": status,
    })


def overview(session, params):
    start, end = bounds(params)
    try:
        employee = int(params["employee"]) if params.get("employee") else None
    except ValueError:
        raise ValueError("Choose a valid employee.") from None
    category, status = params.get("category", ""), params.get("status", "")
    if category not in ("", *EVENT_TYPES) or status not in ("", *EVENT_STATUSES, "Cancelled", "Canceled"):
        raise ValueError("Choose a supported attendance filter.")
    directory = employees(session)
    frame = label_events(events(session, start, end, employee, category, status), directory)
    countable = countable_attendance_events(frame)
    visible = add_event_days(frame, start, end)
    visible["version"] = visible["updated_at"].map(lambda value: value.isoformat() if pd.notna(value) else None)
    return {
        "rows": json_records(visible.drop(columns="updated_at")),
        "calendar": json_records(countable[["id", "employee", "event_type", "event_date", "end_date"]]),
        "totals": {kind: event_days_total(countable, kind, start, end) for kind in EVENT_TYPES},
        "employees": directory, "types": EVENT_TYPES, "statuses": EVENT_STATUSES,
    }


def _employee_days(frame, start, end):
    counted = add_event_days(frame, start, end)
    counted["kind"] = counted["event_type"].fillna("").astype(str).str.strip().str.lower()
    return counted.groupby(["employee_id", "kind"])["days"].sum().to_dict()


def report(session, month):
    start = date_input(month + "-01")
    if not 1900 <= start.year <= 9998:
        raise ValueError("Choose a valid report month.")
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1) - timedelta(days=1)
    year_start, year_end = date(start.year, 1, 1), date(start.year, 12, 31)
    directory = employees(session)
    year = label_events(countable_attendance_events(events(session, year_start, year_end)), directory)
    year_days = _employee_days(year, year_start, year_end)
    month_days = _employee_days(year, start, end)
    month_rows = add_event_days(year, start, end)
    monthly = (month_rows.loc[month_rows["days"] > 0]
               .groupby(["employee", "employee_id", "event_type"], dropna=False)["days"]
               .sum().reset_index().drop(columns="employee_id"))
    late = dict(session.execute(text("""
        select employee_id, count(*) from calloff_pto
        where event_type in ('Late','Left Early')
          and lower(trim(coalesce(status, ''))) not in ('denied','cancelled','canceled')
        group by employee_id
    """)).all())
    summary = []
    for entry in directory:
        identifier = entry["id"]
        row = {"employee": entry["full_name"], "id": identifier, "late_left_early_count": late.get(identifier, 0)}
        for event_type, column in [("Call Off", "call_off"), ("PTO", "pto"), ("No Call No Show", "no_call_no_show")]:
            key = (identifier, event_type.lower())
            row[column + "_month"] = int(month_days.get(key, 0))
            row[column + "_year"] = int(year_days.get(key, 0))
        summary.append(row)
    return {"monthly": json_records(monthly), "summary": summary}


def save(session, data, actor, identifier=None):
    event = session.scalar(select(CalloffPTO).where(CalloffPTO.id == identifier).with_for_update()) if identifier else None
    if identifier and (not event or not event.updated_at or event.updated_at.isoformat() != data.get("version")):
        raise TerritoryConflict("This attendance entry changed. Reload before editing.")
    if data.get("remove") is True:
        if not event or data.get("confirm") is not True:
            raise ValueError("Confirm which attendance entry to remove.")
        track_operation(session, "calloff_pto", "Delete call off / PTO event")
        session.delete(event)
        session.add(AuditLog(action_type="calloff pto deleted", table_name="calloff_pto", record_id=identifier,
                             description=f"Attendance entry removed by {actor}."))
        return identifier
    employee_id, category, status = (data.get(key) for key in ("employee_id", "event_type", "status"))
    start = date_input(data.get("event_date"))
    end = date_input(data["end_date"]) if data.get("end_date") else start
    if end < start:
        raise ValueError("End date cannot be before the start date.")
    # Allow an existing historical cancellation to stay excluded when correcting notes.
    retained_cancellation = (event is not None and isinstance(status, str) and event.status == status
                             and status.strip().lower() in {"cancelled", "canceled"})
    if type(employee_id) is not int or category not in EVENT_TYPES or (status not in EVENT_STATUSES and not retained_cancellation):
        raise ValueError("Select a valid employee, event type and status.")
    employee = session.get(Employee, employee_id)
    if not employee or (not employee.active and (not event or event.employee_id != employee_id)):
        raise ValueError("Choose an active employee.")
    approved, notes = data.get("approved_by", ""), data.get("notes", "")
    if not isinstance(approved, str) or not isinstance(notes, str) or len(approved) > 160 or len(notes) > 3000:
        raise ValueError("Approved by or notes exceed the allowed length.")
    track_operation(session, "calloff_pto", "Update call off / PTO event")
    created = event is None
    if created:
        event = CalloffPTO()
        session.add(event)
    event.employee_id, event.event_type, event.status = employee_id, category, status
    event.event_date, event.end_date, event.approved_by, event.notes = start, end, approved.strip(), notes
    session.flush()
    session.add(AuditLog(action_type="calloff pto added" if created else "calloff pto updated",
                         table_name="calloff_pto", record_id=event.id, description=f"{category}. Saved by {actor}."))
    return event.id


def download(session, kind):
    rows = label_events(countable_attendance_events(events(session)), employees(session))
    frame = add_event_days(rows).reindex(columns=FIELDS).rename(columns=FIELDS)
    if kind in {"xlsx", "csv"}:
        frame = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
        return excel_bytes(frame) if kind == "xlsx" else csv_bytes(frame)
    stream = BytesIO()
    build_pdf_document(stream, "Call Off / PTO Report", frame, max_rows=None)
    return stream.getvalue()



def managed_rollup(engine, accounts, params, user_id):
    start, end = bounds(params)
    today = date.today()
    active_off = set()
    areas = {int(account["id"]): account for account in accounts}
    frames, unavailable = [], []
    for identifier, account in areas.items():
        if identifier == user_id:
            continue
        label = _account_label(account)
        schema = "fp_" + (account["account_slug"] or "")
        with workspace_session(engine, schema) as session:
            tables = inspect(session.connection()).get_table_names(schema=schema)
            if not {"calloff_pto", "employees", "teams"}.issubset(tables):
                unavailable.append(label)
                continue
            frame = countable_attendance_events(events(session, start, end, managed=True))
        if frame.empty:
            continue
        if start <= today <= end:
            for event in frame.itertuples():
                if event.active and event.event_date <= today <= (event.end_date or event.event_date):
                    number = (event.employee_number or "").strip().casefold()
                    active_off.add(number or (identifier, event.employee_id))
        frame = frame.drop(columns=["id", "employee_id", "updated_at", "active", "employee_number"])
        frame.insert(0, "Roll-Up Manager", _rollup_manager_label(account, user_id, areas))
        frame.insert(1, "Managed Area", label)
        for heading, key in [("Managed Email", "email"), ("Managed Position", "position_title"),
                             ("Managed S Number", "s_number"), ("Managed City", "city"), ("Managed State", "state")]:
            frame[heading] = account.get(key) or ""
        frames.append(frame)
    rows = add_event_days(pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(), start, end, "days_in_range")
    off_today = 0
    if not rows.empty:
        event_start = pd.to_datetime(rows["event_date"], errors="coerce")
        event_end = pd.to_datetime(rows["end_date"], errors="coerce").fillna(event_start)
        off_today = rows.loc[(event_start <= pd.Timestamp(today)) & (event_end >= pd.Timestamp(today)), "employee"].nunique()
    return rows, {
        "areas": int(rows["Managed Area"].nunique()) if not rows.empty else 0,
        "active_off_today": len(active_off) if start <= today <= end else None,
        "off_today": int(off_today), "call_off": event_days_total(rows, "Call Off", start, end),
        "pto": event_days_total(rows, "PTO", start, end), "unavailable": unavailable,
    }


def managed_download(frame, kind):
    sanitized = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    return excel_bytes(sanitized) if kind == "xlsx" else csv_bytes(sanitized)
