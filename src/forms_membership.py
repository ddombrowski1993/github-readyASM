"""Explicit audience refresh for future, unopened tasks. Never grants accounts.

The caller holds the form row lock throughout recomputation and confirmation.
A membership plan stores the version and exact portfolio boundaries chosen by
the issuer. Every refresh uses the issuer's freshly authorized directory.
"""

from datetime import datetime
import json

from sqlalchemy import text

from src.forms_access import one, rows, require, uid
from src.react_turnover import _schema, _string


def available(db, directory, enabled, mode):
    """Only present initialized, currently authorized workspaces for a new series."""
    require(mode in ("person", "store") and enabled["Employees" if mode == "person" else "Stores"])
    tables = ["employees", "teams"] if mode == "person" else ["stores"]
    schemas = set(
        db.scalars(
            text("""select table_schema from information_schema.tables
        where table_name=any(:tables) group by table_schema having count(*)=:count"""),
            dict(tables=tables, count=len(tables)),
        )
    )
    areas, choices = [], {}
    for i, p in directory.items():
        if not p.get("slug"):
            continue
        schema = _schema({"account_slug": p["slug"]})
        if schema not in schemas:
            continue
        areas.append(i)
        if mode == "person":
            choices[i] = rows(
                db,
                f"""select distinct e.role service,t.team_name team
                from "{schema}".employees e left join "{schema}".teams t on e.team_id=t.id and t.active
                where e.active order by e.role,t.team_name""",
            )
    return dict(areas=areas, choices=choices)


def schedules(db, form, actor, directory, enabled):
    plans = rows(
        db,
        """select id,version,settings from public.fa_membership
        where form_id=:f and issuer=:issuer order by created_at desc""",
        f=form,
        issuer=actor,
    )
    result = []
    for item in plans:
        config = item.pop("settings")
        if not all(directory.get(i, {}).get("slug") for i in config["areas"]):
            continue
        kind = config["membership"]["kind"]
        if not enabled["Stores" if kind == "owners" else "Employees"]:
            continue
        result.append(
            dict(
                item,
                start=config["start"],
                frequency=config["frequency"],
                kind=kind,
                areas=[directory[i]["name"] for i in config["areas"]],
                filter=config["membership"].get("filter", ""),
            )
        )
    return dict(schedules=result)


def prepare(db, form, actor, directory, enabled, request):
    spec = request["membership"]
    plan_id = spec.get("id")
    if plan_id:
        previous = one(
            db,
            """select version,settings from public.fa_membership
            where id=:id and form_id=:f and issuer=:issuer""",
            id=plan_id,
            f=form["id"],
            issuer=actor,
        )
        settings = previous["settings"]
        spec = settings["membership"]
        version = previous["version"]
    else:
        keys = ["mode", "timezone", "late", "reminder", "start", "due", "close", "frequency", "days", "count"]
        settings = {k: request[k] for k in keys if k in request}
        settings["areas"] = sorted(set(map(int, request["areas"])))
        kind = spec["kind"]
        require(
            kind in ("owners", "employees", "team", "service")
            and request["mode"] == ("store" if kind == "owners" else "person"),
            "Choose a valid audience for this response mode.",
            422,
        )
        value = _string(spec.get("filter", ""), 120) if kind in ("team", "service") else ""
        require(value or kind in ("owners", "employees"), "Choose a team or service.", 422)
        spec = settings["membership"] = dict(kind=kind, filter=value, flexible=spec.get("flexible") is True)
        version = form["version"]
    areas = settings["areas"]
    require(
        areas and all(directory.get(i, {}).get("slug") for i in areas), "Choose areas you still manage.", 403
    )
    group = spec["kind"]
    require(enabled["Stores" if group == "owners" else "Employees"])
    directory = dict(directory)
    missing = []
    if group == "owners":
        available_areas = set(available(db, directory, enabled, "store")["areas"])
        require(set(areas) <= available_areas, "A store portfolio is no longer available.", 409)
        members = areas
    else:
        members = []
        accounts = {
            (p["area"], p["employee"]): i for i, p in directory.items() if i < 0 and p.get("employee")
        }
        schemas = set(
            db.scalars(
                text("""select table_schema from information_schema.tables
            where table_name in ('teams','employees') group by table_schema having count(*)=2""")
            )
        )
        for area in areas:
            schema = _schema({"account_slug": directory[area]["slug"]})
            require(schema in schemas, "Choose an area with an active employee workspace.", 422)
            active = rows(
                db,
                f"""select e.id, e.full_name, coalesce(e.role,'') service,
                coalesce(t.team_name,'') team from "{schema}".employees e
                left join "{schema}".teams t on e.team_id=t.id and t.active
                where e.active order by e.id""",
            )
            for e in active:
                if group in ("service", "team") and e[group].casefold() != spec["filter"].casefold():
                    continue
                account = accounts.get((area, e["id"]))
                if account is None:
                    missing.append(directory[area]["name"] + " · " + (e["full_name"] or "Unnamed employee"))
                    continue
                members.append(account)
                directory[account] = dict(directory[account], team=e["team"], service=e["service"])
    # No account is created. The operator may explicitly exclude the displayed
    # missing associations on this preview, never by a stored future preference.
    context = dict(
        id=plan_id,
        issuer=actor,
        settings=settings,
        version=version,
        missing=missing,
        omit=request["membership"].get("omit") is True,
        fresh=[],
        retire=[],
    )
    return context, dict(settings, people=members, proof=request.get("proof")), directory


def dates(context, calendar, timezone):
    if context["settings"]["membership"]["flexible"]:
        require(len(calendar) > 1 and calendar[0][0], "Set a start date and two or more periods.", 422)
    if context["id"]:
        today = datetime.now(timezone).date()
        return [r for r in calendar if r[0] > today]
    return calendar


def reconcile(db, form, ctx, plan, existing, missing):
    if ctx["missing"] and not ctx["omit"]:
        missing.append("Link the missing accounts or explicitly exclude them for this preview.")
    if ctx["id"]:
        desired = {(p["period"], p["key"]): p for p in plan}
        # The plan is pinned to a version. Past and current periods are never
        # queried as removal candidates. Preserve transfers and any responses.
        jobs = rows(
            db,
            """select j.id,j.period,j.responsibility,j.user_id,j.area_id,j.respondent,j.store,
                j.info,j.status,exists(select 1 from public.fa_responses r where r.assignment_id=j.id) started
            from public.fa_assignments j where form_id=:f and info ? 'membership'
              and info->>'membership'=:m and period=any(:periods) order by j.period, j.id""",
            f=form,
            m=ctx["id"],
            periods=sorted({p["period"] for p in plan}),
        )
        for job in jobs:
            key = (job["period"], job["responsibility"])
            if job["status"] != "open" or job["started"] or job["user_id"] != job["info"]["originalUser"]:
                if not job["store"]:
                    existing.add((job["period"], f"P{job['user_id']}/"))
                continue
            replacement = desired.get(key)
            if not replacement or job["user_id"] != replacement["u"] or job["area_id"] != replacement["area"]:
                ctx["retire"].append(job)
                existing.discard(key)
    ctx["fresh"] = [p for p in plan if (p["period"], p["key"]) not in existing]
    changes = [dict(person=p["n"], store=p["store"], period=p["period"]) for p in ctx["fresh"][:25]]
    removed = [dict(person=p["respondent"], store=p["store"], period=p["period"]) for p in ctx["retire"][:25]]
    return dict(
        removed=len(ctx["retire"]),
        departures=removed,
        additions=changes,
        unlinked=ctx["missing"][:25],
        unlinkedCount=len(ctx["missing"]),
    )


def apply(db, form, ctx):
    if not ctx["settings"]["membership"]["flexible"]:
        return
    key = ctx["id"]
    if not key:
        require(ctx["fresh"], "All responsibilities are already assigned.", 409)
        key = uid()
        db.execute(
            text("""insert into public.fa_membership(id,form_id,issuer,version,settings)
                values(:i,:f,:u,:v,cast(:settings as jsonb))"""),
            dict(i=key, f=form, u=ctx["issuer"], v=ctx["version"], settings=json.dumps(ctx["settings"])),
        )
    if ctx["retire"]:
        retiring = [j["id"] for j in ctx["retire"]]
        result = db.execute(
            text("""with removed as (
                delete from public.fa_assignments j where j.form_id=:f and j.id=any(:ids)
                 and j.info->>'membership'=:m and j.status='open'
                 and j.starts>(now() at time zone (j.info->>'timezone'))::date
                 and not exists(select 1 from public.fa_responses r where r.assignment_id=j.id)
                 returning j.*)
             insert into public.fa_membership_history(assignment_id,membership,snapshot)
             select id,:m,to_jsonb(removed) from removed"""),
            dict(ids=retiring, f=form, m=key),
        )
        require(result.rowcount == len(retiring), "Assignments changed. Preview again.", 409)
    for p in ctx["fresh"]:
        p["info"] = dict(p["info"], membership=key, originalUser=p["u"])
