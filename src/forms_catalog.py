"""Version-pinned internal discovery. Listing a questionnaire never grants response access."""

import json

from sqlalchemy import text

from src import forms_access as access
from src import hybrid_modules as modules
from src.forms_access import one, rows, require
from src.forms_engine import public_doc
from src.react_turnover import _string, _schema


def administrator(actor, enabled):
    return actor["role"] == "Admin" and enabled["Admin controls"]


def managed_owners(db, actor, enabled):
    if actor["role"] != "Manager" or not enabled[modules.MANAGER]:
        return set()
    # Exclude the manager's own work and the upward sharing chain.
    return {
        i
        for i, p in access.people(db, actor, enabled).items()
        if (p.get("slug") or p.get("creator")) and i != actor["id"]
    }


def event(db, form, actor, operation, version, **details):
    ident = db.scalar(
        text("""insert into public.fa_catalog_events(form_id,version,actor,operation,details)
          values(:f,:v,:u,:op,cast(:details as jsonb)) returning id"""),
        dict(f=form["id"], v=version, u=actor["id"], op=operation, details=json.dumps(details)),
    )

    # Use the actor's workspace audit trail where installed. Do not put
    # questionnaire content, sharing recipients or response data in its feed.
    if actor["id"] > 0 and operation in (
        "grant",
        "edit-policy",
        "ownership",
        "approve",
        "changes",
        "decline",
        "demote",
        "share",
        "unshare",
        "nominate",
        "cancel",
        "publish",
        "archive",
        "restore",
        "link",
        "revoke",
        "delete-response",
        "purge-response",
        "restore-response",
    ):
        slug = db.scalar(text("select account_slug from public.app_users where id=:i"), dict(i=actor["id"]))
        if slug:
            schema = _schema({"account_slug": slug})
            if db.scalar(text("select to_regclass(:table)"), dict(table=f'"{schema}".audit_log')):
                db.execute(
                    text(f"""insert into "{schema}".audit_log
                    (action_type,table_name,record_id,description,created_at)
                    values(:action,'fa_catalog_events',:event,:description,timezone('UTC',now()))"""),
                    dict(
                        action="Forms " + operation,
                        event=ident,
                        description=f"Forms governance event {ident}.",
                    ),
                )


def manager(actor, enabled):
    return actor["role"] == "Manager" and enabled[modules.MANAGER]


def regions(db, actor, enabled):
    """Resolve current reporting membership again on every regional request."""
    if not enabled[modules.MANAGER]:
        return []
    return list(
        db.scalars(
            text("""with recursive line(id,manager_user_id,account_role,active) as (
        select id,manager_user_id,account_role,active from public.app_users where id=:area
        union select u.id,u.manager_user_id,u.account_role,u.active from public.app_users u
        join line l on u.id=l.manager_user_id)
        select id from line where account_role='Manager' and active=1"""),
            dict(area=actor.get("area_id", actor["id"])),
        )
    )


def audience_ok(form, actor, section, region_ids):
    if not actor["creator"] or form["status"] != "published":
        return False
    if section == "shared":
        s = form["sharing"]
        return bool(
            form["shared_version"]
            and (
                s.get("audience") == "all"
                or actor["id"] in s.get("people", [])
                or actor["id"] == form["owner"]
            )
        )
    s = form["official"]
    return bool(
        section == "main"
        and form["approved_version"]
        and (
            s.get("scope") == "organization" or s.get("scope") == "regional" and s.get("region") in region_ids
        )
    )


def can_review(db, form, actor, enabled):
    p = form["proposal"]
    i = actor["id"]
    if not form["nominated"] or i in (form["owner"], form["creator_id"], p.get("by")):
        return False
    if administrator(actor, enabled):
        return True
    if not manager(actor, enabled):
        return False
    if p.get("scope") == "organization":
        return i in form["rules"].get("approve", [])
    return p.get("region") == i and form["owner"] in managed_owners(db, actor, enabled)


def browse(db, actor, enabled, request):
    """Folder membership is evaluated before pagination. Never join responses to discovery."""
    section = request.get("section", "shared")
    admin = administrator(actor, enabled)
    reviewer = admin or manager(actor, enabled)
    require(actor["creator"] and section in ("shared", "main", "policies", "pending"))
    require(section != "policies" or admin)
    require(section != "pending" or reviewer)
    i = actor["id"]
    page = max(1, min(100000, int(request.get("page", 1))))
    search = _string(request.get("search", ""), 120)
    category = _string(request.get("category", ""), 100)
    sort = request.get("sort", "recent")
    settings = {"shared": "sharing", "main": "official", "pending": "proposal", "policies": "official"}[
        section
    ]
    version = {
        "shared": "f.shared_version",
        "main": "f.approved_version",
        "pending": "cast(f.proposal->>'version' as integer)",
        "policies": """coalesce(f.approved_version,f.shared_version,case when f.nominated then cast(f.proposal->>'version' as integer) end,
             (select e.version from public.fa_catalog_events e where e.form_id=f.id
              and e.operation in ('ownership','edit-policy') order by e.id desc limit 1))""",
    }[section]
    where = {
        "shared": """f.status='published' and f.shared_version is not null and
           (f.owner=:i or f.sharing->>'audience'='all' or f.sharing->'people' @> jsonb_build_array(cast(:i as integer)))""",
        "main": """f.status='published' and f.approved_version is not null and
           (f.official->>'scope'='organization' or (f.official->>'scope'='regional' and
              cast(f.official->>'region' as integer)=any(cast(:regions as integer[]))))""",
        "policies": """(f.locked or cardinality(f.admin_editors)>0 or f.rules!='{}' or f.policy_revision>0)""",
        "pending": """f.status='published' and f.nominated and :i<>f.owner and :i<>f.creator_id
             and :i<>cast(f.proposal->>'by' as integer) and (:admin
             or (f.proposal->>'scope'='regional' and cast(f.proposal->>'region' as integer)=:i
                 and f.owner=any(cast(:managed as integer[])))
             or (f.proposal->>'scope'='organization' and f.rules->'approve' @> jsonb_build_array(cast(:i as integer))))""",
    }[section]
    order = {
        "popular": "uses desc,updated desc",
        "recent": "added desc",
        "updated": "updated desc",
        "favorites": "saved_at desc",
    }.get(sort, "added desc")
    if sort == "favorites":
        where += " and fav.actor is not null"
    # Settings, audience IDs and proposal text stay off ordinary catalog cards.
    result = rows(
        db,
        f"""with cards as (
        select f.id,f.owner=:i owned, v.version,coalesce(f.creator_name,v.author) author,
        v.doc->>'title' title,v.doc->>'description' description,
        coalesce(f.{settings}->>'category',v.doc->>'category','Other') category,v.published_at,
        coalesce(cast(f.{settings}->>'added' as timestamptz),v.published_at) added,
        coalesce(cast(f.{settings}->>'updated' as timestamptz),v.published_at) updated,
        f.locked, f.nominated, f.allow_copy and (f.{settings}->>'mode'='template' or f.locked) as "allowCopy",
        coalesce(f.{settings}->>'mode','template') mode,coalesce(f.{settings}->>'scope','organization') scope,
        case when :pending then f.proposal end proposal,
        case when f.approved_version=v.version then 'approved'
             when cast(f.proposal->>'version' as integer)=v.version then f.proposal->>'status' else 'none' end approval,
        :pending as "canApprove",fav.actor is not null favorite,fav.saved_at,
        usage.uses,usage.copies,usage.last_use
        from public.fa_forms f join public.fa_versions v on v.form_id=f.id and v.version={version}
        left join public.fa_favorites fav on fav.form_id=f.id and fav.actor=:i
        left join lateral (select count(distinct actor) uses,count(*) filter(where operation='reuse') copies,
        max(happened_at) last_use from public.fa_catalog_events e where e.form_id=f.id
        and e.operation in ('reuse','adopt') and e.actor is distinct from f.creator_id) usage on true
        where {where})
        select *,count(*) over() total from cards where (:category='' or category=:category)
          and strpos(lower(concat_ws(' ',title,description,author)),lower(:q))>0
        order by {order},id limit 24 offset :skip""",
        i=i,
        pending=section == "pending",
        admin=admin,
        managed=sorted(managed_owners(db, actor, enabled)) if section == "pending" else [],
        regions=regions(db, actor, enabled) if section == "main" else [],
        q=search,
        category=category,
        skip=(page - 1) * 24,
    )
    return dict(items=result, total=result[0]["total"] if result else 0, pageSize=24, reviewer=reviewer)


def listing(db, form, actor, enabled, request, section, *, collect=False):
    v = request.get("version")
    require(section in ("main", "shared"))
    s = form["sharing"] if section == "shared" else form["official"]
    allowed = audience_ok(
        form, actor, section, regions(db, actor, enabled) if s.get("scope") == "regional" else []
    )
    require(allowed and type(v) is int, "This listing is unavailable. Refresh the library.")
    current = form["shared_version" if section == "shared" else "approved_version"]
    if v != current:
        # An active reader may finish their existing version only. The original
        # channel, identity, status and retry receipt are checked again in collect.
        require(
            collect
            and request.get("id")
            and db.scalar(
                text("""select exists(
            select 1 from public.fa_responses where form_id=:f and user_id=:u
             and participant=:p and id=:id and version=:v and not superseded
             and link_id is null and assignment_id is null)"""),
                dict(f=form["id"], u=actor["id"], id=request["id"], p=f"c{v}:u{actor['id']}", v=v),
            ),
            "This listing changed. Refresh the library.",
        )
    return s


def item(db, form, actor, enabled, request, action):
    section = request.get("section", "shared")
    v = request.get("version")
    result = {}
    if section == "pending":
        require(
            action == "catalog-copy"
            and can_review(db, form, actor, enabled)
            and form["status"] == "published"
        )
        require(v == form["proposal"]["version"] and type(v) is int, "This request changed.", 409)
        result.update(
            proposal=form["proposal"],
            permissions=rows(
                db,
                """select permission as "right",regional,count(*) as count
            from public.fa_grants g cross join lateral unnest(g.rights) as permission
            where g.form_id=:f group by permission,regional""",
                f=form["id"],
            ),
        )
    else:
        s = listing(db, form, actor, enabled, request, section)
        if action == "favorite":
            require(type(request.get("favorite")) is bool)
            db.execute(
                text(
                    "insert into public.fa_favorites(actor,form_id) values(:i,:f) on conflict do nothing"
                    if request["favorite"]
                    else "delete from public.fa_favorites where actor=:i and form_id=:f"
                ),
                dict(i=actor["id"], f=form["id"]),
            )
            return dict(ok=True)
        if action == "reuse":
            require(form["allow_copy"] and (s["mode"] == "template" or form["locked"]))
    doc = one(db, "select doc from public.fa_versions where form_id=:f and version=:v", f=form["id"], v=v)[
        "doc"
    ]
    return dict(result, doc=public_doc(doc))


def region_allowed(db, form, actor, enabled, region):
    require(enabled[modules.MANAGER] and type(region) is int)
    owner = one(
        db,
        """select id,id area_id from public.app_users where id=:i union all
             select id,area_id from public.fa_members where id=:i""",
        i=form["owner"],
    )
    require(
        region in regions(db, owner, enabled)
        and (administrator(actor, enabled) or region in regions(db, actor, enabled)),
        "Select a manager in the owner's reporting line.",
    )


def change(db, form, actor, enabled, d, rights):
    from datetime import datetime, timezone

    op = d.get("operation")
    v = d.get("version")
    require(type(v) is int and v > 0, "Select a published version.", 422)
    admin = administrator(actor, enabled)
    require(actor["creator"])
    s, p, o = form["sharing"], form["proposal"], form["official"]
    shared, approved = form["shared_version"], form["approved_version"]
    if op in ("approve", "changes", "decline"):
        require(can_review(db, form, actor, enabled))
    elif op == "demote":
        require(admin)
    else:
        require("share" in rights or admin and op == "unshare")
    if op not in ("demote", "cancel", "unshare"):
        require(form["status"] == "published", "Publish or reopen the form first.", 409)
    now = datetime.now(timezone.utc).isoformat()
    require(
        op in ("share", "nominate", "unshare", "demote", "cancel", "approve", "changes", "decline"),
        "Choose a library action.",
        422,
    )
    if op in ("share", "nominate"):
        require(v == form["version"], "Refresh and select the current published version.", 409)
        data = d.get("sharing" if op == "share" else "proposal", {})
        category = _string(data.get("category", "Other"), 100) or "Other"
        mode = data.get("mode")
        require(mode in ("template", "live"), "Choose a template or a live form.", 422)
        if op == "share":
            ids = data.get("people", [])
            audience = data.get("audience")
            require(audience in ("all", "selected"), "Choose your audience.", 422)
            if audience == "selected":
                require(
                    isinstance(ids, list) and ids and all(type(i) is int for i in ids),
                    "Select people first.",
                    422,
                )
                allowed = access.people(db, actor, enabled)
                require(all(i in allowed and (i > 0 or allowed[i].get("creator")) for i in ids))
            s = dict(
                mode=mode,
                audience=audience,
                people=sorted(set(ids)) if audience == "selected" else [],
                category=category,
                added=s.get("added", now),
                updated=now,
            )
            shared = v
        else:
            require(not form["nominated"], "Cancel or finish the pending review first.", 409)
            scope = data.get("scope")
            require(scope in ("regional", "organization"), "Choose an approval scope.", 422)
            region = data.get("region") if scope == "regional" else None
            if region is not None or scope == "regional":
                region_allowed(db, form, actor, enabled, region)
            fields = {
                key: _string(data.get(key, ""), 1200)
                for key in ("purpose", "audience", "benefit", "visibility")
            }
            require(all(fields.values()), "Complete the proposal before submitting.", 422)
            p = dict(
                **fields,
                request=access.uid(),
                by=actor["id"],
                version=v,
                status="pending",
                category=category,
                mode=mode,
                scope=scope,
                region=region,
                added=now,
                updated=now,
            )
    elif op == "unshare":
        require(v == shared, "The shared version changed.", 409)
        s, shared = {}, None
    elif op == "demote":
        require(
            v == approved and not form["nominated"],
            "Resolve pending reviews and check the official version.",
            409,
        )
        o, approved = {}, None
        p = dict(p, status="retired", version=v, updated=now)
    else:
        require(
            form["nominated"] and p.get("version") == v and p.get("request") == d.get("request"),
            "The request changed. Review it again.",
            409,
        )
        feedback = _string(d.get("feedback", ""), 1200)
        require(op not in ("decline", "changes") or feedback, "Include feedback for the creator.", 422)
        p = dict(
            p,
            status={"approve": "approved", "decline": "declined", "changes": "changes", "cancel": "none"}[op],
            feedback=feedback,
            updated=now,
        )
        if op == "approve":
            if p["scope"] == "regional":
                region_allowed(db, form, actor, enabled, p["region"])
            approved = v
            o = {k: p[k] for k in ("mode", "category", "scope", "region")}
            o.update(added=form["official"].get("added", now), updated=now)
            if shared == v and s["mode"] == p["mode"]:
                shared, s = None, {}
    db.execute(
        text("""update public.fa_forms set shared_version=:s,approved_version=:v,
        approved=:approved,nominated=:pending,sharing=cast(:sharing as jsonb),proposal=cast(:proposal as jsonb),
        official=cast(:official as jsonb) where id=:f"""),
        dict(
            s=shared,
            v=approved,
            approved=approved is not None,
            pending=p.get("status") == "pending",
            f=form["id"],
            sharing=json.dumps(s),
            proposal=json.dumps(p),
            official=json.dumps(o),
        ),
    )
    event(db, form, actor, op, v, settings=s if op in ("share", "unshare") else p)
    return dict(ok=True)


def grant(db, form, actor, enabled, request, rights, areas):
    """Changing one grant cannot confer control of unrelated capabilities."""
    from src import forms_policy as policy

    require(rights & {"manage", "visibility"})
    directory = access.people(db, actor, enabled)
    allowed = set(request["rights"])
    regional = request.get("regional") is True
    results = {"review", "aggregate", "export"}
    require(allowed <= policy.RIGHTS and (not regional or allowed <= results))
    ids = request["people"]
    require(type(ids) is list and 0 < len(ids) <= 5000 and all(type(i) is int for i in ids))
    old = {
        r["user_id"]: r
        for r in rows(
            db, "select * from public.fa_grants where form_id=:f and user_id=any(:ids)", f=form["id"], ids=ids
        )
    }
    for i in set(ids):
        require(i not in (actor["id"], form["owner"]) and (not allowed or i in directory))
        previous = old.get(i, {})
        before = set(previous.get("rights", []))
        changed = allowed ^ before
        if regional != previous.get("regional", False):
            changed |= before | allowed
        if allowed:
            require(not regional or directory[i]["role"] in ("Manager", "Admin"))
            require(i > 0 or directory[i].get("creator") or allowed <= policy.RESPONDENT)
        if changed & results:
            require("visibility" in rights and areas is None)
        if changed - results:
            require("manage" in rights)
        if actor["id"] != form["owner"]:
            require(changed <= rights, "You can delegate only permissions you hold.")
        if "copy" in allowed - before:
            require(form["explicit_copy"], "Library access cannot grant access to grading keys.")
        if form["locked"]:
            require(
                not ((allowed - before) & (policy.CONTROL | {"edit", "copy"})),
                "An administrator controls this locked form.",
            )
        db.execute(
            text("delete from public.fa_grants where form_id=:f and user_id=:i"), dict(f=form["id"], i=i)
        )
        if allowed:
            db.execute(
                text("insert into public.fa_grants values(:f,:i,:r,:regional)"),
                dict(f=form["id"], i=i, r=sorted(allowed), regional=regional),
            )
    event(
        db,
        form,
        actor,
        "grant",
        form["version"] or None,
        people=sorted(set(ids)),
        rights=sorted(allowed),
        regional=regional,
    )
    return dict(ok=True)
