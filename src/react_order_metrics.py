"""Field Planner 2.0 work-order measurements. Stored timestamps are source wall time."""
import math
import re

import pandas as pd
from sqlalchemy import text

# The same expressions run on upload (Python) and retained snapshots (PostgreSQL).
# Explicit negations do not establish an outcome. Cancellation outranks closure.
STATUS_RULES = (
    ("Other", r"not (yet )?(been )?(completed?|closed|cancell?ed)|incomplete|uncompleted|unclosed"),
    ("Canceled", r"cancell?ed"),
    ("Open", r"re[ -]?open(ed)?"),
    ("Completed", r"closed|completed?"),
    ("In Progress", r"progress|working|on site|in route"),
    ("Open", r"open|new|accepted|assigned|pending|dispatch(ed)?|ready"),
)


def status(value):
    label = " ".join(str(value).lower().split())
    return next((name for name, pattern in STATUS_RULES
                 if re.search(r"(^|[^a-z])(" + pattern + r")([^a-z]|$)", label)), "Other")


def timestamp(value):
    if pd.isna(value) or isinstance(value, (int, float)):
        return pd.NaT
    if isinstance(value, str):
        # Pandas invents missing calendar fields, e.g. Feb 2028 becomes Feb 1.
        # A month without a day cannot establish a ticket's creation date.
        month = r"(?:\d{1,2}|[a-z]{3,9}\.?)"
        raw = value.strip().lower()
        if (raw in {"today", "now", "yesterday", "tomorrow"}
                or re.fullmatch(rf"\d{{4}}(?:[-/ .]+{month})?|{month}[-/ .]+\d{{4}}", raw)
                or re.match(r"^\d{1,2}:\d{2}", raw) and not re.search(r"\d{4}[-/]\d", raw)):
            return pd.NaT
    try:
        return pd.Timestamp(value)
    except (TypeError, ValueError, OverflowError):
        return pd.NaT


def normalize(incoming, mapping):
    from src import pm_work_order_analytics as orders

    source = incoming.copy()
    dates = {}
    for field in ("created_at", "actual_work_start", "actual_work_end", "actual_travel_start"):
        column = mapping.get(field)
        if column:
            stamps = [timestamp(v) for v in incoming[column]]
            dates[field] = stamps
            source[column] = pd.to_datetime([v.tz_localize(None) if pd.notna(v) else pd.NaT for v in stamps],
                                            errors="coerce")
    normalized = orders.normalize_records(source, mapping)
    normalized["normalized_status"] = normalized.status.map(status)
    # Never infer seconds from magnitude or silently turn a negative into a positive.
    normalized["actual_travel_duration_minutes"] = normalized.actual_travel_duration.map(duration)
    minutes = normalized.actual_work_duration.map(duration)
    if "actual_work_start" in dates and "actual_work_end" in dates:
        for i, (start, end) in enumerate(zip(dates["actual_work_start"], dates["actual_work_end"])):
            if pd.isna(minutes.iloc[i]) and pd.notna(start) and pd.notna(end):
                if (start.tzinfo is None) == (end.tzinfo is None) and end >= start:
                    minutes.iloc[i] = round((end - start).total_seconds()/60, 2)
    normalized["actual_work_duration_minutes"] = pd.to_numeric(minutes, errors="coerce")
    return normalized


def duration(value):
    from src.pm_work_order_analytics import parse_duration_minutes
    value = value.strip().lower()
    if not re.fullmatch(r"(?:\d+(?:\.\d+)?|\d{1,3}:[0-5]?\d(?::[0-5]?\d)?|"
                        r"(?:\d+(?:\.\d+)?\s*(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\s*)+)", value):
        return None
    amount = parse_duration_minutes(value)
    return amount if amount is not None and math.isfinite(amount) else None


def display_minutes(row):
    from src.work_order_detail import inferred_duration_minutes
    value = row.get("actual_work_duration_minutes")
    if value is None or pd.isna(value):
        # A reviewed import may have incompatible clock offsets. Reconstruct
        # from local timestamps only for older rows without an explicit result.
        if row.get("duration_status") in ("Invalid Duration", "Missing Duration"):
            return None
        return inferred_duration_minutes(row)
    return round(value, 2) if value >= 0 and math.isfinite(value) else None


def compare_uploads(frame, current, session, key):
    """Compare adjacent files. An order can disappear and return without being new or reopened."""
    from src.pm_work_order_analytics import compare_records


    present = set(session.scalars(text("""
        select work_order_id from pm_work_order_snapshots where workspace_key=:key and present_in_latest_upload
    """), {"key":key}))
    prior = frame[frame.work_order_id.isin(present)].copy()
    known = prior.status.notna()
    prior.loc[known, "normalized_status"] = prior.loc[known, "status"].map(status)
    absent = set(frame.work_order_id) - present
    events = compare_records(prior, current)
    for event in events:
        if event["event_type"] == "NEW_WORK_ORDER" and event["work_order_id"] in absent:
            event["event_type"] = "RECORD_RETURNED_TO_EXPORT"
        if event["event_type"] == "REOPENED" and status(event["new_value"]) == "Other":
            event["event_type"] = "STATUS_CHANGED"
    return events


def breakdown(session, scoped, base, params):
    # Every breakdown sees every matching order, independent of the detail page.
    query = f"""{scoped}, selected as (
        select store_number, category, line_of_service, pm_technician, created_at_source,
               to_char(created_at_source,'YYYY-MM') as month, present_in_latest_upload, normalized_status
        {base}
    )
    select grouping(store_number,category,line_of_service,pm_technician,month) as level,
        store_number,category,line_of_service,pm_technician,month,
        count(*) as total,
        count(*) filter(where normalized_status in ('Open','In Progress')) as outstanding,
        count(*) filter(where normalized_status='Completed') as completed,
        count(*) filter(where not present_in_latest_upload) as retained,
        min(created_at_source)::date as first, max(created_at_source)::date as last,
        (min(created_at_source) filter(where normalized_status in ('Open','In Progress')))::date as oldest_open
    from selected group by grouping sets((),(store_number),(category),(line_of_service),(pm_technician),(month))
    order by total desc, store_number, category, line_of_service, pm_technician, month"""
    groups = {15:"store_number",23:"category",27:"line_of_service",29:"pm_technician",30:"month"}
    rows = {name:[] for name in groups.values()}
    result = {}
    for row in session.execute(text(query),params).mappings():
        if row.level == 31:
            result.update({k:row[k] for k in ("total","outstanding","completed","retained","first","last","oldest_open")})
            continue
        key = groups[row.level]
        if row[key]:
            rows[key].append(dict(name=row[key],total=row.total,outstanding=row.outstanding,completed=row.completed))
        elif key in ("month","store_number"):
            result["undated" if key=="month" else "unlocated"] = row.total
    stores = rows["store_number"]
    months = sorted(rows["month"],key=lambda r:r["name"])
    result.update(stores=len(stores), affected=sum(r["outstanding"]>0 for r in stores),
                  recurring=sum(r["total"]>1 for r in stores), months=months)
    result["rankings"] = {key:values[:8] for key, values in rows.items() if key!="month"}
    result.setdefault("unlocated", 0)
    result.setdefault("undated", 0)
    return result
