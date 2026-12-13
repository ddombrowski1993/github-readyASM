"""Shared nearest team city assignment for both map interfaces."""
import re

import pandas as pd

from src.maps import haversine_miles
from src.territory_assignments import GROUPS

CITY_CENTER_FALLBACKS = {
    ("abilene", "TX"): (32.4487, -99.7331),
    ("amarillo", "TX"): (35.2220, -101.8313),
    ("austin", "TX"): (30.2672, -97.7431),
    ("dallas", "TX"): (32.7767, -96.7970),
    ("el paso", "TX"): (31.7619, -106.4850),
    ("fort worth", "TX"): (32.7555, -97.3308),
    ("houston", "TX"): (29.7604, -95.3698),
    ("killeen", "TX"): (31.1171, -97.7278),
    ("lubbock", "TX"): (33.5779, -101.8552),
    ("midland", "TX"): (31.9973, -102.0779),
    ("odessa", "TX"): (31.8457, -102.3676),
    ("san antonio", "TX"): (29.4252, -98.4946),
    ("waco", "TX"): (31.5493, -97.1467),
}


def clean_team_place_text(value):
    text = str(value or "").strip()
    text = text.replace("/", " ")
    text = re.sub(r"\b(BET|Team|Area|Brand|Enhancement|PMT|Calibration)\b", " ", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip(" ,-")


def explicit_team_place(team):
    city = clean_team_place_text(team.get("city"))
    state = str(team.get("state") or "").strip().upper()
    return city, state


def limit_area_assignment_candidates(candidates, target_count, selected_target_team, group_teams, anchor_source, *, resolve):
    if candidates is None or candidates.empty:
        return candidates
    limited = candidates.copy()
    if selected_target_team and group_teams is not None and not group_teams.empty:
        team_row = group_teams[group_teams["id"].astype(int) == int(selected_target_team)]
        if not team_row.empty:
            center, issue = resolve(team_row.iloc[0], anchor_source)
            if center:
                limited["_target_distance"] = limited.apply(
                    lambda row: haversine_miles(float(center[0]), float(center[1]), float(row["latitude"]), float(row["longitude"]))
                    if pd.notna(row.get("latitude")) and pd.notna(row.get("longitude"))
                    else 999999,
                    axis=1,
                )
                limited = limited.sort_values(["_target_distance", "store_number"], na_position="last")
            else:
                limited = limited.sort_values("store_number", na_position="last")
        else:
            limited = limited.sort_values("store_number", na_position="last")
    else:
        limited = limited.sort_values("store_number", na_position="last")
    return limited.head(int(target_count)).drop(columns=["_target_distance"], errors="ignore")


def limit_area_draft_candidates(candidates, target_count, team_id, teams, stores, drawn_ids, extra_ids, *, resolve):
    drawn = candidates[candidates["id"].isin(drawn_ids)]
    limited = limit_area_assignment_candidates(drawn, target_count, team_id, teams, stores, resolve=resolve)
    extras = candidates[candidates["id"].isin(extra_ids)]
    return pd.concat([limited, extras], ignore_index=True).drop_duplicates(subset=["id"])


def team_anchor_center(team, stores_df, *, app_city_center_for, city_state_anchor):
    city, state = explicit_team_place(team)
    if not city or not state:
        return None, "Add both Area city and 2-letter State."
    city_key = city.lower()
    anchor_center = app_city_center_for(city, state)
    if anchor_center:
        return anchor_center, ""
    if (city_key, state) in CITY_CENTER_FALLBACKS:
        return CITY_CENTER_FALLBACKS[(city_key, state)], ""
    if stores_df is not None and not stores_df.empty and {"city", "state", "latitude", "longitude"}.issubset(stores_df.columns):
        mapped = stores_df.dropna(subset=["latitude", "longitude"]).copy()
        if not mapped.empty:
            city_values = mapped["city"].fillna("").astype(str).str.strip().str.lower()
            state_values = mapped["state"].fillna("").astype(str).str.strip().str.upper()
            matches = mapped[(city_values == city_key) & (state_values == state)]
            if not matches.empty:
                return (float(matches["latitude"].mean()), float(matches["longitude"].mean())), ""
    try:
        geocoded = city_state_anchor(city, state)
    except Exception:
        geocoded = None
    if geocoded:
        return geocoded, ""
    return None, f"Could not locate {city}, {state}. Check spelling, use a nearby major city, or use a 2-letter state code."


def auto_assign(stores_df, selected_teams_df, group, *, team_anchor_center):
    config = GROUPS.get(group)
    if not config or stores_df.empty or selected_teams_df.empty:
        return pd.DataFrame()
    assignable = stores_df.dropna(subset=["latitude", "longitude"]).copy()

    team_centers = []
    for _, team in selected_teams_df.iterrows():
        profile_center, issue = team_anchor_center(team, stores_df)
        if issue:
            return pd.DataFrame()
        lat, lon = profile_center
        team_centers.append({"team_id": int(team["id"]), "team_name": team["team_name"], "lat": lat, "lon": lon, "count": 0})

    assignments = {}
    nearest_cache = {}
    for _, store in assignable.iterrows():
        distances = []
        for team in team_centers:
            distance = haversine_miles(float(store["latitude"]), float(store["longitude"]), team["lat"], team["lon"])
            distances.append((distance, team))
        distances = sorted(distances, key=lambda item: item[0])
        nearest_cache[int(store["id"])] = distances

    for store in assignable.to_dict("records"):
        distances = nearest_cache[int(store["id"])]
        chosen = distances[0][1]
        chosen["count"] += 1
        assignments[int(store["id"])] = {
            "team": chosen,
            "reason": "Nearest team city/state anchor",
            "locked": False,
        }

    rows = []
    for _, store in assignable.iterrows():
        assignment = assignments[int(store["id"])]
        row = store.to_dict()
        row["proposed_team_id"] = assignment["team"]["team_id"]
        row["proposed_team_name"] = assignment["team"]["team_name"]
        row["assignment_reason"] = assignment["reason"]
        rows.append(row)
    return pd.DataFrame(rows)
