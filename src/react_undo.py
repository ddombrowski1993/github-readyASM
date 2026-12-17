"""Review and restore a workspace's most recent operational snapshot."""
import json
from contextlib import contextmanager
from hashlib import sha256

from sqlalchemy import event, inspect, text

from src.database import _json_default
from src.models import AuditLog
from src.pmt_schedule_reader import PMT_SNAPSHOT_LABEL, snapshot_visit_source
from src.react_territories import TerritoryConflict

# Dependency order. Exclude accounts, file contents, diagnostics, audit and reporting snapshots.
ORDER = (
    "teams", "employees", "stores", "store_assignments", "map_areas", "pmt_assignment_changes",
    "calloff_pto", "followup_options", "followups", "site_visits", "deferred_work_orders",
    "schedules", "pmt_schedule_runs", "schedule_items", "pmt_schedule_backlog",
    "pmt_carryover_imports", "pmt_carryover_stores", "pm_completion_report_rows", "custom_city_anchors", "reports",
    "uploaded_files", "pm_work_order_duration_rules",
)
INCOMPATIBLE = "This undo point is not compatible with the current workspace. Nothing was changed."


SCOPED = "schedule_changes_v1"
SCHEDULE_TABLES = {"schedules", "schedule_items", "stores", "deferred_work_orders"}
OPERATION_TABLES = {"calloff_pto", "followup_options", "followups", "deferred_work_orders", "site_visits",
                    "pm_completion_report_rows", "pm_work_order_duration_rules"}
MAP_TABLES = {"stores", "teams", "employees", "map_areas", "pmt_assignment_changes"}
DIRECTORY_TABLES = MAP_TABLES | {"schedule_items", "pmt_schedule_backlog"}
PMT_TABLES = {"schedules", "schedule_items", "pmt_schedule_runs", "pmt_schedule_backlog", "teams", "stores",
              "map_areas", "pmt_carryover_imports", "pmt_carryover_stores", "employees"}


def _pmt_guard(session, run, changes, *, assignment_import=False):
    """A deleted stop has no current row to fingerprint. Check its coverage and ownership too."""
    affected = []
    for name in ("schedule_items", "pmt_schedule_backlog"):
        if name in changes:
            affected.extend(changes[name]["before"])
            affected.extend(_records(session, name, changes[name]["ids"]).values())
    stores = sorted({row["store_id"] for row in affected if row.get("store_id") is not None})
    people = sorted({row["employee_id"] for row in affected if row.get("employee_id") is not None})
    digest = sha256()
    # Imported ownership must not be reversed over newly assigned work.
    if assignment_import:
        staff = changes.get("employees", {}).get("ids", [])
        locations = changes.get("stores", {}).get("ids", [])
        for sql in (
            """select id, assigned_pmt_employee_id, assigned_brand_employee_id, assigned_calibration_employee_id
               from stores where assigned_pmt_employee_id=any(:staff) or assigned_brand_employee_id=any(:staff)
               or assigned_calibration_employee_id=any(:staff) order by id""",
            """select i.id, i.employee_id, i.store_id, i.schedule_date, i.status from schedule_items i
               left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
               where (i.employee_id=any(:staff) or (i.work_type='PMT' and i.store_id=any(:locations)))
                 and (i.work_type is distinct from 'PMT' or lower(trim(coalesce(r.status,''))) <> 'snapshot')
               order by i.id""",
            """select id, employee_id, store_id, status from pmt_schedule_backlog
               where employee_id=any(:staff) or store_id=any(:locations) order by id""",
        ):
            for row in session.execute(text(sql), {"staff": staff, "locations": locations}):
                digest.update(json.dumps(list(row), default=_json_default).encode())
    for sql in (
        "select id, status, cycle_start, cycle_end, store_count from pmt_schedule_runs where id=any(:runs) order by id",
        "select id, active, assigned_pmt_employee_id, service_type from stores where id=any(:stores) order by id",
        "select id, active, role from employees where id=any(:people) order by id",
        """select i.id, i.employee_id, i.store_id, i.schedule_date, i.sequence_number, i.status,
                  i.pmt_schedule_run_id, i.schedule_id, r.status as run_status
           from schedule_items i left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
           where i.pmt_schedule_run_id=any(:runs) or (i.work_type='PMT' and i.store_id=any(:stores)
               and coalesce(lower(trim(r.status)), '') not in ('draft','deleted','snapshot','archived','historical'))
           order by i.id""",
    ):
        for row in session.execute(text(sql), {"runs": run if isinstance(run, list) else [run],
                                               "stores": stores, "people": people}):
            digest.update(json.dumps(list(row), default=_json_default).encode())
    return digest.hexdigest()


def _records(session, name, ids):
    return {row["id"]: dict(row) for row in session.execute(
        text(f"select * from {name} where id = any(:ids) order by id"), {"ids": list(ids)}
    ).mappings()}


def _fingerprint(records):
    return sha256(json.dumps(records, default=_json_default, sort_keys=True).encode()).hexdigest()


def _map_guard(session, changes):
    """A previous owner can become ineligible without a change to the store itself."""
    owners, teams = set(), set()
    for table in ("stores", "map_areas"):
        for row in changes.get(table, {}).get("before", []):
            for field, key in row.items():
                if key is None or not (field.startswith("assigned_") or field in ("employee_id", "team_id")):
                    continue
                if field.endswith("employee_id"):
                    owners.add(key)
                elif field.endswith("team_id"):
                    teams.add(key)
    return _fingerprint([
        [list(row) for row in session.execute(text(sql), {"ids": sorted(ids)})] if ids else []
        for ids, sql in (
            (owners, "select id, active, role from employees where id=any(:ids) order by id"),
            (teams, "select id, active, team_type from teams where id=any(:ids) order by id"),
        )
    ])


def track_operation(session, table, label):
    if table not in OPERATION_TABLES:
        raise ValueError("Unsupported operational change.")
    track_schedule_changes(session, label, operation=table)


def _directory_coverage(session, changes):
    """Detect replacement routes or new backlog for the same stores after a reclassification."""
    locations = changes.get("stores", {}).get("ids", [])
    digest = sha256(_pmt_guard(session, [], changes).encode())
    for sql in (
        """select i.id, i.schedule_id, s.status, i.work_type, i.status, i.store_id, i.schedule_date,
                  i.team_id, i.employee_id from schedule_items i join schedules s on s.id=i.schedule_id
           where i.store_id=any(:ids) and lower(coalesce(s.status,'')) <> 'snapshot' order by i.id""",
        """select id, store_id, employee_id, status, pmt_schedule_run_id from pmt_schedule_backlog
           where store_id=any(:ids) order by id""",
    ):
        for row in session.execute(text(sql), {"ids": locations}):
            digest.update(json.dumps(list(row), default=_json_default).encode())
    return digest.hexdigest()


def track_directory_changes(session, label):
    track_schedule_changes(session, label, territory=True, directory=True)


def track_schedule_changes(session, label, *, pmt_run=None, publication=False, assignment_import=False, territory=False, operation=None, directory=False):
    """Capture only ORM rows touched by this transaction, including intermediate flushes."""
    original = {}
    tables = PMT_TABLES if pmt_run is not None or publication else SCHEDULE_TABLES
    if territory:
        tables = DIRECTORY_TABLES if directory else MAP_TABLES
    if operation:
        tables = {operation}
    if pmt_run is not None:
        # Keep read-only reconciliation snapshots outside the reversible rows.
        session.flush()

    @event.listens_for(session, "before_flush")
    def remember(active, context, instances):
        pending = {}
        for obj in active.dirty.union(active.deleted):
            name = obj.__table__.name
            if name in tables and obj.id not in original.get(name, {}):
                pending.setdefault(name, set()).add(obj.id)
        for name, ids in pending.items():
            original.setdefault(name, {}).update(_records(active, name, ids))

    @event.listens_for(session, "after_flush")
    def created(active, context):
        nonlocal pmt_run
        for obj in active.new:
            name = obj.__table__.name
            if publication or pmt_run is not None:
                if name in {"pmt_schedule_runs", "schedules"} and obj.status == "Snapshot":
                    continue
                if name == "schedule_items" and (obj.schedule_source or "").startswith(PMT_SNAPSHOT_LABEL):
                    continue
                if publication and name == "pmt_schedule_runs":
                    pmt_run = obj.id
            if name in tables:
                original.setdefault(name, {}).setdefault(obj.id, None)

    @event.listens_for(session, "before_commit")
    def save(active):
        active.flush()
        if publication and not pmt_run:
            raise TerritoryConflict("Could not identify the published cycle.")
        if publication:
            # Existing schedule workbooks insert stops in bulk, outside ORM flush events.
            if original.get("pmt_schedule_runs", {}).get(pmt_run, False) is not None:
                raise TerritoryConflict("Cannot archive an existing cycle as a new publication.")
            for key in active.scalars(text("select id from schedule_items where pmt_schedule_run_id=:run"),
                                      {"run": pmt_run}):
                original.setdefault("schedule_items", {}).setdefault(key, None)
        # The importer merges existing evidence through the ORM but bulk inserts
        # new stores. Only the latter reference this transaction's new batch.
        batches = [key for key, prior in original.get("pmt_carryover_imports", {}).items() if prior is None]
        if batches:
            for key in active.scalars(text("select id from pmt_carryover_stores where import_id=any(:ids)"),
                                      {"ids": batches}):
                original.setdefault("pmt_carryover_stores", {}).setdefault(key, None)
        changes = {}
        for name, previous in original.items():
            current = _records(active, name, previous)
            if assignment_import and name == "employees":
                # Keep the foreign keys of both assignment audit events intact.
                for key, record in current.items():
                    if previous[key] is None:
                        previous[key] = dict(record, active=False)
            # On undo keep the entire newly published route as read-only history.
            # Existing stops displaced during publication regain their exact prior state.
            if publication:
                for key, record in current.items():
                    if previous[key] is not None:
                        continue
                    if name == "pmt_schedule_runs":
                        previous[key] = dict(record, status="Snapshot")
                    elif name == "schedules":
                        previous[key] = dict(record, status="Snapshot", schedule_type="PMT Reconciliation Snapshot")
                    elif name == "schedule_items":
                        previous[key] = dict(record, schedule_source=snapshot_visit_source(record.get("schedule_source")))
            ids = sorted(key for key, value in previous.items() if current.get(key) != value)
            if ids:
                changes[name] = {
                    "ids": ids, "before": [previous[key] for key in ids if previous[key] is not None],
                    "after": _fingerprint({key: current[key] for key in ids if key in current}),
                }
        if changes:
            names = ", ".join(sorted(changes))
            if territory:
                changes["_territory"] = _map_guard(active, changes)
                if directory and active.info.get("store_type_changes"):
                    changes["_store_types"] = active.info["store_type_changes"]
                if directory and ("schedule_items" in changes or "pmt_schedule_backlog" in changes):
                    changes["_coverage"] = _directory_coverage(active, changes)
            if pmt_run is not None:
                scope = pmt_run
                if isinstance(scope, list):
                    # Period gap reviews may span several plans or only unplanned stores.
                    runs = set(scope)
                    for table in ("schedule_items", "pmt_schedule_backlog"):
                        if table in changes:
                            rows = changes[table]
                            runs.update(row["pmt_schedule_run_id"] for row in
                                        [*rows["before"], *_records(active, table, rows["ids"]).values()]
                                        if row["pmt_schedule_run_id"])
                    scope = sorted(runs)
                changes["_pmt"] = {"run": scope, "assignment_import": assignment_import,
                                   "guard": _pmt_guard(active, scope, changes, assignment_import=assignment_import)}
            active.execute(text("""
                insert into undo_snapshots(action_label, table_names, snapshot_json, created_at)
                values (:label, :names, :payload, now() at time zone 'UTC')
            """), {"label": label, "names": names,
                   "payload": json.dumps({SCOPED: changes}, default=_json_default)})


@contextmanager
def track_workbook_merge(session, names):
    """Called with the workspace restore locks held. Never rewind unrelated edits or attachments."""
    from src.workspace_backup import RESTORE_TABLES
    allowed = set(RESTORE_TABLES).intersection(ORDER)
    if not names <= allowed:
        raise TerritoryConflict(INCOMPATIBLE)
    before = {name: {row["id"]: dict(row) for row in session.execute(
        text(f'select * from "{name}"')).mappings()} for name in sorted(names)}
    changes = {}
    yield changes
    session.flush()
    for name, previous in before.items():
        # The workbook merger only inserts or updates. Consume rows as we go.
        updated, prior = {}, []
        for row in session.execute(text(f'select * from "{name}"')).mappings():
            key = row["id"]
            old = previous.pop(key, None)
            if old != row:
                updated[key] = dict(row)
                if old is not None:
                    prior.append(old)
        if previous:
            raise TerritoryConflict("The merge unexpectedly removed records.")
        if updated:
            changes[name] = {"ids": sorted(updated), "before": prior, "after": _fingerprint(updated)}
    if changes:
        session.execute(text("""
            insert into undo_snapshots(action_label, table_names, snapshot_json, created_at)
            values ('Workspace workbook restored', :names, :payload, now() at time zone 'UTC')
        """), {"names": ", ".join(sorted(changes)), "payload": json.dumps({SCOPED: changes}, default=_json_default)})


def _plan(session, name, rows, digest, columns, slug, *, targeted=False):
    if targeted:
        if name not in ORDER or not isinstance(rows, dict):
            raise TerritoryConflict(INCOMPATIBLE)
        ids, expected, rows = rows.get("ids"), rows.get("after"), rows.get("before")
        if not isinstance(ids, list) or not ids or any(type(key) is not int for key in ids):
            raise TerritoryConflict(INCOMPATIBLE)
        current_rows = _records(session, name, ids)
        if _fingerprint(current_rows) != expected:
            raise TerritoryConflict("These records have since changed. No records were overwritten.")
    if not isinstance(rows, list) or "id" not in columns:
        raise TerritoryConflict(INCOMPATIBLE)
    scoped = name == "pm_work_order_duration_rules"
    if scoped and (not slug or "workspace_key" not in columns):
        raise TerritoryConflict(INCOMPATIBLE)
    saved = {}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != columns or type(row["id"]) is not int
                or row["id"] in saved):
            raise TerritoryConflict(INCOMPATIBLE)
        saved[row["id"]] = row
    # Legacy snapshots capture whole tables. Only the selected account's
    # rules can be reviewed or restored, even in a shared schema.
    if scoped:
        saved = {key: row for key, row in saved.items() if row["workspace_key"] == slug}
    update, remove = [], []
    if targeted and set(saved) - set(ids):
        raise TerritoryConflict(INCOMPATIBLE)
    digest.update(name.encode())
    source = current_rows.values() if targeted else session.execute(text(f"select * from {name} order by id")).mappings()
    for current in source:
        if scoped and current["workspace_key"] != slug:
            if current["id"] in saved:
                raise TerritoryConflict(INCOMPATIBLE)
            continue
        encoded = json.dumps(dict(current), default=_json_default, sort_keys=True)
        digest.update(encoded.encode())
        previous = saved.pop(current["id"], None)
        if previous is None:
            remove.append(current["id"])
        elif previous != json.loads(encoded):
            update.append(previous)
    return {"table": name, "restore": len(saved), "update": len(update), "remove": len(remove)}, (
        [*saved.values(), *update], remove)


def _guard_removal(session, name, ids, installed):
    # Most dependencies are restrictive foreign keys. Also check app-managed links
    # and references that would silently be set to NULL by PostgreSQL.
    links = [("uploaded_files", "related_id", "and related_table = :name")]
    if name == "uploaded_files" and "attachment_content" in installed and session.scalar(text(
            "select exists(select 1 from attachment_content where attachment_id = any(:ids))"), {"ids": ids}):
        raise TerritoryConflict("This undo would remove a stored attachment. No changes were made.")
    if name == "stores":
        links.extend([("employees", "drop_ship_store_id", ""), ("pmt_carryover_stores", "store_id", ""),
                      ("store_landscaping_assignments", "store_id", ""),
                      ("bet_service_expectations", "store_id", ""), ("bet_service_completions", "store_id", "")])
    if name == "employees":
        links.append(("bet_service_completions", "bet_employee_id", ""))
    if name == "teams":
        links.append(("bet_service_completions", "bet_team_id", ""))
    for table, column, extra in links:
        if table in installed and session.scalar(text(
                f"select exists(select 1 from {table} where {column} = any(:ids) {extra})"),
                {"ids": ids, "name": name}):
            raise TerritoryConflict("Linked records or attachments prevent this undo. No changes were made.")
    if name == "stores" and "map_areas" in installed:
        removed = set(map(str, ids))
        for raw in session.scalars(text("select assigned_store_ids from map_areas where assigned_store_ids is not null")):
            if raw and removed.intersection(map(str, json.loads(raw))):
                raise TerritoryConflict("A map area still references a store that would be removed.")


def _prior_owners(session, row, saved, slug, export, comparison=None, schedule=None):
    """Compare only identifiable stores. The old snapshot never captured a route."""
    from src.react_workflows import work_order_workbook

    tables = {"stores", "teams", "map_areas", "pmt_assignment_changes"}
    if (not slug or not isinstance(saved, dict) or set(saved) != tables
            or any(not isinstance(items, list) for items in saved.values()) or not saved["stores"]):
        raise TerritoryConflict(INCOMPATIBLE)
    current = {item.id: item for item in session.execute(text(
        "select id, store_number, assigned_pmt_employee_id as owner from stores order by id"))}
    names = dict(session.execute(text("select id, full_name from employees order by id")).all())
    def owner(key):
        return "Unassigned" if key is None else f"{names.get(key, 'Former employee')} (#{key})"

    rows, seen = [], set()
    matched_owners = {}
    for item in saved["stores"]:
        if (not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] in seen
                or not isinstance(item.get("store_number"), str) or not item["store_number"].strip()
                or "assigned_pmt_employee_id" not in item
                or (item["assigned_pmt_employee_id"] is not None and type(item["assigned_pmt_employee_id"]) is not int)):
            raise TerritoryConflict(INCOMPATIBLE)
        seen.add(item["id"])
        prior = item["assigned_pmt_employee_id"]
        now = current.get(item["id"])
        matched = now is not None and now.store_number == item["store_number"]
        if matched:
            matched_owners[item["id"]] = (prior, now.owner)
        rows.append({"Store": item["store_number"], "Previous PMT": owner(prior),
                     "Current PMT": owner(now.owner) if matched else "Unavailable",
                     "Comparison": ("Changed" if now.owner != prior else "Same") if matched else "Unmatched"})
    rows.sort(key=lambda item: (item["Comparison"], item["Store"]))
    version = sha256(json.dumps([slug, row["id"], rows]).encode()).hexdigest()
    if schedule:
        from pandas import isna
        from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows
        from src.react_workflows import published_runs

        run_id, expected = schedule
        if expected != version:
            raise TerritoryConflict("Assignments changed. Refresh the undo review.")
        run = next((item for item in published_runs(session) if item["id"] == run_id), None)
        if run is None:
            raise TerritoryConflict("This saved schedule is unavailable in this workspace.")
        # A separately selected plan is evidence for review only. Never infer the omitted route.
        stops = get_current_active_pmt_schedule_rows(
            run_id, session=session, include_completed=True, deduplicate=False,
            include_snapshot=run["status"].strip().lower() != "published",
        )
        label = f"#{run_id} · {run['run_name']} · {run['status']}"
        rows = []
        for stop in stops.sort_values(["schedule_date", "sequence_number", "schedule_item_id"]).itertuples():
            pair = matched_owners.get(stop.store_id)
            technician = None if isna(stop.employee_id) else int(stop.employee_id)
            rows.append({"Store": stop.store_number or "Unavailable",
                         "Previous PMT": owner(pair[0]) if pair else "Unavailable",
                         "Current PMT": owner(current[stop.store_id].owner) if stop.store_id in current else "Unavailable",
                         "Comparison": ("Changed" if pair[0] != pair[1] else "Same") if pair else "Unmatched",
                         "Scheduled PMT": owner(technician), "Date": stop.schedule_date.isoformat(),
                         "Stop": None if isna(stop.sequence_number) else int(stop.sequence_number),
                         "Status": stop.status, "Selected plan": label})
        version = sha256(json.dumps([version, run_id, label, rows]).encode()).hexdigest()
    if export is not None:
        if not rows or export != f"assignments-{version}-1":
            raise TerritoryConflict("Refresh the review before downloading the latest comparison.")
        return work_order_workbook(list(rows[0]), rows)
    if comparison is not None:
        expected, query, page, status = comparison
        if expected != version:
            raise TerritoryConflict("Assignments changed. Refresh the undo review.")
        if status not in ("", "Changed", "Same", "Unmatched"):
            raise ValueError("Invalid comparison filter.")
        query = query.casefold()
        keys = ("Store", "Previous PMT", "Current PMT") + (("Scheduled PMT", "Date", "Status") if schedule else ())
        matches = [item for item in rows if (not status or item["Comparison"] == status)
                   and (not query or any(query in str(item[key]).casefold() for key in keys))]
        return {"rows": matches[(page - 1) * 25:page * 25], "total": len(matches)}
    return {"available": True, "priorOwners": rows[:25], "version": version, "total": len(rows),
            "changed": sum(item["Comparison"] == "Changed" for item in rows),
            "unmatched": sum(item["Comparison"] == "Unmatched" for item in rows)}


def _compare_prior_orders(session, slug, prior, visible):
    """Use the upload comparison rules on just this page of matching order IDs."""
    import pandas as pd
    from sqlalchemy import select
    from src.models import PMWorkOrderSnapshot as Order
    from src.pm_work_order_analytics import COMPARE_FIELDS, compare_records, normalize_value

    keys = [item["work_order_id"] for item in prior]
    if not keys:
        return
    if any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
        raise TerritoryConflict(INCOMPATIBLE)
    fields = [field for field in COMPARE_FIELDS if field != "status"]
    current = {item.work_order_id: item for item in session.execute(select(
        Order.work_order_id, Order.store_number, Order.original_status, Order.present_in_latest_upload,
        *(getattr(Order, field) for field in fields),
    ).where(Order.workspace_key == slug, Order.work_order_id.in_(keys))).mappings()}

    def comparable(item):
        record = {field: item.get(field) for field in ["work_order_id", "store_number", *fields]}
        record["status"] = item.get("original_status") or item.get("normalized_status")
        for field in ("actual_work_start", "actual_work_end"):
            if record[field] is not None:
                record[field] = pd.Timestamp(record[field])
        return record

    pairs = [(comparable(item), comparable(current[item["work_order_id"]]))
             for item in prior if item["work_order_id"] in current]
    normalized = {normalize_value(key): key for key in keys}
    if len(normalized) != len(keys):
        raise TerritoryConflict(INCOMPATIBLE)
    differences = {key: [] for key in keys}
    if pairs:
        for event in compare_records(pd.DataFrame([old for old, _ in pairs]), pd.DataFrame([new for _, new in pairs])):
            differences[normalized[event["work_order_id"]]].append({key: event[key] for key in
                ("event_type", "field_name", "previous_value", "new_value")})
    for key, row in zip(keys, visible):
        now = current.get(key)
        row["current_status"] = now.normalized_status if now else None
        row["current_technician"] = now.pm_technician if now else None
        row["presence"] = ("No current record" if not now else "Upload presence unknown" if now.present_in_latest_upload is None
                           else "In latest upload" if now.present_in_latest_upload else "Absent from latest upload")
        row["differences"] = differences[key] if now else None


def _analytics_review(session, row, saved, slug, export, comparison=None):
    """A legacy flush saved the run header before the undo point. Never replay a partial import."""
    from src.models import PMWorkOrderSnapshot, PMWorkOrderChangeEvent
    from src.react_workflows import WORK_ORDER_EXPORT_SIZE, work_order_workbook

    models = {"orders": PMWorkOrderSnapshot, "events": PMWorkOrderChangeEvent}
    if not slug or set(saved) - {model.__tablename__ for model in models.values()}:
        raise TerritoryConflict(INCOMPATIBLE)
    version = sha256(f"{slug}/{row['id']}/".encode() + row["snapshot_json"].encode()).hexdigest()
    if comparison and comparison[1] != version:
        raise TerritoryConflict("The backup changed. Refresh the undo review.")
    counts = {}
    for key, model in models.items():
        table = model.__tablename__
        if table not in saved:
            continue
        records = saved[table]
        if not isinstance(records, list) or any(not isinstance(item, dict) or not item.get("workspace_key")
                                                or not item.get("work_order_id") for item in records):
            raise TerritoryConflict(INCOMPATIBLE)
        matching = [item for item in records if item["workspace_key"] == slug]
        counts[key] = len(matching)
        if comparison and comparison[0] == key:
            _, _, query, page, _ = comparison
            fields = ("work_order_id", "store_number", "pm_technician") + (
                ("normalized_status", "assigned_to", "category", "short_description", "close_notes")
                if key == "orders" else ("event_type", "field_name", "previous_value", "new_value", "detected_at")
            )
            if query:
                term = query.casefold()
                matching = [item for item in matching if any(
                    term in str(item.get(field) or "").casefold() for field in fields
                )]
            prior = matching[(page - 1) * 25:page * 25]
            visible = [{field: item.get(field) for field in fields} for item in prior]
            if key == "orders":
                _compare_prior_orders(session, slug, prior, visible)
            return {"total": len(matching), "rows": visible}
        if matching and export is not None and export.startswith(f"{key}-{version}-"):
            part = export.removeprefix(f"{key}-{version}-")
            if not part.isascii() or not part.isdigit() or len(part) > 6 or int(part) < 1:
                raise TerritoryConflict(INCOMPATIBLE)
            offset = (int(part) - 1) * WORK_ORDER_EXPORT_SIZE
            if offset >= len(matching):
                raise TerritoryConflict(INCOMPATIBLE)
            matching = matching[offset:offset + WORK_ORDER_EXPORT_SIZE]
            columns = [column.name for column in model.__table__.columns
                       if column.name not in {"workspace_key", "source_hash"}]
            return work_order_workbook(columns, ({name: item.get(name) for name in columns} for item in matching))
    if export is not None or comparison is not None:
        raise TerritoryConflict("Review the current undo point before downloading.")
    return {"available": True, "label": row["action_label"], "created": row["created_at"],
            "analytics": counts, "part_size": WORK_ORDER_EXPORT_SIZE, "version": version}


def _check_dashboard_stop(session, changes):
    from datetime import date
    import pandas as pd
    from src.scheduler import schedule_publish_conflicts

    stops = changes.get("schedule_items", ([], []))[0]
    if len(stops) != 1:
        raise TerritoryConflict(INCOMPATIBLE)
    stop = stops[0]
    status = session.execute(text("select status from schedules where id=:id"),
                             {"id": stop["schedule_id"]}).first()
    if not status or (status[0] or "").strip().lower() in {"archived", "deleted", "historical", "snapshot"}:
        raise TerritoryConflict("This schedule is no longer active.")
    if stop["deferred_work_order_id"]:
        if session.scalar(text("""select exists(select 1 from schedule_items
                where deferred_work_order_id=:id and status not in ('Cancelled','Skipped','Archived'))"""),
                {"id": stop["deferred_work_order_id"]}):
            raise TerritoryConflict("This deferred order has since been scheduled.")
    elif stop["store_id"]:
        draft = pd.DataFrame([{"store_id":stop["store_id"], "schedule_date":date.fromisoformat(stop["schedule_date"])}])
        if not schedule_publish_conflicts(draft, stop["work_type"], employee_id=stop["employee_id"],
                                          team_id=stop["team_id"], session=session).empty:
            raise TerritoryConflict("The same store is already scheduled for this date and service.")


def latest(session, schema, actor, payload=None, *, slug=None, export=None, comparison=None, schedule=None):
    applying = payload is not None
    inspector = inspect(session.connection())
    installed = set(inspector.get_table_names(schema=schema))
    if applying:
        if payload.get("confirmation") != "UNDO":
            raise ValueError("Type UNDO to confirm.")
        session.execute(text("set local lock_timeout = '2s'"))
        session.execute(text("lock table undo_snapshots in share row exclusive mode"))
    row = session.execute(text("""
        select id, action_label, created_at, table_names,
               case when action_label='Work order import v1' then null else snapshot_json end snapshot_json
        from undo_snapshots where coalesce(action_label,'') not in ('Archived work order reversal','Work order data part v1')
        order by id desc limit 1
    """)).mappings().first() if "undo_snapshots" in installed else None
    if schedule and (applying or not row or row["action_label"] != "PMT cycle assignment changes"
                     or (comparison and comparison[0] != "assignments")):
        raise TerritoryConflict("Refresh the prior assignment review.")
    if comparison is not None:
        expected = "PMT cycle assignment changes" if comparison[0] == "assignments" else "PM work order upload"
        if not row or row["action_label"] != expected or applying or export is not None:
            raise TerritoryConflict("The latest undo point changed. Refresh the undo review.")
    if not row:
        if applying or export is not None:
            raise TerritoryConflict("No undo point remains. Refresh the list.")
        return {"available": False}
    if row["action_label"] == "Work order import v1":
        from src.work_order_undo import review
        if export is not None:
            raise TerritoryConflict("Review the latest work order upload.")
        return review(session, row["id"], slug, actor, payload)
    try:
        saved = json.loads(row["snapshot_json"])
    except (ValueError, TypeError):
        raise TerritoryConflict(INCOMPATIBLE) from None
    if row["action_label"] == "PMT cycle assignment changes":
        if not applying and isinstance(saved, dict) and saved.get("stores"):
            return _prior_owners(session, row, saved, slug, export, comparison[1:] if comparison else None, schedule)
        raise TerritoryConflict("This older undo point omits the published route. Review the schedule and assignments together.")
    if (row["action_label"] == "PM work order upload" and isinstance(saved, dict)
            and "pm_work_order_snapshots" in saved):
        if applying:
            raise TerritoryConflict("The legacy undo point lacks upload history. Nothing was changed.")
        return _analytics_review(session, row, saved, slug, export, comparison)
    if export is not None or comparison is not None:
        raise TerritoryConflict("Review the current undo point before downloading.")
    targeted = isinstance(saved, dict) and set(saved) == {SCOPED}
    if targeted:
        saved = saved[SCOPED]
    pmt = None
    territory = False
    store_types = None
    coverage = None
    if targeted and isinstance(saved, dict):
        if "_territory" in saved:
            territory = saved.pop("_territory")
            store_types = saved.pop("_store_types", None)
            coverage = saved.pop("_coverage", None)
            if coverage is not None and (not isinstance(coverage, str) or len(coverage) != 64):
                raise TerritoryConflict(INCOMPATIBLE)
            if not isinstance(territory, str) or len(territory) != 64 or set(saved) - (DIRECTORY_TABLES if coverage else MAP_TABLES):
                raise TerritoryConflict(INCOMPATIBLE)
        elif "_pmt" in saved:
            pmt = saved.pop("_pmt")
            scope = pmt.get("run") if isinstance(pmt, dict) else None
            runs = scope if isinstance(scope, list) else [scope]
            if (any(type(key) is not int or key <= 0 for key in runs)
                    or set(saved) - PMT_TABLES):
                raise TerritoryConflict(INCOMPATIBLE)
        elif row["action_label"] == "Workspace workbook restored":
            from src.workspace_backup import RESTORE_TABLES
            if set(saved) - set(RESTORE_TABLES):
                raise TerritoryConflict(INCOMPATIBLE)
        elif len(saved) == 1 and set(saved) <= OPERATION_TABLES:
            pass
        elif set(saved) - SCHEDULE_TABLES:
            raise TerritoryConflict(INCOMPATIBLE)
    if not isinstance(saved, dict) or not saved or set(saved) - (set(ORDER) & installed):
        raise TerritoryConflict(INCOMPATIBLE)
    if row["table_names"] and set(map(str.strip, row["table_names"].split(","))) != set(saved):
        raise TerritoryConflict(INCOMPATIBLE)
    if set(saved) & {"uploaded_files", "reports", "custom_city_anchors"} or row["action_label"] in {
            "Admin record deletion", "Settings sample data", "Workspace workbook restored"}:
        if actor["account_role"] != "Admin":
            raise PermissionError("Only an administrator can undo this workspace action.")
    names = [name for name in ORDER if name in saved]
    if applying:
        guarded = set(names) | (installed & {"uploaded_files", "attachment_content", "employees", "pmt_carryover_stores",
                                           "bet_service_expectations", "bet_service_completions", "map_areas",
                                           "store_landscaping_assignments"})
        if pmt:
            guarded.update((PMT_TABLES & installed) | {"stores", "employees"})
        if territory:
            guarded.update(MAP_TABLES & installed)
        if coverage:
            guarded.update(PMT_TABLES & installed)
        if targeted and row["action_label"] == "Remove stop from today’s schedule":
            guarded.add("schedules")
        session.execute(text(f"lock table {', '.join(sorted(guarded))} in share row exclusive mode"))
    digest = sha256(f"{schema}/{slug}/{row['id']}/".encode())
    digest.update(row["snapshot_json"].encode())
    summary, changes = [], {}
    for name in names:
        columns = {column["name"] for column in inspector.get_columns(name, schema=schema)}
        counts, changes[name] = _plan(session, name, saved[name], digest, columns, slug, targeted=targeted)
        summary.append(counts)
    if targeted and row["action_label"] == "Remove stop from today’s schedule":
        _check_dashboard_stop(session, changes)
    if pmt and pmt.get("guard") != _pmt_guard(session, pmt["run"], saved, assignment_import=pmt.get("assignment_import")):
        raise TerritoryConflict("The PMT plan, store coverage or assignments have changed. Nothing was restored.")
    if territory and territory != _map_guard(session, saved):
        raise TerritoryConflict("A previous technician or team changed eligibility. No assignments were restored.")
    if coverage and coverage != _directory_coverage(session, saved):
        raise TerritoryConflict("Scheduled work or coverage changed after the directory update.")
    if store_types is not None:
        from src.react_store_types import check_undo
        check_undo(session, store_types, saved.get("stores", {}).get("ids", []), applying)
    if not applying:
        return {"available": True, "label": row["action_label"], "created": row["created_at"],
                "tables": summary, "version": digest.hexdigest(), **({"targeted": True} if targeted else {}),
                **({"territory": True} if territory else {})}
    if payload.get("version") != digest.hexdigest():
        raise TerritoryConflict("Workspace records changed. Review the latest undo point again.")
    if territory and "pmt_assignment_changes" in changes:
        # Exclude reversed transfers from operational reports, preserving the audit trail.
        session.execute(text("""
            insert into audit_log(action_type, table_name, record_id, description, created_at)
            select 'Reversed PMT assignment', 'pmt_assignment_changes', id,
                   cast(:username as text) || ' reversed ' || row_to_json(c)::text, now() at time zone 'UTC'
            from pmt_assignment_changes c where id=any(:ids)
        """), {"username": actor["username"], "ids": changes["pmt_assignment_changes"][1]})
    if pmt and "stores" in changes:
        from src.models import Store
        from src.territory_assignments import record_pmt_assignment_change
        for prior in changes["stores"][0]:
            store = session.get(Store, prior["id"])
            if store is None:
                raise TerritoryConflict(INCOMPATIBLE)
            source = ("React PMT assignment undo" if row["action_label"] == "Import PMT store assignments"
                      else "React PMT publication undo")
            record_pmt_assignment_change(session, store, store.assigned_pmt_employee_id,
                                         prior["assigned_pmt_employee_id"], source,
                                         "Restored", f"undo-{row['id']}", actor=actor["username"])
        session.flush()
    # Both ends can be new or missing. Stage the nullable drop-ship reference
    # only for rows in the reviewed change and restore it after stores exist.
    deferred = []
    if "employees" in changes and "stores" in changes:
        employees, removed = changes["employees"]
        for employee in employees:
            if employee.get("drop_ship_store_id") is not None:
                deferred.append({"employee": employee["id"], "store": employee["drop_ship_store_id"]})
                employee["drop_ship_store_id"] = None
        if removed and changes["stores"][1]:
            session.execute(text("""
                update employees set drop_ship_store_id=null
                where id=any(:employees) and drop_ship_store_id=any(:stores)
            """), {"employees": removed, "stores": changes["stores"][1]})
    for name in names:
        records = changes[name][0]
        if records:
            # Bind all values. Identifiers come only from the allowlist and installed schema.
            quote = session.get_bind().dialect.identifier_preparer.quote_identifier
            assignments = ", ".join(f"{quote(key)}=excluded.{quote(key)}" for key in records[0] if key != "id")
            session.execute(text(f"""
                insert into {name} select * from jsonb_populate_recordset(null::{name}, cast(:rows as jsonb))
                on conflict (id) do update set {assignments}
            """), {"rows": json.dumps(records)})
    if deferred:
        session.execute(text("update employees set drop_ship_store_id=:store where id=:employee"), deferred)
    for name in reversed(names):
        ids = changes[name][1]
        if ids:
            _guard_removal(session, name, ids, installed)
            session.execute(text(f"delete from {name} where id = any(:ids)"), {"ids": ids})
    session.execute(text("delete from undo_snapshots where id=:id"), {"id": row["id"]})
    session.add(AuditLog(action_type="Workspace undo", table_name="undo_snapshots", record_id=row["id"],
                         description=f"{actor['username']} reversed {row['action_label']}"))
    return {"message": "Restored the reviewed workspace records."}
