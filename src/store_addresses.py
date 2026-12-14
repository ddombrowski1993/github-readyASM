"""Review Ohio LBRS suggestions and fill only explicitly approved blank store fields."""
from functools import lru_cache
import json
import re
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
                    choices[key] = dict(address=street, city=city, zip=zipcode, meters=round(meters, 1),
                                        latitude=g["y"], longitude=g["x"])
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


RETAILERS = "https://services1.arcgis.com/RLQu0rK7h4kbsBq5/arcgis/rest/services/snap_retailer_location_data/FeatureServer/0/query"


@lru_cache(maxsize=1)
def public_retailers():
    # Fixed statewide request. Even store numbers and locations stay local.
    brands = ["SPEEDWAY", "7-ELEVEN", "7 ELEVEN", "7ELEVEN", "7-11", "7 11"]
    condition = " OR ".join(f"UPPER(Store_Name) LIKE '%{name}%'" for name in brands)
    params = dict(f="json", where=f"State='OH' AND ({condition})",
                  outFields="Store_Name,Store_Street_Address,City,Zip_Code,Latitude,Longitude",
                  returnGeometry="false")
    with urlopen(RETAILERS + "?" + urlencode(params), timeout=10) as response:
        data = json.load(response)
    if data.get("exceededTransferLimit") or not data.get("features"):
        raise ValueError("Incomplete retailer directory")
    return [f["attributes"] for f in data["features"]]


def street_key(value):
    from src.gps_storage import _addr
    direction = {"north":"n", "south":"s", "east":"e", "west":"w",
                 "northeast":"ne", "northwest":"nw", "southeast":"se", "southwest":"sw"}
    return " ".join(direction.get(word, word) for word in _addr(value).split())


def chain_name(value):
    """Only recognize the two approved chains at the beginning of a business name."""
    value = (value or "").strip()
    if re.match(r"^speedway(?:$|[ #\-]*\d|\s+(?:store|llc)\b)", value, re.I):
        return "Speedway"
    if re.match(r"^7[\s-]*(?:eleven|11)\b", value, re.I):
        return "7-Eleven"
    return None


def listing_numbers(label):
    # 7-Eleven sometimes includes a trailing franchise suffix. Do not convert
    # short legacy numbers into an assumed five-digit company identifier.
    return set(re.findall(r"(?<!\w)\d{4,6}(?!\d)", label))


def chain_matches(points, retailers, facilities):
    """Retain only nearby, public business evidence in the workspace cache."""
    from collections import defaultdict
    by_latitude = defaultdict(list)
    for r in retailers:
        lat, lon = r.get("Latitude"), r.get("Longitude")
        if (eligible(lat, lon) and chain_name(r.get("Store_Name")) and r.get("Store_Street_Address")
                and r.get("City") and re.fullmatch(r"\d{5}", str(r.get("Zip_Code") or "")[:5])):
            by_latitude[int(lat*100)].append(r)
    found = {}
    for key, (lat, lon) in points.items():
        choices = []
        for band in range(int(lat*100)-1, int(lat*100)+2):
            for r in by_latitude[band]:
                meters = haversine_miles(lat, lon, r["Latitude"], r["Longitude"])*1609.344
                if meters <= 200:
                    choices.append(dict(address=r["Store_Street_Address"].strip(), city=r["City"].strip(),
                                        zip=str(r["Zip_Code"])[:5], retailer=r["Store_Name"],
                                        latitude=r["Latitude"], longitude=r["Longitude"],
                                        meters=round(meters, 1), retailer_meters=round(meters, 1),
                                        directory_only=True, checked=True))
        found[key] = choices
    crosscheck(points.values(), found.values(), facilities)
    return found


def check_chains(points):
    try:
        retailers = public_retailers()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Retailer directory unavailable. Previous matches were kept.") from exc
    try:
        historical = public_facilities()
    except (OSError, ValueError, KeyError, TypeError):
        historical = []
    return chain_matches(points, retailers, historical)


def chains_enabled(session):
    from sqlalchemy import text
    return session.scalar(text("""
        SELECT data->>'enabled' FROM gps_analysis
        WHERE kind='store_chains' ORDER BY id DESC LIMIT 1
    """)) == "true"


def chain_cache(session):
    from src.gps_storage import records
    result = {}
    for record in records(session, "store_chains"):
        if not record["data"]["enabled"]:
            result = {}
        else:
            result.update(record["data"]["matches"])
    return result


def chain_choices(store, choices, listings):
    # Search beyond the three closest Ohio points, including previously empty
    # results. A directory-only point must not masquerade as an Ohio address.
    result = [dict(c, checked=True) for c in choices]
    for listing in listings:
        label = listing["retailer"]
        if listing["meters"] > 100 and store.store_number not in listing_numbers(label):
            continue
        matches = [c for c in result if c["zip"] == listing["zip"] and
                   street_key(c["address"]) == street_key(listing["address"])]
        if len(matches) == 1 and (not matches[0].get("retailer") or matches[0]["retailer"] == label):
            matches[0].update(retailer=label, retailer_meters=listing["retailer_meters"])
            if listing.get("historical"):
                matches[0]["historical"] = listing["historical"]
        else:
            result.append(dict(listing))
    return result


def retail_check(points, results, retailers):
    from collections import defaultdict
    index = defaultdict(list)
    for r in retailers:
        if eligible(r.get("Latitude"), r.get("Longitude")) and r.get("Store_Street_Address"):
            index[street_key(r["Store_Street_Address"]), str(r.get("Zip_Code") or "")[:5]].append(r)
    for (lat, lon), choices in zip(points, results):
        for c in choices:
            c["checked"] = True
            matches = index[street_key(c["address"]), c["zip"]]
            if len(matches) != 1:
                continue
            r = matches[0]
            d = haversine_miles(lat, lon, r["Latitude"], r["Longitude"]) * 1609.344
            if d <= 150:
                c.update(retailer=r["Store_Name"], retailer_meters=round(d, 1))
    return results


def suggestions(points):
    results = [[dict(item) for item in choices] for choices in nearby(points)]
    try:
        crosscheck(points, results, public_facilities())
    except (OSError, KeyError, ValueError, TypeError):
        pass
    try:
        retail_check(points, results, public_retailers())
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return results


def postal_conflict(store, item):
    city = (store.city or "").strip().casefold()
    return bool((city and city != item["city"].strip().casefold())
                or (store.zip and store.zip.strip()[:5] != item["zip"])
                or (store.state and store.state.strip().upper() not in ("OH", "OHIO")))


def rank(store, choices, streets, names, chains=False):
    """Rank evidence independently of distance. Never mutate a shared cached list."""
    known = set(names)
    if store.store_name:
        known.add(store.store_name)
    ranked = []
    for raw in choices:
        c = dict(raw)
        retailer = c.get("retailer", "")
        numbers = listing_numbers(retailer)
        number = store.store_number in numbers
        number_conflict = not number and any(len(n) == len(store.store_number) for n in numbers)
        evidence = []
        if number:
            evidence.append("Store number in USDA listing")
        if street_key(c["address"]) in streets:
            evidence.append("Verizon geofence street")
        if retailer:
            evidence.append("USDA retailer location" if c.get("directory_only") else "USDA street and ZIP")
        if chains:
            c["brand"] = chain_name(retailer)
            if c["brand"]:
                evidence.append(c["brand"] + " listing")
        if c.get("historical"):
            evidence.append("Historical EPA street and ZIP")
        mismatch = False
        if retailer:
            brand = chain_name(retailer)
            mismatch = not brand or any(chain_name(name) != brand for name in known)
            if chains and c.get("historical") and brand != c["historical"]:
                mismatch = True
        c.update(evidence=evidence, number_match=number, blocked=postal_conflict(store, c),
                 mismatch=mismatch, number_conflict=number_conflict)
        ranked.append(c)
    return sorted(ranked, key=lambda c: (c["blocked"] or c["mismatch"] or c["number_conflict"], -len(c["evidence"]),
                                         not c["number_match"], not c.get("retailer"), c["meters"]))


def classify(store, choices, competing=False, streets=None):
    if not choices:
        return "No result", "No numbered street address within 100 m"
    first = choices[0]
    if postal_conflict(store, first):
        return "Conflict", "City, state or ZIP differs from the store record"
    if streets and streets != {street_key(first["address"])}:
        return "Conflict", "A numbered Verizon geofence has a different street or number"
    if first.get("number_conflict"):
        return "Conflict", "USDA listing shows a different store number"
    if first.get("mismatch"):
        return "Conflict", "Business name differs from the USDA listing"
    if first.get("historical") and store.store_name and "speedway" not in store.store_name.casefold():
        return "Conflict", "Existing business name differs from the historical facility"
    if competing:
        return "Review", "Another inventory store is within 50 m"
    if any(c.get("retailer") or c.get("historical") or c.get("mismatch") for c in choices[1:]):
        return "Review", "Another address has business evidence"
    if not (first["city"].strip() and first["zip"].isdigit() and len(first["zip"]) == 5
            and re.match(r"^\d+\s+\S", first["address"].strip())):
        return "Review", "Incomplete postal address"
    if first.get("brand"):
        # A named retailer must also agree with a distinct source. A household,
        # a street-only result or the closest marker alone never qualifies.
        if first.get("directory_only"):
            if first["meters"] <= 100 and (first["number_match"] or first.get("historical") or streets):
                return "Reliable", "Nearby retailer corroborated by store number, historical street or Verizon"
            return "Review", "Retailer location only. Verify the street before saving."
        if first["meters"] <= 75 and first["retailer_meters"] <= 75:
            return "Reliable", "Unique approved chain matches the Ohio street and ZIP within 75 m"
    if first["meters"] > 50:
        return "Review", "Address point is more than 50 m away"
    if first.get("retailer"):
        supported = first.get("number_match") or streets or first.get("historical")
        if first["meters"] <= 25 and first["retailer_meters"] <= 35 and (supported or len(choices) == 1):
            return "Reliable", "Nearby USDA retailer and Ohio address agree on street and ZIP"
        if supported and first["retailer_meters"] <= 60:
            return "Reliable", "Ohio address and USDA listing agree with additional evidence"
        return "Review", "USDA street and ZIP match. Check the business and store number."
    if first["meters"] > 25:
        return "Review", "Address point is more than 25 m away"
    if len(choices) > 1 and choices[1]["meters"] - first["meters"] < (10 if first.get("historical") else 25):
        return "Review", "Another address is close by"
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


def needs_check(choices):
    return bool(choices) and not all(c.get("checked") for c in choices)


def pending(session, ids, upgrade=False):
    cache = address_cache(session)
    return {address_key(s): (s.latitude, s.longitude) for s in inventory(session)
            if s.id in ids and missing(s) and (address_key(s) not in cache or
                upgrade and needs_check(cache[address_key(s)]))}


def local_evidence(session, stores, cache):
    """Compare only numbered company geofences locally. Never return raw stops."""
    from collections import defaultdict
    from sqlalchemy import text
    from src.gps_storage import records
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
                streets[store.id].add(street_key(location.split(",")[0]))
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
    chains = chain_cache(session)
    rows, changes = [], []
    streets, names = local_evidence(session, stores, cache.keys() | chains.keys())
    points = [s for s in stores if eligible(s.latitude, s.longitude)]
    from collections import Counter
    claims = Counter((c["retailer"], c["address"], c["zip"]) for t in points
                     for c in chains.get(address_key(t), []) if c["meters"] <= 100)
    for s in stores:
        if (s.address or "").strip() or s.latitude is None or s.longitude is None:
            continue
        key = address_key(s)
        choices = cache.get(key)
        chain_mode = key in chains
        if chain_mode and choices is not None:
            choices = chain_choices(s, choices, chains[key])
        competing = False
        if not eligible(s.latitude, s.longitude):
            status, reason = "No result", "Outside Ohio address coverage"
        elif choices is None:
            status, reason = "Pending", "Ready for lookup"
        else:
            competing = any(t.id != s.id and abs(t.latitude-s.latitude) < .001 and
                            haversine_miles(s.latitude, s.longitude, t.latitude, t.longitude)*1609.344 <= 50
                            for t in points)
            choices = rank(s, choices, streets[s.id], names[s.id], chain_mode)
            status, reason = classify(s, choices, competing, streets[s.id])
            if chain_mode and choices:
                first = choices[0]
                if any(claims[c["retailer"], c["address"], c["zip"]] > 1
                       for c in chains[key] if c["retailer"] == first.get("retailer")):
                    competing = True
                    if status != "Conflict":
                        status, reason = "Review", "Two inventory stores share a nearby retailer listing"
                if status == "Reliable" and not first.get("brand") and not any(
                        chain_name(n) for n in names[s.id]):
                    status, reason = "Review", "Check the current brand at this street"
        suggested = next(iter(names[s.id])) if len(names[s.id]) == 1 else None
        name_source = "Verizon" if suggested else None
        if chain_mode and suggested:
            suggested = chain_name(suggested)
        if not suggested and choices and status == "Reliable" and choices[0].get("brand"):
            suggested = choices[0]["brand"]
            name_source = "USDA"
        version = digest([chain_mode, s.id, s.store_number, str(s.updated_at), address_key(s), choices, status, suggested])
        recommended = bool(choices and choices[0]["evidence"] and status != "Conflict"
                           and not choices[0]["blocked"] and not choices[0]["mismatch"]
                           and not any(c["evidence"] for c in choices[1:]) and not competing)
        rows.append(dict(id=s.id, number=s.store_number, latitude=s.latitude, longitude=s.longitude,
                         chains=chain_mode, name_source=name_source, upgrade=needs_check(choices), recommended=recommended, name=s.store_name or suggested, suggested=bool(suggested and not s.store_name), city=s.city, state=s.state,
                         zip=s.zip, status=status, reason=reason, choices=choices or [], version=version))
        if saving and str(s.id) in selections:
            selection = selections[str(s.id)]
            index = selection["index"]
            if (not choices or type(index) is not int or not 0 <= index < len(choices)
                    or selection["version"] != version):
                raise ValueError("A store or suggestion changed. Reload and review again.")
            selected = choices[index]
            if postal_conflict(s, selected):
                raise ValueError("The selected street conflicts with the saved city or ZIP.")
            changes.append((s, selected, suggested if selection.get("name") is True and index == 0 else None))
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
                             description=f"Store street approved by account {actor} for store {store.store_number}"))
    session.flush()
    return {"saved": len(changes)}
