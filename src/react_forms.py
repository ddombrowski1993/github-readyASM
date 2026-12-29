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
from src import forms_catalog as catalog
from src import forms_collect as collection
from src.forms_access import one, rows, require, uid
from src import forms_policy as policy, forms_removal, forms_cleanup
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
                f"""with completed as (select id,store_number,survey_date,completed_at,
               row_number() over(order by completed_at desc,id) recency from "{schema}".turnover_surveys
               where workspace_id=:i and status='completed' and not (notes ? '_deleted'))
               select id::text,store_number,survey_date from completed c
               where recency<=100 or exists(select 1 from public.fa_turnover t where t.area_id=:i and t.survey=c.id)
               order by recency""",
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
        require(member < 0 and (member in directory or d.get("revoke") is True))
        schema = _schema({"account_slug": directory[a["id"]]["slug"]})
        one(
            db,
            f"""select 1 from "{schema}".turnover_surveys where id=cast(:id as uuid)
             and workspace_id=:i and status='completed' and not (notes ? '_deleted') for share""",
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
        id=cast(:s as uuid) and workspace_id=:a and status='completed' and not (notes ? '_deleted')""",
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
    owned = f["owner"] == a["id"]
    grants = (
        []
        if owned
        else rows(db, "select * from public.fa_grants where form_id=:f and user_id=:i", f=f["id"], i=a["id"])
    )
    direct = grants[0]["rights"] if grants else []
    rights = policy.permissions(f, a, direct)
    f["explicit_copy"] = owned or "copy" in direct
    if (
        f["approved_version"]
        and f["allow_copy"]
        and f["official"].get("mode") == "template"
        and catalog.audience_ok(
            f, a, "main", catalog.regions(db, a, enabled) if f["official"].get("scope") == "regional" else []
        )
    ):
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
        locked=f["locked"],
        canRemove=forms_removal.authorized(a, enabled, rights),
        canPurge=catalog.administrator(a, enabled) and "review" in rights,
        canDelegateCopy=f["explicit_copy"],
        regional=areas is not None,
        maps=enabled[modules.MAPS],
        actor=a["id"],
        shared_version=f["shared_version"] if f["owner"] == a["id"] else None,
        approved_version=f["approved_version"],
        nominated=f["nominated"] if f["owner"] == a["id"] else False,
        revision=f["revision"],
        dirty=f["dirty"],
        portal=a["id"] < 0,
    )
    managing = bool(rights & {"share", "manage", "visibility", "publish"}) or info["owned"]
    if managing:
        info.update(
            creator=f["creator_name"],
            shared_version=f["shared_version"],
            sharing=f["sharing"],
            proposal=f["proposal"],
            nominated=f["nominated"],
            official=f["official"],
            allowCopy=f["allow_copy"],
        )
    if rights & (policy.EDIT | {"view", "publish"}):
        info["doc"] = policy.readable(f["draft"], rights)
        info["history"] = rows(
            db,
            """select v.version,author,summary,published_at,
            (select count(*) from public.fa_responses r where r.form_id=v.form_id and r.version=v.version
              and status='submitted' and not r.superseded) as responses from public.fa_versions v where form_id=:f order by version desc""",
            f=fid,
        )
        if areas is not None or not rights.intersection({"aggregate", "review"}):
            for item in info["history"]:
                item.pop("responses")
    elif "copy" in rights and f["version"]:
        if f["explicit_copy"]:
            info["doc"] = collection.version(db, fid, f["version"])
        else:
            # An automatic copy grant is for the approved snapshot only.
            original = collection.version(db, fid, f["approved_version"])
            info["doc"] = public_doc(original)
            if rights == {"copy"}:
                info.update(
                    version=f["approved_version"], title=original["title"], dirty=False, revision=None
                )
    if "assign" in rights or managing:
        info["people"] = audience(access.people(db, a, enabled), enabled)
        if info["owned"]:
            # An owner must know who can change the questionnaire, including
            # cross-area editors, without receiving their employee information.
            info["policyEditors"] = rows(
                db,
                """select id,trim(concat(first_name,' ',last_name)) name
                 from public.app_users where id=any(:ids) and active=1
                 union all select id,name from public.fa_members where id=any(:ids) and active""",
                ids=f["admin_editors"],
            )
        info["grants"] = (
            []
            if not managing
            else rows(db, "select user_id,rights,regional from public.fa_grants where form_id=:f", f=fid)
        )
    if "share" in rights:
        info["links"] = rows(
            db,
            """select l.id,audience,l.version,recipient,expires,active,settings,
            (select count(*) from public.fa_responses r where r.link_id=l.id and status='submitted' and not r.superseded) as completed
            from public.fa_links l where form_id=:f order by created_at desc""",
            f=fid,
        )
        if areas is not None or not rights & {"aggregate", "review"}:
            for link in info["links"]:
                link.pop("completed")
    return info


def audience(directory, enabled):
    return [
        dict(
            {
                k: v
                for k, v in p.items()
                if k not in ("slug", "employee") and (enabled["Employees"] or k not in ("team", "service"))
            },
            hasEmployees=bool(p.get("slug") and enabled["Employees"]),
            hasStores=bool(p.get("slug") and enabled["Stores"]),
        )
        for p in directory.values()
    ]


def library(db, a, enabled, d, external):
    i = a["id"]
    memberships = catalog.regions(db, a, enabled)
    items = rows(
        db,
        """select f.id, f.owner=:i owned,f.status,f.template,f.approved,f.version,f.dirty,
        f.locked,f.admin_editors,f.rules,f.allow_copy,f.official, g.user_id is not null direct, f.approved_version,
        case when f.owner=:i then f.shared_version end shared_version,
        (f.owner=:i and f.nominated) nominated,
        f.draft->>'title' draft_title, f.draft->>'category' draft_category,
        v.doc->>'title' title,v.doc->>'category' category,
        release.doc->>'title' official_title,release.doc->>'category' official_category,
        release.published_at, f.updated_at,g.rights,g.regional
        from public.fa_forms f left join public.fa_grants g on f.id=g.form_id and g.user_id=:i
        left join public.fa_versions v on f.id=v.form_id and v.version=f.version
        left join public.fa_versions release on release.form_id=f.id and release.version=f.approved_version
        where f.owner=:i or g.user_id is not null or f.admin_editors @> array[cast(:i as integer)]
           or exists(select 1 from jsonb_each(f.rules) x where x.key<>'approve' and
                     x.value @> jsonb_build_array(cast(:i as integer)))
           or (:creator and f.approved_version is not null and f.status='published' and f.allow_copy
              and f.official->>'mode'='template' and (f.official->>'scope'='organization'
              or cast(f.official->>'region' as integer)=any(cast(:regions as integer[]))))
        order by f.updated_at desc""",
        i=i,
        creator=a["creator"],
        regions=memberships,
    )
    if a["role"] not in ("Admin", "Manager") or not enabled[modules.MANAGER]:
        items = [item for item in items if not item["regional"]]
    visible = []
    for item in items:
        explicit = item["rights"] or []
        rights = policy.permissions(item, a, explicit)
        item["direct"] = bool(rights)
        if (
            a["creator"]
            and item["approved_version"]
            and item["allow_copy"]
            and item["status"] == "published"
            and item["official"].get("mode") == "template"
            and catalog.audience_ok(item, a, "main", memberships)
        ):
            rights.add("copy")
        for field in ("rules", "admin_editors", "official"):
            item.pop(field)
        if not rights:
            continue
        draft_title, draft_category = item.pop("draft_title"), item.pop("draft_category")
        title, category, published = (
            item.pop("official_title"),
            item.pop("official_category"),
            item.pop("published_at"),
        )
        if rights & (policy.EDIT | {"view", "publish"}) or item["owned"]:
            item.update(title=draft_title, category=draft_category)
        elif rights == {"copy"} and "copy" not in explicit:
            item.update(
                version=item["approved_version"],
                title=title,
                category=category,
                updated_at=published,
                dirty=False,
            )
        item["rights"] = sorted(rights)
        visible.append(item)
    # Fetch counts once for authorized forms. The partial review index avoids
    # loading large answer documents just to render the landing page.
    items = visible
    for field, capabilities, extra in (
        ("responses", {"review", "aggregate"}, ""),
        ("flagged", {"review"}, "and (data->'flags'!='[]'::jsonb or data->'score'->'pending'!='[]'::jsonb)"),
    ):
        ids = [
            item["id"] for item in items if not item["regional"] and capabilities.intersection(item["rights"])
        ]
        totals = {}
        if ids:
            totals = dict(
                db.execute(
                    text(f"""select form_id,count(*) from public.fa_responses
                where status='submitted' and not superseded and form_id=any(:ids) {extra} group by form_id"""),
                    dict(ids=ids),
                ).all()
            )
        allowed = set(ids)
        for item in items:
            item[field] = totals.get(item["id"], 0) if item["id"] in allowed else None
    skip = max(int(d.get("page", 1)) - 1, 0) * 25
    jobs = rows(
        db,
        """select j.id,j.store,j.period,j.due,j.status,j.form_id,v.doc->>'title' title,
        j.starts,j.closes, count(*) over() as total,
        coalesce((v.doc->>'maxAttempts')::int,0) > (select count(*) from public.fa_responses r
            where r.assignment_id=j.id and ((r.status='submitted' and not r.superseded) or (r.status='draft' and r.superseded))) can_retry,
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
        """select r.id,r.form_id,r.assignment_id,v.doc->>'title' title,r.updated_at,r.version,
          case when left(participant,1)='c' then case when f.approved_version is not null and
             (f.approved_version=r.version or f.shared_version is null) and
             f.official->>'mode'='live' then 'main' else 'shared' end end listing,
          case when left(participant,1)='c' then jsonb_build_object('owner',f.owner,'status',f.status,
              'approved_version',f.approved_version,'shared_version',f.shared_version,'official',f.official,'sharing',f.sharing) end audience
        from public.fa_responses r join public.fa_versions v using(form_id,version)
        join public.fa_forms f on f.id=r.form_id where r.user_id=:i and r.status='draft' and not r.superseded and r.link_id is null
        and f.status='published' order by r.updated_at desc limit 100""",
        i=i,
    )
    resumed = []
    for draft in drafts:
        channel = draft.pop("audience")
        folder = draft["listing"]
        if channel and (
            not catalog.audience_ok(channel, a, folder, memberships)
            or channel["sharing" if folder == "shared" else "official"].get("mode") != "live"
        ):
            continue
        resumed.append(draft)
    drafts = resumed
    return dict(
        items=items,
        jobs=jobs,
        drafts=drafts,
        user=a,
        external=external,
        reviewer=catalog.administrator(a, enabled) or catalog.manager(a, enabled),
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
            where r.user_id=:i and r.assignment_id=:j and r.status='submitted' and not r.superseded order by attempt desc limit 1""",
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
                select 1 from public.fa_responses r where r.form_id=f.id and r.status='submitted' and not r.superseded
                and (r.data->'flags'!='[]'::jsonb or r.data->'score'->'pending'!='[]'::jsonb))) review
            from jobs""",
            i=a["id"],
        )
    if action == "catalog":
        return catalog.browse(db, a, enabled, d)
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
            text(
                "insert into public.fa_forms(id,owner,creator_id,creator_name,draft) values(:id,:i,:i,:name,cast(:d as jsonb))"
            ),
            dict(id=fid, i=a["id"], name=a["name"], d=json.dumps(d["doc"])),
        )
        return dict(id=fid)
    if action in ("file", "portal-file"):
        info = one(
            db,
            """select r.user_id,r.form_id,r.status,j.area_id,t.name,t.mime,t.id from public.fa_files t
            join public.fa_responses r on r.id=t.response_id left join public.fa_assignments j on j.id=r.assignment_id
            where t.id=:id and t.attached and not r.superseded""",
            id=req.path_params["identifier"],
        )
        d["form"] = info["form_id"]
    lock = (
        "for update"
        if action
        in (
            "draft",
            "publish",
            "state",
            "assign",
            "transfer",
            "grant",
            "link",
            "revoke",
            "template",
            "listing",
            "edit-policy",
            "ownership",
            "purge-form",
            "purge-response",
            "delete-response",
            "restore-response",
        )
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
    if action in ("policy", "edit-policy", "ownership"):
        return policy.policy(db, f, a, enabled, d, action)
    if action in ("catalog-copy", "reuse", "favorite"):
        result = catalog.item(db, f, a, enabled, d, action)
        if action != "reuse":
            return result
        doc = result["doc"]
        doc["title"] = doc["title"][:243] + " · Copy"
        copy_id = uid()
        db.execute(
            text(
                "insert into public.fa_forms(id,owner,creator_id,creator_name,draft) values(:id,:i,:i,:name,cast(:doc as jsonb))"
            ),
            dict(id=copy_id, i=a["id"], name=a["name"], doc=json.dumps(doc)),
        )
        catalog.event(db, f, a, "reuse", d["version"])
        return dict(id=copy_id)
    rights, areas = scope(db, a, enabled, f) if a else (set(), None)
    if action == "listing":
        return catalog.change(db, f, a, enabled, d, rights)
    if action in ("start", "save", "submit", "upload"):
        if d.get("listing"):
            require(a and not link and not d.get("assignment"))
            section = d["listing"]
            # Promotion keeps the same participation channel for an eligible respondent.
            if (
                section == "shared"
                and f["shared_version"] != d.get("version")
                and (
                    f["approved_version"] == d.get("version")
                    or (d.get("id") and not f["shared_version"] and f["approved_version"])
                )
            ):
                section = "main"
            item = catalog.listing(db, f, a, enabled, d, section, collect=True)
            require(item["mode"] == "live")
            f = dict(f, version=d["version"], catalog_live=True)
            rights.add("respond")
        result = collection.collect(db, f, a, rights, d, action, link, file)
        if action == "submit" and f.get("catalog_live"):
            db.execute(
                text("""insert into public.fa_catalog_events(form_id,version,actor,operation)
                 values(:f,:v,:i,'adopt') on conflict do nothing"""),
                dict(f=fid, v=f["version"], i=a["id"]),
            )
        return result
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
        if not rights & (policy.EDIT | {"publish", "view"}) and f["version"]:
            f["title"] = collection.version(db, fid, f["version"])["title"]
        return details(db, f, a, enabled, rights, areas, d)
    if action in ("purge-preview", "purge-form"):
        return forms_cleanup.archive(db, f, a, enabled, rights, areas, action, d)
    if action in ("deleted", "delete-response", "restore-response", "purge-response"):
        return forms_removal.manage(db, f, a, enabled, rights, areas, action, d)
    if action == "followup":
        from src.forms_followup import followup

        require("review" in rights)
        return followup(req, db, a, enabled, fid, areas, d)
    if action in ("results", "grade"):
        require("review" in rights or "aggregate" in rights)
        if action == "results":
            from src.forms_reports import report

            require(not d.get("export") or "export" in rights)
            require(not d.get("map") or enabled[modules.MAPS])
            return report(db, fid, d, "review" in rights, areas)
        require("review" in rights)
        r = one(
            db,
            """select * from public.fa_responses where form_id=:f and id=:id
              and status='submitted' and not superseded for update""",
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
        return catalog.grant(db, f, a, enabled, d, rights, areas)
    if action in ("link", "revoke", "qr"):
        require("share" in rights)
        if action != "qr":
            catalog.event(db, f, a, action, f["version"] or None)
        if action == "revoke":
            db.execute(
                text("update public.fa_links set active=false where id=:id and form_id=:f"),
                dict(id=d["id"], f=fid),
            )
            return {"ok": True}
        require(f["status"] == "published", "Publish or reopen the form first.", 409)
        if action == "qr":
            issued = collection.link_for(db, d["token"])
            require(issued["form_id"] == fid)
            return collection.qr(req.app.state.origin, d["token"], issued)
        if d.get("audience") == "anyone":
            external = db.scalar(text("select external from public.fa_settings for share"))
        return collection.issue_link(db, f, d, external, req.app.state.origin)
    if action == "template":
        require(owned and "share" in rights)
        # Personal template status has no effect on publication or discovery.
        # Support existing admin clients that explicitly approve their own form.
        if "approved" in d:
            require(catalog.administrator(a, enabled) and not f["locked"] and not f["nominated"])
            approve = d["approved"] is True
            require(
                not approve or (f["status"] == "published" and d["template"] is True),
                "Publish the template first.",
                409,
            )
            v = f["version"] if approve else None
            db.execute(
                text("""update public.fa_forms set approved=:approve, approved_version=:v,
                official=cast(:official as jsonb) where id=:id"""),
                dict(
                    id=fid,
                    approve=approve,
                    v=v,
                    official=json.dumps(dict(mode="template", scope="organization") if approve else {}),
                ),
            )
            catalog.event(db, f, a, "approve" if approve else "withdraw", f["version"] or None)
        db.execute(
            text("update public.fa_forms set template=:t where id=:i"), dict(t=d["template"] is True, i=fid)
        )
        return {"ok": True}
    if action == "state":
        require(("retire" if d["state"] in ("archive", "restore") else "share") in rights)
        catalog.event(db, f, a, d["state"], f["version"] or None)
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
    if action == "publish":
        require("publish" in rights)
    elif action == "draft":
        d["doc"] = policy.check_draft(f["draft"], d["doc"], rights)
    else:
        require(rights & (policy.EDIT | {"view", "publish"}))
    if action == "history":
        return policy.readable(collection.version(db, fid, int(d["version"])), rights)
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
        validate(f["draft"])
        require(f["dirty"], "This version is already published.", 409)
        db.execute(
            text("""insert into public.fa_versions(form_id,version,doc,author,summary)
            select id,version+1,draft,:name,:summary from public.fa_forms where id=:f"""),
            dict(f=fid, name=a["name"], summary=_string(d.get("summary", ""), 500)),
        )
        db.execute(
            text("""update public.fa_forms set revision=revision+1,version=version+1,dirty=false,
             status=case when status='closed' and not :reopen then status else 'published' end,updated_at=now() where id=:i"""),
            dict(i=fid, reopen="share" in rights),
        )
        catalog.event(db, f, a, "publish", f["version"] + 1)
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
