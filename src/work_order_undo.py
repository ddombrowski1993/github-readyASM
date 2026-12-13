"""Rollback a single complete analytics import without discarding its archived data."""
from hashlib import sha256

from sqlalchemy import text

from src.react_territories import TerritoryConflict

LABEL = "Work order import v1"
ARCHIVE = "Archived work order reversal"
TABLE = "pm_work_order_snapshots"
PART = "Work order data part v1"
PART_ROWS = 500


def _parts(session, owner, slug, run, kind):
    table = "pm_work_order_change_events" if kind == "events" else TABLE
    condition = "and upload_run_id=:run" if kind == "events" else ""
    # Keep each aggregate bounded. The manifest contains only immutable part IDs
    # and checksums, so the ordinary undo list never reads the workbook payload.
    chunks = session.execute(text(f"""
        insert into undo_snapshots(action_label, table_names, snapshot_json, created_at)
        select :part, :name, json_agg(item order by (item).id)::text, now() at time zone 'UTC'
        from (select s as item, (row_number() over (order by s.id)-1)/:size as block
              from {table} s where workspace_key=:slug {condition}) source
        group by block order by block
        returning id, md5(snapshot_json)
    """), {"part":PART, "name":f"{owner}/{kind}", "slug":slug, "run":run, "size":PART_ROWS})
    return [[row[0], row[1]] for row in chunks]


def _state(session, slug, run):
    # Hash in the database so review never transfers a whole workbook into Python.
    return session.scalar(text("""
        select md5(concat_ws('|',
          (select string_agg(md5(row_to_json(s)::text), '' order by id)
             from pm_work_order_snapshots s where workspace_key=:slug),
          (select md5(row_to_json(r)::text) from pm_work_order_upload_runs r
             where workspace_key=:slug and id=:run),
          (select string_agg(md5(row_to_json(e)::text), '' order by id)
             from pm_work_order_change_events e where workspace_key=:slug and upload_run_id=:run)))
    """), {"slug": slug, "run": run})


def remember(session, slug, run):
    """Called after flushing the new header but before editing orders or recording events."""
    if session.get_bind().dialect.name != "postgresql" or not session.scalar(text(
            "select to_regclass(format('%I.undo_snapshots',current_schema())) is not null")):
        return None
    point = session.scalar(text("""
        insert into undo_snapshots(action_label, table_names, snapshot_json, created_at)
        select :label, :table, json_build_object('workspace', cast(:slug as text), 'run', cast(:run as integer),
            'prior', count(*))::text, now() at time zone 'UTC'
        from pm_work_order_snapshots s where workspace_key=:slug
        returning id
    """), {"slug":slug, "run":run, "label":LABEL, "table":TABLE})
    return point, _parts(session, point, slug, run, "before")


def seal(session, slug, run, point):
    if point is None:
        return
    import json
    identifier, parts = point
    session.flush()
    session.execute(text("""
        update undo_snapshots set snapshot_json = (snapshot_json::jsonb || cast(:seal as jsonb))::text where id=:point
    """), {"seal":json.dumps({"after":_state(session, slug, run), "parts":parts}), "point":identifier})
    session.info["work_order_undo"] = True


def review(session, point, slug, actor, payload):
    from src.pm_work_order_analytics import lock_work_order_import, latest_upload_run
    from src.models import AuditLog

    if payload is not None:
        lock_work_order_import(session, slug)
        session.execute(text("""lock table pm_work_order_upload_runs, pm_work_order_snapshots,
            pm_work_order_change_events in share row exclusive mode"""))
    meta = session.execute(text("""
        select data->>'workspace' as slug, data->>'after' as state, (data->>'run')::integer as run,
               (data->>'prior')::integer as prior, data->'parts' as parts, md5(snapshot_json) as digest, created_at
        from (select snapshot_json, snapshot_json::jsonb data, created_at from undo_snapshots
              where id=:point and action_label=:label and table_names=:table) p
    """), {"point":point, "label":LABEL, "table":TABLE}).mappings().first()
    latest = latest_upload_run(session, slug)
    if (not meta or not slug or meta.slug != slug or not latest or latest.id != meta.run
            or meta.prior is None or _state(session, slug, meta.run) != meta.state):
        raise TerritoryConflict("The upload or current work orders changed. No records were restored.")
    version = sha256(f"{slug}/{point}/{meta.digest}".encode()).hexdigest()
    params = {"point":point, "slug":slug, "run":meta.run, "archive":ARCHIVE}
    if payload is None:
        return {"available": True, "label": f"Work order upload #{meta.run}", "created":meta.created_at,
                "version":version, "upload":{"prior":meta.prior, "incoming":latest.work_order_count,
                                           "events":latest.changed_count}}
    if payload.get("version") != version or payload.get("confirmation") != "UNDO":
        raise TerritoryConflict("Review and confirm the latest upload again.")
    # The before image is workspace-specific. Refuse damaged or incompatible archives.
    params.update(part=PART, name=f"{point}/before")
    parts = [list(row) for row in session.execute(text("""
        select id, md5(snapshot_json) from undo_snapshots where action_label=:part and table_names=:name order by id
    """), params)]
    if parts != meta.parts:
        raise TerritoryConflict("The upload backup is incomplete. Nothing changed.")
    invalid = session.scalar(text("""
        select exists(select 1 from undo_snapshots u,
          lateral jsonb_array_elements(u.snapshot_json::jsonb) b
          where u.action_label=:part and u.table_names=:name and (b->>'workspace_key' is distinct from :slug or
           (select array_agg(k order by k) from jsonb_object_keys(b) k) is distinct from
           (select array_agg(attname::text order by attname) from pg_attribute
             where attrelid='pm_work_order_snapshots'::regclass and attnum>0 and not attisdropped)))
    """), params)
    if invalid:
        raise TerritoryConflict("Upload backup does not match the current workspace schema.")
    # Keep the reversal archive separate from the active undo stack. Store it atomically
    # before removing the upload from normal analytics and restoring the prior snapshot.
    archived = session.scalar(text("""
        insert into undo_snapshots(action_label,table_names,snapshot_json,created_at)
        select :archive, json_build_object('workspace',r.workspace_key,'run',r.id,
          'filename',r.original_filename,'uploaded',r.uploaded_at,'events',r.changed_count,
          'orders',(select count(*) from pm_work_order_snapshots where workspace_key=:slug))::text,
          json_build_object('run', row_to_json(r))::text, now() at time zone 'UTC'
        from pm_work_order_upload_runs r where id=:run and workspace_key=:slug
        returning id
    """), params)
    if not archived:
        raise TerritoryConflict("The upload could not be archived. Nothing changed.")
    for kind in ("orders", "events"):
        _parts(session, archived, slug, meta.run, kind)
    session.execute(text("delete from pm_work_order_snapshots where workspace_key=:slug"), params)
    count = session.execute(text("""
        insert into pm_work_order_snapshots select s.* from undo_snapshots u,
          lateral jsonb_populate_recordset(null::pm_work_order_snapshots, u.snapshot_json::jsonb) s
          where u.action_label=:part and u.table_names=:name
    """), params).rowcount
    if count != meta.prior:
        raise TerritoryConflict("The prior order count did not match. No changes saved.")
    session.execute(text("delete from undo_snapshots where action_label=:part and table_names=:name"), params)
    session.execute(text("delete from pm_work_order_change_events where upload_run_id=:run and workspace_key=:slug"), params)
    session.execute(text("delete from pm_work_order_upload_runs where id=:run and workspace_key=:slug"), params)
    session.execute(text("delete from undo_snapshots where id=:point"), params)
    session.add(AuditLog(action_type="Workspace undo", table_name="pm_work_order_upload_runs", record_id=meta.run,
                         description=f"{actor['username']} archived and reversed work order import #{meta.run}"))
    return {"message": "Restored the prior work orders and archived the reversed upload."}


def archives(session, slug, page, identifier=None, section=None):
    from src.models import PMWorkOrderSnapshot, PMWorkOrderChangeEvent, PMWorkOrderUploadRun
    from src.react_workflows import WORK_ORDER_EXPORT_SIZE, work_order_workbook

    if not session.scalar(text("select to_regclass(format('%I.undo_snapshots',current_schema())) is not null")):
        return None if identifier else {"rows": [], "total": 0}
    # The small metadata field lets the register page without opening any order arrays.
    scope = """from undo_snapshots where case when action_label=:archive
               then table_names::jsonb->>'workspace'=:slug else false end"""
    params = {"slug":slug, "archive":ARCHIVE}
    if identifier is None:
        total = session.scalar(text("select count(*) " + scope), params)
        rows = session.execute(text("select id, created_at, table_names::jsonb as meta " + scope +
            " order by id desc limit 25 offset :offset"), {**params, "offset":(page-1)*25})
        return {"rows":[{"id":row.id, "archived":row.created_at,
                         **{key:row.meta[key] for key in ("run","filename","uploaded","orders","events")}}
                        for row in rows], "total":total, "size":WORK_ORDER_EXPORT_SIZE}
    model = {"orders":PMWorkOrderSnapshot, "events":PMWorkOrderChangeEvent, "run":PMWorkOrderUploadRun}.get(section)
    if model is None:
        return None
    params.update(id=identifier)
    header = session.scalar(text("select snapshot_json::jsonb->'run' " + scope + " and id=:id"), params)
    if not header or header.get("workspace_key") != slug:
        return None
    columns = [column.name for column in model.__table__.columns
               if column.name not in {"workspace_key","source_hash","file_hash"}]
    if section == "run":
        return work_order_workbook(columns, [header]) if page == 1 else None
    data = session.execute(text("""
        select item from undo_snapshots u,
        lateral jsonb_array_elements(u.snapshot_json::jsonb) with ordinality t(item, position)
        where u.action_label=:part and u.table_names=:name and item->>'workspace_key'=:slug
        order by u.id, position limit :size offset :offset
    """).execution_options(yield_per=500), {**params, "part":PART, "name":f"{identifier}/{section}",
        "size":WORK_ORDER_EXPORT_SIZE, "offset":(page-1)*WORK_ORDER_EXPORT_SIZE})
    with data:
        items = data.scalars()
        first = next(items, None)
        if not first:
            return None
        from itertools import chain
        return work_order_workbook(columns, chain([first], items))
