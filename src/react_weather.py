"""React weather filtering and reporting using the original forecast rules."""
from datetime import date

import pandas as pd

from src.weather import SEVERITY_ORDER, city_key_for_label, fetch_hourly_weather, prepare_weather, sort_weather, weather_code_label, weekly_weather_for_brand_areas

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


def weather_window(teams, filters):
    supplied, failures = weekly_weather_for_brand_areas(teams)
    frame = prepare_weather(supplied)
    if frame.empty:
        return pd.DataFrame(columns=EXPORT_COLUMNS), {}, failures, []
    options = {key: sorted({str(value) for value in frame[column].dropna() if str(value)})
               for key, column in FILTERS.items()}
    options["severity"] = list(SEVERITY_ORDER)
    for key, column in FILTERS.items():
        if filters.get(key):
            frame = frame[frame[column].eq(filters[key])]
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
    sort_by = filters.get("sort", SORT_OPTIONS[0])
    direction = filters.get("direction", SORT_DIRECTIONS[0])
    if sort_by not in SORT_OPTIONS or direction not in SORT_DIRECTIONS:
        raise ValueError("Choose a supported forecast sort order.")
    frame = sort_weather(frame, sort_by, direction)
    if filters.get("hourly") != "true":
        return frame.reindex(columns=EXPORT_COLUMNS), options, failures, []
    if not filters.get("city"):
        raise ValueError("Choose a city before opening the hourly forecast.")
    if frame.empty:
        return frame.reindex(columns=EXPORT_COLUMNS), options, failures, []
    selected = frame.iloc[0]
    try:
        hourly = fetch_hourly_weather(
            city_key_for_label(selected["City"]), selected["City"], float(selected["Area Latitude"]), float(selected["Area Longitude"]),
        )
    except (ValueError, OSError):
        return frame.reindex(columns=EXPORT_COLUMNS), options, [*failures, "Hourly forecast is unavailable."], []
    if hourly.empty:
        return frame.reindex(columns=EXPORT_COLUMNS), options, [*failures, "Hourly forecast is unavailable."], []
    hourly = hourly[hourly["Date"].isin(frame["Date"])].copy()
    hourly["Forecast"] = hourly["weather_code"].apply(weather_code_label)
    display = hourly.drop(columns="Hour").rename(columns={"time": "Hour", "precipitation_probability": "Rain Chance %",
                                      "precipitation": "Rain/Snow Total"})
    return frame.reindex(columns=EXPORT_COLUMNS), options, failures, display[["Hour", "Forecast", "Rain Chance %", "Rain/Snow Total"]]
