"""Tool and dashboard adapters. Report IDs and module dependencies are shared with React."""
from datetime import date
import json
from pathlib import Path

from starlette.datastructures import QueryParams
from starlette.requests import Request

from src import dashboard_details, hybrid_modules, react_api, react_management, react_reports
from src import react_site_visits, react_stores, react_territories, react_workflows
from src.section_adapters import table, params_for

CATALOG = json.loads((Path(__file__).resolve().parents[1]/"prototype/src/toolSections.json").read_text())
MODULES = {key: group["module"] for key, group in CATALOG.items()}


def required_modules(ids):
    required = set()
    for key in ids:
        group, _, name = key.partition(".")
        if group in MODULES:
            spec = CATALOG[group]["sections"].get(name)
            if not spec:
                raise react_api.ApiError(400, "Choose an available report.")
            required.update([MODULES[group], *spec[1:]])
    return required


def filtered_request(request, params):
    # Reuse existing authenticated providers, replacing query parameters only.
    values = {k: str(v).lower() if isinstance(v, bool) else v for k,v in params.items()}
    scope = dict(request.scope, query_string=str(QueryParams(values)).encode())
    return Request(scope)


def _result(title, rows, definition, version="", warning="", details=(), expected=None):
    item = table(title, rows, definition, str(version or date.today()), expected=expected)
    if warning:
        item["warning"] = warning
    item["detail"] = list(details)
    return item


def _managed(group, session, actor, filters, names, request, choices):
    if actor["account_role"] not in ("Admin", "Manager"):
        raise react_api.ApiError(403, "Management access is required.")
    engine = request.app.state.engine
    accounts = react_api.managed_account_details(engine, actor)
    if group == "manager":
        return _management(engine, actor, accounts, filters, names, request, choices)
    permitted, root = react_api.managed_register_scope(filtered_request(request, filters), actor, accounts)
    assignments = group == "managed_map"
    provider = react_stores.managed_assignment_map if assignments else react_site_visits.managed_queue
    if assignments and (filters.get("service") not in react_stores.MAP_GROUPS
                        or filters.get("status", "") not in ("", "assigned", "unassigned", "missing")):
        raise ValueError("Choose a valid assignment layer and status.")
    frame, totals, _ = provider(engine, permitted, root, filters.get("q",""), QueryParams(filters))
    if totals.get("unavailable"):
        raise ValueError("One or more managed areas are unavailable. Check access before generating a complete report.")
    if filters.get("order") and not frame.empty:
        order = filters["order"]
        if order.removeprefix("-") not in frame:
            raise ValueError("Choose an available sort column.")
        frame = frame.sort_values(order.removeprefix("-"), ascending=not order.startswith("-"), kind="stable")
    fields = ["Managed Area", "Roll-Up Manager", "store_number", "address", "city", "state"]
    if assignments:
        fields += ["brand_team", "pmt_technician", "calibration_technician", "latitude", "longitude"]
    else:
        fields += ["visit_date", "scheduled_date", "status", "visit_type", "comments", "followup_needed"]
    records = react_workflows.json_records(frame[[k for k in fields if k in frame]])
    title = next(iter(names.values()))
    metrics = {k:v for k,v in totals.items() if k != "unavailable"}
    return {next(iter(names)): _result(title, records, "Matching records. Totals cover the authorized managed areas.",
            details=[table("Area totals", [metrics])], expected=len(frame))}


def _management(engine, actor, accounts, filters, names, request, choices):
    manager = filters.get("manager")
    result = {}
    if {"operations","comparison"} & names.keys():
        raw = react_management.managed_dashboard(engine, accounts, actor["id"], manager)
        data = hybrid_modules.filter_rollup(raw, choices)
        if data["unavailable"]:
            raise ValueError("A managed area is unavailable. Refresh before exporting.")
        if "operations" in names:
            result["operations"] = _result(names["operations"], [data["totals"]] if data["totals"] else [],
                "Workspace totals may count the same store or work order in more than one area.",
                details=[table("Distinct business numbers", [data["distinct"]]), table("Unnumbered records", [data["unnumbered"]])])
        if "comparison" in names:
            p = params_for(filters, "comparison")
            q = p.get("q", "").casefold().strip()
            rows = [r for r in data["rows"] if any(q in str(r[k]).casefold() for k in ("Managed Area","Roll-Up Manager"))]
            order = p.get("order")
            def rank(row):
                scheduled = row.get("PMT Scheduled This Month",0)
                done = row.get("PMT Completed This Month",0)
                if order == "Most active stores":
                    return -row.get("Active Stores",0)
                if order == "Most scheduled":
                    return -scheduled
                if order == "Most unfinished":
                    return done-scheduled
                return (-1 if order != "Lowest completion" else 1)*done/scheduled if scheduled else 2
            rows.sort(key=rank)
            if p.get("columns"):
                columns = p["columns"]
                if not isinstance(columns, list) or not all(isinstance(key, str) for key in columns):
                    raise ValueError("Choose visible area columns.")
                rows = [{key:r[key] for key in columns if key in r and key != "id"} for r in rows]
            result["comparison"] = _result(names["comparison"], rows,
                "Monthly PMT completion uses completed stops divided by scheduled stops.")
    if "trend" in names:
        p = params_for(filters, "trend")
        scope = filtered_request(request, {"reporting_manager":manager} if manager else {})
        permitted, root = react_api.managed_register_scope(scope,actor,accounts)
        data = react_management.managed_pmt_trend(engine, permitted, root, p.get("month"))
        if data["unavailable"]:
            raise ValueError("A managed area is unavailable. Refresh before exporting.")
        result["trend"] = _result(names["trend"], data["trend"],
            "Distinct scheduled store numbers by month across current schedules.", data["month"])
    if "equipment" in names:
        p = params_for(filters, "equipment")
        data = react_management.managed_equipment(engine, accounts, actor["id"], QueryParams({**p,"manager":manager or ""}))
        if not data.get("totals"):
            raise ValueError("Choose an available managed equipment period.")
        level = p.get("level","director")
        if level not in data["rankings"]:
            raise ValueError("Choose an equipment ranking.")
        q = p.get("q","").casefold().strip()
        rows = [r for r in data["rankings"][level] if q in r["label"].casefold()]
        order = p.get("order", "Most outstanding")
        if order == "Most outstanding":
            rows.sort(key=lambda r: (-r["outstanding"],r["label"].casefold()))
        elif order == "Most work orders":
            rows.sort(key=lambda r: -r["total"])
        else:
            rows.sort(key=lambda r: (r["completion"] is None,
                     (-1 if order=="Highest completion" else 1)*(r["completion"] or 0)))
        warning = f'{data["conflicts"]} conflicts excluded. {len(data["missing"])} areas lack this snapshot.'
        result["equipment"] = _result(names["equipment"], rows,
            "Deduplicated work orders, closed complete divided by eligible orders. Search applies to rankings only.",
            data["period"], warning, [table("Scope totals", [data["totals"]]), table("Source snapshots",data["sources"])])
    return result


def _maps(session, filters, names):
    result = {}
    layer = filters.get("service", "pmt")
    if layer not in react_territories.LAYERS:
        raise ValueError("Choose an assignment layer.")
    if "audit" in names:
        p = params_for(filters,"audit")
        data = react_territories.map_audit(session,p.get("q",""),None)
        result["audit"] = _result(names["audit"],data["rows"],"Recorded map changes only.",expected=data["total"])
    if names.keys() & {"consolidated","detailed"}:
        history = react_territories.history(session,options_only=True)
        p = params_for(filters,"consolidated") or params_for(filters,"detailed")
        for name in ("consolidated","detailed"):
            if name in names:
                params = {"start":str(history["start"]), "end":str(history["end"]), **p,"report":name}
                rows = react_territories.history_report(session,params,full=True)
                result[name] = _result(names[name],rows,"Recorded PMT assignment changes.",
                                       params["start"]+" through "+params["end"])
    if "overview" in names:
        category = filters.get("category", "all")
        if category not in ("all", "outside", "missing"):
            raise ValueError("Choose a store population.")
        data = react_workflows.map_overview(session, category, filters.get("q",""), None)
        rows = data.pop("rows")
        result["overview"] = _result(names["overview"], rows, "All matching active stores. Totals cover all active stores.",
            expected=data["total"], details=[table("Workspace coverage",[data])])
    if "mapped" in names:
        from src.react_store_types import TYPES
        required = filters.get("requiredTypes", [])
        if not isinstance(required, list) or any(item not in TYPES for item in required):
            raise ValueError("Choose valid store types.")
        q = filters.get("q","").strip().casefold()
        employee = filters.get("employee")
        rows = []
        for row in react_workflows.map_overlays(session)["stores"]:
            if not all(item in row["store_types"] for item in required):
                continue
            row["store_types"] = ", ".join(row["store_types"])
            identifier = row["bet_team_id" if layer=="bet" else layer+"_id"]
            owner = (("team:" if layer=="bet" else "")+str(identifier)) if identifier is not None else ""
            unassigned = row["eligible"] and not owner
            if q:
                include = any(q in str(row[k] or "").casefold()
                              for k in ("store_number","store_name","address","city","state","zip"))
            elif employee == "unassigned":
                include = unassigned
            elif employee:
                include = owner==employee or filters.get("includeUnassigned") and unassigned
            else:
                include = not filters.get("hideUnassigned") or not unassigned
            if include:
                rows.append({k:v for k,v in row.items() if not k.endswith("_id") and k not in ("updated_at","id")})
        result["mapped"] = _result(names["mapped"], rows, "Mapped stores only. Store search overrides assignment selection.")
    for key, scope in (("layer","all"),("unassigned","unassigned")):
        if key in names:
            frame = react_territories.assignment_frame(session,layer,scope,None)
            result[key] = _result(names[key],react_workflows.json_records(frame),"Current service assignments, including stores without coordinates.")
    if names.keys() & {"summary","coverage","missing","locations"}:
        data = react_territories.assignment_summary(session, layer)
        if "summary" in names:
            row = {k:v for k,v in data.items() if k not in ("coverage","locations","largest","smallest")}
            for key in ("largest","smallest"):
                row[key+"_owner"],row[key+"_stores"] = data.get(key) or (None,None)
            result["summary"] = _result(names["summary"],[row],"BET uses field-service stores. PMT and Calibration include all active stores.")
        if "coverage" in names:
            q = params_for(filters,"coverage").get("q","").casefold().strip()
            rows = [r for r in data["coverage"] if q in r["Assigned To"].casefold()]
            result["coverage"] = _result(names["coverage"],rows,"Estimated area from mapped stores. Drive time risk reflects territory spread.")
        if "missing" in names:
            rows = [r for n in range(0, data["missing"], 25)
                    for r in react_territories.missing_locations(session,layer,n//25+1)]
            result["missing"] = _result(names["missing"],rows,"Active stores missing one or both coordinates.",expected=data["missing"])
        if "locations" in names:
            rows = [dict(technician=r["technician"], assigned_stores=r["assigned_stores"],
                         missing_address=not r.get("home_address"),
                         missing_coordinates=r.get("home_latitude") is None or r.get("home_longitude") is None)
                    for r in data.get("locations",[])]
            result["locations"] = _result(names["locations"],rows,"Private home addresses and coordinates excluded.")
    return result


def _forecast(request, filters, names):
    params = {k:v for k,v in filters.items() if k not in {"views", "format", "view"}}
    if "alerts" in names:
        params["view"] = "alerts"
    data = json.loads(react_api.weather_forecast(filtered_request(request,params)).body)
    if data.get("unavailable") or data.get("errors") or data.get("failures"):
        raise ValueError("Forecast coverage failed for one or more areas. Refresh or narrow the selection.")
    rows = data["rows"]
    risk = data.get("risk",{})
    result = {}
    for key,title in names.items():
        if key == "risk":
            values = [{"Measure": label, **risk[k]} for k,label in (("worst","Highest risk area"),
                ("upcoming","Next high-risk day"), ("first","First high-risk day")) if risk.get(k)]
        elif key == "daily":
            values = sorted((rows[i] for i in risk.get("daily",[])),key=lambda r:r["Date"])
        elif key == "hourly":
            values = data["hourly"]
            if not values:
                raise ValueError("Check a single city with hourly forecast data.")
        else:
            values = rows
        warning = ""
        if key=="alerts" and data["covered"]<data["teams"]:
            warning = f'Forecasts available for {data["covered"]} of {data["teams"]} teams.'
        item = _result(title,values,"Open-Meteo, °F, wind in mph, precipitation in inches. Hourly times are Eastern.",
                       risk.get("today"),warning)
        for field in ("Date","Rain Chance %"):
            if field in item["formats"]:
                item["formats"][field] = "date" if field == "Date" else "number"
        result[key] = item
    return result


def _dashboard_lists(session, names, filters):
    result = {}
    today = date.today()
    query = react_reports.workspace_query(session)
    for provider, keys in (
        (dashboard_details.dashboard_health, ("weekend","duplicates","inactive","coordinates","unassigned","balance")),
        (dashboard_details.dashboard_today, ("stops","week","deferred_week","off")),
        (dashboard_details.dashboard_followups, ("open","overdue","reschedule")),
        (dashboard_details.dashboard_progress, ("deferred","progress")),
    ):
        if not names.keys() & set(keys):
            continue
        options = {"limit":None} if provider in (dashboard_details.dashboard_followups,dashboard_details.dashboard_progress) else {}
        for key, frame in zip(keys,provider(query,today,**options)):
            if key not in names:
                continue
            p = params_for(filters,key)
            frame = frame.drop(columns=["id"],errors="ignore")
            if key=="progress" and p.get("status") and len(frame):
                frame = frame[frame["status"].fillna("Unspecified")==p["status"]]
            if p.get("q") and len(frame):
                frame = frame[frame.astype(str).apply(lambda col: col.str.contains(p["q"],case=False,regex=False)).any(axis=1)]
            if p.get("sort"):
                if p["sort"] not in frame.columns:
                    raise ValueError("Choose an available dashboard field.")
                frame = frame.sort_values(p["sort"],ascending=p.get("direction")!="desc",kind="stable")
            result[key] = _result(names[key],react_workflows.json_records(frame),"All matching dashboard records.",expected=len(frame))
    for key in ("scheduled_today","completed_week","needs_rescheduled","active_off_today","open_followups",
                "deferred_available","active_runs","pmts_missing_home","pmt_stores_missing_coordinates",
                "unscheduled_pmt_stores"):
        if key in names:
            data = dashboard_details.dashboard_card_rows(session,key,today,params_for(filters,key).get("q",""),None)
            result[key] = _result(names[key],data["rows"],"Records supporting the selected dashboard count.",expected=data["total"])
    return result


def _dashboard(session, slug, filters, names, request, choices):
    from src import react_carryover, react_bet_services
    result = _dashboard_lists(session, names, filters)
    if names.keys() & {"coverage", "field", "priorities", "followup_status"}:
        data = json.loads(react_api.dashboard(request).body)
        if "followup_status" in names:
            opened = data["open_followups"]
            overdue = min(opened, data["overdue_followups"])
            result["followup_status"] = _result(names["followup_status"],
                [{"open":opened,"overdue":overdue,"other":opened-overdue,"overdue_share":overdue/opened if opened else None}],
                "Overdue share of all open follow-ups.")
        if "priorities" in names:
            rows = [{"priority":key.replace("_"," "), "count":data[key]} for key in
                    ("needs_rescheduled","deferred_available") if key in data]
            result["priorities"] = _result(names["priorities"],rows,"Current schedule and deferred work counts.")
        if "coverage" in names:
            rows = data["coverage"]
            if not choices[hybrid_modules.ATTENDANCE]:
                for row in rows:
                    row.pop("off",None)
            result["coverage"] = _result(names["coverage"], rows, "Active stores by service. BET counts field-service stores only.")
        if "field" in names:
            group = data["activity"]
            rows = [dict(service=name,dates=service["dates"],**service["statuses"]) for name,service in group["services"].items()]
            result["field"] = _result(names["field"], rows, "Published workdays or Monday to Friday.",
                                     group["start"]+" through "+group["end"],details=[table("Weekly counts",[group["counts"]])])
    if "bet" in names:
        p = params_for(filters,"bet")
        data = react_bet_services.dashboard(session,p)
        result["bet"] = _result(names["bet"], data["teams"], "Team progress in the current service cycle.",
            f'{data["start"]} to {data["end"]}', details=[table("Recorded completions",data["credit"]),
                                                       table("Service cycle totals",[data["totals"]])])
    if "alerts" in names:
        result.update(_forecast(request, params_for(filters,"alerts"), {"alerts":names["alerts"]}))
    if "carryover" in names:
        data = react_carryover.dashboard(session)
        if not data["available"]:
            raise ValueError("Prior-cycle carryover is unavailable.")
        result["carryover"] = _result(names["carryover"],data["summary"],"Prior cancelled work by current assignment.",
                                     details=[table("Carryover totals",[data["totals"]])])
    if names.keys() & {"readiness","weekly"}:
        data = react_workflows.dashboard_readiness(session,pmt="readiness" in names,
            carryover=choices[hybrid_modules.CARRYOVER],reports="weekly" in names)
        if "readiness" in names:
            result["readiness"] = _result(names["readiness"],[data["readiness"]],"Assignment and route checks across all months.")
        if "weekly" in names:
            weekly = data.get("weekly") or {}
            rows = weekly.pop("technicians",[])
            if weekly.get("completion") is not None:
                weekly["completion"] /= 100
            result["weekly"] = _result(names["weekly"],rows,"Latest weekly PM upload.",weekly.get("week"),
                                       details=[table("Weekly totals",[weekly])] if weekly else [])
    if "travel" in names:
        p = params_for(filters,"travel")
        month = date.fromisoformat((p.get("month") or date.today().strftime("%Y-%m"))+"-01")
        data = react_workflows.recorded_travel(session,slug,month)
        q = p.get("q","").strip().casefold()
        rows = [r for r in data["technicians"] if q in (r["technician"] or "Unassigned").casefold()]
        result["travel"] = _result(names["travel"],rows,"Work start month. Travel and work in minutes. Share in percent.",
                                   data["month"],details=[table("Team totals",[data["total"]])])
    if "stop_detail" in names:
        p = params_for(filters,"stop_detail") or params_for(filters,"pmt")
        scope = p.get("scope","current")
        if scope not in ("current","original"):
            raise ValueError("Choose a PMT schedule scope.")
        period = p.get("month") or date.today().strftime("%Y-%m")
        data = react_workflows.pmt_dashboard_stops(session,date.fromisoformat(period+"-01"),scope,
            p.get("employee",""),p.get("stops","scheduled"),p.get("q",""),None)
        result["stop_detail"] = _result(names["stop_detail"],data["rows"],
            "Filtered PMT stops by schedule month.",period,expected=data["total"])
    if names.keys() & {"pmt","trend"}:
        p = params_for(filters,"pmt") or params_for(filters,"trend")
        scope = p.get("scope","current")
        if scope not in ("current","original"):
            raise ValueError("Choose a PMT schedule scope.")
        period = p.get("month") or date.today().strftime("%Y-%m")
        data = react_workflows.pmt_dashboard_summary(session,date.fromisoformat(period+"-01"),scope,
                                                       carryover=choices[hybrid_modules.CARRYOVER])
        def score(row):
            target = {"Monthly goal attainment":"profile_target","Published goal attainment":"published_target"}.get(p.get("order"))
            if target:
                return -row["completed_stores"]/row[target] if row.get(target) else 1
            rate = row["completed"]/row["scheduled"] if row["scheduled"] else -1
            return {"Highest workload": -row["scheduled"], "Most remaining":row["completed"]-row["scheduled"],
                    "Most active stops":-row["active"],"Lowest completion":rate}.get(p.get("order"), -rate)
        for key, source in (("pmt","technicians"),("trend","trend")):
            if key in names:
                rows = [r for r in data[source] if not p.get("employee") or str(r["employee_id"])==p["employee"]]
                if key=="pmt":
                    rows.sort(key=score)
                result[key] = _result(names[key],rows,"Completed PMT stops by scheduled month.",period)
    keys = names.keys() & {"equipment","dispatch","categories","workload"}
    if keys:
        p = params_for(filters,"equipment") or params_for(filters,next(iter(keys)))
        snapshot = next((s for s in react_workflows.reporting_snapshots(session)
                         if not p.get("snapshot") or str(s["id"])==str(p["snapshot"])),None)
        if not snapshot and p.get("snapshot"):
            raise ValueError("Choose an available snapshot.")
        values = {}
        if snapshot:
            scope = {k:p[k] for k in react_workflows.ORG_FILTERS if p.get(k)}
            data = react_workflows.dashboard_equipment(session,snapshot,scope,True)
            values = {"equipment":[data["totals"]], "dispatch":data["released"],
                      "categories":data["rankings"]["equipment"],
                      "workload":data["rankings"][p.get("level","technician")]}
        for key in keys:
            result[key] = _result(names[key], values.get(key,[]), "Completion uses eligible orders. Months use dispatch dates.",
                f'Snapshot #{snapshot["id"]} · {snapshot["date"]}' if snapshot else "No reporting snapshot")
    return result


def collect(session, actor, slug, filters, ids, audience, choices, request):
    group = ids[0].split(".")[0]
    if audience != "internal" or not all(choices.get(k) for k in required_modules(ids)):
        raise react_api.ApiError(403, "Report access unavailable.")
    names = {key.split(".")[1]:CATALOG[group]["sections"][key.split(".")[1]][0] for key in ids}
    if group == "maps":
        values = _maps(session,filters,names)
    elif group == "weather":
        values = _forecast(request,filters,names)
    elif group == "dashboard":
        values = _dashboard(session,slug,filters,names,request,choices)
    else:
        try:
            values = _managed(group,session,actor,filters,names,request,choices)
        except PermissionError as exc:
            raise react_api.ApiError(403, "Management scope unavailable.") from exc
    return {group+"."+name:item for name,item in values.items()}
