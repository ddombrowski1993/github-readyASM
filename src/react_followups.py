"""Transactional follow-up edits within the authenticated workspace."""
import re
from datetime import date, timedelta
from io import BytesIO

import pandas as pd
from sqlalchemy import inspect, select, text

from src.exports import csv_bytes, excel_bytes
from src.manager_rollup import _account_label, _rollup_manager_label
from src.models import AuditLog, Employee, Followup, FollowupOption, Store
from src.pdf_reports import build_pdf_document
from src.react_territories import TerritoryConflict
from src.react_workflows import workspace_session

STATUSES = ("Open", "Waiting on Vendor", "Waiting on Store", "Waiting on Internal Team",
            "Scheduled", "Completed", "Cancelled")
PRIORITIES = ("Low", "Normal", "High", "Urgent")
TEXT_FIELDS = {
    "issue_title": 255, "followup_type": 80, "category": 120, "issue_description": 8000,
    "organization": 180, "vendor": 180, "internal_notes": 8000,
}
DATE_FIELDS = ("date_opened", "next_followup_date", "due_date")
REFERENCES = {"store_id": Store, "assigned_employee_id": Employee}
LOOKUPS = {
    "followup_type": ("Store / National Account", "Personnel / Employee", "Leadership / Boss",
                      "HR / Recruiting", "External Contact", "Other / Custom"),
    "category": ("Vendor", "Store issue", "Maintenance", "Landscaping", "Pest", "HR", "Personal",
                 "Operations", "PMT", "Brand Enhancement", "Calibration", "Invoice", "Work Order", "Other"),
    "vendor": (),
}

QUEUE_CONDITIONS = {
    "all": "true",
    "open": "status not in ('Completed', 'Cancelled')",
    "completed": "status = 'Completed'",
    "attention": """status not in ('Completed', 'Cancelled') and
        (coalesce(due_date, next_followup_date) < :today or priority in ('High', 'Urgent', 'Critical'))""",
}
QUEUE_ORDER = {
    "all": "status, due_date nulls last",
    "open": "due_date nulls last",
    "completed": "completed_date desc nulls last",
    "attention": "coalesce(due_date, next_followup_date) nulls last",
}
QUEUE_FILES = {"all": "followups_report", "open": "open_followups", "completed": "completed_followups",
               "attention": "followups_needing_attention"}
FILTER_FIELDS = ("status", "priority", "category", "vendor", "owner")


def followup_base_query():
    return """
    select f.id, coalesce(f.followup_type,'Store / National Account') as type, f.priority, s.store_number,
           f.issue_title, f.category, e.full_name as owner,
           coalesce(f.related_person, f.external_contact, '') as person,
           coalesce(f.organization, f.vendor, '') as organization,
           f.vendor, f.date_opened, f.next_followup_date, f.due_date, f.completed_date, f.status
    from followups f
    left join stores s on s.id = f.store_id
    left join employees e on e.id = f.assigned_employee_id
    """


def queue(session, query, page, params):
    name = params.get("queue", "all")
    output = params.get("format")
    if name not in QUEUE_CONDITIONS or output not in (None, "csv", "xlsx", "pdf"):
        raise ValueError("Select a valid follow-up queue and report format.")
    if output == "pdf" and name != "all":
        raise ValueError("PDF is available for the full follow-up report.")
    source = f"from ({followup_base_query()}) as followup_queue"
    base = f"{source} where {QUEUE_CONDITIONS[name]}"
    conditions = []
    args = {"today": date.today(), "offset": (page - 1) * 25}
    if query:
        conditions.append("strpos(lower(concat_ws(' ', issue_title, category, status, store_number, owner, vendor)), lower(:q)) > 0")
        args["q"] = query
    for field in FILTER_FIELDS:
        value = params.get(field)
        if value or (field == "category" and value == ""):
            conditions.append(f"coalesce({field}, '') = :{field}")
            args[field] = value
    if store := params.get("store"):
        conditions.append("strpos(lower(coalesce(store_number, '')), lower(:store)) > 0")
        args["store"] = store.strip()
    if params.get("overdue") == "true":
        conditions.append("status not in ('Completed', 'Cancelled') and due_date < :today")
    scoped = base + "".join(f" and ({condition})" for condition in conditions)
    ordered = f"select * {scoped} order by {QUEUE_ORDER[name]}, id desc"
    if output:
        result = session.execute(text(ordered), args)
        frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        if output == "pdf":
            buffer = BytesIO()
            build_pdf_document(buffer, "Follow-Up Report", frame)
            return buffer.getvalue(), QUEUE_FILES[name]
        frame = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
        return (csv_bytes(frame) if output == "csv" else excel_bytes(frame)), QUEUE_FILES[name]
    choices = {
        field: list(session.scalars(text(f"select distinct {field} {base} and coalesce({field}, '') <> '' order by {field}"), args))
        for field in FILTER_FIELDS
    }
    result = session.execute(text(ordered + " limit 25 offset :offset"), args)
    rows = [dict(row) for row in result.mappings()]
    total = session.scalar(text(f"select count(*) {scoped}"), args)
    return {"rows": rows, "total": total, "choices": choices}


def managed_queue(engine, accounts, user_id, query, params):
    areas = {int(account["id"]): account for account in accounts}
    frames, unavailable = [], []
    metadata = (
        ("Managed Email", "email"), ("Managed Position", "position_title"), ("Managed S Number", "s_number"),
        ("Managed City", "city"), ("Managed State", "state"),
    )
    for identifier, account in areas.items():
        if identifier == user_id:
            continue
        label = _account_label(account)
        schema = "fp_" + (account["account_slug"] or "")
        with workspace_session(engine, schema) as session:
            tables = inspect(session.connection()).get_table_names(schema=schema)
            if not {"followups", "stores", "employees"}.issubset(tables):
                unavailable.append(label)
                continue
            result = session.execute(text(followup_base_query() + " order by f.due_date, f.priority desc, f.id desc"))
            frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        if frame.empty:
            continue
        frame.insert(0, "Roll-Up Manager", _rollup_manager_label(account, user_id, areas))
        frame.insert(1, "Managed Area", label)
        for index, (heading, key) in enumerate(metadata, start=2):
            frame.insert(index, heading, account.get(key) or "")
        frames.append(frame)
    fields = {"area": "Managed Area", **{field: field for field in FILTER_FIELDS}}
    totals = {"areas": 0, "open": 0, "overdue": 0, "completed": 0, "unavailable": unavailable}
    if not frames:
        return pd.DataFrame(), totals, {field: [] for field in fields}
    frame = pd.concat(frames, ignore_index=True)
    opened = ~frame["status"].isin(("Completed", "Cancelled"))
    overdue = opened & (pd.to_datetime(frame["due_date"], errors="coerce") < pd.Timestamp(date.today()))
    totals.update(areas=int(frame["Managed Area"].nunique()), open=int(opened.sum()), overdue=int(overdue.sum()),
                  completed=int(frame["status"].eq("Completed").sum()))
    choices = {field: sorted(set(frame[column].dropna().astype(str)) - {""}) for field, column in fields.items()}
    for field, column in fields.items():
        value = params.get(field)
        if value or (field == "category" and value == ""):
            frame = frame.loc[frame[column].fillna("").eq(value)]
    if store := params.get("store", "").strip():
        frame = frame.loc[frame["store_number"].fillna("").str.contains(store, case=False, regex=False)]
    if query:
        searchable = frame[["issue_title", "owner", "vendor", "store_number"]].fillna("")
        frame = frame.loc[searchable.apply(lambda column: column.str.contains(query, case=False, regex=False)).any(axis=1)]
    if params.get("overdue") == "true":
        frame = frame.loc[overdue.reindex(frame.index)]
    return frame, totals, choices


def attachment_history(session, query, page):
    installed = inspect(session.connection()).has_table("attachment_content")
    content = "left join attachment_content c on c.attachment_id = f.id" if installed else ""
    available = "c.attachment_id is not null and record.id is not null" if installed else "false"
    source = """
        from uploaded_files f
        left join followups record on record.id = f.related_id
    """
    scope = """
        where f.related_table = 'followups'
          and strpos(lower(concat_ws(' ', f.file_name, record.issue_title)), lower(:query)) > 0
    """
    args = {"query": query, "offset": (page - 1) * 25}
    rows = session.execute(text(f"""
        select f.id, f.related_id, f.file_name, f.file_type, f.uploaded_at, record.issue_title,
            {available} as available
        {source} {content} {scope}
        order by f.uploaded_at desc nulls last, f.id desc limit 25 offset :offset
    """), args)
    return {"rows": [dict(row) for row in rows.mappings()],
            "total": session.scalar(text(f"select count(*) {source} {scope}"), args)}


def lookup_options(session):
    options = {}
    for field, defaults in LOOKUPS.items():
        column = getattr(Followup, field)
        custom = session.scalars(select(FollowupOption.option_value).where(
            FollowupOption.option_type == field, FollowupOption.active.is_(True)).order_by(FollowupOption.option_value))
        used = session.scalars(select(column).where(column.is_not(None)).distinct().order_by(column))
        values = {}
        for value in (*defaults, *custom, *used):
            if value.strip():
                values.setdefault(option_key(value), value.strip())
        options[field] = list(values.values())
    return options


def option_key(value):
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def custom_options(session, kind):
    if kind not in LOOKUPS:
        raise ValueError("Choose a follow-up dropdown.")
    return session.scalars(select(FollowupOption).where(FollowupOption.option_type == kind)
                           .order_by(FollowupOption.option_value, FollowupOption.id))


def list_options(session, kind):
    return [{"id": row.id, "value": row.option_value, "notes": row.notes, "active": row.active}
            for row in custom_options(session, kind)]


def save_option(session, kind, data):
    if kind not in LOOKUPS:
        raise ValueError("Choose a follow-up dropdown.")
    session.execute(text("""
        select pg_advisory_xact_lock(hashtextextended(current_schema() || ':followup_options:' || :kind, 0))
    """), {"kind": kind})
    entries = list(custom_options(session, kind))
    identifier = data.get("deactivate")
    if identifier is not None:
        if type(identifier) is not int:
            raise ValueError("Select a custom option to deactivate.")
        option = next((row for row in entries if row.id == identifier), None)
        if option is None:
            return None
        option.active = False
        action = "followup dropdown option deactivated"
    else:
        value, notes = data.get("value"), data.get("notes", "")
        if not isinstance(value, str) or not isinstance(notes, str) or len(notes) > 3000:
            raise ValueError("Enter an option and valid notes.")
        value = " ".join(value.split())
        if not value or len(value) > min(180, TEXT_FIELDS[kind]):
            raise ValueError(f"Enter an option up to {min(180, TEXT_FIELDS[kind])} characters.")
        option = next((row for row in entries if row.option_value == value), None)
        if option is None:
            option = next((row for row in entries if option_key(row.option_value) == option_key(value)), None)
        if option is None:
            option = FollowupOption(option_type=kind)
            session.add(option)
        option.option_value = value
        option.notes = " ".join(notes.split())
        option.active = True
        action = "followup dropdown option added"
    session.flush()
    session.add(AuditLog(action_type=action, table_name="followup_options", record_id=option.id,
                         description=f"{kind}: {option.option_value}"))
    return option.id


def form(session, identifier=None):
    record = session.get(Followup, identifier) if identifier is not None else None
    if identifier is not None and record is None:
        return None
    today = date.today()
    values = {"date_opened": today, "next_followup_date": today + timedelta(days=2),
              "due_date": today + timedelta(days=7)}
    if record is not None:
        fields = (*TEXT_FIELDS, *DATE_FIELDS, *REFERENCES, "priority", "status")
        values = {field: getattr(record, field) for field in fields}
        values["version"] = record.updated_at.isoformat() if record.updated_at else None
    return {
        "values": values, "statuses": STATUSES, "priorities": PRIORITIES, "lookups": lookup_options(session),
        "stores": [{"id": id_, "label": " · ".join(filter(None, (number, city)))} for id_, number, city in
                   session.execute(select(Store.id, Store.store_number, Store.city)
                                   .where(Store.active.is_(True) | (Store.id == values.get("store_id"))).order_by(Store.store_number))],
        "employees": [{"id": id_, "label": name} for id_, name in
                      session.execute(select(Employee.id, Employee.full_name)
                                      .where(Employee.active.is_(True) | (Employee.id == values.get("assigned_employee_id")))
                                      .order_by(Employee.full_name))],
    }


def save(session, data, actor, identifier=None):
    record = session.scalar(select(Followup).where(Followup.id == identifier).with_for_update()) if identifier is not None else None
    if identifier is not None and record is None:
        return None
    if record and (record.updated_at.isoformat() if record.updated_at else None) != data.get("version"):
        raise TerritoryConflict("This follow-up changed. Reload it before saving.")
    values = {}
    for field, maximum in TEXT_FIELDS.items():
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"Enter valid {field.replace('_', ' ')} text.")
        values[field] = value.strip()
    if not values["issue_title"]:
        raise ValueError("Enter a follow-up title.")
    for field, allowed in (("priority", PRIORITIES), ("status", STATUSES)):
        value = data.get(field)
        if value not in allowed and not (record and value == getattr(record, field)):
            raise ValueError(f"Select a valid {field}.")
        values[field] = value
    for field in DATE_FIELDS:
        value = data.get(field)
        if value and not isinstance(value, str):
            raise ValueError("Enter valid follow-up dates.")
        values[field] = date.fromisoformat(value) if value else None
    for field, model in REFERENCES.items():
        value = data.get(field)
        if value is not None:
            related = session.get(model, value) if type(value) is int else None
            if related is None or (not related.active and (not record or getattr(record, field) != value)):
                raise ValueError("Select an active store and employee from this workspace.")
        values[field] = value
    created = record is None
    if created:
        record = Followup()
        session.add(record)
    if values["status"] == "Completed" and record.status != "Completed":
        record.completed_date = date.today()
    elif record.status == "Completed" and values["status"] != "Completed":
        record.completed_date = None
    for field, value in values.items():
        setattr(record, field, value)
    session.flush()
    session.add(AuditLog(action_type="followup added" if created else "followup updated", table_name="followups",
                         record_id=record.id, description=f"{record.issue_title}. Saved by {actor}."))
    return record.id
