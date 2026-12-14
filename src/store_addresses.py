"""Review Ohio LBRS suggestions and fill only explicitly approved blank store fields."""
from functools import lru_cache
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.scheduler import haversine_miles

URL = "https://services2.arcgis.com/MlJ0G8iWUyC7jAmu/arcgis/rest/services/Statewide_LBRS_Address_Points/FeatureServer/0/query"
FIELDS = "HOUSENUM,ST_PREFIX,ST_NAME,ST_TYPE,ST_SUFFIX,USPS_CITY,ZIPCODE"
BATCH = 20
RADIUS = 100


def eligible(lat, lon):
    return lat is not None and lon is not None and 38.3 <= lat <= 42.1 and -84.9 <= lon <= -80.4


@lru_cache(maxsize=128)
def nearby(points):
    """The external request contains only store coordinates and fixed query options."""
    if not 1 <= len(points) <= BATCH or not all(eligible(*p) for p in points):
        raise ValueError("Select up to 20 Ohio store coordinates.")
    params = dict(f="json", geometryType="esriGeometryMultipoint", inSR=4326, outSR=4326,
                  geometry=json.dumps({"points": [[lon, lat] for lat, lon in points]}, separators=(",", ":")),
                  spatialRel="esriSpatialRelIntersects", distance=RADIUS, units="esriSRUnit_Meter",
                  outFields=FIELDS, returnGeometry="true")
    request = Request(URL + "?" + urlencode(params), headers={"User-Agent": "FieldPlanner/2.0 (store addresses)"})
    try:
        with urlopen(request, timeout=12) as response:
            data = json.load(response)
        if data.get("exceededTransferLimit"):
            if len(points) == 1:
                raise ValueError("Too many addresses near this point. Review it manually.")
            mid = len(points) // 2
            return nearby(points[:mid]) + nearby(points[mid:])
        results = []
        for lat, lon in points:
            choices = {}
            for feature in data["features"]:
                g = feature["geometry"]
                meters = haversine_miles(lat, lon, g["y"], g["x"]) * 1609.344
                a = feature["attributes"]
                if meters > RADIUS or not a.get("HOUSENUM") or not a.get("ST_NAME"):
                    continue
                street = " ".join(str(a[k]).strip() for k in FIELDS.split(",")[:5] if str(a.get(k) or "").strip())
                city, zipcode = str(a.get("USPS_CITY") or ""), str(a.get("ZIPCODE") or "")
                key = (street, city, zipcode)
                if key not in choices or meters < choices[key]["meters"]:
                    choices[key] = dict(address=street, city=city, zip=zipcode, meters=round(meters, 1))
            results.append(sorted(choices.values(), key=lambda item: item["meters"])[:3])
        return results
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("Ohio address lookup unavailable. Try again later.") from None


# Historical cross-check only. No store, employee or GPS fields enter this query.
FACILITIES = ("https://services.arcgis.com/cJ9YHowT8TU7DUyn/arcgis/rest/services/UST_Finder_Feature_Layer_2/FeatureServer/0/query")


@lru_cache(maxsize=1)
def public_facilities():
    params = dict(f="json", where="State='Ohio' AND UPPER(Name) LIKE '%SPEEDWAY%' AND Open_USTs>0",
                  outFields="Name,Address,City,Zip_Code,Latitude,Longitude", returnGeometry="false")
    with urlopen(FACILITIES + "?" + urlencode(params), timeout=8) as response:
        return [f["attributes"] for f in json.load(response)["features"]]


def crosscheck(points, results, facilities):
    from src.gps_storage import _addr
    index = {}
    for f in facilities:
        if eligible(f["Latitude"], f["Longitude"]) and f.get("Address"):
            index.setdefault((_addr(f["Address"]), str(f.get("Zip_Code") or "")[:5]), []).append(f)
    for (lat, lon), choices in zip(points, results):
        for item in choices:
            matches = index.get((_addr(item["address"]), item["zip"]), [])
            if len(matches) == 1:
                f = matches[0]
                if haversine_miles(lat, lon, f["Latitude"], f["Longitude"])*1609.344 <= 200:
                    item["historical"] = "Speedway"
    return results


def suggestions(points):
    results = [[dict(item) for item in choices] for choices in nearby(points)]
    try:
        return crosscheck(points, results, public_facilities())
    except (OSError, KeyError, ValueError, TypeError):
        return results


def classify(store, choices, competing=False, streets=None):
    from src.gps_storage import _addr
    if not choices:
        return "No result", "No numbered street address within 100 m"
    first = choices[0]
    city = (store.city or "").strip().casefold()
    if ((city and city != first["city"].strip().casefold())
            or (store.zip and store.zip.strip()[:5] != first["zip"])
            or (store.state and store.state.strip().upper() not in ("OH", "OHIO"))):
        return "Conflict", "City, state or ZIP differs from the store record"
    if streets and streets != {_addr(first["address"])}:
        return "Conflict", "A numbered Verizon geofence has a different street or number"
    if first.get("historical") and store.store_name and "speedway" not in store.store_name.casefold():
        return "Conflict", "Existing business name differs from the historical facility"
    if any(c.get("historical") for c in choices[1:]):
        return "Review", "Another nearby street matches a historical facility"
    if competing or len(choices) > 1 and choices[1]["meters"] - first["meters"] < (10 if first.get("historical") else 25):
        return "Review", "Another address or store is close by"
    if first["meters"] > 25:
        return "Review", "More than 25 m from the nearest address"
    if not (first["city"].strip() and first["zip"].isdigit() and len(first["zip"]) == 5
            and first["address"].split()[0].isdigit()):
        return "Review", "Incomplete postal address"
    if first.get("historical"):
        return "Reliable", "Ohio point within 25 m and street and ZIP agree with EPA records"
    if not streets:
        return "Review", "No independent street confirmation"
    return "Reliable", "Street agrees with Verizon and distance is within 25 m"


def address_key(store):
    from src.gps_import import digest
    return digest(["Ohio LBRS 1", store.latitude, store.longitude])


def address_cache(session):
    from src.gps_storage import records
    return {key: choices for row in records(session, "store_addresses") for key, choices in row["data"].items()}


def inventory(session, lock=False):
    from sqlalchemy import select
    from src.models import Store
    query = select(Store).order_by(Store.id)
    return list(session.scalars(query.with_for_update() if lock else query))


def missing(store):
    return not (store.address or "").strip() and eligible(store.latitude, store.longitude)


def pending(session, ids):
    cache = address_cache(session)
    return {address_key(s): (s.latitude, s.longitude) for s in inventory(session)
            if s.id in ids and missing(s) and address_key(s) not in cache}


def local_evidence(session, stores, cache):
    """Compare only numbered company geofences locally. Never return raw stops."""
    from collections import defaultdict
    import re
    from sqlalchemy import text
    from src.gps_storage import _addr, records
    from src.gps_import import norm

    private = {norm(row["data"]["value"]) for row in records(session, "mapping")
               if row["data"].get("category") == "home"}
    numbers = {s.store_number: s for s in stores if missing(s)}
    streets, names = defaultdict(set), defaultdict(set)
    if any(address_key(s) in cache for s in numbers.values()):
        for point in session.scalars(text("""
            SELECT DISTINCT evidence->'destination' FROM gps_events e
            WHERE evidence->>'kind'='stop' AND evidence->'destination'->>'labels' <> ''
            AND EXISTS (SELECT 1 FROM gps_support s JOIN gps_batches b ON s.batch_id=b.id
                        WHERE s.event_id=e.id AND b.removed_at IS NULL)
        """)):
            location = point.get("location") or ""
            if norm(location or point["labels"]) in private or point.get("lat") is None:
                continue
            labels = [m for raw in point["labels"].split(",")
                      if (m := re.fullmatch(r"(\d+)\s*[-–]\s*(.+)", raw.strip())) and m[1] in numbers]
            if len(labels) != 1:
                continue
            label = labels[0]
            store = numbers[label[1]]
            if haversine_miles(store.latitude, store.longitude, point["lat"], point["lon"])*1609.344 > 50:
                continue
            names[store.id].add(label[2].strip())
            if re.match(r"^\d+\s+\D", location):
                streets[store.id].add(_addr(location.split(",")[0]))
    return streets, names


def review(session, selections=None, actor=None):
    from src.gps_import import digest
    from src.models import AuditLog
    from src.react_undo import track_directory_changes

    saving = selections is not None
    if saving:
        if not isinstance(selections, dict) or not selections:
            raise ValueError("Select addresses to approve.")
        track_directory_changes(session, "Confirm store addresses")
    stores = inventory(session, saving)
    cache = address_cache(session)
    rows, changes = [], []
    streets, names = local_evidence(session, stores, cache)
    points = [s for s in stores if eligible(s.latitude, s.longitude)]
    for s in stores:
        if (s.address or "").strip() or s.latitude is None or s.longitude is None:
            continue
        choices = cache.get(address_key(s))
        if not eligible(s.latitude, s.longitude):
            status, reason = "No result", "Outside Ohio address coverage"
        elif choices is None:
            status, reason = "Pending", "Ready for lookup"
        else:
            competing = any(t.id != s.id and abs(t.latitude-s.latitude) < .001 and
                            haversine_miles(s.latitude, s.longitude, t.latitude, t.longitude)*1609.344 <= 50
                            for t in points)
            status, reason = classify(s, choices, competing, streets[s.id])
        suggested = next(iter(names[s.id])) if len(names[s.id]) == 1 else None
        version = digest([s.id, s.store_number, str(s.updated_at), address_key(s), choices, status, suggested])
        rows.append(dict(id=s.id, number=s.store_number, name=s.store_name or suggested, suggested=bool(suggested and not s.store_name), city=s.city, state=s.state,
                         zip=s.zip, status=status, reason=reason, choices=choices or [], version=version))
        if saving and str(s.id) in selections:
            selection = selections[str(s.id)]
            index = selection["index"]
            if (not choices or type(index) is not int or not 0 <= index < len(choices)
                    or selection["version"] != version):
                raise ValueError("A store or suggestion changed. Reload and review again.")
            if status == "Conflict" and reason.startswith("City"):
                raise ValueError("Resolve the postal conflict in Stores before saving.")
            selected = choices[index]
            if ((s.city and s.city.strip().casefold() != selected["city"].strip().casefold())
                    or (s.zip and s.zip.strip()[:5] != selected["zip"])):
                raise ValueError("The selected street conflicts with the saved city or ZIP.")
            changes.append((s, selected, suggested if selection.get("name") is True else None))
    if not saving:
        return rows
    if len(changes) != len(selections):
        raise ValueError("The store selection changed. Reload and review again.")
    for store, item, suggested in changes:
        if not store.store_name and suggested:
            store.store_name = suggested[:200]
        store.address = item["address"]
        store.city = store.city or item["city"] or None
        store.state = store.state or "OH"
        store.zip = store.zip or item["zip"] or None
        session.add(AuditLog(action_type="store details updated", table_name="stores", record_id=store.id,
                             description=f"Ohio LBRS street approved by account {actor} for store {store.store_number}"))
    session.flush()
    return {"saved": len(changes)}
