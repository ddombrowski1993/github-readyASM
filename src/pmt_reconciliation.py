"""Shared PMT schedule and assignment discrepancy analysis."""
from datetime import date, datetime
import io

import pandas as pd

from src.pmt_planning import add_months, month_start
from src.pmt_schedule_exports import pmt_excel_output_rows
from src.pmt_schedule_reader import clean, month_label, to_float
from src.pmt_schedule_writes import scalar_date
from src.scheduler import haversine_miles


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
