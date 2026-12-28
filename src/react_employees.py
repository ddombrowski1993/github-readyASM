"""Workspace employee profiles and form options."""
from datetime import date, datetime
from hashlib import sha256

import pandas as pd
from sqlalchemy import and_, or_, select, text

from src.react_undo import track_directory_changes
from src.employee_deactivation import deactivate_employee, technician_assignment_config
from src.models import AuditLog, Employee, MapArea, Store, Team
from src.record_dependencies import employee_dependency_counts, related_record_count
from src.pmt_redistribution import PMT_TRANSFER_MODES, apply_pmt_removal_plan, build_pmt_removal_preview
from src.react_stores import coordinates, workspace_geocoder
from src.react_territories import TerritoryConflict

ROLES = ("Brand Enhancement", "PMT", "Calibration")
TEAM_TYPES = (*ROLES, "Deferred Work", "Other")
# Maps and schedules share the teams table, including legacy single-person
# destinations. Only deliberate pairings belong in the employee directory.
DIRECTORY_IDS = """
    select t.id from teams t
    join public.app_metadata m on m.metadata_key='hybrid.employee-team.'||current_schema()||'.'||t.id
        and m.metadata_value=t.created_at::text
    join employees e on e.team_id=t.id and e.active
    where t.active group by t.id having count(*) >= 2
"""
# A staffed crew may temporarily fall below the pairing threshold. Keep it
# editable when its stores still need coverage, without making it available
# for ordinary profile assignments or exposing legacy assignment destinations.
EDITABLE_TEAMS = DIRECTORY_IDS + """
    union
    select t.id from teams t
    join public.app_metadata m on m.metadata_key='hybrid.employee-team.'||current_schema()||'.'||t.id
        and m.metadata_value=t.created_at::text
    where t.active and t.team_type='Brand Enhancement' and exists (
        select 1 from stores s where s.active and s.assigned_brand_team_id=t.id
    )
"""
FIELDS = ("first_name", "last_name", "employee_number", "phone", "email", "truck_number",
          "home_address", "home_city", "home_state", "home_zip", "notes", "inactive_reason")
BET_TEAM = or_(Team.team_type == "Brand Enhancement",
               and_(or_(Team.team_type.in_(("", "Other")), Team.team_type.is_(None)),
                    select(Store.id).where(Store.active.is_(True), Store.assigned_brand_team_id == Team.id).exists()))
EMPLOYEE_EXPORT_COLUMNS = """full_name, employee_number, role, team_name, phone, email,
    truck_number, home_city, home_state, home_latitude, home_longitude, active"""
EMPLOYEE_LIST = f"""
    select e.id, e.full_name, e.employee_number, e.role, t.team_name, e.phone, e.email,
           e.truck_number, e.home_city, e.home_state, e.home_latitude, e.home_longitude,
           e.active, ds.store_number as drop_ship_store, e.inactive_reason, e.updated_at
    from employees e left join teams t on t.id = e.team_id and t.id in ({DIRECTORY_IDS})
    left join stores ds on ds.id = e.drop_ship_store_id
"""


def missing_home_query():
    return select(Employee).where(
        Employee.active.is_(True), text("nullif(trim(employees.home_address), '') is not null"),
        or_(Employee.home_latitude.is_(None), Employee.home_longitude.is_(None)))


def home_candidate(employee):
    address = [getattr(employee, "home_" + key) or "" for key in ("address", "city", "state", "zip")]
    version = sha256(repr((employee.id, address, employee.home_latitude, employee.home_longitude,
                           employee.updated_at)).encode()).hexdigest()
    return {"id": employee.id, "name": employee.full_name, "address": address,
            "latitude": employee.home_latitude, "longitude": employee.home_longitude, "version": version}


def repair_home(session, actor, identifier, payload):
    query = missing_home_query().where(Employee.id == identifier)

    def checked(statement):
        employee = session.scalar(statement)
        if employee is None or home_candidate(employee)["version"] != payload.get("version"):
            raise TerritoryConflict("This employee changed. Refresh the list before retrying.")
        return employee

    candidate = home_candidate(checked(query))
    if payload.get("method") == "lookup":
        match, attempts = workspace_geocoder(session)(*candidate["address"], return_diagnostics=True)
        if not match:
            return {"saved": False, "attempts": [
                {"source": item["Attempt"], "result": "Lookup failed" if item["Result"].startswith("Error:")
                 else "No match"} for item in attempts]}
        point = coordinates(match, required=True)
        quality = match.get("match_quality") or "Address lookup"
    elif payload.get("method") == "manual":
        point = coordinates(payload, required=True)
        quality = "Manual entry"
    else:
        raise ValueError("Choose address lookup or manual entry.")
    if point == (0, 0):
        raise ValueError("Enter the employee’s home coordinates.")
    employee = checked(query.with_for_update().execution_options(populate_existing=True))
    employee.home_latitude, employee.home_longitude = point
    session.add(AuditLog(action_type="employee coordinates updated", table_name="employees",
                         description=f"{actor} updated home coordinates for employee {identifier} ({quality})."))
    return {"saved": True, "quality": quality, "latitude": point[0], "longitude": point[1]}


def employee_register(session, filters, page, order="active desc, full_name, id"):
    source = f"""
        from ({EMPLOYEE_LIST}) as employee_list
        where (:activity <> 'inactive' or active is false)
          and (:activity <> 'active' or active is true)
          and (:role = '' or role = :role)
          and (:team = '' or team_name = :team)
          and (:query = '' or strpos(lower(concat_ws(' ', id, full_name, employee_number, role, team_name,
                phone, email, truck_number, home_city, home_state, home_latitude, home_longitude, active,
                drop_ship_store, inactive_reason)), lower(:query)) > 0)
    """
    order = "order by " + order
    if page is None:
        return pd.read_sql_query(text(f"select id, {EMPLOYEE_EXPORT_COLUMNS}, drop_ship_store {source} {order}"),
                                 session.connection(), params=filters)
    total = session.scalar(text(f"select count(*) {source}"), filters)
    rows = session.execute(text(f"""
        select *
        {source} {order} limit 25 offset :offset
    """), {**filters, "offset": (page - 1) * 25}).mappings()
    choices = session.execute(text(f"""
        select array_agg(distinct e.role order by e.role) as roles,
               array_agg(distinct t.team_name order by t.team_name) as teams
        from employees e left join teams t on t.id = e.team_id and t.id in ({DIRECTORY_IDS})
        where (:activity <> 'inactive' or e.active is false)
          and (:activity <> 'active' or e.active is true)
    """), filters).mappings().one()
    records = [dict(row) for row in rows]
    inactive = [row for row in records if not row["active"]]
    counts = employee_dependency_counts(session, [row["id"] for row in inactive])
    for row in inactive:
        row["related_records_count"] = counts.get(row["id"], 0)
    return {"rows": records, "total": total, "page_size": 25,
            "options": {key: [item for item in (values or []) if item] for key, values in choices.items()}}


def import_employee_workbook(session, schema, actor, mapped, mode, geocode, default_role):
    from src.imports import import_employees

    if "full_name" not in mapped or not mapped["full_name"].str.strip().ne("").any():
        raise ValueError("Map an employee name column or both first and last name columns.")
    if default_role not in ("", *ROLES):
        raise ValueError("Choose a valid default employee role.")
    if not session.scalar(text("select pg_try_advisory_xact_lock(hashtext(:key))"),
                          {"key": "employee-import:" + schema}):
        raise TerritoryConflict("Another employee workbook is being imported here.")
    track_directory_changes(session, "Employee workbook import")
    result = import_employees(mapped, update_mode=mode, geocode_missing=geocode, default_role=default_role,
                              workspace_session=session, locate=workspace_geocoder(session) if geocode else None)
    session.add(AuditLog(action_type="employee import completed", table_name="employees",
                         description=f'{actor}: {result["created"]} created, {result["updated"]} updated, '
                                     f'{result["skipped"]} skipped.'))
    return result


def managed_employee_queue(engine, accounts, user_id, query, params):
    from src.react_workflows import managed_workspace_frame

    frame, unavailable = managed_workspace_frame(
        engine, accounts, user_id,
        f"select {EMPLOYEE_EXPORT_COLUMNS} from ({EMPLOYEE_LIST}) as employee_list order by active desc, full_name",
        {"employees", "teams", "stores"},
    )
    totals = {"areas": 0, "active": 0, "pmt": 0, "calibration": 0, "unavailable": unavailable}
    if frame.empty:
        return frame, totals, {"roles": []}
    active = frame["active"].eq(True)
    totals.update(areas=frame["Managed Area"].nunique(), active=int(active.sum()),
                  pmt=int((active & frame["role"].eq("PMT")).sum()),
                  calibration=int((active & frame["role"].eq("Calibration")).sum()))
    roles = sorted(frame["role"].dropna().unique().tolist())
    if params.get("role"):
        frame = frame[frame["role"].eq(params["role"])]
    if query:
        frame = frame[frame.fillna("").astype(str).apply(
            lambda column: column.str.contains(query, case=False, regex=False)
        ).any(axis=1)]
    return frame, totals, {"roles": roles}


def clearing_impact(session, employee):
    config = technician_assignment_config(employee.role)
    if not config:
        return {"assignment_count": 0}
    stores = session.execute(select(Store.id, Store.active, getattr(Store, config["team_field"]), Store.updated_at)
                             .where(getattr(Store, config["employee_field"]) == employee.id)
                             .order_by(Store.id)).all()
    areas = session.execute(select(MapArea.id, MapArea.active, MapArea.updated_at).where(
        MapArea.area_type == employee.role, MapArea.employee_id == employee.id).order_by(MapArea.id)).all()
    teams = session.execute(select(Team.id, Team.active, Team.updated_at).where(
        Team.team_name == employee.full_name, Team.team_type == employee.role).order_by(Team.id)).all()
    active = sum(bool(row.active) for row in stores)
    return {"assignment_count": active, "inactive_store_count": len(stores) - active,
            "area_count": len(areas), "assignment_version": sha256(
                repr((employee.id, employee.role, stores, areas, teams)).encode()).hexdigest()}


def employee_form(session, identifier):
    employee = session.get(Employee, identifier) if identifier is not None else None
    if identifier is not None and employee is None:
        return None
    team = employee.team_id if employee else None
    store = employee.drop_ship_store_id if employee else None
    teams = session.scalars(select(Team).where(or_(BET_TEAM, Team.id == team),
                                              Team.id.in_(text(DIRECTORY_IDS))).order_by(Team.team_name)).all()
    stores = session.scalars(select(Store).where(or_(Store.active.is_(True), Store.id == store)).order_by(Store.store_number))
    profile = None
    if employee:
        profile = {key: getattr(employee, key) for key in (*FIELDS, "role", "team_id", "drop_ship_store_id",
                   "base_city", "base_state", "base_latitude", "base_longitude",
                   "hire_date", "home_latitude", "home_longitude", "monthly_pmt_store_target", "active", "updated_at")}
        names = employee.full_name.split(maxsplit=1)
        for index, field in enumerate(("first_name", "last_name")):
            profile[field] = profile[field] or (names[index] if len(names) > index else "")
        profile.update(clearing_impact(session, employee))
        if not any(t.id == team for t in teams):
            profile["team_id"] = None
        if not employee.active:
            profile["related_records_count"] = related_employee_count(session, employee.id)
    return {
        "employee": profile,
        "roles": list(dict.fromkeys([*ROLES, *([employee.role] if employee and employee.role else [])])),
        "teams": [{"value": str(row.id), "label": row.team_name} for row in teams],
        "stores": [{"value": str(row.id), "label": " · ".join(filter(None, (
            row.store_number, row.store_name, ", ".join(filter(None, (row.city, row.state))),
        )))} for row in stores],
    }


def related_identifier(value):
    if value in ("", None):
        return None
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 9:
        raise ValueError("Choose a valid team or drop ship store.")
    return int(value)


def save_profile(session, identifier, payload, actor):
    employee = session.scalar(select(Employee).where(Employee.id == identifier).with_for_update()) if identifier is not None else None
    if identifier is not None and employee is None:
        return None
    if employee and (not employee.updated_at or employee.updated_at.isoformat() != payload.get("version")):
        raise TerritoryConflict("This employee changed. Reload the form before saving.")
    values = {}
    for key in FIELDS:
        value = payload.get(key, "")
        limit = getattr(Employee.__table__.c[key].type, "length", None) or 8000
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Enter valid {key.replace('_', ' ')} text.")
        values[key] = value.strip() or None
    full_name = " ".join(value for value in (values["first_name"], values["last_name"]) if value)
    if not full_name:
        raise ValueError("Enter a first or last name.")
    role = payload.get("role")
    if role not in ROLES and not (employee and employee.role and role == employee.role):
        raise ValueError("Choose an employee role.")
    team = related_identifier(payload.get("team_id"))
    allowed_team = team is not None and (employee and employee.team_id == team or
        session.scalar(select(Team.id).where(Team.id == team, BET_TEAM, Team.id.in_(text(DIRECTORY_IDS)))))
    if team is not None and (role != "Brand Enhancement" or not allowed_team):
        raise ValueError("Choose a Brand Enhancement team from this workspace.")
    if employee and role == employee.role and employee.team_id and team is None:
        # An unrelated profile edit must not clear a hidden assignment destination.
        if role != "Brand Enhancement" or not session.scalar(select(Team.id).where(
                Team.id == employee.team_id, Team.id.in_(text(DIRECTORY_IDS)))):
            team = employee.team_id
    store = related_identifier(payload.get("drop_ship_store_id"))
    existing_store = session.get(Store, store) if store is not None else None
    if store is not None and (not existing_store or (not existing_store.active and not (employee and employee.drop_ship_store_id == store))):
        raise ValueError("Choose an active drop ship store from this workspace.")
    try:
        hire_date = date.fromisoformat(payload["hire_date"]) if payload.get("hire_date") else None
        target = payload.get("monthly_pmt_store_target", "10")
        if not isinstance(target, str) or not target.isdecimal() or len(target) > 3 or not 1 <= int(target) <= 100:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError("Enter a valid hire date and a monthly target from 1 to 100.") from None
    latitude, longitude = coordinates({"latitude": payload.get("home_latitude"), "longitude": payload.get("home_longitude")}, required=False)
    active = employee.active if employee else payload.get("active", True)
    if type(active) is not bool:
        raise ValueError("Choose a valid employee status.")
    values.update(full_name=full_name, role=role, team_id=team, drop_ship_store_id=store, hire_date=hire_date,
                  monthly_pmt_store_target=int(target), home_latitude=latitude, home_longitude=longitude,
                  active=active, inactive_reason=None if active else values["inactive_reason"])
    if "base_city" in payload or "base_state" in payload:
        city, state = payload.get("base_city"), payload.get("base_state")
        if not isinstance(city, str) or not isinstance(state, str) or len(city.strip()) > 120:
            raise ValueError("Enter a valid main nearby city and state.")
        city, state = city.strip(), state.strip().upper()
        previous = (employee.base_city or "", employee.base_state or "") if employee else ("", "")
        if (city, state) != previous:
            if (city or state) and (not city or len(state) != 2 or not state.isascii() or not state.isalpha()):
                raise ValueError("Enter a main nearby city and two-letter state together.")
            result = workspace_geocoder(session)("", city, state, "") if city else None
            values.update(base_city=city or None, base_state=state or None,
                          base_latitude=result["latitude"] if result else None,
                          base_longitude=result["longitude"] if result else None)
    map_profile = payload.get("map_profile") is True
    if map_profile and not employee and session.scalar(select(Employee.id).where(
        Employee.role == role, or_(Employee.full_name == full_name,
                                    Employee.email == values["email"] if values["email"] else False)
    )):
        raise TerritoryConflict("A matching technician exists. Open their profile to edit or reactivate them.")
    track_directory_changes(session, "Employee profile saved")
    if employee is None:
        employee = Employee(**values)
        session.add(employee)
    else:
        for key, value in values.items():
            setattr(employee, key, value)
    session.flush()
    session.add(AuditLog(action_type="employee updated" if identifier is not None else "employee added",
                         table_name="employees", record_id=employee.id, description=f"{full_name}; saved by {actor}."))
    return {"id": employee.id}


def change_employee_status(session, identifier, payload, actor):
    employee = session.scalar(select(Employee).where(Employee.id == identifier).with_for_update())
    if employee is None:
        return None
    if not employee.updated_at or payload.get("version") != employee.updated_at.isoformat():
        raise TerritoryConflict("This employee changed. Reload the form before changing status.")
    activate = payload.get("active")
    unassign = payload.get("unassign", False)
    reason = payload.get("reason", "")
    if type(activate) is not bool or type(unassign) is not bool or not isinstance(reason, str) or len(reason) > 8000:
        raise ValueError("Choose a valid status and enter a reason of up to 8,000 characters.")
    if employee.active == activate:
        raise TerritoryConflict("The employee already has this status.")
    if unassign:
        if activate or not technician_assignment_config(employee.role) or payload.get("confirm_unassign") is not True:
            raise ValueError("Confirm clearing the employee’s eligible store assignments.")
        session.execute(text("lock table stores, map_areas, teams in share row exclusive mode nowait"))
        impact = clearing_impact(session, employee)
        if (impact["assignment_count"] != payload.get("assignment_count")
                or impact["assignment_version"] != payload.get("assignment_version")):
            raise TerritoryConflict("Store assignments or areas changed. Reload before continuing.")
    track_directory_changes(session, "Employee status changed")
    cleared = 0
    if activate:
        employee.active = True
        employee.inactive_reason = ""
    else:
        _, cleared = deactivate_employee(session, identifier, reason.strip(), unassign_stores=unassign)
    session.add(AuditLog(action_type="employee reactivated" if activate else "employee marked inactive",
                         table_name="employees", record_id=identifier,
                         description=f"{employee.full_name}; {cleared} assignments cleared; changed by {actor}."))
    return {"id": identifier, "cleared": cleared, "active": activate}


def pmt_transfer(session, identifier, payload, actor=None):
    mode = payload.get("mode", "unassigned")
    split = payload.get("split", "3")
    if not isinstance(mode, str) or mode not in PMT_TRANSFER_MODES or split not in ("2", "3", "4", "5"):
        raise ValueError("Choose a valid PMT redistribution option.")
    if actor is not None:
        session.execute(select(Employee.id).where(Employee.role == "PMT").order_by(Employee.id).with_for_update()).all()
    query = select(Employee).where(Employee.id == identifier)
    employee = session.scalar(query)
    if not employee or employee.role != "PMT":
        raise LookupError("PMT technician not found.")
    if actor is not None:
        session.execute(select(Store.id).where(Store.assigned_pmt_employee_id == identifier).order_by(Store.id).with_for_update()).all()
    preview, summary, error = build_pmt_removal_preview(session, identifier, PMT_TRANSFER_MODES[mode], int(split))
    if error:
        raise ValueError(error)
    key = sha256(f"{identifier}:{employee.updated_at}:{mode}:{split}:{preview.to_json()}:{summary.to_json()}".encode()).hexdigest()
    if actor is None:
        return preview, summary, key
    if payload.get("confirm") is not True or payload.get("preview") != key:
        raise TerritoryConflict("Review the current PMT transfer preview and confirm before applying.")
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 8000:
        raise ValueError("Enter a reason of up to 8,000 characters.")
    track_directory_changes(session, "PMT territory redistributed")
    result = apply_pmt_removal_plan(session, identifier, preview, reason.strip(), transfer_schedule=False)
    session.add(AuditLog(action_type="pmt technician removed and territory redistributed",
                         table_name="employees", record_id=identifier,
                         description=f"{employee.full_name}; {mode}; {result}; changed by {actor}."))
    return result


def related_employee_count(session, identifier):
    return related_record_count(session, "employees", identifier)


def delete_inactive_employee(session, identifier, payload, actor):
    if payload.get("confirmation") != "DELETE":
        raise ValueError("Type DELETE to confirm permanent deletion.")
    employee = session.scalar(select(Employee).where(Employee.id == identifier).with_for_update())
    if employee is None:
        return None
    if not employee.updated_at or payload.get("version") != employee.updated_at.isoformat() or employee.active:
        raise TerritoryConflict("Only a current inactive employee record can be permanently deleted.")
    if related_employee_count(session, identifier):
        raise TerritoryConflict("This employee has related records. Keep the employee inactive to preserve their history.")
    track_directory_changes(session, "Inactive employee permanently deleted")
    session.delete(employee)
    session.add(AuditLog(action_type="employee permanently deleted", table_name="employees", record_id=identifier,
                         description=f"{employee.full_name}; deleted by {actor}."))
    return {"id": identifier}


def roster_version(people):
    return sha256(repr([(p.id, p.team_id, p.updated_at) for p in people]).encode()).hexdigest()


def list_teams(session, calibration=False):
    scope = Team.team_type == "Calibration" if calibration else Team.id.in_(text(EDITABLE_TEAMS))
    rows = session.scalars(select(Team).where(scope).order_by(Team.team_name, Team.id))
    fields = ("id", "team_name", "team_type", "city", "state", "notes", "active", "updated_at")
    result = {"rows": [{field: getattr(row, field) for field in fields} for row in rows], "types": TEAM_TYPES}
    if not calibration:
        people = session.scalars(select(Employee).where(Employee.active.is_(True)).order_by(Employee.id)).all()
        result["roster_version"] = roster_version(people)
        result["people"] = [dict(id=p.id, name=p.full_name, role=p.role, number=p.employee_number,
                                 team_id=p.team_id) for p in people]
        for row in result["rows"]:
            row["members"] = [p.id for p in people if p.team_id == row["id"]]
    return result


def save_team(session, identifier, payload, actor):
    calibration_area = payload.get("calibration_area") is True
    team = session.scalar(select(Team).where(Team.id == identifier).with_for_update()) if identifier is not None else None
    if identifier is not None and team is None:
        return None
    if team and (not team.updated_at or payload.get("version") != team.updated_at.isoformat()):
        raise TerritoryConflict("This team changed. Reload it before saving.")
    fields = {"team_name": 120, "city": 120, "state": 20, "notes": 8000}
    values = {}
    for field, limit in fields.items():
        value = payload.get(field, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Enter valid {field.replace('_', ' ')} text.")
        values[field] = value.strip()
    team_type = payload.get("team_type")
    if not values["team_name"] or (team_type not in TEAM_TYPES and not (team and team_type == team.team_type)):
        raise ValueError("Enter a team name and choose a team type.")
    values["team_type"] = team_type
    if not calibration_area:
        members = payload.get("members")
        if (not isinstance(members, list) or any(type(i) is not int for i in members)
                or len(members) < 2 or len(set(members)) != len(members)):
            raise ValueError("Choose at least two different active employees.")
        people = session.scalars(select(Employee).where(Employee.active.is_(True))
                                 .order_by(Employee.id).with_for_update()).all()
        if not set(members).issubset(p.id for p in people):
            raise ValueError("Choose only active employees in this workspace.")
        if payload.get("roster_version") != roster_version(people):
            raise TerritoryConflict("Employee membership changed. Refresh Teams and review your selection.")
        directory = set(session.scalars(text(EDITABLE_TEAMS)))
        if team and team.id not in directory:
            raise TerritoryConflict("Open a current employee team before editing.")
        if any(p.id in members and p.team_id in directory and p.team_id != identifier for p in people):
            raise TerritoryConflict("Remove the employee from their current team before pairing them again.")
        if any(p.full_name.casefold() == values["team_name"].casefold() for p in people):
            raise ValueError("Choose a team name different from an individual employee's name.")
    if calibration_area:
        if team_type != "Calibration" or (team and team.team_type != "Calibration"):
            raise ValueError("Choose a Calibration team. Other service teams cannot be converted here.")
        state = values["state"]
        if not values["city"] or len(state) != 2 or not state.isascii() or not state.isalpha():
            raise ValueError("Enter a city and two-letter state for the Calibration area.")
        values["state"] = state.upper()
        if team and not team.active and payload.get("reactivate") is not True:
            raise ValueError("Confirm reactivation before saving this team.")
        if team and not values["notes"]:
            values["notes"] = team.notes
    track_directory_changes(session, "Team saved")
    if team is None:
        team = Team(**values, active=True)
        session.add(team)
    else:
        for field, value in values.items():
            setattr(team, field, value)
    team.updated_at = datetime.utcnow()
    session.flush()
    if not calibration_area:
        if identifier is None:
            session.execute(text("""
                insert into public.app_metadata(metadata_key,metadata_value,updated_at)
                select 'hybrid.employee-team.'||current_schema()||'.'||id,created_at::text,now()
                from teams where id=:id
                on conflict(metadata_key) do update set metadata_value=excluded.metadata_value,updated_at=now()
            """), {"id":team.id})
        for person in people:
            if person.id in members:
                person.team_id = team.id
            elif person.team_id == team.id:
                person.team_id = None
    if calibration_area:
        from src.maps import stable_color

        team.active = True
        area = session.scalar(select(MapArea).where(
            MapArea.team_id == team.id, MapArea.area_type == "Calibration", MapArea.active.is_(True)
        ).order_by(MapArea.id).with_for_update())
        if area is None:
            area = MapArea(team_id=team.id, area_type="Calibration", active=True, team_members="[]",
                           geometry_json='{"type":"Polygon","coordinates":[[]]}', assigned_store_ids="[]",
                           color=stable_color(team.team_name))
            session.add(area)
        area.area_name = team.team_name
        area.home_base = f"{team.city}, {team.state}"
        area.assignment_type = "Calibration area"
    session.add(AuditLog(action_type="team updated" if identifier is not None else "team added",
                         table_name="teams", record_id=team.id, description=f"{team.team_name}; saved by {actor}."))
    return {"id": team.id}
