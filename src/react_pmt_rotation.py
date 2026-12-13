"""Review and persist PMT rotation gaps in the authenticated workspace."""
from functools import partial

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src import pmt_rotation as rotation
from src.models import AuditLog, PMTScheduleBacklog, PMTScheduleRun, ScheduleItem
from src.pmt_carryover import lock_import_writes
from src.pmt_planning import add_months, month_start
from src.pmt_reconciliation import pmt_report_excel
from src.pmt_schedule_reader import month_label, read_query
from src.pmt_schedule_writes import create_pmt_reconciliation_snapshots, normalize_run_status
from src.react_pmt_manage import _version
from src.react_pmt_planning import calendar_month
from src.react_territories import TerritoryConflict
from src.react_undo import track_schedule_changes
from src.react_workflows import json_records

STATUSES = ("Not Scheduled", "Not Completed", "Carryover", "Overdue", "Skipped", "Completed", "Cancelled", "Scheduled")


def review(session, data, operation, actor):
    saving = operation in ("rotation-save", "rotation-edit")
    if saving:
        if data.get("confirm") is not True:
            raise ValueError("Confirm the reviewed rotation changes first.")
        lock_import_writes(session)
    query = partial(read_query, session=session)
    run_id = data.get("run")
    if run_id is not None:
        if type(run_id) is not int:
            raise ValueError("Choose a published PMT schedule.")
        run = session.get(PMTScheduleRun, run_id, with_for_update=saving)
        if not run or normalize_run_status(run.status) != "published":
            raise TerritoryConflict("This schedule is no longer published.")
        start, months = month_start(run.cycle_start), run.months
        gaps = rotation.pmt_stores_not_in_run(run.id, query=query)
        name = f"PMT schedule #{run_id} · {run.run_name}"
    else:
        start = calendar_month(data.get("start"))
        months = data.get("months")
        if type(months) is not int or months not in (1, 2, 3, 4, 5, 6, 9, 12):
            raise ValueError("Check one to six, nine or twelve months.")
        gaps = rotation.pmt_rotation_gaps_for_period(start, months, query=query)
        name = f"Detected from {month_label(start)} through {month_label(add_months(start, months - 1))}"

    if saving:
        session.execute(select(PMTScheduleBacklog.id).where(
            PMTScheduleBacklog.status.in_(rotation.PMT_BACKLOG_OPEN_STATUSES)
        ).order_by(PMTScheduleBacklog.id).with_for_update()).all()
    backlog = rotation.pmt_carryover_report(query=query)
    combined = rotation.combined_carryover(backlog, gaps) if run_id is None else backlog
    result = {
        "name": name, "run": run_id, "summary": json_records(rotation.pmt_rotation_gap_summary(start, months, query=query)),
        "gaps": json_records(gaps), "backlog": json_records(combined), "statuses": STATUSES,
    }
    # Include original IDs even when the legacy combined display coalesces identical rows.
    metadata = query("""
        select id, pmt_schedule_run_id, employee_id, store_id, updated_at from pmt_schedule_backlog
        where status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped') order by id
    """)
    signature = _version([result, json_records(backlog), json_records(metadata)])
    if operation == "rotation":
        return {**result, "signature": signature}
    if data.get("signature") != signature:
        raise TerritoryConflict("Assignments, stops or backlog changed. Refresh this review before continuing.")
    if operation == "rotation-export":
        return pmt_report_excel(gaps)
    if operation == "rotation-backlog":
        return pmt_report_excel(combined)
    if not saving:
        raise ValueError("Choose a rotation operation.")
    label = "Edit PMT carryover" if operation == "rotation-edit" else "Save PMT rotation gaps"
    track_schedule_changes(session, label, pmt_run=[run_id] if run_id else [])
    try:
        if operation == "rotation-edit":
            counts = edit_backlog(session, json_records(backlog), data.get("edits"), actor)
            action = "pmt carryover statuses updated"
        else:
            if gaps.empty:
                raise ValueError("There are no rotation gaps to save.")
            if gaps[["store_id", "employee_id"]].isna().any().any():
                raise TerritoryConflict("Resolve missing PMT or store references before saving these gaps.")
            if gaps["reason"].fillna("").str.len().gt(240).any():
                raise ValueError("A gap reason exceeds 240 characters. Shorten the original note before saving.")
            if run_id is not None:
                counts = rotation.save_run_gaps(session, gaps)
                action = "pmt run gaps saved to carryover"
            else:
                counts = rotation.save_pmt_gap_rows(session, gaps, name)
                action = "pmt period gaps saved to carryover"
        session.add(AuditLog(action_type=action, table_name="pmt_schedule_backlog", record_id=run_id,
                             description=f"{actor} · {name} · {counts}"))
        session.commit()
    except IntegrityError:
        session.rollback()
        raise TerritoryConflict("A conflicting backlog record prevents this update. Nothing was saved.") from None
    return counts


def edit_backlog(session, records, edits, actor):
    if not isinstance(edits, list) or not 1 <= len(edits) <= 1000:
        raise ValueError("Review up to 1,000 changed records.")
    allowed = {("backlog", row["backlog_id"]) if row["backlog_id"] else ("stop", row["schedule_item_id"]): row
               for row in records}
    changes = {}
    for item in edits:
        if not isinstance(item, dict) or type(item.get("id")) is not int or item.get("kind") not in ("backlog", "stop"):
            raise ValueError("Select a saved carryover record.")
        key = (item["kind"], item["id"])
        if key in changes or key not in allowed:
            raise TerritoryConflict("This carryover record is no longer available.")
        if item.get("status") not in STATUSES and item.get("status") != allowed[key]["status"]:
            raise ValueError("Select an available carryover status.")
        for field, limit in (("reason", 240 if key[0] == "backlog" else 8000), ("notes", 8000)):
            if not isinstance(item.get(field, ""), str) or len(item.get(field, "")) > limit:
                raise ValueError(f"Enter up to {limit} characters for {field}.")
        changes[key] = item
    stops = [identifier for kind, identifier in changes if kind == "stop"]
    if stops:
        rows = session.execute(select(ScheduleItem, PMTScheduleRun.status).outerjoin(
            PMTScheduleRun, PMTScheduleRun.id == ScheduleItem.pmt_schedule_run_id
        ).where(ScheduleItem.id.in_(stops)).order_by(ScheduleItem.id).with_for_update(of=ScheduleItem)).all()
        if len(rows) != len(stops):
            raise TerritoryConflict("The selected stops changed.")
        for stop, status in rows:
            before = allowed["stop", stop.id]
            if (stop.work_type != "PMT" or stop.status != before["status"]
                    or (stop.completion_notes or "") != before["reason"]
                    or (stop.pmt_schedule_run_id and normalize_run_status(status) != "published")):
                raise TerritoryConflict("Only current PMT exceptions can be edited.")
        runs = {stop.pmt_schedule_run_id for stop, _ in rows if stop.pmt_schedule_run_id}
        if create_pmt_reconciliation_snapshots(session, stops, "Carryover review", purpose="carryover edits", actor=actor) != len(runs):
            raise TerritoryConflict("Could not preserve the original schedules.")
    for (kind, identifier), edit in changes.items():
        record = session.get(PMTScheduleBacklog if kind == "backlog" else ScheduleItem, identifier)
        record.status = edit["status"]
        reason = edit.get("reason", "").strip()
        if kind == "backlog":
            record.reason = reason or record.reason
            record.notes = edit.get("notes", "").strip() or record.notes
        else:
            record.completion_notes = reason or record.completion_notes
    return {"updated": len(changes), "created": 0}
