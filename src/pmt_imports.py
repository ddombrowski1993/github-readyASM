"""Shared column matching, validation and persistence for PMT workbooks."""
from datetime import datetime
import re

import pandas as pd
from sqlalchemy import func, insert, select

from src.imports import normalize_columns
from src.models import PMTScheduleRun, Schedule, ScheduleItem
from src.pmt_schedule_reader import clean, month_label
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
    "store_number": ["Site Number", "Store Number", "Store #", "Store", "Location Number", "Location", "Site", "STR", "STR #"],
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
    if check_matches:
        for employee_row in employees.to_dict("records"):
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
        employee = match_employee_name(tech_name, employee_match)
        if check_matches and employee:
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
        if schedule_date is None and schedule_month is not None:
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
                "technician": employee["full_name"],
                "store_id": int(store["store_id"]),
                "store_number": clean(store["store_number"]),
                "address": clean(store.get("address", "")),
                "city": clean(store.get("city", "")),
                "state": clean(store.get("state", "")),
                "zip": clean(store.get("zip", "")),
                "latitude": store.get("latitude"),
                "longitude": store.get("longitude"),
                "schedule_date": schedule_date,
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
                    "schedule_source": "Imported Existing PMT Schedule",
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
