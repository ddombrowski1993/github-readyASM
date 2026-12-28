"""Shared PMT schedule and assignment discrepancy analysis."""
from collections import Counter
from datetime import date, datetime, timedelta
import io
import json

import pandas as pd
from sqlalchemy import func, select

from src.models import Employee, PMTScheduleBacklog, PMTScheduleRun, ScheduleItem, Store, Team
from src.pmt_carryover import carryover_records, coordinates_available, priority_store_ids
from src.pmt_planning import (
    HOME_OPTIONS, PMT_RECOMMENDED_ROUTE, RouteConfigurationError, add_months, apply_pmt_rotation_priority, assigned_pmt_store_candidates, month_start,
    limited_workdays, limited_stop_date, pmt_monthly_routes, pmt_store_history,
)
from src.pmt_schedule_exports import canonicalize_pmt_export_draft, pmt_excel_output_rows, safe_sheet_name
from src.pmt_schedule_reader import (
    separate_visit_marker, pmt_inactive_source_mask,
    display_schedule_dates, duplicate_visits, visit_scope, release_bounds, revised_visit_source, PMT_INACTIVE_SOURCES, PMT_SNAPSHOT_SOURCE, PMT_NON_EDITABLE_RUN_STATUSES, pmt_inactive_source,
    PMT_CANCELED_STATUSES, PMT_COMPLETED_STATUSES, clean, ensure_pmt_schedule_columns, month_label, normalize_schedule_status, to_float,
    pmt_active_item_mask, pmt_canceled_item_mask, pmt_completed_item_mask,
)
from src.pmt_schedule_writes import (
    PMT_BACKLOG_OPEN_STATUSES, active_pmt_status_condition, create_pmt_reconciliation_snapshots,
    distinct_store_count, live_pmt_schedule_item, pmt_ordered_month_counts, resequence_pmt_month, scalar_date, scalar_int,
)
from src.scheduler import haversine_miles, order_territory_stores

PMT_ACTIVE_STATUS_VALUES = ["Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay", "Not Completed"]


def filter_manage_scope(df, employee_id=None, selected_month="All months", status_filter="Active"):
    if df.empty:
        return df.copy()
    scope = df.copy()
    if employee_id is not None:
        scope = scope[pd.to_numeric(scope["employee_id"], errors="coerce").fillna(-1).astype(int) == int(employee_id)].copy()
    if selected_month != "All months":
        scope = scope[scope["month_start"] == selected_month].copy()
    if status_filter == "Active":
        scope = scope[pmt_active_item_mask(scope)].copy()
    elif status_filter == "Completed":
        scope = scope[pmt_completed_item_mask(scope)].copy()
    elif status_filter == "Canceled / Skipped":
        scope = scope[pmt_canceled_item_mask(scope)].copy()
    return scope


def assigned_store_ids_for_employee(employee_id, *, query):
    assigned = assigned_pmt_store_candidates(employee_id, include_scheduled=True, query=query)
    if assigned.empty:
        return set(), assigned
    ids = set(assigned["store_id"].dropna().astype(int).tolist())
    return ids, assigned


def technician_schedule_reconciliation(run_items, employee_id, selected_month="All months", *, query, assigned_df=None):
    if assigned_df is None:
        assigned_ids, assigned_df = assigned_store_ids_for_employee(employee_id, query=query)
    else:
        assigned_ids = set(assigned_df["store_id"].dropna().astype(int))
    tech_all = filter_manage_scope(run_items, employee_id=employee_id, selected_month=selected_month, status_filter="All")
    tech_active = filter_manage_scope(run_items, employee_id=employee_id, selected_month=selected_month, status_filter="Active")
    tech_completed = filter_manage_scope(run_items, employee_id=employee_id, selected_month=selected_month, status_filter="Completed")
    tech_canceled = filter_manage_scope(run_items, employee_id=employee_id, selected_month=selected_month, status_filter="Canceled / Skipped")
    active_any = filter_manage_scope(run_items, selected_month=selected_month, status_filter="Active")
    tech_active_store_ids = set(tech_active["store_id"].dropna().astype(int).tolist()) if not tech_active.empty else set()
    tech_completed_store_ids = set(tech_completed["store_id"].dropna().astype(int).tolist()) if not tech_completed.empty else set()
    tech_accounted_store_ids = tech_active_store_ids | tech_completed_store_ids
    assigned_not_scheduled_ids = assigned_ids - tech_accounted_store_ids
    if assigned_df.empty:
        assigned_not_scheduled = pd.DataFrame()
    else:
        assigned_not_scheduled = assigned_df[assigned_df["store_id"].astype(int).isin(assigned_not_scheduled_ids)].copy()
    scheduled_no_longer_assigned = tech_active[
        ~pd.to_numeric(tech_active["store_id"], errors="coerce").fillna(-1).astype(int).isin(assigned_ids)
    ].copy() if not tech_active.empty else ensure_pmt_schedule_columns(tech_active)
    tech_current_active = tech_active[
        pd.to_numeric(tech_active["store_id"], errors="coerce").fillna(-1).astype(int).isin(assigned_ids)
    ].copy() if not tech_active.empty else ensure_pmt_schedule_columns(tech_active)
    assigned_scheduled_elsewhere = active_any[
        pd.to_numeric(active_any["store_id"], errors="coerce").fillna(-1).astype(int).isin(assigned_ids)
        & (pd.to_numeric(active_any["employee_id"], errors="coerce").fillna(-1).astype(int) != int(employee_id))
    ].copy() if not active_any.empty else ensure_pmt_schedule_columns(active_any)
    return {
        "assigned_count": len(assigned_ids),
        "active_count": distinct_store_count(tech_current_active),
        "raw_active_count": distinct_store_count(tech_active),
        "completed_count": distinct_store_count(tech_completed),
        "accounted_count": len(tech_accounted_store_ids & assigned_ids),
        "canceled_count": distinct_store_count(tech_canceled),
        "assigned_not_scheduled_count": len(assigned_not_scheduled_ids),
        "scheduled_no_longer_assigned_count": distinct_store_count(scheduled_no_longer_assigned),
        "assigned_scheduled_elsewhere_count": distinct_store_count(assigned_scheduled_elsewhere),
        "assigned_df": assigned_df,
        "tech_all": tech_all,
        "tech_active": tech_active,
        "tech_current_active": tech_current_active,
        "tech_completed": tech_completed,
        "tech_canceled": tech_canceled,
        "assigned_not_scheduled": assigned_not_scheduled,
        "scheduled_no_longer_assigned": scheduled_no_longer_assigned,
        "assigned_scheduled_elsewhere": assigned_scheduled_elsewhere,
    }


def active_pmt_employee_summary(*, query):
    return query(
        """
        select
            e.id as employee_id,
            e.full_name as technician_name,
            e.home_address,
            e.home_city,
            e.home_state,
            e.home_zip,
            e.home_latitude,
            e.home_longitude,
            coalesce(e.monthly_pmt_store_target, 10) as monthly_target,
            count(s.id) as assigned_stores
        from employees e
        left join stores s on s.assigned_pmt_employee_id = e.id and s.active = true and coalesce(s.service_type, 'Standard') = 'Standard'
        where e.active = true
          and lower(trim(coalesce(e.role, ''))) in (
              'pmt',
              'pmt technician',
              'pm technician',
              'preventive maintenance technician',
              'preventative maintenance technician'
          )
        group by e.id, e.full_name, e.home_address, e.home_city, e.home_state, e.home_zip, e.home_latitude, e.home_longitude, e.monthly_pmt_store_target
        order by e.full_name
        """
    )


def health_technicians(repair_run_items, *, query):
    repair_tech_options = (
        repair_run_items[["employee_id", "technician"]].dropna(subset=["employee_id"]).drop_duplicates()
        if not repair_run_items.empty and {"employee_id", "technician"}.issubset(repair_run_items.columns)
        else pd.DataFrame(columns=["employee_id", "technician"])
    )
    all_repair_pmts = active_pmt_employee_summary(query=query)[["employee_id", "technician_name", "monthly_target"]].rename(columns={"technician_name": "technician"})
    repair_tech_options = pd.concat([repair_tech_options, all_repair_pmts], ignore_index=True).dropna(subset=["employee_id"]).drop_duplicates("employee_id").sort_values("technician")
    return repair_tech_options


def schedule_health(repair_run_items, repair_tech_options, repair_run_row, *, query, details=False):
    """Compare one cycle with current assignments, including PMTs without scheduled stops."""
    assigned = query("""
        select s.assigned_pmt_employee_id as employee_id, s.id as store_id, s.store_number
        from stores s join employees e on e.id = s.assigned_pmt_employee_id
        where s.active = true and coalesce(s.service_type, 'Standard') = 'Standard'
        order by s.store_number
    """)
    by_employee = {employee: rows for employee, rows in assigned.groupby("employee_id")}
    team_health_rows = []
    for _, tech_row in repair_tech_options.iterrows():
        tech_employee_id = scalar_int(tech_row.get("employee_id"), 0)
        if not tech_employee_id:
            continue
        tech_rec = technician_schedule_reconciliation(
            repair_run_items, tech_employee_id, "All months", query=query,
            assigned_df=by_employee.get(tech_employee_id, assigned.iloc[:0]),
        )
        tech_assigned = int(tech_rec.get("assigned_count", 0))
        tech_active = int(tech_rec.get("active_count", 0))
        tech_accounted = int(tech_rec.get("accounted_count", 0))
        tech_missing = int(tech_rec.get("assigned_not_scheduled_count", 0))
        tech_wrong = int(tech_rec.get("scheduled_no_longer_assigned_count", 0))
        tech_elsewhere = int(tech_rec.get("assigned_scheduled_elsewhere_count", 0))
        run_default_target = scalar_int(repair_run_row.get("default_monthly_target"), 10) or 10
        tech_target_value = scalar_int(tech_row.get("monthly_target"), 0)
        monthly_target = max(1, int(tech_target_value or run_default_target or 10))
        active_rows = tech_rec.get("tech_active", pd.DataFrame())
        month_counts = (
            active_rows.groupby("month")["store_id"].nunique().astype(int).to_dict()
            if not active_rows.empty and {"month", "store_id"}.issubset(active_rows.columns)
            else {}
        )
        over_target_months = {
            month_name: count
            for month_name, count in month_counts.items()
            if int(count) > monthly_target
        }
        if tech_wrong or tech_elsewhere:
            recommendation = "Territory Reconciliation Required"
        elif tech_missing or over_target_months:
            recommendation = "Rebuild / Balance Required"
        else:
            recommendation = "Protected - No Changes Needed"
        team_health_rows.append(
            {
                "Technician": tech_row.get("technician"),
                "Current Assigned Stores": tech_assigned,
                "Future Scheduled Stores": tech_active,
                "Completed": int(tech_rec.get("completed_count", 0)),
                "Accounted For": tech_accounted,
                "Missing From Schedule": tech_missing,
                "Scheduled Not Assigned": tech_wrong,
                "Assigned Elsewhere": tech_elsewhere,
                "Monthly Target": monthly_target,
                "Months Over Target": ", ".join(f"{month}: {count}" for month, count in sorted(over_target_months.items())),
                "Recommended Action": recommendation,
            }
        )
        if details:
            team_health_rows[-1].update(
                employee_id=tech_employee_id,
                months=pmt_ordered_month_counts(active_rows),
                gaps={
                    key: sorted(set(tech_rec[key]["store_number"].dropna().astype(str)))
                    if not tech_rec[key].empty else []
                    for key in ("assigned_not_scheduled", "scheduled_no_longer_assigned", "assigned_scheduled_elsewhere")
                },
            )
    return team_health_rows


def pmt_export_alignment_diagnostic(run_items, employee_id, selected_month="All months", *, query, reconciliation=None):
    rec = reconciliation if reconciliation is not None else technician_schedule_reconciliation(
        run_items, employee_id, selected_month, query=query)
    assigned = rec.get("assigned_df", pd.DataFrame()).copy()
    raw_active = rec.get("tech_active", pd.DataFrame()).copy()
    current_active = rec.get("tech_current_active", pd.DataFrame()).copy()
    export_source = canonicalize_pmt_export_draft(run_items) if isinstance(run_items, pd.DataFrame) and not run_items.empty else ensure_pmt_schedule_columns(pd.DataFrame())
    if selected_month != "All months" and "month_start" in export_source.columns:
        export_source = export_source[export_source["month_start"] == selected_month].copy()
    export_rows = (
        export_source[pd.to_numeric(export_source.get("employee_id"), errors="coerce").fillna(-1).astype(int) == int(employee_id)].copy()
        if not export_source.empty and "employee_id" in export_source.columns
        else ensure_pmt_schedule_columns(pd.DataFrame())
    )

    def id_set(df):
        return set(df["store_id"].dropna().astype(int).tolist()) if not df.empty and "store_id" in df.columns else set()

    assigned_ids = id_set(assigned)
    raw_active_ids = id_set(raw_active)
    current_active_ids = id_set(current_active)
    export_ids = id_set(export_rows)
    stale_scheduled = raw_active[
        ~pd.to_numeric(raw_active.get("store_id"), errors="coerce").fillna(-1).astype(int).isin(assigned_ids)
    ].copy() if not raw_active.empty and "store_id" in raw_active.columns else ensure_pmt_schedule_columns(pd.DataFrame())
    assigned_missing_export = assigned[
        ~pd.to_numeric(assigned.get("store_id"), errors="coerce").fillna(-1).astype(int).isin(export_ids)
    ].copy() if not assigned.empty and "store_id" in assigned.columns else pd.DataFrame()
    export_extra = export_rows[
        ~pd.to_numeric(export_rows.get("store_id"), errors="coerce").fillna(-1).astype(int).isin(assigned_ids)
    ].copy() if not export_rows.empty and "store_id" in export_rows.columns else ensure_pmt_schedule_columns(pd.DataFrame())
    summary = pd.DataFrame(
        [
            {"Metric": "Current assigned stores", "Count": len(assigned_ids)},
            {"Metric": "Raw active schedule stores under this PMT", "Count": len(raw_active_ids)},
            {"Metric": "Current-assigned active schedule stores", "Count": len(current_active_ids)},
            {"Metric": "Export-visible stores", "Count": len(export_ids)},
            {"Metric": "Stale active schedule stores excluded from export", "Count": len(id_set(stale_scheduled))},
            {"Metric": "Assigned stores missing from export", "Count": len(id_set(assigned_missing_export))},
            {"Metric": "Export stores not assigned to this PMT", "Count": len(id_set(export_extra))},
        ]
    )
    return {
        "summary": summary,
        "assigned_missing_export": assigned_missing_export,
        "stale_scheduled": stale_scheduled,
        "export_extra": export_extra,
        "export_rows": export_rows,
    }


def schedule_month_counts(df, technician_column="technician", month_column="month", store_column="store_id", technician=None):
    if df.empty or month_column not in df.columns:
        return {}
    if list(df.columns).count(month_column) != 1:
        return {}
    if store_column in df.columns and list(df.columns).count(store_column) != 1:
        return {}
    if technician and technician_column in df.columns and list(df.columns).count(technician_column) != 1:
        return {}
    scoped = df.copy()
    if technician and technician_column in scoped.columns:
        scoped = scoped[scoped[technician_column].fillna("").astype(str) == str(technician)].copy()
    if scoped.empty:
        return {}
    count_column = store_column if store_column in scoped.columns else None
    if count_column:
        counts = scoped.groupby(month_column, dropna=False)[count_column].nunique()
    else:
        counts = scoped.groupby(month_column, dropna=False).size()
    return {str(month): int(count) for month, count in counts.items()}


def pmt_schedule_conflicts(run_items):
    if run_items.empty:
        return pd.DataFrame()
    active = run_items[pmt_active_item_mask(run_items)].copy()
    if active.empty:
        return pd.DataFrame()
    for column in ["schedule_item_id", "store_id", "employee_id", "assigned_pmt_employee_id", "sequence_number"]:
        if column in active.columns:
            active[column] = pd.to_numeric(active[column], errors="coerce")
    groups = active.groupby(["store_id", visit_scope(active)])
    multiple_owners = groups["employee_id"].transform("nunique").gt(1)
    repeated = duplicate_visits(active)
    owner_mismatch = (
        active["assigned_pmt_employee_id"].notna()
        & active["employee_id"].notna()
        & (active["assigned_pmt_employee_id"].astype("Int64") != active["employee_id"].astype("Int64"))
    )
    conflicts = active[repeated | owner_mismatch].copy()
    if conflicts.empty:
        return conflicts

    def conflict_type(row):
        reasons = []
        if multiple_owners.at[row.name]:
            reasons.append("Duplicate active schedule")
        elif repeated.at[row.name]:
            reasons.append("Multiple active rows in same run")
        assigned_id = row.get("assigned_pmt_employee_id")
        employee_id = row.get("employee_id")
        if pd.notna(assigned_id) and pd.notna(employee_id) and int(assigned_id) != int(employee_id):
            reasons.append("Scheduled under previous technician")
        return "; ".join(reasons) or "Schedule conflict"

    conflicts["conflict_type"] = conflicts.apply(conflict_type, axis=1)
    conflicts["other_active_technicians"] = conflicts.groupby(["store_id", visit_scope(conflicts)])["technician"].transform(
        lambda values: ", ".join(sorted({clean(value) for value in values if clean(value)}))
    )
    conflicts["recommended_technician"] = conflicts["assigned_technician"].fillna("")
    return conflicts.sort_values(["store_number", "schedule_date", "technician", "sequence_number"])


def resolve_pmt_conflicts_keep_assigned(run_id, store_ids, notes="", *, reviewed=None, survivors=None, session_scope, log_action):
    store_ids = [int(value) for value in store_ids if pd.notna(value)]
    if not store_ids:
        return {"stores": 0, "superseded": 0, "moved": 0, "resequenced_rows": 0}
    superseded = 0
    moved = 0
    touched_months = set()
    touched_store_ids = set()
    with session_scope("Resolve PMT schedule conflicts") as session:
        for store_id in sorted(set(store_ids)):
            store = session.get(Store, int(store_id))
            assigned_employee_id = int(store.assigned_pmt_employee_id) if store and store.assigned_pmt_employee_id else None
            active_items = session.scalars(
                select(ScheduleItem)
                .where(
                    ScheduleItem.pmt_schedule_run_id == int(run_id),
                    ScheduleItem.store_id == int(store_id),
                    ScheduleItem.id.in_(reviewed) if reviewed is not None else True,
                    ScheduleItem.work_type == "PMT",
                    ScheduleItem.status.in_(PMT_ACTIVE_STATUS_VALUES),
                )
                .order_by(ScheduleItem.schedule_date, ScheduleItem.sequence_number, ScheduleItem.id)
            ).all()
            if not active_items or assigned_employee_id is None:
                continue
            if len({release_bounds(item.schedule_date) for item in active_items}) > 1:
                raise RouteConfigurationError("Review each release cycle separately before resolving these stops.")
            owner_items = [item for item in active_items if item.employee_id == assigned_employee_id]
            keep_item = (owner_items or active_items)[0]
            if survivors is not None:
                keep_item = next((item for item in active_items if item.id == survivors.get(store_id)), None)
                if keep_item is None:
                    raise RouteConfigurationError("The chosen visit changed. Review the affected store again.")
            if keep_item.employee_id != assigned_employee_id:
                old_employee_id = keep_item.employee_id
                if keep_item.original_schedule_date is None:
                    keep_item.original_schedule_date = keep_item.schedule_date
                keep_item.employee_id = assigned_employee_id
                team = pmt_team_for_employee(session, session.get(Employee, assigned_employee_id))
                keep_item.team_id = team.id if team else None
                keep_item.schedule_source = revised_visit_source(keep_item.schedule_source, "PMT Territory Transfer")
                moved += 1
                touched_months.add((old_employee_id, month_start(keep_item.schedule_date)))
            touched_months.add((keep_item.employee_id, month_start(keep_item.schedule_date)))
            for item in active_items:
                if item.id == keep_item.id:
                    continue
                if item.original_schedule_date is None:
                    item.original_schedule_date = item.schedule_date
                item.status = "Transferred"
                item.schedule_source = revised_visit_source(item.schedule_source, "PMT Territory Transfer Superseded")
                note_parts = [
                    clean(item.completion_notes),
                    f"Superseded by active PMT schedule item #{keep_item.id} for current assigned technician.",
                ]
                if notes:
                    note_parts.append(clean(notes))
                item.completion_notes = " | ".join([part for part in note_parts if part])
                superseded += 1
                touched_months.add((item.employee_id, month_start(item.schedule_date)))
            touched_store_ids.add(store_id)
        resequenced_rows = 0
        for employee_id, month_value in touched_months:
            resequenced_rows += resequence_pmt_month(session, run_id, employee_id, month_value)
        run = session.get(PMTScheduleRun, int(run_id))
        if run:
            active_store_count = session.scalar(
                select(func.count(func.distinct(ScheduleItem.store_id))).where(
                    ScheduleItem.pmt_schedule_run_id == int(run_id),
                    ScheduleItem.work_type == "PMT",
                    ScheduleItem.status.in_(PMT_ACTIVE_STATUS_VALUES),
                )
            )
            run.store_count = int(active_store_count or 0)
    log_action(
        "pmt schedule conflicts resolved",
        "pmt_schedule_runs",
        int(run_id),
        f"Resolved {len(touched_store_ids)} store conflict(s); superseded {superseded}; moved {moved}; resequenced {resequenced_rows}.",
    )
    return {"stores": len(touched_store_ids), "superseded": superseded, "moved": moved, "resequenced_rows": resequenced_rows}


def reconciliation_store_number(value):
    raw = clean(value)
    if raw.endswith(".0"):
        raw = raw[:-2]
    return raw.strip()


def scan(effective_date, run_id=None, ignore_effective_date=False, *, query, workspace):
    scan_start_date = date(1900, 1, 1) if ignore_effective_date else month_start(effective_date)
    terminal_statuses = sorted(PMT_COMPLETED_STATUSES | PMT_CANCELED_STATUSES)
    # Snapshot rows can retain their original status. Use identical exclusions for both counts and rows.
    markers = {f"retired_{i}": f"%{value}%" for i, value in enumerate((*PMT_INACTIVE_SOURCES, PMT_SNAPSHOT_SOURCE))}
    filters = " ".join(f"and lower(coalesce(si.schedule_source, '')) not like :{key}" for key in markers)
    filters += """
        and coalesce(nullif(lower(trim(si.status)), ''), 'scheduled') <> all(:terminal)
        and coalesce(lower(trim(r.status)), '') <> all(:inactive)
        and coalesce(lower(trim(sch.status)), '') <> all(:inactive)
    """
    shared = dict(markers, scan_start_date=scan_start_date, terminal=terminal_statuses,
                  inactive=sorted(PMT_NON_EDITABLE_RUN_STATUSES | {"draft"}))
    params = dict(shared, effective_date=effective_date)
    run_filter_sql = ""
    if run_id:
        run_filter_sql = "and si.pmt_schedule_run_id = :run_id"
        params["run_id"] = int(run_id)
    future_items = query(
        f"""
        select si.id as schedule_item_id, si.schedule_id, si.pmt_schedule_run_id,
               coalesce(r.run_name, sch.schedule_name, '') as schedule_name,
               si.schedule_date, si.sequence_number, si.status, si.cycle_label,
               si.store_id, s.store_number, s.city, s.state, s.latitude, s.longitude,
               si.employee_id as scheduled_employee_id,
               coalesce(se.full_name, 'Unassigned') as scheduled_technician,
               coalesce(se.active, false) as scheduled_employee_active,
               se.home_latitude as scheduled_home_latitude,
               se.home_longitude as scheduled_home_longitude,
               s.assigned_pmt_employee_id as assigned_employee_id,
               coalesce(ae.full_name, 'Unassigned') as assigned_technician,
               ae.home_latitude as assigned_home_latitude,
               ae.home_longitude as assigned_home_longitude,
               s.assigned_pmt_team_id as assigned_team_id,
               si.schedule_source,
               si.completion_notes as notes
        from schedule_items si
        left join schedules sch on sch.id = si.schedule_id
        left join pmt_schedule_runs r on r.id = si.pmt_schedule_run_id
        left join stores s on s.id = si.store_id
        left join employees se on se.id = si.employee_id
        left join employees ae on ae.id = s.assigned_pmt_employee_id
        where upper(coalesce(si.work_type, '')) like '%PMT%'
          and si.schedule_date >= :scan_start_date
          {filters}
          {run_filter_sql}
        order by si.schedule_date, scheduled_technician, si.sequence_number, s.store_number
        """,
        params,
        use_cache=False,
    )
    if future_items.empty:
        future_items = pd.DataFrame(
            columns=[
                "schedule_item_id", "schedule_id", "pmt_schedule_run_id", "schedule_name", "schedule_date",
                "sequence_number", "status", "cycle_label", "store_id", "store_number", "city", "state",
                "scheduled_employee_id", "scheduled_technician", "scheduled_employee_active",
                "scheduled_home_latitude", "scheduled_home_longitude", "assigned_employee_id", "assigned_technician",
                "assigned_home_latitude", "assigned_home_longitude", "assigned_team_id", "schedule_source", "notes",
            ]
        )
    else:
        future_items = future_items.copy()
        for column in ["schedule_item_id", "schedule_id", "pmt_schedule_run_id", "store_id", "scheduled_employee_id", "assigned_employee_id", "assigned_team_id", "sequence_number"]:
            future_items[column] = pd.to_numeric(future_items[column], errors="coerce")
        for column in ["latitude", "longitude", "scheduled_home_latitude", "scheduled_home_longitude", "assigned_home_latitude", "assigned_home_longitude"]:
            if column in future_items.columns:
                future_items[column] = pd.to_numeric(future_items[column], errors="coerce")
        future_items["schedule_date"] = pd.to_datetime(future_items["schedule_date"], errors="coerce").dt.date
        future_items["month"] = future_items["schedule_date"].apply(month_label)
        future_items["normalized_store_number"] = future_items["store_number"].apply(reconciliation_store_number)
        future_items["before_effective_date"] = future_items["schedule_date"].apply(lambda value: bool(value and value < effective_date))

    duplicate_store_ids = set()
    conflicts = future_items.copy()
    if conflicts.empty:
        conflicts = pd.DataFrame(columns=list(future_items.columns) + ["conflict_type", "recommended_action", "assignment_effective_date", "resolution"])
    else:
        repeated = duplicate_visits(conflicts)
        duplicate_store_ids = set(conflicts.loc[repeated, "store_id"])

        def conflict_type(row):
            reasons = []
            scheduled_id = row.get("scheduled_employee_id")
            assigned_id = row.get("assigned_employee_id")
            if not bool(row.get("scheduled_employee_active", True)):
                reasons.append("Scheduled to Inactive Technician")
            if pd.isna(assigned_id):
                reasons.append("Unassigned Store Still Scheduled")
            elif pd.notna(scheduled_id) and int(scheduled_id) != int(assigned_id):
                reasons.append("Scheduled Technician Does Not Match Current Assignment")
                if bool(row.get("before_effective_date")) and not ignore_effective_date:
                    reasons.append("Current Month Unfinished Before Effective Date")
                else:
                    reasons.append("Store Scheduled After Reassignment")
            if repeated.at[row.name]:
                reasons.append("Duplicate Future Schedule")
            return "; ".join(dict.fromkeys(reasons))

        conflicts["conflict_type"] = conflicts.apply(conflict_type, axis=1)
        conflicts = conflicts[conflicts["conflict_type"].astype(str).str.strip().ne("")].copy()
        conflicts["assignment_effective_date"] = effective_date
        conflicts["work_timing"] = conflicts["schedule_date"].apply(
            lambda value: "Earlier unfinished work" if value and value < effective_date else "Effective-date/future work"
        )
        conflicts["recommended_action"] = conflicts["assigned_employee_id"].apply(
            lambda value: "Transfer unfinished schedule item to current assigned PMT and resequence route" if pd.notna(value) else "Manual review - store is unassigned"
        )
        conflicts["resolution"] = "Unresolved"
        conflicts = conflicts.sort_values(["scheduled_technician", "schedule_date", "store_number"])

    active_assigned = query(
        """
        select s.id as store_id, s.store_number, s.city, s.state,
               s.assigned_pmt_employee_id as assigned_employee_id,
               coalesce(e.full_name, 'Unknown PMT') as assigned_technician,
               coalesce(e.active, false) as assigned_employee_active,
               e.role as assigned_employee_role
        from stores s
        left join employees e on e.id = s.assigned_pmt_employee_id
        where s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and s.assigned_pmt_employee_id is not null
        order by assigned_technician, s.store_number
        """,
        use_cache=False,
    )
    assigned_not_scheduled = pd.DataFrame()
    if not active_assigned.empty:
        active_assigned = active_assigned.copy()
        active_assigned["store_id"] = pd.to_numeric(active_assigned["store_id"], errors="coerce")
        active_assigned["assigned_employee_id"] = pd.to_numeric(active_assigned["assigned_employee_id"], errors="coerce")
        active_assigned["normalized_store_number"] = active_assigned["store_number"].apply(reconciliation_store_number)
        scheduled_pairs = set()
        scheduled_store_ids = set()
        scheduled_employee_ids = set()
        if not future_items.empty:
            scheduled_pairs = set(
                tuple(int(value) for value in pair)
                for pair in future_items[["store_id", "scheduled_employee_id"]].dropna().astype(int).drop_duplicates().values.tolist()
            )
            scheduled_store_ids = set(future_items["store_id"].dropna().astype(int).tolist())
            scheduled_employee_ids = set(future_items["scheduled_employee_id"].dropna().astype(int).tolist())

        def missing_schedule_reason(row):
            if pd.isna(row.get("store_id")) or pd.isna(row.get("assigned_employee_id")):
                return ""
            store_id = int(row["store_id"])
            assigned_employee_id = int(row["assigned_employee_id"])
            if store_id in scheduled_store_ids and (store_id, assigned_employee_id) not in scheduled_pairs:
                return "Assigned Store Missing From Receiving PMT Schedule"
            if assigned_employee_id not in scheduled_employee_ids:
                return "New Technician Has Assigned Stores but No Schedule"
            return ""

        active_assigned["conflict_type"] = active_assigned.apply(missing_schedule_reason, axis=1)
        assigned_not_scheduled = active_assigned[active_assigned["conflict_type"].astype(str).str.strip().ne("")].copy()
        assigned_not_scheduled["recommended_action"] = "Build or add schedule only for this PMT"
        assigned_not_scheduled["assignment_effective_date"] = effective_date
        assigned_not_scheduled["work_timing"] = "Assigned store gap"

    active_pmts = query(
        f"""
        select e.id as employee_id, e.full_name as technician,
               coalesce(assigned.assigned_stores, 0) as assigned_stores,
               coalesce(scheduled.future_schedule_items, 0) as future_schedule_items
        from employees e
        left join (
            select assigned_pmt_employee_id as employee_id, count(*) as assigned_stores
            from stores
            where active = true and coalesce(service_type, 'Standard') = 'Standard' and assigned_pmt_employee_id is not null
            group by assigned_pmt_employee_id
        ) assigned on assigned.employee_id = e.id
        left join (
            select si.employee_id, count(*) as future_schedule_items
            from schedule_items si
            left join pmt_schedule_runs r on r.id=si.pmt_schedule_run_id
            left join schedules sch on sch.id=si.schedule_id
            where upper(coalesce(si.work_type, '')) like '%PMT%'
              and si.schedule_date >= :scan_start_date
              {filters}
              and si.employee_id is not null
            group by si.employee_id
        ) scheduled on scheduled.employee_id = e.id
        where e.active = true and e.role = 'PMT'
        order by e.full_name
        """,
        shared,
        use_cache=False,
    )
    affected_ids = set()
    for column in ["scheduled_employee_id", "assigned_employee_id"]:
        if column in conflicts.columns and not conflicts.empty:
            affected_ids |= set(conflicts[column].dropna().astype(int).tolist())
    if not assigned_not_scheduled.empty:
        affected_ids |= set(assigned_not_scheduled["assigned_employee_id"].dropna().astype(int).tolist())
    if active_pmts.empty:
        affected = pd.DataFrame()
        protected = pd.DataFrame()
    else:
        active_pmts = active_pmts.copy()
        active_pmts["employee_id"] = pd.to_numeric(active_pmts["employee_id"], errors="coerce")
        active_pmts["reconciliation_status"] = active_pmts["employee_id"].apply(lambda value: "Affected" if pd.notna(value) and int(value) in affected_ids else "Protected - No assignment conflict detected")
        affected = active_pmts[active_pmts["reconciliation_status"] == "Affected"].copy()
        protected = active_pmts[active_pmts["reconciliation_status"].str.startswith("Protected")].copy()
    schedule_runs_params = {}
    schedule_runs_filter_sql = "coalesce(lower(trim(status)), '') not in ('draft','snapshot','archived','historical') and"
    if run_id:
        schedule_runs_filter_sql = "id = :run_id and"
        schedule_runs_params["run_id"] = int(run_id)
    schedule_runs_scanned = query(
        f"""
        select count(*) as count
        from pmt_schedule_runs
        where {schedule_runs_filter_sql} coalesce(lower(trim(status)), '') <> 'deleted'
        """,
        schedule_runs_params,
        use_cache=False,
    )
    total_assignments = int(len(active_assigned)) if isinstance(active_assigned, pd.DataFrame) else 0
    total_runs = int(schedule_runs_scanned.iloc[0]["count"] or 0) if not schedule_runs_scanned.empty else 0
    rows_with_store_join = int(future_items["store_id"].notna().sum()) if "store_id" in future_items.columns else 0
    rows_not_joined = int(future_items["store_id"].isna().sum()) if "store_id" in future_items.columns else 0
    null_scheduled_employee_ids = int(future_items["scheduled_employee_id"].isna().sum()) if "scheduled_employee_id" in future_items.columns else 0
    null_assigned_employee_ids = int(future_items["assigned_employee_id"].isna().sum()) if "assigned_employee_id" in future_items.columns else 0
    effective_date_exclusions = int(future_items["before_effective_date"].sum()) if "before_effective_date" in future_items.columns else 0
    diagnostics = {
        "assignment_source": "stores.assigned_pmt_employee_id left joined to employees.id",
        "schedule_source": "schedule_items where work_type contains PMT",
        "technician_identifier": "employees.id",
        "workspace": workspace,
        "pm_assignment_column": "stores.assigned_pmt_employee_id",
        "assignments_loaded": total_assignments,
        "schedule_runs_scanned": total_runs,
        "schedule_items_loaded": len(future_items),
        "rows_successfully_joined": rows_with_store_join,
        "rows_not_joined": rows_not_joined,
        "conflicts_detected": len(conflicts),
        "assigned_not_scheduled_detected": len(assigned_not_scheduled),
        "duplicate_future_store_numbers": len(duplicate_store_ids),
        "null_scheduled_employee_ids": null_scheduled_employee_ids,
        "null_assigned_employee_ids": null_assigned_employee_ids,
        "effective_date_exclusions": effective_date_exclusions,
        "effective_date": str(effective_date),
        "scan_start_date": str(scan_start_date),
        "ignore_effective_date": bool(ignore_effective_date),
        "terminal_statuses_excluded": terminal_statuses,
        "cache_status": "Bypassed safe_query cache for reconciliation scan",
        "scan_timestamp": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }
    return {
        "future_items": future_items,
        "conflicts": conflicts,
        "assigned_not_scheduled": assigned_not_scheduled,
        "affected": affected,
        "protected": protected,
        "diagnostics": diagnostics,
    }


def pmt_reconciliation_package_bytes(scan, effective_date, reason=""):
    from openpyxl.styles import Font, PatternFill

    buffer = io.BytesIO()
    conflicts = scan.get("conflicts", pd.DataFrame())
    assigned_not_scheduled = scan.get("assigned_not_scheduled", pd.DataFrame())
    affected = scan.get("affected", pd.DataFrame())
    protected = scan.get("protected", pd.DataFrame())
    color_legend = pd.DataFrame(
        [
            {"Color Code": color_name, "Meaning": meaning, "Excel Fill": color}
            for color, color_name, meaning in RECONCILIATION_COLOR_RULES
        ]
    )

    def add_color_code(df):
        if df.empty:
            return df
        coded = df.copy()
        coded.insert(0, "Color Code", coded.apply(reconciliation_row_color_name, axis=1))
        return coded

    conflict_export = add_color_code(conflicts)
    assigned_export = add_color_code(assigned_not_scheduled)
    summary = pd.DataFrame(
        [
            {"Metric": "Effective Date", "Value": str(effective_date)},
            {"Metric": "Reason", "Value": reason},
            {"Metric": "Schedule Conflicts", "Value": len(conflicts)},
            {"Metric": "Assigned But Not Scheduled", "Value": len(assigned_not_scheduled)},
            {"Metric": "Affected Technicians", "Value": len(affected)},
            {"Metric": "Protected Unaffected Technicians", "Value": len(protected)},
            {"Metric": "Color Coding", "Value": "See Color Legend tab. Colored rows use the same rules as the Reconciliation page."},
        ]
    )
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        summary.to_excel(writer, index=False, sheet_name="Summary")
        color_legend.to_excel(writer, index=False, sheet_name="Color Legend")
        pmt_excel_output_rows(conflict_export).to_excel(writer, index=False, sheet_name="Schedule Conflicts")
        pmt_excel_output_rows(assigned_export).to_excel(writer, index=False, sheet_name="Assigned Not Scheduled")
        pmt_excel_output_rows(affected).to_excel(writer, index=False, sheet_name="Affected Techs")
        pmt_excel_output_rows(protected).to_excel(writer, index=False, sheet_name="Unaffected Techs")
        manual_review = conflicts[
            conflicts.get("assigned_employee_id", pd.Series(dtype=float)).isna()
        ].copy() if not conflicts.empty else pd.DataFrame()
        manual_review_export = add_color_code(manual_review)
        pmt_excel_output_rows(manual_review_export).to_excel(writer, index=False, sheet_name="Manual Review")

        workbook = writer.book
        for sheet_name in ["Summary", "Color Legend", "Schedule Conflicts", "Assigned Not Scheduled", "Affected Techs", "Unaffected Techs", "Manual Review"]:
            sheet = workbook[sheet_name]
            sheet.freeze_panes = "A2"
            if sheet.max_row and sheet.max_column:
                sheet.auto_filter.ref = sheet.dimensions
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
            for cell in sheet[1]:
                cell.font = Font(bold=True)

        for row_index, (color, _, _) in enumerate(RECONCILIATION_COLOR_RULES, start=2):
            fill = PatternFill("solid", fgColor=color.replace("#", "").upper())
            for cell in workbook["Color Legend"][row_index]:
                cell.fill = fill

        def apply_reconciliation_fills(sheet_name, source_df):
            if source_df.empty:
                return
            sheet = workbook[sheet_name]
            for excel_row, (_, source_row) in enumerate(source_df.iterrows(), start=2):
                color = reconciliation_row_color(source_row)
                if not color:
                    continue
                fill = PatternFill("solid", fgColor=color.replace("#", "").upper())
                for cell in sheet[excel_row]:
                    cell.fill = fill

        apply_reconciliation_fills("Schedule Conflicts", conflicts)
        apply_reconciliation_fills("Assigned Not Scheduled", assigned_not_scheduled)
        apply_reconciliation_fills("Manual Review", manual_review)
    return buffer.getvalue()


RECONCILIATION_COLOR_RULES = [
    ("#fee2e2", "Red", "Scheduled to inactive technician or inactive owner issue"),
    ("#ffedd5", "Orange", "Earlier unfinished work that still needs reassignment"),
    ("#dbeafe", "Blue", "Scheduled PMT does not match current assigned PMT"),
    ("#f3e8ff", "Purple", "Duplicate future/unfinished schedule row"),
    ("#fef9c3", "Yellow", "Assigned store is missing from receiving PMT schedule"),
    ("#e5e7eb", "Gray", "Store is unassigned but still scheduled"),
]


def reconciliation_row_color(row):
    conflict_text = clean(row.get("conflict_type", "")).lower()
    timing_text = clean(row.get("work_timing", "")).lower()
    if "inactive" in conflict_text:
        return "#fee2e2"
    if "earlier unfinished" in timing_text:
        return "#ffedd5"
    if "does not match" in conflict_text or "after reassignment" in conflict_text:
        return "#dbeafe"
    if "duplicate" in conflict_text:
        return "#f3e8ff"
    if "missing" in conflict_text or "no schedule" in conflict_text:
        return "#fef9c3"
    if "unassigned" in conflict_text:
        return "#e5e7eb"
    return ""


def reconciliation_row_color_name(row):
    color = reconciliation_row_color(row)
    for rule_color, color_name, _ in RECONCILIATION_COLOR_RULES:
        if rule_color == color:
            return color_name
    return ""


def compare_preview(scan, selected_item_ids, monthly_target_override=None, *, query, workday):
    selected_ids = {int(value) for value in selected_item_ids if pd.notna(value)}
    base = scan.get("future_items", pd.DataFrame()).copy()
    conflicts = scan.get("conflicts", pd.DataFrame()).copy()
    protected = scan.get("protected", pd.DataFrame()).copy()
    if base.empty:
        return {"compare": pd.DataFrame(), "old_schedule": pd.DataFrame(), "new_schedule": pd.DataFrame(), "protected": protected}

    for column in ["schedule_item_id", "scheduled_employee_id", "assigned_employee_id", "sequence_number", "store_id"]:
        if column in base.columns:
            base[column] = pd.to_numeric(base[column], errors="coerce")
    base["month_start"] = base["schedule_date"].apply(lambda value: month_start(value) if value else None)
    base["old_employee_id"] = base["scheduled_employee_id"]
    base["old_technician"] = base["scheduled_technician"]
    base["old_sequence_number"] = base["sequence_number"]
    base["old_schedule_date"] = base["schedule_date"]
    base["old_month"] = base["month"]
    base["new_employee_id"] = base["scheduled_employee_id"]
    base["new_technician"] = base["scheduled_technician"]
    base["new_sequence_number"] = base["sequence_number"]
    base["new_schedule_date"] = base["schedule_date"]
    base["new_month_start"] = base["month_start"]
    base["new_month"] = base["month"]
    base["new_home_latitude"] = base.get("scheduled_home_latitude")
    base["new_home_longitude"] = base.get("scheduled_home_longitude")
    base["proposed_change"] = "No change"

    transferable = base["schedule_item_id"].fillna(-1).astype(int).isin(selected_ids) & base["assigned_employee_id"].notna()
    receiving_rebalances = {}
    base.loc[transferable, "new_employee_id"] = base.loc[transferable, "assigned_employee_id"]
    base.loc[transferable, "new_technician"] = base.loc[transferable, "assigned_technician"]
    base.loc[transferable, "new_home_latitude"] = base.loc[transferable, "assigned_home_latitude"]
    base.loc[transferable, "new_home_longitude"] = base.loc[transferable, "assigned_home_longitude"]
    base.loc[transferable, "proposed_change"] = "Transfer to current assigned PMT"
    effective_date = scalar_date(scan.get("diagnostics", {}).get("effective_date")) or date.today()
    for index, row in base.loc[transferable].iterrows():
        old_date = row.get("old_schedule_date")
        assigned_id = row.get("assigned_employee_id")
        if old_date and old_date < month_start(date.today()) and pd.notna(assigned_id):
            new_date = workday(month_start(date.today()), employee_id=int(assigned_id))
            base.at[index, "new_schedule_date"] = new_date
            base.at[index, "new_month_start"] = month_start(new_date)
            base.at[index, "new_month"] = month_label(month_start(new_date))
            base.at[index, "proposed_change"] = "Transfer to current assigned PMT and carry forward to current month"
        if pd.notna(assigned_id):
            rebalance_key = int(assigned_id)
            rebalance_start = max(month_start(base.at[index, "new_schedule_date"]), month_start(effective_date))
            receiving_rebalances[rebalance_key] = min(receiving_rebalances.get(rebalance_key, rebalance_start), rebalance_start)

    monthly_targets = {}
    if receiving_rebalances:
        target_ids = sorted(receiving_rebalances.keys())
        placeholders = ", ".join([f":employee_id_{idx}" for idx, _ in enumerate(target_ids)])
        target_params = {f"employee_id_{idx}": employee_id for idx, employee_id in enumerate(target_ids)}
        target_rows = query(
            f"""
            select id as employee_id, coalesce(monthly_pmt_store_target, 10) as monthly_target
            from employees
            where id in ({placeholders})
            """,
            target_params,
            use_cache=False,
        )
        if not target_rows.empty:
            monthly_targets = target_rows.set_index("employee_id")["monthly_target"].fillna(10).astype(int).to_dict()

    for employee_id, start_month_value in receiving_rebalances.items():
        monthly_target = max(1, int(monthly_target_override or monthly_targets.get(employee_id, 10) or 10))
        mask = (
            base["new_employee_id"].notna()
            & (base["new_employee_id"].astype("Int64") == int(employee_id))
            & base["new_month_start"].notna()
            & (base["new_month_start"] >= start_month_value)
        )
        tech_rows = base.loc[mask].copy()
        if tech_rows.empty:
            continue
        home_lat = to_float(tech_rows["new_home_latitude"].dropna().iloc[0]) if tech_rows["new_home_latitude"].notna().any() else None
        home_lon = to_float(tech_rows["new_home_longitude"].dropna().iloc[0]) if tech_rows["new_home_longitude"].notna().any() else None

        def rebalance_key(row):
            lat = to_float(row.get("latitude"))
            lon = to_float(row.get("longitude"))
            distance = haversine_miles(home_lat, home_lon, lat, lon) if home_lat is not None and home_lon is not None and lat is not None and lon is not None else 999999
            old_date = row.get("old_schedule_date") or date.max
            carry_forward = old_date < start_month_value
            return (0 if carry_forward else 1, distance, clean(row.get("store_number")), old_date, int(row.get("old_sequence_number") or 0))

        cursor_month = start_month_value
        sequence_number = 1
        for index in sorted(tech_rows.index.tolist(), key=lambda idx: rebalance_key(tech_rows.loc[idx])):
            if sequence_number > monthly_target:
                cursor_month = add_months(cursor_month, 1)
                sequence_number = 1
            original_month = base.at[index, "new_month_start"]
            original_sequence = int(base.at[index, "new_sequence_number"] or 0)
            base.at[index, "new_schedule_date"] = workday(cursor_month, employee_id=int(employee_id))
            base.at[index, "new_month_start"] = cursor_month
            base.at[index, "new_month"] = month_label(cursor_month)
            base.at[index, "new_sequence_number"] = sequence_number
            if original_month != cursor_month or original_sequence != sequence_number:
                old_change = clean(base.at[index, "proposed_change"])
                base.at[index, "proposed_change"] = "Receiving PMT schedule rebalanced" if old_change == "No change" else f"{old_change}; receiving PMT schedule rebalanced"
            sequence_number += 1

    touched_pairs = set()
    for _, row in base.loc[transferable].iterrows():
        month_value = row.get("month_start")
        new_month_value = row.get("new_month_start")
        if pd.notna(row.get("old_employee_id")) and month_value:
            touched_pairs.add((int(row["old_employee_id"]), month_value))
        if pd.notna(row.get("new_employee_id")) and new_month_value:
            touched_pairs.add((int(row["new_employee_id"]), new_month_value))

    for employee_id, month_value in touched_pairs:
        mask = (
            base["new_employee_id"].notna()
            & (base["new_employee_id"].astype("Int64") == int(employee_id))
            & (base["new_month_start"] == month_value)
        )
        month_rows = base.loc[mask].copy()
        if month_rows.empty:
            continue
        home_lat = to_float(month_rows["new_home_latitude"].dropna().iloc[0]) if month_rows["new_home_latitude"].notna().any() else None
        home_lon = to_float(month_rows["new_home_longitude"].dropna().iloc[0]) if month_rows["new_home_longitude"].notna().any() else None

        def route_key(row):
            lat = to_float(row.get("latitude"))
            lon = to_float(row.get("longitude"))
            distance = haversine_miles(home_lat, home_lon, lat, lon) if home_lat is not None and home_lon is not None and lat is not None and lon is not None else 999999
            return (distance, clean(row.get("store_number")), row.get("old_schedule_date") or date.max, int(row.get("old_sequence_number") or 0))

        ordered_indexes = sorted(month_rows.index.tolist(), key=lambda idx: route_key(month_rows.loc[idx]))
        for new_sequence, index in enumerate(ordered_indexes, start=1):
            old_change = clean(base.at[index, "proposed_change"])
            base.at[index, "new_sequence_number"] = new_sequence
            if old_change == "No change" and int(base.at[index, "old_sequence_number"] or 0) != int(new_sequence):
                base.at[index, "proposed_change"] = "Route order adjusted in affected month"

    compare = base.copy()
    compare["change_status"] = compare["proposed_change"]
    current_month = month_start(date.today())
    compare_current_forward = compare[compare["new_month_start"].notna() & (compare["new_month_start"] >= current_month)].copy()
    compare_columns = [
        "change_status", "store_number", "city", "state", "old_technician", "new_technician",
        "old_month", "new_month", "old_schedule_date", "new_schedule_date", "old_sequence_number",
        "new_sequence_number", "status", "schedule_name", "conflict_type",
    ]
    if "conflict_type" not in compare_current_forward.columns and not conflicts.empty:
        conflict_lookup = conflicts.set_index("schedule_item_id")["conflict_type"].to_dict()
        compare_current_forward["conflict_type"] = compare_current_forward["schedule_item_id"].map(conflict_lookup).fillna("")

    old_schedule = compare_current_forward[
        ["old_month", "old_schedule_date", "old_sequence_number", "old_technician", "store_number", "city", "state", "status", "schedule_name"]
    ].rename(columns={
        "old_month": "month",
        "old_schedule_date": "schedule_date",
        "old_sequence_number": "sequence_number",
        "old_technician": "technician",
    }).sort_values(["month", "technician", "sequence_number", "store_number"])
    new_schedule = compare_current_forward[
        ["new_month", "new_schedule_date", "new_sequence_number", "new_technician", "store_number", "city", "state", "status", "schedule_name", "proposed_change"]
    ].rename(columns={
        "new_month": "month",
        "new_schedule_date": "schedule_date",
        "new_sequence_number": "sequence_number",
        "new_technician": "technician",
    }).sort_values(["month", "technician", "sequence_number", "store_number"])
    compare_view = compare_current_forward[
        [col for col in compare_columns if col in compare_current_forward.columns]
    ].sort_values(["old_technician", "old_month", "old_sequence_number", "store_number"])
    return {"compare": compare_view, "old_schedule": old_schedule, "new_schedule": new_schedule, "protected": protected}


def pmt_team_for_employee(session, employee):
    if not employee:
        return None
    team = session.scalars(
        select(Team).where(Team.team_name == employee.full_name, Team.team_type == "PMT")
    ).first()
    if not team:
        team = Team(
            team_name=employee.full_name,
            team_type="PMT",
            city=employee.home_city or employee.base_city or "",
            state=employee.home_state or employee.base_state or "",
            active=True,
        )
        session.add(team)
        session.flush()
    else:
        team.active = True
    return team


def is_active_pmt_schedule_item(item):
    if not item:
        return False
    if "PMT" not in clean(getattr(item, "work_type", "")).upper():
        return False
    terminal_statuses = PMT_COMPLETED_STATUSES | PMT_CANCELED_STATUSES
    return (not pmt_inactive_source(getattr(item, "schedule_source", ""))
            and normalize_schedule_status(getattr(item, "status", "")) not in terminal_statuses)


def apply_transfers(session, schedule_item_ids, effective_date, reason="", monthly_target=10, *, actor, query, workday):
    selected_ids = [int(value) for value in schedule_item_ids if pd.notna(value)]
    if not selected_ids:
        return {"transferred": 0, "superseded": 0, "resequenced_rows": 0, "snapshots_created": 0}
    transferred = 0
    superseded = 0
    resequenced_rows = 0
    rebuilt_rows = 0
    rebuild_overflow = 0
    touched_months = set()
    affected_rebuilds = {}
    snapshots_created = create_pmt_reconciliation_snapshots(session, selected_ids, reason, actor=actor)
    team_cache = {}
    for item_id in selected_ids:
        item = session.get(ScheduleItem, int(item_id))
        if not is_active_pmt_schedule_item(item):
            continue
        store = session.get(Store, int(item.store_id)) if item.store_id else None
        assigned_employee_id = int(store.assigned_pmt_employee_id) if store and store.assigned_pmt_employee_id else None
        if not assigned_employee_id or item.employee_id == assigned_employee_id:
            continue
        # A single imported run can contain recurring visits in different half-years.
        run = session.get(PMTScheduleRun, item.pmt_schedule_run_id)
        first, last = release_bounds(item.schedule_date)
        if not run or not run.cycle_start <= item.schedule_date <= run.cycle_end:
            raise RouteConfigurationError(
                f"Store {store.store_number} is outside its published schedule dates. Review the original visit before transferring."
            )
        if max(date.today(), effective_date) > last:
            raise RouteConfigurationError(
                f"Store {store.store_number} belongs to an earlier release cycle. Review outstanding orders before scheduling a return."
            )
        duplicate = session.scalars(
            select(ScheduleItem)
            .where(
                ScheduleItem.pmt_schedule_run_id == run.id,
                ScheduleItem.schedule_date.between(max(first, run.cycle_start), min(last, run.cycle_end)),
                ScheduleItem.id != int(item.id),
                func.upper(func.coalesce(ScheduleItem.work_type, "")).like("%PMT%"),
                ScheduleItem.store_id == int(item.store_id),
                ScheduleItem.employee_id == assigned_employee_id,
                active_pmt_status_condition(ScheduleItem.status),
                live_pmt_schedule_item(),
            )
            .order_by(ScheduleItem.schedule_date, ScheduleItem.sequence_number, ScheduleItem.id)
        ).first()
        old_employee_id = item.employee_id
        old_month_value = month_start(item.schedule_date)
        target_schedule_date = item.schedule_date
        if item.schedule_date < month_start(date.today()):
            target_schedule_date = workday(month_start(date.today()), employee_id=assigned_employee_id)
        if duplicate:
            item.status = "Transferred"
            item.schedule_source = "PMT Reconciliation Superseded"
            note_parts = [
                clean(item.completion_notes),
                f"Reconciliation superseded by item #{duplicate.id} for current assigned PMT.",
                clean(reason),
            ]
            item.completion_notes = " | ".join([part for part in note_parts if part])
            superseded += 1
            touched_months.add((old_employee_id, old_month_value, item.pmt_schedule_run_id))
            continue
        employee = session.get(Employee, assigned_employee_id)
        if assigned_employee_id not in team_cache:
            team_cache[assigned_employee_id] = pmt_team_for_employee(session, employee)
        team = team_cache[assigned_employee_id]
        if item.original_schedule_date is None:
            item.original_schedule_date = item.schedule_date
        item.employee_id = assigned_employee_id
        item.team_id = int(team.id) if team else None
        item.schedule_date = target_schedule_date
        item.cycle_label = month_label(month_start(target_schedule_date))
        item.schedule_source = revised_visit_source(item.schedule_source, "PMT Assignment Reconciliation")
        note_parts = [
            clean(item.completion_notes),
            f"Transferred from employee_id={old_employee_id} to employee_id={assigned_employee_id} after PMT assignment reconciliation effective {effective_date}.",
            f"Original schedule date {item.original_schedule_date}; new schedule date {target_schedule_date}.",
            clean(reason),
        ]
        item.completion_notes = " | ".join([part for part in note_parts if part])
        transferred += 1
        touched_months.add((old_employee_id, old_month_value, item.pmt_schedule_run_id))
        touched_months.add((assigned_employee_id, month_start(target_schedule_date), item.pmt_schedule_run_id))
        rebalance_start = max(month_start(target_schedule_date), month_start(effective_date))
        for affected_employee_id in [old_employee_id, assigned_employee_id]:
            rebuild_key = (int(affected_employee_id), item.pmt_schedule_run_id, first)
            affected_rebuilds[rebuild_key] = min(affected_rebuilds.get(rebuild_key, rebalance_start), rebalance_start)
    for employee_id, month_value, run_id in touched_months:
        if (int(employee_id), run_id, release_bounds(month_value)[0]) not in affected_rebuilds:
            resequenced_rows += resequence_pmt_month(session, run_id, employee_id, month_value)
    for (employee_id, run_id, _), start_month_value in affected_rebuilds.items():
        result = rebuild_pmt_employee_from_current_assignments(session, run_id, employee_id, start_month_value, monthly_target, reason, query=query, workday=workday)
        rebuilt_rows += int(result.get("scheduled", 0))
        rebuild_overflow += int(result.get("overflow", 0))
        superseded += int(result.get("superseded", 0))
    return {"transferred": transferred, "superseded": superseded, "resequenced_rows": resequenced_rows, "rebuilt_rows": rebuilt_rows, "rebuild_overflow": rebuild_overflow, "snapshots_created": snapshots_created}


def rebuild_pmt_employee_from_current_assignments(session, run_id, employee_id, start_month_value, monthly_target=10, reason="", *, query, workday, review=None, finished=()):
    """Run the original rebuild, optionally checking the exact changes before any writes."""
    run = session.get(PMTScheduleRun, int(run_id)) if run_id is not None else None
    employee = session.get(Employee, int(employee_id)) if employee_id is not None else None
    if run is None or employee is None:
        return {"assigned": 0, "scheduled": 0, "overflow": 0, "created": 0, "updated": 0, "superseded": 0}
    start_value = month_start(start_month_value)
    if run.cycle_start:
        start_value = max(start_value, month_start(run.cycle_start))
    cycle_end = min(run.cycle_end or date.max, release_bounds(start_value)[1])
    if start_value > cycle_end:
        return {"assigned": 0, "scheduled": 0, "overflow": 0, "created": 0, "updated": 0, "superseded": 0}
    schedule_id = session.scalar(
        select(ScheduleItem.schedule_id)
        .where(ScheduleItem.pmt_schedule_run_id == int(run_id))
        .order_by(ScheduleItem.schedule_id)
    )
    if schedule_id is None:
        return {"assigned": 0, "scheduled": 0, "overflow": 0, "created": 0, "updated": 0, "superseded": 0}
    stores = session.execute(
        select(Store)
        .where(
            Store.active == True,  # noqa: E712
            func.coalesce(Store.service_type, "Standard") == "Standard",
            Store.assigned_pmt_employee_id == int(employee_id),
        )
        .order_by(Store.store_number)
    ).scalars().all()
    assigned_count = len(stores)
    monthly_target = max(1, int(monthly_target or getattr(employee, "monthly_pmt_store_target", None) or run.default_monthly_target or 10))
    months_available = 1
    cursor = start_value
    while add_months(cursor, 1) <= month_start(cycle_end):
        months_available += 1
        cursor = add_months(cursor, 1)
    capacity = monthly_target * months_available
    schedule_history, backlog_history = pmt_store_history(query)
    assignment_rows = []
    home_lat = to_float(getattr(employee, "home_latitude", None))
    home_lon = to_float(getattr(employee, "home_longitude", None))
    for store in stores:
        if store.id in finished:
            continue
        distance = None
        if home_lat is not None and home_lon is not None and store.latitude is not None and store.longitude is not None:
            distance = haversine_miles(home_lat, home_lon, float(store.latitude), float(store.longitude))
        assignment_rows.append(
            {
                "employee_id": int(employee_id),
                "technician_name": employee.full_name,
                "store_id": int(store.id),
                "store_number": clean(store.store_number),
                "store_address": clean(store.address),
                "store_city": clean(store.city),
                "store_state": clean(store.state),
                "store_zip": clean(store.zip),
                "latitude": store.latitude,
                "longitude": store.longitude,
                "home_latitude": home_lat,
                "home_longitude": home_lon,
                "distance_from_home": distance,
            }
        )
    assignments = pd.DataFrame(assignment_rows)
    if assignments.empty:
        active_employee_items = session.scalars(
            select(ScheduleItem).where(
                ScheduleItem.pmt_schedule_run_id == int(run_id),
                ScheduleItem.employee_id == int(employee_id),
                func.upper(func.coalesce(ScheduleItem.work_type, "")).like("%PMT%"),
                active_pmt_status_condition(ScheduleItem.status),
                ScheduleItem.schedule_date >= start_value,
                ScheduleItem.schedule_date <= cycle_end,
            )
        ).all()
        if review is not None and not review([], pd.DataFrame(), active_employee_items, set()):
            return None
        for item in active_employee_items:
            if item.original_schedule_date is None:
                item.original_schedule_date = item.schedule_date
            item.status = "Transferred"
            item.schedule_source = "PMT Reconciliation Superseded - No Current Assignment"
        return {"assigned": 0, "scheduled": 0, "overflow": 0, "created": 0, "updated": 0, "superseded": len(active_employee_items)}
    coordinates = assignments.apply(coordinates_available, axis=1)
    schedulable = assignments[coordinates].copy()
    unschedulable = assignments[~coordinates].copy()
    prioritized = apply_pmt_rotation_priority(schedulable, schedule_history, backlog_history, start_value) if not schedulable.empty else pd.DataFrame()
    direction = run.direction
    if direction == "Per technician":
        _, separator, saved_directions = (run.notes or "").partition("\nRoute directions: ")
        if separator:
            direction = json.loads(saved_directions).get(str(employee_id), "North to South")
    planned_route = direction == PMT_RECOMMENDED_ROUTE or direction in HOME_OPTIONS
    if planned_route and not prioritized.empty:
        imported = (priority_store_ids(carryover_records(session, open_only=True, before=start_value))
                    if direction in HOME_OPTIONS else set())
        routes, overflow = pmt_monthly_routes(
            prioritized.assign(imported_carryover=prioritized["store_id"].isin(imported)),
            monthly_target, months_available, direction,
        )
        scheduled = pd.concat(routes)
    else:
        scheduled = (
            order_territory_stores(prioritized, direction).sort_values("rotation_priority_group", kind="stable").head(capacity)
            if not prioritized.empty else pd.DataFrame()
        )
        overflow = prioritized.drop(index=scheduled.index).copy()
    if not unschedulable.empty:
        overflow = pd.concat([overflow, unschedulable], ignore_index=True)
    scheduled_store_ids = set(scheduled["store_id"].dropna().astype(int).tolist()) if not scheduled.empty else set()
    assigned_store_ids = set(assignments["store_id"].dropna().astype(int).tolist())
    impacted_items = session.scalars(
        select(ScheduleItem).where(
            ScheduleItem.pmt_schedule_run_id == int(run_id),
            func.upper(func.coalesce(ScheduleItem.work_type, "")).like("%PMT%"),
            active_pmt_status_condition(ScheduleItem.status),
            ScheduleItem.schedule_date >= start_value,
            ScheduleItem.schedule_date <= cycle_end,
        )
    ).all()
    active_by_store = {}
    active_employee_items = []
    for item in impacted_items:
        if item.employee_id == int(employee_id):
            active_employee_items.append(item)
        if item.store_id in assigned_store_ids:
            active_by_store.setdefault(int(item.store_id), []).append(item)
    created = 0
    updated = 0
    superseded = 0
    superseded_item_ids = set()
    now = datetime.utcnow()
    placements = []
    current_month = start_value
    sequence_number = 1
    if not scheduled.empty:
        remaining = scheduled.copy()
        for month_index in range(months_available):
            if remaining.empty:
                break
            current_month = add_months(start_value, month_index)
            month_pool = remaining.head(monthly_target)
            if not planned_route:
                month_pool = order_territory_stores(month_pool, direction)
            remaining = remaining.iloc[len(month_pool):]
            calendar = limited_workdays(clean(run.schedule_mode), current_month, int(employee_id), query=query)
            for sequence_number, (_, row) in enumerate(month_pool.iterrows(), start=1):
                store_id = int(row["store_id"])
                existing_rows = active_by_store.get(store_id, [])
                target_rows = [item for item in existing_rows if item.employee_id == int(employee_id)]
                keep_item = target_rows[0] if target_rows else existing_rows[0] if existing_rows else None
                schedule_date = (limited_stop_date(calendar, sequence_number, current_month, employee.full_name)
                                 if calendar else workday(current_month, employee_id=int(employee_id)))
                if clean(run.schedule_mode) == "Monthly schedule with daily stops":
                    schedule_date = workday(current_month + timedelta(days=(sequence_number - 1)), employee_id=int(employee_id))
                placements.append((store_id, schedule_date, sequence_number, current_month, keep_item))
    # The backlog permits one open row per store and technician in a run.
    # A later half-year must never reuse an earlier outstanding obligation.
    if not overflow.empty:
        pending = session.scalars(select(PMTScheduleBacklog).where(
            PMTScheduleBacklog.pmt_schedule_run_id == int(run_id),
            PMTScheduleBacklog.employee_id == int(employee_id),
            PMTScheduleBacklog.store_id.in_(overflow["store_id"].astype(int).tolist()),
            PMTScheduleBacklog.status == "Not Scheduled",
        )).all()
        pending_by_store = {entry.store_id: entry for entry in pending}
        for entry in pending:
            if release_bounds(entry.cycle_start) != release_bounds(start_value):
                raise RouteConfigurationError(
                    f"Store {session.get(Store, entry.store_id).store_number} already has backlog in another release cycle. "
                    "Review the outstanding work before rebuilding."
                )
    if review is not None and not review(placements, overflow, impacted_items, assigned_store_ids):
        return None
    team = pmt_team_for_employee(session, employee)
    for store_id, schedule_date, sequence_number, current_month, keep_item in placements:
        existing_rows = active_by_store.get(store_id, [])
        if keep_item is None:
            keep_item = ScheduleItem(
                schedule_id=int(schedule_id),
                schedule_date=schedule_date,
                sequence_number=int(sequence_number),
                store_id=store_id,
                employee_id=int(employee_id),
                team_id=int(team.id) if team else None,
                work_type="PMT",
                status="Scheduled",
                schedule_source="PMT Assignment Reconciliation Rebuild",
                pmt_schedule_run_id=int(run_id),
                cycle_label=month_label(current_month),
                completion_notes=clean(reason),
                created_at=now,
            )
            session.add(keep_item)
            session.flush()
            created += 1
        else:
            if keep_item.original_schedule_date is None and keep_item.schedule_date != schedule_date:
                keep_item.original_schedule_date = keep_item.schedule_date
            keep_item.employee_id = int(employee_id)
            keep_item.team_id = int(team.id) if team else None
            keep_item.schedule_date = schedule_date
            keep_item.sequence_number = int(sequence_number)
            keep_item.status = "Scheduled"
            keep_item.schedule_source = revised_visit_source(keep_item.schedule_source, "PMT Assignment Reconciliation Rebuild")
            keep_item.cycle_label = month_label(current_month)
            keep_item.completion_notes = " | ".join([part for part in [clean(keep_item.completion_notes), clean(reason)] if part])
            updated += 1
        for item in existing_rows:
            if item.id == keep_item.id:
                continue
            if item.original_schedule_date is None:
                item.original_schedule_date = item.schedule_date
            item.status = "Transferred"
            item.schedule_source = "PMT Assignment Reconciliation Rebuild Superseded"
            item.completion_notes = " | ".join([part for part in [clean(item.completion_notes), f"Superseded by rebuilt schedule item #{keep_item.id}.", clean(reason)] if part])
            superseded_item_ids.add(int(item.id))
            superseded += 1
    for store_id, existing_rows in active_by_store.items():
        if store_id in scheduled_store_ids:
            continue
        for item in existing_rows:
            if int(item.id) in superseded_item_ids:
                continue
            if item.original_schedule_date is None:
                item.original_schedule_date = item.schedule_date
            item.status = "Transferred"
            item.schedule_source = "PMT Assignment Reconciliation Rebuild Overflow Removed"
            item.completion_notes = " | ".join([part for part in [clean(item.completion_notes), "Removed from active future schedule because this current assignment did not fit the rebuild capacity.", clean(reason)] if part])
            superseded_item_ids.add(int(item.id))
            superseded += 1
    for item in active_employee_items:
        if item.store_id in scheduled_store_ids:
            continue
        if int(item.id) in superseded_item_ids:
            continue
        if item.original_schedule_date is None:
            item.original_schedule_date = item.schedule_date
        item.status = "Transferred"
        item.schedule_source = "PMT Assignment Reconciliation Rebuild Removed"
        item.completion_notes = " | ".join([part for part in [clean(item.completion_notes), "Removed from active future schedule because the PMT rebuild uses current assignments and monthly capacity.", clean(reason)] if part])
        superseded_item_ids.add(int(item.id))
        superseded += 1
    overflow_count = 0
    if not overflow.empty:
        for _, row in overflow.iterrows():
            store_id = scalar_int(row.get("store_id"), 0)
            if not store_id:
                continue
            existing = pending_by_store.get(store_id)
            backlog = existing or PMTScheduleBacklog(
                pmt_schedule_run_id=int(run_id),
                employee_id=int(employee_id),
                store_id=store_id,
                cycle_start=start_value,
                cycle_end=cycle_end,
            )
            if not existing:
                session.add(backlog)
            backlog.status = "Not Scheduled"
            backlog.reason = "Did not fit PMT reconciliation rebuild capacity or missing coordinates"
            backlog.cycles_missed = max(int(getattr(backlog, "cycles_missed", 0) or 0), scalar_int(row.get("cycles_missed"), 1))
            backlog.priority_score = max(int(getattr(backlog, "priority_score", 0) or 0), scalar_int(row.get("rotation_priority_score"), 1000))
            backlog.last_scheduled_month = scalar_date(row.get("last_scheduled_month"))
            backlog.last_completed_date = scalar_date(row.get("last_completed_date"))
            backlog.last_completed_month = month_start(backlog.last_completed_date) if backlog.last_completed_date else None
            backlog.notes = f"PMT reconciliation rebuild run {run_id}: {backlog.reason}"
            overflow_count += 1
    run.store_count = int(session.scalar(
        select(func.count(func.distinct(ScheduleItem.store_id))).where(
            ScheduleItem.pmt_schedule_run_id == int(run_id),
            ScheduleItem.work_type == "PMT",
            ScheduleItem.status.in_(PMT_ACTIVE_STATUS_VALUES),
        )
    ) or 0)
    run.unscheduled_count = int(session.scalar(
        select(func.count(PMTScheduleBacklog.id)).where(
            PMTScheduleBacklog.pmt_schedule_run_id == int(run_id),
            PMTScheduleBacklog.status.in_(PMT_BACKLOG_OPEN_STATUSES),
        )
    ) or 0)
    return {
        "assigned": assigned_count,
        "scheduled": len(scheduled_store_ids),
        "overflow": overflow_count,
        "created": created,
        "updated": updated,
        "superseded": superseded,
        "monthly_target": monthly_target,
        "months_available": months_available,
    }


def pmt_reconciliation_compare_workbook_bytes(preview):
    sheets = {"Compare Old vs New": preview.get("compare", pd.DataFrame()),
              "Old Schedule": preview.get("old_schedule", pd.DataFrame()),
              "New Schedule Preview": preview.get("new_schedule", pd.DataFrame()),
              "Protected Techs": preview.get("protected", pd.DataFrame())}
    for key, title in (("overflow", "Backlog Changes"), ("overlaps", "Overlapping Stops")):
        if key in preview and not preview[key].empty:
            sheets[title] = preview[key]
    return comparison_workbook(sheets)


def comparison_workbook(sheets):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for title, frame in sheets.items():
            pmt_excel_output_rows(frame).to_excel(writer, index=False, sheet_name=title)
        for sheet in writer.sheets.values():
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    return buffer.getvalue()


def pmt_manage_run_items(run_id, *, query):
    df = query(
        """
        select si.id as schedule_item_id, si.schedule_id, si.schedule_date, si.sequence_number,
               si.employee_id, e.full_name as technician, e.home_latitude, e.home_longitude,
               si.store_id, s.store_number, s.address, s.city, s.state, s.zip,
               s.assigned_pmt_employee_id, owner.full_name as assigned_technician,
               s.latitude, s.longitude, si.work_type, si.status, si.cycle_label,
               si.schedule_source, si.original_schedule_date,
               si.completion_notes as notes
        from schedule_items si
        left join employees e on e.id = si.employee_id
        left join stores s on s.id = si.store_id
        left join employees owner on owner.id = s.assigned_pmt_employee_id
        where si.pmt_schedule_run_id = :run_id
          and si.work_type = 'PMT'
        order by si.schedule_date, e.full_name, si.sequence_number, s.store_number
        """,
        {"run_id": int(run_id)},
        use_cache=False,
    )
    if df.empty:
        return ensure_pmt_schedule_columns(df)
    df = df.copy()
    df["schedule_date"] = pd.to_datetime(df["schedule_date"], errors="coerce")
    df = df.dropna(subset=["schedule_date"])
    if df.empty:
        return ensure_pmt_schedule_columns(df)
    df["month_start"] = df["schedule_date"].dt.to_period("M").dt.to_timestamp().dt.date
    df["month"] = df["month_start"].apply(month_label)
    df["schedule_date"] = df["schedule_date"].dt.date
    df["original_schedule_date"] = pd.to_datetime(df.get("original_schedule_date"), errors="coerce").dt.date
    for column in ["employee_id", "store_id", "schedule_item_id", "schedule_id", "sequence_number", "assigned_pmt_employee_id"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    return ensure_pmt_schedule_columns(df)


SCHEDULE_EXPORT_COLOR_RULES = [
    ("#dbeafe", "Blue", "Transferred to the current assigned PMT by reconciliation"),
    ("#dcfce7", "Green", "Route order or schedule date changed after reconciliation"),
    ("#f3e8ff", "Purple", "Superseded or transferred off old PMT schedule"),
    ("#e5e7eb", "Gray", "Old schedule snapshot row"),
]


def schedule_export_change_type(row, is_snapshot=False):
    if is_snapshot:
        return "Old schedule snapshot"
    source = clean(row.get("schedule_source", "")).lower()
    status = normalize_schedule_status(row.get("status", ""))
    original_date = row.get("original_schedule_date")
    schedule_date = row.get("schedule_date")
    if status in {"transferred", "superseded"} or "superseded" in source:
        return "Superseded/transferred old row"
    if pd.notna(original_date) and pd.notna(schedule_date) and original_date != schedule_date:
        return "Date changed after reconciliation"
    if clean(row.get("Previous Technician", "")):
        if "reconciliation" in source or "territory transfer" in source:
            return "Transferred to current assigned PMT"
        return "Technician changed"
    return "Unchanged"


def schedule_review_count(changes):
    return int(changes["Change Type"].str.startswith("Check ").sum()) if not changes.empty else 0


def schedule_export_row_color(change_type):
    if change_type == "Transferred to current assigned PMT":
        return "#dbeafe"
    if change_type == "Date changed after reconciliation":
        return "#dcfce7"
    if change_type == "Superseded/transferred old row":
        return "#f3e8ff"
    if change_type == "Old schedule snapshot":
        return "#e5e7eb"
    return ""


def prepare_schedule_export_view(df, is_snapshot=False, old_lookup=None, *, mode=None):
    if df.empty:
        return df
    view = df.copy()
    view["_month_sort"] = pd.to_datetime(view.get("schedule_date"), errors="coerce")
    view["Previous Technician"] = ""
    view["New Technician"] = view.get("technician", "")
    if is_snapshot:
        view["Previous Technician"] = view.get("technician", "")
        view["New Technician"] = ""
    view["Change Type"] = view.apply(lambda row: schedule_export_change_type(row, is_snapshot=is_snapshot), axis=1)
    if not is_snapshot and old_lookup is not None:
        keys = view.apply(schedule_comparison_key, axis=1)
        counts = Counter(keys)
        for index, key in keys.items():
            matches = old_lookup.get(key, [])
            if key is None or not matches:
                view.at[index, "Change Type"] = "Check missing prior visit"
            elif len(matches) != 1 or counts[key] != 1:
                view.at[index, "Change Type"] = "Check multiple matching visits"
            else:
                prior_id, prior_name = matches[0]
                current_id = scalar_int(view.at[index, "employee_id"])
                if not prior_id or not current_id:
                    view.at[index, "Change Type"] = "Check technician identity"
                elif prior_id != current_id:
                    if prior_name == view.at[index, "technician"]:
                        view.at[index, "New Technician"] = f"{prior_name} · PMT #{current_id}"
                        prior_name = f"{prior_name} · PMT #{prior_id}"
                    view.at[index, "Previous Technician"] = prior_name or f"#{prior_id}"
                    view.at[index, "Change Type"] = schedule_export_change_type(view.loc[index])
    export_columns = [
        "store_number", "Previous Technician", "New Technician", "month", "schedule_date",
        "original_schedule_date", "sequence_number", "status", "cycle_label", "schedule_source",
        "notes", "Change Type",
    ]
    sort_columns = [col for col in ["_month_sort", "New Technician", "Previous Technician", "sequence_number", "store_number"] if col in view.columns]
    view = view.sort_values(sort_columns)
    view = display_schedule_dates(view, mode)
    return view[[col for col in export_columns if col in view.columns]]


def updated_schedule_export(rows, *, mode=None):
    """Keep the original updated-schedule columns and literal text on the Report sheet."""
    rows = display_schedule_dates(current_month_forward_schedule_rows(rows), mode)
    columns = [
        "schedule_date", "sequence_number", "technician", "assigned_technician", "store_number",
        "address", "city", "state", "zip", "status", "cycle_label", "schedule_source", "notes",
    ]
    return pmt_report_excel(rows[[col for col in columns if col in rows.columns]])


def pmt_report_excel(rows):
    output = pmt_excel_output_rows(rows)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        output.to_excel(writer, index=False, sheet_name="Report")
        sheet = writer.book["Report"]
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    return buffer.getvalue()


def current_month_forward_schedule_rows(df, cycle_start=None, cycle_end=None):
    if df.empty or "schedule_date" not in df.columns:
        return df.copy()
    scoped = df.copy()
    schedule_dates = pd.to_datetime(scoped["schedule_date"], errors="coerce").dt.date
    mask = schedule_dates >= month_start(date.today())
    if cycle_start is not None:
        mask &= schedule_dates >= cycle_start
    if cycle_end is not None:
        mask &= schedule_dates <= cycle_end
    return scoped[mask].copy()


def ordered_export_months(df):
    if df.empty or "month" not in df.columns or "schedule_date" not in df.columns:
        return []
    month_order = (
        df.assign(_month_sort=pd.to_datetime(df["schedule_date"], format="mixed", errors="coerce"))
        .dropna(subset=["_month_sort"])
        .assign(_month_sort=lambda value: value["_month_sort"].dt.to_period("M").dt.to_timestamp())
        .sort_values("_month_sort")
        .drop_duplicates("month")["month"]
        .tolist()
    )
    return month_order


def schedule_comparison_key(row):
    # Both readers are scoped to one workspace and PMT. Snapshot item IDs are new.
    store = scalar_int(row.get("store_id"))
    day = scalar_date(row.get("schedule_date"))
    if store and day:
        return store, release_bounds(day), separate_visit_marker(row.get("schedule_source"))
    return None


def old_schedule_technician_lookup(old_run_items):
    lookup = {}
    if old_run_items.empty:
        return lookup
    active = pmt_active_item_mask(old_run_items) & ~pmt_inactive_source_mask(old_run_items, include_snapshot=True)
    for row in old_run_items[active].to_dict("records"):
        if key := schedule_comparison_key(row):
            technician = scalar_int(row.get("employee_id")), clean(row.get("technician"))
            lookup.setdefault(key, []).append(technician)
    return lookup


def reconciliation_schedule_export_workbook_bytes(new_run_items, old_run_items=None, run_name="", snapshot_name="",
                                                   *, mode=None, snapshot_mode=None):
    from openpyxl.styles import Font, PatternFill

    old_run_items = old_run_items if old_run_items is not None else pd.DataFrame()
    old_lookup = old_schedule_technician_lookup(old_run_items) if snapshot_name or not old_run_items.empty else None
    current_export = prepare_schedule_export_view(new_run_items, is_snapshot=False, old_lookup=old_lookup, mode=mode)
    old_export = prepare_schedule_export_view(old_run_items, is_snapshot=True, mode=snapshot_mode)
    changed_export = current_export[
        current_export.get("Change Type", pd.Series(dtype=str)).astype(str).ne("Unchanged")
    ].copy() if not current_export.empty else pd.DataFrame()
    legend = pd.DataFrame(
        [{"Color Code": name, "Meaning": meaning, "Excel Fill": color} for color, name, meaning in SCHEDULE_EXPORT_COLOR_RULES]
    )
    summary = pd.DataFrame(
        [
            {"Metric": "Updated Schedule Run", "Value": run_name},
            {"Metric": "Old Snapshot Schedule", "Value": snapshot_name or "Not selected"},
            {"Metric": "Current Schedule Rows", "Value": len(current_export)},
            {"Metric": "Changed Current Rows", "Value": len(changed_export) - schedule_review_count(changed_export)},
            {"Metric": "Current Rows Needing Review", "Value": schedule_review_count(changed_export)},
            {"Metric": "Old Snapshot Rows", "Value": len(old_export)},
        ]
    )
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        used_sheets = set()
        summary.to_excel(writer, index=False, sheet_name="Summary")
        used_sheets.add("Summary")
        legend.to_excel(writer, index=False, sheet_name="Color Legend")
        used_sheets.add("Color Legend")
        pmt_excel_output_rows(current_export).to_excel(writer, index=False, sheet_name="New Normal Schedule")
        used_sheets.add("New Normal Schedule")
        pmt_excel_output_rows(changed_export).to_excel(writer, index=False, sheet_name="New Schedule Changes")
        used_sheets.add("New Schedule Changes")
        pmt_excel_output_rows(old_export).to_excel(writer, index=False, sheet_name="Old Schedule Snapshot")
        used_sheets.add("Old Schedule Snapshot")

        new_month_sheet_names = []
        old_month_sheet_names = []
        if not current_export.empty and "month" in current_export.columns:
            for month_name in ordered_export_months(current_export):
                month_df = current_export[current_export["month"] == month_name].copy()
                sheet_name = safe_sheet_name(f"New {month_name}", used_sheets)
                used_sheets.add(sheet_name)
                pmt_excel_output_rows(month_df).to_excel(writer, index=False, sheet_name=sheet_name)
                new_month_sheet_names.append(sheet_name)
        if not old_export.empty and "month" in old_export.columns:
            for month_name in ordered_export_months(old_export):
                month_df = old_export[old_export["month"] == month_name].copy()
                sheet_name = safe_sheet_name(f"Old {month_name}", used_sheets)
                used_sheets.add(sheet_name)
                pmt_excel_output_rows(month_df).to_excel(writer, index=False, sheet_name=sheet_name)
                old_month_sheet_names.append(sheet_name)

        workbook = writer.book
        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            sheet.freeze_panes = "A2"
            if sheet.max_row and sheet.max_column:
                sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                cell.font = Font(bold=True)

        for row_index, (color, _, _) in enumerate(SCHEDULE_EXPORT_COLOR_RULES, start=2):
            fill = PatternFill("solid", fgColor=color.replace("#", "").upper())
            for cell in workbook["Color Legend"][row_index]:
                cell.fill = fill

        def color_sheet(sheet_name):
            sheet = workbook[sheet_name]
            if sheet.max_row < 2:
                return
            headers = [cell.value for cell in sheet[1]]
            try:
                change_col_index = headers.index("Change Type") + 1
            except ValueError:
                return
            for row_index in range(2, sheet.max_row + 1):
                change_type = sheet.cell(row=row_index, column=change_col_index).value
                color = schedule_export_row_color(change_type)
                if not color:
                    continue
                fill = PatternFill("solid", fgColor=color.replace("#", "").upper())
                for cell in sheet[row_index]:
                    cell.fill = fill

        for sheet_name in ["New Normal Schedule", "New Schedule Changes", "Old Schedule Snapshot"] + new_month_sheet_names + old_month_sheet_names:
            color_sheet(sheet_name)
        for sheet in writer.sheets.values():
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    return buffer.getvalue()
