"""Current PMT assignment and canonical active schedule readers."""
from datetime import date
import re
from math import isfinite

import pandas as pd
from sqlalchemy import text

from src.database import safe_query
from src.scheduler import haversine_miles


MONTH_ONLY_SUFFIX = " · Month only"

# Queries join schedule_items si to pmt_schedule_runs r. Mixed imports tag individual visits.
MONTH_ONLY_SQL = f"""(r.schedule_mode = 'Monthly store list only'
    or right(si.schedule_source, {len(MONTH_ONLY_SUFFIX)}) = '{MONTH_ONLY_SUFFIX}')"""
PMT_OVERDUE_SQL = f"""si.schedule_date < case when {MONTH_ONLY_SQL}
    then cast(date_trunc('month', cast(:today as date)) as date) else :today end
    and si.status in ('Scheduled','Rescheduled') and si.rain_delay is not true"""


def release_bounds(day):
    if day.month <= 6:
        return date(day.year, 1, 1), date(day.year, 6, 30)
    return date(day.year, 7, 1), date(day.year, 12, 31)


def visit_scope(rows):
    """Combine with store identity to distinguish recurrences and approved separate visits."""
    days = pd.to_datetime(rows.get("schedule_date", pd.Series(pd.NaT, index=rows.index)), errors="coerce")
    if "month_start" in rows:
        days = days.fillna(pd.to_datetime(rows["month_start"], errors="coerce"))
    scope = days.dt.year.fillna(0).astype(int) * 2 + days.dt.month.gt(6).astype(int)
    if "schedule_source" in rows and "schedule_item_id" in rows:
        separate = rows["schedule_source"].fillna("").str.contains(
            r"targeted return #\d+|split visit", case=False, regex=True)
        ids = pd.to_numeric(rows["schedule_item_id"], errors="coerce")
        scope = scope.mask(separate & ids.notna(), -ids.fillna(0).astype(int))
    return scope


def duplicate_visits(rows):
    return rows["store_id"].notna() & rows.assign(_scope=visit_scope(rows)).duplicated(["store_id", "_scope"], keep=False)


def display_schedule_dates(rows, mode):
    """Hide internal month anchors after date filtering and route validation."""
    if rows.empty:
        return rows
    monthly = rows["schedule_source"].fillna("").str.endswith(MONTH_ONLY_SUFFIX) | (mode == "Monthly store list only")
    if not monthly.any():
        return rows
    result = rows.copy()
    result["schedule_date"] = result["schedule_date"].astype(object)
    result.loc[monthly, "schedule_date"] = pd.to_datetime(rows.loc[monthly, "schedule_date"]).dt.strftime("%Y-%m")
    if "day_of_week" in result:
        result.loc[monthly, "day_of_week"] = ""
    return result


def month_only_visit(mode, source):
    return mode == "Monthly store list only" or (source or "").endswith(MONTH_ONLY_SUFFIX)


def revised_visit_source(source, label):
    """Keep the original date precision when a route writer replaces its source label."""
    return label + MONTH_ONLY_SUFFIX if (source or "").endswith(MONTH_ONLY_SUFFIX) else label


def clean(value):
    return str(value or "").strip()


def month_label(value):
    return value.strftime("%B %Y")


def to_float(value):
    try:
        number = float(value)
        return number if isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def read_query(sql, params=None, session=None, use_cache=False):
    if session is None:
        return safe_query(sql, params, use_cache=use_cache)
    return pd.read_sql_query(text(sql), session.connection(), params=params)


def current_assignments_from_database(session=None, use_cache=True):
    return read_query(
        """
        select e.id as employee_id, e.full_name as technician_name, e.home_address, e.home_city, e.home_state, e.home_zip,
               e.home_latitude, e.home_longitude, coalesce(e.monthly_pmt_store_target, 10) as monthly_target,
               s.id as store_id, s.store_number, s.address as store_address, s.city as store_city, s.state as store_state,
               s.zip as store_zip, s.latitude, s.longitude
        from employees e
        join stores s on s.assigned_pmt_employee_id = e.id
        where e.active = true
          and s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
        order by e.full_name, s.store_number
        """,
        session=session, use_cache=use_cache,
    )


def distinguish_technicians(frame):
    """Use an unambiguous display label before grouping maps or filtering reports."""
    if frame.empty or not {"employee_id", "technician"} <= set(frame):
        return frame
    names = frame["technician"].fillna("").astype(str).str.strip().str.casefold()
    shared = frame["employee_id"].groupby(names).transform("nunique").gt(1) & frame["employee_id"].notna()
    if not shared.any():
        return frame
    output = frame.copy()
    labels = frame.loc[shared, "technician"].fillna("").astype(str).str.strip()
    suffix = " · PMT #" + frame.loc[shared, "employee_id"].astype(int).astype(str)
    labels = labels + suffix
    reserved = set(names[~shared])
    while labels.str.casefold().isin(reserved).any():
        labels = labels + suffix
    output.loc[shared, "technician"] = labels
    return output


def normalize_pmt_schedule_rows(df):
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
    if "original_schedule_date" in df.columns:
        df["original_schedule_date"] = pd.to_datetime(df.get("original_schedule_date"), errors="coerce").dt.date
    for column in [
        "schedule_item_id",
        "schedule_id",
        "pmt_schedule_run_id",
        "employee_id",
        "store_id",
        "sequence_number",
        "assigned_pmt_employee_id",
    ]:
        if column in df.columns:
            df[column] = pd.to_numeric(df[column], errors="coerce")
    if "work_type" not in df.columns:
        df["work_type"] = "PMT"
    if "estimated_drive_time" not in df.columns:
        df["estimated_drive_time"] = ""
    if {"home_latitude", "home_longitude", "latitude", "longitude"}.issubset(df.columns):
        df["distance_from_home"] = df.apply(
            lambda row: round(
                haversine_miles(float(row["home_latitude"]), float(row["home_longitude"]), float(row["latitude"]), float(row["longitude"])),
                1,
            )
            if pd.notna(row.get("home_latitude"))
            and pd.notna(row.get("home_longitude"))
            and pd.notna(row.get("latitude"))
            and pd.notna(row.get("longitude"))
            else None,
            axis=1,
        )
    elif "distance_from_home" not in df.columns:
        df["distance_from_home"] = None
    previous_distances = {}
    if {"employee_id", "month", "sequence_number", "store_number", "latitude", "longitude"}.issubset(df.columns):
        for _, group in df.sort_values(["employee_id", "month_start", "sequence_number", "store_number"]).groupby(["employee_id", "month"], dropna=False):
            prev_lat = to_float(group.iloc[0].get("home_latitude"))
            prev_lon = to_float(group.iloc[0].get("home_longitude"))
            for idx, row in group.iterrows():
                lat = to_float(row.get("latitude"))
                lon = to_float(row.get("longitude"))
                if prev_lat is not None and prev_lon is not None and lat is not None and lon is not None:
                    previous_distances[idx] = round(haversine_miles(prev_lat, prev_lon, lat, lon), 1)
                    prev_lat = lat
                    prev_lon = lon
                else:
                    previous_distances[idx] = None
    df["miles_from_previous_stop"] = df.index.map(previous_distances) if previous_distances else df.get("miles_from_previous_stop", "")
    return ensure_pmt_schedule_columns(df)


PMT_INACTIVE_SOURCES = ("superseded", "overflow removed", "rebuild removed", "out-of-period cleanup")
PMT_SNAPSHOT_SOURCE = "old schedule snapshot"
PMT_SNAPSHOT_LABEL = "PMT Reconciliation Old Schedule Snapshot"


def separate_visit_marker(source):
    match = re.search(r"targeted return #\d+|split visit", str(source), re.IGNORECASE)
    return match.group().lower() if match else ""


def snapshot_visit_source(source):
    """Preserve visit precision and exclusions when archiving a schedule."""
    label = PMT_SNAPSHOT_LABEL
    if separate := separate_visit_marker(source):
        label += ' · ' + separate
    for marker in PMT_INACTIVE_SOURCES:
        if marker in (source or "").lower():
            label += " · " + marker
            break
    return revised_visit_source(source, label)


def pmt_inactive_source(value, include_snapshot=False):
    source = str(value).lower()
    return ((not include_snapshot and PMT_SNAPSHOT_SOURCE in source)
            or any(marker in source for marker in PMT_INACTIVE_SOURCES))


def pmt_inactive_source_mask(df, include_snapshot=False):
    if df.empty or "schedule_source" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["schedule_source"].map(lambda value: pmt_inactive_source(value, include_snapshot))


def canonicalize_current_pmt_rows(df, include_completed=False, deduplicate=True, include_snapshot=False):
    if df.empty or "store_id" not in df.columns:
        return ensure_pmt_schedule_columns(df)
    scoped = df.copy()
    scoped = scoped[~pmt_inactive_source_mask(scoped, include_snapshot=include_snapshot)].copy()
    if scoped.empty:
        return ensure_pmt_schedule_columns(scoped)
    if not include_completed:
        scoped = scoped[pmt_active_item_mask(scoped)].copy()
    else:
        keep_mask = pmt_active_item_mask(scoped) | pmt_completed_item_mask(scoped)
        scoped = scoped[keep_mask].copy()
    if scoped.empty or not deduplicate:
        return ensure_pmt_schedule_columns(scoped)

    scoped["_status_rank"] = 2
    scoped.loc[pmt_completed_item_mask(scoped), "_status_rank"] = 1
    scoped.loc[pmt_active_item_mask(scoped), "_status_rank"] = 0
    scoped["_assigned_rank"] = 1
    if {"employee_id", "assigned_pmt_employee_id"}.issubset(scoped.columns):
        employee_ids = pd.to_numeric(scoped["employee_id"], errors="coerce").astype("Int64")
        assigned_ids = pd.to_numeric(scoped["assigned_pmt_employee_id"], errors="coerce").astype("Int64")
        scoped.loc[employee_ids.eq(assigned_ids), "_assigned_rank"] = 0
    scoped["_updated_sort"] = pd.to_datetime(scoped.get("updated_at"), errors="coerce")
    scoped["_created_sort"] = pd.to_datetime(scoped.get("created_at"), errors="coerce")
    scoped["_item_sort"] = pd.to_numeric(scoped.get("schedule_item_id"), errors="coerce").fillna(0)
    sort_cols = [
        "store_id",
        "_status_rank",
        "_assigned_rank",
        "_updated_sort",
        "_created_sort",
        "_item_sort",
    ]
    scoped = scoped.sort_values(
        sort_cols,
        ascending=[True, True, True, False, False, False],
        na_position="last",
    )
    keep_indices = scoped.groupby(["store_id", visit_scope(scoped)], dropna=False).head(1).index
    scoped = scoped.loc[keep_indices].copy()
    return ensure_pmt_schedule_columns(scoped.drop(columns=["_status_rank", "_assigned_rank", "_updated_sort", "_created_sort", "_item_sort"], errors="ignore"))


def schedule_window(start, end, *, month_overlap):
    """Filter dated visits by day and optionally include any overlapping monthly visit."""
    clauses, params = [], {}
    if start is not None:
        first = (f"case when {MONTH_ONLY_SQL} then date_trunc('month',date(:start_date)) else date(:start_date) end"
                 if month_overlap else "date(:start_date)")
        clauses.append(f"date(si.schedule_date) >= {first}")
        params["start_date"] = start
    if end is not None:
        day = (f"case when {MONTH_ONLY_SQL} then date_trunc('month',si.schedule_date) else si.schedule_date end"
               if month_overlap else "date(si.schedule_date)")
        clauses.append(f"({day}) <= date(:end_date)")
        params["end_date"] = end
    return clauses, params


def published_pmt_impacts(session, *, stores=None, period=None, employee=None):
    """Use the schedule reader's active visit rules for both comparison and handoff."""
    clauses, params = schedule_window(*(period or (None, None)), month_overlap=True)
    if stores is not None:
        if not stores:
            return []
        clauses.append("si.store_id = any(:stores)")
        params["stores"] = sorted(stores)
    if employee is not None:
        clauses.append("si.employee_id = :employee")
        params["employee"] = employee
    rows = read_query(f"""
        select si.store_id, si.status, si.schedule_source, r.id as run, r.run_name, r.cycle_start, si.employee_id
        from {PMT_CURRENT_ITEMS_SQL} si join pmt_schedule_runs r on r.id=si.pmt_schedule_run_id
        where si.work_type='PMT' and lower(trim(r.status))='published'
          and si.schedule_date between r.cycle_start and r.cycle_end
    """ + "".join(" and " + clause for clause in clauses) + " order by r.id, si.id", params, session=session)
    return rows[pmt_active_item_mask(rows) & ~pmt_inactive_source_mask(rows)].to_dict("records")


def get_current_active_pmt_schedule_rows(
    run_id, employee_id=None, start_date=None, end_date=None, include_completed=False, session=None, deduplicate=True,
    include_snapshot=False, allowed_store_ids=None, month_overlap=False,
):
    params = {
        "run_id": int(run_id),
        "include_completed": bool(include_completed),
    }
    optional_filters = []
    if employee_id is not None:
        optional_filters.append("and si.employee_id = :employee_id")
        params["employee_id"] = int(employee_id)
    dates, values = schedule_window(start_date, end_date, month_overlap=month_overlap)
    optional_filters.extend("and " + clause for clause in dates)
    params.update(values)
    if allowed_store_ids is not None:
        optional_filters.append("and si.store_id = any(cast(:allowed_store_ids as integer[]))")
        params["allowed_store_ids"] = list(allowed_store_ids)
    optional_filter_sql = "\n          ".join(optional_filters)
    if optional_filter_sql:
        optional_filter_sql = f"\n          {optional_filter_sql}"
    run_status_filter = (
        "in ('snapshot','archived','historical')" if include_snapshot
        else "not in ('deleted','snapshot','archived','historical','superseded','void','voided','cancelled','canceled')"
    )
    df = read_query(
        f"""
        select si.id as schedule_item_id, si.schedule_id, si.pmt_schedule_run_id,
               si.schedule_date, si.sequence_number, si.status, si.completion_notes as notes,
               si.created_at, si.updated_at,
               e.id as employee_id, e.full_name as technician, e.home_latitude, e.home_longitude,
               s.id as store_id, s.store_number, s.address, s.city, s.state, s.zip,
               s.assigned_pmt_employee_id, owner.full_name as assigned_technician,
               s.latitude, s.longitude, si.work_type, si.cycle_label, si.schedule_source, si.original_schedule_date
        from {'schedule_items' if include_snapshot else PMT_CURRENT_ITEMS_SQL} si
        left join pmt_schedule_runs r on r.id = si.pmt_schedule_run_id
        left join employees e on e.id = si.employee_id
        left join stores s on s.id = si.store_id
        left join employees owner on owner.id = s.assigned_pmt_employee_id
        where si.pmt_schedule_run_id = :run_id
          and si.work_type = 'PMT'
          and coalesce(lower(trim(r.status)), '') {run_status_filter}
          {optional_filter_sql}
          and (
              (
                  :include_completed = true
                  and coalesce(nullif(lower(trim(si.status)), ''), 'scheduled') not in ('void','voided','cancelled','canceled','skipped','deleted','transferred','superseded','archived')
              )
              or (
                  :include_completed = false
                  and coalesce(nullif(lower(trim(si.status)), ''), 'scheduled') not in ('void','voided','completed','complete','cancelled','canceled','skipped','deleted','transferred','superseded','archived')
              )
          )
          and (r.cycle_start is null or date(si.schedule_date) >= date(r.cycle_start))
          and (r.cycle_end is null or date(si.schedule_date) <= date(r.cycle_end))
        order by si.schedule_date, e.full_name, si.sequence_number, s.store_number
        """,
        params,
        session=session,
    )
    if df.empty:
        return ensure_pmt_schedule_columns(df)
    normalized = normalize_pmt_schedule_rows(df)
    return canonicalize_current_pmt_rows(
        normalized, include_completed=include_completed, deduplicate=deduplicate, include_snapshot=include_snapshot,
    )


PMT_ACTIVE_STATUSES = {"scheduled", "needs rescheduled", "rescheduled", "rain delay", "not completed"}


PMT_COMPLETED_STATUSES = {"completed", "complete"}


PMT_CANCELED_STATUSES = {"void", "voided", "cancelled", "canceled", "skipped", "deleted", "transferred", "superseded", "archived"}


PMT_NON_EDITABLE_RUN_STATUSES = {
    "snapshot", "deleted", "archived", "historical", "void", "voided", "superseded", "canceled", "cancelled",
}

# A published run can retain items after their parent schedule is retired.
# Filter the parent before grouping or counting visits. Historical readers opt out.
PMT_CURRENT_ITEMS_SQL = f"""(
    select item.* from schedule_items item
    join schedules parent on parent.id=item.schedule_id
    where lower(trim(coalesce(parent.status,''))) not in {tuple(sorted(PMT_NON_EDITABLE_RUN_STATUSES))}
)"""


CANONICAL_PMT_COLUMNS = [
    "schedule_item_id",
    "schedule_id",
    "pmt_schedule_run_id",
    "employee_id",
    "technician",
    "store_id",
    "store_number",
    "schedule_date",
    "month_start",
    "month",
    "sequence_number",
    "status",
    "work_type",
    "schedule_source",
    "notes",
]


def ensure_pmt_schedule_columns(df, extra_columns=None):
    columns = list(dict.fromkeys(CANONICAL_PMT_COLUMNS + list(extra_columns or [])))
    if df is None:
        return pd.DataFrame(columns=columns)
    normalized = df.copy()
    for column in columns:
        if column not in normalized.columns:
            normalized[column] = pd.NA
    return normalized


def normalize_schedule_status(value):
    return clean(value).lower() or "scheduled"


def pmt_active_item_mask(df):
    statuses = df.get("status", pd.Series([], dtype=str)).apply(normalize_schedule_status)
    return statuses.isin(PMT_ACTIVE_STATUSES)


def pmt_completed_item_mask(df):
    statuses = df.get("status", pd.Series([], dtype=str)).apply(normalize_schedule_status)
    return statuses.isin(PMT_COMPLETED_STATUSES)


def pmt_manual_completed_item_mask(df):
    if df.empty:
        return pd.Series(False, index=df.index)
    notes = df.get("notes", pd.Series("", index=df.index)).fillna("").astype(str).str.lower()
    return pmt_completed_item_mask(df) & notes.str.contains("completed on", regex=False)


def pmt_canceled_item_mask(df):
    statuses = df.get("status", pd.Series([], dtype=str)).apply(normalize_schedule_status)
    return statuses.isin(PMT_CANCELED_STATUSES)



def editable_pmt_runs(session=None, end_on_or_after=None, latest_only=False):
    completion_filter = "and date(cycle_end) >= date(:end_on_or_after)" if end_on_or_after is not None else ""
    limit = "limit 1" if latest_only else ""
    return read_query(
        f"""
        select id, run_name, cycle_start, cycle_end
        from pmt_schedule_runs
        where coalesce(lower(trim(status)), '') not in ('deleted','snapshot','archived','historical')
        {completion_filter}
        order by created_at desc, id desc
        {limit}
        """,
        {"end_on_or_after": end_on_or_after},
        session=session,
    )


def current_pmt_run(session=None):
    runs = editable_pmt_runs(session, latest_only=True)
    return None if runs.empty else runs.iloc[0]
