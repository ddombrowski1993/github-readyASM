"""Deliberate handoff from a submitted store inspection to its own workspace."""

from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.requests import Request

from src import hybrid_modules as modules, react_followups
from src.forms_access import one, require
from src.react_api import ApiError, confirm_connection_access
from src.react_turnover import _schema, _string


def followup(req, db, actor, enabled, fid, areas, data):
    """Caller checked individual review access. Recheck operational access independently.

    The response lock serializes retries. An undone Follow-Up no longer exists and
    may be replaced deliberately. No respondent details or answers cross over.
    """
    require(actor["id"] > 0 and enabled[modules.FOLLOW] and enabled["Stores"])
    creating = data.get("create") is True
    row = one(
        db,
        """
        select r.id, r.revision, a.area_id, a.store, u.account_slug,
               a.info->>'asm' as area_name
          from public.fa_responses r
          join public.fa_versions v on v.form_id=r.form_id and v.version=r.version
          join public.fa_assignments a on a.id=r.assignment_id and a.form_id=r.form_id
          join public.app_users u on u.id=a.area_id and u.active=1
         where r.form_id=:form and r.id=:id and r.status='submitted' and not r.superseded
           and v.doc->>'category'='Inspection' and a.store<>''
    """
        + (" for update of r" if creating else ""),
        form=fid,
        id=data["id"],
    )
    area = row["area_id"]
    require(areas is None or area in areas)
    # The workspace is derived from the responsibility. Never use a client-supplied slug.
    scope = dict(
        req.scope,
        path_params={"workspace": str(area), "register": "followups"},
        path=f"/api/workspaces/{area}/operations/followups/form",
    )
    who = confirm_connection_access(
        Request(scope), db, dict(id=actor["id"], account_role=actor["role"]), row["account_slug"]
    )
    schema = _schema(row)
    table = db.scalar(text("select to_regclass(:table)"), dict(table=schema + ".followups"))
    require(table, "Follow-Ups is unavailable for this workspace.", 404)
    result = dict(store=row["store"], area=row["area_name"], revision=row["revision"])
    previous = (
        db.execute(
            text(f"""
        select t.id, t.status, t.issue_title
        from public.fa_followups l join "{schema}".followups t on t.id=l.followup_id
        where l.response_id=:id and l.area_id=:area
    """),
            dict(id=row["id"], area=area),
        )
        .mappings()
        .first()
    )
    if previous:
        return dict(result, linked=dict(previous))
    matches = db.scalars(
        text(f"""
        select id from "{schema}".stores where active and store_number=:store limit 2 for share
    """),
        dict(store=row["store"]),
    ).all()
    require(len(matches) == 1, "The store association changed. Check the responsible area.", 409)
    if not creating:
        return result
    require(
        data.get("revision") == row["revision"], "The inspection changed. Refresh it before continuing.", 409
    )
    title = _string(data.get("title"), 255)
    require(title, "Enter a follow-up title.", 422)
    payload = dict(
        issue_title=title,
        issue_description=_string(data.get("description", ""), 2000),
        internal_notes="Forms & Assessments · Inspection response " + row["id"],
        category="Store issue",
        followup_type="Store / National Account",
        status="Open",
        date_opened=date.today().isoformat(),
        due_date=data.get("due"),
        store_id=matches[0],
        priority=data.get("priority", "Normal"),
    )
    # The ORM savepoint runs the usual audit and Undo handlers while the link and
    # the Follow-Up share the outer Forms transaction.
    try:
        with Session(bind=db, join_transaction_mode="create_savepoint") as session, session.begin():
            session.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            created = react_followups.save(session, payload, who["email"] or who["username"])
    except ValueError as exc:
        raise ApiError(422, "Check the title, priority and due date.") from exc
    db.execute(
        text("""
        insert into public.fa_followups(response_id,area_id,followup_id)
        values(:response,:area,:created)
        on conflict(response_id) do update set area_id=excluded.area_id,followup_id=excluded.followup_id
    """),
        dict(response=row["id"], area=area, created=created),
    )
    return dict(result, linked=dict(id=created, status="Open", issue_title=title))
