"""Recoverable removal of submissions. The caller locks the form before mutations."""
from sqlalchemy import text

from src import forms_catalog as catalog, forms_cleanup
from src.forms_access import one, rows, require


def authorized(actor, enabled, rights):
    return "review" in rights and (catalog.administrator(actor, enabled) or catalog.manager(actor, enabled))


def manage(db, form, actor, enabled, rights, areas, action, data):
    require(authorized(actor, enabled, rights))
    # Reuse the same exclusion as reports and respondent sessions. Only
    # superseded *submissions* belong here, never expired/replaced drafts.
    scope = "" if areas is None else " and j.area_id=any(:areas)"
    args = dict(f=form["id"], areas=areas)
    source = """from public.fa_responses r left join public.fa_assignments j on j.id=r.assignment_id
                where r.form_id=:f and r.status='submitted'""" + scope
    if action == "deleted":
        offset = data.get("offset", 0)
        require(type(offset) is int and 0 <= offset <= 2147483647)
        return dict(items=rows(db, """select r.id, r.revision, r.respondent, r.submitted_at,
            r.attempt, r.version, j.store """ + source + """ and r.superseded
            order by r.updated_at desc,r.id limit 21 offset :offset""", offset=offset, **args))

    r = one(db, "select r.* " + source + " and r.id=:id for update of r", id=data["id"], **args)
    if action == "purge-response":
        require(catalog.administrator(actor, enabled))
        require(r["superseded"] and r["revision"] == data.get("revision"),
                "Only a deleted submission can be permanently removed. Refresh and try again.", 409)
        forms_cleanup.confirm(data, r["id"])
        catalog.event(db, form, actor, action, r["version"], response=r["id"])
        forms_cleanup.remove_responses(db, form["id"], r["id"])
        return dict(ok=True)
    restoring = action == "restore-response"
    require(r["revision"] == data.get("revision") and r["superseded"] == restoring,
            "This submission changed. Refresh before continuing.", 409)
    if restoring:
        conflict = db.scalar(text("""select exists(select from public.fa_responses
            where form_id=:f and not superseded and participant=:p and attempt=:n
            and assignment_id is not distinct from :j and link_id is not distinct from :l)"""),
            dict(f=form["id"], p=r["participant"], n=r["attempt"], j=r["assignment_id"], l=r["link_id"]))
        require(not conflict, "A replacement attempt already exists. Review it before restoring.", 409)
        if r["link_id"]:
            full = db.scalar(text("""select (settings->>'maximum')::int > 0 and
                (select count(*) from public.fa_responses where link_id=:l
                 and status='submitted' and not superseded) >= (settings->>'maximum')::int
                from public.fa_links where id=:l"""), dict(l=r["link_id"]))
            require(not full, "This invitation has reached its response limit.", 409)

    db.execute(text("""update public.fa_responses set superseded=:removed,revision=revision+1,
                        updated_at=now() where id=:id"""), dict(removed=not restoring, id=r["id"]))
    if r["assignment_id"]:
        db.execute(text("""update public.fa_assignments set status=case when exists(
            select from public.fa_responses where assignment_id=:j and status='submitted'
            and not superseded) then 'completed' else 'open' end where id=:j"""), dict(j=r["assignment_id"]))
    catalog.event(db, form, actor, action, r["version"], response=r["id"])
    return dict(ok=True)
