"""Adapters for canonical workspace report readers, independent of visible pagination."""
from datetime import date
import json
from pathlib import Path
import re

from sqlalchemy import text
from starlette.datastructures import QueryParams

from src import react_workflows as reports, hybrid_modules
from src.equipment_reporting_exports import percentage

CATALOG = json.loads((Path(__file__).resolve().parents[1] / "prototype/src/sectionCatalog.json").read_text(encoding="utf8"))
IDENTIFIERS = {"store", "store_number", "wo", "work_order_number", "work_order_id", "record_number", "zip", "id"}


def table(title, rows, definition="", version="", expected=None):
    if expected is not None and len(rows) != expected:
        raise ValueError("Incomplete report data. Refresh the source and try again.")
    formats = {}
    for row in rows:
        for key in row:
            if key in formats:
                continue
            if key in IDENTIFIERS or key.endswith("_id"):
                formats[key] = "id"
            elif percentage(key) or key.endswith("_share") or key in {"completion_rate", "cancellation_rate"}:
                formats[key] = "percent"
            elif key.endswith(("_date", "_month", "_at")) or key in {"date", "day"}:
                formats[key] = "datetime" if key.endswith("_at") else "date"
    for row in rows:
        for key in ("completion_rate", "cancellation_rate"):
            if isinstance(row.get(key), str) and re.fullmatch(r"\d+(?:\.\d+)?%", row[key]):
                row[key] = float(row[key][:-1])/100
    return {"title": title, "rows": rows, "definition": definition, "version": version, "formats": formats,
            "expected": len(rows) if expected is None else expected}


def params_for(filters, name):
    raw = filters.get("views", {}).get(name, {})
    if not isinstance(raw, dict):
        raise ValueError("Invalid report settings.")
    return raw


def equipment_sections(session, actor, snapshot, filters, ids, result, scope, version):
    keys = {key.partition(".")[2] for key in ids}
    output = {}
    org = {k: v for k, v in scope.items() if k != "technician"}

    def add(key, rows, definition="", total=None, detail=None):
        if key in keys:
            name = CATALOG["equipment"]["titles"][key]
            item = table(name, rows, definition or "Completion uses eligible work orders.", version, total)
            if detail:
                item["detail"] = detail
            output["equipment."+key] = item
            return item

    def view(name):
        settings = params_for(filters, name)
        if not settings:
            settings = {"source": filters.get("source", "none"), **org}
            if scope.get("technician"):
                settings["overview_technician"] = scope["technician"]
        return settings

    def base(params):
        return {key: params[key] for key in (*reports.ORG_FILTERS, "status") if params.get(key)}

    if result:
        add("coverage", [{**result["population"], **result["totals"]}])
        add("comparisons", result["comparisons"], "Benchmarks use the authorized population and preserve equipment and status filters.")
        hierarchy = result["hierarchy"]
        field = {"Most work orders": "total", "Most open work": "open"}.get(view("hierarchy").get("sort"), "completion")
        add("hierarchy", [dict(level=level, **row) for level, rows in hierarchy.items()
                          for row in sorted(rows, key=lambda row: row.get(field) if row.get(field) is not None else -1, reverse=True)],
            "Director, RSM and ASM levels overlap. Read each level separately.")
        rank = filters.get("rank")
        metric = {"Largest workload": "eligible", "Most outstanding": "open"}.get(rank, "completion")
        for key in keys.intersection(result["summary"]):
            add(key, sorted(result["summary"][key], key=lambda r: (
                r.get(metric) is None, (1 if rank == "Lowest completion" else -1)*(r.get(metric) or 0),
                -(r.get("eligible") or 0), (r.get(key) or "").casefold())))
        add("orders", result["orders"], total=result["orders_total"])
    if keys & {"team", "workload", "scheduled", "person"}:
        p = view("team")
        data = reports.equipment_team(session, snapshot, base(p), p, None)
        add("team", data["ranked"], "Workload counts eligible orders. " + p.get("population", data["populations"][0]),
            data["total"], [table("Assignee classifications", data["classification"]), table("Identity review", data["identity_review"])])
        add("workload", data["workload"])
        add("scheduled", data["scheduled"], "Scheduled stores grouped by technician, including missing evidence.")
        if data["detail"]:
            d = data["detail"]
            add("person", d["rows"], total=d["total"], detail=[table("Monthly progress", d["monthly"]), table("Totals", [d["totals"]])])
    if keys & {"performance", "vendors", "dispatch"}:
        p = view("performance")
        name = " ".join(actor.get(key) or "" for key in ("first_name", "last_name"))
        data = reports.equipment_performance(session, snapshot, name, base(p), p, None)
        add("performance", data["rows"], data["cohort"], data["total"], [table("Benchmarks", [data["benchmarks"]])])
        for key in ("vendors", "dispatch"):
            add(key, data[key])
    if keys & {"incomplete", "remaining"}:
        p = view("incomplete")
        data = reports.equipment_incomplete(session, snapshot, base(p), p, None)
        add("incomplete", data["rows"], total=data["total"], detail=[table("Store counts", [data["counts"]])])
        add("remaining", data["by_technician"])
    if keys & {"outstanding", "overall", "matrix", "breakdown", "open"}:
        p = view("outstanding")
        data, context, _ = reports.equipment_outstanding(session, snapshot, base(p), p, None)
        add("outstanding", data["equipment"], context, detail=[table("Population totals", [data["totals"]])])
        add("overall", data["overall_equipment"], "All reported stores within the filtered scope.")
        matrix = add("matrix", data["matrix"]["rows"], context + " · " + p.get("measure", "Outstanding WO count"))
        if matrix and p.get("measure") in {"Completion percentage", "Percentage remaining"}:
            matrix["formats"] = {key:"percent" for key in data["matrix"]["columns"] if key != "Technician"}
        add("breakdown", data["technicians"], context)
        add("open", data["orders"], context, data["total"])
    if keys & {"history", "peer"}:
        p = view("history")
        selected = base(p)
        if p.get("technician") or p.get("overview_technician"):
            selected["technician"] = p.get("technician") or p["overview_technician"]
        snapshots = reports.reporting_snapshots(session)
        history = reports.equipment_history(session, snapshots, snapshot, selected)
        add("history", history)
        if "peer" in keys:
            previous = next((s for s in snapshots if str(s["id"]) == p.get("peer") and s["id"] in {r["id"] for r in history}), None)
            if not previous:
                raise ValueError("Select a compatible comparison snapshot.")
            data = reports.equipment_snapshot_comparison(session, previous, snapshot, selected)
            add("peer", data["totals"], detail=[table("Comparison ranking", data["ranks"])])
    if keys & {"planned", "earlier", "priorities", "detail"}:
        p = view("planned")
        kind = p.get("detail", "stores")
        if kind not in ("stores", "orders"):
            raise ValueError("Choose scheduled stores or open orders.")
        data = reports.equipment_planned_progress(session, snapshot, base(p), p.get("source"), p.get("month"),
            p.get("technician"), None, p.get("store_status"), kind, p.get("priority"), p.get("earliest") == "1",
            p.get("overview_technician"))
        add("planned", data["monthly"], "Scheduled months. Stores without eligible reporting orders are excluded from store percentages.",
            detail=[table("Schedule coverage", [data["coverage"]]), table("Schedule reconciliation", data["reconciliation"])])
        add("earlier", data["earlier"], "Earliest unfinished scheduled month per technician.")
        add("priorities", [data["priorities"]])
        add("detail", data[kind], total=data["total"])
    if "references" in keys:
        data = reports.equipment_reference_review(session, snapshot, org, None)
        add("references", data["rows"], "No reference available." if not data["has_reference"] else "Organization discrepancies.", data["total"])
    if "store" in keys:
        p = view("store")
        data = reports.equipment_store_detail(session, snapshot, p.get("store"), p.get("mode"), p.get("source"), base(p))
        if not data:
            raise ValueError("Select an available store.")
        summary, rows = data
        add("store", reports.json_records(rows), detail=[table("Store totals", [summary["totals"]]),
                                                         table("Store schedule", summary["schedule"])])
    return output


def order_sections(session, slug, filters, ids):
    keys = {key.partition(".")[2] for key in ids}
    version = reports.work_order_export_version(session, slug) or "No snapshot"
    output = {}

    def add(key, rows, expected=None, detail=None, definition="Filtered by work order creation date when selected."):
        if key not in keys:
            return
        item = table(CATALOG["orders"]["titles"][key], rows, definition, version, expected)
        if detail:
            item["detail"] = detail
        output["orders."+key] = item

    def load(mode, detail):
        p = {**filters, **params_for(filters, mode)}
        settings = {k:p[k] for k in (*reports.WORK_ORDER_SEARCH, *reports.ORDER_OPTIONS, "created_start", "created_end", "analysis_category",
                    "analysis_subcategory", "analysis_mode", "analysis_technician", "repeat_threshold",
                    *("cancel_"+k for k in reports.WORK_ORDER_SEARCH)) if p.get(k)}
        for key in (*reports.WORK_ORDER_FACETS, *reports.ORDER_EXACT):
            value = p.get(key)
            if value:
                settings[key] = value if isinstance(value, list) else [value]
        settings["analysis"] = mode
        return reports.work_order_register(session, slug, p.get("q", ""), None if detail else 1, settings, export=None)

    if keys & {"overview", "detail"}:
        data = load("", "detail" in keys)
        selection = data["selection"]
        totals = {k: v for k, v in selection.items() if k not in ("months", "rankings")}
        totals["completion_rate"] = totals["completed"] / totals["total"] if totals["total"] else None
        breakdowns = [
            table("Selected orders", [totals], "Completion divides completed by all selected orders."),
            table("Filtered work types", data["work_types"]),
            table("Creation months", selection["months"], "Imported orders with a creation date. Months may be partial."),
        ]
        breakdowns.extend(table("Top " + key.replace("_", " "), rows) for key, rows in selection["rankings"].items())
        if data["total"] == data["overview"]["total"]:
            breakdowns.extend([table("Full snapshot", [data["overview"]]),
                               table("Full snapshot statuses", data["snapshot_statuses"])])
        add("overview", data["statuses"], detail=breakdowns)
        add("detail", data["rows"], data["total"])
    if keys & {"technician", "outcomes", "technician_detail"}:
        data = load("technician", "technician_detail" in keys)
        add("technician", data["summary"])
        add("outcomes", data["outcomes"])
        add("technician_detail", data["rows"], data["total"])
    if keys & {"category", "summary", "services", "subcategories", "category_detail"}:
        data = load("category", bool(keys & {"summary", "category_detail"}))
        add("category", data["categories"])
        add("subcategories", data["subcategories"])
        add("services", data["services"])
        add("summary", data["summary"], data["summary_total"], definition="All categories in the selected work type.")
        add("category_detail", data["rows"], data["total"])
    if "duration" in keys:
        data = load("duration", True)
        add("duration", data["counts"], detail=[table("Duration exceptions", data["rows"], expected=data["total"])])
    if keys & {"cancellations", "repeats"}:
        data = load("cancellations", True)
        add("cancellations", data["summary"], data["summary_total"],
            [table("Canceled orders", data["rows"], expected=data["total"])])
        add("repeats", data["repeats"], data["repeat_total"])
    if "changes" in keys:
        p = params_for(filters, "changes")
        events = p.get("event_type", [])
        data = reports.work_order_changes(session, slug, None, events if isinstance(events,list) else [events],
            int(p["run"]) if p.get("run") else None, default_completed=p.get("default_event_type") == "completed")
        if data is None:
            raise ValueError("Select an available upload.")
        add("changes", data["daily"], detail=[table("Changes by technician", data["technicians"]),
            table("Changes", data["rows"], expected=data["total"])], definition="Change detection dates in UTC.")
    if "history" in keys:
        add("history", reports.work_order_history(session, slug, None), definition="Upload history by timestamp in UTC.")
    return output


def performance(session, snapshot, filters, ids, audience):
    """Workspace-local directory IDs, independent release dates and explicit prior work."""
    start, end = reports.date_range(filters.get("start"), filters.get("end"))
    if not start or not end:
        raise ValueError("Select a start and end date.")
    start, end = start.replace(day=1), end.replace(day=1)
    cycle = snapshot["cycle"].replace("-H", " H")
    months = reports.metrics.cycle_months(cycle)
    if start not in months or end not in months:
        raise ValueError("Choose a snapshot covering the selected release months.")
    frame, config = reports.equipment_reporting_data(session, snapshot)
    all_orders = frame
    employee = int(filters.get("employee_id") or 0)
    team = int(filters.get("team_id") or 0)
    people = None
    if employee < 0 or team < 0 or audience == "employee" and not (employee or team):
        raise ValueError("Choose a valid employee or team.")
    if employee or team:
        people = set(session.scalars(text("""
            select id from employees where (:team = 0 or team_id = :team) and (:employee = 0 or id = :employee)
        """), {"team": team, "employee": employee}))
        if not people:
            raise ValueError("Choose an available technician or team.")
        frame = frame[frame.directory_id.isin(people) & frame.is_person]
    if filters.get("store"):
        frame = frame[frame.store.eq(reports.metrics.store_number(filters["store"]))]
    months = {label:reports.equipment_schedule.release_month(label, cycle) for label in frame.dispatched.unique()}
    frame = frame.assign(release_month=frame.dispatched.map(months))
    undated = int(frame.release_month.isna().sum())
    dated = frame[frame.release_month.notna()]
    current = dated[dated.release_month.between(start, end)]
    output = {}
    for identifier in ids:
        key = identifier.partition(".")[2]
        if key == "scheduled":
            run_id = str(filters.get("schedule", ""))
            published = next((s for s in reports.published_runs(session) if str(s["id"]) == run_id), None)
            if not published or filters.get("service", "PMT") != "PMT":
                raise ValueError("Select a published PMT schedule.")
            _, runs = reports.equipment_schedule_choices(session, cycle)
            selected = [r for r in runs if str(r.id) == run_id]
            if not selected:
                raise ValueError("Choose a published PMT schedule covering the selected snapshot.")
            _, labels = reports.roster.directory(session)
            plan = reports.equipment_schedule.read_schedules(session, selected, cycle, labels=labels, employee_ids=people)
            if filters.get("store"):
                plan = plan[plan.store.eq(reports.metrics.store_number(filters["store"]))]
            plan = plan[plan.scheduled_month.between(start, end)]
            progress = reports.equipment_schedule.scheduled_progress(plan, all_orders, config.get("aliases"))
            result = reports.equipment_schedule.monthly_progress(progress)
            output[identifier] = table(CATALOG["performance"]["titles"][key], reports.json_records(result),
                "PMT scheduled months. Whole-store totals include all assignees at scheduled stores. "
                "Assigned orders count only those reported for the scheduled technician.",
                f'Snapshot #{snapshot["id"]} as of {snapshot["date"]} · PMT run #{run_id} · {published["status"]}')
            continue
        if key == "completion":
            result = reports.equipment_schedule.released_monthly_progress(current, cycle).drop(columns="technician_key")
        elif key == "open":
            result = dated[dated.open & dated.release_month.le(end)][["wo","store","technician","equipment","release_month","status"]]
        else:
            group = "equipment" if key == "equipment" else "store"
            result = reports.metrics.aggregate(current, ["release_month", group])
        output[identifier] = table(CATALOG["performance"]["titles"][key], reports.json_records(result),
            f"Month Dispatched from {start:%Y-%m} to {end:%Y-%m}. " +
            ("Includes prior open releases in this cycle. " if key == "open" else "") +
            "Technician and team selections use resolved directory IDs and current team membership. "
            "Vehicle, review and GPS-specific filters apply only to GPS sections.",
            f'Snapshot #{snapshot["id"]} as of {snapshot["date"]} · {undated} undated orders excluded')
    return output


def builder(session, actor, slug, filters, ids, choices, request):
    from src import react_reports
    from src.react_api import managed_reports_query
    for module in (hybrid_modules.REPORT_MODULES.get(filters.get("type")),
                   hybrid_modules.WORK_MODULES.get(filters.get("work_group"))):
        if module and not choices.get(module):
            raise ValueError("A required module is disabled.")
    query = react_reports.workspace_query(session)
    rollup = filters.get("scope") == "managed"
    label, data = slug, None
    if rollup:
        query, missing, data = managed_reports_query(request.app.state.engine, actor, request)
        if missing:
            raise ValueError("A managed workspace is unavailable. Refresh and try again.")
        label = "Managed workspaces"
        if request.query_params.get("reporting_manager"):
            label += " · Manager #" + request.query_params["reporting_manager"]
    report = react_reports.generate(query, filters, actor=actor["email"] or actor["username"], label=label,
                                     availability=choices, rollup=rollup, manager_data=data)
    if filters.get("revision") != react_reports.report_revision(report):
        raise ValueError("Report data changed. Generate a fresh preview.")
    options = {
        "builder.summary": ("Summary metrics", [{"Metric":k, "Value":v} for k,v in report["summary"].items()]),
        "builder.findings": ("Key findings", [{"Finding":v} for v in report["insights"]]),
        "builder.actions": ("Recommended actions", [{"Action":v} for v in report["actions"]]),
    }
    for name, frame in report["tables"].items():
        if "builder.table."+name in ids:
            options["builder.table."+name] = (name, reports.json_records(frame))
    return {k:table(*options[k], report["purpose"], report["date_range"]) for k in ids if k in options}


def operations(session, actor, group, p, ids):
    from src import react_attendance, react_bet_services as bet, react_followups, react_landscaping, react_site_visits
    rows = {}
    query = p.get("q", "")
    if group == "attendance":
        if "attendance.events" in ids:
            data = react_attendance.overview(session, p)
            rows["events"] = data["rows"]
        if any(k != "attendance.events" for k in ids):
            rows.update(react_attendance.report(session, p.get("month", "")))
    elif group == "landscaping":
        data = react_landscaping.map_view(session, query, QueryParams(p), None)
        rows["assignments"] = [{k:r[k] for k in react_landscaping.EXPORT_FIELDS} for r in data["stores"]]
        rows["vendors"] = data["summary"]
    elif group == "visits":
        for name in ("year", "list"):
            if "visits."+name in ids:
                rows[name] = react_site_visits.read_report(session, date.today(), name == "year", query, None, None,
                                                           p.get("order", "") if name==p.get("active",name) else "")["rows"]
    elif group == "followups":
        rows["records"] = react_followups.queue(session, query, None, {**p, "format": None})["rows"]
    elif group == "deferred":
        from src import react_deferred
        def view(name):
            return params_for(p, name) if "views" in p else p
        if "deferred.records" in ids:
            settings = view("records")
            rows["records"] = reports.operations_register(session, group, settings.get("q", ""), None, settings.get("order"))["rows"]
        if "deferred.scheduled" in ids:
            rows["scheduled"] = react_deferred.scheduled(session, view("scheduled"))["rows"]
        for name in ("available", "completed", "reports"):
            sections = {"available":[], "completed":["completed_type"], "reports":["by_team","by_type"]}[name]
            if any("deferred."+key in ids for key in (name,*sections)):
                settings = view(name)
                data = react_deferred.work_view(session, name, None, None, settings.get("q", ""), settings.get("order", ""))
                rows[name] = data["rows"]
                for key in sections:
                    rows[key] = data["by_type" if key == "completed_type" else key]
    elif group == "bet":
        from src.bet_schema import BetSchemaRequired, require_bet_schema
        try:
            require_bet_schema(session.connection(), session.scalar(text("select current_schema()")))
        except BetSchemaRequired:
            raise ValueError("Complete BET setup before exporting.") from None
        year = bet.service_year(p.get("year"))
        if set(ids) & {"bet.stores", "bet.history", "bet.productivity"}:
            data = bet.history(session, year, query, {**p, "format": None})
            rows.update(stores=data["current"], history=data["audit"], productivity=data["productivity"])
        if "bet.map" in ids:
            data = bet.service_map(session, year, query, {**p, "format": None})
            rows["map"] = reports.json_records(bet.status_table(data["stores"]))
        if "bet.owner" in ids:
            rows["owner"] = bet.overview_stores(session, year, p)["stores"]
        if set(ids) & {"bet.teams", "bet.technicians", "bet.annual_credit", "bet.today_credit"}:
            tracker = bet.tracker(session, year, bet.actor_for(actor))
            rows.update({k:tracker[k] for k in ("teams", "technicians", "annual_credit", "today_credit")})
    return {group+"."+key:table(CATALOG[group]["titles"][key], values) for key, values in rows.items() if group+"."+key in ids}


def managed(request, actor, group, p, ids):
    from src import react_attendance, react_followups, react_deferred
    from src.react_api import managed_register_scope, ApiError

    if actor["account_role"] not in ("Manager", "Admin"):
        raise ApiError(403, "Management access is required.")
    engine = request.app.state.engine
    accounts, root = managed_register_scope(request, actor)
    if group == "managed_attendance":
        frame, totals = react_attendance.managed_rollup(engine, accounts, p, root)
    else:
        provider = react_followups if group == "managed_followups" else react_deferred
        frame, totals, _ = provider.managed_queue(engine, accounts, root, p.get("q", ""), p)
        if p.get("order") and not frame.empty:
            field = p["order"].removeprefix("-")
            if field not in frame:
                raise ValueError("Choose a valid sorting field.")
            frame = frame.sort_values(field, ascending=not p["order"].startswith("-"), kind="stable", na_position="last")
    if totals.pop("unavailable", None):
        raise ValueError("One or more managed workspaces are unavailable.")
    result = table(CATALOG[group]["titles"]["records"], reports.json_records(frame))
    result["detail"] = [table("Managed totals", [totals])]
    return {group+".records":result}


def templates(session, snapshot, p, ids):
    params = QueryParams([(key, value) for key, values in p.items()
                          for value in (values if isinstance(values,list) else [values])])
    filters = {key:params[key] for key in (*reports.ORG_FILTERS, "status") if key in params}
    _, report = reports.equipment_report(session, snapshot, filters, params)
    if report is None:
        raise ValueError("Preview a report first.")
    title, context, tables, _ = report
    revision = reports.equipment_report_revision(title, context, tables)
    if p.get("review") != revision:
        raise ValueError("The equipment report changed. Generate a new preview.")
    return {"templates."+name:table(name, reports.json_records(frame), context, revision[:12])
            for name,frame in tables.items() if "templates."+name in ids}
