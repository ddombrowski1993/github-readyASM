"""Original PMT schedule validation and priority-route application."""
from datetime import date, datetime, timedelta
import json

import pandas as pd
from sqlalchemy import func, select, text

from src.models import Employee, PMTScheduleBacklog, PMTScheduleRun, Schedule, ScheduleItem, Store
from src.pmt_carryover import lock_import_writes, validate_route_store_set
from src.pmt_planning import add_months, month_start, priority_route_context
from src.pmt_schedule_reader import (
    PMT_INACTIVE_SOURCES, PMT_SNAPSHOT_SOURCE, MONTH_ONLY_SUFFIX, revised_visit_source, snapshot_visit_source, release_bounds,
    clean, current_assignments_from_database, month_label, normalize_schedule_status, PMT_COMPLETED_STATUSES, normalize_pmt_schedule_rows, pmt_active_item_mask, PMT_ACTIVE_STATUSES, PMT_NON_EDITABLE_RUN_STATUSES,
)

PMT_BACKLOG_OPEN_STATUSES = ["Not Scheduled", "Not Completed", "Carryover", "Overdue", "Skipped"]


def pmt_ordered_month_counts(df, store_column="store_id"):
    if df.empty or "month_start" not in df.columns or store_column not in df.columns:
        return {}
    scoped = df.copy()
    scoped["_month_sort"] = pd.to_datetime(scoped["month_start"], errors="coerce")
    counts = (
        scoped.dropna(subset=["_month_sort"])
        .groupby("_month_sort")[store_column]
        .nunique()
        .sort_index()
        .astype(int)
    )
    return {month_label(month_value.date()): int(count) for month_value, count in counts.items()}


def normalize_pmt_schedule_proposal(proposed_rows, employee_id=None):
    proposal = proposed_rows.copy() if isinstance(proposed_rows, pd.DataFrame) else pd.DataFrame(proposed_rows or [])
    if proposal.empty:
        return proposal
    proposal = proposal.copy()
    if "store_id" not in proposal.columns:
        proposal["store_id"] = pd.NA
    if "Proposed Date" not in proposal.columns:
        proposal["Proposed Date"] = proposal.get("schedule_date", pd.NaT)
    if "Proposed Stop" not in proposal.columns:
        proposal["Proposed Stop"] = proposal.get("sequence_number", pd.NA)
    if "Route Order" not in proposal.columns:
        proposal["Route Order"] = proposal.get("overall_route_order", pd.NA)
    proposal["store_id"] = pd.to_numeric(proposal["store_id"], errors="coerce")
    proposal["Proposed Date"] = pd.to_datetime(proposal["Proposed Date"], errors="coerce")
    proposal["Proposed Stop"] = pd.to_numeric(proposal["Proposed Stop"], errors="coerce")
    proposal["Route Order"] = pd.to_numeric(proposal["Route Order"], errors="coerce")
    proposal = proposal.dropna(subset=["store_id", "Proposed Date"]).copy()
    if proposal.empty:
        return proposal
    proposal["store_id"] = proposal["store_id"].astype(int)
    if employee_id is not None:
        proposal["employee_id"] = int(employee_id)
    elif "employee_id" in proposal.columns:
        proposal["employee_id"] = pd.to_numeric(proposal["employee_id"], errors="coerce")
    else:
        proposal["employee_id"] = pd.NA
    proposal["schedule_date"] = proposal["Proposed Date"].dt.date
    proposal["month_start"] = proposal["Proposed Date"].dt.to_period("M").dt.to_timestamp().dt.date
    proposal["month"] = proposal["month_start"].apply(month_label)
    proposal["monthly_stop_number"] = proposal["Proposed Stop"].fillna(0).astype(int)
    proposal["overall_route_order"] = proposal["Route Order"].fillna(pd.Series(range(1, len(proposal) + 1), index=proposal.index)).astype(int)
    return proposal.sort_values(["schedule_date", "monthly_stop_number", "store_id"]).reset_index(drop=True)


def validate_pmt_schedule_proposal(
    current_rows,
    proposed_rows,
    assignments=None,
    employee_id=None,
    monthly_target=10,
    effective_date=None,
    complete_replacement=False,
    allow_monthly_target_override=False,
):
    proposal = normalize_pmt_schedule_proposal(proposed_rows, employee_id=employee_id)
    failures = []
    warnings = []
    if proposal.empty:
        failures.append("No proposed PMT schedule rows were provided.")
    monthly_target = max(1, int(monthly_target or 10))
    if not proposal.empty:
        duplicate_preview_ids = proposal["store_id"][proposal["store_id"].duplicated()].dropna().astype(int).unique().tolist()
        if duplicate_preview_ids:
            failures.extend([f"store_id {store_id}: duplicate proposed store" for store_id in sorted(duplicate_preview_ids)])
        month_counts = pmt_ordered_month_counts(proposal)
        over_target = {
            month_name: count
            for month_name, count in month_counts.items()
            if int(count) > monthly_target
        }
        if over_target and not allow_monthly_target_override:
            failures.append(f"month counts exceed target {monthly_target}: {over_target}")
        if complete_replacement and not allow_monthly_target_override:
            ordered_month_counts = (
                proposal.groupby("month_start")["store_id"]
                .nunique()
                .sort_index()
                .astype(int)
                .tolist()
            )
            underfilled_months = [
                index + 1
                for index, count in enumerate(ordered_month_counts[:-1])
                if int(count) != monthly_target
            ]
            if underfilled_months:
                failures.append(
                    f"full replacement must fill each month before the final month to target {monthly_target}; underfilled month position(s): {underfilled_months}"
                )
        for month_name, group in proposal.groupby("month", dropna=False):
            stops = group["monthly_stop_number"].dropna().astype(int).tolist()
            expected_stops = list(range(1, len(stops) + 1))
            if sorted(stops) != expected_stops:
                failures.append(f"{month_name}: monthly stop numbers must be 1 through {len(stops)}")
        route_orders = proposal["overall_route_order"].dropna().astype(int).tolist()
        if len(route_orders) != len(set(route_orders)):
            failures.append("Overall route order contains duplicate values.")
        elif sorted(route_orders) != list(range(1, len(route_orders) + 1)):
            failures.append(f"Overall route order must be 1 through {len(route_orders)}.")
    active_current = current_rows.copy() if isinstance(current_rows, pd.DataFrame) else pd.DataFrame()
    if not active_current.empty:
        active_current = active_current[pmt_active_item_mask(active_current)].copy()
        if effective_date is not None and "schedule_date" in active_current.columns:
            active_current = active_current[pd.to_datetime(active_current["schedule_date"], errors="coerce").dt.date >= effective_date].copy()
        if not active_current.empty and "store_id" in active_current.columns:
            active_current["store_id"] = pd.to_numeric(active_current["store_id"], errors="coerce")
            duplicate_active_ids = (
                active_current.dropna(subset=["store_id"])
                .groupby("store_id")["employee_id"]
                .nunique()
                .loc[lambda series: series > 1]
                .index.astype(int)
                .tolist()
            ) if "employee_id" in active_current.columns else []
            if duplicate_active_ids:
                failures.extend([f"store_id {store_id}: duplicate active future schedule across PMTs" for store_id in sorted(duplicate_active_ids)])
            duplicate_row_ids = (
                active_current.dropna(subset=["store_id"])
                .groupby("store_id")
                .size()
                .loc[lambda series: series > 1]
                .index.astype(int)
                .tolist()
            )
            if duplicate_row_ids:
                failures.extend([f"store_id {store_id}: multiple active future schedule rows" for store_id in sorted(duplicate_row_ids)])
    if assignments is not None and not proposal.empty:
        assignment_df = assignments.copy() if isinstance(assignments, pd.DataFrame) else pd.DataFrame(assignments)
        if not assignment_df.empty and {"store_id", "assigned_pmt_employee_id"}.issubset(assignment_df.columns):
            assignment_df["store_id"] = pd.to_numeric(assignment_df["store_id"], errors="coerce")
            assignment_df["assigned_pmt_employee_id"] = pd.to_numeric(assignment_df["assigned_pmt_employee_id"], errors="coerce")
            owner_lookup = assignment_df.dropna(subset=["store_id"]).drop_duplicates("store_id").set_index("store_id")["assigned_pmt_employee_id"].to_dict()
            for _, row in proposal.iterrows():
                assigned_employee_id = owner_lookup.get(int(row["store_id"]))
                proposed_employee_id = scalar_int(row.get("employee_id"), 0)
                if pd.notna(assigned_employee_id) and proposed_employee_id and int(assigned_employee_id) != int(proposed_employee_id):
                    warnings.append(
                        f"store_id {int(row['store_id'])}: current assignment employee_id {int(assigned_employee_id)} differs from proposed employee_id {proposed_employee_id}"
                    )
    return {
        "valid": not failures,
        "failures": failures,
        "warnings": warnings,
        "month_counts": pmt_ordered_month_counts(proposal) if not proposal.empty else {},
        "unique_store_count": int(proposal["store_id"].nunique()) if not proposal.empty else 0,
        "proposal": proposal,
    }


def proposal_assignment_validation_frame(preview_df):
    if preview_df.empty or "store_id" not in preview_df.columns:
        return pd.DataFrame()
    assignment_column = None
    for column in ["assigned_pmt_employee_id", "assigned_employee_id"]:
        if column in preview_df.columns:
            assignment_column = column
            break
    if assignment_column is None:
        return pd.DataFrame()
    assignment_df = preview_df[["store_id", assignment_column]].copy()
    assignment_df = assignment_df.rename(columns={assignment_column: "assigned_pmt_employee_id"})
    assignment_df["store_id"] = pd.to_numeric(assignment_df["store_id"], errors="coerce")
    assignment_df["assigned_pmt_employee_id"] = pd.to_numeric(assignment_df["assigned_pmt_employee_id"], errors="coerce")
    return assignment_df.dropna(subset=["store_id"]).drop_duplicates("store_id")


def validate_saved_pmt_schedule_matches_proposal(
    saved_rows,
    proposed_rows,
    employee_id=None,
    monthly_target=10,
    complete_replacement=False,
    allow_monthly_target_override=False,
):
    proposal = normalize_pmt_schedule_proposal(proposed_rows, employee_id=employee_id)
    saved = saved_rows.copy() if isinstance(saved_rows, pd.DataFrame) else pd.DataFrame()
    failures = []
    if saved.empty and not proposal.empty:
        failures.append("Saved schedule contains no active rows for the proposal.")
    if not saved.empty:
        saved = normalize_pmt_schedule_rows(saved)
        saved = saved[pmt_active_item_mask(saved)].copy()
    if proposal.empty:
        failures.append("No proposed PMT schedule rows were provided.")
    if not proposal.empty and not saved.empty:
        proposal_ids = set(proposal["store_id"].dropna().astype(int).tolist())
        saved_ids = set(saved["store_id"].dropna().astype(int).tolist()) if "store_id" in saved.columns else set()
        missing_ids = proposal_ids - saved_ids
        extra_ids = saved_ids - proposal_ids if complete_replacement else set()
        failures.extend([f"store_id {store_id}: missing active saved row" for store_id in sorted(missing_ids)])
        failures.extend([f"store_id {store_id}: extra active saved row not in proposal" for store_id in sorted(extra_ids)])
        if "store_id" in saved.columns:
            duplicate_saved_ids = saved["store_id"][saved["store_id"].duplicated()].dropna().astype(int).unique().tolist()
            failures.extend([f"store_id {store_id}: duplicate active saved rows" for store_id in sorted(duplicate_saved_ids)])
        saved_by_store = saved.drop_duplicates("store_id").set_index("store_id").to_dict("index") if "store_id" in saved.columns else {}
        for _, row in proposal.iterrows():
            store_id = int(row["store_id"])
            saved_row = saved_by_store.get(store_id)
            if not saved_row:
                continue
            saved_date = scalar_date(saved_row.get("schedule_date"))
            if saved_date != row["schedule_date"]:
                failures.append(f"store_id {store_id}: proposed date {row['schedule_date']} saved date {saved_date}")
            saved_month = month_start(saved_date) if saved_date else None
            if saved_month != row["month_start"]:
                failures.append(f"store_id {store_id}: proposed month {month_label(row['month_start'])} saved month {month_label(saved_month) if saved_month else 'None'}")
            saved_stop = scalar_int(saved_row.get("sequence_number"), 0)
            if saved_stop != int(row["monthly_stop_number"]):
                failures.append(f"store_id {store_id}: proposed stop {int(row['monthly_stop_number'])} saved stop {saved_stop}")
            proposed_employee_id = scalar_int(row.get("employee_id"), 0)
            saved_employee_id = scalar_int(saved_row.get("employee_id"), 0)
            if proposed_employee_id and saved_employee_id and proposed_employee_id != saved_employee_id:
                failures.append(f"store_id {store_id}: proposed employee_id {proposed_employee_id} saved employee_id {saved_employee_id}")
        saved_month_counts = pmt_ordered_month_counts(saved) if {"month_start", "store_id"}.issubset(saved.columns) else {}
        proposed_month_counts = pmt_ordered_month_counts(proposal)
        if complete_replacement and saved_month_counts != proposed_month_counts:
            failures.append(f"month counts proposed {proposed_month_counts} saved {saved_month_counts}")
        monthly_target = max(1, int(monthly_target or 10))
        over_target = {
            month_name: count
            for month_name, count in saved_month_counts.items()
            if int(count) > monthly_target
        }
        if over_target and not allow_monthly_target_override:
            failures.append(f"saved month counts exceed target {monthly_target}: {over_target}")
        if complete_replacement and not allow_monthly_target_override and {"month_start", "store_id"}.issubset(saved.columns):
            ordered_saved_counts = (
                saved.groupby("month_start")["store_id"]
                .nunique()
                .sort_index()
                .astype(int)
                .tolist()
            )
            underfilled_saved_months = [
                index + 1
                for index, count in enumerate(ordered_saved_counts[:-1])
                if int(count) != monthly_target
            ]
            if underfilled_saved_months:
                failures.append(
                    f"saved full replacement must fill each month before the final month to target {monthly_target}; underfilled month position(s): {underfilled_saved_months}"
                )
    return {
        "valid": not failures,
        "failures": failures,
        "saved_month_counts": pmt_ordered_month_counts(saved) if not saved.empty and {"month_start", "store_id"}.issubset(saved.columns) else {},
        "saved_store_count": distinct_store_count(saved) if not saved.empty else 0,
    }


def normalize_run_status(value):
    return clean(value).lower()


def is_editable_pmt_run_status(value):
    return normalize_run_status(value) not in PMT_NON_EDITABLE_RUN_STATUSES


def pmt_run_edit_block_message(run):
    status = clean(getattr(run, "status", "")) or "Current"
    return (
        f"Cannot modify historical PMT schedule run #{getattr(run, 'id', '')} ({status}). "
        "Select the current active schedule or restore the snapshot as a new revision."
    )


def pmt_run_edit_check(session, run_id):
    run = session.get(PMTScheduleRun, int(run_id)) if run_id is not None else None
    if not run:
        return False, "Cannot modify PMT schedule because the selected schedule run was not found."
    if not is_editable_pmt_run_status(getattr(run, "status", "")):
        return False, pmt_run_edit_block_message(run)
    return True, ""


def active_pmt_status_condition(column):
    return func.coalesce(func.nullif(func.lower(func.trim(column)), ""), "scheduled").in_(list(PMT_ACTIVE_STATUSES))


def distinct_store_count(df):
    if df.empty or "store_id" not in df.columns:
        return 0
    return int(df["store_id"].dropna().astype(int).nunique())


def scalar_int(value, default=0):
    parsed = pd.to_numeric(value, errors="coerce")
    if pd.isna(parsed):
        return int(default)
    return int(parsed)


def scalar_date(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def archive_outside_period_in_session(session, run_id, item_ids, reason=""):
    archived = 0
    items = session.scalars(
        select(ScheduleItem).where(
            ScheduleItem.id.in_(item_ids),
            ScheduleItem.pmt_schedule_run_id == int(run_id),
            ScheduleItem.work_type == "PMT",
        )
    ).all()
    for item in items:
        if normalize_schedule_status(item.status) in PMT_COMPLETED_STATUSES:
            continue
        if item.original_schedule_date is None:
            item.original_schedule_date = item.schedule_date
        item.status = "Archived"
        item.schedule_source = "PMT Out-of-Period Cleanup"
        note_parts = [
            clean(item.completion_notes),
            "Archived because this row falls outside the selected PMT schedule run date range.",
        ]
        if reason:
            note_parts.append(clean(reason))
        item.completion_notes = " | ".join([part for part in note_parts if part])
        archived += 1
    run = session.get(PMTScheduleRun, int(run_id))
    if run:
        active_store_count = session.scalar(
            select(func.count(func.distinct(ScheduleItem.store_id))).where(
                ScheduleItem.pmt_schedule_run_id == int(run_id),
                ScheduleItem.work_type == "PMT",
                ScheduleItem.status.in_(("Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay", "Not Completed")),
            )
        )
        run.store_count = int(active_store_count or 0)
    return archived


def delete_pmt_schedule_run_in_session(session, run_id):
    items = session.scalars(select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == int(run_id))).all()
    schedule_ids = {item.schedule_id for item in items}
    for item in items:
        session.delete(item)
    run = session.get(PMTScheduleRun, int(run_id))
    if run:
        run.status = "Deleted"
        run.store_count = 0
    for schedule_id in schedule_ids:
        remaining = session.scalar(select(ScheduleItem.id).where(ScheduleItem.schedule_id == schedule_id))
        if remaining is None:
            schedule = session.get(Schedule, int(schedule_id))
            if schedule:
                session.delete(schedule)
    deleted = len(items)
    return deleted


def save_manual_pmt_schedule_edits_in_session(session, edited_df):
    updated = 0
    for _, row in edited_df.iterrows():
        item_id = scalar_int(row.get("schedule_item_id"), 0)
        if not item_id:
            continue
        item = session.get(ScheduleItem, int(item_id))
        if not item:
            continue
        new_date = scalar_date(row.get("schedule_date")) or item.schedule_date
        new_sequence = max(1, scalar_int(row.get("sequence_number"), item.sequence_number or 1))
        if item.original_schedule_date is None and item.schedule_date != new_date:
            item.original_schedule_date = item.schedule_date
        item.schedule_date = new_date
        item.sequence_number = new_sequence
        item.status = clean(row.get("status", "")) or item.status
        item.cycle_label = month_label(month_start(new_date))
        item.completion_notes = clean(row.get("notes", "")) or item.completion_notes
        updated += 1
    return updated


def delete_pmt_schedule_items_in_session(session, item_ids):
    deleted = 0
    deleted_by_run = {}
    schedule_ids = set()
    items = session.scalars(select(ScheduleItem).where(ScheduleItem.id.in_(item_ids))).all()
    for item in items:
        if item.work_type != "PMT":
            continue
        if item.pmt_schedule_run_id:
            run_id = int(item.pmt_schedule_run_id)
            deleted_by_run[run_id] = deleted_by_run.get(run_id, 0) + 1
        if item.schedule_id:
            schedule_ids.add(int(item.schedule_id))
        session.delete(item)
        deleted += 1
    for run_id, run_deleted in deleted_by_run.items():
        run = session.get(PMTScheduleRun, int(run_id))
        if run:
            run.store_count = max(0, int(run.store_count or 0) - int(run_deleted))
    for schedule_id in schedule_ids:
        remaining = session.scalar(select(ScheduleItem.id).where(ScheduleItem.schedule_id == int(schedule_id)))
        if remaining is None:
            schedule = session.get(Schedule, int(schedule_id))
            if schedule:
                session.delete(schedule)
    return deleted


def resequence_pmt_month(session, run_id, employee_id, month_start_value):
    if run_id is None or employee_id is None or month_start_value is None:
        return 0
    start_value = month_start(month_start_value)
    items = session.scalars(
        select(ScheduleItem)
        .where(
            ScheduleItem.pmt_schedule_run_id == int(run_id),
            ScheduleItem.employee_id == int(employee_id),
            func.upper(func.coalesce(ScheduleItem.work_type, "")).like("%PMT%"),
            active_pmt_status_condition(ScheduleItem.status),
            ScheduleItem.schedule_date >= start_value,
            ScheduleItem.schedule_date < add_months(start_value, 1),
        )
        .order_by(ScheduleItem.schedule_date, ScheduleItem.sequence_number, ScheduleItem.store_id, ScheduleItem.id)
    ).all()
    for index, item in enumerate(items, start=1):
        item.sequence_number = index
    return len(items)


def save_priority_route_overflow(session, run, employee_id, start, planned, overflow_ids):
    scoped = {int(store_id) for store_id in planned} | {int(store_id) for store_id in overflow_ids}
    entries = session.scalars(
        select(PMTScheduleBacklog).where(
            PMTScheduleBacklog.pmt_schedule_run_id == run.id,
            PMTScheduleBacklog.employee_id == employee_id,
            PMTScheduleBacklog.store_id.in_(scoped),
            PMTScheduleBacklog.status.in_(("Not Scheduled", "Scheduled")),
        )
    ).all()
    first, last = release_bounds(start)
    outside = [row for row in entries if not first <= row.cycle_start <= last]
    if any(row.store_id in overflow_ids for row in outside):
        raise ValueError("An overflow store has backlog in another release cycle. Review the existing backlog first.")
    entries = [row for row in entries if first <= row.cycle_start <= last]
    open_rows = {row.store_id: row for row in entries if row.status == "Not Scheduled"}
    scheduled_rows = {row.store_id: row for row in entries if row.status == "Scheduled"}
    reason = "PMT priority route overflow: store missing usable coordinates"
    for store_id in planned:
        row = open_rows.get(int(store_id))
        if row and row.reason == reason and store_id not in scheduled_rows:
            row.status = "Scheduled"
    for store_id in overflow_ids:
        if store_id in open_rows:
            continue
        row = scheduled_rows.get(store_id)
        if row is None or row.reason != reason:
            row = PMTScheduleBacklog(pmt_schedule_run_id=int(run.id), employee_id=employee_id, store_id=store_id)
            session.add(row)
        row.cycle_start = start
        row.cycle_end = min(last, max(run.cycle_end, start))
        row.status = "Not Scheduled"
        row.reason = reason
    session.flush()
    schedule_run = session.get(PMTScheduleRun, int(run.id))
    schedule_run.unscheduled_count = int(session.scalar(
        select(func.count(PMTScheduleBacklog.id)).where(
            PMTScheduleBacklog.pmt_schedule_run_id == int(run.id),
            PMTScheduleBacklog.status.in_(PMT_BACKLOG_OPEN_STATUSES),
        )
    ) or 0)


def apply_pmt_manage_build_preview(
    run_id, employee_id, preview_records, notes="", replace_future=False, monthly_target=None,
    before_write=None, after_write=None, *, session_scope, log_action, first_workday, reviewed=None,
):
    preview_df = pd.DataFrame(preview_records or [])
    if preview_df.empty:
        return {"saved": 0, "superseded": 0, "created": 0, "updated": 0, "resequenced_rows": 0, "export_visible_rows": 0, "expected_month_counts": {}, "export_month_counts": {}, "employee_month_counts": {}, "error": ""}
    preview_df = preview_df.copy()
    preview_df["store_id"] = pd.to_numeric(preview_df.get("store_id"), errors="coerce")
    preview_df["Proposed Stop"] = pd.to_numeric(preview_df.get("Proposed Stop"), errors="coerce")
    preview_df["Proposed Date"] = pd.to_datetime(preview_df.get("Proposed Date"), errors="coerce")
    sort_columns = [col for col in ["Proposed Date", "Proposed Stop", "store_number"] if col in preview_df.columns]
    preview_df = preview_df.dropna(subset=["store_id"]).sort_values(sort_columns)
    preview_df = preview_df.drop_duplicates("store_id", keep="first")
    if preview_df.empty:
        return {"saved": 0, "superseded": 0, "created": 0, "updated": 0, "resequenced_rows": 0, "export_visible_rows": 0, "expected_month_counts": {}, "export_month_counts": {}, "employee_month_counts": {}, "error": ""}
    expected_month_counts = pmt_ordered_month_counts(
        preview_df.dropna(subset=["Proposed Date"])
        .assign(month_start=lambda df: df["Proposed Date"].dt.to_period("M").dt.to_timestamp().dt.date)
    )
    expected_store_months = {
        int(row["store_id"]): month_start(pd.to_datetime(row["Proposed Date"]).date())
        for _, row in preview_df.dropna(subset=["Proposed Date"]).iterrows()
    }
    expected_store_dates = {
        int(row["store_id"]): pd.to_datetime(row["Proposed Date"]).date()
        for _, row in preview_df.dropna(subset=["Proposed Date"]).iterrows()
    }
    assignment_validation = proposal_assignment_validation_frame(preview_df)
    proposal_validation = validate_pmt_schedule_proposal(
        pd.DataFrame(),
        preview_df,
        assignments=assignment_validation,
        employee_id=employee_id,
        monthly_target=monthly_target or 10,
        complete_replacement=replace_future,
    )
    assignment_warnings = proposal_validation.get("warnings", [])
    if not proposal_validation["valid"] or assignment_warnings:
        assignment_message = ""
        if assignment_warnings:
            assignment_message = " | Assignment mismatch: " + " | ".join(assignment_warnings[:20])
        return {
            "saved": 0,
            "superseded": 0,
            "created": 0,
            "updated": 0,
            "resequenced_rows": 0,
            "export_visible_rows": 0,
            "expected_month_counts": expected_month_counts,
            "export_month_counts": {},
            "employee_month_counts": {},
            "error": "PMT proposal validation failed: " + " | ".join(proposal_validation["failures"][:20]) + assignment_message,
        }
    preview_dates = [value for value in expected_store_dates.values() if value is not None]
    replacement_start = month_start(min(preview_dates)) if preview_dates else None
    saved = 0
    created = 0
    updated = 0
    superseded = 0
    touched_months = set()
    touched_store_ids = set()
    saved_ids = set()
    export_month_counts = {}
    employee_month_counts = {}
    now = datetime.utcnow()
    with session_scope("Apply PMT manage schedule preview") as session:
        if before_write is not None:
            # Priority routes resolve the exact reviewed IDs under the write lock.
            reviewed = before_write(session, preview_df)
        editable, block_message = pmt_run_edit_check(session, run_id)
        if not editable:
            return {
                "saved": 0,
                "superseded": 0,
                "created": 0,
                "updated": 0,
                "resequenced_rows": 0,
                "export_visible_rows": 0,
                "expected_month_counts": expected_month_counts,
                "export_month_counts": {},
                "employee_month_counts": {},
                "error": block_message,
            }
        schedule_id = session.scalar(
            select(ScheduleItem.schedule_id)
            .where(ScheduleItem.pmt_schedule_run_id == int(run_id))
            .order_by(ScheduleItem.schedule_id)
        )
        if schedule_id is None:
            return {"saved": 0, "superseded": 0, "created": 0, "updated": 0, "resequenced_rows": 0, "export_visible_rows": 0, "expected_month_counts": expected_month_counts, "export_month_counts": {}, "employee_month_counts": {}, "error": "Cannot modify PMT schedule because no schedule record was found for this run."}
        if replace_future and replacement_start is not None:
            old_future_items = session.scalars(
                select(ScheduleItem)
                .where(
                    ScheduleItem.pmt_schedule_run_id == int(run_id),
                    ScheduleItem.employee_id == int(employee_id),
                    ScheduleItem.work_type == "PMT",
                    active_pmt_status_condition(ScheduleItem.status),
                    ScheduleItem.schedule_date >= replacement_start,
                    ScheduleItem.id.in_(reviewed) if reviewed is not None else True,
                )
                .order_by(ScheduleItem.schedule_date, ScheduleItem.sequence_number, ScheduleItem.id)
            ).all()
            for old_item in old_future_items:
                if old_item.original_schedule_date is None:
                    old_item.original_schedule_date = old_item.schedule_date
                old_item.status = "Superseded"
                old_item.schedule_source = revised_visit_source(old_item.schedule_source, "PMT Manual Map Route Replacement Superseded")
                note_parts = [
                    clean(old_item.completion_notes),
                    f"Superseded by manual route replacement for employee_id={int(employee_id)} starting {replacement_start}.",
                ]
                if notes:
                    note_parts.append(clean(notes))
                old_item.completion_notes = " | ".join([part for part in note_parts if part])
                touched_months.add((int(employee_id), month_start(old_item.schedule_date)))
                superseded += 1
            session.flush()
        for _, row in preview_df.iterrows():
            store_id = int(row["store_id"])
            touched_store_ids.add(store_id)
            proposed_date = pd.to_datetime(row.get("Proposed Date"), errors="coerce")
            if pd.isna(proposed_date):
                proposed_date = pd.to_datetime(row.get("schedule_date"), errors="coerce")
            schedule_date = proposed_date.date() if pd.notna(proposed_date) else first_workday(date.today(), employee_id=int(employee_id))
            proposed_stop = scalar_int(row.get("Proposed Stop"), 0) or 1
            active_item_query = (
                select(ScheduleItem)
                .where(
                    ScheduleItem.pmt_schedule_run_id == int(run_id),
                    ScheduleItem.store_id == int(store_id),
                    ScheduleItem.work_type == "PMT",
                    active_pmt_status_condition(ScheduleItem.status),
                )
                .order_by(ScheduleItem.schedule_date, ScheduleItem.sequence_number, ScheduleItem.id)
            )
            if replace_future and replacement_start is not None:
                active_item_query = active_item_query.where(ScheduleItem.schedule_date >= replacement_start)
            if reviewed is not None:
                active_item_query = active_item_query.where(ScheduleItem.id.in_(reviewed))
            active_items = session.scalars(active_item_query).all()
            target_items = [] if replace_future else [item for item in active_items if item.employee_id == int(employee_id)]
            if target_items:
                keep_item = target_items[0]
                updated += 1
            else:
                keep_item = ScheduleItem(
                    schedule_id=int(schedule_id),
                    schedule_date=schedule_date,
                    sequence_number=int(proposed_stop),
                    pmt_schedule_run_id=int(run_id),
                    employee_id=int(employee_id),
                    store_id=store_id,
                    work_type="PMT",
                    status="Scheduled",
                    schedule_source="PMT Manage Schedule Preview",
                    cycle_label=month_label(month_start(schedule_date)),
                    completion_notes=clean(notes),
                    created_at=now,
                )
                session.add(keep_item)
                created += 1
            if keep_item.original_schedule_date is None and keep_item.schedule_date and keep_item.schedule_date != schedule_date:
                keep_item.original_schedule_date = keep_item.schedule_date
            keep_item.schedule_date = schedule_date
            keep_item.sequence_number = int(proposed_stop)
            keep_item.status = "Scheduled"
            keep_item.schedule_source = "PMT Manage Schedule Preview" + (MONTH_ONLY_SUFFIX if row.get("month_only") else "")
            keep_item.cycle_label = month_label(month_start(schedule_date))
            keep_item.completion_notes = clean(notes) or keep_item.completion_notes
            session.flush()
            saved_ids.add(keep_item.id)
            touched_months.add((int(employee_id), month_start(schedule_date)))
            for item in active_items:
                if item.id == keep_item.id:
                    continue
                if item.original_schedule_date is None:
                    item.original_schedule_date = item.schedule_date
                item.status = "Transferred"
                item.schedule_source = revised_visit_source(item.schedule_source, "PMT Manage Schedule Preview Superseded")
                note_parts = [
                    clean(item.completion_notes),
                    f"Superseded by preview schedule item #{keep_item.id} for the selected PMT.",
                ]
                if notes:
                    note_parts.append(clean(notes))
                item.completion_notes = " | ".join([part for part in note_parts if part])
                touched_months.add((item.employee_id, month_start(item.schedule_date)))
                superseded += 1
            saved += 1
        run = session.get(PMTScheduleRun, int(run_id))
        if run:
            active_store_count = session.scalar(
                select(func.count(func.distinct(ScheduleItem.store_id))).where(
                    ScheduleItem.pmt_schedule_run_id == int(run_id),
                    ScheduleItem.work_type == "PMT",
                    active_pmt_status_condition(ScheduleItem.status),
                )
            )
            run.store_count = int(active_store_count or 0)
            saved_dates = [
                item_date
                for item_date in preview_df["Proposed Date"].dropna().dt.date.tolist()
                if item_date is not None
            ]
            if saved_dates:
                earliest_saved = min(saved_dates)
                latest_saved = max(saved_dates)
                if run.cycle_start is None or earliest_saved < run.cycle_start:
                    run.cycle_start = earliest_saved
                if run.cycle_end is None or latest_saved > run.cycle_end:
                    run.cycle_end = latest_saved
                if run.cycle_start and run.cycle_end:
                    run.months = max(
                        int(run.months or 1),
                        ((run.cycle_end.year - run.cycle_start.year) * 12) + run.cycle_end.month - run.cycle_start.month + 1,
                    )
        session.flush()
        resequenced_rows = 0
        for touched_employee_id, touched_month in touched_months:
            resequenced_rows += resequence_pmt_month(session, run_id, touched_employee_id, touched_month)
        session.flush()
        validation_items = session.scalars(
            select(ScheduleItem)
            .where(
                ScheduleItem.pmt_schedule_run_id == int(run_id),
                ScheduleItem.employee_id == int(employee_id),
                ScheduleItem.work_type == "PMT",
                active_pmt_status_condition(ScheduleItem.status),
            )
            .order_by(ScheduleItem.store_id, ScheduleItem.schedule_date, ScheduleItem.id)
        ).all()
        if reviewed is not None:
            validation_items = [item for item in validation_items if item.id in saved_ids or item.id in reviewed]
        if replace_future and replacement_start is not None:
            validation_items = [item for item in validation_items if item.schedule_date >= replacement_start]
        else:
            validation_items = [item for item in validation_items if int(item.store_id) in expected_store_months]
        saved_validation_rows = pd.DataFrame(
            [
                {
                    "schedule_item_id": item.id,
                    "schedule_id": item.schedule_id,
                    "pmt_schedule_run_id": item.pmt_schedule_run_id,
                    "employee_id": item.employee_id,
                    "store_id": item.store_id,
                    "schedule_date": item.schedule_date,
                    "sequence_number": item.sequence_number,
                    "status": item.status,
                    "work_type": item.work_type,
                }
                for item in validation_items
            ]
        )
        saved_validation = validate_saved_pmt_schedule_matches_proposal(
            saved_validation_rows,
            preview_df,
            employee_id=employee_id,
            monthly_target=monthly_target or 10,
            complete_replacement=replace_future,
        )
        if not saved_validation["valid"]:
            raise RuntimeError(
                "Manual apply validation failed; saved schedule does not match the route preview. "
                + " | ".join(saved_validation["failures"][:20])
            )
        export_visible_rows = 0
        if touched_store_ids:
            export_verify_query = select(ScheduleItem).where(
                ScheduleItem.pmt_schedule_run_id == int(run_id),
                ScheduleItem.employee_id == int(employee_id),
                ScheduleItem.store_id.in_(list(touched_store_ids)),
                ScheduleItem.work_type == "PMT",
                active_pmt_status_condition(ScheduleItem.status),
            )
            if run and run.cycle_start:
                export_verify_query = export_verify_query.where(ScheduleItem.schedule_date >= run.cycle_start)
            if run and run.cycle_end:
                export_verify_query = export_verify_query.where(ScheduleItem.schedule_date <= run.cycle_end)
            if reviewed is not None:
                export_verify_query = export_verify_query.where(ScheduleItem.id.in_(saved_ids))
            export_items = session.scalars(export_verify_query).all()
            export_visible_rows = len(export_items)
            for item in export_items:
                label = month_label(month_start(item.schedule_date))
                export_month_counts[label] = export_month_counts.get(label, 0) + 1
        employee_verify_query = select(ScheduleItem).where(
            ScheduleItem.pmt_schedule_run_id == int(run_id),
            ScheduleItem.employee_id == int(employee_id),
            ScheduleItem.work_type == "PMT",
            active_pmt_status_condition(ScheduleItem.status),
        )
        if run and run.cycle_start:
            employee_verify_query = employee_verify_query.where(ScheduleItem.schedule_date >= run.cycle_start)
        if run and run.cycle_end:
            employee_verify_query = employee_verify_query.where(ScheduleItem.schedule_date <= run.cycle_end)
        employee_items = session.scalars(employee_verify_query).all()
        for item in employee_items:
            label = month_label(month_start(item.schedule_date))
            employee_month_counts[label] = employee_month_counts.get(label, 0) + 1
        if after_write is not None:
            after_write(session, preview_df)
    log_action(
        "pmt manage schedule preview applied",
        "pmt_schedule_runs",
        int(run_id),
        f"Saved {saved} preview store(s); created {created}; updated {updated}; superseded {superseded}.",
    )
    return {
        "saved": saved,
        "superseded": superseded,
        "created": created,
        "updated": updated,
        "resequenced_rows": resequenced_rows,
        "export_visible_rows": export_visible_rows,
        "expected_month_counts": expected_month_counts,
        "export_month_counts": export_month_counts,
        "employee_month_counts": employee_month_counts,
        "error": "",
    }


def apply_priority_route(run_id, employee_id, preview, overflow_ids, start, target, signature, *, apply_preview):
    def guard(session, prepared):
        lock_import_writes(session)
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text(
                "lock table employees, stores, pmt_schedule_runs, schedule_items in share row exclusive mode"
            ))
        today = date.today()
        if start < today:
            raise ValueError("The route start month is in the past. Build a fresh preview.")
        _, territory, priority, handled, live_target, current, live_signature = priority_route_context(
            session, employee_id, start, today
        )
        if live_signature != signature or live_target != target:
            raise ValueError("Assignments, coordinates, carryover, monthly target, or schedule changed. Build a fresh preview.")
        validate_route_store_set(territory["store_id"], preview["store_id"], overflow_ids, handled, priority)
        validate_route_store_set(territory["store_id"], prepared["store_id"], overflow_ids, handled, priority)
        if int(run_id) != live_signature[0] or month_start(prepared["Proposed Date"].min().date()) != start:
            raise ValueError("The proposal does not match the active run and selected starting month.")
        if prepared["Proposed Date"].max().date() > release_bounds(start)[1]:
            raise ValueError("Review the monthly target. This route extends into a different release cycle.")
        return set(current["schedule_item_id"].astype(int))

    def save_overflow(session, prepared):
        if overflow_ids or session.scalar(select(PMTScheduleBacklog.id).where(
            PMTScheduleBacklog.pmt_schedule_run_id == run_id,
            PMTScheduleBacklog.employee_id == employee_id,
            PMTScheduleBacklog.status == "Not Scheduled",
        ).limit(1)) is not None:
            run = session.get(PMTScheduleRun, run_id)
            save_priority_route_overflow(session, run, employee_id, start, prepared["store_id"], overflow_ids)

    return apply_preview(
        run_id, employee_id, preview.to_dict("records"), notes="Prior-cycle cancelled WO priority route",
        replace_future=True, monthly_target=target, before_write=guard, after_write=save_overflow,
    )


def pmt_period_label(start_month, end_month):
    start_label = month_label(start_month)
    return start_label if start_month == end_month else f"{start_label} - {month_label(end_month)}"


def live_pmt_schedule_item():
    historical_run_ids = select(PMTScheduleRun.id).where(
        func.lower(func.trim(PMTScheduleRun.status)).in_(list(PMT_NON_EDITABLE_RUN_STATUSES))
    )
    source = func.lower(func.coalesce(ScheduleItem.schedule_source, ""))
    live = ScheduleItem.pmt_schedule_run_id.is_(None) | ScheduleItem.pmt_schedule_run_id.not_in(historical_run_ids)
    for marker in (*PMT_INACTIVE_SOURCES, PMT_SNAPSHOT_SOURCE):
        live = live & ~source.contains(marker)
    return live


def pmt_cycle_overlap_scope(employee_ids, start_month, cycle_end, store_ids=()):
    return (
        ScheduleItem.work_type == "PMT",
        live_pmt_schedule_item(),
        ScheduleItem.employee_id.in_(employee_ids) | ScheduleItem.store_id.in_(store_ids),
        ScheduleItem.schedule_date.between(start_month, cycle_end),
    )


def pmt_publish_stop_keys(stops, month_column):
    return stops.assign(month_start=pd.to_datetime(stops[month_column], errors="coerce").dt.to_period("M"))


def pmt_duplicate_draft_stops(preview):
    keys = pmt_publish_stop_keys(preview, "month_start")
    return preview.loc[keys.duplicated(["employee_id", "store_id", "month_start"], keep=False)]


def pmt_cycle_coverage(preview, assignments, monthly_targets=None):
    keys = ["employee_id", "store_id"]
    expected = assignments[keys + ["technician_name", "store_number"]].drop_duplicates(keys)
    actual = preview[keys]
    comparison = expected.merge(actual.drop_duplicates(), on=keys, how="outer", indicator=True)
    comparison["problem"] = comparison["_merge"].map({
        "left_only": "Missing assigned stop", "right_only": "Store assigned to another technician or absent from the master list",
    })
    issues = comparison.loc[comparison["problem"].notna(), keys + ["store_number", "problem"]].copy()
    extra_store_numbers = assignments.drop_duplicates("store_id").set_index("store_id")["store_number"]
    issues["store_number"] = issues["store_number"].fillna(issues["store_id"].map(extra_store_numbers))
    if "store_number" in preview:
        store_labels = preview.drop_duplicates("store_id").set_index("store_id")["store_number"]
        issues["store_number"] = issues["store_number"].fillna(issues["store_id"].map(store_labels))

    repeated = actual.loc[actual.duplicated(keys, keep=False)].drop_duplicates().copy()
    repeated["store_number"] = repeated["store_id"].map(extra_store_numbers)
    repeated["problem"] = "Store scheduled more than once in the cycle"
    issues = pd.concat([issues, repeated], ignore_index=True)

    names = expected.drop_duplicates("employee_id").set_index("employee_id")["technician_name"]
    counts = pd.concat([
        expected.groupby("employee_id").size().rename("assigned_stores"),
        actual.groupby("employee_id").size().rename("draft_stops"),
    ], axis=1).fillna(0).astype(int)
    if "technician" in preview:
        names = names.combine_first(preview.drop_duplicates("employee_id").set_index("employee_id")["technician"])
    counts.insert(0, "technician", names.reindex(counts.index))
    issues["technician"] = issues["employee_id"].map(names)
    if monthly_targets:
        monthly = pmt_publish_stop_keys(preview, "month_start").groupby(["employee_id", "month_start"]).size()
        for (employee_id, month), count in monthly.items():
            target = monthly_targets.get(employee_id)
            if target is not None and count > target:
                issues.loc[len(issues)] = {
                    "employee_id": employee_id, "technician": names.get(employee_id),
                    "problem": f"{month.strftime('%B %Y')}: {count} stops exceeds the monthly target of {target}",
                }
    counts["ready"] = ~counts.index.isin(issues["employee_id"])
    return counts.reset_index(), issues[["technician", "store_number", "store_id", "problem"]]


def create_pmt_reconciliation_snapshots(session, selected_ids, reason="", purpose="reconciliation", *,
                                        actor, selected_copies=None):
    """Optionally retain the exact archived objects for linking decisions after flush."""
    selection = {int(value) for value in selected_ids} if selected_ids else set()
    if not selection:
        return 0
    source_run_ids = {
        int(run_id)
        for run_id in session.scalars(
            select(ScheduleItem.pmt_schedule_run_id).where(
                ScheduleItem.id.in_(selection),
                ScheduleItem.pmt_schedule_run_id.is_not(None),
            )
        ).all()
        if run_id
    }
    snapshots_created = 0
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    for run_id in sorted(source_run_ids):
        source_run = session.get(PMTScheduleRun, int(run_id))
        if not source_run:
            continue
        source_items = session.scalars(
            select(ScheduleItem)
            .where(ScheduleItem.pmt_schedule_run_id == int(run_id))
            .order_by(ScheduleItem.schedule_date, ScheduleItem.employee_id, ScheduleItem.sequence_number, ScheduleItem.id)
        ).all()
        if not source_items:
            continue
        snapshot_run = PMTScheduleRun(
            run_name=f"Snapshot before {purpose} - {source_run.run_name} - {timestamp}"[:220],
            cycle_start=source_run.cycle_start,
            cycle_end=source_run.cycle_end,
            months=source_run.months,
            default_monthly_target=source_run.default_monthly_target,
            direction=source_run.direction,
            schedule_mode=source_run.schedule_mode,
            distance_method=source_run.distance_method,
            status="Snapshot",
            technician_count=source_run.technician_count,
            store_count=source_run.store_count,
            unscheduled_count=source_run.unscheduled_count,
            created_by=actor,
            notes=f"Read-only schedule snapshot before {purpose}. Source run #{source_run.id}. Reason: {clean(reason)}",
        )
        session.add(snapshot_run)
        session.flush()
        snapshot_schedule = Schedule(
            schedule_name=snapshot_run.run_name,
            schedule_type="PMT Reconciliation Snapshot",
            start_date=source_run.cycle_start,
            end_date=source_run.cycle_end,
            status="Snapshot",
            created_by=actor,
            notes=f"Old schedule snapshot for source PMT run #{source_run.id}.",
        )
        session.add(snapshot_schedule)
        session.flush()
        for item in source_items:
            copy = ScheduleItem(
                schedule_id=snapshot_schedule.id,
                schedule_date=item.schedule_date,
                sequence_number=item.sequence_number,
                store_id=item.store_id,
                employee_id=item.employee_id,
                team_id=item.team_id,
                work_type=item.work_type,
                schedule_source=snapshot_visit_source(item.schedule_source),
                pmt_schedule_run_id=snapshot_run.id,
                cycle_label=item.cycle_label,
                deferred_work_order_id=item.deferred_work_order_id,
                planned_start_time=item.planned_start_time,
                planned_end_time=item.planned_end_time,
                status=item.status,
                original_schedule_date=item.original_schedule_date,
                rescheduled_from_item_id=item.rescheduled_from_item_id,
                rain_delay=item.rain_delay,
                weather_notes=item.weather_notes,
                completion_notes=item.completion_notes,
            )
            session.add(copy)
            if selected_copies is not None and item.id in selection:
                selected_copies[item.id] = copy
        snapshots_created += 1
    return snapshots_created


TARGET_PREFIX = "Monthly PMT targets: "


def published_targets(notes):
    """Read only structured publication data. Older plans have no recorded overrides."""
    lines = (notes or "").splitlines()
    if len(lines) < 2 or not lines[1].startswith(TARGET_PREFIX):
        return {}
    try:
        values = json.loads(lines[1][len(TARGET_PREFIX):])
    except (ValueError, RecursionError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {key: value for key, value in values.items() if key.isdecimal() and type(value) is int and value > 0}


def publish_draft(
    session, actor,
    preview, unscheduled_preview, run_name, start_month, months, default_target, direction, schedule_mode,
    replace_existing, *, new_cycle=False, monthly_targets=None, workspace_locked=False,
):
    if preview.empty:
        return None
    cycle_end = add_months(start_month, months) - timedelta(days=1)
    cycle_label = pmt_period_label(start_month, add_months(start_month, months - 1))
    employee_ids = preview["employee_id"].dropna().astype(int).unique().tolist()
    if new_cycle:
        dates = pd.to_datetime(preview["schedule_date"], errors="coerce")
        planned_months = pd.to_datetime(preview["month_start"], errors="coerce").dt.to_period("M")
        if not dates.between(pd.Timestamp(start_month), pd.Timestamp(cycle_end)).all() or not dates.dt.to_period("M").eq(planned_months).all():
            raise ValueError("Every draft stop must have a date inside its planned month in the new cycle. Adjust the draft dates before publishing.")
        if not pmt_duplicate_draft_stops(preview).empty:
            raise ValueError("The draft schedules the same technician and store more than once in a month. Review the duplicate stops before publishing.")
    lock_import_writes(session)
    live_run_item = live_pmt_schedule_item()
    archived_count = 0
    completed_keys = set()
    if new_cycle:
        assignments = current_assignments_from_database(session)
        _, coverage_issues = pmt_cycle_coverage(preview, assignments, monthly_targets)
        if not coverage_issues.empty:
            raise ValueError("The draft does not match current store assignments or monthly targets. Review the coverage table before publishing.")
        store_ids = preview["store_id"].dropna().astype(int).unique().tolist()
        overlapping_items = session.scalars(
            select(ScheduleItem).where(*pmt_cycle_overlap_scope(employee_ids, start_month, cycle_end, store_ids)).with_for_update()
        ).all()
        draft_keys = set(preview[["employee_id", "store_id"]].itertuples(index=False, name=None))
        completed_keys = {
            (item.employee_id, item.store_id) for item in overlapping_items
            if normalize_schedule_status(item.status) in PMT_COMPLETED_STATUSES
            and (item.employee_id, item.store_id) in draft_keys
        }
        if completed_keys == draft_keys:
            raise ValueError("Every assigned stop in this cycle is already completed. Choose a future period for a new cycle.")
        unfinished = [
            item for item in overlapping_items
            if normalize_schedule_status(item.status) in PMT_ACTIVE_STATUSES
        ]
        reason = f"Replaced by verified PMT cycle: {run_name}."
        create_pmt_reconciliation_snapshots(
            session, [item.id for item in unfinished], reason, purpose="publishing the new cycle", actor=actor,
        )
        for item in unfinished:
            item.status = "Archived"
            item.completion_notes = " | ".join(part for part in (clean(item.completion_notes), reason) if part)
        archived_count = len(unfinished)
    if replace_existing:
        existing_items = session.scalars(
            select(ScheduleItem).where(
                ScheduleItem.work_type == "PMT",
                live_run_item,
                active_pmt_status_condition(ScheduleItem.status),
                ScheduleItem.employee_id.in_(employee_ids),
                ScheduleItem.schedule_date >= start_month,
                ScheduleItem.schedule_date <= cycle_end,
            )
        ).all()
        create_pmt_reconciliation_snapshots(
            session, [item.id for item in existing_items], f"PMT schedule replaced by {run_name}", actor=actor,
        )
        for item in existing_items:
            item.status = "Superseded"
    notes = cycle_label
    if monthly_targets:
        targets = {str(employee): int(monthly_targets[employee]) for employee in employee_ids
                   if monthly_targets.get(employee) is not None}
        notes += "\n" + TARGET_PREFIX + json.dumps(targets, sort_keys=True)
    # Keep directions last. The existing reconciliation reader parses the entire suffix.
    if isinstance(direction, dict):
        notes += f"\nRoute directions: {json.dumps(direction, sort_keys=True)}"
    run = PMTScheduleRun(
        run_name=run_name,
        cycle_start=start_month,
        cycle_end=cycle_end,
        months=months,
        default_monthly_target=default_target,
        direction="Per technician" if isinstance(direction, dict) else direction,
        schedule_mode=schedule_mode,
        distance_method="Estimated straight-line distance",
        technician_count=int(preview["employee_id"].nunique()),
        store_count=len(preview),
        unscheduled_count=len(unscheduled_preview) if unscheduled_preview is not None else 0,
        created_by=actor,
        notes=notes,
    )
    session.add(run)
    session.flush()
    schedule = Schedule(
        schedule_name=run_name,
        schedule_type="PMT Monthly Auto-Scheduler",
        start_date=start_month,
        end_date=cycle_end,
        status="Published",
        created_by=actor,
        notes=f"Schedule Source: PMT Monthly Auto-Scheduler | Run ID: {run.id} | Cycle: {cycle_label}",
    )
    session.add(schedule)
    session.flush()
    # React takes the schedule write lock before recomputing the draft. Under
    # that lock we can read all matching visits once and batch the ORM inserts.
    # Legacy callers retain their per-stop checks.
    occupied = set()
    pending = {}
    if workspace_locked:
        store_ids = preview["store_id"].dropna().astype(int).unique().tolist()
        existing = session.execute(
            select(ScheduleItem.employee_id, ScheduleItem.store_id, ScheduleItem.schedule_date).where(
                ScheduleItem.employee_id.in_(employee_ids), ScheduleItem.store_id.in_(store_ids),
                ScheduleItem.work_type == "PMT", live_run_item,
                active_pmt_status_condition(ScheduleItem.status)
                | (func.lower(func.trim(ScheduleItem.status)) == "completed"),
                ScheduleItem.schedule_date.between(start_month, cycle_end),
            )
        )
        occupied = {(person, store, day.replace(day=1)) for person, store, day in existing}
        for entry in session.scalars(select(PMTScheduleBacklog).where(
            PMTScheduleBacklog.employee_id.in_(employee_ids), PMTScheduleBacklog.store_id.in_(store_ids),
            PMTScheduleBacklog.status.in_(PMT_BACKLOG_OPEN_STATUSES),
        ).with_for_update()):
            pending.setdefault((entry.employee_id, entry.store_id), []).append(entry)
    created = 0
    skipped = 0
    for _, row in preview.iterrows():
        if (row["employee_id"], row["store_id"]) in completed_keys:
            continue
        month_start_value = pd.to_datetime(row["month_start"]).date() if not isinstance(row["month_start"], date) else row["month_start"]
        schedule_date_value = pd.to_datetime(row["schedule_date"]).date() if not isinstance(row["schedule_date"], date) else row["schedule_date"]
        month_end = add_months(month_start_value, 1) - timedelta(days=1)
        pair = (int(row["employee_id"]), int(row["store_id"]))
        key = (*pair, month_start_value)
        duplicate = key in occupied if workspace_locked else session.scalar(
            select(ScheduleItem.id).where(
                ScheduleItem.employee_id == int(row["employee_id"]),
                ScheduleItem.store_id == int(row["store_id"]),
                ScheduleItem.work_type == "PMT",
                live_run_item,
                active_pmt_status_condition(ScheduleItem.status)
                | (func.lower(func.trim(ScheduleItem.status)) == "completed"),
                ScheduleItem.schedule_date >= month_start_value,
                ScheduleItem.schedule_date <= month_end,
            )
        )
        if duplicate:
            if new_cycle:
                raise ValueError("A conflicting stop was saved during publication. Refresh the draft and try again.")
            skipped += 1
            continue
        if workspace_locked:
            occupied.add(key)
        session.add(
            ScheduleItem(
                schedule_id=schedule.id,
                schedule_date=schedule_date_value,
                sequence_number=int(row["sequence_number"]),
                store_id=int(row["store_id"]),
                employee_id=int(row["employee_id"]),
                work_type="PMT",
                status=row.get("status", "Scheduled"),
                schedule_source="PMT Monthly Auto-Scheduler",
                pmt_schedule_run_id=run.id,
                cycle_label=cycle_label,
                completion_notes=row.get("notes", ""),
            )
        )
        open_backlog = pending.pop(pair, ()) if workspace_locked else session.query(PMTScheduleBacklog).filter(
            PMTScheduleBacklog.employee_id == int(row["employee_id"]),
            PMTScheduleBacklog.store_id == int(row["store_id"]),
            PMTScheduleBacklog.status.in_(PMT_BACKLOG_OPEN_STATUSES),
        ).all()
        for backlog in open_backlog:
            backlog.status = "Scheduled"
            backlog.notes = f"{backlog.notes or ''}\nScheduled in PMT run {run.id}.".strip()
        created += 1
    if unscheduled_preview is not None and not unscheduled_preview.empty:
        for _, row in unscheduled_preview.iterrows():
            employee_id = pd.to_numeric(row.get("employee_id"), errors="coerce")
            store_id = pd.to_numeric(row.get("store_id"), errors="coerce")
            if pd.isna(employee_id) or pd.isna(store_id):
                continue
            existing = session.query(PMTScheduleBacklog).filter(
                PMTScheduleBacklog.pmt_schedule_run_id == run.id,
                PMTScheduleBacklog.employee_id == int(employee_id),
                PMTScheduleBacklog.store_id == int(store_id),
                PMTScheduleBacklog.status == "Not Scheduled",
            ).first()
            if existing:
                backlog = existing
            else:
                backlog = PMTScheduleBacklog(
                    pmt_schedule_run_id=run.id,
                    employee_id=int(employee_id),
                    store_id=int(store_id),
                    cycle_start=start_month,
                    cycle_end=cycle_end,
                )
                session.add(backlog)
            backlog.status = clean(row.get("Status", "")) or "Not Scheduled"
            backlog.reason = clean(row.get("Reason", "")) or "Too many stores to fit into selected months"
            backlog.cycles_missed = scalar_int(row.get("Cycles Missed", 1), 1)
            backlog.priority_score = scalar_int(row.get("Priority Score", 0), 0)
            backlog.last_scheduled_month = scalar_date(row.get("Last Scheduled Month"))
            backlog.last_completed_date = scalar_date(row.get("Last Completed Date"))
            backlog.last_completed_month = month_start(backlog.last_completed_date) if backlog.last_completed_date else None
            backlog.notes = f"PMT run {run.id}: {backlog.reason}"
    run.store_count = created
    run.unscheduled_count = len(unscheduled_preview) if unscheduled_preview is not None else 0
    run_id = run.id
    return {
        "run_id": run_id, "created": created, "skipped": skipped,
        "archived": archived_count, "completed_kept": len(completed_keys),
    }


def pmt_new_cycle_conflicts(employee_ids, start_month, cycle_end, store_ids=()):
    unfinished = active_pmt_status_condition(ScheduleItem.status)
    return (
        select(
            ScheduleItem.id.label("item_id"), ScheduleItem.pmt_schedule_run_id.label("run_id"),
            ScheduleItem.schedule_id, ScheduleItem.schedule_source,
            ScheduleItem.employee_id, ScheduleItem.store_id, Store.store_number, Store.city,
            Employee.full_name.label("technician"), ScheduleItem.schedule_date, ScheduleItem.status,
            func.coalesce(PMTScheduleRun.run_name, Schedule.schedule_name).label("saved_schedule"),
            unfinished.label("can_archive"),
        )
        .select_from(ScheduleItem)
        .outerjoin(Schedule, Schedule.id == ScheduleItem.schedule_id)
        .outerjoin(Employee, Employee.id == ScheduleItem.employee_id)
        .outerjoin(Store, Store.id == ScheduleItem.store_id)
        .outerjoin(PMTScheduleRun, PMTScheduleRun.id == ScheduleItem.pmt_schedule_run_id)
        .where(
            *pmt_cycle_overlap_scope(employee_ids, start_month, cycle_end, store_ids),
            unfinished | func.lower(func.trim(ScheduleItem.status)).in_(list(PMT_COMPLETED_STATUSES)),
        )
        .order_by(ScheduleItem.schedule_date, Employee.full_name, Store.store_number, ScheduleItem.id)
    )
