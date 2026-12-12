"""Field Planner’s workspace workbook format and table allowlists."""
from datetime import datetime
from io import BytesIO
import ast
import json

import pandas as pd
from sqlalchemy import JSON, Boolean, Date, DateTime, Float, Integer, MetaData, String, Table, select, text

RESTORE_TABLES = (
    "teams", "employees", "stores", "map_areas", "store_assignments", "schedules", "pmt_schedule_runs",
    "pmt_assignment_changes", "deferred_work_orders", "schedule_items", "followups", "followup_options",
    "calloff_pto", "pm_completion_report_rows", "uploaded_files", "reports", "custom_city_anchors", "audit_log",
)
CSV_TABLES = (
    "employees", "teams", "stores", "custom_city_anchors", "schedule_items", "pmt_schedule_runs",
    "pmt_assignment_changes", "followups", "followup_options", "calloff_pto", "deferred_work_orders",
    "pm_completion_report_rows", "uploaded_files", "reports", "audit_log",
)


def normalize_restore_value(value):
    if pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    text_value = str(value).strip() if not isinstance(value, (int, float, bool, datetime)) else value
    if text_value == "":
        return None
    return text_value


def restore_key_columns(table_name, row, columns):
    if "id" in columns and normalize_restore_value(row.get("id")) is not None:
        return ["id"]
    candidates = {
        "stores": ["store_number"],
        "employees": ["employee_number"],
        "teams": ["team_name", "team_type"],
        "schedules": ["schedule_name", "schedule_type", "start_date", "team_id", "employee_id"],
        "pmt_schedule_runs": ["run_name", "cycle_start"],
        "schedule_items": ["schedule_id", "store_id", "work_type", "schedule_date", "employee_id", "team_id"],
        "map_areas": ["area_name", "area_type", "assignment_type", "team_id", "employee_id"],
        "store_assignments": ["store_id", "assignment_type", "employee_id", "team_id"],
        "deferred_work_orders": ["work_order_number"],
        "followup_options": ["option_type", "option_value"],
        "custom_city_anchors": ["city", "state"],
    }
    key_cols = [column for column in candidates.get(table_name, []) if column in columns and normalize_restore_value(row.get(column)) is not None]
    if table_name == "employees" and not key_cols and "full_name" in columns and normalize_restore_value(row.get("full_name")) is not None:
        key_cols = ["full_name"]
    return key_cols


def restore_status_for_row(table_name, row):
    if table_name != "schedule_items":
        return row
    status = str(row.get("status") or "").strip()
    if status:
        return row
    row["status"] = "Scheduled"
    return row


def typed_restore_value(column, value):
    value = normalize_restore_value(value)
    if value is None:
        return None
    kind = column.type
    if isinstance(kind, JSON) and isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return ast.literal_eval(value)
    if isinstance(kind, Boolean):
        normalized = str(value).lower()
        if normalized not in {"true", "false", "1", "0"}:
            raise ValueError("A backup boolean value is invalid.")
        return normalized in {"true", "1"}
    if isinstance(kind, Integer):
        identifier = int(value)
        if not isinstance(value, str) and value != identifier:
            raise ValueError("A backup integer value is invalid.")
        return identifier
    if isinstance(kind, Float):
        return float(value)
    if isinstance(kind, DateTime) and isinstance(value, str):
        return datetime.fromisoformat(value)
    if isinstance(kind, Date) and isinstance(value, (str, datetime)):
        return value.date() if isinstance(value, datetime) else datetime.fromisoformat(value).date()
    if isinstance(kind, String):
        return str(value)
    return value


def merge_workspace_backup(connection, upload, schema, names):
    """Merge legacy workbook rows in one workspace transaction."""
    metadata = MetaData()
    for name in names:
        Table(name, metadata, schema=schema, autoload_with=connection, resolve_fks=False)
    summary = []
    pending_drop_ships = {}
    quote = connection.dialect.identifier_preparer.quote
    with pd.ExcelFile(upload, engine="openpyxl") as workbook:
        for name in RESTORE_TABLES:
            if name not in names:
                continue
            table = metadata.tables[f"{schema}.{name}"]
            frame = workbook.parse(name, dtype=object).fillna("")
            columns = [field for field in frame.columns if field in table.c]
            created = updated = skipped = 0
            explicit_ids = False
            for raw in frame.to_dict("records"):
                row = restore_status_for_row(name, {key: typed_restore_value(table.c[key], raw[key]) for key in columns})
                keys = restore_key_columns(name, row, columns)
                if not keys:
                    skipped += 1
                    continue
                criteria = [table.c[key] == row[key] for key in keys]
                existing = connection.scalar(select(table.c.id).where(*criteria).limit(1))
                # The employee can point to a store that in turn references this
                # employee. Bind the optional store link after importing both.
                drop_ship = row.pop("drop_ship_store_id", None) if name == "employees" else None
                if existing is not None:
                    if name == "audit_log":
                        skipped += 1
                        continue
                    if name == "uploaded_files":
                        metadata_row = connection.execute(select(table).where(table.c.id == existing)).mappings().one()
                        if any(row.get(key) is not None and row[key] != metadata_row[key] for key in (
                            "related_table", "related_id", "file_name", "file_type", "file_path_or_url"
                        )):
                            raise AttachmentConflict("The workbook would relink or rename an existing attachment. Check the uploaded_files sheet.")
                    changes = {key: value for key, value in row.items() if key not in keys and key != "id" and value is not None}
                    if changes:
                        connection.execute(table.update().where(table.c.id == existing).values(**changes))
                    updated += 1
                else:
                    inserted = connection.execute(table.insert().values(**{key: value for key, value in row.items() if value is not None}))
                    existing = inserted.inserted_primary_key[0]
                    explicit_ids |= row.get("id") is not None
                    created += 1
                if drop_ship is not None:
                    pending_drop_ships[existing] = drop_ship
            if explicit_ids:
                qualified = f"{quote(schema)}.{quote(name)}"
                connection.execute(text(f"""
                    select setval(seq, greatest((select max(id) from {qualified}), coalesce(pg_sequence_last_value(seq), 0)))
                    from (select cast(pg_get_serial_sequence(:table, 'id') as regclass) as seq) sequence
                    where seq is not null
                """), {"table": qualified})
            summary.append({"Table": name, "Created": created, "Updated": updated, "Skipped": skipped})
    if pending_drop_ships:
        employees = metadata.tables[f"{schema}.employees"]
        for employee, store in pending_drop_ships.items():
            connection.execute(employees.update().where(employees.c.id == employee).values(drop_ship_store_id=store))
    return summary


class AttachmentConflict(ValueError):
    """The uploaded workbook disagrees with a retained file identity."""


def workspace_restore_preview(upload, columns_for, ids_for):
    """Describe recognized sheets without changing the destination."""
    rows = []
    with pd.ExcelFile(upload, engine="openpyxl") as workbook:
        for sheet in workbook.sheet_names:
            if sheet not in RESTORE_TABLES:
                continue
            frame = workbook.parse(sheet, dtype=object).fillna("")
            usable = set(frame.columns).intersection(columns_for(sheet))
            required = {"stores": {"store_number"}, "schedule_items": {"schedule_date"}}.get(sheet, set())
            missing = sorted(required - usable)
            matches = int(frame["id"].astype(str).isin(ids_for(sheet)).sum()) if "id" in usable else 0
            rows.append({
                "Table": sheet, "Rows Found": len(frame), "Importable Columns": len(usable),
                "Existing ID Matches": matches, "New / Natural-Key Review": len(frame) - matches,
                "Missing Required Columns": ", ".join(missing), "Ready": bool(usable) and not missing,
            })
    return pd.DataFrame(rows)


def workspace_backup_bytes(read_table, workspace):
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        manifest = pd.DataFrame([{
            "backup_type": "Field Planner Workspace Backup",
            "workspace": workspace,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "restore_note": "Import this workbook from Settings > Backup to restore/merge stores, assignments, schedules, and history.",
        }])
        manifest.to_excel(writer, index=False, sheet_name="_manifest")
        for table in RESTORE_TABLES:
            frame = read_table(table)
            if frame.empty:
                continue
            for column in frame.select_dtypes(include=["datetimetz"]):
                frame[column] = frame[column].map(lambda value: value.isoformat() if pd.notna(value) else None)
            frame.to_excel(writer, index=False, sheet_name=table)
        for sheet in writer.sheets.values():
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    return buffer.getvalue()
