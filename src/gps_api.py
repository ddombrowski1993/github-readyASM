"""GPS evidence is read only for operational records. Store edits require explicit review."""

from datetime import date
from urllib.parse import quote, unquote
import json

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from src import react_api as api, react_workflows
from src import gps_metrics as metrics

STATUSES = ("Open", "Reviewed", "Explained", "Data Correction Required", "Resolved")
DUTIES = ("Training", "Non-driving duties", "Scheduled day off", "Clear")


async def gps_request(request):
    action = request.path_params["operation"]
    context = await run_in_threadpool(api.workspace_context, request)
    if action in ("options", "source", "unresolved"):
        if request.method != "GET":
            raise api.ApiError(405, "Use GET.")
        body = dict(request.query_params)
    else:
        api.require_origin(request)
        if action == "upload":
            body = await api.read_file(request, 25 * 1024 * 1024)
        else:
            body = await api.json_payload(request, limit=1024*1024 if action == "approve" else 65536)
    return await run_in_threadpool(process, request, action, body, context)


def process(request, action, body, context):
    from src import gps_reports as reports, gps_storage as db

    actor, slug, schema = context
    manager = reports.management(actor)
    if (
        action
        in (
            "addresses", "lookup", "approve", "radius", "chains",
            "source",
            "upload",
            "mapping",
            "unresolved",
            "remove",
            "retention",
            "review",
            "hours",
            "duty",
            "shared",
        )
        and not manager
    ):
        raise api.ApiError(403, "Management access is required for this action.")
    from src import store_addresses
    chain_updates = None
    if action == "chains":
        if type(body.get("enabled")) is not bool:
            raise api.ApiError(400, "Choose a store matching mode.")
        if body["enabled"]:
            with react_workflows.workspace_session(request.app.state.engine, schema) as session:
                api.confirm_workspace_access(request, session, actor, slug)
                if not db.ready(session):
                    raise api.ApiError(409, "GPS storage unavailable.")
                points = {store_addresses.address_key(s): (s.latitude, s.longitude)
                          for s in store_addresses.inventory(session) if store_addresses.missing(s)}
            try:
                chain_updates = store_addresses.check_chains(points) if points else {}
            except ValueError as exc:
                raise api.ApiError(502, str(exc)) from None
    if action == "lookup":
        if not isinstance(body.get("ids"), list) or len(body["ids"]) > 20 or any(type(i) is not int for i in body["ids"]):
            raise api.ApiError(400, "Choose up to 20 store IDs.")
        with react_workflows.workspace_session(request.app.state.engine, schema) as session:
            api.confirm_workspace_access(request, session, actor, slug)
            if not db.ready(session):
                raise api.ApiError(409, "GPS storage unavailable.")
            upgrade = body.get("upgrade") is True
            points = store_addresses.pending(session, body["ids"], upgrade)
            enabled = store_addresses.chains_enabled(session)
        # Do not hold a database connection or workspace lock during external I/O.
        try:
            found = dict(zip(points, store_addresses.suggestions(tuple(points.values())))) if points else {}
            if points and enabled:
                chain_updates = store_addresses.check_chains(points)
            if upgrade and any(not items or store_addresses.needs_check(items) for items in found.values()):
                raise ValueError("Business lookup incomplete. Previous results retained. Retry later.")
        except ValueError as exc:
            raise api.ApiError(502, str(exc)) from None
    with react_workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if action in ("options", "report", "calendar"):
                session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            else:
                api.confirm_workspace_access(request, session, actor, slug)
            if not db.ready(session):
                if action == "options":
                    return api.safe_json({"ready": False})
                raise api.ApiError(409, "GPS setup required. Apply the GPS migration for this workspace.")
            user = actor["id"]
            if action == "options":
                return api.safe_json(reports.options(session, actor, request.state.modules))
            if action == "calendar":
                return api.safe_json(reports.calculate(
                    session, actor, body["filters"], request.state.modules, calendar_only=True
                ))
            if action == "report":
                return api.safe_json(reports.screen(session, actor, body, request.state.modules))
            if action == "unresolved":
                return api.safe_json(db.unresolved(session, int(body["id"])))
            if action == "source":
                batch = int(body["id"])
                name, content = db.source(session, batch)
                db.record(session, user, "source_download", {"batch": batch})
                session.commit()
                return Response(
                    content,
                    media_type="application/octet-stream",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe="")},
                )
            if action == "chains":
                db.record(session, user, "store_chains", dict(enabled=body["enabled"], matches=chain_updates or {}))
                session.commit()
                return api.safe_json({"enabled": body["enabled"]})
            if action == "addresses":
                rows = store_addresses.review(session)
                if body.get("with_mode") is True:
                    return api.safe_json(dict(rows=rows, chains=store_addresses.chains_enabled(session)))
                return api.safe_json(rows)
            if action == "lookup":
                if found:
                    db.record(session, user, "store_addresses", found)
                    if chain_updates and store_addresses.chains_enabled(session):
                        db.record(session, user, "store_chains", dict(enabled=True, matches=chain_updates))
                session.commit()
                return api.safe_json({"looked_up": len(found)})
            if action == "approve":
                if body.get("confirm") is not True or not body.get("selections"):
                    raise ValueError("Confirm the selected addresses.")
                result = store_addresses.review(session, body["selections"], user)
            elif action == "radius":
                meters = body.get("meters")
                if type(meters) is not int or not 0 <= meters <= 200:
                    raise ValueError("Choose a distance from 0 to 200 meters.")
                result = db.record(session, user, "radius", {"meters": meters})
            elif action == "upload":
                options = json.loads(unquote(request.headers.get("x-gps-profile", "{}")))
                if not isinstance(options, dict):
                    raise ValueError("Check the report profile.")
                result = db.upload(session, user, *body, options)
            elif action == "remove":
                result = db.remove(session, user, int(body["id"]), body.get("confirm"))
            elif action == "mapping":
                result = db.mapping(session, user, body)
            elif action in ("personal", "shared", "retention", "duty", "review", "hours"):
                data = validate_record(session, actor, action, body, request.state.modules)
                result = db.record(session, user, action, data)
            else:
                raise api.ApiError(404, "Unknown GPS action.")
            response = api.safe_json(result)
            session.commit()
            return response
        except (KeyError, TypeError, OverflowError) as exc:
            raise api.ApiError(400, "Check the required GPS fields and their formats.") from exc
        except LookupError:
            raise api.ApiError(404, "That GPS record is unavailable.") from None
        except ValueError as exc:
            raise api.ApiError(400, str(exc)) from None


def validate_record(session, actor, kind, body, enabled):
    from src import gps_reports
    from src.models import Employee

    def field(key, limit=2000):
        value = body.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Check {key}.")
        return value.strip()

    if kind in ("personal", "shared"):
        gap = body.get("gap", 5)
        if type(gap) not in (int, float) or not 0 <= gap <= 1440:
            raise ValueError("Use a session gap from 0 to 1,440 minutes.")
        return dict(gap=gap, rules=metrics.validate_rules(body["rules"]))
    if kind == "retention":
        days = body["days"]
        if days is not None and (type(days) is not int or days < 1 or days > 36500 or not field("policy")):
            raise ValueError("Specify the approved policy and retention in whole days.")
        return dict(days=days, policy=field("policy"))
    if kind == "review":
        if body["status"] not in STATUSES:
            raise ValueError("Choose a review status.")
        current = gps_reports.calculate(session, actor, body["filters"], enabled)
        row = next(
            (
                r
                for r in current["gps.review_flags"]
                if r["finding_id"] == body["finding_id"] and r["evidence_id"] == body["evidence_id"]
            ),
            None,
        )
        if not row:
            raise api.ApiError(409, "Evidence changed. Refresh the review queue.")
        return dict(
            {
                key: row.get(key)
                for key in ("finding_id", "evidence_id", "rule", "date", "employee_id", "vehicle", "finding")
            },
            profile=current["profile"],
            service=body["filters"].get("service", "PMT"),
            status=body["status"],
            note=field("note"),
        )
    day = date.fromisoformat(body["date"]).isoformat()
    member = int(body["employee_id"])
    if not session.get(Employee, member):
        raise ValueError("Choose a workspace employee.")
    if kind == "duty":
        if body["duty"] not in DUTIES:
            raise ValueError("Choose the duty.")
        return dict(employee_id=member, date=day, duty=body["duty"])
    hours = body["hours"]
    if type(hours) not in (float, int) or not 0 <= hours <= 25 or not field("source"):
        raise ValueError("Enter reported hours from 0 to 25 and a source.")
    return dict(
        employee_id=member,
        date=day,
        hours=hours,
        source=field("source"),
        explanation=field("explanation"),
        review=field("review"),
    )
