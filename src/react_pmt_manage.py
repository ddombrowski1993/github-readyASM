"""Scoped review and manual changes for published PMT routes."""
from datetime import date
from functools import partial
from hashlib import sha256
import json

import pandas as pd
from sqlalchemy import select

from src import pmt_schedule_reader as reader, pmt_schedule_writes as writes
from src.models import AuditLog, Employee, PMTScheduleRun, ScheduleItem, Store
from src.pmt_carryover import lock_import_writes
from src.pmt_reconciliation import pmt_manage_run_items
from src.react_territories import TerritoryConflict
from src.react_workflows import json_records

STATUSES = ("Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay", "Not Completed",
            "Completed", "Skipped", "Cancelled")


def published(session):
    return json_records(reader.read_query("""
        select id, run_name, cycle_start, cycle_end from pmt_schedule_runs
        where lower(trim(status)) = 'published' order by created_at desc, id desc
    """, session=session))


def _version(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def cleanup_review(session, run):
    raw = pmt_manage_run_items(run.id, query=partial(reader.read_query, session=session))
    fields = ["schedule_item_id", "schedule_date", "sequence_number", "technician", "assigned_technician",
              "store_number", "city", "state", "status", "schedule_source", "notes", "employee_id", "store_id"]
    rows = json_records(raw.reindex(columns=fields).sort_values("schedule_item_id"))
    outside = []
    counts = {}
    for row in rows:
        status = reader.normalize_schedule_status(row["status"])
        counts[status] = counts.get(status, 0) + 1
        row["schedule_date"] = row["schedule_date"][:10]
        if not run.cycle_start.isoformat() <= row["schedule_date"] <= run.cycle_end.isoformat():
            outside.append({**row, "active": status in reader.PMT_ACTIVE_STATUSES})
    return {"outside": outside, "total": len(rows), "breakdown": counts, "raw_version": _version(rows)}


def route(session, run_id, *, lock=False):
    run = session.get(PMTScheduleRun, run_id, with_for_update=lock)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published plan. Historical schedules are read-only.")
    if lock:
        session.execute(select(ScheduleItem.id).where(
            ScheduleItem.pmt_schedule_run_id == run_id, ScheduleItem.work_type == "PMT",
        ).order_by(ScheduleItem.id).with_for_update()).all()
    frame = reader.get_current_active_pmt_schedule_rows(run_id, include_completed=True, session=session)
    active = frame[reader.pmt_active_item_mask(frame)]
    completed = frame[reader.pmt_completed_item_mask(frame)]
    assignments = reader.current_assignments_from_database(session)
    owner = dict(assignments[["store_id", "employee_id"]].itertuples(index=False, name=None))
    ids = set(active["store_id"].dropna())
    fields = ["schedule_item_id", "employee_id", "technician", "schedule_date", "sequence_number",
              "store_id", "store_number", "city", "state", "latitude", "longitude", "status", "notes"]
    rows = json_records(frame.reindex(columns=fields).sort_values(
        ["employee_id", "schedule_date", "sequence_number", "schedule_item_id"]
    ))
    for row in rows:
        row["schedule_date"] = row["schedule_date"][:10]
        row["editable"] = (row["employee_id"] is not None and owner.get(row["store_id"]) == row["employee_id"]
                           and reader.normalize_schedule_status(row["status"]) in reader.PMT_ACTIVE_STATUSES)
    manual = int(completed["notes"].fillna("").astype(str).str.contains("completed on", case=False, regex=False).sum())
    result = {
        "id": run.id, "name": run.run_name, "start": run.cycle_start.isoformat(), "end": run.cycle_end.isoformat(),
        "cleanup": cleanup_review(session, run),
        "rows": rows, "statuses": STATUSES, "counts": {
            "stores": len(ids), "active": len(active), "technicians": int(active["employee_id"].nunique()),
            "missing": len(set(owner) - ids), "manual": manual, "other_completed": len(completed) - manual,
        },
    }
    return {**result, "version": _version(result)}


def cleanup(session, run_id, data, actor, action):
    if data.get("confirm") is not True or action not in ("archive-outside", "delete-plan"):
        raise ValueError("Confirm the selected cleanup action.")
    deleting = action == "delete-plan"
    if deleting and data.get("confirmation") != "DELETE":
        raise ValueError("Type DELETE to confirm removal of the entire plan.")
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter a cleanup note of up to 8,000 characters.")
    lock_import_writes(session)
    plan = route(session, run_id, lock=True)
    if data.get("version") != plan["version"]:
        raise TerritoryConflict("The plan changed. Reload it and review the affected records again.")
    if session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.pmt_schedule_run_id == run_id,
        (ScheduleItem.work_type != "PMT") | ScheduleItem.work_type.is_(None),
    ).limit(1)):
        raise TerritoryConflict("This plan contains work from another service. No changes were made.")
    if deleting:
        ids = list(session.scalars(select(ScheduleItem.id).where(ScheduleItem.pmt_schedule_run_id == run_id)))
        if len(ids) != plan["cleanup"]["total"]:
            raise TerritoryConflict("The total stop count changed. Reload the plan.")
    else:
        ids = [row["schedule_item_id"] for row in plan["cleanup"]["outside"] if row["active"]]
        if not ids or data.get("ids") != ids:
            raise TerritoryConflict("Review all active stops outside this period before archiving them.")
    snapshots = writes.create_pmt_reconciliation_snapshots(
        session, ids, notes, purpose="plan deletion" if deleting else "out-of-period cleanup", actor=actor,
    )
    if ids and snapshots != 1:
        raise TerritoryConflict("The schedule could not be preserved. No changes were made.")
    count = (writes.delete_pmt_schedule_run_in_session(session, run_id) if deleting
             else writes.archive_outside_period_in_session(session, run_id, ids, notes))
    if count != len(ids):
        raise TerritoryConflict("The reviewed stops changed. Nothing was saved.")
    session.add(AuditLog(action_type="pmt schedule run deleted" if deleting else "pmt out-of-period rows archived",
                         table_name="pmt_schedule_runs", record_id=run_id,
                         description=f"{actor} · {plan['name']} · {count} stops. {notes}".strip()))
    session.commit()
    return {"name": plan["name"], "action": action, "count": count, "snapshots": snapshots}


def change(session, run_id, data, actor, *, save):
    edits = data.get("edits")
    if (not isinstance(edits, list) or not 1 <= len(edits) <= 1000
            or any(not isinstance(row, dict) or type(row.get("id")) is not int for row in edits)
            or len({row["id"] for row in edits}) != len(edits)):
        raise ValueError("Select 1 to 1,000 distinct stops to update.")
    if save:
        lock_import_writes(session)
        store_ids = select(ScheduleItem.store_id).where(ScheduleItem.pmt_schedule_run_id == run_id,
                                                        ScheduleItem.work_type == "PMT")
        employees = select(Store.assigned_pmt_employee_id).where(Store.id.in_(store_ids))
        session.execute(select(Employee.id).where(Employee.id.in_(employees)).order_by(Employee.id).with_for_update()).all()
        session.execute(select(Store.id).where(Store.id.in_(store_ids)).order_by(Store.id).with_for_update()).all()
    current = route(session, run_id, lock=save)
    if current["version"] != data.get("version"):
        raise TerritoryConflict("Stops or assignments changed. Refresh the plan and review the changes again.")
    available = {row["schedule_item_id"]: row for row in current["rows"] if row["editable"]}
    updates, removals, preview = [], [], []
    for edit in edits:
        item = available.get(edit["id"])
        if not item:
            raise TerritoryConflict("Only active stops still assigned to the scheduled PMT can be changed.")
        change_row = {"id": edit["id"], "store": item["store_number"], "technician": item["technician"],
                      "before": f"{item['schedule_date']} · #{item['sequence_number']} · {item['status']}"}
        if edit.get("remove") is True:
            removals.append(edit["id"])
            preview.append({**change_row, "after": "Remove from schedule", "notes": item["notes"]})
            continue
        try:
            scheduled = date.fromisoformat(edit.get("date"))
        except (TypeError, ValueError):
            raise ValueError("Choose a valid date for every stop.") from None
        if not current["start"] <= scheduled.isoformat() <= current["end"]:
            raise ValueError("Select a date within this schedule period.")
        sequence, status, notes = edit.get("sequence"), edit.get("status"), edit.get("notes", "")
        if type(sequence) is not int or not 1 <= sequence <= 2147483647 or status not in STATUSES:
            raise ValueError("Select a supported PMT status and positive stop number.")
        if not isinstance(notes, str) or len(notes) > 8000:
            raise ValueError("Enter notes of at most 8,000 characters.")
        notes = notes.strip() or item["notes"] or ""
        if (scheduled.isoformat(), sequence, status, notes) == (
            item["schedule_date"], item["sequence_number"], item["status"], item["notes"] or ""
        ):
            continue
        updates.append({"schedule_item_id": edit["id"], "schedule_date": scheduled, "sequence_number": sequence,
                        "status": status, "notes": notes})
        preview.append({**change_row, "after": f"{scheduled} · #{sequence} · {status}", "notes": notes})
    if not preview:
        raise ValueError("Make a change before reviewing this plan.")
    if len({available[edit["id"]]["employee_id"] for edit in edits}) != 1:
        raise ValueError("Edit one technician’s route at a time.")
    _validate_changes(session, current, updates, removals)
    signature = _version([current["version"], preview])
    if not save:
        return {"rows": preview, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("Review and confirm the exact changes before saving.")
    snapshots = writes.create_pmt_reconciliation_snapshots(
        session, [row["id"] for row in preview], "Manual PMT schedule changes", purpose="manual edits", actor=actor,
    )
    if snapshots != 1:
        raise TerritoryConflict("The previous schedule could not be preserved. Refresh before editing.")
    count = writes.save_manual_pmt_schedule_edits_in_session(session, pd.DataFrame(updates))
    deleted = writes.delete_pmt_schedule_items_in_session(session, removals) if removals else 0
    if count + deleted != len(preview):
        raise TerritoryConflict("Some stops changed. No edits were saved.")
    session.add(AuditLog(action_type="pmt manual schedule order updated", table_name="pmt_schedule_runs",
                         record_id=run_id, description=f"{actor} updated {count} stops and removed {deleted}. "
                         f"Reviewed item IDs: {[row['id'] for row in preview]}"))
    session.commit()
    return {"updated": count, "removed": deleted, "snapshots": snapshots}


def _validate_changes(session, current, updates, removals):
    changes = {row["schedule_item_id"]: row for row in updates}
    positions, moved = {}, {}
    for row in current["rows"]:
        identifier = row["schedule_item_id"]
        if identifier in removals or not row["editable"]:
            continue
        edit = changes.get(identifier)
        month = row["schedule_date"][:7]
        order = row["sequence_number"]
        if edit:
            if edit["status"] in ("Cancelled", "Skipped"):
                continue
            next_month = edit["schedule_date"].isoformat()[:7]
            if month != next_month:
                moved[row["store_id"]] = next_month
            month, order = next_month, edit["sequence_number"]
        key = (row["employee_id"], month, order)
        if key in positions and (identifier in changes or positions[key] in changes):
            raise ValueError("Two stops share a position in this month. Review the route order.")
        positions[key] = identifier
    if moved:
        existing = session.execute(writes.pmt_new_cycle_conflicts(
            [], date.fromisoformat(current["start"]), date.fromisoformat(current["end"]), list(moved),
        )).mappings()
        for item in existing:
            if item["schedule_date"].isoformat()[:7] == moved[item["store_id"]] and item["item_id"] not in removals:
                raise TerritoryConflict(f"Store {item['store_number']} already has PMT work in that month.")
