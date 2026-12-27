"""Private itineraries in a selected workspace. Only store check-ins enter Site Visits."""
from datetime import datetime, time, timezone
from io import BytesIO
import json
from uuid import UUID

import pandas as pd
from sqlalchemy import select, text

from src.exports import excel_bytes
from src.models import AuditLog, SiteVisit, Store
from src.pdf_reports import build_pdf_document
from src.pmt_planning import optimize_open_store_route
from src.react_site_visits import CHECKLIST, locked_open_visit, parse_date
from src.react_territories import TerritoryConflict
from src.scheduler import haversine_miles

STORE_FIELDS = (Store.id.label("store_id"), Store.store_number, Store.address, Store.city,
                Store.state, Store.zip, Store.latitude, Store.longitude)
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
                latitude=value["latitude"], longitude=value["longitude"])


def inventory(session, ids=None):
    query = select(*STORE_FIELDS).where(Store.active.is_(True)).order_by(Store.store_number)
    if ids is not None:
        query = query.where(Store.id.in_(ids)).with_for_update(read=True)
    rows = [dict(row) for row in session.execute(query).mappings()]
    for row in rows:
        if not located(row):
            row.update(latitude=None, longitude=None)
    return rows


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
    return dict(asm=asm, home=home, stores=inventory(session), places=[dict(row) for row in places],
                routes=[dict(row) for row in routes], appointments=[dict(row) for row in plans],
                today=[dict(row) for row in today])


def distance(a, b):
    return haversine_miles(a["latitude"], a["longitude"], b["latitude"], b["longitude"])


def order_stops(stops, start, end, mode):
    """Pin the endpoints and any required first store as separate priority tiers."""
    if mode == "custom" or len(stops) < 2:
        return stops
    points = [start]
    tiers = [0]
    rest = stops.copy()
    stores = [s for s in stops if "store_id" in s]
    if mode == "outward":
        result = sorted(stops, key=lambda s: distance(start, s))
        if stores and not end:
            last = max(stores, key=lambda s: distance(start, s))
            result.remove(last)
            result.append(last)
        return result
    if stores and mode in ("furthest", "closest"):
        first = (max if mode == "furthest" else min)(stores, key=lambda s: distance(start, s))
        rest.remove(first)
        points.append(first)
        tiers.append(1)
    points.extend(rest)
    tiers.extend([2] * len(rest))
    if end:
        points.append(end)
        tiers.append(3)
    coords = [(s["latitude"], s["longitude"]) for s in points]
    order = optimize_open_store_route(coords, tiers, [list(range(len(points)))])
    return [points[i] for i in order if tiers[i] in (1, 2)]


def itinerary(route):
    plan = route["plan"]
    previous = plan["start"]
    total = 0
    for stop in plan["stops"]:
        if stop.get("skipped"):
            continue
        miles = distance(previous, stop)
        stop["miles"] = round(miles, 1)
        stop["minutes"] = round(miles * 60 / plan["speed"])
        total += miles
        previous = stop
    end = plan["start"] if plan["end"] == "same" else plan["end"]
    if end != "last":
        miles = distance(previous, end)
        plan["return_miles"] = round(miles, 1)
        plan["return_minutes"] = round(miles * 60 / plan["speed"])
        total += miles
    return {**{k: route[k] for k in ("id", "day", "name", "version")}, **plan,
            "miles": round(total, 1), "minutes": round(total * 60 / plan["speed"])}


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


def save_route(session, owner, data):
    day = parse_date(data.get("day"))
    name = string(data.get("name", ""), 100) or f"Visits · {day}"
    mode = data.get("mode")
    if mode not in ("recommended", "closest", "furthest", "outward", "custom"):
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
            active.append(stop)
    if not seen:
        raise ValueError("Add a store or destination.")
    origin = done[-1] if done else start
    target = start if end == "same" else None if end == "last" else end
    ordered = order_stops(active, origin, target, mode)
    plan = dict(start=start, end=end, mode=mode, speed=speed, stops=done + ordered + skipped)
    return {"id": write_route(session, owner, dict(id=data.get("id"), name=name, day=day, plan=plan))}


def move_to_completed(route, stop):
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
