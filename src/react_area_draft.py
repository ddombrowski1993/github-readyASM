"""Reviewed team drawings for the workspace map. No writes until the draft matches."""
import json
from functools import partial
from hashlib import sha256
from math import asin, atan2, cos, degrees, pi, radians, sin
from uuid import uuid4

import pandas as pd

from src.brand_schedule import adjusted_drawing_bounds, stores_within_adjusted_bounds
from src.maps import stable_color, stores_within_drawings
from src.models import AuditLog, Employee, MapArea
from src.pmt_schedule_reader import read_query
from src.react_territories import TerritoryConflict, polygon_geometry, track_map_changes, workspace_geocoder
from src.territory_assignments import GROUPS, apply_pmt_assignment_change, employee_role_matches
from src.territory_auto_assign import limit_area_draft_candidates, team_anchor_center


def shape(points, radius):
    if radius is None:
        geometry = polygon_geometry(points)
        return {"geometry": geometry}, geometry
    if (type(radius) not in (int, float) or not 0 < radius <= 20016000 or not isinstance(points, list)
            or len(points) != 1 or not isinstance(points[0], list) or len(points[0]) != 2
            or any(type(v) not in (int, float) or not abs(v) <= bound for v, bound in zip(points[0], (180, 90)))):
        raise ValueError("Draw a valid circle.")
    # Membership uses the original radius test. Persist a visible outline for both map renderers.
    lon, lat = map(radians, points[0])
    distance = radius / (3958.8 * 1609.344)
    ring = []
    for i in range(96):
        bearing = i * pi / 48
        y = asin(sin(lat)*cos(distance) + cos(lat)*sin(distance)*cos(bearing))
        x = lon + atan2(sin(bearing)*sin(distance)*cos(lat), cos(distance)-sin(lat)*sin(y))
        ring.append([degrees(x), degrees(y)])
    return ({"geometry": {"type": "Point", "coordinates": points[0]}, "properties": {"radius": radius}},
            {"type": "Polygon", "coordinates": [ring + ring[:1]]})


def candidates(session, data, team, stores, field):
    drawing, geometry = shape(data.get("points"), data.get("radius"))
    stretch, count = data.get("stretch", [0]*4), data.get("count")
    if not isinstance(stretch, list) or len(stretch) != 4 or any(
            type(n) not in (int, float) or not 0 <= n <= 250 for n in stretch):
        raise ValueError("Stretch each side by 0 to 250 miles.")
    if count is not None and (type(count) is not int or count < 1):
        raise ValueError("Choose a positive whole number of stores.")
    mapped = {s.id: s for s in stores if s.latitude is not None and s.longitude is not None
              and abs(s.latitude) <= 90 and abs(s.longitude) <= 180}
    visible, extras = data.get("visible"), data.get("extras", [])
    for ids in (visible, extras):
        if not isinstance(ids, list) or any(type(i) is not int or i not in mapped for i in ids):
            raise TerritoryConflict("Mapped stores changed. Reload the map.")
    if not visible or set(extras) - set(visible):
        raise ValueError("Use stores in the current map view.")
    versions = data.get("versions")
    if not isinstance(versions, list) or len(versions) != len(visible) or any(
            not mapped[i].updated_at or mapped[i].updated_at.isoformat() != version
            for i, version in zip(visible, versions)):
        raise TerritoryConflict("A visible store changed. Refresh the map before reviewing this drawing.")
    frame = pd.DataFrame([dict(id=s.id, store_number=s.store_number, city=s.city, state=s.state,
                               latitude=s.latitude, longitude=s.longitude) for s in mapped.values()])
    pool = frame[frame.id.isin(visible)]
    inside = set(stores_within_drawings(pool, [drawing]).id)
    drawn = inside.copy()
    bounds = None
    if any(stretch):
        bounds = adjusted_drawing_bounds([drawing], *stretch)
        drawn.update(stores_within_adjusted_bounds(pool, [drawing], *stretch).id)
    reasons = {}
    for key in drawn.union(extras):
        store = mapped[key]
        if (store.service_type or "Standard").strip() != "Standard":
            reasons[key] = "Not serviced"
        elif data.get("move") is not True and getattr(store, field) not in (None, team.id):
            reasons[key] = "Moving disabled"
        else:
            reasons[key] = "Outside target"
    eligible = pool[pool.id.isin([i for i, reason in reasons.items() if reason == "Outside target"])]
    if count is not None:
        center, geocode = workspace_geocoder(session, partial(read_query, session=session))

        def locate(city, state):
            point = geocode("", city, state, "")
            return (point["latitude"], point["longitude"]) if point else None

        teams = pd.DataFrame([dict(id=team.id, team_name=team.team_name, city=team.city, state=team.state)])
        eligible = limit_area_draft_candidates(
            eligible, count, team.id, teams, frame, drawn, extras,
            resolve=partial(team_anchor_center, app_city_center_for=center, city_state_anchor=locate))
    ids = sorted(eligible.id.tolist())
    extra_ids = set(extras)
    for key in ids:
        reasons[key] = "Extra" if key in extra_ids else "Included"
    return dict(ids=ids, reasons=reasons, added=len(drawn-inside), bounds=bounds, geometry=geometry)


def review(session, data, actor, group, teams, stores, areas, versions, save):
    team_id = data.get("team")
    team = next((t for t in teams if t.id == team_id), None)
    if type(team_id) is not int or not team:
        raise ValueError("Choose an active team in this service.")
    matches = [a for a in areas if a.team_id == team_id]
    if len(matches) > 1:
        raise ValueError("Resolve duplicate team boundaries first.")
    area = matches[0] if matches else None
    config = GROUPS[group]
    field = config["team_field"]
    erase = data["action"] == "erase-outline"
    if erase and not area:
        raise ValueError("This team has no saved territory.")
    owner = area.employee_id if area and group != "Brand Enhancement" and not erase else None
    person = session.get(Employee, owner) if owner else None
    if owner and (not person or not person.active or not employee_role_matches(person.role, group)):
        raise ValueError("Review the technician assigned to this territory.")
    result = (dict(ids=[], reasons={}, geometry={"type": "Polygon", "coordinates": [[]]})
              if erase else candidates(session, data, team, stores, field))
    result.update(team=team.team_name, technician=person.full_name if person else None, replaces=bool(area))
    payload = {k:v for k,v in data.items() if k not in ("apply", "signature", "confirm")}
    digest = sha256(json.dumps([versions, payload, result], sort_keys=True).encode()).hexdigest()
    if not save:
        return dict(result, signature=digest)
    if digest != data.get("signature"):
        raise TerritoryConflict("The draft changed. Preview again before saving.")
    ids = set(result["ids"])
    if not erase and not ids:
        raise ValueError("Include at least one eligible store.")
    track_map_changes(session, f"{group} team boundary and assignments")
    if not erase:
        batch = uuid4().hex
        touched = {team_id}
        for store in stores:
            if store.id not in ids:
                continue
            touched.add(getattr(store, field))
            if group == "PMT":
                apply_pmt_assignment_change(store, owner, team_id, "PMT Map", "Reassigned", batch, actor=actor)
            else:
                setattr(store, field, team_id)
                if owner:
                    setattr(store, config["employee_field"], owner)
        if not area:
            area = MapArea(team_id=team_id, area_type=group, area_name=team.team_name, active=True,
                           assignment_type=config["default_assignment"], color=stable_color(team.team_name))
            session.add(area)
            areas.append(area)
        members = {key: [] for key in touched if key is not None}
        for store in stores:
            key = getattr(store, field)
            if key in members:
                members[key].append(store.id)
        for boundary in areas:
            if boundary.team_id in members:
                boundary.assigned_store_ids = json.dumps(members[boundary.team_id])
    area.geometry_json = json.dumps(result["geometry"])
    session.flush()
    session.add(AuditLog(action_type="Team outline cleared" if erase else "Team drawing saved",
                         table_name="map_areas", record_id=area.id,
                         description=f"{group} team {team_id}, {len(ids)} stores. Actor: {actor}"))
    return {"saved": len(ids)}
