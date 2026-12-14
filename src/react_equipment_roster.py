"""Resolve reporting identities without altering the snapshot or historical credit."""
from collections import Counter, defaultdict
import unicodedata

from sqlalchemy import select

from src import equipment_reporting as metrics
from src import equipment_reporting_store as equipment_storage
from src.models import Employee
from src.territory_assignments import ROLE_MATCHES, employee_role_matches

ACTIVE = "Active technicians"
HISTORICAL = "Historical technicians (include inactive)"
POPULATIONS = [ACTIVE, HISTORICAL, "Field and unverified assignees (exclude management-held)",
               "Verified field technicians only", "Include management-held assignments"]


def name_key(value):
    # Only normalize formatting. Unapproved spellings remain separate for review.
    key = unicodedata.normalize("NFKC", metrics.person_key(value)).replace("’", "'")
    if key.count(",") == 1:
        last, first = key.split(",")
        key = metrics.person_key(first + " " + last)
    return key


def directory(session):
    records = session.execute(select(Employee.id, Employee.full_name, Employee.employee_number,
                                     Employee.role, Employee.active)).all()
    counts = Counter(name_key(row.full_name) for row in records)
    labels = {row.id: f"{row.full_name} (#{row.id})" for row in records if counts[name_key(row.full_name)] > 1}
    return records, labels


def directory_index(session, config):
    # Configured aliases point from scheduled names to reported names.
    aliases = {name_key(key): name_key(value) for key, value in (config.get("aliases") or {}).items()}
    matches = defaultdict(dict)
    records, labels = directory(session)
    for row in records:
        name = name_key(row.full_name)
        for key in {name, aliases.get(name), name_key(row.employee_number)} - {"", None}:
            matches[key][row.id] = row
    return matches, labels


def service_role(role):
    return any(employee_role_matches(role, service) for service in ROLE_MATCHES)


def reporting_roles(index, keys):
    """Use the same unique identity for role classification and completion credit."""
    matches, _ = index
    roles = {}
    for key in keys:
        candidates = matches.get(name_key(key), {})
        if len(candidates) != 1:
            continue
        role = next(iter(candidates.values())).role or ""
        if service_role(role):
            role = "Field Technician"
        elif role.strip().casefold() in {"asm", "rsm"}:
            role = "Manager"
        roles[key] = role
    return roles


def resolver(session, config, *, index=None):
    matches, labels = index or directory_index(session, config)
    overrides = {metrics.person_key(key):value for key,value in (config.get("assignee_classifications") or {}).items()}

    def resolve(key):
        candidates = matches.get(name_key(key), {})
        if len(candidates) != 1:
            return ("Ambiguous" if candidates else "Unmatched"), None, None
        employee = next(iter(candidates.values()))
        if (not service_role(employee.role)
                or overrides.get(key) not in (None, "Field Technician", "Unverified Assignee")):
            return "Other role", None, None
        return ("Active" if employee.active else "Inactive"), employee.id, labels.get(employee.id, employee.full_name)

    return resolve


def identify(session, frame, config, index=None):
    resolve = resolver(session, config, index=index)
    states, identities, names = {}, {}, {}
    for key in frame["technician_key"].unique():
        states[key], identities[key], names[key] = resolve(key)
    return frame.assign(directory_state=frame.technician_key.map(states),
                        directory_id=frame.technician_key.map(identities),
                        directory_name=frame.technician_key.map(names))


def reconcile(session, frame, config, *, index=None):
    """One reporting identity for summaries, release cells, schedules and downloads.

    Preserve the reported spelling and never write the resolved name to the snapshot.
    Resolve only person rows, after any administrator classifications have been applied.
    """
    rows = identify(session, frame, config, index)
    rows["reported_technician"] = rows.get("reported_technician", rows.technician)
    resolved = rows.directory_id.notna() & rows.is_person
    if "assignee_class" in rows:
        resolved &= rows.staffing_contributor
    rows.loc[resolved, "technician"] = rows.loc[resolved, "directory_name"]
    names = rows.loc[resolved, ["technician_key","technician"]].drop_duplicates()
    canonical = dict(zip(names.technician_key, names.technician.map(metrics.person_key)))
    rows.loc[resolved, "technician_key"] = rows.loc[resolved, "technician_key"].map(canonical)
    if "staffing_wo" in rows:
        rows["contributing"] = rows.technician_key.where(rows.staffing_wo)
    # A configured alias may also point to a reporting name outside the employee
    # directory. Preserve that schedule crosswalk unless the row was resolved.
    aliases = {key:canonical.get(value,value) for key,value in (config.get("aliases") or {}).items()}
    return rows, {**config, "aliases":aliases}


def ranking(frame, mode):
    if mode not in POPULATIONS:
        raise ValueError("Choose a valid technician population.")
    if mode not in (ACTIVE, HISTORICAL):
        population = metrics.assignee_population(frame, mode)
        return population[population.is_person & population.staffing_contributor].copy()
    included = ["Active", "Inactive"] if mode == HISTORICAL else ["Active"]
    rows = frame[frame.directory_state.isin(included) & frame.staffing_contributor].copy()
    rows["technician_key"] = rows.directory_id.astype(int).astype(str)
    rows["technician"] = rows.directory_name
    return metrics.assignee_population(rows, mode)


def schedule_reference(session, rows):
    """Resolve imported schedule labels before grouping duplicate stores and months."""
    resolve = resolver(session, equipment_storage.configuration(session))
    names = {}
    for label in {row["technician"] for row in rows}:
        state, _, name = resolve(metrics.person_key(label))
        # An ambiguous name cannot establish personal completion credit. Retain
        # the assignment and make the uncertainty visible in every schedule view.
        if state == "Ambiguous":
            name = f"{label} (ambiguous assignment)"
        names[label] = name or label
    return [{**row, "technician": names[row["technician"]]} for row in rows]
