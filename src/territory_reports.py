"""Original territory roster loaders and assignment exports."""
import pandas as pd

from src.territory_assignments import GROUPS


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
