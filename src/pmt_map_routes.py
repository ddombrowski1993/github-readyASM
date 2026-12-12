"""PMT route ordering from a geographic line in either interface."""
import math

import pandas as pd

from src.pmt_schedule_reader import month_label
from src.pmt_schedule_writes import scalar_int
from src.scheduler import haversine_miles


def drawn_route_coordinates(drawings):
    if not drawings:
        return []
    for drawing in drawings:
        geometry = drawing.get("geometry", {}) if isinstance(drawing, dict) else {}
        if geometry.get("type") != "LineString":
            continue
        coords = geometry.get("coordinates", [])
        route_coords = []
        for coord in coords:
            if isinstance(coord, (list, tuple)) and len(coord) >= 2:
                lon, lat = coord[0], coord[1]
                route_coords.append((float(lat), float(lon)))
        if len(route_coords) >= 2:
            return route_coords
    return []


def route_line_position(lat, lon, route_coords):
    if len(route_coords) < 2:
        return None, None
    ref_lat = float(route_coords[0][0])
    miles_per_lat = 69.0
    miles_per_lon = max(0.1, 69.0 * math.cos(math.radians(ref_lat)))
    px = float(lon) * miles_per_lon
    py = float(lat) * miles_per_lat
    cumulative = 0.0
    best_position = None
    best_distance = None
    for index in range(len(route_coords) - 1):
        lat1, lon1 = route_coords[index]
        lat2, lon2 = route_coords[index + 1]
        x1 = float(lon1) * miles_per_lon
        y1 = float(lat1) * miles_per_lat
        x2 = float(lon2) * miles_per_lon
        y2 = float(lat2) * miles_per_lat
        dx = x2 - x1
        dy = y2 - y1
        segment_length_sq = dx * dx + dy * dy
        segment_length = segment_length_sq ** 0.5
        if segment_length_sq == 0:
            distance = ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
            position = cumulative
        else:
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / segment_length_sq))
            closest_x = x1 + t * dx
            closest_y = y1 + t * dy
            distance = ((px - closest_x) ** 2 + (py - closest_y) ** 2) ** 0.5
            position = cumulative + (t * segment_length)
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_position = position
        cumulative += segment_length
    return best_position, best_distance


def build_route_from_drawn_line(route_pool, drawings, route_date, route_month, selected_tech_name, max_distance_miles=8.0, match_vertices_only=False):
    route_coords = drawn_route_coordinates(drawings)
    if not route_coords or route_pool.empty:
        return pd.DataFrame(), []
    ordered_rows = []
    skipped_rows = []
    mapped_pool = route_pool.copy()
    mapped_pool["latitude"] = pd.to_numeric(mapped_pool.get("latitude"), errors="coerce")
    mapped_pool["longitude"] = pd.to_numeric(mapped_pool.get("longitude"), errors="coerce")
    mapped_pool = mapped_pool.dropna(subset=["latitude", "longitude"])
    if match_vertices_only:
        used_store_ids = set()
        for route_index, (lat, lon) in enumerate(route_coords):
            nearest_index = None
            nearest_distance = None
            for row_index, row in mapped_pool.iterrows():
                store_id = scalar_int(row.get("store_id"), 0)
                if not store_id or store_id in used_store_ids:
                    continue
                distance = haversine_miles(float(lat), float(lon), float(row["latitude"]), float(row["longitude"]))
                if nearest_distance is None or distance < nearest_distance:
                    nearest_index = row_index
                    nearest_distance = distance
            if nearest_index is None or nearest_distance is None or float(nearest_distance) > float(max_distance_miles):
                skipped_rows.append({"route_point": route_index + 1, "latitude": lat, "longitude": lon, "distance": nearest_distance})
                continue
            row = mapped_pool.loc[nearest_index]
            used_store_ids.add(scalar_int(row.get("store_id"), 0))
            route_row = row.to_dict()
            route_row["_route_position"] = route_index
            route_row["_line_distance_miles"] = round(float(nearest_distance), 2)
            ordered_rows.append(route_row)
    else:
        for _, row in mapped_pool.iterrows():
            position, distance = route_line_position(float(row["latitude"]), float(row["longitude"]), route_coords)
            if position is None or distance is None or float(distance) > float(max_distance_miles):
                skipped_rows.append(row.to_dict())
                continue
            route_row = row.to_dict()
            route_row["_route_position"] = position
            route_row["_line_distance_miles"] = round(float(distance), 2)
            ordered_rows.append(route_row)
    if not ordered_rows:
        return pd.DataFrame(), skipped_rows
    route_df = pd.DataFrame(ordered_rows).sort_values(["_route_position", "store_number"]).reset_index(drop=True)
    route_df["Proposed Stop"] = range(1, len(route_df) + 1)
    route_df["Route Order"] = range(1, len(route_df) + 1)
    route_df["Proposed Date"] = route_date
    route_df["Proposed Month"] = month_label(route_month)
    route_df["technician"] = selected_tech_name
    route_df["Manual or Auto-Filled"] = "Drawn route line"
    return route_df, skipped_rows
