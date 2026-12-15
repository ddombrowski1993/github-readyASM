"""Shared column matching, validation and persistence for PMT workbooks."""
from datetime import datetime
import re
import json

import pandas as pd
from sqlalchemy import func, insert, select

from src.imports import normalize_columns
from src.models import Employee, MapArea, PMTScheduleRun, Schedule, ScheduleItem, Store, Team
from src.pmt_schedule_reader import MONTH_ONLY_SUFFIX, clean, month_label, to_float
from src.pmt_planning import month_start
from src.pmt_schedule_writes import scalar_date, scalar_int


def key(value):
    return re.sub(r"[^a-z0-9]", "", clean(value).lower())


def store_number_keys(value):
    raw = clean(value)
    if not raw:
        return []
    compact = re.sub(r"\s+", "", raw).upper()
    no_label = re.sub(r"^(STORE|STORE#|STORENO|STORENUMBER|SITE|SITE#|LOCATION|LOCATION#)[:#-]*", "", compact)
    no_decimal = re.sub(r"\.0+$", "", no_label)
    digits = re.sub(r"\D", "", no_decimal)
    keys = [raw, compact, no_label, no_decimal]
    try:
        numeric_value = float(no_decimal)
        if numeric_value.is_integer():
            keys.append(str(int(numeric_value)))
    except ValueError:
        pass
    if digits:
        keys.extend([digits, digits.lstrip("0") or "0"])
    return list(dict.fromkeys([item for item in keys if item]))


def normalize_pmt_assignment_columns(df):
    df = normalize_columns(df)
    aliases = {
        "technician": "technician_name",
        "tech": "technician_name",
        "tech_name": "technician_name",
        "technician_name": "technician_name",
        "employee": "technician_name",
        "employee_name": "technician_name",
        "pmt": "technician_name",
        "pmt_name": "technician_name",
        "primary_tech": "technician_name",
        "assigned_tech": "technician_name",
        "assigned_pmt": "technician_name",
        "home_address": "home_address",
        "technician_address": "home_address",
        "employee_address": "home_address",
        "starting_address": "home_address",
        "start_location": "home_address",
        "home_city": "home_city",
        "home_state": "home_state",
        "home_zip": "home_zip",
        "home_latitude": "home_latitude",
        "home_lat": "home_latitude",
        "home_longitude": "home_longitude",
        "home_lon": "home_longitude",
        "home_lng": "home_longitude",
        "store": "store_number",
        "store_number": "store_number",
        "store_#": "store_number",
        "store_no": "store_number",
        "store_num": "store_number",
        "store_nbr": "store_number",
        "store_id": "store_number",
        "store_code": "store_number",
        "str": "store_number",
        "str_#": "store_number",
        "str_no": "store_number",
        "str_num": "store_number",
        "str_nbr": "store_number",
        "site": "store_number",
        "site_id": "store_number",
        "site_number": "store_number",
        "site_no": "store_number",
        "site_num": "store_number",
        "site_nbr": "store_number",
        "location": "store_number",
        "location_id": "store_number",
        "location_number": "store_number",
        "location_no": "store_number",
        "location_num": "store_number",
        "location_nbr": "store_number",
        "branch": "store_number",
        "branch_number": "store_number",
        "branch_no": "store_number",
        "branch_num": "store_number",
        "branch_nbr": "store_number",
        "assigned_store": "store_number",
        "store_address": "store_address",
        "address": "store_address",
        "store_city": "store_city",
        "city": "store_city",
        "store_state": "store_state",
        "state": "store_state",
        "store_zip": "store_zip",
        "zip": "store_zip",
        "latitude": "latitude",
        "lat": "latitude",
        "longitude": "longitude",
        "lng": "longitude",
        "lon": "longitude",
        "active_status": "active_status",
        "active": "active_status",
    }
    df = df.rename(columns={k: v for k, v in aliases.items() if k in df.columns})
    if df.columns.duplicated().any():
        collapsed = pd.DataFrame(index=df.index)
        for column in dict.fromkeys(df.columns):
            matches = df.loc[:, df.columns == column]
            collapsed[column] = matches.replace("", pd.NA).bfill(axis=1).iloc[:, 0].fillna("")
        df = collapsed
    return df.fillna("")


def column_key(column):
    return re.sub(r"[^a-z0-9]", "_", clean(column).lower()).strip("_")


def default_from_candidates(original_columns, candidates):
    candidate_keys = {column_key(candidate) for candidate in candidates}
    for original in original_columns:
        if column_key(original) in candidate_keys:
            return original
    return ""


def default_column(original_columns, target):
    for original in original_columns:
        probe = normalize_pmt_assignment_columns(pd.DataFrame(columns=[original]))
        if target in probe.columns:
            return original
    return ""


ASSIGNMENT_COLUMN_CANDIDATES = {
    "technician_name": ["PMT", "Technician", "Technician Name", "Tech", "Tech Name", "Employee", "Employee Name", "Assigned Tech", "Assigned PMT"],
    "store_number": ["Site Number", "Store Number", "Store #", "Store", "Location Number", "Location", "Site", "STR", "STR #"],
    "store_address": ["Store Address", "Address", "Street Address", "Location Address", "Site Address"],
    "store_city": ["Store City", "City", "Location City", "Site City"],
    "store_state": ["Store State", "State", "ST"],
    "store_zip": ["Store Zip", "Zip", "Zip Code", "Postal Code"],
    "latitude": ["Lat", "Latitude", "Store Latitude", "Location Latitude"],
    "longitude": ["Lon", "Lng", "Long", "Longitude", "Store Longitude", "Location Longitude"],
}


SCHEDULE_COLUMN_CANDIDATES = {
    "technician_name": ["PMT", "Technician", "Technician Name", "Tech", "Employee", "Employee Name", "Assigned PMT"],
    "store_number": ["Store/Site Number", "Site Number", "Store Number", "Store #", "Store", "Location Number", "Location", "Site", "STR", "STR #"],
    "schedule_date": ["Schedule Date", "Scheduled Date", "Date", "Visit Date", "PMT Date", "Planned Date"],
    "schedule_month": ["Month", "Schedule Month", "PMT Month", "Cycle Month"],
    "sequence_number": ["Stop", "Stop Number", "Sequence", "Sequence Number", "Route Order", "Order"],
    "status": ["Status", "Schedule Status", "State"],
    "notes": ["Notes", "Comments", "Reason", "Schedule Notes"],
}


ADDRESS_COLUMN_CANDIDATES = {
    "technician_name": ["Name", "Full Name", "Employee Name", "Technician", "Technician Name", "Tech", "Tech Name", "PMT", "PMT Name"],
    "home_address": ["Address", "Home Address", "Street Address", "Technician Address", "Employee Address", "Starting Address"],
    "home_city": ["City", "Home City"],
    "home_state": ["State", "Home State", "ST"],
    "home_zip": ["Zip", "Zip Code", "Home Zip", "Postal Code"],
    "home_latitude": ["Home Latitude", "Home Lat", "Latitude", "Lat"],
    "home_longitude": ["Home Longitude", "Home Lon", "Home Lng", "Longitude", "Lon", "Lng"],
}


def best_column(original_columns, target, context):
    if context == "address":
        candidates = ADDRESS_COLUMN_CANDIDATES
    elif context == "schedule":
        candidates = SCHEDULE_COLUMN_CANDIDATES
    else:
        candidates = ASSIGNMENT_COLUMN_CANDIDATES
    return default_from_candidates(original_columns, candidates.get(target, [])) or default_column(original_columns, target)


def employee_lookup(employees):
    lookup = {}
    for row in employees.to_dict("records") if not employees.empty else []:
        full_name = clean(row["full_name"])
        lookup[key(full_name)] = row
        parts = full_name.split()
        if len(parts) >= 2:
            lookup[key(f"{parts[-1]} {' '.join(parts[:-1])}")] = row
            lookup[key(f"{parts[-1]}, {' '.join(parts[:-1])}")] = row
    return employees, lookup


def match_employee_name(name, lookup):
    name_key = key(name)
    if not name_key:
        return None
    if name_key in lookup:
        return lookup[name_key]
    for lookup_key, employee in lookup.items():
        if name_key in lookup_key or lookup_key in name_key:
            return employee
    return None


def employee_name_keys(name):
    clean_name = clean(name)
    values = [clean_name]
    parts = clean_name.split()
    if len(parts) >= 2:
        values.append(f"{parts[-1]} {' '.join(parts[:-1])}")
        values.append(f"{parts[-1]}, {' '.join(parts[:-1])}")
    return [key(value) for value in values if key(value)]


def normalize_existing_pmt_schedule_upload(raw_df, mapping, *, employees, query, first_workday, check_matches=False):
    if raw_df.empty:
        return pd.DataFrame(), pd.DataFrame()
    employees, employee_match = employee_lookup(employees)
    stores = query(
        """
        select id as store_id, store_number, address, city, state, zip, latitude, longitude, active
        from stores
        """
    )
    store_lookup = {}
    ambiguous = set()
    if not stores.empty:
        for store_row in stores.to_dict("records"):
            for store_key in store_number_keys(store_row["store_number"]):
                if store_key in store_lookup and store_lookup[store_key]["store_id"] != store_row["store_id"]:
                    ambiguous.add(store_key)
                store_lookup.setdefault(store_key, store_row)
    names = {}
    tagged = {}
    for employee_row in employees.to_dict("records"):
        label = f"{clean(employee_row['full_name'])} · PMT #{employee_row['id']}"
        tagged[label.casefold()] = employee_row
        if check_matches:
            for alias in employee_name_keys(employee_row["full_name"]):
                names.setdefault(alias, set()).add(employee_row["id"])
    rows = []
    problems = []
    first_workday_cache = {}
    for index, source_row in raw_df.fillna("").iterrows():
        tech_name = clean(source_row.get(mapping.get("technician_name", ""), ""))
        store_number = clean(source_row.get(mapping.get("store_number", ""), ""))
        if not tech_name and not store_number:
            continue
        # Export labels must match an active employee by both name and ID.
        # Never let a stale label fall through to a fuzzy match on the name.
        explicit = "· pmt #" in tech_name.casefold()
        employee = tagged.get(tech_name.casefold()) if explicit else match_employee_name(tech_name, employee_match)
        if check_matches and employee and not explicit:
            identifier = key(tech_name)
            matches = names.get(identifier) or {
                i for alias, ids in names.items() if identifier in alias or alias in identifier for i in ids
            }
            if matches != {employee["id"]}:
                problems.append({"Row": index + 2, "Problem": "Ambiguous technician name", "Value": tech_name})
                continue
        store = None
        for store_key in store_number_keys(store_number):
            store = store_lookup.get(store_key)
            if store is not None:
                if check_matches and store_key in ambiguous:
                    problems.append({"Row": index + 2, "Problem": "Ambiguous store number", "Value": store_number})
                    store = None
                break
        schedule_date = scalar_date(source_row.get(mapping.get("schedule_date", ""), ""))
        schedule_month = scalar_date(source_row.get(mapping.get("schedule_month", ""), ""))
        month_only = schedule_date is None and schedule_month is not None
        if month_only:
            schedule_month_start = month_start(schedule_month)
            if employee:
                cache_key = (int(employee["id"]), schedule_month_start)
                if cache_key not in first_workday_cache:
                    first_workday_cache[cache_key] = first_workday(schedule_month_start, employee_id=int(employee["id"]))
                schedule_date = first_workday_cache[cache_key]
            else:
                schedule_date = schedule_month_start
        sequence_number = scalar_int(source_row.get(mapping.get("sequence_number", ""), ""), 0)
        if employee is None:
            problems.append({"Row": index + 2, "Problem": "Technician not matched to an active employee", "Value": tech_name})
        if store is None:
            problems.append({"Row": index + 2, "Problem": "Store not found in the master store list", "Value": store_number})
        elif not bool(store.get("active", True)):
            problems.append({"Row": index + 2, "Problem": "Store exists but is inactive", "Value": store.get("store_number", store_number)})
        if schedule_date is None:
            problems.append({"Row": index + 2, "Problem": "Schedule date or month could not be read", "Value": clean(source_row.get(mapping.get("schedule_date", ""), "")) or clean(source_row.get(mapping.get("schedule_month", ""), ""))})
        if employee is None or store is None or schedule_date is None:
            continue
        rows.append(
            {
                "employee_id": int(employee["id"]),
                "technician": tech_name if explicit else employee["full_name"],
                "store_id": int(store["store_id"]),
                "store_number": clean(store["store_number"]),
                "address": clean(store.get("address", "")),
                "city": clean(store.get("city", "")),
                "state": clean(store.get("state", "")),
                "zip": clean(store.get("zip", "")),
                "latitude": store.get("latitude"),
                "longitude": store.get("longitude"),
                "schedule_date": schedule_date,
                "month_only": month_only,
                "month_start": month_start(schedule_date),
                "month": month_label(month_start(schedule_date)),
                "sequence_number": sequence_number,
                "status": clean(source_row.get(mapping.get("status", ""), "")) or "Scheduled",
                "notes": clean(source_row.get(mapping.get("notes", ""), "")),
            }
        )
    normalized = pd.DataFrame(rows)
    if not normalized.empty:
        normalized = normalized.sort_values(["employee_id", "schedule_date", "sequence_number", "store_number"]).reset_index(drop=True)
        normalized["sequence_number"] = normalized.groupby(["employee_id", "month_start"]).cumcount() + 1
        duplicate_mask = normalized.duplicated(["employee_id", "store_id", "month_start"], keep=False)
        if duplicate_mask.any():
            for _, row in normalized.loc[duplicate_mask].drop_duplicates(["employee_id", "store_id", "month_start"]).iterrows():
                problems.append(
                    {
                        "Row": "",
                        "Problem": "Duplicate technician/store/month in uploaded schedule; first row will be used",
                        "Value": f"{row['technician']} - Store {row['store_number']} - {row['month']}",
                    }
                )
            normalized = normalized.drop_duplicates(["employee_id", "store_id", "month_start"], keep="first")
    return normalized, pd.DataFrame(problems)


def import_existing_pmt_schedule(normalized, run_name, *, session_scope, log_action, actor):
    if normalized.empty:
        return None
    start_date = normalized["schedule_date"].min()
    end_date = normalized["schedule_date"].max()
    months = (end_date.year - start_date.year) * 12 + end_date.month - start_date.month + 1
    cycle_label = f"{month_label(month_start(start_date))} - {month_label(month_start(end_date))}"
    with session_scope() as session:
        run = PMTScheduleRun(
            run_name=run_name,
            cycle_start=month_start(start_date),
            cycle_end=end_date,
            months=months,
            default_monthly_target=0,
            direction="Imported",
            schedule_mode="Imported existing PMT schedule",
            distance_method="Imported order",
            technician_count=int(normalized["employee_id"].nunique()),
            store_count=len(normalized),
            unscheduled_count=0,
            created_by=actor,
            notes=f"Imported existing PMT schedule | {cycle_label}",
        )
        session.add(run)
        session.flush()
        schedule = Schedule(
            schedule_name=run_name,
            schedule_type="PMT Imported Schedule",
            start_date=month_start(start_date),
            end_date=end_date,
            status="Published",
            created_by=actor,
            notes=f"Schedule Source: Imported Existing PMT Schedule | Run ID: {run.id} | Cycle: {cycle_label}",
        )
        session.add(schedule)
        session.flush()
        item_rows = []
        now = datetime.utcnow()
        for _, row in normalized.iterrows():
            item_rows.append(
                {
                    "schedule_id": schedule.id,
                    "schedule_date": row["schedule_date"],
                    "sequence_number": int(row["sequence_number"]),
                    "store_id": int(row["store_id"]),
                    "employee_id": int(row["employee_id"]),
                    "work_type": "PMT",
                    "status": clean(row.get("status", "")) or "Scheduled",
                    "schedule_source": "Imported Existing PMT Schedule" + (MONTH_ONLY_SUFFIX if row.get("month_only") else ""),
                    "pmt_schedule_run_id": run.id,
                    "cycle_label": cycle_label,
                    "completion_notes": clean(row.get("notes", "")),
                    "created_at": now,
                    "updated_at": now,
                }
            )
        if item_rows:
            session.execute(insert(ScheduleItem), item_rows)
            session.flush()
            saved_count = session.scalar(
                select(func.count(ScheduleItem.id)).where(ScheduleItem.pmt_schedule_run_id == int(run.id))
            )
            if int(saved_count or 0) != len(item_rows):
                raise RuntimeError(f"Expected to save {len(item_rows)} PMT schedule items, but saved {int(saved_count or 0)}.")
        run_id = run.id
    log_action("pmt existing schedule imported", "pmt_schedule_runs", int(run_id), f"{len(normalized)} PMT schedule items imported")
    return {"run_id": run_id, "created": len(normalized)}


def apply_column_mapping(normalized, incoming, mapping):
    mapped = normalized.copy()
    for target, source in mapping.items():
        if source:
            mapped[target] = incoming[source]
    return mapped


def merge_home_address_sheet(assignments_df, address_df):
    if assignments_df.empty or address_df.empty or "technician_name" not in address_df.columns:
        return assignments_df
    address_fields = ["home_address", "home_city", "home_state", "home_zip", "home_latitude", "home_longitude"]
    available_fields = ["technician_name"] + [field for field in address_fields if field in address_df.columns]
    clean_address_df = address_df[available_fields].copy()
    clean_address_df["tech_key"] = clean_address_df["technician_name"].apply(key)
    clean_address_df = clean_address_df[clean_address_df["tech_key"] != ""].drop_duplicates("tech_key")
    merged = assignments_df.copy()
    merged["tech_key"] = merged["technician_name"].apply(key)
    merged = merged.merge(clean_address_df.drop(columns=["technician_name"]), on="tech_key", how="left", suffixes=("", "_from_address_sheet"))
    for field in address_fields:
        sheet_field = f"{field}_from_address_sheet"
        if sheet_field in merged.columns:
            if field not in merged.columns:
                merged[field] = ""
            merged[field] = merged[field].where(
                merged[field].notna() & (merged[field].astype(str).str.strip() != ""),
                merged[sheet_field],
            )
    drop_cols = [col for col in merged.columns if col.endswith("_from_address_sheet") or col == "tech_key"]
    return merged.drop(columns=drop_cols)


def ensure_uploaded_pmt_employees(mapped_df, *, session_scope, preserve_role=False):
    if mapped_df.empty or "technician_name" not in mapped_df.columns:
        return {"created": 0, "updated": 0}
    created = 0
    updated = set()
    with session_scope() as session:
        lookup = {}
        for employee in session.query(Employee).all():
            if not employee.full_name:
                continue
            for name_key in employee_name_keys(employee.full_name):
                lookup.setdefault(name_key, employee)
        for _, row in mapped_df.iterrows():
            tech_name = clean(row.get("technician_name", ""))
            if not tech_name:
                continue
            employee = None
            for name_key in employee_name_keys(tech_name):
                employee = lookup.get(name_key)
                if employee:
                    break
            if not employee:
                employee = Employee(full_name=tech_name, role="PMT", active=True)
                parts = tech_name.split()
                if parts:
                    employee.first_name = parts[0]
                    employee.last_name = " ".join(parts[1:]) if len(parts) > 1 else ""
                session.add(employee)
                session.flush()
                created += 1
                for name_key in employee_name_keys(tech_name):
                    lookup[name_key] = employee
            employee.active = True
            if not preserve_role:
                employee.role = "PMT"
            for source, target in [
                ("home_address", "home_address"),
                ("home_city", "home_city"),
                ("home_state", "home_state"),
                ("home_zip", "home_zip"),
            ]:
                if clean(row.get(source, "")):
                    setattr(employee, target, clean(row.get(source, "")))
            home_lat = to_float(row.get("home_latitude", ""))
            home_lon = to_float(row.get("home_longitude", ""))
            if home_lat is not None and home_lon is not None:
                employee.home_latitude = home_lat
                employee.home_longitude = home_lon
            updated.add(int(employee.id))
    return {"created": created, "updated": len(updated)}


def prepare_uploaded_assignments(mapped_df, *, employees, query, strict=False):
    employees, lookup = employee_lookup(employees)
    stores = query(
        """
        select id as store_id, store_number, address as db_address, city as db_city, state as db_state,
               zip as db_zip, latitude as db_latitude, longitude as db_longitude, active
        from stores
        """
    )
    store_lookup = {}
    ambiguous = set()
    if not stores.empty:
        for store_row in stores.to_dict("records"):
            for store_key in store_number_keys(store_row["store_number"]):
                if store_key in store_lookup:
                    ambiguous.add(store_key)
                store_lookup.setdefault(store_key, store_row)
    rows = []
    problems = []
    for index, row in mapped_df.iterrows():
        tech_name = clean(row.get("technician_name", ""))
        store_number = clean(row.get("store_number", ""))
        if not tech_name and not store_number:
            continue
        employee = match_employee_name(tech_name, lookup)
        store = None
        for store_key in store_number_keys(store_number):
            store = store_lookup.get(store_key)
            if store is not None:
                if strict and store_key in ambiguous:
                    problems.append({"Problem": "Ambiguous store number", "Detail": store_number})
                    store = None
                break
        if employee is None:
            problems.append({"Problem": "Technician not matched to active employee", "Detail": tech_name or f"Row {index + 2}"})
        if store is None:
            problems.append({"Problem": "Store not found in store database", "Detail": store_number or f"Row {index + 2}"})
        elif not bool(store.get("active", True)):
            problems.append({"Problem": "Store exists but is inactive", "Detail": store["store_number"]})
        if employee is None or store is None:
            continue
        rows.append(
            {
                "employee_id": int(employee["id"]),
                "technician_name": employee["full_name"],
                "home_address": clean(row.get("home_address", "")),
                "home_city": clean(row.get("home_city", "")),
                "home_state": clean(row.get("home_state", "")),
                "home_zip": clean(row.get("home_zip", "")),
                "home_latitude": to_float(row.get("home_latitude", "")),
                "home_longitude": to_float(row.get("home_longitude", "")),
                "monthly_target": 10,
                "store_id": int(store["store_id"]),
                "store_number": clean(store["store_number"]),
                "store_address": clean(row.get("store_address", "")) or store["db_address"],
                "store_city": clean(row.get("store_city", "")) or store["db_city"],
                "store_state": clean(row.get("store_state", "")) or store["db_state"],
                "store_zip": clean(row.get("store_zip", "")) or store["db_zip"],
                "latitude": to_float(row.get("latitude", "")) if clean(row.get("latitude", "")) else store["db_latitude"],
                "longitude": to_float(row.get("longitude", "")) if clean(row.get("longitude", "")) else store["db_longitude"],
            }
        )
    return pd.DataFrame(rows), pd.DataFrame(problems)


def enrich_assignments(df, *, query):
    if df.empty:
        return df
    employee_details = query(
        """
        select id as employee_id, full_name, home_address as saved_home_address, home_city as saved_home_city,
               home_state as saved_home_state, home_zip as saved_home_zip, home_latitude as saved_home_latitude,
               home_longitude as saved_home_longitude, coalesce(monthly_pmt_store_target, 10) as saved_monthly_target
        from employees
        where active = true
        """
    )
    if employee_details.empty:
        return df
    merged = df.merge(employee_details, on="employee_id", how="left")
    for target, saved in [
        ("home_address", "saved_home_address"),
        ("home_city", "saved_home_city"),
        ("home_state", "saved_home_state"),
        ("home_zip", "saved_home_zip"),
        ("home_latitude", "saved_home_latitude"),
        ("home_longitude", "saved_home_longitude"),
        ("monthly_target", "saved_monthly_target"),
    ]:
        if target not in merged.columns:
            merged[target] = ""
        merged[target] = merged[target].where(merged[target].notna() & (merged[target].astype(str).str.strip() != ""), merged[saved])
    drop_cols = [col for col in merged.columns if col.startswith("saved_") or col == "full_name"]
    return merged.drop(columns=drop_cols)


def validation_summary(assignments):
    if assignments.empty:
        return {}, pd.DataFrame()
    dupes = assignments.groupby("store_number").filter(lambda group: group["employee_id"].nunique() > 1)
    problems = []
    for _, row in assignments.iterrows():
        store_has_coordinates = pd.notna(row.get("latitude")) and pd.notna(row.get("longitude"))
        store_has_address = bool(clean(row.get("store_address", "")) and clean(row.get("store_city", "")) and clean(row.get("store_state", "")))
        if not store_has_coordinates and not store_has_address:
            problems.append({"Severity": "Must Fix", "Problem": f"Store {row['store_number']} has no usable location. Add coordinates or a full address.", "Technician": row["technician_name"], "Store": row["store_number"]})
        elif not store_has_coordinates:
            problems.append({"Severity": "Must Fix", "Problem": f"Store {row['store_number']} needs coordinates before routing.", "Technician": row["technician_name"], "Store": row["store_number"]})
    for _, row in dupes.drop_duplicates("store_number").iterrows():
        owners = ", ".join(sorted(dupes[dupes["store_number"] == row["store_number"]]["technician_name"].unique()))
        problems.append({"Severity": "Warning", "Problem": f"Store {row['store_number']} is assigned to multiple PMTs: {owners}.", "Technician": owners, "Store": row["store_number"]})
    summary = {
        "Rows": len(assignments),
        "Technicians": assignments["employee_id"].nunique(),
        "Stores": assignments["store_id"].nunique(),
        "Missing Home Coordinates": int(assignments.drop_duplicates("employee_id")[["home_latitude", "home_longitude"]].isna().any(axis=1).sum()),
        "Stores Missing Coordinates": int(assignments[["latitude", "longitude"]].isna().any(axis=1).sum()),
        "Stores With Coordinates": int((assignments[["latitude", "longitude"]].notna().all(axis=1)).sum()),
        "Duplicate Store Assignments": int(dupes["store_number"].nunique()) if not dupes.empty else 0,
    }
    return summary, pd.DataFrame(problems)


def save_uploaded_assignments(session, assignments, *, stable_color, assign=None):
    saved_stores = 0
    saved_employees = set()
    employee_team_ids = {}
    employee_store_ids = {}
    for _, row in assignments.iterrows():
        employee = session.get(Employee, int(row["employee_id"]))
        store = session.get(Store, int(row["store_id"]))
        if employee and (not assign or employee.id not in saved_employees):
            if clean(row.get("home_address", "")):
                employee.home_address = clean(row.get("home_address", ""))
            if clean(row.get("home_city", "")):
                employee.home_city = clean(row.get("home_city", ""))
            if clean(row.get("home_state", "")):
                employee.home_state = clean(row.get("home_state", ""))
            if clean(row.get("home_zip", "")):
                employee.home_zip = clean(row.get("home_zip", ""))
            if pd.notna(row.get("home_latitude")):
                employee.home_latitude = float(row.get("home_latitude"))
            if pd.notna(row.get("home_longitude")):
                employee.home_longitude = float(row.get("home_longitude"))
            saved_employees.add(int(row["employee_id"]))
            team = session.query(Team).filter(Team.team_name == employee.full_name, Team.team_type == "PMT").first()
            if not team:
                team = Team(team_name=employee.full_name, team_type="PMT", city=employee.home_city or "", state=employee.home_state or "", active=True)
                session.add(team)
                session.flush()
            else:
                team.active = True
            employee_team_ids[int(employee.id)] = int(team.id)
        if store:
            if assign:
                assign(store, int(row["employee_id"]), employee_team_ids[int(row["employee_id"])])
            else:
                store.assigned_pmt_employee_id = int(row["employee_id"])
                if int(row["employee_id"]) in employee_team_ids:
                    store.assigned_pmt_team_id = employee_team_ids[int(row["employee_id"])]
            employee_store_ids.setdefault(int(row["employee_id"]), []).append(int(store.id))
            saved_stores += 1
    for employee_id, team_id in employee_team_ids.items():
        employee = session.get(Employee, int(employee_id))
        area = session.query(MapArea).filter(MapArea.team_id == int(team_id), MapArea.area_type == "PMT", MapArea.active == True).first()
        store_ids = sorted(employee_store_ids.get(int(employee_id), []))
        if area:
            area.area_name = employee.full_name if employee else area.area_name
            area.employee_id = int(employee_id)
            area.assigned_store_ids = json.dumps(store_ids)
        else:
            session.add(
                MapArea(
                    area_name=employee.full_name if employee else f"PMT {employee_id}",
                    area_type="PMT",
                    team_id=int(team_id),
                    employee_id=int(employee_id),
                    assignment_type="PMT area",
                    team_members=json.dumps([int(employee_id)]),
                    home_base=", ".join([value for value in [employee.home_city if employee else "", employee.home_state if employee else ""] if value]),
                    geometry_json=json.dumps({"type": "Polygon", "coordinates": [[]]}),
                    assigned_store_ids=json.dumps(store_ids),
                    color=(employee.color if employee else None) or stable_color(employee.full_name if employee else str(employee_id)),
                    active=True,
                )
            )
    return saved_stores, saved_employees
