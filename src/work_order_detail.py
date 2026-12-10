"""Work order detail columns and duration presentation shared by both interfaces."""
import pandas as pd


DETAIL_COLUMNS = [
    "work_order_id",
    "record_number",
    "store_number",
    "pm_technician",
    "status",
    "normalized_status",
    "priority",
    "work_type",
    "work_type_group",
    "category",
    "subcategory",
    "line_of_service",
    "short_description",
    "duration_display",
    "duration_status",
    "closed_by",
    "created_at",
]


def display_minutes(value):
    if value is None or pd.isna(value):
        return None
    minutes = float(value)
    if minutes > 12 * 60:
        minutes = minutes / 60
    return round(minutes, 2)


def inferred_duration_minutes(row):
    raw_minutes = display_minutes(row.get("actual_work_duration_minutes"))
    start = pd.to_datetime(row.get("actual_work_start"), errors="coerce")
    end = pd.to_datetime(row.get("actual_work_end"), errors="coerce")
    if pd.notna(start) and pd.notna(end):
        derived = (end - start).total_seconds() / 60
        if 0 <= derived <= 24 * 60:
            if raw_minutes is None:
                return round(derived, 2)
            return round(derived, 2) if abs(derived - raw_minutes) > max(10, derived * 0.25) else raw_minutes
    return raw_minutes


def format_duration(value):
    minutes = display_minutes(value)
    if minutes is None:
        return ""
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    if hours:
        return f"{hours} hr {mins} min"
    return f"{mins} min"
