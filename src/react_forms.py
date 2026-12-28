"""Forms API. Identities never follow the workspace currently selected in the shell."""

import json
from urllib.parse import unquote

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.routing import Route

from src import hybrid_modules as modules
from src import forms_access as access
from src import forms_collect as collection
from src.forms_access import one, rows, require, uid, RIGHTS
from src.forms_engine import evaluate, validate, public_doc
from src.react_api import ApiError, require_origin, limit_auth_attempts, json_payload, safe_json
from src.react_turnover import _string, _schema, _record, DETAIL, _download, _uuid
from src.turnover_templates import get_template


def turnover(db, a, d, action, directory):
    """Explicit, per-completion handoff. Reads the original version in its own workspace."""
    if action == "turnover-copy":
        require(a["id"] > 0)
        source = get_template(db)
        sections, choices = [], {}
        for idx, section in enumerate(source["sections"]):
            questions = []
            for q in section["questions"]:
                opts = [dict(id=f"o{n}", label=o) for n, o in enumerate(q.get("options", []))]
                choices[q["id"]] = {o["label"]: o["id"] for o in opts}
                item = dict(
                    id=q["id"],
                    text=q["text"],
                    type={"store": "storeNumber"}.get(q["type"], q["type"]),
                    required=q.get("required", True),
                    options=opts,
                )
                if q.get("when"):
                    parent, value = q["when"]
                    item["when"] = dict(id=parent, op="eq", value=choices[parent][value])
                questions.append(item)
            sections.append(dict(id="s" + str(idx), title=section["title"], questions=questions))
        return dict(
            title="New Site Turnover Survey · Copy",
            category="Inspection",
            sections=sections,
            layout="inspection",
        )
    if action == "turnover-list":
        require(a["id"] > 0)
        schema = _schema({"account_slug": directory[a["id"]]["slug"]})
        return dict(
            items=rows(
                db,
                f"""select id::text,store_number,survey_date from "{schema}".turnover_surveys
            where workspace_id=:i and status='completed' order by completed_at desc limit 100""",
                i=a["id"],
            ),
            grants=rows(
                db, "select survey::text,member,download from public.fa_turnover where area_id=:i", i=a["id"]
            ),
        )
    identifier = _uuid(d["survey"])
    if action == "turnover-grant":
        require(a["id"] > 0)
        member = int(d["member"])
        require(member < 0 and member in directory)
        schema = _schema({"account_slug": directory[a["id"]]["slug"]})
        one(
            db,
            f"""select 1 from "{schema}".turnover_surveys where id=cast(:id as uuid)
             and workspace_id=:i and status='completed'""",
            id=identifier,
            i=a["id"],
        )
        args = dict(a=a["id"], s=identifier, m=member, x=d.get("download") is True)
        db.execute(
            text("""delete from public.fa_turnover where area_id=:a and survey=cast(:s as uuid)
            and member=:m"""),
            args,
        )
        if not d.get("revoke"):
            db.execute(text("insert into public.fa_turnover values(:a,cast(:s as uuid),:m,:x)"), args)
        return dict(ok=True)
    grant = one(
        db,
        """select g.*,u.account_slug from public.fa_turnover g join public.app_users u
        on g.area_id=u.id where g.member=:i and g.survey=cast(:s as uuid) and g.area_id=:a""",
        i=a["id"],
        s=identifier,
        a=int(d["area"]),
    )
    schema = _schema(grant)
    row = _record(
        one(
            db,
            f"""select {DETAIL} from "{schema}".turnover_surveys where
        id=cast(:s as uuid) and workspace_id=:a and status='completed'""",
            s=identifier,
            a=grant["area_id"],
        ),
        {},
    )
    row["template"] = get_template(db, row["template_version"])
    if d.get("export"):
        from src.turnover_exports import individual

        require(grant["download"] and d["export"] in ("pdf", "xlsx"))
        return _download(individual(row, d["export"]), "New_Site_Turnover", d["export"])
    return row


def scope(db, a, enabled, f):
    if f["owner"] == a["id"]:
        return RIGHTS, None
    grants = rows(db, "select * from public.fa_grants where form_id=:f and user_id=:i", f=f["id"], i=a["id"])
    rights = set(grants[0]["rights"]) if grants else set()
    if f["approved"] and f["template"] and f["status"] == "published" and a["creator"]:
        rights.add("copy")
    areas = None
    if grants and grants[0]["regional"]:
        if a["role"] not in ("Manager", "Admin") or not enabled[modules.MANAGER]:
            return set(), []
        areas = [i for i, p in access.people(db, a, enabled).items() if p.get("slug")]
    return rights, areas


def details(db, f, a, enabled, rights, areas, d):
    require(rights)
    fid = f["id"]
    info = dict(
        id=fid,
        owned=f["owner"] == a["id"],
        owner=f["owner"],
        version=f["version"],
        title=f["title"],
        rights=sorted(rights),
        status=f["status"],
        template=f["template"],
        approved=f["approved"],
        revision=f["revision"],
        dirty=f["dirty"],
        portal=a["id"] < 0,
    )
    if "edit" in rights:
        info["doc"] = f["draft"]
        info["history"] = rows(
            db,
            """select v.version,author,summary,published_at,
            (select count(*) from public.fa_responses r where r.form_id=v.form_id and r.version=v.version
              and status='submitted') as responses from public.fa_versions v where form_id=:f order by version desc""",
            f=fid,
        )
        if not rights.intersection({"aggregate", "review"}):
            for item in info["history"]:
                item.pop("responses")
    elif "copy" in rights and f["version"]:
        original = collection.version(db, fid, f["version"])
        explicit_copy = db.scalar(
            text("select 'copy'=any(rights) from public.fa_grants where form_id=:f and user_id=:i"),
            dict(f=fid, i=a["id"]),
        )
        # Organization-wide discovery never distributes an answer key.
        info["doc"] = original if explicit_copy else public_doc(original)
    if "assign" in rights or info["owned"]:
        info["people"] = audience(access.people(db, a, enabled), enabled)
        info["grants"] = (
            []
            if not info["owned"]
            else rows(db, "select user_id,rights,regional from public.fa_grants where form_id=:f", f=fid)
        )
    if info["owned"]:
        info["links"] = rows(
            db,
            """select l.id,audience,l.version,recipient,expires,active,settings,
            (select count(*) from public.fa_responses r where r.link_id=l.id and status='submitted') as completed
            from public.fa_links l where form_id=:f order by created_at desc""",
            f=fid,
        )
    return info


def audience(directory, enabled):
    return [
        dict(
            {k: v for k, v in p.items() if k not in ("slug", "employee")},
            hasEmployees=bool(p.get("slug") and enabled["Employees"]),
            hasStores=bool(p.get("slug") and enabled["Stores"]),
        )
        for p in directory.values()
    ]


def library(db, a, enabled, d, external):
    i = a["id"]
    items = rows(
        db,
        """select f.id, f.owner=:i owned,f.status,f.template,f.approved,f.version,f.dirty,
        case when f.owner=:i or 'edit'=any(g.rights) then f.draft->>'title' else v.doc->>'title' end title,
        case when f.owner=:i or 'edit'=any(g.rights) then f.draft->>'category' else v.doc->>'category' end category,
        f.updated_at,g.rights,g.regional,
        case when f.owner=:i or (not g.regional and g.rights && array['aggregate','review']) then
        (select count(*) from public.fa_responses r where r.form_id=f.id and status='submitted') end responses,
        case when f.owner=:i or (not g.regional and 'review'=any(g.rights)) then
        (select count(*) from public.fa_responses r where r.form_id=f.id and status='submitted'
         and (r.data->'flags'!='[]'::jsonb or r.data->'score'->'pending'!='[]'::jsonb)) end flagged
        from public.fa_forms f left join public.fa_grants g on f.id=g.form_id and g.user_id=:i
        left join public.fa_versions v on f.id=v.form_id and v.version=f.version
        where f.owner=:i or g.user_id is not null or (:creator and f.approved and f.template and f.status='published')
        order by f.updated_at desc""",
        i=i,
        creator=a["creator"],
    )
    if a["role"] not in ("Admin", "Manager") or not enabled[modules.MANAGER]:
        items = [item for item in items if not item["regional"]]
    for item in items:
        item["rights"] = sorted(RIGHTS) if item["owned"] else item["rights"] or ["copy"]
    skip = max(int(d.get("page", 1)) - 1, 0) * 25
    jobs = rows(
        db,
        """select j.id,j.store,j.period,j.due,j.status,j.form_id,v.doc->>'title' title,
        j.starts,j.closes, count(*) over() as total,
        coalesce((v.doc->>'maxAttempts')::int,0) > (select count(*) from public.fa_responses r
            where r.assignment_id=j.id and (r.status='submitted' or r.superseded)) can_retry,
        (now() at time zone coalesce(j.info->>'timezone','UTC'))::date today,
        coalesce((j.info->>'late')::boolean,true) late, j.due < (now() at time zone (j.info->>'timezone'))::date overdue,
        j.due <= (now() at time zone (j.info->>'timezone'))::date+coalesce((j.info->>'reminder')::int,3) soon
        from public.fa_assignments j join public.fa_forms f on f.id=j.form_id
        join public.fa_versions v on v.form_id=j.form_id and v.version=j.version
        where j.user_id=:i and f.status='published' and j.status=:status and
        (j.store ilike :search or v.doc->>'title' ilike :search)
        order by j.due nulls last,j.period,j.store,j.id limit 25 offset :skip""",
        i=i,
        status="completed" if d.get("completed") else "open",
        search="%" + _string(d.get("search", ""), 120) + "%",
        skip=skip,
    )
    for j in jobs:
        today = j.pop("today")
        j["available"] = (
            (not j["starts"] or j["starts"] <= today)
            and (not j["closes"] or today <= j["closes"])
            and (j["late"] or not j["overdue"])
        )
    drafts = rows(
        db,
        """select r.id,r.form_id,r.assignment_id,v.doc->>'title' title,r.updated_at
        from public.fa_responses r join public.fa_versions v using(form_id,version)
        join public.fa_forms f on f.id=r.form_id where r.user_id=:i and r.status='draft' and not r.superseded and r.link_id is null
        and f.status='published' order by r.updated_at desc limit 100""",
        i=i,
    )
    return dict(
        items=items,
        jobs=jobs,
        drafts=drafts,
        user=a,
        external=external,
        admin=a["role"] == "Admin" and enabled["Admin controls"],
        turnover=enabled[modules.TURNOVER],
        handoffs=rows(db, "select area_id,survey::text,download from public.fa_turnover where member=:i", i=i)
        if enabled[modules.TURNOVER]
        else [],
    )


def dispatch(req, db, d, action, file):
    enabled = modules.read(db)
    require(enabled[modules.FORMS], "Forms & Assessments is currently disabled by an administrator.")
    if not db.scalar(text("select to_regclass('public.fa_settings')")):
        if action == "notice":
            return {}
        raise ApiError(503, "Forms needs the local database migration.")
    if action == "portal":
        return access.portal_login(req, db, d)
    if action == "signout":
        db.execute(
            text("delete from public.fa_sessions where digest=:d"),
            dict(d=access.digest(req.cookies.get(access.COOKIE, ""))),
        )
        return {"ok": True}
    link = (
        collection.link_for(db, d["token"], lock=False)
        if d.get("token") and action in ("start", "save", "submit", "upload")
        else None
    )
    guest = link and link["audience"] == "anyone"
    a = None if guest else access.actor(req, db)
    if a:
        enabled = req.state.modules
    external = db.scalar(text("select external from public.fa_settings"))
    if action == "mine":
        row = one(
            db,
            """select r.*,v.doc from public.fa_responses r join public.fa_versions v using(form_id,version)
            where r.user_id=:i and r.assignment_id=:j and r.status='submitted' order by attempt desc limit 1""",
            i=a["id"],
            j=d["assignment"],
        )
        return collection.receipt(row, row["doc"])
    if action == "notice":
        return one(
            db,
            """with jobs as (
            select due,(now() at time zone coalesce(info->>'timezone','UTC'))::date today,
            coalesce((info->>'reminder')::int,3) reminder from public.fa_assignments j
            join public.fa_forms f on j.form_id=f.id where user_id=:i and j.status='open' and f.status='published')
            select count(*) as open, count(*) filter(where due<today) overdue,
            count(*) filter(where due between today and today+reminder) soon,
            (select count(*) from public.fa_responses r join public.fa_forms f on f.id=r.form_id
            where user_id=:i and link_id is null and r.status='draft' and not r.superseded and f.status='published') drafts,
            (select count(*) from public.fa_forms f where (f.owner=:i or exists(
                select 1 from public.fa_grants g where g.form_id=f.id and g.user_id=:i
                and 'review'=any(g.rights) and not g.regional)) and exists(
                select 1 from public.fa_responses r where r.form_id=f.id and r.status='submitted'
                and (r.data->'flags'!='[]'::jsonb or r.data->'score'->'pending'!='[]'::jsonb))) review
            from jobs""",
            i=a["id"],
        )
    if action == "library":
        return library(db, a, enabled, d, external)
    if action in ("directory", "people", "member", "disable", "external", "stores") or action.startswith(
        "turnover-"
    ):
        directory = access.people(db, a, enabled)
        if action == "people":
            return dict(people=audience(directory, enabled))
        if action == "directory":
            require(a["id"] > 0)
            area = directory[int(d.get("area", a["id"]))]
            schema = _schema({"account_slug": area["slug"]})
            online = set(
                db.scalars(
                    text("select table_name from information_schema.tables where table_schema=:s"),
                    dict(s=schema),
                )
            )
            result = {}
            if enabled["Employees"] and "employees" in online:
                staff = rows(
                    db, f"""select id,full_name from "{schema}".employees where active order by full_name"""
                )
                result.update(
                    staff=staff,
                    employee=[s["full_name"] for s in staff],
                    technician=[s["full_name"] for s in staff],
                    team=list(db.scalars(text(f'select team_name from "{schema}".teams where active'))),
                )
            if enabled["Stores"] and "stores" in online:
                stores = rows(
                    db,
                    f'select store_number,address,area from "{schema}".stores where active order by store_number',
                )
                result.update(
                    store=[s["store_number"] for s in stores],
                    storeNumber=[s["store_number"] for s in stores],
                    address=[s["address"] for s in stores if s["address"]],
                    area=sorted({s["area"] for s in stores if s["area"]}),
                )
            result.update(
                asm=[p["name"] for p in directory.values() if p["role"] == "User"],
                service=["PMT", "BET", "Calibration"],
            )
            return result
        if action == "stores":
            require(enabled["Stores"] and a["id"] > 0)
            return dict(stores=list(access.portfolio(db, directory, d["areas"])))
        if action.startswith("turnover-"):
            require(enabled[modules.TURNOVER])
            return turnover(db, a, d, action, directory)
        return access.admin(req, db, a, d, action, directory)
    if action in ("create", "draft"):
        require(
            isinstance(d.get("doc"), dict)
            and isinstance(d["doc"].get("sections"), list)
            and isinstance(d["doc"].get("title"), str),
            "Check the form title and sections.",
            422,
        )
    if action == "create":
        require(a["creator"])
        fid = uid()
        db.execute(
            text("insert into public.fa_forms(id,owner,draft) values(:id,:i,cast(:d as jsonb))"),
            dict(id=fid, i=a["id"], d=json.dumps(d["doc"])),
        )
        return dict(id=fid)
    if action in ("file", "portal-file"):
        info = one(
            db,
            """select r.user_id,r.form_id,r.status,j.area_id,t.name,t.mime,t.id from public.fa_files t
            join public.fa_responses r on r.id=t.response_id left join public.fa_assignments j on j.id=r.assignment_id
            where t.id=:id and t.attached""",
            id=req.path_params["identifier"],
        )
        d["form"] = info["form_id"]
    lock = (
        "for update"
        if action
        in ("draft", "publish", "state", "assign", "transfer", "grant", "link", "revoke", "template")
        else "for share"
    )
    f = one(
        db,
        f"""select *,draft->>'title' title from public.fa_forms where id=:id {lock}""",
        id=link["form_id"] if link else d["form"],
    )
    fid = f["id"]
    # Lock the form before the link, as revocation does. Check expiry and
    # availability again under lock so collection and revocation serialize.
    if link:
        link = collection.link_for(db, d["token"])
    rights, areas = scope(db, a, enabled, f) if a else (set(), None)
    if action in ("start", "save", "submit", "upload"):
        return collection.collect(db, f, a, rights, d, action, link, file)
    if action in ("file", "portal-file"):
        require(
            info["user_id"] == a["id"]
            or info["status"] == "submitted"
            and "review" in rights
            and (areas is None or info["area_id"] in areas)
        )
        content = db.scalar(text("select content from public.fa_files where id=:i"), dict(i=info["id"]))
        return Response(
            bytes(content),
            media_type=info["mime"],
            headers={
                "Content-Disposition": 'attachment; filename="Evidence.pdf"'
                if info["mime"] == "application/pdf"
                else "inline"
            },
        )
    owned = f["owner"] == a["id"]
    if action == "open":
        if "edit" not in rights and f["version"]:
            f["title"] = collection.version(db, fid, f["version"])["title"]
        return details(db, f, a, enabled, rights, areas, d)
    if action == "followup":
        from src.forms_followup import followup

        require("review" in rights)
        return followup(req, db, a, enabled, fid, areas, d)
    if action in ("results", "grade"):
        require("review" in rights or "aggregate" in rights)
        if action == "results":
            from src.forms_reports import report

            require(not d.get("export") or "export" in rights)
            return report(db, fid, d, "review" in rights, areas)
        require("review" in rights)
        r = one(
            db,
            """select * from public.fa_responses where form_id=:f and id=:id
              and status='submitted' for update""",
            f=fid,
            id=d["id"],
        )
        require(
            areas is None
            or db.scalar(
                text("select area_id from public.fa_assignments where id=:i"), dict(i=r["assignment_id"])
            )
            in areas
        )
        require(r["revision"] == d["revision"], "This response changed. Refresh before grading.", 409)
        grades = dict(r["data"].get("grades", {}), **d["grades"])
        require(set(grades) <= set(r["data"]["score"]["pending"]) | set(r["data"].get("grades", {})))
        result = evaluate(collection.version(db, fid, r["version"]), r["data"], True, grades)
        collection.snapshot(db, r)
        db.execute(
            text("""update public.fa_responses set data=cast(:d as jsonb),revision=revision+1,
            updated_at=now() where id=:i"""),
            dict(i=r["id"], d=json.dumps(dict(result, grades=grades, grader=a["id"]))),
        )
        return {"ok": True}
    if action in ("plan", "assign", "responsibilities", "transfer"):
        require("assign" in rights and f["status"] == "published")
        directory = access.people(db, a, enabled)
        # Assignment managers work only with their authorized roster. The
        # owner can also resolve old assignments after a reporting change.
        permitted = list(directory)
        if action == "responsibilities":
            tasks = rows(
                db,
                """select id,respondent,store,period,due,status,count(*) over() total from public.fa_assignments
                where form_id=:f and (:owned or user_id=any(:permitted)) and (store ilike :s or respondent ilike :s) order by status desc,period,store,id
                limit 25 offset :offset""",
                f=fid,
                owned=owned,
                permitted=permitted,
                s="%" + _string(d.get("search", ""), 120) + "%",
                offset=max(0, int(d.get("page", 1)) - 1) * 25,
            )
            return dict(rows=tasks, total=tasks[0]["total"] if tasks else 0)
        if action == "transfer":
            p = directory[int(d["user_id"])]
            require(
                db.execute(
                    text("""update public.fa_assignments set user_id=:u,respondent=:n,
                responsibility=case when left(responsibility,1)='P' then concat('P',cast(:u as text),'/',store)
                else responsibility end
                where form_id=:f and id=:j and (:owned or user_id=any(:permitted)) and status='open' and not exists
                (select 1 from public.fa_responses where assignment_id=:j)"""),
                    dict(f=fid, j=d["id"], u=p["id"], n=p["name"], owned=owned, permitted=permitted),
                ).rowcount,
                "Only unstarted assignments can move.",
                409,
            )
            return {"ok": True}
        return access.assignments(db, f, directory, d, enabled, action == "assign", actor=a)
    if action == "grant":
        require(owned)
        directory = access.people(db, a, enabled)
        allowed = set(d["rights"])
        regional = d.get("regional") is True
        require(allowed <= RIGHTS and (not regional or allowed <= {"aggregate", "review", "export"}))
        for i in set(d["people"]):
            require(
                i != a["id"]
                and (
                    not allowed
                    or i in directory
                    and (not regional or directory[i]["role"] in ("Manager", "Admin"))
                )
            )
            db.execute(text("delete from public.fa_grants where form_id=:f and user_id=:i"), dict(f=fid, i=i))
            if allowed:
                db.execute(
                    text("insert into public.fa_grants values(:f,:i,:r,:regional)"),
                    dict(f=fid, i=i, r=sorted(allowed), regional=regional),
                )
        return {"ok": True}
    if action in ("link", "revoke", "qr"):
        require(owned)
        if action == "revoke":
            db.execute(
                text("update public.fa_links set active=false where id=:id and form_id=:f"),
                dict(id=d["id"], f=fid),
            )
            return {"ok": True}
        require(f["status"] == "published", "Publish or reopen the form first.", 409)
        if action == "qr":
            require(collection.link_for(db, d["token"])["form_id"] == fid)
            return collection.qr(req.app.state.origin + "/#collect=" + d["token"])
        if d.get("audience") == "anyone":
            external = db.scalar(text("select external from public.fa_settings for share"))
        return collection.issue_link(db, f, d, external, req.app.state.origin)
    if action == "template":
        require(owned)
        approved = d.get("approved") is True
        require(not approved or a["role"] == "Admin" and enabled["Admin controls"])
        db.execute(
            text("update public.fa_forms set template=:t, approved=:a where id=:i"),
            dict(i=fid, t=d["template"] is True, a=approved),
        )
        return {"ok": True}
    if action == "state":
        require(owned)
        choices = {
            "archived": ["restore"],
            "closed": ["archive", "reopen"],
            "published": ["archive", "close"],
            "draft": ["archive"],
        }
        require(d["state"] in choices[f["status"]])
        status = {
            "archive": "archived",
            "reopen": "published",
            "close": "closed",
            "restore": "closed" if f["version"] else "draft",
        }[d["state"]]
        db.execute(
            text("update public.fa_forms set status=:s,updated_at=now(),revision=revision+1 where id=:i"),
            dict(i=fid, s=status),
        )
        return {"ok": True}
    require("edit" in rights)
    if action == "history":
        return collection.version(db, fid, int(d["version"]))
    if action == "preview":
        from src.forms_reports import preview_report, _details, _questions

        validate(d["doc"])
        result = evaluate(d["doc"], d["data"], not d.get("export"))
        if d.get("export") in ("pdf", "xlsx"):
            return preview_report(d["doc"], result, d["export"])
        return dict(result, fields=list(_details(_questions(d["doc"]), result)))
    if (
        action == "draft"
        and d.get("requestId")
        and f["revision"] == d["revision"] + 1
        and f["last_save"] == d["requestId"]
        and f["draft"] == d["doc"]
    ):
        return dict(revision=f["revision"])
    require(
        f["status"] != "archived" and f["revision"] == d["revision"],
        "This form changed elsewhere. Reopen before editing.",
        409,
    )
    if action == "draft":
        db.execute(
            text("""update public.fa_forms set revision=revision+1,dirty=true,last_save=:save,draft=cast(:d as jsonb),
            updated_at=now() where id=:i"""),
            dict(i=fid, d=json.dumps(d["doc"]), save=_string(d.get("requestId", ""), 100)),
        )
    elif action == "publish":
        require(owned)
        validate(f["draft"])
        require(f["dirty"], "This version is already published.", 409)
        db.execute(
            text("""insert into public.fa_versions(form_id,version,doc,author,summary)
            select id,version+1,draft,:name,:summary from public.fa_forms where id=:f"""),
            dict(f=fid, name=a["name"], summary=_string(d.get("summary", ""), 500)),
        )
        db.execute(
            text("""update public.fa_forms set revision=revision+1,version=version+1,dirty=false,
             status='published',updated_at=now() where id=:i"""),
            dict(i=fid),
        )
    else:
        raise ApiError(404, "Choose an available action.")
    return dict(revision=f["revision"] + 1)


def transaction(req, action, data, file):
    try:
        with req.app.state.engine.begin() as db:
            if action == "results":
                db.execute(text("set transaction isolation level repeatable read"))
            result = dispatch(req, db, data, action, file)
            return result if isinstance(result, Response) else safe_json(result)
    except IntegrityError:
        raise ApiError(409, "That record already exists or changed. Check your selection.") from None
    except ValueError as e:
        if action in ("submit", "save", "publish", "preview", "grade") and not str(e).startswith(
            ("invalid literal", "could not convert")
        ):
            raise ApiError(422, str(e)[:250]) from None
        raise ApiError(422, "Check the field values and try again.") from None
    except (TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
        raise ApiError(422, "Check the form settings and required values.") from None


async def endpoint(req):
    action = req.path_params.get("action")
    file = None
    if req.method == "POST":
        require_origin(req)
        if action in ("file", "portal-file"):
            raise ApiError(404, "File unavailable.")
        if action == "upload":
            limit_auth_attempts(
                req.app.state, "collect-upload", req.client.host if req.client else "", 60, 3000
            )
            try:
                data = json.loads(unquote(req.headers.get("x-form-data", "{}")))
            except (ValueError, RecursionError):
                raise ApiError(422, "Check file metadata.") from None
            require(isinstance(data, dict), "Check file metadata.", 422)
            file = bytearray()
            async for chunk in req.stream():
                require(len(file) + len(chunk) <= 5 * 1024**2, "Choose a file up to 5 MB.", 413)
                file.extend(chunk)
            file = bytes(file)
        else:
            data = await json_payload(
                req, limit=4 * 1024**2 if action in ("draft", "create", "preview") else 1024**2
            )
        if (action in ("start", "submit", "save") and data.get("token")) or action == "portal":
            cap = {"submit": 20, "portal": 20, "start": 40}.get(action, 180)
            limit_auth_attempts(
                req.app.state, "collect-" + action, req.client.host if req.client else "", cap, cap * 50
            )
    else:
        action = "portal-file" if req.url.path.startswith("/api/forms/portal-file/") else "file"
        if action == "portal-file":
            req.scope["headers"].append((b"x-forms-portal", b"1"))
        data = {}
    return await run_in_threadpool(transaction, req, action, data, file)


routes = [
    Route("/api/forms/{action}", endpoint, methods=["POST"]),
    Route("/api/forms/file/{identifier}", endpoint),
    Route("/api/forms/portal-file/{identifier}", endpoint),
]
