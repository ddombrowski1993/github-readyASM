"""Preview and commit existing PMT schedules from a single authorized workspace."""
from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PurePath
from zipfile import ZipFile

import pandas as pd
from sqlalchemy import func, select

from src import pmt_imports as imports, pmt_schedule_reader as reader, pmt_schedule_writes as writes
from src.models import AuditLog, Employee, PMTScheduleRun, Store
from src.react_pmt_guards import lock as lock_import_writes, publication_holds
from src.pmt_planning import add_months, first_workday, month_start
from src.react_territories import TerritoryConflict
from src.react_undo import track_schedule_changes
from src.react_workflows import json_records


def read_sheet(filename, payload, selected, header_row=1):
    if type(header_row) is not int or not 1 <= header_row <= 30:
        raise ValueError("Choose a header row from 1 to 30.")
    ext = PurePath(filename).suffix.lower()
    if ext not in {".xlsx", ".xlsm", ".xls", ".csv"}:
        raise ValueError("Choose an XLSX, XLSM, XLS or CSV schedule.")
    try:
        if ext == ".csv":
            sheets = ["CSV file"]
            frame = pd.read_csv(BytesIO(payload), dtype=str, nrows=20001, skiprows=header_row - 1)
        else:
            if ext != ".xls":
                with ZipFile(BytesIO(payload)) as archive:
                    if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024**2:
                        raise ValueError()
            with pd.ExcelFile(BytesIO(payload), engine="xlrd" if ext == ".xls" else "openpyxl") as book:
                sheets = book.sheet_names
                frame = book.parse(selected or sheets[0], dtype=str, nrows=20001, skiprows=header_row - 1)
    except Exception:
        raise ValueError("Cannot read this sheet. Check the format, sheet name and workbook size.") from None
    if len(frame) > 20000 or len(frame.columns) > 250:
        raise ValueError("Select a populated sheet with up to 20,000 rows and 250 columns.")
    frame.columns = frame.columns.map(str)
    if frame.columns.has_duplicates or (selected and selected not in sheets):
        raise ValueError("Check the sheet and give each column a unique name.")
    return frame.fillna(""), sheets, selected or sheets[0]


def schedule(session, schema, actor, filename, payload, options):
    save = options.get("confirm") is True
    handoff = options.get("assignment")
    if handoff is not None:
        from src.react_pmt_assignments import assignment_sheet

        if not isinstance(handoff, dict) or set(handoff) - {"technician_name", "store_number"}:
            raise ValueError("Check the assignment workbook columns.")
        _, choices, sheet, item = assignment_sheet(filename, payload, options.get("sheet"))
        raw, sheets = item["df"], list(choices)
    else:
        raw, sheets, sheet = read_sheet(filename, payload, options.get("sheet"), options.get("header_row", 1))
        if raw.empty:
            if save:
                raise ValueError("Select a populated sheet before publishing.")
            return {"sheets": sheets, "sheet": sheet, "columns": [], "mapping": {}, "total": 0,
                    "header_row": options.get("header_row", 1),
                    "missing": "No rows below the header. Choose another sheet or header row."}
    columns = raw.columns.tolist()
    fields = imports.SCHEDULE_COLUMN_CANDIDATES
    mapping = options.get("mapping")
    if mapping is None:
        mapping = {field: imports.best_column(columns, field, "schedule") for field in fields}
        if imports.column_key(mapping["status"]) == "state":
            mapping["status"] = ""
        if handoff:
            mapping.update(handoff)
    if (not isinstance(mapping, dict) or not set(mapping).issubset(fields)
            or any(v not in ["", *columns] for v in mapping.values())):
        raise ValueError("Check the schedule column mapping.")
    mapped = [value for value in mapping.values() if value]
    result = {"sheets": sheets, "sheet": sheet, "columns": columns, "mapping": mapping, "total": len(raw)}
    if handoff is None:
        result["header_row"] = options.get("header_row", 1)
    if (not mapping.get("technician_name") or not mapping.get("store_number")
            or not (mapping.get("schedule_date") or mapping.get("schedule_month")) or len(set(mapped)) != len(mapped)):
        if save:
            raise ValueError("Complete the schedule mapping first.")
        return {**result, "missing": "Choose distinct technician, store and date or month columns."}
    if save:
        lock_import_writes(session)
    query = partial(reader.read_query, session=session)
    def match():
        employees = query("select id, full_name from employees where active=true order by full_name, id")
        return imports.normalize_existing_pmt_schedule_upload(
            raw, mapping, employees=employees, query=query, first_workday=partial(first_workday, query=query),
            check_matches=True,
        )

    normalized, issues = match()
    result.update({"problems": json_records(issues), "ready": len(normalized)})
    if normalized.empty:
        if save:
            raise ValueError("No valid schedule rows to import.")
        return result
    store_ids = sorted(set(normalized["store_id"].astype(int).tolist()))
    employee_ids = sorted(set(normalized["employee_id"].astype(int).tolist()))
    if save:
        for model, ids in ((Employee, employee_ids), (Store, store_ids)):
            session.execute(select(model.id).where(model.id.in_(ids)).order_by(model.id).with_for_update()).all()
        # Re-evaluate after obtaining row locks so edits during the upload cannot change the reviewed matches.
        locked, warnings = match()
        if not normalized.equals(locked) or not issues.equals(warnings):
            raise TerritoryConflict("A matching employee, store or date changed. Preview again.")
    return finish(session, schema, actor, payload, options, result, normalized, store_ids, employee_ids)


def finish(session, schema, actor, payload, options, result, normalized, store_ids, employee_ids):
    start = month_start(normalized.schedule_date.min())
    last = month_start(normalized.schedule_date.max())
    title = options.get("title") or f"Imported PMT Schedule {reader.month_label(start)} - {reader.month_label(last)}"
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError("Enter a schedule name of up to 200 characters.")
    title = title.strip()
    blocks = []
    if session.scalar(select(PMTScheduleRun.id).where(func.lower(PMTScheduleRun.run_name) == title.lower()).limit(1)):
        blocks.append("This run name already exists. Give the import a distinct name.")
    if any("inactive" in issue["Problem"] for issue in result["problems"]):
        blocks.append("Remove inactive stores before importing.")
    if normalized.status.str.len().max() > 80 or normalized.status.str.contains("\x00").any() or normalized.notes.str.contains("\x00").any():
        blocks.append("Check notes and statuses. Status is limited to 80 characters.")
    live = normalized[reader.pmt_active_item_mask(normalized) | reader.pmt_completed_item_mask(normalized)]
    duplicates = live[live.duplicated(["store_id", "month_start"], keep=False)]
    for row in duplicates.drop_duplicates(["store_id", "month_start"]).itertuples():
        blocks.append(f"Store {row.store_number} has more than one technician for {row.month}.")
    keys = set(zip(live.store_id, live.month_start))
    for saved in session.execute(writes.pmt_new_cycle_conflicts(
        [], start, add_months(last, 1) - timedelta(days=1), store_ids,
    )).mappings():
        if (saved["store_id"], month_start(saved["schedule_date"])) in keys:
            blocks.append(f"Store {saved['store_number']} · {saved['schedule_date']} · {saved['saved_schedule']} already has work.")
    active = normalized[reader.pmt_active_item_mask(normalized)]
    revision, holds = publication_holds(session,active)
    blocks.extend(holds)
    result.update({"title": title, "technicians": len(employee_ids), "stores": len(store_ids), "blocked": blocks})
    signature = sha256(json.dumps([revision, schema, actor, sha256(payload).hexdigest(), result, json_records(normalized)],
                                  sort_keys=True).encode()).hexdigest()
    if options.get("confirm") is not True:
        return {**result, "signature": signature, "rows": json_records(normalized.head(100)[[
            "technician", "month", "month_only", "schedule_date", "sequence_number", "store_number", "city", "state", "status", "notes",
        ]])}
    if blocks or options.get("signature") != signature:
        raise TerritoryConflict("Schedule details or conflicts changed. Preview the file again.")
    if result["problems"] and options.get("acceptWarnings") is not True:
        raise ValueError("Review and acknowledge all skipped rows before importing.")

    def audit(action, table, identifier, description):
        session.add(AuditLog(action_type=action, table_name=table, record_id=identifier,
                             description=f"{actor} · {description} · {len(result['problems'])} import warnings"))

    track_schedule_changes(session, "Import existing PMT schedule", publication=True)
    saved = imports.import_existing_pmt_schedule(
        normalized, title, session_scope=lambda: nullcontext(session), log_action=audit, actor=actor[:160],
    )
    session.commit()
    return {**saved, "title": title}
