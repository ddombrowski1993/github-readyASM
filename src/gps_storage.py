"""Workspace-local GPS evidence and append-only analysis history.

The authorized API supplies the workspace transaction and actor. No operational
tables are modified. Reads resolve mappings for the requested interval only.
"""
import re
import hashlib
from bisect import bisect_left, bisect_right
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from src.gps_metrics import file_sessions
from src.geocoding import expand_street_suffixes
from src.gps_import import CATEGORIES, digest, norm, prepare, store_key
from src.models import Employee, Store, Team
from src.scheduler import haversine_miles


def ready(session):
    return bool(session.scalar(text("""
        SELECT current_schema() ~ '^fp_[a-z0-9_]+$' AND count(*) = 5
          FROM pg_catalog.pg_tables WHERE schemaname=current_schema()
          AND tablename IN ('gps_batches','gps_rows','gps_events','gps_support','gps_analysis')
    """)))


def _require(session, lock=False):
    if not ready(session):
        raise ValueError("GPS setup required for this workspace.")
    if lock:
        session.execute(text("LOCK TABLE gps_batches IN SHARE ROW EXCLUSIVE MODE"))


def _json(data):
    return json.dumps(data, allow_nan=False)


def _record(row):
    return dict(row._mapping, at=row.at.isoformat())


def records(session, kind):
    _require(session)
    return [_record(r) for r in session.execute(text("""
        SELECT id,actor,at,data FROM gps_analysis WHERE kind=:kind ORDER BY id
    """), {"kind": kind})]


def record(session, actor, kind, data):
    _require(session)
    return _record(session.execute(text("""
        INSERT INTO gps_analysis (actor,kind,data) VALUES (:actor,:kind,cast(:data as jsonb))
        RETURNING id,actor,at,data
    """), dict(actor=actor, kind=kind, data=_json(data))).one())


def mapping(session, actor, data):
    _require(session, True)
    kind = data.get("kind")
    value = str(data.get("value") or "").strip()
    if kind not in ("driver", "vehicle", "location") or not value or len(value) > 1024:
        raise ValueError("Select a driver, vehicle or location and its source value.")
    result = dict(kind=kind, value=value)
    for field in ("from", "to"):
        if data.get(field):
            result[field] = date.fromisoformat(data[field]).isoformat()
    if result.get("to") and result.get("from", "") > result["to"]:
        raise ValueError("Check the effective dates.")
    if kind == "vehicle" and not result.get("from"):
        raise ValueError("Vehicle relationships need an effective start date.")
    for key, model in (("employee_id", Employee), ("team_id", Team), ("store_id", Store)):
        if data.get(key):
            identifier = int(data[key])
            if session.get(model, identifier) is None:
                raise ValueError("Choose a record in this workspace.")
            result[key] = identifier
    if kind == "location":
        category = data.get("category")
        if category not in CATEGORIES or (category == "store") != bool(result.get("store_id")):
            raise ValueError("Only company stores require a matching store.")
        result.update(category=category, base=data.get("base") is True, label=str(data.get("label") or "").strip()[:250])
    elif kind == "driver" and not result.get("employee_id"):
        raise ValueError("Choose an employee for this driver.")
    elif kind == "vehicle" and bool(result.get("employee_id")) == bool(result.get("team_id")):
        raise ValueError("Choose either a driver or a team for the vehicle.")
    return record(session, actor, "mapping", result)


def imports(session):
    _require(session)
    return [dict(id=r.id, actor=r.actor, at=r.at.isoformat(), filename=r.filename, fingerprint=r.receipt.get("source_sha256", r.fingerprint),
                 parser=r.parser, profile_id=r.profile_id, profile=r.profile, removed=r.removed, **r.receipt)
            for r in session.execute(text("""
                SELECT id,actor,at,filename,fingerprint,parser,profile_id,profile,receipt,removed_at IS NOT NULL removed
                FROM gps_batches ORDER BY id DESC
            """))]


def source(session, batch_id):
    _require(session)
    row = session.execute(text("""
        SELECT filename,content FROM gps_batches WHERE id=:id AND removed_at IS NULL
    """), {"id": batch_id}).first()
    if row is None:
        raise ValueError("Source unavailable.")
    return row.filename, bytes(row.content)


def _addr(value):
    if not value:
        return ""
    return norm(expand_street_suffixes(norm(value).replace(",", " ").replace(".", ""))).removesuffix(" usa")


def store_address(store):
    if not store or not store.address:
        return None
    return ", ".join(filter(None, [store.address, store.city, " ".join(filter(None, [store.state, store.zip]))]))


def match_radius(session):
    return session.scalar(text("SELECT (data->>'meters')::int FROM gps_analysis "
                               "WHERE kind='radius' ORDER BY id DESC LIMIT 1"))


def distance(store, lat, lon):
    if None not in (lat, lon, store.latitude, store.longitude):
        return round(haversine_miles(lat, lon, store.latitude, store.longitude)*1609.344, 1)



class Directory:
    """Use exact, auditable evidence. Current truck assignments are suggestions only."""

    def __init__(self, session):
        self.aliases = defaultdict(list)
        self.revision = 0
        for row in records(session, "mapping"):
            data = row["data"]
            self.aliases[data["kind"], norm(data["value"])].append(data)
            self.revision = row["id"]
        self.people = {r.id: r for r in session.scalars(select(Employee))}
        self.stores = {r.id: r for r in session.scalars(select(Store))}
        self.index = defaultdict(set)
        self.unresolved = {}
        for person in self.people.values():
            for field in ("full_name", "employee_number", "truck_number"):
                v = norm(getattr(person, field))
                if v:
                    self.index[field, v].add(person.id)
        for store in self.stores.values():
            self.index["store", norm(store.store_number)].add(store.id)
            if store_key(store.store_number):
                self.index["explicit_store", store_key(store.store_number)].add(store.id)
            if store.address:
                address = " ".join(filter(None, [store.address, store.city, store.state, store.zip]))
                self.index["address", _addr(address)].add(store.id)
            if store.latitude is not None and store.longitude is not None:
                self.index["point", (store.latitude, store.longitude)].add(store.id)
        self.points = sorted((s.latitude, s.id) for s in self.stores.values()
                             if s.latitude is not None and s.longitude is not None)
        self.radius = match_radius(session)
        self.cache = {}

    def lookup(self, kind, value, day):
        for m in reversed(self.aliases[kind, norm(value)]):
            if m.get("from", "") <= day <= m.get("to", "9999-12-31"):
                return m
        return {}

    def issue(self, kind, value, reason, candidates):
        if value:
            self.unresolved[kind, value] = dict(kind=kind, value=value, reason=reason, candidates=sorted(candidates))

    def identify(self, event, day):
        driver, identifier, truck = event["driver"], event["driver_id"], event["vehicle"]
        alias = self.lookup("driver", identifier, day) or self.lookup("driver", driver, day)
        vehicle = self.lookup("vehicle", truck, day)
        candidates = self.index["truck_number", norm(truck)]
        if not vehicle:
            self.issue("vehicle", truck, "No effective-dated vehicle relationship", candidates)
        ids = self.index["employee_number", norm(identifier)] if identifier else self.index["full_name", norm(driver)]
        person = self.people.get(alias.get("employee_id"))
        if not alias and len(ids) == 1:
            person = self.people[next(iter(ids))]
        attribution = "Confirmed driver"
        if not person:
            if identifier or driver:
                self.issue("driver", identifier or driver, "Ambiguous driver" if len(ids) > 1 else "Unmatched driver", ids)
            elif vehicle.get("employee_id"):
                person = self.people.get(vehicle["employee_id"])
            attribution = ("Vehicle-assignment inference" if person else
                           "Team/vehicle activity" if vehicle.get("team_id") else "Unresolved attribution")
        return dict(employee_id=person.id if person else None, employee=person.full_name if person else None,
                    team_id=vehicle.get("team_id") or (person.team_id if person else None), attribution=attribution,
                    vehicle_resolved=bool(vehicle))

    def resolve(self, point, day, subject, radius):
        cache_key = (tuple(point.items()), day, subject["employee_id"], subject["team_id"], radius)
        if cache_key not in self.cache:
            self.cache[cache_key] = self._resolve(point, day, subject, radius)
        return self.cache[cache_key]

    def _resolve(self, p, day, subject, radius):
        lat, lon = p.get("lat"), p.get("lon")
        value = p.get("location") or p.get("labels") or p.get("store") or (f"{lat},{lon}" if lat is not None else "")
        alias = self.lookup("location", value, day)
        applies = all(not alias.get(k) or alias[k] == subject[k] for k in ("employee_id", "team_id"))
        # Redact a residence for everyone, but only infer commuting for the
        # specifically linked employee or team. Category alone is insufficient.
        own_home = bool(alias.get("category") == "home" and applies and
                        (alias.get("employee_id") or alias.get("team_id")))
        places = {norm(v) for v in p.get("places", "").split(",") if norm(v)}
        suggestions = set().union(*(self.index["store", place] for place in places))
        ids = self.index["explicit_store", store_key(p.get("store"))]
        address = self.index["address", _addr(p.get("location"))]
        coordinates = self.index["point", (lat, lon)]
        labels = {norm(label) for label in (p.get("labels") or "").split(",")}
        for label in labels:
            code = re.match(r"^(\d+)\s*[-–]", label)
            if code:
                suggestions.update(self.index["store", code[1]])
        distances = {}
        if lat is not None and radius:
            lo = bisect_left(self.points, (lat - .003,))
            hi = bisect_right(self.points, (lat + .003, float("inf")))
            for _, key in self.points[lo:hi]:
                meters = distance(self.stores[key], lat, lon)
                if meters <= radius:
                    distances[key] = meters
        nearby = set(distances)
        evidence = ids | address | coordinates
        # Require corroboration for parking-lot offsets. A nearby store by itself
        # is only a review candidate, even when it is the sole nearby store.
        for key in nearby:
            candidate = self.stores[key]
            street = _addr((p.get("location") or "").split(",")[0])
            if (key in suggestions or (candidate.address and street == _addr(candidate.address))
                    or (candidate.store_name and norm(candidate.store_name) == norm(p.get("location")))):
                evidence.add(key)
        candidates = evidence | nearby | suggestions
        category = alias.get("category", "unclassified")
        store = self.stores.get(alias.get("store_id"))
        status, reason = "Confirmed", "Approved location mapping"
        if not alias:
            chosen = self.stores[next(iter(evidence))] if len(evidence) == 1 else None
            offset = distance(chosen, lat, lon) if chosen else None
            conflict = (offset is not None and offset > max(radius, 200)) or bool(p.get("store") and not ids)
            if chosen and len(candidates) == 1 and not conflict:
                store, category = chosen, "store"
                if ids:
                    reason = "Store number"
                else:
                    status = "Inferred"
                    reason = ("Inventory address" if address else "Exact store coordinates" if coordinates
                              else "Nearby store and Verizon store ID" if suggestions
                              else "Nearby store and matching street or name")
            else:
                if candidates or p.get("store") or places:
                    category = "unresolved"
                status = "Ambiguous" if len(candidates) > 1 or conflict else "Unmatched"
                reason = ("Multiple store candidates" if len(candidates) > 1 else
                          "Store number or coordinates conflict" if conflict else
                          "Nearby store needs supporting evidence" if nearby else
                          "Place ID alone is insufficient" if places else "No unique store evidence")
                self.issue("location", value, reason, candidates)
                if value:
                    self.unresolved["location", value].update(
                        labels=p.get("labels"), places=p.get("places"),
                        stores=[dict(number=self.stores[k].store_number, meters=distance(self.stores[k], lat, lon))
                                for k in sorted(candidates)])
        if category == "store" and not store:
            category, status, reason = "unresolved", "Unmatched", "Mapped store unavailable"
            self.issue("location", value, reason, [])
        label = alias.get("label") or p.get("location") or p.get("labels") or "Unidentified location"
        address = store_address(store)
        address_status = "Confirmed in Stores" if address else "Unresolved"
        if not store and category != "home" and re.match(r"^\d+\s+\D", p.get("location") or ""):
            address = p["location"]
            address_status = "Verizon report"
        if store:
            names = {m[2].strip() for raw in (p.get("labels") or "").split(",")
                     if (m := re.fullmatch(r"(\d+)\s*[-–]\s*(.+)", raw.strip()))
                     and m[1] == store.store_number}
            name = store.store_name or (next(iter(names)) if len(names) == 1 else "Store")
            label = f"{name} #{store.store_number}"
            if not address and re.match(r"^\d+\s+\D", p.get("location") or ""):
                address, address_status = p["location"], "Estimated from Verizon stop"
        if category == "home":
            label, lat, lon = "Home", None, None
        return dict(location=label, category=category, own_home=own_home,
                    base=bool(category != "home" and alias.get("base") and applies),
                    store_id=store.id if store else None, store_number=store.store_number if store else None,
                    lat=lat, lon=lon, address=address, address_status=address_status,
                    match_meters=distance(store, lat, lon) if store else None,
                    location_id=("store:" + str(store.id) if store else digest(norm(value))[:18] if value else None),
                    match=status, match_reason=reason)

    def event(self, data, event_id, source, profile_id, profile):
        event = dict(data)
        if event["kind"] == "travel":
            event["warnings"] = [s for s in event["warnings"] if s != "Short-stop suppression unknown"]
            if not profile.get("suppression"):
                event["warnings"].append("Short-stop suppression unknown")
        for k in ("start", "end"):
            event[k] = datetime.fromisoformat(event[k]) if event[k] else None
        day = event["start"].astimezone(ZoneInfo(profile.get("timezone") or "UTC")).date().isoformat()
        subject = self.identify(event, day)
        radius = self.radius if self.radius is not None else (profile.get("proximity_meters") or 50)
        dest = self.resolve(event.pop("destination"), day, subject, radius)
        origin = self.resolve(event.pop("origin"), day, subject, radius)
        event.update(dest, **subject, id=event_id, source=source, profile_id=profile_id, mapping_version=self.revision,
                     origin=origin["location"], origin_category=origin["category"], origin_store_id=origin["store_id"],
                     origin_base=origin["base"], origin_own_home=origin["own_home"],
                     origin_location_id=origin["location_id"])
        event.setdefault("miles", None)
        return event


def events(session, start, end, profile_id=None):
    _require(session)
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Select a timezone-aware GPS period.")
    rows = session.execute(text("""
        SELECT e.id,e.evidence,b.profile_id,b.profile,s.batch_id,s.row_num
          FROM gps_events e JOIN gps_support s ON e.id=s.event_id JOIN gps_batches b ON b.id=s.batch_id
         WHERE e.start_at < :last AND (e.start_at >= :first OR e.end_at > :first)
           AND (:profile = '' OR b.profile_id=:profile)
         ORDER BY e.start_at,e.id,s.batch_id,s.row_num
    """), {"first": start, "last": end, "profile": profile_id or ""})
    directory = Directory(session)
    result = {}
    selected = profile_id
    for row in rows:
        if selected and selected != row.profile_id:
            raise ValueError("Choose one GPS report profile to compare like measurements.")
        selected = row.profile_id
        ref = f"#{row.batch_id} row {row.row_num}"
        if row.id in result:
            result[row.id]["source"] += ", " + ref
        else:
            result[row.id] = directory.event(row.evidence, row.id, ref, row.profile_id, row.profile)
            result[row.id]["batch_ids"] = []
        support = result[row.id]["batch_ids"]
        if not support or support[-1] != row.batch_id:
            support.append(row.batch_id)
    return list(result.values())


def _impact(session, batch_id):
    batch = session.execute(text("""
        SELECT id,profile,profile_id,receipt FROM gps_batches WHERE id=:batch AND removed_at IS NULL
    """), {"batch": batch_id}).first()
    if not batch:
        raise ValueError("Select a retained GPS import.")
    directory = Directory(session)
    shared, changes, employees = set(), [], set()
    for row in session.execute(text("""
        SELECT e.id,e.evidence,array_agg(DISTINCT s.batch_id) AS batches FROM gps_events e
        JOIN gps_support s ON s.event_id=e.id
        WHERE e.id IN (SELECT event_id FROM gps_support WHERE batch_id=:batch)
        GROUP BY e.id ORDER BY e.id
    """), {"batch": batch_id}):
        if len(row.batches) > 1:
            shared.update(row.batches)
        else:
            changes.append(row.id)
        subject = directory.event(row.evidence, row.id, "", batch.profile_id, batch.profile)
        if subject["employee_id"]:
            employees.add(subject["employee_id"])
    shared.discard(batch_id)
    dates = batch.receipt["dates"]
    first, last = batch.profile.get("from"), batch.profile.get("to")
    declared = {v.strip() for v in batch.profile.get("vehicles", "").split(",") if v.strip()}
    vehicles = sorted(set(batch.receipt["vehicles"]) | declared)
    if first and last:
        for truck in declared:
            for mapping in directory.aliases["vehicle", norm(truck)]:
                if (mapping.get("employee_id") and mapping.get("from", "") <= last and
                        mapping.get("to", "9999-12-31") >= first):
                    employees.add(mapping["employee_id"])
    review_ids = [r["id"] for r in records(session, "review")
                  if (r["data"].get("date") in dates or
                      (first and last and first <= r["data"].get("date", "") <= last)) and
                  (not r["data"].get("vehicle") or r["data"].get("vehicle") in vehicles)]
    return dict(batch=batch_id, dates=dates, declared_start=first or None, declared_end=last or None,
                vehicles=vehicles, employees=sorted(employees), reviews=review_ids,
                retained_imports=sorted(shared), unsupported_events=len(changes),
                retained_events=batch.receipt["counts"]["events"] - len(changes),
                reports="Recompute overlapping GPS reports and adjacent sessions. Prior downloads and reviews remain.",
                revision=digest([changes, directory.revision]))


def _erase(session, actor, impact):
    params = {"batch": impact["batch"], "actor": actor}
    session.execute(text("""
        WITH supported AS (
            DELETE FROM gps_support WHERE batch_id=:batch RETURNING event_id
        )
        DELETE FROM gps_events e WHERE e.id IN (SELECT event_id FROM supported)
           AND NOT EXISTS (SELECT 1 FROM gps_support s WHERE s.event_id=e.id AND s.batch_id<>:batch)
    """), params)
    session.execute(text("DELETE FROM gps_rows WHERE batch_id=:batch"), params)
    session.execute(text("""
        UPDATE gps_batches SET removed_at=now(),removed_by=:actor,content=NULL WHERE id=:batch
    """), params)
    record(session, actor, "removal", impact)


def remove(session, actor, batch_id, confirm=None):
    _require(session, bool(confirm))
    impact = _impact(session, batch_id)
    token = digest(["remove", session.scalar(text("SELECT current_schema()")), actor, impact])
    if confirm:
        if confirm != token:
            raise ValueError("Removal impact changed. Preview the import again.")
        _erase(session, actor, impact)
    return dict(impact=impact, token=token, removed=bool(confirm))


def _identity(event):
    # Conservative collision guard. Matching a key alone never establishes
    # equivalence. Compare every normalized value (including places and times).
    key = (["provider", event["provider"], event["kind"]] if event["provider"] else
           [norm(event["vehicle"]), event["kind"], event["start"]])
    evidence = {k: v for k, v in event.items() if k != "warnings"}
    return digest(key), digest(evidence)


def _existing(session, keys, replace):
    rows = session.execute(text("""
        SELECT e.identity_key,e.id,array_agg(DISTINCT s.batch_id ORDER BY s.batch_id) support
          FROM gps_events e JOIN gps_support s ON e.id=s.event_id
         WHERE e.identity_key=ANY(:keys) AND s.batch_id<>:replace
         GROUP BY e.id
    """), {"keys": sorted(keys), "replace": replace or 0})
    return {row.identity_key: (row.id, row.support) for row in rows}


def _plan(session, rows, preview, replace):
    directory = Directory(session)
    keys = set()
    for row in rows:
        row["links"] = []
        for event in row["events"]:
            key, event_id = _identity(event)
            keys.add(key)
            row["links"].append((key, event_id, event))
    existing = _existing(session, keys, replace)
    seen, new = {}, {}
    overlaps, conflicts, dates, vehicles = set(), [], set(), set()
    errors, outcomes = [], Counter()
    employees, locations, incomplete = set(), set(), set()
    vehicle_dates = defaultdict(set)
    file_events = []
    profile = preview["profile"]
    zone = ZoneInfo(profile["timezone"] or "UTC")
    for row in rows:
        number = row["row_num"]
        if row["outcome"] == "invalid":
            errors.append(dict(row=number, reason=row["reason"]))
        elif row["links"]:
            duplicate = True
            for key, event_id, event in row["links"]:
                if key in existing:
                    old, batches = existing[key]
                    overlaps.update(batches)
                    if old != event_id:
                        conflicts.append(dict(row=number, imports=batches))
                        row.update(outcome="conflict", reason="Different evidence for this event")
                        break
                else:
                    duplicate = False
            if row["outcome"] != "conflict":
                if duplicate:
                    row["outcome"] = "duplicate"
                for key, event_id, event in row["links"]:
                    if key not in existing:
                        new[event_id] = dict(id=event_id, identity_key=key, start_at=event["start"],
                                             end_at=event["end"], evidence=event)
                        existing[key] = (event_id, [])
                    if event_id in seen:
                        continue
                    data = directory.event(event, event_id, "", preview["profile_id"], profile)
                    file_events.append(data)
                    seen[event_id] = (data["employee_id"], data["store_id"], data["category"])
                    if data["employee_id"]:
                        employees.add(data["employee_id"])
                    if data["category"] not in ("unclassified", "unresolved"):
                        locations.add(data["location_id"])
                    first = data["start"].astimezone(zone).date()
                    last = first
                    if data["end"] and data["end"] > data["start"]:
                        last = (data["end"]-timedelta(microseconds=1)).astimezone(zone).date()
                    observed = {(first+timedelta(days=i)).isoformat() for i in range((last-first).days+1)}
                    dates.update(observed)
                    vehicle_dates[data["vehicle"]].update(observed)
                    vehicles.add(data["vehicle"])
                    if data["duration_minutes"] is None or (data["kind"] == "travel" and data["miles"] is None):
                        incomplete.add(event_id)
        outcomes[row["outcome"]] += 1
    issues = Counter(kind for kind, _ in directory.unresolved)
    gap = session.scalar(text("SELECT data->>'gap' FROM gps_analysis WHERE kind='shared' ORDER BY id DESC LIMIT 1"))
    visits, store_visits = file_sessions(file_events, float(gap or 5))
    counts = dict(ambiguous_matches=sum(r["reason"].startswith(("Multiple", "Ambiguous")) for r in directory.unresolved.values()),
                  file_stop_sessions=visits, file_store_visits=store_visits, rows=len(rows), accepted=outcomes["accepted"], ignored=outcomes["ignored"],
                  invalid=outcomes["invalid"], duplicates=outcomes["duplicate"], conflicts=outcomes["conflict"],
                  events=len(seen), added=len(new), linked=len(seen)-len(new), vehicles=len(vehicles),
                  matched_employees=len(employees), unmatched_drivers=issues["driver"],
                  unresolved_vehicles=issues["vehicle"], matched_locations=len(locations),
                  unresolved_locations=issues["location"], incomplete_events=len(incomplete), observed_dates=len(dates))
    matches = {}
    for e in file_events:
        if e["kind"] == "stop" and e["store_id"]:
            matches.setdefault((e["store_id"], e["match_reason"]), dict(
                number=e["store_number"], name=e["location"], address=e["address"],
                status=e["address_status"], meters=e["match_meters"], reason=e["match_reason"]))
    preview["store_matches"] = list(matches.values())
    receipt = dict(counts=counts, dates=sorted(dates), vehicles=sorted(vehicles), overlaps=sorted(overlaps),
                   vehicle_dates={k: sorted(v) for k, v in vehicle_dates.items()})
    preview.update(receipt, errors=errors, conflicts=conflicts, unresolved=list(directory.unresolved.values()),
                   impact=_impact(session, replace) if replace else {}, mapping_version=directory.revision)
    return receipt, list(new.values()), digest([seen,gap])


def _store(session, actor, filename, payload, preview, rows, receipt, new):
    layout = {k: preview[k] for k in ("header", "headers", "mapping", "delimiter", "encoding", "sheet") if k in preview}
    batch = session.scalar(text("""
        INSERT INTO gps_batches(actor,filename,fingerprint,parser,profile_id,profile,layout,receipt,content)
        VALUES (:actor,:filename,:fingerprint,:parser,:profile_id,cast(:profile as jsonb),
                cast(:layout as jsonb),cast(:receipt as jsonb),:payload) RETURNING id
    """), dict(actor=actor, filename=filename, fingerprint=preview["batch_key"], parser=preview["parser"],
               profile_id=preview["profile_id"], profile=_json(preview["profile"]), layout=_json(layout),
               receipt=_json(receipt), payload=payload))
    for pos in range(0, len(new), 1000):
        session.execute(text("""
            INSERT INTO gps_events(id,identity_key,start_at,end_at,evidence)
            SELECT * FROM jsonb_to_recordset(cast(:data as jsonb))
            AS n(id text,identity_key text,start_at timestamptz,end_at timestamptz,evidence jsonb)
        """), {"data": _json(new[pos:pos+1000])})
    for pos in range(0, len(rows), 1000):
        chunk = rows[pos:pos+1000]
        raw = [{k: row[k] for k in ("row_num", "raw", "outcome", "reason")} for row in chunk]
        session.execute(text("""
            INSERT INTO gps_rows(batch_id,row_num,raw,outcome,reason)
            SELECT :batch,r.* FROM jsonb_to_recordset(cast(:data as jsonb))
            AS r(row_num integer,raw jsonb,outcome text,reason text)
        """), {"batch": batch, "data": _json(raw)})
        links = [dict(row_num=r["row_num"], event_id=event_id)
                 for r in chunk for _, event_id, _ in r["links"]]
        session.execute(text("""
            INSERT INTO gps_support(batch_id,row_num,event_id)
            SELECT :batch,s.* FROM jsonb_to_recordset(cast(:data as jsonb))
            AS s(row_num integer,event_id text)
        """), {"batch": batch, "data": _json(links)})
    return batch


def upload(session, actor, filename, payload, options):
    if not isinstance(options, dict):
        raise ValueError("Check GPS options.")
    confirm = options.get("confirm")
    if confirm and not isinstance(confirm, str):
        raise ValueError("Preview this file before confirming.")
    replace = int(options.get("replace") or 0)
    if not 0 <= replace < 2**63:
        raise ValueError("Check the selected replacement.")
    _require(session, bool(confirm))

    def saved(headers):
        return session.scalar(text("""
            SELECT layout->'mapping' FROM gps_batches WHERE layout->'headers'=cast(:headers as jsonb)
            AND removed_at IS NULL ORDER BY id DESC LIMIT 1
        """), {"headers": _json(headers)}) or {}

    fingerprint = hashlib.sha256(payload).hexdigest()
    preview, rows = prepare(filename, payload, options, saved)
    receipt, new, revision = _plan(session, rows, preview, replace)
    profile = preview["profile"]
    vehicles = sorted({norm(v) for v in profile["vehicles"].split(",") if norm(v)})
    # Header-only files can be byte-identical for different reporting windows.
    # Keep the source SHA-256 and distinguish explicitly confirmed windows.
    columns = {k for k, v in preview["mapping"].items() if v}
    empty = ({"vehicle", "date", "start", "end", "location", "duration"} <= columns
             and not preview["sample"] and not preview["errors"] and not preview["counts"]["events"]
             and not preview["conflicts"]
             and all(not any(cell.strip() for cell in row["raw"]) for row in rows))
    confirmed = bool(empty and options.get("confirm_empty") is True and
                     profile["coverage"] == "complete" and vehicles)
    batch_key = (digest([fingerprint, profile["from"], profile["to"], vehicles])
                 if confirmed else fingerprint)
    identical = session.scalar(text("""
        SELECT id FROM gps_batches WHERE fingerprint=:hash AND removed_at IS NULL AND id<>:replace
    """), {"hash": batch_key, "replace": replace})
    if confirmed:
        receipt.update(source_sha256=fingerprint, confirmed_empty=True)
    preview.update(fingerprint=fingerprint, batch_key=batch_key, empty_report=empty,
                   id=None, duplicate_of=identical, **receipt)
    problems = []
    if identical:
        problems.append(f"File already retained as import #{identical}. Use replacement to correct its settings.")
    if preview["conflicts"]:
        problems.append("Conflicting events require a corrected source or explicit replacement.")
    if empty and not confirmed:
        problems.append("No activity rows. Confirm complete coverage, dates, vehicles and timezone only if verified.")
    elif not preview["counts"]["events"] and not confirmed:
        problems.append("No valid detail rows. Check the headings, mappings and report settings.")
    if replace and preview["errors"]:
        problems.append("Fix invalid rows before replacing retained evidence.")
    if preview["profile"]["coverage"] == "complete" and preview["errors"]:
        problems.append("Fix invalid rows or select partial coverage.")
    scope = session.scalar(text("SELECT current_schema()"))
    token = digest([scope, actor, filename, preview, revision, replace]) if not problems else None
    preview.update(token=token, problems=problems)
    if confirm:
        if token != confirm:
            raise ValueError("The source, mapping or impact changed. Preview again.")
        if replace:
            _erase(session, actor, preview["impact"])
        preview["id"] = _store(session, actor, filename, payload, preview, rows, receipt, new)
        record(session, actor, "import", dict(batch=preview["id"], replacement=replace or None,
                                             mapping_version=preview["mapping_version"], revision=revision))
    return preview


def unresolved(session, batch_id):
    _require(session)
    directory = Directory(session)
    for row in session.execute(text("""
        SELECT e.id,e.evidence,b.profile_id,b.profile FROM gps_events e
        JOIN gps_support s ON e.id=s.event_id JOIN gps_batches b ON b.id=s.batch_id
        WHERE b.id=:batch AND b.removed_at IS NULL ORDER BY s.row_num,e.id
    """), {"batch": batch_id}):
        directory.event(row.evidence, row.id, "", row.profile_id, row.profile)
    return list(directory.unresolved.values())
