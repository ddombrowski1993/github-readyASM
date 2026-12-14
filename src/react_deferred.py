"""Workspace-scoped Deferred Work Order forms and transactional writes."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

import pandas as pd
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from src.react_undo import track_operation, track_schedule_changes
from src.react_assignment_labels import ASSIGNEES, assignment_choices
from src.models import AuditLog, DeferredWorkOrder, Employee, Schedule, ScheduleItem, Store, Team
from src.exports import csv_bytes, excel_bytes
from src.imports import apply_deferred_work_orders, normalize_columns, read_upload, sample_deferred_wo_template
from src.pdf_reports import build_pdf_document
from src.react_territories import TerritoryConflict
from src.react_workflows import json_records, managed_workspace_frame, report_order

TYPES = ("Maintenance", "Landscaping", "Pest", "Cleaning", "Repair", "Inspection", "Vendor", "Other")
PRIORITIES = ("Low", "Medium", "High", "Critical")
TEXT_FIELDS = {"work_order_number": 120, "title": 255, "description": 8000, "notes": 8000}

DEFERRED_REPORT = f"""
    select d.work_order_number, s.store_number, s.city, d.title,
           coalesce(d.work_order_type, 'Other') as work_order_type,
           d.priority, e.full_name as assigned_to, at.team_name as assigned_team,
           ct.team_name as completed_team, d.status, d.due_date, d.completed_date
    from deferred_work_orders d
    left join stores s on s.id = d.store_id
    left join {ASSIGNEES} e on e.id = d.assigned_employee_id
    left join teams at on at.id = d.assigned_team_id
    left join teams ct on ct.id = d.completed_team_id
"""
DEFERRED_COMPLETED = f"""
    select d.work_order_number, s.store_number, d.title, d.completed_date, d.notes,
           coalesce(d.work_order_type, 'Other') as work_order_type,
           at.team_name as assigned_team, ct.team_name as completed_team, e.full_name as assigned_to
    from deferred_work_orders d left join stores s on s.id = d.store_id
    left join {ASSIGNEES} e on e.id = d.assigned_employee_id
    left join teams at on at.id = d.assigned_team_id
    left join teams ct on ct.id = d.completed_team_id
    where d.status = 'Completed'
"""
DEFERRED_AVAILABLE = """
    select d.id, d.work_order_number, s.store_number, s.city, d.title,
           coalesce(d.work_order_type, 'Other') as work_order_type, d.description,
           d.priority, d.status, at.team_name as assigned_team, d.due_date
    from deferred_work_orders d left join stores s on s.id = d.store_id
    left join teams at on at.id = d.assigned_team_id
    where d.status in ('Available', 'Assigned', 'In Progress')
      and not exists (
          select 1 from schedule_items si where si.deferred_work_order_id = d.id
            and si.work_type = 'Deferred Work Order' and si.status not in ('Cancelled', 'Skipped')
      )
"""
DEFERRED_VIEWS = {"available": DEFERRED_AVAILABLE, "completed": DEFERRED_COMPLETED, "reports": DEFERRED_REPORT}
VIEW_ORDER = {
    "available": "d.priority desc nulls last, d.due_date nulls last, d.id",
    "completed": "d.completed_date desc nulls last, d.id",
    "reports": "d.status, d.due_date nulls last, d.id",
}
SEARCH_FIELDS = {
    "available": "d.description, s.city, d.priority, d.status, d.due_date",
    "completed": "d.notes, d.completed_date, ct.team_name, e.full_name",
    "reports": "s.city, d.priority, d.status, d.due_date, d.completed_date, ct.team_name, e.full_name",
}
IMPORT_LIMIT = 10 * 1024 * 1024


def managed_queue(engine, accounts, user_id, query, params):
    frame, unavailable = managed_workspace_frame(engine, accounts, user_id, """
        select d.work_order_number, coalesce(s.store_number, '') as store_number, coalesce(s.city, '') as city,
               d.title, d.description, d.priority, d.status, d.date_created, d.due_date, d.completed_date, d.notes
        from deferred_work_orders d left join stores s on s.id = d.store_id
        order by d.status, d.priority desc nulls last, d.due_date nulls last, d.id
    """, {"deferred_work_orders", "stores"})
    totals = {"areas": 0, "available": 0, "in_progress": 0, "completed": 0, "unavailable": unavailable}
    if frame.empty:
        return frame, totals, {"status": []}
    totals["areas"] = int(frame["Managed Area"].nunique())
    for key, status in (("available", "Available"), ("in_progress", "In Progress"), ("completed", "Completed")):
        totals[key] = int(frame["status"].eq(status).sum())
    choices = {"status": sorted(frame["status"].dropna().unique())}
    if status := params.get("status"):
        frame = frame.loc[frame["status"].eq(status)]
    if query:
        columns = ["work_order_number", "store_number", "title", "description", "Managed Area"]
        matches = frame[columns].fillna("").apply(lambda column: column.str.contains(query, case=False, regex=False))
        frame = frame.loc[matches.any(axis=1)]
    return frame, totals, choices


def import_template():
    return excel_bytes(sample_deferred_wo_template())


def prepare_import(filename, content):
    extension = PurePath(filename).suffix.lower()
    if extension not in {".xlsx", ".csv"}:
        raise ValueError("Upload an XLSX or CSV work order file.")
    source = BytesIO(content)
    source.name = filename
    if extension == ".xlsx":
        try:
            with ZipFile(source) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024**2:
                    raise ValueError("The workbook exceeds the uncompressed size limit.")
        except BadZipFile:
            raise ValueError("The deferred work order workbook could not be read.") from None
    frame = read_upload(source)
    missing = "work_order_number" not in normalize_columns(frame).columns
    digest = sha256(extension.encode("ascii") + content).hexdigest()
    return frame, {
        "digest": digest, "rows": len(frame), "columns": frame.columns.tolist(), "preview": json_records(frame.head(25)),
        "errors": ["Missing columns: work_order_number"] if missing else [],
    }


def save_import(session, frame, actor):
    track_operation(session, "deferred_work_orders", "Import deferred orders")
    summary = apply_deferred_work_orders(session, frame)
    session.add(AuditLog(action_type="deferred WO import completed", table_name="deferred_work_orders",
                         description=f"{actor}: {summary['created']} created, {summary['updated']} updated, "
                                     f"{summary['skipped']} skipped."))
    return summary


def report_file(frame, kind):
    if kind == "pdf":
        buffer = BytesIO()
        build_pdf_document(buffer, "Deferred Work Order Report", frame, max_rows=None)
        return buffer.getvalue()
    safe = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    return excel_bytes(safe) if kind == "xlsx" else csv_bytes(safe)


def work_view(session, view, page, kind, query="", order=""):
    source = DEFERRED_VIEWS[view]
    params = {}
    if query:
        source += " where " if view == "reports" else " and "
        source += f"""strpos(lower(concat_ws(' ', d.work_order_number, s.store_number, d.title,
            coalesce(d.work_order_type, 'Other'), at.team_name, {SEARCH_FIELDS[view]})), lower(:query)) > 0"""
        params["query"] = query
    columns = ("work_order_number", "store_number", "title", "work_order_type", "assigned_team")
    if view != "completed":
        columns += ("city", "priority", "status", "due_date")
    if view != "available":
        columns += ("completed_date", "assigned_to", "completed_team")
    if view != "reports":
        columns += ("description" if view == "available" else "notes",)
    ordered = source + " order by " + report_order(order, columns, VIEW_ORDER[view])
    if kind:
        result = session.execute(text(ordered), params)
        frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        return report_file(frame, kind), "deferred_work_orders"
    result = session.execute(text(ordered + " limit :size offset :offset"),
                             {**params, "offset": ((page or 1) - 1) * 25, "size": 25 if page is not None else None})
    output = {"rows": json_records(pd.DataFrame(result.fetchall(), columns=list(result.keys())))}
    if view == "available":
        output["total"] = session.scalar(text(f"select count(*) from ({source}) available"), params)
    if view == "completed":
        groups = session.execute(text(f"""
            select work_order_type, count(*) as count from ({source}) completed group by 1 order by 1
        """), params)
        output["by_type"] = [dict(row) for row in groups.mappings()]
        output["total"] = sum(row["count"] for row in output["by_type"])
    if view == "reports":
        groups = session.execute(text(f"""
            select coalesce(assigned_team, 'Unassigned') as assigned_team,
                   coalesce(completed_team, 'Not completed') as completed_team,
                   work_order_type, status, count(*) as count
            from ({source}) report
            group by 1,2,3,4 order by 1,2,3,4
        """), params)
        teams = pd.DataFrame(groups.fetchall(), columns=list(groups.keys()))
        output["total"] = int(teams["count"].sum())
        output["metrics"] = {
            "total": output["total"],
            "completed": int(teams.loc[teams.status.eq("Completed"), "count"].sum()),
            "active": int(teams.loc[~teams.status.isin(("Completed", "Cancelled")), "count"].sum()),
            "types": int(teams.work_order_type.nunique()),
        }
        output["by_type"] = json_records(teams.groupby(["work_order_type", "status"], dropna=False)["count"].sum().reset_index())
        output["by_team"] = json_records(teams)
    return output


def assignment_options(session):
    rows = session.scalars(select(DeferredWorkOrder).where(DeferredWorkOrder.status.in_(("Available", "Assigned")))
                           .order_by(DeferredWorkOrder.work_order_number, DeferredWorkOrder.id))
    return {
        "date": date.today(), "work_orders": [{"id": row.id, "number": row.work_order_number, "title": row.title,
                                               "status": row.status, "version": row.updated_at} for row in rows],
        "employees": assignment_choices(session),
        "teams": [dict(row) for row in session.execute(select(Team.id, Team.team_name.label("label"))
                  .where(Team.active.is_(True)).order_by(Team.team_name)).mappings()],
    }


def scheduled(session, params, kind=None):
    today = date.today()
    start = parse_date(params.get("start", (today - timedelta(days=today.weekday())).isoformat()))
    end = parse_date(params.get("end", (start + timedelta(days=6)).isoformat()))
    if end < start:
        raise ValueError("End date cannot be before the start date.")
    rows = session.execute(text(f"""
        select si.id, d.id as work_order_id, si.schedule_date, si.sequence_number as stop,
               d.work_order_number, s.store_number, s.city, s.state,
               d.title, d.priority, d.status as wo_status, si.status as schedule_status,
               team.team_name as assigned_team, e.full_name as assigned_to,
               coalesce(si.completion_notes, d.notes, '') as notes
        from schedule_items si
        left join deferred_work_orders d on d.id = si.deferred_work_order_id
        left join stores s on s.id = coalesce(si.store_id, d.store_id)
        left join teams team on team.id = coalesce(si.team_id, d.assigned_team_id)
        left join {ASSIGNEES} e on e.id = coalesce(si.employee_id, d.assigned_employee_id)
        where si.work_type = 'Deferred Work Order' and si.schedule_date between :start and :end
        order by si.schedule_date, si.sequence_number, d.work_order_number, si.id
    """), {"start": start, "end": end})
    results = [dict(row) for row in rows.mappings()]
    if kind:
        frame = pd.DataFrame(results, columns=list(rows.keys())).rename(
            columns={"id": "schedule_item_id", "work_order_id": "dwo_id"})
        return report_file(frame, kind), f"scheduled_deferred_wos_{start}_to_{end}"
    return {"start": start, "end": end, "today": today, "rows": results,
            "metrics": {"scheduled": len(results), "completed": sum(row["wo_status"] == "Completed" for row in results),
                        "active": sum(row["wo_status"] not in ("Completed", "Cancelled") for row in results),
                        "stores": len({row["store_number"] for row in results if row["store_number"] is not None})}}


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError("Choose a valid date.")
    return date.fromisoformat(value)


def selected_orders(session, identifiers):
    if (not isinstance(identifiers, list) or not 0 < len(identifiers) <= 250
            or any(type(identifier) is not int for identifier in identifiers)
            or len(set(identifiers)) != len(identifiers)):
        raise ValueError("Select between 1 and 250 distinct work orders.")
    orders = {row.id: row for row in session.scalars(select(DeferredWorkOrder)
              .where(DeferredWorkOrder.id.in_(identifiers)).order_by(DeferredWorkOrder.id).with_for_update())}
    if len(orders) != len(identifiers):
        raise TerritoryConflict("A selected work order is no longer available in this workspace.")
    return [orders[identifier] for identifier in identifiers]


def change_schedule(session, action, data, actor):
    orders = selected_orders(session, data.get("ids"))
    when = parse_date(data.get("date"))
    note = data.get("notes", "")
    if not isinstance(note, str) or len(note) > 8000:
        raise ValueError("Enter valid notes.")
    note = note.strip()
    if action == "assign":
        versions = data.get("versions")
        if not isinstance(versions, dict) or any(
            row.status not in ("Available", "Assigned") or str(row.id) not in versions
            or versions[str(row.id)] != (row.updated_at.isoformat() if row.updated_at else None) for row in orders
        ):
            raise TerritoryConflict("A work order changed. Reload the selection before assigning.")
        employee_id = data.get("employee_id")
        team_id = data.get("team_id")
        for identifier, model in ((employee_id, Employee), (team_id, Team)):
            if identifier is not None:
                member = session.get(model, identifier) if type(identifier) is int else None
                if member is None or not member.active:
                    raise ValueError("Select an active technician and team from this workspace.")
        schedule = Schedule(schedule_name=f"Deferred Work {when}", team_id=team_id, employee_id=employee_id,
                            schedule_type="Deferred Work", start_date=when, end_date=when, status="Published", notes=note)
        track_schedule_changes(session, "Schedule deferred orders")
        session.add(schedule)
        session.flush()
        for stop, row in enumerate(orders, start=1):
            row.status, row.assigned_employee_id, row.assigned_team_id, row.assigned_date = "Assigned", employee_id, team_id, when
            row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            session.add(ScheduleItem(schedule_id=schedule.id, schedule_date=when, sequence_number=stop,
                                     store_id=row.store_id, employee_id=employee_id, team_id=team_id,
                                     work_type="Deferred Work Order", deferred_work_order_id=row.id, status="Scheduled"))
        result = {"count": len(orders), "schedule_id": schedule.id}
    else:
        count = 0
        for row in orders:
            if row.status == "Completed":
                continue
            items = session.scalars(select(ScheduleItem).where(ScheduleItem.deferred_work_order_id == row.id)
                                    .order_by(ScheduleItem.id).with_for_update()).all()
            if not any(item.work_type == "Deferred Work Order" for item in items):
                raise TerritoryConflict("A selected work order has no linked deferred schedule.")
            if not count:
                track_schedule_changes(session, "Complete deferred orders")
            row.status, row.completed_date, row.completed_team_id = "Completed", when, row.assigned_team_id
            if note:
                row.notes = f"{row.notes or ''}\nCompleted note: {note}".strip()
            for item in items:
                item.status = "Completed"
                if note:
                    item.completion_notes = f"{item.completion_notes or ''}\n{note}".strip()
            count += 1
        result = {"count": count}
    if result["count"]:
        session.add(AuditLog(action_type="deferred WO assigned" if action == "assign" else "deferred WOs completed",
                             table_name="deferred_work_orders", description=f"{result['count']} work orders. Saved by {actor}."))
    return result


def form(session, identifier=None):
    record = session.get(DeferredWorkOrder, identifier) if identifier is not None else None
    if identifier is not None and record is None:
        return None
    values = {"due_date": date.today() + timedelta(days=14)}
    if record is not None:
        fields = (*TEXT_FIELDS, "store_id", "due_date", "work_order_type", "priority")
        values = {field: getattr(record, field) for field in fields}
        values["version"] = record.updated_at.isoformat() if record.updated_at else None
    stores = session.execute(select(Store.id, Store.store_number, Store.city)
                             .where(Store.active.is_(True) | (Store.id == values.get("store_id")))
                             .order_by(Store.store_number))
    return {"values": values, "priorities": PRIORITIES, "types": TYPES,
            "stores": [{"id": id_, "label": " · ".join(filter(None, (number, city)))}
                       for id_, number, city in stores]}


def save(session, data, actor, identifier=None, *, attaching=False):
    record = (session.scalar(select(DeferredWorkOrder).where(DeferredWorkOrder.id == identifier).with_for_update())
              if identifier is not None else None)
    if identifier is not None and record is None:
        return None
    if record and (record.updated_at.isoformat() if record.updated_at else None) != data.get("version"):
        raise TerritoryConflict("This work order changed. Reload it before editing.")

    values = {}
    for field, maximum in TEXT_FIELDS.items():
        value = data.get(field, "")
        if record and field != "title" and value in (None, "") and getattr(record, field) is None:
            values[field] = None
            continue
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"Enter valid {field.replace('_', ' ')} text.")
        values[field] = value.strip()
    if not values["title"]:
        raise ValueError("Enter a work order title.")
    values["work_order_number"] = values["work_order_number"] or None
    for field, choices in (("work_order_type", TYPES), ("priority", PRIORITIES)):
        value = data.get(field)
        if value not in choices and not (record and value == getattr(record, field)):
            raise ValueError(f"Select a valid {field.replace('_', ' ')}.")
        values[field] = value
    due = data.get("due_date")
    if due and not isinstance(due, str):
        raise ValueError("Enter a valid due date.")
    values["due_date"] = date.fromisoformat(due) if due else None
    store_id = data.get("store_id")
    store = session.get(Store, store_id) if type(store_id) is int else None
    if (store is None or not store.active) and (record is None or record.store_id != store_id):
        raise ValueError("Select an active store from this workspace.")
    if record and record.store_id != store_id and session.scalar(
        select(ScheduleItem.id).where(ScheduleItem.deferred_work_order_id == record.id).limit(1)
    ):
        raise TerritoryConflict("This work order has a linked schedule. Keep its existing store.")
    values["store_id"] = store_id
    created = record is None
    if not (created and attaching):
        track_operation(session, "deferred_work_orders", "Create deferred order" if created else "Edit deferred order")
    if created:
        record = DeferredWorkOrder(status="Available", date_created=date.today())
        session.add(record)
    for field, value in values.items():
        setattr(record, field, value)
    try:
        session.flush()
    except IntegrityError as error:
        # psycopg 3 uses sqlstate. psycopg2 exposes the same code as pgcode.
        code = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)
        if code == "23505":
            raise TerritoryConflict("This work order number already exists in the workspace.") from None
        raise
    session.add(AuditLog(action_type="deferred WO added" if created else "deferred WO updated",
                         table_name="deferred_work_orders", record_id=record.id,
                         description=f"{record.title}. Saved by {actor}."))
    return record.id
