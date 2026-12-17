"""Business support relationships are independent of login roles and field assignments."""
from collections import defaultdict
from datetime import date, datetime, timezone
import json
import re
from uuid import uuid4

from sqlalchemy import text

from src.models import AuditLog
from src.react_territories import TerritoryConflict

SERVICES = ("PMT", "BET", "Calibration")
KINDS = ("RMT", "Warehouse", "Contact")
FIELDS = ("name role phone email number reference address city state zip area hours notes coverage start end").split()


def prefix(workspace):
    return f"hybrid.support.{int(workspace)}."


def records(session, workspace):
    rows = session.scalars(text("""
        select metadata_value from public.app_metadata where metadata_key like :prefix order by metadata_key
    """), {"prefix":prefix(workspace)+"%"})
    return {r["id"]:r for r in map(json.loads,rows)}


def roster(session):
    employees = [dict(id=f"e{r.id}",name=r.full_name,role=r.role,team=r.team_id,active=r.active,phone=r.phone,email=r.email)
                 for r in session.execute(text("select id,full_name,role,team_id,active,phone,email from employees order by full_name,id"))]
    teams = [dict(id=f"t{r.id}",name=r.team_name,active=r.active)
             for r in session.execute(text("select id,team_name,active from teams order by team_name,id"))]
    return employees, teams


def overlaps(a,b):
    return max(a["start"],b["start"]) <= min(a["end"] or "9999-12-31",b["end"] or "9999-12-31")


def work_bases(session, actor, modules, *, lock=False):
    from src.hybrid_modules import GPS
    from src import gps_reports, gps_storage
    from src.gps_import import norm
    if not modules[GPS] or not gps_reports.management(actor) or not gps_storage.ready(session):
        return None
    if lock:
        session.execute(text("lock table gps_batches in share row exclusive mode"))
    today = date.today().isoformat()
    latest = {}
    for record in gps_storage.records(session,"mapping"):
        data = record["data"]
        if data["kind"] == "location" and data.get("from","") <= today <= data.get("to","9999-12-31"):
            latest[norm(data["value"])] = record
    return {r["id"]: r["data"]["label"] for r in latest.values()
            if r["data"].get("category") == "warehouse" and r["data"].get("base") and r["data"].get("label")}


def availability(row, today, staff):
    if not row["active"]:
        return "Archived"
    if row["identity"] and not staff.get(row["identity"], {}).get("active"):
        return "Employee inactive or unavailable"
    if row["start"] > today:
        return "Upcoming"
    if row["end"] and row["end"] < today:
        return "Ended"
    return "Current"


def person_key(key, items):
    return items.get(key, {}).get("identity") or key


def read(session, workspace, params, bases=None):
    from src.territory_assignments import employee_role_matches

    items = records(session, workspace)
    employees, teams = roster(session)
    staff = {r["id"]: r for r in employees}
    directory = {**staff, **{r["id"]: r for r in teams}}
    today = date.today().isoformat()
    members = defaultdict(list)
    for employee in employees:
        team = "t" + str(employee["team"])
        if employee["active"] and directory.get(team, {}).get("active"):
            members[team].append(employee["id"])

    facilities = defaultdict(list)
    primary = defaultdict(list)
    for row in items.values():
        if bases is None:
            row.pop("base_id", None)
            for event in row["history"]:
                event["fields"] = [k for k in event["fields"] if k != "base_id"]
        elif row.get("base_id"):
            row["base_label"] = bases.get(row["base_id"], "Review expired or changed link")
        row["availability"] = availability(row, today, staff)
        person = directory.get(row["identity"])
        if person:
            row.update(name=person["name"], phone=person["phone"] or "", email=person["email"] or "")
        if row["availability"] != "Current":
            continue
        if row["kind"] == "Warehouse":
            for key in [*row["associates"], row["manager"]]:
                if key:
                    facilities[key].append(row["name"])
        if row["kind"] == "RMT" and row["coverage"] == "Primary":
            # A roster move can introduce a conflict after the contacts were saved.
            covered = {key for key in row["assignments"] if key.startswith("e")}
            for key in row["assignments"]:
                covered.update(members.get(key, ()))
            for key in covered:
                if directory.get(key, {}).get("active"):
                    for service in row["services"] or SERVICES:
                        primary[key, service].append(row)

    directory.update(items)
    rows = list(items.values())
    for row in rows:
        roles = defaultdict(list)
        for key in row["assignments"]:
            roles[key].append("Assigned")
            for member in members.get(key, ()):
                roles[member].append("Via " + directory[key]["name"])
        contacts = [(key, "Associate") for key in row["associates"]]
        if row["manager"]:
            contacts.append((row["manager"], "Manager"))
        for key, role in contacts:
            # An employee can be both assigned via a team and listed as the manager
            # via a directory contact. Keep both roles on one business card.
            identity = person_key(key, items)
            if identity != key and identity in roles and directory[key]["availability"] == "Current":
                roles[key].extend(roles.pop(identity))
            roles[key].append(role)
        row["links"] = []
        for key, labels in roles.items():
            target = directory.get(key, {})
            state = target.get("availability", "Current" if target.get("active") else "Inactive or unavailable")
            active = state == "Current"
            # Legacy warehouse team links still resolve to active members.
            if row["kind"] == "Warehouse" and (not active or key.startswith("t")):
                continue
            row["links"].append(dict(id=key, name=target.get("name", "Missing contact"),
                                     phone=target.get("phone") if active else None,
                                     email=target.get("email") if active else None,
                                     active=active, availability=state, roles=labels))
        row["facilities"] = facilities[row["id"]]
        row["warnings"] = []

    for (key, service), owners in primary.items():
        if len(owners) > 1:
            for row in owners:
                row["warnings"].append(f"Overlapping primary {service} coverage for {directory[key]['name']}. "
                                       "Review the individual and team assignments.")

    if params.get("map") == "1":
        return {"rows":[{k:r[k] for k in ("id","number","name","address","city","state","zip","latitude","longitude",
                                              "area","phone","email","hours","links","manager","services","start","end")}
                        for r in rows if r["kind"] == "Warehouse" and r["availability"] == "Current"]}
    if params.get("employee"):
        person = staff.get("e"+params["employee"])
        if not person:
            raise ValueError("Choose an employee.")
        keys = {person["id"]}
        keys.update(r["id"] for r in rows if r["kind"] == "Contact" and r["identity"] == person["id"]
                    and r["availability"] == "Current")
        related = []
        for row in rows:
            if row["availability"] != "Current":
                continue
            reasons = [role for link in row["links"] if link["id"] in keys for role in link["roles"]]
            if reasons:
                related.append(dict(row, relationship=reasons, warnings=[]))
        service = next((s for s in SERVICES if employee_role_matches(
            person["role"], "Brand Enhancement" if s=="BET" else s)), "")
        return dict(rows=related, service=service, today=today)
    # Resolve historical links against the full roster, but only offer active choices.
    return dict(rows=sorted(rows,key=lambda r:r["name"].casefold()),
                employees=[p for p in employees if p["active"]],
                teams=[t for t in teams if t["active"]], bases=bases, today=today)


def save(session, workspace, data, actor, bases=None):
    session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"),{"key":prefix(workspace)})
    items = records(session,workspace)
    identifier = data.get("id")
    if identifier is not None and (not isinstance(identifier,str) or identifier not in items):
        raise ValueError("Select a support record in this workspace.")
    old = items.get(identifier)
    if old and old["version"] != data.get("version"):
        raise TerritoryConflict("This contact changed. Reload the directory.")
    kind = data.get("kind")
    if kind not in KINDS or old and kind != old["kind"] or type(data.get("active",True)) is not bool:
        raise ValueError("Choose a valid support record type and status.")
    row = dict(id=identifier or uuid4().hex,kind=kind,active=data.get("active",True),version=uuid4().hex)
    for key in FIELDS:
        value = data.get(key,"")
        if not isinstance(value,str) or len(value) > (1000 if key == "notes" else 240) or "\x00" in value:
            raise ValueError("Check the "+key+" field.")
        row[key] = value.strip()
    if row["email"] and not re.fullmatch(r"[^@\s?]+@[^@\s?]+", row["email"]):
        raise ValueError("Enter a business email address.")
    for key in ("start","end"):
        if row[key]:
            row[key] = date.fromisoformat(row[key]).isoformat()
    if row["end"] and row["end"] < row["start"]:
        raise ValueError("The end date must follow the start date.")
    employees,teams = roster(session)
    staff = {r["id"]:r for r in employees}
    assignments = set(staff) | {r["id"] for r in teams}
    people = set(staff) | {r["id"] for r in items.values() if r["kind"] == "Contact"}
    eligible = {r["id"] for r in employees + teams if r["active"]}
    current_people = eligible | {key for key in people if key in items and
                                 availability(items[key], date.today().isoformat(), staff) == "Current"}
    for key,allowed in (("identity",staff),("manager",people)):
        value = data.get(key,"")
        if not isinstance(value,str) or value and (value not in allowed or value == identifier):
            raise ValueError("Choose an existing business contact or employee.")
        if value and value != (old or {}).get(key) and value not in current_people:
            raise ValueError("Choose an active employee or current contact.")
        row[key] = value
    if row["identity"]:
        if kind == "Warehouse":
            raise ValueError("Choose a manager for the facility.")
        row.update(name=staff[row["identity"]]["name"],phone="",email="")
    if not row["name"]:
        raise ValueError("Enter a warehouse name." if kind=="Warehouse" else "Enter a business name.")
    for key,allowed in (("assignments",assignments),("associates",people),("services",set(SERVICES))):
        links = data.get(key,[])
        if (not isinstance(links,list) or any(not isinstance(v,str) or v not in allowed or v == identifier for v in links)
                or len(set(links)) != len(links)):
            raise ValueError("Choose distinct workspace links for "+key+".")
        if key != "services" and set(links).difference((old or {}).get(key, []), current_people):
            raise ValueError("Choose only active employees, active teams or current contacts for "+key+".")
        row[key] = links
    if kind == "Warehouse":
        if any(key.startswith("t") and key not in (old or {}).get("assignments", [])
               for key in row["assignments"]):
            raise ValueError("Assign individual technicians to a warehouse.")
        contacts = [*row["associates"], *([row["manager"]] if row["manager"] else [])]
        if len({person_key(key, items) for key in contacts}) != len(contacts):
            raise ValueError("Choose each person only once across the manager and associates.")
    elif row["manager"] or row["associates"]:
        raise ValueError("Only warehouses can have managers or associates.")
    if kind == "Contact" and row["identity"] and row["active"]:
        # Changing an existing contact can also duplicate a facility link.
        updated = {**items, row["id"]: row}
        for facility in items.values():
            if facility["kind"] != "Warehouse" or not facility["active"]:
                continue
            contacts = [*facility["associates"], facility["manager"]]
            if identifier in contacts and len({person_key(key, updated) for key in contacts}) != len(contacts):
                raise TerritoryConflict("This employee is already linked to " + facility["name"] + ".")
    if kind == "RMT" and row["coverage"] not in ("Primary","Backup"):
        raise ValueError("Choose primary or backup coverage.")
    lat,lon = data.get("latitude"),data.get("longitude")
    if lat is not None or lon is not None:
        if kind!="Warehouse" or any(type(v) not in (float,int) or not -bound <= v <= bound
                                    for v,bound in ((lat,90),(lon,180))):
            raise ValueError("Enter valid latitude and longitude together.")
    row.update(latitude=lat,longitude=lon)
    prior = (old or {}).get("base_id")
    if "base_id" in data:
        key = data["base_id"]
        if kind != "Warehouse" or bases is None or (key is not None and type(key) is not int):
            raise ValueError("Choose an authorized warehouse work base.")
        if key != prior and (data.get("confirm_base") is not True or key is not None and key not in bases):
            raise TerritoryConflict("Review and confirm the current work base link.")
        prior = key
    if prior:
        row["base_id"] = prior
        if row["active"] and any(r["id"]!=identifier and r["active"] and r.get("base_id")==prior for r in items.values()):
            raise TerritoryConflict("This work base already has an active facility.")
    conflicts = []
    def covered(r):
        if r["identity"] and r["identity"] not in eligible:
            return set()
        direct = eligible.intersection(r["assignments"])
        return direct | {e["id"] for e in employees if e["active"] and "t"+str(e["team"]) in direct}

    for other in items.values():
        if not row["active"] or not other["active"] or other["id"]==identifier or other["kind"]!=kind:
            continue
        if kind=="Warehouse" and row["number"] and other["number"].casefold()==row["number"].casefold():
            raise TerritoryConflict("This warehouse number is already in use.")
        if (kind=="RMT" and other["coverage"]==row["coverage"]=="Primary" and overlaps(row,other)
                and (not row["services"] or not other["services"] or set(row["services"]).intersection(other["services"]))
                and covered(row).intersection(covered(other))):
            conflicts.append(other["name"])
    if conflicts:
        raise TerritoryConflict("Overlapping primary coverage with "+", ".join(conflicts)+". Review dates or choose Backup.")
    previous = old.get("history",[]) if old else []
    row["history"] = [*previous,dict(actor=actor,at=datetime.now(timezone.utc).isoformat(),
                     action="Created" if not old else "Archived" if not row["active"] else "Updated",
                     fields=sorted(k for k in set(row) | {"base_id"} if k!="version" and old and old.get(k)!=row.get(k)))]
    session.execute(text("""
        insert into public.app_metadata(metadata_key,metadata_value,updated_at) values(:key,:row,now())
        on conflict (metadata_key) do update set metadata_value=excluded.metadata_value,updated_at=now()
    """), {"key":prefix(workspace)+row["id"],"row":json.dumps(row)})
    session.add(AuditLog(action_type="Support directory updated",table_name="app_metadata",
                         description=f"{actor} · {kind} · {row['id']} · {row['version']}"))
    return {"id":row["id"],"version":row["version"]}
