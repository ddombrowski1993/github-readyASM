"""Brand Enhancement team administration for the workspace map."""
from hashlib import sha256
import json
import re

from sqlalchemy import select, text

from src.database import write_undo_snapshot
from src.models import AuditLog, Employee, MapArea, Store, Team
from src.react_employees import BET_TEAM
from src.react_territories import TerritoryConflict
from src.territory_assignments import GROUPS, employee_role_matches

GROUP = "Brand Enhancement"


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
    return {"rows": rows, "technicians": [{"value": str(key), "label": name}
                                         for key, name in technicians(session).items()]}


def change(session, data, actor, identifier):
    action = data.get("action")
    if action not in ("create", "rename", "retire") or (not identifier and action != "create"):
        raise ValueError("Choose a Brand Enhancement team action.")
    session.execute(text("lock table teams, stores, map_areas in share row exclusive mode nowait"))
    team = None
    if identifier:
        current = next((row for row in roster(session)["rows"] if row["id"] == identifier), None)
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
        write_undo_snapshot(session.connection(), ["teams", "stores", "map_areas"], "Retire BET area")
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
        if session.scalar(select(Team.id).where(Team.team_name == name, Team.id != identifier)):
            raise TerritoryConflict("A team already uses that name. Choose the existing team or a different name.")
        write_undo_snapshot(session.connection(), ["teams", "map_areas"], "Save BET area")
        if not team:
            team = Team(team_type=GROUP, active=True)
            session.add(team)
        team.team_name, team.city, team.state = name, city, state
        session.flush()
        if action == "create":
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
            message = f"{name} created. Edit its boundary or assign stores on the map."
        else:
            message = f"Saved team details for {name}."
    session.add(AuditLog(action_type="BET area " + action, table_name="teams", record_id=team.id,
                         description=f"{actor}: {message}"))
    return {"message": message}
