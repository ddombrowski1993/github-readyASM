"""Field Planner’s workspace workbook format and table allowlists."""
from datetime import datetime
from io import BytesIO

import pandas as pd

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
