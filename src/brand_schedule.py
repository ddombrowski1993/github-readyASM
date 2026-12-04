"""Shared Brand Enhancement schedule source selection and manual routing."""
import pandas as pd

from src.scheduler import haversine_miles, is_company_holiday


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


def brand_manual_route_pool(exclude_completed, work_type, *, query):
    sql = """
        select s.id, s.store_number, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
               coalesce(s.service_type, 'Standard') as service_type,
               s.store_status,
               s.assigned_brand_team_id,
               coalesce(t.team_name, 'Unassigned') as brand_area
        from stores s
        left join teams t on t.id = s.assigned_brand_team_id
        where s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and s.latitude is not null and s.longitude is not null
          and not exists (
              select 1 from schedule_items si
              where si.store_id = s.id
                and si.work_type = :work_type
                and si.status in ('Scheduled','Completed')
          )
    """
    if exclude_completed:
        sql += " and coalesce(s.store_status,'') <> 'Completed'"
    sql += " order by s.store_number"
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
