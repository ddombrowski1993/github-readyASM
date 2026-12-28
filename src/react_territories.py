"""Workspace-local territory edits, assignment review, and audit history."""
from functools import lru_cache, partial
from hashlib import sha256
import json
from math import isfinite
import re
from uuid import uuid4

import pandas as pd
from sqlalchemy import inspect, select, text

from src.manager_rollup import unmappable_stores
from src.exports import excel_bytes
from src.geo_coverage import geographic_coverage_summary
from src.pmt_schedule_reader import read_query
from src import territory_rebalance, territory_reports
from src.city_anchors import city_center_for, normalize_city, normalize_state
from src.geocoding import geocode_address, local_coordinate_estimate
from src.react_workflows import json_records
from src.models import AuditLog, CustomCityAnchor, Employee, MapArea, Store, Team
from src.territory_assignments import (
    GROUPS, apply_pmt_assignment_change, employee_role_matches, ensure_technician_team,
)

LAYERS = {"pmt": "PMT", "bet": "Brand Enhancement", "calibration": "Calibration"}


class TerritoryConflict(ValueError):
    pass


def options(session):
    teams = session.scalars(select(Team).where(Team.active.is_(True),
                                              Team.team_type.in_(("Brand Enhancement", "Other")))).all()
    employees = session.scalars(select(Employee).where(Employee.active.is_(True))).all()
    result = {
        key: [{"id": employee.id, "name": employee.full_name} for employee in employees
              if employee_role_matches(employee.role, group)]
        for key, group in LAYERS.items() if key != "bet"
    }
    result["bet"] = [{"id": team.id, "name": team.team_name} for team in teams]
    return {key: sorted(items, key=lambda item: item["name"].casefold()) for key, items in result.items()}


def track_map_changes(session, label):
    from src.react_undo import track_schedule_changes

    track_schedule_changes(session, label, territory=True)


def check_technician_team(team, group):
    # Other is an eligible BET team type. A name match alone must never
    # convert it into a technician team or reactivate an inactive record.
    if team and (team.team_type != group or not team.active):
        raise ValueError(f"Review the inactive or different service team named {team.team_name} before assigning {group} stores.")


def assignment_changes(session, data, actor, *, save, snapshot=True, batch=None, change_source=None,
                       restored_links=None):
    layer, target, stores = data.get("layer"), data.get("target"), data.get("stores")
    if not isinstance(layer, str) or layer not in LAYERS or (target is not None and (type(target) is not int or target <= 0)):
        raise ValueError("Select a valid assignment layer and recipient.")
    if (not isinstance(stores, list) or not stores
            or any(not isinstance(item, dict) or type(item.get("id")) is not int
                   or not isinstance(item.get("version"), str) for item in stores)
            or len({item["id"] for item in stores}) != len(stores)):
        raise ValueError("Select distinct stores with current versions.")
    if save and data.get("confirm") is not True:
        raise ValueError("Confirm the proposed assignment changes before saving.")
    group = LAYERS[layer]
    team_field, employee_field = (GROUPS[group][name] for name in ("team_field", "employee_field"))
    recipient_model = Team if layer == "bet" else Employee
    recipient = None
    if target is not None:
        recipient_query = select(recipient_model).where(recipient_model.id == target)
        recipient = session.scalar(recipient_query.with_for_update() if save else recipient_query)
        eligible = recipient and recipient.active and (
            recipient.team_type in ("Brand Enhancement", "Other") if layer == "bet"
            else employee_role_matches(recipient.role, group)
        )
        if not eligible:
            raise ValueError("The recipient is inactive or ineligible for this assignment layer.")
    proposed = recipient.team_name if layer == "bet" and recipient else (
        recipient.full_name if recipient else "Unassigned"
    )
    versions = {item["id"]: item["version"] for item in stores}
    records = []
    identifiers = sorted(versions)
    for offset in range(0, len(identifiers), 1000):
        query = select(Store).where(Store.id.in_(identifiers[offset:offset + 1000])).order_by(Store.id)
        records.extend(session.scalars(query.with_for_update() if save else query).all())
    if len(records) != len(stores):
        raise TerritoryConflict("Some selected stores are no longer available. Refresh before retrying.")

    # Keep the source owners in this workspace session through audit creation.
    # A weak identity map otherwise drops each owner as soon as the next store is read.
    def owners(model, field):
        ids = sorted({getattr(row, field) for row in records} - {None})
        return {row.id: row for offset in range(0, len(ids), 1000)
                for row in session.scalars(select(model).where(model.id.in_(ids[offset:offset + 1000])))}

    teams = owners(Team, team_field)
    employees = owners(Employee, employee_field) if layer != "bet" else {}
    changes = []
    for store in records:
        if not store.active or (store.service_type or "Standard").strip() != "Standard":
            raise ValueError("Only active field-service stores can be reassigned.")
        if not store.updated_at or store.updated_at.isoformat() != versions[store.id]:
            raise TerritoryConflict("A selected store changed. Refresh the map and review again.")
        previous = getattr(store, team_field if layer == "bet" else employee_field)
        if previous == target and (target is not None or (getattr(store, team_field) is None
                                                           and getattr(store, employee_field) is None)):
            continue
        source = (teams if layer == "bet" else employees).get(previous)
        previous_team = teams.get(getattr(store, team_field))
        current = (source.team_name if layer == "bet" and source else source.full_name if source
                   else previous_team.team_name if previous_team else "Unassigned")
        changes.append((store, current))
    if changes and recipient and layer != "bet" and restored_links is None:
        matching = select(Team).where(Team.team_name == recipient.full_name)
        check_technician_team(session.scalar(matching.with_for_update() if save else matching), group)
    if save and changes:
        assignee_field = team_field if layer == "bet" else employee_field
        affected = {getattr(store, assignee_field) for store, _ in changes} | {target}
        area_owner = MapArea.team_id if layer == "bet" else MapArea.employee_id
        saved_areas = session.scalars(select(MapArea).where(
            MapArea.area_type == group, MapArea.active.is_(True), area_owner.in_(affected - {None})
        ).order_by(MapArea.id).with_for_update()).all()
        if snapshot:
            track_map_changes(session, f"{group} map assignment")
        # Only rollback supplies these validated links, from locked publication history.
        # Never create a team just to replace it with the original link.
        team = None
        if layer != "bet" and restored_links is None:
            team = ensure_technician_team(session, recipient, group)
        batch = batch or uuid4().hex
        for store, current in changes:
            link = restored_links[store.id] if restored_links is not None else (team.id if team else None)
            team_id = target if layer == "bet" else link
            if layer == "pmt":
                apply_pmt_assignment_change(store, target, team_id, change_source or "React Map Assignment Editor",
                                            "Removed" if target is None else "Reassigned", batch, actor=actor)
            else:
                setattr(store, team_field, team_id)
                setattr(store, employee_field, target if layer == "calibration" else link)
            session.add(AuditLog(
                action_type=f"{group.lower()} store assignment changed", table_name="stores", record_id=store.id,
                description=f"Store {store.store_number}: {current} to {proposed} from {change_source or 'map store editor'}. Actor: {actor}",
            ))
        for area in saved_areas:
            owner = area.team_id if layer == "bet" else area.employee_id
            membership = session.scalars(select(Store.id).where(
                Store.active.is_(True), getattr(Store, assignee_field) == owner
            ).order_by(Store.id)).all()
            area.assigned_store_ids = json.dumps(list(membership))
    return [{"id": store.id, "store": store.store_number, "from": current, "to": proposed}
            for store, current in changes]


def manual_assignment(session, data, actor, *, save):
    if data.get("refresh") is not True:
        return assignment_changes(session, data, actor, save=save)
    layer = data.get("layer")
    if layer not in ("pmt", "calibration"):
        raise ValueError("Only technician layers can rebuild boundaries.")
    if save:
        if data.get("confirm") is not True:
            raise ValueError("Confirm the assignments and boundary changes.")
        session.execute(text("lock table employees, stores, teams, map_areas in share row exclusive mode"))
    changes = assignment_changes(session, data, actor, save=False)
    pending = {row["id"]: data.get("target") for row in changes}
    preview = refresh_areas(session, {"layer": layer}, actor, pending=pending)
    summary = [{key: value for key, value in row.items() if key != "geometry"} for row in preview["rows"]]
    signature = sha256(json.dumps([layer, data.get("target"), changes, preview["signature"]],
                                  sort_keys=True).encode()).hexdigest()
    if not save:
        return {"changes": changes, "areas": summary, "signature": signature}
    if not changes or data.get("signature") != signature:
        raise TerritoryConflict("Assignments or boundaries changed. Review the map again before saving.")
    track_map_changes(session, f"{LAYERS[layer]} map assignment and boundary refresh")
    saved = assignment_changes(session, data, actor, save=True, snapshot=False)
    session.flush()
    refreshed = refresh_areas(session, {"layer": layer, "apply": True, "confirm": True},
                              actor, reviewed_rebalance=True)
    return {"changes": saved, "areas": refreshed["updated"]}


def store_layers(session, data, actor, *, save):
    """Review each changed layer against one store version, then apply as one undoable change."""
    targets = data.get("targets")
    stores = data.get("stores")
    if not isinstance(targets, dict) or not targets or set(targets) - LAYERS.keys():
        raise ValueError("Select a change for at least one service.")
    if not isinstance(stores, list) or len(stores) != 1:
        raise ValueError("Choose exactly one store.")
    if save:
        if data.get("confirm") is not True:
            raise ValueError("Confirm all selected service changes before saving.")
        session.execute(text("lock table employees, stores, teams, map_areas in share row exclusive mode"))
    plans, changes, areas, signatures = {}, [], [], []
    for layer in sorted(targets):
        plan = {"layer": layer, "target": targets[layer], "stores": stores,
                "refresh": layer != "bet" and data.get("refresh") is True}
        result = manual_assignment(session, plan, actor, save=False)
        rows = result["changes"] if plan["refresh"] else result
        if not rows:
            continue
        plans[layer] = plan
        changes.append({**rows[0], "service": LAYERS[layer]})
        if plan["refresh"]:
            areas.extend({**row, "service": LAYERS[layer]} for row in result["areas"])
            signatures.append(result["signature"])
    signature = sha256(json.dumps([targets, stores, changes, signatures], sort_keys=True).encode()).hexdigest()
    if not save:
        return {"changes": changes, "areas": areas, "signature": signature}
    if not plans or data.get("signature") != signature:
        raise TerritoryConflict("Review the current service assignments and boundaries again.")
    track_map_changes(session, "Store map service assignments")
    store = session.get(Store, stores[0]["id"])
    for layer, plan in plans.items():
        # All versions were checked before writing. Earlier layers can advance updated_at.
        plan.update(confirm=True, stores=[{"id": store.id, "version": store.updated_at.isoformat()}])
        assignment_changes(session, plan, actor, save=True, snapshot=False, change_source="Store Dot Assignment Editor")
        session.flush()
        if plan["refresh"]:
            refresh_areas(session, {"layer": layer, "apply": True, "confirm": True}, actor, reviewed_rebalance=True)
            session.flush()
    return {"changes": changes}


def polygon_geometry(vertices):
    if not isinstance(vertices, list) or not 3 <= len(vertices) <= 100:
        raise ValueError("Draw a polygon with 3 to 100 points.")
    valid = all(isinstance(point, list) and len(point) == 2 and
                all(type(number) in (int, float) and isfinite(number) for number in point) and
                abs(point[0]) <= 180 and abs(point[1]) <= 90 for point in vertices)
    if not valid or len({tuple(point) for point in vertices}) != len(vertices):
        raise ValueError("The polygon has invalid or repeated coordinates.")
    area = sum(x * v - u * y for (x, y), (u, v) in zip(vertices, vertices[1:] + vertices[:1]))
    if abs(area) < 1e-12:
        raise ValueError("The polygon must enclose an area.")
    return {"type": "Polygon", "coordinates": [vertices + vertices[:1]]}


def edit_territory(session, data, identifier, actor):
    remove = data.get("remove") is True
    if remove and data.get("confirm") is not True:
        raise ValueError("Confirm removal of the saved territory.")
    area = session.scalar(select(MapArea).where(MapArea.id == identifier).with_for_update()) if identifier else None
    if identifier and (area is None or not area.active or not area.updated_at
                       or area.updated_at.isoformat() != data.get("version")):
        raise TerritoryConflict("This territory changed. Refresh the map and review again.")
    if remove and not area:
        raise ValueError("Choose a saved territory to remove.")
    if not remove:
        name = data.get("name")
        color = data.get("color")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 180 or not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("Enter a territory name and valid color.")
        geometry = polygon_geometry(data["vertices"]) if "vertices" in data else None
        if not area and (geometry is None or not isinstance(data.get("type"), str) or data["type"] not in GROUPS):
            raise ValueError("Choose a service and draw the new boundary.")
    track_map_changes(session, "Map territory edited")
    if remove:
        area.active = False
        action = "territory removed"
    else:
        action = "territory edited" if area else "territory created"
        if area is None:
            area = MapArea(area_type=data["type"], assignment_type=GROUPS[data["type"]]["default_assignment"], active=True)
            session.add(area)
        area.area_name, area.color = name.strip(), color
        if geometry is not None:
            area.geometry_json = json.dumps(geometry)
    session.flush()
    session.add(AuditLog(action_type=action, table_name="map_areas", record_id=area.id,
                         description=f"{area.area_name}. Actor: {actor}"))
    return area.id


def team_auto_assignment(session, data, actor):
    from src.maps import stable_color
    from src.territory_auto_assign import auto_assign, team_anchor_center

    layer = data.get("layer")
    if not isinstance(layer, str) or layer not in LAYERS:
        raise ValueError("Choose an assignment layer.")
    group = LAYERS[layer]
    config = GROUPS[group]
    team_field, employee_field = config["team_field"], config["employee_field"]
    save = data.get("apply") is True
    action = data.get("action", "assign")
    if action not in ("assign", "options", "anchor", "clear", "drawing", "erase-outline"):
        raise ValueError("Choose a map action.")
    if save and data.get("confirm") is not True:
        raise ValueError("Confirm the reviewed changes.")
    if action in ("drawing", "erase-outline") and save:
        session.execute(text("lock table employees, stores, teams, map_areas in share row exclusive mode"))

    def records(model, condition):
        stmt = select(model).where(condition).order_by(model.id)
        return session.scalars(stmt.with_for_update() if save else stmt).all()

    eligible = select(getattr(Store, team_field)).where(Store.active.is_(True))
    teams = records(Team, Team.active.is_(True) & ((Team.team_type == group) |
                    (Team.team_type.in_(["Other", ""]) & Team.id.in_(eligible))))
    teams.sort(key=lambda t: t.team_name)
    if action == "options":
        result = {"teams": [dict(id=t.id, name=t.team_name, city=t.city or "", state=t.state or "",
                                 version=t.updated_at.isoformat()) for t in teams]}
        if layer == "bet" and data.get("members") is True:
            from src.react_brand_areas import destinations
            result["roster"] = destinations(session, result["teams"])
        return result
    if action == "anchor":
        team = next((t for t in teams if t.id == data.get("team")), None)
        if not save or not team or type(data.get("team")) is not int or team.updated_at.isoformat() != data.get("version"):
            raise TerritoryConflict("Reload the team before updating its anchor.")
        city, state = data.get("city"), data.get("state")
        if (not isinstance(city, str) or not 0 < len(city.strip()) <= 120 or not isinstance(state, str)
                or not re.fullmatch("[a-zA-Z]{2}", state.strip())):
            raise ValueError("Enter a city and two-letter state.")
        track_map_changes(session, "Team city anchor")
        team.city, team.state = city.strip(), state.strip().upper()
        session.add(AuditLog(action_type="Team anchor updated", table_name="teams", record_id=team.id,
                             description=f"Updated {group} team anchor. Actor: {actor}"))
        return {"updated": 1}

    stores = records(Store, True if action == "clear" else Store.active.is_(True))
    areas = records(MapArea, MapArea.active.is_(True) & (MapArea.area_type == group))
    versions = [[(obj.id, str(obj.updated_at)) for obj in collection] for collection in (teams, stores, areas)]
    if action in ("drawing", "erase-outline"):
        from src.react_area_draft import review
        return review(session, data, actor, group, teams, stores, areas, versions, save)
    batch = uuid4().hex
    if action == "clear":
        affected = [s for s in stores if getattr(s, team_field) or getattr(s, employee_field)]
        signature = sha256(json.dumps([group, "clear", versions, [s.id for s in affected]]).encode()).hexdigest()
        if not save:
            return {"stores": len(affected), "areas": len(areas), "signature": signature}
        if data.get("text") != "CLEAR" or signature != data.get("signature"):
            raise TerritoryConflict("Review current counts and type CLEAR to confirm.")
        track_map_changes(session, f"Clear {group} assignments")
        for store in affected:
            if layer == "pmt":
                apply_pmt_assignment_change(store, None, None, "PMT Map", "Removed", batch, actor=actor)
            else:
                setattr(store, team_field, None)
                setattr(store, employee_field, None)
        for area in areas:
            area.active = False
        session.add(AuditLog(action_type="Assignments cleared", table_name="stores",
                             description=f"{group}: {len(affected)} stores, {len(areas)} areas. Actor: {actor}"))
        return {"updated": len(affected)}

    included = data.get("teams")
    if (not isinstance(included, list) or not included or any(type(i) is not int for i in included)
            or len(set(included)) != len(included) or not set(included).issubset(t.id for t in teams)):
        raise ValueError("Select active teams in this service.")
    active = {t.id: t for t in teams if t.id in included}
    boundaries = {}
    for area in areas:
        if area.team_id not in active:
            continue
        if area.team_id in boundaries:
            raise ValueError("Resolve duplicate areas for " + active[area.team_id].team_name)
        boundaries[area.team_id] = area
    candidates = {s.id: s for s in stores if (s.service_type or "Standard") == "Standard"}
    points = pd.DataFrame([dict(id=s.id, store_number=s.store_number, address=s.address, city=s.city, state=s.state,
                                latitude=s.latitude, longitude=s.longitude, current=getattr(s, team_field))
                           for s in candidates.values() if s.latitude is not None and s.longitude is not None
                           and abs(s.latitude) <= 90 and abs(s.longitude) <= 180
                           and (s.latitude != 0 or s.longitude != 0)])
    if points.empty:
        raise ValueError("No eligible stores with coordinates.")
    center, geocode = workspace_geocoder(session, partial(read_query, session=session))

    def locate(city, state):
        result = geocode("", city, state, "")
        return (result["latitude"], result["longitude"]) if result else None

    centers, anchors, owners = {}, [], {}
    for team in active.values():
        area = boundaries.get(team.id)
        person = session.get(Employee, area.employee_id) if layer != "bet" and area and area.employee_id else None
        if person and (not person.active or not employee_role_matches(person.role, group)):
            raise ValueError("Review the technician for " + team.team_name)
        owners[team.id] = person.id if person else None
        row = dict(id=team.id, team_name=team.team_name, city=team.city or "", state=team.state or "",
                   technician=person.full_name if person else None,
                   color=(area.color if area else None) or stable_color(team.team_name))
        anchor, issue = team_anchor_center(row, points, app_city_center_for=center, city_state_anchor=locate)
        if issue:
            raise ValueError(team.team_name + " · " + issue)
        centers[team.id] = (anchor, "")
        anchors.append(row)
    preview = auto_assign(points, pd.DataFrame(anchors), group, team_anchor_center=lambda t, _: centers[t["id"]])
    rows = json_records(preview.drop(columns=["proposed_team_name"]).rename(columns={"proposed_team_id": "target"}))
    manual = data.get("moves", {})
    if not isinstance(manual, dict) or not set(manual).issubset({str(row["id"]) for row in rows}) or any(
            type(v) is not int or v not in active for v in manual.values()):
        raise ValueError("Choose mapped stores and an included team.")
    names = {t.id: t.team_name for t in teams}
    technicians = dict(session.execute(select(Employee.id, Employee.full_name).where(
        Employee.id.in_({getattr(s, employee_field) for s in candidates.values()} - {None})
    )).all())
    for row in rows:
        row["current_name"] = names.get(row["current"], "Other team" if row["current"] else "Unassigned")
        person = technicians.get(getattr(candidates[row["id"]], employee_field))
        if person:
            row["current_name"] = " · ".join(filter(None, (person, names.get(row["current"]))))
        if str(row["id"]) in manual:
            row.update(target=manual[str(row["id"])], assignment_reason="Manual preview move")
    signature = sha256(json.dumps([group, anchors, owners, versions, rows], sort_keys=True).encode()).hexdigest()
    if not save:
        return dict(rows=rows, anchors=anchors, signature=signature, excluded=[], missing=len(candidates)-len(rows))
    if data.get("signature") != signature:
        raise TerritoryConflict("Assignments or teams changed. Review again.")
    track_map_changes(session, f"{group} bulk auto assignment")
    previous_teams = {getattr(candidates[row["id"]], team_field) for row in rows}
    for row in rows:
        store, team_id = candidates[row["id"]], row["target"]
        owner = owners[team_id]
        if layer == "pmt":
            apply_pmt_assignment_change(store, owner, team_id, "PMT Map", "Reassigned", batch, actor=actor)
        else:
            setattr(store, team_field, team_id)
            if owner:
                setattr(store, employee_field, owner)
    for area in areas:
        if area.team_id and area.team_id in previous_teams and area.team_id not in active:
            area.assigned_store_ids = json.dumps([s.id for s in stores if getattr(s, team_field) == area.team_id])
    for team in active.values():
        assigned = [s for s in candidates.values() if getattr(s, team_field) == team.id]
        area = boundaries.get(team.id)
        if not assigned and not area:
            continue
        geometry = territory_rebalance.polygon_from_points(pd.DataFrame(
            [(s.latitude, s.longitude) for s in assigned], columns=["latitude", "longitude"]))
        if not area:
            area = MapArea(team_id=team.id, area_type=group, area_name=team.team_name, active=True,
                           assignment_type=config["default_assignment"],
                           geometry_json=json.dumps({"type": "Polygon", "coordinates": [[]]}))
            session.add(area)
        area.geometry_json = geometry or area.geometry_json
        area.color = area.color or stable_color(team.team_name)
        area.assigned_store_ids = json.dumps([s.id for s in assigned])
    session.add(AuditLog(action_type="Bulk area assignment", table_name="stores",
                         description=f"{group}: {len(rows)} stores. Actor: {actor}"))
    return {"updated": len(rows)}


def calibration_split(session, data, actor):
    """Use virtual team IDs until confirmation so a preview never creates teams."""
    from src.maps import stable_color
    from src.territory_auto_assign import auto_assign, team_anchor_center

    scope = data.get("scope")
    save = data.get("apply") is True
    if scope not in ("all", "unassigned", "prepare") or (save and data.get("confirm") is not True):
        raise ValueError("Choose a Calibration scope and confirm before applying.")

    def records(model, condition):
        stmt = select(model).where(condition).order_by(model.id)
        return session.scalars(stmt.with_for_update() if save else stmt).all()

    people = records(Employee, Employee.active.is_(True) & (Employee.role == "Calibration"))
    teams = {team.team_name: team for team in records(Team, Team.team_name.in_([p.full_name for p in people]))}
    areas = {}
    for area in records(MapArea, MapArea.active.is_(True) & (MapArea.area_type == "Calibration")
                        & MapArea.team_id.in_([t.id for t in teams.values()])):
        if area.team_id in areas:
            raise ValueError("Resolve multiple active Calibration areas for the same team first.")
        areas[area.team_id] = area
    anchors, recipients, versions, excluded = [], {}, [], []
    for person in sorted(people, key=lambda p: p.full_name):
        city = " ".join(((person.base_city or "").strip() or (person.home_city or "").strip()).split())
        state = ((person.base_state or "").strip() or (person.home_state or "").strip()).upper()[:2]
        name = person.full_name
        if not city or len(state) != 2:
            excluded.append(name)
            continue
        team = teams.get(name)
        area = areas.get(team.id) if team else None
        check_technician_team(team, "Calibration")
        if (not name or len(name) > 120 or name in recipients
                or (area and area.employee_id not in (None, person.id))):
            raise ValueError("Resolve duplicate technician names or conflicting team ownership for " + str(name))
        color = (area.color if area else None) or person.color or stable_color(name)
        anchors.append(dict(id=person.id, team_name=name, city=city, state=state, color=color))
        recipients[name] = (person, area)
        versions.extend((obj.id, str(obj.updated_at)) for obj in (person, team, area) if obj is not None)
    if scope == "prepare":
        rows = [{**item, "action": "Refresh" if recipients[item["team_name"]][1] else "Create"}
                for item in anchors]
        signature = sha256(json.dumps([scope, rows, versions, excluded], sort_keys=True).encode()).hexdigest()
        if not save:
            return {"rows": rows, "signature": signature, "excluded": excluded}
        if not rows or signature != data.get("signature"):
            raise TerritoryConflict("Calibration technicians or areas changed. Review the team list again.")
        track_map_changes(session, "Prepare Calibration areas")
        for anchor in anchors:
            person, area = recipients[anchor["team_name"]]
            team = ensure_technician_team(session, person, "Calibration")
            team.city, team.state = anchor["city"], anchor["state"]
            if not area:
                area = MapArea(area_type="Calibration", team_id=team.id, active=True,
                               geometry_json=json.dumps({"type": "Polygon", "coordinates": [[]]}),
                               assigned_store_ids="[]")
                session.add(area)
            area.area_name = person.full_name
            area.employee_id = person.id
            area.assignment_type = GROUPS["Calibration"]["default_assignment"]
            area.team_members = json.dumps([person.id])
            area.home_base = f"{team.city}, {team.state}"
            area.color = anchor["color"]
        session.add(AuditLog(action_type="Calibration teams prepared", table_name="map_areas",
                             description=f"{len(rows)} areas prepared without moving stores by {actor}."))
        return {"updated": len(rows)}
    if len(anchors) < 2:
        raise ValueError("At least two active Calibration technicians need a nearby or home city and state.")

    stores = records(Store, Store.active.is_(True))
    candidates = {s.id: s for s in stores if (s.service_type or "Standard") == "Standard"
                  and (scope == "all" or s.assigned_calibration_employee_id is None)}
    points = pd.DataFrame([dict(id=s.id, store_number=s.store_number, address=s.address, city=s.city,
                                state=s.state, latitude=s.latitude, longitude=s.longitude,
                                current=s.assigned_calibration_employee_id)
                           for s in candidates.values() if s.latitude is not None and s.longitude is not None
                           and abs(s.latitude) <= 90 and abs(s.longitude) <= 180
                           and (s.latitude != 0 or s.longitude != 0)])
    if points.empty:
        raise ValueError("No active mapped field-service stores match this split.")
    center, geocode = workspace_geocoder(session, partial(read_query, session=session))

    def locate(city, state):
        result = geocode("", city, state, "")
        return (result["latitude"], result["longitude"]) if result else None

    resolver = partial(team_anchor_center, app_city_center_for=center, city_state_anchor=locate)
    preview = auto_assign(points, pd.DataFrame(anchors), "Calibration", team_anchor_center=resolver)
    if preview.empty:
        raise ValueError("Check technician city anchors. At least one location could not be resolved.")
    rows = json_records(preview.drop(columns=["proposed_team_name"]).rename(columns={"proposed_team_id": "target"}))
    manual = data.get("moves", {})
    valid = {a["id"] for a in anchors}
    if not isinstance(manual, dict) or not set(manual).issubset({str(row["id"]) for row in rows}) or any(
            type(v) is not int or v not in valid for v in manual.values()):
        raise ValueError("Only move previewed stores to eligible Calibration technicians.")
    for row in rows:
        if str(row["id"]) in manual:
            row.update(target=manual[str(row["id"])], assignment_reason="Manual preview move")
    versions.extend((s.id, str(s.updated_at), s.assigned_calibration_team_id) for s in stores)
    signature = sha256(json.dumps([scope, anchors, versions, rows], sort_keys=True).encode()).hexdigest()
    if not save:
        return dict(rows=rows, anchors=anchors, signature=signature, excluded=excluded, missing=len(candidates)-len(rows))
    if data.get("signature") != signature:
        raise TerritoryConflict("The split has changed. Preview it again before saving.")
    track_map_changes(session, "Calibration area split")
    saved = {}
    for anchor in anchors:
        person, area = recipients[anchor["team_name"]]
        team = ensure_technician_team(session, person, "Calibration")
        team.city, team.state = anchor["city"], anchor["state"]
        saved[person.id] = team
    for row in rows:
        store = candidates[row["id"]]
        store.assigned_calibration_employee_id = row["target"]
        store.assigned_calibration_team_id = saved[row["target"]].id
    # Include retained stores when splitting only unassigned locations.
    for anchor in anchors:
        person, area = recipients[anchor["team_name"]]
        team = saved[person.id]
        owned = [s for s in stores if s.assigned_calibration_employee_id == person.id]
        coords = pd.DataFrame([(s.latitude, s.longitude) for s in owned], columns=["latitude", "longitude"])
        geometry = territory_rebalance.polygon_from_points(coords)
        if not area:
            area = MapArea(team_id=team.id, area_type="Calibration", active=True,
                           geometry_json=json.dumps({"type": "Polygon", "coordinates": [[]]}))
            session.add(area)
        area.home_base = f"{team.city}, {team.state}"
        area.team_members = json.dumps([person.id])
        area.assignment_type = GROUPS["Calibration"]["default_assignment"]
        territory_rebalance.save_technician_area(session, "Calibration", team, person, area, geometry,
                                                  [s.id for s in owned])
    session.add(AuditLog(action_type="Calibration area split", table_name="map_areas",
                         description=f"{len(rows)} stores reviewed. Actor: {actor}"))
    return {"updated": len(rows)}


def refresh_areas(session, data, actor, *, reviewed_rebalance=False, pending=None):
    """Preview and confirm the original team/area synchronization in this workspace."""
    from src.maps import stable_color

    layer = data.get("layer")
    if layer not in ("pmt", "calibration"):
        raise ValueError("Refresh PMT or Calibration areas separately.")
    save = data.get("apply") is True
    if save and data.get("confirm") is not True:
        raise ValueError("Confirm the boundary replacements before saving.")
    group = LAYERS[layer]
    owner = GROUPS[group]["employee_field"]
    team_field = GROUPS[group]["team_field"]

    def records(model, condition):
        query = select(model).where(condition).order_by(model.id)
        return session.scalars(query.with_for_update() if save else query).all()

    employees = records(Employee, Employee.active.is_(True) & (Employee.role == group))
    by_owner = {}
    pending = pending or {}
    assigned_condition = getattr(Store, owner).in_([e.id for e in employees])
    if pending:
        assigned_condition |= Store.id.in_(list(pending))
    for store in records(Store, Store.active.is_(True) & assigned_condition):
        by_owner.setdefault(pending.get(store.id, getattr(store, owner)), []).append(store)
    employees = [e for e in employees if e.id in by_owner]
    names = [e.full_name for e in employees]
    if len(set(names)) != len(names) or any(not name or len(name) > 120 for name in names):
        raise ValueError("Technician team names must be unique and no longer than 120 characters.")
    teams = {t.team_name: t for t in records(Team, Team.team_name.in_(names))}
    areas = {}
    for area in records(MapArea, (MapArea.area_type == group) & MapArea.active.is_(True)
                        & MapArea.team_id.in_([t.id for t in teams.values()])):
        if area.team_id in areas:
            raise ValueError("Multiple saved areas share a team. Review those boundaries before refreshing.")
        areas[area.team_id] = area

    rows, versions, updates = [], [], []
    for employee in employees:
        assigned = by_owner[employee.id]
        team = teams.get(employee.full_name)
        check_technician_team(team, group)
        area = areas.get(team.id) if team else None
        if area and area.employee_id not in (None, employee.id):
            raise ValueError("A matching team area belongs to a different technician. Review the saved areas.")
        points = pd.DataFrame([{"latitude": store.latitude, "longitude": store.longitude} for store in assigned])
        geometry = territory_rebalance.polygon_from_points(points)
        color = (area.color if area else None) or employee.color or stable_color(employee.full_name)
        rows.append({
            "id": employee.id, "area_name": employee.full_name, "color": color, "stores": len(assigned),
            "mapped": int(len(points.dropna())), "action": "Update" if area else "Create",
            "boundary": ("Replace" if area else "Generate") if geometry else ("Keep current" if area else "No coordinates"),
            "geometry": json.loads(geometry) if geometry else None,
        })
        versions.append([(obj.id, str(obj.updated_at)) if obj else None for obj in (employee, team, area, *assigned)])
        updates.append((employee, area, geometry, assigned))
    signature = sha256(json.dumps([layer, rows, versions], sort_keys=True).encode()).hexdigest()
    if not save:
        return {"rows": rows, "signature": signature}
    if not reviewed_rebalance and (not rows or data.get("signature") != signature):
        raise TerritoryConflict("Assignments or boundaries changed. Review the refresh again.")
    if not reviewed_rebalance:
        track_map_changes(session, f"{group} areas synced")
    for employee, area, geometry, assigned in updates:
        team = ensure_technician_team(session, employee, group)
        for store in assigned:
            setattr(store, team_field, team.id)
        territory_rebalance.save_technician_area(
            session, group, team, employee, area, geometry, [store.id for store in assigned],
        )
    session.add(AuditLog(action_type=f"{group.lower()} areas synced", table_name="map_areas",
                         description=f"{len(rows)} {group} technician areas synced. Actor: {actor}"))
    return {"updated": len(rows)}


def technician_replacement(session, data, actor):
    """The map action only handles employees and territory assignments. It leaves schedules intact."""
    from base64 import b64encode
    from src.schedule_views import report_bytes

    layer, source, target = data.get("layer"), data.get("source"), data.get("target")
    action = data.get("action")
    actions = {"keep": "Leave stores assigned for now", "clear": "Clear assignments and mark unassigned",
               "transfer": "Reassign all stores to one technician"}
    if layer not in ("pmt", "calibration") or not isinstance(action, str) or action not in actions:
        raise ValueError("Choose a technician layer and deactivation action.")
    if type(source) is not int or (action == "transfer" and (type(target) is not int or source == target)):
        raise ValueError("Choose a technician and a distinct replacement for a transfer.")
    if action != "transfer" and target is not None:
        raise ValueError("Only choose a replacement when transferring stores.")
    save = data.get("apply") is True
    if save and data.get("confirm") is not True:
        raise ValueError("Confirm the reviewed technician change.")
    group = LAYERS[layer]
    owner, team_field = (GROUPS[group][key] for key in ("employee_field", "team_field"))
    people = select(Employee).where(Employee.id.in_([source, target])).order_by(Employee.id)
    by_id = {p.id: p for p in session.scalars(people.with_for_update() if save else people)}
    required = [source, target] if action == "transfer" else [source]
    for identifier in required:
        person = by_id.get(identifier)
        if not person or not person.active or not employee_role_matches(person.role, group):
            raise ValueError("Choose active technicians in the selected service.")
    employee = by_id[source]
    replacement = by_id.get(target)
    if replacement:
        team = session.scalar(select(Team).where(Team.team_name == replacement.full_name))
        check_technician_team(team, group)
    query = select(Store).where(getattr(Store, owner) == source).order_by(Store.id)
    stores = session.scalars(query.with_for_update() if save else query).all()
    if not stores:
        raise TerritoryConflict("No stores remain assigned to this technician.")
    proposed = replacement.full_name if replacement else employee.full_name if action == "keep" else "Unassigned"
    rows = [dict(include=action != "keep", store_id=s.id, store_number=s.store_number, address=s.address,
                 city=s.city, state=s.state, current_technician=employee.full_name, proposed_technician=proposed,
                 reason="Technician deactivation: " + actions[action], review_flag="" if s.active else "Inactive store")
            for s in stores]
    versions = [(item.id, str(item.updated_at)) for item in (*by_id.values(), *stores)]
    boundaries = refresh_areas(session, {"layer": layer}, actor)["signature"]
    signature = sha256(json.dumps([layer, action, source, target, versions, rows, boundaries], sort_keys=True).encode()).hexdigest()
    if not save:
        report = territory_reports.rebalance_store_change_export(pd.DataFrame(rows))
        return {"rows": rows, "signature": signature,
                "workbook": b64encode(report_bytes(report, "xlsx", "Store changes")).decode("ascii")}
    if data.get("signature") != signature:
        raise TerritoryConflict("The technician or territory changed. Review the replacement again.")
    track_map_changes(session, f"{group} technician deactivated")
    employee.active = False
    team = ensure_technician_team(session, replacement, group) if replacement else None
    batch = uuid4().hex
    if action != "keep":
        for store in stores:
            team_id = team.id if team else None
            if layer == "pmt":
                apply_pmt_assignment_change(store, target, team_id, "Technician Deactivation",
                                            "Deactivated Technician Transfer" if target else "Removed", batch, actor=actor)
            else:
                setattr(store, owner, target)
                setattr(store, team_field, team_id)
            session.add(AuditLog(action_type=f"{group.lower()} technician deactivated", table_name="stores",
                                 record_id=store.id, description=f"{employee.full_name} to {proposed}. Actor: {actor}"))
        for area in session.scalars(select(MapArea).where(MapArea.area_type == group,
                                                          MapArea.employee_id == source).with_for_update()):
            area.assigned_store_ids = "[]"
            if action == "clear":
                area.active = False
    session.add(AuditLog(action_type=f"{group.lower()} technician deactivated", table_name="employees",
                         record_id=source, description=f"{employee.full_name}. {actions[action]}. Actor: {actor}"))
    session.flush()
    refresh_areas(session, {"layer": layer, "apply": True, "confirm": True}, actor, reviewed_rebalance=True)
    return {"updated": 0 if action == "keep" else len(stores)}


def map_audit(session, query, page):
    # Constrain each action to its original table before applying a text filter.
    scope = """
        from audit_log where (
            table_name = 'map_areas'
            or (table_name = 'stores' and (action_type like '% store assignment changed'
                or action_type in ('Assignments cleared', 'Bulk area assignment')))
            or (table_name in ('employees', 'stores') and action_type like '% technician deactivated')
            or (table_name = 'teams' and action_type = 'Team anchor updated')
        )
    """
    params = {"offset": ((page or 1) - 1) * 25, "size":25 if page is not None else None}
    if query:
        scope += " and strpos(lower(concat_ws(' ', action_type, description)), lower(:query)) > 0"
        params["query"] = query
    rows = session.execute(text(f"""
        select action_type, description, created_at {scope}
        order by created_at desc, id desc limit :size offset :offset
    """), params)
    return {"rows": [dict(row) for row in rows.mappings()],
            "total": session.scalar(text(f"select count(*) {scope}"), params)}


def history(session, *, options_only=False):
    from datetime import date, timedelta
    assignment = [] if options_only else session.execute(text("""
        select store_number, previous_technician, new_technician, changed_at, change_action
        from pmt_assignment_changes order by changed_at desc, id desc limit 100
    """)).mappings()
    events = [] if options_only else session.execute(text("""
        select action_type, description, created_at
        from audit_log where table_name = 'map_areas' or action_type like '% store assignment changed'
        order by created_at desc, id desc limit 100
    """)).mappings()
    sources = set(session.scalars(text("select distinct change_source from pmt_assignment_changes")))
    sources.update(["Territory Rebalance", "PMT Map", "Manual Assignment", "Technician Deactivation",
                    "Assignment Import", "Other Existing PMT Tool"])
    techs = session.scalars(text("""
        select previous_technician from pmt_assignment_changes
        union select new_technician from pmt_assignment_changes
        union select full_name from employees where lower(trim(role)) in
            ('pmt', 'pm technician', 'pmt technician', 'preventive maintenance technician', 'preventative maintenance technician')
    """))
    return {"pmt": [dict(row) for row in assignment], "events": [dict(row) for row in events],
            "sources": sorted(filter(None, sources)), "technicians": sorted(filter(None, techs)),
            "start": date.today() - timedelta(days=6), "end": date.today()}



def history_report(session, params, *, full=False):
    """Keep a store's full history together when paging the consolidated report."""
    from datetime import date
    from src.react_workflows import date_range
    from src.schedule_views import report_bytes

    report = params.get("report")
    if report not in ("consolidated", "detailed"):
        raise ValueError("Choose a consolidated or detailed assignment history.")
    start, end = date_range(params.get("start"), params.get("end"))
    if not start or not end or end == date.max:
        raise ValueError("Select valid start and end dates.")
    source, tech, store = (params.get(key, "").strip() for key in ("source", "technician", "store"))
    if len(source) > 120 or len(tech) > 220 or len(store) > 80:
        raise ValueError("Shorten the history filters.")
    page = params.get("page", "1")
    if not page.isascii() or not page.isdecimal() or len(page) > 7 or int(page) < 1:
        raise ValueError("Choose a valid history page.")
    export = params.get("export") == "xlsx"
    details = report == "detailed"
    metadata = {}

    def fetch(sql, values, **kwargs):
        if export or full:
            return read_query(sql, values, session=session)
        metadata.update(session.execute(text(f"""
            select count(*) as events, count(distinct store_id) as stores, min(changed_at) as earliest
            from ({sql}) filtered
        """), values).mappings().one())
        values["offset"] = (int(page) - 1) * 25
        if details:
            return read_query(sql + " limit 25 offset :offset", values, session=session)
        return read_query(f"""
            with filtered as ({sql}), selected as (
                select store_id from filtered group by store_id
                order by (array_agg(store_number order by changed_at, id))[1], store_id limit 25 offset :offset
            )
            select * from filtered where store_id in (select store_id from selected)
        """, values, session=session)

    events = territory_reports.pmt_assignment_change_events(start, end, source or "All", tech or "All", store, query=fetch)
    frame = (territory_reports.detailed_pmt_assignment_changes(events) if details
             else territory_reports.consolidated_pmt_assignment_changes(events))
    if full:
        return json_records(frame)
    if export:
        return report_bytes(frame, "xlsx", "PMT assignment changes")
    return {**metadata, "total": metadata["events" if details else "stores"],
            "columns": list(frame.columns), "rows": json_records(frame)}


def technician_roster(session, layer, *, staffing=False):
    group = LAYERS[layer]
    config = GROUPS[group]
    summary = territory_rebalance.technician_assignment_summary(
        group, config["employee_field"], config["team_field"], group, query=partial(read_query, session=session))
    summary["unscheduled"] = (summary["assigned_stores"] - summary["scheduled_this_cycle"]).clip(lower=0)
    if staffing:
        result = options(session)
        average = round(int(summary.assigned_stores.sum()) / len(summary)) if len(summary) else 0
        result["average"] = average
        result["staff"] = json_records(summary[["employee_id", "technician", "active", "home_city", "home_state",
                                               "base_city", "base_state", "home_latitude", "home_longitude", "assigned_stores"]])
        return result
    return json_records(summary[["employee_id", "technician", "active", "home_city", "home_state", "base_city",
                                 "base_state", "assigned_stores", "scheduled_this_cycle", "unscheduled"]])


def technician_bases(session, layer):
    if layer not in LAYERS:
        raise ValueError("Choose a PMT, Brand Enhancement or Calibration layer.")
    # BET maps display team members without sending their street addresses.
    detail = Employee.team_id if layer == "bet" else Employee.home_address.label("address")
    rows = session.execute(select(
        Employee.id, Employee.full_name.label("name"), Employee.role, detail,
        Employee.home_city.label("city"), Employee.home_state.label("state"),
        Employee.home_latitude.label("latitude"), Employee.home_longitude.label("longitude")
    ).where(Employee.active.is_(True), Employee.home_latitude.between(-90, 90),
            Employee.home_longitude.between(-180, 180)).order_by(Employee.id)).mappings()
    return [dict(row) for row in rows if employee_role_matches(row["role"], LAYERS[layer])]


def assignment_summary(session, layer):
    group = LAYERS[layer]
    config = GROUPS[group]
    query = partial(read_query, session=session)
    stores = territory_reports.stores_query(query)
    field = stores[stores.service_type.str.strip().eq("Standard")]
    missing = unmappable_stores(stores)
    result = {"active": len(stores), "standard": len(field), "missing": int(missing.sum()),
              "coverage": json_records(geographic_coverage_summary(stores, group))}
    if layer == "bet":
        counts = field.groupby(config["team_field"]).size()
        teams = team_auto_assignment(session, {"action": "options", "layer": layer}, None)["teams"]
        names = {team["id"]: team["name"] for team in teams}
        owners = [(names.get(int(key), "Inactive team"), int(count)) for key, count in counts.items()]
        total, assigned, population = len(field), int(counts.sum()), len(teams)
    else:
        roster = territory_rebalance.technician_assignment_summary(
            group, config["employee_field"], config["team_field"], group, query=query)
        owners = [(row.technician, int(row.assigned_stores)) for row in roster.itertuples()]
        total, assigned, population = len(stores), int(stores[config["employee_field"]].notna().sum()), len(roster)
        result["missing_address"] = int(roster.home_address.fillna("").eq("").sum())
        result["missing_home"] = int(roster[["home_latitude", "home_longitude"]].isna().any(axis=1).sum())
        if result["missing_address"] or result["missing_home"]:
            result["locations"] = json_records(roster[["technician", "home_address", "home_city", "home_state",
                "base_city", "base_state", "home_latitude", "home_longitude", "assigned_stores"]])
    result.update(total=total, assigned=assigned, unassigned=total - assigned, population=population,
                  average=round(assigned / population) if population else None,
                  largest=max(owners, key=lambda x: x[1], default=None),
                  smallest=min(owners, key=lambda x: x[1], default=None))
    return result


def missing_locations(session, layer, page):
    owner = Team if layer == "bet" else Employee
    name = Team.team_name if layer == "bet" else Employee.full_name
    field = GROUPS[LAYERS[layer]]["team_field" if layer == "bet" else "employee_field"]
    stmt = select(Store.store_number, Store.address, Store.city, Store.state, Store.zip, name.label("owner")).outerjoin(
        owner, owner.id == getattr(Store, field)).where(
        Store.active.is_(True), Store.latitude.is_(None) | Store.longitude.is_(None)
        | ~Store.latitude.between(-90, 90) | ~Store.longitude.between(-180, 180)
        | ((Store.latitude == 0) & (Store.longitude == 0))
    ).order_by(Store.store_number, Store.id).limit(25).offset((page - 1) * 25)
    return [dict(row) for row in session.execute(stmt).mappings()]


def assignment_frame(session, layer, scope, recipient):
    stores = territory_reports.stores_query(partial(read_query, session=session))
    group = LAYERS.get(layer)
    if scope == "coverage":
        frame = geographic_coverage_summary(stores, group or "All Work Groups")
    elif layer == "all" and scope == "all":
        frame = territory_reports.all_assignment_export(stores)
    elif scope == "team" and group and recipient:
        frame = stores[stores[GROUPS[group]["team_field"]] == recipient].copy()
    elif scope == "employee" and layer == "bet" and recipient:
        frame = stores[stores[GROUPS[group]["employee_field"]] == recipient].copy()
    elif group and compatible_scope(scope, recipient):
        if layer == "bet":
            frame = territory_reports.group_assignment_export(stores, group, recipient, scope == "unassigned")
        else:
            employees = pd.DataFrame(session.execute(
                select(Employee.id.label("employee_id"), Employee.home_latitude, Employee.home_longitude)
                .where(Employee.id == recipient)
            ).mappings().all())
            frame = territory_reports.technician_store_export(
                stores, group, GROUPS[group]["employee_field"], f"{layer}_person", f"{layer}_area",
                recipient, scope == "unassigned", recipient is not None, employees,
            )
    else:
        raise ValueError("Choose a supported assignment export.")
    return frame


def export_assignments(session, layer, scope, recipient):
    frame = assignment_frame(session, layer, scope, recipient)
    printable = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    return excel_bytes(printable)


def compatible_scope(scope, recipient):
    return (scope in {"all", "unassigned"} and recipient is None) or (scope == "recipient" and recipient is not None)



REBALANCE_SOURCES = ("Unassigned stores only", "Pull from selected technicians",
                     "Pull from overloaded technicians", "All stores")


def workspace_geocoder(session, query):
    anchors = {}
    if inspect(session.connection()).has_table("custom_city_anchors"):
        anchors = {(normalize_city(row.city), normalize_state(row.state)): (row.latitude, row.longitude)
                   for row in session.scalars(select(CustomCityAnchor).where(CustomCityAnchor.active.is_(True)))}

    def center(city, state):
        return anchors.get((normalize_city(city), normalize_state(state))) or city_center_for(city, state)

    return center, partial(geocode_address, city_center=center, local_estimate=partial(local_coordinate_estimate, query=query))


def rebalance_preview(session, data):
    layer, targets, sources, source_mode = (data.get(key) for key in ("layer", "targets", "sources", "source_mode"))
    count, distance = data.get("count"), data.get("distance")
    if layer not in ("pmt", "calibration") or source_mode not in REBALANCE_SOURCES:
        raise ValueError("Choose a PMT or Calibration rebalance source.")
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 50 or any(type(value) is not int for value in targets)
            or not isinstance(sources, list) or len(sources) > 50 or any(type(value) is not int for value in sources)
            or set(targets).intersection(sources) or (source_mode == REBALANCE_SOURCES[1] and not sources)):
        raise ValueError("Select receiving technicians and any required source technicians.")
    if type(count) is not int or not 1 <= count <= 2147483647 or (distance is not None and (
            type(distance) not in (float, int) or not isfinite(distance) or not 0 < distance <= 10000)):
        raise ValueError("Choose a positive move count and a valid distance limit.")
    group = LAYERS[layer]
    employee_field, team_field = (GROUPS[group][field] for field in ("employee_field", "team_field"))
    query = partial(read_query, session=session)
    summary = territory_rebalance.technician_assignment_summary(group, employee_field, team_field, group, query=query)
    eligible = {row["id"] for row in options(session)[layer]}
    if summary.empty or not set(targets).issubset(eligible):
        raise ValueError("Choose active receiving technicians.")
    if not set(sources).issubset(summary["employee_id"]):
        raise ValueError("Choose source technicians in this workspace.")
    stores = territory_reports.stores_query(query)
    stores = stores[stores["service_type"].eq("Standard")].copy()
    stores.loc[unmappable_stores(stores), ["latitude", "longitude"]] = None
    count = min(count, max(1, len(stores)))
    center, geocode = workspace_geocoder(session, query)

    @lru_cache(maxsize=128)
    def geocode_city(city, state):
        result = geocode("", city, state, "")
        return (result["latitude"], result["longitude"]) if result else None

    locate = partial(territory_rebalance.technician_start_location, city_center=center, geocode_city=geocode_city)
    shared = dict(source_employee_ids=sources, target_store_count=count, distance_limit=distance, locate=locate)
    if len(targets) == 1 and data.get("spread") is not True:
        preview, issue = territory_rebalance.rebalance_candidate_preview(
            stores, summary, employee_field, f"{layer}_person", targets[0], source_mode,
            balance_source_counts=data.get("initial") is not True, **shared,
        )
    else:
        preview, issue = territory_rebalance.multi_technician_rebalance_preview(
            stores, summary, employee_field, f"{layer}_person", source_mode, target_employee_ids=targets, **shared,
        )
    overrides = data.get("overrides", [])
    if (not isinstance(overrides, list) or len(overrides) > len(stores)
            or any(not isinstance(item, dict) or type(item.get("id")) is not int
                   or type(item.get("target")) is not int or item["target"] not in eligible
                   for item in overrides)
            or len({item["id"] for item in overrides}) != len(overrides)):
        raise ValueError("Choose distinct stores and active recipients for this assignment layer.")
    if preview.empty:
        return {"rows": [], "impact": [], "issue": issue}
    if overrides:
        by_target = {}
        located = stores[~unmappable_stores(stores)]
        owners = located.set_index("id")[employee_field].to_dict()
        for item in overrides:
            identifier, target = item["id"], item["target"]
            if identifier not in owners or owners[identifier] == target:
                raise ValueError("Choose active, mapped field-service stores and a different technician.")
            by_target.setdefault(target, set()).add(identifier)
        for target, identifiers in sorted(by_target.items()):
            preview = territory_rebalance.set_drawn_stores_rebalance_target(
                preview, located, summary, employee_field, f"{layer}_person", identifiers,
                target, locate=locate,
            )
        if not {item["id"]: item["target"] for item in overrides}.items() <= set(
                zip(preview["store_id"], preview["proposed_employee_id"])):
            raise TerritoryConflict("A manual move could not be reviewed. Generate the preview again.")
        for index, row in preview[preview["store_id"].isin(item["id"] for item in overrides)].iterrows():
            miles = row["distance_from_target_home"]
            if miles == "":
                preview.at[index, "review_flag"] = "Receiving technician missing location"
            elif distance is not None and miles > distance:
                preview.at[index, "review_flag"] = "Manual move exceeds distance limit"
    preview["current_technician"] = preview["current_technician"].fillna("Unassigned")
    versions = dict(session.execute(select(Store.id, Store.updated_at).where(Store.id.in_(preview["store_id"].tolist()))).all())
    if any(not versions.get(identifier) for identifier in preview["store_id"]):
        raise TerritoryConflict("Some suggested stores changed. Generate the preview again.")
    preview["version"] = preview["store_id"].map(lambda identifier: versions[identifier].isoformat())
    rows = json_records(preview)
    counts = {int(row.employee_id): int(row.assigned_stores) for row in summary.itertuples()}
    boundaries = None
    if data.get("refresh") is True:
        boundaries = refresh_areas(session, {"layer": layer}, None)["signature"]
    signature = sha256(json.dumps([layer, rows, counts, boundaries], sort_keys=True).encode()).hexdigest()
    return {"rows": rows, "counts": counts, "impact": json_records(territory_rebalance.rebalance_impact_summary(summary, preview)),
            "signature": signature, "issue": issue}


def reviewed_rebalance(session, data):
    reviewed = rebalance_preview(session, data)
    if not reviewed.get("signature") or reviewed["signature"] != data.get("signature"):
        raise TerritoryConflict("The suggested assignments changed. Generate and review them again.")
    selected = data.get("selected")
    if (not isinstance(selected, list) or any(type(value) is not int for value in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Choose which suggested stores to move.")
    selected_ids = set(selected)
    if not selected_ids.issubset(row["store_id"] for row in reviewed["rows"]):
        raise ValueError("Choose valid stores from the reviewed suggestions.")
    return [dict(row, include=row["store_id"] in selected_ids) for row in reviewed["rows"]]


def export_rebalance(session, data):
    from src.schedule_views import report_bytes

    if data.get("apply") or data.get("export") not in ("all", "selected"):
        raise ValueError("Choose a preview export separately from saving changes.")
    frame = pd.DataFrame(reviewed_rebalance(session, data))
    if data["export"] == "selected":
        frame = frame[frame["include"]]
    if frame.empty:
        raise ValueError("Choose at least one move to export.")
    return report_bytes(territory_reports.rebalance_store_change_export(frame), "xlsx", "Store changes")


def apply_rebalance(session, data, actor):
    from base64 import b64encode
    from src.schedule_views import report_bytes

    if data.get("confirm") is not True:
        raise ValueError("Confirm the suggested assignments before applying them.")
    if data.get("refresh") is True:
        # Serialize boundary writes before verifying the preview, including new areas.
        session.execute(text("lock table map_areas in share row exclusive mode"))
    rows = [row for row in reviewed_rebalance(session, data) if row["include"]]
    if not rows:
        raise ValueError("Choose at least one store to move.")
    layer = data["layer"]
    track_map_changes(session, f"{LAYERS[layer]} territory rebalance")
    grouped = {}
    for row in rows:
        grouped.setdefault(row["proposed_employee_id"], []).append({"id": row["store_id"], "version": row["version"]})
    batch = uuid4().hex
    changed = []
    for target, stores in sorted(grouped.items()):
        changed.extend(assignment_changes(
            session, {"layer": layer, "target": target, "stores": stores, "confirm": True},
            actor, save=True, snapshot=False, batch=batch, change_source="Territory Rebalance",
        ))
    result = {"changes": changed}
    if data.get("refresh") is True:
        session.flush()
        result["areas"] = refresh_areas(session, {"layer": layer, "apply": True, "confirm": True},
                                        actor, reviewed_rebalance=True)["updated"]
    if data.get("workbook") is True:
        report = territory_reports.rebalance_store_change_export(pd.DataFrame(rows))
        result["workbook"] = b64encode(report_bytes(report, "xlsx", "Store changes")).decode("ascii")
    session.commit()
    return result
