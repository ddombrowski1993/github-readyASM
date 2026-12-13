"""React adapter for workspace-scoped BET service completion."""
import json
from datetime import date

from src.bet_services import (
    SERVICES, ServiceActor, completion_report, daily_productivity, read_bet_service_data,
    save_bet_service_completion, service_status_rows, service_totals, team_progress,
    void_bet_service_completion, working_today, reporting_range,
)
from src.bet_service_reporting import STATUS_FILTERS, filter_status, history_table, status_table
from src.bet_service_map import assignment_status_color, build_service_map, completion_halo_color
from src.maps import map_html
from src.react_workflows import json_records

PERIODS = ("Today", "This Week", "This Month", "Current BET Cycle", "Custom Date Range")


def service_map(session, year, query, params):
    mode = params.get("mode", "Overall Completion")
    status = params.get("status", "All")
    if mode not in ("Overall Completion", *SERVICES.values()) or status not in STATUS_FILTERS:
        raise ValueError("Choose valid completion map filters.")
    data = read_bet_service_data(session, year)
    rows = [row for row in service_status_rows(data) if row["bet_assigned"] and row["field_service"]]
    owner, technician = params.get("owner", ""), params.get("technician", "")
    filtered = filter_status([row for row in rows if (not owner or row["owner_key"] == owner)
                              and (not technician or row["technician_key"] == technician)
                              and query.casefold() in str(row["store_number"]).casefold()], status)
    for row in filtered:
        state = (
            "current_area" if row["bet_team_id"] and row["owner_key"] == owner
            else "other_same_group" if row["bet_team_id"] else "unassigned"
        )
        row["assignment_color"] = assignment_status_color(state)
        row["completion_color"] = completion_halo_color(row, mode)
    areas = []
    for area in data["areas"]:
        try:
            geometry = json.loads(area["geometry_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(geometry, dict) and geometry.get("type") in {"Polygon", "MultiPolygon"} and geometry.get("coordinates"):
            areas.append({"area_name": area["area_name"], "color": area["color"],
                          "geometry": {"type": geometry["type"], "coordinates": geometry["coordinates"]}})
    if params.get("format") == "html":
        chosen_team = next((row["bet_team_id"] for row in filtered if row["owner_key"] == owner), None)
        overlays = [{**area, "geometry_json": json.dumps(area["geometry"])} for area in areas]
        rendered = build_service_map(filtered, overlays, mode, chosen_team)
        if rendered is None:
            raise ValueError("No stores with coordinates match these filters.")
        return map_html(rendered)
    return {
        "stores": filtered, "areas": areas, "statuses": STATUS_FILTERS,
        "modes": ["Overall Completion", *SERVICES.values()],
        "owners": {row["owner_key"]: row["owner_label"] for row in rows},
        "technicians": {row["technician_key"]: row["technician_label"] for row in rows},
    }


def overview_stores(session, year, params):
    status = params.get("status", "All")
    group = params.get("group", "teams")
    if status not in STATUS_FILTERS or group not in {"teams", "technicians"}:
        raise ValueError("Choose a valid group and completion status.")
    field = "owner_key" if group == "teams" else "technician_key"
    owner = params.get("owner")
    rows = [row for row in service_status_rows(read_bet_service_data(session, year))
            if row["bet_assigned"] and row["field_service"] and row[field] == owner]
    return {"stores": json_records(status_table(filter_status(rows, status))), "statuses": STATUS_FILTERS}


def history(session, year, query, params):
    status = params.get("status", "All")
    period = params.get("period", "Current BET Cycle")
    service, historical_service = params.get("service", ""), params.get("historical_service", "")
    if status not in STATUS_FILTERS or period not in PERIODS or any(key and key not in SERVICES for key in (service, historical_service)):
        raise ValueError("Choose valid service, date range, and completion filters.")
    today = working_today()
    custom = None
    if period == "Custom Date Range":
        custom = (date.fromisoformat(params.get("start", "")), date.fromisoformat(params.get("end", "")))
        if custom[1] < custom[0]:
            raise ValueError("The end date must be on or after the start date.")
    start, end = reporting_range(period, today, year, custom)
    data = read_bet_service_data(session, year)
    stores = service_status_rows(data)
    owner, technician, credit = (params.get(key, "") for key in ("owner", "technician", "credit"))
    selected = filter_status([row for row in stores if
        (not owner or row["owner_key"] == owner) and (not technician or row["technician_key"] == technician)
        and (not service or row[service + "_applicable"] or row[service + "_complete"])
        and query.casefold() in str(row["store_number"]).casefold()], status)
    owned = {row["id"] for row in stores if row["owner_key"] == owner}
    records = completion_report(data, start, end, params.get("voided") != "false")
    credits = sorted({row["bet_employee_name"] or row["bet_team_name"] or "Unassigned" for row in records})
    records = [row for row in records if (not owner or row["store_id"] in owned)
               and (not credit or (row["bet_employee_name"] or row["bet_team_name"] or "Unassigned") == credit)
               and (not historical_service or row["service_type"] == historical_service)
               and query.casefold() in row["store_number"].casefold()]
    current, audit = status_table(selected), history_table(records)
    kind = params.get("format")
    if kind:
        frame = current if kind == "status" else audit
        frame = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
        return frame.to_csv(index=False).encode("utf-8")
    return {
        "current": json_records(current), "audit": json_records(audit), "productivity": daily_productivity(records),
        "owners": {row["owner_key"]: row["owner_label"] for row in stores},
        "technicians": {row["technician_key"]: row["technician_label"] for row in stores},
        "credits": credits, "statuses": STATUS_FILTERS, "periods": PERIODS,
    }


def service_year(value):
    try:
        year = int(value)
    except (ValueError, TypeError):
        raise ValueError("Choose a service year between 2000 and 2200.") from None
    if not 2000 <= year <= 2200:
        raise ValueError("Choose a service year between 2000 and 2200.")
    return year


def actor_for(user):
    name = " ".join(part for part in (user["first_name"], user["last_name"]) if part).strip()
    return ServiceActor(user["id"], name or user["username"], user["account_role"])


def dashboard(session, params):
    today = working_today()
    period = params.get("period", "Today")
    if period not in PERIODS:
        raise ValueError("Choose a BET report period.")
    custom = None
    if period == "Custom Date Range":
        try:
            custom = date.fromisoformat(params.get("start", "")), date.fromisoformat(params.get("end", ""))
        except ValueError:
            raise ValueError("Choose valid BET report dates.") from None
        if custom[0] > custom[1]:
            raise ValueError("The end date must be on or after the start date.")
    start, end = reporting_range(period, today, today.year, custom)
    data = read_bet_service_data(session, today.year)
    assigned = [row for row in service_status_rows(data) if row["bet_assigned"] and row["field_service"]]
    records = completion_report(data, start, end)
    return {"year": today.year, "today": today, "periods": PERIODS, "start": start, "end": end,
            "totals": service_totals(assigned), "teams": team_progress(assigned),
            "services": len(records), "stores": len({row["store_id"] for row in records}),
            "credit": daily_productivity(records)}


def tracker(session, year, actor, *, territories=False):
    data = read_bet_service_data(session, year)
    rows = service_status_rows(data)
    assigned = [row for row in rows if row["bet_assigned"] and row["field_service"]]
    today = working_today()
    can_override = actor.role in {"Admin", "Manager"}
    corrections = [{"id": row["id"], "store_id": row["store_id"], "type": row["service_type"], "date": row["completed_date"]}
                   for row in data["completions"] if row["active"] and (can_override or row["entered_by_user_id"] == actor.user_id)]
    roles = {"brand", "brand enhancement", "bet", "afm", "brand technician", "brand enhancement technician"}
    common = {
        "year": year, "today": today, "services": SERVICES, "stores": rows,
        "corrections": corrections, "can_override": can_override,
        "credit_technicians": [row for row in data["employees"] if row["active"]
                               and str(row["role"] or "").strip().lower() in roles] if can_override else [],
        "credit_teams": [row for row in data["teams"] if row["active"] and row["type"] == "Brand Enhancement"] if can_override else [],
    }
    if territories:
        fields = {"id", "store_number", "owner_label", "bet_assigned", "total_services_completed", "remaining_services"}
        fields.update(service + suffix for service in SERVICES for suffix in ("_date","_applicable","_complete","_credited_to"))
        modes = ["Overall Completion", *SERVICES.values()]
        common["stores"] = [{**{key: row[key] for key in fields},
                             "rings": {mode: completion_halo_color(row, mode) for mode in modes}} for row in rows]
        return common
    return {**common,
            "totals": service_totals(assigned), "teams": team_progress(assigned), "technicians": team_progress(assigned, by="technician"),
            "today_credit": daily_productivity(completion_report(data, today, today)),
            "annual_credit": daily_productivity([row for row in data["completions"] if row["active"]])}


def write_completion(session, actor, payload):
    if "completion_id" in payload:
        identifier, reason = payload.get("completion_id"), payload.get("reason")
        if type(identifier) is not int or not isinstance(reason, str) or len(reason) > 1000:
            raise ValueError("Select a completion and enter a correction reason.")
        return {"voided": void_bet_service_completion(
            session, completion_id=identifier, actor=actor, reason=reason, confirmed=payload.get("confirmed") is True,
        )}
    store, services = payload.get("store_id"), payload.get("services")
    date_string = payload.get("date")
    fields = {key: payload.get(key, "") for key in ("work_order_number", "notes", "override_reason")}
    if (type(store) is not int or type(payload.get("year")) is not int or not isinstance(services, list)
            or any(not isinstance(value, str) for value in services) or not isinstance(date_string, str)):
        raise ValueError("Choose a store, service year, services and completion date.")
    if any(not isinstance(value, str) or len(value) > (120 if key == "work_order_number" else 3000)
           for key, value in fields.items()):
        raise ValueError("Check the work order number, notes and override reason lengths.")
    credit = None
    source = "Map entry" if payload.get("source") == "map" else "Store search"
    if payload.get("override") is True:
        data = read_bet_service_data(session, service_year(payload["year"]))
        current = next((row for row in data["stores"] if row["id"] == store), {})
        credit = tuple(payload.get(key) or current.get("bet_" + key) for key in ("employee_id", "team_id"))
        if any(value is not None and type(value) is not int for value in credit):
            raise ValueError("Choose a valid technician or team.")
    return {"created": save_bet_service_completion(
        session, store_id=store, service_year=payload["year"], services=services, completed_date=date.fromisoformat(date_string),
        actor=actor, credit_override=credit, source=source, **fields,
    )}
