"""Read-only store snowfall outlook for Weather. Cache only public forecasts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from functools import lru_cache
from http.client import HTTPException
import json
import math
import re
from threading import Lock
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY = timedelta(hours=24)
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="snow")
_LOCKS = [Lock() for _ in range(64)]
_retry_after = 0.0


def _fetch(path):
    global _retry_after
    if time.monotonic() < _retry_after:
        raise OSError("Weather service busy")
    request = Request("https://api.weather.gov/" + path, headers={
        "User-Agent": "FieldPlanner/2.0 (https://github.com/ddombrowski1993/github-readyASM)",
        "Accept": "application/geo+json",
    })
    try:
        with urlopen(request, timeout=6) as response:
            payload = json.load(response)
            return payload["properties"], payload.get("geometry")
    except HTTPError as exc:
        if exc.code in (429, 503):
            _retry_after = time.monotonic() + 60
        raise


@lru_cache(maxsize=12000)
def _public_data(path, period):
    # Time buckets expire point lookups daily and grid forecasts every half hour.
    data, geometry = _fetch(path)
    if path.startswith("points/"):
        office, x, y = data["gridId"], data["gridX"], data["gridY"]
        if not re.fullmatch("[A-Z0-9]{3}", office) or type(x) is not int or type(y) is not int:
            raise ValueError("Invalid weather grid")
        nearby = (data.get("relativeLocation") or {}).get("properties", {})
        return f"gridpoints/{office}/{x},{y}", ZoneInfo(data["timeZone"]), nearby.get("city"), nearby.get("state")
    return data["snowfallAmount"], _instant(data["updateTime"]), geometry


def _cached(path, seconds):
    with _LOCKS[hash(path) % len(_LOCKS)]:
        return _public_data(path, int(time.time() // seconds))


def _instant(text):
    stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing forecast timezone")
    return stamp.astimezone(timezone.utc)


def _period(text):
    start, duration = text.split("/")
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", duration)
    if not match:
        raise ValueError("Invalid forecast period")
    days, hours, minutes = map(int, match.groups("0"))
    start = _instant(start)
    end = start + timedelta(days=days, hours=hours, minutes=minutes)
    if end <= start:
        raise ValueError("Empty forecast period")
    return start, end


def outlook(layer, now, zone, days=7, extend=None):
    """Aggregate whole snowfall periods only. Never apportion a total across midnight."""
    unit = {"wmoUnit:mm": Decimal("25.4"), "wmoUnit:cm": Decimal("2.54"),
            "wmoUnit:in": Decimal(1)}[layer["uom"]]
    until = now + days * DAY
    intervals, last_period = [], now
    for record in layer["values"]:
        start, end = _period(record["validTime"])
        if end <= now or start >= until:
            continue
        last_period = max(last_period, end)
        value = record["value"]
        if not isinstance(value, (float, int)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
            continue
        if end - start > DAY and value:
            continue
        intervals.append((start, end, Decimal(str(value))))
    if not intervals:
        raise ValueError("No current snowfall forecast")

    # A model may extend a usable local outlook. Never overwrite a local
    # period, fill an internal gap or double-count an overlapping interval.
    local_end = max(end for _, end, _ in intervals)
    model_run = None
    try_model = extend is not None and now + DAY <= local_end and last_period < until
    if try_model:
        model = extend()
        if model:
            run, periods = model
            for start, end, millimeters in periods:
                if last_period <= start < until:
                    intervals.append((start, end, millimeters * unit / Decimal("25.4")))
                    model_run = run

    events, window = [], []
    previous = None
    boundary = False
    gaps = []
    for start, end, amount in sorted(intervals):
        if previous and start < previous:
            raise ValueError("Overlapping forecast periods")
        if start > (previous or now):
            gaps.append((previous or now, start))
            window.clear()
        previous = min(end, until)
        if end > until:
            # An amount is only known by the end of its period. Don't assign
            # snowfall from beyond the selected outlook to an earlier hour.
            boundary = bool(amount)
            continue
        if not amount:
            continue
        window = [item for item in window if end - item[0] <= DAY]
        window.append((start, amount))
        total = sum(item[1] for item in window)
        if total < 2 * unit:
            continue
        # Merge overlapping qualifying windows. Retain the first crossing and peak.
        first = window[0][0]
        if not events or first >= events[-1]["through"]:
            events.append(dict(trigger=end, peak=0))
        event = events[-1]
        event["through"] = end
        if total > event["peak"]:
            event.update(peak=total, start=first, end=end)
    def local(stamp):
        return stamp.astimezone(zone).strftime("%a, %b %d · %I:%M %p %Z")

    # Offices publish different horizons. A continuous three-day outlook is
    # sufficient for the next 24 hours, but says nothing about a later storm.
    next24 = previous >= now + DAY and not any(start < now + DAY for start, _ in gaps)
    note = None
    if not next24 and not gaps:
        note = "Less than 24 hours available · Ends " + local(previous)
    elif gaps:
        start, end = gaps[0]
        note = ("Forecast begins " + local(end) if start == now else
                "Missing forecast from " + local(start) + " to " + local(end))
        if len(gaps) > 1:
            note += f" · {len(gaps)} gaps"

    # Compute local-day boundaries in the store's zone, including DST changes.
    # Require coverage of all hours inside the selected outlook for that day.
    midnight = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    covered_days = []
    # A 24-hour outlook can touch three local dates during spring forward.
    last_date = (until - timedelta(microseconds=1)).astimezone(zone).date()
    for i in range((last_date - midnight.date()).days + 1):
        day = midnight + i * DAY
        start = max(now, day.astimezone(timezone.utc))
        end = min(until, (day + DAY).astimezone(timezone.utc))
        if start < end <= previous and not any(a < end and b > start for a, b in gaps):
            covered_days.append(day.date().isoformat())
    alerts = []
    for event in events:
        total = event["peak"]
        alerts.append({
            "level": "red" if total >= 4 * unit else "orange" if total >= 3 * unit else "yellow",
            # Do not round a sub-threshold amount up into the next band.
            "inches": str((total / unit).quantize(Decimal("0.01"), rounding=ROUND_DOWN)).rstrip("0").rstrip("."),
            "day": event["trigger"].astimezone(zone).date().isoformat(),
            "by": local(event["trigger"]), "order": event["trigger"].timestamp(),
            "start": local(event["start"]), "end": local(event["end"]),
            "estimate": event["end"] > local_end,
        })
    return {
        "alerts": alerts, "partial": bool(note), "coverage_note": note, "next24": next24,
        "covered_days": covered_days, "through": local(previous),
        "through_day": (previous - timedelta(microseconds=1)).astimezone(zone).date().isoformat(),
        "end_time": previous.timestamp(),
        "complete": previous >= until and not gaps, "boundary": boundary,
        "nws_through": local(local_end) if model_run else None,
        "model_run": local(model_run) if model_run else None,
        "extension_missing": try_model and not model_run,
    }


def _forecast(point, now, days=7):
    from src import react_snow_model

    try:
        grid, zone, near, state = _cached("points/" + point, 86400)
        layer, updated, geometry = _cached(grid, 1800)
        if updated < now - DAY:
            return {"issue": "Forecast outdated"}
        result = outlook(layer, now, zone, days, lambda: react_snow_model.forecast(point, now))
        result.update(grid=grid, geometry=geometry, near=near, near_state=state)
        result["issued"] = updated.astimezone(zone).strftime("%b %d · %I:%M %p %Z")
        return result
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, HTTPException, ZoneInfoNotFoundError):
        return {"issue": "Forecast unavailable"}


def _point(store):
    lat, lon = store["latitude"], store["longitude"]
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == lon == 0):
        return None
    return f"{lat:.4f},{lon:.4f}"


async def snow_results(stores, unavailable, days=7):
    """Send progress in small batches so the first alerts need not wait for the last store."""
    from src.weather import STATE_NAMES

    states = {name.upper(): code for code, name in STATE_NAMES.items()}
    cities = {}
    now = datetime.now(timezone.utc)
    groups, missing = {}, []
    for store in stores:
        point = _point(store)
        location = {k: store[k] or "" for k in ("owner", "store_number", "address", "city", "state")}
        state = location["state"].strip().upper()
        location["state"] = states.get(state, state)
        city = " ".join(location["city"].split())
        location["city"] = cities.setdefault((city.casefold(), location["state"]), city)
        if point:
            location.update(latitude=store["latitude"], longitude=store["longitude"])
            groups.setdefault(point, []).append(location)
        else:
            missing.append(dict(location, issue="Check store coordinates"))
    def line(**data):
        return json.dumps(data) + "\n"
    yield line(total=len(stores), unavailable=unavailable, rows=missing, checked=now.isoformat(), days=days)
    loop = asyncio.get_running_loop()
    points = list(groups)
    for offset in range(0, len(points), 4):
        batch = points[offset:offset+4]
        results = await asyncio.gather(*(loop.run_in_executor(_POOL, _forecast, point, now, days) for point in batch))
        yield line(rows=[dict(store, **result) for point, result in zip(batch, results)
                         for store in groups[point]])
    yield line(done=True)
