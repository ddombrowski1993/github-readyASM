"""Private Daily Report intake. Retain the original bytes and raw cells verbatim."""
import csv
import hashlib
import io
import json
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from zipfile import ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.smart_import import key, make_unique_columns

PARSER = "daily-1"
CATEGORIES = ("store", "home", "warehouse", "supplier", "fuel", "maintenance", "facility",
              "commercial", "unclassified", "unresolved")
ALIASES = {
    "vehicle": ("vehicle_number", "vehicle_id", "vehicle", "truck_number", "vehicle_name"),
    "driver": ("driver_name", "driver", "employee_name"),
    "driver_id": ("employee_id", "driver_number", "employee_number", "driver_id"),
    "event_id": ("event_id", "trip_id"),
    "date": ("date", "activity_date"),
    "kind": ("kind", "event_type"),
    "start": ("start_time", "start", "start_datetime"),
    "start_zone": ("start_time_zone",),
    "end": ("arrival_time", "end_time", "end", "end_datetime"),
    "end_zone": ("arrival_time_zone",),
    "departure": ("departure_time",),
    "origin": ("start_location", "origin"),
    "origin_lat": ("start_latitude", "origin_lat"),
    "origin_lon": ("start_longitude", "origin_lon"),
    "origin_places": ("start_place_ids",),
    "origin_labels": ("start_geofences",),
    "origin_store": ("start_store_number",),
    "location": ("stop_location", "location", "end_location", "destination", "address"),
    "lat": ("stop_latitude", "latitude", "lat"),
    "lon": ("stop_longitude", "longitude", "lon"),
    "places": ("stop_place_ids", "place_id"),
    "labels": ("stop_geofences", "geofence"),
    "store": ("store_number", "store_id"),
    "duration": ("travel_time_seconds", "duration_seconds", "duration", "travel_time"),
    "stop": ("time_there_seconds", "stop_time_seconds", "time_there"),
    "stop_display": ("time_there",),
    "idle": ("idle_time_seconds", "idle_time"),
    "distance": ("distance", "miles", "kilometers"),
}
FIELDS = tuple(ALIASES)
UTC = timezone.utc


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()


def norm(value):
    return " ".join(str(value or "").casefold().split())


def store_key(value):
    """Only explicit store numbers may lose spreadsheet padding. Keep geofence labels exact."""
    raw = norm(value)
    if re.fullmatch(r"[0-9]+(?:[.]0+)?", raw):
        return raw.split(".")[0].lstrip("0") or "0"
    return raw


def read_rows(filename, payload):
    if not payload or len(payload) > 25 * 1024**2:
        raise ValueError("Choose a nonempty GPS source up to 25 MB.")
    if filename.lower().endswith(".csv"):
        if b"\x00" in payload:
            raise ValueError("Use UTF-8 or Windows-1252 for a CSV report.")
        encoding = "utf-8-sig"
        try:
            contents = payload.decode(encoding)
        except UnicodeDecodeError:
            encoding = "cp1252"
            contents = payload.decode(encoding)
        first = contents.splitlines()[:25]
        delimiter = max(",;\t", key=lambda ch: max((line.count(ch) for line in first), default=0))
        try:
            return list(csv.reader(io.StringIO(contents), delimiter=delimiter, strict=True)), {
                "encoding": encoding, "delimiter": delimiter}
        except csv.Error:
            raise ValueError("Check CSV delimiters and quotation marks.") from None
    if filename.lower().endswith((".xlsx", ".xls")):
        try:
            import pandas as pd
            if filename.lower().endswith(".xlsx"):
                with ZipFile(io.BytesIO(payload)) as archive:
                    if sum(f.file_size for f in archive.infolist()) > 128 * 1024 ** 2:
                        raise ValueError
            frame = pd.read_excel(io.BytesIO(payload), header=None, keep_default_na=False, dtype=str)
            return frame.values.tolist(), {"sheet": 1}
        except Exception:
            # The workbook engines raise distinct errors for invalid XML, ZIP and BIFF.
            # Keep potentially private source values and library diagnostics out of API responses.
            raise ValueError("Choose a readable Daily Report workbook with the data on the first sheet.") from None
    raise ValueError("Choose a Daily Report CSV, XLSX or XLS file.")


def parse_date(value, style):
    for fmt in ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S",
                {"MDY": "%m/%d/%Y", "DMY": "%d/%m/%Y"}.get(style, "%Y/%m/%d")]:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError("Check the activity date and date convention.")


def profile_for(settings, mapping, rows):
    if not isinstance(settings, dict):
        raise ValueError("Check report settings.")
    allowed = ("timezone", "dates", "distance", "duration", "mode", "from", "to", "vehicles", "drivers",
               "weekdays", "hours", "stop_definition", "hidden_stops", "geofences", "suppression",
               "rounding", "stationary", "coverage", "proximity_meters")
    if any(not isinstance(v, (str, int, float, type(None))) or "\x00" in str(v) for v in settings.values()):
        raise ValueError("Use plain report settings.")
    profile = {k: str(settings.get(k) or "").strip() for k in allowed}
    if any(len(v) > 4096 for v in profile.values()):
        raise ValueError("Shorten the report settings.")
    original = {"stop_display", "departure", "start_zone", "end_zone", "origin", "location"} <= mapping.keys()
    if not profile["mode"]:
        profile["mode"] = "trip_arrival_stop" if original else "events"
    if original:
        profile["rounding"] = profile["rounding"] or "Clocks to minutes, durations in seconds"
        zones = {r.get(mapping[z]) for r in rows for z in ("start_zone", "end_zone")}
        if zones <= {"EST", "EDT"} and zones:
            profile["timezone"] = profile["timezone"] or "America/New_York"
        if any(re.match(r"^(?:0?[1-9]|1[012])/(?:1[3-9]|2\d|3[01])/", r.get(mapping.get("date"), "")) for r in rows):
            profile["dates"] = profile["dates"] or "MDY"
    duration_headers = [key(mapping[k]) for k in ("duration", "idle", "stop") if k in mapping]
    if duration_headers and all(k.endswith("seconds") for k in duration_headers):
        profile["duration"] = "seconds"
    if not profile["distance"]:
        profile["distance"] = {"miles": "mi", "kilometers": "km"}.get(key(mapping.get("distance")), "unknown")
    profile["coverage"] = profile["coverage"] or "unknown"
    for k, choices in {
        "mode": ["events", "trip_arrival_stop", "trip_departure_stop"],
        "dates": ["", "ISO", "MDY", "DMY"], "duration": ["", "seconds", "minutes", "hh:mm:ss"],
        "distance": ["mi", "km", "unknown"], "coverage": ["complete", "partial", "unknown"]
    }.items():
        if profile[k] not in choices:
            raise ValueError(f"Select a valid {k} setting.")
    if profile["timezone"]:
        try:
            ZoneInfo(profile["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Choose a supported timezone.") from None
    for k in ("from", "to"):
        if profile[k]:
            profile[k] = date.fromisoformat(profile[k]).isoformat()
    if profile["from"] and profile["to"] and profile["from"] > profile["to"]:
        raise ValueError("Report start must precede its end.")
    if profile["coverage"] == "complete" and (
            not all(profile[k] for k in ("from", "to", "timezone")) or
            not any(v.strip() for v in profile["vehicles"].split(","))):
        raise ValueError("Complete coverage requires declared dates, vehicles and timezone.")
    profile["proximity_meters"] = float(profile["proximity_meters"] or 0)
    if not 0 <= profile["proximity_meters"] <= 200:
        raise ValueError("Choose 0–200 meters for proximity suggestions.")
    return profile


def number(value, label, low=0, high=math.inf):
    if not value:
        return None
    try:
        n = float(value)
        if math.isfinite(n) and low <= n <= high:
            return n
    except ValueError:
        pass
    raise ValueError(f"Invalid {label}.")


def minutes(value, fmt):
    if not value:
        return None
    if fmt == "hh:mm:ss":
        match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)", value)
        if not match:
            raise ValueError("Check duration format.")
        h, m, s = map(int, match.groups())
        return h * 60 + m + s / 60
    if fmt not in {"minutes", "seconds"}:
        raise ValueError("Confirm the duration units.")
    return number(value, "duration") / (60 if fmt == "seconds" else 1)


def instant(value, day, zone, abbreviation, style):
    if not value:
        return None
    if " " in value and "/" in value:
        d, value = value.split(" ", 1)
        day = parse_date(d, style)
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        if day is None:
            raise ValueError("Date required for clock times.") from None
        try:
            clock = time.fromisoformat(value)
        except ValueError:
            for fmt in ("%I:%M %p", "%I:%M:%S %p"):
                try:
                    clock = datetime.strptime(value, fmt).time()
                    break
                except ValueError:
                    continue
            else:
                raise ValueError("Invalid clock time.") from None
        stamp = datetime.combine(day, clock)
    if stamp.tzinfo is not None:
        return stamp.astimezone(UTC)
    if not zone:
        raise ValueError("Confirm the source timezone.")
    tz = ZoneInfo(zone)
    choices = set()
    for fold in (0, 1):
        local = stamp.replace(tzinfo=tz, fold=fold)
        utc = local.astimezone(UTC)
        if utc.astimezone(tz).replace(tzinfo=None) == stamp and (not abbreviation or abbreviation == local.tzname()):
            choices.add(utc)
    if len(choices) != 1:
        raise ValueError("Ambiguous, nonexistent or incompatible local time. Supply the source offset.")
    return choices.pop()


def point(values, prefix):
    lat = number(values[prefix + "lat"], "latitude", -90, 90)
    lon = number(values[prefix + "lon"], "longitude", -180, 180)
    if (lat is None) != (lon is None):
        raise ValueError("Coordinates require latitude and longitude together.")
    return dict(lat=lat, lon=lon, location=values["origin" if prefix else "location"],
                labels=values[prefix + "labels"], places=values[prefix + "places"], store=values[prefix + "store"])


def normalize(row, mapping, profile):
    values = {k: row.get(mapping.get(k), "").strip() for k in FIELDS}
    values = {k: "" if v == "--" else v for k, v in values.items()}
    if not values["vehicle"]:
        raise ValueError("Missing vehicle identifier.")
    day = parse_date(values["date"], profile["dates"]) if values["date"] else None
    zone = profile["timezone"]
    start = instant(values["start"], day, zone, values["start_zone"], profile["dates"])
    if not start:
        raise ValueError("Missing start time.")
    mode = profile["mode"]
    kind = norm(values["kind"]) if mode == "events" else "travel"
    if kind not in ("stop", "travel", "idle"):
        raise ValueError("Map event type or choose the trip and stop profile.")
    duration = minutes(values["duration"], profile["duration"])
    idle = minutes(values["idle"], profile["duration"])
    distance = number(values["distance"], "distance")
    origin, dest = point(values, "origin_"), point(values, "")

    def finish(value, begin, measured):
        # Midnight on a DST transition day can have a different offset from
        # the next midnight. Retry on the next day only with measured evidence.
        # make() still verifies the elapsed duration, including clock rounding.
        rollover = day and begin and measured is not None
        try:
            result = instant(value, day, zone, values["end_zone"], profile["dates"])
        except ValueError:
            if not rollover or not zone:
                raise
            expected = (begin + timedelta(minutes=measured)).astimezone(ZoneInfo(zone))
            if expected.date() != day + timedelta(days=1):
                raise
        else:
            if not rollover or not result or result >= begin:
                return result
        return instant(value, day + timedelta(days=1), zone, values["end_zone"], profile["dates"])

    end = finish(values["end"], start, duration)

    def make(kind, start, end, measured, location):
        if start is None:
            raise ValueError("Arrival required to locate the stop.")
        if end is None and measured is not None:
            end = start + timedelta(minutes=measured)
        if end is not None:
            elapsed = (end - start).total_seconds() / 60
            if elapsed < 0 or (measured is not None and abs(elapsed - measured) > 1):
                raise ValueError("Conflicting timestamps and duration.")
            if measured is None:
                measured = elapsed
        return dict(vehicle=values["vehicle"], driver=values["driver"], driver_id=values["driver_id"],
                    provider=values["event_id"], start=start.isoformat(), end=end.isoformat() if end else None,
                    kind=kind, duration_minutes=measured, rounding_seconds=60 if mode != "events" else 0,
                    destination=location, origin=origin if kind == "travel" else {}, warnings=[])

    first = make(kind, start, end, duration, dest)
    if kind == "travel":
        first["miles"] = None
        if distance is not None:
            if profile["distance"] == "unknown":
                first["warnings"].append("Distance units unknown")
            else:
                first["miles"] = distance / 1.609344 if profile["distance"] == "km" else distance
        if not profile["suppression"]:
            first["warnings"].append("Short-stop suppression unknown")
    if idle is not None:
        first["idle_minutes"] = idle
        first["warnings"].append("Idle interval and overlap unknown")
    if mode == "events":
        return [first]
    stop = minutes(values["stop"], profile["duration"])
    if stop == 0 and not values["stop_display"] and not values["departure"]:
        stop = None
    if mode == "trip_departure_stop":
        if stop is None:
            raise ValueError("Departure-side stop needs measured duration.")
        return [first, make("stop", start - timedelta(minutes=stop), start, stop, origin)]
    departure = finish(values["departure"], end, stop)
    return [first, make("stop", end, departure, stop, dest)]


def detect(rows):
    aliases = {v for choices in ALIASES.values() for v in choices}
    return max(range(min(len(rows), 50)), key=lambda n: len({key(c) for c in rows[n]} & aliases)) + 1


def prepare(filename, payload, options, saved=None):
    if not isinstance(options, dict) or any("\x00" in str(v) for v in options.values()):
        raise ValueError("Check report options.")
    rows, details = read_rows(filename, payload)
    if not rows:
        raise ValueError("The report is empty.")
    requested = options.get("header")
    if requested not in (None, "", 0) and not str(requested).isdigit():
        raise ValueError("Choose a header row number.")
    header = int(requested or detect(rows))
    if not 1 <= header <= len(rows):
        raise ValueError("Select a header row in the report.")
    headers = make_unique_columns(rows[header - 1])
    if not headers or len(headers) > 250 or len(headers) != len(set(headers)):
        raise ValueError("Check the header row and column count.")
    names = {key(v): v for v in headers}
    mapping = {}
    populated = {headers[i] for cells in rows[header:header+50] for i, value in enumerate(cells[:len(headers)])
                 if value.strip() and value.strip() != "--"}
    for field, choices in ALIASES.items():
        available = [names[a] for a in choices if a in names]
        if available:
            mapping[field] = next((name for name in available if name in populated), available[0])
    if saved:
        mapping.update(saved(headers))
    specified = options.get("mapping") or {}
    if not isinstance(specified, dict):
        raise ValueError("Check the column mapping.")
    for field, value in specified.items():
        if field not in FIELDS or value and value not in headers:
            raise ValueError("Use only fields from the selected report.")
        mapping[field] = value or ""
    # A deliberate Unmapped choice must survive preview → confirmation and
    # reuse of a saved layout. Only nonblank mappings participate in parsing.
    layout = mapping
    mapping = {k:v for k,v in layout.items() if v}
    sample = []
    for cells in rows[header:]:
        if cells == rows[header-1] or not any(c.strip() for c in cells):
            continue
        row = dict(zip(headers, cells))
        if key(cells[0]) not in {"total", "grand_total", "summary", "subtotal"} or row.get(mapping.get("start")):
            sample.append(row)
        if len(sample) == 50:
            break
    settings = options.get("profile") or {}
    # A manually selected heading must not interpret invalid identifiers as timestamps.
    if any(not isinstance(h, str) or len(h) > 512 for h in headers):
        raise ValueError("Check the report header row.")
    # Units remain unknown until supplied by the source or operator.
    profile = profile_for(settings, mapping, sample)
    profile_key = {k: v for k, v in profile.items()
                   if k not in ("from", "to", "vehicles", "drivers", "coverage")}
    preview = dict(header=header, headers=headers, fields=list(FIELDS), mapping=layout, profile=profile,
                   profile_id=digest(profile_key)[:20], sample=sample[:5], parser=PARSER, **details)
    records = []
    for num, cells in enumerate(rows, start=1):
        if num == header:
            continue
        record = dict(row_num=num, raw=cells, outcome="ignored", reason=None, events=[])
        records.append(record)
        if num < header or cells == rows[header-1] or not any(c.strip() for c in cells):
            record["reason"] = "Heading or blank"
            continue
        row = dict(zip(headers, cells))
        if (key(cells[0]) in {"total", "grand_total", "summary", "subtotal"}
                and not row.get(mapping.get("start"))):
            record["reason"] = "Summary"
            continue
        try:
            if len(cells) != len(headers):
                raise ValueError("Incorrect column count.")
            record["events"] = normalize(row, mapping, profile)
            record["outcome"] = "accepted"
        except (ValueError, OverflowError, OSError) as exc:
            record.update(outcome="invalid", reason=str(exc))
    return preview, records
