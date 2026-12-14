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
    return format_minutes(display_minutes(value))


def format_minutes(minutes):
    """Format an already inferred number of minutes without reinterpreting units."""
    if minutes is None or pd.isna(minutes):
        return ""
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    if hours:
        return f"{hours} hr {mins} min"
    return f"{mins} min"


def work_type_group(value):
    text = str(value or "").strip().lower()
    if "corrective" in text:
        return "Corrective"
    if "planned" in text or "maintenance" in text or text == "pm":
        return "Planned Maintenance"
    return "Other"


def prepare_snapshot(df):
    from src.pm_work_order_analytics import normalize_status

    prepared = df.copy()
    for col in ["store_number", "work_order_id", "record_number", "pm_technician", "work_type", "category", "subcategory", "line_of_service", "priority", "status"]:
        if col in prepared.columns:
            prepared[col] = prepared[col].fillna("").astype(str).str.strip()
    prepared["normalized_status"] = prepared["status"].map(normalize_status)
    prepared["store_number"] = prepared["store_number"].astype(str).str.replace(r"\.0$", "", regex=True)
    prepared["work_type_group"] = prepared["work_type"].map(work_type_group)
    prepared["duration_minutes_display"] = prepared.apply(inferred_duration_minutes, axis=1)
    prepared["duration_display"] = prepared["duration_minutes_display"].map(format_duration)
    return prepared


def technician_summary(tech, *, formatter=format_duration):
    tech_summary = tech.groupby("pm_technician").agg(
        total=("work_order_id", "count"),
        open=("normalized_status", lambda s: int((s == "Open").sum())),
        in_progress=("normalized_status", lambda s: int((s == "In Progress").sum())),
        completed=("normalized_status", lambda s: int((s == "Completed").sum())),
        canceled=("normalized_status", lambda s: int((s == "Canceled").sum())),
        corrective=("work_type_group", lambda s: int((s == "Corrective").sum())),
        planned=("work_type_group", lambda s: int((s == "Planned Maintenance").sum())),
        avg_duration=("duration_minutes_display", "mean"),
        median_duration=("duration_minutes_display", "median"),
        duration_flags=("duration_status", lambda s: int(s.isin(["Below Expected Range", "Above Expected Range"]).sum())),
    ).reset_index()
    if not tech_summary.empty:
        tech_summary["completion_rate"] = (tech_summary["completed"] / tech_summary["total"]).fillna(0).map(lambda v: f"{v:.1%}")
        tech_summary["cancellation_rate"] = (tech_summary["canceled"] / tech_summary["total"]).fillna(0).map(lambda v: f"{v:.1%}")
        tech_summary["average_duration"] = tech_summary["avg_duration"].map(formatter)
        tech_summary["median_duration_display"] = tech_summary["median_duration"].map(formatter)
    return tech_summary
