"""Shared PMT schedule and assignment discrepancy analysis."""
from datetime import date, datetime

import pandas as pd

from src.pmt_planning import month_start
from src.pmt_schedule_reader import clean, month_label


def reconciliation_store_number(value):
    raw = clean(value)
    if raw.endswith(".0"):
        raw = raw[:-2]
    return raw.strip()


def scan(effective_date, run_id=None, ignore_effective_date=False, *, query, workspace):
    scan_start_date = date(1900, 1, 1) if ignore_effective_date else month_start(effective_date)
    terminal_statuses = ["completed", "complete", "cancelled", "canceled", "skipped", "deleted", "transferred", "superseded", "archived"]
    params = {
        "effective_date": effective_date,
        "scan_start_date": scan_start_date,
    }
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
          and coalesce(nullif(lower(trim(si.status)), ''), 'scheduled') not in ('completed','complete','cancelled','canceled','skipped','deleted','transferred','superseded','archived')
          and (r.id is null or coalesce(lower(trim(r.status)), '') <> 'deleted')
          and (sch.id is null or coalesce(lower(trim(sch.status)), '') <> 'deleted')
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
        duplicate_store_ids = set(
            conflicts.groupby("store_id")["schedule_item_id"]
            .count()
            .loc[lambda series: series > 1]
            .index.dropna()
            .astype(int)
            .tolist()
        )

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
            if pd.notna(row.get("store_id")) and int(row["store_id"]) in duplicate_store_ids:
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
        """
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
            select employee_id, count(*) as future_schedule_items
            from schedule_items
            where upper(coalesce(work_type, '')) like '%PMT%'
              and schedule_date >= :scan_start_date
              and coalesce(nullif(lower(trim(status)), ''), 'scheduled') not in ('completed','complete','cancelled','canceled','skipped','deleted','transferred','superseded','archived')
              and employee_id is not null
            group by employee_id
        ) scheduled on scheduled.employee_id = e.id
        where e.active = true and e.role = 'PMT'
        order by e.full_name
        """,
        {"scan_start_date": scan_start_date},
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
    schedule_runs_filter_sql = ""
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
