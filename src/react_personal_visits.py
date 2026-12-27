"""Private itineraries in a selected workspace. Only store check-ins enter Site Visits."""
from datetime import datetime, time, timezone
from io import BytesIO
from hashlib import sha256
import json
from uuid import UUID

import pandas as pd
from sqlalchemy import select, text

from src.exports import excel_bytes
from src.models import AuditLog, SiteVisit, Store
from src.pdf_reports import build_pdf_document
from src.personal_routing import Travel, coords, order_stops, road_provider, road_table
from src.react_site_visits import CHECKLIST, locked_open_visit, parse_date
from src.react_territories import TerritoryConflict

STORE_FIELDS = (Store.id.label("store_id"), Store.store_number, Store.address, Store.city,
                Store.state, Store.zip, Store.latitude, Store.longitude)
MODES = ("recommended", "closest", "furthest", "outward", "custom")
STALE = "This route changed. Reopen it from Saved Routes before continuing."


def identifier(value):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise ValueError("Select a saved record.")
    return value


def string(value, size):
    if not isinstance(value, str) or len(value) > size or "\x00" in value:
        raise ValueError(f"Enter text up to {size} characters.")
    return value.strip()


def located(row):
    return all(type(row.get(key)) in (float, int) and -limit <= row[key] <= limit
               for key, limit in (("latitude", 90), ("longitude", 180))) and bool(row["latitude"] or row["longitude"])


def place(value):
    if not isinstance(value, dict) or not located(value):
        raise ValueError("Confirm the location or enter valid coordinates.")
    label = string(value.get("label"), 100)
    if not label:
        raise ValueError("Name the location.")
    return dict(label=label, address=string(value.get("address", ""), 400),
                latitude=float(value["latitude"]), longitude=float(value["longitude"]))


def inventory(session, ids=None):
    query = select(*STORE_FIELDS).where(Store.active.is_(True)).order_by(Store.store_number)
    if ids is not None:
        query = query.where(Store.id.in_(ids)).with_for_update(read=True)
    rows = [dict(row) for row in session.execute(query).mappings()]
    for row in rows:
        if not located(row):
            row.update(latitude=None, longitude=None)
    return rows


def brief(session, owner, day):
    """Only today's next stop. Keep home, endpoints and notes off the dashboard."""
    args = {"owner": owner, "day": parse_date(day)}
    rows = session.execute(text("""
        select id, name, version, plan->'stops' as stops
        from personal_routes where owner_id=:owner and day=:day
        order by updated_at desc, id desc
    """), args).mappings()
    remaining = visited = planned = 0
    upcoming = None
    for route in rows:
        for index, stop in enumerate(route["stops"]):
            if stop.get("skipped"):
                continue
            if "store_id" in stop:
                planned += 1
                visited += int("visit_id" in stop)
            if not finished(stop):
                remaining += 1
                if not upcoming:
                    upcoming = dict(id=route["id"], version=route["version"], name=route["name"],
                                    index=index, stop=stop)
    recorded = session.scalar(text("""
        select count(*) from personal_checkins c join site_visits v on v.id=c.visit_id
        where c.owner_id=:owner and v.visit_date=:day and v.status='Completed'
    """), args)
    recent = None
    if not upcoming:
        row = session.execute(text("""
            select id, day from personal_routes
            where owner_id=:owner and day between cast(:day as date)-14 and cast(:day as date)-1
              and exists (select from jsonb_array_elements(plan->'stops') stop
                          where not (stop ?| array['visit_id','arrived','skipped']))
            order by day desc, updated_at desc, id desc limit 1
        """), args).mappings().first()
        if row:
            recent = dict(row)
    return dict(next=upcoming, planned=planned, visited=visited, remaining=remaining,
                recorded=recorded, recent=recent)


def overview(session, owner, day):
    asm = session.scalar(text("""
        select coalesce(nullif(trim(concat_ws(' ',first_name,last_name)),''),username)
        from public.app_users where 'fp_' || account_slug=current_schema()
    """))
    home = session.scalar(text("""
        select concat_ws(', ', to_jsonb(u)->>'street_address', to_jsonb(u)->>'city',
                         to_jsonb(u)->>'state', to_jsonb(u)->>'zip_code')
        from public.app_users u where id=:owner and nullif(to_jsonb(u)->>'street_address','') is not null
    """), {"owner": owner})
    places = session.execute(text("""
        select id,place from personal_places where owner_id=:owner order by id desc
    """), {"owner": owner}).mappings().all()
    routes = session.execute(text("""
        select id, name, day, version,
               count(*) filter(where stop ? 'store_id') planned,
               count(*) filter(where stop ? 'visit_id') visited,
               count(*) filter(where stop ? 'store_id' and stop ? 'skipped') skipped,
               count(*) filter(where not (stop ?| array['visit_id','arrived','skipped'])) outstanding
        from personal_routes, lateral jsonb_array_elements(plan->'stops') stop
        where owner_id=:owner group by id order by day desc, updated_at desc, id desc
    """), {"owner": owner}).mappings()
    plans = session.execute(text("""
        select id, store_id, scheduled_date, status, visit_type, updated_at from site_visits
        where status in ('Planned','In Progress') order by scheduled_date, id
    """)).mappings()
    today = session.execute(text("""
        select v.id, s.store_number, c.local_time, c.route_id, v.comments, v.updated_at
        from personal_checkins c join site_visits v on v.id=c.visit_id join stores s on s.id=v.store_id
        where c.owner_id=:owner and v.visit_date=:day and v.status='Completed'
        order by c.local_time desc, v.id desc
    """), {"owner": owner, "day": parse_date(day)}).mappings()
    return dict(asm=asm, home=home, road_available=bool(road_provider()), stores=inventory(session), places=[dict(row) for row in places],
                routes=[dict(row) for row in routes], appointments=[dict(row) for row in plans],
                today=[dict(row) for row in today])


def endpoint(plan):
    return plan["start"] if plan["end"] == "same" else None if plan["end"] == "last" else plan["end"]


def journey(plan):
    yield plan["start"]
    restarts = {s["after"]: s for s in plan.get("restarts", [])}
    for i, stop in enumerate(plan["stops"], 1):
        if not stop.get("skipped"):
            yield stop
            if i in restarts:
                yield restarts[i]
    if endpoint(plan):
        yield endpoint(plan)


def itinerary(route):
    """Build every displayed leg from the same saved order, without mutating its snapshots."""
    source = route["plan"]
    travel = Travel(source)
    plan = {k: v for k, v in source.items() if k not in ("roads", "restore", "stops", "restarts")}
    plan.update(stops=[], restarts=[], road=bool(travel.table), can_restore="restore" in source)
    previous = source["start"]
    miles = minutes = 0
    restarts = {s["after"]: s for s in source.get("restarts", [])}

    def leg(stop):
        nonlocal previous, miles, minutes
        length, duration = travel.leg(previous, stop)
        previous = stop
        miles += length
        minutes += duration
        return dict(stop, miles=round(length, 1), minutes=round(duration))

    for i, stop in enumerate(source["stops"], 1):
        plan["stops"].append(stop if stop.get("skipped") else leg(stop))
        if i in restarts:
            plan["restarts"].append(leg(restarts[i]))
    if endpoint(source):
        last = leg(endpoint(source))
        plan.update(return_miles=last["miles"], return_minutes=last["minutes"])
    return dict(plan, id=route.get("id"), day=str(route["day"]), name=route["name"],
                version=route.get("version"), miles=round(miles, 1), minutes=round(minutes))


def signature(view):
    return sha256(json.dumps(view, sort_keys=True, default=str).encode()).hexdigest()


def read_route(session, owner, key, version=None, *, lock=False):
    sql = "select id, day, name, version, plan from personal_routes where id=:key and owner_id=:owner"
    row = session.execute(text(sql + (" for update" if lock else "")),
                          {"key": identifier(key), "owner": owner}).mappings().first()
    if not row or (lock and (type(version) is not int or version != row.version)):
        raise TerritoryConflict(STALE)
    return dict(row)


def write_route(session, owner, route):
    params = dict(owner=owner, name=route["name"], day=route["day"], plan=json.dumps(route["plan"]))
    if route.get("id"):
        params["key"] = route["id"]
        sql = """update personal_routes set day=:day, name=:name, plan=cast(:plan as jsonb),
                 version=version+1, updated_at=clock_timestamp() where id=:key and owner_id=:owner returning id"""
    else:
        sql = """insert into personal_routes(owner_id,name,day,plan)
                 values (:owner,:name,:day,cast(:plan as jsonb)) returning id"""
    return session.scalar(text(sql), params)


def finished(stop):
    return "visit_id" in stop or "arrived" in stop


def prepare_route(session, owner, data):
    day = parse_date(data.get("day"))
    name = string(data.get("name", ""), 100) or f"Visits · {day}"
    mode = data.get("mode")
    if mode not in MODES:
        raise ValueError("Select a route preference.")
    speed = data.get("speed", 35)
    if type(speed) is not int or not 1 <= speed <= 80:
        raise ValueError("Choose an average speed from 1 to 80 mph.")
    previous = None
    done = []
    if data.get("id") is not None:
        previous = read_route(session, owner, data["id"], data.get("version"), lock=True)
        done = [s for s in previous["plan"]["stops"] if finished(s)]
    start = previous["plan"]["start"] if done else place(data.get("start"))
    end = data.get("end", "same")
    if end not in ("same", "last"):
        end = place(end)
    items = data.get("stops")
    if not isinstance(items, list) or len(items) + len(done) > 100 or not all(isinstance(s, dict) for s in items):
        raise ValueError("Choose up to 100 stops.")
    ids = [identifier(item["store_id"]) for item in items if "store_id" in item]
    stores = {s["store_id"]: s for s in inventory(session, ids)}
    active, skipped = [], []
    seen = {s.get("store_id", (s["latitude"], s["longitude"])) for s in done}
    for item in items:
        if "store_id" in item:
            key = item["store_id"]
            stop = stores.get(key)
            if not stop or stop["store_number"] != item.get("store_number"):
                raise TerritoryConflict("A store changed or is inactive. Remove it or select it again.")
            if not located(stop):
                raise ValueError(f"Store {stop['store_number']} needs coordinates before routing.")
        else:
            stop = place(item)
            key = (stop["latitude"], stop["longitude"])
        if key in seen:
            raise ValueError("Remove duplicate stops before saving.")
        seen.add(key)
        if item.get("skipped") is True:
            skipped.append({**stop, "skipped": True})
        else:
            active.append(dict(stop, locked=True) if item.get("locked") is True else stop)
    if not seen:
        raise ValueError("Add a store or destination.")
    restarts = previous["plan"].get("restarts", []) if done else []
    plan = dict(start=start, end=end, mode=mode, speed=speed, stops=done + active + skipped, restarts=restarts)
    if data.get("road") is True:
        plan["roads"] = road_table(journey(plan))
    if data.get("as_shown") is not True:
        origin = remaining_origin(plan, done)
        ordered = order_stops(active, origin, endpoint(plan), mode, Travel(plan))
        plan["stops"] = done + ordered + skipped
    return dict(id=data.get("id"), version=data.get("version"), name=name, day=day, plan=plan)


def save_route(session, owner, data):
    route = prepare_route(session, owner, data)
    if data.get("preview") is True:
        view = itinerary(route)
        return dict(route=view, signature=signature(view))
    if "signature" in data and signature(itinerary(route)) != data["signature"]:
        raise TerritoryConflict("Locations or estimates changed. Generate a new preview before saving.")
    # If the improvement was accepted in the unsaved preview, keep its original
    # permutation through the first save. Never accept a second set of locations.
    if "original_order" in data:
        original = data["original_order"]
        prior_mode = data.get("original_mode")
        stops = route["plan"]["stops"]
        if (route["id"] or prior_mode not in MODES or not isinstance(original, list)
                or not all(type(i) is int for i in original) or sorted(original) != list(range(len(stops)))
                or any(original[i] != i for i, stop in enumerate(stops) if stop.get("locked") or stop.get("skipped"))):
            raise ValueError("Regenerate the original route before saving.")
        route["plan"]["restore"] = dict(indices=original, mode=prior_mode, restarts=[])
    return {"id": write_route(session, owner, route)}


def remaining_origin(plan, done):
    if not done:
        return plan["start"]
    return next((p for p in plan.get("restarts", []) if p["after"] == len(done)), done[-1])


def rethink(session, owner, data):
    """Only an explicit, version-checked confirmation can write a suggested order."""
    draft = data.get("draft")
    action = data.get("action", "preview")
    if draft is not None:
        if action != "preview" or not isinstance(draft, dict) or draft.get("id") is not None:
            raise ValueError("Generate a new draft first.")
        route = prepare_route(session, owner, dict(draft, as_shown=True))
    else:
        route = read_route(session, owner, data.get("id"), data.get("version"), lock=action != "preview")
        if route["version"] != data.get("version"):
            raise TerritoryConflict(STALE)
    plan = route["plan"]
    if action == "restore":
        if "restore" not in plan:
            raise TerritoryConflict(STALE)
        previous = plan.pop("restore")
        plan["stops"] = [plan["stops"][i] for i in previous.pop("indices")]
        plan.update(previous)
        return {"id": write_route(session, owner, route)}
    if action not in ("preview", "accept"):
        raise ValueError("Choose a route action.")

    done = [s for s in plan["stops"] if finished(s)]
    skipped = [s for s in plan["stops"] if s.get("skipped")]
    active = [s for s in plan["stops"] if not finished(s) and not s.get("skipped")]
    if not active:
        raise ValueError("This route has no remaining stops.")
    before = dict(mode=plan["mode"], restarts=plan.get("restarts", []))
    changed_origin = False
    if data.get("origin") is not None:
        if not done:
            raise ValueError("Change the start in Edit route.")
        origin = place(data["origin"])
        changed_origin = coords(origin) != coords(remaining_origin(plan, done))
        if changed_origin:
            plan["restarts"] = [p for p in before["restarts"] if p["after"] < len(done)]
            plan["restarts"].append(dict(origin, after=len(done)))
            if plan.get("roads"):
                before["roads"] = plan["roads"]
                plan["roads"] = road_table(journey(plan))
    origin = remaining_origin(plan, done)
    target = endpoint(plan)
    travel = Travel(plan)
    baseline = itinerary(route) if changed_origin else None
    ordered = order_stops(active, origin, target, "recommended", travel, thorough=True)

    def totals(sequence):
        points = [origin, *sequence] + ([target] if target else [])
        return tuple(map(sum, zip(*(travel.leg(a, b) for a, b in zip(points, points[1:])))))

    old_miles, old_time = totals(active)
    miles, minutes = totals(ordered)
    # Never sell an equal-cost reversal or rounding noise as a saving.
    better = round(miles, 1) < round(old_miles, 1) or (
        miles <= old_miles and round(minutes) < round(old_time))
    if not better:
        ordered = active
        miles, minutes = old_miles, old_time
    if better or changed_origin:
        upcoming = done + ordered + skipped
        before["indices"] = [upcoming.index(s) for s in plan["stops"]]
        plan["stops"] = upcoming
        if draft is None:
            plan["restore"] = before
        if better:
            plan["mode"] = "recommended"
    view = itinerary(route)
    comparison = dict(route=view, baseline=baseline, improved=better, changed_origin=changed_origin,
                      current=[round(old_miles, 1), round(old_time)], proposed=[round(miles, 1), round(minutes)],
                      percent=round(100 * (old_miles - miles) / old_miles, 1) if old_miles else 0,
                      exact=sum(not s.get("locked") for s in active) <= 14)
    if action == "preview":
        return dict(comparison, signature=signature(comparison), route_signature=signature(view))
    if not (better or changed_origin) or signature(comparison) != data.get("signature"):
        raise TerritoryConflict("The proposal changed. Choose Rethink Route again.")
    return {"id": write_route(session, owner, route)}


def move_to_completed(route, stop):
    route["plan"].pop("restore", None)
    stops = route["plan"]["stops"]
    stops.remove(stop)
    stops.insert(sum(map(finished, stops)), stop)


def visit_fields(data):
    day = parse_date(data.get("day"))
    try:
        clock = time.fromisoformat(data.get("time", ""))
    except (ValueError, TypeError):
        raise ValueError("Enter a valid visit time.") from None
    if clock.tzinfo:
        raise ValueError("Use the local visit time.")
    return day, clock, string(data.get("notes", ""), 8000)


def record(session, actor, data):
    owner = actor["id"]
    route = stop = None
    if data.get("route_id") is not None:
        route = read_route(session, owner, data["route_id"], data.get("version"), lock=True)
        stops = route["plan"]["stops"]
        index = data.get("index")
        if type(index) is not int or not 0 <= index < len(stops):
            raise TerritoryConflict(STALE)
        stop = stops[index]
        if finished(stop) or stop.get("skipped") or stop.get("store_id") != data.get("store_id"):
            raise TerritoryConflict(STALE)
        if "store_id" not in stop:
            stop["arrived"] = True
            move_to_completed(route, stop)
            return {"route_id": write_route(session, owner, route)}
    day, clock, notes = visit_fields(data)
    stores = inventory(session, [identifier(data.get("store_id"))])
    if not stores or stores[0]["store_number"] != data.get("store_number") or (
            stop and stop["store_number"] != data["store_number"]):
        raise TerritoryConflict("The store changed. Select an active store again.")
    try:
        request_id = str(UUID(str(data.get("request_id"))))
    except ValueError:
        raise ValueError("Reload before recording this visit.") from None
    previous = None
    if data.get("visit_id") is not None:
        visit = locked_open_visit(session, {"visit_id": data["visit_id"], "version": data.get("visit_version")})
        if visit.store_id != data["store_id"]:
            raise TerritoryConflict("The appointment belongs to another store.")
        previous = json.dumps(dict(status=visit.status, comments=visit.comments, visit_date=visit.visit_date), default=str)
        notes = "\n".join(filter(None, (visit.comments, notes)))
    else:
        visit = SiteVisit(store_id=data["store_id"], scheduled_date=route["day"] if route else day,
                          visit_type="Site Visit", **dict.fromkeys(CHECKLIST, "Not Checked"))
        session.add(visit)
    visit.status, visit.visit_date, visit.comments = "Completed", day, notes
    session.flush()
    label = actor["username"]
    inserted = session.scalar(text("""
        insert into personal_checkins(visit_id,owner_id,recorded_by,local_time,route_id,previous,request_id,visit_version)
        values (:id,:owner,:label,:clock,:route,cast(:previous as jsonb),:request_id,:version)
        on conflict (owner_id,request_id) do nothing returning visit_id
    """), dict(id=visit.id, owner=owner, label=label, clock=clock, route=data.get("route_id"),
               previous=previous, request_id=request_id, version=visit.updated_at))
    if not inserted:
        raise TerritoryConflict("This visit was already recorded. Refresh Visit History.")
    if route:
        stop.update(visit_id=visit.id, visit_version=visit.updated_at.isoformat(), day=day.isoformat(), time=clock.isoformat())
        move_to_completed(route, stop)
        write_route(session, owner, route)
    session.add(AuditLog(action_type="site visit recorded", table_name="site_visits", record_id=visit.id,
                         description=f"Store visit recorded by {label}."))
    return {"id": visit.id}


def correct(session, actor, data):
    owner = actor["id"]
    check = session.execute(text("""
        select * from personal_checkins where visit_id=:visit and owner_id=:owner for update
    """), dict(visit=identifier(data.get("visit_id")), owner=owner)).mappings().first()
    conflict = "This visit changed or is unavailable. Refresh Visit History."
    if not check:
        raise TerritoryConflict(conflict)
    route = None
    if check.route_id:
        route = read_route(session, owner, check.route_id, data.get("version"), lock=True)
    visit = session.scalar(select(SiteVisit).where(SiteVisit.id == check.visit_id).with_for_update())
    if (not visit or visit.status != "Completed" or visit.updated_at != check.visit_version
            or visit.updated_at.isoformat() != data.get("visit_version")):
        raise TerritoryConflict(conflict)
    stop = next((s for s in route["plan"]["stops"] if s.get("visit_id") == visit.id), None) if route else None
    if route and not stop:
        raise TerritoryConflict(conflict)
    undo = data.get("undo") is True
    if undo:
        if check.previous:
            visit.status = check.previous["status"]
            visit.visit_date = parse_date(check.previous["visit_date"]) if check.previous["visit_date"] else None
            visit.comments = check.previous["comments"]
        else:
            visit.status = "Cancelled"
        session.execute(text("delete from personal_checkins where visit_id=:id and owner_id=:owner"),
                        dict(id=visit.id, owner=owner))
        if stop:
            for field in ("visit_id", "visit_version", "day", "time"):
                del stop[field]
            stops = route["plan"]["stops"]
            plan = route["plan"]
            plan.pop("restore", None)
            position = stops.index(stop) + 1
            plan["restarts"] = [dict(r, after=r["after"] - int(r["after"] > position))
                                for r in plan.get("restarts", []) if r["after"] != position]
            stops.remove(stop)
            stops.insert(sum(map(finished, stops)), stop)
    else:
        day, clock, notes = visit_fields(data)
        visit.visit_date, visit.comments = day, notes
        # A time-only correction changes the side table. Advance the visit version too.
        visit.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.flush()
        session.execute(text("""
            update personal_checkins set local_time=:clock, visit_version=:version
            where visit_id=:id and owner_id=:owner
        """), dict(clock=clock, version=visit.updated_at, id=visit.id, owner=owner))
        if stop:
            stop.update(visit_version=visit.updated_at.isoformat(), day=day.isoformat(), time=clock.isoformat())
    if route:
        write_route(session, owner, route)
    session.add(AuditLog(action_type="site visit reversed" if undo else "site visit corrected",
                         table_name="site_visits", record_id=visit.id, description=f"Saved by {actor['username']}."))
    return {"id": visit.id}


def save_place(session, owner, data):
    if "remove" in data:
        session.execute(text("delete from personal_places where id=:id and owner_id=:owner"),
                        dict(id=identifier(data["remove"]), owner=owner))
        return {"removed": True}
    point = place(data)
    key = session.scalar(text("""
        insert into personal_places(owner_id,place) values (:owner,cast(:place as jsonb)) returning id
    """), dict(owner=owner, place=json.dumps(point)))
    return {"id": key}


def history(session, owner, params):
    scope = params.get("scope", "mine")
    view = params.get("view", "visits")
    if scope not in ("mine", "workspace") or view not in ("visits", "stores", "missing"):
        raise ValueError("Choose a history view.")
    first = parse_date(params.get("from")) if params.get("from") else None
    last = parse_date(params.get("to")) if params.get("to") else None
    if first and last and first > last:
        raise ValueError("Choose an end date on or after the start date.")
    args = dict(owner=owner, mine=scope == "mine", first=first or parse_date("0001-01-01"),
                last=last or parse_date("9999-12-31"), store=string(params.get("store", ""), 80),
                city=string(params.get("city", ""), 120), state=string(params.get("state", ""), 20))
    # Other people's private route names and keys never enter workspace reports.
    source = """
        with locations as (
            select id, store_number, address, city, state, active from stores
            where (:store='' or lower(store_number)=lower(:store))
              and strpos(lower(coalesce(city,'')),lower(:city))>0
              and (:state='' or lower(state)=lower(:state))
        ), visits as (
            select v.id, v.store_id, v.visit_date, c.local_time, v.visit_type, v.comments,
                   c.recorded_by, c.owner_id=:owner as editable, r.name as route, r.version,
                   v.updated_at, case when c.visit_id is null then 'Existing record'
                        when c.route_id is not null or c.previous is not null then 'Planned'
                        else 'Unplanned' end as source
            from site_visits v left join personal_checkins c on c.visit_id=v.id
            left join personal_routes r on r.id=c.route_id and r.owner_id=:owner
            where v.status='Completed' and (not :mine or c.owner_id=:owner)
        ), coverage as (
            select s.id,s.store_number,s.city,s.state,s.address,s.active,max(v.visit_date) last_visit,
                   count(v.id) filter(where v.visit_date between :first and :last) visits
            from locations s left join visits v on s.id=v.store_id group by s.id,s.store_number,s.city,s.state,s.address,s.active
        )
    """
    if view == "visits":
        query = """select v.id, s.store_number, s.address, s.city, s.state, v.visit_date, v.local_time,
                   v.source,v.visit_type,v.recorded_by,v.route,v.comments,v.updated_at,v.editable,v.version
                   from visits v join locations s on s.id=v.store_id where v.visit_date between :first and :last
                   order by v.visit_date desc,v.local_time desc nulls last,v.id desc"""
    else:
        where = "active and visits=0" if view == "missing" else "visits>0"
        query = f"""select id,store_number,address,city,state,visits,last_visit from coverage
                    where {where} order by last_visit desc nulls last,store_number"""
    kind = params.get("format")
    if kind:
        if kind not in ("pdf", "xlsx"):
            raise ValueError("Choose Excel or PDF.")
        result = session.execute(text(source + query), args)
        frame = pd.DataFrame(result.fetchall(), columns=list(result.keys())).drop(
            columns=["id", "editable", "updated_at", "version"], errors="ignore")
        frame.columns = [key.replace("_", " ").title() for key in frame.columns]
        if kind == "xlsx":
            return excel_bytes(frame.map(lambda v: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v))
        destination = BytesIO()
        build_pdf_document(destination, "Site Visits · " + view.title(), frame, max_rows=None)
        return destination.getvalue()
    metrics = session.execute(text(source + """
        select coalesce(sum(visits),0)::bigint as total, count(*) filter(where visits>0) as unique,
               count(*) filter(where active and visits=0) as missing from coverage
    """), args).mappings().one()
    page = params.get("page", "1")
    if not page.isascii() or not page.isdigit() or len(page) > 9 or not int(page):
        raise ValueError("Choose a valid page.")
    args["offset"] = (int(page) - 1) * 25
    rows = session.execute(text(source + query + " limit 25 offset :offset"), args).mappings()
    return dict(metrics=dict(metrics), rows=[dict(row) for row in rows])
