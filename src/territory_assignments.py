"""Shared assignment conventions and PMT history for both interfaces."""
import re
from datetime import datetime

import pandas as pd
from sqlalchemy.orm import object_session

from src.models import Employee, PMTAssignmentChange, Team


GROUPS = {
    "Brand Enhancement": {
        "team_field": "assigned_brand_team_id",
        "employee_field": "assigned_brand_employee_id",
        "label": "Brand Enhancement",
        "default_assignment": "Brand Enhancement area",
    },
    "PMT": {
        "team_field": "assigned_pmt_team_id",
        "employee_field": "assigned_pmt_employee_id",
        "label": "PMT",
        "default_assignment": "PMT area",
    },
    "Calibration": {
        "team_field": "assigned_calibration_team_id",
        "employee_field": "assigned_calibration_employee_id",
        "label": "Calibration",
        "default_assignment": "Calibration area",
    },
}


ROLE_MATCHES = {
    "PMT": {"pmt", "pm technician", "pmt technician", "preventive maintenance technician", "preventative maintenance technician"},
    "Brand Enhancement": {"brand", "brand enhancement", "brand enhancement technician", "brand technician", "bet", "afm"},
    "Calibration": {"calibration", "calibration technician", "cal tech", "calibration tech"},
}


def normalize_employee_id(value):
    if value in ("", None) or pd.isna(value):
        return None
    try:
        return int(value)
    except Exception:
        return None


def technician_name_from_id(session, employee_id):
    employee_id = normalize_employee_id(employee_id)
    if employee_id is None:
        return "Unassigned"
    employee = session.get(Employee, int(employee_id)) if session else None
    return employee.full_name if employee else f"Employee {employee_id}"


def record_pmt_assignment_change(
    session,
    store,
    previous_employee_id,
    new_employee_id,
    change_source,
    change_action,
    batch_id=None,
    *, actor="",
):
    previous_employee_id = normalize_employee_id(previous_employee_id)
    new_employee_id = normalize_employee_id(new_employee_id)
    if previous_employee_id == new_employee_id:
        return False
    session.add(
        PMTAssignmentChange(
            store_id=int(store.id),
            store_number=store.store_number,
            city=store.city,
            state=store.state,
            previous_employee_id=previous_employee_id,
            previous_technician=technician_name_from_id(session, previous_employee_id),
            new_employee_id=new_employee_id,
            new_technician=technician_name_from_id(session, new_employee_id),
            changed_at=datetime.utcnow(),
            changed_by=actor,
            change_source=change_source,
            change_action=change_action,
            batch_id=batch_id,
        )
    )
    return True


def apply_pmt_assignment_change(store, employee_id, team_id, change_source, change_action="Reassigned", batch_id=None, *, actor=""):
    session = object_session(store)
    if session is None:
        raise RuntimeError("PMT assignment changes must be made on a session-bound Store.")
    previous_employee_id = getattr(store, "assigned_pmt_employee_id", None)
    new_employee_id = normalize_employee_id(employee_id)
    store.assigned_pmt_employee_id = new_employee_id
    store.assigned_pmt_team_id = int(team_id) if team_id else None
    return record_pmt_assignment_change(
        session,
        store,
        previous_employee_id,
        new_employee_id,
        change_source,
        change_action,
        batch_id,
        actor=actor,
    )


def employee_role_matches(role, group):
    normalized = re.sub(r"\s+", " ", str(role or "").strip().lower())
    if not normalized:
        return False
    return normalized in ROLE_MATCHES.get(group, {str(group).lower()})


def ensure_technician_team(session, employee, role):
    team = session.query(Team).filter(Team.team_name == employee.full_name, Team.team_type == role).first() if employee else None
    if employee and not team:
        team = session.query(Team).filter(Team.team_name == employee.full_name).first()
    if employee and not team:
        team = Team(team_name=employee.full_name, team_type=role, city=employee.home_city or "", state=employee.home_state or "", active=True)
        session.add(team)
        session.flush()
    elif team:
        if not team.team_type or team.team_type == "Other":
            team.team_type = role
        team.active = True
    return team
