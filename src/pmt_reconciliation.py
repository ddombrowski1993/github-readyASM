"""Shared PMT schedule and assignment discrepancy analysis."""
from datetime import date, datetime
import io

import pandas as pd

from src.pmt_planning import month_start
from src.pmt_schedule_exports import pmt_excel_output_rows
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
