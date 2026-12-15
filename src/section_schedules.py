"""Schedule sections use the same scoped readers as the agenda and service editors."""

from datetime import date, timedelta
from functools import partial
import json
from pathlib import Path
import re

from src import hybrid_modules, pmt_reconciliation, pmt_run_reports, react_brand_schedule as bet
from src import react_calibration_schedule as calibration, react_carryover, react_pmt_planning, schedule_views
from src import react_workflows as workflows
from src.pmt_schedule_reader import distinguish_technicians, read_query
from src.section_adapters import table

CATALOG = json.loads((Path(__file__).resolve().parents[1] / "prototype/src/ScheduleExports.json").read_text())
MODULES = {key: value["module"] for key, value in CATALOG.items()}


def required_modules(ids):
    additional = {"betsaved.deferred": hybrid_modules.DEFERRED, "managedpmt.progress": hybrid_modules.MANAGER}
    required = {additional[key] for key in ids if key in additional}
    if any(key.startswith("rotation.") for key in ids):
        required.add(hybrid_modules.PMT)
    return required


def identifier(value):
    if value in (None, ""):
        return None
    if not re.fullmatch("[1-9][0-9]{0,9}", str(value)) or int(value) > 2147483647:
        raise ValueError("Select a valid schedule, team or technician.")
    return int(value)


def reviewed(frame, group, p):
    term = p.get("search", "").strip()
    order = p.get("order")
    if len(term) > 120:
        raise ValueError("Search up to 120 characters.")
    if term and not frame.empty:
        cols = [c for c in frame if c != "id" and not c.endswith("_id")]
        frame = frame.loc[
            frame[cols]
            .astype("string")
            .apply(lambda col: col.str.contains(term, case=False, regex=False, na=False))
            .any(axis=1)
        ]
    if order:
        fields = (
            {"store": "Store Number", "city": "City", "state": "State", "owner": "PMT Technician"}
            if group == "all"
            else {
                "store": "store_number",
                "city": "city",
                "state": "state",
                "date": "schedule_date",
                "owner": "team_name" if group == "bet" else "technician",
                "status": "status",
            }
        )
        frame = frame.sort_values(fields[order], ascending=not p.get("descending"), kind="stable")
    return frame


def agenda_progress(rows, group):
    return {
        "owners": _progress(rows, "team_name" if group == "bet" else "technician"),
        "dates": _progress(rows, "schedule_date"),
    }


def _progress(rows, field):
    groups = {}
    for item in rows:
        value = item[field] or "Unassigned"
        if field == "schedule_date":
            value = value[:10]
        # Keep distinct employees with identical display names separate.
        key = (value, item.get({"team_name": "team_id", "technician": "employee_id"}.get(field)))
        row = groups.setdefault(key, {field: value, "stops": 0, "completed": 0, "issues": 0})
        if key[1] is not None:
            row["team_id" if field == "team_name" else "employee_id"] = key[1]
        row["stops"] += 1
        row["completed"] += int(item["status"] == "Completed")
        row["issues"] += int(bool(item["problem"]))
        row["completion_rate"] = row["completed"] / row["stops"]
    if field != "schedule_date":
        labels = {}
        for row in groups.values():
            labels[row[field]] = labels.get(row[field], 0) + 1
        for row in groups.values():
            if labels[row[field]] > 1:
                row[field] += f' · #{row.get("team_id") or row.get("employee_id") or "Unassigned"}'
    return sorted(
        groups.values(),
        key=lambda r: (
            r[field] if field == "schedule_date" else (-r["completion_rate"], -r["stops"], r[field].casefold())
        ),
    )


def _agenda(session, query, p, keys, add):
    group = p["group"]
    today = date.today()
    if group == "all" and keys - {"list"}:
        raise ValueError("Choose a service for progress and exceptions.")
    service = schedule_views.WORK_GROUPS.get(group)
    if group != "all" and not service:
        raise ValueError("Choose an available schedule.")
    if keys.intersection({"list", "owners", "dates"}):
        start, end = workflows.date_range(p["start"], p["end"])
        if not start or not end or not 0 <= (end - start).days <= 370:
            raise ValueError("Choose an ordered range of up to one year.")
        if group == "all":
            mode = "All active stores" if p.get("active") else "Stores with any schedule in range"
            frame = schedule_views.build_all_in_one_schedule(start, end, mode, query=query, current_only=True)
        else:
            frame = schedule_views.agenda(query, service, start, end)
            for key in ("team", "employee"):
                if p.get(key):
                    frame = frame[frame[key + "_id"].eq(identifier(p[key]))]
            if p.get("status"):
                frame = frame[frame["status"].eq(p["status"])]
            if p.get("problems"):
                frame = frame[frame["problem"].notna()]
        rows = workflows.json_records(reviewed(frame, group, p))
        add("list", rows, "Current schedule records in the selected date range.")
        for key, field in (
            ("owners", "team_name" if group == "bet" else "technician"),
            ("dates", "schedule_date"),
        ):
            if key in keys:
                add(key, _progress(rows, field), "Recorded Completed stops divided by filtered scheduled stops.")
    if "service" in keys:
        rows = workflows.json_records(schedule_views.service_progress(query, service, today))
        for row in rows:
            row["completion_rate"] = row["completed"] / row["stops"] if row["stops"] else None
        add("service", rows, "Current schedules across all dates. Completion uses recorded results.")
    if "projection" in keys:
        rows = workflows.json_records(schedule_views.year_end_projection(query, service, today, current_only=True))
        for row in rows:
            row["unscheduled"] = max(
                row["active_stores"] - row["scheduled_by_year_end"] - row["completed_stores"], 0
            )
        add("projection", rows, "Year-end projection for this service across the workspace.")
    if "outlook" in keys:
        if group != "bet":
            raise ValueError("Choose BET for the outlook.")
        monday = today - timedelta(days=today.weekday())
        add("outlook", schedule_views.bet_week_status(query, monday), f"Current stops from {monday} onward.")
    if "exceptions" in keys:
        data = schedule_views.agenda(query, service, exception_register=True, complete=True)
        add(
            "exceptions",
            reviewed(data, group, p.get("exceptions", {})),
            "All matching issues across all dates, including older records beyond the preview.",
        )
    if "past" in keys:
        from src.database import past_scheduled_items
        from src.models import Schedule, ScheduleItem, Employee, Team, Store

        if group not in {"bet", "calibration"}:
            raise ValueError("Choose BET or Calibration for past stops.")
        statement = (
            past_scheduled_items(today)
            .join(Schedule, Schedule.id == ScheduleItem.schedule_id)
            .outerjoin(Employee, Employee.id == ScheduleItem.employee_id)
            .outerjoin(Team, Team.id == ScheduleItem.team_id)
            .outerjoin(Store, Store.id == ScheduleItem.store_id)
            .where(
                Schedule.status == "Published",
                ScheduleItem.work_type == service,
                ScheduleItem.pmt_schedule_run_id.is_(None),
                ScheduleItem.deferred_work_order_id.is_(None),
            )
            .add_columns(Schedule.schedule_name, Store.store_number, Employee.full_name, Team.team_name)
            .order_by(ScheduleItem.schedule_date, ScheduleItem.id)
        )
        add(
            "past",
            [
                dict(
                    date=item.schedule_date,
                    plan=plan,
                    order=item.sequence_number,
                    store=store,
                    technician=employee,
                    team=team,
                    status=item.status,
                    notes=item.completion_notes,
                )
                for item, plan, store, employee, team in session.execute(statement)
            ],
            "Past eligible stops. Downloading does not mark a stop complete.",
        )


def _saved(session, query, group, p, keys, add):
    run = identifier(p.get("run"))
    team = identifier(p.get("team"))
    employee = identifier(p.get("employee"))
    term = p.get("search", "").strip().casefold()
    if group == "betsaved":
        runs = bet.published_runs(query)
        selected = runs[runs["id"].eq(run)]
        if selected.empty or (team and str(team) not in (selected.iloc[0]["areas"] or {})):
            raise ValueError("Choose an available BET run and team.")
        items = bet.published_items(query, run).drop(columns="version")
        if team:
            items = items[items["team_id"].eq(team)]
        log = bet.published_log(query, run, team)
        add("schedule", items)
        add("history", log)
        add("daily", bet.published_daily(items))
        add(
            "summary",
            [bet.published_summary(items, selected.iloc[0], log)],
            "Brand Enhancement stops in the selected run. Remaining excludes recorded completions.",
        )
        add("deferred", items[items["work_type"].eq("Deferred Work Order")])
        return
    if group == "calsaved":
        runs = workflows.json_records(calibration.published_runs(session))
        names = ["id", "schedule_name", "technician", "status", "start_date", "end_date"]
        add(
            "history",
            [row for row in runs if term in " ".join(str(row.get(k) or "") for k in names).casefold()],
            "Saved Calibration runs across all dates.",
        )
        if "schedule" in keys:
            if not any(r["id"] == run for r in runs):
                raise ValueError("Choose an available Calibration run.")
            add("schedule", calibration.published_items(session, run))
        return
    if "runs" in keys or "route" in keys:
        runs = workflows.json_records(pmt_run_reports.schedule_history(query))
        runs = [
            r
            for r in runs
            if (not p.get("type") or r.get("Schedule Type") == p["type"])
            and term in " ".join("" if v is None else str(v) for v in r.values()).casefold()
        ]
        add("runs", runs, "Saved counts include drafts, snapshots and inactive stops.")
        if "route" in keys:
            if not any(r["id"] == run for r in runs):
                raise ValueError("Select a saved schedule matching the history filters.")
            frame = distinguish_technicians(pmt_reconciliation.pmt_manage_run_items(run, query=query))
            if employee and not frame.empty:
                frame = frame[frame["employee_id"].eq(employee)]
            add(
                "route",
                pmt_run_reports.historical_route(frame) if not frame.empty else [],
                "All saved months including inactive stops. The map month only controls the map.",
            )
    if "register" in keys or "stops" in keys:
        selected = next((r for r in workflows.published_runs(session) if r["id"] == run), None)
        if not selected:
            raise ValueError("Choose an available published schedule.")
        if "register" in keys:
            add(
                "register",
                schedule_views.pmt_run_export(run, query=query, search=term),
                "All matching records from the saved PMT register.",
            )
        if "stops" in keys:
            if selected["status"].strip().casefold() == "published":
                checked = pmt_run_reports.selected_full_team_rows(selected, session)
                _, review = pmt_run_reports.review_active_export(checked)
                if not review["valid"]:
                    raise ValueError("Resolve duplicate or incorrectly assigned stops before exporting.")
            start, end = workflows.date_range(p.get("start"), p.get("end"))
            frame = workflows.published_stops(session, selected, start, end)
            rows = [
                r
                for r in workflows.json_records(frame)
                if (not employee or employee == r["employee_id"])
                and any(
                    term in str(r[k] or "").casefold()
                    for k in ("store_number", "city", "status", "technician", "schedule_date")
                )
            ]
            if p.get("sort", "Route order") != "Route order":
                field = {"Technician": "technician", "Store": "store_number", "City": "city", "Status": "status"}[
                    p["sort"]
                ]
                rows.sort(
                    key=lambda r: [
                        int(v) if v.isdigit() else v.casefold() for v in re.split(r"(\d+)", str(r[field] or ""))
                    ]
                )
            add(
                "stops", rows, "Active saved stops including completed visits, matching the table search and sort."
            )


def _reconciliation(session, query, slug, p, keys, add):
    run = identifier(p.get("run"))
    runs = {r["id"] for r in workflows.published_runs(session) if r["status"].strip().lower() == "published"}
    if run and run not in runs:
        raise ValueError("Choose an available published PMT schedule.")
    effective = date.fromisoformat(p["date"])
    result = pmt_reconciliation.scan(
        effective, run, p.get("all_dates") is True, query=query, workspace="fp_" + slug
    )
    issue_columns = [
        "store_number",
        "work_timing",
        "assigned_technician",
        "city",
        "state",
        "conflict_type",
        "recommended_action",
    ]
    conflict_columns = [
        "schedule_date",
        "schedule_name",
        "scheduled_technician",
        "status",
        "assignment_effective_date",
        "resolution",
        "schedule_item_id",
    ]
    for key in keys:
        if key in {"affected", "protected"}:
            add(key, result[key], "Assignment impact across the current scan.")
            continue
        q = p.get("gaps", {}) if key == "assigned_not_scheduled" else p.get("conflicts", {})
        columns = issue_columns + (conflict_columns if key == "conflicts" else [])
        rows = []
        for row in workflows.json_records(result[key]):
            if q.get("technician") and (
                q["technician"] != row.get("assigned_technician")
                and (key != "conflicts" or q["technician"] != row.get("scheduled_technician"))
            ):
                continue
            if any(
                q.get(k) and q[k] != row.get(field)
                for k, field in (("type", "conflict_type"), ("month", "month"), ("timing", "work_timing"))
            ):
                continue
            if q.get("transferable") and not (
                row["pmt_schedule_run_id"] in runs
                and row["assigned_employee_id"]
                and row["scheduled_employee_id"]
                and row["assigned_employee_id"] != row["scheduled_employee_id"]
            ):
                continue
            term = q.get("search", "").casefold().strip()
            if term and not any(term in str(row.get(k) or "").casefold() for k in columns):
                continue
            rows.append({k: row.get(k) for k in columns})
        add(key, rows, "Unfinished work and assignment comparisons as of the selected effective date.")


def _draft(session, group, p, keys, choices, add, temporary=None):
    recipe = p["recipe"]
    if not isinstance(recipe, dict):
        raise ValueError("Regenerate the draft before downloading.")
    if group == "pmtdraft":
        if not choices[hybrid_modules.ROUTES] and any(
            key in recipe for key in ("route_choices", "preview_route", "saved_version")
        ):
            raise ValueError("Draft route editing is disabled.")
        if "preview_route" in recipe:
            raise ValueError("Apply or discard the pending route first.")
        draft = react_pmt_planning.draft_preview(session, recipe, temporary=temporary)
        version = draft["draft_version"]
        if recipe.get("mode") == "Monthly store list only":
            for row in draft["draft"]:
                row["month_start"] = row["schedule_date"] = row["month_start"][:7]
    else:
        draft = (bet if group == "betdraft" else calibration).prepare(session, recipe)
        version = draft["signature"]
    if version != p["version"]:
        raise ValueError("The source changed. Regenerate and review this draft before downloading.")
    for key in keys:
        rows = draft[key]
        if key == "capacity":
            rows = {**rows, **{k: draft[k] for k in ("first_leg_miles", "route_miles", "total_miles", "eligible")}}
        if isinstance(rows, dict):
            rows = [rows]
        # Internal start-location fields must not be copied into route reports.
        rows = [
            {
                k: v
                for k, v in r.items()
                if not any(
                    field in k.lower()
                    for field in (
                        "latitude",
                        "longitude",
                        "home_",
                        "home address",
                        "start_location",
                        "start_address",
                        "geocode",
                    )
                )
            }
            for r in rows
        ]
        add(key, rows, "Proposed schedule only. Distances are straight-line estimates in miles.")


def _managed(request, actor, group, p, choices, add):
    from src.react_api import managed_register_scope, ApiError
    from src.react_management import managed_dashboard

    if actor["account_role"] not in {"Admin", "Manager"}:
        raise ApiError(403, "Managed schedule reports require management access.")
    accounts, root = managed_register_scope(request, actor)
    engine = request.app.state.engine
    if group == "managedpmt":
        data = hybrid_modules.filter_rollup(managed_dashboard(engine, accounts, root, None), choices)
        if data["unavailable"]:
            raise ValueError("Progress unavailable for one or more managed workspaces.")
        fields = [
            "Managed Area",
            "PMT Scheduled This Month",
            "PMT Completed This Month",
            "PMT Remaining This Month",
            "PMT Carryover Stores",
            "PMT Stores Not Scheduled",
            "PMT Technicians Behind Pace",
        ]
        rows = [
            {
                **{k: r[k] for k in fields if k in r},
                "completion_rate": r["PMT Month Progress"] / 100 if r["PMT Scheduled This Month"] else None,
            }
            for r in data["rows"]
        ]
        add("progress", rows, "Current month across authorized areas. Remaining work excludes exceptions.")
        return
    provider = (
        schedule_views.managed_schedule_queue if group == "managedschedule" else schedule_views.managed_pmt_runs
    )
    frame, totals, _ = provider(engine, accounts, root, p.get("q", ""), p)
    if totals["unavailable"]:
        raise ValueError("Schedules unavailable for one or more managed workspaces.")
    if group == "managedruns":
        add("history", frame, "Saved runs across authorized areas, including drafts and previous cycles.")
    else:
        fields = [
            "Managed Area",
            "schedule_date",
            "work_type",
            "status",
            "team",
            "technician",
            "store_number",
            "city",
            "state",
            "sequence_number",
            "completion_notes",
        ]
        add("schedule", frame.reindex(columns=fields), "Scheduled dates across authorized areas.")
        add("breakdown", totals["breakdown"], "Filtered stops grouped by area, service and status.")
        summary = totals.get("calibration") or totals.get("brand")
        if summary:
            add("progress", [summary], "Current work week and outstanding delays across authorized areas.")


def collect(session, actor, slug, filters, ids, audience, choices, request):
    group = ids[0].partition(".")[0]
    keys = {key.partition(".")[2] for key in ids}
    titles = CATALOG[group]["titles"]
    if keys - set(titles) or audience != "internal":
        raise ValueError("Select available internal schedule reports.")
    if any(not choices.get(k) for k in {MODULES[group], *required_modules(ids)}):
        raise ValueError("Schedule report disabled.")
    query = partial(read_query, session=session)
    result = {}

    def add(name, rows, definition="Saved schedule records in their original service and date order."):
        if name not in keys:
            return
        if hasattr(rows, "columns"):
            rows = workflows.json_records(rows)
        version = "Run #" + str(filters["run"]) if filters.get("run") else filters.get("version", "")
        section = table(titles[name], rows, definition, version)
        for row in rows:
            for k, v in row.items():
                if k in ("Store", "Store Number", "ZIP", "WO Numbers"):
                    section["formats"][k] = "id"
                if k in (
                    "Date",
                    "Schedule Date",
                    "cycle_start",
                    "cycle_end",
                    "estimated_finish",
                    "Last Completed",
                ) or k.endswith("_date"):
                    if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00(?:\.0+)?", v):
                        row[k] = v[:10]
                    section["formats"][k] = "date"
        result[group + "." + name] = section

    if group == "agenda":
        _agenda(session, query, filters, keys, add)
    elif group == "backlog":
        scope = filters.get("scope", "all")
        if scope not in ("all", "assigned", "unassigned"):
            raise ValueError("Choose a valid carryover scope.")
        data = react_carryover.overview(
            session, identifier(filters.get("technician")), scope, filters.get("q", "")
        )
        for key in keys:
            add(
                key,
                data[key],
                (
                    "Prior-cycle evidence filtered by current PMT and store."
                    if key == "details"
                    else "Workspace-wide prior-cycle evidence. Store filters apply only to store detail."
                ),
            )
    elif group in {"rotation", "pmtplan", "pmtoverview", "pmtcheck"}:
        _plans(session, group, filters, keys, add)
    elif group == "reconcile":
        _reconciliation(session, query, slug, filters, keys, add)
    elif group.endswith("draft"):
        temporary = None
        if group == "pmtdraft" and getattr(request.state, "draft_workbook", None):
            from src.react_api import ApiError, _safe_identifier
            from src.react_pmt_assignments import assignments, TerritoryConflict

            upload, source = request.state.draft_workbook
            lock = request.app.state.equipment_import_lock
            if not lock.acquire(blocking=False):
                raise ApiError(429, "Another workbook is being processed. Try again shortly.")
            try:
                temporary = assignments(session, _safe_identifier(f"fp_{slug}"), actor["email"] or actor["username"],
                                        *upload, source, temporary=True)
            except TerritoryConflict as error:
                raise ApiError(409, str(error)) from None
            finally:
                lock.release()
        _draft(session, group, filters, keys, choices, add, temporary)
    elif group.startswith("managed"):
        _managed(request, actor, group, filters, choices, add)
    else:
        _saved(session, query, group, filters, keys, add)
    return result


def _plans(session, group, p, keys, add):
    from src import react_pmt_manage, react_pmt_rotation

    run = identifier(p.get("run"))
    employee = identifier(p.get("employee"))
    term = p.get("search", "").casefold().strip()

    def matches(row, columns):
        return not term or any(term in str(row.get(k) or "").casefold() for k in columns)

    if group == "rotation":
        data = react_pmt_rotation.review(session, p, "rotation", None)
        if data["signature"] != p["version"]:
            raise ValueError("Rotation records changed. Refresh this review.")
        fields = (
            ["store_number"]
            if term.isdecimal()
            else ["technician", "store_number", "city", "source", "reason", "notes"]
        )
        add("summary", data["summary"], data["name"])
        add("gaps", [r for r in data["gaps"] if not employee or r["employee_id"] == employee], data["name"])
        add(
            "backlog",
            [
                r
                for r in data["backlog"]
                if matches(r, fields) and (not p.get("status") or r["status"] == p["status"])
            ],
            data["name"] + " · Saved values only.",
        )
        return
    if not run:
        raise ValueError("Choose a published PMT run.")
    if group == "pmtcheck":
        data = react_pmt_manage.health(session, run, dict(employee=employee, month=p.get("month")))
        for key in keys:
            add(key, data[key], "Current assignments compared with active export rows.")
        return
    if group == "pmtoverview":
        data = react_pmt_manage.overview(session, run, p)
        add("counts", [data["counts"]], "Distinct stores for the selected technician.")
        add("alignment", data["alignment"], "Current assignments compared with active export rows.")
        for key in keys - {"counts", "alignment"}:
            rows = data["details"][key]
            fields = [
                name
                for name in (rows[0] if rows else {})
                if name not in {"schedule_item_id", "latitude", "longitude", "distance_from_home"}
            ]
            add(
                key,
                [{k: r.get(k) for k in fields} for r in rows if key != p.get("detail") or matches(r, fields)],
                "Records for the selected technician. Search applies to the selected detail only.",
            )
        return
    plan = react_pmt_manage.route(session, run)
    if plan["version"] != p["version"]:
        raise ValueError("The published plan changed. Refresh before exporting.")
    for row in plan["rows"]:
        if row["month_only"]:
            row["schedule_date"] = row["schedule_date"][:7]
    if "health" in keys:
        team = react_pmt_manage.health(session, run, {})
        order = {
            "Territory Reconciliation Required": 0,
            "Rebuild / Balance Required": 1,
            "Protected - No Changes Needed": 2,
        }
        team.sort(key=lambda r: (order[r["Recommended Action"]], -r["Missing From Schedule"]))
        for row in team:
            row["published_target"] = plan["published_targets"].get(str(row["employee_id"]))
            row.update(row.pop("months"))
            row.update({k: ", ".join(map(str, v)) for k, v in row.pop("gaps").items()})
        add("health", team, "Distinct stores by technician. Completed assignments count toward coverage.")
    fields = [
        "schedule_date",
        "sequence_number",
        "technician",
        "assigned_technician",
        "store_number",
        "address",
        "city",
        "state",
        "zip",
        "status",
        "cycle_label",
        "notes",
    ]
    if "records" in keys:
        rows = [
            {k: r.get(k) for k in fields}
            for r in plan["rows"]
            if matches(r, fields)
            and (not p.get("month") or r["schedule_date"][:7] == p["month"])
            and (not p.get("status") or r["status"] == p["status"])
        ]
        rows.sort(key=lambda r: (r["schedule_date"], r["technician"] or "", r["sequence_number"]))
        add("records", rows, "Filtered active and completed stops in the selected cycle.")
    for key in keys.intersection({"manual", "other"}):
        rows = []
        for row in plan["rows"]:
            if row.get("manual") is not (key == "manual"):
                continue
            searchable = ["technician", "store_number", "schedule_date", "notes"]
            if term in " ".join(str(row.get(k) or "") for k in searchable).casefold():
                rows.append(
                    {
                        k: row.get(k)
                        for k in [
                            *searchable,
                            "status",
                            "schedule_source",
                            "created_at",
                            "updated_at",
                            "employee_id",
                            "schedule_item_id",
                        ]
                    }
                )
        add(key, rows, "Recorded completion evidence in the selected cycle.")
