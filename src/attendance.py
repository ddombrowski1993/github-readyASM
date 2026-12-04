"""Attendance eligibility and inclusive-day calculations shared by both interfaces."""
import pandas as pd

EVENT_TYPES = ("Call Off", "PTO", "Sick", "Late", "Left Early", "No Call No Show", "Other")
EVENT_STATUSES = ("Pending", "Approved", "Denied", "Logged")


def add_event_days(df, start_date=None, end_date=None, column_name="days"):
    df = df.copy()
    if df.empty:
        df[column_name] = pd.Series(dtype="int64")
        return df
    event_start = pd.to_datetime(df["event_date"], errors="coerce")
    event_end = pd.to_datetime(df["end_date"], errors="coerce").fillna(event_start)
    if start_date is not None:
        period_start = pd.Timestamp(start_date)
        event_start = event_start.where(event_start >= period_start, period_start)
    if end_date is not None:
        period_end = pd.Timestamp(end_date)
        event_end = event_end.where(event_end <= period_end, period_end)
    days = (event_end - event_start).dt.days + 1
    df[column_name] = days.where(days > 0, 0).fillna(0).astype(int)
    return df


def event_days_total(df, event_type, start_date, end_date):
    if df.empty:
        return 0
    filtered = df[df["event_type"].fillna("").astype(str).str.strip().str.lower() == str(event_type).strip().lower()]
    if "status" in filtered.columns:
        filtered = filtered[~filtered["status"].fillna("").astype(str).str.strip().str.lower().isin(["denied", "cancelled", "canceled"])]
    if filtered.empty:
        return 0
    return int(add_event_days(filtered, start_date, end_date)["days"].sum())


def countable_attendance_events(df):
    if df.empty or "status" not in df.columns:
        return df
    return df[~df["status"].fillna("").astype(str).str.strip().str.lower().isin(["denied", "cancelled", "canceled"])].copy()
