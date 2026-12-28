"""Review a PMT ownership workbook without changing employees or schedules."""
from contextlib import nullcontext
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PurePath
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import pandas as pd
from sqlalchemy import select

from src import pmt_imports as imports
from src.react_undo import track_schedule_changes
from src.models import AuditLog, Employee, MapArea, Store, Team
from src.pmt_carryover import lock_import_writes
from src.pmt_schedule_reader import read_query
from src.react_territories import TerritoryConflict
from src.react_workflows import json_records
from src.smart_import import scan_workbook, scan_issue_rows
from src.territory_assignments import apply_pmt_assignment_change, employee_role_matches

SMART = {"technician_name": "full_name", "store_number": "store_number", "store_state": "state",
         "store_address": "address", "store_city": "city", "store_zip": "zip",
         "latitude": "latitude", "longitude": "longitude"}
HOME = [key for key in imports.ADDRESS_COLUMN_CANDIDATES if key != "technician_name"]


def mapping_for(columns, suggested, fields, supplied, context):
    if supplied is None:
        return {field: suggested.get(field) or imports.best_column(columns, field, context) for field in fields}
    if (not isinstance(supplied, dict) or not set(supplied).issubset(fields)
            or any(not isinstance(value, str) or value not in ["", *columns] for value in supplied.values())):
        raise ValueError("Review the selected columns for this sheet.")
    return supplied


def mapped_frame(frame, mapping):
    return imports.apply_column_mapping(pd.DataFrame(index=frame.index), frame, mapping).fillna("")


def assignment_sheet(filename, payload, selected):
    suffix = PurePath(filename).suffix.lower()
    if suffix not in {".xlsx", ".xls", ".xlsm", ".csv"}:
        raise ValueError("Choose an Excel workbook or CSV file.")
    if suffix in {".xlsx", ".xlsm"}:
        try:
            with ZipFile(BytesIO(payload)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 100 * 1024**2:
                    raise ValueError("The workbook exceeds the uncompressed size limit.")
        except BadZipFile:
            raise ValueError("Choose a valid Excel workbook.") from None
    workbook = BytesIO(payload)
    workbook.name = "assignments" + suffix
    scans = scan_workbook(workbook, "assignments", private_diagnostics=True)
    choices = {item["sheet"]: item for item in scans if not item["df"].empty}
    if not choices:
        raise ValueError("No usable assignment sheet found. Check the headers and visible rows.")
    sheet = selected or next(iter(choices))
    if not isinstance(sheet, str) or sheet not in choices:
        raise ValueError("Select a valid assignment sheet.")
    item = choices[sheet]
    frame = item["df"]
    if len(frame) > 20000 or len(frame.columns) > 250:
        raise ValueError("Use an assignment sheet with up to 20,000 rows and 250 columns.")
    return scans, choices, sheet, item


def scan(filename, payload, options):
    scans, choices, sheet, item = assignment_sheet(filename, payload, options.get("sheet"))
    frame = item["df"]
    cols = frame.columns.tolist()
    smart = {key: match.column for key, match in item["mapping"].items()}
    suggested = {field: smart.get(alias) for field, alias in SMART.items()}
    # A person's name in Notes can score higher than the actual assignment column.
    suggested["technician_name"] = (
        imports.default_from_candidates(cols, ["Assigned PMT", "PMT"])
        or imports.default_from_candidates(cols, imports.ASSIGNMENT_COLUMN_CANDIDATES["technician_name"])
        or smart.get("assigned_pmt") or suggested["technician_name"]
    )
    mapping = mapping_for(cols, suggested, imports.ASSIGNMENT_COLUMN_CANDIDATES, options.get("mapping"), "assignment")
    home = options.get("home", "")
    if not isinstance(home, str) or (home and home not in choices):
        raise ValueError("Select a valid home address sheet.")
    result = {"sheets": list(choices), "sheet": sheet, "columns": cols, "mapping": mapping, "home": home,
              "total": len(frame), "header": int(item["header_row"]) + 1, "warnings": json_records(scan_issue_rows(scans)),
              "dated": any(imports.best_column(cols, field, "schedule") for field in ("schedule_date", "schedule_month"))}
    if not mapping.get("technician_name") or not mapping.get("store_number"):
        return result, None
    mapped = mapped_frame(frame, mapping)
    if home:
        addresses = choices[home]["df"]
        if len(addresses) > 20000 or len(addresses.columns) > 250:
            raise ValueError("Use a home address sheet with up to 20,000 rows and 250 columns.")
        columns = addresses.columns.tolist()
        address_map = mapping_for(columns, {}, imports.ADDRESS_COLUMN_CANDIDATES, options.get("addresses"), "address")
        result.update({"addresses": address_map, "homeColumns": columns})
        if not address_map.get("technician_name") or not any(address_map.get(field) for field in HOME):
            return result, None
        address_data = mapped_frame(addresses, address_map).drop_duplicates()
        keys = address_data.technician_name.map(imports.key)
        if keys[keys != ""].duplicated().any():
            raise ValueError("Review duplicate technician names on the home address sheet.")
        mapped = imports.merge_home_address_sheet(mapped, address_data).fillna("")
    for fields in (mapping, result.get("addresses", {})):
        used = [column for column in fields.values() if column]
        if len(set(used)) != len(used):
            return result, None
    return result, mapped


def proposed_people(employees, mapped):
    # Use temporary negative IDs only in memory until reviewed employees are saved.
    directory = {person.id: person.full_name for person in employees}
    aliases = {}
    for identifier, name in directory.items():
        for alias in imports.employee_name_keys(name):
            aliases.setdefault(alias, set()).add(identifier)
    next_id = -1
    for value in mapped.technician_name.unique():
        name = imports.clean(value)
        if not name:
            continue
        if "· pmt #" in name.casefold():
            raise ValueError("This file contains schedule identifiers. Use Import existing schedule for routes, "
                             "or Areas & Maps to assign stores to employees with matching names.")
        keys = imports.employee_name_keys(name)
        if not keys or len(name) > 120 or "\x00" in name:
            raise ValueError("Use technician names with letters or numbers and at most 120 characters.")
        matches = set().union(*(aliases.get(key, set()) for key in keys))
        if len(matches) > 1:
            raise ValueError(f"More than one employee matches {name}. Resolve the duplicate in Employees.")
        if not matches:
            directory[next_id] = name
            for alias in keys:
                aliases.setdefault(alias, set()).add(next_id)
            next_id -= 1
    return pd.DataFrame(list(directory.items()), columns=["id", "full_name"])


def check_inputs(mapped):
    for prefix in ("home_", ""):
        lat, lon = prefix + "latitude", prefix + "longitude"
        if lat in mapped or lon in mapped:
            for field, limit in ((lat, 90), (lon, 180)):
                if field not in mapped:
                    mapped[field] = ""
                values = mapped[field].astype(str).str.strip()
                if (values.ne("") & ~pd.to_numeric(values, errors="coerce").between(-limit, limit)).any():
                    raise ValueError(f"Check {field.replace('_', ' ')} values and column mapping.")
            if (mapped[lat].astype(str).str.strip().eq("") != mapped[lon].astype(str).str.strip().eq("")).any():
                raise ValueError("Map both latitude and longitude or leave both empty.")
    for field in HOME[:4]:
        if field in mapped:
            length = Employee.__table__.c[field].type.length
            if mapped[field].astype(str).str.len().max() > length:
                raise ValueError(f"Review {field.replace('_', ' ')} values. Maximum length is {length}.")


def assignments(session, schema, actor, filename, payload, options, *, temporary=False):
    from src.react_pmt_planning import planning_options

    result, mapped = scan(filename, payload, options)
    save = not temporary and options.get("confirm") is True
    if mapped is None:
        if save or temporary:
            raise ValueError("Review the assignment mapping first.")
        return {**result, "missing": "Use separate columns for technician and store. Check any home sheet mapping."}
    check_inputs(mapped)
    if save:
        lock_import_writes(session)
    query = partial(read_query, session=session)
    staff_query = select(Employee).order_by(Employee.id)
    employees = session.scalars(staff_query.with_for_update() if save else staff_query).all()
    people = {employee.id: employee for employee in employees}
    directory = proposed_people(employees, mapped)
    matched, issues = imports.prepare_uploaded_assignments(mapped, employees=directory, query=query, strict=True)
    result.update({"problems": json_records(issues), "blocked": [], "rows": [], "people": [], "coordinates": []})
    if matched.empty:
        if save or temporary:
            raise ValueError("No matched assignments to save.")
        return result
    ids = matched.store_id.unique().tolist()
    stmt = select(Store).where(Store.id.in_(ids)).order_by(Store.id)
    stores = {store.id: store for store in session.scalars(stmt.with_for_update() if save else stmt)}
    if len(stores) != len(ids):
        raise TerritoryConflict("Store matches changed. Preview again.")
    teams = {team.team_name: team for team in session.scalars(select(Team).where(
        Team.team_name.in_(matched.technician_name.unique().tolist())
    ))}
    records = imports.enrich_assignments(matched, query=query)
    summary, problems = imports.validation_summary(records)
    result.update({"summary": {key: int(value) for key, value in summary.items()}, "locations": json_records(problems)})
    blocks = result["blocked"]
    if summary["Duplicate Store Assignments"]:
        blocks.append("Each store must have a single PMT in the assignment file.")
    if matched.store_id.duplicated().any():
        blocks.append("Remove duplicate stores and preview again.")
    if any(issue["Problem"] == "Ambiguous store number" for issue in result["problems"]):
        blocks.append("Use exact store numbers for ambiguous matches.")
    versions = []
    has_coordinates = all(result["mapping"].get(field) for field in ("latitude", "longitude"))
    for row in matched.itertuples():
        store = stores[row.store_id]
        if not store.active or (store.service_type or "Standard") != "Standard":
            blocks.append(f"Store {store.store_number} is inactive or outside Standard field service.")
        owner = people.get(store.assigned_pmt_employee_id)
        location = "Saved" if store.latitude is not None and store.longitude is not None else "Missing in Stores"
        if location == "Missing in Stores" and has_coordinates and pd.notna(row.latitude) and pd.notna(row.longitude):
            result["coordinates"].append({"number": store.store_number, "latitude": row.latitude, "longitude": row.longitude})
            location = "Available from file"
        result["rows"].append({"number": store.store_number, "current": owner.full_name if owner else "Unassigned",
                               "next": row.technician_name, "city": store.city, "state": store.state,
                               "location": location})
        versions.append((store.id, store.assigned_pmt_employee_id, store.assigned_pmt_team_id, str(store.updated_at)))
    profiles = matched[["employee_id", "technician_name", *HOME]].drop_duplicates()
    if profiles.employee_id.duplicated().any():
        blocks.append("Resolve conflicting home details for the same technician.")
    for row in profiles.to_dict("records"):
        current = people.get(row["employee_id"])
        name = row["technician_name"]
        team = teams.get(name)
        if team and team.team_type != "PMT":
            blocks.append(f"A separate team already uses the name {name}. Review Teams before importing.")
        if current and not employee_role_matches(current.role, "PMT"):
            blocks.append(f"{name} has a different role. Review their role in Employees before assigning PMT work.")
        action = "Create" if not current else "Reactivate" if not current.active else "Existing"
        updates = [k.replace("home_", "").title() for k in HOME if pd.notna(row[k]) and row[k] != ""
                   and (not current or getattr(current, k) != row[k])]
        result["people"].append({"name": name, "action": action, "updates": ", ".join(updates) or "None"})
        versions.append((row["employee_id"], str(current.updated_at) if current else None, team.id if team else None))
    signature = sha256(json.dumps([schema, actor, sha256(payload).hexdigest(), result, versions], sort_keys=True).encode()).hexdigest()
    usable = not blocks and not any(row["Severity"] == "Must Fix" for row in result["locations"])
    if temporary:
        if not usable or options.get("signature") != signature:
            raise TerritoryConflict("The file, assignment mapping or workspace changed. Preview the workbook again.")
        return records
    if not save:
        return {**result, "signature": signature, "temporary": planning_options(records, {}) if usable else None}
    if blocks or options.get("signature") != signature:
        raise TerritoryConflict("Ownership, employees or upload details changed. Review this file again.")
    if result["dated"] and options.get("confirmOwnership") is not True:
        raise ValueError("This looks like a schedule. Confirm changing ownership separately.")
    if (result["problems"] or result["warnings"] or result["locations"]) and options.get("acceptWarnings") is not True:
        raise ValueError("Acknowledge the assignment warnings and skipped rows.")
    if any(p["action"] != "Existing" or p["updates"] != "None" for p in result["people"]) and options.get("confirmEmployees") is not True:
        raise ValueError("Confirm employee changes before saving.")
    coordinates = result["coordinates"] if options.get("fillCoordinates") is True else []
    return save_assignments(session, actor, matched, profiles, stores, coordinates)


def save_assignments(session, actor, matched, profiles, stores, coordinates):
    from src.maps import stable_color

    track_schedule_changes(session, "Import PMT store assignments", pmt_run=[], assignment_import=True)
    staff = profiles.fillna("")
    changes = imports.ensure_uploaded_pmt_employees(staff, session_scope=lambda: nullcontext(session), preserve_role=True)
    by_number = {store.store_number: store for store in stores.values()}
    for row in coordinates:
        store = by_number[row["number"]]
        store.latitude, store.longitude = row["latitude"], row["longitude"]
    session.flush()
    resolved = {row.full_name: row.id for row in session.scalars(
        select(Employee).where(Employee.full_name.in_(staff.technician_name.tolist())))}
    matched = matched.copy()
    matched["employee_id"] = matched.technician_name.map(resolved)
    if matched.employee_id.isna().any():
        raise TerritoryConflict("Employee records changed. Review the matches again.")
    previous = {s.assigned_pmt_employee_id for s in stores.values()} - {None}
    batch = uuid4().hex

    def assign(store, employee_id, team_id):
        apply_pmt_assignment_change(store, employee_id, team_id, "PMT assignment workbook", batch_id=batch, actor=actor)

    count, recipients = imports.save_uploaded_assignments(session, matched, stable_color=stable_color, assign=assign)
    session.flush()
    if count != len(stores) or any(stores[row.store_id].assigned_pmt_employee_id != row.employee_id for row in matched.itertuples()):
        raise TerritoryConflict("The saved stores did not match the review. Nothing was saved.")
    affected = previous | recipients
    memberships = {employee: [] for employee in affected}
    for employee, store in session.execute(select(Store.assigned_pmt_employee_id, Store.id).where(
        Store.active.is_(True), Store.assigned_pmt_employee_id.in_(affected)).order_by(Store.id)):
        memberships[employee].append(store)
    for area in session.scalars(select(MapArea).where(
        MapArea.area_type == "PMT", MapArea.active.is_(True), MapArea.employee_id.in_(affected)
    ).order_by(MapArea.id).with_for_update()):
        area.assigned_store_ids = json.dumps(memberships[area.employee_id])
    session.add(AuditLog(action_type="PMT assignment import", table_name="stores",
                         description=f"{actor} · {count} stores · {len(recipients)} technicians · {len(coordinates)} locations · {batch}"))
    session.commit()
    return {"stores": count, "technicians": len(recipients), "created": changes["created"], "locations": len(coordinates)}
