"""Permanent deletion after recoverable removal. Callers hold the form or survey lock."""
import json
from uuid import uuid4

from sqlalchemy import text

from src.react_api import ApiError


def confirm(data, identifier):
    if data.get("confirm") != "DELETE" or data.get("target") != identifier:
        raise ApiError(409, "Confirm the exact record before deleting it permanently.")


def audit(db, actor, kind, identifier, **counts):
    # A catalog event cannot outlive its form FK. Store only IDs and counts,
    # including for reporting-only administrators without a workspace audit table.
    db.execute(text("""insert into public.app_metadata(metadata_key,metadata_value,updated_at)
        values(:key,:value,timezone('UTC',now()))"""),
        dict(key="forms.purge." + uuid4().hex, value=json.dumps(dict(
            actor=actor, kind=kind, target=identifier, **counts))))


def remove_responses(db, form_id, response_id=None):
    # Delete the association only. Operational Follow-Ups have their own lifecycle.
    where = "form_id=:f" + (" and id=:id" if response_id is not None else "")
    args = dict(f=form_id, id=response_id)
    for table in ("fa_edits", "fa_files", "fa_followups"):
        db.execute(text(f"""delete from public.{table} where response_id in
            (select id from public.fa_responses where {where})"""), args)
    db.execute(text(f"delete from public.fa_responses where {where}"), args)


def archive(db, form, actor, enabled, rights, areas, action, data):
    from src.forms_access import require
    from src.forms_catalog import administrator

    require(administrator(actor, enabled) and areas is None and {"retire", "review"} <= rights)
    require(form["status"] == "archived", "Archive this form first.", 409)
    require(not form["locked"], "Unlock the form before permanent deletion.", 409)
    require(not form["approved_version"] and not form["approved"] and not form["nominated"],
            "Restore the form and retire its official listing or cancel its approval request first.", 409)
    fid = form["id"]
    counts = dict(db.execute(text("""
        select count(*) filter (where status='submitted' and not superseded) as submitted,
               count(*) filter (where status='draft') as drafts,
               count(*) filter (where status='submitted' and superseded) as deleted,
               coalesce(sum(revision),0) as revisions,
               (select count(*) from public.fa_versions where form_id=:f) as versions,
               (select count(*) from public.fa_assignments where form_id=:f) as assignments,
               (select count(*) from public.fa_links where form_id=:f) as links,
               (select count(*) from public.fa_catalog_events where form_id=:f) as events
        from public.fa_responses where form_id=:f
    """), dict(f=fid)).mappings().one())
    counts.update(db.execute(text("""
        select count(*) as files, coalesce(sum(octet_length(t.content)),0) as bytes
        from public.fa_files t join public.fa_responses r on r.id=t.response_id where r.form_id=:f
    """), dict(f=fid)).mappings().one())
    preview = dict(id=fid, owner=form["owner"], revision=form["revision"], policy=form["policy_revision"], **counts)
    if action == "purge-preview":
        return preview
    confirm(data, fid)
    require(data.get("preview") == preview, "The archive changed. Check the deletion summary again.", 409)
    audit(db, actor["id"], "form", fid, **counts)
    remove_responses(db, fid)
    db.execute(text("""delete from public.fa_membership_history where membership in
        (select id from public.fa_membership where form_id=:f)"""), dict(f=fid))
    for table in ("fa_membership", "fa_assignments", "fa_links", "fa_favorites", "fa_grants",
                  "fa_catalog_events", "fa_versions"):
        db.execute(text(f"delete from public.{table} where form_id=:f"), dict(f=fid))
    db.execute(text("delete from public.fa_forms where id=:f"), dict(f=fid))
    return {"ok": True}
