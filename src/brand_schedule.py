"""Shared Brand Enhancement schedule source selection and manual routing."""
from datetime import timedelta
from math import cos, radians

import pandas as pd

from src.scheduler import haversine_miles, is_company_holiday


DEFERRED_WO_RADIUS_MILES = 50


def nearby_deferred_orders(df, area):
    center_lat = area["latitude"]
    center_lon = area["longitude"]
    filtered = df.copy()
    filtered["latitude"] = pd.to_numeric(filtered.get("latitude"), errors="coerce")
    filtered["longitude"] = pd.to_numeric(filtered.get("longitude"), errors="coerce")
    filtered["Miles From City Center"] = filtered.apply(
        lambda row: round(haversine_miles(center_lat, center_lon, float(row["latitude"]), float(row["longitude"])), 1)
        if pd.notna(row.get("latitude")) and pd.notna(row.get("longitude"))
        else None,
        axis=1,
    )
    filtered = filtered[
        filtered["Miles From City Center"].notna()
        & (filtered["Miles From City Center"] <= DEFERRED_WO_RADIUS_MILES)
    ].copy()
    return filtered.sort_values(["Miles From City Center", "priority", "due_date", "id"])


def projected_completion_date(start_date, workdays, days_needed):
    if not workdays or days_needed <= 0:
        return None
    current = start_date
    counted = 0
    while counted < days_needed:
        if current.strftime("%A") in workdays and not is_company_holiday(current):
            counted += 1
            if counted == days_needed:
                return current
        current += timedelta(days=1)
    return None


def drawing_bounds(drawings):
    points = []
    for drawing in drawings or []:
        geometry = drawing.get("geometry", {})
        properties = drawing.get("properties", {})
        geometry_type = geometry.get("type")
        coordinates = geometry.get("coordinates", [])
        if geometry_type == "Polygon" and coordinates:
            points.extend((float(lat), float(lon)) for lon, lat in coordinates[0])
        elif geometry_type == "LineString" and coordinates:
            points.extend((float(lat), float(lon)) for lon, lat in coordinates)
        elif geometry_type == "Point" and coordinates:
            center_lon, center_lat = coordinates
            radius_miles = float(properties.get("radius") or 0) / 1609.344
            lat_pad = radius_miles / 69.0
            lon_pad = radius_miles / max(69.0 * cos(radians(float(center_lat))), 0.0001)
            points.extend(
                [
                    (float(center_lat) - lat_pad, float(center_lon) - lon_pad),
                    (float(center_lat) + lat_pad, float(center_lon) + lon_pad),
                ]
            )
    if not points:
        return None
    lat_values = [point[0] for point in points]
    lon_values = [point[1] for point in points]
    return min(lat_values), max(lat_values), min(lon_values), max(lon_values)


def adjusted_drawing_bounds(drawings, north_miles=0, south_miles=0, east_miles=0, west_miles=0):
    bounds = drawing_bounds(drawings)
    if bounds is None:
        return None
    min_lat, max_lat, min_lon, max_lon = bounds
    center_lat = (min_lat + max_lat) / 2
    lat_miles = 69.0
    lon_miles = max(69.0 * cos(radians(float(center_lat))), 0.0001)
    adjusted_min_lat = min_lat - (float(south_miles or 0) / lat_miles)
    adjusted_max_lat = max_lat + (float(north_miles or 0) / lat_miles)
    adjusted_min_lon = min_lon - (float(west_miles or 0) / lon_miles)
    adjusted_max_lon = max_lon + (float(east_miles or 0) / lon_miles)
    return adjusted_min_lat, adjusted_max_lat, adjusted_min_lon, adjusted_max_lon


def stores_within_adjusted_bounds(stores_df, drawings, north_miles=0, south_miles=0, east_miles=0, west_miles=0):
    bounds = adjusted_drawing_bounds(drawings, north_miles, south_miles, east_miles, west_miles)
    if bounds is None or stores_df is None or stores_df.empty:
        return stores_df.iloc[0:0].copy() if stores_df is not None else pd.DataFrame()
    adjusted_min_lat, adjusted_max_lat, adjusted_min_lon, adjusted_max_lon = bounds
    scoped = stores_df.copy()
    scoped["latitude"] = pd.to_numeric(scoped["latitude"], errors="coerce")
    scoped["longitude"] = pd.to_numeric(scoped["longitude"], errors="coerce")
    scoped = scoped.dropna(subset=["latitude", "longitude"])
    return scoped[
        scoped["latitude"].between(adjusted_min_lat, adjusted_max_lat)
        & scoped["longitude"].between(adjusted_min_lon, adjusted_max_lon)
    ].copy()


def assigned_store_counts(team_id, include_unassigned, exclude_completed, work_type, *, query):
    assignment_filter = "s.assigned_brand_team_id = :team_id"
    unassigned_filter = (
        "or (s.assigned_brand_team_id is null and s.assigned_pmt_team_id is null and "
        "s.assigned_calibration_team_id is null and s.assigned_pmt_employee_id is null and "
        "s.assigned_calibration_employee_id is null)"
        if include_unassigned
        else ""
    )
    params = {"team_id": team_id, "work_type": work_type}
    standard_store_filter = "coalesce(s.service_type, 'Standard') = 'Standard'"
    assigned_count = query(
        f"select count(*) as count from stores s where s.active = true and {standard_store_filter} and {assignment_filter}",
        params,
    )
    missing_coords = query(
        f"""
        select s.store_number, s.address, s.city, s.state
        from stores s
        where s.active = true
          and {standard_store_filter}
          and ({assignment_filter} {unassigned_filter})
          and (s.latitude is null or s.longitude is null)
        order by s.store_number
        """,
        params,
    )
    conflicts = query(
        f"""
        select s.store_number, s.city, si.schedule_date, si.status
        from stores s
        join schedule_items si on si.store_id = s.id
        where s.active = true
          and {standard_store_filter}
          and ({assignment_filter} {unassigned_filter})
          and si.work_type = :work_type
          and si.status in ('Scheduled','Completed')
        order by si.schedule_date, s.store_number
        """,
        params,
    )
    pool_sql = f"""
        select s.id, s.store_number, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
               coalesce(s.service_type, 'Standard') as service_type
        from stores s
        where s.active = true
          and {standard_store_filter}
          and s.latitude is not null and s.longitude is not null
          and ({assignment_filter} {unassigned_filter})
          and not exists (
              select 1 from schedule_items si
              where si.store_id = s.id
                and si.work_type = :work_type
                and si.status in ('Scheduled','Completed')
          )
    """
    if exclude_completed:
        pool_sql += " and coalesce(s.store_status,'') <> 'Completed'"
    store_pool = query(pool_sql, params)
    remaining_sql = f"""
        select count(*) as count
        from stores s
        where s.active = true
          and {standard_store_filter}
          and ({assignment_filter} {unassigned_filter})
          and coalesce(s.store_status,'') <> 'Completed'
          and not exists (
              select 1 from schedule_items done
              where done.store_id = s.id
                and done.status = 'Completed'
                and done.work_type = :work_type
          )
    """
    remaining = query(remaining_sql, params)
    return {
        "assigned": int(assigned_count.iloc[0]["count"]) if not assigned_count.empty else 0,
        "missing_coords": missing_coords,
        "conflicts": conflicts,
        "pool": store_pool,
        "remaining": int(remaining.iloc[0]["count"]) if not remaining.empty else 0,
    }


def brand_manual_route_pool(exclude_completed, work_type, *, query, include_context=False):
    eligible = """
          coalesce(s.service_type, 'Standard') = 'Standard'
          and s.latitude is not null and s.longitude is not null
          and not exists (
              select 1 from schedule_items si
              where si.store_id = s.id
                and si.work_type = :work_type
                and si.status in ('Scheduled','Completed')
          )
    """
    if exclude_completed:
        eligible += " and coalesce(s.store_status,'') <> 'Completed'"
    status = f", ({eligible}) as route_eligible" if include_context else ""
    condition = "" if include_context else f"and ({eligible})"
    sql = f"""
        select s.id, s.store_number, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
               coalesce(s.service_type, 'Standard') as service_type,
               s.store_status, s.assigned_brand_team_id,
               coalesce(t.team_name, 'Unassigned') as brand_area {status}
        from stores s
        left join teams t on t.id = s.assigned_brand_team_id
        where s.active = true {condition}
        order by s.store_number
    """
    return query(sql, {"work_type": work_type}, use_cache=False)


def build_manual_brand_preview(route_records, start_date, end_date, weekdays, stores_per_day):
    route_df = pd.DataFrame(route_records)
    if route_df.empty:
        return pd.DataFrame()
    dates = [
        day.date()
        for day in pd.date_range(start_date, end_date)
        if day.strftime("%A") in weekdays and not is_company_holiday(day.date())
    ] if start_date <= end_date else []
    rows = []
    prev = None
    day_index = 0
    seq = 1
    for _, store in route_df.iterrows():
        if day_index >= len(dates):
            break
        schedule_date = dates[day_index]
        distance = ""
        if prev is not None:
            distance = round(haversine_miles(float(prev["latitude"]), float(prev["longitude"]), float(store["latitude"]), float(store["longitude"])), 1)
        rows.append(
            {
                "schedule_date": schedule_date,
                "sequence_number": seq,
                "store_id": int(store["id"]),
                "store_number": store.get("store_number", ""),
                "address": store.get("address", ""),
                "city": store.get("city", ""),
                "latitude": float(store["latitude"]),
                "longitude": float(store["longitude"]),
                "distance_from_previous": distance,
                "status": "Scheduled",
            }
        )
        prev = store
        seq += 1
        if seq > int(stores_per_day):
            seq = 1
            day_index += 1
            prev = None
    return pd.DataFrame(rows)
