"""Scoped review and manual changes for published PMT routes."""
from contextlib import nullcontext
from datetime import date
from functools import lru_cache, partial
from hashlib import sha256
import json

import pandas as pd
from sqlalchemy import select

from src import pmt_planning as planning, pmt_schedule_reader as reader, pmt_schedule_writes as writes
from src.models import AuditLog, Employee, PMTScheduleRun, ScheduleItem, Store
from src.react_pmt_guards import lock as lock_import_writes, placement_issues, protected_visit, route_holds, require_clear, competing, guard
from src.pmt_reconciliation import (
    PMT_ACTIVE_STATUS_VALUES, health_technicians, pmt_export_alignment_diagnostic, pmt_manage_run_items,
    pmt_schedule_conflicts, resolve_pmt_conflicts_keep_assigned, schedule_health, schedule_month_counts,
)
from src.react_territories import TerritoryConflict
from src.react_undo import track_schedule_changes
from src.react_workflows import json_records
from src.scheduler import TERRITORY_DIRECTIONS, order_territory_stores

STATUSES = ("Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay", "Not Completed",
            "Completed", "Skipped", "Cancelled")


def published(session):
    return json_records(reader.read_query("""
        select id, run_name, cycle_start, cycle_end, months from pmt_schedule_runs
        where lower(trim(status)) = 'published' order by created_at desc, id desc
    """, session=session))


def _version(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def cleanup_review(session, run):
    raw = pmt_manage_run_items(run.id, query=partial(reader.read_query, session=session))
    fields = ["schedule_item_id", "schedule_date", "sequence_number", "technician", "assigned_technician",
              "store_number", "city", "state", "status", "schedule_source", "notes", "employee_id", "store_id"]
    rows = json_records(raw.reindex(columns=fields).sort_values("schedule_item_id"))
    outside = []
    counts = {}
    for row in rows:
        status = reader.normalize_schedule_status(row["status"])
        counts[status] = counts.get(status, 0) + 1
        row["schedule_date"] = row["schedule_date"][:10]
        if not run.cycle_start.isoformat() <= row["schedule_date"] <= run.cycle_end.isoformat():
            outside.append({**row, "active": status in reader.PMT_ACTIVE_STATUSES})
    conflicts = []
    if not raw.empty:
        in_period = raw["schedule_date"].between(run.cycle_start, run.cycle_end)
        flagged = pmt_schedule_conflicts(raw[in_period])
        if not flagged.empty:
            blocked = {row["store_id"] for row in outside if row["active"]}
            for store, items in flagged.groupby("store_id", sort=False):
                by_date = items.sort_values(["schedule_date", "sequence_number", "schedule_item_id"])
                owner = by_date.iloc[0]["assigned_pmt_employee_id"]
                owned = by_date[by_date["employee_id"] == owner]
                keep = (owned if not owned.empty else by_date).iloc[0]
                issue = ""
                if reader.visit_scope(items).nunique() > 1:
                    issue = "Review each release cycle separately in Review Schedule Changes."
                elif any(protected_visit(source, None) for source in items["schedule_source"].dropna()):
                    issue = "Review locked or linked visits separately in Review Schedule Changes."
                elif pd.isna(owner):
                    issue = "Assign a PMT in Areas & Maps first."
                elif store in blocked:
                    issue = "Archive the active stop outside this period first."
                elif not items["status"].isin(PMT_ACTIVE_STATUS_VALUES).all():
                    issue = "Review nonstandard statuses first."
                by_date = by_date.copy()
                by_date["month_only"] = [reader.month_only_visit(run.schedule_mode, source)
                                         for source in by_date["schedule_source"].fillna("")]
                if not issue and any(
                    row.schedule_date < (date.today().replace(day=1) if row.month_only else date.today())
                    for row in by_date.itertuples()
                ):
                    issue = "Review past visits and completion evidence separately."
                conflicts.append({
                    "store": int(store), "number": str(keep["store_number"]),
                    "owner": None if pd.isna(owner) else int(owner),
                    "assigned": reader.clean(keep["assigned_technician"]), "issue": issue,
                    "keep": int(keep["schedule_item_id"]),
                    "rows": json_records(by_date[["schedule_item_id", "technician", "schedule_date",
                                                  "sequence_number", "status", "conflict_type", "employee_id", "month_only"]]),
                })
    return {"outside": outside, "total": len(rows), "breakdown": counts, "raw_version": _version(rows),
            "conflicts": conflicts}


PLAN_COLUMNS = ["schedule_date", "sequence_number", "technician", "assigned_technician", "store_number",
                "address", "city", "state", "zip", "status", "cycle_label", "notes"]


def plan_export(session, run_id):
    from src.pmt_schedule_exports import canonicalize_pmt_export_draft, pmt_excel_output_rows

    run = session.get(PMTScheduleRun, run_id)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published plan.")
    frame = reader.get_current_active_pmt_schedule_rows(run_id, include_completed=True, session=session)
    view = canonicalize_pmt_export_draft(reader.distinguish_technicians(frame))
    if not view.empty:
        view["schedule_date"] = [
            day.isoformat()[:7] if reader.month_only_visit(run.schedule_mode, source) else day
            for day, source in zip(view["schedule_date"], view["schedule_source"].fillna(""))
        ]
    output = pmt_excel_output_rows(view.reindex(columns=PLAN_COLUMNS))
    for key in output.select_dtypes(include=["object", "string"]):
        output[key] = output[key].map(lambda v: "'" + v if isinstance(v, str) and v.startswith("=") else v)
    return output


def route(session, run_id, *, lock=False):
    run = session.get(PMTScheduleRun, run_id, with_for_update=lock)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published plan. Historical schedules are read-only.")
    if lock:
        session.execute(select(ScheduleItem.id).where(
            ScheduleItem.pmt_schedule_run_id == run_id, ScheduleItem.work_type == "PMT",
        ).order_by(ScheduleItem.id).with_for_update()).all()
    frame = reader.get_current_active_pmt_schedule_rows(run_id, include_completed=True, session=session)
    active = frame[reader.pmt_active_item_mask(frame)]
    completed = frame[reader.pmt_completed_item_mask(frame)]
    assignments = reader.current_assignments_from_database(session)
    owner = dict(assignments[["store_id", "employee_id"]].itertuples(index=False, name=None))
    ids = set(active["store_id"].dropna())
    fields = ["schedule_item_id", "employee_id", "store_id", "latitude", "longitude", "schedule_source", *PLAN_COLUMNS]
    rows = json_records(reader.distinguish_technicians(frame).reindex(columns=fields).sort_values(
        ["employee_id", "schedule_date", "sequence_number", "schedule_item_id"]
    ))
    for row in rows:
        row["schedule_date"] = row["schedule_date"][:10]
        row["month_only"] = reader.month_only_visit(run.schedule_mode, row.pop("schedule_source"))
        row["editable"] = (row["employee_id"] is not None and owner.get(row["store_id"]) == row["employee_id"]
                           and reader.normalize_schedule_status(row["status"]) in reader.PMT_ACTIVE_STATUSES)
    manual_mask = reader.pmt_manual_completed_item_mask(completed)
    manual = int(manual_mask.sum())
    evidence = completed.reindex(columns=["schedule_item_id", "schedule_source", "created_at", "updated_at"]).copy()
    evidence["manual"] = manual_mask
    evidence_by_id = {row["schedule_item_id"]: row for row in json_records(evidence)}
    for row in rows:
        row.update(evidence_by_id.get(row["schedule_item_id"], {}))
    breakdown = frame["status"].map(reader.normalize_schedule_status).value_counts().to_dict() if not frame.empty else {}
    result = {
        "id": run.id, "name": run.run_name, "start": run.cycle_start.isoformat(), "end": run.cycle_end.isoformat(),
        "cleanup": cleanup_review(session, run),
        "schedule_mode": run.schedule_mode,
        "target": run.default_monthly_target, "directions": [*TERRITORY_DIRECTIONS, "Store number"],
        "published_targets": writes.published_targets(run.notes),
        "people": json_records(reader.distinguish_technicians(assignments[["employee_id", "technician_name"]]
                              .drop_duplicates().rename(columns={"technician_name": "technician"}))
                              .rename(columns={"technician": "technician_name"})),
        "rows": rows, "statuses": STATUSES, "counts": {
            "stores": len(ids), "active": len(active), "technicians": int(active["employee_id"].nunique()),
            "missing": len(set(owner) - ids), "manual": manual, "other_completed": len(completed) - manual,
            "assigned": writes.distinct_store_count(assignments), "breakdown": breakdown,
            "cancelled": int(reader.pmt_canceled_item_mask(frame).sum()),
            "saved": {"technicians": run.technician_count, "stores": run.store_count,
                      "unscheduled": run.unscheduled_count},
        },
    }
    return {**result, "version": _version(result)}


def overview(session, run_id, params):
    from src.pmt_reconciliation import filter_manage_scope, technician_schedule_reconciliation
    from src.react_pmt_planning import calendar_month

    run = session.get(PMTScheduleRun, run_id)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published plan.")
    query = partial(reader.read_query, session=session)
    rows = reader.get_current_active_pmt_schedule_rows(run_id, include_completed=True, session=session)
    # Keep canceled/skipped stops available for review without counting superseded or out-of-cycle stops.
    raw = pmt_manage_run_items(run_id, query=query)
    if not raw.empty:
        canceled = raw[raw.schedule_date.between(run.cycle_start, run.cycle_end)
                       & raw.status.map(reader.normalize_schedule_status).isin({"cancelled", "canceled", "skipped"})]
        if not canceled.empty:
            rows = pd.concat([rows, canceled], ignore_index=True).sort_values(["schedule_date", "sequence_number"])
    people = health_technicians(rows, query=query)
    result = {"people": json_records(people[["employee_id", "technician"]]),
              "months": sorted({month.isoformat()[:7] for month in rows.month_start.dropna()}) if not rows.empty else []}
    if people.empty:
        return result
    employee = writes.scalar_int(params.get("employee") or people.iloc[0]["employee_id"])
    if employee not in people.employee_id.values:
        raise ValueError("Choose a PMT on this schedule or an active technician.")
    month = calendar_month(params["month"]) if params.get("month") else "All months"
    status = params.get("status", "Active")
    if status not in ("Active", "All", "Completed", "Canceled / Skipped"):
        raise ValueError("Choose a supported schedule status.")
    rec = technician_schedule_reconciliation(rows, employee, month, query=query)
    alignment = pmt_export_alignment_diagnostic(rows, employee, month, query=query, reconciliation=rec)
    selected = rec["tech_current_active"] if status == "Active" else filter_manage_scope(rows, employee, month, status)
    fields = ["schedule_item_id", "store_number", "address", "city", "state", "schedule_date", "sequence_number",
              "technician", "assigned_technician", "assigned_pmt", "status", "schedule_source", "scheduled_technician",
              "scheduled_date", "distance_from_home", "notes", "latitude", "longitude"]

    def records(frame):
        result = json_records(frame[[key for key in fields if key in frame]])
        for row in result:
            if reader.month_only_visit(run.schedule_mode, row.get("schedule_source")):
                for field in ("schedule_date", "scheduled_date"):
                    if row.get(field):
                        row[field] = row[field][:7]
        return result

    details = {key: records(rec[key]) for key in ("assigned_not_scheduled", "scheduled_no_longer_assigned",
               "assigned_scheduled_elsewhere", "tech_completed", "tech_canceled")}
    details.update({key: records(alignment[key]) for key in ("assigned_missing_export", "stale_scheduled", "export_extra")})
    if month != "All months" and params.get("future") == "1":
        future = technician_schedule_reconciliation(rows, employee, query=query, assigned_df=rec["assigned_df"])
        active = future["tech_current_active"]
        result["future"] = records(active[active.month_start >= month]) if not active.empty else []
    return {**result, "employee": employee, "counts": {k: int(v) for k, v in rec.items() if k.endswith("_count")},
            "alignment": json_records(alignment["summary"]), "details": {"visible": records(selected), **details}}


def export_trace(session, run_id, employee, query):
    from src.pmt_export_trace import pmt_phase2_validator_self_test, trace_schedule

    matches = query("select id as employee_id, full_name from employees where id = :id", {"id": employee})
    if matches.empty:
        raise ValueError("Choose a technician in this workspace.")
    result = trace_schedule(matches, run_id, safe_query=query, pmt_manage_run_items=partial(pmt_manage_run_items, query=query),
                            published_pmt_run_export_draft=partial(reader.get_current_active_pmt_schedule_rows, session=session))
    canonical = reader.get_current_active_pmt_schedule_rows(run_id, employee_id=employee, session=session)

    def identifiers(frame):
        return set(frame.store_id.dropna().astype(int)) if not frame.empty else set()

    overview = identifiers(result["saved_active"])
    exported = identifiers(result["export_rows"])
    mapped = identifiers(canonical)
    comparisons = [{"comparison": label, "missing": len(right - left), "extra": len(left - right)}
                   for label, left, right in (("Overview vs map", overview, mapped),
                                              ("Overview vs export", overview, exported),
                                              ("Map vs export", mapped, exported))]
    if any("read failed" in str(month).lower() for month in result["workbook_counts"].get("Month", [])):
        raise ValueError("Unable to read the generated workbook. Check the schedule export.")
    return {"checks": comparisons, "validator": json_records(pmt_phase2_validator_self_test()),
            "stages": json_records(result["stage_counts"]), "name": matches.iloc[0]["full_name"],
            **{key: json_records(result[key]) for key in (
                "pipeline_counts", "workbook_counts", "assigned", "store_trace", "saved_active", "export_rows",
                "full_team_schedule_view", "individual_schedule_view")}}


def health(session, run_id, params):
    """Published cycle health and optional technician export diagnostics."""
    from src.react_pmt_planning import calendar_month

    run = session.get(PMTScheduleRun, run_id)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published plan.")
    query = partial(reader.read_query, session=session)
    rows = reader.get_current_active_pmt_schedule_rows(run_id, include_completed=True, session=session)
    people = health_technicians(rows, query=query)
    if "employee" not in params:
        return schedule_health(rows, people, {"default_monthly_target": run.default_monthly_target},
                               query=query, details=True)

    employee = writes.scalar_int(params["employee"])
    if employee not in people["employee_id"].values:
        raise ValueError("Choose a technician on this schedule or an active PMT.")
    if params.get("trace") == "1":
        return export_trace(session, run_id, employee, query)
    month = calendar_month(params["month"]) if params.get("month") else "All months"
    if month != "All months" and not planning.month_start(run.cycle_start) <= month <= run.cycle_end:
        raise ValueError("Choose a month within this schedule.")
    check = pmt_export_alignment_diagnostic(rows, employee, month, query=query)
    fields = ["store_number", "city", "state", "assigned_technician", "technician", "schedule_date",
              "sequence_number", "status", "schedule_source", "scheduled_technician", "scheduled_date"]
    return {
        "summary": json_records(check["summary"]),
        **{key: json_records(check[key].reindex(columns=fields))
           for key in ("assigned_missing_export", "stale_scheduled", "export_extra")},
    }


def route_comparison(session, run_id, employee, proposal):
    # The original saved-row check deliberately includes stops outside the cycle.
    raw = pmt_manage_run_items(run_id, query=partial(reader.read_query, session=session))
    saved = raw[reader.pmt_active_item_mask(raw) & raw["employee_id"].eq(employee)] if not raw.empty else raw
    exported = reader.get_current_active_pmt_schedule_rows(run_id, session=session)
    exported = exported[exported["employee_id"].eq(employee)]
    def matching_stores(frame):
        if frame.empty:
            return set()
        covered = set(zip(frame["store_id"], reader.visit_scope(frame)))
        return {store for store, period in zip(proposal["store_id"], reader.visit_scope(proposal))
                if (store, period) in covered}

    saved_ids = matching_stores(saved)
    exported_ids = matching_stores(exported)
    missing = proposal.loc[
        ~proposal["store_id"].isin(saved_ids & exported_ids),
        ["store_id", "store_number", "Proposed Month", "Route Order", "Proposed Stop"],
    ].copy()
    missing["saved"] = missing["store_id"].isin(saved_ids)
    missing["exported"] = missing["store_id"].isin(exported_ids)
    return {
        "proposed": schedule_month_counts(proposal, month_column="Proposed Month"),
        "saved": schedule_month_counts(saved),
        "exported": schedule_month_counts(exported),
        "missing": json_records(missing),
    }


def candidates(session, run_id, employee, direction, *, review=False, start=None):
    if type(employee) is not int or direction not in (*TERRITORY_DIRECTIONS, "Store number"):
        raise ValueError("Choose an assigned technician and a supported store order.")
    run = session.get(PMTScheduleRun, run_id)
    if not run or writes.normalize_run_status(run.status) != "published":
        raise TerritoryConflict("Choose a published schedule.")
    if not session.scalar(select(Employee.id).where(Employee.id == employee, Employee.active.is_(True))):
        raise ValueError("Select an active technician.")
    period = reader.release_bounds(start) if start else None
    first, last = period or (run.cycle_start, run.cycle_end)
    frame = planning.assigned_pmt_store_candidates(
        employee, run_id, True, query=partial(reader.read_query, session=session), period=period,
    )
    if frame.empty:
        raise TerritoryConflict("This technician has no active assigned Standard stores.")
    frame = frame.drop(columns=["home_latitude", "home_longitude"])
    history = reader.read_query("""
        select store_id, status from schedule_items
        where pmt_schedule_run_id=:run and work_type='PMT' and schedule_date between :start and :end
    """, {"run": run_id, "start": first, "end": last}, session=session)
    completed = history.loc[reader.pmt_completed_item_mask(history), "store_id"]
    frame["completed"] = frame["store_id"].isin(completed)
    frame["already_scheduled"] = frame["scheduled_count"] > 0
    frame["conflict"] = frame["already_scheduled"] & (frame["scheduled_employee_id"] != employee)
    frame["assigned_pmt_employee_id"] = employee
    if review and frame["conflict"].any():
        # A store can have several active owners. Never pair a minimum date
        # with a different technician from the candidate summary.
        stops = reader.read_query("""
            select i.id, i.store_id, i.employee_id, e.full_name as technician, i.schedule_date,
                   i.sequence_number, i.status, i.schedule_source
            from schedule_items i left join employees e on e.id=i.employee_id
            where i.pmt_schedule_run_id=:run and i.work_type='PMT'
              and i.status=any(cast(:statuses as text[])) and i.store_id=any(cast(:stores as integer[]))
              and i.employee_id is distinct from :employee
              and (:all_dates or i.schedule_date between :first and :last)
            order by i.schedule_date, i.sequence_number, i.id
        """, {"run": run_id, "employee": employee, "statuses": PMT_ACTIVE_STATUS_VALUES,
              "first": first, "last": last, "all_dates": period is None,
              "stores": frame.loc[frame["conflict"], "store_id"].astype(int).tolist()}, session=session)
        conflicts = {}
        for stop in json_records(reader.distinguish_technicians(stops)):
            stop["month_only"] = reader.month_only_visit(run.schedule_mode, stop.pop("schedule_source"))
            conflicts.setdefault(stop["store_id"], []).append(stop)
        frame["conflicting_stops"] = [conflicts.get(store, []) for store in frame["store_id"]]
    return (frame.sort_values("store_number") if direction == "Store number"
            else order_territory_stores(frame, direction))


def match_route(session, run_id, data):
    from src.pmt_map_routes import build_route_from_drawn_line
    from src.react_pmt_planning import calendar_month

    employee = data.get("employee")
    start = calendar_month(data.get("start"))
    points, tolerance = data.get("points"), data.get("tolerance")
    if (not isinstance(points, list) or not 2 <= len(points) <= 500
            or any(not isinstance(pair, list) or len(pair) != 2
                   or any(type(value) not in (float, int) for value in pair)
                   or not -180 <= pair[0] <= 180 or not -90 <= pair[1] <= 90 for pair in points)
            or type(tolerance) not in (int, float) or not 1 <= tolerance <= 30
            or type(data.get("vertices")) is not bool):
        raise ValueError("Draw a line with 2 to 500 points and choose a tolerance of 1 to 30 miles.")
    frame = candidates(session, run_id, employee, "Store number", start=start)
    pool = frame[~frame["completed"] & (frame["scheduled_date"].isna() | (frame["scheduled_date"] >= start))]
    if data.get("transfer") is not True:
        pool = pool[~pool["conflict"]]
    route_items, skipped = build_route_from_drawn_line(
        pool, [{"geometry": {"type": "LineString", "coordinates": points}}], start, start,
        frame.iloc[0]["technician"], max_distance_miles=tolerance, match_vertices_only=data["vertices"],
    )
    return {"rows": json_records(route_items.reindex(columns=["store_id", "store_number", "_line_distance_miles"])),
            "skipped": len(skipped)}


def add_stops(session, run_id, data, actor, *, save, replace=False):
    from src.react_pmt_planning import calendar_month

    employee, direction, manual = data.get("employee"), data.get("direction"), data.get("manual")
    capacity, notes = data.get("capacity"), data.get("notes", "")
    auto = data.get("auto") is True
    start = calendar_month(data.get("start"))
    end = calendar_month(data.get("end")) if auto else start
    if end < start or end > planning.add_months(start, 12):
        raise ValueError("Choose a fill period of up to 13 months.")
    if type(capacity) is not int or not 1 <= capacity <= 100 or not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Choose a monthly capacity of 1 to 100 and notes up to 8,000 characters.")
    if (not isinstance(manual, list) or any(type(i) is not int for i in manual)
            or len(set(manual)) != len(manual) or type(employee) is not int):
        raise ValueError("Choose distinct stores in the desired stop order.")
    if replace and (start < planning.month_start(date.today()) or auto or capacity > 60
                    or not manual or len(manual) > 1000):
        raise ValueError("Choose a current or future start, 1–60 stores per month and 1–1,000 ordered stops.")
    if save:
        lock_import_writes(session)
        session.get(Employee, employee, with_for_update=True)
        session.execute(select(Store.id).where(Store.assigned_pmt_employee_id == employee)
                        .order_by(Store.id).with_for_update()).all()
    plan = route(session, run_id, lock=save)
    if data.get("version") != plan["version"]:
        raise TerritoryConflict("The schedule changed. Reload it before adding stores.")
    frame = candidates(session, run_id, employee, direction, start=start)
    eligible = ~frame["already_scheduled"]
    if data.get("transfer") is True:
        eligible |= frame["conflict"]
    if replace or data.get("include_active") is True:
        eligible |= frame["already_scheduled"] & ~frame["conflict"]
    pool = frame[eligible & ~frame["completed"]]
    if not set(manual).issubset(set(pool["store_id"])):
        raise TerritoryConflict("A store is no longer available for the selected schedule options.")
    order = manual.copy()
    if auto:
        order.extend(pool.loc[~pool["store_id"].isin(manual), "store_id"].astype(int).tolist())
    if not order:
        raise ValueError("Select stores or enable automatic fill.")
    source = pool[pool["store_id"].isin(order)]
    day = lru_cache(maxsize=None)(partial(planning.first_workday, require_in_month=True, query=partial(reader.read_query, session=session)))
    proposal = planning.manual_add_preview(
        source, order, set(manual), employee, frame.iloc[0]["technician"], start,
        "Manual First + Auto-Fill Remaining" if auto else "Manual Only", capacity, end, first_workday=day,
    )
    if replace:
        if start < planning.month_start(date.fromisoformat(plan["start"])):
            raise ValueError("Start within this plan or later.")
        proposal = planning.distribute_route_across_months(proposal, start, capacity, employee, workday=day)
        proposal["schedule_date"] = proposal["Proposed Date"]
        proposal["sequence_number"] = proposal["Proposed Stop"]
        end = planning.month_start(proposal.iloc[-1]["Proposed Date"])
    selected = proposal["store_id"].astype(int).tolist()
    if set(manual) - set(selected):
        raise ValueError("Increase capacity or extend the fill period to include all manually selected stores.")
    check = writes.validate_pmt_schedule_proposal(
        pd.DataFrame(), proposal, assignments=writes.proposal_assignment_validation_frame(proposal),
        employee_id=employee, monthly_target=capacity, complete_replacement=replace,
    )
    if check["failures"] or check["warnings"]:
        raise ValueError(" | ".join((check["failures"] + check["warnings"])[:10]))
    # Include all current owners in the review, even if duplicate rows would be hidden by the canonical view.
    impacted = reader.read_query("""
        select i.id, i.store_id, s.store_number, e.full_name as technician, i.schedule_date, i.status, i.employee_id, i.schedule_source
        from schedule_items i left join stores s on s.id=i.store_id left join employees e on e.id=i.employee_id
        where i.pmt_schedule_run_id=:run and i.work_type='PMT'
          and (i.store_id=any(cast(:stores as integer[])) or (:replace and i.employee_id=:employee and i.schedule_date>=:start))
        order by i.schedule_date, i.id
    """, {"run": run_id, "stores": selected, "replace": replace, "employee": employee, "start": start}, session=session)
    affected = reader.distinguish_technicians(impacted[reader.pmt_active_item_mask(impacted)].copy())
    proposed_dates = dict(zip(selected, proposal["Proposed Date"]))
    # Replacing one route must not retire a recurring visit in the next release.
    # When a long route spills over, review only proposed stores in the later cycle.
    release_end = reader.release_bounds(start)[1]
    affected = affected.loc[[
        (replace and row.employee_id == employee and start <= row.schedule_date <= release_end)
        or (row.store_id in proposed_dates and
            reader.release_bounds(row.schedule_date) == reader.release_bounds(proposed_dates[row.store_id]))
        for row in affected.itertuples(index=False)
    ]].copy()
    if replace:
        for row in affected.itertuples(index=False):
            if (row.store_id in proposed_dates and
                    reader.release_bounds(row.schedule_date) != reader.release_bounds(proposed_dates[row.store_id])):
                raise TerritoryConflict(
                    f"Store {row.store_number} would move into a different release cycle. Adjust the order or capacity."
                )
        if any(day < start for day in affected["schedule_date"]):
            raise TerritoryConflict("A selected store already has work before this replacement. Keep the earlier route intact.")
        affected["action"] = affected["store_id"].map(lambda key: "Replace" if key in selected else "Remove from future route")
    if data.get("transfer") is not True and (affected["employee_id"].fillna(-1) != employee).any():
        raise TerritoryConflict("Review transfers from other technicians before proceeding.")
    if not replace and data.get("include_active") is not True and (affected["employee_id"] == employee).any():
        raise TerritoryConflict("Enable existing stops to change this technician’s active schedule.")
    revision = require_clear(session, proposed_dates.items())
    excluded = affected["id"].astype(int).tolist()
    mode = plan["schedule_mode"]
    affected["month_only"] = [reader.month_only_visit(mode, value) for value in affected.pop("schedule_source")]
    # Never relax a dated stop's checks if another owner has only a month.
    precision = affected.groupby("store_id")["month_only"].all().to_dict()
    proposal["month_only"] = [precision.get(key, reader.month_only_visit(mode, None)) for key in selected]
    placements = list(zip(proposal["store_number"], proposal["Proposed Date"], proposal["month_only"]))
    issues = route_holds(session, plan["schedule_mode"], employee, placements, set(excluded))
    if issues:
        raise TerritoryConflict(" | ".join(issues[:10]))
    for item in competing(session,proposed_dates,excluded):
        raise TerritoryConflict(f"Store {item['store_number']} already has PMT work in {item['schedule_date']:%B %Y}.")
    records = json_records(proposal)
    result = {"rows": records, "current": json_records(affected), "overflow": len(order) - len(records),
              "start": min(plan["start"], min(proposed_dates.values()).isoformat()),
              "end": max(plan["end"], max(proposed_dates.values()).isoformat())}
    signature = _version([revision, plan["version"], employee, notes, capacity, replace, result])
    if not save:
        if replace:
            result["comparison"] = route_comparison(session, run_id, employee, proposal)
        return {**result, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("Review the proposed dates, order and transfers again before saving.")
    anchor = session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.pmt_schedule_run_id == run_id, ScheduleItem.work_type == "PMT").limit(1))
    if not anchor or writes.create_pmt_reconciliation_snapshots(
        session, [anchor], notes, purpose="map route replacement" if replace else "adding PMT stops", actor=actor,
    ) != 1:
        raise TerritoryConflict("The previous run could not be preserved. No stops were added.")
    track_schedule_changes(session, "PMT map route replacement" if replace else "PMT add or transfer", pmt_run=run_id)

    def audit(action, table, record, description):
        session.add(AuditLog(action_type=action, table_name=table, record_id=record,
                             description=f"{description} Applied by {actor}."))

    try:
        applied = writes.apply_pmt_manage_build_preview(
            run_id, employee, records, notes, replace_future=replace, monthly_target=capacity, session_scope=lambda _: nullcontext(session),
            log_action=audit, first_workday=day, reviewed=set(excluded),
        )
    except RuntimeError as error:
        if not str(error).startswith("Manual apply validation failed"):
            raise
        raise TerritoryConflict("The route failed saved-stop validation. No changes were saved.") from None
    if applied.get("error") or applied["saved"] != len(selected) or applied["export_visible_rows"] != len(selected):
        raise TerritoryConflict(applied.get("error") or "The saved stops did not match the review. No changes were saved.")
    if replace and applied["expected_month_counts"] != applied["export_month_counts"]:
        raise TerritoryConflict("Export months do not match this proposal. No changes were saved.")
    if replace and applied["superseded"] != len(affected):
        raise TerritoryConflict("Replaced stops differ from the review. No changes were saved.")
    session.commit()
    return applied


def rebuild(session, run_id, data, actor, *, save):
    from src.pmt_reconciliation import rebuild_pmt_employee_from_current_assignments, technician_schedule_reconciliation
    from src.react_pmt_planning import calendar_month

    employee, capacity = data.get("employee"), data.get("capacity")
    start, reason = calendar_month(data.get("start")), data.get("reason")
    if type(employee) is not int or type(capacity) is not int or not 1 <= capacity <= 50:
        raise ValueError("Choose a PMT and a monthly target of 1 to 50 stores.")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("Enter a reason of up to 1,000 characters.")
    if save:
        lock_import_writes(session)
        session.get(Employee, employee, with_for_update=True)
        session.execute(select(Store.id).where(Store.assigned_pmt_employee_id == employee)
                        .order_by(Store.id).with_for_update()).all()
    plan = route(session, run_id, lock=save)
    if data.get("version") != plan["version"]:
        raise TerritoryConflict("Reload this plan before rebuilding it.")
    if employee not in {row["employee_id"] for row in plan["people"] + plan["rows"]}:
        raise ValueError("Select a PMT with assigned stores or scheduled work in this plan.")
    run = session.get(PMTScheduleRun, run_id)
    if not planning.month_start(run.cycle_start) <= start <= run.cycle_end:
        raise ValueError("Select a starting month within this cycle.")
    query = partial(reader.read_query, session=session)
    raw = pmt_manage_run_items(run_id, query=query)
    first, last = reader.release_bounds(start)
    first, last = max(first, run.cycle_start), min(last, run.cycle_end)
    scope = raw[raw["schedule_date"].between(first, last)]
    if raw.empty:
        raise TerritoryConflict("Rebuilding requires at least one existing schedule record.")
    metrics = technician_schedule_reconciliation(scope, employee, query=query)
    stores = metrics["assigned_df"].set_index("store_id").to_dict("index")
    # A transfer changes the territory, never who completed earlier work. Retain
    # conflict checks for additional active visits, linked returns and other runs.
    completed = scope[reader.pmt_completed_item_mask(scope)]
    finished = set(completed.loc[completed.schedule_date < start, "store_id"])
    finished -= set(scope.loc[reader.pmt_active_item_mask(scope), "store_id"])
    current = {row["schedule_item_id"]: row for row in json_records(scope[[
        "schedule_item_id", "technician", "schedule_date", "sequence_number", "store_number", "status",
        "schedule_source",
    ]])}
    for row in current.values():
        row["month_only"] = reader.month_only_visit(run.schedule_mode, row.pop("schedule_source"))
    preview = {"first": first.isoformat(), "last": last.isoformat(),
               "counts": {key: value for key, value in metrics.items() if key.endswith("_count")}}
    # A predecessor's completed visit cannot count as this technician's work
    # or as a scheduling gap on the replacement route.
    inherited = finished.intersection(metrics["assigned_not_scheduled"]["store_id"])
    if inherited:
        preview["counts"]["assigned_not_scheduled_count"] -= len(inherited)
        preview["counts"]["completed_elsewhere_count"] = len(inherited)

    def review(placements, overflow, affected, assigned):
        if set(stores) - finished != assigned:
            raise TerritoryConflict("Assignments changed while calculating this schedule. Review again.")
        impacted = {item.id for item in affected if item.employee_id == employee or item.store_id in assigned}
        if not impacted.issubset(current):
            raise TerritoryConflict("This rebuild would affect work outside this PMT plan.")
        retained = {item.id for *_, item in placements if item}
        dates = {store: day for store, day, *_ in placements}
        if any(not first <= day <= last for day in dates.values()):
            raise TerritoryConflict("A proposed date falls outside the plan. Review the monthly target.")
        revision, conflicts = guard(session,dates.items())
        proposed = [(stores[store]["store_number"],day,
                     reader.month_only_visit(run.schedule_mode, item.schedule_source if item else None))
                    for store,day,_,_,item in placements]
        conflicts.extend(route_holds(session, plan["schedule_mode"], employee, proposed, impacted))
        for item in competing(session,dates,impacted):
            conflicts.append(f"Store {item['store_number']} · {item['schedule_date']} · {item['saved_schedule']}")
        rows = []
        for (store, day, position, _, item), (_, _, monthly) in zip(placements, proposed):
            before = current[item.id] if item else {}
            rows.append({"store": stores[store]["store_number"], "date": day.isoformat(), "position": position,
                         "month_only": monthly,
                         "previous": before.get("technician"), "was": before.get("schedule_date"),
                         "action": "Create" if not item else "Update" if item.employee_id == employee else "Transfer",
                         "store_id": store, "latitude": stores[store]["latitude"], "longitude": stores[store]["longitude"]})
        preview.update({
            "rows": json_records(pd.DataFrame(rows)),
            "overflow": json_records(overflow.reindex(columns=["store_id", "store_number", "store_city", "store_state"])),
            "removed": [current[i] for i in sorted(impacted - retained)], "conflicts": conflicts,
        })
        if not rows and not impacted and not len(overflow):
            raise ValueError("No current assignments or active work to rebuild in this period.")
        signature = _version([revision, plan["version"], employee, start.isoformat(), capacity, reason, preview])
        preview["signature"] = signature
        if not save:
            return False
        if conflicts:
            raise TerritoryConflict("Resolve conflicts before rebuilding. " + " | ".join(conflicts[:10]))
        if data.get("confirm") is not True or data.get("signature") != signature:
            raise TerritoryConflict("Review the current rebuild and confirm the exact changes before saving.")
        if writes.create_pmt_reconciliation_snapshots(
            session, [int(raw.iloc[0]["schedule_item_id"])], reason, purpose="rebuild and balance", actor=actor,
        ) != 1:
            raise TerritoryConflict("Unable to preserve a snapshot. No changes were made.")
        track_schedule_changes(session, "PMT rebuild and balance", pmt_run=run_id)
        return True

    result = rebuild_pmt_employee_from_current_assignments(
        session, run_id, employee, start, capacity, reason, query=query,
        workday=lru_cache(maxsize=None)(partial(planning.first_workday, require_in_month=True, query=query)), review=review,
        finished=finished,
    )
    if "signature" not in preview:
        raise TerritoryConflict("No schedule is available to rebuild.")
    if not save:
        return preview
    session.flush()
    actual = session.execute(select(ScheduleItem.store_id, ScheduleItem.schedule_date, ScheduleItem.sequence_number).where(
        ScheduleItem.pmt_schedule_run_id == run_id, ScheduleItem.work_type == "PMT", ScheduleItem.employee_id == employee,
        ScheduleItem.schedule_date.between(start, last),
        writes.active_pmt_status_condition(ScheduleItem.status),
    )).all()
    expected = [(r["store_id"], date.fromisoformat(r["date"]), r["position"]) for r in preview["rows"]]
    if (sorted(actual) != sorted(expected) or result["overflow"] != len(preview["overflow"])
            or result["superseded"] != len(preview["removed"])):
        raise TerritoryConflict("Saved stops differ from the reviewed rebuild. No changes were saved.")
    session.add(AuditLog(action_type="pmt schedule rebuilt", table_name="pmt_schedule_runs", record_id=run_id,
                         description=f"{actor} rebuilt PMT {employee} from {start}. {result['scheduled']} scheduled, "
                                     f"{result['overflow']} overflow. {reason}"))
    session.commit()
    return result


def resolve_conflicts(session, run_id, data, actor, *, save):
    ids, notes = data.get("stores"), data.get("notes", "")
    if ((save and data.get("confirm") is not True) or not isinstance(ids, list) or not ids
            or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Select and confirm the stores to resolve.")
    if not isinstance(notes, str) or len(notes) > 1000:
        raise ValueError("Enter a resolution note of up to 1,000 characters.")
    if save:
        lock_import_writes(session)
        session.execute(select(Store.id).where(Store.id.in_(ids)).order_by(Store.id).with_for_update()).all()
    plan = route(session, run_id, lock=save)
    if data.get("version") != plan["version"]:
        raise TerritoryConflict("Assignments or scheduled stops changed. Reload the plan before resolving conflicts.")
    selected = [entry for entry in plan["cleanup"]["conflicts"] if entry["store"] in ids and not entry["issue"]]
    if len(selected) != len(ids):
        raise TerritoryConflict("Choose only current conflicts with a valid owner and no outside stops.")
    active = set(session.scalars(select(Employee.id).where(
        Employee.active.is_(True), Employee.id.in_([row["owner"] for row in selected]),
    )))
    if any(row["owner"] not in active for row in selected):
        raise TerritoryConflict("Update inactive assignments in Areas & Maps before resolving these stops.")
    choices = data.get("keep")
    if choices is not None and (not isinstance(choices, list) or len(choices) != len(ids)
                                or any(type(value) is not int for value in choices)):
        raise ValueError("Choose one visit to keep per selected store.")
    survivors = dict(zip(ids, choices)) if choices else {group["store"]:group["keep"] for group in selected}
    keep, moves, dates, changes = {}, [], {}, []
    for group in selected:
        store, owner = group["store"], group["owner"]
        chosen = survivors[store]
        if chosen not in {row["schedule_item_id"] for row in group["rows"]}:
            raise TerritoryConflict("The chosen visit no longer matches the selected store.")
        keep[chosen] = owner
        for stop in group["rows"]:
            action = "Withdraw"
            if stop["schedule_item_id"] == chosen:
                action = "Keep"
                if stop["employee_id"] != owner:
                    action = "Move"
                    day = date.fromisoformat(stop["schedule_date"][:10])
                    moves.append((group["number"], owner, day, plan["schedule_mode"], stop["month_only"]))
                    dates[store] = day
            changes.append({**stop, "action":action, "number":group["number"],
                            "after":group["assigned"] if action != "Withdraw" else None})
    reviewed = {stop["schedule_item_id"] for group in selected for stop in group["rows"]}
    if session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.id.in_(reviewed), ScheduleItem.deferred_work_order_id.is_not(None)
    ).limit(1)):
        raise TerritoryConflict("Review linked work separately before resolving these stops.")
    revision, issues = guard(session, dates.items())
    if dates:
        eligible = set(session.scalars(select(Store.id).where(
            Store.id.in_(dates.keys()), Store.active.is_(True),
            (Store.service_type == "Standard") | Store.service_type.is_(None))))
        if eligible != set(dates):
            issues.append("Only active Standard stores can move to a PMT route.")
        replaced = {row["schedule_item_id"] for row in changes if row["action"] != "Keep"}
        issues.extend(f"Store {number} · {issue}" for number, issue in
                      placement_issues(session, moves, replaced, effective=date.today()))
        for item in competing(session, dates, reviewed):
            issues.append(f"Store {item['store_number']} · {item['status']} on {item['schedule_date']} in {item['saved_schedule']}")
    # Use the same writer as confirmation so indirect stop renumbering is reviewed too.
    from src.react_pmt_projection import active_routes, temporary_plan

    def resolve(active_session, audit):
        result = resolve_pmt_conflicts_keep_assigned(
            run_id, ids, notes, reviewed=reviewed, survivors=survivors,
            session_scope=lambda _: nullcontext(active_session), log_action=audit,
        )
        active_session.flush()
        return result, active_routes(active_session, [run_id])

    with temporary_plan(session) as trial:
        original = active_routes(trial, [run_id])
        expected, projected = resolve(trial, lambda *_: None)
    for change in changes:
        stop = projected.get(change["schedule_item_id"])
        change["new_position"] = stop["sequence_number"] if stop else None
    for key, stop in projected.items():
        if key in reviewed or original[key]["sequence_number"] == stop["sequence_number"]:
            continue
        if stop["protected_visit"]:
            issues.append(f"Store {stop['store_number']} · A locked or linked visit would be renumbered.")
        changes.append(dict(schedule_item_id=key, number=stop["store_number"], action="Renumber",
                            technician=stop["technician"], after=stop["technician"],
                            schedule_date=stop["schedule_date"].isoformat(), month_only=stop["month_only"],
                            sequence_number=original[key]["sequence_number"], new_position=stop["sequence_number"]))
    signature = _version([plan["version"], changes, notes, revision, issues])
    if not save:
        return {"changes":changes, "issues":issues, "signature":signature}
    if data.get("signature") != signature:
        raise TerritoryConflict("The proposed changes or supporting evidence changed. Preview the selection again.")
    if issues:
        raise TerritoryConflict("Resolve conflicts first. " + " | ".join(issues[:10]))
    if writes.create_pmt_reconciliation_snapshots(
        session, list(keep), notes, purpose="conflict resolution", actor=actor,
    ) != 1:
        raise TerritoryConflict("The previous plan could not be preserved.")

    def audit(action, table, record, description):
        session.add(AuditLog(action_type=action, table_name=table, record_id=record,
                             description=f"{actor} · {description} {notes}"))

    track_schedule_changes(session, "Resolve PMT schedule conflicts", pmt_run=run_id)
    result, actual = resolve(session, audit)
    remaining = {key: row["employee_id"] for key, row in actual.items() if key in reviewed}
    if result != expected or actual != projected or result["stores"] != len(ids) or remaining != keep:
        raise TerritoryConflict("The saved assignments did not match the review. No changes were saved.")
    session.commit()
    return result


def cleanup(session, run_id, data, actor, action):
    if data.get("confirm") is not True or action not in ("archive-outside", "delete-plan"):
        raise ValueError("Confirm the selected cleanup action.")
    deleting = action == "delete-plan"
    if deleting and data.get("confirmation") != "DELETE":
        raise ValueError("Type DELETE to confirm removal of the entire plan.")
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter a cleanup note of up to 8,000 characters.")
    lock_import_writes(session)
    plan = route(session, run_id, lock=True)
    if data.get("version") != plan["version"]:
        raise TerritoryConflict("The plan changed. Reload it and review the affected records again.")
    if session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.pmt_schedule_run_id == run_id,
        (ScheduleItem.work_type != "PMT") | ScheduleItem.work_type.is_(None),
    ).limit(1)):
        raise TerritoryConflict("This plan contains work from another service. No changes were made.")
    if deleting:
        ids = list(session.scalars(select(ScheduleItem.id).where(ScheduleItem.pmt_schedule_run_id == run_id)))
        if len(ids) != plan["cleanup"]["total"]:
            raise TerritoryConflict("The total stop count changed. Reload the plan.")
    else:
        ids = [row["schedule_item_id"] for row in plan["cleanup"]["outside"] if row["active"]]
        if not ids or data.get("ids") != ids:
            raise TerritoryConflict("Review all active stops outside this period before archiving them.")
    snapshots = writes.create_pmt_reconciliation_snapshots(
        session, ids, notes, purpose="plan deletion" if deleting else "out-of-period cleanup", actor=actor,
    )
    if ids and snapshots != 1:
        raise TerritoryConflict("The schedule could not be preserved. No changes were made.")
    track_schedule_changes(session, "PMT plan deletion" if deleting else "PMT out-of-period cleanup", pmt_run=run_id)
    count = (writes.delete_pmt_schedule_run_in_session(session, run_id) if deleting
             else writes.archive_outside_period_in_session(session, run_id, ids, notes))
    if count != len(ids):
        raise TerritoryConflict("The reviewed stops changed. Nothing was saved.")
    session.add(AuditLog(action_type="pmt schedule run deleted" if deleting else "pmt out-of-period rows archived",
                         table_name="pmt_schedule_runs", record_id=run_id,
                         description=f"{actor} · {plan['name']} · {count} stops. {notes}".strip()))
    session.commit()
    return {"name": plan["name"], "action": action, "count": count, "snapshots": snapshots}


def change(session, run_id, data, actor, *, save):
    from src.pmt_rotation import completed_notes

    edits = data.get("edits")
    if (not isinstance(edits, list) or not 1 <= len(edits) <= 1000
            or any(not isinstance(row, dict) or type(row.get("id")) is not int for row in edits)
            or len({row["id"] for row in edits}) != len(edits)):
        raise ValueError("Select 1 to 1,000 distinct stops to update.")
    if save:
        lock_import_writes(session)
        store_ids = select(ScheduleItem.store_id).where(ScheduleItem.pmt_schedule_run_id == run_id,
                                                        ScheduleItem.work_type == "PMT")
        employees = select(Store.assigned_pmt_employee_id).where(Store.id.in_(store_ids))
        session.execute(select(Employee.id).where(Employee.id.in_(employees)).order_by(Employee.id).with_for_update()).all()
        session.execute(select(Store.id).where(Store.id.in_(store_ids)).order_by(Store.id).with_for_update()).all()
    current = route(session, run_id, lock=save)
    if current["version"] != data.get("version"):
        raise TerritoryConflict("Stops or assignments changed. Refresh the plan and review the changes again.")
    available = {row["schedule_item_id"]: row for row in current["rows"] if row["editable"]}
    updates, removals, preview = [], [], []
    workday = lru_cache(maxsize=None)(partial(planning.first_workday, require_in_month=True,
                                             query=partial(reader.read_query, session=session)))
    for edit in edits:
        item = available.get(edit["id"])
        if not item:
            raise TerritoryConflict("Only active stops still assigned to the scheduled PMT can be changed.")
        previous = date.fromisoformat(item["schedule_date"])
        precision = 7 if item["month_only"] else 10
        change_row = {"id": edit["id"], "store": item["store_number"], "technician": item["technician"],
                      "before": f"{item['schedule_date'][:precision]} · #{item['sequence_number']} · {item['status']}"}
        if "completed_on" in edit:
            try:
                completed_on = date.fromisoformat(edit["completed_on"])
            except (TypeError, ValueError):
                raise ValueError("Choose a valid completion date.") from None
            note = edit.get("note", "")
            if not isinstance(note, str):
                raise ValueError("Enter a text completion note.")
            edit = {"id": edit["id"], "status": "Completed", "date": item["schedule_date"],
                    "sequence": item["sequence_number"], "notes": completed_notes(item["notes"], completed_on, note.strip())}
        if edit.get("remove") is True:
            removals.append(edit["id"])
            preview.append({**change_row, "after": "Remove from schedule", "notes": item["notes"]})
            continue
        value = edit.get("date")
        try:
            if item["month_only"] and isinstance(value, str) and len(value) == 7:
                value += "-01"
            scheduled = date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError("Choose a valid month or date for every stop.") from None
        if item["month_only"]:
            # Retain the stored anchor for unchanged months, including completion in place.
            month = planning.month_start(scheduled)
            if month == planning.month_start(previous):
                scheduled = previous
            else:
                if not current["start"][:7] <= value[:7] <= current["end"][:7]:
                    raise ValueError("Select a month within this schedule period.")
                scheduled = workday(max(month, date.fromisoformat(current["start"])), employee_id=item["employee_id"])
        if not current["start"] <= scheduled.isoformat() <= current["end"]:
            raise ValueError("Select a date within this schedule period.")
        if reader.release_bounds(scheduled) != reader.release_bounds(previous):
            raise TerritoryConflict("Keep the visit in its original release cycle. Review outstanding orders before adding a return.")
        sequence, status, notes = edit.get("sequence"), edit.get("status"), edit.get("notes", "")
        if type(sequence) is not int or not 1 <= sequence <= 2147483647 or status not in STATUSES:
            raise ValueError("Select a supported PMT status and positive stop number.")
        if not isinstance(notes, str) or len(notes) > 8000:
            raise ValueError("Enter notes of at most 8,000 characters.")
        notes = notes.strip() or item["notes"] or ""
        if (scheduled.isoformat(), sequence, status, notes) == (
            item["schedule_date"], item["sequence_number"], item["status"], item["notes"] or ""
        ):
            continue
        updates.append({"schedule_item_id": edit["id"], "schedule_date": scheduled, "sequence_number": sequence,
                        "status": status, "notes": notes})
        preview.append({**change_row, "after": f"{scheduled.isoformat()[:precision]} · #{sequence} · {status}", "notes": notes})
    if not preview:
        raise ValueError("Make a change before reviewing this plan.")
    if len({available[edit["id"]]["employee_id"] for edit in edits}) != 1:
        raise ValueError("Edit one technician’s route at a time.")
    placements = _validate_changes(session, current, updates, removals)
    proposed = []
    replaced = set(removals)
    for update in updates:
        row = available[update["schedule_item_id"]]
        if (update["status"] != "Completed" or update["schedule_date"].isoformat() != row["schedule_date"]
                or update["sequence_number"] != row["sequence_number"]):
            replaced.add(row["schedule_item_id"])
        if reader.normalize_schedule_status(update["status"]) in reader.PMT_ACTIVE_STATUSES:
            proposed.append((row["store_number"],update["schedule_date"],row["month_only"]))
    issues = route_holds(session, current["schedule_mode"], available[edits[0]["id"]]["employee_id"], proposed, replaced)
    if issues:
        raise TerritoryConflict(" | ".join(issues[:10]))
    revision = require_clear(session, placements)
    signature = _version([revision, current["version"], preview, [u["schedule_date"].isoformat() for u in updates]])
    if not save:
        return {"rows": preview, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("Review and confirm the exact changes before saving.")
    snapshots = writes.create_pmt_reconciliation_snapshots(
        session, [row["id"] for row in preview], "Manual PMT schedule changes", purpose="manual edits", actor=actor,
    )
    if snapshots != 1:
        raise TerritoryConflict("The previous schedule could not be preserved. Refresh before editing.")
    track_schedule_changes(session, "PMT published stop changes", pmt_run=run_id)
    count = writes.save_manual_pmt_schedule_edits_in_session(session, pd.DataFrame(updates))
    deleted = writes.delete_pmt_schedule_items_in_session(session, removals) if removals else 0
    if count + deleted != len(preview):
        raise TerritoryConflict("Some stops changed. No edits were saved.")
    completing = all("completed_on" in edit for edit in edits)
    session.add(AuditLog(action_type="pmt stores marked completed" if completing else "pmt manual schedule order updated",
                         table_name="pmt_schedule_runs",
                         record_id=run_id, description=f"{actor} updated {count} stops and removed {deleted}. "
                         f"Reviewed item IDs: {[row['id'] for row in preview]}"))
    session.commit()
    return {"updated": count, "removed": deleted, "snapshots": snapshots}


def _validate_changes(session, current, updates, removals):
    changes = {row["schedule_item_id"]: row for row in updates}
    positions, cycles = {}, {}
    withdrawn = set(removals)
    for row in current["rows"]:
        identifier = row["schedule_item_id"]
        if identifier in removals or not row["editable"]:
            continue
        edit = changes.get(identifier)
        month = row["schedule_date"][:7]
        order = row["sequence_number"]
        if edit:
            if edit["status"] in ("Cancelled", "Skipped"):
                withdrawn.add(identifier)
                continue
            day = edit["schedule_date"]
            moved = day.isoformat() != row["schedule_date"] or order != edit["sequence_number"]
            # Recording an outcome in place does not dispatch a new visit.
            if moved or edit["status"] in ("Scheduled", "Rescheduled"):
                cycle = cycles.setdefault(reader.release_bounds(day), {})
                if row["store_id"] in cycle:
                    raise TerritoryConflict("Review multiple changes to the same store in one release cycle separately.")
                cycle[row["store_id"]] = (day, identifier)
            month, order = day.isoformat()[:7], edit["sequence_number"]
        key = (row["employee_id"], month, order)
        if key in positions and (identifier in changes or positions[key] in changes):
            raise ValueError(f"Two stops share position {order} in {month}. Review the route order.")
        positions[key] = identifier
    placements = []
    for cycle in cycles.values():
        dates = {store: day for store, (day, _) in cycle.items()}
        placements.extend(dates.items())
        others = competing(session, dates, withdrawn | {identifier for _, identifier in cycle.values()})
        for item in sorted(others,key=lambda r:r["schedule_date"].strftime("%Y-%m") != dates[r["store_id"]].strftime("%Y-%m")):
            raise TerritoryConflict(f"Store {item['store_number']} already has PMT work in {item['schedule_date']:%Y-%m} on {item['saved_schedule']}.")
    return placements
