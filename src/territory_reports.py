"""Original territory roster loaders and assignment exports."""
from datetime import timedelta

import pandas as pd

from src.territory_assignments import GROUPS


def rebalance_store_change_export(preview_df):
    if preview_df is None or preview_df.empty:
        return pd.DataFrame()
    columns = [
        "include",
        "store_id",
        "store_number",
        "address",
        "city",
        "state",
        "current_technician",
        "proposed_technician",
        "distance_from_target_home",
        "distance_from_current_home",
        "distance_improvement",
        "reason",
        "review_flag",
    ]
    export = preview_df[[column for column in columns if column in preview_df.columns]].copy()
    return export.rename(
        columns={
            "include": "Include",
            "store_id": "Store ID",
            "store_number": "Store Number",
            "address": "Address",
            "city": "City",
            "state": "State",
            "current_technician": "Original Technician",
            "proposed_technician": "Newly Assigned Technician",
            "distance_from_target_home": "Miles From Newly Assigned Technician",
            "distance_from_current_home": "Miles From Original Technician",
            "distance_improvement": "Mileage Difference",
            "reason": "Reason",
            "review_flag": "Review Flag",
        }
    )


def pmt_assignment_change_events(start_date, end_date, source_filter="All", technician_filter="All", store_search="", *, query):
    params = {
        "start": start_date,
        "end_exclusive": end_date + timedelta(days=1),
    }
    filters = ["changed_at >= :start", "changed_at < :end_exclusive"]
    if source_filter != "All":
        filters.append("change_source = :source")
        params["source"] = source_filter
    if technician_filter != "All":
        filters.append("(previous_technician = :technician or new_technician = :technician)")
        params["technician"] = technician_filter
    if store_search.strip():
        filters.append("lower(coalesce(store_number, '')) like lower(:store_search)")
        params["store_search"] = f"%{store_search.strip()}%"
    where_sql = " and ".join(filters)
    return query(
        f"""
        select id, store_id, store_number, city, state,
               coalesce(previous_technician, 'Unassigned') as previous_technician,
               coalesce(new_technician, 'Unassigned') as new_technician,
               changed_at, changed_by, change_source, change_action, batch_id
        from pmt_assignment_changes
        where {where_sql}
        order by changed_at desc, store_number, id desc
        """,
        params,
        use_cache=False,
    )


def consolidated_pmt_assignment_changes(events_df):
    if events_df.empty:
        return pd.DataFrame(
            columns=[
                "Store Number",
                "City",
                "State",
                "Original PMT Technician",
                "Final PMT Technician",
                "First Change Date/Time",
                "Last Change Date/Time",
                "Number of Assignment Changes",
                "Change Sources",
            ]
        )
    df = events_df.copy()
    df["changed_at_sort"] = pd.to_datetime(df["changed_at"], errors="coerce")
    rows = []
    for store_id, group in df.sort_values(["changed_at_sort", "id"] if "id" in df else "changed_at_sort").groupby("store_id", dropna=False):
        first = group.iloc[0]
        last = group.iloc[-1]
        rows.append(
            {
                "Store Number": first.get("store_number", ""),
                "City": first.get("city", ""),
                "State": first.get("state", ""),
                "Original PMT Technician": first.get("previous_technician") or "Unassigned",
                "Final PMT Technician": last.get("new_technician") or "Unassigned",
                "First Change Date/Time": first.get("changed_at"),
                "Last Change Date/Time": last.get("changed_at"),
                "Number of Assignment Changes": int(len(group)),
                "Change Sources": ", ".join(sorted(set(group["change_source"].fillna("").astype(str).str.strip()) - {""})),
            }
        )
    return pd.DataFrame(rows).sort_values(["Store Number"])


def detailed_pmt_assignment_changes(events_df):
    if events_df.empty:
        return pd.DataFrame(
            columns=[
                "Store Number",
                "City",
                "State",
                "Previous Technician",
                "New Technician",
                "Change Date/Time",
                "Change Source",
                "Change Action",
                "Changed By",
                "Batch ID",
            ]
        )
    return events_df.rename(
        columns={
            "store_number": "Store Number",
            "city": "City",
            "state": "State",
            "previous_technician": "Previous Technician",
            "new_technician": "New Technician",
            "changed_at": "Change Date/Time",
            "change_source": "Change Source",
            "change_action": "Change Action",
            "changed_by": "Changed By",
            "batch_id": "Batch ID",
        }
    )[
        [
            "Store Number",
            "City",
            "State",
            "Previous Technician",
            "New Technician",
            "Change Date/Time",
            "Change Source",
            "Change Action",
            "Changed By",
            "Batch ID",
        ]
    ]


def stores_query(query):
    return query(
        """
        select s.id, s.store_number, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
               s.market, s.district, s.area,
               coalesce(s.service_type, 'Standard') as service_type, s.store_status, s.notes,
               s.assigned_brand_team_id, s.assigned_brand_employee_id,
               s.assigned_pmt_team_id, s.assigned_pmt_employee_id,
               s.assigned_calibration_team_id, s.assigned_calibration_employee_id,
               bt.team_name as brand_area,
               pt.team_name as pmt_area,
               ct.team_name as calibration_area,
               be.full_name as brand_person,
               pe.full_name as pmt_person,
               ce.full_name as calibration_person
        from stores s
        left join teams bt on bt.id = s.assigned_brand_team_id
        left join teams pt on pt.id = s.assigned_pmt_team_id
        left join teams ct on ct.id = s.assigned_calibration_team_id
        left join employees be on be.id = s.assigned_brand_employee_id
        left join employees pe on pe.id = s.assigned_pmt_employee_id
        left join employees ce on ce.id = s.assigned_calibration_employee_id
        where s.active = true
        order by s.store_number
        """,
        use_cache=False,
    )


def technician_store_export(stores_df, role, employee_field, person_column, area_column, employee_id=None, unassigned_only=False, include_distance=False, employees_df=None):
    df = stores_df.copy()
    if employee_id is not None:
        df = df[df[employee_field] == int(employee_id)]
    if unassigned_only:
        df = df[df[employee_field].isna()]
    if include_distance and employee_id is not None and employees_df is not None and not employees_df.empty:
        employee = employees_df[employees_df["employee_id"] == int(employee_id)]
        if not employee.empty and pd.notna(employee.iloc[0]["home_latitude"]) and pd.notna(employee.iloc[0]["home_longitude"]):
            home_lat = float(employee.iloc[0]["home_latitude"])
            home_lon = float(employee.iloc[0]["home_longitude"])
            df["Home/Base Distance Miles"] = df.apply(
                lambda row: round(((float(row["latitude"]) - home_lat) ** 2 + (float(row["longitude"]) - home_lon) ** 2) ** 0.5 * 69, 1)
                if pd.notna(row["latitude"]) and pd.notna(row["longitude"]) else "",
                axis=1,
            )
    export = df[[col for col in ["store_number", "address", "city", "state", "latitude", "longitude", person_column, area_column, "notes"] if col in df.columns]].copy()
    export = export.rename(
        columns={
            "store_number": "Store Number",
            "address": "Address",
            "city": "City",
            "state": "State",
            "latitude": "Latitude",
            "longitude": "Longitude",
            person_column: f"{role} Technician",
            area_column: f"{role} Area",
            "notes": "Notes",
        }
    )
    if "Home/Base Distance Miles" in df.columns:
        export["Home/Base Distance Miles"] = df["Home/Base Distance Miles"]
    export["Work Group"] = role
    tech_col = f"{role} Technician"
    return export.sort_values([tech_col, "Store Number"], na_position="last") if tech_col in export.columns and not export.empty else export


def group_assignment_export(stores_df, group, team_id=None, unassigned_only=False):
    df = stores_df.copy()
    config = GROUPS.get(group)
    if not config:
        return df.iloc[0:0].copy()
    if team_id is not None:
        df = df[df[config["team_field"]] == int(team_id)]
    if unassigned_only:
        df = df[df[config["team_field"]].isna()]
    label_column = {
        "Brand Enhancement": "brand_area",
        "PMT": "pmt_person",
        "Calibration": "calibration_area",
    }.get(group)
    columns = ["store_number", "address", "city", "state", "latitude", "longitude", label_column, "notes"]
    export = df[[col for col in columns if col and col in df.columns]].copy()
    export = export.rename(
        columns={
            "store_number": "Store Number",
            "address": "Address",
            "city": "City",
            "state": "State",
            "latitude": "Latitude",
            "longitude": "Longitude",
            "brand_area": "Assigned Brand Team",
            "pmt_person": "Assigned PMT",
            "calibration_area": "Assigned Calibration Team",
            "notes": "Notes",
        }
    )
    export["Work Group"] = group
    sort_col = "Assigned Brand Team" if group == "Brand Enhancement" else "Store Number"
    return export.sort_values([sort_col, "Store Number"], na_position="last") if sort_col in export.columns and not export.empty else export


def all_assignment_export(stores_df):
    return stores_df[
        [
            "store_number",
            "address",
            "city",
            "state",
            "service_type",
            "latitude",
            "longitude",
            "brand_area",
            "pmt_person",
            "calibration_area",
            "notes",
        ]
    ].rename(
        columns={
            "store_number": "Store Number",
            "address": "Address",
            "city": "City",
            "state": "State",
            "service_type": "Service Type",
            "latitude": "Latitude",
            "longitude": "Longitude",
            "brand_area": "Assigned Brand Team",
            "pmt_person": "Assigned PMT",
            "calibration_area": "Assigned Calibration Team",
            "notes": "Notes",
        }
    )
