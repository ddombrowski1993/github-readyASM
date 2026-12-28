"""Pure GPS analysis. Counts use arrivals, measurements use clipped UTC intervals."""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone as tz
from hashlib import sha256
from math import isfinite
from statistics import mean, median
from zoneinfo import ZoneInfo
import json

VERSION = "gps-5"
# Report calculations changed, but per-driver review rules and saved note IDs did not.
FINDING_VERSION = "gps-2"
DAY = timedelta(days=1)
RULES = {
    key: dict(label=label, unit=unit, min=0, max=high, default=preset)
    for key, label, unit, high, preset in [
        ("min_span", "Minimum observed span", "minutes", 1500, 480),
        ("max_span", "Maximum observed span", "minutes", 1500, 600),
        ("min_main", "Minimum main-store time", "minutes", 1500, 120),
        ("qualifying", "Qualifying visit at least", "minutes", 10080, 10),
        ("short", "Short visit below", "minutes", 10080, 30),
        ("max_stores", "Maximum stores", "stores", 10000, 4),
        ("max_travel", "Maximum travel", "%", 100, 50),
        ("pmt_travel_low", "PMT driving share lower bound", "%", 100, 20),
        ("pmt_travel_high", "PMT driving share upper bound", "%", 100, 25),
        ("max_miles", "Maximum distance", "miles", 10000, 200),
        ("max_idle", "Maximum idle", "minutes", 1500, 60),
        ("max_other", "Maximum other stops", "minutes", 1500, 60),
        ("max_repeats", "Maximum return visits", "visits", 10000, 2),
        ("max_unknown", "Maximum unclassified time", "minutes", 1500, 60),
    ]
}

DEFINITIONS = {
    "gps.overview": "Unique resolved stores and arrival sessions. Time sums measured vehicle minutes, not labor. "
    "Average distance uses observed dates. Review days are distinct dates with findings.",
    "gps.daily_activity": "Local dates include dates without observations. Span runs from first to last supported "
    "boundary and includes gaps. Vehicle span and reported hours measure different things. "
    "Timeline minutes included in driving share use the full selected day before detail filters. "
    "Divide summed included travel minutes by summed included measured minutes. Overlap counts once.",
    "gps.start_finish": "Departure and arrival require trip evidence. Home and base require confirmed classification. "
    "First and last activity are observed boundaries only.",
    "gps.travel_store_time": "Travel % = reported travel ÷ measured travel and stops, excluding unknown durations and days without an "
    "exclusive denominator. Check each driver separately on each date, or the vehicle when no driver is known. "
    "Periods use summed valid numerators and denominators. "
    "Use included minutes for the ratio. Recorded minutes on omitted days do not count. "
    "Idle may overlap and is never added to measured totals.",
    "gps.store_summary": "Visit counts use arrivals. Duration statistics use measured sessions clipped to the period, "
    "including carried-in presence. Minutes sum measured vehicle dwell. Elapsed presence merges overlapping "
    "recorded clock intervals, omits gaps and uses source clock precision. Missing durations remain unavailable.",
    "gps.visit_details": "Continuous presence may include same-property restarts within the configured gap. "
    "Measured time excludes gaps. A recorded departure and return creates another visit.",
    "gps.repeat_visits": "Return visits are arrivals after the first per store in this period and selected population.",
    "gps.concentration": "Main stores tie on greatest measured time. Concentration divides one such total by "
    "measured store time. Changes count transitions between distinct resolved stores.",
    "gps.short_visits": "Measured arrival sessions below the configured short threshold can also qualify. "
    "Associated travel requires a matching inbound segment.",
    "gps.other_assignments": "Assignments are compared independently for the selected service. Current assignment "
    "is a fallback. The comparison does not establish trip purpose.",
    "gps.other_stops": "Non-store stop sessions exclude confirmed residential homes. An unknown classification "
    "does not establish unauthorized activity.",
    "gps.supply_stops": "Warehouse and supplier visits count arrivals. Inbound mileage requires matching evidence. "
    "Supply trips can be legitimate work.",
    "gps.mileage": "Reported distance is attributed to trip departure date without proration. Average per visit "
    "uses qualifying arrivals. Commute exclusions require direct home and confirmed work endpoints.",
    "gps.schedule_comparison": "Unique scheduled stores with measured qualifying presence in the applicable "
    "published window divided by unique scheduled stores. Dated visits use the scheduled day. Month-only PMT "
    "visits and PMT schedules without a recorded mode use the full month. Coverage counts declared days in the selected "
    "range for the scheduled technician or team against the full window. Vehicle filters can hide another "
    "assigned truck. Limited days cannot establish a missing visit. Service completion is independent.",
    "gps.missing_dates": "Expected work and expected driving differ. Only a covered day with a known vehicle "
    "and expected driving can trigger a no-activity review. GPS does not establish absence.",
    "gps.review_flags": "Configured limits and evidence gaps suggest review. They do not establish misconduct.",
    "gps.management_notes": "Review decisions are separate from activity measurements. Changed evidence needs "
    "renewed review.",
    "gps.history": "Monthly results use the selected service, source profile and rules. Compare like coverage, "
    "working days, assignments and duties. Changes subtract the previous full month with declared coverage. "
    "Driving changes are percentage points. Missing measurements suppress only the affected change. "
    "Mileage is context. Lower driving share alone does not indicate better performance. "
    "Shared vehicle evidence cannot prove crew attendance.",
    "gps.coverage": "Only declared vehicle and day coverage establishes coverage. Observed dates alone cannot "
    "establish the reporting window. Technician coverage requires every assigned vehicle in scope. "
    "An inactive vehicle alone cannot establish technician inactivity. Missing measurements remain unavailable.",
}


def validate_rules(rules):
    if not isinstance(rules, dict) or rules.keys() - RULES.keys():
        raise ValueError("Unknown GPS rule.")
    for key, value in rules.items():
        spec = RULES[key]
        if value is not None and (
            type(value) not in (int, float)
            or not 0 <= value <= spec["max"]
            or (spec["unit"] in {"visits", "stores"} and int(value) != value)
        ):
            raise ValueError(f'{spec["label"]} must be 0–{spec["max"]} {spec["unit"]}.')
    if rules.get("min_span") is not None and rules.get("max_span") is not None:
        if rules["min_span"] > rules["max_span"]:
            raise ValueError("Minimum span cannot exceed maximum span.")
    if rules.get("pmt_travel_low") is not None:
        if rules.get("pmt_travel_high") is None or rules["pmt_travel_low"] > rules["pmt_travel_high"]:
            raise ValueError("Enter a PMT upper bound at or above the lower bound.")
    return {key: value for key, value in rules.items() if value is not None}


def driving_share(summary, rules, pmt):
    """Use valid measured minutes already computed for the scoped population."""
    low = rules.get("pmt_travel_low") if pmt else None
    high = rules.get("pmt_travel_high") if pmt else None
    omitted = max(0, (summary.get("observed_days") or 0) - (summary.get("travel_percent_days") or 0))
    share = summary.get("travel_percent")
    if high is None:
        result = "No target"
    elif share is None or omitted or summary.get("coverage") != "Declared coverage" or summary.get("incomplete_travel"):
        result = "Insufficient coverage"
    elif share > high:
        result = "Above"
    elif low is not None and share < low:
        result = "Below"
    else:
        result = "Within"
    if "observed_days" in summary:
        summary["omitted_travel_days"] = omitted
    summary.update(driving_target=result, lower_percent=low, upper_percent=high)


def _digest(*items):
    data = json.dumps(items, sort_keys=True, default=str, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()[:24]


def _date(value):
    return date.fromisoformat(str(value))


def _instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("GPS timestamps require an explicit offset.")
    return value.astimezone(tz.utc)


def _window(first, last, zone):
    return (
        datetime.combine(first, time.min, zone).astimezone(tz.utc),
        datetime.combine(last + DAY, time.min, zone).astimezone(tz.utc),
    )


def _dates(first, last):
    for offset in range((last - first).days + 1):
        yield first + timedelta(days=offset)


def _ratio(n, d, scale=1):
    return n / d * scale if d and n is not None else None


def _stat(values, operation=sum):
    measured = [v for v in values if v is not None]
    return operation(measured) if measured else None


def _joined(values):
    return " · ".join(sorted({str(v) for v in values if v is not None and str(v)}))


def _pick(row, *keys):
    return {k: row.get(k) for k in keys}


def _person(row):
    return _pick(row, "employee_id", "employee", "vehicle", "team_id", "attribution")


def _elapsed(left, right):
    return (right - left).total_seconds() / 60


def _intersects(event, left, right):
    return left <= event["start"] < right or event["start"] < left < (event["end"] or event["start"])


def _clip(event, left, right):
    start, end = max(event["start"], left), event["end"]
    if end is None:
        return start, None, event.get("duration_minutes")
    if event["start"] >= left and end <= right:
        duration = event.get("duration_minutes")
        return start, end, duration if duration is not None else _elapsed(start, end)
    elapsed = _elapsed(event["start"], end)
    measured = event.get("duration_minutes")
    if measured is not None and abs(measured - elapsed) > 1e-6:
        # A reported duration without measured subintervals cannot be prorated.
        return start, min(end, right), measured if start == event["start"] and end <= right else None
    return start, min(end, right), _elapsed(start, min(end, right))


def interval_minutes(event, day, zone):
    """Use the timeline's local midnight boundaries for calendar filters."""
    return _clip(event, *_window(day, day, zone))[2]


def _union(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return sum(_elapsed(a, b) for a, b in merged)


def _place(event, prefix=""):
    for name in ("store_id", "location_id"):
        if event.get(prefix + name) is not None:
            return name, event[prefix + name]
    if event.get(prefix + "category") not in ("unclassified", "unresolved", None):
        name = event.get("origin" if prefix else "location")
        if name and name not in {"Home", "Base"}:
            return event[prefix + "category"], name
    return None


def _stream(event):
    return event.get("vehicle") or ("driver", event.get("employee_id") or event.get("id"))


def _normalize(events):
    unique = {}
    for item in events:
        event = dict(item)
        event["id"] = str(event["id"])
        event["start"] = _instant(event["start"])
        event["end"] = _instant(event["end"]) if event.get("end") is not None else None
        if event["end"] is not None and event["end"] < event["start"]:
            raise ValueError("GPS interval ends before it starts.")
        for key in ("miles", "duration_minutes", "idle_minutes"):
            value = event.get(key)
            if value is not None and (not isfinite(value) or value < 0):
                raise ValueError("Invalid GPS measurement.")
        if event["kind"] not in {"travel", "stop", "idle"}:
            raise ValueError("Unsupported GPS activity.")
        if event["id"] in unique and event != unique[event["id"]]:
            raise ValueError("Conflicting events require review.")
        unique[event["id"]] = event
    if len({e.get("profile_id") for e in unique.values()}) > 1:
        raise ValueError("Select one comparable GPS source profile.")
    return sorted(unique.values(), key=lambda e: (e["start"], e["kind"] != "travel", e["id"]))


def _sessions(events, gap_minutes):
    if type(gap_minutes) not in (float, int) or not 0 <= gap_minutes <= 1440:
        raise ValueError("Session gap must be 0–1440 minutes.")
    visits, current, inbound = [], {}, {}
    for event in events:
        vehicle = _stream(event)
        location = _place(event)
        prior = current.get(vehicle)
        if event["kind"] == "idle":
            continue
        if event["kind"] == "travel":
            if prior and location and location == _place(event, "origin_") == prior["place"]:
                continue
            current.pop(vehicle, None)
            inbound[vehicle] = event
            continue
        if (
            prior
            and location
            and prior["place"] == location
            and prior["employee_id"] == event.get("employee_id")
            and prior["end"] is not None
            and _elapsed(prior["end"], event["start"]) <= gap_minutes
        ):
            prior["events"].append(event)
            prior["end"] = max(prior["end"], event["end"] or event["start"])
            continue
        segment = inbound.pop(vehicle, None)
        if not (
            segment
            and location
            and _place(segment) == location
            and segment["end"] == event["start"]
            and segment.get("employee_id") == event.get("employee_id")
        ):
            segment = None
        visit = dict(
            _person(event),
            place=location,
            events=[event],
            segment=segment,
            start=event["start"],
            end=event["end"],
            session_id=_digest("session", event["id"]),
        )
        current[vehicle] = visit
        visits.append(visit)
    return visits


def file_sessions(events, gap_minutes):
    """Count sessions supported by this file alone, before merging across imports."""
    visits = _sessions(_normalize(events),gap_minutes)
    return len(visits), sum(v["events"][0].get("store_id") is not None for v in visits)


def _measure(events, left, right, contributions=None):
    """Sum observations per vehicle. Union duplicate interval evidence.

    Exact reported durations win over rounded timestamp differences for an
    intact segment. Intersections without sufficient precision stay unknown.
    """
    if contributions is None and len(events) == 1:
        minutes = _clip(events[0], left, right)[2]
        return minutes, int(minutes is None)
    latest, totals, missing = {}, [], 0
    for event in events:  # Canonical order established by _normalize.
        start, end, minutes = _clip(event, left, right)
        if minutes is None:
            missing += 1
            continue
        if end is None:
            if contributions is not None:
                contributions[event["id"]] = minutes
            totals.append(minutes)
            continue
        identities = [("vehicle", _stream(event))]
        if event.get("employee_id") is not None:
            identities.append(("employee", event["employee_id"]))
        covered = max(latest.get(key, start) for key in identities)
        if covered > start:
            minutes = max(0, _elapsed(covered, end))
        if contributions is not None:
            contributions[event["id"]] = minutes
        totals.append(minutes)
        for key in identities:
            latest[key] = max(latest.get(key, end), end)
    return _stat(totals), missing


def _location(event):
    category = event.get("category", "unclassified")
    if category == "home":
        return dict(
            category="home", location="Home", store_number=None, store_id=None, address=None, lat=None, lon=None
        )
    return dict(_pick(event, "location", "store_number", "store_id", "address", "address_status", "match_meters", "lat", "lon"), category=category)


def _local(value, zone):
    return value.astimezone(zone).isoformat() if value is not None else None


def _relationships(visit, day, assignments, schedules):
    store = visit.get("store_id")
    if store is None:
        return dict(assignment="Unresolved", assignment_basis="Unavailable", assignee=None, schedule="Unavailable")
    owners = assignments.get(store, [])

    def effective(a):
        if a.get("start_at") or a.get("end_at"):
            instant = _instant(visit["start"])
            return (not a.get("start_at") or _instant(a["start_at"]) <= instant) and (
                not a.get("end_at") or instant < _instant(a["end_at"])
            )
        return (a.get("start") or a.get("end")) and str(a.get("start") or "0001") <= day <= str(
            a.get("end") or "9999"
        )

    historical = [a for a in owners if effective(a)]
    current = [a for a in owners if not any(a.get(k) for k in ("start", "end", "start_at", "end_at"))]
    candidates = historical or current
    basis = "At visit" if historical else "Compared with current assignments" if current else "Unavailable"
    if len(candidates) != 1:
        relation, owner = "Unresolved", None
    else:
        a = candidates[0]
        owner = a.get("assignee")
        if a.get("team_id") is not None and a["team_id"] == visit.get("team_id"):
            relation = "Assigned team"
        elif a.get("employee_id") is None and a.get("team_id") is None:
            relation = "Unassigned"
        elif a.get("employee_id") is not None and a.get("employee_id") == visit.get("employee_id"):
            relation = "Own"
        elif visit.get("employee_id") is None or (a.get("team_id") is not None and visit.get("team_id") is None):
            relation = "Unresolved"
        else:
            relation = "Other technician"
    planned = schedules.get(store, [])
    matching = [s for s in planned if str(s["start"]) <= day <= str(s["end"])]
    if not schedules:
        schedule = "Unavailable"
    elif not planned:
        schedule = "Outside selected schedule"
    elif not matching:
        schedule = (
            "Another scheduled month" if all(str(s["start"])[:7] != day[:7] for s in planned) else "Another date"
        )
    elif any(_applies(s, visit) for s in matching):
        schedule = "Scheduled"
    else:
        schedule = "Another scheduled subject"
    return dict(
        assignment=relation,
        assignee=owner,
        assignment_basis=basis,
        schedule=schedule,
        current_assignee=_joined(a.get("assignee") for a in current),
        assignment_date=day,
        historical_assignment=relation if historical else "Unresolved",
        schedule_version=_joined(s.get("version") for s in matching),
        completion=_joined(s.get("completion") for s in matching),
    )


def _applies(schedule, row):
    if schedule.get("employee_id") is not None and schedule["employee_id"] == row.get("employee_id"):
        return True
    if schedule.get("team_id") is not None:
        return schedule["team_id"] == row.get("team_id")
    if schedule.get("employee_id") is not None:
        return False
    return True


def _commutes(events, zone, exclude):
    # Only direct first/last trips are eligible. A middle-of-day home stop,
    # unknown endpoint or a supply run cannot silently become commuting.
    trips = _index(
        [e for e in events if e["kind"] == "travel"],
        lambda e: (_stream(e), e.get("employee_id"), e["start"].astimezone(zone).date()),
    )
    for group in trips.values():
        for trip in group:
            category = _segment(trip)
            if (category == "Home to work" and trip is not group[0]) or (
                category == "Work to home" and trip is not group[-1]
            ):
                trip["segment"] = "Other"
            else:
                trip["segment"] = category
                trip["excluded"] = bool(exclude and category in {"Home to work", "Work to home"})


def _segment(event):
    if "segment" in event:
        return event["segment"]
    origin, destination = event.get("origin_category"), event.get("category")
    work = {"store", "supplier", "warehouse", "facility"}
    if (origin == "home" and not event.get("origin_own_home")) or (
        destination == "home" and not event.get("own_home")
    ):
        return "Unclassified"
    if (origin == "home" and destination in work) or (destination == "home" and origin in work):
        return "Home to work" if origin == "home" else "Work to home"
    if origin == destination == "store":
        return "Store to store"
    if {origin, destination} & {"supplier", "warehouse"}:
        return "Supply"
    return "Other" if origin in work and destination in work else "Unclassified"


def _visit_rows(visits, left, right, zone, rules, assignments, schedules):
    result = []
    for visit in visits:
        segment = visit["segment"]
        intact = (left <= (segment or visit)["start"] and (visit["end"] or visit["start"]) <= right
                  and visit["events"][-1]["start"] < right)
        # Reuse complete visits only within this analyze call. A day/month
        # boundary can change measured time, qualification and carried-in state.
        if intact and "detail" in visit:
            result.append(visit["detail"])
            continue
        events = [e for e in visit["events"] if _intersects(e, left, right)]
        if not events:
            continue
        minutes, missing = _measure(events, left, right)
        first = visit["events"][0]
        day = _local(first["start"], zone)[:10]
        segment = visit["segment"]
        arrival = first["start"] >= left
        complete = minutes is not None and not missing
        runs = []
        last = None
        for event in events:
            if last is None or event["start"] > last:
                runs.append([])
            runs[-1].append(event)
            last = max(last or event["start"], event["end"] or event["start"])
        longest = _stat((_measure(run, left, right)[0] for run in runs), max)
        row = dict(
            _person(first),
            **_location(first),
            date=day,
            session_id=visit["session_id"],
            longest_continuous_minutes=longest,
            start=_local(visit["start"], zone),
            end=_local(visit["end"], zone),
            minutes=minutes,
            carried_in=not arrival,
            incomplete=not complete,
            qualifying=minutes >= rules["qualifying"] if complete and "qualifying" in rules else None,
            short=minutes < rules["short"] if complete and "short" in rules else None,
            source=_joined(e.get("source") for e in events),
            match=first.get("match"),
            match_reason=first.get("match_reason"),
            source_quality=_joined(w for e in events for w in e.get("warnings", [])),
            event_ids=_joined(e["id"] for e in events),
            travel_minutes=None,
            miles=None,
        )
        if segment and segment["start"] >= left and not segment.get("excluded"):
            row.update(travel_minutes=_clip(segment, left, right)[2], miles=segment.get("miles"))
        if row["store_id"] is not None:
            row.update(_relationships(row, day, assignments, schedules))
        if intact:
            visit["detail"] = row
        result.append(row)
    return result


def _visits(rows, rules):
    counted = [r for r in rows if not r["carried_in"]]
    measured = [r["minutes"] for r in rows if not r["incomplete"]]
    short = [r for r in counted if r["short"]]
    return dict(
        visits=len(counted),
        carried_in=len(rows) - len(counted),
        measured_visits=len(measured),
        unknown_duration=len(rows) - len(measured),
        qualifying_visits=sum(bool(r["qualifying"]) for r in counted) if "qualifying" in rules else None,
        short_visits=len(short) if "short" in rules else None,
        short_minutes=_stat(r["minutes"] for r in short),
        average_minutes=_stat(measured, mean),
        median_minutes=_stat(measured, median),
        minimum_minutes=_stat(measured, min),
        maximum_minutes=_stat(measured, max),
    )


def _store_metrics(rows, rules):
    counts = Counter(r["store_id"] for r in rows if not r["carried_in"])
    durations = defaultdict(list)
    labels = {}
    previous = {}
    assignments = defaultdict(set)
    changes = 0
    for row in rows:
        store = row["store_id"]
        labels[store] = str(row["store_number"] or row["location"] or store)
        if row["minutes"] is not None:
            durations[store].append(row["minutes"])
        if not row["carried_in"]:
            assignments[store].add(row["assignment"])
        stream = _stream(row)
        changes += previous.get(stream, store) != store
        previous[stream] = store
    best = max((sum(v) for v in durations.values()), default=None)
    main = [k for k in durations if sum(durations[k]) == best]
    total = _stat(sum(v) for v in durations.values())
    own = {"Assigned team", "Own"}
    return dict(
        _visits(rows, rules),
        unique_stores=len(counts),
        repeat_visits=sum(counts.values()) - len(counts),
        stores_revisited=sum(n > 1 for n in counts.values()),
        store_changes=changes,
        main_store=_joined(labels[s] for s in main) or None,
        main_store_minutes=best,
        main_store_tie=len(main) > 1,
        main_store_returns=max(counts[main[0]] - 1, 0) if len(main) == 1 else None,
        longest_main_minutes=_stat((r["longest_continuous_minutes"] for r in rows if r["store_id"] in main), max),
        other_store_minutes=total - best if best is not None else None,
        other_stores=len(labels) - 1 if main else None,
        concentration_percent=_ratio(best, total, 100),
        assigned_stores=sum(a <= own for a in assignments.values()),
        other_technician_stores=sum(a == {"Other technician"} for a in assignments.values()),
        mixed_stores=sum(len(a) > 1 and not a <= own for a in assignments.values()),
        assigned_visits=sum(r["assignment"] in own for r in rows if not r["carried_in"]),
        other_technician_visits=sum(r["assignment"] == "Other technician" for r in rows if not r["carried_in"]),
        scheduled_visits=sum(r["schedule"] == "Scheduled" for r in rows if not r["carried_in"]),
        outside_schedule=sum(
            r["schedule"] not in {"Scheduled", "Unavailable"} for r in rows if not r["carried_in"]
        ),
    )


def _times(events, left, right, contributions=None, exclusions=None):
    groups = defaultdict(list)
    for e in events:
        if e["kind"] == "stop":
            kind = "store" if e.get("store_id") is not None else "home" if e.get("category") == "home" else "other"
            if e.get("category") in {"unclassified", "unresolved"}:
                groups["unclassified"].append(e)
        else:
            kind = e["kind"]
        if not e.get("excluded"):
            groups[kind].append(e)
    travel = {} if contributions is not None else None
    measured_parts = {} if contributions is not None else None
    stats = {}
    for key in ("travel", "store", "other", "home", "idle", "unclassified"):
        minutes, missing = _measure(groups[key], left, right, travel if key == 'travel' else None)
        stats[key + "_minutes"] = minutes
        stats["incomplete_" + key] = missing
    idle = [
        e["idle_minutes"]
        for e in events
        if e.get("idle_minutes") is not None and e["start"] >= left and (e["end"] or e["start"]) <= right
    ]
    if idle and not groups["idle"]:
        stats["idle_minutes"] = sum(idle)
    active = [e for e in events if e["kind"] != "idle" and not e.get("excluded")]
    conflict = False
    latest = {}
    for event in active:
        for key in (("vehicle", _stream(event)), ("employee", event.get("employee_id"))):
            if key[1] is None:
                continue
            prior = latest.get(key)
            if prior and prior["end"] and event["start"] < prior["end"]:
                if key[0] == "vehicle" and event["end"] and _subject(prior) != _subject(event):
                    conflict = True
                    if exclusions is not None:
                        for record in (prior, event):
                            exclusions[_subject(record)] = "Day omitted · conflicting vehicle attribution"
                if (
                    _stream(prior) != _stream(event)
                    or prior["kind"] != event["kind"]
                    or _place(prior) != _place(event)
                ):
                    conflict = True
                if event["end"] is None or event["end"] <= prior["end"]:
                    continue
            latest[key] = event
    # Terminal stops are often present with no duration. Those stops count
    # as arrivals, but never enter either side of a measured-time ratio.
    measured = [e for e in active if e["end"] is not None and _clip(e, left, right)[2] is not None]
    partial = len(measured) != len(active)
    valid = measured and not conflict and (not partial or any(e["kind"] == "stop" for e in measured))
    denominator = _measure(measured, left, right, measured_parts)[0] if valid else None
    stats["denominator_basis"] = (
        "Unavailable"
        if not denominator or stats["travel_minutes"] is None
        else (
            "Measured intervals only · incomplete activity"
            if partial
            else "Measured travel and stops · idle excluded"
        )
    )
    departures = [e for e in groups["travel"] if e["start"] >= left]
    # An idle interval is a comparable share only if wholly nested in the
    # measured activity of the same vehicle, never on a duration alone.
    contained_idle = bool(groups["idle"]) and all(
        e["end"]
        and _union(
            [
                (max(e["start"], a["start"], left), min(e["end"], a["end"], right))
                for a in active
                if a["end"] and _stream(a) == _stream(e) and _intersects(a, e["start"], e["end"])
            ]
        )
        >= _elapsed(max(left, e["start"]), min(right, e["end"]))
        for e in groups["idle"]
    )
    for segment, prefix in (
        ("Store to store", "store_to_store"),
        ("Supply", "supply"),
        ("Unclassified", "unknown_segment"),
        ("Home to work", "outbound_commute"),
        ("Work to home", "inbound_commute"),
        ("Other", "other_segment"),
    ):
        subset = [e for e in groups["travel"] if _segment(e) == segment]
        stats[prefix + "_minutes"] = _measure(subset, left, right)[0]
        stats[prefix + "_miles"] = _stat(e.get("miles") for e in subset if e["start"] >= left)
    gaps = []
    for stream in _index(active, _stream).values():
        if all(e["end"] is not None for e in stream):
            intervals = [(max(left, e["start"]), min(right, e["end"])) for e in stream]
            gaps.append(max(0, _elapsed(intervals[0][0], max(i[1] for i in intervals)) - _union(intervals)))
    stats.update(
        miles=_stat(e.get("miles") for e in departures),
        incomplete_miles=sum(e.get("miles") is None for e in departures),
        measured_minutes=denominator,
        overlap_conflict=conflict,
        unmeasured_gap_minutes=_stat(gaps) if not partial and not conflict else None,
        travel_percent=_ratio(stats["travel_minutes"], denominator, 100),
        idle_percent=(
            _ratio(stats["idle_minutes"], denominator, 100)
            if contained_idle and denominator and (stats["idle_minutes"] or 0) <= denominator
            else None
        ),
    )
    included = stats["travel_percent"] is not None
    if included:
        basis = "Included · measured intervals only" if partial else "Included"
    elif not events:
        basis = "No recorded activity"
    elif conflict:
        basis = "Day omitted · conflicting intervals"
    elif not active:
        basis = "Day omitted · no eligible activity"
    elif stats["travel_minutes"] is None:
        basis = "Day omitted · no measured travel"
    elif partial and any(e["kind"] == "stop" for e in active) and not valid:
        basis = "Day omitted · missing stop duration"
    else:
        basis = "Day omitted · no valid denominator"
    stats["driving_basis"] = basis
    if contributions is not None:
        for event in events:
            key = event["id"]
            numerator = travel.get(key) if included else None
            denominator_part = measured_parts.get(key) if included else None
            reason = basis
            if event.get("excluded"):
                reason = "Commute excluded"
            elif event["kind"] == "idle":
                reason = "Idle excluded"
            elif included:
                duration = _clip(event, left, right)[2]
                if duration is None:
                    reason = "Duration unavailable"
                elif denominator_part is None:
                    reason = "End time unavailable"
                elif denominator_part != duration or numerator is not None and numerator != duration:
                    reason = "Overlap counted once"
                else:
                    reason = "Travel and measured time" if numerator is not None else "Measured time only"
            contributions[key] = (numerator, denominator_part, reason)
        if exclusions is not None:
            _driving_day(stats, events, left, right, exclusions, contributions)
    return stats


def _boundaries(events, left, right, zone):
    departures = [e for e in events if e["kind"] == "travel" and left <= e["start"] < right]
    arrivals = [e for e in events if e["kind"] == "travel" and e["end"] and left <= e["end"] < right]
    first = min((max(e["start"], left) for e in events), default=None)
    last = max((min(e["end"] or e["start"], right) for e in events), default=None)
    return dict(
        first_recorded_activity=_local(first, zone),
        last_recorded_activity=_local(last, zone),
        span_minutes=_elapsed(first, last) if first and (first != last or any(e["end"] for e in events)) else None,
        first_departure=_local(min((e["start"] for e in departures), default=None), zone),
        last_arrival=_local(max((e["end"] for e in arrivals), default=None), zone),
        first_store_arrival=_local(
            min((e["end"] for e in arrivals if e.get("store_id") is not None), default=None), zone
        ),
        last_store_departure=_local(
            max((e["start"] for e in departures if e.get("origin_store_id") is not None), default=None), zone
        ),
        home_base_departure=_local(
            min(
                (e["start"] for e in departures if e.get("origin_base") or
                 (e.get("origin_category") == "home" and e.get("origin_own_home"))),
                default=None,
            ),
            zone,
        ),
        home_base_return=_local(
            max((e["end"] for e in arrivals if e.get("base") or
                 (e.get("category") == "home" and e.get("own_home"))), default=None), zone
        ),
    )


def _index(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return groups


def _subject(row):
    return ("employee", row["employee_id"]) if row.get("employee_id") is not None else ("vehicle", _stream(row))


def events_by_day(events, first, last, zone):
    grouped = defaultdict(list)
    for e in events:
        start = e["start"].astimezone(zone).date()
        end = (
            (e["end"] - timedelta(microseconds=1)).astimezone(zone).date()
            if e["end"] and e["end"] > e["start"]
            else start
        )
        for day in _dates(max(first, start), min(last, end)):
            grouped[day].append(e)
    return grouped


def _status(day, observed):
    if observed:
        return "GPS recorded"
    if day.get("team_vehicle") and day.get("covered"):
        return "No activity recorded for team vehicle"
    if day.get("driving") is False or day.get("expected") is False:
        return day.get("attendance") or "No driving expected"
    if day.get("other_driver"):
        return "Vehicle activity recorded without confirmed attribution to this technician"
    if not day.get("vehicle"):
        return "Vehicle assignment unresolved"
    if day.get("covered") is not True:
        return "Report coverage unavailable"
    if day.get("limited_vehicle"):
        return "No activity recorded for selected vehicle"
    if day.get("driving") is True and day.get("expected") is True:
        return "No GPS activity — review"
    return "Expected driving unknown"


def _driving_day(day, events, left, right, excluded, contributions):
    """Recalculate a mixed day from eligible drivers, without changing raw travel totals."""
    valid = day
    day["partly_included"] = False
    if excluded and len(subjects := {_subject(e) for e in events}) > 1:
        eligible = [e for e in events if _subject(e) not in excluded]
        valid = _times(eligible, left, right, contributions) if eligible else {}
        for event in events:
            reason = excluded.get(_subject(event))
            if reason and event["kind"] != "idle" and not event.get("excluded"):
                contributions[event["id"]] = (None, None, reason)
        day["travel_percent"] = valid.get("travel_percent")
        day["partly_included"] = day["travel_percent"] is not None
        day["denominator_basis"] = "Eligible drivers or vehicles only" if day["partly_included"] else "Unavailable"
        day["driving_basis"] = (
            f"Partly included · {len(excluded)} of {len(subjects)} drivers or vehicles omitted"
            if day["partly_included"] else "Day omitted · no eligible drivers or vehicles"
        )
    included = day["travel_percent"] is not None
    day["included_travel_minutes"] = valid["travel_minutes"] if included else None
    day["included_measured_minutes"] = valid["measured_minutes"] if included else None


def _day_rows(first, last, events, visits, zone, rules, assignments, schedules, calendar, hours, contributions=None, exclusions=None):
    by_day = events_by_day(events, first, last, zone)
    by_visit = events_by_day(visits, first, last, zone)
    by_calendar = _index(calendar, lambda x: _date(x["date"]))
    by_hours = {_date(x["date"]): x for x in hours}
    for day in _dates(first, last):
        active = by_day[day]
        left, right = _window(day, day, zone)
        rows = _visit_rows(by_visit[day], left, right, zone, rules, assignments, schedules)
        stores = [r for r in rows if r["store_id"] is not None]
        context = by_calendar[day]
        observed = {_subject(e) for e in active}
        states = [_status(c, _subject(c) in observed) for c in context if not c.get("coverage_only")]
        if active:
            states.append("GPS recorded")
        data = dict(
            date=str(day),
            weekday=day.strftime("%A"),
            observed=bool(active),
            source_quality=_joined(w for e in active for w in e.get("warnings", [])),
            attendance=_joined(c.get("attendance") for c in context),
            expected=_stat((c.get("expected") for c in context), any),
            driving=_stat((c.get("driving") for c in context), any),
            covered=all(c.get("covered") is True for c in context) if context else None,
            state=_joined(states) or "Report coverage unavailable",
            other_stops=sum(r["category"] not in {"home", "store"} and not r["carried_in"] for r in rows),
            **_store_metrics(stores, rules),
            **_times(active, left, right, contributions[day] if contributions is not None else None,
                     exclusions[str(day)] if exclusions is not None else None),
            **_boundaries(active, left, right, zone),
        )
        routes = []
        for stream in _index(rows, _stream).values():
            sequence = [r["store_number"] for r in stream if r["store_id"] is not None]
            if any(a == c and a != b for a, b, c in zip(sequence, sequence[1:], sequence[2:])):
                routes.append("Possible backtracking · check recorded stop order")
            if sum(r["category"] in {"warehouse", "supplier"} for r in stream) > 1:
                routes.append("Multiple supply stops · check duties")
        data["route_review"] = _joined(routes)
        data["route_comparison"] = "Unavailable without comparable endpoints and measurement methods"
        if day in by_hours:
            supplied = by_hours[day]
            span = data["span_minutes"]
            data.update(
                reported_hours=supplied["hours"],
                hours_source=supplied.get("source"),
                difference_hours=span / 60 - float(supplied["hours"]) if span is not None else None,
                explanation=supplied.get("explanation"),
                review=supplied.get("review"),
            )
        yield data, active, rows


_LIMITS = {
    "min_span": "span_minutes",
    "max_span": "span_minutes",
    "min_main": "main_store_minutes",
    "max_stores": "unique_stores",
    "max_travel": "travel_percent",
    "max_miles": "miles",
    "max_idle": "idle_minutes",
    "max_other": "other_minutes",
    "max_repeats": "repeat_visits",
    "max_unknown": "unclassified_minutes",
}


def _findings(day, events, rows, rules, service, notes, version):
    flags = {}

    def flag(key, text, severity="Review suggested"):
        flags[key] = (text, severity)

    if (
        not events
        and day["covered"] is True
        and day["driving"] is True
        and day["vehicle"]
        and day["expected"] is True
        and day["state"] == "No GPS activity — review"
    ):
        flag("no_activity", "No GPS activity on a covered driving day")
    if any(not e.get("vehicle") or e.get("vehicle_resolved") is False for e in events):
        flag("vehicle", "Vehicle assignment unresolved")
    if any(e.get("employee_id") is None for e in events):
        flag("driver", "Driver unresolved or vehicle-level activity")
    if any(e.get("category") in {"unclassified", "unresolved"} for e in events):
        flag("location", "Unclassified or unresolved location")
    if any(e.get("warnings") for e in events):
        flag("source", _joined(w for e in events for w in e.get("warnings", [])))
    if day["overlap_conflict"]:
        flag("overlap", "Incompatible simultaneous activity")
    if any(day["incomplete_" + key] for key in ("travel", "store", "other", "home", "idle")):
        flag("duration", "Duration incomplete")
    if day["other_technician_visits"]:
        flag("assignment", "Other-technician store activity")
    if day["outside_schedule"]:
        flag("schedule", "Outside the selected schedule")
    checked = False
    for key, value in rules.items():
        if key not in _LIMITS:
            continue
        actual = day[_LIMITS[key]]
        if actual is None or not day["observed"]:
            continue
        checked = True
        if actual < value if key.startswith("min_") else actual > value:
            flag(
                key,
                f'{RULES[key]["label"]} {value} {RULES[key]["unit"]}, measured {actual:.2f}',
                "Outside configured range",
            )
    day["range_status"] = (
        "Outside configured range"
        if any(k in _LIMITS for k in flags)
        else (
            "Review suggested"
            if flags
            else "Within configured range" if checked else "Insufficient data or not applicable"
        )
    )
    day["findings"] = _joined(text for text, _ in flags.values())
    if not flags:
        return
    # An additional supporting upload can update row references without
    # changing the observed facts. Keep a review across such provenance edits.
    facts = [{k: v for k, v in row.items() if k not in {"source", "mapping_version"}} for row in events + rows]
    fingerprint = _digest(
        version, facts, _pick(day, "date", "covered", "expected", "driving", "vehicle", "attendance")
    )
    for key, (text, severity) in flags.items():
        identity = _digest(service, day["date"], _subject(day), key)
        evidence = _digest(identity, fingerprint, text, rules.get(key))
        note = notes.get(identity)
        stale = bool(note and note.get("evidence_id") != evidence)
        yield dict(
            _person(day),
            date=day["date"],
            service=service,
            rule=key,
            finding=text,
            severity=severity,
            finding_id=identity,
            evidence_id=evidence,
            renewed_review=stale,
            status=note["status"] if note and not stale else "Open",
            note=note.get("note") if note else None,
            reviewer=note.get("reviewer") if note else None,
            updated_at=note.get("updated_at") if note else None,
            source=_joined(e.get("source") for e in events),
        )


def _timeline(events, visits, zone, first, last, assignments, schedules, contributions):
    links = {e["id"]: v["session_id"] for v in visits for e in v["events"]}
    inbound = {}
    for visit in visits:
        segment = visit["segment"]
        if segment:
            links[segment["id"]] = visit["session_id"]
            if not segment.get("excluded"):
                inbound[visit["events"][0]["id"]] = segment
    for day, active in sorted(events_by_day(events, first, last, zone).items()):
        left, right = _window(day, day, zone)
        number = 0
        for event in active:
            start, end, minutes = _clip(event, left, right)
            travel, measured, basis = contributions[day][event["id"]]
            trip = event["kind"] == "travel"
            if event["kind"] == "stop":
                number += 1
            yield dict(
                _person(event),
                **_location(event),
                date=str(day),
                kind=event["kind"],
                number=number if event["kind"] == "stop" else None,
                event_id=event["id"],
                source=event.get("source"),
                session_id=links.get(event["id"]),
                start=_local(start, zone),
                end=_local(end, zone),
                minutes=minutes,
                included_travel_minutes=travel,
                included_measured_minutes=measured,
                driving_basis=basis,
                carried_in=event["start"] < left,
                continues=bool(event["end"] and event["end"] > right),
                miles=event.get("miles") if trip and event["start"] >= left else None,
                segment=_segment(event) if trip else None,
                inbound_miles=inbound.get(event["id"], {}).get("miles"),
                excluded=bool(event.get("excluded")),
                idle_minutes=(
                    minutes
                    if event["kind"] == "idle"
                    else (
                        event.get("idle_minutes")
                        if event["start"] >= left and (event["end"] or event["start"]) <= right
                        else None
                    )
                ),
                match=event.get("match"),
                match_reason=event.get("match_reason"),
                source_quality=_joined(event.get("warnings", [])),
                profile_id=event.get("profile_id"),
                mapping_version=event.get("mapping_version"),
                incomplete_duration=minutes is None,
                **_relationships(event, str(day), assignments, schedules),
            )


def _indexed_service(rows, service):
    return _index([r for r in rows or [] if r.get("service", service) == service], lambda r: r["store_id"])


def analyze(
    events,
    start,
    end,
    timezone,
    *,
    rules=None,
    days=None,
    schedules=None,
    assignments=None,
    notes=None,
    reported_hours=None,
    coverage=None,
    exclude_commute=False,
    today=None,
    service="PMT",
    gap_minutes=5,
):
    """Return JSON-compatible report rows from already authorized, normalized inputs.

    Callers provide boundary events beyond the requested window for session
    continuity. Do not filter raw events by location before resolving visits.
    """
    first, last, zone = _date(start), _date(end), ZoneInfo(timezone)
    if first > last:
        raise ValueError("Choose an end date on or after the start date.")
    today = _date(today) if today else datetime.now(zone).date()
    rules = validate_rules(rules or {})
    version = _digest(FINDING_VERSION, gap_minutes, rules, timezone, service, exclude_commute)
    assignments = _indexed_service(assignments, service)
    schedules = _indexed_service(schedules, service)
    left, right = _window(first, last, zone)
    normalized = _normalize(events)
    _commutes(normalized, zone, exclude_commute)
    visits = [v for v in _sessions(normalized, gap_minutes) if _intersects(v, left, right)]
    events = [e for e in normalized if _intersects(e, left, right)]
    days = [d for d in days or [] if first <= _date(d["date"]) <= last]
    hours = [r for r in reported_hours or [] if first <= _date(r["date"]) <= last]
    latest = {n["finding_id"]: n for n in notes or []}
    groups = _index(events, _subject)
    calendars = _index((d for d in days if not d.get("coverage_only")), _subject)
    sessions = _index(visits, _subject)
    by_hours = _index(hours, _subject)
    findings, subjects = [], []
    exclusions = defaultdict(dict)
    for subject in sorted(groups.keys() | calendars.keys() | by_hours.keys(), key=str):
        records = groups[subject]
        calendar = calendars[subject]
        example = (records or calendar or by_hours[subject])[0]
        calendar_dates = {str(c["date"]) for c in calendar}
        for day, active, rows in _day_rows(
            first,
            last,
            records,
            sessions[subject],
            zone,
            rules,
            assignments,
            schedules,
            calendar,
            by_hours[subject],
        ):
            if calendar and not active and day["date"] not in calendar_dates and "reported_hours" not in day:
                continue
            example_today = (
                active[0] if active else next((d for d in calendar if str(d["date"]) == day["date"]), example)
            )
            day.update(_person(example_today))
            day["attribution"] = _joined(e.get("attribution") for e in active)
            day["vehicle"] = _joined(e.get("vehicle") for e in active) or _joined(
                d.get("vehicle") for d in calendar if str(d["date"]) == day["date"]
            )
            findings.extend(_findings(day, active, rows, rules, service, latest, version))
            if active and day["travel_percent"] is None:
                exclusions[day["date"]][subject] = day["driving_basis"]
            subjects.append(day)
    by_date = _index(findings, lambda r: r["date"])
    daily = []
    contributions = defaultdict(dict)
    for day, active, rows in _day_rows(
        first,
        last,
        events,
        visits,
        zone,
        rules,
        assignments,
        schedules,
        days,
        hours if len(groups.keys() | calendars.keys() | by_hours.keys()) <= 1 else [],
        contributions,
        exclusions,
    ):
        flags = by_date[day["date"]]
        day["findings"] = _joined(f["finding"] for f in flags)
        day["range_status"] = (
            "Outside configured range"
            if any(f["rule"] in _LIMITS for f in flags)
            else (
                "Review suggested"
                if flags
                else (
                    "Within configured range"
                    if active and any(day[_LIMITS[k]] is not None for k in rules if k in _LIMITS)
                    else "Insufficient data or not applicable"
                )
            )
        )
        daily.append(day)
    details = _visit_rows(visits, left, right, zone, rules, assignments, schedules)
    stores = [r for r in details if r["store_id"] is not None]
    others = [r for r in details if r["store_id"] is None and r["category"] != "home"]
    reports = _daily_tables(daily)
    schedule_coverage = _schedule_coverage(days) if schedules else {}
    overview, evidence = _summary(
        first, last, zone, events, visits, daily, assignments, schedules, rules, today, version, schedule_coverage
    )
    summary, visitors = store_tables(stores, rules, events, left, right)
    other_summary = list(_location_summary(others, rules))
    periods = {}
    for name in ("weekly", "monthly"):
        periods[name] = [
            (
                overview
                if (a, b) == (first, last)
                else _summary(a, b, zone, events, visits, daily, assignments, schedules, rules, today, version, schedule_coverage)[0]
            )
            for a, b in _periods(first, last, name == "monthly")
        ]
    comparisons = []
    for subject, dates in _index(subjects, _subject).items():
        assigned = {
            key: matching
            for key, items in schedules.items()
            if (matching := [s for s in items if any(_applies(s, d) for d in dates)])
        }
        result = _summary(
            first,
            last,
            zone,
            groups[subject],
            sessions[subject],
            dates,
            assignments,
            assigned,
            rules,
            today,
            version,
            _schedule_coverage(calendars[subject]) if assigned else {},
        )[0]
        result.update(
            _pick(dates[0], "employee", "employee_id", "team_id"), vehicle=_joined(d["vehicle"] for d in dates)
        )
        comparisons.append(result)
    reports.update(periods)
    reports.update(
        {
            "gps.overview": [overview],
            "gps.schedule_comparison": evidence,
            "gps.history": periods["monthly"],
            "gps.coverage": _coverage(coverage, events, overview),
            "comparison": comparisons,
            "gps.store_summary": summary,
            "gps.repeat_visits": [r for r in summary if r["repeat_visits"]],
            "gps.supply_stops": [r for r in other_summary if r["category"] in {"supplier", "warehouse"}],
            "other_summary": other_summary,
            "store_subjects": visitors,
            "gps.daily_activity": daily,
            "gps.visit_details": stores,
            "gps.other_stops": others,
            "gps.short_visits": [r for r in stores if r["short"] and not r["carried_in"]],
            "gps.other_assignments": stores,
            "gps.review_flags": findings,
            "gps.management_notes": notes or [],
            "gps.missing_dates": [r for r in subjects if not r["observed"]],
            "timeline": list(_timeline(events, visits, zone, first, last, assignments, schedules, contributions)),
            "by_subject": subjects,
        }
    )
    return reports


def _schedule_coverage(days):
    """Index declared coverage independently for each eligible assignment scope."""
    index = defaultdict(dict)
    for row in days:
        day = str(row["date"])
        scopes = [("all", None)]
        for field in ("employee_id", "team_id"):
            if row.get(field) is not None:
                scopes.append((field, row[field]))
        for scope in scopes:
            dates = index[scope]
            # A complete feed for a selected truck need not cover the whole assignment.
            limited = row.get("limited_vehicle") or (scope[0] != "employee_id" and row.get("limited_team_vehicle"))
            if limited:
                dates[day] = "limited"
            elif dates.get(day) != "limited":
                if row.get("covered") is True:
                    dates.setdefault(day, "covered")
                else:
                    dates[day] = "missing"
    return index


def _evidence(schedules, visits, first, last, zone, rules, today, coverage):
    by_store = _index(visits, lambda v: v["events"][0].get("store_id"))
    threshold = rules.get("qualifying")
    rows = []
    for store, entries in schedules.items():
        for item in entries:
            start, end = _date(item["start"]), _date(item["end"])
            if end < first or start > last:
                continue
            left, right = _window(max(first, start), min(last, end), zone)
            matches = [v for v in by_store[store] if _applies(item, v) and _intersects(v, left, right)]
            qualifying, sources, measured = [], [], []
            incomplete = False
            for visit in matches:
                evidence = [e for e in visit["events"] if _intersects(e, left, right)]
                if not evidence:
                    continue
                minutes, missing = _measure(evidence, left, right)
                incomplete |= bool(missing)
                sources.extend(e.get("source") for e in evidence)
                measured.append(minutes)
                if threshold is not None and minutes is not None and minutes >= threshold and not missing:
                    qualifying.append(visit["session_id"])
            scopes = [(field, item[field]) for field in ("employee_id", "team_id") if item.get(field) is not None]
            eligible = [coverage.get(scope, {}) for scope in scopes or [("all", None)]]
            window_days = (end - start).days + 1
            covered_days = limited_days = 0
            for day in _dates(max(first, start), min(last, end)):
                states = [dates.get(str(day)) for dates in eligible]
                if "limited" in states:
                    limited_days += 1
                elif all(state == "covered" for state in states):
                    covered_days += 1
            description = f"{covered_days} of {window_days} {'day' if window_days == 1 else 'days'}"
            if limited_days:
                description += f" · Vehicle filter limits {limited_days} {'day' if limited_days == 1 else 'days'}"
            if incomplete:
                description += " · Unknown visit duration"
            if qualifying:
                status = "Qualifying evidence"
            elif threshold is None:
                status = "Qualification rule disabled"
            elif end >= today:
                status = "Pending scheduled work"
            elif incomplete or covered_days < window_days:
                status = "Evidence coverage insufficient"
            else:
                status = "No qualifying evidence"
            rows.append(
                dict(
                    item,
                    evidence=status,
                    status=status,
                    window_days=window_days,
                    covered_days=covered_days,
                    limited_days=limited_days,
                    coverage=description,
                    qualifying_sessions=len(qualifying) if threshold is not None else None,
                    session_ids=_joined(qualifying),
                    minutes=_stat(measured),
                    source=_joined(sources),
                    threshold_minutes=threshold,
                )
            )
    return rows


def _summary(first, last, zone, events, visits, daily, assignments, schedules, rules, today, version, schedule_coverage):
    left, right = _window(first, last, zone)
    daily = [r for r in daily if str(first) <= r["date"] <= str(last)]
    active = [e for e in events if _intersects(e, left, right)]
    included = [v for v in visits if _intersects(v, left, right)]
    rows = _visit_rows(included, left, right, zone, rules, assignments, schedules)
    stores = [r for r in rows if r["store_id"] is not None]
    other = [r for r in rows if r["category"] not in {"store", "home"} and not r["carried_in"]]
    observed = sum(d["observed"] for d in daily)
    valid = [d for d in daily if d["travel_percent"] is not None]
    stats = _times(active, left, right)
    travel = _stat(d.get("included_travel_minutes", d["travel_minutes"]) for d in valid)
    measured = _stat(d.get("included_measured_minutes", d["measured_minutes"]) for d in valid)
    stats["travel_percent"] = _ratio(travel, measured, 100)
    partial_days = sum(bool(d.get("partly_included")) for d in valid)
    if partial_days:
        stats["denominator_basis"] = "Eligible drivers or vehicles only"
    elif len(valid) != observed:
        stats["denominator_basis"] = "Available days with a measured denominator" if valid else "Unavailable"
    stats.pop("driving_basis")
    metrics = _store_metrics(stores, rules)
    evidence = _evidence(schedules, included, first, last, zone, rules, today, schedule_coverage)
    scheduled = {s["store_id"] for s in evidence}
    seen = {s["store_id"] for s in evidence if s["qualifying_sessions"]}
    summary = dict(
        start=str(first),
        end=str(last),
        observed_days=observed,
        expected_days=(
            sum(bool(d["expected"]) for d in daily) if any(d["expected"] is not None for d in daily) else None
        ),
        covered_days=sum(bool(d["covered"]) for d in daily),
        review_days=sum(bool(d["findings"]) for d in daily),
        other_stops=len(other),
        supply_stops=sum(r["category"] in {"supplier", "warehouse"} for r in other),
        miles_per_day=_ratio(stats["miles"], observed),
        miles_per_visit=_ratio(stats["miles"], metrics["qualifying_visits"]),
        high_miles=_stat((d["miles"] for d in daily), max),
        low_miles=_stat((d["miles"] for d in daily), min),
        average_span_minutes=_stat((d["span_minutes"] for d in daily), mean),
        average_idle_minutes=_ratio(stats["idle_minutes"], observed),
        highest_idle_minutes=_stat((d["idle_minutes"] for d in daily), max),
        days_above_idle=(
            sum(d["idle_minutes"] is not None and d["idle_minutes"] > rules["max_idle"] for d in daily)
            if "max_idle" in rules
            else None
        ),
        travel_percent_days=len(valid),
        partly_included_days=partial_days,
        travel_ratio_minutes=travel,
        denominator_minutes=measured,
        scheduled_stores=len(scheduled),
        scheduled_with_evidence=len(seen) if "qualifying" in rules else None,
        scheduled_without_evidence=len(scheduled - seen) if "qualifying" in rules else None,
        schedule_percent=_ratio(len(seen), len(scheduled), 100) if "qualifying" in rules else None,
        assigned_percent=_ratio(metrics["assigned_visits"], metrics["visits"], 100) if assignments else None,
        attribution=_joined(e.get("attribution") for e in active),
        metric_version=VERSION,
        rule_version=version,
        source_profile=_joined(e.get("profile_id") for e in active),
        source_quality=_joined(w for e in active for w in e.get("warnings", [])),
        unresolved_locations=sum(
            e["kind"] == "stop" and e.get("category") in {"unclassified", "unresolved"} for e in active
        ),
        **metrics,
        **stats,
    )
    return summary, evidence


def store_tables(stores, rules, events, left, right, *, returns_only=False):
    """Keep elapsed presence distinct from the sum of individual sessions."""
    presence = defaultdict(list)
    for event in events:
        if event["kind"] == "stop" and event.get("store_id") is not None:
            a, b, measurement = _clip(event, left, right)
            if measurement is not None and b is not None:
                presence[event["store_id"]].append((a, b))
    summary = list(_location_summary(stores, rules))
    for row in summary:
        intervals = presence[row["store_id"]]
        row["elapsed_presence_minutes"] = _union(intervals) if intervals else None
    visitors = [
        dict(row, **_person(group[0]))
        for group in _index(stores, lambda r: (_subject(r), r["vehicle"], r["store_id"])).values()
        for row in _location_summary(group, rules)
    ]
    if returns_only:
        # The first arrival was removed already, before grouping.
        for row in summary + visitors:
            row["repeat_visits"] = row["visits"]
    return summary, visitors


def selected_stores(rows, timeline, events, first, last, zone, rules, returns_only):
    """Measure the original intervals for matching sessions, once per vehicle or person."""
    sessions = {r["session_id"] for r in rows}
    ids = {e["event_id"] for e in timeline if e["session_id"] in sessions and e["kind"] == "stop"}
    stops = _normalize(e for e in events if str(e["id"]) in ids)
    left, right = _window(first, last, zone)
    summary, visitors = store_tables(rows, rules, stops, left, right, returns_only=returns_only)
    minutes, missing = _measure(stops, left, right)
    stats = _store_metrics(rows, rules)
    if returns_only:
        stats.update(repeat_visits=stats["visits"], stores_revisited=stats["unique_stores"])
        if stats["main_store_returns"] is not None and stats["visits"]:
            stats["main_store_returns"] += 1
    # Travel and schedule denominators remain period-wide, so do not divide
    # the full mileage by a subset of arrivals.
    stats.update(store_minutes=minutes, incomplete_store=missing, miles_per_visit=None,
                 assigned_percent=_ratio(stats["assigned_visits"], stats["visits"], 100))
    return summary, visitors, stats


def _location_summary(details, rules):
    groups = _index(
        details, lambda d: (d["store_id"], d["category"], d["location"] if d["store_id"] is None else None)
    )
    for rows in groups.values():
        first = rows[0]
        dates = Counter(r["date"] for r in rows if not r["carried_in"])
        visits = _visits(rows, rules)
        yield dict(
            _pick(first, "store_id", "store_number", "location", "address", "address_status", "category", "lat", "lon"),
            **visits,
            repeat_visits=max(0, visits["visits"] - 1),
            distinct_dates=len(dates),
            first_date=min(dates, default=None),
            last_date=max(dates, default=None),
            multiple_days=sum(n > 1 for n in dates.values()),
            minutes=_stat(r["minutes"] for r in rows),
            travel_minutes=_stat(r["travel_minutes"] for r in rows),
            miles=_stat(r["miles"] for r in rows),
            vehicles=_joined(r["vehicle"] for r in rows),
            employees=_joined(r["employee"] for r in rows),
            assignment=_joined(r.get("assignment") for r in rows),
            assignment_basis=_joined(r.get("assignment_basis") for r in rows),
            schedule=_joined(r.get("schedule") for r in rows),
            outside_schedule=sum(r.get("schedule") not in {None, "Unavailable", "Scheduled"} for r in rows),
            completion=_joined(r.get("completion") for r in rows),
        )


def _periods(first, last, month):
    while first <= last:
        boundary = (
            (first.replace(day=28) + timedelta(days=4)).replace(day=1)
            if month
            else first + timedelta(days=7 - first.weekday())
        )
        yield first, min(boundary - DAY, last)
        first = boundary


def _coverage(coverage, events, summary):
    raw = dict(
        events=len(events),
        vehicles=_joined(e.get("vehicle") for e in events),
        matched_employees=len({e.get("employee_id") for e in events if e.get("employee_id") is not None}),
        unresolved_drivers=len(
            {e.get("driver") or e.get("vehicle") for e in events if e.get("employee_id") is None}
        ),
        unresolved_locations=sum(
            e["kind"] == "stop" and e.get("category") in {"unclassified", "unresolved"} for e in events
        ),
        warnings=_joined(w for e in events for w in e.get("warnings", [])),
        unresolved_vehicles=len({e.get("vehicle") for e in events if not e.get("vehicle_resolved", True)}),
        ambiguous_matches=sum(e.get("match") == "Ambiguous" for e in events),
        **_pick(
            summary,
            "start",
            "end",
            "observed_days",
            "expected_days",
            "covered_days",
            "incomplete_miles",
            "incomplete_travel",
            "incomplete_store",
            "incomplete_other",
            "metric_version",
            "rule_version",
            "source_profile",
        ),
    )
    return [dict(scope="Selected period", **raw), *(coverage or [])]


def _daily_tables(daily):
    fields = {
        "start_finish": "first_recorded_activity last_recorded_activity first_departure last_arrival home_base_departure "
        "home_base_return first_store_arrival last_store_departure span_minutes reported_hours difference_hours",
        "concentration": "unique_stores visits short_visits main_store main_store_tie main_store_minutes "
        "longest_main_minutes main_store_returns other_stores other_store_minutes store_changes "
        "concentration_percent travel_minutes miles",
        "travel_store_time": "driving_basis travel_minutes store_minutes other_minutes home_minutes unclassified_minutes "
        "idle_minutes measured_minutes unmeasured_gap_minutes travel_percent denominator_basis idle_percent overlap_conflict incomplete_travel "
        "incomplete_store incomplete_other",
        "mileage": "miles incomplete_miles route_review route_comparison travel_minutes travel_percent idle_minutes store_minutes "
        "unique_stores visits qualifying_visits repeat_visits store_changes "
        "outbound_commute_minutes outbound_commute_miles inbound_commute_minutes inbound_commute_miles "
        "store_to_store_minutes store_to_store_miles supply_minutes supply_miles "
        "other_segment_minutes other_segment_miles unknown_segment_minutes unknown_segment_miles",
    }
    return {
        "gps." + key: [_pick(d, "date", "state", *values.split()) for d in daily] for key, values in fields.items()
    }
