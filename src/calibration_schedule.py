"""Shared Calibration schedule roster and start-location rules."""
import pandas as pd


def calibration_technicians(query):
    return query(
        """
        select id, full_name, home_city, home_state, home_latitude, home_longitude,
               base_city, base_state, base_latitude, base_longitude
        from employees
        where active = true and role = 'Calibration'
        order by full_name
        """
    )


def assigned_calibration_stores(employee_id, *, query, include_missing=False):
    return query(
        """
        select id, store_number, address, city, state, zip, latitude, longitude
        from stores
        where active = true
          and coalesce(service_type, 'Standard') = 'Standard'
          and assigned_calibration_employee_id = :employee_id
          and (:include_missing or (latitude is not null and longitude is not null))
        order by store_number
        """,
        {"employee_id": int(employee_id), "include_missing": include_missing},
    )


def resolve_start_location(basis, tech_row, base_city="", base_state="", manual_location="", manual_lat=None, manual_lon=None, *, geocode):
    if basis == "Technician Home Address":
        lat = tech_row.get("home_latitude") if pd.notna(tech_row.get("home_latitude")) else None
        lon = tech_row.get("home_longitude") if pd.notna(tech_row.get("home_longitude")) else None
        label = ", ".join([value for value in [tech_row.get("home_city"), tech_row.get("home_state")] if value]) or "Technician home"
        return lat, lon, label, "" if lat is not None and lon is not None else "Technician home coordinates are missing. The route will fall back to the assigned store center."
    if basis == "Assigned Base City":
        city = str(base_city or "").strip()
        state = str(base_state or "").strip()
        saved_lat = tech_row.get("base_latitude") if pd.notna(tech_row.get("base_latitude")) else None
        saved_lon = tech_row.get("base_longitude") if pd.notna(tech_row.get("base_longitude")) else None
        if saved_lat is not None and saved_lon is not None:
            return saved_lat, saved_lon, f"{city}, {state}".strip(" ,") or "Saved base city", ""
        result = geocode("", city, state, "") if city or state else None
        if result:
            return float(result["latitude"]), float(result["longitude"]), f"{city}, {state}".strip(" ,"), ""
        return None, None, f"{city}, {state}".strip(" ,") or "Base city", "Base city could not be geocoded. The route will fall back to the assigned store center."
    lat = float(manual_lat) if manual_lat not in ("", None) else None
    lon = float(manual_lon) if manual_lon not in ("", None) else None
    if lat is not None and lon is not None and (lat != 0 or lon != 0):
        return lat, lon, "Manual coordinates", ""
    location = str(manual_location or "").strip()
    result = geocode(location, "", "", "") if location else None
    if result:
        return float(result["latitude"]), float(result["longitude"]), location, ""
    return None, None, location or "Manual start", "Manual start location could not be geocoded. Enter coordinates or the route will fall back to the assigned store center."
