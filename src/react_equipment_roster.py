"""Resolve reporting identities without altering the snapshot or historical credit."""
from collections import defaultdict

from sqlalchemy import select

from src import equipment_reporting as metrics
from src.models import Employee
from src.territory_assignments import ROLE_MATCHES, employee_role_matches

ACTIVE = "Active technicians"
HISTORICAL = "Historical technicians (include inactive)"
POPULATIONS = [ACTIVE, HISTORICAL, "Field and unverified assignees (exclude management-held)",
               "Verified field technicians only", "Include management-held assignments"]


def identify(session, frame, config):
    # Configured aliases point from scheduled names to reported names.
    aliases = config.get("aliases") or {}
    matches = defaultdict(dict)
    for row in session.execute(select(Employee.id, Employee.full_name, Employee.employee_number,
                                      Employee.role, Employee.active)):
        name = metrics.person_key(row.full_name)
        for key in {name, aliases.get(name), metrics.person_key(row.employee_number)} - {"", None}:
            matches[key][row.id] = row
    states, identities, names = {}, {}, {}
    for key in frame["technician_key"].unique():
        candidates = matches.get(metrics.person_key(key), {})
        if len(candidates) != 1:
            states[key] = "Ambiguous" if candidates else "Unmatched"
            continue
        employee = next(iter(candidates.values()))
        if not any(employee_role_matches(employee.role, service) for service in ROLE_MATCHES):
            states[key] = "Other role"
            continue
        states[key] = "Active" if employee.active else "Inactive"
        identities[key] = employee.id
        names[key] = employee.full_name
    return frame.assign(directory_state=frame.technician_key.map(states),
                        directory_id=frame.technician_key.map(identities),
                        directory_name=frame.technician_key.map(names))


def ranking(frame, mode):
    if mode not in POPULATIONS:
        raise ValueError("Choose a valid technician population.")
    if mode not in (ACTIVE, HISTORICAL):
        return metrics.assignee_population(frame, mode)
    included = ["Active", "Inactive"] if mode == HISTORICAL else ["Active"]
    rows = frame[frame.directory_state.isin(included) & frame.staffing_contributor].copy()
    rows["technician_key"] = rows.directory_id.astype(int).astype(str)
    rows["technician"] = rows.directory_name
    return metrics.assignee_population(rows, mode)


def release_labels(session, frame, config):
    """Map unambiguous reporting aliases to one label while keeping source rows intact."""
    identities = identify(session, frame[["technician_key", "technician", "is_person"]].drop_duplicates(), config)
    resolved = identities.directory_id.notna() & identities.is_person
    labels = identities.technician.copy()
    labels.loc[resolved] = identities.loc[resolved, "directory_name"]
    # Two different employee numbers can identify different technicians of the same name.
    counts = identities[resolved].groupby("directory_name")["directory_id"].nunique()
    ambiguous = resolved & labels.isin(counts[counts.gt(1)].index)
    for index in identities.index[ambiguous]:
        labels.loc[index] += f" (#{int(identities.at[index, 'directory_id'])})"
    return dict(zip(identities.technician_key, labels))
