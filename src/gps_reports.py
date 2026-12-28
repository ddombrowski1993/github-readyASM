"""One authorized GPS dataset for screen pages, drill-downs and downloads."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.auth import accessible_accounts, _safe_identifier

from src import gps_context as context, gps_metrics as metrics, gps_storage as db, hybrid_modules
from src.gps_api import STATUSES, DUTIES
from src.gps_import import CATEGORIES, digest, norm, store_key
from src.react_attendance import date_input
from src.react_api import ApiError

TITLES = {
    "gps.overview": "GPS Overview Summary",
    "gps.daily_activity": "Daily Activity",
    "gps.start_finish": "Daily Start and Finish Times",
    "gps.travel_store_time": "Travel, Store Time and Idle Analysis",
    "gps.store_summary": "Store Visit Summary",
    "gps.visit_details": "Individual Store Visits",
    "gps.repeat_visits": "Repeat Store Visits",
    "gps.concentration": "Main-Store Concentration and Store Changes",
    "gps.short_visits": "Short Store Visits",
    "gps.other_assignments": "Store Assignment Relationships",
    "gps.other_stops": "Other Stops",
    "gps.supply_stops": "Warehouse and Parts Supplier Activity",
    "gps.mileage": "Mileage and Route Analysis",
    "gps.schedule_comparison": "Published Schedule Comparison",
    "gps.missing_dates": "Missing GPS Dates",
    "gps.review_flags": "Review Flags and Exceptions",
    "gps.management_notes": "Management Notes",
    "gps.history": "Historical Trends and Period Comparison",
    "gps.coverage": "Data Coverage and Measurement Limitations",
}
EXTRAS = {
    "timeline": "Activity timeline",
    "by_subject": "Daily activity by subject",
    "included_days": "Days included in driving share",
    "omitted_days": "Days omitted from driving share",
    "weekly": "Weekly comparison",
    "comparison": "Technician and vehicle comparison",
    "periods": "Selected periods",
    "calendar": "Calendar coverage",
}
SUPPORT = {
    "gps.daily_activity": ["timeline", "by_subject"],
    "gps.travel_store_time": ["included_days", "omitted_days"],
    "gps.history": ["weekly", "periods"],
    "gps.overview": ["comparison"],
    "gps.coverage": ["calendar"],
}
PRIVATE = {
    "note",
    "reviewer",
    "updated_at",
    "review",
    "explanation",
    "reported_hours",
    "difference_hours",
    "hours_source",
}
DAY = timedelta(days=1)


def management(actor):
    return actor["account_role"] in ("Admin", "Manager")


def latest(session, kind, actor=None):
    return next((r for r in reversed(db.records(session, kind)) if actor is None or r["actor"] == actor), {})


def availability(batches):
    profiles = {}
    for batch in batches:
        if batch["removed"]:
            continue
        profile = batch["profile"]
        group = profiles.setdefault(
            batch["profile_id"],
            dict(
                timezone=profile.get("timezone") or "UTC",
                distance=profile["distance"],
                proximity_meters=profile.get("proximity_meters"),
                dates=set(),
                vehicles=set(),
                windows=[],
                imports=[],
                vehicle_dates={},
            ),
        )
        group["imports"].append(batch["id"])
        group["vehicles"].update(batch["vehicles"])
        group["vehicles"].update(v.strip() for v in profile["vehicles"].split(",") if v.strip())
        for vehicle, dates in batch.get("vehicle_dates", {}).items():
            group["vehicle_dates"].setdefault(vehicle, set()).update(dates)
        group["dates"].update(batch["dates"])
        if profile["from"] and profile["to"]:
            group["windows"].append(
                {k: profile[k] for k in ("from", "to", "weekdays", "hours", "coverage", "vehicles")}
            )
    for group in profiles.values():
        group["vehicle_dates"] = {k: sorted(v) for k, v in group["vehicle_dates"].items()}
        group["dates"] = sorted(group["dates"])
        group["vehicles"] = sorted(group["vehicles"])
    return profiles


def options(session, actor, enabled):
    people, teams, stores = context.directory(session)
    imports = db.imports(session)
    manager = management(actor)
    return dict(
        ready=True,
        management=manager,
        radius=db.match_radius(session),
        located=sum(s.latitude is not None and s.longitude is not None for s in stores.values()),
        missing_addresses=sum(not (s.address or "").strip() and s.latitude is not None and s.longitude is not None
                              for s in stores.values()),
        profiles=availability(imports),
        employees=[{k: v for k, v in row.items() if k != "hire"} for row in people.values()],
        teams=teams,
        stores={k: r.store_number for k, r in stores.items()},
        schedules=context.schedules(session, enabled),
        categories=CATEGORIES,
        rules=metrics.RULES,
        personal=latest(session, "personal", actor["id"]).get("data"),
        shared=latest(session, "shared").get("data"),
        statuses=STATUSES,
        duties=DUTIES,
        titles={k: v for k, v in TITLES.items() if manager or k != "gps.management_notes"},
        definitions=metrics.DEFINITIONS,
        extras=EXTRAS,
        support=SUPPORT,
        imports=imports if manager else [],
        retention=latest(session, "retention").get("data") if manager else None,
        mappings=db.records(session, "mapping") if manager else [],
    )


def calendar(profile, start, end, vehicle):
    observed = set(profile["vehicle_dates"].get(vehicle, []) if vehicle else profile["dates"])
    fleet = {norm(vehicle)} if vehicle else {norm(v) for v in profile["vehicles"]}
    relevant = [w for w in profile["windows"] if not vehicle or not w["vehicles"]
                or norm(vehicle) in {norm(v) for v in w["vehicles"].split(",")}]
    for offset in range((end - start).days + 1):
        day = start + offset * DAY
        key = str(day)
        windows = [w for w in relevant if w["from"] <= key <= w["to"]]
        complete = bool(fleet) and fleet <= context.covered_vehicles(windows, day)
        state = (
            "Declared coverage"
            if complete
            else "Partial or uncertain" if windows or key in observed else "Outside coverage"
        )
        yield dict(date=key, coverage=state, activity=key in observed)


def _select(filters, name, choices):
    key = filters.get(name)
    if not key:
        return None
    if not str(key).isdigit() or int(key) not in choices:
        raise ValueError("Choose an available " + name.replace("_id", "") + ".")
    return int(key)


EVIDENCE_FILTERS = {
    "unmatched": "No qualifying evidence",
    "missing": "Evidence coverage insufficient",
    "matched": "Qualifying evidence",
    "pending": "Pending scheduled work",
}


def _validate(filters):
    allowed = {
        "start",
        "end",
        "employee_id",
        "team_id",
        "service",
        "vehicle",
        "profile",
        "schedule",
        "store",
        "rule",
        "severity",
        "status",
        "exclude_commute",
        "preference",
        "compare_start",
        "compare_end",
        "revision",
        "variant",
        "compare_areas",
        "session_id",
        "event_id",
        "sort",
        "descending",
        "snapshot",
        "focus",
        "assignment",
        "evidence_filter",
        "timeline_kind",
        "location_type",
        "match_quality",
        "duration_band",
        "visit_kind",
    }
    if (
        not isinstance(filters, dict)
        or set(filters) - allowed
        or any(type(v) not in (str, int, bool) or len(str(v)) > 256 for v in filters.values())
    ):
        raise ValueError("Check the GPS filters.")
    if filters.get("location_type") not in (None, "", *CATEGORIES):
        raise ValueError("Choose a location type.")
    if filters.get("match_quality") not in (None, "", "Confirmed", "Inferred", "Ambiguous", "Unmatched"):
        raise ValueError("Choose a match quality.")
    if filters.get("duration_band") not in (None, "", "Under 15", "15 to under 60", "60 or more", "Unknown"):
        raise ValueError("Choose a duration in minutes.")
    if filters.get("visit_kind") not in (None, "", "arrivals", "qualifying", "returns"):
        raise ValueError("Choose a visit type.")
    if filters.get("timeline_kind") not in (None, "", "travel", "stop", "idle"):
        raise ValueError("Choose an activity type.")
    if filters.get("evidence_filter") not in (None, "", *EVIDENCE_FILTERS):
        raise ValueError("Choose a GPS evidence filter.")
    if filters.get("service", "PMT") not in context.SERVICES:
        raise ValueError("Choose a service comparison.")
    if filters.get("preference", "shared") not in ("personal", "shared"):
        raise ValueError("Choose a rule set.")
    start, end = date_input(filters.get("start")), date_input(filters.get("end"))
    if start > end or start.year < 2 or end.year >= 9999:
        raise ValueError("Choose an ordered date range.")
    return start, end


def area_comparison(session, actor, filters, enabled, profile_key):
    if not management(actor) or not enabled.get(hybrid_modules.MANAGER):
        raise ApiError(403, "Manager Tools access is required for comparisons across workspaces.")
    if any(filters.get(k) for k in ("employee_id", "team_id", "vehicle", "schedule", "store")):
        raise ValueError("Clear workspace-specific filters to compare managed areas.")
    users = session.execute(text("""
        select id, username, first_name, last_name, account_slug, manager_user_id, active
        from public.app_users order by id
    """)).mappings().all()
    rows = []
    for account in accessible_accounts(users, actor["id"], actor["account_role"]):
        if not account["active"] or not account["account_slug"]:
            continue
        schema = _safe_identifier("fp_" + account["account_slug"])
        # Each workspace has its own ORM identity map. A savepoint also restores
        # search_path on exit, preserving the request's repeatable-read snapshot.
        with Session(bind=session.connection(), join_transaction_mode="create_savepoint") as area:
            area.execute(text("select set_config('search_path',quote_ident(:schema),true)"), {"schema": schema})
            label = " ".join(filter(None, (account["first_name"], account["last_name"]))) or account["username"]
            record = dict(area=label, workspace=account["id"])
            if not db.ready(area):
                record["coverage"] = "Setup required"
            else:
                profiles = availability(db.imports(area))
                if profile_key not in profiles:
                    record["coverage"] = "No comparable source profile"
                elif not any(
                    r["coverage"] != "Outside coverage"
                    for r in calendar(
                        profiles[profile_key], date_input(filters["start"]), date_input(filters["end"]), None
                    )
                ):
                    record["coverage"] = "No coverage for selected dates"
                else:
                    report = calculate(
                        area,
                        actor,
                        dict(filters, compare_areas=False, profile=profile_key, compare_start="", compare_end=""),
                        enabled,
                    )
                    record.update(report["gps.overview"][0], limitations=report["metadata"]["warning"])
            rows.append(record)
    return rows


def unavailable_activity(row):
    """No event and no confirmed observation window cannot establish a count of zero."""
    for key in (
        "visits", "repeat_visits", "short_visits", "unique_stores", "assigned_visits",
        "other_technician_visits", "scheduled_visits", "outside_schedule", "other_stops",
        "qualifying_visits", "store_changes", "stores_revisited", "assigned_stores",
        "other_technician_stores", "mixed_stores", "supply_stops", "schedule_percent",
        "scheduled_with_evidence", "scheduled_without_evidence",
    ):
        if key in row:
            row[key] = None


def period_coverage(summary, calendar_rows, start, *, individual=False):
    left = (date.fromisoformat(summary["start"]) - start).days
    right = (date.fromisoformat(summary["end"]) - start).days + 1
    window = calendar_rows[left:right]
    outside = sum(d["coverage"] == "Outside coverage" for d in window)
    # A declared vehicle window establishes source coverage. Only an effective
    # assignment establishes coverage for an individual employee.
    if not individual:
        summary["covered_days"] = sum(d["coverage"] == "Declared coverage" for d in window)
    uncertain = max(0, len(window) - outside - summary["covered_days"])
    summary.update(outside_days=outside, uncertain_days=uncertain)
    if outside == len(window):
        summary["coverage"] = "Outside coverage"
    elif outside or uncertain or summary["covered_days"] < len(window):
        summary["coverage"] = "Partial or uncertain"
    else:
        summary["coverage"] = "Declared coverage"
    if not summary["observed_days"] and not summary["covered_days"]:
        unavailable_activity(summary)


def monthly_changes(rows):
    """Compare chronological months before any table sorting or pagination."""
    prior = None
    for row in rows:
        first, last = date.fromisoformat(row["start"]), date.fromisoformat(row["end"])
        row.update(driving_change_pp=None, miles_change=None)
        if row["coverage"] == "Outside coverage":
            row["comparison_note"] = "Coverage gap"
        elif first.day != 1 or last.day != monthrange(last.year, last.month)[1]:
            row["comparison_note"] = "Partial month"
        elif row["coverage"] != "Declared coverage":
            row["comparison_note"] = "Incomplete coverage"
        else:
            share = row["travel_percent"]
            if any(row.get(k) for k in ("omitted_travel_days", "partly_included_days", "overlap_conflict", "incomplete_travel",
                                        "incomplete_store", "incomplete_other", "incomplete_home")):
                share = None
            miles = None if row["incomplete_miles"] else row["miles"]
            if prior is None or first - prior[0] != timedelta(days=1):
                row["comparison_note"] = "No comparable prior month"
            else:
                missing = []
                if share is not None and prior[1] is not None:
                    row["driving_change_pp"] = round(share - prior[1], 2)
                else:
                    missing.append("driving share")
                if miles is not None and prior[2] is not None:
                    row["miles_change"] = round(miles - prior[2], 2)
                else:
                    missing.append("mileage")
                row["comparison_note"] = ("Insufficient measurements for " + " and ".join(missing)
                                          if missing else "Compared with prior month")
            prior = last, share, miles
            continue
        prior = None


DETAIL_FILTERS = ("store", "location_type", "match_quality", "duration_band")
DETAIL_TABLES = ("gps.visit_details", "gps.other_stops", "gps.short_visits", "gps.other_assignments", "timeline")


def matches_store(filters, row):
    if not filters.get("store"):
        return True
    number = store_key(row.get("store_number"))
    return bool(number and number in {store_key(v) for v in str(filters["store"]).split(",")})


def detail_matches(filters, row, minutes):
    if filters.get("store") and (row.get("category") == "home" or not matches_store(filters, row)):
        return False
    if filters.get("location_type") and filters["location_type"] != row.get("category"):
        return False
    if filters.get("match_quality") and filters["match_quality"] != row.get("match"):
        return False
    if filters.get("duration_band"):
        band = "Unknown" if minutes is None else "Under 15" if minutes < 15 else "15 to under 60" if minutes < 60 else "60 or more"
        return filters["duration_band"] == band
    return True


def scope_calendar(rows, days, zone, start, end, all_events, events, subject, filters):
    """Use the same filtered observations and dated ownership in every calendar view."""
    drivers = {}
    other_vehicles = set()
    other_team_vehicles = set()
    selected = norm(filters.get("vehicle"))
    for day, active in metrics.events_by_day(all_events, start, end, zone).items():
        for e in active:
            truck = norm(e["vehicle"])
            drivers.setdefault((str(day), truck), set()).add(e.get("employee_id"))
            if selected and selected != truck and e.get("employee_id"):
                other_vehicles.add((str(day), e["employee_id"]))
            if selected and selected != truck and e.get("team_id"):
                other_team_vehicles.add((str(day), e["team_id"]))
    people = {}
    for person in days:
        key = person["date"]
        if person.get("team_vehicle"):
            truck = norm(person["vehicle"])
            # Confirmed drivers already have their own rows. Keep the truck's
            # coverage for team schedules without creating a second driver.
            users = drivers.get((key, truck), set())
            person["coverage_only"] = bool(users) and None not in users
        elif any(drivers.get((key, norm(v)), set()) - {person["employee_id"]}
                 for v in person["assigned_vehicles"]):
            # A different or unidentified driver used the assigned truck. That
            # evidence cannot establish that the assigned driver was inactive.
            person.update(covered=None, other_driver=True)
        elif (key, person["employee_id"]) in other_vehicles:
            person["limited_vehicle"] = True
        if (key, person["team_id"]) in other_team_vehicles:
            person["limited_team_vehicle"] = True
        people.setdefault(key, []).append(person)
    by_day = metrics.events_by_day(events, start, end, zone)
    observed = {str(d) for d in by_day}
    matching = None
    if any(filters.get(k) for k in (*DETAIL_FILTERS, "timeline_kind")):
        matching = {str(day): sum(
            detail_matches(filters, event, metrics.interval_minutes(event, day, zone))
            for event in active if not filters.get("timeline_kind") or event["kind"] == filters["timeline_kind"]
        ) for day, active in by_day.items()}
    for row in rows:
        key = row["date"]
        row["activity"] = key in observed
        if matching is not None:
            row["matching_intervals"] = matching.get(key, 0)
        if subject and row["coverage"] != "Outside coverage":
            roster = people.get(key)
            complete = roster and all(person["covered"] for person in roster)
            row["coverage"] = "Declared coverage" if complete else "Partial or uncertain"


def scoped_imports(batches, events, days, left, right, vehicle, subject):
    """Keep sources for actual intervals and dated vehicle windows, including empty reports."""
    if not vehicle and not subject:
        return batches
    linked = {batch for event in events
              if left <= event["start"] < right or event["start"] < left < (event["end"] or event["start"])
              for batch in event["batch_ids"]}
    assigned = {}
    if subject:
        for row in days:
            for truck in row.get("assigned_vehicles", [row["vehicle"]]):
                assigned.setdefault(norm(truck), set()).add(row["date"])
    else:
        assigned[norm(vehicle)] = {str(left.date()+DAY*i) for i in range((right.date()-left.date()).days)}

    def applies(window):
        if not window["from"] or not window["to"]:
            return False
        for truck in window["vehicles"].split(","):
            for day in assigned.get(norm(truck), ()):
                if window["from"] <= day <= window["to"] and (
                    not window.get("weekdays") or date.fromisoformat(day).strftime("%A") in window["weekdays"]
                ):
                    return True
        return False

    return [b for b in batches if b["id"] in linked or applies(b["profile"])]


def date_ranges(dates):
    ranges = []
    for value in sorted(set(dates)):
        day = date.fromisoformat(value)
        if ranges and ranges[-1][1] == day - DAY:
            ranges[-1][1] = day
        else:
            ranges.append([day, day])
    return [str(first) if first == last else f"{first} – {last}" for first, last in ranges]


def calculate(session, actor, filters, enabled, *, calendar_only=False):
    if not enabled.get(hybrid_modules.GPS):
        raise ApiError(403, "GPS is currently disabled.")
    if not db.ready(session):
        raise ValueError("GPS setup required.")
    start, end = _validate(filters)
    if calendar_only and (end - start).days >= 31:
        raise ValueError("Choose one calendar month to preview.")
    retained = [r for r in db.imports(session) if not r["removed"]]
    profiles = availability(retained)
    key = filters.get("profile") or (next(iter(profiles)) if len(profiles) == 1 else None)
    if key not in profiles:
        raise ValueError("Select one available GPS source profile.")
    profile = profiles[key]
    vehicle = filters.get("vehicle")
    if vehicle and vehicle not in profile["vehicles"]:
        raise ValueError("Choose a vehicle in this source profile.")
    boundaries = profile["dates"] + [d for w in profile["windows"] for d in (w["from"], w["to"])]
    if not boundaries or (start.year < int(min(boundaries)[:4]) - 1 or end.year > int(max(boundaries)[:4]) + 1):
        raise ValueError("Select a period around the available report dates.")
    calendar_rows = list(calendar(profile, start, end, vehicle))
    if not calendar_only and all(r["coverage"] == "Outside coverage" for r in calendar_rows):
        raise ValueError("No imported activity or declared coverage in this range.")
    batches = [
        r
        for r in retained
        if r["profile_id"] == key
        and (
            any(str(start) <= d <= str(end) for d in r["dates"])
            or (r["profile"]["from"] and r["profile"]["from"] <= str(end) and r["profile"]["to"] >= str(start))
        )
    ]
    settings = (
        latest(session, "personal", actor["id"])
        if filters.get("preference") == "personal"
        else latest(session, "shared")
    )
    rules = settings.get("data", {})
    gap = rules.get("gap", 5)
    people, teams, stores = context.directory(session)
    employee = _select(filters, "employee_id", people)
    team = _select(filters, "team_id", teams)
    service = filters.get("service", "PMT")
    # A confirmed driver can use a vehicle loaned to a different team. Intersect
    # event attribution below, but never import the driver's home-team calendar.
    guest = employee and team and people[employee]["team_id"] != team
    population = {
        k: r for k, r in people.items() if (not employee or k == employee) and (not team or r["team_id"] == team)
    }
    zone = ZoneInfo(profile["timezone"])
    left, right = datetime.combine(start, time.min, zone), datetime.combine(end + DAY, time.min, zone)
    padding = timedelta(minutes=gap + 1)
    all_events = db.events(session, left - padding, right + padding, key)
    events = [
        e
        for e in all_events
        if (not vehicle or vehicle == e["vehicle"])
        and (not employee or employee == e["employee_id"])
        and (not team or team == e["team_id"])
    ]
    for event in events:
        store = stores.get(event.get("store_id"))
        if store and event.get("lat") is None and store.latitude is not None and store.longitude is not None:
            event.update(lat=store.latitude, lon=store.longitude)
            event["warnings"].append("Map uses inventory coordinates")
    mappings = db.records(session, "mapping")
    duties = {(d["employee_id"], d["date"]): d["duty"] for r in db.records(session, "duty") for d in [r["data"]]}
    days = context.work_calendar(
        session,
        enabled,
        start,
        end,
        population,
        [m["data"] for m in mappings],
        batches,
        {k: v for k, v in duties.items() if v != "Clear"},
        vehicle,
        employee=employee,
        team=team,
    )
    scope_calendar(calendar_rows, days, zone, start, end, all_events, events, employee or team, filters)
    if calendar_only:
        return calendar_rows
    schedule = next(
        (
            s
            for s in context.schedules(session, enabled)
            if s["service"] == service and s["id"] == str(filters.get("schedule"))
        ),
        None,
    )
    if filters.get("schedule") and not schedule:
        raise ValueError("This published schedule is unavailable for the selected service.")
    selected = context.schedule_items(session, schedule, people, teams, stores)
    selected = [
        s
        for s in selected
        if (
            not employee
            or s["employee_id"] == employee
            or (s.get("team_id") and s["team_id"] == people[employee]["team_id"])
        )
        and (not team or s.get("team_id") == team or s["employee_id"] in population)
    ]
    status = management(actor)
    notes, hours = [], []
    if status:
        for r in db.records(session, "review"):
            n = r["data"]
            if (
                n["service"] == service
                and str(start) <= n["date"] <= str(end)
                and n.get("profile", key) == key
                and (not employee or n["employee_id"] == employee)
                and (not team or n["employee_id"] in population)
                and (not vehicle or n.get("vehicle") == vehicle)
            ):
                notes.append(dict(n, reviewer=r["actor"], updated_at=r["at"]))
        hours = [r["data"] for r in db.records(session, "hours") if r["data"]["employee_id"] in population]
    batches = scoped_imports(batches, events, days, left, right, vehicle, employee or team)
    coverage = [
        dict(
            scope=f'Import #{b["id"]}',
            imported_at=datetime.fromisoformat(b["at"]).astimezone(zone).isoformat(),
            parser=b["parser"],
            declared_from=b["profile"]["from"] or "Unknown",
            declared_to=b["profile"]["to"] or "Unknown",
            coverage=b["profile"]["coverage"],
            duplicate_rows=b["counts"]["duplicates"],
            linked_events=b["counts"]["linked"],
            source_profile=key,
            unresolved_vehicles=b["counts"]["unresolved_vehicles"],
            timezone=profile["timezone"],
            units=profile["distance"],
            ambiguous_matches=b["counts"].get("ambiguous_matches"),
            mapping_version=mappings[-1]["id"] if mappings else 0,
        )
        for b in batches
    ]
    owners = context.assignments(session, service, people, teams, stores, profile["timezone"])
    results = metrics.analyze(
        events,
        str(start),
        str(end),
        profile["timezone"],
        rules=rules.get("rules", {}),
        gap_minutes=gap,
        days=days,
        schedules=selected,
        assignments=owners,
        notes=notes,
        reported_hours=hours,
        coverage=coverage,
        exclude_commute=filters.get("exclude_commute") is True,
        service=service,
    )
    from src.territory_assignments import employee_role_matches

    def pmt_target(subject):
        role = people.get(subject, {}).get("role")
        return service == "PMT" and bool(role) and employee_role_matches(role, "PMT")

    results["calendar"] = calendar_rows
    selected_pmt = pmt_target(employee)
    daily = {r["date"]: r for r in results["gps.daily_activity"]}
    for row in calendar_rows:
        d = daily[row["date"]]
        row["activity"] = d["observed"]
        if d["observed"] and row["coverage"] == "Outside coverage":
            row["coverage"] = "Partial or uncertain"
        d["coverage"] = row["coverage"]
        d["covered"] = row["coverage"] == "Declared coverage"
        metrics.driving_share(d, rules.get("rules", {}), selected_pmt)
        if not d["observed"] and not d["covered"]:
            unavailable_activity(d)
        if row["coverage"] == "Outside coverage":
            d["state"] = "Outside coverage"
    for name in (
        "gps.missing_dates",
        "by_subject",
        "gps.start_finish",
        "gps.travel_store_time",
        "gps.mileage",
        "gps.concentration",
    ):
        for row in results[name]:
            day = daily[row["date"]]
            row["coverage"] = day["coverage"]
            if name == "gps.travel_store_time":
                row.update({key: day[key] for key in ("included_travel_minutes", "included_measured_minutes",
                            "driving_target", "lower_percent", "upper_percent")})
            if row["coverage"] == "Outside coverage":
                row["state"] = "Outside coverage"
                unavailable_activity(row)
            elif name in {"by_subject", "gps.missing_dates"}:
                row["coverage"] = "Declared coverage" if row["covered"] else "Partial or uncertain"
                if not row["observed"] and not row["covered"]:
                    unavailable_activity(row)
            elif not day["observed"] and not day["covered"]:
                unavailable_activity(row)
    results["gps.review_flags"] = [
        r
        for r in results["gps.review_flags"]
        if daily[r["date"]]["coverage"] != "Outside coverage"
        and all(not filters.get(k) or r[k] == filters[k] for k in ("rule", "status", "severity"))
    ]
    for name in ("gps.history", "gps.overview", "weekly", "comparison"):
        for summary in results[name]:
            period_coverage(summary, calendar_rows, start, individual=name == "comparison")
            subject = summary.get("employee_id") if name == "comparison" else employee
            metrics.driving_share(summary, rules.get("rules", {}), pmt_target(subject))
            date_flags = {
                r["date"]
                for r in results["gps.review_flags"]
                if summary["start"] <= r["date"] <= summary["end"]
                and (
                    name != "comparison"
                    or (
                        r["employee_id"] == summary["employee_id"]
                        and (summary["employee_id"] or r.get("vehicle") == summary["vehicle"])
                    )
                )
            }
            summary["review_days"] = len(date_flags)
    # A one-month query can reuse the overview row in several tables.
    results["gps.history"] = [dict(row) for row in results["gps.history"]]
    monthly_changes(results["gps.history"])
    overall = results["gps.overview"][0]
    results["gps.coverage"][0].update(
        {k: overall[k] for k in ("covered_days", "uncertain_days", "outside_days", "coverage")}
    )
    unknown = [r["date"] for r in results["timeline"] if r["minutes"] is None]
    last_import = max((datetime.fromisoformat(b["at"]) for b in batches), default=None)
    facts = dict(last_import=last_import.astimezone(zone).isoformat() if last_import else None,
                 unknown_intervals=len(unknown))
    results["gps.coverage"][0].update(facts)
    results["coverage_detail"] = dict(
        **facts, unknown_dates=date_ranges(unknown), observed_days=overall["observed_days"],
        outside_days=overall["outside_days"], uncertain_days=overall["uncertain_days"],
        gaps=date_ranges(r["date"] for r in calendar_rows if r["coverage"] == "Outside coverage"),
        uncertain=date_ranges(r["date"] for r in calendar_rows if r["coverage"] == "Partial or uncertain"),
    )
    results["areas"] = (
        area_comparison(session, actor, filters, enabled, key) if filters.get("compare_areas") is True else []
    )
    results["periods"] = []
    if filters.get("compare_start") or filters.get("compare_end"):
        previous = calculate(
            session,
            actor,
            dict(
                filters,
                start=filters["compare_start"],
                end=filters["compare_end"],
                compare_start="",
                compare_end="",
            ),
            enabled,
        )
        results["periods"] = [*results["gps.overview"], *previous["gps.overview"]]
    missing, uncertain = overall["outside_days"], overall["uncertain_days"]
    suppression = batches[0]["profile"].get("suppression") if batches else None
    warning = (
        f"{missing} dates outside coverage · {uncertain} partial or uncertain. "
        f'Short-stop suppression {suppression or "unknown"}. '
        "Idle may overlap travel or stops. Vehicle evidence cannot establish work hours or service completion. "
        "Expected days use saved workdays or the dashboard weekday default. Team membership uses current records unless mapped."
    )
    if guest:
        warning += " Driver outside the current team roster. Only activity attributed to both selections is shown. Team vehicle coverage cannot establish individual coverage."
    if profile["distance"] == "unknown":
        warning += " Distance units unknown. Mileage unavailable."
    if not all(b["profile"]["from"] and b["profile"]["to"] for b in batches):
        warning += " Some report windows are unknown. Only recorded dates establish activity."
    if filters.get("compare_areas"):
        warning += " Each workspace uses its own rules. Check the rule versions before comparing."
    if not schedule:
        warning += " Select a published schedule for comparison."
    if not any(r["observed"] for r in daily.values()):
        warning += " No recorded activity for the selected filters."
    if "qualifying" not in rules.get("rules", {}):
        warning += " Visit qualification is disabled."
    radius = db.match_radius(session)
    if radius is None:
        radius = profile.get("proximity_meters") or 50
    version = (
        f'Store search {radius} m · '

        f'{metrics.VERSION} · {profile["timezone"]} · profile {key[:12]} · imports {", ".join(str(b["id"]) for b in batches) or "none in scope"}'
        f' · mapping {mappings[-1]["id"] if mappings else 0} · rules {settings.get("id",0)} · gap {gap} min'
        f' · {service} · {schedule["name"] if schedule else "No schedule selected"}'
    )
    results["profile"] = key
    results["metadata"] = dict(warning=warning, version=version)
    # Current inventory is a reference population. Never backdate it to a historical visit.
    current = {a["store_id"] for a in owners if not a["start"] and not a["end"]
               and stores[a["store_id"]].active and (a["employee_id"] or a["team_id"])
               and (not employee or a["employee_id"] == employee or (a["team_id"] and a["team_id"] == people[employee]["team_id"]))
               and (not team or a["team_id"] == team or a["employee_id"] in population)}
    seen = {r["store_id"] for r in results["gps.visit_details"] if r["qualifying"]}
    results["current_gaps"] = None
    if "qualifying" in rules.get("rules", {}) and current and (overall["covered_days"] or overall["observed_days"]):
        results["current_gaps"] = sorted({stores[k].store_number for k in current - seen})
    results["threshold"] = rules.get("rules", {}).get("qualifying")
    filter_visits(results, filters, rules.get("rules", {}), events, start, end, zone)
    results["revision"] = digest(
        [
            version,
            results["gps.overview"],
            results["current_gaps"],
            results["gps.coverage"],
            results["gps.history"],
            results["gps.schedule_comparison"],
            results["gps.review_flags"],
            results["gps.management_notes"],
            results["periods"],
            results["areas"],
            results["gps.daily_activity"],
            results["calendar"],
            results["timeline"],
        ]
    )
    return results


EXTRAS["areas"] = "Managed area comparison"
SUPPORT["gps.overview"].append("areas")
EXTRAS["store_subjects"] = "Store totals by visitor and vehicle"
SUPPORT["gps.store_summary"] = ["store_subjects"]
EXTRAS["other_summary"] = "Non-store location summary"
SUPPORT["gps.other_stops"] = ["other_summary"]


def filter_visits(results, filters, rules, events, start, end, zone):
    """Filter resolved sessions before aggregating. Never cut trips before sessionization."""
    rows = results["gps.visit_details"]
    keys = (*DETAIL_FILTERS, "assignment", "visit_kind")
    if not any(filters.get(k) for k in keys):
        return
    rows = [r for r in rows if detail_matches(filters, r, r["minutes"])
            and (not filters.get("assignment") or r["assignment"] == filters["assignment"])]
    kind = filters.get("visit_kind")
    if kind:
        arrivals = [r for r in rows if not r["carried_in"]]
        if kind == "returns":
            seen = set()
            rows = []
            for row in arrivals:
                if row["store_id"] in seen:
                    rows.append(row)
                seen.add(row["store_id"])
        else:
            rows = [r for r in arrivals if kind != "qualifying" or r["qualifying"]]
    results["gps.visit_details"] = results["gps.other_assignments"] = rows
    results["gps.short_visits"] = [r for r in rows if r["short"] and not r["carried_in"]]
    summary, visitors, stats = metrics.selected_stores(
        rows, results["timeline"], events, start, end, zone, rules, kind == "returns"
    )
    results["gps.store_summary"] = summary
    results["gps.repeat_visits"] = [r for r in summary if r["repeat_visits"]]
    results["store_subjects"] = visitors
    overall = results["gps.overview"][0]
    if overall["visits"] is not None:
        # Period and weekly tables may share the original dict. Leave them intact.
        results["gps.overview"] = [{**overall, **stats}]


def visible_rows(results, key, filters, manager, employee=False):
    if key == "gps.management_notes" and not manager:
        raise ApiError(403, "Management notes require management access.")
    if key == "gps.management_notes" and employee:
        raise ValueError("Remove management notes from the employee package.")
    if key in ("included_days", "omitted_days"):
        # Partition the same observed dates as the overview, before sorting or paging.
        # These are on-demand views, not extra copies in the full daily download.
        days = {r["date"] for r in results["gps.daily_activity"]
                if r["observed"] and (r["travel_percent"] is not None) == (key == "included_days")}
        rows = [r for r in results["gps.travel_store_time"] if r["date"] in days]
    else:
        rows = results[key]
    if key == "gps.schedule_comparison" and filters.get("store"):
        rows = [r for r in rows if matches_store(filters, r)]
    if key == "gps.schedule_comparison" and filters.get("evidence_filter"):
        status = EVIDENCE_FILTERS[filters["evidence_filter"]]
        rows = [r for r in rows if r["evidence"] == status]
    if key in (
        "store_subjects",
        "gps.visit_details",
        "gps.repeat_visits",
        "gps.store_summary",
        "gps.other_assignments",
        "gps.short_visits",
    ):
        rows = [
            r
            for r in rows
            if (not filters.get("store") or matches_store(filters, r))
            and (not filters.get("assignment") or filters["assignment"] in (r.get("assignment") or ""))
        ]
    if key in ("gps.visit_details", "gps.other_stops", "timeline") and filters.get("session_id"):
        rows = [r for r in rows if r.get("session_id") == filters["session_id"]]
    if key in DETAIL_TABLES and any(filters.get(k) for k in DETAIL_FILTERS) and not (
        key == "timeline" and filters.get("session_id")
    ):
        rows = [row for row in rows if detail_matches(filters, row, row.get("minutes"))]
    if key == "timeline" and filters.get("timeline_kind"):
        rows = [r for r in rows if r["kind"] == filters["timeline_kind"]]
    if key == "timeline" and filters.get("event_id"):
        rows = [r for r in rows if r["event_id"] == filters["event_id"]]
    if filters.get("sort") and filters.get("focus") == key:
        field = filters["sort"]

        def sort_value(r):
            v = r.get(field)
            return (0, v) if isinstance(v, (int, float)) else (1, str(v or "").casefold())

        rows = sorted(rows, key=sort_value, reverse=filters.get("descending") is True)
        if key == "timeline" and field == "minutes":
            rows.sort(key=lambda row: row.get("minutes") is None)
    if manager and not employee:
        return rows
    hidden = set(PRIVATE)
    if employee:
        hidden.update(
            {
                "lat",
                "lon",
                "address",
                "match_meters",
                "location",
                "assignee",
                "current_assignee",
                "employees",
                "attendance",
                "state",
                "findings",
                "expected",
                "expected_days",
                "driving",
                "source",
                "original_date",
                "version",
                "schedule_version",
            }
        )
    safe = []
    for row in rows:
        item = {k: v for k, v in row.items() if k not in hidden}
        if not manager and row.get("category") in {"unresolved", "unclassified"}:
            item.pop("lat", None)
            item.pop("lon", None)
            item.pop("location", None)
            item.pop("address", None)
        safe.append(item)
    return safe


def screen(session, actor, body, enabled):
    filters = body["filters"]
    results = calculate(session, actor, filters, enabled)
    if filters.get("revision") and filters["revision"] != results["revision"]:
        raise ApiError(409, "GPS evidence changed. Refresh the report before opening this detail.")
    tables = {}
    if not isinstance(body["tables"], dict):
        raise ValueError("Choose a report.")
    for key, page in body["tables"].items():
        if key not in TITLES and key not in EXTRAS or type(page) is not int or page < 1:
            raise ValueError("Choose a valid report and page.")
        rows = visible_rows(results, key, filters, management(actor))
        limit = 40
        tables[key] = {
            "total": len(rows),
            "page": page,
            "rows": rows[(page - 1) * limit : page * limit],
            "limit": limit,
        }
        if key in ("timeline", "gps.schedule_comparison"):
            tables[key]["points"] = [
                {
                    k: r.get(k)
                    for k in (
                        "number",
                        "lat",
                        "lon",
                        "vehicle",
                        "store_number",
                        "location",
                        "address",
                        "start",
                        "end",
                        "minutes",
                        "miles",
                        "inbound_miles",
                        "schedule",
                        "date",
                        "status",
                        "event_id",
                    )
                }
                | ({"page": index // limit + 1} if key == "timeline" else {"coverage": r["coverage"]})
                for index, r in enumerate(rows)
                if r.get("kind", "stop") == "stop"
            ]
            if key == "timeline":
                tables[key]["points"].sort(key=lambda point: (point["date"], point["number"]))
    visit_scope = None
    if "gps.overview" in tables or "gps.store_summary" in tables:
        # Reuse authorized rows before the 40-row pagination limit.
        visits = visible_rows(results, "gps.visit_details", filters, management(actor))
        stores = visible_rows(results, "gps.store_summary", filters, management(actor))
        visit_scope = dict(
            threshold=results["threshold"], current_gaps=results["current_gaps"],
            points=[{k:r.get(k) for k in ("store_number","lat","lon","visits","qualifying_visits",
                                         "repeat_visits","minutes","unknown_duration")} for r in stores],
            unique_stores=sum(r["visits"] > 0 for r in stores),
            visits=sum(r["visits"] for r in stores),
            repeat_visits=sum(r["repeat_visits"] for r in stores),
            qualifying_visits=sum(r["qualifying_visits"] for r in stores) if results["threshold"] is not None else None,
            minutes=results["gps.overview"][0]["store_minutes"],
            incomplete=sum(r["incomplete"] for r in visits),
        )
    return dict(
        visit_scope=visit_scope,
        tables=tables,
        coverage_detail=results["coverage_detail"],
        revision=results["revision"],
        **results["metadata"],
        rules=sorted({r["rule"] for r in results["gps.review_flags"]}),
    )


def export_table(title, rows, metadata, definition):
    formats = {}
    output = []
    for row in rows:
        item = {}
        for k, v in row.items():
            label = k.replace("_", " ").capitalize()
            kind = None
            if k.endswith("_percent"):
                kind = "percent"
                if isinstance(v, (int, float)):
                    v /= 100
            elif k == "minutes" or k.endswith("_minutes"):
                kind = "minutes"
            elif k.endswith("_id") or k in {"store_number", "vehicle", "main_store"}:
                kind = "id"
            elif k.endswith("date") or k in ("start", "end", "declared_from", "declared_to"):
                kind = "date" if len(str(v)) == 10 else None
            if kind != "id" and isinstance(v, str) and len(v) > 15 and v[4:5] == "-" and v[10:11] == "T":
                try:
                    v = datetime.fromisoformat(v).replace(tzinfo=None)
                    kind = "datetime"
                except ValueError:
                    pass
            if kind:
                formats[label] = kind
            item[label] = v
        output.append(item)
    return dict(title=title, rows=output, definition=definition, formats=formats, **metadata)


def export_sections(session, actor, filters, ids, audience, modules):
    manager = management(actor)
    employee = audience == "employee"
    if employee and filters.get("compare_areas"):
        raise ValueError("Turn off area comparison for employee distribution.")
    if employee and not filters.get("employee_id") and not filters.get("team_id"):
        raise ValueError("Select the intended employee or team for employee distribution.")
    results = calculate(session, actor, filters, modules)
    if filters.get("revision") and filters["revision"] != results["revision"]:
        raise ApiError(409, "GPS evidence changed. Refresh the report before downloading.")
    metadata = results["metadata"]
    if employee:
        metadata["version"] = metadata["version"].rsplit(" · ", 1)[0]
        metadata["warning"] = metadata["warning"].split("Short-stop suppression")[0] + (
            "Idle can overlap stops and travel. Hidden stops cannot be reconstructed. "
            "Excludes private locations, attendance and management notes."
        )

    def table(key, title, definition):
        rows = visible_rows(results, key, filters, manager, employee)
        if key == "omitted_days":
            definition += " Recorded minutes on these observed dates do not enter the period driving share."
        if key == "timeline" and filters.get("timeline_kind"):
            definition += " · Activity type: " + filters["timeline_kind"] + ". Daily totals retain all activity."
        if key == "gps.schedule_comparison" and filters.get("store"):
            definition += " · Store " + str(filters["store"])
        if key == "gps.overview" and any(filters.get(k) for k in (*DETAIL_FILTERS, "visit_kind", "assignment")):
            definition += " Store measures use matching sessions. Travel, schedule and coverage retain the full period."
        if key in ("gps.overview","gps.store_summary","gps.visit_details","store_subjects","gps.repeat_visits",
                   "gps.short_visits","gps.other_assignments"):
            for field in ("assignment","visit_kind"):
                if filters.get(field):
                    definition += " · " + field.replace("_", " ").title() + " " + str(filters[field])
        if key in (*DETAIL_TABLES,"gps.overview","gps.store_summary","gps.repeat_visits","store_subjects"):
            for field in DETAIL_FILTERS:
                if filters.get(field):
                    definition += " · " + field.replace("_", " ").title() + " " + str(filters[field])
                    if field == "duration_band":
                        definition += " minutes"
        if key == "gps.schedule_comparison" and filters.get("evidence_filter"):
            definition += " · Selected evidence filter · " + EVIDENCE_FILTERS[filters["evidence_filter"]]
        table = export_table(title, rows, metadata, definition)
        if key == "timeline" and not employee:
            table["visual"] = "stops"
        if key in ("gps.history", "weekly", "gps.daily_activity", "gps.mileage") and not filters.get("sort"):
            table["visual"] = "miles"
        return table

    output = {}
    for key in ids:
        definition = metrics.DEFINITIONS[key]
        related = [k for k in SUPPORT.get(key, []) if results.get(k)]
        if filters.get("variant"):
            variant = filters["variant"]
            if len(ids) != 1 or variant not in SUPPORT.get(key, []):
                raise ValueError("Choose a supported report detail.")
            output[key] = table(variant, EXTRAS[variant], definition)
        elif filters.get("event_id") and key == "gps.daily_activity":
            output[key] = table("timeline", "Individual activity record", definition)
        else:
            data = table(key, TITLES[key], definition)
            if filters.get("session_id") and key in ("gps.visit_details", "gps.other_stops"):
                related = ["timeline"] if data["rows"] else []
            data["detail"] = [table(k, EXTRAS[k], definition) for k in related]
            output[key] = data
    return output
