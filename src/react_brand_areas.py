"""Brand Enhancement team administration for the workspace map."""
from hashlib import sha256
import json
import re

from sqlalchemy import select, text

from src.react_undo import track_directory_changes
from src.models import AuditLog, Employee, MapArea, Store, Team
from src.react_employees import BET_TEAM
from src.react_territories import TerritoryConflict
from src.territory_assignments import GROUPS, employee_role_matches

GROUP = "Brand Enhancement"


def destinations(session, teams):
    """Show active BET members alongside their actual assignment destinations."""
    members = {t["id"]: [] for t in teams}
    area_links = {}
    for area in session.scalars(select(MapArea).where(MapArea.active.is_(True), MapArea.area_type == GROUP,
                                                       MapArea.team_id.in_(members))):
        try:
            ids = json.loads(area.team_members or "[]")
        except ValueError:
            ids = []
        for key in [area.employee_id, *(ids if isinstance(ids, list) else [])]:
            if type(key) is int:
                area_links.setdefault(key, set()).add(area.team_id)
    available = []
    people = session.scalars(select(Employee).where(Employee.active.is_(True))
                             .order_by(Employee.full_name, Employee.id))
    for person in people:
        if not employee_role_matches(person.role, GROUP):
            continue
        if person.team_id in members:
            members[person.team_id].append(person.full_name)
        elif person.team_id is None and person.id in area_links:
            for team_id in area_links[person.id]:
                members[team_id].append(person.full_name)
        elif person.team_id is None:
            available.append({"id": person.id, "name": person.full_name, "version": person.updated_at.isoformat()})
    return {"members": members, "available": available}


def create_individual_team(session, data, actor):
    from src.react_territories import track_map_changes
    if data.get("confirm") is not True or type(data.get("employee")) is not int:
        raise ValueError("Confirm creation of a one-person BET team.")
    person = session.scalar(select(Employee).where(Employee.id == data["employee"]).with_for_update())
    if (not person or not person.active or not employee_role_matches(person.role, GROUP)
            or person.team_id is not None or person.updated_at.isoformat() != data.get("version")):
        raise TerritoryConflict("The BET employee changed. Refresh the map before creating a team.")
    name = data.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError("Enter a team name up to 120 characters.")
    name = available_name(session, name.strip(), None, False)
    track_map_changes(session, "Create one-person BET team")
    team = Team(team_name=name, team_type=GROUP, active=True, city=person.home_city, state=person.home_state)
    session.add(team)
    session.flush()
    person.team_id = team.id
    session.add(AuditLog(action_type="BET team created", table_name="teams", record_id=team.id,
                         description=f"{actor} created {name} for BET employee {person.id}."))
    return {"id": team.id, "name": name}


def technicians(session):
    return {row.id: row.full_name for row in session.scalars(
        select(Employee).where(Employee.active.is_(True)).order_by(Employee.full_name, Employee.id))
        if employee_role_matches(row.role, GROUP)}


def roster(session):
    teams = session.scalars(select(Team).where(Team.active.is_(True), BET_TEAM).order_by(Team.team_name)).all()
    stores, areas = {}, {}
    for row in session.execute(select(Store.assigned_brand_team_id, Store.id, Store.updated_at, Store.active)
                               .where(Store.assigned_brand_team_id.is_not(None)).order_by(Store.id)):
        stores.setdefault(row.assigned_brand_team_id, []).append(row)
    for row in session.execute(select(MapArea.team_id, MapArea.id, MapArea.updated_at, MapArea.area_name)
                               .where(MapArea.area_type == GROUP, MapArea.active.is_(True)).order_by(MapArea.id)):
        areas.setdefault(row.team_id, []).append(row)
    rows = []
    for team in teams:
        assigned = stores.get(team.id, [])
        boundaries = areas.get(team.id, [])
        version = sha256(repr((team.id, team.updated_at, assigned, boundaries)).encode()).hexdigest()
        rows.append({"id": team.id, "name": team.team_name, "city": team.city, "state": team.state,
                     "active": sum(bool(row.active) for row in assigned), "total": len(assigned),
                     "areas": [{"id": row.id, "name": row.area_name} for row in boundaries], "version": version})
    inactive = session.scalars(select(Team).where(Team.active.is_(False), Team.team_type == GROUP)
                               .order_by(Team.team_name)).all()
    return {"rows": rows, "inactive": [{"id": t.id, "name": t.team_name, "city": t.city,
            "state": t.state, "version": t.updated_at.isoformat()} for t in inactive],
            "technicians": [{"value": str(key), "label": name} for key, name in technicians(session).items()]}


def available_name(session, requested, identifier, allow_suffix):
    conflict = session.scalar(select(Team).where(Team.team_name == requested, Team.id != identifier))
    if not conflict:
        return requested
    if not allow_suffix or conflict.team_type in (GROUP, "Other", "", None):
        raise TerritoryConflict("That team name is in use. Select the existing team or choose a different name.")
    existing = set(session.scalars(select(Team.team_name).where(Team.team_name.startswith(requested, autoescape=True))))
    number = 1
    while True:
        suffix = f" ({GROUP})" if number == 1 else f" ({GROUP} {number})"
        if len(requested) + len(suffix) > 120:
            raise ValueError("Shorten the name to leave room for the service label.")
        if requested + suffix not in existing:
            return requested + suffix
        number += 1


def change(session, data, actor, identifier):
    action = data.get("action")
    if action not in ("create", "rename", "retire", "reactivate") or (not identifier and action != "create"):
        raise ValueError("Choose a Brand Enhancement team action.")
    session.execute(text("lock table teams, stores, map_areas in share row exclusive mode nowait"))
    team = None
    if identifier:
        group = "inactive" if action == "reactivate" else "rows"
        current = next((row for row in roster(session)[group] if row["id"] == identifier), None)
        if not current or current["version"] != data.get("version"):
            raise TerritoryConflict("Team or assignments changed. Refresh the map before saving.")
        team = session.get(Team, identifier)
        if session.scalar(select(Store.id).where(
                (Store.assigned_pmt_team_id == identifier) | (Store.assigned_calibration_team_id == identifier))
                .limit(1)) or session.scalar(select(MapArea.id).where(
                MapArea.team_id == identifier, MapArea.area_type != GROUP, MapArea.active.is_(True)).limit(1)):
            raise TerritoryConflict("Another service uses this team. Check the assignments before editing.")
    if action == "retire":
        if data.get("confirmation") != "DELETE":
            raise ValueError("Review the affected stores and type DELETE.")
        track_directory_changes(session, "Retire BET area")
        team.active = False
        for store in session.scalars(select(Store).where(Store.assigned_brand_team_id == identifier)):
            store.assigned_brand_team_id = store.assigned_brand_employee_id = None
        for area in session.scalars(select(MapArea).where(MapArea.team_id == identifier, MapArea.area_type == GROUP)):
            area.active = False
        message = f"{team.team_name} retired. Cleared {current['total']} BET store assignments."
    else:
        def field(key, limit):
            value = data.get(key, "")
            if not isinstance(value, str) or len(value.strip()) > limit:
                raise ValueError(f"Check the {key} field.")
            return value.strip()

        name, city, state = field("name", 120), field("city", 120), field("state", 2).upper()
        if not name or not city or not re.fullmatch("[A-Z]{2}", state):
            raise ValueError("Enter the area name, city and two-letter state.")
        team_name = available_name(session, name, identifier, not identifier)
        track_directory_changes(session, "Save BET area")
        if not team:
            team = Team(team_type=GROUP, active=True)
            session.add(team)
        team.team_name, team.city, team.state = team_name, city, state
        team.active = True
        session.flush()
        if action in ("create", "reactivate"):
            members = data.get("members", [])
            eligible = technicians(session)
            if (not isinstance(members, list) or len(members) > 2 or any(
                    type(key) is not int or key not in eligible for key in members) or len(members) != len(set(members))):
                raise ValueError("Choose up to two different active Brand Enhancement technicians.")
            color = field("color", 7)
            if not re.fullmatch("#[a-fA-F0-9]{6}", color):
                raise ValueError("Choose a valid area color.")
            session.add(MapArea(area_name=name, area_type=GROUP, team_id=team.id,
                                employee_id=members[0] if members else None, team_members=json.dumps(members),
                                assignment_type=GROUPS[GROUP]["default_assignment"], home_base=field("base", 255),
                                color=color, active=True, assigned_store_ids="[]",
                                geometry_json=json.dumps({"type": "Polygon", "coordinates": [[]]})))
            message = f"{team_name} {'reactivated' if action == 'reactivate' else 'created'}. Edit its boundary or assign stores on the map."
        else:
            message = f"Saved team details for {name}."
    session.add(AuditLog(action_type="BET area " + action, table_name="teams", record_id=team.id,
                         description=f"{actor}: {message}"))
    return {"message": message}
