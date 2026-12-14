"""Workspace reports using the original report builder and file formats."""
from datetime import date
from functools import partial

import pandas as pd
from sqlalchemy import inspect

from src import report_builder
from src.manager_rollup import _account_label, _rollup_manager_label, workspace_operational_counts
from src.pmt_schedule_reader import read_query
from src.react_workflows import json_records, workspace_session

RANGES = ("Today", "This Week", "Last Week", "This Month", "Last Month", "This Quarter", "Year to Date", "Custom Date Range")
STATUSES = ("All", "Open", "Scheduled", "Completed", "Needs Rescheduled", "Rain Delay", "Not Completed", "Cancelled", "Skipped")
PRIORITIES = ("All", "Critical", "High", "Medium", "Low")
WORKSPACE_REPORTS = [name for name in report_builder.REPORT_ORDER if name != "Manager Roll-Up"]


def properties(query, *, managed=False):
    report_types = report_builder.REPORT_ORDER if managed else WORKSPACE_REPORTS
    choices = {}
    for key, sql in {
        "employee": "select distinct full_name as name from employees where full_name is not null order by name",
        "team": "select distinct team_name as name from teams where team_name is not null order by name",
        "city": "select distinct city as name from stores where city is not null order by name",
    }.items():
        choices[key] = ["All", *sorted({name for name in query(sql).get("name", []) if name.strip()})]
    return {
        "types": report_types,
        "guides": {name: report_builder.REPORT_GUIDE[name] for name in report_types},
        "templates": {name: details for name, details in report_builder.TEMPLATES.items() if details[0] in report_types},
        "ranges": RANGES, "groups": report_builder.WORK_GROUPS, "statuses": STATUSES, "priorities": PRIORITIES,
        "choices": choices,
    }


def generate(query, body, *, actor, label, rollup=False, manager_data=None, availability=None):
    kind, period = body.get("type"), body.get("range", "This Week")
    report_types = report_builder.REPORT_ORDER if rollup else WORKSPACE_REPORTS
    if kind not in report_types or period not in RANGES:
        raise ValueError("Choose a supported report type and date range.")
    try:
        if period == "Custom Date Range":
            start, end = date.fromisoformat(body.get("start")), date.fromisoformat(body.get("end"))
        else:
            start, end = report_builder.date_range_for(period)
    except (TypeError, ValueError):
        raise ValueError("Choose valid report dates.") from None
    if start > end:
        raise ValueError("Start date must be on or before the end date.")
    filters = {key: body.get(key, "All") for key in ("employee", "team", "city", "status", "priority")}
    filters["work_group"] = body.get("work_group", "All Work Groups")
    filters["exceptions_only"] = body.get("exceptions_only") is True
    if (any(not isinstance(value, str) or len(value) > 250 for key, value in filters.items() if key != "exceptions_only")
            or filters["work_group"] not in report_builder.WORK_GROUPS
            or filters["status"] not in STATUSES or filters["priority"] not in PRIORITIES):
        raise ValueError("Choose valid report filters.")
    if kind == "Individual Performance" and filters["employee"] == "All":
        raise ValueError("Select an employee for the Individual Performance report.")
    if kind == "Individual Performance":
        # IDs are workspace-local. Resolve the directory selection before reading any detail.
        lookup = "select id, full_name from employees"
        directory = query(lookup, identify=True) if rollup else query(lookup)
        name = " ".join(filters["employee"].split()).casefold()
        matches = [row for row in directory.to_dict("records")
                   if name and " ".join((row["full_name"] or "").split()).casefold() == name]
        if len(matches) != 1:
            raise ValueError("Choose a unique employee. Check the workspace and review duplicate or missing names.")
        employee = matches[0]
        filters["employee"] = employee["full_name"]
        filters["individual_id"] = employee["id"]
        if rollup:
            query = partial(query, area_id=employee["_area_id"])
    if kind == "PM Completion" and body.get("report_week"):
        try:
            filters["report_week"] = date.fromisoformat(body["report_week"])
        except (ValueError, TypeError):
            raise ValueError("Choose a valid PM upload week.") from None
    return report_builder.build_report(
        kind, start, end, filters=filters, query=query, rollup=rollup, generated_by=actor, scope=label, manager_data=manager_data,
        availability=availability, current_only=rollup,
    )


REQUIRED_REPORT_TABLES = {
    "employees", "stores", "teams", "schedule_items", "followups", "deferred_work_orders",
    "calloff_pto", "pm_completion_report_rows", "pmt_schedule_backlog", "pmt_schedule_runs", "schedules",
}


def workspace_query(session):
    def query(sql, params=None, rollup=False):
        return read_query(sql, params, session=session)
    return query


def managed_query(engine, accounts, user_id):
    by_id = {int(account["id"]): account for account in accounts}
    workspaces, unavailable = [], []
    with engine.connect() as connection:
        inspector = inspect(connection)
        for account in accounts:
            if int(account["id"]) == user_id:
                continue
            label = _account_label(account)
            slug = account["account_slug"]
            schema = "fp_" + slug if slug else ""
            if not schema or not REQUIRED_REPORT_TABLES.issubset(inspector.get_table_names(schema=schema)):
                unavailable.append(label)
                continue
            workspaces.append((schema, {**account, "rollup_manager": _rollup_manager_label(account, user_id, by_id)}))

    def query(sql, params=None, rollup=False, *, identify=False, area_id=None):
        frames = []
        for schema, account in workspaces:
            if area_id is not None and int(account["id"]) != area_id:
                continue
            with workspace_session(engine, schema) as session:
                frame = read_query(sql, params, session=session)
            if identify:
                frame["_area_id"] = int(account["id"])
            frame.insert(0, "Roll-Up Manager", account["rollup_manager"])
            frame.insert(1, "Managed Area", _account_label(account))
            frame.insert(2, "Managed Email", account["email"])
            frames.append(frame)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def manager_data():
        counts = []
        for schema, account in workspaces:
            with workspace_session(engine, schema) as session:
                counts.append(workspace_operational_counts(account, session, schema, current_only=True))
        return pd.DataFrame(counts)

    return query, unavailable, manager_data


def report_revision(report):
    """Bind paged details and downloads to the reviewed output, excluding generation time."""
    import hashlib
    import json

    metadata = {key: value for key, value in report.items() if key not in {"tables", "generated_at"}}
    digest = hashlib.sha256(json.dumps(metadata, default=str, sort_keys=True).encode())
    for name, table in report["tables"].items():
        digest.update(json.dumps([name, list(table.columns)], default=str).encode())
        for start in range(0, len(table), 1000):
            rows = table.iloc[start:start + 1000]
            digest.update(rows.to_json(orient="values", date_format="iso", date_unit="ns", double_precision=15).encode())
    return digest.hexdigest()


def preview(report):
    return {
        **report,
        "revision": report_revision(report),
        "tables": [report_detail(report, name, 1) for name in report["tables"]],
    }


def report_detail(report, name, page):
    if not isinstance(name, str) or name not in report["tables"]:
        raise ValueError("Choose a detail table in this report.")
    if type(page) is not int or not 1 <= page <= 10000:
        raise ValueError("Choose a valid report detail page.")
    frame = report["tables"][name]
    offset = (page - 1) * 25
    return {"name": name, "columns": frame.columns.tolist(), "rows": json_records(frame.iloc[offset:offset + 25]),
            "total": len(frame), "page": page}


PM_TARGETS = {
    "technician": "Technician", "work_order_number": "Work order number", "store_number": "Store number",
    "category": "Category or description", "status": "Status", "days_open": "Days open",
    "date_opened": "Date opened", "completed_date": "Completed date", "notes": "Notes",
}
PM_UPLOAD_LIMIT = 10 * 1024**2


def import_weekly_pm(session, filename, payload, params, actor):
    from hashlib import sha256
    from io import BytesIO
    import json
    from pathlib import PurePath
    from zipfile import BadZipFile, ZipFile
    from xml.etree.ElementTree import ParseError

    from openpyxl.utils.exceptions import InvalidFileException
    from sqlalchemy import text

    from src import pm_weekly_import
    from src.react_undo import track_operation
    from src.models import AuditLog
    from src.react_territories import TerritoryConflict

    extension = PurePath(filename).suffix.lower()
    if extension not in {".xlsx", ".csv"}:
        raise ValueError("Upload an XLSX or CSV weekly PM report.")
    try:
        week = date.fromisoformat(params.get("week", ""))
        selected = json.loads(params.get("mapping", "{}"))
    except (ValueError, TypeError) as error:
        raise ValueError("Choose a valid week ending date and column mapping.") from error
    file = BytesIO(payload)
    file.name = filename
    try:
        if extension == ".xlsx":
            with ZipFile(BytesIO(payload)) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024**2:
                    raise ValueError("The workbook exceeds the uncompressed size limit.")
        incoming = pm_weekly_import.read_pm_upload(file)
    except (BadZipFile, InvalidFileException, OSError, EOFError, KeyError, ParseError, UnicodeError):
        raise ValueError("The weekly PM workbook could not be read.") from None
    if len(incoming) > 50000 or len(incoming.columns) > 250:
        raise ValueError("Choose a file with up to 50,000 rows and 250 columns.")
    columns = [str(column) for column in incoming.columns]
    if (not isinstance(selected, dict) or any(key not in PM_TARGETS or type(index) is not int
                                                or not 0 <= index < len(columns) for key, index in selected.items())):
        raise ValueError("Map only columns present in this workbook.")
    defaults = {target: columns.index(source) for target in PM_TARGETS
                if (source := pm_weekly_import.pm_default_column(columns, target)) in columns}
    selected = selected or defaults
    normalized = pm_weekly_import.normalize_pm_columns(incoming)
    for target, index in selected.items():
        normalized[target] = incoming.iloc[:, index]
    save = params.get("confirm") == "true"
    if save:
        session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('weekly_pm_import'))"))
    employees = read_query(
        "select id, full_name, employee_number from employees where active = true order by full_name, id",
        session=session,
    )
    _, lookup = pm_weekly_import.employee_lookup(employees)
    matched = sum(pm_weekly_import.match_employee(row, lookup) is not None
                  and bool(pm_weekly_import.clean_text(row.get("work_order_number")))
                  for row in normalized.to_dict("records"))
    missing = sorted({"technician", "work_order_number"} - set(normalized.columns))
    digest = sha256(payload)
    digest.update(json.dumps([str(week), selected, employees.to_dict("records")], sort_keys=True).encode())
    signature = digest.hexdigest()
    if save:
        if signature != params.get("review"):
            raise TerritoryConflict("The workbook, mapping, week, or employee lookup changed. Preview again.")
        if missing or not matched:
            raise ValueError("Map the required columns and check that the file contains work orders for active employees.")
        track_operation(session, "pm_completion_report_rows", "Import weekly PM report")
        summary = pm_weekly_import.import_pm_report(session, normalized, week, employees)
        session.add(AuditLog(action_type="pm completion report imported", table_name="pm_completion_report_rows",
                             description=f"Week ending {week}, {summary['matched']} matched rows. Actor: {actor}"))
        session.commit()
        return summary
    return {
        "columns": columns, "mapping": selected, "fields": PM_TARGETS, "missing": missing,
        "row_count": len(normalized), "matched": matched, "preview": json_records(normalized.head(25)),
        "review": signature,
    }
