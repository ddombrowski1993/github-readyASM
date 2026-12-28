"""Workspace store details, address lookup, and guarded edits."""
from functools import partial
from hashlib import sha256
from math import isfinite

import pandas as pd
from sqlalchemy import inspect, select, text

from src.city_anchors import city_center_for, normalize_city, normalize_state
from src.react_undo import track_directory_changes
from src import react_store_types as types
from src.geocoding import geocode_address, local_coordinate_estimate
from src.imports import clean_store_number, import_stores, validate_store_axes
from src.manager_rollup import INVALID_STORE_POINT, unmappable_stores
from src.models import AuditLog, Store
from src.react_territories import TerritoryConflict
from src.store_service_rules import NON_FIELD_SERVICE_TYPES, STORE_SERVICE_TYPES, clear_field_service_for_store

TEXT_FIELDS = {"store_name": 200, "address": 255, "city": 120, "state": 20, "zip": 20,
               "market": 120, "district": 120, "area": 120, "store_status": 80, "priority": 40, "notes": 8000}

_STORE_LIST_SQL = """
    select s.id, s.store_number, s.store_name, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
           p.full_name as assigned_pmt, b.full_name as assigned_brand, c.full_name as assigned_calibration,
           pt.team_name as pmt_team, bt.team_name as brand_team, ct.team_name as calibration_team,
           coalesce({service_type}, 'Standard') as service_type, s.store_status, s.priority, s.notes,
           s.area, s.active
    from stores s
    left join employees p on p.id = s.assigned_pmt_employee_id
    left join employees b on b.id = s.assigned_brand_employee_id
    left join employees c on c.id = s.assigned_calibration_employee_id
    left join teams pt on pt.id = s.assigned_pmt_team_id
    left join teams bt on bt.id = s.assigned_brand_team_id
    left join teams ct on ct.id = s.assigned_calibration_team_id
"""

STORE_LIST = _STORE_LIST_SQL.format(service_type="s.service_type")
# Older managed workspaces predate service_type. Read the optional key without
# requiring a schema upgrade in every area to open the combined directory.
_MANAGED_STORE_LIST = _STORE_LIST_SQL.format(service_type="to_jsonb(s)->>'service_type'")

EXPORT_COLUMNS = """id, store_number, store_name, address, city, state, zip, latitude, longitude,
    assigned_pmt, assigned_brand, assigned_calibration, pmt_team, brand_team, calibration_team,
    service_type, store_status, priority, notes"""


MAP_GROUPS = {"bet": "brand_team", "pmt": "pmt_technician", "calibration": "calibration_technician"}


def managed_assignment_map(engine, accounts, user_id, query, params):
    from src.maps import stable_color
    from src.react_workflows import managed_workspace_frame

    include_own = params.get("include_own") == "1" and "reporting_manager" not in params
    counts = {}
    assignment = MAP_GROUPS[params.get("service", "bet")]
    columns = ["Roll-Up Manager", "Managed Area", "store_number", "city", "state", assignment,
               "latitude", "longitude"]
    frame, unavailable = managed_workspace_frame(engine, accounts, user_id, """
        select s.store_number, s.address, s.city, s.state, s.latitude, s.longitude,
               bt.team_name as brand_team, p.full_name as pmt_technician, c.full_name as calibration_technician
        from stores s
        left join teams bt on bt.id=s.assigned_brand_team_id
        left join employees p on p.id=s.assigned_pmt_employee_id
        left join employees c on c.id=s.assigned_calibration_employee_id
        where s.active order by s.store_number
    """, {"stores", "employees", "teams"},
        include_own=include_own, record_counts=counts)
    frame = frame.reindex(columns=list(dict.fromkeys(columns + ["address", *MAP_GROUPS.values()])))
    assigned = frame[list(MAP_GROUPS.values())].fillna("").apply(lambda col: col.astype(str).str.strip().ne(""))
    totals = {"areas": frame["Managed Area"].nunique(), "stores": len(frame), "unavailable": unavailable,
              "pmt": int(assigned.pmt_technician.sum()), "calibration": int(assigned.calibration_technician.sum())}
    if include_own:
        own = counts.get(user_id)
        totals.update(own_stores=own, managed_stores=len(frame) - (own or 0),
                      managed_areas=sum(n > 0 for key, n in counts.items() if key != user_id),
                      areas=sum(n > 0 for n in counts.values()))
    choices = {}
    matches = pd.Series(True, index=frame.index)
    for key, column in (("owner", "Managed Area"), ("city", "city")):
        values = frame[column].fillna("").astype(str)
        choices[key] = sorted(value for value in values.unique() if value.strip())
        if params.get(key):
            matches &= values.eq(params[key])
    choices["colors"] = {owner: stable_color(owner) for owner in choices["owner"]}
    status = params.get("status")
    if status == "missing":
        matches &= unmappable_stores(frame)
    elif status in ("assigned", "unassigned"):
        matches &= assigned[assignment].eq(status == "assigned")
    if query and not frame.empty:
        matches &= frame.fillna("").astype(str).apply(
            lambda col: col.str.contains(query, case=False, regex=False)
        ).any(axis=1)
    result = frame.loc[matches]
    return (result[columns] if params.get("format") else result), totals, choices


def managed_store_queue(engine, accounts, user_id, query, params):
    from src.react_workflows import managed_workspace_frame

    columns = EXPORT_COLUMNS.removeprefix("id, ")
    frame, unavailable = managed_workspace_frame(
        engine, accounts, user_id, f"select {columns} from ({_MANAGED_STORE_LIST}) as stores where active order by store_number",
        {"stores", "employees", "teams"},
    )
    filters = {"owner": "Managed Area", "city": "city", "state": "state"}
    totals = {"areas": 0, "stores": len(frame), "missing_coordinates": 0, "unavailable": unavailable}
    choices = {key: [] for key in filters}
    if frame.empty:
        return frame, totals, choices
    missing = unmappable_stores(frame)
    assignments = frame[["assigned_pmt", "assigned_brand", "assigned_calibration",
                         "pmt_team", "brand_team", "calibration_team"]]
    assigned = assignments.fillna("").apply(lambda column: column.str.strip().ne("")).any(axis=1)
    totals.update(areas=frame["Managed Area"].nunique(), missing_coordinates=int(missing.sum()))
    matches = pd.Series(True, index=frame.index)
    for key, column in filters.items():
        values = frame[column].fillna("").astype(str)
        choices[key] = sorted({value for value in values if value.strip()})
        if params.get(key):
            matches &= values.eq(params[key])
    if params.get("setup") in {"missing", "unassigned", "assigned"}:
        matches &= {"missing": missing, "unassigned": ~assigned, "assigned": assigned}[params["setup"]]
    if params.get("number"):
        matches &= frame["store_number"].str.contains(params["number"], case=False, regex=False, na=False)
    if query:
        matches &= frame.fillna("").astype(str).apply(
            lambda column: column.str.contains(query, case=False, regex=False)
        ).any(axis=1)
    return frame[matches], totals, choices


def store_list(session, filters, page, order="store_number, id"):
    criteria = """
        where (:activity = 'all' or active = (:activity = 'active'))
          and (:city = '' or trim(coalesce(city, '')) = :city
               or (:city = '__missing__' and trim(coalesce(city, '')) = ''))
          and (:status = '' or store_status = :status)
          and (:service = '' or service_type = :service)
          and (:query = '' or strpos(lower(concat_ws(' ', id, store_number, store_name, address,
              city, state, zip, latitude, longitude, assigned_pmt, assigned_brand, assigned_calibration,
              pmt_team, brand_team, calibration_team, service_type, store_status, priority, notes, area)),
              lower(:query)) > 0)
    """
    source = f"from ({STORE_LIST}) as store_list {criteria}"
    if page is None:
        return pd.read_sql_query(text(f"select {EXPORT_COLUMNS} {source} order by {order}"),
                                 session.connection(), params=filters)
    total = session.scalar(text(f"select count(*) {source}"), filters)
    rows = session.execute(text(f"""
        select * {source} order by {order} limit 25 offset :offset
    """), {**filters, "offset": (page - 1) * 25}).mappings()
    items = [dict(row) for row in rows]
    types.annotate(session, items)
    return {"rows": items, "total": total, "page_size": 25}


def store_filter_options(session):
    row = session.execute(text(f"""
        select array_agg(distinct nullif(trim(city), '') order by nullif(trim(city), '')) as cities,
               array_agg(distinct store_status order by store_status) as statuses,
               array_agg(distinct service_type order by service_type) as services,
               count(*) filter (where active) as active_count,
               count(*) filter (where not active) as inactive_count,
               count(*) filter (where active and ({INVALID_STORE_POINT})) as missing_count
        from stores
    """)).mappings().one()
    return {key: values if key.endswith("_count") else [item for item in (values or []) if item]
            for key, values in row.items()}


def text_fields(data, fields):
    values = {}
    for key in fields:
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > TEXT_FIELDS[key]:
            raise ValueError(f"Enter valid {key.replace('_', ' ')} text.")
        values[key] = value.strip()
    return values


def workspace_geocoder(session):
    connection = session.connection()
    schema = session.scalar(text("select current_schema()"))
    has_anchors = inspect(connection).has_table("custom_city_anchors", schema=schema)

    def city_center(city, state):
        if has_anchors:
            row = connection.execute(text("""
                select latitude, longitude from custom_city_anchors where active is true
                and lower(city) = :city and upper(state) = :state limit 1
            """), {"city": normalize_city(city), "state": normalize_state(state)}).first()
            if row:
                return tuple(row)
        return city_center_for(city, state)

    def query(sql, params):
        return pd.read_sql_query(text(sql), connection, params=params)

    return partial(geocode_address, city_center=city_center, local_estimate=partial(local_coordinate_estimate, query=query))


def lookup_coordinates(session, data):
    address = text_fields(data, ("address", "city", "state", "zip"))
    if not any(address.values()):
        raise ValueError("Enter an address, city and state, or ZIP to find coordinates.")
    detailed = data.get("include_match") is True
    found, attempts = workspace_geocoder(session)(address["address"], address["city"], address["state"],
                                                 address["zip"], return_diagnostics=True)
    if detailed and not found:
        return {"attempts": [{"source": attempt["Attempt"],
                              "result": "Lookup failed" if attempt["Result"].startswith("Error:") else "No match"}
                             for attempt in attempts]}
    if not found:
        raise ValueError("Coordinates could not be found. Check the address or enter latitude and longitude.")
    point = {field: found[field] for field in ("latitude", "longitude")}
    if detailed:
        point.update(match=found.get("display_name") or ", ".join(filter(None, address.values())),
                     quality=found.get("match_quality") or "Address match")
    return point


def replacement_impact(schema, stores, *, full=False, session=None, lock=False):
    """Match the importer's absent-store cleanup, including both assignment levels."""
    digest = sha256(schema.encode())
    counts = {"PMT": 0, "BET": 0, "Calibration": 0}
    preview, ids = [], []
    total = 0
    for store in stores:
        ids.append(store.id)
        total += 1
        assignments = [(store.assigned_pmt_employee_id, store.assigned_pmt_team_id),
                       (store.assigned_brand_employee_id, store.assigned_brand_team_id),
                       (store.assigned_calibration_employee_id, store.assigned_calibration_team_id)]
        digest.update(repr((store.id, store.store_number, store.updated_at, assignments)).encode())
        affected = [key for key, pair in zip(counts, assignments) if any(pair)]
        for key in affected:
            counts[key] += 1
        if full or total <= 25:
            preview.append({"Store": store.store_number, "Location": store.store_name, "City": store.city,
                            "Assignments cleared": ", ".join(affected) or "None"})
    if session is not None and ids:
        from collections import Counter
        schedule = Counter()
        jobs = session.execute(text("""select id,store_id,schedule_date,status,updated_at from schedule_items
            where store_id=any(:ids) order by id""" + (" for update" if lock else "")), {"ids":ids})
        for job in jobs:
            digest.update(repr(job).encode())
            schedule[job.store_id] += 1
        for row, identifier in zip(preview, ids):
            assignments = row.pop("Assignments cleared")
            row["Scheduled records"] = schedule[identifier]
            row["Assignments cleared"] = assignments
    return {"version": digest.hexdigest(), "total": total, "counts": counts, "rows": preview}


def replacement_preview(session, schema, mapped, *, full=False):
    if "store_number" not in mapped:
        return None
    numbers = set(mapped["store_number"].map(clean_store_number))
    if not numbers or not all(numbers):
        return None
    statement = text("""
        select id, store_number, store_name, city, updated_at, assigned_pmt_employee_id, assigned_pmt_team_id,
               assigned_brand_employee_id, assigned_brand_team_id, assigned_calibration_employee_id, assigned_calibration_team_id
        from stores where active and store_number <> all(:numbers) order by id
    """)
    rows = session.execute(statement, {"numbers": list(numbers)}, execution_options={"yield_per":500})
    from src.imports import parse_active
    result = replacement_impact(schema, rows, full=full, session=session)
    incoming = {clean_store_number(row["store_number"]): parse_active(row.get("active"))
                for row in mapped.to_dict("records")}
    result["active_after"] = sum(incoming.values())
    return result


def import_workbook(session, schema, actor, mapped, mode, replace, geocode, *, clear_blanks=False,
                    create_employees=True, replacement_version=None):
    if "store_number" not in mapped or not any(mapped["store_number"].map(clean_store_number)):
        raise ValueError("Map a store number column containing at least one valid store number.")
    if replace and not all(mapped["store_number"].map(clean_store_number)):
        raise ValueError("Correct invalid store numbers before replacing the active list.")
    acquired = session.scalar(text("select pg_try_advisory_xact_lock(hashtext(:key))"),
                              {"key": "store-import:" + schema})
    if not acquired:
        raise TerritoryConflict("Another store workbook is being imported here. Try again when it finishes.")
    track_directory_changes(session, "Store workbook import")
    has_assignments = any(column in mapped and mapped[column].str.strip().ne("").any()
                          for column in ("assigned_pmt", "assigned_brand", "assigned_calibration"))
    def validate(stores):
        if replacement_impact(schema, stores, session=session, lock=True)["version"] != replacement_version:
            raise TerritoryConflict("The stores or assignments to deactivate changed. Scan the workbook again.")

    result = import_stores(mapped, replace_active=replace, update_mode=mode, geocode_missing=geocode,
                           validate_replacement=validate if replace else None,
                           create_missing_assignment_employees=has_assignments and create_employees, workspace_session=session,
                           preserve_blank_assignments=not clear_blanks,
                           locate=workspace_geocoder(session) if geocode else None)
    from src.asm_transfers import guard_inventory
    guard_inventory(session)
    session.add(AuditLog(action_type="store import completed", table_name="stores",
                         description=f'{actor}: {result["created"]} created, {result["updated"]} updated, '
                                     f'{result["deactivated"]} deactivated, {result["skipped"]} skipped.'))
    return result


def details(session, identifier):
    store = session.get(Store, identifier)
    if store is None:
        return None
    fields = (*TEXT_FIELDS, "id", "store_number", "service_type", "latitude", "longitude", "active", "updated_at")
    result = {key: getattr(store, key) for key in fields}
    result["store_types"] = types.for_store(session, store)
    columns = "assigned_pmt, assigned_brand, assigned_calibration, pmt_team, brand_team, calibration_team"
    result["assignments"] = dict(session.execute(text(f"""
        select {columns} from ({STORE_LIST}) as stores_with_assignments where id = :id
    """), {"id": identifier}).mappings().one())
    return result


RELATED_RECORDS = {
    "followups": ("""
        select f.id, f.issue_title, f.issue_description, f.followup_type, f.category, f.priority, f.status,
               f.date_opened, f.due_date, f.next_followup_date, e.full_name as assigned_employee,
               f.related_person, f.external_contact, f.organization, f.vendor, f.internal_notes, f.resolution_notes
        from followups f left join employees e on e.id = f.assigned_employee_id
        where f.store_id = :id and f.status not in ('Completed', 'Cancelled')
        order by f.date_opened desc nulls last, f.id desc
    """),
    "deferred": ("""
        select d.id, d.work_order_number, d.title, d.description, d.work_order_type, d.priority, d.status,
               d.date_created, d.assigned_date, d.due_date, d.completed_date, e.full_name as assigned_employee,
               t.team_name as assigned_team, c.team_name as completed_team, d.notes
        from deferred_work_orders d left join employees e on e.id = d.assigned_employee_id
        left join teams t on t.id = d.assigned_team_id left join teams c on c.id = d.completed_team_id
        where d.store_id = :id order by d.date_created desc nulls last, d.id desc
    """),
    "schedule": ("""
        select s.id, s.schedule_date, s.work_type, s.status, e.full_name as employee, t.team_name as team,
               s.sequence_number, s.cycle_label, s.schedule_source, s.planned_start_time, s.planned_end_time,
               s.original_schedule_date, s.rain_delay, s.weather_notes, s.completion_notes
        from schedule_items s left join employees e on e.id = s.employee_id left join teams t on t.id = s.team_id
        where s.store_id = :id order by s.schedule_date desc, s.sequence_number, s.id desc
    """),
}


def related_records(session, identifier, kind, page):
    if session.get(Store, identifier) is None:
        return None
    if kind == "files":
        installed = inspect(session.connection()).has_table("attachment_content")
        join = "left join attachment_content c on c.attachment_id = f.id" if installed else ""
        available = "c.attachment_id is not null" if installed else "false"
        query = f"""
            select f.id, f.file_name, f.file_type, f.uploaded_at, f.uploaded_by, f.notes, {available} as available
            from uploaded_files f {join}
            where f.related_table = 'stores' and f.related_id = :id order by f.uploaded_at desc, f.id desc
        """
    else:
        query = RELATED_RECORDS[kind]
    rows = session.execute(text(query + " limit 26 offset :offset"),
                           {"id": identifier, "offset": (page - 1) * 25}).mappings().all()
    return {"rows": [dict(row) for row in rows[:25]], "has_more": len(rows) > 25}


def coordinates(data, *, required):
    values = [data.get(key) for key in ("latitude", "longitude")]
    if all(value in ("", None) for value in values) and not required:
        return None, None
    try:
        lat, lon = (float(value) if not isinstance(value, bool) else float("nan") for value in values)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Enter both latitude and longitude, or use address lookup.") from None
    if not isfinite(lat) or not isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Coordinates are outside the valid latitude or longitude range.")
    return lat, lon


def save(session, data, actor, identifier=None):
    values = text_fields(data, TEXT_FIELDS if identifier is None else TEXT_FIELDS.keys() & data.keys())
    if identifier is None:
        number = data.get("store_number")
        normalized = clean_store_number(number) if isinstance(number, str) and len(number) <= 80 else ""
        if not normalized:
            raise ValueError("Enter a valid 4–6 digit store number.")
        store = session.scalar(select(Store).where(Store.store_number == normalized).with_for_update())
        if store and store.active:
            raise TerritoryConflict("This store number is already active.")
    else:
        store = session.scalar(select(Store).where(Store.id == identifier).with_for_update())
        if store is None:
            return None
        if not store.updated_at or store.updated_at.isoformat() != data.get("version"):
            raise TerritoryConflict("This store changed. Reload it before saving.")
    service_type = data.get("service_type", (store.service_type or "Standard") if store else "Standard")
    active = data.get("active", store.active if store else True)
    if service_type not in STORE_SERVICE_TYPES or type(active) is not bool:
        raise ValueError("Choose a valid service type and active status.")
    lat, lon = coordinates(data, required=identifier is None) if identifier is None or {"latitude", "longitude"} & data.keys() else (
        store.latitude, store.longitude,
    )
    if identifier is None or {"latitude", "longitude", "state"} & data.keys():
        validate_store_axes(values.get("state", store.state if store else None), lat, lon)
    created = store is None
    reactivated = not created and not store.active and (identifier is None or active)
    leaving_field_service = not created and service_type in NON_FIELD_SERVICE_TYPES and store.service_type != service_type
    if leaving_field_service and data.get("confirm_service_change") is not True:
        raise ValueError("Confirm removal of field-service assignments, open stops, and backlog before saving.")
    if created:
        track_directory_changes(session, "Manual store add")
        store = Store(store_number=normalized)
        session.add(store)
    else:
        track_directory_changes(session, "Store details updated")
    for key, value in values.items():
        if identifier is not None or created or value:
            setattr(store, key, value or None)
    store.latitude, store.longitude = lat, lon
    store.active = active if identifier is not None else True
    if identifier is None:
        store.priority = store.priority or "Medium"
        store.store_status = store.store_status or "Not Started"
    if created or service_type != (store.service_type or "Standard"):
        store.service_type = service_type
    removed, backlog = clear_field_service_for_store(session, store) if leaving_field_service else (0, 0)
    session.flush()
    if "store_types" in data:
        current = types.for_store(session, store)
        chosen = data["store_types"]
        if reactivated and identifier is None and isinstance(chosen, list):
            chosen = current + chosen
        if chosen != current:
            types.write(session, [(store, chosen)], {types.identity(store): current})
    session.add(AuditLog(action_type="store added" if created else "store details updated",
                         table_name="stores", record_id=store.id,
                         description=f"Store {store.store_number}; {removed} open stops and {backlog} backlog rows removed. Saved by {actor}."))
    return {"id": store.id, "number": store.store_number, "latitude": lat, "longitude": lon,
            "action": "added" if created else "reactivated" if reactivated else "updated",
            "assigned": any(getattr(store, f"assigned_{service}_{kind}_id") is not None
                            for service in ("pmt", "brand", "calibration") for kind in ("employee", "team")),
            "removed_stops": removed, "removed_backlog": backlog}


def workspace_territory(session, schema, actor, payload):
    """Preview a territory from one consistent inventory and revalidate before release."""
    from src.imports import retire_workspace_store
    from src.store_metros import group_stores

    action = payload.get("action") if payload is not None else "map"
    if payload is not None and action not in ("review", "download", "apply"):
        raise ValueError("Choose a territory action.")
    statement = select(Store).where(Store.active.is_(True)).order_by(Store.id)
    if action == "apply":
        if payload.get("confirm") is not True:
            raise ValueError("Confirm the stores to release.")
        if not session.scalar(text("select pg_try_advisory_xact_lock(hashtext(:key))"),
                              {"key": "store-import:" + schema}):
            raise TerritoryConflict("A store import is in progress. Refresh after it finishes.")
        statement = statement.with_for_update()
    stores = session.scalars(statement).all()
    fields = ("id", "store_number", "store_name", "address", "city", "state", "zip", "latitude", "longitude")
    rows = [{key: getattr(store, key) for key in fields} for store in stores]
    digest = sha256(replacement_impact(schema, stores)["version"].encode())
    digest.update(repr(rows).encode())
    version = digest.hexdigest()
    if action == "map":
        return {"stores": group_stores(rows), "version": version}
    if payload.get("version") != version:
        raise TerritoryConflict("Your active list or assignments changed. Reload the map and review again.")
    ids = payload.get("ids")
    if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
        raise ValueError("Select stores to release.")
    selected = set(ids)
    affected = [s for s in stores if s.id in selected]
    if len(affected) != len(ids):
        raise ValueError("Select each active store once from this workspace.")
    if action == "download":
        frame = pd.DataFrame([r for r in rows if r["id"] in selected]).drop(columns="id")
        for key in frame.select_dtypes(include=["object", "string"]):
            frame[key] = frame[key].map(lambda v: "'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')) else v)
        return frame
    impact = replacement_impact(schema, affected, full=True, session=session, lock=action == "apply")
    if action == "review":
        return impact
    if payload.get("review") != impact["version"]:
        raise TerritoryConflict("The selection changed. Review the release again.")
    track_directory_changes(session, "Release stores from active area")
    for store in affected:
        retire_workspace_store(store)
    session.add(AuditLog(action_type="stores released from active area", table_name="stores",
                         description=f'{actor["email"] or actor["username"]} released store IDs: '
                                     + ", ".join(str(s.id) for s in affected)))
    return {"released": len(affected), "remaining": len(stores) - len(affected)}
