"""Read-only PMT workbook and validation checks shared by the two interfaces."""
from datetime import date
import io

import pandas as pd

from src.pmt_planning import add_months
from src.pmt_reconciliation import schedule_month_counts
from src.pmt_schedule_exports import pmt_export_views, pmt_schedule_workbook_bytes
from src.pmt_schedule_reader import pmt_active_item_mask
from src.pmt_schedule_writes import (
    distinct_store_count, validate_pmt_schedule_proposal, validate_saved_pmt_schedule_matches_proposal,
)


def schedule_view_month_counts(df, technician=None):
    return schedule_month_counts(
        df,
        technician_column="Technician",
        month_column="Month",
        store_column="Store/Site Number",
        technician=technician,
    )


def generated_workbook_month_counts(workbook_bytes, technician):
    if not workbook_bytes:
        return pd.DataFrame(columns=["Sheet", "Month", "Stores"])
    try:
        from openpyxl import load_workbook
    except ImportError:
        return pd.DataFrame([{"Month": "Workbook check unavailable", "Stores": "openpyxl is not installed"}])
    try:
        workbook = load_workbook(io.BytesIO(workbook_bytes), read_only=True, data_only=True)
    except Exception as exc:
        return pd.DataFrame([{"Month": "Workbook read failed", "Stores": str(exc)}])
    rows = []
    for sheet_name in workbook.sheetnames:
        if sheet_name in {"Recommended Routes", "Home-Based Route", "Next-Closest Store Route"}:
            continue
        sheet = workbook[sheet_name]
        values = sheet.iter_rows(values_only=True)
        headers = [str(value or "").strip() for value in next(values, ())]
        if "Technician" not in headers or "Store/Site Number" not in headers:
            continue
        tech_idx = headers.index("Technician")
        store_idx = headers.index("Store/Site Number")
        month_idx = headers.index("Month") if "Month" in headers else None
        stores_by_month = {}
        for row in values:
            if not row or len(row) <= max(tech_idx, store_idx):
                continue
            if str(row[tech_idx] or "").strip() != str(technician):
                continue
            store_number = str(row[store_idx] or "").strip()
            if not store_number:
                continue
            month_name = sheet_name
            if month_idx is not None and len(row) > month_idx:
                month_name = str(row[month_idx] or "").strip() or sheet_name
            stores_by_month.setdefault(month_name, set()).add(store_number)
        for month_name, stores in stores_by_month.items():
            rows.append({"Sheet": sheet_name, "Month": month_name, "Stores": len(stores)})
    workbook.close()
    return pd.DataFrame(rows)


def pmt_phase2_validator_self_test():
    def proposal_rows(store_count, monthly_target=10, employee_id=101):
        rows = []
        start_month = date(2026, 8, 1)
        for index in range(int(store_count)):
            schedule_month = add_months(start_month, index // int(monthly_target))
            rows.append(
                {
                    "store_id": index + 1,
                    "employee_id": employee_id,
                    "Proposed Date": schedule_month,
                    "Proposed Stop": (index % int(monthly_target)) + 1,
                    "Route Order": index + 1,
                }
            )
        return pd.DataFrame(rows)

    tests = []
    for store_count, expected_counts in [
        (33, [10, 10, 10, 3]),
        (44, [10, 10, 10, 10, 4]),
        (55, [10, 10, 10, 10, 10, 5]),
    ]:
        rows = proposal_rows(store_count)
        result = validate_pmt_schedule_proposal(
            pd.DataFrame(),
            rows,
            employee_id=101,
            monthly_target=10,
            complete_replacement=True,
        )
        tests.append(
            {
                "Test": f"{store_count} stores / target 10",
                "Expected": "/".join(str(value) for value in expected_counts),
                "Actual": "/".join(str(value) for value in result.get("month_counts", {}).values()),
                "Pass": bool(result["valid"] and list(result.get("month_counts", {}).values()) == expected_counts),
                "Failures": " | ".join(result.get("failures", [])),
            }
        )
    duplicate_rows = proposal_rows(5)
    duplicate_rows.loc[4, "store_id"] = 1
    duplicate_result = validate_pmt_schedule_proposal(pd.DataFrame(), duplicate_rows, employee_id=101, monthly_target=10, complete_replacement=True)
    tests.append(
        {
            "Test": "Duplicate proposed store",
            "Expected": "Blocked",
            "Actual": "Blocked" if not duplicate_result["valid"] else "Allowed",
            "Pass": not duplicate_result["valid"],
            "Failures": " | ".join(duplicate_result.get("failures", [])),
        }
    )
    over_target_rows = proposal_rows(11)
    over_target_rows["Proposed Date"] = date(2026, 8, 1)
    over_target_rows["Proposed Stop"] = list(range(1, 12))
    over_target_result = validate_pmt_schedule_proposal(pd.DataFrame(), over_target_rows, employee_id=101, monthly_target=10, complete_replacement=True)
    tests.append(
        {
            "Test": "11 stores in one month / target 10",
            "Expected": "Blocked",
            "Actual": "Blocked" if not over_target_result["valid"] else "Allowed",
            "Pass": not over_target_result["valid"],
            "Failures": " | ".join(over_target_result.get("failures", [])),
        }
    )
    proposed = proposal_rows(3)
    saved = pd.DataFrame(
        {
            "store_id": [1, 2, 3],
            "employee_id": [101, 101, 101],
            "schedule_date": [date(2026, 8, 1), date(2026, 8, 1), date(2026, 8, 1)],
            "sequence_number": [1, 2, 3],
            "status": ["Scheduled", "Scheduled", "Scheduled"],
            "work_type": ["PMT", "PMT", "PMT"],
        }
    )
    saved_result = validate_saved_pmt_schedule_matches_proposal(saved, proposed, employee_id=101, monthly_target=10, complete_replacement=True)
    tests.append(
        {
            "Test": "Saved rows match proposal",
            "Expected": "Allowed",
            "Actual": "Allowed" if saved_result["valid"] else "Blocked",
            "Pass": bool(saved_result["valid"]),
            "Failures": " | ".join(saved_result.get("failures", [])),
        }
    )
    extra_saved = pd.concat(
        [
            saved,
            pd.DataFrame(
                [
                    {
                        "store_id": 4,
                        "employee_id": 101,
                        "schedule_date": date(2026, 8, 1),
                        "sequence_number": 4,
                        "status": "Scheduled",
                        "work_type": "PMT",
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    extra_result = validate_saved_pmt_schedule_matches_proposal(extra_saved, proposed, employee_id=101, monthly_target=10, complete_replacement=True)
    tests.append(
        {
            "Test": "Extra saved row not in proposal",
            "Expected": "Blocked",
            "Actual": "Blocked" if not extra_result["valid"] else "Allowed",
            "Pass": not extra_result["valid"],
            "Failures": " | ".join(extra_result.get("failures", [])),
        }
    )
    return pd.DataFrame(tests)


def trace_schedule(employee_matches, run_id, *, safe_query, pmt_manage_run_items, published_pmt_run_export_draft):
    if employee_matches.empty:
        return {
            "employee_matches": employee_matches,
            "stage_counts": pd.DataFrame(),
            "assigned": pd.DataFrame(),
            "saved_active": pd.DataFrame(),
            "export_rows": pd.DataFrame(),
            "full_team_schedule_view": pd.DataFrame(),
            "individual_schedule_view": pd.DataFrame(),
            "store_trace": pd.DataFrame(),
            "selected_employee": None,
        }

    selected_employee = employee_matches.iloc[0].copy()
    employee_id = int(selected_employee["employee_id"])
    assigned = safe_query(
        """
        select s.id as store_id, s.store_number, s.city, s.state, s.active,
               s.assigned_pmt_employee_id, e.full_name as assigned_pmt
        from stores s
        left join employees e on e.id = s.assigned_pmt_employee_id
        where s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and s.assigned_pmt_employee_id = :employee_id
        order by s.store_number
        """,
        {"employee_id": employee_id},
        use_cache=False,
    )
    saved_rows = pmt_manage_run_items(run_id)
    if saved_rows.empty:
        employee_saved = pd.DataFrame()
        saved_active = pd.DataFrame()
    else:
        employee_saved = saved_rows[pd.to_numeric(saved_rows["employee_id"], errors="coerce").fillna(-1).astype(int) == employee_id].copy()
        saved_active = employee_saved[pmt_active_item_mask(employee_saved)].copy() if not employee_saved.empty else pd.DataFrame()

    export_rows = published_pmt_run_export_draft(run_id)
    if export_rows.empty:
        individual_export = pd.DataFrame()
        full_team_schedule_view = pd.DataFrame()
        individual_schedule_view = pd.DataFrame()
    else:
        individual_export = export_rows[pd.to_numeric(export_rows["employee_id"], errors="coerce").fillna(-1).astype(int) == employee_id].copy()
        full_team_schedule_view, _ = pmt_export_views(export_rows)
        individual_schedule_view, _ = pmt_export_views(individual_export)

    def unique_store_count(df):
        return distinct_store_count(df) if not df.empty else 0

    def schedule_view_store_count(df):
        if df.empty or "Store/Site Number" not in df.columns:
            return 0
        return int(df["Store/Site Number"].dropna().astype(str).nunique())

    full_team_employee_rows = (
        full_team_schedule_view[full_team_schedule_view["Technician"].fillna("").astype(str) == str(selected_employee["full_name"])]
        if not full_team_schedule_view.empty and "Technician" in full_team_schedule_view.columns
        else pd.DataFrame()
    )
    stage_counts = pd.DataFrame(
        [
            {"Stage": "A Current Areas and Maps Assigned Stores", "Stores": unique_store_count(assigned)},
            {"Stage": "B Rebuild Candidate Stores", "Stores": unique_store_count(assigned)},
            {"Stage": "C Proposed Schedule Stores", "Stores": "not available unless preview is open"},
            {"Stage": "D Active Schedule Rows Saved to Database", "Stores": unique_store_count(saved_active)},
            {"Stage": "E Active Export Rows from Selected Run", "Stores": unique_store_count(individual_export)},
            {"Stage": "F Individual Export Unique Stores", "Stores": schedule_view_store_count(individual_schedule_view)},
            {"Stage": "G Full Team Export Unique Stores", "Stores": schedule_view_store_count(full_team_employee_rows)},
        ]
    )

    assigned_trace = assigned[["store_id", "store_number", "assigned_pmt"]].copy() if not assigned.empty else pd.DataFrame(columns=["store_id", "store_number", "assigned_pmt"])
    saved_trace = saved_active[
        ["store_id", "schedule_item_id", "schedule_date", "sequence_number", "status", "technician"]
    ].copy() if not saved_active.empty else pd.DataFrame(columns=["store_id", "schedule_item_id", "schedule_date", "sequence_number", "status", "technician"])
    export_trace = individual_export[["store_id", "schedule_date", "sequence_number", "status", "technician"]].copy() if not individual_export.empty else pd.DataFrame(columns=["store_id", "schedule_date", "sequence_number", "status", "technician"])
    store_trace = assigned_trace.merge(saved_trace, on="store_id", how="left", suffixes=("", "_saved"))
    store_trace = store_trace.merge(export_trace, on="store_id", how="left", suffixes=("", "_export"))
    store_trace["In Saved Active DB Rows"] = store_trace["schedule_item_id"].notna() if "schedule_item_id" in store_trace.columns else False
    store_trace["In Export Query"] = store_trace["schedule_date_export"].notna() if "schedule_date_export" in store_trace.columns else False
    store_trace["Missing Stage"] = "" if store_trace.empty else store_trace.apply(
        lambda row: "Missing from saved active DB rows"
        if not bool(row.get("In Saved Active DB Rows"))
        else ("Missing from export query" if not bool(row.get("In Export Query")) else ""),
        axis=1,
    )

    if not saved_active.empty:
        db_counts = schedule_month_counts(saved_active)
    else:
        db_counts = {}
    export_dataset_counts = schedule_month_counts(individual_export)
    individual_view_counts = schedule_view_month_counts(individual_schedule_view, technician=str(selected_employee["full_name"]))
    full_team_view_counts = schedule_view_month_counts(full_team_employee_rows, technician=str(selected_employee["full_name"]))
    workbook_counts = generated_workbook_month_counts(
        pmt_schedule_workbook_bytes(export_rows) if not export_rows.empty else b"",
        str(selected_employee["full_name"]),
    )
    workbook_month_counts = (
        workbook_counts.groupby("Month", dropna=False)["Stores"].max().to_dict()
        if not workbook_counts.empty and "Stores" in workbook_counts.columns
        else {}
    )
    pipeline_counts = pd.DataFrame(
        [
            {"Stage": "Saved DB Active Rows", **db_counts},
            {"Stage": "Export Dataset", **export_dataset_counts},
            {"Stage": "Individual Export View", **individual_view_counts},
            {"Stage": "Full Team Export View", **full_team_view_counts},
            {"Stage": "Generated XLSX", **{str(key): value for key, value in workbook_month_counts.items()}},
        ]
    ).fillna(0)

    return {
        "employee_matches": employee_matches,
        "stage_counts": stage_counts,
        "pipeline_counts": pipeline_counts,
        "workbook_counts": workbook_counts,
        "assigned": assigned,
        "saved_active": saved_active,
        "export_rows": individual_export,
        "full_team_schedule_view": full_team_schedule_view,
        "individual_schedule_view": individual_schedule_view,
        "store_trace": store_trace,
        "selected_employee": selected_employee,
    }
