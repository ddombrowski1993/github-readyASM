"""Shared territory rebalance scoring and source selection."""
import json
from math import atan2, ceil

import pandas as pd

from src.maps import haversine_miles, stable_color
from src.models import MapArea
from src.territory_assignments import GROUPS


def polygon_from_points(df):
    valid = df.dropna(subset=["latitude", "longitude"])
    if valid.empty:
        return None
    center_lat = float(valid["latitude"].mean())
    center_lon = float(valid["longitude"].mean())
    points = valid[["latitude", "longitude"]].drop_duplicates().to_dict("records")
    if len(points) < 3:
        lat_min, lat_max = float(valid["latitude"].min()), float(valid["latitude"].max())
        lon_min, lon_max = float(valid["longitude"].min()), float(valid["longitude"].max())
        pad = 0.05
        coords = [
            [lon_min - pad, lat_min - pad],
            [lon_max + pad, lat_min - pad],
            [lon_max + pad, lat_max + pad],
            [lon_min - pad, lat_max + pad],
            [lon_min - pad, lat_min - pad],
        ]
    else:
        ordered = sorted(points, key=lambda p: atan2(float(p["latitude"]) - center_lat, float(p["longitude"]) - center_lon))
        coords = [[float(p["longitude"]), float(p["latitude"])] for p in ordered]
        coords.append(coords[0])
    return json.dumps({"type": "Polygon", "coordinates": [coords]})


def save_technician_area(session, role, team, employee, area, geometry, store_ids):
    if area:
        area.area_name = employee.full_name
        area.employee_id = employee.id
        area.assigned_store_ids = json.dumps(store_ids)
        area.geometry_json = geometry or area.geometry_json
        area.color = area.color or employee.color or stable_color(employee.full_name)
    else:
        session.add(
            MapArea(
                area_name=employee.full_name,
                area_type=role,
                team_id=team.id,
                employee_id=employee.id,
                assignment_type=GROUPS[role]["default_assignment"],
                team_members=json.dumps([employee.id]),
                home_base=", ".join([value for value in [employee.home_city, employee.home_state] if value]),
                geometry_json=geometry or json.dumps({"type": "Polygon", "coordinates": [[]]}),
                assigned_store_ids=json.dumps(store_ids),
                color=employee.color or stable_color(employee.full_name),
                active=True,
            )
        )


def technician_assignment_summary(role, employee_field, team_field, work_type, *, query):
    role_patterns = {
        "PMT": ["pmt", "pmt technician", "pm technician", "preventive maintenance technician", "preventative maintenance technician"],
        "Calibration": ["calibration", "calibration technician", "cal tech", "calibration tech"],
    }.get(role, [str(role).strip().lower()])
    role_filters = " or ".join([f"lower(trim(coalesce(e.role,''))) = :role_pattern_{index}" for index, _ in enumerate(role_patterns)])
    role_params = {f"role_pattern_{index}": pattern for index, pattern in enumerate(role_patterns)}
    params = {"role": role, "work_type": work_type}
    params.update(role_params)
    return query(
        f"""
        select
            e.id as employee_id,
            e.full_name as technician,
            e.active,
            e.home_city,
            e.home_state,
            e.home_address,
            e.home_latitude,
            e.home_longitude,
            e.base_city,
            e.base_state,
            t.id as team_id,
            t.team_name,
            count(distinct s.id) as assigned_stores,
            count(distinct case when si.work_type = :work_type and si.status = 'Scheduled' then si.store_id end) as scheduled_this_cycle
        from employees e
        left join teams t on t.team_name = e.full_name and t.active = true
        left join stores s on s.{employee_field} = e.id and s.active = true and coalesce(s.service_type, 'Standard') = 'Standard'
        left join schedule_items si on si.employee_id = e.id
             and si.store_id = s.id
             and si.work_type = :work_type
             and si.status in ('Scheduled','Completed','Not Completed','Skipped','Cancelled','Needs Rescheduled','Rescheduled')
        where (
            (e.active = true and ({role_filters}))
            or e.id in (
                select distinct {employee_field}
                from stores
                where active = true
                  and coalesce(service_type, 'Standard') = 'Standard'
                  and {employee_field} is not null
            )
        )
        group by e.id, e.full_name, e.active, e.home_city, e.home_state, e.home_address, e.home_latitude, e.home_longitude, e.base_city, e.base_state, t.id, t.team_name
        order by e.active desc, e.full_name
        """,
        params,
    )


def technician_start_location(tech, *, city_center, geocode_city):
    if pd.notna(tech.get("home_latitude")) and pd.notna(tech.get("home_longitude")):
        return float(tech["home_latitude"]), float(tech["home_longitude"]), "home coordinates"
    if pd.notna(tech.get("base_latitude")) and pd.notna(tech.get("base_longitude")):
        return float(tech["base_latitude"]), float(tech["base_longitude"]), "base coordinates"
    base_city = str(tech.get("base_city") or "").strip()
    base_state = str(tech.get("base_state") or "").strip().upper()
    if base_city and base_state:
        anchor = city_center(base_city, base_state)
        if anchor:
            return float(anchor[0]), float(anchor[1]), f"{base_city}, {base_state}"
        try:
            coords = geocode_city(base_city, base_state)
        except Exception:
            coords = None
        if coords:
            return float(coords[0]), float(coords[1]), f"{base_city}, {base_state}"
    home_city = str(tech.get("home_city") or "").strip()
    home_state = str(tech.get("home_state") or "").strip().upper()
    if home_city and home_state:
        anchor = city_center(home_city, home_state)
        if anchor:
            return float(anchor[0]), float(anchor[1]), f"{home_city}, {home_state}"
        try:
            coords = geocode_city(home_city, home_state)
        except Exception:
            coords = None
        if coords:
            return float(coords[0]), float(coords[1]), f"{home_city}, {home_state}"
    return None


def technician_location_map(tech_summary, locate):
    locations = {}
    if tech_summary.empty:
        return locations
    for _, tech in tech_summary.iterrows():
        start = locate(tech)
        if not start:
            continue
        lat, lon, source = start
        locations[int(tech["employee_id"])] = {
            "technician": str(tech.get("technician") or ""),
            "latitude": lat,
            "longitude": lon,
            "source": source,
            "assigned_stores": int(tech.get("assigned_stores") or 0),
        }
    return locations


def rebalance_candidate_preview(
    stores_df,
    tech_summary,
    employee_field,
    person_column,
    target_employee_id,
    source_mode,
    source_employee_id=None,
    source_employee_ids=None,
    target_store_count=20,
    distance_limit=None,
    balance_source_counts=True,
    *, locate,
):
    if stores_df.empty:
        return pd.DataFrame(), "No active stores are loaded."
    if tech_summary.empty:
        return pd.DataFrame(), "No active technicians are available."
    target_rows = tech_summary[tech_summary["employee_id"] == int(target_employee_id)]
    if target_rows.empty:
        return pd.DataFrame(), "Select a target technician."
    target = target_rows.iloc[0]
    target_start = locate(target)
    if not target_start:
        return pd.DataFrame(), "The target technician needs a home city/state, main nearby city/state, or coordinates before auto-suggest can calculate nearby stores."

    df = stores_df.dropna(subset=["latitude", "longitude"]).copy()
    if df.empty:
        return pd.DataFrame(), "No stores with coordinates are available for auto-suggest."

    active_counts = {int(emp_id): int(count or 0) for emp_id, count in tech_summary.set_index("employee_id")["assigned_stores"].fillna(0).to_dict().items()}
    target_employee_id = int(target_employee_id)
    avg_count = sum(active_counts.values()) / len(active_counts) if active_counts else 0
    fair_count = int(ceil(avg_count)) if avg_count else 0
    overloaded_ids = {emp_id for emp_id, count in active_counts.items() if count > fair_count}
    selected_source_ids = {int(value) for value in (source_employee_ids or [])}
    if source_employee_id:
        selected_source_ids.add(int(source_employee_id))

    if source_mode == "Unassigned stores only":
        df = df[df[employee_field].isna()]
    elif source_mode in ("Pull from selected technician", "Pull from selected technicians") and selected_source_ids:
        df = df[df[employee_field].isin(selected_source_ids)]
    elif source_mode == "Pull from overloaded technicians":
        df = df[df[employee_field].isin(overloaded_ids)]
    elif source_mode == "All stores":
        pass

    if df.empty:
        return pd.DataFrame(), "No stores matched the selected source."

    locations = technician_location_map(tech_summary, locate)
    target_lat, target_lon, target_source = target_start
    target_name = str(target["technician"])
    rows = []
    for _, store in df.iterrows():
        store_lat = float(store["latitude"])
        store_lon = float(store["longitude"])
        distance_to_target = haversine_miles(store_lat, store_lon, target_lat, target_lon)
        if distance_limit is not None and distance_to_target > float(distance_limit):
            continue
        current_employee_id = None
        if pd.notna(store.get(employee_field)):
            try:
                current_employee_id = int(store[employee_field])
            except Exception:
                current_employee_id = None
        if current_employee_id == target_employee_id:
            continue
        current_distance = None
        if current_employee_id in locations:
            current_location = locations[current_employee_id]
            current_distance = haversine_miles(store_lat, store_lon, current_location["latitude"], current_location["longitude"])
        if source_mode == "Unassigned stores only":
            reason = "Unassigned store"
        elif source_mode in ("Pull from selected technician", "Pull from selected technicians"):
            reason = "Pulled from selected technician"
        elif current_employee_id in overloaded_ids:
            reason = "Current technician overloaded"
        else:
            reason = "Closest to target technician"
        review_flag = ""
        if current_employee_id and current_distance is None:
            review_flag = "Current technician missing location"
        elif distance_limit is not None and distance_to_target > float(distance_limit) * 0.85:
            review_flag = "Near distance limit"
        rows.append(
            {
                "include": True,
                "store_id": int(store["id"]),
                "store_number": store.get("store_number"),
                "address": store.get("address"),
                "city": store.get("city"),
                "state": store.get("state"),
                "latitude": store_lat,
                "longitude": store_lon,
                "current_employee_id": current_employee_id,
                "current_technician": store.get(person_column) or "Unassigned",
                "proposed_employee_id": target_employee_id,
                "proposed_technician": target_name,
                "distance_from_target_home": round(distance_to_target, 1),
                "distance_from_current_home": round(current_distance, 1) if current_distance is not None else "",
                "distance_improvement": round(current_distance - distance_to_target, 1) if current_distance is not None else "",
                "reason": f"{reason} from {target_source}",
                "review_flag": review_flag,
            }
        )
    preview = pd.DataFrame(rows)
    if preview.empty:
        return preview, "No suggested stores matched the distance and source settings."
    source_take_limits = {}
    if not balance_source_counts:
        source_take_limits = {}
    elif source_mode in ("Pull from selected technician", "Pull from selected technicians") and selected_source_ids:
        combined_count = active_counts.get(target_employee_id, 0) + sum(active_counts.get(employee_id, 0) for employee_id in selected_source_ids)
        source_floor = int(ceil(combined_count / (len(selected_source_ids) + 1))) if combined_count else 0
        for employee_id in selected_source_ids:
            source_take_limits[employee_id] = max(active_counts.get(employee_id, 0) - source_floor, 0)
    elif source_mode in ("All stores", "Pull from overloaded technicians"):
        candidate_source_ids = {
            int(value)
            for value in preview["current_employee_id"].dropna().tolist()
            if str(value).strip() and int(value) != target_employee_id
        }
        local_total = active_counts.get(target_employee_id, 0) + sum(active_counts.get(employee_id, 0) for employee_id in candidate_source_ids)
        local_fair_count = int(ceil(local_total / (len(candidate_source_ids) + 1))) if candidate_source_ids else fair_count
        for employee_id in candidate_source_ids:
            count = active_counts.get(employee_id, 0)
            if employee_id == target_employee_id:
                continue
            source_take_limits[employee_id] = max(count - local_fair_count, 0)

    if source_take_limits:
        selected_rows = []
        take_counts = {employee_id: 0 for employee_id in source_take_limits}
        ranked = preview.sort_values(["distance_from_target_home", "store_number"], na_position="last")
        for _, row in ranked.iterrows():
            if len(selected_rows) >= int(target_store_count):
                break
            current_employee_id = row.get("current_employee_id")
            if pd.isna(current_employee_id) or current_employee_id == "":
                selected_rows.append(row)
                continue
            current_employee_id = int(current_employee_id)
            take_limit = source_take_limits.get(current_employee_id)
            if take_limit is not None and take_counts[current_employee_id] >= take_limit:
                continue
            if take_limit is not None:
                take_counts[current_employee_id] += 1
            selected_rows.append(row)
        preview = pd.DataFrame(selected_rows)
    else:
        preview = preview.sort_values(["distance_from_target_home", "store_number"], na_position="last").head(int(target_store_count))
    if preview.empty:
        return preview, "No balanced suggestions were available without dropping a source technician below a fair store count. Try All stores, raise the target count, or adjust manually on the preview map."
    return preview.reset_index(drop=True), ""


def multi_technician_rebalance_preview(
    stores_df,
    tech_summary,
    employee_field,
    person_column,
    source_mode,
    source_employee_id=None,
    source_employee_ids=None,
    target_store_count=20,
    distance_limit=None,
    target_employee_ids=None,
    *, locate,
):
    if stores_df.empty:
        return pd.DataFrame(), "No active stores are loaded."
    if tech_summary.empty:
        return pd.DataFrame(), "No active technicians are available."

    df = stores_df.dropna(subset=["latitude", "longitude"]).copy()
    if df.empty:
        return pd.DataFrame(), "No stores with coordinates are available for auto-suggest."

    active_counts = {int(emp_id): int(count or 0) for emp_id, count in tech_summary.set_index("employee_id")["assigned_stores"].fillna(0).to_dict().items()}
    avg_count = sum(active_counts.values()) / len(active_counts) if active_counts else 0
    fair_count = int(ceil(avg_count)) if avg_count else 0
    overloaded_ids = {emp_id for emp_id, count in active_counts.items() if count > fair_count}

    selected_source_ids = {int(value) for value in (source_employee_ids or [])}
    if source_employee_id:
        selected_source_ids.add(int(source_employee_id))

    if source_mode == "Unassigned stores only":
        df = df[df[employee_field].isna()]
    elif source_mode in ("Pull from selected technician", "Pull from selected technicians") and selected_source_ids:
        df = df[df[employee_field].isin(selected_source_ids)]
    elif source_mode == "Pull from overloaded technicians":
        df = df[df[employee_field].isin(overloaded_ids)]
    elif source_mode == "All stores":
        df = df[df[employee_field].notna()]

    if df.empty:
        return pd.DataFrame(), "No stores matched the selected source."

    locations = technician_location_map(tech_summary, locate)
    if target_employee_ids:
        selected_target_ids = {int(value) for value in target_employee_ids}
        target_ids = [
            int(row["employee_id"])
            for _, row in tech_summary.iterrows()
            if int(row["employee_id"]) in selected_target_ids and int(row["employee_id"]) in locations
        ]
    else:
        target_ids = [
            int(row["employee_id"])
            for _, row in tech_summary.iterrows()
            if int(row["employee_id"]) in locations and active_counts.get(int(row["employee_id"]), 0) < fair_count
        ]
    if not target_ids:
        return pd.DataFrame(), "No selected receiving technicians have usable home/base locations. Add locations or select different technicians."

    selected_total = sum(active_counts.get(employee_id, 0) for employee_id in target_ids)
    source_total = 0
    if source_mode in ("Pull from selected technician", "Pull from selected technicians") and selected_source_ids:
        source_total = sum(active_counts.get(employee_id, 0) for employee_id in selected_source_ids)
    elif source_mode in ("All stores", "Pull from overloaded technicians"):
        source_ids_for_target = {int(value) for value in df[employee_field].dropna().tolist() if int(value) not in target_ids}
        source_total = sum(active_counts.get(employee_id, 0) for employee_id in source_ids_for_target)
    local_fair_count = int(ceil((selected_total + source_total) / max(len(target_ids) + (1 if source_total else 0), 1))) if target_ids else fair_count
    target_capacity = {employee_id: max(local_fair_count - active_counts.get(employee_id, 0), 1) for employee_id in target_ids}
    if source_mode in ("Pull from selected technician", "Pull from selected technicians") and selected_source_ids:
        source_take_limits = {employee_id: max(active_counts.get(employee_id, 0) - fair_count, 0) for employee_id in selected_source_ids}
    elif source_mode in ("All stores", "Pull from overloaded technicians"):
        source_ids = {int(value) for value in df[employee_field].dropna().tolist() if int(value) not in target_ids}
        source_take_limits = {employee_id: max(active_counts.get(employee_id, 0) - fair_count, 0) for employee_id in source_ids}
    else:
        source_take_limits = {}

    target_names = tech_summary.set_index("employee_id")["technician"].to_dict()
    rows = []
    for _, store in df.iterrows():
        current_employee_id = None
        if pd.notna(store.get(employee_field)):
            try:
                current_employee_id = int(store[employee_field])
            except Exception:
                current_employee_id = None
        store_lat = float(store["latitude"])
        store_lon = float(store["longitude"])
        candidates = []
        for target_id in target_ids:
            if current_employee_id == target_id:
                continue
            target_location = locations[target_id]
            distance_to_target = haversine_miles(store_lat, store_lon, target_location["latitude"], target_location["longitude"])
            if distance_limit is not None and distance_to_target > float(distance_limit):
                continue
            candidates.append((distance_to_target, target_id))
        if not candidates:
            continue
        candidates.sort(key=lambda item: item[0])
        best_distance, best_target_id = candidates[0]
        current_distance = None
        if current_employee_id in locations:
            current_location = locations[current_employee_id]
            current_distance = haversine_miles(store_lat, store_lon, current_location["latitude"], current_location["longitude"])
        review_flag = ""
        if current_employee_id and current_distance is None:
            review_flag = "Current technician missing location"
        elif distance_limit is not None and best_distance > float(distance_limit) * 0.85:
            review_flag = "Near distance limit"
        rows.append(
            {
                "include": True,
                "store_id": int(store["id"]),
                "store_number": store.get("store_number"),
                "address": store.get("address"),
                "city": store.get("city"),
                "state": store.get("state"),
                "latitude": store_lat,
                "longitude": store_lon,
                "current_employee_id": current_employee_id,
                "current_technician": store.get(person_column) or "Unassigned",
                "proposed_employee_id": best_target_id,
                "proposed_technician": target_names.get(best_target_id, f"Employee {best_target_id}"),
                "distance_from_target_home": round(best_distance, 1),
                "distance_from_current_home": round(current_distance, 1) if current_distance is not None else "",
                "distance_improvement": round(current_distance - best_distance, 1) if current_distance is not None else "",
                "reason": "Spread across nearby underloaded technicians",
                "review_flag": review_flag,
            }
        )

    preview = pd.DataFrame(rows)
    if preview.empty:
        return preview, "No multi-technician suggestions matched the distance and source settings."

    selected_rows = []
    take_counts = {employee_id: 0 for employee_id in source_take_limits}
    add_counts = {employee_id: 0 for employee_id in target_capacity}
    ranked = preview.sort_values(["distance_from_target_home", "store_number"], na_position="last")
    for _, row in ranked.iterrows():
        if len(selected_rows) >= int(target_store_count):
            break
        target_id = int(row["proposed_employee_id"])
        if add_counts.get(target_id, 0) >= target_capacity.get(target_id, 0):
            continue
        current_employee_id = row.get("current_employee_id")
        if pd.notna(current_employee_id) and current_employee_id != "":
            current_employee_id = int(current_employee_id)
            take_limit = source_take_limits.get(current_employee_id)
            if take_limit is not None and take_counts[current_employee_id] >= take_limit:
                continue
            if take_limit is not None:
                take_counts[current_employee_id] += 1
        add_counts[target_id] += 1
        selected_rows.append(row)

    preview = pd.DataFrame(selected_rows)
    if preview.empty:
        return preview, "No balanced multi-technician suggestions were available without dropping source technicians below the fair count."
    return preview.reset_index(drop=True), ""


def set_drawn_stores_rebalance_target(preview_df, stores_df, tech_summary, employee_field, person_column, drawn_ids, target_employee_id=None, reason="Set from preview map drawing", *, locate):
    if preview_df.empty or stores_df.empty or not drawn_ids:
        return preview_df
    updated = preview_df.copy()
    # Manual moves can replace a numeric distance with a missing location or vice versa.
    for field in ("distance_from_target_home", "distance_from_current_home", "distance_improvement", "current_employee_id"):
        if field in updated:
            updated[field] = updated[field].astype(object)
    updated["store_id"] = pd.to_numeric(updated["store_id"], errors="coerce").astype("Int64")
    if target_employee_id is None:
        updated["include"] = updated.apply(lambda row: False if int(row["store_id"]) in drawn_ids else bool(row["include"]), axis=1)
        updated["reason"] = updated.apply(lambda row: "Kept with current technician from preview map" if int(row["store_id"]) in drawn_ids else row.get("reason", ""), axis=1)
        return updated

    target_employee_id = int(target_employee_id)
    target_rows = tech_summary[tech_summary["employee_id"] == target_employee_id]
    if target_rows.empty:
        return updated
    target = target_rows.iloc[0]
    target_name = str(target["technician"])
    target_start = locate(target)
    target_lat = target_start[0] if target_start else None
    target_lon = target_start[1] if target_start else None
    locations = technician_location_map(tech_summary, locate)
    store_rows = stores_df[stores_df["id"].isin(drawn_ids)].dropna(subset=["latitude", "longitude"]).copy()
    rows_by_store_id = {int(row["store_id"]): index for index, row in updated.iterrows() if pd.notna(row.get("store_id"))}

    for _, store in store_rows.iterrows():
        current_employee_id = None
        if pd.notna(store.get(employee_field)):
            try:
                current_employee_id = int(store[employee_field])
            except Exception:
                current_employee_id = None
        store_id = int(store["id"])
        if current_employee_id == target_employee_id:
            if store_id in rows_by_store_id:
                updated.loc[rows_by_store_id[store_id], "include"] = False
                updated.loc[rows_by_store_id[store_id], "reason"] = "Already assigned to selected technician"
            continue
        store_lat = float(store["latitude"])
        store_lon = float(store["longitude"])
        target_distance = haversine_miles(store_lat, store_lon, target_lat, target_lon) if target_lat is not None and target_lon is not None else None
        current_distance = None
        if current_employee_id in locations:
            current_location = locations[current_employee_id]
            current_distance = haversine_miles(store_lat, store_lon, current_location["latitude"], current_location["longitude"])
        row_values = {
            "include": True,
            "store_id": store_id,
            "store_number": store.get("store_number"),
            "address": store.get("address"),
            "city": store.get("city"),
            "state": store.get("state"),
            "latitude": store_lat,
            "longitude": store_lon,
            "current_employee_id": current_employee_id,
            "current_technician": store.get(person_column) or "Unassigned",
            "proposed_employee_id": target_employee_id,
            "proposed_technician": target_name,
            "distance_from_target_home": round(target_distance, 1) if target_distance is not None else "",
            "distance_from_current_home": round(current_distance, 1) if current_distance is not None else "",
            "distance_improvement": round(current_distance - target_distance, 1) if current_distance is not None and target_distance is not None else "",
            "reason": reason,
            "review_flag": "",
        }
        if store_id in rows_by_store_id:
            for column, value in row_values.items():
                updated.loc[rows_by_store_id[store_id], column] = value
        else:
            updated = pd.concat([updated, pd.DataFrame([row_values])], ignore_index=True)
            rows_by_store_id[store_id] = len(updated) - 1
    return updated


def rebalance_impact_summary(tech_summary, preview):
    if tech_summary.empty or preview.empty:
        return pd.DataFrame()
    selected = preview[preview["include"] == True].copy()
    counts = tech_summary.set_index("employee_id")["assigned_stores"].fillna(0).astype(int).to_dict()
    names = tech_summary.set_index("employee_id")["technician"].to_dict()
    touched_ids = set()
    for _, row in selected.iterrows():
        target_id = int(row["proposed_employee_id"])
        touched_ids.add(target_id)
        counts[target_id] = counts.get(target_id, 0) + 1
        if pd.notna(row.get("current_employee_id")) and row.get("current_employee_id") != "":
            current_id = int(row["current_employee_id"])
            touched_ids.add(current_id)
            counts[current_id] = max(counts.get(current_id, 0) - 1, 0)
    rows = []
    original_counts = tech_summary.set_index("employee_id")["assigned_stores"].fillna(0).astype(int).to_dict()
    for employee_id in sorted(touched_ids, key=lambda value: str(names.get(value, value)).lower()):
        rows.append(
            {
                "Technician": names.get(employee_id, f"Employee {employee_id}"),
                "Before Stores": int(original_counts.get(employee_id, 0)),
                "After Stores": int(counts.get(employee_id, 0)),
                "Change": int(counts.get(employee_id, 0)) - int(original_counts.get(employee_id, 0)),
            }
        )
    return pd.DataFrame(rows)
