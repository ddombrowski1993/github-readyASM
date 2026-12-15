"""Workspace territory proposals. Only reviewed publication and rollback edit live stores."""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import select, text

from src import react_territories as maps
from src.models import AuditLog, Employee, ScheduleItem, Store, Team
from src.scheduler import haversine_miles

LAYERS = maps.LAYERS
Conflict = maps.TerritoryConflict


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()


def field(data, key, limit=220, required=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Check {key.replace('_',' ')} (maximum {limit} characters).")
    return value.strip()


def optional_date(data):
    label = field(data, "date", 10)
    return date.fromisoformat(label).isoformat() if label else ""


def now():
    return datetime.now(timezone.utc).isoformat()


def read(session, prefix, identifier):
    if not isinstance(identifier, str) or len(identifier) != 32 or not identifier.isalnum():
        raise ValueError("Select a saved scenario or publication.")
    raw = session.scalar(text("select metadata_value from public.app_metadata where metadata_key=:key"),
                         {"key": prefix + identifier})
    if not raw:
        raise Conflict("This item is unavailable in the selected workspace.")
    return json.loads(raw)


def write(session, prefix, record):
    session.execute(text("""
        insert into public.app_metadata(metadata_key, metadata_value, updated_at) values (:key,:value,now())
        on conflict (metadata_key) do update set metadata_value=excluded.metadata_value, updated_at=now()
    """), {"key": prefix + record["id"], "value": json.dumps(record, allow_nan=False)})


def catalog(session, prefix):
    return [dict(row) for row in session.execute(text("""
        select payload->>'id' as id, payload->>'name' as name, payload->>'version' as version,
               payload->>'actor' as actor, payload->>'time' as time, payload->>'layer' as layer,
               payload->>'rollback_of' as rollback_of, (payload->>'archived')::boolean as archived
        from (select cast(metadata_value as json) as payload, updated_at
              from public.app_metadata where metadata_key like :prefix) items
        order by updated_at desc
    """), {"prefix": prefix + "%"}).mappings()]


def fields(layer):
    group = maps.GROUPS[LAYERS[layer]]
    pair = [group["employee_field"], group["team_field"]]
    return pair[::-1] if layer == "bet" else pair


def state(store, layer):
    return [getattr(store, name) for name in fields(layer)]


def proposed_owner(plan, key, live_owner):
    # Stores added after the scenario was saved inherit only available owners.
    owner = plan["owners"].get(key, live_owner)
    return None if owner in plan.get("staffing", {}).get("removed", ()) else owner


def inventory(session):
    return {str(s.id): s for s in session.scalars(select(Store).where(Store.active.is_(True)).order_by(Store.id))
            if (s.service_type or "Standard").strip() == "Standard"}


def baseline(stores, layer):
    return {key: state(store, layer) for key, store in stores.items()}


def profile(data, layer):
    lat, lon = data.get("latitude"), data.get("longitude")
    if lat is not None or lon is not None:
        for coordinate, bound in ((lat, 90), (lon, 180)):
            if type(coordinate) not in (float, int) or not -bound <= coordinate <= bound:
                raise ValueError("Enter both valid home coordinates or leave both blank.")
    target = data.get("target")
    if target is not None and (layer != "pmt" or type(target) is not int or not 1 <= target <= 60):
        raise ValueError("A PMT monthly target must be between 1 and 60.")
    return dict(name=field(data, "name", required=True), team=field(data, "team"), home=field(data, "home", 400),
                latitude=lat, longitude=lon, target=target, date=optional_date(data))


def people(session, layer, plan):
    roster = {row["id"]:row for row in maps.options(session)[layer]}
    if layer != "bet":
        for employee in session.scalars(select(Employee).where(Employee.active.is_(True))):
            if employee.id in roster:
                roster[employee.id].update(latitude=employee.home_latitude, longitude=employee.home_longitude,
                                           target=employee.monthly_pmt_store_target if layer == "pmt" else None)
    recipients = {**roster, **plan["people"]}
    counts = Counter(row["name"].strip().casefold() for row in recipients.values())
    for key, row in recipients.items():
        name = row["name"]
        if counts[name.strip().casefold()] > 1:
            identity = f"planning {key[:8]}" if isinstance(key, str) else f"#{key}"
            recipients[key] = {**row, "display_name":f"{name} ({identity})"}
    return recipients


def amend(plan, data, stores, roster, layer):
    action = data["action"]
    if action == "placeholder":
        key = data.get("person")
        if key is not None and (not isinstance(key,str) or key not in plan["people"]):
            raise ValueError("Select an existing planning profile.")
        plan["people"][key or uuid4().hex] = profile(data, layer)
    elif action == "resolve":
        person, target = data.get("person"), data.get("target")
        if not isinstance(person,str) or person not in plan["people"]:
            raise ValueError("Choose a planning profile to resolve.")
        if type(target) is not int or target not in roster:
            raise ValueError("Choose an eligible operational recipient.")
        for key, value in plan["owners"].items():
            if value == person:
                plan["owners"][key] = target
        # Only the stores transfer. The operational recipient keeps their own availability.
        if "staffing" in plan:
            staffing = plan["staffing"]
            staffing["limits"].pop(person, None)
            staffing["removed"] = [key for key in staffing["removed"] if key != person]
        del plan["people"][person]
    elif action in ("assign", "store-change"):
        ids, target = data.get("stores"), data.get("target")
        if (not isinstance(ids,list) or not ids or any(type(i) is not int or str(i) not in stores for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("Select distinct active field-service stores.")
        if target is not None and (type(target) not in (int,str) or target not in roster):
            raise ValueError("Choose a recipient from this service layer.")
        if action == "store-change":
            for identifier in ids:
                key = str(identifier)
                previous = proposed_owner(plan, key, state(stores[key], layer)[0])
                if (previous == data["person"]) != (data["direction"] == "lose"):
                    raise Conflict("Selected stores no longer match this recipient. Review the proposal again.")
        for identifier in ids:
            key = str(identifier)
            plan["base"].setdefault(key, state(stores[key], layer))
            plan["owners"][key] = target
    elif action == "resolve-conflict":
        identifier = str(data.get("store"))
        if identifier not in plan["base"] or data.get("decision") not in ("live","proposed"):
            raise ValueError("Choose the assignment to keep.")
        current = state(stores[identifier], layer) if identifier in stores else None
        if current != data.get("current") or data.get("confirm") is not True:
            raise Conflict("Review the live assignment and confirm this resolution.")
        if current is None:
            if data["decision"] != "live":
                raise ValueError("This store is no longer eligible. Keep the live inventory.")
            del plan["base"][identifier], plan["owners"][identifier]
        else:
            plan["base"][identifier] = current
            if data["decision"] == "live":
                if current[0] in plan.get("staffing", {}).get("removed", ()):
                    raise ValueError("Restore capacity before keeping this live assignment.")
                plan["owners"][identifier] = current[0]
    else:
        raise ValueError("Choose an available planning action.")


def label(roster, key):
    if key is None:
        return "Unassigned"
    row = roster.get(key, {})
    return row.get("display_name") or row.get("name") or f"Unavailable #{key}"


def base_distance(recipient, store):
    lat, lon = recipient.get("latitude"), recipient.get("longitude")
    if lat is None or lon is None or store.latitude is None or store.longitude is None:
        return None
    if (lat, lon) == (0, 0) or (store.latitude, store.longitude) == (0, 0):
        return None
    if abs(lat) <= 90 and abs(lon) <= 180 and abs(store.latitude) <= 90 and abs(store.longitude) <= 180:
        return haversine_miles(lat, lon, store.latitude, store.longitude)
    return None


def team_lookup(session):
    """Use roster membership for employees and scenario-specific groups for planned hires."""
    membership = {person:(team,name) for person,team,name in session.execute(
        select(Employee.id,Team.id,Team.team_name).outerjoin(Team,Employee.team_id==Team.id))}
    def group(person, proposal):
        if person is None:
            return "Unassigned"
        if isinstance(person,str):
            proposed = proposal["people"][person].get("team")
            return f"Planning · {proposed}" if proposed else "Planning profiles"
        team,name = membership.get(person,(None,None))
        return f"{name} · #{team}" if team else "No team on roster"
    return group


def team_changes(session, rows, plan, other):
    group = team_lookup(session)
    counts = defaultdict(lambda:dict(before=0,after=0,gained=0,lost=0))
    for row in rows:
        old, new = group(row["source"], other), group(row["target"], plan)
        counts[old]["before"] += 1
        counts[new]["after"] += 1
        if old != new:
            counts[old]["lost"] += 1
            counts[new]["gained"] += 1
    return [dict(name=name,**counts[name]) for name in sorted(counts)]


def compare(session, stores, layer, plan, other=None):
    roster = people(session, layer, plan)
    previous = people(session, layer, other) if other else roster
    live = baseline(stores, layer)
    changes, conflicts = [], []
    loads = defaultdict(lambda: dict(before=0, after=0, gained=0, lost=0, miles=0, located=0,
                                     prior_miles=0, prior_located=0))
    rows = []
    for key, store in stores.items():
        owner = live[key][0]
        source = proposed_owner(other, key, owner) if other else owner
        target = proposed_owner(plan, key, owner)
        loads[source]["before"] += 1
        loads[target]["after"] += 1
        # Duplicated scenarios can have the same placeholder ID but a different base.
        for person, directory, prefix in ((source, previous, "prior_"), (target, roster, "")):
            distance = base_distance(directory.get(person, {}), store)
            if distance is not None:
                loads[person][prefix + "miles"] += distance
                loads[person][prefix + "located"] += 1
        item = dict(id=store.id, store=store.store_number, city=store.city, address=store.address, state=store.state,
                    latitude=store.latitude, longitude=store.longitude, source=source, target=target,
                    before=label(previous, source), after=label(roster, target))
        rows.append(item)
        if source != target:
            changes.append(item)
            loads[source]["lost"] += 1
            loads[target]["gained"] += 1
        if not other and key in plan["base"] and plan["base"][key] != live[key] and target != owner:
            conflicts.append(dict(id=store.id, store=store.store_number, current=live[key],
                                  original=label(roster,plan["base"][key][0]), live=item["before"], proposed=item["after"]))
    for key in plan["owners"].keys() - live.keys():
        conflicts.append(dict(id=int(key),store=f"ID {key}",current=None,live="Unavailable",
                              original=label(roster,plan["base"][key][0]),proposed=label(roster,plan["owners"][key])))
    distribution = []
    for key, values in loads.items():
        for prefix in ("prior_", ""):
            field = prefix + "miles"
            values[field] = round(values[field], 1) if values[prefix + "located"] else None
        distribution.append(dict(id=key, name=label(roster if key in roster else previous, key),
                                 prior_target=previous.get(key, {}).get("target"), target=roster.get(key, {}).get("target"),
                                 **values))
    return dict(stores=rows, changes=changes, conflicts=conflicts, distribution=distribution,
                teams=team_changes(session, rows, plan, other) if layer!="bet" else [],
                recipients=[dict(info,id=key) for key,info in roster.items()])


def allows_repair(choices):
    from src import hybrid_modules as modules
    return all(choices[key] for key in ("View Schedule", modules.PMT, modules.RECONCILE, modules.PUBLISHED))


def repair_options(session, changes, choices, *, visits=None):
    from math import isnan
    from src.pmt_schedule_reader import published_pmt_impacts

    if not allows_repair(choices):
        return []
    owners = {item["id"]:item["target"] for item in changes}
    result = {}
    if visits is None:
        visits = published_pmt_impacts(session, stores=owners)
    for row in visits:
        person = row["employee_id"]
        if person is None or isnan(person):
            person = None
        else:
            person = int(person)
        if person == owners[row["store_id"]]:
            continue
        if not choices["equipment"] or not choices["Employees"]:
            person = None
        key = row["run"], person
        entry = result.setdefault(key, dict(run=row["run"], name=row["run_name"], employee=person, visits=0))
        entry["visits"] += 1
    return list(result.values())


def current_handoff(session, events, event):
    """Recheck current coverage without storing schedule data in publication history."""
    from src import hybrid_modules as modules

    if event["layer"] != "pmt":
        return None
    choices = modules.read(session.connection())
    if not allows_repair(choices):
        return None
    if any(row["rollback_of"] == event["id"] for row in catalog(session, events)):
        return None
    stores = inventory(session)
    current = [{"id": int(key), "target": pair[0]} for key, pair in event["after"].items()
               if key in stores and state(stores[key], "pmt") == pair]
    return dict(skipped=len(event["after"]) - len(current), options=repair_options(session, current, choices))


def impacts(session, changes):
    ids = {row["id"] for row in changes}
    if not ids:
        return []
    from src.models import PMTScheduleRun
    from src.pmt_schedule_reader import month_only_visit

    query = select(ScheduleItem.id, ScheduleItem.store_id, ScheduleItem.schedule_date, ScheduleItem.work_type,
                   ScheduleItem.status, ScheduleItem.schedule_source, PMTScheduleRun.schedule_mode).outerjoin(
        PMTScheduleRun, PMTScheduleRun.id == ScheduleItem.pmt_schedule_run_id
    ).where(ScheduleItem.store_id.in_(ids)).order_by(ScheduleItem.id)
    result = []
    for row in session.execute(query).mappings():
        item = dict(row)
        monthly = month_only_visit(item.pop("schedule_mode"), item.pop("schedule_source"))
        if monthly and item["work_type"] == "PMT" and item["schedule_date"]:
            item["schedule_date"] = item["schedule_date"].isoformat()[:7]
        result.append(item)
    return result


def rollback_links(session, layer, event, changes, blocked):
    """Resolve saved secondary links independently of today's team name conventions."""
    employee_link = layer == "bet"
    model = Employee if employee_link else Team
    kind = "employee" if employee_link else "team"
    links = {int(key):pair[1] for key,pair in event["before"].items()}
    ids = set(links.values()) - {None}
    records = {row.id:row for row in session.scalars(select(model).where(model.id.in_(ids)))} if ids else {}
    names = {None:"No linked " + kind}
    for identifier in sorted(ids):
        record = records.get(identifier)
        valid = record and record.active and (
            maps.employee_role_matches(record.role, LAYERS[layer]) if employee_link
            else record.team_type == LAYERS[layer])
        if not valid:
            blocked.append(f"Original {kind} #{identifier} is missing, inactive or no longer eligible for {LAYERS[layer]}.")
        name = (record.full_name if employee_link else record.team_name) if record else "Unavailable"
        names[identifier] = f"{name} (#{identifier})"
    for item in changes:
        item["restore_link"] = names[links[item["id"]]]
    return links


def publication(session, stores, record, layer, data, actor, events, rollback=None):
    applying = data["action"] in ("publish", "rollback")
    if rollback:
        plan = {"owners":{key:pair[0] for key,pair in rollback["before"].items()},
                "base":rollback["after"], "people":{}}
    else:
        plan = record["layers"][layer]
    report = compare(session, stores, layer, plan)
    changes = report["changes"]
    blocked = []
    if report["conflicts"]:
        blocked.append("Resolve changed live assignments before applying this review.")
    if plan["people"]:
        blocked.append("Resolve all planning profiles for this layer.")
    if "staffing" in plan:
        from src.react_scenario_balance import capacity_limits
        first = date.fromisoformat(plan["staffing"]["date"])
        end = date(first.year,6,30) if first.month<=6 else date(first.year,12,31)
        limits, calendar = capacity_limits(session,layer,plan,{r["id"]:r for r in report["recipients"]},first,end)
        for row in report["distribution"]:
            row["period_capacity"] = limits.get(row["id"])
            row.update(calendar.get(row["id"], {}))
        if any(row["target"] is None for row in report["stores"]):
            blocked.append("Resolve uncovered stores before publishing simulated staffing.")
        if any(row["period_capacity"] is not None and row["after"] > row["period_capacity"]
               for row in report["distribution"]):
            blocked.append("Resolve staffing shortfalls before publication.")
    if not changes:
        blocked.append("There are no assignment changes to apply.")
    if rollback and any(key not in stores or state(stores[key],layer) != pair for key,pair in rollback["after"].items()):
        blocked.append("Assignments changed after publication. Rollback would overwrite newer work.")
    valid = {recipient["id"] for recipient in report["recipients"] if type(recipient["id"]) is int}
    if any(row["target"] is not None and row["target"] not in valid for row in changes):
        blocked.append("Choose active operational recipients for all proposed changes.")
    restored = rollback_links(session, layer, rollback, changes, blocked) if rollback else None
    if not rollback and layer != "bet":
        # Publication follows the same team eligibility rules as live editing.
        existing = {team.team_name:team for team in session.scalars(select(Team))}
        targets = {row["target"] for row in changes}
        for person in report["recipients"]:
            team = existing.get(person["name"])
            if person["id"] in targets and team and (not team.active or team.team_type != LAYERS[layer]):
                blocked.append(f"Review the existing team for {person['name']} before assigning stores.")
    from src import hybrid_modules as modules
    choices = modules.read(session.connection())
    schedules = [r for r in impacts(session,changes) if choices["View Schedule"]
                 and choices.get(modules.WORK_MODULES.get(r["work_type"]),True)
                 and (r["work_type"]!="PMT" or choices[modules.PUBLISHED])]
    before = {str(item["id"]):state(stores[str(item["id"])], layer) for item in changes}
    handoff = repair_options(session, changes, choices) if layer == "pmt" else []
    effective = "" if rollback else plan.get("staffing", {}).get("date") or record.get("date", "")
    signature = digest([record["id"], record["version"], layer, (rollback or {}).get("id"), effective,
                        before, report, blocked, schedules, handoff])
    if not applying:
        return {**report, "signature":signature, "blocked":blocked, "schedules":schedules,
                "name":record["name"], "layer":layer, "effective":effective}
    if data.get("confirm") is not True:
        raise ValueError("Confirm the reviewed service layer and store changes.")
    if data.get("signature") != signature or blocked:
        raise Conflict(" ".join(blocked) or "The review changed. Preview again before applying.")
    batch = uuid4().hex
    reason = "Scenario rollback" if rollback else "Scenario publication"
    maps.track_map_changes(session, reason)
    grouped = defaultdict(list)
    for item in changes:
        store = stores[str(item["id"])]
        grouped[item["target"]].append({"id":store.id, "version":store.updated_at.isoformat()})
    for target, versions in grouped.items():
        payload = {"layer":layer, "stores":versions, "target":target, "confirm":True}
        updates = maps.assignment_changes(session, payload, actor, save=True, snapshot=False, batch=batch,
                                           change_source=reason, restored_links=restored)
        if len(updates) != len(versions):
            raise Conflict("Some assignments changed. Review again.")
    session.flush()
    after = {key:state(stores[key],layer) for key in before}
    event = dict(id=batch, name=record["name"], scenario=record["id"], version=record["version"], actor=actor,
                 layer=layer, time=now(), effective=effective, before=before, after=after, rollback_of=(rollback or {}).get("id"),
                 changes=[{key:item[key] for key in ("id","store","before","after")} for item in changes])
    write(session, events, event)
    session.add(AuditLog(action_type=reason, table_name="stores",
                         description=f"{actor} · {record['name']} · {layer} · {batch} · {len(before)} stores"))
    if not rollback:
        plan["base"] = baseline(stores, layer)
        plan["owners"] = {key:value[0] for key,value in plan["base"].items()}
    return {"event":event, "repair_options":handoff}


def run(session, workspace, actor, data, *, equipment=False, published=False):
    from src.react_scenario_balance import balance, remember, settings, simulate
    action = field(data, "action", 28, required=True)
    prefix = f"hybrid.territory.{int(workspace)}."
    events = f"hybrid.publication.{int(workspace)}."
    if action == "list":
        return {"scenarios":catalog(session, prefix), "history":catalog(session, events)}
    if action == "history":
        event = read(session, events, data.get("event"))
        if data.get("include_handoff") is True:
            event["current_review"] = current_handoff(session, events, event)
        return event
    layer = field(data,"layer") or "pmt"
    if layer not in LAYERS:
        raise ValueError("Choose a service layer.")
    if action not in ("view","export","workload","review","rollback-review"):
        session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key":prefix})
    if action in ("publish","rollback"):
        session.execute(text("lock table employees, teams, stores, map_areas, schedule_items, pmt_schedule_runs, schedules, calloff_pto in share row exclusive mode"))
    stores = inventory(session)
    if action in ("rollback-review","rollback"):
        event = read(session, events, data.get("event"))
        if event["rollback_of"] or any(row["rollback_of"] == event["id"] for row in catalog(session, events)):
            raise Conflict("Select a publication that has not already been rolled back.")
        original = dict(id=event["scenario"], version=event["version"], name=event["name"])
        return publication(session, stores, original, event["layer"], data, actor, events, event)
    if action == "create":
        if data.get("initial") not in ("live","empty"):
            raise ValueError("Choose a live or empty starting map.")
        record = dict(id=uuid4().hex, archived=False, layers={})
        for service in LAYERS:
            base = baseline(stores, service)
            owners = {key:pair[0] if data["initial"] == "live" else None for key,pair in base.items()}
            record["layers"][service] = dict(base=base, owners=owners, people={})
    else:
        record = read(session, prefix, data.get("id"))
        if action != "view" and data.get("version") != record["version"]:
            raise Conflict("This scenario changed. Reload it before editing.")
        if record["archived"] and action not in ("view","export","workload","restore","duplicate","delete"):
            raise ValueError("Restore the archived scenario before editing it.")
    plan = record["layers"][layer]
    result = {}
    if action in ("view","export","workload"):
        comparison = read(session, prefix, data["compare"]) if data.get("compare") else None
        other = comparison["layers"][layer] if comparison else None
        version = comparison["version"] if comparison else None
        if action in ("export","workload") and version != data.get("compare_version"):
            raise Conflict("The comparison changed. Review both scenarios again.")
        if action == "workload":
            if layer != "pmt":
                raise ValueError("Choose PMT to compare equipment workload.")
            from src.react_scenario_balance import compare_workload
            return dict(compare_workload(session,stores,plan,other,data,equipment,published),
                        scenario=record["name"], baseline=comparison["name"] if comparison else "Live assignments")
        return {**{k:v for k,v in record.items() if k != "layers"}, "compare_version": version,
                "staffing":settings(plan), "can_undo":bool(plan.get("undo")),
                **compare(session,stores,layer,plan,other)}
    if action == "balance":
        return balance(session, stores, layer, plan, people(session,layer,plan), data, equipment, published)
    if action == "staffing":
        simulate(plan, people(session,layer,plan), data)
    elif action == "store-change":
        roster = people(session, layer, plan)
        person = data.get("person")
        if type(person) not in (str, int) or person not in roster or person in settings(plan)["removed"]:
            raise ValueError("Choose an available scenario recipient.")
        start = optional_date(data)
        direction = data.get("direction")
        if not start or direction not in ("gain", "lose"):
            raise ValueError("Choose an effective date and whether the recipient gains or loses stores.")
        remember(plan)
        target = person if direction == "gain" else None
        amend(plan, dict(data, target=target), stores, roster, layer)
        plan["staffing"] = {**settings(plan), "date": start}
    elif action == "accept-balance":
        balance(session, stores, layer, plan, people(session,layer,plan), data, equipment, published)
    elif action == "undo-planning":
        if not plan.get("undo"):
            raise ValueError("There is no previous planning change to undo.")
        plan.update(plan.pop("undo"))
        if not plan["staffing"]["date"]:
            del plan["staffing"]
    elif action in ("create","duplicate","rename"):
        if action == "duplicate":
            record.update(id=uuid4().hex, archived=False)
        record.update(name=field(data,"name",120,True), description=field(data,"description",1200), date=optional_date(data))
    elif action in ("archive","restore"):
        record["archived"] = action == "archive"
    elif action == "delete":
        if not record["archived"] or data.get("confirm") is not True or data.get("name") != record["name"]:
            raise ValueError("Archive first, then enter the exact name to confirm deletion.")
        session.execute(text("delete from public.app_metadata where metadata_key=:key"), {"key":prefix + record["id"]})
        session.add(AuditLog(action_type="Scenario deleted", table_name="stores",
                             description=f"{actor} · {record['name']} · {record['id']}"))
        return {"deleted":record["id"]}
    elif action in ("review","publish"):
        result = publication(session, stores, record, layer, data, actor, events)
        if action == "publish":
            plan.pop("undo",None)
        if action == "review":
            return result
    else:
        if data.get("target") in settings(plan)["removed"] and action in ("assign","resolve"):
            raise ValueError("This recipient is unavailable in the staffing simulation.")
        if action == "assign":
            remember(plan)
        else:
            plan.pop("undo", None)
        amend(plan, data, stores, people(session,layer,plan), layer)
    record.update(version=uuid4().hex, actor=actor, time=now())
    write(session,prefix,record)
    return dict(id=record["id"],version=record["version"],**result)
