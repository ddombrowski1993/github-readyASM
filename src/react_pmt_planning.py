"""Workspace adapter for the shared PMT planning algorithms."""
from contextlib import contextmanager
from datetime import date, timedelta
from functools import lru_cache, partial
from hashlib import sha256
import json

import pandas as pd
from sqlalchemy import select

from src import pmt_planning as planning, pmt_schedule_writes as writes
from src.react_undo import track_schedule_changes
from src.models import AuditLog, Employee, PMTScheduleRun, Store, Team
from src.pmt_carryover import carryover_records, lock_import_writes, priority_store_ids, validate_route_store_set
from src.pmt_schedule_reader import current_assignments_from_database, distinguish_technicians, month_only_visit, read_query
from src.react_territories import TerritoryConflict, assignment_changes
from src.react_workflows import json_records
from src.scheduler import TERRITORY_DIRECTIONS
from src.territory_assignments import employee_role_matches

MODES = ("Monthly store list only", "Monthly schedule with dates", "Monthly schedule with daily stops", planning.DAILY_LIMIT)
DIRECTIONS = (planning.PMT_RECOMMENDED_ROUTE, *TERRITORY_DIRECTIONS, *planning.HOME_OPTIONS)
PUBLISH_ACTIONS = ("new-cycle", "add-missing", "replace-unfinished")
DRAFT_EXPORTS = {"xlsx": "xlsx", "pdf": "pdf", "full": "xlsx", "routes": "xlsx", "options": "xlsx",
                 "unscheduled": "xlsx", "map": "html", "route-csv": "csv", "raw": "xlsx"}
DRAFT_FIELDS = [
    "technician", "month", "schedule_date", "sequence_number", "store_number", "address", "city", "state",
    "distance_from_home", "miles_from_previous_stop", "estimated_drive_time", "status", "notes", "employee_id",
    "store_id", "month_start", "zip", "home_latitude", "home_longitude", "latitude", "longitude", "work_type",
]


def calendar_month(value):
    try:
        result = date.fromisoformat(value + "-01")
    except (TypeError, ValueError):
        raise ValueError("Select a valid schedule month.") from None
    if not 1900 <= result.year <= 9997:
        raise ValueError("Select a valid schedule year.")
    return result


def properties(session):
    assignments = current_assignments_from_database(session)
    profiles = session.execute(select(
        Employee.id, Employee.full_name, Employee.updated_at, Employee.role, Employee.monthly_pmt_store_target,
        Employee.home_latitude, Employee.home_longitude,
    ).where(Employee.active.is_(True)).order_by(Employee.full_name, Employee.id)).all()
    assigned = set(assignments.employee_id)
    result = planning_options(assignments, {row.id: row.updated_at for row in profiles})
    result["receivers"] = [
        {"id": row.id, "name": row.full_name, "saved_target": row.monthly_pmt_store_target or 10,
         "has_home": row.home_latitude is not None and row.home_longitude is not None}
        for row in profiles if row.id not in assigned and employee_role_matches(row.role, "PMT")
    ]
    people = result["technicians"] + result["receivers"]
    roster = pd.DataFrame([{"employee_id": p["id"], "technician": p["name"]} for p in people])
    for person, label in zip(people, distinguish_technicians(roster).get("technician", [])):
        person["name"] = label
    return result


def planning_options(assignments, versions):
    fields = ["store_id", "store_number", "store_city", "latitude", "longitude"]
    return {
        "modes": MODES, "directions": DIRECTIONS, "home_routes": planning.HOME_OPTIONS,
        "priority_directions": list(TERRITORY_DIRECTIONS),
        "technicians": [{
            "id": int(identifier), "name": rows.iloc[0]["technician_name"],
            "has_home": bool(rows.iloc[0][["home_latitude", "home_longitude"]].notna().all()),
            "saved_target": int(rows.iloc[0]["monthly_target"]), "version": versions.get(identifier),
            "stores": json_records(rows[fields]),
        } for identifier, rows in assignments.groupby("employee_id", sort=False)],
    }


def publication_review(session, draft, current, targets, start, end, action, *, lock=False):
    """Show exactly which saved stops participate in the selected legacy publish mode."""
    employees = draft["employee_id"].unique().tolist()
    stores = draft["store_id"].unique().tolist() if action == "new-cycle" else []
    query = writes.pmt_new_cycle_conflicts(employees, start, end, stores).add_columns(PMTScheduleRun.schedule_mode)
    if lock:
        from src.models import ScheduleItem
        query = query.with_for_update(of=ScheduleItem)
    saved = pd.DataFrame(session.execute(query).mappings().all())
    result = {"coverage": [], "issues": [], "overlaps": [], "blocked": "", "publication": action}
    if action == "new-cycle":
        coverage, issues = writes.pmt_cycle_coverage(draft, current, targets)
        result.update(coverage=json_records(coverage), issues=json_records(issues))
        if not saved.empty:
            saved["action"] = saved["can_archive"].map({True: "Archive", False: "Keep"})
    else:
        # The original add/replace writer checks duplicates by owner, store and month.
        keys = ["employee_id", "store_id", "month_start"]
        proposed = writes.pmt_publish_stop_keys(draft, "month_start")
        if not pd.to_datetime(proposed["schedule_date"]).dt.to_period("M").eq(proposed["month_start"]).all():
            raise ValueError("Review draft dates outside the planned month before publishing.")
        if not saved.empty:
            saved = writes.pmt_publish_stop_keys(saved, "schedule_date")
            matches = pd.MultiIndex.from_frame(saved[keys]).isin(pd.MultiIndex.from_frame(proposed[keys]))
            completed = saved["status"].fillna("").str.strip().str.lower().eq("completed")
            replace = action == "replace-unfinished"
            supersede = saved["can_archive"] & replace
            duplicates = matches & (completed | (saved["can_archive"] & (not replace)))
            if len(saved.loc[duplicates, keys].drop_duplicates()) >= len(proposed[keys].drop_duplicates()):
                result["blocked"] = "All draft stops already exist for these technicians, stores and months."
            saved["action"] = "Keep"
            saved.loc[duplicates, "action"] = "Keep and skip duplicate"
            saved.loc[supersede, "action"] = "Supersede"
            saved = saved.loc[duplicates | supersede | (completed & replace)].drop(columns="month_start")
    result["overlaps"] = json_records(saved)
    for row in result["overlaps"]:
        row["month_only"] = month_only_visit(row.pop("schedule_mode"), row["schedule_source"])
    return result


def draft_display_rows(rows, mode):
    """Format only the report copy after schedule checks and version validation."""
    if mode != "Monthly store list only" or rows.empty:
        return rows
    months = pd.to_datetime(rows["month_start"]).dt.strftime("%Y-%m")
    return rows.assign(schedule_date=months, month_start=months)


def export_draft(draft, overflow, data, variant):
    from src import pmt_schedule_exports as exports
    from src.schedule_views import draft_map, report_bytes

    draft = draft_display_rows(distinguish_technicians(draft), data.get("mode"))
    overflow = distinguish_technicians(overflow)
    if variant == "unscheduled":
        if overflow.empty:
            raise ValueError("There are no unscheduled stores to export.")
        frame = overflow
    elif draft.empty:
        raise ValueError("Generate at least one draft stop before exporting.")
    elif variant in {"xlsx", "pdf", "raw"}:
        from src.pmt_run_reports import active_download, review_active_export

        active, review = review_active_export(draft)
        if not review["valid"]:
            raise ValueError("Review the duplicate or incorrectly assigned stops in this draft.")
        return active_download(active, variant, data.get("report_employee"))
    elif variant == "full":
        frame = draft[DRAFT_FIELDS]
    elif variant == "routes":
        frame = exports.route_table_view(exports.saved_route_rows(draft))
    elif variant == "options":
        if draft[["home_latitude", "home_longitude"]].isna().any().any():
            raise ValueError("Save starting coordinates for all included technicians to compare both routes.")
        alternatives = []
        for _, pool in draft.groupby(["month_start", "employee_id"]):
            lat, lon = pool.iloc[0][["home_latitude", "home_longitude"]]
            for method, note in ((planning.HOME_ROUTE, "One store per day, starting from home."),
                                 (planning.NEXT_ROUTE, "Continue from the previous store.")):
                ordered = planning.home_route_stops(pool, method, lat, lon)
                ordered["sequence_number"] = range(1, len(ordered) + 1)
                rows = exports.saved_route_rows(ordered)
                rows["route_type"] = method
                rows["notes"] = note
                alternatives.append(rows)
        frame = exports.route_table_view(pd.concat(alternatives, ignore_index=True))
    elif variant in {"map", "route-csv"}:
        employee = data.get("map_employee")
        if type(employee) is not int:
            raise ValueError("Choose one technician to download a route.")
        start, end = calendar_month(data.get("map_start")), calendar_month(data.get("map_end"))
        route = exports.draft_route_for_month_range(draft, employee, start, end)
        if route.empty:
            raise ValueError("No draft stops for this technician and month range.")
        if variant == "map":
            return draft_map(json_records(route), preserve_order=True)
        frame = route
    else:
        raise ValueError("Unsupported draft export.")
    return report_bytes(exports.pmt_excel_output_rows(frame), DRAFT_EXPORTS[variant], "PMT draft")


def schedule_mode(data):
    mode = data.get("mode")
    if mode == planning.DAILY_LIMIT:
        limit = data.get("daily_limit")
        if type(limit) is not int or not 1 <= limit <= 60:
            raise ValueError("Choose a daily limit of 1 to 60 stores.")
        exclusions = [name for name in ("weekends", "holidays", "PTO") if data.get("avoid_" + name.lower(), True) is True]
        calendar = "Skip " + ", ".join(exclusions) if exclusions else "All dates"
        mode = f"{planning.DAILY_LIMIT} · {limit} per day · {calendar}"
    return mode


def draft_preview(session, data, *, actor=None, review=False, export_format=None, temporary=None):
    if actor is not None:
        from src.react_pmt_guards import lock
        lock(session)
    start = calendar_month(data.get("start"))
    end = calendar_month(data.get("end"))
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    default = data.get("default_target")
    mode, direction, releases = (data.get(key) for key in ("mode", "direction", "technicians"))
    if not 1 <= months <= 12 or type(default) is not int or not 1 <= default <= 60:
        raise ValueError("Select an ordered range of up to 12 months and a target from 1 to 60.")
    if mode not in MODES or direction not in DIRECTIONS or not isinstance(releases, list) or not releases:
        raise ValueError("Select technicians, a route direction, and a schedule mode.")
    mode = schedule_mode(data)
    if any(not isinstance(row, dict) or type(row.get("id")) is not int for row in releases):
        raise ValueError("Select valid technicians for this draft.")
    identifiers = {row["id"] for row in releases}
    if len(identifiers) != len(releases):
        raise ValueError("Each technician can only be selected once.")
    current = current_assignments_from_database(session) if temporary is None else temporary
    by_tech = {int(identifier): rows for identifier, rows in current.groupby("employee_id", sort=False)}
    receivers = data.get("receivers", [])
    if (not isinstance(receivers, list) or len(receivers) > 50 or (temporary is not None and receivers)
            or any(not isinstance(item, dict) or type(item.get("id")) is not int for item in receivers)
            or len({item["id"] for item in receivers}) != len(receivers)):
        raise ValueError("Choose distinct receiving technicians from the saved roster.")
    receiver_ids = {item["id"] for item in receivers}
    if receiver_ids.intersection(by_tech):
        raise TerritoryConflict("A receiving technician now has assignments. Reload and review the roster.")
    selected = []
    targets = []
    directions = {}
    for release in releases:
        identifier = release["id"]
        directions[identifier] = release.get("direction", direction)
        if directions[identifier] not in DIRECTIONS:
            raise ValueError("Choose a supported direction for each technician.")
        rows = by_tech.get(identifier)
        if rows is None:
            raise TerritoryConflict("A selected technician no longer has assigned stores.")
        included = release.get("stores")
        override = release.get("target")
        if included is not None:
            if (not isinstance(included, list) or not included or any(type(item) is not int for item in included)
                    or len(included) != len(set(included))
                    or not set(included) <= set(rows["store_id"])):
                raise TerritoryConflict("A selected store is unavailable or no longer assigned to the technician.")
            rows = rows[rows["store_id"].isin(included)]
        if override is not None and (type(override) is not int or not 1 <= override <= 60):
            raise ValueError("Technician targets must be between 1 and 60 stores per month.")
        targets.append({
            "employee_id": identifier, "technician_name": rows.iloc[0]["technician_name"],
            "assigned_stores": rows["store_id"].nunique(), "saved_target": rows.iloc[0]["monthly_target"],
            "target_override": override,
        })
        selected.append(rows)
    assignments = pd.concat(selected)
    if receivers:
        query = select(Employee).where(Employee.active.is_(True), Employee.id.in_(receiver_ids)).order_by(Employee.id)
        profiles = {row.id: row for row in session.scalars(query.with_for_update() if actor is not None else query)
                    if employee_role_matches(row.role, "PMT")}
        if receiver_ids != profiles.keys():
            raise TerritoryConflict("A receiving technician is unavailable. Review active PMT technicians.")
        for item in receivers:
            identifier = item["id"]
            profile = profiles[identifier]
            override = item.get("target")
            chosen = item.get("direction", direction)
            if chosen not in DIRECTIONS or (override is not None and (type(override) is not int or not 1 <= override <= 60)):
                raise ValueError("Check the receiving technician’s direction and monthly target.")
            directions[identifier] = chosen
            targets.append({
                "employee_id": identifier, "technician_name": profile.full_name, "assigned_stores": 0,
                "saved_target": profile.monthly_pmt_store_target or 10, "target_override": override,
            })
            by_tech[identifier] = pd.DataFrame([{
                "technician_name": profile.full_name, "home_latitude": profile.home_latitude,
                "home_longitude": profile.home_longitude,
            }])
    summary = planning.pmt_monthly_target_summary(pd.DataFrame(targets), default, months, data.get("use_saved") is True)
    target_values = summary.set_index("employee_id")["monthly_target"].to_dict()
    query = partial(read_query, session=session)
    history, backlog = planning.pmt_store_history(query)
    imported = priority_store_ids(carryover_records(session, open_only=True, before=start))
    priority_owners = dict(current.loc[current["store_id"].isin(imported), ["store_id", "employee_id"]]
                           .itertuples(index=False, name=None))
    territories = planning.prioritize_territories(assignments, start, history, backlog, priority_owners)
    if receivers or any("direction" in release for release in releases):
        direction = directions
    workday = lru_cache(maxsize=None)(partial(planning.first_workday, require_in_month=True, query=query))
    draft, overflow = planning.build_pmt_draft(
        assignments, start, months, target_values, direction, data.get("avoid_weekends", True) is True,
        data.get("avoid_holidays", True) is True, data.get("avoid_pto", True) is True, mode, territories, workday=workday, query=query,
    )
    if not draft.empty:
        outside = draft[draft.schedule_date.map(planning.month_start).ne(draft.month_start)]
        if not outside.empty:
            stop = outside.iloc[0]
            raise planning.RouteConfigurationError(
                f"{stop.technician} has stops outside {stop.month}. Reduce the monthly target or use a daily stop limit."
            )
    owner_changes = []
    # Hash the same disambiguated labels as the initial browser response.
    roster = distinguish_technicians(summary.rename(columns={"technician_name": "technician"}))
    labels = roster.set_index("employee_id")["technician"]
    summary["technician_name"] = roster["technician"]
    for frame in (draft, overflow):
        if not frame.empty and {"employee_id", "technician"} <= set(frame):
            frame["technician"] = frame["employee_id"].map(labels).fillna(frame["technician"])
    choices = data.get("route_choices", [])
    if not isinstance(choices, list):
        raise ValueError("Choose routes for the selected technicians.")
    proposal = data.get("preview_route")
    if proposal is not None and (actor is not None or review or export_format):
        raise ValueError("Apply or discard the current route preview first.")
    if "source_version" in data or choices or proposal is not None:
        source = {"targets": json_records(summary), "draft": json_records(draft),
                  "unscheduled": json_records(overflow), "owner_changes": []}
        if data.get("source_version") != sha256(json.dumps(source, sort_keys=True).encode()).hexdigest():
            raise TerritoryConflict("Draft inputs changed. Regenerate the schedule before editing.")
    generated = draft
    if "edits" in data:
        draft = apply_draft_edits(draft, data["edits"], start, end, target_values, by_tech, directions)
        if "original_employee_id" in draft:
            if temporary is not None:
                raise ValueError("Save workbook assignments before changing draft ownership.")
            current, owner_changes = proposed_assignments(session, draft, current, summary)
        if data["edits"] and mode.startswith(planning.DAILY_LIMIT):
            for (employee, month), group in draft.groupby(["employee_id", "month_start"]):
                limit, available = planning.limited_workdays(mode, month, int(employee), query=query)
                if not group["schedule_date"].isin(available).all() or group["schedule_date"].value_counts().max() > limit:
                    raise ValueError("Check availability and the daily stop limit for " + group.iloc[0]["technician"] + ".")
    if owner_changes:
        draft["technician"] = draft["employee_id"].map(labels)
    comparisons = []
    if choices or proposal is not None:
        from src.react_pmt_routes import apply_choices

        # Pin only the precision the planner could actually select.
        monthly = mode == "Monthly store list only"
        if data.get("edits") and not draft.empty:
            field = "month_start" if monthly else "schedule_date"
            dates = generated.set_index("store_id")[field]
            draft["fixed_date"] = draft[field].where(draft[field].ne(draft.store_id.map(dates)), None)
        if proposal is not None:
            return apply_choices(draft, choices, proposal, monthly=monthly)
        draft, comparisons = apply_choices(draft, choices, monthly=monthly)
        draft = draft.drop(columns="fixed_date", errors="ignore")
    payload = {"targets": json_records(summary), "draft": json_records(draft), "unscheduled": json_records(overflow),
               "owner_changes": owner_changes}
    draft_version = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if "draft_version" in data and data["draft_version"] != draft_version:
        raise TerritoryConflict("The draft changed. Generate a fresh draft and review the stops.")
    if export_format:
        return export_draft(draft, overflow, data, export_format)
    if not review and actor is None:
        payload["draft_version"] = draft_version
        payload["route_comparisons"] = comparisons
        payload["months"] = []
        payload["routes"] = []
        if not draft.empty:
            from src.pmt_run_reports import review_active_export

            _, payload["export_review"] = review_active_export(draft)
            for employee, stops in draft.groupby("employee_id"):
                stops = stops.sort_values(["month_start", "sequence_number"])
                linked = stops.assign(link_miles=planning.pmt_stop_miles(stops))
                for month, group in linked.groupby("month_start"):
                    payload["months"].append({
                        "employee_id": int(employee), "technician": group.iloc[0]["technician"],
                        "month": month.isoformat()[:7], "stops": len(group),
                        "direction": group.iloc[0]["route_direction"],
                        "stores": " → ".join(group["store_number"].astype(str)),
                        "within": float(group["miles_from_previous_stop"].sum()),
                        "bridge": float(group["link_miles"].fillna(0).iloc[0]),
                    })
                chosen = directions[employee]
                miles = planning.pmt_full_route_miles(stops)
                recommended = miles
                if chosen != planning.PMT_RECOMMENDED_ROUTE or data.get("edits"):
                    candidates = stops if owner_changes else territories[employee][0]
                    if not owner_changes and chosen in planning.HOME_OPTIONS:
                        candidates = candidates[candidates["store_id"].isin(stops["store_id"])]
                    routes, _ = planning.pmt_monthly_routes(candidates, target_values[employee], months,
                                                           planning.PMT_RECOMMENDED_ROUTE)
                    recommended = planning.pmt_full_route_miles(pd.concat(routes)) if routes else None
                custom = next((item for item in comparisons if item["employee_id"] == employee), None)
                if custom:
                    recommended = custom["before"]["between"]
                    chosen = custom["mode"].title() + " · " + chosen
                payload["routes"].append({
                    "employee_id": int(employee), "technician": stops.iloc[0]["technician"], "direction": chosen,
                    "within": round(float(stops["miles_from_previous_stop"].sum()), 1),
                    "stops": len(stops), "miles": round(miles, 1) if len(stops) > 1 else None,
                    "recommended": round(recommended, 1) if len(stops) > 1 and recommended is not None else None,
                })
        return payload
    if draft.empty:
        raise ValueError("Generate at least one draft stop before reviewing publication.")
    if temporary is not None:
        # Temporary routes may use proposed owners, but publication must use the
        # current workspace roster and the full assignment set for coverage checks.
        current = current_assignments_from_database(session)
        keys = ["store_id", "employee_id"]
        owners = set(current[keys].itertuples(index=False, name=None))
        if not set(assignments[keys].itertuples(index=False, name=None)) <= owners:
            raise TerritoryConflict("Save the proposed employee and store assignments before publishing this route.")
    earliest = start
    latest = planning.add_months(start, months) - timedelta(days=1)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 220:
        raise ValueError("Enter a schedule name up to 220 characters.")
    name = name.strip()
    action = data.get("publication", "new-cycle")
    if action not in PUBLISH_ACTIONS:
        raise ValueError("Choose a supported publishing option.")
    if owner_changes and action != "new-cycle":
        raise ValueError("Publish reviewed ownership changes with Start a New Cycle.")
    payload.update(publication_review(session, draft, current, target_values, earliest, latest, action, lock=actor is not None))
    from src.react_pmt_guards import publication_holds
    replaced = [r["item_id"] for r in payload["overlaps"] if r["action"] in ("Archive","Supersede")]
    skipped = {(r["employee_id"],r["store_id"]) for r in payload["overlaps"]
               if r["action"] == "Keep and skip duplicate" or (action=="new-cycle" and not r["can_archive"])}
    pending = draft.loc[[(r.employee_id,r.store_id) not in skipped for r in draft.itertuples()]]
    revision, holds = publication_holds(session,pending,replaced,monthly=mode=="Monthly store list only",mode=mode)
    if holds and not payload["blocked"]:
        payload["blocked"] = " | ".join(holds[:10])
    if comparisons:
        protected = {row["store_id"] for row in payload["overlaps"]
                     if not row["can_archive"] or row["action"] == "Keep and skip duplicate"}
        selected = {key for item in comparisons for key in item["stores"]}
        if selected & protected:
            payload["blocked"] = "Some route stops would be skipped because of saved work. Review the schedule before publishing."
    if owner_changes:
        moved = {row["id"] for row in owner_changes}
        if any(row["store_id"] in moved and not row["can_archive"] for row in payload["overlaps"]):
            payload["blocked"] = "A reassigned store has completed work during this cycle. Review saved work first."
    signature = sha256(json.dumps([revision, name, mode, str(start), months, direction, default, payload], sort_keys=True).encode()).hexdigest()
    if actor is None:
        return {**payload, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("The draft or saved schedules changed. Review publication again.")
    if payload["blocked"]:
        raise TerritoryConflict(payload["blocked"])
    track_schedule_changes(session, "Publish PMT cycle", publication=True)
    if owner_changes:
        if data.get("confirm_assignments") is not True or payload["issues"]:
            raise TerritoryConflict("Resolve coverage issues and confirm PMT ownership changes separately.")
        save_draft_owners(session, owner_changes, actor)
    result = writes.publish_draft(
        session, actor, draft, overflow, name, start, months, default, direction, mode,
        action == "replace-unfinished", new_cycle=action == "new-cycle", monthly_targets=target_values,
        workspace_locked=True,
    )
    session.add(AuditLog(action_type="pmt schedule run published", table_name="pmt_schedule_runs",
                         record_id=result["run_id"], description=(
                             f"{action} · " + "{created} items created, {skipped} skipped, {archived} archived, {completed_kept} completed kept".format(**result)
                         )))
    session.commit()
    return result


def proposed_assignments(session, draft, current, summary):
    moved = draft[draft.employee_id != draft.original_employee_id]
    if len(moved) > 60:
        raise ValueError("Review up to 60 PMT ownership changes at a time.")
    if moved.status.eq("Completed").any():
        raise ValueError("Review completed work separately before changing ownership.")
    stores = {store.id: store for store in session.scalars(select(Store).where(Store.id.in_(moved.store_id.tolist())))}
    proposed = current.copy()
    changes = []
    for target, group in moved.groupby("employee_id", sort=True):
        name = group.iloc[0].technician
        if session.scalar(select(Team.id).where(Team.team_name == name, Team.team_type != "PMT")):
            raise TerritoryConflict(f"A different team uses the name {name}. Review Teams before changing ownership.")
        items = []
        for row in group.itertuples():
            store = stores.get(row.store_id)
            if not store or not store.updated_at or store.assigned_pmt_employee_id != row.original_employee_id:
                raise TerritoryConflict("Store ownership changed. Reload the planner and review the assignments.")
            items.append({"id": store.id, "version": store.updated_at.isoformat()})
        target = int(target)
        review = assignment_changes(session, {"layer": "pmt", "stores": items, "target": target}, None, save=False)
        for row in review:
            store = stores[row["id"]]
            changes.append({**row, "target": target, "version": store.updated_at.isoformat()})
        mask = proposed.store_id.isin(group.store_id)
        proposed.loc[mask, "employee_id"] = target
        proposed.loc[mask, "technician_name"] = name
    # Capacity includes released overflow as well as the edited stops.
    for sign, column in ((-1, "original_employee_id"), (1, "employee_id")):
        delta = summary.employee_id.map(moved[column].value_counts()).fillna(0).astype(int)
        summary["assigned_stores"] += sign * delta
    summary["leftover_stores"] = (summary.assigned_stores - summary.total_cycle_capacity).clip(lower=0)
    return proposed, changes


def save_draft_owners(session, changes, actor):
    from uuid import uuid4

    batch = uuid4().hex
    for target in sorted({row["target"] for row in changes}):
        expected = [row for row in changes if row["target"] == target]
        saved = assignment_changes(session, {"layer": "pmt", "target": target, "stores": expected, "confirm": True},
                                   actor, save=True, snapshot=False, batch=batch, change_source="React PMT cycle publication")
        if saved != [{key: row[key] for key in ("id", "store", "from", "to")} for row in expected]:
            raise TerritoryConflict("The reviewed ownership changes no longer match.")
    # Coverage is re-read from the database by the shared publication writer.
    session.flush()


def apply_draft_edits(draft, edits, start, end, targets, by_tech, directions):
    if not isinstance(edits, list) or len(edits) > len(draft) or any(not isinstance(edit, dict) for edit in edits):
        raise ValueError("Provide one edit per generated stop.")
    if not edits:
        return draft
    edited = draft.copy()
    keys = {(int(row.employee_id), int(row.store_id)): index for index, row in draft.iterrows()}
    seen = set()
    for edit in edits:
        key = (edit.get("employee_id"), edit.get("store_id"))
        if any(type(identifier) is not int for identifier in key) or key in seen or key not in keys:
            raise TerritoryConflict("A draft stop changed. Regenerate the draft before applying edits.")
        seen.add(key)
        index = keys[key]
        target = edit.get("target_employee_id", key[0])
        if type(target) is not int or target not in targets:
            raise ValueError("Choose a technician included in this draft.")
        if target != key[0]:
            if "original_employee_id" not in edited:
                edited["original_employee_id"] = edited["employee_id"]
            profile = by_tech[target].iloc[0]
            lat, lon = (planning.to_float(profile[field]) for field in ("home_latitude", "home_longitude"))
            edited.at[index, "employee_id"] = target
            edited.at[index, "technician"] = profile["technician_name"]
            edited.at[index, "route_direction"] = directions[target]
            edited.at[index, "home_latitude"] = lat
            edited.at[index, "home_longitude"] = lon
            distance = None
            if lat is not None and lon is not None and pd.notna(lat) and pd.notna(lon):
                distance = round(planning.haversine_miles(lat, lon, edited.at[index, "latitude"],
                                                         edited.at[index, "longitude"]), 1)
            elif directions[target] in planning.HOME_OPTIONS:
                raise ValueError("Set starting coordinates for the receiving technician.")
            edited.at[index, "distance_from_home"] = distance
        try:
            scheduled = date.fromisoformat(edit.get("schedule_date"))
        except (TypeError, ValueError):
            raise ValueError("Choose a valid schedule date for each stop.") from None
        month = edited.at[index, "month_start"]
        if "planned_month" in edit:
            month = calendar_month(edit["planned_month"])
            if month < start or month > end:
                raise ValueError("Move stops only to months in this cycle.")
            edited.at[index, "month_start"] = month
            edited.at[index, "month"] = planning.month_label(month)
        if scheduled.replace(day=1) != month:
            raise ValueError("Choose a date within the stop’s planned month.")
        sequence = edit.get("sequence_number")
        if type(sequence) is not int or sequence < 1:
            raise ValueError("Enter a positive whole number for each stop position.")
        for field, maximum in (("notes", 8000), ("estimated_drive_time", 100)):
            if field in edit:
                value = edit[field]
                if not isinstance(value, str) or len(value) > maximum:
                    raise ValueError(f"Enter up to {maximum} characters for {field.replace('_', ' ')}.")
                edited.at[index, field] = value
        if "status" in edit:
            if edit["status"] not in ("Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay", "Not Completed", "Completed"):
                raise ValueError("Choose a supported PMT stop status.")
            edited.at[index, "status"] = edit["status"]
        edited.at[index, "sequence_number"] = sequence
        edited.at[index, "schedule_date"] = scheduled
    if edited.duplicated(["employee_id", "month_start", "sequence_number"]).any():
        raise ValueError("Each technician’s stops must have a unique position within the planned month.")
    for (employee, month), stops in edited.groupby(["employee_id", "month_start"]):
        if len(stops) > targets[employee]:
            raise ValueError(f"{stops.iloc[0]['technician']} exceeds the monthly target for {planning.month_label(month)}.")
        if stops["sequence_number"].max() > len(stops):
            raise ValueError("Stop positions must start at one and have no gaps in each technician’s month.")
    return planning.refresh_pmt_draft_miles(edited).sort_values(["month_start", "employee_id", "sequence_number"])


HOME_FIELDS = ("address", "city", "state", "zip")


def missing_locations(session):
    """Fetch private profile fields only when the location editor is explicitly opened."""
    from sqlalchemy import func, or_
    from src.models import Store

    assigned = select(Store.id).where(
        Store.assigned_pmt_employee_id == Employee.id, Store.active.is_(True),
        func.coalesce(Store.service_type, "Standard") == "Standard",
    ).exists()
    employees = session.scalars(select(Employee).where(
        Employee.active.is_(True), assigned,
        or_(Employee.home_latitude.is_(None), Employee.home_longitude.is_(None)),
    ).order_by(Employee.full_name, Employee.id))
    return {"missing": [
        {"id": employee.id, "name": employee.full_name, "version": employee.updated_at,
         **{field: getattr(employee, "home_" + field) or "" for field in HOME_FIELDS},
         "latitude": employee.home_latitude, "longitude": employee.home_longitude}
        for employee in employees
    ]}


def locate(session, data):
    from src.geocoding import local_coordinate_estimate
    from src.react_stores import coordinates, text_fields, workspace_geocoder

    if data.get("method") == "local":
        area = text_fields(data, ("city", "state", "zip"))
        if not (area["city"] or area["zip"]):
            raise ValueError("Enter a city or ZIP for a local estimate.")
        found = local_coordinate_estimate(area["city"], area["state"], area["zip"],
                                          query=partial(read_query, session=session))
        if not found:
            raise ValueError("No saved stores match this city or ZIP. Check the state or enter coordinates manually.")
    elif data.get("method") == "public" and data.get("confirm") is True:
        # Never use the employee profile as an input to an external request.
        base = data.get("base")
        if not isinstance(base, dict):
            raise ValueError("Enter a public starting point.")
        address = text_fields(base, HOME_FIELDS)
        if not any(address.values()):
            raise ValueError("Enter a public address, city and state, or ZIP.")
        found = workspace_geocoder(session)(**{key: address[key] for key in ("address", "city", "state")},
                                            zip_code=address["zip"])
        if not found:
            raise ValueError("No match found. Check the public starting point or enter coordinates manually.")
    else:
        raise ValueError("Select a local estimate or confirm the public address lookup.")
    lat, lon = coordinates(found, required=True)
    return {"latitude": lat, "longitude": lon, "quality": found.get("match_quality") or "Address match",
            "match": found.get("display_name") or ""}


def save_locations(session, data, actor):
    from src.react_stores import coordinates, text_fields

    items = data.get("locations")
    if (data.get("confirm") is not True or not isinstance(items, list) or not 1 <= len(items) <= 50
            or any(not isinstance(item, dict) or type(item.get("id")) is not int for item in items)):
        raise ValueError("Confirm up to 50 technician locations at a time.")
    values = {}
    for item in items:
        if item["id"] in values:
            raise ValueError("Choose each technician only once.")
        lat, lon = coordinates(item, required=True)
        fields = text_fields(item, HOME_FIELDS)
        values[item["id"]] = {"home_latitude": lat, "home_longitude": lon,
                              **{"home_" + key: value for key, value in fields.items() if value}}
    lock_import_writes(session)
    employees = checked_profiles(session, items)
    if any(e.home_latitude is not None and e.home_longitude is not None for e in employees):
        raise TerritoryConflict("A home location is already saved. Reload before reviewing missing locations.")
    track_schedule_changes(session, "PMT home coordinates saved", pmt_run=[])
    for employee in employees:
        for field, value in values[employee.id].items():
            setattr(employee, field, value)
    session.add(AuditLog(action_type="PMT home coordinates saved", table_name="employees",
                         description=f"{len(employees)} locations saved by {actor}."))
    session.commit()
    return {"saved": len(employees)}


def checked_profiles(session, items):
    proposed = {item["id"]: item for item in items}
    employees = session.scalars(select(Employee).where(Employee.id.in_(proposed)).order_by(Employee.id)
                                .with_for_update()).all()
    eligible = set(current_assignments_from_database(session)["employee_id"])
    if len(employees) != len(items) or not proposed.keys() <= eligible:
        raise TerritoryConflict("One or more selected technicians no longer have PMT assignments.")
    if any(not employee.active or employee.updated_at is None or
           employee.updated_at.isoformat() != proposed[employee.id].get("version") for employee in employees):
        raise TerritoryConflict("An employee profile changed. Reload the planning inputs before saving.")
    return employees


def save_targets(session, data, actor):
    items = data.get("targets")
    if (data.get("confirm") is not True or not isinstance(items, list) or not 1 <= len(items) <= 50
            or any(not isinstance(item, dict) or type(item.get("id")) is not int
                   or type(item.get("target")) is not int or not 1 <= item["target"] <= 60 for item in items)):
        raise ValueError("Confirm the monthly targets, each from 1 to 60 stores.")
    proposed = {item["id"]: item for item in items}
    employees = checked_profiles(session, items)
    track_schedule_changes(session, "PMT Monthly targets saved", pmt_run=[])
    for employee in employees:
        employee.monthly_pmt_store_target = proposed[employee.id]["target"]
    session.add(AuditLog(action_type="PMT monthly targets saved", table_name="employees",
                         description=f"{len(employees)} targets saved by {actor}."))
    session.commit()
    return {"saved": len(employees)}


def priority_preview(session, data, actor=None):
    from src.pmt_schedule_reader import month_only_visit
    from src.react_pmt_guards import bounds, guard as evidence_guard, lock, route_holds

    if actor is not None:
        lock(session)
    start = calendar_month(data.get("start"))
    today = date.today()
    employee = data.get("employee")
    direction = data.get("direction")
    if start < today or type(employee) is not int or direction not in TERRITORY_DIRECTIONS:
        raise ValueError("Choose an upcoming month, assigned technician and compass direction.")
    run, territory, priority, handled, target, current, signature = planning.priority_route_context(session, employee, start, today)
    query = partial(read_query, session=session)
    history, backlog = planning.pmt_store_history(query)
    workday = lru_cache(maxsize=None)(partial(planning.first_workday, require_in_month=True, query=query))
    distribute = partial(planning.distribute_route_across_months, workday=workday)
    route, overflow = planning.build_priority_route(
        territory, priority, handled, start, target, employee, direction,
        history=history, backlog=backlog, distribute=distribute,
    )
    order = data.get("order")
    if order is not None:
        if (not isinstance(order, list) or not order or len(order) != len(route)
                or any(type(item) is not int for item in order) or set(order) != set(route["store_id"])):
            raise ValueError("Include every proposed store exactly once. Rebuild the preview if assignments changed.")
        validate_route_store_set(territory["store_id"], order, overflow["store_id"], handled, priority)
        positions = {identifier: i for i, identifier in enumerate(order, 1)}
        route = distribute(route.assign(**{"Route Order": route["store_id"].map(positions)}), start, target, employee)
    validation = writes.validate_pmt_schedule_proposal(
        current, route, assignments=route, employee_id=employee, monthly_target=target,
        effective_date=start, complete_replacement=True,
    ) if not route.empty else None
    issues = validation["failures"] + validation["warnings"] if validation else ["No routable stores remain."]
    published = session.get(PMTScheduleRun, int(run.id))
    mode = published.schedule_mode
    current = current.copy()
    current["month_only"] = [month_only_visit(mode, source) for source in current["schedule_source"]]
    precision = dict(zip(current["store_id"], current["month_only"]))
    revision = ""
    if not route.empty:
        if max(route["Proposed Date"]) > bounds(start)[1]:
            issues.append("This route extends into a different release cycle. Review the start month or monthly target.")
        route["month_only"] = [precision.get(key, month_only_visit(mode, None)) for key in route["store_id"]]
        revision, holds = evidence_guard(session, zip(route["store_id"], route["Proposed Date"]))
        issues.extend(holds)
        placements = list(zip(route["store_number"], route["Proposed Date"], route["month_only"]))
        issues.extend(route_holds(session, mode, employee, placements, set(current["schedule_item_id"].astype(int))))
    proposed = json_records(route)
    omissions = json_records(overflow)
    signature_values = [sorted(map(repr, value)) if isinstance(value, frozenset) else value for value in signature]
    status = published.status
    review = sha256(json.dumps([int(run.id), run.run_name, status, mode, revision, issues, employee, start.isoformat(), direction, signature_values, proposed, omissions],
                               sort_keys=True).encode()).hexdigest()
    if actor is None:
        existing = {int(row.store_id): (row.schedule_date, row.sequence_number) for row in current.itertuples(index=False)}
        planned = {row["store_id"]: (row["Proposed Date"], row["Proposed Stop"]) for row in route.to_dict("records")}
        shared = existing.keys() & planned.keys()
        unchanged = sum(existing[key] == planned[key] for key in shared)
        return {
            "run_name": run.run_name, "run_id": int(run.id), "status": status,
            "monthly_target": target, "priority_count": len(priority),
            "already_handled": len(handled), "route": proposed, "overflow": omissions, "review": review,
            "current": json_records(current[["store_number", "schedule_date", "sequence_number", "status", "month_only"]]),
            "handled": json_records(territory.loc[territory.store_id.isin(handled), ["store_number", "store_city"]]),
            "assigned": len(territory), "added": len(planned.keys() - existing.keys()),
            "moved": len(shared) - unchanged, "unchanged": unchanged, "issues": issues,
            "months": validation["month_counts"] if validation else {},
        }
    if data.get("confirm") is not True or data.get("review") != review:
        raise TerritoryConflict("The priority route changed or was not confirmed. Preview it again before applying.")
    if issues:
        raise ValueError(" · ".join(issues))

    @contextmanager
    def existing_transaction(_label):
        yield session

    def audit(action, table, record, description):
        session.add(AuditLog(action_type=action, table_name=table, record_id=record,
                             description=f"{description} Applied by {actor}."))

    def apply_in_workspace(*args, before_write, **kwargs):
        def guard(active_session, prepared):
            reviewed = before_write(active_session, prepared)
            track_schedule_changes(active_session, "Apply PMT priority route", pmt_run=int(run.id))
            return reviewed
        return writes.apply_pmt_manage_build_preview(
            *args, before_write=guard, session_scope=existing_transaction, log_action=audit, first_workday=workday, **kwargs,
        )

    result = writes.apply_priority_route(
        int(run.id), employee, route, set(int(value) for value in overflow["store_id"]),
        start, target, signature, apply_preview=apply_in_workspace,
    )
    if result.get("error"):
        raise ValueError(result["error"])
    session.commit()
    return {"saved": result["saved"], "superseded": result["superseded"]}
