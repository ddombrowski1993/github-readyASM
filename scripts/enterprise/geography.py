"""Check the synthetic national geography, scheduling calendar and local forecast dates offline."""
import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import directory, events, lab

# This is a scenario mapping for the represented markets. It must not be used to
# infer the civil time zone of an arbitrary address in a state with several zones.
MARKET_OFFSETS = {
    "America/New_York": "CT DC DE FL GA MA MD ME NC NH NJ NY OH PA RI SC VA VT WV",
    "America/Chicago": "AL AR IA IL KS LA MN MO MS ND NE OK SD TX WI",
    "America/Denver": "CO MT NM UT WY",
    "America/Los_Angeles": "CA NV OR WA",
    "America/Phoenix": "AZ",
    "America/Detroit": "MI",
    "America/Indiana/Indianapolis": "IN",
    "America/Kentucky/Louisville": "KY",
    "America/Boise": "ID",
}
ZONE = {state: name for name, states in MARKET_OFFSETS.items() for state in states.split()}
REFERENCE_STATES = {
    "New York": "NY", "Detroit": "MI", "Louisville": "KY", "Indianapolis": "IN", "Boise": "ID",
    "Chicago": "IL", "Denver": "CO", "Phoenix": "AZ", "Los Angeles": "CA",
}
# Broad ZIP area controls for this sample, never a delivery or boundary check.
ZIP_LEADS = {
    "0": "CT MA ME NH NJ RI VT", "1": "DE NY PA", "2": "DC MD NC SC VA WV",
    "3": "AL FL GA MS TN", "4": "IN KY MI OH", "5": "IA MN MT ND SD WI",
    "6": "IL KS MO NE", "7": "AR LA OK TX", "8": "AZ CO ID NM NV UT WY", "9": "CA OR WA",
}
OHIO = "Cleveland Mentor Akron Canton Mansfield Wooster Columbus Dayton Cincinnati".split()
DAY = timedelta(days=1)
UTC = timezone.utc


def market_zone(city, state):
    if state == "TN":
        return "America/New_York" if city in {"Knoxville", "Chattanooga"} else "America/Chicago"
    return ZONE[state]


def distance(a, b):
    """Great-circle distance in kilometers, independent of the application routing code."""
    lat, lon = map(math.radians, a)
    x, y = map(math.radians, b)
    cosine = math.sin(lat)*math.sin(x) + math.cos(lat)*math.cos(x)*math.cos(lon-y)
    return 6371.0088 * math.acos(max(-1, min(1, cosine)))


def external_controls(zone_file):
    def degrees(dms):
        return int(dms[:-4]) + int(dms[-4:-2])/60 + int(dms[-2:])/3600

    result = {}
    for line in zone_file.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        countries, coords, name, *_ = line.split("\t")
        city = name.split("/")[-1].replace("_", " ")
        if "US" not in countries.split(",") or city not in REFERENCE_STATES:
            continue
        state = REFERENCE_STATES[city]
        assert market_zone(city, state) == name
        north, west = coords.removeprefix("+").split("-")
        assert len(north) == 6 and len(west) == 7
        result[city.lower(), state] = (degrees(north), -degrees(west))
    assert len(result) == len(REFERENCE_STATES)
    return result


def location_issue(row, centers):
    if not row.get("address", "").strip():
        return "missing address"
    x, y = row.get("latitude"), row.get("longitude")
    if x is None or y is None:
        return "missing point"
    if not (24 <= x <= 50 and -125 <= y <= -66):
        return "outside continental screen"
    key = row["city"].lower(), row["state"]
    if key not in centers or distance((x, y), centers[key]) > 7:
        return "city mismatch"
    zipcode = row["zip"]
    if not re.fullmatch("[0-9]{5}", zipcode) or row["state"] not in ZIP_LEADS[zipcode[0]].split():
        return "ZIP review"
    return None


def inspect(rows, controls, centers, grid):
    states, markets, zones, near, review = Counter(), Counter(), Counter(), Counter(), Counter()
    exact, rounded, reference = Counter(), Counter(), defaultdict(list)
    offsets, examples, ohio = [], {}, {}
    for row in rows:
        city, state = row["city"], row["state"]
        key = city.lower(), state
        assert not location_issue(row, centers), (row["store_number"], location_issue(row, centers))
        point = row["latitude"], row["longitude"]
        exact[point] += 1
        rounded[tuple(round(a, 4) for a in point)] += 1
        states[state] += 1
        label = city + ", " + state
        markets[label] += 1
        zones[market_zone(city, state)] += 1
        radius = distance(point, centers[key])
        offsets.append(radius)
        if key in controls:
            reference[label].append(distance(point, controls[key]))
        if state == "OH" and city in OHIO:
            ohio[city] = markets[label]
        # A nearer place in another state warrants a boundary check. Place
        # centroids do not describe municipal or state polygons.
        x, y = (math.floor(a * 10) for a in point)
        candidates = [v for i in range(x-1, x+2) for j in range(y-1, y+2)
                      for v in grid.get((i,j), ()) if v[1] != state]
        if candidates:
            km, town, other = min((distance(point, coords), c, s) for c, s, coords in candidates)
            if km <= 5:
                near[label] += 1
            if km < radius:
                review[label] += 1
                if label not in examples or km < examples[label][0]:
                    examples[label] = (round(km, 2), row["store_number"], town + ", " + other)
    assert sum(exact.values()) == len(exact) == len(rows)
    assert set(ohio) == set(OHIO)
    assert len(reference) == len(controls)
    assert all(max(v) <= 12 for v in reference.values())
    offsets.sort()
    return dict(stores=len(rows), states=states, markets=len(markets), ohio=ohio, zones=zones,
                unique_points=len(exact), shared_rounded_points=sum(v>1 for v in rounded.values()),
                median_km=round(offsets[len(offsets)//2], 2), max_km=round(offsets[-1], 2),
                external_reference={k:[len(v), round(max(v),2)] for k,v in reference.items()},
                near_other_state=near, closer_to_other_state=review, examples=examples)


def import_checks(rows):
    from src import imports

    totals = Counter()
    for index, row in enumerate(rows, start=2):
        n = row["store_number"]
        for value in (n, " " + n + " ", float(n), "Store #" + n):
            assert imports.clean_store_number(value) == n
            totals["normalized"] += 1
        x, y = row["latitude"], row["longitude"]
        imports.validate_import_location(x, y, index)
        imports.validate_store_axes(row["state"], x, y, row_number=index)
        totals["valid"] += 1
        try:
            imports.validate_import_location(y, x, index)
            imports.validate_store_axes(row["state"], y, x, row_number=index)
        except ValueError as exc:
            key = "global_limit" if y < -90 else "state_aware"
            if key == "state_aware":
                assert "reversed" in str(exc).lower()
            totals[key] += 1
        else:
            raise AssertionError(("reversed pair accepted", n, row["state"]))
    for spelling in ("dc", " District of Columbia "):
        try:
            imports.validate_store_axes(spelling, -77.04, 38.91)
        except ValueError as exc:
            assert "reversed" in str(exc).lower()
            totals["dc_variants"] += 1
        else:
            raise AssertionError(("reversed pair accepted", spelling))
    return totals


def geography(seed, zone_file):
    controls = external_controls(zone_file)
    centers, grid = {}, defaultdict(list)
    with Path("data/us_city_anchors.csv").open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            city, state = row["city"].lower(), row["state"]
            point = float(row["latitude"]), float(row["longitude"])
            centers[city, state] = point
            grid[tuple(math.floor(v * 10) for v in point)].append((city, state, point))
    initial, extra, employees, teams, multi, crossing = [], [], set(), set(), [], []
    config = dict(directory=dict(size=500, seed=seed, pmt=13, teams=4, bet=8, calibration=5),
                  areas=30, turnover=True, openings=30)
    for area in range(30):
        people, labels, stores = directory.roster(area, **config["directory"])
        employees.update(p["employee_number"] for p in people)
        teams.update(labels)
        assert Counter(p["role"] for p in people) == {"PMT":13, "Calibration":5, "Brand Enhancement":8}
        for key, expected in (("assigned_pmt", [38]*7+[39]*6), ("assigned_calibration", [100]*5),
                              ("brand_team", [104]+[132]*3)):
            assert sorted(Counter(s[key] for s in stores).values()) == expected
        names = {market_zone(s["city"], s["state"]) for s in stores}
        if len(names) > 1:
            multi.append(area+1)
        if any(len({datetime(2028,m,15,tzinfo=ZoneInfo(z)).utcoffset() for z in names}) > 1 for m in (1,7)):
            crossing.append(area+1)
        initial.extend(stores)
        extra.extend(events.growth(area, config))
    assert len(employees) == 780 and len(teams) == 120
    assert len(initial) == 15000 and len(extra) == 900
    numbers = {r["store_number"] for r in initial+extra}
    assert len(numbers) == 15900 and all(re.fullmatch("[1-9][0-9]{4}", n) for n in numbers)
    first = initial[0]
    probes = [
        (dict(latitude=None), "missing point"), (dict(latitude=91), "outside continental screen"),
        (dict(latitude=first["longitude"], longitude=first["latitude"]), "outside continental screen"),
        (dict(latitude=34.05, longitude=-118.24), "city mismatch"), (dict(address=""), "missing address"),
        (dict(zip="90012"), "ZIP review"), (dict(state="WA"), "city mismatch"),
    ]
    for change, expected in probes:
        assert location_issue(dict(first, **change), centers) == expected
    assert len({(r["city"], r["state"]) for r in initial}) == 120
    assert set(r["state"] for r in initial) == set(ZONE) | {"TN"}
    return dict(seed=seed, employees=len(employees), teams=len(teams), multi_zone_areas=multi,
                multiple_offsets=crossing, import_checks=import_checks(initial+extra),
                negative_controls=len(probes), initial=inspect(initial, controls, centers, grid),
                growth=inspect(initial+extra, controls, centers, grid))


def calendar_checks():
    from src import react_snow, scheduler

    begin, end = date(2027,1,1), date(2029,1,1)
    days = [begin + i*DAY for i in range((end-begin).days)]
    assert len(days) == 731 and days.count(date(2028,2,29)) == 1
    # Literal dates derived from the application's documented company policy.
    holidays = {date.fromisoformat(v) for v in (
        "2027-01-01 2027-01-18 2027-05-31 2027-07-04 2027-11-25 2027-11-26 2027-12-24 2027-12-25 "
        "2028-01-01 2028-01-17 2028-05-29 2028-07-04 2028-11-23 2028-11-24 2028-12-24 2028-12-25 "
        "2029-01-01").split()}
    workdays = {}
    for label, allowed in {"weekdays":[0,1,2,3,4], "BET":[0,3], "Calibration":[0,1,3]}.items():
        expected = [d for d in days+[end] if d.weekday() in allowed and d not in holidays]
        names = ["Monday","Tuesday","Wednesday","Thursday","Friday"]
        assert scheduler.work_dates(begin, end, [names[n] for n in allowed]) == expected
        workdays[label] = len(expected)
    assert scheduler.work_dates(date(2028,2,29), date(2028,2,29), ["Tuesday"]) == [date(2028,2,29)]
    transitions = {date(2027,3,14):23, date(2027,11,7):25, date(2028,3,12):23, date(2028,11,5):25}
    checks, lengths, coverage = 0, Counter(), Counter()
    for name in sorted(set(ZONE.values())):
        zone = ZoneInfo(name)
        for day in days:
            midnight = datetime.combine(day, datetime.min.time(), tzinfo=zone)
            length = ((midnight+DAY).astimezone(UTC)-midnight.astimezone(UTC)).total_seconds()/3600
            expected = 24 if name == "America/Phoenix" else transitions.get(day, 24)
            assert length == expected, (name, day, length)
            lengths[int(length)] += 1
            now = midnight.replace(hour=23, minute=30).astimezone(UTC)
            # Half-hour samples determine the included dates independently of
            # the production check, which intersects midnight boundaries.
            dates = sorted({str((now+timedelta(minutes=i*30)).astimezone(zone).date()) for i in range(48)})
            interval = dict(validTime=now.isoformat()+"/PT24H", value=3)
            result = react_snow.outlook(dict(uom="wmoUnit:in", values=[interval]), now, zone, days=1)
            assert result["covered_days"] == dates and result["complete"], (name, day, result)
            assert result["alerts"][0]["day"] == str((now+DAY).astimezone(zone).date())
            coverage[len(dates)] += 1
            checks += 1
    return dict(days=len(days), workdays=workdays, zone_days=checks, hours=lengths, dates_in_outlook=coverage,
                month_ends=sum(d.month != (d+DAY).month for d in days),
                quarter_ends=sum(d.month in (3,6,9,12) and d.month != (d+DAY).month for d in days),
                week_ends=sum(d.weekday() == 6 for d in days))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20270101)
    parser.add_argument("--zones", type=Path, default=Path("/usr/share/zoneinfo/zone1970.tab"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("Use a Python interpreter with assertions enabled")
    lab.isolate()
    print(json.dumps(dict(geography=geography(args.seed, args.zones), calendar=calendar_checks()), indent=2))
