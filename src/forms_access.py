"""Forms-only identities, authorized audiences and frozen responsibility ledgers."""

from datetime import date, timedelta
import calendar
import hashlib
import json
import secrets
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from starlette.responses import JSONResponse

from src import hybrid_modules as modules
from src.auth import accessible_accounts, hash_password, verify_password
from src.react_api import ApiError, DUMMY_HASH, check_modules, load_module_choices, limit_auth_attempts
from src.react_turnover import _schema, _string
from src.shared_web_session import COOKIE as WEBSITE_COOKIE, locked_session_user

COOKIE = "fp_form_access"
RIGHTS = {"edit", "assign", "respond", "review", "aggregate", "export", "copy"}


def uid():
    return uuid4().hex


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def rows(db, sql, **params):
    return [dict(row) for row in db.execute(text(sql), params).mappings()]


def one(db, sql, **params):
    result = rows(db, sql, **params)
    if not result:
        raise ApiError(404, "This item is unavailable.")
    return result[0]


def require(ok, message="This action is unavailable for your account.", status=403):
    if not ok:
        raise ApiError(status, message)


def name(user):
    return " ".join(filter(None, (user["first_name"], user["last_name"]))) or user["username"]


def portal_login(req, db, data):
    login = _string(data["login"], 100).lower()
    limit_auth_attempts(req.app.state, "forms-login", login, 6, 80)
    candidates = rows(
        db, "select * from public.fa_members where login=:login and active for share", login=login
    )
    valid = verify_password(
        _string(data["password"], 256), candidates[0]["password_hash"] if candidates else DUMMY_HASH
    )
    require(candidates and valid, "Check your forms sign-in details.", 401)
    token = secrets.token_urlsafe(32)
    db.execute(text("delete from public.fa_sessions where expires<=now()"))
    db.execute(
        text("insert into public.fa_sessions values(:digest,:id,now()+interval '8 hours')"),
        dict(digest=digest(token), id=candidates[0]["id"]),
    )
    res = JSONResponse({"ok": True})
    res.set_cookie(
        COOKIE,
        token,
        max_age=28800,
        httponly=True,
        samesite="strict",
        secure=req.app.state.secure_cookie,
        path="/api/forms",
    )
    return res


def actor(req, db):
    if req.headers.get("x-forms-portal") == "1":
        m = rows(
            db,
            """select m.id,m.name,m.creator,m.area_id from public.fa_members m
            join public.fa_sessions s on m.id=s.member where m.active and s.digest=:d
            and s.expires>now() for share""",
            d=digest(req.cookies.get(COOKIE, "")),
        )
        require(m, "Sign in to the forms portal.", 401)
        req.state.modules = modules.read(db)
        require(req.state.modules[modules.FORMS])
        return dict(**m[0], role="Portal")
    # Use one connection throughout, including session and role revalidation.
    a = locked_session_user(db, req.cookies.get(WEBSITE_COOKIE))
    require(a and a["account_role"] in ("Admin", "Manager", "User"), "Sign in to continue.", 401)
    load_module_choices(req, db, a)
    check_modules(req, req.state.modules, req.state.hidden_modules)
    return dict(id=a["id"], name=name(a), role=a["account_role"], creator=True, area_id=a["id"])


def people(db, a, enabled):
    if a["role"] == "Portal":
        return {a["id"]: dict(id=a["id"], name=a["name"], role="Portal", area=a["area_id"])}
    users = rows(
        db,
        """select id, first_name,last_name,username,manager_user_id, account_slug,
        coalesce(account_role,'User') role, coalesce(active,1) active from public.app_users""",
    )
    role = a["role"] if enabled[modules.MANAGER] or a["role"] == "Admin" else "User"
    chain = accessible_accounts(users, a["id"], role)
    # An ASM can share up the chain, but cannot enumerate a peer's team or stores.
    by_id = {u["id"]: u for u in users}
    permitted = {u["id"] for u in chain}
    audience = permitted.copy()
    parent = by_id[a["id"]]["manager_user_id"]
    while parent in by_id and parent not in audience:
        audience.add(parent)
        parent = by_id[parent]["manager_user_id"]
    result = {
        i: dict(
            id=i,
            area=i,
            name=name(u),
            role=u["role"],
            manager=u["manager_user_id"],
            slug=u["account_slug"] if i in permitted else None,
        )
        for i, u in by_id.items()
        if i in audience and u["active"]
    }
    for m in rows(
        db,
        """select id,name,area_id as area,team,service,employee,creator
                        from public.fa_members where active and area_id=any(:areas)""",
        areas=list(permitted),
    ):
        result[m["id"]] = dict(**m, role="Coordinator" if m["creator"] else "Respondent")
    return result


def admin(req, db, a, d, action, directory):
    require(a["role"] == "Admin" and req.state.modules["Admin controls"])
    if action == "external":
        require(type(d["enabled"]) is bool)
        db.execute(text("update public.fa_settings set external=:enabled"), dict(enabled=d["enabled"]))
        if not d["enabled"]:
            db.execute(text("update public.fa_links set active=false where audience='anyone'"))
    elif action == "disable":
        db.execute(text("update public.fa_members set active=false where id=:id"), dict(id=int(d["member"])))
        db.execute(text("delete from public.fa_sessions where member=:id"), dict(id=int(d["member"])))
    else:
        area = directory[int(d["area"])]
        require(area["id"] > 0)
        passwd = _string(d["password"], 256)
        login = _string(d["login"], 100).lower()
        label = _string(d["name"], 100)
        require(
            len(passwd) >= 14 and label and login,
            "Add a name, login and password of at least 14 characters.",
            422,
        )
        employee = int(d["employee"]) if d.get("employee") else None
        team = service = ""
        if employee:
            require(req.state.modules["Employees"])
            schema = _schema({"account_slug": area["slug"]})
            record = one(
                db,
                f"""select e.role, t.team_name from "{schema}".employees e
                left join "{schema}".teams t on e.team_id=t.id where e.active and e.id=:id""",
                id=employee,
            )
            team, service = record["team_name"] or "", record["role"] or ""
        db.execute(
            text("""insert into public.fa_members(login,name,password_hash,area_id,employee,team,service,creator)
            values(:login,:name,:password,:area,:employee,:team,:service,:creator)"""),
            dict(
                login=login,
                name=label,
                password=hash_password(passwd),
                area=area["id"],
                employee=employee,
                team=team,
                service=service,
                creator=d.get("creator") is True,
            ),
        )
    return {"ok": True}


def portfolio(db, directory, ids):
    available = set(
        db.scalars(text("select table_schema from information_schema.tables where table_name='stores'"))
    )
    for i in ids:
        person = directory[i]
        if not person.get("slug"):
            continue
        schema = _schema({"account_slug": person["slug"]})
        if schema in available:
            yield from rows(
                db,
                f"""select :area as area,store_number store,state,latitude lat,longitude lon
                                  from "{schema}".stores where active order by store_number""",
                area=i,
            )


def periods(d):
    start = date.fromisoformat(d["start"]) if d.get("start") else None
    due = date.fromisoformat(d["due"]) if d.get("due") else None
    close = date.fromisoformat(d["close"]) if d.get("close") else None
    dates = [v for v in [start, due, close] if v]
    require(dates == sorted(dates), "Check start, due and closing dates.", 422)
    freq = d.get("frequency", "once")
    count = int(d.get("count", 1)) if freq != "once" else 1
    require(1 <= count <= 732 and (count == 1 or start), "Set a start date and 1–732 periods.", 422)
    months = {"monthly": 1, "quarterly": 3, "half": 6, "annual": 12}
    for n in range(count):
        if freq in months:
            offset = start.month - 1 + n * months[freq]
            y, m = start.year + offset // 12, offset % 12 + 1
            day = start.replace(year=y, month=m, day=min(start.day, calendar.monthrange(y, m)[1]))
            delta = day - start
        else:
            step = int(d.get("days", 1)) if freq == "custom" else {"once": 1, "daily": 1, "weekly": 7}[freq]
            require(0 < step <= 365)
            delta = timedelta(days=n * step)
        yield tuple(v + delta if v else None for v in [start, due, close])


def assignments(db, f, directory, d, enabled, issue, actor=None):
    ctx = None
    if "membership" in d:
        from src import forms_membership as membership

        require(actor and actor["id"] > 0)
        if d["membership"] == "areas":
            require(not issue)
            return membership.available(db, directory, enabled, d["mode"])
        if d["membership"] == "list":
            require(not issue)
            return membership.schedules(db, f["id"], actor["id"], directory, enabled)
        ctx, d, directory = membership.prepare(db, f, actor["id"], directory, enabled, d)
        f = dict(f, version=ctx["version"])
        if not d["people"]:
            require(not issue, "No eligible accounts in this group.", 409)
            return dict(
                people=0,
                stores=0,
                expected=0,
                duplicates=0,
                added=0,
                removed=0,
                missing=["No eligible accounts. Check the group and account associations."],
                unlinked=ctx["missing"][:25],
                unlinkedCount=len(ctx["missing"]),
            )
    ids = sorted(set(map(int, d["people"])))
    mode = d["mode"]
    require(
        ids and all(i in directory for i in ids) and mode in ("person", "store", "pair", "unlimited"),
        "Select authorized people and an assignment mode.",
        422,
    )
    if mode == "unlimited":
        if issue:
            db.execute(
                text("""insert into public.fa_grants(form_id,user_id,rights) values(:f,:u,'{respond}')
                on conflict(form_id,user_id) do update set rights=array(select distinct unnest(fa_grants.rights||excluded.rights))"""),
                [dict(f=f["id"], u=i) for i in ids],
            )
        return dict(people=len(ids), stores=0, expected=0, duplicates=0, missing=[], added=0)
    tz = d.get("timezone", "America/New_York")
    try:
        ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        raise ApiError(422, "Choose a valid time zone.") from None
    selected = set(d.get("stores", []))
    areas = sorted(set(int(i) for i in d.get("areas", []) or [directory[i]["area"] for i in ids]))
    missing, sites, seen = [], [], set()
    if mode != "person":
        require(enabled["Stores"] and all(i in directory and directory[i].get("slug") for i in areas))
        for s in portfolio(db, directory, areas):
            if selected and s["store"] not in selected or d.get("state") and s["state"] != d["state"]:
                continue
            if s["store"] in seen:
                missing.append("Conflicting ownership for " + s["store"])
                continue
            seen.add(s["store"])
            sites.append(s)
        missing.extend("Unavailable store " + str(i) for i in selected - seen)
        require(sites or missing, "No stores match this selection.", 422)
    calendar_rows = list(periods(d))
    if ctx:
        calendar_rows = membership.dates(ctx, calendar_rows, ZoneInfo(tz))
    plan = []
    for s in [None] if mode == "person" else sites:
        assignees = ids
        if mode == "store" and s:
            assignees = [i for i in ids if i == s["area"]] or [
                i for i in ids if directory[i]["area"] == s["area"]
            ]
            if len(assignees) != 1:
                missing.append("Select one responsible person for " + s["store"])
                continue
        for i in assignees:
            p = directory[i]
            area = s["area"] if s else p["area"]
            asm = directory.get(area, {})
            rsm = directory.get(asm.get("manager"), {})
            director = directory.get(rsm.get("manager"), {})
            store = s["store"] if s else ""
            key = "S" + store if mode == "store" else f"P{i}/{store}"
            info = dict(
                s or {},
                asm=asm.get("name", ""),
                rsm=rsm.get("name", ""),
                director=director.get("name", ""),
                team=p.get("team", ""),
                service=p.get("service", ""),
                timezone=tz,
                late=d.get("late", True) is True,
                reminder=max(0, min(60, int(d.get("reminder", 3)))),
            )
            require(
                len(plan) + len(calendar_rows) <= 50000, "Limit each batch to 50,000 responsibilities.", 422
            )
            for start, due, close in calendar_rows:
                plan.append(
                    dict(
                        f=f["id"],
                        v=f["version"],
                        u=i,
                        n=p["name"],
                        area=area,
                        store=store,
                        period=str(start or "Once"),
                        due=due,
                        starts=start,
                        closes=close,
                        info=info,
                        key=key,
                    )
                )
    existing = set(
        db.execute(
            text("""
        select period,responsibility from public.fa_assignments where form_id=:f and period=any(:periods)
    """),
            dict(f=f["id"], periods=list({p["period"] for p in plan})),
        )
    )
    details = membership.reconcile(db, f["id"], ctx, plan, existing, missing) if ctx else {}
    fresh = ctx["fresh"] if ctx else [p for p in plan if (p["period"], p["key"]) not in existing]
    # Include dates, organizational snapshots and recipients. IDs are allocated only on confirmation.
    proof = digest(json.dumps(ctx or fresh, default=str, sort_keys=True))
    if issue:
        require(
            not missing and d.get("proof") == proof,
            "The assignment list changed. Review the preview again.",
            409,
        )
        if ctx:
            membership.apply(db, f["id"], ctx)
        for offset in range(0, len(fresh), 1000):
            batch = [dict(p, id=uid()) for p in fresh[offset : offset + 1000]]
            result = db.execute(
                text("""
                insert into public.fa_assignments(id,form_id,version,user_id,respondent,area_id,store,period,
                    due,starts,closes,info,responsibility)
                select id,f,v,u,n,area,store,period,due,starts,closes,info,key
                  from jsonb_to_recordset(cast(:batch as jsonb)) as records(
                    id text, f text, v integer, u integer, n text, area integer, store text,
                    period text, due date, starts date, closes date, info jsonb, key text)
                on conflict do nothing
            """),
                dict(batch=json.dumps(batch, default=str)),
            )
            require(result.rowcount == len(batch), "Assignments changed. Review the preview again.", 409)
    return dict(
        people=len({p["u"] for p in plan}),
        stores=len(sites),
        expected=len(plan),
        duplicates=len(plan) - len(fresh),
        added=len(fresh),
        missing=missing[:25],
        proof=proof,
        **details,
    )
