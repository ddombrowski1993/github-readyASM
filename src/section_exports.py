"""Authenticated, one-shot report jobs. No artifact URL or reusable credential."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import re
from threading import Lock

from sqlalchemy import text, event
from types import SimpleNamespace
from starlette.requests import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from src import react_workflows as reports, section_render, section_adapters as adapters
from src.react_api import ApiError, allowed_accounts, json_payload, require_origin, workspace_context

GPS = "GPS Activity & Store Visits"
MODULES = {"gps": GPS, **{name:group["module"] for name, group in adapters.CATALOG.items()}}
MIME = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
ACTIVE = set()
LOCK = Lock()
LOG = logging.getLogger("uvicorn.error")


def selected_views(ids):
    requested = {key.partition(".")[2] for key in ids}
    for key in ids:
        group, _, name = key.partition(".")
        view = adapters.CATALOG.get(group, {}).get("views", {}).get(name)
        if view:
            requested.add(view)
    return requested


def snapshot_for(session, filters):
    selected = next((s for s in reports.reporting_snapshots(session) if str(s["id"]) == str(filters.get("snapshot"))), None)
    if selected is None:
        raise ValueError("Choose an available equipment snapshot.")
    return selected


def equipment(session, actor, filters, ids):
    snapshot = snapshot_for(session, filters)
    version = f'Snapshot #{snapshot["id"]} · {snapshot["cycle"]} · as of {snapshot["date"]}'
    source = filters.get("source", "none")
    allowed = {*reports.ORG_FILTERS, "technician", "status"}
    if set(filters) - allowed - {"source", "snapshot", "rank", "views"}:
        raise ValueError("Check the equipment filters.")
    scope = {key: filters[key] for key in allowed if filters.get(key)}
    if source != "none":
        choices, _ = reports.equipment_schedule_choices(session, snapshot["cycle"].replace("-H", " H"))
        current = next((s for s in choices if s["value"] == source), None)
        if not current:
            raise ValueError("The selected schedule is unavailable. Refresh the snapshot.")
        version += " · " + current["label"] + " " + current.get("revised", "")
    result = None
    if any(key.split(".")[1] in {*allowed, "orders", "coverage", "comparisons", "hierarchy", "release"} for key in ids):
        order = adapters.params_for(filters, "orders")
        result = reports.equipment_overview(session, snapshot, scope, order.get("q", ""), None if "equipment.orders" in ids else 1,
            order.get("release_month") or order.get("dispatch_month"), order.get("reported_technician"),
            order_technician=order.get("order_technician"), order_store=order.get("order_store"),
            order_scope=order.get("order_scope", "all"), schedule_source=source)
    tables = adapters.equipment_sections(session, actor, snapshot, filters, ids, result, scope, version)
    if "equipment.release" in ids:
        months = {month: datetime.fromisoformat(month).strftime("%b %Y") for month in result["release_months"]}
        matrix = result["release_matrix"]
        tables["equipment.release"] = {
            "title": "Work order completion by release month", "version": version,
            "definition": "Closed Complete / eligible work orders, by Month Dispatched. Longer bars indicate higher completion.",
            "warning": "Not Assigned means no assignment in a reported month. No Reporting Data means missing evidence, "
                       "unclear dispatch dates or scheduled work without a matching release. Schedule dates never supply a release date.",
            "columns": ["Technician", *months.values()],
            "formats": {label: "percent" for label in months.values()},
            "rows": [{"Technician": person or "Unassigned", **{label: values[key] for key, label in months.items()}}
                     for person, values in matrix.items()],
            "detail": [{"title": "Release details", "version": version,
                        "formats": {"Completion": "percent", "Month": "date"},
                        "rows": [{"Technician": row["technician"] or "Unassigned", "Month": row["release_month"][:10],
                                  "Assigned": row["total"], "Eligible": row["eligible"], "Completed": row["closed"],
                                  "Open": row["open"], "Stores": row["stores"],
                                  "Completion": row["completion"] if row["completion"] is not None else "No eligible WOs"}
                                 for row in result["released_progress"]]}],
        }
    return tables


def collect(session, actor, slug, filters, ids, audience, choices, request=None, extensions=None):
    results = {}
    gps = [key for key in ids if key.startswith("gps.")]
    if gps:
        from src.gps_reports import TITLES, export_sections
        if not set(gps).issubset(TITLES):
            raise ValueError("Choose available GPS reports.")
        results.update(export_sections(session, actor, filters, gps, audience, choices))
    for group in {key.partition(".")[0] for key in ids} - {"gps"}:
        selected = [key for key in ids if key.startswith(group+".")]
        if group in (extensions or {}):
            results.update(extensions[group].collect(session, actor, slug, filters, selected, audience, choices, request))
        elif group.startswith("managed_"):
            results.update(adapters.managed(request, actor, group, filters, selected))
        elif group == "templates":
            results.update(adapters.templates(session, snapshot_for(session, filters), filters, selected))
        elif group == "performance":
            results.update(adapters.performance(session, snapshot_for(session, filters), filters, selected, audience))
        elif group == "equipment":
            results.update(equipment(session, actor, filters, selected))
        elif group == "orders":
            results.update(adapters.order_sections(session, slug, filters, selected))
        elif group == "builder":
            results.update(adapters.builder(session, actor, slug, filters, selected, choices, request))
        else:
            results.update(adapters.operations(session, actor, group, filters, selected))
    if set(results) != set(ids):
        raise ValueError("A selected section is unavailable. Refresh and choose available reports.")
    tables = []
    for key in ids:
        section = results[key]
        tables.extend([section, *section.get("detail", [])])
    return tables


def snapshot_request(request, session):
    """Share one PostgreSQL snapshot across the rollup readers' scoped connections."""
    snapshot = session.scalar(text("select pg_export_snapshot()"))
    if not re.fullmatch(r"[0-9a-fA-F-]+", snapshot):
        raise ValueError("Could not verify the managed report snapshot.")
    # An OptionEngine shares the existing pool but has its own dispatch hooks.
    scoped = request.app.state.engine.execution_options()

    @event.listens_for(scoped, "begin")
    def import_snapshot(connection):
        connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        connection.exec_driver_sql("SET TRANSACTION SNAPSHOT '" + snapshot + "'")

    app = SimpleNamespace(state=SimpleNamespace(engine=scoped))
    return Request(dict(request.scope, app=app))


def generate(request, body):
    actor, slug, schema = workspace_context(request)
    ids, fmt = body.get("sections"), body.get("format")
    filters, audience = body.get("filters", {}), body.get("audience", "internal")
    if (not isinstance(ids, list) or not ids or not all(isinstance(k, str) for k in ids)
            or len(set(ids)) != len(ids) or not isinstance(filters, dict)
            or not isinstance(fmt, str) or fmt not in MIME or audience not in ("internal", "employee")):
        raise ApiError(400, "Choose one or more available reports, audience and file format.")
    groups = {key.partition(".")[0] for key in ids}
    if len(groups) > 1 and groups - {"gps","performance"}:
        raise ApiError(400, "Select reports from one page or a performance package.")
    extensions = {}
    if groups - set(MODULES):
        from src import section_tools, section_schedules
        extensions = {group: provider for provider in (section_tools, section_schedules) for group in provider.MODULES}
    for identifier in ids:
        group, _, name = identifier.partition(".")
        if group in extensions or group in ("gps", "templates") or identifier.startswith("builder.table."):
            continue
        if name not in adapters.CATALOG.get(group, {}).get("titles", {}):
            raise ApiError(400, "Choose a supported report.")
    if audience == "employee" and (groups - {"gps","performance"} or not (filters.get("employee_id") or filters.get("team_id"))):
        raise ApiError(400, "Choose a technician or team and employee-facing sections.")
    if "gps.management_notes" in ids and (actor["account_role"] == "User" or audience == "employee"):
        raise ApiError(403, "Management notes are restricted to internal management review.")
    if not isinstance(filters.get("views", {}), dict) or any(
            not isinstance(v,dict) for v in filters.get("views", {}).values()):
        raise ApiError(400, "Check the report filters.")
    if len(json.dumps({k:v for k,v in filters.items() if k != "recipe"})) > 65536:
        raise ApiError(413, "Report settings are too large. Narrow the selection and try again.")
    required = {extensions[group].MODULES[group] if group in extensions else MODULES.get(group) for group in groups}
    if getattr(request.state, "draft_workbook", None):
        if groups != {"pmtdraft"}:
            raise ApiError(400, "A temporary workbook can only be used for PMT draft reports.")
        required.add("PMT assignment import")
    if "performance.scheduled" in ids:
        required.add("Published schedules")
    for provider in set(extensions.values()):
        if hasattr(provider, "required_modules"):
            required.update(provider.required_modules(ids))
    choices = request.state.modules
    if None in required or not all(choices.get(key) for key in required):
        raise ApiError(403, "A selected report is unavailable or disabled.")
    digest = sha256(json.dumps([body, str(request.query_params)], sort_keys=True).encode()).hexdigest()
    identity = (actor["id"], schema, digest)
    with LOCK:
        if identity in ACTIVE:
            raise ApiError(409, "This report is already being prepared.")
        ACTIVE.add(identity)
    try:
        engine = request.app.state.engine
        def access(user):
            if user["account_role"] == "User":
                return set()
            return {(row["id"],row["account_slug"],row["manager_user_id"]) for row in allowed_accounts(engine,user)}
        authorized = access(actor)
        with reports.workspace_session(engine, schema) as session:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            managed = any(group.startswith("managed") or group=="manager" for group in groups)
            if "builder" in groups and filters.get("scope")=="managed":
                managed = True
            context = snapshot_request(request, session) if managed else request
            tables = collect(session, actor, slug, filters, ids, audience, choices, context, extensions)
        version = sha256(digest.encode())
        for table in tables:
            version.update(str(table.get("version", "")).encode())
            for row in table["rows"]:
                version.update(json.dumps(row, default=str).encode())
        reference = version.hexdigest()[:12]
        count = sum(len(table["rows"]) for table in tables)
        expected = sum(table.get("expected",len(table["rows"])) for table in tables)
        if expected != count:
            raise ValueError("Incomplete report data. Refresh the source and try again.")
        workspace = request.path_params["workspace"]
        meta = {"Generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "Workspace": workspace, "Audience": audience.title(), "Version": reference,
                "Expected records including detail": str(expected), "Records including detail": str(count)}
        views = selected_views(ids)
        for key, value in filters.items():
            if audience == "employee" and key not in {"employee_id","team_id","start","end","service","snapshot","compare_start","compare_end"}:
                continue
            if value not in (None, "", {}) and key not in ("revision","review","recipe"):
                if key == "views":
                    for name, params in value.items():
                        if name in views:
                            label = name.replace("_"," ").title()+" filters"
                            context = " · ".join(f"{k.replace('_',' ')} = {v}" for k,v in params.items()
                                                 if v and filters.get(k) != v and k not in {"recipe","revision","review"})
                            if context:
                                meta[label] = context
                else:
                    meta[key.replace("_", " ").title()] = str(value)
        LOG.info("Building report %s, actor %s, workspace %s", reference, actor["id"], workspace)
        payload = (section_render.pdf if fmt == "pdf" else section_render.workbook)(tables, meta)
        # Check current session and permission path again immediately before delivery.
        now, current_slug, current_schema = workspace_context(request)
        if ((actor["id"], actor["account_role"], slug, schema) != (now["id"], now["account_role"], current_slug, current_schema)
                or choices != request.state.modules or authorized != access(now)):
            raise ApiError(403, "Access or report availability changed. Refresh and try again.")
        title = tables[0]["title"] if len(ids) == 1 else "Report package"
        period = "_".join(str(filters[k]) for k in ("snapshot", "start", "end") if filters.get(k))
        subject = f'Employee_{int(filters["employee_id"])}' if filters.get("employee_id") else (
            f'Team_{int(filters["team_id"])}' if filters.get("team_id") else f"Area_{workspace}")
        name = re.sub(r"[^A-Za-z0-9-]+", "_", f"{title}_{subject}_{period}")[:120]
        LOG.info("Delivering report %s, actor %s, workspace %s, records %s", reference, actor["id"], workspace, count)
        return Response(payload, media_type=MIME[fmt], headers={
            "Content-Disposition": f'attachment; filename="{name}_{reference}.{fmt}"',
            "X-Report-Version": reference, "X-Report-Records": str(count), "X-Report-Expected": str(expected),
        })
    except (TypeError, KeyError, OverflowError) as error:
        raise ApiError(400, "Check the report filters and selected source.") from error
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    finally:
        with LOCK:
            ACTIVE.discard(identity)


async def section_export(request):
    require_origin(request)
    if request.headers.get("content-type", "").partition(";")[0] == "multipart/form-data":
        from src.react_api import temporary_pmt_upload
        await run_in_threadpool(workspace_context, request)
        if not request.state.modules["PMT assignment import"]:
            raise ApiError(403, "PMT assignment import is disabled.")
        data, upload = await temporary_pmt_upload(request)
        # Keep the temporary workbook in this request only. The regular generator
        # rechecks workspace permissions and modules after the upload and at delivery.
        request.state.draft_workbook = (upload, data["source"])
        return await run_in_threadpool(generate, request, data)
    return await run_in_threadpool(generate, request, await json_payload(request, limit=2 * 1024 * 1024))
