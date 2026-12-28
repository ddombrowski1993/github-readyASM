"""React weather filtering and reporting using the original forecast rules."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from src.weather import SEVERITY_ORDER, city_key_for_label, fetch_hourly_weather, prepare_weather, sort_weather, weather_code_label
from src import weather


def weekly_weather_for_brand_areas(teams):
    return weather.weekly_weather_for_brand_areas(teams, require_state_match=True)


FILTERS = {
    "owner": "Owner / Managed User", "area": "Area / Team", "city": "City", "state": "State",
    "day": "Day", "alert": "Weather Alert", "forecast": "Forecast Type",
}
SORT_OPTIONS = ("Severity", "Date", "City", "Owner", "Rain Chance", "Weather Alert", "Max Wind Gust")
SORT_DIRECTIONS = ("Highest Risk First", "Lowest Risk First", "Oldest Date First", "Newest Date First")
EXPORT_COLUMNS = [
    "Owner / Managed User", "Area / Team", "City", "State", "Date", "Day", "Forecast", "Weather Alert",
    "Severity", "High Temp", "Low Temp", "Rain Chance %", "Rain/Snow Total", "Max Wind Gust", "Rain Timeframes",
    "Area Latitude", "Area Longitude",
]


def dashboard_weather(frame, teams):
    from src.weather import upcoming_alerts

    today = datetime.now(ZoneInfo("America/New_York")).date()
    current = frame[frame["Date"].notna() & (frame["Date"] >= today)] if not frame.empty else frame
    alerts = upcoming_alerts(current, today)
    groups = ["Owner / Managed User", "Area / Team"]
    return alerts.head(20), {
        "totals": {str(k): int(v) for k, v in alerts["Weather Alert"].value_counts().items()},
        "today": today.isoformat(), "count": len(alerts), "forecasts": len(current),
        "covered": len(current[groups].drop_duplicates()),
        "teams": len(teams), "expired": len(frame) - len(current),
        "missing_windows": int(current["Rain Timeframes"].eq("Unavailable").sum()),
    }


def weather_window(teams, filters, *, summary=None):
    if filters.get("start") and filters.get("end") and filters["start"] > filters["end"]:
        raise ValueError("Choose an end date on or after the start date.")
    supplied, failures = weekly_weather_for_brand_areas(teams)
    frame = prepare_weather(supplied)
    if frame.empty:
        return pd.DataFrame(columns=EXPORT_COLUMNS), {}, failures, []
    options = {"severity": list(SEVERITY_ORDER)}

    def narrow(rows, keys):
        # Each dropdown offers the values left by the preceding filters.
        for key in keys:
            column = FILTERS[key]
            options[key] = sorted({str(value) for value in rows[column].dropna() if str(value)})
            if filters.get(key):
                rows = rows[rows[column].eq(filters[key])]
        return rows

    frame = narrow(frame, ("owner", "area", "city", "state"))
    severity = filters.get("severity")
    if severity is not None:
        frame = frame[frame["Severity"].isin(severity.split(","))]
    try:
        for key, operator in (("start", "ge"), ("end", "le")):
            if filters.get(key):
                boundary = date.fromisoformat(filters[key])
                frame = frame[frame["Date"].notna() & getattr(frame["Date"], operator)(boundary)]
    except ValueError:
        raise ValueError("Enter a valid forecast date range.") from None
    frame = narrow(frame, ("day", "alert", "forecast"))
    sort_by = filters.get("sort", SORT_OPTIONS[0])
    direction = filters.get("direction", SORT_DIRECTIONS[0])
    if sort_by not in SORT_OPTIONS or direction not in SORT_DIRECTIONS:
        raise ValueError("Choose a supported forecast sort order.")
    if summary is not None and not frame.empty:
        from src.weather import ranked_weather_risk, weather_risk_summary

        today = datetime.now(ZoneInfo("America/New_York")).date()
        current = frame[frame["Date"].notna() & (frame["Date"] >= today)]
        areas, worst, first = weather_risk_summary(frame)
        def detail(row):
            if row is None:
                return None
            return {key: str(row[key]) if pd.notna(row[key]) else "" for key in
                    ("City", "State", "Owner / Managed User", "Area / Team", "Date", "Severity")}
        summary.update(areas=areas, worst=detail(worst), first=detail(first), expired=len(frame) - len(current),
                       today=today.isoformat(), upcoming=detail(weather_risk_summary(current)[2]) if len(current) != len(frame) else detail(first))
        # Keep the original order for exact ties even if the table is sorted differently.
        daily = ranked_weather_risk(frame.dropna(subset=["Date"])).drop_duplicates("Date").sort_values("Date")
    frame = sort_weather(frame, sort_by, direction)
    if summary is not None and not frame.empty:
        summary["daily"] = [int(i) for i in frame.index.get_indexer(daily.index[:7])]
    if filters.get("hourly") != "true":
        return frame.reindex(columns=EXPORT_COLUMNS), options, failures, []
    if not filters.get("city"):
        raise ValueError("Choose a city before opening the hourly forecast.")
    if frame.empty:
        return frame.reindex(columns=EXPORT_COLUMNS), options, failures, []
    if len(frame[["Area Latitude", "Area Longitude"]].drop_duplicates()) > 1:
        return frame.reindex(columns=EXPORT_COLUMNS), options, [
            *failures, "Select a territory or owner to narrow the hourly forecast to a single location."
        ], []
    selected = frame.iloc[0]
    try:
        hourly = fetch_hourly_weather(
            city_key_for_label(selected["City"]), selected["City"], float(selected["Area Latitude"]), float(selected["Area Longitude"]),
        )
    except (ValueError, OSError, TypeError, KeyError):
        return frame.reindex(columns=EXPORT_COLUMNS), options, [*failures, "Hourly forecast is unavailable."], []
    required = {"Date", "Hour", "time", "weather_code", "precipitation_probability", "precipitation"}
    if hourly.empty or not required.issubset(hourly.columns):
        return frame.reindex(columns=EXPORT_COLUMNS), options, [*failures, "Hourly forecast is unavailable."], []
    hourly = hourly[hourly["Date"].isin(frame["Date"])].copy()
    if hourly.empty:
        return frame.reindex(columns=EXPORT_COLUMNS), options, [
            *failures, "No hourly forecast is available for the selected dates."
        ], []
    if set(frame["Date"].dropna()) - set(hourly["Date"]):
        failures = [*failures, "Hourly coverage is incomplete for the selected dates."]
    hourly["Forecast"] = hourly["weather_code"].apply(weather_code_label)
    display = hourly.drop(columns="Hour").rename(columns={"time": "Hour", "precipitation_probability": "Rain Chance %",
                                      "precipitation": "Rain/Snow Total"})
    return frame.reindex(columns=EXPORT_COLUMNS), options, failures, display[["Hour", "Forecast", "Rain Chance %", "Rain/Snow Total"]]
