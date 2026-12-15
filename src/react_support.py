"""Business support relationships are independent of login roles and field assignments."""
from datetime import date, datetime, timezone
import json
import re
from uuid import uuid4

from sqlalchemy import text

from src.models import AuditLog
from src.react_territories import TerritoryConflict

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
    employees = [dict(id=f"e{r.id}",name=r.full_name,team=r.team_id,active=r.active,phone=r.phone,email=r.email)
                 for r in session.execute(text("select id,full_name,team_id,active,phone,email from employees order by full_name,id"))]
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


def read(session, workspace, params, bases=None):
    items = records(session,workspace)
    employees, teams = roster(session)
    directory = {r["id"]:r for r in employees+teams}
    for row in items.values():
        if bases is None:
            row.pop("base_id",None)
            for event in row["history"]:
                event["fields"] = [k for k in event["fields"] if k!="base_id"]
        elif row.get("base_id"):
            row["base_label"] = bases.get(row["base_id"],"Review expired or changed link")
        person = directory.get(row["identity"])
        if person:
            row.update(name=person["name"],phone=person["phone"] or "",email=person["email"] or "")
    directory.update(items)
    rows = list(items.values())
    for row in rows:
        row["links"] = [dict(id=key,name=directory[key]["name"],phone=directory[key].get("phone"),
                             email=directory[key].get("email"),active=directory[key]["active"])
                        for key in row["assignments"] + row["associates"] + ([row["manager"]] if row["manager"] else [])
                        if key in directory]
        row["facilities"] = [f["name"] for f in rows if f["active"] and
                             (row["id"] in f["associates"] or f["manager"] == row["id"])]
    if params.get("map") == "1":
        return {"rows":[{k:r[k] for k in ("id","number","name","address","city","state","zip","latitude","longitude",
                                              "area","phone","email","hours","links","manager")}
                        for r in rows if r["kind"] == "Warehouse" and r["active"]]}
    if params.get("employee"):
        person = directory.get("e"+params["employee"])
        if not person:
            raise ValueError("Choose an employee.")
        today = date.today().isoformat()
        keys = {person["id"], "t"+str(person["team"])}
        rows = [r for r in rows if r["active"] and r["start"] <= today <= (r["end"] or "9999-12-31")
                and (keys.intersection(r["assignments"]+r["associates"]) or r["manager"] in keys)]
        return {"rows":rows}
    return dict(rows=sorted(rows,key=lambda r:r["name"].casefold()), employees=employees, teams=teams, bases=bases)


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
    for key,allowed in (("identity",staff),("manager",people)):
        value = data.get(key,"")
        if not isinstance(value,str) or value and (value not in allowed or value == identifier):
            raise ValueError("Choose an existing business contact or employee.")
        row[key] = value
    if row["identity"]:
        if kind == "Warehouse":
            raise ValueError("Choose a manager for the facility.")
        row.update(name=staff[row["identity"]]["name"],phone="",email="")
    if not row["name"] or kind=="Warehouse" and not row["number"]:
        raise ValueError("Enter a name and a number for warehouses.")
    for key,allowed in (("assignments",assignments),("associates",people),("services",{"PMT","BET","Calibration"})):
        links = data.get(key,[])
        if (not isinstance(links,list) or any(not isinstance(v,str) or v not in allowed or v == identifier for v in links)
                or len(set(links)) != len(links)):
            raise ValueError("Choose distinct workspace links for "+key+".")
        row[key] = links
    if row["manager"] in row["associates"]:
        raise ValueError("The manager is already linked to this facility.")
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
        return set(r["assignments"]) | {e["id"] for e in employees if "t"+str(e["team"]) in r["assignments"]}
    for other in items.values():
        if not row["active"] or not other["active"] or other["id"]==identifier or other["kind"]!=kind:
            continue
        if kind=="Warehouse" and other["number"].casefold()==row["number"].casefold():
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
