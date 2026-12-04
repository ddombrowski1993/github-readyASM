"""Workspace-local territory edits, assignment review, and audit history."""
from functools import partial
import json
from math import isfinite
import re
from uuid import uuid4

import pandas as pd
from sqlalchemy import select, text

from src.database import write_undo_snapshot
from src.exports import excel_bytes
from src.geo_coverage import geographic_coverage_summary
from src.pmt_schedule_reader import read_query
from src import territory_reports
from src.models import AuditLog, Employee, MapArea, Store, Team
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


def assignment_changes(session, data, actor, *, save):
    layer, target, stores = data.get("layer"), data.get("target"), data.get("stores")
    if not isinstance(layer, str) or layer not in LAYERS or (target is not None and (type(target) is not int or target <= 0)):
        raise ValueError("Select a valid assignment layer and recipient.")
    if (not isinstance(stores, list) or not 1 <= len(stores) <= 60
            or any(not isinstance(item, dict) or type(item.get("id")) is not int
                   or not isinstance(item.get("version"), str) for item in stores)
            or len({item["id"] for item in stores}) != len(stores)):
        raise ValueError("Select between 1 and 60 distinct stores with current versions.")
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
    query = select(Store).where(Store.id.in_(versions)).order_by(Store.id)
    records = session.scalars(query.with_for_update() if save else query).all()
    if len(records) != len(stores):
        raise TerritoryConflict("Some selected stores are no longer available. Refresh before retrying.")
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
        source = session.get(recipient_model, previous) if previous else None
        previous_team = session.get(Team, getattr(store, team_field)) if getattr(store, team_field) else None
        current = (source.team_name if layer == "bet" and source else source.full_name if source
                   else previous_team.team_name if previous_team else "Unassigned")
        changes.append((store, current))
    if save and changes:
        assignee_field = team_field if layer == "bet" else employee_field
        affected = {getattr(store, assignee_field) for store, _ in changes} | {target}
        area_owner = MapArea.team_id if layer == "bet" else MapArea.employee_id
        saved_areas = session.scalars(select(MapArea).where(
            MapArea.area_type == group, MapArea.active.is_(True), area_owner.in_(affected - {None})
        ).order_by(MapArea.id).with_for_update()).all()
        tables = ["stores"]
        if saved_areas:
            tables.append("map_areas")
        if recipient and layer != "bet":
            tables.append("teams")
        if layer == "pmt":
            tables.append("pmt_assignment_changes")
        write_undo_snapshot(session.connection(), tables, f"{group} map assignment")
        team = recipient if layer == "bet" else ensure_technician_team(session, recipient, group)
        team_id = team.id if team else None
        batch = uuid4().hex
        for store, current in changes:
            if layer == "pmt":
                apply_pmt_assignment_change(store, target, team_id, "React Map Assignment Editor",
                                            "Removed" if target is None else "Reassigned", batch, actor=actor)
            else:
                setattr(store, team_field, team_id)
                setattr(store, employee_field, target if layer == "calibration" else None)
            session.add(AuditLog(
                action_type=f"{group.lower()} store assignment changed", table_name="stores", record_id=store.id,
                description=f"Store {store.store_number}: {current} to {proposed} from map store editor. Actor: {actor}",
            ))
        for area in saved_areas:
            owner = area.team_id if layer == "bet" else area.employee_id
            membership = session.scalars(select(Store.id).where(
                Store.active.is_(True), getattr(Store, assignee_field) == owner
            ).order_by(Store.id)).all()
            area.assigned_store_ids = json.dumps(list(membership))
    return [{"id": store.id, "store": store.store_number, "from": current, "to": proposed}
            for store, current in changes]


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
    write_undo_snapshot(session.connection(), ["map_areas"], "Map territory edited")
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


def history(session):
    assignment = session.execute(text("""
        select store_number, previous_technician, new_technician, changed_at, change_action
        from pmt_assignment_changes order by changed_at desc, id desc limit 100
    """)).mappings()
    events = session.execute(text("""
        select action_type, description, created_at
        from audit_log where table_name = 'map_areas' or action_type like '% store assignment changed'
        order by created_at desc, id desc limit 100
    """)).mappings()
    return {"pmt": [dict(row) for row in assignment], "events": [dict(row) for row in events]}



def export_assignments(session, layer, scope, recipient):
    stores = territory_reports.stores_query(partial(read_query, session=session))
    group = LAYERS.get(layer)
    if scope == "coverage":
        frame = geographic_coverage_summary(stores, group or "All Work Groups")
    elif layer == "all" and scope == "all":
        frame = territory_reports.all_assignment_export(stores)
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
    printable = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    return excel_bytes(printable)


def compatible_scope(scope, recipient):
    return (scope in {"all", "unassigned"} and recipient is None) or (scope == "recipient" and recipient is not None)
