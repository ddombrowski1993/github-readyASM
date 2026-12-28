"""Same-origin React API. Uses an explicitly configured Field Planner database."""
from contextlib import asynccontextmanager
from src import hybrid_modules as modules
from functools import partial
from hashlib import sha256
import json
from math import isfinite
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import secrets
from time import monotonic
from threading import Lock
from urllib.parse import quote, urlsplit

from pandas.errors import DatabaseError as PandasDatabaseError
from sqlalchemy import create_engine, inspect, text
from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from src.auth import (
    OWNER_ADMIN_EMAIL, SECRET_QUESTIONS, _safe_identifier, accessible_accounts, auth_lookup_diagnostics,
    change_manager_claim, create_user, deployment_environment, hash_password, is_hosted_runtime, is_postgresql_url, match_login_user,
    normalize_database_url, normalize_login_identifier, remove_startup_search_path_options,
    reset_password_with_secret, update_user_profile, verify_password,
)
from src.database import dashboard_counts, provision_react_workspace
from src import react_workflows as workflows
from src.manager_rollup import distinguish_areas
from src import react_territories as territories
from src.react_undo import track_schedule_changes
from src import react_brand_schedule, react_calibration_schedule, react_attendance, react_carryover, react_carryover_import, react_pmt_planning, react_pmt_manage
from src.shared_web_session import COOKIE, locked_session_user, revoke_session, user_for_session

SESSION_SECONDS = 8 * 60 * 60
DUMMY_HASH = hash_password(secrets.token_hex(24))
ACCOUNT_COLUMNS = """
    id, username, email, first_name, last_name, account_slug,
    coalesce(account_role, 'User') as account_role, manager_user_id,
    coalesce(active, 1) as active
"""
DIRECTORIES = {
    "employees": (
        "employees", "id, full_name, employee_number, role, base_city, base_state, phone, active, updated_at",
        "full_name", "coalesce(full_name, '') || ' ' || coalesce(employee_number, '')",
    ),
    "stores": (
        "stores", "id, store_number, store_name, city, state, area, active, updated_at",
        "store_number", "store_number || ' ' || coalesce(store_name, '') || ' ' || coalesce(city, '')",
    ),
}


class ApiError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def auth_required(request):
    user = user_for_session(request.app.state.engine, request.cookies.get(COOKIE))
    if user is None or user["account_role"] not in {"Admin", "Manager", "User"}:
        raise ApiError(401, "Sign in to continue.")
    with request.app.state.engine.connect() as connection:
        load_module_choices(request, connection, user)
    check_modules(request, request.state.modules, request.state.hidden_modules)
    return user


def load_module_choices(request, connection, user):
    global_choices, hidden = modules.account_choices(connection, user["id"])
    request.state.hidden_modules = sorted(hidden)
    request.state.modules = modules.effective(global_choices, hidden)


def check_modules(request, choices, hidden=()):
    # The managed summary is shared by Settings and Manager tools. The handler
    # still checks the actor's role, available entry point and account scope.
    if request.scope["path"] == "/api/settings/managed-summary" and choices[modules.MANAGER]:
        return
    for name in sorted(modules.required(request.scope["path"], request.query_params),
                       key=lambda key: key in modules.PARENTS):
        if not choices[name]:
            if name in hidden or modules.PARENTS.get(name) in hidden:
                raise ApiError(403, f"{name} is turned off in My Settings.")
            raise ApiError(403, f"{name} is currently disabled by an administrator.")


def personal_modules(request, data=None):
    actor = auth_required(request)
    with request.app.state.engine.begin() as connection:
        if data is not None:
            confirm_connection_access(request, connection, actor)
        try:
            result = modules.personal_controls(connection, actor, data)
        except ValueError as error:
            raise ApiError(409, str(error)) from None
        return JSONResponse(result)


async def update_personal_modules(request):
    require_origin(request)
    data = await json_payload(request, limit=8192)
    return await run_in_threadpool(personal_modules, request, data)


def module_controls(request):
    admin_actor(request)
    with request.app.state.engine.connect() as connection:
        return JSONResponse({"catalog": modules.CATALOG, "parents": modules.PARENTS,
                             "choices": modules.read(connection), "history": modules.history(connection)})


async def update_modules(request):
    require_origin(request)
    data = await json_payload(request, limit=8192)
    return await run_in_threadpool(save_modules, request, data)


def save_modules(request, data):
    actor = admin_actor(request)
    with request.app.state.engine.begin() as connection:
        confirm_connection_access(request, connection, actor)
        try:
            choices = modules.change(connection, actor, data)
        except ValueError as error:
            raise ApiError(409, str(error)) from None
        load_module_choices(request, connection, actor)
        return JSONResponse({"choices": choices, "history": modules.history(connection),
                             "effective": request.state.modules, "hidden": request.state.hidden_modules})


def allowed_accounts(engine, user):
    with engine.connect() as connection:
        accounts = connection.execute(text(f"select {ACCOUNT_COLUMNS} from public.app_users")).mappings().all()
    return accessible_accounts(accounts, user["id"], user["account_role"])


def workspace_context(request):
    user = auth_required(request)
    identifier = request.path_params["workspace"]
    selected = next((row for row in allowed_accounts(request.app.state.engine, user)
                     if str(row["id"]) == identifier), None)
    if selected is None:
        raise ApiError(403, "You do not have access to this workspace.")
    slug = selected["account_slug"]
    if not slug:
        raise ApiError(404, "This workspace is unavailable.")
    return user, slug, _safe_identifier(f"fp_{slug}")


def workspace_schema(request):
    return workspace_context(request)[2]


def require_origin(request):
    if request.headers.get("origin") != request.app.state.origin:
        raise ApiError(403, "This request must come from Field Planner.")


async def json_payload(request, limit=4096):
    if request.headers.get("content-type", "").partition(";")[0] != "application/json":
        raise ApiError(415, "Send a JSON request.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise ApiError(413, "The request is too large.")
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError):
        raise ApiError(400, "Send a valid JSON object.") from None
    if not isinstance(data, dict):
        raise ApiError(400, "Send a valid JSON object.")
    return data


async def login(request):
    require_origin(request)
    data = await json_payload(request)
    login_key = data.get("identifier")
    password = data.get("password")
    if not isinstance(login_key, str) or not isinstance(password, str) or len(login_key) > 250 or len(password) > 1024:
        raise ApiError(400, "Enter your username or email and password.")
    return await run_in_threadpool(sign_in, request, normalize_login_identifier(login_key), password)


def limit_auth_attempts(state, operation, identifier, account_limit, global_limit):
    now = monotonic()
    with state.attempt_lock:
        state.attempts = {key: entry for key, entry in state.attempts.items() if entry[1] > now}
        keys = ((operation, sha256(identifier.encode()).digest()), (operation, None))
        if any(state.attempts.get(key, (0, 0))[0] >= limit for key, limit in zip(keys, (account_limit, global_limit))):
            raise ApiError(429, "Too many attempts. Try again in a minute.")
        for key in keys:
            count, expiry = state.attempts.get(key, (0, now + 60))
            state.attempts[key] = count + 1, expiry


def sign_in(request, login_key, password):
    state = request.app.state
    limit_auth_attempts(state, "login", login_key, 8, 100)
    token = secrets.token_urlsafe(32)
    with state.engine.begin() as connection:
        records = connection.execute(text(f"""
            select {ACCOUNT_COLUMNS}, password_hash from public.app_users
        """)).mappings().all()
        user = match_login_user(records, login_key) if login_key else None
        valid = verify_password(password, user["password_hash"] if user else DUMMY_HASH)
        if not user or user["active"] != 1 or user["account_role"] not in {"Admin", "Manager", "User"} or not valid:
            raise ApiError(401, "Username or password is incorrect.")
        connection.execute(text("update public.app_users set last_login = now() where id = :id"), {"id": user["id"]})
        old_token = request.cookies.get(COOKIE, "")
        if old_token and len(old_token) <= 100:
            connection.execute(text("delete from public.fp_react_sessions where token_digest = :digest"),
                               {"digest": sha256(old_token.encode()).hexdigest()})
        connection.execute(text("delete from public.fp_react_sessions where expires_at <= now()"))
        connection.execute(text("""
            insert into public.fp_react_sessions (token_digest, user_id, password_version, expires_at)
            values (:digest, :id, encode(sha256(convert_to(:password_hash, 'UTF8')), 'hex'), now() + :seconds * interval '1 second')
        """), {"digest": sha256(token.encode()).hexdigest(), "id": user["id"],
               "password_hash": user["password_hash"], "seconds": SESSION_SECONDS})
    response = JSONResponse({"ok": True})
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=state.secure_cookie,
                        samesite="strict", path="/")
    return response


def logout(request):
    require_origin(request)
    revoke_session(request.app.state.engine, request.cookies.get(COOKIE))
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, secure=request.app.state.secure_cookie, httponly=True, samesite="strict")
    return response


def session(request):
    from collections import Counter

    user = auth_required(request)
    accounts = allowed_accounts(request.app.state.engine, user)

    def label(account):
        return " ".join(filter(None, [account["first_name"], account["last_name"]])).strip() or account["username"]

    counts = Counter(label(row).casefold() for row in accounts)

    def workspace_name(row):
        name = label(row)
        return f"{name} · {row['username']}" if counts[name.casefold()] > 1 else name

    return JSONResponse({
        "modules": request.state.modules,
        "hiddenModules": request.state.hidden_modules,
        "user": {"id": user["id"], "name": label(user), "role": user["account_role"]},
        "workspaces": [{"id": str(row["id"]), "name": workspace_name(row)} for row in accounts],
    })


def setup_summary(request):
    from src.react_setup import summary

    actor, _, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(summary(session, actor, request.path_params["workspace"], request.state.modules))


def dashboard(request):
    schema = workspace_schema(request)
    counts = dashboard_counts(engine=request.app.state.engine, schema=schema)
    for name, keys in ((modules.FOLLOW, ("open_followups", "overdue_followups")),
                       (modules.DEFERRED, ("deferred_available",)), ("Employees", ("active_employees",)),
                       ("Stores", ("active_stores",)), (modules.ATTENDANCE, ("active_off_today", "off_today")),
                       (modules.MAPS, ("coverage",)),
                       ("View Schedule", ("scheduled_today", "completed_week", "needs_rescheduled"))):
        if not request.state.modules[name]:
            for key in keys:
                counts.pop(key, None)
    for module, group, prefix in ((modules.DEFERRED, "deferred", "deferred"), (modules.BET, "bet", "brand"),
                                  ("Calibration", "calibration", "calibration")):
        if not request.state.modules[module] and "activity" in counts:
            counts["activity"]["services"].pop(group, None)
            counts["activity"]["counts"] = {key: value for key, value in counts["activity"]["counts"].items()
                                            if not key.startswith(prefix)}
    return JSONResponse(counts)


PROFILE_FIELDS = {"first_name": 120, "last_name": 120, "position_title": 160, "s_number": 80,
                  "street_address": 255, "city": 120, "state": 2, "zip_code": 20}


def registration_questions(request):
    return JSONResponse({"questions": SECRET_QUESTIONS})


async def recover_account(request):
    require_origin(request)
    return await run_in_threadpool(commit_account_recovery, request, await json_payload(request, limit=8192))


def commit_account_recovery(request, payload):
    limits = {"identifier": 250, "question": 200, "answer": 512, "password": 1024}
    fields = {key: payload.get(key) for key in limits}
    if any(not isinstance(value, str) or not 1 <= len(value) <= limits[key] for key, value in fields.items()):
        raise ApiError(400, "Complete all recovery fields.")
    if fields["password"] != payload.get("confirmation"):
        raise ApiError(400, "New passwords do not match.")
    state = request.app.state
    key = normalize_login_identifier(fields["identifier"])
    limit_auth_attempts(state, "recovery", key, 4, 40)
    with state.engine.begin() as connection:
        saved, message = reset_password_with_secret(
            key, fields["answer"], fields["password"], connection=connection,
            secret_question=fields["question"], dummy_hash=DUMMY_HASH,
        )
        if not saved:
            raise ApiError(400, message)
    return JSONResponse({"message": message})


async def register_account(request):
    require_origin(request)
    return await run_in_threadpool(commit_registration, request, await json_payload(request, limit=8192))


def commit_registration(request, payload):
    limits = {**PROFILE_FIELDS, "username": 80, "email": 250, "password": 1024,
              "secret_question": 200, "secret_answer": 512}
    values = {field: payload.get(field) for field in limits}
    if any(not isinstance(value, str) or len(value) > limits[field] for field, value in values.items()):
        raise ApiError(400, "Check the registration fields and try again.")
    if values["secret_question"] not in SECRET_QUESTIONS:
        raise ApiError(400, "Choose a recovery question.")
    if payload.get("confirmation") != values["password"]:
        raise ApiError(400, "Passwords do not match.")
    state = request.app.state
    limit_auth_attempts(state, "registration", normalize_login_identifier(values["email"]), 4, 20)
    try:
        with state.engine.begin() as connection:
            saved, message = create_user(**values, connection=connection, provision_workspace=provision_react_workspace)
            if not saved:
                raise ApiError(400, message)
    except IntegrityError:
        raise ApiError(409, "This account could not be created because its details conflict with an existing record.") from None
    return JSONResponse({"message": message}, status_code=201)


def workspace_profile(request):
    workspace_context(request)
    identifier = int(request.path_params["workspace"])
    fields = ", ".join(f"to_jsonb(u)->>'{field}' as {field}" for field in PROFILE_FIELDS)
    with request.app.state.engine.connect() as connection:
        row = connection.execute(text(f"""
            select username, email, {fields} from public.app_users u where u.id = :identifier
        """), {"identifier": identifier}).mappings().one()
        return safe_json(dict(row))


def settings_anchors(request):
    import pandas as pd
    from src.anchor_store import combined_anchor_rows

    admin_actor(request)
    schema = workspace_schema(request)
    query, page = search_params(request)
    state = request.query_params.get("state", "").strip().upper()
    source = request.query_params.get("source", "")
    if len(state) > 2 or source not in ("", "Custom", "Built-in"):
        raise ApiError(400, "Choose a valid state and anchor source.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        custom = pd.read_sql_query(text("""
            select id, city, state, latitude, longitude, notes, active from custom_city_anchors order by state, city
        """), session.connection())
    frame = combined_anchor_rows(custom[custom["active"].eq(True)])
    counts = [{"state": code, "count": int(count)} for code, count in frame.groupby("state").size().items()]
    active_count = len(frame)
    if query:
        frame = frame[frame["city"].str.contains(query, regex=False, case=False, na=False)]
    if state:
        frame = frame[frame["state"].eq(state)]
    if source:
        frame = frame[frame["source"].eq(source)]
    return JSONResponse({"rows": workflows.json_records(frame.iloc[(page - 1) * 25:page * 25]),
                         "total": len(frame), "active_count": active_count, "state_counts": counts,
                         "custom": workflows.json_records(custom)})


def settings_backup(request):
    import pandas as pd
    from src.exports import csv_bytes
    from src.workspace_backup import CSV_TABLES, workspace_backup_bytes

    admin_actor(request)
    _, slug, schema = workspace_context(request)
    table = request.query_params.get("table", "")
    output = request.query_params.get("format", "")
    if table and table not in CSV_TABLES:
        raise ApiError(400, "Choose a workspace backup table.")
    if output not in ("", "csv", "xlsx") or (output == "csv" and not table) or (output == "xlsx" and table):
        raise ApiError(400, "Choose a valid backup download.")
    engine = request.app.state.engine
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
        connection.execute(text("set transaction read only"))
        connection.execute(text(f'set local search_path to "{schema}"'))
        tables = set(inspect(connection).get_table_names(schema=schema))
        if output == "xlsx":
            def read_table(name):
                return pd.read_sql_query(text(f"select * from {name}"), connection) if name in tables else pd.DataFrame()
            content = workspace_backup_bytes(read_table, slug)
            return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": f'attachment; filename="Field_Planner_Full_Workspace_Backup_{slug}_{date.today()}.xlsx"'})
        if not table:
            return JSONResponse({"tables": [name for name in CSV_TABLES if name in tables]})
        if table not in tables:
            raise ApiError(404, "That backup table is unavailable in this workspace.")
        order = " order by created_at desc, id desc" if table == "audit_log" else " order by id"
        if output == "csv":
            frame = pd.read_sql_query(text(f"select * from {table}{order}"), connection)
            return Response(csv_bytes(frame), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{table}_backup.csv"'})
        _, page = search_params(request)
        total = connection.scalar(text(f"select count(*) from {table}"))
        rows = pd.read_sql_query(text(f"select * from {table}{order} limit 25 offset :offset"), connection,
                                 params={"offset": (page - 1) * 25})
        return JSONResponse({"columns": list(rows.columns), "rows": workflows.json_records(rows), "total": total})


def workspace_folders(create=False):
    result = {}
    for name in ("uploads", "reports", "sample_data"):
        path = Path.cwd() / name
        try:
            if path.is_symlink():
                status = "Symbolic link blocked"
            else:
                if create:
                    path.mkdir(mode=0o700, exist_ok=True)
                status = ("Missing" if not path.exists() else "Not a directory" if not path.is_dir()
                          else "Available" if os.access(path, os.R_OK | os.W_OK | os.X_OK) else "Restricted")
        except OSError:
            status = "Unavailable"
        result[name] = {"path": str(path), "status": status}
    return result


async def settings_folders(request):
    require_origin(request)
    return await run_in_threadpool(create_settings_folders, request, await json_payload(request, limit=2048))


def create_settings_folders(request, payload):
    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    if payload.get("confirmed") is not True:
        raise ApiError(400, "Confirm folder creation.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        confirm_workspace_access(request, session, actor, slug)
        return JSONResponse(workspace_folders(True))


def settings_status(request):
    from src.store_import_mapping import mapping_storage_status

    admin_actor(request)
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        tables = set(inspect(session.connection()).get_table_names(schema=schema))
        counts = {name: session.scalar(text(f"select count(*) from {name}")) if name in tables else None
                  for name in ("stores", "schedules")}
        return JSONResponse({
            **counts, "configured": True, "connected": True, "type": "PostgreSQL",
            "database": session.scalar(text("select current_database()")),
            "schema": schema, "active_schema": session.scalar(text("select current_schema()")),
            "users": session.scalar(text("select count(*) from public.app_users")),
            "attachments_ready": "attachment_content" in tables,
            "reconciliation_temp": reconciliation_preview_available(session),
            "mapping_storage": {kind: mapping_storage_status(session.connection(), kind)
                                for kind in ("employees", "stores")},
            "folders": workspace_folders(),
            "version": "0.1.0",
        })


async def settings_maintenance(request):
    require_origin(request)
    return await run_in_threadpool(commit_settings_maintenance, request, await json_payload(request, limit=2048))


def commit_settings_maintenance(request, payload):
    from src.database import ensure_react_workspace_tables
    from src.models import AuditLog

    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    if payload.get("confirmed") is not True:
        raise ApiError(400, "Confirm workspace table maintenance.")
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            connection = session.connection()
            connection.execute(text("set local lock_timeout = '5s'"))
            connection.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": "workspace-schema:" + schema})
            inspector = inspect(connection)
            if not inspector.has_schema(schema):
                connection.execute(text(f'create schema "{schema}"'))
            before = set(inspector.get_table_names(schema=schema))
            ensure_react_workspace_tables(connection)
            created = sorted(set(inspect(connection).get_table_names(schema=schema)) - before)
            session.add(AuditLog(action_type="workspace tables checked", table_name="settings",
                                 description=f"{actor['username']} checked workspace tables; {len(created)} tables created."))
            session.commit()
    except SQLAlchemyError:
        raise ApiError(409, "Workspace table maintenance could not finish. Check database permissions or retry when the workspace is idle.") from None
    return JSONResponse({"created": created, "message": "Workspace tables checked."})


def settings_managed_summary(request):
    from src.schedule_views import current_stop_condition

    user = claims_actor(request)
    choices = request.state.modules
    if not choices[modules.MANAGER] and user["account_role"] != "Admin":
        raise ApiError(403, "Manager tools is currently disabled by an administrator.")
    engine = request.app.state.engine
    accounts = managed_account_details(engine, user)
    definitions = {
        "stores": ("stores", "active is true"),
        "employees": ("employees", "active is true"),
        "open_stops": ("schedule_items", "status in ('Scheduled','In Progress','Needs Rescheduled','Rescheduled','Rain Delay')"),
        "open_followups": ("followups", "status not in ('Completed','Cancelled')"),
        "deferred_orders": ("deferred_work_orders", "status in ('Available','Assigned','In Progress')"),
    }
    dependencies = {"stores":"Stores", "employees":"Employees", "open_stops":"View Schedule",
                    "open_followups":modules.FOLLOW, "deferred_orders":modules.DEFERRED}
    definitions = {field:query for field,query in definitions.items() if choices[dependencies[field]]}
    rows = []
    with engine.connect() as connection:
        inspector = inspect(connection)
        for account in accounts:
            slug = account["account_slug"] or ""
            schema = _safe_identifier("fp_" + slug)
            tables = set(inspector.get_table_names(schema=schema)) if slug else set()
            columns = []
            for field, (table, condition) in definitions.items():
                if table not in tables or (field == "open_stops" and not {"pmt_schedule_runs", "schedules"} <= tables):
                    columns.append(f"null as {field}")
                    continue
                if field == "open_stops":
                    condition += current_stop_condition(schema)
                columns.append(f'(select count(*) from "{schema}"."{table}" si where {condition}) as {field}')
            counts = connection.execute(text("select " + ", ".join(columns))).mappings().one() if columns else {}
            rows.append({**account, **dict(counts), "workspace_ready": "stores" in tables})
    return safe_json({"rows": rows})


def settings_delete_target(kind):
    from src.models import Employee, Store

    if kind == "employee":
        return Employee, Employee.full_name
    if kind == "store":
        return Store, Store.store_number
    raise ApiError(400, "Choose an employee or store record type.")


def settings_delete_records(request):
    from sqlalchemy import func, select

    admin_actor(request)
    schema = workspace_schema(request)
    query, page = search_params(request)
    model, label = settings_delete_target(request.query_params.get("kind", "employee"))
    criteria = func.strpos(func.lower(label), query.lower()) > 0 if query else True
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        total = session.scalar(select(func.count()).select_from(model).where(criteria))
        rows = session.execute(select(model.id, label.label("label"), model.active, model.updated_at).where(criteria)
                               .order_by(label, model.id).limit(25).offset((page - 1) * 25)).mappings()
        return safe_json({"rows": [dict(row) for row in rows], "total": total})


def settings_wipe_preview(request):
    from src.workspace_cleanup import workspace_wipe_counts, workspace_wipe_dependencies

    admin_actor(request)
    _, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        connection = session.connection()
        tables = set(inspect(connection).get_table_names(schema=schema))
        counts, key = workspace_wipe_counts(connection, schema, tables)
        blocker = workspace_wipe_dependencies(connection, schema, tables)
    return safe_json({"workspace": slug, "rows": counts, "preview": key, "blocked_by": blocker})


async def settings_wipe_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_settings_wipe, request, await json_payload(request, limit=4096))


def commit_settings_wipe(request, payload):
    from src.models import AuditLog
    from src.workspace_cleanup import workspace_wipe_counts, workspace_wipe_dependencies

    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    password = payload.get("password")
    if (payload.get("confirmation") != "WIPE" or payload.get("acknowledged") is not True
            or not isinstance(password, str) or not 1 <= len(password) <= 1024):
        raise ApiError(400, "Enter your password, type WIPE, and acknowledge the workspace deletion.")
    state = request.app.state
    limit_auth_attempts(state, "workspace-wipe", str(actor["id"]), 4, 20)
    try:
        with workflows.workspace_session(state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            connection = session.connection()
            account = connection.execute(text("""
                select password_hash from public.app_users
                where id = :id and active = 1 and account_role = 'Admin' for share
            """), {"id": actor["id"]}).mappings().first()
            if not account or not verify_password(password, account["password_hash"]):
                raise ApiError(403, "Your administrator password could not be verified.")
            tables = set(inspect(connection).get_table_names(schema=schema))
            if tables:
                locked = ", ".join(connection.dialect.identifier_preparer.quote(table) for table in sorted(tables))
                connection.execute(text(f"lock table {locked} in share row exclusive mode"))
            counts, key = workspace_wipe_counts(connection, schema, tables)
            if not counts or payload.get("preview") != key:
                raise ApiError(409, "The workspace changed. Refresh the record counts before confirming.")
            if workspace_wipe_dependencies(connection, schema, tables):
                raise ApiError(409, "Records outside this wipe still reference workspace data. No records were removed.")
            for row in counts:
                table = connection.dialect.identifier_preparer.quote(row["table"])
                connection.execute(text(f"delete from {table}"))
            if "audit_log" in tables:
                session.add(AuditLog(action_type="workspace data wiped", table_name="settings",
                                     description=f"{actor['username']} cleared {sum(row['count'] for row in counts)} workspace records."))
            session.commit()
    except IntegrityError:
        raise ApiError(409, "Related records prevented the workspace wipe. No records were removed.") from None
    return safe_json({"rows": counts, "message": "Workspace records cleared."})


async def settings_delete_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_settings_delete, request, await json_payload(request, limit=2048))


def commit_settings_delete(request, payload):
    from src.react_undo import track_directory_changes
    from src.models import AuditLog
    from src.record_dependencies import related_record_count

    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    model, label = settings_delete_target(payload.get("kind"))
    identifier = payload.get("id")
    if type(identifier) is not int or identifier < 1 or payload.get("confirmation") != "DELETE":
        raise ApiError(400, "Select a record and type DELETE to confirm.")
    table = model.__tablename__
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            row = session.get(model, identifier, with_for_update=True)
            if row is None:
                raise ApiError(404, "Record not found in this workspace.")
            if not row.updated_at or payload.get("version") != row.updated_at.isoformat():
                raise ApiError(409, "The record has changed. Refresh before deleting.")
            references = related_record_count(session, table, identifier)
            if references:
                raise ApiError(409, f"This record has {references} related records. Keep it inactive to preserve its history.")
            track_directory_changes(session, "Admin record deletion")
            session.delete(row)
            session.add(AuditLog(action_type="admin hard delete", table_name=table, record_id=identifier,
                                 description=f"{actor['username']} deleted {getattr(row, label.key)}."))
            session.commit()
    except IntegrityError:
        raise ApiError(409, "Related records prevent deletion.") from None
    return JSONResponse({"message": "Record deleted."})


async def settings_sample_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_settings_sample, request, await json_payload(request, limit=2048))


def commit_settings_sample(request, payload):
    from sqlalchemy import select
    from src.react_undo import track_directory_changes
    from src.imports import import_employees, import_stores, sample_employee_template, sample_store_template
    from src.models import AuditLog

    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    action = payload.get("action")
    if action not in ("employees", "stores", "activate"):
        raise ApiError(400, "Choose a sample data action.")
    if payload.get("confirmation") != ("ACTIVATE" if action == "activate" else "IMPORT"):
        raise ApiError(400, "Confirm the selected sample data action.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        tables = (["employees", "teams"] if action == "employees" else
                  ["pmt_schedule_backlog", "schedule_items", "stores", "teams"] if action == "stores" else ["employees", "stores"])
        session.execute(text(f"lock table {', '.join(tables)} in share row exclusive mode"))
        track_directory_changes(session, "Settings sample data")
        if action == "employees":
            result = import_employees(sample_employee_template(), workspace_session=session)
        elif action == "stores":
            result = import_stores(sample_store_template(), workspace_session=session, review_unmatched_sample_names=True)
        else:
            from src.models import Employee, Store
            result = {}
            for model in (Employee, Store):
                inactive = session.scalars(select(model).where(model.active.is_(False))).all()
                for record in inactive:
                    record.active = True
                result[model.__tablename__] = len(inactive)
        session.add(AuditLog(action_type="sample data action", table_name="settings",
                             description=f"{actor['username']} ran {action}."))
        session.commit()
    return safe_json(result)


async def settings_restore_preview(request):
    require_origin(request)
    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    filename, payload = await read_file(request, 10 * 1024 * 1024)
    if Path(filename).suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ApiError(400, "Choose a Field Planner Excel backup.")
    confirmation = request.query_params.get("preview") if request.url.path.endswith("/restore-apply") else None
    if request.url.path.endswith("/restore-apply") and (not confirmation or request.query_params.get("confirm") != "true"):
        raise ApiError(400, "Review the backup and confirm the restore before applying.")
    return await run_in_threadpool(inspect_settings_restore, request, slug, schema, payload, confirmation, actor)


def inspect_settings_restore(request, slug, schema, payload, confirmation, actor):
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile
    from openpyxl.utils.exceptions import InvalidFileException
    from src.database import auto_complete_schedule_items
    from src.react_undo import track_workbook_merge
    from src.models import AuditLog
    from src.workspace_backup import AttachmentConflict, RESTORE_TABLES, merge_workspace_backup, workspace_restore_preview

    try:
        with ZipFile(BytesIO(payload)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
                raise ApiError(413, "The expanded workbook exceeds the preview limit.")
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            current = confirm_workspace_access(request, session, actor, slug)
            inspector = inspect(session.connection())
            tables = set(inspector.get_table_names(schema=schema))
            if confirmation:
                locked = ", ".join(f'"{table}"' for table in (*RESTORE_TABLES, "undo_snapshots") if table in tables)
                if locked:
                    session.execute(text(f"lock table {locked} in share row exclusive mode"))

            def columns_for(table):
                return [column["name"] for column in inspector.get_columns(table, schema=schema)] if table in tables else []

            def ids_for(table):
                return {str(identifier) for identifier in session.scalars(text(f"select id from {table}"))}

            preview = workspace_restore_preview(BytesIO(payload), columns_for, ids_for)
            if preview.empty:
                raise ApiError(400, "The workbook has no recognized backup sheets.")
            names = set(preview["Table"])
            affected = names | ({"schedule_items"} & tables)
            digest = sha256(payload + schema.encode() + preview.to_json().encode())
            # The same IDs and row counts can hide edits between review and confirmation.
            for name in sorted(affected & tables & set(RESTORE_TABLES)):
                digest.update(name.encode())
                for identifier, version in session.execute(text(f'select id, xmin::text from "{name}" order by id')):
                    digest.update(f"{identifier}:{version};".encode())
            key = digest.hexdigest()
            if not confirmation:
                return JSONResponse({"rows": workflows.json_records(preview), "preview": key})
            if confirmation != key:
                raise ApiError(409, "The workbook or destination changed. Preview it again before restoring.")
            if not preview["Ready"].all():
                raise ApiError(400, "Correct the flagged workbook sheets before restoring.")
            from src.asm_ownership import inspect_group, ensure_inventory
            from src.asm_transfers import guard_inventory
            before = inspect_group(session, True) if "stores" in names else None
            with track_workbook_merge(session, affected - {"audit_log"}) as changes:
                summary = merge_workspace_backup(session.connection(), BytesIO(payload), schema, names)
                completed = auto_complete_schedule_items(session, date.today()) if "schedule_items" in tables else 0
            if before:
                guard_inventory(session)
                ensure_inventory(session,before)
            session.add(AuditLog(action_type="workspace restore imported", table_name="settings",
                                 description=f"Restored {len(summary)} workbook sheets by {current['username']}; {completed} stops auto-completed."))
            session.commit()
    except (AttachmentConflict, territories.TerritoryConflict) as error:
        raise ApiError(409, str(error)) from None
    except (IntegrityError, DataError):
        raise ApiError(409, "The workbook conflicts with workspace records. The merge was rolled back.") from None
    except SQLAlchemyError:
        raise ApiError(409, "The workspace could not be locked or restored. Nothing was saved. Review the workbook again.") from None
    except (ValueError, BadZipFile, InvalidFileException, KeyError, SyntaxError, TypeError):
        raise ApiError(400, "The workbook could not be read as a Field Planner backup.") from None
    return JSONResponse({"summary": summary, "completed": completed, "undo_rows": sum(len(change["ids"]) for change in changes.values())})


async def settings_anchor_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_settings_anchor, request, await json_payload(request, limit=8192))


def commit_settings_anchor(request, payload):
    from src.anchor_store import deactivate_custom_anchor, save_custom_anchor
    from src.models import AuditLog
    from src.react_stores import workspace_geocoder

    actor = admin_actor(request)
    _, slug, schema = workspace_context(request)
    action = request.path_params["action"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        identifier = None
        if action in ("lookup", "save"):
            city, state, notes = (payload.get(key, "") for key in ("city", "state", "notes"))
            if any(not isinstance(value, str) or len(value) > limit for value, limit in ((city, 120), (state, 2), (notes, 8000))):
                raise ApiError(400, "Enter valid city, state, and notes.")
            if not city.strip() or len(state.strip()) != 2:
                raise ApiError(400, "Enter a city and two-letter state.")
            if action == "lookup":
                result = workspace_geocoder(session)("", city, state, "")
                if not result:
                    raise ApiError(404, "No anchor was found for this city and state.")
                return safe_json({key: result.get(key) for key in ("latitude", "longitude", "match_quality")})
            session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": "city-anchors:" + schema})
            latitude, longitude = payload.get("latitude"), payload.get("longitude")
            if isinstance(latitude, bool) or isinstance(longitude, bool):
                raise ApiError(400, "Latitude and longitude must be numbers.")
            saved, message = save_custom_anchor(city, state, latitude, longitude, notes, workspace_session=session)
        elif action == "deactivate":
            identifier = payload.get("id")
            if type(identifier) is not int or identifier < 1:
                raise ApiError(400, "Choose a custom anchor.")
            saved, message = deactivate_custom_anchor(identifier, workspace_session=session)
        else:
            raise ApiError(404, "City anchor action not found.")
        if not saved:
            raise ApiError(400, message)
        session.add(AuditLog(action_type="custom city anchor saved" if action == "save" else "custom city anchor deactivated",
                             table_name="custom_city_anchors", record_id=identifier, description=f"{message} By {actor['username']}."))
        session.commit()
    return JSONResponse({"message": message})


async def workspace_profile_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_workspace_profile, request, await json_payload(request, limit=8192))


def profile_values(payload):
    values = {field: payload.get(field) for field in PROFILE_FIELDS}
    if any(not isinstance(value, str) or len(value.strip()) > PROFILE_FIELDS[field] for field, value in values.items()):
        raise ApiError(400, "Check the profile fields and enter a two-letter state.")
    return values


def commit_workspace_profile(request, payload):
    actor, slug, _ = workspace_context(request)
    values = profile_values(payload)
    identifier = int(request.path_params["workspace"])
    with request.app.state.engine.begin() as connection:
        connection.execute(text("lock table public.app_users in share row exclusive mode"))
        actor = confirm_connection_access(request, connection, actor, slug)
        accounts = connection.execute(text(f"select {ACCOUNT_COLUMNS} from public.app_users")).mappings().all()
        current = next((row for row in accounts if row["id"] == actor["id"] and row["active"] == 1), None)
        if not current or not any(row["id"] == identifier for row in accessible_accounts(accounts, current["id"], current["account_role"])):
            raise ApiError(403, "You do not have access to this profile.")
        saved, message = update_user_profile(identifier, **values, connection=connection)
        if not saved:
            raise ApiError(400, message)
    return JSONResponse({"message": message})


def directory(request):
    schema = workspace_schema(request)
    config = DIRECTORIES.get(request.path_params["directory"])
    if config is None:
        raise ApiError(404, "Directory not found.")
    table, fields, order, searchable = config
    query, page = search_params(request)
    params = {"query": query, "offset": (page - 1) * 25}
    criteria = f"strpos(lower({searchable}), lower(:query)) > 0" if query else "true"
    if table == "employees" and request.query_params.get("activity") == "inactive":
        criteria += " and active is false"
    with request.app.state.engine.connect() as connection:
        count = connection.scalar(text(f'SELECT count(*) FROM "{schema}".{table} WHERE {criteria}'), params)
        rows = connection.execute(text(f"""
            SELECT {fields} FROM "{schema}".{table} WHERE {criteria}
            ORDER BY {order}, id LIMIT 25 OFFSET :offset
        """), params).mappings().all()
    return safe_json({"rows": [dict(row) for row in rows], "total": count, "page_size": 25})


async def store_import_preview(request, kind="stores"):
    from src.store_import_mapping import STORE_UPLOAD_LIMIT

    require_origin(request)
    if request.path_params["action"] not in {"preview", "apply"}:
        raise ApiError(404, "Workbook import action not found.")
    context = await run_in_threadpool(workspace_context, request)
    filename, content = await read_file(request, STORE_UPLOAD_LIMIT)
    if kind == "stores" and request.query_params.get("format") == "types":
        return await run_in_threadpool(store_types_upload, request, context, filename, content)
    return await run_in_threadpool(preview_store_upload, request, context, filename, content, kind)


def store_types_upload(request, context, filename, content):
    from src import react_store_types
    actor, slug, schema = context
    apply = request.path_params["action"] == "apply"
    try:
        changes = react_store_types.parse(filename, content)
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            result = react_store_types.review(session, changes, actor["email"] or actor["username"],
                                              apply, request.query_params.get("fingerprint"))
            if apply:
                session.commit()
            return JSONResponse(result)
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None


def ownership_review(request, session, actor, mapped, fingerprint, lock=False):
    from src.asm_ownership import workbook
    own = str(actor["id"]) == request.path_params["workspace"]
    try:
        eligible, summary = workbook(session, mapped, own and request.state.modules[modules.MAPS], lock)
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    if summary:
        # Recheck the eligible rows on apply. A request can become pending
        # without changing eligibility, but a new owner requires another scan.
        identity = [fingerprint, request.path_params["workspace"], list(eligible["store_number"]),
                    summary["existing"], summary["unclaimed"]]
        fingerprint = sha256(json.dumps(identity).encode()).hexdigest()
    return eligible, summary, fingerprint


def preview_store_upload(request, context, filename, content, kind):
    actor, slug, schema = context
    from src.store_import_mapping import inspect_workbook

    params = request.query_params
    try:
        mapping = json.loads(params.get("mapping", "{}"))
        if not isinstance(mapping, dict) or not all(isinstance(value, str) for value in mapping.values()):
            raise ValueError("Choose valid workbook column mappings.")
        preview, review, mapped = inspect_workbook(filename, content, params.get("sheet", ""), mapping, kind)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    fingerprint = sha256(content + json.dumps([kind, filename, preview["sheet"], preview["mapping"]], sort_keys=True).encode()).hexdigest()
    if request.path_params.get("action") == "apply":
        return commit_store_import(request, context, mapped, kind, fingerprint)
    preview["fingerprint"] = fingerprint
    if kind == "stores" and params.get("format") in (None, "replacement"):
        from src.react_stores import replacement_preview
        full = params.get("format") == "replacement"
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            preview["active_stores"] = session.scalar(text("select count(*) from stores where active"))
            eligible, ownership, preview["fingerprint"] = ownership_review(request,session,actor,mapped,fingerprint)
            if ownership:
                preview["ownership"] = ownership
            preview["replacement"] = replacement_preview(session, schema,
                mapped if ownership and ownership["conflicts"] else eligible, full=full)
        if full:
            import pandas as pd
            impact = preview["replacement"]
            if not impact or params.get("replacement_version") != impact["version"]:
                raise ApiError(409, "The affected stores changed. Scan the workbook again.")
            frame = pd.DataFrame(impact["rows"]).map(
                lambda cell: "'" + cell if isinstance(cell, str) and cell.lstrip().startswith(("=", "+", "-", "@")) else cell)
            return register_export(frame, "xlsx", "stores_to_deactivate")
    output = params.get("format")
    if output in {"csv", "xlsx"}:
        return register_export(review, output, f"{kind[:-1]}_import_review")
    _, page = search_params(request)
    offset = (page - 1) * 100
    preview.update(review=review.iloc[offset:offset + 100].to_dict("records"), review_page=page, review_total=len(review))
    return safe_json(preview)


def import_receipt(request, session, actor, kind):
    """Serialize a single review attempt and recover counts without storing uploaded data."""
    identifier = request.headers.get("X-Import-Attempt", "")
    if not re.fullmatch("[0-9a-f]{32}", identifier):
        raise ApiError(400, "Scan the workbook again before importing.")
    key = f"workbook receipt {actor['id']} {identifier}"
    # Receipt and import commit together in the existing workspace audit log.
    if not session.scalar(text("select pg_try_advisory_xact_lock(hashtext(:key))"), {"key": key}):
        raise ApiError(409, "Import still processing. Check its result before continuing.")
    prior = session.scalar(text("""
        select description from audit_log where table_name=:kind and action_type=:key order by id desc limit 1
    """), {"kind": kind, "key": key})
    return key, json.loads(prior) if prior else None


def workbook_result(request, kind="stores"):
    actor, _, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        _, prior = import_receipt(request, session, actor, kind)
        return JSONResponse({"receipt": prior})


def commit_store_import(request, context, mapped, kind, fingerprint):
    actor, slug, schema = context
    from src.react_employees import import_employee_workbook
    from src.react_stores import import_workbook

    params = request.query_params
    mode = params.get("mode", "fill_missing")
    if mode not in {"fill_missing", "overwrite"}:
        raise ApiError(400, "Choose a valid update mode.")
    replace = kind == "stores" and params.get("replace") == "true"
    geocode = params.get("geocode") == "true"
    if replace and params.get("confirm_replace") != "true":
        raise ApiError(400, "Confirm deactivating active stores absent from the workbook.")
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            if kind == "stores":
                mapped, ownership, fingerprint = ownership_review(request, session, actor, mapped, fingerprint, True)
                if ownership and ownership["conflicts"] and (replace or not any(mapped["store_number"])):
                    raise ApiError(409,"Review ownership conflicts before replacing the list or importing these stores.")
            if params.get("fingerprint") != fingerprint:
                raise ApiError(409, "Review the current workbook, mapping and ownership before importing.")
            key = None
            if "X-Import-Attempt" in request.headers:
                key, prior = import_receipt(request, session, actor, kind)
                if prior:
                    raise ApiError(409, "This import already completed. Check its result.")
            if kind == "employees":
                result = import_employee_workbook(session, schema, actor["username"], mapped, mode, geocode,
                                                  params.get("default_role", ""))
            else:
                result = import_workbook(session, schema, actor["username"], mapped, mode, replace, geocode,
                                         replacement_version=params.get("replacement_version"),
                                         clear_blanks=params.get("confirm_clear_blanks") == "true",
                                         create_employees=params.get("create_employees", "true") == "true")
                if ownership:
                    result["ownership"] = ownership
                    result["skipped"] += ownership["blocked_rows"]
            if key:
                from src.models import AuditLog
                summary = {field: int(result[field]) for field in ("created", "updated", "skipped")}
                summary.update(errors=len(result["errors"]), review=len(result["review"]))
                session.add(AuditLog(action_type=key, table_name=kind, description=json.dumps(summary)))
            session.commit()
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    except (DataError, IntegrityError):
        raise ApiError(409, "The workbook could not be saved. Check its values or retry after refreshing the store list.") from None
    return safe_json(result)


def store_import_patterns(request, kind="stores"):
    from src.store_import_mapping import store_patterns

    schema = workspace_schema(request)
    try:
        with request.app.state.engine.connect() as connection:
            return safe_json(store_patterns(connection, int(request.path_params["workspace"]), schema, kind,
                                            details=request.query_params.get("details") == "1"))
    except SQLAlchemyError:
        raise ApiError(503, "Saved mappings are unavailable. You can still review workbook columns manually.") from None


async def store_import_pattern_write(request, kind="stores"):
    require_origin(request)
    data = await json_payload(request, limit=8192)
    return await run_in_threadpool(commit_store_import_pattern, request, data, kind)


def commit_store_import_pattern(request, data, kind):
    from src.store_import_mapping import save_store_pattern

    actor, slug, schema = workspace_context(request)
    try:
        with request.app.state.engine.begin() as connection:
            confirm_connection_access(request, connection, actor, slug)
            storage = save_store_pattern(connection, int(request.path_params["workspace"]), schema, data.get("name"), data.get("mapping"), kind)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    except (OSError, SQLAlchemyError):
        raise ApiError(503, "Saved workbook mappings are unavailable.") from None
    return JSONResponse({"saved": True, "storage": storage})


async def recover_import_patterns(request, kind="stores"):
    from src.store_import_mapping import recover_patterns

    require_origin(request)
    data = await json_payload(request, limit=5 * 1024 * 1024 + 1024)

    def recover():
        actor, slug, schema = workspace_context(request)
        try:
            with request.app.state.engine.begin() as connection:
                confirm_connection_access(request, connection, actor, slug)
                result = recover_patterns(connection, int(request.path_params["workspace"]), schema, kind, data)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        except (OSError, SQLAlchemyError):
            raise ApiError(503, "Database mapping storage is unavailable. Nothing was restored.") from None
        return safe_json(result)

    return await run_in_threadpool(recover)


def store_import_template(request, kind="stores"):
    from src.imports import sample_employee_template, sample_store_template

    workspace_schema(request)
    if kind == "stores" and request.query_params.get("format") == "types":
        from src.react_store_types import template as types_template
        return Response(types_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="store-types.xlsx"'})
    template = sample_employee_template if kind == "employees" else sample_store_template
    return register_export(template(), "xlsx", f"{kind[:-1]}_template")


def store_import_bundled(request):
    workspace_schema(request)
    source = Path(__file__).resolve().parent.parent / "data" / "stores.csv"
    if not source.is_file():
        raise ApiError(404, "The bundled store workbook is unavailable.")
    return Response(source.read_bytes(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="stores.csv"'})


def directory_order(params, fields, default):
    field = params.get("sort", "")
    direction = params.get("direction", "asc")
    if not field:
        return default
    if field not in {key.strip() for key in fields.split(",")} or direction not in {"asc", "desc"}:
        raise ApiError(400, "Choose a valid directory sort.")
    return f"{field} {direction} nulls last, id"


def directory_mapping_status(request, session, kind):
    """Check once on directory entry. A catalog issue must not block browsing."""
    if request.query_params.get("mapping_status") != "1":
        return {}
    from src.store_import_mapping import mapping_storage_status

    try:
        with session.begin_nested():
            status = mapping_storage_status(session.connection(), kind)
    except SQLAlchemyError:
        status = "unavailable"
    return {"mapping_storage":status if status in {"database","temporary","readonly"} else "unavailable"}


def store_territory(request, payload=None):
    from src.react_stores import workspace_territory
    from src import asm_transfers

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if payload is not None:
            actor = confirm_workspace_access(request, session, actor, slug)
        action = payload.get("action") if payload is not None else "map"
        if action == "apply" and str(actor["id"]) != request.path_params["workspace"]:
            raise ApiError(403, "Only the owner can release stores from this workspace.")
        try:
            view = request.query_params.get("view", "own")
            own = str(actor["id"]) == request.path_params["workspace"]
            if not own and (view != "own" or action == "handoff"):
                raise ApiError(403, "Open your own workspace to manage ownership.")
            if action == "handoff":
                result = asm_transfers.handoff(session, actor["id"], payload)
                if payload.get("confirm") is True:
                    session.commit()
                return safe_json(result)
            if payload is None and view != "own":
                result = (asm_transfers.pending_counts(session, actor["id"]) if view == "counts"
                          else asm_transfers.directory(session, actor["id"]) if view == "transfers"
                          else asm_transfers.inventory(session, actor, view))
                return safe_json(result)
            result = workspace_territory(session, schema, actor, payload)
            if action == "download":
                return register_export(result, "xlsx", "store_handoff")
            if action == "apply":
                asm_transfers.guard_inventory(session)
                session.commit()
            return safe_json(result)
        except PermissionError as error:
            raise ApiError(403, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "The receiving inventory changed. Review again.") from None
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None


async def territory_request(request):
    require_origin(request)
    return await run_in_threadpool(store_territory, request, await json_payload(request, limit=256 * 1024))


def store_register(request):
    from src.react_stores import EXPORT_COLUMNS, store_filter_options, store_list
    from src.store_service_rules import STORE_SERVICE_TYPES

    schema = workspace_schema(request)
    query, page = search_params(request)
    params = request.query_params
    filters = {key: params.get(key, "") for key in ("city", "status", "service")}
    filters.update(query=query, activity=params.get("activity", "active"))
    if filters["activity"] not in {"active", "inactive", "all"} or any(len(value) > 120 for value in filters.values()):
        raise ApiError(400, "Choose valid store filters.")
    output = params.get("format", "")
    if output not in {"", "csv", "xlsx"}:
        raise ApiError(400, "Choose Excel or CSV.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        order = directory_order(params, EXPORT_COLUMNS + ", area, active", "store_number, id")
        data = store_list(session, filters, None if output else page, order)
        if not output:
            options = store_filter_options(session)
            options["services"] = sorted(set(options["services"]).union(STORE_SERVICE_TYPES))
            return safe_json({**data, "options": options, **directory_mapping_status(request,session,"stores")})
    return register_export(data, output, "store_list")


def employee_list(request):
    from src.react_employees import EMPLOYEE_EXPORT_COLUMNS, employee_register

    schema = workspace_schema(request)
    query, page = search_params(request)
    params = request.query_params
    filters = {key: params.get(key, "") for key in ("role", "team")}
    filters.update(query=query, activity=params.get("activity", "all"))
    output = params.get("format", "")
    if filters["activity"] not in {"all", "active", "inactive"} or any(len(value) > 120 for value in filters.values()):
        raise ApiError(400, "Choose valid employee filters.")
    if output not in {"", "csv", "xlsx"}:
        raise ApiError(400, "Choose Excel or CSV.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        order = directory_order(params, EMPLOYEE_EXPORT_COLUMNS + ", drop_ship_store, inactive_reason, updated_at",
                                "active desc, full_name, id")
        data = employee_register(session, filters, None if output else page, order)
        if not output:
            data.update(directory_mapping_status(request,session,"employees"))
    return register_export(data, output, "employees") if output else safe_json(data)


def register_export(data, output, filename):
    from src.exports import csv_bytes, excel_bytes

    encoder, media_type = ((csv_bytes, "text/csv") if output == "csv" else (
        excel_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    return Response(encoder(data), media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}.{output}"'})


def directory_summary(request, *, store):
    from src.react_daily import summary
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        owner = confirm_workspace_access(request, session, actor, slug)["id"]
        return safe_json(summary(session, schema, owner, request.state.modules,
                                 request.path_params["record"], store=store))


def store_detail(request):
    if request.query_params.get("summary") == "1":
        return directory_summary(request, store=True)

    from src.react_stores import details

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        value = details(session, request.path_params["record"])
    if value is None:
        raise ApiError(404, "Store not found.")
    return safe_json(value)


def store_related_records(request):
    from src.react_stores import RELATED_RECORDS, related_records

    schema = workspace_schema(request)
    _, page = search_params(request)
    kind = request.path_params["kind"]
    if kind not in {*RELATED_RECORDS, "files"}:
        raise ApiError(404, "Store records not found.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        value = related_records(session, request.path_params["record"], kind, page)
    if value is None:
        raise ApiError(404, "Store not found.")
    return safe_json(value)


def store_attachment_download(request):
    from src.models import Store

    schema = workspace_schema(request)
    identifier = request.path_params["record"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if session.get(Store, identifier) is None:
            raise ApiError(404, "Store not found.")
        item = workflows.attachment_content(session, "stores", identifier, request.path_params["attachment"])
        return attachment_response(item)


async def store_form_write(request):
    require_origin(request)
    return await run_in_threadpool(process_store_form, request, await json_payload(request, limit=48 * 1024))


async def store_coordinate_lookup(request):
    require_origin(request)
    return await run_in_threadpool(process_store_form, request, await json_payload(request), True)


def process_store_form(request, payload, locate=False):
    from src import react_stores
    from src.asm_ownership import inspect_group, ensure_inventory, key

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            if locate:
                return JSONResponse(react_stores.lookup_coordinates(session, payload))
            before = inspect_group(session, True)
            if before and not request.path_params.get("record"):
                from src.imports import clean_store_number
                raw = payload.get("store_number")
                number = key(clean_store_number(raw)) if isinstance(raw,str) and len(raw)<=80 else None
                if number and (before.owners.get(number) or before.open.get(number)):
                    raise territories.TerritoryConflict("Store already owned or reserved. Check ASM Ownership and Pending Transfers.")
                inactive = before.local.get(number, [])
                if inactive:
                    previous = inactive[0]["store_number"]
                    if len(inactive)>1 or clean_store_number(previous)!=previous:
                        raise territories.TerritoryConflict("Review the existing inactive records before reactivating this number.")
                    payload = dict(payload, store_number=previous)
            result = react_stores.save(session, payload, actor["email"] or actor["username"], request.path_params.get("record"))
            from src.asm_transfers import guard_inventory
            guard_inventory(session)
            ensure_inventory(session, before)
            if result is None:
                raise ApiError(404, "Store not found.")
            session.commit()
        except (territories.TerritoryConflict, IntegrityError) as error:
            message = str(error) if isinstance(error, territories.TerritoryConflict) else "This store could not be saved because it conflicts with an existing record."
            raise ApiError(409, message) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


async def undo_write(request):
    require_origin(request)
    return await run_in_threadpool(workspace_undo, request, await json_payload(request))


def confirm_workspace_access(request, session, actor, slug):
    return confirm_connection_access(request, session.connection(), actor, slug)


def confirm_connection_access(request, connection, actor, slug=None):
    """Recheck and lock only the account path that authorizes this transaction."""
    connection.execute(text("set local lock_timeout = '2s'"))
    current = locked_session_user(connection, request.cookies.get(COOKIE))
    if not current or current["id"] != actor["id"]:
        raise ApiError(401, "Sign in to continue.")
    if current["account_role"] != actor["account_role"]:
        raise ApiError(403, "Your permissions changed. Reload the workspace.")
    load_module_choices(request, connection, current)
    check_modules(request, request.state.modules, request.state.hidden_modules)
    if "workspace" not in request.path_params:
        return current
    workspace = int(request.path_params["workspace"])
    key = workspace
    chain = []
    seen = set()
    while key and key not in seen:
        account = connection.execute(text("""
            select id, account_slug, manager_user_id from public.app_users where id=:key for share
        """), {"key": key}).mappings().first()
        if not account or (key == workspace and account["account_slug"] != slug):
            raise ApiError(403, "The selected workspace changed. Reload the workspace.")
        chain.append(account)
        seen.add(key)
        if current["account_role"] != "Manager" or key == current["id"]:
            break
        key = account["manager_user_id"]
    if not any(row["id"] == workspace for row in accessible_accounts(chain, current["id"], current["account_role"])):
        raise ApiError(403, "You no longer have access to this workspace.")
    return current


def workspace_undo(request, payload=None):
    from src.react_undo import latest
    from src.asm_ownership import inspect_group, ensure_inventory

    actor, slug, schema = workspace_context(request)
    if payload is not None and payload.get("confirmation") != "UNDO":
        raise ApiError(400, "Type UNDO to confirm.")
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            if payload is not None:
                actor = confirm_workspace_access(request, session, actor, slug)
            export = request.query_params.get("recovery") if payload is None else None
            schedule = None
            if "prior_run" in request.query_params:
                run = request.query_params["prior_run"]
                owners = request.query_params.get("owners_version", "")
                if (payload is not None or not re.fullmatch(r"[1-9][0-9]{0,9}", run) or int(run) > 2147483647
                        or not re.fullmatch(r"[0-9a-f]{64}", owners)):
                    raise ApiError(400, "Choose a saved schedule from the assignment review.")
                schedule = (int(run), owners)
            comparison = None
            if "comparison" in request.query_params:
                status = request.query_params.get("status", "")
                if payload is not None or export is not None or status not in ("", "Changed", "Same", "Unmatched"):
                    raise ApiError(400, "Choose a valid PMT comparison.")
                section = request.query_params.get("section", "assignments")
                if section not in ("assignments", "orders", "events") or (section != "assignments" and status):
                    raise ApiError(400, "Choose a valid recovery section.")
                comparison = (section, request.query_params["comparison"], *search_params(request), status)
            before = inspect_group(session, True) if payload is not None else None
            result = latest(session, schema, actor, payload, slug=slug, export=export, comparison=comparison,
                            schedule=schedule)
            if export is not None:
                name = export.split("-", 1)[0]
                return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                headers={"Content-Disposition": f'attachment; filename="prior_{name}_{int(export.split("-")[-1])}.xlsx"'})
            if payload is not None:
                from src.asm_transfers import guard_inventory
                guard_inventory(session)
                ensure_inventory(session, before)
                session.commit()
    except PermissionError as error:
        raise ApiError(403, str(error)) from None
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    except (SQLAlchemyError, ValueError, TypeError):
        raise ApiError(409, "The workspace is busy or linked records prevent restoration. No changes were made.") from None
    return safe_json(result)


def missing_employee_homes(request):
    from src.react_employees import missing_home_query, home_candidate
    from src.models import Employee

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        rows = session.scalars(missing_home_query().order_by(Employee.full_name, Employee.id))
        return safe_json({"rows": [home_candidate(row) for row in rows]})


async def employee_home_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_home, request, await json_payload(request))


def commit_employee_home(request, payload):
    from src.react_employees import repair_home

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = repair_home(session, actor["username"], request.path_params["record"], payload)
            session.commit()
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return safe_json(result)


def employee_profile(request):
    if request.query_params.get("summary") == "1" and "record" in request.path_params:
        return directory_summary(request, store=False)

    from src.react_employees import employee_form

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        data = employee_form(session, request.path_params.get("record"))
    if data is None:
        raise ApiError(404, "Employee not found.")
    return safe_json(data)


async def employee_status_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_status, request, await json_payload(request, limit=12 * 1024))


def employee_pmt_preview(request):
    from src.pmt_redistribution import pmt_removal_workbook
    from src.react_employees import pmt_transfer

    schema = workspace_schema(request)
    identifier = request.path_params["record"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            preview, summary, key = pmt_transfer(session, identifier, request.query_params)
            runs = []
            if all(request.state.modules[name] for name in (modules.RECONCILE, modules.PUBLISHED, modules.PMT)):
                from src.pmt_schedule_reader import published_pmt_impacts
                affected = published_pmt_impacts(session, employee=identifier)
                by_run = {r["run"]:dict(id=r["run"],run_name=r["run_name"],cycle_start=r["cycle_start"])
                          for r in affected}
                runs = sorted(by_run.values(),key=lambda r:(r["cycle_start"],r["id"]),reverse=True)
        except LookupError as error:
            raise ApiError(404, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if request.query_params.get("format") == "xlsx":
        return Response(pmt_removal_workbook(preview, summary),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="pmt_reassignment_{identifier}.xlsx"'})
    return safe_json({"rows": workflows.json_records(preview), "summary": workflows.json_records(summary), "preview": key, "runs": runs})


async def employee_pmt_apply(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_pmt_transfer, request, await json_payload(request, limit=12 * 1024))


def commit_employee_pmt_transfer(request, payload):
    from src.react_employees import pmt_transfer

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = pmt_transfer(session, request.path_params["record"], payload, actor["username"])
            session.commit()
        except LookupError as error:
            raise ApiError(404, str(error)) from None
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "Related assignments changed. Refresh the PMT preview and try again.") from None
    return JSONResponse(result)


async def employee_delete(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_status, request, await json_payload(request, limit=2048), True)


def commit_employee_status(request, payload, delete=False):
    from src.react_employees import change_employee_status, delete_inactive_employee

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            change = delete_inactive_employee if delete else change_employee_status
            result = change(session, request.path_params["record"], payload, actor["username"])
            if result is None:
                raise ApiError(404, "Employee not found.")
            session.commit()
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "Related records prevent this employee change.") from None
        except SQLAlchemyError:
            raise ApiError(409, "The workspace could not be updated. Refresh and retry the employee change.") from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


def employee_teams(request):
    from src.react_employees import list_teams

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(list_teams(session, calibration=request.query_params.get("calibration") == "1"))


async def employee_team_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_team, request, await json_payload(request, limit=16 * 1024))


def commit_employee_team(request, payload):
    from src.react_employees import save_team

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = save_team(session, request.path_params.get("record"), payload, actor["username"])
            if result is None:
                raise ApiError(404, "Team not found.")
            session.commit()
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "That team name is already in use.") from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


async def employee_profile_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_profile, request, await json_payload(request, limit=48 * 1024))


def commit_employee_profile(request, payload):
    from src.react_employees import save_profile

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = save_profile(session, request.path_params.get("record"), payload, actor["username"])
            if result is None:
                raise ApiError(404, "Employee not found.")
            session.commit()
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "The employee number is already in use, or an assignment changed.") from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


def search_params(request):
    query = request.query_params.get("q", "").strip()
    try:
        page = int(request.query_params.get("page", "1"))
    except ValueError:
        raise ApiError(400, "Invalid page.") from None
    if len(query) > 120 or not 1 <= page <= 10000:
        raise ApiError(400, "Invalid search or page.")
    return query, page


DIRECTORY_EDITS = {
    "employees": {"phone": 50},
    "stores": {"store_name": 200},
}


async def directory_edit(request):
    require_origin(request)
    return await run_in_threadpool(edit_record, request, await json_payload(request))


def edit_record(request, data):
    actor, slug, schema = workspace_context(request)
    directory_name = request.path_params["directory"]
    fields = DIRECTORY_EDITS.get(directory_name)
    changes = data.get("changes")
    if not fields or not isinstance(changes, dict) or not changes or not changes.keys() <= fields.keys():
        raise ApiError(400, "Choose supported fields to edit.")
    if any(not isinstance(value, str) or len(value.strip()) > fields[key] for key, value in changes.items()):
        raise ApiError(400, "One or more values exceed their allowed length.")
    try:
        version = datetime.fromisoformat(data["version"])
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "A current record version is required.") from None
    assigns = ", ".join(f"{key} = :{key}" for key in changes)
    params = {key: value.strip() or None for key, value in changes.items()}
    identifier = request.path_params["record"]
    engine = request.app.state.engine
    with workflows.workspace_session(engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        connection = session.connection()
        updated = connection.scalar(text(f"""
            update "{schema}".{directory_name} set {assigns}, updated_at = timezone('UTC', clock_timestamp())
            where id = :id and updated_at = :version returning id
        """), {**params, "id": identifier, "version": version})
        if updated is None:
            raise ApiError(409, "This record changed. Reload it and review the latest values before saving.")
        connection.execute(text(f"""
            insert into "{schema}".audit_log (action_type, table_name, record_id, description, created_at)
            values ('React directory edited', :table, :id, :description, timezone('UTC', now()))
        """), {"table": directory_name, "id": identifier,
               "description": f"Account #{actor['id']} edited {', '.join(sorted(changes))}"})
        session.commit()
    return JSONResponse({"ok": True})


def dashboard_card(request):
    from src.dashboard_details import dashboard_card_rows

    schema = workspace_schema(request)
    search, page = search_params(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            return safe_json(dashboard_card_rows(session, request.path_params["metric"], date.today(), search, page))
        except ValueError as error:
            raise ApiError(400, "Choose an available dashboard metric.") from error


def dashboard_details(request):
    from src.dashboard_details import dashboard_followups, dashboard_health, dashboard_progress, dashboard_today
    from src.react_reports import workspace_query

    schema = workspace_schema(request)
    query, page = search_params(request)
    section = request.path_params["section"]
    params = request.query_params
    views = {
        "health": (dashboard_health, ("weekend", "duplicates", "inactive", "coordinates", "unassigned", "balance")),
        "today": (dashboard_today, ("stops", "week", "deferred_week", "off")),
        "followups": (dashboard_followups, ("open", "overdue", "reschedule")),
        "progress": (dashboard_progress, ("deferred",)),
    }
    if section not in views:
        raise ApiError(404, "Dashboard section unavailable.")
    load, keys = views[section]
    selected = params.get("table", keys[0])
    if selected not in keys:
        raise ApiError(400, "Choose a dashboard table.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        tables = load(workspace_query(session), date.today())
    frame = tables[keys.index(selected)]
    kind = params.get("format")
    if kind:
        if selected != "deferred" or kind not in ("xlsx", "csv"):
            raise ApiError(400, "Choose a deferred work order export.")
        mime = "text/csv" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(react_attendance.managed_download(frame, kind), media_type=mime, headers={
            "Content-Disposition": f"attachment; filename=available_deferred_work_orders.{kind}",
        })
    response = {"counts": {key: len(table) for key, table in zip(keys, tables)
                           if request.state.modules[modules.DASHBOARD_TABLES[key]]}}
    if section == "health":
        response["gap"] = tables[6] if request.state.modules[modules.MAPS] else None
        response["issues"] = sum(response["counts"].get(key, 0) for key in keys[:-1])
    if section == "progress":
        response["progress"] = workflows.json_records(tables[1])
    if query:
        visible = frame.drop(columns=["id"], errors="ignore")
        frame = frame[visible.astype(str).apply(
            lambda column: column.str.contains(query, case=False, regex=False)).any(axis=1)]
    sort = params.get("sort")
    if sort:
        if sort == "id" or sort not in frame.columns:
            raise ApiError(400, "Choose a visible sort field.")
        frame = frame.sort_values(sort, ascending=params.get("direction") != "desc", kind="stable")
    response.update(total=len(frame), columns=[col for col in frame.columns if col != "id"],
                    rows=workflows.json_records(frame.iloc[(page - 1) * 25:page * 25]))
    return JSONResponse(response)


async def dashboard_stop_removal(request):
    require_origin(request)
    return await run_in_threadpool(review_dashboard_removal, request, await json_payload(request, limit=2048))


def review_dashboard_removal(request, data):
    from src.react_undo import track_schedule_changes
    from src.models import AuditLog, DeferredWorkOrder, Schedule, ScheduleItem
    from src.scheduler import release_deferred_order

    actor, slug, schema = workspace_context(request)
    item_id = data.get("id")
    save = data.get("action") == "remove"
    if type(item_id) is not int or item_id < 1 or data.get("action") not in ("review", "remove"):
        raise ApiError(400, "Select a stop from today’s schedule.")
    if save and data.get("confirmation") != "DELETE":
        raise ApiError(400, "Type DELETE to confirm removal.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            item = session.get(ScheduleItem, item_id)
            if not item or item.schedule_date != date.today():
                raise ApiError(409, "This stop is no longer on today’s schedule.")
            pmt = item.work_type == "PMT"
            schedule = session.get(Schedule, item.schedule_id, with_for_update=save and not pmt)
            if not schedule or (schedule.status or "").lower() in {"archived", "snapshot", "historical", "deleted"}:
                raise ApiError(409, "Historical schedules are read-only.")
            order = session.get(DeferredWorkOrder, item.deferred_work_order_id, with_for_update=save) if item.deferred_work_order_id else None
            if save and not pmt:
                item = session.get(ScheduleItem, item_id, with_for_update=True, populate_existing=True)
            if (not item or item.schedule_id != schedule.id or item.schedule_date != date.today()
                    or (item.work_type == "PMT") != pmt):
                raise ApiError(409, "This stop changed. Review it again.")
            if not pmt and item.pmt_schedule_run_id is not None:
                raise ApiError(409, "Review this inconsistent PMT link in Schedule reconciliation.")
            if (item.status or "").strip().lower() in {"completed", "complete", "archived", "deleted", "removed"}:
                raise ApiError(409, "Completed and historical stops are protected.")
            if item.deferred_work_order_id != (order.id if order else None):
                raise ApiError(409, "The linked order changed. Review it again.")
            if order:
                other = session.execute(text("""
                    select 1 from schedule_items where deferred_work_order_id=:order and id<>:item
                    and status not in ('Cancelled','Skipped','Archived') limit 1
                """), {"order": order.id, "item": item_id}).first()
                if pmt or order.status != "Assigned" or other or order.assigned_date != item.schedule_date:
                    raise ApiError(409, "Review the linked order in Deferred Work Orders before changing this stop.")
            plan = None
            if pmt:
                if not item.pmt_schedule_run_id:
                    raise ApiError(409, "Review this unlinked PMT stop in Schedule reconciliation.")
                route = react_pmt_manage.route(session, item.pmt_schedule_run_id)
                plan = {"version": route["version"], "edits": [{"id": item_id, "remove": True}]}
                changes = react_pmt_manage.change(session, item.pmt_schedule_run_id, plan, actor["username"], save=False)
                plan.update(signature=changes["signature"], confirm=True)
            row = session.execute(text("""
                select s.store_number, e.full_name, t.team_name from schedule_items si
                left join stores s on s.id=si.store_id left join employees e on e.id=si.employee_id
                left join teams t on t.id=si.team_id where si.id=:id
            """), {"id": item_id}).mappings().one_or_none()
            if row is None:
                raise ApiError(409, "This stop is no longer on today’s schedule.")
            review = {**row, "schedule": schedule.schedule_name, "service": item.work_type,
                      "date": item.schedule_date.isoformat(), "stop": item.sequence_number, "status": item.status,
                      "release": bool(order), "work_order": order.work_order_number if order else None}
            fingerprint = [actor["id"], schema, item_id, schedule.id, str(schedule.updated_at),
                           [str(getattr(item, column.key)) for column in ScheduleItem.__table__.columns],
                           str(order.updated_at) if order else None, review, plan]
            signature = sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
            if not save:
                return JSONResponse({**review, "signature": signature})
            if data.get("signature") != signature:
                raise ApiError(409, "The schedule changed. Review the stop again.")
            if pmt:
                react_pmt_manage.change(session, item.pmt_schedule_run_id, plan, actor["username"], save=True)
            else:
                track_schedule_changes(session, "Remove stop from today’s schedule")
                if order:
                    release_deferred_order(order)
                session.delete(item)
                session.add(AuditLog(action_type="schedule item deleted from dashboard", table_name="schedule_items",
                                     record_id=item_id, description=f"{actor['username']} removed a stop on {review['date']}."))
                session.commit()
            return JSONResponse({"message": "Stop removed from today’s schedule."})
        except (territories.TerritoryConflict, ValueError) as error:
            raise ApiError(409, str(error)) from None
        except IntegrityError:
            raise ApiError(409, "Related records prevent this removal.") from None


def dashboard_readiness(request):
    schema = workspace_schema(request)
    enabled = request.state.modules
    if not (enabled[modules.PMT] or enabled[modules.REPORTS]):
        raise ApiError(403, "PMT planning and weekly reporting are disabled.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return JSONResponse(workflows.dashboard_readiness(
            session, pmt=enabled[modules.PMT], carryover=enabled[modules.CARRYOVER], reports=enabled[modules.REPORTS],
        ))


def pmt_dashboard(request):
    _, slug, schema = workspace_context(request)
    scope = request.query_params.get("scope", "original")
    if scope not in ("current", "original"):
        raise ApiError(400, "Choose a PMT schedule scope.")
    month = request.query_params.get("month") or date.today().strftime("%Y-%m")
    try:
        start = date.fromisoformat(month + "-01")
    except ValueError:
        raise ApiError(400, "Choose a valid month.") from None
    if not 1900 <= start.year <= 9998:
        raise ApiError(400, "Choose a valid month.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if "travel" in request.query_params:
            return safe_json(workflows.recorded_travel(session, slug, start))
        if "stops" in request.query_params:
            search, page = search_params(request)
            try:
                return safe_json(workflows.pmt_dashboard_stops(
                    session, start, scope, request.query_params.get("employee", ""),
                    request.query_params["stops"], search, page,
                ))
            except ValueError as error:
                raise ApiError(400, str(error)) from None
        return JSONResponse(workflows.pmt_dashboard_summary(
            session, start, scope, carryover=request.state.modules[modules.CARRYOVER],
        ))


async def weekly_pm_report_upload(request):
    from src.react_reports import PM_UPLOAD_LIMIT

    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, payload = await read_file(request, PM_UPLOAD_LIMIT)
    return await run_in_threadpool(process_weekly_pm_report_upload, request, context, filename, payload)


def process_weekly_pm_report_upload(request, context, filename, payload):
    actor, slug, schema = context
    from src.react_reports import import_weekly_pm

    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = import_weekly_pm(session, filename, payload, request.query_params, actor["username"])
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


def limit_reports(options, choices):
    available = [name for name in options["types"] if choices.get(modules.REPORT_MODULES.get(name), True)]
    return {**options, "types": available,
            "groups": [key for key in options["groups"] if choices.get(modules.WORK_MODULES.get(key), True)],
            "guides": {name: options["guides"][name] for name in available},
            "templates": {key: value for key, value in options["templates"].items() if value[0] in available}}


def reports_options(request):
    from src import react_reports

    actor, _, schema = workspace_context(request)
    scope = request.query_params.get("scope", "workspace")
    engine = request.app.state.engine
    if scope == "managed":
        query, unavailable, _ = managed_reports_query(engine, actor, request)
        return JSONResponse({**limit_reports(react_reports.properties(query, managed=True), request.state.modules), "unavailable": unavailable})
    if scope != "workspace":
        raise ApiError(400, "Choose a valid report scope.")
    with workflows.workspace_session(engine, schema) as session:
        return JSONResponse({**limit_reports(react_reports.properties(react_reports.workspace_query(session)), request.state.modules), "unavailable": []})


def managed_reports_query(engine, actor, request):
    from src import react_reports

    if actor["account_role"] not in {"Manager", "Admin"}:
        raise ApiError(403, "Only managers and administrators can report across managed workspaces.")
    allowed, root = managed_register_scope(request, actor, allowed_accounts(engine, actor))
    with engine.connect() as connection:
        profile = connection.execute(text("""
            select id, to_jsonb(u)->>'position_title' as position_title, to_jsonb(u)->>'s_number' as s_number,
                   to_jsonb(u)->>'city' as city, to_jsonb(u)->>'state' as state, to_jsonb(u)->>'zip_code' as zip_code
            from public.app_users u where id = any(:ids)
        """), {"ids": [row["id"] for row in allowed]}).mappings()
        by_id = {row["id"]: dict(row) for row in profile}
    return react_reports.managed_query(engine, [{**row, **by_id.get(row["id"], {})} for row in allowed], root)


async def reports_generate(request):
    require_origin(request)
    return await run_in_threadpool(process_reports, request, await json_payload(request, limit=16 * 1024))


def process_reports(request, body):
    from src import react_reports, report_builder

    actor, slug, schema = workspace_context(request)
    report_module = modules.REPORT_MODULES.get(str(body.get("type")))
    group = modules.WORK_MODULES.get(str(body.get("work_group")))
    if group and not request.state.modules[group]:
        raise ApiError(403, f"{group} is currently disabled by an administrator.")
    if report_module and not request.state.modules[report_module]:
        raise ApiError(403, f"{report_module} is currently disabled by an administrator.")
    format_name = request.path_params["operation"]
    if format_name not in {"preview", "detail", "xlsx", "pdf", "csv"}:
        raise ApiError(404, "Choose a supported report action.")
    scope = body.get("scope", "workspace")
    if scope not in {"workspace", "managed"}:
        raise ApiError(400, "Choose a valid report scope.")
    engine = request.app.state.engine
    name = actor["email"] or actor["username"]
    try:
        if scope == "managed":
            query, unavailable, manager_data = managed_reports_query(engine, actor, request)
            label = "Managed workspaces"
            if request.query_params.get("reporting_manager"):
                label += " · Manager #" + request.query_params["reporting_manager"]
            report = react_reports.generate(query, body, actor=name, label=label,
                                            rollup=True, manager_data=manager_data, availability=request.state.modules)
            if unavailable:
                report["insights"].append("Reporting data was unavailable for " + ", ".join(unavailable) + ".")
        else:
            with workflows.workspace_session(engine, schema) as session:
                report = react_reports.generate(react_reports.workspace_query(session), body, actor=name, label=slug,
                                                availability=request.state.modules)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    if format_name != "preview" and "revision" in body and body["revision"] != react_reports.report_revision(report):
        raise ApiError(409, "The report data changed. Generate the report again before continuing.")
    if format_name == "detail":
        try:
            return safe_json(react_reports.report_detail(report, body.get("table"), body.get("page")))
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if format_name == "preview":
        return safe_json(react_reports.preview(report))
    if format_name == "csv":
        from src.schedule_views import report_bytes

        frame = next((table for table in report["tables"].values() if not table.empty), None)
        if frame is None:
            raise ApiError(400, "This report has no detail to export.")
        filename = report_builder.report_filename(report, format_name)
        return Response(report_bytes(frame, "csv", report["title"]), media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        })
    if format_name == "xlsx":
        content, mime = report_builder.formatted_excel_bytes(report), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content, mime = report_builder.pdf_report_bytes(report), "application/pdf"
    filename = report_builder.report_filename(report, format_name)
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def weather_forecast(request):
    from sqlalchemy import inspect
    import pandas as pd
    from src.pmt_schedule_reader import read_query
    from src.react_weather import SORT_DIRECTIONS, SORT_OPTIONS, dashboard_weather, weather_window
    from src.schedule_views import report_bytes
    from src.weather import brand_weather_team_query

    actor, _, schema = workspace_context(request)
    params = request.query_params
    scope = params.get("scope", "workspace")
    alerts = params.get("view") == "alerts"
    # The original dashboard includes every active Other team. The Weather page
    # normally includes only Other teams with assigned Brand stores.
    team_sql = brand_weather_team_query()
    if alerts or params.get("coverage") == "dashboard":
        team_sql = """select id, team_name, team_type, city, state, active from teams
                      where active is true and team_type in ('Brand Enhancement', 'Other') order by team_name"""
    engine = request.app.state.engine
    allowed = allowed_accounts(engine, actor)
    if scope == "managed":
        if actor["account_role"] not in {"Manager", "Admin"}:
            raise ApiError(403, "Only managers and administrators can view managed weather.")
        permitted, root = managed_register_scope(request, actor, allowed)
        accounts = [row for row in permitted if row["id"] != root]
    elif scope == "workspace":
        accounts = [row for row in allowed if str(row["id"]) == request.path_params["workspace"]]
    else:
        raise ApiError(400, "Choose a valid weather scope.")
    snow = params.get("view") == "snow"
    if snow:
        days = params.get("days", "7")
        if days not in {str(i) for i in range(1, 15)}:
            raise ApiError(400, "Choose a snow outlook from 1 to 14 days.")
    stores, teams, unavailable = [], [], []
    for row in accounts:
        label = row.get("_area_label") or " ".join(filter(None, [row["first_name"], row["last_name"]])) or row["username"]
        if not row["account_slug"]:
            unavailable.append(label)
            continue
        selected = schema if scope == "workspace" else _safe_identifier("fp_" + row["account_slug"])
        with workflows.workspace_session(engine, selected) as session:
            required = {"stores"} if snow else {"teams", "stores"}
            if not required.issubset(inspect(session.connection()).get_table_names(schema=selected)):
                unavailable.append(label)
                continue
            if snow:
                records = session.execute(text("""
                    select store_number, address, city, state, latitude, longitude
                    from stores where active is true order by state, city, store_number
                """)).mappings()
                stores.extend(dict(record, owner=label) for record in records)
                continue
            frame = read_query(team_sql, session=session)
        frame["Managed Area"] = label
        teams.append(frame)
    if snow:
        from starlette.responses import StreamingResponse
        from src.react_snow import snow_results
        return StreamingResponse(snow_results(stores, unavailable, int(days)), media_type="application/x-ndjson",
                                 headers={"X-Accel-Buffering": "no"})
    try:
        teams = pd.concat(teams, ignore_index=True) if teams else pd.DataFrame()
        risk = {}
        frame, options, errors, hourly = weather_window(
            teams, {} if alerts else params, summary=None if alerts or params.get("format") else risk,
        )
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    if alerts:
        rows, summary = dashboard_weather(frame, teams)
        return JSONResponse({**summary, "rows": workflows.json_records(rows),
                             "failures": len(errors), "unavailable": unavailable})
    format_name = params.get("format")
    if format_name:
        if format_name not in {"xlsx", "csv"}:
            raise ApiError(400, "Choose Excel or CSV.")
        mime = "text/csv" if format_name == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(report_bytes(frame, format_name, "Weather forecast"), media_type=mime, headers={
            "Content-Disposition": f'attachment; filename="filtered-weather.{format_name}"',
        })
    totals = {str(label): int(count) for label, count in frame["Severity"].value_counts().items()}
    return JSONResponse({
        "rows": workflows.json_records(frame), "options": options, "errors": errors, "unavailable": unavailable,
        "hourly": workflows.json_records(hourly) if isinstance(hourly, pd.DataFrame) else [],
        "sorts": SORT_OPTIONS, "directions": SORT_DIRECTIONS, "totals": totals, "risk": risk,
    })


async def review_past_stops(request):
    require_origin(request)
    return await run_in_threadpool(past_stop_batch, request, await json_payload(request, limit=8192))


def past_stop_batch(request, data):
    from src.database import past_scheduled_items, auto_complete_schedule_items
    from src.models import AuditLog, Employee, Schedule, ScheduleItem, Store, Team

    actor, slug, schema = workspace_context(request)
    service = {"bet": "Brand Enhancement", "calibration": "Calibration"}.get(str(data.get("group")))
    page = data.get("page", 1)
    if not service or type(page) is not int or not 1 <= page <= 1000000:
        raise ApiError(400, "Choose a valid service and page.")
    save = "selected" in data
    selected = data.get("selected")
    if save and (data.get("confirmed") is not True or not isinstance(selected, list)
                 or not 1 <= len(selected) <= 25 or any(type(key) is not int for key in selected)
                 or len(set(selected)) != len(selected)):
        raise ApiError(400, "Select and confirm completed stops from one page.")
    today = date.today()
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        statement = (past_scheduled_items(today)
            .join(Schedule, Schedule.id == ScheduleItem.schedule_id)
            .outerjoin(Employee, Employee.id == ScheduleItem.employee_id)
            .outerjoin(Team, Team.id == ScheduleItem.team_id)
            .outerjoin(Store, Store.id == ScheduleItem.store_id)
            .where(Schedule.status == "Published", ScheduleItem.work_type == service,
                   ScheduleItem.pmt_schedule_run_id.is_(None), ScheduleItem.deferred_work_order_id.is_(None))
            .add_columns(Schedule.schedule_name, Store.store_number, Employee.full_name, Team.team_name)
            .order_by(ScheduleItem.schedule_date, ScheduleItem.id).limit(26).offset((page - 1) * 25))
        if save:
            session.execute(text("set local lock_timeout = '2s'"))
            statement = statement.with_for_update(of=[Schedule, ScheduleItem])
        results = session.execute(statement).all()
        rows = [dict(id=item.id, date=item.schedule_date.isoformat(), plan=plan, store=store,
                     technician=person, team=team, status=item.status, notes=item.completion_notes,
                     order=item.sequence_number)
                for item, plan, store, person, team in results[:25]]
        revisions = [(i.schedule_id, i.employee_id, i.team_id, i.store_id, str(i.updated_at))
                     for i, *_ in results[:25]]
        version = sha256(json.dumps([schema, service, page, rows, revisions]).encode()).hexdigest()
        if not save:
            return JSONResponse({"rows": rows, "more": len(results) > 25, "version": version})
        if data.get("version") != version or not set(selected) <= {row["id"] for row in rows}:
            raise ApiError(409, "This list changed. Refresh and review the stops again.")
        track_schedule_changes(session, service + " past stop completion")
        count = auto_complete_schedule_items(session, today, reviewed_ids=selected)
        if count != len(selected):
            raise ApiError(409, "The selected stops changed. Review again.")
        session.add(AuditLog(action_type="schedule items completed", table_name="schedule_items",
                             description=f"{actor['username']} confirmed {service} stops {sorted(selected)}"))
        session.commit()
    return JSONResponse({"completed": count})


def combined_schedule(request):
    from src import schedule_views
    from src.pmt_schedule_reader import read_query

    schema = workspace_schema(request)
    params = request.query_params
    view = params.get("group", "all")
    format_name = params.get("format")
    term = params.get("search", "").strip()
    order = params.get("order", "")
    sort_fields = ({"store": "Store Number", "city": "City", "state": "State", "owner": "PMT Technician"}
                   if view == "all" else
                   {"store": "store_number", "city": "city", "state": "state", "date": "schedule_date",
                    "owner": "team_name" if view == "bet" else "technician", "status": "status"})
    if len(term) > 120 or (order and order not in sort_fields):
        raise ApiError(400, "Choose a valid sort and search up to 120 characters.")

    def review(rows):
        if term and not rows.empty:
            matches = None
            for column in rows.columns:
                if column == "id" or column.endswith("_id"):
                    continue
                found = rows[column].astype("string").str.contains(term, case=False, regex=False, na=False)
                matches = found if matches is None else matches | found
            rows = rows.loc[matches]
        if order and not rows.empty:
            rows = rows.sort_values(sort_fields[order], ascending=params.get("descending") != "true", kind="stable")
        return rows
    if view not in {"all", *schedule_views.WORK_GROUPS} or format_name not in {None, "csv", "xlsx", "pdf"}:
        raise ApiError(400, "Choose a supported schedule view and export format.")
    if params.get("exceptions") == "true":
        if view == "all" or format_name:
            raise ApiError(400, "Choose a service to review schedule exceptions.")
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            frame = schedule_views.agenda(
                partial(read_query, session=session), schedule_views.WORK_GROUPS[view], exception_register=True,
            )
        return JSONResponse({"rows": workflows.json_records(review(frame))})
    today = date.today()
    try:
        start, end = workflows.date_range(params.get("start"), params.get("end"))
        start = start or today - timedelta(days=today.weekday())
        end = end or start + timedelta(days=6)
        if not 0 <= (end - start).days <= 370:
            raise ValueError
    except ValueError:
        raise ApiError(400, "Choose an ordered date range up to one year.") from None
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        query = partial(read_query, session=session)
        if view == "all":
            frame = schedule_views.build_all_in_one_schedule(
                start, end, "All active stores" if params.get("active") == "true" else "Stores with any schedule in range",
                query=query, current_only=True,
            )
            filters = {}
            frame = review(frame)
            totals = {label: int(frame[column].fillna("").ne("").sum()) for label, column in
                      [("pmt", "PMT Service Month"), ("bet", "Brand Enhancement Date"), ("calibration", "Calibration Date")]}
        else:
            scheduler = {"pmt": modules.PMT, "bet": modules.BET, "calibration": "Calibration"}[view]
            frame = schedule_views.agenda(query, schedule_views.WORK_GROUPS[view], start, end,
                                          editor=not format_name and request.state.modules[scheduler])
            filters = {
                key: [{"value": str(int(identifier)), "label": name} for identifier, name in
                      sorted(frame[[identifier_key, name_key]].dropna().drop_duplicates().itertuples(index=False, name=None),
                             key=lambda item: (item[1].casefold(), item[0]))]
                for key, identifier_key, name_key in [("team", "team_id", "team_name"), ("employee", "employee_id", "technician")]
            }
            filters["status"] = sorted(str(status) for status in frame["status"].dropna().unique())
            for query_key, column in [("team", "team_id"), ("employee", "employee_id")]:
                value = params.get(query_key, "")
                if value:
                    if not value.isascii() or not value.isdecimal() or len(value) > 9:
                        raise ApiError(400, "Choose a valid team or technician.")
                    frame = frame[frame[column].eq(int(value))]
            if params.get("status"):
                frame = frame[frame["status"].eq(params["status"])]
            if params.get("problems") == "true":
                frame = frame[frame["problem"].notna()]
            frame = review(frame)
            totals = {"completed": int(frame["status"].eq("Completed").sum()), "problems": int(frame["problem"].notna().sum())}
        projection = None
        progress = None
        bet_status = None
        if view == "bet" and not format_name:
            week_start = today - timedelta(days=today.weekday())
            bet_status = workflows.json_records(schedule_views.bet_week_status(query, week_start))[0]
            bet_status["week_start"] = week_start.isoformat()
        if view != "all" and not format_name:
            progress = workflows.json_records(schedule_views.service_progress(query, schedule_views.WORK_GROUPS[view], today))
            result = schedule_views.year_end_projection(query, schedule_views.WORK_GROUPS[view], today, current_only=True)
            if not result.empty:
                projection = workflows.json_records(result)[0]
    if format_name:
        if view != "all":
            frame = frame.reindex(columns=[
                "schedule_date", "day_of_week", "sequence_number", "team_name", "technician", "store_number",
                "address", "city", "work_type", "status", "completion_notes",
            ])
            if format_name == "pdf":
                frame = frame.rename(columns={
                    "schedule_date": "Date", "day_of_week": "Day", "sequence_number": "Stop", "team_name": "Team",
                    "technician": "Technician", "store_number": "Store", "address": "Address", "city": "City",
                    "work_type": "Service", "status": "Status", "completion_notes": "Notes",
                })
        mime = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "pdf": "application/pdf"}[format_name]
        label = schedule_views.WORK_GROUPS.get(view, "All-in-One")
        content = schedule_views.report_bytes(
            frame, format_name, "Schedule agenda", notes=f"{label}: {start} to {end}", max_columns=len(frame.columns),
        )
        return Response(content, media_type=mime, headers={
            "Content-Disposition": f'attachment; filename="schedule-{view}.{format_name}"',
        })
    from src.section_schedules import agenda_progress
    rows = workflows.json_records(frame)
    return JSONResponse({"rows": rows, "totals": totals, "filters": filters,
                         "projection": projection, "progress": progress, "bet_status": bet_status,
                         "filtered_progress": agenda_progress(rows, view) if view != "all" else None})


def pmt_history(request):
    from src.pmt_reconciliation import pmt_manage_run_items
    from src.pmt_run_reports import historical_route, schedule_history
    from src.pmt_schedule_exports import pmt_excel_output_rows
    from src.pmt_schedule_reader import distinguish_technicians, read_query
    from src.schedule_views import report_bytes

    schema = workspace_schema(request)
    identifier = request.path_params.get("run")
    params = request.query_params
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        query = partial(read_query, session=session)
        if identifier is None:
            return JSONResponse(workflows.json_records(schedule_history(query)))
        if not session.scalar(text("select 1 from pmt_schedule_runs where id=:id"), {"id": identifier}):
            raise ApiError(404, "This saved run is unavailable.")
        items = distinguish_technicians(pmt_manage_run_items(identifier, query=query))
    output = params.get("format")
    formats = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
               "pdf": "application/pdf", "csv": "text/csv"}
    if output is not None and output not in formats:
        raise ApiError(400, "Choose Excel, PDF or CSV for saved route history.")
    if items.empty:
        if params.get("format"):
            raise ApiError(400, "This run has no saved stops.")
        return JSONResponse({"rows": [], "technicians": []})
    people = items[["employee_id", "technician"]].dropna().drop_duplicates().sort_values("technician")
    employee = params.get("employee")
    if employee:
        if not employee.isascii() or not employee.isdecimal() or len(employee) > 9 or not people["employee_id"].eq(int(employee)).any():
            raise ApiError(400, "Choose a technician with saved stops in this run.")
        items = items[items["employee_id"] == int(employee)]
    route = historical_route(items)
    if output:
        content = report_bytes(pmt_excel_output_rows(route), output, f"Saved PMT route #{identifier}")
        return Response(content, media_type=formats[output],
                        headers={"Content-Disposition": f"attachment; filename=pmt_saved_route_{identifier}.{output}"})
    route = route.join(items[["schedule_item_id", "latitude", "longitude", "employee_id"]])
    return JSONResponse({"rows": workflows.json_records(route), "technicians": workflows.json_records(people)})


def schedule_runs(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        runs = workflows.published_runs(session)
        if request.query_params.get("catalog") == "exports":
            from src.pmt_run_reports import export_catalog

            selected = request.query_params.get("selected", "")
            requested = int(selected) if selected.isascii() and selected.isdecimal() and len(selected) <= 9 else None
            runs = export_catalog(session, runs, requested)
        return safe_json(runs)


def schedule_progress(request):
    from src.pmt_evidence import dispatch_review, group_sources, manager_checklist, schedule_evidence, sources

    schema = workspace_schema(request)
    params = request.query_params
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        run = next((r for r in workflows.published_runs(session)
                    if r["id"] == request.path_params["run"] and r["status"].strip().lower() == "published"), None)
        if not run:
            raise ApiError(404, "Published schedule not found.")
        from src.pmt_evidence import progress_version
        version = None
        if not any(key in params for key in ("format", "checklist", "dispatch")):
            version = progress_version(session, run, request.state.modules[modules.CARRYOVER], date.today())
        options = sources(session, run)
        if request.state.modules[modules.CARRYOVER]:
            from src.pmt_evidence import prior_return_sources
            options += prior_return_sources(session,run,options)
        if params.get("versions") == "1" and len(params) == 1:
            linked = sorted({s["linked_snapshot"] for s in options if s.get("linked_snapshot")})
            return safe_json(dict(ids=[source["id"] for source in options], schedule_version=version, **({"linked":linked} if linked else {})))
        groups = group_sources(options)
        selected = params.get("snapshot")
        history = groups[0] if len(groups) == 1 else []
        if selected:
            history = next((group[i:] for group in groups for i, source in enumerate(group)
                            if str(source["id"]) == selected), None)
            if not history:
                raise ApiError(404, "Choose a validated report from this cycle.")
        if not history:
            if any(key in params for key in ("format", "checklist", "dispatch")):
                raise ApiError(409, "Choose a compatible report before reviewing remaining work.")
            return safe_json(dict(sources=options, source=None, rows=[], schedule_version=version))
        current = any(group[0]["id"] == history[0]["id"] for group in groups)
        if "dispatch" in params and not current:
            raise ApiError(409, "Refresh current evidence before preparing a route.")
        rows, unmatched = schedule_evidence(session, run, history, request.state.modules[modules.CARRYOVER])
        from src.pmt_evidence import visit_context
        visit_context(session, run, rows, date.today(), show_history=request.state.modules[modules.RECONCILE])
        employees = {str(r["employee_id"]) for r in rows if r["employee_id"]}
        filters = {key: params["report_" + key] for key in (*workflows.ORG_FILTERS, "technician", "status")
                   if params.get("report_" + key)}
        if any(len(value) > 250 for value in filters.values()):
            raise ApiError(400, "Invalid reporting filter.")
        scope = " · Prior-cycle returns only" if history[0].get("prior_returns") else ""
        comparison = {key: params["report_" + key] for key in ("previous","assignment","measure","change")
                      if "report_" + key in params}
        if filters or comparison:
            # Select locations from the reporting population, keeping all obligations there.
            if comparison:
                previous = next((s for s in history[1:] if str(s["id"]) == comparison.get("previous")), None)
                if (not previous or not selected or not comparison.get("assignment")
                        or not comparison.get("measure") or not comparison.get("change")):
                    raise ApiError(400,"Select two compatible reports and a comparison row.")
                detail = comparison_detail(comparison)
                orders = workflows.equipment_snapshot_comparison(session, previous, history[0], filters, detail=detail)
                numbers = comparison_stores(orders)
                filters.update(comparison)
            else:
                frame, _ = workflows.equipment_reporting_data(session, history[0])
                for key, value in filters.items():
                    frame = frame[frame[key].eq(value)]
                numbers = set(frame["store"].map(workflows.metrics.store_number)) - {None, ""}
            rows = [r for r in rows if workflows.metrics.store_number(r["store_number"]) in numbers]
            unmatched = {key: orders for key, orders in unmatched.items() if key in numbers}
            scope += " · All orders at matching stores"
            if comparison:
                scope += f" · Earlier report #{previous['id']} as of {previous['date']} · {comparison['assignment']}"
                scope += f" · {detail['label']} {comparison['measure']}"
            scope += "".join(f" · {k}={v}" for k,v in filters.items() if k not in comparison)
        revision = sha256(json.dumps([run["id"],history[0]["id"],filters,rows],sort_keys=True,default=str).encode()).hexdigest()[:16]
        run = dict(run, revision=revision)
        if not any(key in params for key in ("format", "checklist", "dispatch")):
            return safe_json(dict(sources=options, source=history[0], rows=rows, current=current, revision=revision, scope=scope, schedule_version=version))
        if params.get("revision") and params["revision"]!=revision:
            raise ApiError(409,"The schedule or evidence changed. Refresh evidence before reviewing downloads.")
        try:
            start, end = workflows.date_range(params.get("start"), params.get("end"))
        except ValueError:
            raise ApiError(400, "Choose valid dates for the checklist.") from None
        employee = params.get("employee")
        if employee and employee not in employees:
            raise ApiError(400, "Choose a scheduled technician.")
        timing = params.get("timing","")
        if timing not in ("","due","earlier"):
            raise ApiError(400,"Choose a valid visit period.")
        if timing:
            rows = [r for r in rows if r[timing]]
        if "dispatch" in params:
            context, tables, visits, excluded = dispatch_review(
                session, run, history[0], rows, start, end, employee, date.today())
            context += scope
            title = "Filtered PMT route"
            parts = equipment_parts(title, context, tables)
            output = params.get("format")
            if output is None:
                return safe_json(dict(parts=parts, context=context, visits=visits, excluded=excluded))
            if not visits or params.get("review") != parts["review"]:
                raise ApiError(409, "Review the current included visits before downloading.")
            if output == "html":
                from html import escape
                body = ("<!doctype html><html lang=en><meta charset=utf-8><title>Filtered PMT route</title>"
                        "<style>body{font:16px system-ui;color:#142842}td,th{padding:7px;text-align:left}"
                        "tr:nth-child(even){background:#eef7f3}</style><h1>Filtered PMT route</h1><p>"
                        + escape(context) + "</p>" + tables["Remaining route"].to_html(index=False, escape=True) + "</html>")
                return Response(body, media_type="text/html", headers={"Content-Disposition":'attachment; filename="remaining-route.html"',
                    "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'"})
            if output not in EQUIPMENT_EXPORT_LIMITS:
                raise ApiError(400, "Choose Excel, PDF or HTML.")
            return equipment_document(title, context, tables, output, "remaining-route", params, parts)
    context, tables = manager_checklist(run, history[0], rows, unmatched, start, end, employee)
    context += scope
    title = "Remaining work report"
    parts = equipment_parts(title, context, tables)
    output = params.get("format")
    if output is None:
        return safe_json(dict(parts=parts, context=context, groups={k: len(v) for k, v in tables.items()}))
    if output not in EQUIPMENT_EXPORT_LIMITS:
        raise ApiError(400, "Choose Excel or PDF.")
    if params.get("review") != parts["review"]:
        raise ApiError(409, "Refresh the checklist before downloading. The schedule or evidence may have changed.")
    return equipment_document(title, context, tables, output, "remaining-work", params, parts)


async def schedule_email(request):
    require_origin(request)
    return await run_in_threadpool(build_schedule_email, request, await json_payload(request, limit=64*1024))


def build_schedule_email(request, data):
    from src import schedule_email as drafts

    user, slug, schema = workspace_context(request)
    run = request.path_params["run"]
    service = {"published-schedules": "PMT", "bet-published": "BET",
               "calibration-published": "Calibration"}[request.url.path.split("/")[-3]]
    action = data.get("action")
    if action not in ("options", "preview", "eml", "maps", "verify"):
        raise ApiError(400, "Choose an email action.")
    headers = {"Cache-Control": "private, no-store"}
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            catalog, rows, backlog = drafts.source(session, service, run, request.query_params.get("team"))
        catalog["version"] = sha256(f'{user["id"]}:{slug}:{catalog["version"]}'.encode()).hexdigest()
        if action == "options":
            return JSONResponse(catalog, headers=headers)
        if data.get("version") != catalog["version"]:
            raise drafts.Changed("The schedule or account changed. Close and reopen the email draft.")
        if action == "verify":
            return JSONResponse({"valid": True}, headers=headers)
        content = drafts.output(drafts.compose(service, run, catalog, rows, backlog, data), action,
                                data.get("maps") == "inline")
    except drafts.Changed as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    if action == "preview":
        return JSONResponse(content, headers=headers)
    extension, mime = ("eml", "message/rfc822") if action == "eml" else ("zip", "application/zip")
    headers["Content-Disposition"] = f'attachment; filename="{service}-schedule-{run}.{extension}"'
    return Response(content, media_type=mime, headers=headers)


def schedule_stops(request):
    schema = workspace_schema(request)
    params = request.query_params
    try:
        start, end = workflows.date_range(params.get("start"), params.get("end"))
    except ValueError:
        raise ApiError(400, "Enter a valid start and end date in order.") from None
    download = params.get("format")
    variant = params.get("variant", "table")
    formats = {"table": {None, "xlsx", "pdf"}, "route-report": {"xlsx", "pdf"},
               "active": {None, "xlsx", "pdf"}, "raw": {"xlsx"},
               "run-register": {None, "xlsx", "csv"}}
    if variant not in formats or download not in formats[variant]:
        raise ApiError(400, "Choose a supported schedule export.")
    employee = params.get("employee", "")
    if employee and (not employee.isascii() or not employee.isdecimal() or len(employee) > 9 or not int(employee)):
        raise ApiError(400, "Choose a valid technician.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        run = next((row for row in workflows.published_runs(session) if row["id"] == request.path_params["run"]), None)
        if run is None:
            raise ApiError(404, "Published schedule not found.")
        if variant == "run-register":
            from src.pmt_schedule_reader import read_query
            from src.schedule_views import pmt_run_export

            query = partial(read_query, session=session)
            if download:
                frame = pmt_run_export(run["id"], query=query)
                frame = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(
                    ("=", "+", "-", "@")) else value)
                return register_export(frame, download, f"pmt_schedule_run_{run['id']}")
            page = params.get("page", "1")
            search = params.get("search", "").strip()
            if not page.isascii() or not page.isdecimal() or len(page) > 7 or not int(page) or len(search) > 120:
                raise ApiError(400, "Choose a valid page and search up to 120 characters.")
            frame, total = pmt_run_export(run["id"], query=query, page=int(page), search=search)
            if int(page) > 1 and not total:
                raise ApiError(400, "This page is no longer available. Return to the first page.")
            return JSONResponse({"rows": workflows.json_records(frame), "total": total})
        checked = None
        columns = None
        published = run["status"].strip().lower() == "published"
        if "column" in params:
            from src.pmt_schedule_exports import selected_workbook_columns

            if (variant != "route-report" or download != "xlsx" or not published or employee or start or end):
                raise ApiError(400, "Column selection applies to a full published team workbook only.")
            try:
                columns = selected_workbook_columns(params.getlist("column"))
            except ValueError as error:
                raise ApiError(400, str(error)) from None
        if "version" in params and not published:
            raise ApiError(409, "The selected run is no longer published. Reload the schedule.")
        if variant in {"active", "raw"} and not published:
            raise ApiError(400, "Active exports require a published plan.")
        if published and (variant in {"active", "raw", "route-report"} or download):
            from src.pmt_run_reports import active_download, review_active_export, selected_full_team_rows

            try:
                checked = selected_full_team_rows(run, session)
                active, review = review_active_export(checked)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            if not download or "version" in params:
                from src.pmt_schedule_exports import WORKBOOK_COLUMNS

                identity = json.dumps(run, sort_keys=True, default=str) + checked.to_json(
                    orient="records", date_format="iso", date_unit="us", double_precision=15)
                version = sha256(identity.encode()).hexdigest()
                if "version" in params and version != params["version"]:
                    raise ApiError(409, "This schedule was revised. Reload the export center and rebuild the file.")
                if not download:
                    review.update(version=version, columns=WORKBOOK_COLUMNS)
                    if request.state.modules[modules.RECONCILE] and params.get("snapshots") == "1":
                        snapshots, linked = reconciliation_snapshots(session, workflows.published_runs(session), run["id"])
                        review.update(snapshots=[{"id": row["id"], "run_name": row["run_name"]} for row in snapshots],
                                      linked_snapshots=linked)
                    return JSONResponse(review, headers={"Cache-Control": "no-store"})
            if not review["valid"]:
                raise ApiError(409, "Resolve duplicate or incorrectly assigned stops in this run before exporting.")
            if variant in {"active", "raw"}:
                if start or end:
                    raise ApiError(400, "Active schedule reports cover the whole cycle.")
                try:
                    content = active_download(active, "raw" if variant == "raw" else download,
                                              int(employee) if employee else None)
                except ValueError as error:
                    raise ApiError(400, str(error)) from None
        if variant == "route-report":
            try:
                content = workflows.saved_schedule_report(session, run, download, start, end,
                                                          int(employee) if employee else None, checked=checked, columns=columns)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            if content is None:
                raise ApiError(400, "No stops match this technician and date range.")
        elif variant == "table":
            frame = workflows.published_stops(session, run, start, end)
            if employee:
                frame = frame.loc[frame["employee_id"].eq(int(employee))]
                if download and frame.empty:
                    raise ApiError(400, "No stops match this technician and date range.")
            if download:
                content = workflows.schedule_download(frame, run, download)
    if download:
        mime = "application/pdf" if download == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(content, media_type=mime, headers={
            "Content-Disposition": f"attachment; filename=pmt-{variant}-{run['id']}{'-tech-' + employee if employee else ''}.{download}",
        })
    return JSONResponse(workflows.json_records(frame))


def reconciliation_snapshots(session, saved, identifier):
    snapshots = [row for row in saved if row["status"].strip().lower() == "snapshot"]
    if not identifier or not snapshots:
        return snapshots, False
    # Compare the complete source number so that run 1 cannot pick up run 10's snapshot.
    linked = set(session.scalars(text("""
        select id from pmt_schedule_runs where lower(trim(status))='snapshot'
        and substring(notes from 'Source run #([0-9]+)') = :source
    """), {"source": str(identifier)}))
    matches = [row for row in snapshots if row["id"] in linked]
    return matches or snapshots, bool(matches)


def pmt_reconciled_schedule_report(request):
    from src.pmt_reconciliation import (
        current_month_forward_schedule_rows, pmt_manage_run_items, reconciliation_schedule_export_workbook_bytes,
        old_schedule_technician_lookup, prepare_schedule_export_view, schedule_review_count, updated_schedule_export,
    )
    from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows, read_query

    schema = workspace_schema(request)
    run_id = request.path_params["run"]
    snapshot_id = request.query_params.get("snapshot", "")
    variant = request.query_params.get("format", "package")
    if variant not in {"package", "updated", "preview"}:
        raise ApiError(400, "Choose a reconciliation report format.")
    if snapshot_id and (not snapshot_id.isascii() or not snapshot_id.isdecimal() or len(snapshot_id) > 9):
        raise ApiError(400, "Choose a valid schedule snapshot.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        runs = {row["id"]: row for row in workflows.published_runs(session)}
        run = runs.get(run_id)
        snapshot = runs.get(int(snapshot_id)) if snapshot_id else None
        if not run or run["status"].strip().lower() != "published":
            raise ApiError(404, "Published schedule not found.")
        if snapshot_id and (not snapshot or snapshot["status"].strip().lower() != "snapshot"):
            raise ApiError(404, "Schedule snapshot not found.")
        if snapshot:
            allowed, _ = reconciliation_snapshots(session, runs.values(), run_id)
            if snapshot not in allowed:
                raise ApiError(409, "Choose a snapshot linked to this plan.")
        start, end = run["cycle_start"], run["cycle_end"]
        new = current_month_forward_schedule_rows(get_current_active_pmt_schedule_rows(
            run_id, start_date=start, end_date=end, session=session,
        ))
        old = current_month_forward_schedule_rows(
            pmt_manage_run_items(snapshot["id"], query=partial(read_query, session=session)), start, end,
        ) if snapshot else None
    if variant == "preview":
        changed = prepare_schedule_export_view(new, mode=run.get("schedule_mode"),
                                               old_lookup=old_schedule_technician_lookup(old) if snapshot else None)
        changes = changed[changed["Change Type"].ne("Unchanged")] if not changed.empty else changed
        return JSONResponse({
            "new": len(new), "changed": len(changes), "old": len(old) if snapshot else 0,
            "snapshot": bool(snapshot), "review": schedule_review_count(changes),
            "rows": workflows.json_records(changes.head(25)),
        })
    if new.empty:
        raise ApiError(400, "This schedule has no remaining stops from the current month onward.")
    if variant == "updated":
        return Response(
            updated_schedule_export(new, mode=run.get("schedule_mode")),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="pmt_updated_schedule_run_{run_id}.xlsx"'},
        )
    return Response(
        reconciliation_schedule_export_workbook_bytes(
            new, old, run_name=run["run_name"], snapshot_name=snapshot["run_name"] if snapshot else "",
            mode=run.get("schedule_mode"), snapshot_mode=snapshot.get("schedule_mode") if snapshot else None,
        ),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="pmt-reconciled-schedule-{run_id}.xlsx"'},
    )


def pmt_reconciliation_scan(request):
    return pmt_reconciliation_response(request)


async def pmt_reconciliation_export(request):
    require_origin(request)
    data = await json_payload(request)
    reason = data.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 250:
        raise ApiError(400, "Keep the reconciliation report reason to 250 characters.")
    return await run_in_threadpool(pmt_reconciliation_response, request, reason=reason)


def protected_technicians(data):
    protected = data.get("protected", [])
    if (not isinstance(protected, list) or len(protected) > 500
            or any(type(item) is not int or not 1 <= item <= 2147483647 for item in protected)
            or len(set(protected)) != len(protected)):
        raise ApiError(400, "Choose up to 500 distinct technicians to protect.")
    return sorted(protected)


async def pmt_reconciliation_compare(request):
    require_origin(request)
    data = await json_payload(request, limit=16 * 1024)
    selected, target = data.get("stops"), data.get("target")
    protected = protected_technicians(data)
    if (not isinstance(selected, list) or not 1 <= len(selected) <= 500
            or any(type(item) is not int or not 1 <= item <= 2147483647 for item in selected)
            or len(set(selected)) != len(selected)):
        raise ApiError(400, "Select up to 500 distinct affected stops.")
    if type(target) is not int or not 1 <= target <= 50:
        raise ApiError(400, "Select a monthly target from 1 to 50.")
    apply = data.get("apply") is True
    export = data.get("export") is True
    signature = data.get("signature")
    reason = data.get("reason", "")
    if apply and (not isinstance(signature, str) or len(signature) != 64
                  or not isinstance(reason, str) or len(reason) > 250):
        raise ApiError(400, "Confirm the reviewed transfer and limit its reason to 250 characters.")
    if export and (apply or not isinstance(signature, str) or len(signature) != 64):
        raise ApiError(400, "Review the selected changes before downloading the comparison.")
    from src.pmt_planning import RouteConfigurationError
    try:
        return await run_in_threadpool(
            pmt_reconciliation_response, request, comparison=(selected, target, protected), export_signature=signature if export else None,
            transfer=(signature, reason) if apply else None,
        )
    except RouteConfigurationError as error:
        raise ApiError(409, str(error)) from None


async def departure_review(request):
    require_origin(request)
    payload = await json_payload(request, limit=16384)
    return await run_in_threadpool(departure_response, request, payload)


def departure_response(request, payload):
    from src.react_pmt_guards import lock
    from src.react_pmt_departure import departure_review, apply_departure, departure_workbook
    from src.models import PMTScheduleRun

    actor, slug, schema = workspace_context(request)
    try:
        effective = date.fromisoformat(payload.get("effective"))
    except (TypeError, ValueError):
        raise ApiError(400, "Choose an effective date.") from None
    employee = payload.get("employee")
    selected = payload.get("selected", [])
    protected = protected_technicians(payload)
    withdraw = payload.get("withdraw", [])
    if not isinstance(selected, list) or not isinstance(withdraw, list):
        raise ApiError(400, "Choose the stops to move or withdraw.")
    ids = selected + withdraw
    if (type(employee) is not int or not 0 < employee <= 2147483647 or len(ids) > 500
            or any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != len(ids)):
        raise ApiError(400, "Choose the departing employee and up to 500 distinct stops.")
    apply = payload.get("confirm") is True
    export = payload.get("export") is True
    if apply and export:
        raise ApiError(400, "Download the preview separately from applying changes.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if apply:
            actor = confirm_workspace_access(request, session, actor, slug)
            lock(session)
        run = session.get(PMTScheduleRun, request.path_params["run"])
        if not run or run.status.strip().lower() != "published":
            raise ApiError(404, "Choose a published schedule.")
        try:
            earlier = payload.get("earlier") is True
            carryover = request.state.modules[modules.CARRYOVER]
            if earlier and apply and carryover:
                session.execute(text("lock table pmt_schedule_backlog in share row exclusive mode"))
            review = departure_review(session, run, employee, effective, selected, withdraw, earlier,
                                      protected=protected, carryover=carryover,
                                      explain_capacity=not apply and not export and payload.get("explain_capacity") is True)
        except ValueError as exc:
            raise ApiError(409, str(exc)) from None
        if not apply and not export:
            return safe_json(review)
        if not ids or payload.get("signature") != review["signature"]:
            raise ApiError(409, "A current preview is required. Scan again.")
        if export:
            return Response(departure_workbook(review, effective),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f'attachment; filename="PMT-preview-{run.id}-{effective}.xlsx"'})
        try:
            result = apply_departure(session, run, review, actor["username"], effective)
        except ValueError as exc:
            raise ApiError(409, str(exc)) from None
        session.commit()
        return safe_json(result)


def reconciliation_preview_available(session):
    return bool(session.scalar(text("select has_database_privilege(current_database(), 'TEMP')")))


def pmt_reconciliation_response(request, *, reason=None, comparison=None, transfer=None, export_signature=None):
    from src.pmt_planning import add_months, first_workday, month_start
    from src.pmt_reconciliation import (
        RECONCILIATION_COLOR_RULES, reconciliation_row_color_name,
        pmt_reconciliation_compare_workbook_bytes, pmt_reconciliation_package_bytes, scan,
    )
    from src.react_pmt_guards import lock
    from src.pmt_schedule_reader import read_query

    actor, slug, schema = workspace_context(request)
    params = request.query_params
    run_id = params.get("run", "")
    if run_id and (not run_id.isascii() or not run_id.isdecimal() or len(run_id) > 10 or not 0 < int(run_id) <= 2147483647):
        raise ApiError(400, "Choose a valid schedule run.")
    try:
        start = date.fromisoformat(params["date"]) if params.get("date") else date.today()
    except ValueError:
        raise ApiError(400, "Enter a valid effective date.") from None
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if reason is not None or transfer is not None:
            actor = confirm_workspace_access(request, session, actor, slug)
        can_preview = reconciliation_preview_available(session)
        if comparison is not None and not can_preview:
            raise ApiError(503, "Reconciliation preview needs PostgreSQL temporary table access. No changes saved.")
        if transfer:
            lock(session)
            session.execute(text("""
                select si.id from schedule_items si join stores s on s.id = si.store_id
                where si.id = any(:stops) order by si.id for update of si, s
            """), {"stops": comparison[0]}).all()
        saved = workflows.published_runs(session)
        runs = [row for row in saved if row["status"].strip().lower() == "published"]
        identifier = int(run_id) if run_id else None
        snapshots, linked = reconciliation_snapshots(session, saved, identifier)
        if identifier is not None and not any(row["id"] == identifier for row in runs):
            raise ApiError(404, "Published schedule not found.")
        query = partial(read_query, session=session)
        today = date.today()
        presets = {"today": today, "workday": first_workday(today + timedelta(days=1), query=query),
                   "month": add_months(month_start(today), 1)}
        if params.get("preset"):
            if params["preset"] not in presets:
                raise ApiError(400, "Choose a valid effective date.")
            start = presets[params["preset"]]
        result = scan(start, identifier, params.get("all-dates") == "true", query=query, workspace=schema)
        if comparison is not None:
            selected, target, protected = comparison
            conflicts = result["conflicts"]
            eligible = conflicts.loc[
                conflicts["assigned_employee_id"].notna()
                & conflicts["scheduled_employee_id"].notna()
                & conflicts["scheduled_employee_id"].ne(conflicts["assigned_employee_id"])
                & conflicts["pmt_schedule_run_id"].isin([run["id"] for run in runs]),
            ]
            if not set(selected).issubset(eligible["schedule_item_id"]):
                raise ApiError(409, "Selected stops changed or no longer have an assigned receiving technician in a published run.")
            from src.react_pmt_projection import projection, temporary_plan
            with temporary_plan(session) as trial:
                projected, preview = projection(trial, result, selected, start, target, actor["username"])
            if session.scalar(text("select current_schema()")) != schema:
                raise ApiError(409, "Workspace changed. Refresh the reconciliation scan.")
            display = {key: workflows.json_records(frame) for key, frame in preview.items()}
            # Check every changed stop, including indirect changes to date and sequence.
            if protected:
                people = {int(person) for group in ("affected", "protected")
                          for person in result[group].get("employee_id", [])}
                if not set(protected).issubset(people):
                    raise ApiError(409, "Protected technicians changed. Refresh the scan and review protections.")
                if any(row["change_status"] != "No change" and
                       (row["old_employee_id"] in protected or row["new_employee_id"] in protected)
                       for row in display["compare"]):
                    raise ApiError(409, "This rebuild affects a protected technician. Review the selected transfers.")
            reviewed = eligible.loc[eligible["schedule_item_id"].isin(selected)]
            from src.react_pmt_projection import calendar_conflicts, evidence_conflicts
            affected = set(reviewed["pmt_schedule_run_id"])
            versions, holds = evidence_conflicts(session, [run for run in runs if run["id"] in affected],
                display["compare"], request.state.modules["equipment"] and request.state.modules[modules.CARRYOVER])
            holds.extend(calendar_conflicts(session, display["compare"], start))
            display["overlaps"].extend(holds)
            if holds:
                import pandas as pd
                preview["overlaps"] = pd.DataFrame(display["overlaps"])
            fingerprint = sha256(json.dumps([
                schema, versions, str(start), identifier, target, protected, workflows.json_records(reviewed), display, projected,
            ], sort_keys=True).encode()).hexdigest()
            if export_signature is not None:
                if fingerprint != export_signature:
                    raise ApiError(409, "The reviewed transfer changed. Preview the selected stops again.")
                return Response(
                    pmt_reconciliation_compare_workbook_bytes(preview),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="pmt-reconciliation-comparison.xlsx"'},
                )
            if transfer:
                signature, transfer_reason = transfer
                if fingerprint != signature:
                    raise ApiError(409, "The reviewed transfer changed. Preview the selected stops again.")
                if display["overlaps"]:
                    raise ApiError(409, "Resolve schedule and evidence conflicts before applying this rebuild.")
                from src.models import AuditLog
                from src.react_undo import track_schedule_changes
                affected_runs = sorted({int(key) for key in reviewed["pmt_schedule_run_id"]})
                track_schedule_changes(session, "Reconcile PMT schedules", pmt_run=affected_runs)
                result, actual = projection(session, result, selected, start, target, actor["username"], transfer_reason)
                if result != projected or display != {key: workflows.json_records(frame) for key, frame in actual.items()}:
                    raise ApiError(409, "The rebuild differed from the review. No changes saved. Preview again.")
                session.add(AuditLog(action_type="pmt schedule reconciliation applied", table_name="schedule_items",
                                     description=("Transferred {transferred}, superseded {superseded}, "
                                                  "saved {snapshots_created} snapshots.").format(**result)))
                session.commit()
                return JSONResponse(result)
            return JSONResponse({**display, "impact": projected, "signature": fingerprint})
    if reason is not None:
        return Response(
            pmt_reconciliation_package_bytes(result, start, reason),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="pmt-reconciliation.xlsx"'},
        )
    def issues(key, columns):
        rows = workflows.json_records(result[key].reindex(columns=columns))
        for row in rows:
            row["color"] = reconciliation_row_color_name(row)
        return rows

    common = ["store_id", "store_number", "city", "state", "work_timing", "assigned_employee_id",
              "assigned_technician", "conflict_type", "recommended_action", "assignment_effective_date"]
    diagnostics = result["diagnostics"]
    if actor["account_role"] != "Admin":
        diagnostics = {key: diagnostics[key] for key in (
            "assignments_loaded", "schedule_runs_scanned", "schedule_items_loaded", "scan_timestamp", "effective_date",
        )}
    return safe_json({
        "runs": runs, "snapshots": snapshots, "linked_snapshots": linked, "diagnostics": diagnostics, "presets": presets,
        "preview_available": can_preview,
        "legend": [{"color": name, "meaning": meaning} for _, name, meaning in RECONCILIATION_COLOR_RULES],
        "conflicts": issues("conflicts", common + [
            "schedule_item_id", "pmt_schedule_run_id", "month", "schedule_name", "scheduled_employee_id",
            "scheduled_technician", "schedule_date", "status", "resolution",
        ]),
        "assigned_not_scheduled": issues("assigned_not_scheduled", common),
        **{key: workflows.json_records(result[key]) for key in ("affected", "protected")},
    })


def workspace_map(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if "overview" in request.query_params:
            category = request.query_params["overview"]
            if category not in ("all", "outside", "missing"):
                raise ApiError(400, "Choose an overview list.")
            query, page = search_params(request)
            return safe_json(workflows.map_overview(session, category, query, page))
        if "summary" in request.query_params:
            layer = request.query_params["summary"]
            if layer not in territories.LAYERS:
                raise ApiError(400, "Choose an assignment layer.")
            if "page" in request.query_params:
                _, page = search_params(request)
                return safe_json(territories.missing_locations(session, layer, page))
            return safe_json(territories.assignment_summary(session, layer))
        if "roster" in request.query_params:
            layer = request.query_params["roster"]
            if layer not in ("pmt", "calibration"):
                raise ApiError(400, "Choose PMT or Calibration.")
            return JSONResponse(territories.technician_roster(session, layer, staffing=request.query_params.get("staffing") == "1"))
        if "bases" in request.query_params:
            try:
                return safe_json(territories.technician_bases(session, request.query_params["bases"]))
            except ValueError as error:
                raise ApiError(400, str(error)) from None
        return safe_json(workflows.map_overlays(session))


async def map_rebalance(request):
    require_origin(request)
    return await run_in_threadpool(process_map_rebalance, request, await json_payload(request, limit=1024 * 1024))


def process_map_rebalance(request, data):
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if "export" in data:
                content = territories.export_rebalance(session, data)
                return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                headers={"Content-Disposition": f'attachment; filename="{data["layer"]}_store_change_preview.xlsx"'})
            if data.get("apply") is True:
                actor = confirm_workspace_access(request, session, actor, slug)
                result = territories.apply_rebalance(session, data, actor["username"])
            else:
                result = territories.rebalance_preview(session, data)
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return JSONResponse(result)


def map_assignment_export(request):
    schema = workspace_schema(request)
    params = request.query_params
    layer, scope, raw_recipient = (params.get(key, "") for key in ("layer", "scope", "recipient"))
    if layer not in {"all", *territories.LAYERS} or scope not in {"all", "unassigned", "recipient", "coverage", "team", "employee"}:
        raise ApiError(400, "Choose a valid assignment export.")
    if raw_recipient and (not raw_recipient.isascii() or not raw_recipient.isdecimal() or len(raw_recipient) > 9):
        raise ApiError(400, "Choose a valid recipient.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if "preview" in params:
                page = params["preview"]
                if (scope != "unassigned" or layer == "all" or raw_recipient or not page.isascii()
                        or not page.isdecimal() or len(page) > 7 or int(page) < 1):
                    raise ValueError("Choose a valid unassigned store report page.")
                frame = territories.assignment_frame(session, layer, scope, None)
                start = (int(page) - 1) * 25
                return JSONResponse({"total": len(frame), "columns": list(frame.columns),
                                     "rows": workflows.json_records(frame.iloc[start:start + 25])})
            content = territories.export_assignments(session, layer, scope, int(raw_recipient) if raw_recipient else None)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f'attachment; filename="assignments-{layer}-{scope}.xlsx"',
    })


def brand_area_roster(request):
    from src.react_brand_areas import roster

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(roster(session))


def map_assignment_options(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        choices = territories.options(session)
        if request.query_params.get("members") == "bet":
            from src.react_brand_areas import destinations
            choices["roster"] = destinations(session, choices["bet"])
        return JSONResponse(choices)


def map_history(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if request.query_params.get("report") == "audit":
            return safe_json(territories.map_audit(session, *search_params(request)))
        if "report" in request.query_params:
            try:
                report = territories.history_report(session, request.query_params)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            if isinstance(report, bytes):
                name = "pmt_assignment_changes_" + request.query_params["report"] + ".xlsx"
                return Response(report, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                headers={"Content-Disposition": f'attachment; filename="{name}"'})
            return safe_json(report)
        return safe_json(territories.history(session, options_only=request.query_params.get("options") == "1"))


async def map_edit(request):
    require_origin(request)
    limit = 1024 * 1024 if request.path_params["operation"] in ("preview", "assign", "split", "auto", "scenarios") else 4096
    return await run_in_threadpool(map_edit_transaction, request, await json_payload(request, limit=limit))


def map_edit_transaction(request, data):
    actor, slug, schema = workspace_context(request)
    actor_label = actor["email"] or actor["username"]
    operation = request.path_params["operation"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            if operation == "scenarios" and not request.path_params.get("territory"):
                from src.react_scenarios import run
                result = run(session, request.path_params["workspace"], actor_label, data,
                             equipment=request.state.modules["equipment"], published=request.state.modules[modules.PUBLISHED])
                response = safe_json(result)
                session.commit()
                return response
            if operation in {"preview", "assign"}:
                edit = territories.store_layers if "targets" in data else territories.manual_assignment
                result = edit(session, data, actor_label, save=operation == "assign")
            elif operation == "refresh" and not request.path_params.get("territory"):
                result = territories.refresh_areas(session, data, actor_label)
            elif operation == "split" and not request.path_params.get("territory"):
                result = territories.calibration_split(session, data, actor_label)
            elif operation == "auto" and not request.path_params.get("territory"):
                result = territories.team_auto_assignment(session, data, actor_label)
            elif operation == "replacement" and not request.path_params.get("territory"):
                result = territories.technician_replacement(session, data, actor_label)
            elif operation == "territory":
                result = {"id": territories.edit_territory(session, data, request.path_params.get("territory"), actor_label)}
            elif operation == "brand-team" and data.get("action") == "individual" and not request.path_params.get("territory"):
                if not request.state.modules["Employees"]:
                    raise ApiError(403, "Enable Employees & Teams to create a one-person team.")
                from src.react_brand_areas import create_individual_team
                result = create_individual_team(session, data, actor_label)
            elif operation == "brand-team":
                from src.react_brand_areas import change
                result = change(session, data, actor_label, request.path_params.get("territory"))
                session.flush()
            else:
                raise ApiError(404, "Map operation not found.")
        except SQLAlchemyError:
            raise ApiError(409, "Map records could not be updated. Refresh and check for conflicts.") from None
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if operation != "preview":
            session.commit()
        return JSONResponse(result)


def field_search(request):
    from src.react_search import search
    actor,slug,schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine,schema) as session:
        try:
            rows = search(session,request.path_params["workspace"],slug,request.state.modules,
                          request.query_params.get("q","").strip())
        except ValueError as exc:
            raise ApiError(400,str(exc)) from None
    return safe_json({"rows":rows, "modules":request.state.modules})


async def support_directory(request):
    data = None
    if request.method == "POST":
        require_origin(request)
        data = await json_payload(request, limit=131072)
    return await run_in_threadpool(support_response, request, data)


def support_response(request, data):
    from src import react_support
    actor, slug, schema = workspace_context(request)
    workspace = request.path_params["workspace"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if data is None:
                bases = None if "map" in request.query_params or "employee" in request.query_params else (
                    react_support.work_bases(session, actor, request.state.modules))
                return safe_json(react_support.read(session, workspace, request.query_params, bases))
            actor = confirm_workspace_access(request, session, actor, slug)
            bases = react_support.work_bases(session, actor, request.state.modules, lock=True) if "base_id" in data else None
            response = react_support.save(session, workspace, data, actor["username"], bases)
            session.commit()
            return safe_json(response)
        except territories.TerritoryConflict as exc:
            raise ApiError(409, str(exc)) from None
        except ValueError as exc:
            raise ApiError(400, str(exc)) from None


async def final_equipment(request):
    data = None
    if request.method == "POST":
        require_origin(request)
        data = await json_payload(request)
    return await run_in_threadpool(final_equipment_response, request, data)


def final_equipment_response(request, data):
    from src import pmt_equipment_review as review
    from src.pmt_carryover import lock_import_writes

    actor, slug, schema = workspace_context(request)
    params = request.query_params
    try:
        month = date.fromisoformat(params.get("month", "") + "-01")
    except ValueError:
        raise ApiError(400, "Choose a release month.") from None
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if data is not None:
            actor = confirm_workspace_access(request, session, actor, slug)
            lock_import_writes(session)
            session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('equipment_reporting_import'))"))
            session.execute(text("lock table schedule_items, pmt_schedule_runs, employees, stores, schedules, calloff_pto in share row exclusive mode"))
        run = next((r for r in workflows.published_runs(session) if r["id"] == request.path_params["run"]
                    and r["status"].strip().lower() == "published"), None)
        if not run:
            raise ApiError(404, "Published PMT schedule not found.")
        try:
            result = review.review_data(session, run, request.path_params["snapshot"], month)
            if data is not None:
                if request.url.path.endswith("/revision"):
                    from src.react_pmt_returns import revision
                    output = revision(session, result, data, actor["username"])
                    if output.get("saved"):
                        session.commit()
                    return safe_json(output)
                review.save(session, result, data, actor["username"])
                session.commit()
                return safe_json({"saved": True})
        except territories.TerritoryConflict as exc:
            raise ApiError(409, str(exc)) from None
        except ValueError as exc:
            raise ApiError(400, str(exc)) from None
    title = "PMT unfinished stores"
    context, tables = review.export_review(result)
    parts = equipment_parts(title, context, tables, result["revision"])
    if "format" in params:
        if params["format"] not in EQUIPMENT_EXPORT_LIMITS:
            raise ApiError(400, "Choose PDF or Excel.")
        if params.get("review") != parts["review"]:
            raise ApiError(409, "Review the latest evidence and decisions before downloading.")
        return equipment_document(title,context,tables,params["format"],"unfinished-stores",params,parts)
    return safe_json({**result, "parts": parts})



def pmt_carryover_view(request):
    schema = workspace_schema(request)
    technician = request.query_params.get("technician")
    try:
        technician = int(technician) if technician else None
    except ValueError:
        raise ApiError(400, "Choose a valid technician.") from None
    scope = request.query_params.get("scope", "all")
    search, _ = search_params(request)
    export_format = request.query_params.get("format")
    if scope not in {"all", "assigned", "unassigned"} or export_format not in {None, "xlsx", "pdf"}:
        raise ApiError(400, "Choose valid carryover filters.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if request.query_params.get("summary") == "dashboard" and not export_format:
            return safe_json(react_carryover.dashboard(session))
        overview = react_carryover.overview(session, technician, scope, search,
                                            include_map=not export_format and request.query_params.get("map") == "true")
    if not export_format:
        return safe_json(overview)
    mime = "application/pdf" if export_format == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(react_carryover.export(overview, export_format), media_type=mime, headers={
        "Content-Disposition": f"attachment; filename=pmt-carryover.{export_format}",
    })


def pmt_carryover_records(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(react_carryover.review_options(session))


async def pmt_carryover_review(request):
    require_origin(request)
    return await run_in_threadpool(write_pmt_carryover_review, request, await json_payload(request))


def write_pmt_carryover_review(request, data):
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            react_carryover.save_review(session, request.path_params["record"], data, actor["email"] or actor["username"])
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        session.commit()
    return JSONResponse({"ok": True})


def pmt_import_choices(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(react_carryover_import.choices(session, date.today()))


async def pmt_schedule_import(request):
    from urllib.parse import unquote

    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    try:
        options = json.loads(unquote(request.headers.get("x-pmt-options", "{}")))
        if not isinstance(options, dict) or not isinstance(options.get("sheet", ""), str):
            raise ValueError()
    except ValueError:
        raise ApiError(400, "Check the workbook options.") from None
    filename, payload = await read_file(request, 10 * 1024 * 1024)
    return await run_in_threadpool(process_pmt_import, request, context, filename, payload, options)


async def pmt_import_workbook(request):
    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, payload = await read_file(request, workflows.EQUIPMENT_UPLOAD_LIMIT)
    return await run_in_threadpool(process_pmt_import, request, context, filename, payload)


def process_pmt_import(request, context, filename, payload, schedule_options=None):
    actor, slug, schema = context
    lock = request.app.state.equipment_import_lock
    if not lock.acquire(blocking=False):
        raise ApiError(429, "Another workbook is being processed. Try again shortly.")
    try:
        if schedule_options is not None:
            if request.url.path.endswith("/pmt-assignment-import"):
                from src.react_pmt_assignments import assignments as importer
            else:
                from src.react_pmt_import import schedule as importer
            with workflows.workspace_session(request.app.state.engine, schema) as session:
                actor = confirm_workspace_access(request, session, actor, slug)
                return JSONResponse(importer(
                    session, schema, actor["email"] or actor["username"], filename, payload, schedule_options,
                ))
        preview = react_carryover_import.parse(filename, payload)
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            result = react_carryover_import.review_or_save(session, preview, request.query_params,
                                                           actor["email"] or actor["username"], date.today())
        return JSONResponse(result)
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    finally:
        lock.release()


def bet_weather_area(request):
    from src import weather, brand_schedule
    from src.pmt_schedule_reader import read_query

    schema = workspace_schema(request)
    team_id = request.path_params["team"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        query = partial(read_query, session=session)
        teams = query("""
            select city, state from teams t where t.id = :team and (
                t.team_type = 'Brand Enhancement' or
                exists (select 1 from stores where assigned_brand_team_id = t.id) or
                exists (select 1 from schedule_items where team_id = t.id and work_type = 'Brand Enhancement'))
        """, {"team": team_id})
        if teams.empty:
            raise ApiError(404, "BET team not found.")
        orders = react_brand_schedule.deferred_choices(query) if request.query_params.get("nearby") == "1" else None
    # Release the workspace connection before geocoding. Never send team names.
    area, _ = weather.weather_area_for_team(teams.iloc[0].fillna("").to_dict(), require_state_match=True)
    result = {"label": area["label"] if area else None, "radius": brand_schedule.DEFERRED_WO_RADIUS_MILES}
    if orders is not None:
        eligible = orders[orders.assigned_employee_id.isna() & (
            orders.assigned_team_id.isna() | orders.assigned_team_id.eq(team_id))]
        nearby = brand_schedule.nearby_deferred_orders(eligible, area) if area and not eligible.empty else None
        result["filtered"] = nearby is not None and not nearby.empty
        result["orders"] = workflows.json_records(nearby if result["filtered"] else eligible)
    return safe_json(result)


def bet_planning_options(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return JSONResponse(react_brand_schedule.options(
            session, manual=request.query_params.get("manual") == "true",
            exclude_completed=request.query_params.get("exclude-completed") != "false",
        ))


async def bet_planning_action(request):
    require_origin(request)
    return await run_in_threadpool(
        process_service_planning, request, await json_payload(request, limit=32 * 1024), react_brand_schedule, "bet",
    )


async def bet_published_state(request):
    require_origin(request)
    return await run_in_threadpool(apply_bet_published_state, request, await json_payload(request, limit=40 * 1024))


def apply_bet_published_state(request, data):
    actor, slug, schema = workspace_context(request)
    preview = data.get("preview") is True
    if preview and (data.get("action") != "adjust" or data.get("reason") == react_brand_schedule.MARK_UNFINISHED):
        raise ApiError(400, "Choose a scheduling adjustment to preview.")
    if not preview and data.get("confirm") is not True:
        raise ApiError(400, "Confirm the schedule change.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        if (data.get("deferred_ids") or data.get("reason") == "Deferred Work Orders Completed Instead"):
            if not request.state.modules[modules.DEFERRED]:
                raise ApiError(403, "Deferred Work Orders is currently disabled by an administrator.")
        try:
            if not preview:
                track_schedule_changes(session, "Change BET schedule")
            operation = (react_brand_schedule.adjust_published_run if data.get("action") == "adjust"
                         else react_brand_schedule.change_run_state)
            result = operation(session, request.path_params["run"], data, actor["username"])
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if result is None:
            raise ApiError(404, "BET schedule not found.")
        if not preview:
            session.commit()
    return JSONResponse(result)


async def bet_published_stop(request):
    require_origin(request)
    return await run_in_threadpool(update_bet_published_stop, request, await json_payload(request, limit=40 * 1024))


def update_bet_published_stop(request, data):
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            track_schedule_changes(session, "Edit BET stop")
            updated = react_brand_schedule.edit_published_stop(
                session, request.path_params["run"], request.path_params["stop"], data, actor["username"],
            )
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if not updated:
            raise ApiError(404, "BET stop not found.")
        session.commit()
    return JSONResponse({"updated": True})


async def bet_published_delete(request):
    require_origin(request)
    return await run_in_threadpool(delete_bet_published_run, request, await json_payload(request, limit=1024))


def delete_bet_published_run(request, data):
    actor, slug, schema = workspace_context(request)
    if data.get("confirmation") != "DELETE":
        raise ApiError(400, "Type DELETE to confirm.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            track_schedule_changes(session, "Delete BET schedule")
            result = react_brand_schedule.delete_published_run(
                session, request.path_params["run"], data.get("reset_completed_stores") is True, actor["username"],
            )
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        if result is None:
            raise ApiError(404, "BET schedule not found.")
        session.commit()
    return JSONResponse(result)


def bet_published(request):
    from src.pmt_schedule_reader import read_query
    from src.schedule_views import report_bytes

    schema = workspace_schema(request)
    run = request.path_params.get("run")
    export = request.query_params.get("export")
    suffixes = {"schedule": "", "history": "_change_log", "daily": "_daily_summary", "deferred": "_deferred_wo_swaps"}
    if export and (run is None or export not in suffixes):
        raise ApiError(400, "Choose a supported BET schedule export.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        query = partial(read_query, session=session)
        runs = react_brand_schedule.published_runs(query)
        if run is None:
            return JSONResponse(workflows.json_records(runs))
        selected = runs[runs["id"].eq(run)]
        if selected.empty:
            raise ApiError(404, "BET schedule not found.")
        stops = react_brand_schedule.published_items(query, run)
        team = request.query_params.get("team")
        if team:
            if team not in (selected.iloc[0]["areas"] or {}):
                raise ApiError(404, "Team not found in this BET schedule.")
            stops = stops[stops["team_id"].eq(int(team))]
        history = react_brand_schedule.published_log(query, run, int(team) if team else None)
        choices = (react_brand_schedule.deferred_choices(query)
                   if not export and request.state.modules[modules.DEFERRED] else None)
    if not export:
        summary = react_brand_schedule.published_summary(stops, selected.iloc[0], history)
        versions = dict(zip(stops["id"].map(str), stops["version"]))
        return safe_json({"stops": workflows.json_records(stops.drop(columns="version")), "versions": versions,
                             "history": workflows.json_records(history),
                             "summary": summary, "daily": workflows.json_records(react_brand_schedule.published_daily(stops)),
                             "deferred_choices": workflows.json_records(choices) if choices is not None else []})
    stops = stops.drop(columns=["original_schedule_date", "version"])
    if export == "daily":
        frame = react_brand_schedule.published_daily(stops)
    elif export == "deferred":
        frame = stops[stops["work_type"].eq("Deferred Work Order")]
    else:
        frame = history if export == "history" else stops
    return Response(report_bytes(frame, "xlsx", "BET schedule"),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="brand_schedule_{run}{suffixes[export]}.xlsx"'})


def calibration_published_runs(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return JSONResponse(workflows.json_records(react_calibration_schedule.published_runs(session)))


def calibration_published_items(request):
    from src.schedule_views import report_bytes

    schema = workspace_schema(request)
    run = request.path_params["run"]
    format_name = request.query_params.get("format")
    if format_name not in {None, "xlsx", "pdf"}:
        raise ApiError(400, "Choose Excel or PDF.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        exists = session.execute(text("""
            select 1 from schedules where id = :run and schedule_type = 'Calibration Scheduler'
        """), {"run": run}).scalar()
        if not exists:
            raise ApiError(404, "Calibration schedule not found.")
        frame = react_calibration_schedule.published_items(session, run)
    if not format_name:
        return JSONResponse(workflows.json_records(frame))
    mime = "application/pdf" if format_name == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(report_bytes(frame, format_name, "Calibration Schedule", max_columns=len(frame.columns)),
                    media_type=mime, headers={"Content-Disposition": f'attachment; filename="calibration_schedule_{run}.{format_name}"'})


async def calibration_published_edit(request):
    require_origin(request)
    return await run_in_threadpool(update_calibration_published_item, request, await json_payload(request, limit=40 * 1024))


def update_calibration_published_item(request, data):
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            track_schedule_changes(session, "Edit Calibration stop")
            updated = react_calibration_schedule.update_published_item(
                session, request.path_params["run"], request.path_params["item"], data, actor["username"],
            )
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if not updated:
            raise ApiError(404, "Calibration stop not found.")
        session.commit()
    return JSONResponse({"updated": True})


async def calibration_published_delete(request):
    require_origin(request)
    return await run_in_threadpool(delete_calibration_published, request, await json_payload(request, limit=1024))


def delete_calibration_published(request, data):
    actor, slug, schema = workspace_context(request)
    if data.get("confirmation") != "DELETE":
        raise ApiError(400, "Type DELETE to confirm.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            track_schedule_changes(session, "Delete Calibration stop" if request.path_params.get("item") else "Delete Calibration schedule")
            result = react_calibration_schedule.delete_published(
                session, request.path_params["run"], request.path_params.get("item"), actor["username"],
            )
        except ValueError as error:
            raise ApiError(409, str(error)) from None
        if result is None:
            raise ApiError(404, "Calibration schedule or stop not found.")
        session.commit()
    return JSONResponse(result)


async def calibration_published_push(request):
    require_origin(request)
    return await run_in_threadpool(push_calibration_published, request, await json_payload(request, limit=48 * 1024))


def push_calibration_published(request, data):
    actor, slug, schema = workspace_context(request)
    preview = data.get("preview") is True
    if not preview and data.get("confirm") is not True:
        raise ApiError(400, "Confirm the reviewed pushback before applying it.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            if not preview:
                track_schedule_changes(session, "Push Calibration schedule")
            result = react_calibration_schedule.push_published(
                session, request.path_params["run"], data, actor["username"], preview=preview,
            )
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if result is None:
            raise ApiError(404, "Calibration schedule not found.")
        if not preview:
            session.commit()
    return JSONResponse(result)


def calibration_planning_options(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return JSONResponse(react_calibration_schedule.options(session))


async def calibration_planning_action(request):
    require_origin(request)
    return await run_in_threadpool(
        process_service_planning, request, await json_payload(request, limit=32 * 1024), react_calibration_schedule, "calibration",
    )


def process_service_planning(request, data, adapter, prefix):
    actor, slug, schema = workspace_context(request)
    operation = request.path_params["operation"]
    if operation not in {"draft", "publish", "xlsx", "pdf", "csv", "html", "route-csv"} and not (
        prefix == "bet" and operation in {"check", "area-route", "manual-csv"}
    ):
        raise ApiError(404, "Planning action not found.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if operation == "check":
                return JSONResponse(adapter.prepare(session, data, check=True))
            if operation == "area-route":
                return JSONResponse(adapter.area_route(session, data))
            if operation == "manual-csv":
                return Response(adapter.manual_csv(session, data), media_type="text/csv", headers={
                    "Content-Disposition": 'attachment; filename="brand_enhancement_manual_route.csv"',
                })
            if operation == "publish":
                actor = confirm_workspace_access(request, session, actor, slug)
                track_schedule_changes(session, "Publish BET schedule" if prefix == "bet" else "Publish Calibration schedule")
            result = adapter.prepare(session, data, actor=actor["username"] if operation == "publish" else None)
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if operation in {"draft", "publish"}:
        return JSONResponse(result)
    if not result["rows"] or data.get("signature") != result["signature"]:
        raise ApiError(409, "Generate and review the draft again before exporting.")
    if operation == "html":
        try:
            content = adapter.draft_map(result["rows"])
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        return Response(content, media_type="text/html", headers={
            "Content-Disposition": f'attachment; filename="{prefix}_route_map.html"',
        })
    import pandas as pd
    from src.schedule_views import report_bytes
    if operation == "route-csv":
        from src.maps import route_preview_rows, route_preview_table
        mapped = route_preview_rows(pd.DataFrame(result["rows"]))
        if mapped.empty:
            raise ApiError(400, "No stops with coordinates are available for the route.")
        mapped["schedule_date"] = pd.to_datetime(mapped["schedule_date"]).dt.date
        filename = "brand_enhancement_draft_route.csv" if prefix == "bet" else "calibration_route.csv"
        return Response(report_bytes(route_preview_table(mapped), "csv", "Route stops"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    mime = {"csv": "text/csv", "pdf": "application/pdf",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[operation]
    return Response(
        report_bytes(pd.DataFrame(result["rows"]).drop(columns="store_id"), operation, adapter.GROUP + " draft schedule"),
        media_type=mime, headers={"Content-Disposition": f'attachment; filename="{prefix}-draft.{operation}"'},
    )


def pmt_manage_read(request):
    schema = workspace_schema(request)
    run = request.path_params.get("run")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if run is not None and request.query_params.get("records") == "xlsx":
                return register_export(react_pmt_manage.plan_export(session, run), "xlsx", f"pmt_schedule_plan_{run}")
            if run is not None and "overview" in request.query_params:
                return JSONResponse(react_pmt_manage.overview(session, run, request.query_params))
            if run is not None and "health" in request.query_params:
                if request.query_params.get("trace") == "1":
                    lock = request.app.state.pmt_trace_lock
                    if not lock.acquire(blocking=False):
                        raise ApiError(429, "Another workbook check is running. Try again shortly.")
                    try:
                        return JSONResponse(react_pmt_manage.health(session, run, request.query_params))
                    finally:
                        lock.release()
                return JSONResponse(react_pmt_manage.health(session, run, request.query_params))
            if run is not None and "employee" in request.query_params:
                return JSONResponse(workflows.json_records(react_pmt_manage.candidates(
                    session, run, int(request.query_params["employee"]), request.query_params.get("direction"), review=True,
                    start=react_pmt_planning.calendar_month(request.query_params["start"]) if request.query_params.get("start") else None,
                )))
            return JSONResponse(react_pmt_manage.published(session) if run is None else react_pmt_manage.route(session, run))
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None


async def pmt_manage_write(request):
    require_origin(request)
    return await run_in_threadpool(process_pmt_change, request, await json_payload(request, limit=512 * 1024))


def process_pmt_change(request, data):
    actor, slug, schema = workspace_context(request)
    action = request.path_params["action"]
    if action not in ("review", "save", "archive-outside", "delete-plan", "preview-add", "apply-add",
                      "preview-rebuild", "apply-rebuild", "preview-conflicts", "resolve-conflicts", "match-line", "preview-route", "apply-route"):
        raise ApiError(404, "Unknown schedule action.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if action not in {"review", "preview-add", "preview-rebuild", "preview-conflicts", "match-line", "preview-route"}:
                actor = confirm_workspace_access(request, session, actor, slug)
            if action in ("preview-conflicts", "resolve-conflicts"):
                if not reconciliation_preview_available(session):
                    raise ApiError(503, "Conflict preview needs PostgreSQL temporary table access. No changes saved.")
                return JSONResponse(react_pmt_manage.resolve_conflicts(
                    session, request.path_params["run"], data, actor["email"] or actor["username"],
                    save=action == "resolve-conflicts",
                ))
            if action in ("preview-rebuild", "apply-rebuild"):
                return JSONResponse(react_pmt_manage.rebuild(
                    session, request.path_params["run"], data, actor["email"] or actor["username"], save=action == "apply-rebuild",
                ))
            if action == "match-line":
                return JSONResponse(react_pmt_manage.match_route(session, request.path_params["run"], data))
            if action in ("preview-add", "apply-add", "preview-route", "apply-route"):
                return JSONResponse(react_pmt_manage.add_stops(
                    session, request.path_params["run"], data, actor["email"] or actor["username"],
                    save=action.startswith("apply-"), replace=action.endswith("-route"),
                ))
            if action in ("archive-outside", "delete-plan"):
                return JSONResponse(react_pmt_manage.cleanup(
                    session, request.path_params["run"], data, actor["email"] or actor["username"], action,
                ))
            return JSONResponse(react_pmt_manage.change(
                session, request.path_params["run"], data, actor["email"] or actor["username"], save=action == "save",
            ))
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def pmt_planning_properties(request):
    from src import react_pmt_routes

    actor, _, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if request.query_params.get("locations") == "1":
            return safe_json(react_pmt_planning.missing_locations(session))
        result = react_pmt_planning.properties(session)
        if request.state.modules[modules.ROUTES]:
            result["saved_route"] = react_pmt_routes.stored(session, react_pmt_routes.draft_key(actor, request.path_params["workspace"]))
        return safe_json(result)


async def pmt_planning_action(request):
    require_origin(request)
    if request.headers.get("content-type", "").partition(";")[0] == "multipart/form-data":
        context = await run_in_threadpool(workspace_context, request)
        operation = request.path_params["operation"]
        if operation not in {"draft", "publish-review", *("draft-" + name for name in react_pmt_planning.DRAFT_EXPORTS),
                             *("publish-" + name for name in react_pmt_planning.PUBLISH_ACTIONS)}:
            raise ApiError(400, "Use a temporary assignment file only for planning.")
        if not request.state.modules["PMT assignment import"]:
            raise ApiError(403, "PMT assignment import is currently disabled by an administrator.")
        data, upload = await temporary_pmt_upload(request)
        return await run_in_threadpool(plan_with_workbook, request, data, upload, context)
    data = await json_payload(request, limit=512 * 1024)
    return await run_in_threadpool(process_pmt_planning, request, data)


async def temporary_pmt_upload(request):
    async def bounded():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 11 * 1024 * 1024:
                raise MultiPartException("Upload too large")
            yield chunk
    try:
        form = await MultiPartParser(request.headers, bounded(), max_files=1, max_fields=1,
                                     max_part_size=512 * 1024).parse()
    except MultiPartException:
        raise ApiError(400, "Send a draft and one assignment workbook up to 10 MB.") from None
    try:
        upload = form.get("workbook")
        data = json.loads(form.get("plan"))
        if (not isinstance(upload, UploadFile) or not upload.filename or not isinstance(data, dict)
                or not isinstance(data.get("source"), dict) or not isinstance(data["source"].get("sheet"), str)):
            raise ValueError()
        payload = await upload.read(10 * 1024 * 1024 + 1)
        if len(payload) > 10 * 1024 * 1024:
            raise ApiError(413, "Use an assignment workbook up to 10 MB.")
        return data, (upload.filename, payload)
    except (TypeError, ValueError):
        raise ApiError(400, "Provide the reviewed assignment file, mapping and draft options.") from None
    finally:
        await form.close()


def plan_with_workbook(request, data, upload, context):
    lock = request.app.state.equipment_import_lock
    if not lock.acquire(blocking=False):
        raise ApiError(429, "Another workbook is being processed. Try again shortly.")
    try:
        return process_pmt_planning(request, data, upload, context)
    finally:
        lock.release()


def process_pmt_planning(request, data, upload=None, context=None):
    actor, slug, schema = context or workspace_context(request)
    operation = request.path_params["operation"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if (upload or operation in {"publish-" + action for action in react_pmt_planning.PUBLISH_ACTIONS}
                    or operation in {"rotation-save", "rotation-edit", "save-locations", "targets", "apply-priority"}):
                actor = confirm_workspace_access(request, session, actor, slug)
            if operation in ("rotation", "rotation-save", "rotation-edit", "rotation-export", "rotation-backlog"):
                from src.react_pmt_rotation import review
                response = review(session, data, operation, actor["email"] or actor["username"])
                if isinstance(response, bytes):
                    return Response(response, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                    headers={"Content-Disposition": f'attachment; filename="pmt-{operation}.xlsx"'})
                return JSONResponse(response)
            if not request.state.modules[modules.ROUTES] and any(
                    key in data for key in ("route_choices","preview_route","saved_version")):
                raise ApiError(403, "Draft route editing is disabled by an administrator.")
            if upload and not request.state.modules["PMT assignment import"]:
                raise ApiError(403, "PMT assignment import is disabled by an administrator.")
            temporary = None
            if upload:
                from src.react_pmt_assignments import assignments
                temporary = assignments(session, schema, actor["email"] or actor["username"],
                                        *upload, data["source"], temporary=True)
            preview = partial(react_pmt_planning.draft_preview, session, data, temporary=temporary)
            if operation == "draft":
                result = preview()
                if result.get("draft") and temporary is None:
                    import pandas as pd
                    from src import react_pmt_routes
                    from src.react_pmt_guards import publication_holds

                    key = react_pmt_routes.draft_key(actor, request.path_params["workspace"])
                    saved = react_pmt_routes.stored(session, key)
                    if saved and saved.get("draft_version") == result["draft_version"]:
                        session.info["publishing_draft"] = key
                    _, result["conflicts"] = publication_holds(
                        session, pd.DataFrame(result["draft"]), monthly=data.get("mode") == "Monthly store list only",
                        mode=react_pmt_planning.schedule_mode(data))
                return JSONResponse(result)
            if operation in ("save-route", "discard-route"):
                from src import react_pmt_routes

                actor = confirm_workspace_access(request, session, actor, slug)
                discard = operation == "discard-route"
                if discard and data.get("confirm") is not True:
                    raise ApiError(400, "Confirm discarding this saved draft.")
                if data.get("preview_route") is not None:
                    raise ApiError(400, "Finish ordering the route before saving.")
                if temporary is not None:
                    raise ApiError(400, "Save workbook assignments before saving route choices.")
                result = {} if discard else preview()
                if not discard:
                    react_pmt_routes.validate_pending(data, result["draft"])
                key = react_pmt_routes.draft_key(actor, request.path_params["workspace"])
                result["saved_route"] = react_pmt_routes.store(
                    session, key, data, discard, draft_version=result.get('draft_version'),rows=result.get('draft',[]))
                session.commit()
                return JSONResponse(result)
            variant = operation.removeprefix("draft-")
            if operation.startswith("draft-") and variant in react_pmt_planning.DRAFT_EXPORTS:
                extension = react_pmt_planning.DRAFT_EXPORTS[variant]
                content = preview(export_format=variant)
                mime = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "csv": "text/csv", "html": "text/html"}[extension]
                name = "pmt-draft" if variant == extension else "pmt-draft-" + variant
                return Response(content, media_type=mime, headers={
                    "Content-Disposition": f"attachment; filename={name}.{extension}",
                })
            if operation == "publish-review" or operation in {"publish-" + action for action in react_pmt_planning.PUBLISH_ACTIONS}:
                review_only = operation == "publish-review"
                if not review_only and operation != "publish-" + str(data.get("publication", "new-cycle")):
                    raise ApiError(400, "Review the chosen publication option before saving.")
                if "pending" in data or "other_pending" in data:
                    raise ApiError(400, "Finish the custom sequences before reviewing publication.")
                if "saved_version" in data:
                    from src import react_pmt_routes

                    key = react_pmt_routes.draft_key(actor, request.path_params["workspace"])
                    from src.pmt_carryover import lock_import_writes
                    lock_import_writes(session)
                    react_pmt_routes.check_publication(session, key, data, consume=not review_only)
                    session.info["publishing_draft"] = key
                if review_only:
                    return JSONResponse(preview(review=True))
                return JSONResponse(preview(actor=actor["email"] or actor["username"]))
            if operation == "locate":
                return JSONResponse(react_pmt_planning.locate(session, data))
            if operation == "save-locations":
                return JSONResponse(react_pmt_planning.save_locations(session, data, actor["email"] or actor["username"]))
            if operation == "targets":
                return JSONResponse(react_pmt_planning.save_targets(session, data, actor["email"] or actor["username"]))
            if operation == "priority":
                return JSONResponse(react_pmt_planning.priority_preview(session, data))
            if operation == "apply-priority":
                return JSONResponse(react_pmt_planning.priority_preview(session, data, actor["email"] or actor["username"]))
            raise ApiError(404, "Planning operation not found.")
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def equipment_settings(request):
    from src import equipment_reporting_settings as settings, equipment_reporting_store as storage

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        config = storage.configuration(session)
    return JSONResponse({"values": settings.form_values(config), "revision": storage.configuration_revision(config),
                         "numeric": settings.NUMERIC_FIELDS, "classifications": settings.ASSIGNEE_CLASSES})


async def write_equipment_settings(request):
    require_origin(request)
    data = await json_payload(request, limit=65536)
    return await run_in_threadpool(save_equipment_settings, request, data)


def save_equipment_settings(request, data):
    from src import equipment_reporting_settings as settings, equipment_reporting_store as storage

    actor, slug, schema = workspace_context(request)
    revision = data.get("revision")
    if not isinstance(revision, str) or len(revision) != 64:
        raise ApiError(400, "Load the latest reporting settings before saving.")
    try:
        parsed = settings.parse_form(data.get("values"))
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            storage.save_configuration(session, parsed, expected_revision=revision)
            session.commit()
    except storage.EquipmentConfigurationConflict as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    return equipment_settings(request)


def dashboard_equipment(request):
    schema = workspace_schema(request)
    params = request.query_params
    identifier = params.get("snapshot")
    filters = {key: params[key] for key in workflows.ORG_FILTERS if params.get(key)}
    if any(len(value) > 250 for value in filters.values()):
        raise ApiError(400, "Invalid dashboard equipment scope.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshots = workflows.reporting_snapshots(session)
        if not snapshots and not identifier:
            return JSONResponse({"snapshot": None})
        snapshot = next((row for row in snapshots if not identifier or str(row["id"]) == identifier), None)
        if not snapshot:
            raise ApiError(404, "The selected reporting snapshot is unavailable.")
        try:
            result = workflows.dashboard_equipment(session, snapshot, filters, bool(filters) or params.get("detail") == "1")
        except ValueError:
            raise ApiError(400, "Check the equipment reporting snapshot and selected scope.") from None
        result["scope"] = filters
        result["snapshots"] = [{key: row[key] for key in ("id", "cycle", "date", "label")} for row in snapshots]
        return safe_json(result)


def equipment_snapshots(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(workflows.reporting_snapshots(session))


def equipment_snapshot(request):
    actor, _, schema = workspace_context(request)
    query, page = search_params(request)
    filters = {key: request.query_params[key] for key in (*workflows.ORG_FILTERS, "status", "technician") if key in request.query_params}
    if any(len(value) > 250 for value in filters.values()):
        raise ApiError(400, "Invalid reporting filter.")
    snapshot_id = request.path_params["snapshot"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session) if row["id"] == snapshot_id), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        release_month = request.query_params.get("release_month")
        technician = request.query_params.get("reported_technician")
        if (release_month is None) != (technician is None) or (technician is not None and len(technician) > 250):
            raise ApiError(400, "Select a release month and reported technician together.")
        dispatch = request.query_params.get("dispatch_month")
        if dispatch is not None:
            if release_month is not None or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[012])-01", dispatch):
                raise ApiError(400, "Choose one dispatch month or a technician release.")
            release_month = dispatch
        assignee = request.query_params.get("order_technician", "")
        scope = request.query_params.get("order_scope", "all")
        store = request.query_params.get("order_store", "")
        if len(store) > 2000 or len(assignee) > 250 or scope not in ("all", "open", "eligible", "excluded"):
            raise ApiError(400, "Invalid equipment work order filter.")
        return JSONResponse(workflows.equipment_overview(
            session, snapshot, filters, query, page, release_month, technician,
            order_technician=assignee, order_store=store, order_scope=scope,
            orders_only=request.query_params.get("orders_only") == "1",
            schedule_source=request.query_params.get("source"),
            profile=" ".join(str(actor.get(key) or "") for key in ("first_name", "last_name")),
        ))


def equipment_sources(request):
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        cycle = session.scalar(text("select cycle from equipment_reporting_snapshots where id=:id and status='Validated'"),
                               {"id": request.path_params["snapshot"]})
        if not cycle:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            sources, _ = workflows.equipment_schedule_choices(session, cycle.replace("-H", " H"))
        except (ValueError, SQLAlchemyError):
            raise ApiError(409, "Schedule choices are unavailable. Workbook totals are still available.") from None
    return safe_json(sources)


def comparison_stores(orders):
    # A corrected store number can put the same order at two locations across cutoffs.
    numbers = {o["store"] for o in orders if o["store"]}
    numbers.update(o["prior_store"] for o in orders if o.get("earlier_portfolio") and o["prior_store"])
    return numbers


def comparison_detail(params):
    from src.equipment_changes import ORDER_CHANGES

    key = params["assignment"]
    measure = params.get("measure", "orders")
    change = params.get("change", "all")
    allowed = {"stores": {"done0":"Earlier completed", "done1":"Later completed"}, "orders": ORDER_CHANGES}
    if len(key) > 250 or measure not in allowed:
        raise ApiError(400, "Choose a valid assignment and comparison measure.")
    label = {"new":"Newly complete", "all":"Matched", "portfolio":"Portfolio",
             "excluded0":"Excluded earlier", "excluded1":"Excluded later", **allowed[measure]}.get(change)
    if not label:
        raise ApiError(400, "Choose a valid comparison count.")
    return dict(key=key, stores=measure=="stores", newly=change=="new", change=change, label=label)


def comparison_context(previous, current, filters, search):
    def source(snapshot):
        uploaded = snapshot["imported_at"]
        timestamp = (uploaded.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                     if uploaded.utcoffset() is not None else f"{uploaded} (time zone unknown)")
        return f"{snapshot['file']} #{snapshot['id']} as of {snapshot['date']} · Uploaded {timestamp}"

    days = (current["date"] - previous["date"]).days
    interval = ("Same-date restatement · 0 calendar days" if not days else
                f"{days} calendar day{'s' if days != 1 else ''}")
    population = ", ".join(f"{key}={value}" for key, value in sorted(filters.items())) or "All records"
    if search:
        population += f" · Name contains {search}"
    return "\n".join((
        f"PMT {current['cycle']} · {current['scope']} · {current['label']} · {interval}",
        "Earlier · " + source(previous),
        "Later · " + source(current),
        population,
        "Assigned workload. Gain in percentage points = 100 × (later matched done minus earlier matched done) / matched eligible count. "
        "Store matching requires unchanged order membership. Excluded = eligible minus matched.",
        "Raw portfolio change compares each report’s own completion percentage. Transfers can change it without closures.",
        "Newly complete means open earlier and shown complete later. Completion actor, workdays and daily rates are unknown.",
    ))


def equipment_compare_snapshots(request):
    schema = workspace_schema(request)
    params = request.query_params
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "technician", "status") if key in params}
    if any(len(value) > 250 for value in filters.values()):
        raise ApiError(400, "Invalid reporting filter.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshots = {row["id"]: row for row in workflows.reporting_snapshots(session)}
        current = snapshots.get(request.path_params["snapshot"])
        if current is None:
            raise ApiError(404, "Reporting snapshot not found.")
        if "previous" not in request.path_params:
            return safe_json(workflows.equipment_history(session, snapshots.values(), current, filters))
        previous = snapshots.get(request.path_params["previous"])
        if previous is None:
            raise ApiError(404, "Reporting snapshot not found.")
        if ((previous["date"], previous["id"]) >= (current["date"], current["id"])
                or any(current[key] != previous[key] for key in ("cycle", "scope", "label"))):
            raise ApiError(400, "Choose an earlier or same-date snapshot from the same reporting cycle and scope.")
        detail = None
        if "assignment" in params:
            detail = comparison_detail(params)
        visits = None
        plan = ""
        historical = params.get("visit_history") == "1"
        if historical and not params.get("visit_run"):
            raise ApiError(400, "Choose a saved schedule for historical visits.")
        if params.get("visit_run"):
            if not request.state.modules[modules.PUBLISHED]:
                raise ApiError(403, "Schedule access is unavailable.")
            from collections import Counter
            from src.pmt_evidence import cycle_for
            from src.pmt_schedule_reader import (get_current_active_pmt_schedule_rows,
                                                  display_schedule_dates, distinguish_technicians)

            cycle = current["cycle"].replace("-H"," H")
            statuses = {"snapshot", "archived", "historical"} if historical else {"published"}
            run = next((r for r in workflows.published_runs(session)
                        if str(r["id"]) == params["visit_run"] and r["status"].strip().lower() in statuses
                        and r["cycle_start"] and r["cycle_end"]
                        and cycle_for(r["cycle_start"]) <= cycle <= cycle_for(r["cycle_end"])), None)
            if not run:
                raise ApiError(404, "Choose an available schedule for the reporting cycle and revision.")
            stops = get_current_active_pmt_schedule_rows(run["id"], include_completed=True,
                                                         deduplicate=False, session=session, include_snapshot=historical)
            stops = stops.loc[stops.schedule_date.map(lambda day: cycle_for(date.fromisoformat(str(day)[:10])) == cycle)]
            numbers = stops.store_number.map(workflows.metrics.store_number)
            visits = Counter(numbers)
            plan = f"{run['status']} run #{run['id']} · {run['run_name']}"
            if historical and detail is not None:
                stops = distinguish_technicians(display_schedule_dates(stops, run.get("schedule_mode")))
        result = workflows.equipment_snapshot_comparison(session, previous, current, filters,
                                                         detail=detail, visits=visits)
    import pandas as pd
    title = "Since last report"
    search = params.get("name", "").strip().casefold()
    if len(search) > 250:
        raise ApiError(400, "Use a shorter name.")
    context = comparison_context(previous, current, filters, search)
    if plan:
        basis = "Saved historical" if historical else "Current"
        context += f" · {plan} · {basis} visits at later eligible stores, all technicians. Shared stores can appear on several rows."
    if detail is not None:
        context += f" · {detail['key'] or 'Unverified assignment'} · {detail['label']} " + ("stores" if detail["stores"] else "orders")
        section = "Comparable orders" if detail["change"] in ("all","new") else "Reported orders"
        records = pd.DataFrame(result)
        if not records.empty:
            position = records.columns.get_loc("completed_by") + 1
            records.insert(position, "earlier_as_of", previous["date"].isoformat())
            records.insert(position + 1, "later_as_of", current["date"].isoformat())
        tables = {section: records}
        page = params.get("page", "1")
        if not re.fullmatch("[1-9][0-9]{0,6}", page):
            raise ApiError(400, "Choose a valid detail page.")
        start = (int(page)-1)*25
        locations = comparison_stores(result)
        result = dict(rows=result[start:start+25], total=len(result), label=detail["label"], stores=len(locations))
        if historical:
            saved = stops.loc[numbers.isin(locations)]
            fields = ["schedule_item_id", "schedule_date", "sequence_number", "employee_id", "technician",
                      "store_number", "city", "status"]
            result["saved_visits"] = workflows.json_records(saved.reindex(columns=[*fields, "latitude", "longitude"]))
            tables["Saved visits"] = saved.reindex(columns=fields)
            context += " Saved visits list covers the matching locations in this detail. Names, store numbers and coordinates use current records."
    else:
        rows = [row for row in result["changes"] if search in row["technician"].casefold()]
        result["scope"] = filters
        result["changes"] = rows
        columns = {"technician":"Reported assignment", "eligible0":"Previous eligible", "closed0":"Previous done",
                   "eligible1":"Current eligible", "closed1":"Current done", "matched":"Matched orders",
                   "before":"Matched previous done", "after":"Matched current done", "gain":"Gain pp", "newly":"Newly complete"}
        stores = {"technician":"Reported assignment", "stores0":"Previous stores", "done0":"Previous done",
                  "stores1":"Current stores", "done1":"Current done", "comparable_stores":"Matched stores",
                  "stores_before":"Matched previous done", "stores_after":"Matched current done",
                  "stores_gain":"Gain pp", "new_stores":"Newly complete"}
        if plan:
            stores["scheduled_visits"] = "Scheduled visits"
            result["visit_plan"] = plan
            result["visit_history"] = historical
        frame = pd.DataFrame(rows)
        for fields, total, done, sample, prefix, newly in (
            (columns, "eligible", "closed", "matched", "", "newly"),
            (stores, "stores", "done", "comparable_stores", "stores_", "new_stores"),
        ):
            if frame.empty:
                break
            frame.loc[frame[sample].eq(0), newly] = None
            for side, period, matched in (("0", "Earlier", "before"), ("1", "Later", "after")):
                for name, numerator, denominator in (("portfolio", done+side, total+side),
                                                     ("matched", prefix+matched, sample)):
                    key = prefix + name + side
                    frame[key] = 100 * frame[numerator] / frame[denominator].replace(0, float("nan"))
                    fields[key] = period + " " + name + " %"
                key = prefix + "excluded" + side
                frame[key] = frame[total+side] - frame[sample]
                fields[key] = period + " excluded"
            fields[prefix+"portfolio_change"] = "raw_portfolio_change"
        tables = {"Work orders": frame.reindex(columns=list(columns)).rename(columns=columns),
                  "Stores": frame.reindex(columns=list(stores)).rename(columns=stores),
                  "Scope changes": frame.reindex(columns="technician open orders_per_store added missing uncertain incoming outgoing reopened cancelled unknown unlocated".split())}
    parts = equipment_parts(title, context, tables)
    if "format" in params:
        if params["format"] not in EQUIPMENT_EXPORT_LIMITS:
            raise ApiError(400, "Choose Excel or PDF.")
        return equipment_document(title, context, tables, params["format"], "snapshot-changes", params, parts)
    return JSONResponse({**result, "parts": parts})


EQUIPMENT_EXPORT_LIMITS = {"pdf": 5000, "xlsx": 125000}


def equipment_parts(title, context, tables, revision=None):
    total = sum(map(len, tables.values()))
    # Keep wide, styled Excel tables within the same memory budget as narrower reports.
    width = max((len(frame.columns) for frame in tables.values() if len(frame)), default=1)
    limits = {**EQUIPMENT_EXPORT_LIMITS, "xlsx": min(EQUIPMENT_EXPORT_LIMITS["xlsx"], 300000 // max(width, 1))}
    return {"total": total, "limits": limits,
            "review": revision or workflows.equipment_report_revision(title, context, tables)}


def equipment_document(title, context, tables, output, filename, params, parts):
    from src.equipment_reporting_exports import excel_report, pdf_report

    limit = parts.get("limits", EQUIPMENT_EXPORT_LIMITS)[output]
    total = parts.get("total", 0)
    if "review" in params and params["review"] != parts["review"]:
        raise ApiError(409, "The equipment results changed. Refresh the report before downloading.")
    if total > limit:
        if params.get("review") != parts["review"]:
            raise ApiError(409, "Refresh the report and download all parts from the same preview.")
        value = params.get("part", "")
        count = (total + limit - 1) // limit
        if not re.fullmatch(r"[1-9][0-9]{0,7}", value) or int(value) > count:
            raise ApiError(400, "Choose an available report part.")
        start = (int(value) - 1) * limit
        end = min(start + limit, total)
        offset = 0
        selected = {}
        for name, frame in tables.items():
            first, last = max(0, start - offset), min(len(frame), end - offset)
            if first < last or (frame.empty and int(value) == 1):
                selected[name] = frame.iloc[first:last]
            offset += len(frame)
        tables = selected
        context += f" · Part {value} of {count} · Rows {start + 1:,}–{end:,} of {total:,}"
        filename += f"-part-{value}"
    elif "part" in params:
        raise ApiError(409, "The selection changed. Refresh the report before downloading.")
    if output == "pdf":
        body, mime = pdf_report(title, context, tables), "application/pdf"
    else:
        body, mime = excel_report(title, context, tables), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}.{output}"'})


def equipment_trend(request):
    from src.equipment_trend import history
    schema = workspace_schema(request)
    params = request.query_params
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshots = workflows.reporting_snapshots(session)
        selected = next((s for s in snapshots if s["id"] == request.path_params["snapshot"]), None)
        if not selected:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            context, rows, tables, employee = history(session, snapshots, selected, params)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    detail = "detail_month" in params
    title = "PMT technician monthly orders" if detail else "PMT technician trend"
    parts = equipment_parts(title, context, tables)
    if "format" in params:
        if params["format"] not in EQUIPMENT_EXPORT_LIMITS:
            raise ApiError(400, "Choose Excel or PDF.")
        if params.get("review") != parts["review"]:
            raise ApiError(409, "Refresh technician history before downloading.")
        return equipment_document(title,context,tables,params["format"],"technician-trend",params,parts)
    if detail:
        _, page = search_params(request)
        rows = rows[workflows._report_slice(page)]
    result = dict(context=context, rows=rows, parts=parts)
    if employee and request.state.modules[modules.GPS]:
        result["travel_employee"] = employee
    return safe_json(result)


def equipment_team(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many technician filters.")
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            return JSONResponse(workflows.equipment_team(session, snapshot, filters, params, page))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def equipment_performance(request):
    actor, _, schema = workspace_context(request)
    _, page = search_params(request)
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many equipment comparison filters.")
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    profile = " ".join(str(actor.get(key) or "") for key in ("first_name", "last_name"))
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            return JSONResponse(workflows.equipment_performance(session, snapshot, profile, filters, params, page))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def equipment_incomplete(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many incomplete-store filters.")
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            return JSONResponse(workflows.equipment_incomplete(session, snapshot, filters, params, page))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def equipment_reference_review(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    if any(len(value) > 250 for value in filters.values()):
        raise ApiError(400, "Invalid reporting filter.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        return JSONResponse(workflows.equipment_reference_review(session, snapshot, filters, page))


def equipment_outstanding(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many outstanding equipment filters.")
    output = params.get("format")
    if output is not None and output not in {"xlsx", "pdf"}:
        raise ApiError(400, "Choose Excel or PDF.")
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            result, context, tables = workflows.equipment_outstanding(session, snapshot, filters, params, page)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    title = "Outstanding Equipment PM Report"
    parts = equipment_parts(title, context, tables)
    if output is None:
        return JSONResponse({**result, "parts": parts})
    if not result["total"]:
        raise ApiError(400, "Choose filters with open work.")
    return equipment_document(title, context, tables, output, "outstanding-equipment", params, parts)


def equipment_store_detail(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    output = params.get("format")
    number = params.get("store", "")
    if len(number) > 32 or (output is not None and output not in {"xlsx", "pdf"}):
        raise ApiError(400, "Enter a store number and choose Excel or PDF for downloads.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            result = workflows.equipment_store_detail(session, snapshot, number, params.get("mode", "all"), params.get("source"), params)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if result is None:
        raise ApiError(404, "No authorized work orders or schedule rows match this store.")
    details, table = result
    context = f"{details['number']} · {snapshot['cycle']} · Data as of {snapshot['date']}"
    for key in ("equipment", "status"):
        if params.get(key):
            context += " · " + params[key]
    title, tables = "Equipment Store Report", {"Work Orders": table}
    parts = equipment_parts(title, context, tables)
    if output is None:
        start = (page - 1) * 25
        return JSONResponse({**details, "parts": parts, "total": len(table),
                             "orders": workflows.json_records(table.iloc[start:start + 25])})
    if table.empty:
        raise ApiError(400, "Choose a store status with data.")
    return equipment_document(title, context, tables, output, f"equipment-store-{details['number']}", params, parts)


def equipment_report(request):
    schema = workspace_schema(request)
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many report filters.")
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    output = params.get("format")
    if output is not None and output not in {"xlsx", "pdf"}:
        raise ApiError(400, "Choose Excel or PDF.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            options, report = workflows.equipment_report(session, snapshot, filters, params)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if report is None:
        return JSONResponse(options)
    title, context, tables, has_data = report
    row_count = sum(len(table) for table in tables.values())
    revision = workflows.equipment_report_revision(title, context, tables)
    parts = equipment_parts(title, context, tables, revision)
    if "review" in params and params["review"] != revision:
        raise ApiError(409, "Report data changed. Preview the report again before continuing.")
    if output is None:
        section = params.get("preview_section")
        if section is not None:
            if section not in tables:
                raise ApiError(400, "Choose a section from this report.")
            try:
                return JSONResponse(workflows.equipment_preview_page(section, tables[section], int(params.get("page", "1"))))
            except ValueError:
                raise ApiError(400, "Choose a valid report page.") from None
        return JSONResponse({"title": title, "context": context, "has_data": has_data, "row_count": row_count, "review": revision, "parts": parts,
                             "sections": [workflows.equipment_preview_page(name, table, 1) for name, table in tables.items()]})
    if not has_data:
        raise ApiError(400, "Choose a report with data.")
    return equipment_document(title, context, tables, output, "equipment-report", params, parts)


def equipment_planned_progress(request):
    schema = workspace_schema(request)
    _, page = search_params(request)
    params = request.query_params
    filters = {key: params[key] for key in (*workflows.ORG_FILTERS, "status") if key in params}
    source, month, technician = (params.get(key) for key in ("source", "month", "technician"))
    store_status = params.get("store_status")
    detail_kind = params.get("detail", "stores")
    if any(len(value) > 250 for value in (*filters.values(), source or "", month or "", technician or "")):
        raise ApiError(400, "Invalid reporting filter.")
    if detail_kind not in {"stores", "orders", "reported", "unscheduled"} or (detail_kind == "orders" and (not month or technician is None)):
        raise ApiError(400, "Select a scheduled month and technician to view outstanding work.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        snapshot = next((row for row in workflows.reporting_snapshots(session)
                         if row["id"] == request.path_params["snapshot"]), None)
        if snapshot is None:
            raise ApiError(404, "Reporting snapshot not found.")
        try:
            return JSONResponse(workflows.equipment_planned_progress(
                session, snapshot, filters, source, month, technician, page, store_status, detail_kind, params.get("priority"),
                earliest=params.get("earliest") == "1", overview_technician=params.get("overview_technician"),
            ))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


async def work_order_import(request):
    require_origin(request)
    actor, slug, schema = await run_in_threadpool(workspace_context, request)
    filename, payload = await read_file(request, workflows.EQUIPMENT_UPLOAD_LIMIT)
    return await run_in_threadpool(process_work_order_import, request, actor, slug, schema, filename, payload)


def process_work_order_import(request, actor, slug, schema, filename, payload):
    params = request.query_params
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many workbook mapping inputs.")
    if params.get("format") not in {None, "duplicates"} or (params.get("format") and params.get("confirm") == "true"):
        raise ApiError(400, "Choose import or duplicate workbook export.")
    lock = request.app.state.equipment_import_lock
    if not lock.acquire(blocking=False):
        raise ApiError(429, "Another workbook is being processed. Try again shortly.")
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            result = workflows.work_order_import(session, slug, actor["email"] or actor["username"], filename, payload, params)
            if params.get("confirm") == "true":
                session.commit()
        if params.get("format") == "duplicates":
            return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": 'attachment; filename="pm_work_order_duplicate_preview.xlsx"'})
        return JSONResponse(result)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    finally:
        lock.release()


def work_order_duration_rules(request):
    from src.pm_work_order_analytics import duration_rules

    _, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(duration_rules(session, slug))


async def write_work_order_duration_rule(request):
    require_origin(request)
    data = await json_payload(request, limit=16384)
    return await run_in_threadpool(save_work_order_duration_rule, request, data)


def save_work_order_duration_rule(request, data):
    from src.react_undo import track_operation
    from src.pm_work_order_analytics import add_duration_rule

    actor, slug, schema = workspace_context(request)
    fields = {"rule_name": 180, "category": 180, "subcategory": 180, "line_of_service": 180,
              "work_type": 120, "short_description_pattern": 255, "notes": 4000}
    rule = {}
    for key, maximum in fields.items():
        value = data.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > maximum:
            raise ApiError(400, f"Invalid {key.replace('_', ' ')}.")
        rule[key] = value.strip()
    if not rule["rule_name"]:
        raise ApiError(400, "Enter a rule name.")
    for key in ("min_minutes", "max_minutes"):
        value = data.get(key)
        if value is not None and (type(value) not in {int, float} or value < 0 or value > 1e308 or not isfinite(value)):
            raise ApiError(400, "Enter valid nonnegative duration bounds.")
        rule[key] = value or None
    minimum, maximum = rule["min_minutes"], rule["max_minutes"]
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ApiError(400, "Minimum duration must be at most the maximum duration.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        session.execute(text("set local lock_timeout = '2s'"))
        session.execute(text("lock table undo_snapshots, pm_work_order_duration_rules in share row exclusive mode"))
        track_operation(session, "pm_work_order_duration_rules", "PM work order duration rule")
        add_duration_rule(session, slug, rule)
        session.commit()
    return JSONResponse({"ok": True}, status_code=201)


def work_order_changes(request):
    _, slug, schema = workspace_context(request)
    _, page = search_params(request)
    params = request.query_params
    output = params.get("format")
    kinds = params.getlist("event_type")
    run = params.get("run")
    if output not in {None, "xlsx"} or len(kinds) > 30 or any(len(kind) > 80 for kind in kinds):
        raise ApiError(400, "Choose valid work-order change filters.")
    if run is not None and (not run.isascii() or not run.isdecimal() or len(run) > 9):
        raise ApiError(400, "Choose a valid upload run.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        result = workflows.work_order_changes(
            session, slug, page, kinds, int(run) if run is not None else None,
            export=output == "xlsx", default_completed=params.get("default_event_type") == "completed",
        )
    if result is None:
        raise ApiError(404, "Upload run not found.")
    if output:
        return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="pm_work_order_daily_changes.xlsx"'})
    return safe_json(result)


def work_order_history(request):
    _, slug, schema = workspace_context(request)
    _, page = search_params(request)
    output = request.query_params.get("format")
    if output not in {None, "xlsx"}:
        raise ApiError(400, "Choose Excel for upload history.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if request.query_params.get("archive") == "reversed":
            from src.work_order_undo import archives
            key = request.query_params.get("id", "")
            section = request.query_params.get("section")
            if output and (not key.isascii() or not key.isdecimal() or len(key)>10 or not 0<int(key)<=2147483647):
                raise ApiError(400, "Select an archived upload.")
            result = archives(session, slug, page, int(key) if output else None, section)
            if result is None:
                raise ApiError(404, "Archived upload or report part unavailable.")
            if not output:
                return safe_json(result)
            return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": f'attachment; filename="reversed_{key}_{section}_{page}.xlsx"'})
        result = workflows.work_order_history(session, slug, page, export=output == "xlsx")
    if output:
        return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="pm_work_order_upload_history.xlsx"'})
    return safe_json(result)


def work_order_schema_diagnostic(request):
    _, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return JSONResponse(workflows.work_order_schema_diagnostic(session, slug))


def work_order_register(request):
    _, slug, schema = workspace_context(request)
    query, page = search_params(request)
    params = request.query_params
    filters = {key: params.getlist(key) for key in (*workflows.WORK_ORDER_FACETS, *workflows.ORDER_EXACT)}
    filters.update({key: params[key] for key in (*workflows.WORK_ORDER_SEARCH, *workflows.ORDER_OPTIONS, "created_start", "created_end", "size") if key in params})
    if params.get("analysis") == "category":
        filters.update({key: params[key] for key in ("analysis", "analysis_category", "analysis_subcategory", "analysis_mode") if key in params})
    elif params.get("analysis") == "technician":
        filters.update({key: params[key] for key in ("analysis", "analysis_technician") if key in params})
    elif params.get("analysis") in {"duration", "cancellations"}:
        keys = ("analysis", "analysis_technician", "repeat_threshold", "cancel_store_number", "cancel_work_order_id", "cancel_short_description")
        filters.update({key: params[key] for key in keys if key in params})
    if len(request.scope["query_string"]) > 16384:
        raise ApiError(400, "Too many work-order filters.")
    for key in ("summary_page", "repeat_page"):
        if key in params:
            if not re.fullmatch(r"[1-9][0-9]{0,7}", params[key]):
                raise ApiError(400, "Choose a valid summary page.")
            filters[key] = int(params[key])
    export = params.get("format")
    if export not in {None, "xlsx", "overview", "active", "diagnostics", "repeats"} or (export == "repeats" and filters.get("analysis") != "cancellations"):
        raise ApiError(400, "Choose Excel for work-order detail.")
    if "part" in params:
        if (export not in {"xlsx", "overview", "active"} or filters.get("analysis") == "technician"
                or not re.fullmatch(r"[1-9][0-9]{0,7}", params["part"])):
            raise ApiError(400, "Choose a numbered work order detail workbook.")
        filters.update(export_part=int(params["part"]), export_version=params.get("version"))
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            session.execute(text("set transaction isolation level repeatable read, read only"))
            result = workflows.work_order_register(session, slug, query, page, filters, export=export)
            if not export and filters.get("analysis") != "technician":
                total = result["total"]
                if filters.get("analysis") == "category" and filters.get("analysis_category"):
                    # Original category downloads include every subcategory, even when viewing one.
                    total = sum(row["total"] for row in result["subcategories"])
                if total > workflows.WORK_ORDER_EXPORT_SIZE:
                    result["export_parts"] = {
                        "total": total, "size": workflows.WORK_ORDER_EXPORT_SIZE,
                        "version": workflows.work_order_export_version(session, slug),
                    }
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if export:
        filename = "pm_work_order_filtered_detail.xlsx"
        if export == "diagnostics":
            filename = "pm_work_order_status_diagnostics.xlsx"
        elif filters.get("analysis") == "category":
            filename = "pm_work_order_category_detail.xlsx"
        elif filters.get("analysis") == "technician":
            filename = "pm_work_order_technician_summary.xlsx"
        elif filters.get("analysis") == "duration":
            filename = "pm_work_order_duration_exceptions.xlsx"
        elif filters.get("analysis") == "cancellations":
            filename = "pm_work_order_repeat_cancellations.xlsx" if export == "repeats" else "pm_work_order_canceled.xlsx"
        elif export == "overview":
            filename = "pm_work_order_filtered_overview.xlsx"
        elif export == "active":
            filename = "pm_work_order_active_filter_detail.xlsx"
        if "export_part" in filters:
            filename = filename.removesuffix(".xlsx") + f"_part_{filters['export_part']}.xlsx"
        return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    return safe_json(result)


def managed_account_details(engine, user):
    permitted = {row["id"] for row in allowed_accounts(engine, user)}
    with engine.connect() as connection:
        rows = connection.execute(text("""
            select id, first_name, last_name, email, account_slug, manager_user_id,
                   to_jsonb(u)->>'position_title' as position_title, to_jsonb(u)->>'s_number' as s_number,
                   to_jsonb(u)->>'city' as city, to_jsonb(u)->>'state' as state,
                   to_jsonb(u)->>'zip_code' as zip, coalesce(account_role, 'User') as role
            from public.app_users u where id = any(:permitted) order by id
        """), {"permitted": sorted(permitted)}).mappings().all()
    return distinguish_areas(rows)


def managed_register_scope(request, user, accounts=None):
    from src.react_management import managed_scope

    if accounts is None:
        accounts = managed_account_details(request.app.state.engine, user)
    else:
        accounts = distinguish_areas(accounts)
    selected = request.query_params.get("reporting_manager")
    if selected is None:
        return accounts, user["id"]
    if not selected or len(request.query_params.getlist("reporting_manager")) != 1:
        raise ApiError(400, "Choose one reporting manager.")
    try:
        normalized = [{**row, "role": row.get("role", row.get("account_role"))} for row in accounts]
        _, root, areas = managed_scope(normalized, user["id"], selected)
    except PermissionError:
        raise ApiError(403, "This management scope is unavailable.") from None
    return list(areas.values()), root


def managed_attendance(request):
    user = auth_required(request)
    if user["account_role"] not in {"Admin", "Manager"}:
        raise ApiError(403, "Only managers and administrators can view managed attendance.")
    engine = request.app.state.engine
    accounts, root = managed_register_scope(request, user)
    try:
        frame, totals = react_attendance.managed_rollup(engine, accounts, request.query_params, root)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    kind = request.query_params.get("format")
    if kind is None:
        return JSONResponse({"rows": workflows.json_records(frame), "totals": totals})
    if kind not in {"csv", "xlsx"}:
        raise ApiError(400, "Choose CSV or Excel.")
    mime = "text/csv" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(react_attendance.managed_download(frame, kind), media_type=mime, headers={
        "Content-Disposition": f"attachment; filename=manager_rollup_calloff_pto.{kind}",
    })


def managed_followups(request):
    from src import react_followups

    return managed_operation_response(request, react_followups.managed_queue, "manager_rollup_followups")


def managed_deferred(request):
    from src import react_deferred

    return managed_operation_response(request, react_deferred.managed_queue, "manager_rollup_deferred_work_orders")


def managed_site_visits(request):
    from src import react_site_visits

    return managed_operation_response(request, react_site_visits.managed_queue, "manager_rollup_site_visits")


def managed_map(request):
    from src.react_stores import MAP_GROUPS, managed_assignment_map

    if request.query_params.get("service", "bet") not in MAP_GROUPS or request.query_params.get("status", "") not in (
        "", "assigned", "unassigned", "missing"
    ):
        raise ApiError(400, "Choose a valid work group and assignment status.")
    return managed_operation_response(request, managed_assignment_map, "manager_rollup_assignments", map_points=True)


def managed_stores(request):
    from src.react_stores import managed_store_queue

    return managed_operation_response(request, managed_store_queue, "manager_rollup_stores")


def managed_employees(request):
    from src.react_employees import managed_employee_queue

    return managed_operation_response(request, managed_employee_queue, "manager_rollup_employees")


def managed_pmt_history(request):
    from src.schedule_views import managed_pmt_runs

    return managed_operation_response(request, managed_pmt_runs, "managed_pmt_runs")


def managed_schedules(request):
    from src.schedule_views import managed_schedule_queue

    try:
        return managed_operation_response(request, managed_schedule_queue, "manager_rollup_schedule")
    except ValueError:
        raise ApiError(400, "Choose an ordered date range up to one year.") from None


def claims_actor(request):
    user = auth_required(request)
    if user["account_role"] not in {"Admin", "Manager"}:
        raise ApiError(403, "Only managers and administrators can manage claims.")
    return user


def admin_actor(request):
    user = auth_required(request)
    if user["account_role"] != "Admin":
        raise ApiError(403, "Only administrators can manage account access.")
    return user


def admin_accounts(request):
    admin_actor(request)
    with request.app.state.engine.connect() as connection:
        rows = connection.execute(text(f"""
            select {ACCOUNT_COLUMNS}, created_at, last_login,
                   to_jsonb(u)->>'updated_at' as updated_at,
                   to_jsonb(u)->>'street_address' as street_address, to_jsonb(u)->>'zip_code' as zip_code,
                   to_jsonb(u)->>'position_title' as position_title, to_jsonb(u)->>'s_number' as s_number,
                   to_jsonb(u)->>'city' as city, to_jsonb(u)->>'state' as state
            from public.app_users u order by first_name, last_name, id
        """)).mappings()
        return safe_json([dict(row) for row in rows])


def admin_account_diagnostics(request):
    actor = admin_actor(request)
    query, _ = search_params(request)
    with request.app.state.engine.connect() as connection:
        if query:
            return safe_json(auth_lookup_diagnostics(query, connection=connection))
        counts = connection.execute(text("""
            select count(*) as accounts, count(*) filter (where exists (
                select 1 from pg_catalog.pg_namespace n join pg_catalog.pg_class c on c.relnamespace = n.oid
                where n.nspname = 'fp_' || u.account_slug and c.relname = 'stores' and c.relkind = 'r'
            )) as workspaces from public.app_users u
        """)).mappings().one()
        return safe_json({**dict(counts), "environment": deployment_environment() or "local",
                          "hosted": is_hosted_runtime(), "storage": "PostgreSQL workspace schemas",
                          "signed_in_as": " ".join(filter(None, (actor["first_name"], actor["last_name"]))) or actor["username"],
                          "email": actor["email"], "role": actor["account_role"]})


async def admin_account_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_admin_account, request, await json_payload(request, limit=4096))


def commit_admin_account(request, payload):
    actor = admin_actor(request)
    identifier = request.path_params["record"]
    action = payload.get("action")
    engine = request.app.state.engine
    with engine.begin() as connection:
        connection.execute(text("lock table public.app_users in share row exclusive mode"))
        actor = confirm_connection_access(request, connection, actor)
        records = connection.execute(text(f"select {ACCOUNT_COLUMNS} from public.app_users")).mappings().all()
        accounts = {row["id"]: row for row in records}
        current, target = accounts.get(actor["id"]), accounts.get(identifier)
        if not current or current["active"] != 1 or current["account_role"] != "Admin":
            raise ApiError(403, "Only active administrators can manage account access.")
        if not target:
            raise ApiError(404, "Account not found.")
        if action == "profile":
            saved, message = update_user_profile(identifier, **profile_values(payload), connection=connection)
            if not saved:
                raise ApiError(400, message)
            audit_account_action(connection, actor, identifier, "account profile updated")
            return JSONResponse({"message": message})
        if action in ("assign_manager", "remove_manager"):
            assign = action == "assign_manager"
            if not assign and "expected_manager" in payload and target["manager_user_id"] != payload["expected_manager"]:
                raise ApiError(409, "Manager assignment changed. Refresh the account list before releasing.")
            manager = payload.get("manager_id") if assign else actor["id"]
            if type(manager) is not int:
                raise ApiError(400, "Choose a manager account.")
            saved, message = change_manager_claim(connection, identifier, manager, release=not assign, admin_override=not assign)
            if not saved:
                raise ApiError(409, message)
            audit_account_action(connection, actor, identifier, "manager assignment created" if assign else "manager assignment removed")
            return JSONResponse({"message": "Manager assigned." if assign else "Manager assignment removed."})
        owner = (target["email"] or "").lower() == OWNER_ADMIN_EMAIL
        last_admin = target["account_role"] == "Admin" and target["active"] == 1 and sum(
            row["account_role"] == "Admin" and row["active"] == 1 for row in records
        ) == 1
        values = {"id": identifier}
        if action == "access":
            role = payload.get("role")
            manager = payload.get("manager_id")
            if role not in ("User", "Manager", "Admin") or (manager is not None and type(manager) is not int):
                raise ApiError(400, "Choose a valid role and manager.")
            if role != "Admin" and (owner or last_admin):
                raise ApiError(409, "The owner or last active administrator must retain administrator access.")
            manager = None if role == "Admin" else manager
            if manager is not None:
                destination = accounts.get(manager)
                descendants = {row["id"] for row in accessible_accounts(records, identifier, "Manager")}
                if not destination or destination["active"] != 1 or destination["account_role"] not in ("Admin", "Manager") or manager in descendants:
                    raise ApiError(400, "Choose an active manager outside this account’s reporting hierarchy.")
            statement = "account_role = :role, manager_user_id = :manager"
            values.update(role=role, manager=manager)
        elif action == "status":
            active = payload.get("active")
            if type(active) is not bool or (not active and payload.get("confirmation") != "DISABLE"):
                raise ApiError(400, "Type DISABLE to confirm disabling access.")
            if not active and (owner or last_admin):
                raise ApiError(409, "The owner or last active administrator cannot be disabled.")
            statement = "active = :active"
            values["active"] = int(active)
        elif action == "password":
            password = payload.get("password")
            if not isinstance(password, str) or not 6 <= len(password) <= 1024 or password != payload.get("confirmation"):
                raise ApiError(400, "Enter matching temporary passwords of at least six characters.")
            statement = "password_hash = :password_hash"
            values["password_hash"] = hash_password(password)
        else:
            raise ApiError(400, "Choose an account change.")
        connection.execute(text(f"update public.app_users set {statement}, updated_at = timezone('UTC', now()) where id = :id"), values)
        if action == "password" or (action == "status" and not values["active"]):
            connection.execute(text("delete from public.fp_react_sessions where user_id = :id"), {"id": identifier})
        audit_account_action(connection, actor, identifier, {
            "access": "account role updated", "status": "account status updated", "password": "account password reset",
        }[action])
    return JSONResponse({"message": {"access": "Account access updated.", "status": "Account status updated.",
                                     "password": "Temporary password saved."}[action]})


def employee_claims(request):
    actor = claims_actor(request)
    with request.app.state.engine.connect() as connection:
        users = connection.execute(text("""
            select u.id, u.username, u.first_name, u.last_name, u.email,
                   coalesce(u.account_role, 'User') as role, u.manager_user_id,
                   to_jsonb(u)->>'position_title' as position, to_jsonb(u)->>'s_number' as s_number,
                   case when :admin or u.id = :actor or u.manager_user_id = :actor
                        then to_jsonb(u)->>'street_address' end as street_address,
                   to_jsonb(u)->>'city' as city, to_jsonb(u)->>'state' as state,
                   to_jsonb(u)->>'zip_code' as zip, u.created_at, u.last_login,
                   coalesce(nullif(trim(concat_ws(' ', m.first_name, m.last_name)), ''), m.email) as manager
            from public.app_users u left join public.app_users m on u.manager_user_id = m.id
            where coalesce(u.active, 1) = 1 order by u.first_name, u.last_name, u.id
        """), {"actor": actor["id"], "admin": actor["account_role"] == "Admin"}).mappings()
        return safe_json([dict(row) for row in users])


async def employee_claim_write(request):
    require_origin(request)
    return await run_in_threadpool(commit_employee_claim, request, await json_payload(request, limit=2048))


def commit_employee_claim(request, payload):
    actor = claims_actor(request)
    action = payload.get("action")
    if action not in ("claim", "release"):
        raise ApiError(400, "Choose claim or release.")
    identifier = request.path_params["record"]
    with request.app.state.engine.begin() as connection:
        connection.execute(text("lock table public.app_users in share row exclusive mode"))
        actor = confirm_connection_access(request, connection, actor)
        saved, message = change_manager_claim(connection, identifier, actor["id"], release=action == "release")
        if not saved:
            raise ApiError(409, message)
        audit_account_action(connection, actor, identifier, "user account claimed" if action == "claim" else "user account released")
    return JSONResponse({"message": message})


def audit_account_action(connection, actor, identifier, action):
    if actor["account_slug"]:
        schema = _safe_identifier("fp_" + actor["account_slug"])
        if inspect(connection).has_table("audit_log", schema=schema):
            connection.execute(text(f"""
                insert into "{schema}".audit_log (action_type, table_name, record_id, description, created_at)
                values (:action, 'app_users', :target, :description, timezone('UTC', now()))
            """), {"action": action, "target": identifier,
                   "description": f"{actor['username']} performed {action} for account {identifier}."})


def managed_dashboard(request, *, equipment=False):
    from src.react_management import managed_dashboard as summary, managed_equipment

    actor = auth_required(request)
    if actor["account_role"] not in {"Manager", "Admin"}:
        raise ApiError(403, "Only managers and administrators can view managed operations.")
    engine = request.app.state.engine
    accounts = managed_account_details(engine, actor)
    try:
        if equipment:
            return JSONResponse(managed_equipment(engine, accounts, actor["id"], request.query_params))
        result = summary(engine, accounts, actor["id"], request.query_params.get("manager"))
        return JSONResponse(modules.filter_rollup(result, request.state.modules))
    except PermissionError:
        raise ApiError(403, "This management scope is unavailable.") from None
    except ValueError:
        raise ApiError(400, "Choose an available reporting period and scope.") from None


def managed_pmt_trend(request):
    from src.react_management import managed_pmt_trend as trend

    actor = auth_required(request)
    if actor["account_role"] not in {"Manager", "Admin"}:
        raise ApiError(403, "Only managers and administrators can compare areas.")
    accounts, root = managed_register_scope(request, actor)
    try:
        return JSONResponse(trend(request.app.state.engine, accounts, root, request.query_params.get("month")))
    except ValueError as error:
        raise ApiError(400, str(error)) from None


def managed_equipment_dashboard(request):
    return managed_dashboard(request, equipment=True)


def managed_operation_response(request, queue, filename, *, map_points=False):
    user = auth_required(request)
    if user["account_role"] not in {"Admin", "Manager"}:
        raise ApiError(403, "Only managers and administrators can view managed operations.")
    engine = request.app.state.engine
    query, page = search_params(request)
    kind = request.query_params.get("format")
    if kind not in {None, "csv", "xlsx"}:
        raise ApiError(400, "Choose CSV or Excel.")
    accounts, root = managed_register_scope(request, user)
    frame, totals, choices = queue(engine, accounts, root, query, request.query_params)
    if order := request.query_params.get("order"):
        field = order.removeprefix("-")
        if field not in frame.columns and not frame.empty:
            raise ApiError(400, "Choose a displayed column to sort.")
        if not frame.empty:
            frame = frame.sort_values(field, ascending=not order.startswith("-"), kind="stable", na_position="last")
    if kind:
        mime = "text/csv" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(react_attendance.managed_download(frame, kind), media_type=mime, headers={
            "Content-Disposition": f"attachment; filename={filename}.{kind}",
        })
    rows = frame if map_points else frame.iloc[(page - 1) * 25:page * 25]
    return JSONResponse({"rows": workflows.json_records(rows),
                         "total": len(frame), "totals": totals, "choices": choices})


def attendance_read(request):
    schema = workspace_schema(request)
    operation = request.path_params.get("view")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if operation == "impact":
                if not request.state.modules["View Schedule"]:
                    raise ApiError(403, "Schedule access is required.")
                from src.react_daily import impact
                start, end = react_attendance.bounds(request.query_params)
                employee = int(request.query_params.get("employee", "0"))
                if not 0 < employee <= 2147483647:
                    raise ValueError("Choose an employee.")
                return safe_json({"rows": impact(session, employee, start, end)})
            if operation == "report":
                month = request.query_params.get("month", date.today().strftime("%Y-%m"))
                return JSONResponse(react_attendance.report(session, month))
            if operation in {"csv", "xlsx", "pdf"}:
                mime = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "pdf": "application/pdf"}[operation]
                return Response(react_attendance.download(session, operation), media_type=mime,
                                headers={"Content-Disposition": f"attachment; filename=calloff_pto_report.{operation}"})
            if operation is None:
                return JSONResponse(react_attendance.overview(session, request.query_params))
            raise ApiError(404, "Attendance view not found.")
        except ValueError as error:
            raise ApiError(400, str(error)) from None


async def attendance_write(request):
    require_origin(request)
    return await run_in_threadpool(save_attendance, request, await json_payload(request, limit=16 * 1024))


def save_attendance(request, data):
    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            identifier = react_attendance.save(session, data, actor["email"] or actor["username"],
                                               request.path_params.get("record"))
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        session.commit()
    return JSONResponse({"id": identifier})


def operation_register(request):
    schema = workspace_schema(request)
    register = request.path_params["register"]
    if register not in workflows.OPERATION_REGISTERS:
        raise ApiError(404, "Register not found.")
    query, page = search_params(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if register == "followups":
            from src import react_followups

            try:
                result = react_followups.queue(session, query, page, request.query_params)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            kind = request.query_params.get("format")
            if kind:
                content, filename = result
                mime = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "pdf": "application/pdf"}[kind]
                return Response(content, media_type=mime,
                                headers={"Content-Disposition": f'attachment; filename="{filename}.{kind}"'})
            return safe_json(result)
        try:
            return safe_json(workflows.operations_register(session, register, query, page, request.query_params.get("order")))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


def operation_form_service(register):
    from src import react_deferred, react_followups

    service = {"deferred": react_deferred, "followups": react_followups}.get(register)
    if service is None:
        raise ApiError(404, "Form not found.")
    return service


def bet_service_tracker(request):
    from src import react_bet_services
    from src.bet_schema import BetSchemaRequired, require_bet_schema
    from src.bet_services import working_today

    user, _, schema = workspace_context(request)
    try:
        year = react_bet_services.service_year(request.query_params.get("year", working_today().year))
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            require_bet_schema(session.connection(), schema)
            if request.query_params.get("view") == "dashboard":
                return safe_json(react_bet_services.dashboard(session, request.query_params))
            if request.query_params.get("view") == "overview-stores":
                return safe_json(react_bet_services.overview_stores(session, year, request.query_params))
            if request.query_params.get("view") == "map":
                query, _ = search_params(request)
                kind = request.query_params.get("format")
                if kind not in {None, "html"}:
                    raise ApiError(400, "Choose a valid BET map export.")
                result = react_bet_services.service_map(session, year, query, request.query_params)
                if kind:
                    return Response(result, media_type="text/html", headers={
                        "Content-Disposition": f'attachment; filename="bet_service_map_{year}.html"',
                        "X-Content-Type-Options": "nosniff",
                    })
                return safe_json(result)
            if request.query_params.get("view") == "history":
                query, _ = search_params(request)
                kind = request.query_params.get("format")
                if kind not in {None, "status", "history"}:
                    raise ApiError(400, "Choose a valid BET export.")
                result = react_bet_services.history(session, year, query, request.query_params)
                if kind:
                    return Response(result, media_type="text/csv", headers={
                        "Content-Disposition": f'attachment; filename="bet_service_{kind}_{year}.csv"',
                    })
                return safe_json(result)
            return safe_json(react_bet_services.tracker(session, year, react_bet_services.actor_for(user),
                                                        territories=request.query_params.get("view") == "territories"))
    except BetSchemaRequired:
        raise ApiError(503, "BET Service Tracker storage is unavailable for this workspace.") from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None


async def bet_service_write(request):
    require_origin(request)
    return await run_in_threadpool(save_bet_service, request, await json_payload(request, limit=16 * 1024))


def save_bet_service(request, payload):
    from src import react_bet_services
    from src.bet_schema import BetSchemaRequired, require_bet_schema

    user, slug, schema = workspace_context(request)
    try:
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            user = confirm_workspace_access(request, session, user, slug)
            require_bet_schema(session.connection(), schema)
            data = react_bet_services.write_completion(session, react_bet_services.actor_for(user), payload)
            session.commit()
    except BetSchemaRequired:
        raise ApiError(503, "BET Service Tracker storage is unavailable for this workspace.") from None
    except PermissionError as error:
        raise ApiError(403, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    return JSONResponse(data)


def landscaping_map(request):
    from src.react_landscaping import map_view

    schema = workspace_schema(request)
    query, _ = search_params(request)
    kind = request.query_params.get("format")
    if kind not in {None, "csv", "xlsx"}:
        raise ApiError(400, "Choose CSV or Excel.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        data = map_view(session, query, request.query_params, kind)
    if kind:
        mime = "text/csv" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="landscaping_assignments.{kind}"'})
    return JSONResponse(data)


async def landscaping_import(request):
    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, content = await read_file(request, 10 * 1024 * 1024)
    return await run_in_threadpool(process_landscaping_import, request, context, filename, content)


def process_landscaping_import(request, context, filename, content):
    actor, slug, schema = context
    from src.react_landscaping import import_upload, scan_upload

    try:
        scans = scan_upload(filename, content)
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            data = import_upload(session, scans, filename, content, request.query_params, actor["email"] or actor["username"])
            if request.query_params.get("stage") == "apply":
                session.commit()
    except territories.TerritoryConflict as error:
        raise ApiError(409, str(error)) from None
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    except (DataError, IntegrityError):
        raise ApiError(409, "The import could not be saved. Check the workbook values and try again.") from None
    return safe_json(data)


async def landscaping_assignment(request):
    require_origin(request)
    return await run_in_threadpool(save_landscaping_assignment, request, await json_payload(request))


def save_landscaping_assignment(request, data):
    from src.react_landscaping import save_assignment

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            saved = save_assignment(session, request.path_params["store"], data)
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if not saved:
            raise ApiError(404, "Active store not found.")
        session.commit()
    return JSONResponse({"saved": True})


def require_personal_visits(session, schema):
    from src.personal_schema import ready
    if not ready(session, schema):
        raise ApiError(409, "Personal visits need the workspace upgrade. Annual tools are still available.")


def site_visit_options(request):
    from src import react_site_visits

    actor, slug, schema = workspace_context(request)
    action = request.path_params["action"]
    if action in {"personal", "route", "history", "brief", "finder"}:
        from src import react_personal_visits as personal
        params = request.query_params
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            owner = confirm_workspace_access(request, session, actor, slug)["id"]
            try:
                if action == "brief":
                    from src.personal_schema import ready
                    if not ready(session, schema):
                        return JSONResponse({"available": False})
                    return safe_json(personal.brief(session, owner, params.get("day")))
                require_personal_visits(session, schema)
                if action == "finder":
                    from src.react_daily import trip_choices
                    return safe_json(trip_choices(session, owner, request.state.modules))
                if action == "personal":
                    return safe_json(personal.overview(session, owner, params.get("day")))
                if action == "route":
                    route = personal.itinerary(personal.read_route(session, owner, int(params.get("id", "0"))))
                    if not params.get("format"):
                        return safe_json(route)
                    if str(route["version"]) != params.get("version"):
                        raise territories.TerritoryConflict(personal.STALE)
                    from src.personal_route_files import export_route
                    result = export_route(route, params["format"])
                else:
                    result = personal.history(session, owner, params)
            except territories.TerritoryConflict as error:
                raise ApiError(409, str(error)) from None
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            kind = params.get("format")
            if kind:
                mime = "application/pdf" if kind == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                name = "visit_history" if action == "history" else f'personal_route_{route["id"]}'
                return Response(result, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}.{kind}"',
                                                                "Cache-Control": "private, no-store"})
            return safe_json(result)
    if action in {"year", "list"}:
        query, page = search_params(request)
        kind = request.query_params.get("format")
        if kind not in {None, "csv", "xlsx", "pdf"} or (action == "year" and kind == "pdf"):
            raise ApiError(400, "Choose a supported site visit export format.")
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            try:
                data = react_site_visits.read_report(session, date.today(), action == "year", query, page, kind,
                                                     request.query_params.get("order"))
            except ValueError as error:
                raise ApiError(400, str(error)) from None
        if kind:
            filename = "site_visit_coverage" if action == "year" else "site_visits"
            mime = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "pdf": "application/pdf"}[kind]
            return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}.{kind}"'})
        return safe_json(data)
    if action not in {"plan", "complete"}:
        raise ApiError(404, "Site visit action not found.")
    reader = react_site_visits.planning_options if action == "plan" else react_site_visits.completion_options
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        if action == "complete" and "visit" in request.query_params:
            raw = request.query_params.getlist("visit")
            if (len(raw) != 1 or not raw[0].isascii() or not raw[0].isdigit() or len(raw[0]) > 10
                    or not 1 <= int(raw[0]) <= 2147483647):
                raise ApiError(400, "Choose a planned visit.")
            visit = react_site_visits.editable_visit(session, int(raw[0]))
            if not visit:
                raise ApiError(404, "This visit is no longer open. Reload the visit list.")
            return safe_json(visit)
        return safe_json(reader(session, date.today()))


def visit_workbook(request, context, filename, content):
    from src.personal_route_files import workbook
    actor, slug, schema = context
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        confirm_workspace_access(request, session, actor, slug)
        require_personal_visits(session, schema)
    try:
        return safe_json(workbook(filename, content, request.query_params.get("sheet")))
    except ValueError as error:
        raise ApiError(400, str(error)) from None


async def site_visit_write(request):
    require_origin(request)
    if request.path_params["action"] == "workbook":
        context = await run_in_threadpool(workspace_context, request)
        filename, content = await read_file(request, 5 * 1024 * 1024)
        return await run_in_threadpool(visit_workbook, request, context, filename, content)
    limit = 192 if request.path_params["action"] in {"route", "rethink"} else 48
    return await run_in_threadpool(save_site_visit, request, await json_payload(request, limit=limit * 1024))


def save_site_visit(request, data):
    from src import react_site_visits

    actor, slug, schema = workspace_context(request)
    action = request.path_params["action"]
    from src import react_personal_visits as personal
    if action == "locate":
        from src.geocoding import census_geocode_oneline
        address = data.get("address")
        if not isinstance(address, str) or not 5 <= len(address.strip()) <= 400:
            raise ApiError(400, "Enter a full US street address.")
        limit_auth_attempts(request.app.state, "visit-lookup", str(actor["id"]), 30, 120)
        try:
            point = census_geocode_oneline(address.strip(), require_unique=True)
        except (OSError, ValueError, KeyError, TypeError):
            point = None
        if not point or not personal.located(point):
            raise ApiError(400, "No unique street match. Check the address or enter coordinates.")
        return safe_json(point)
    if action not in {"plan", "complete", "reschedule", "route", "rethink", "place", "record", "correct"}:
        raise ApiError(404, "Site visit action not found.")
    label = actor["email"] or actor["username"]
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            if action in {"route", "rethink", "place", "record", "correct"}:
                require_personal_visits(session, schema)
                if action == "route":
                    result = personal.save_route(session, actor["id"], data)
                elif action == "rethink":
                    result = personal.rethink(session, actor["id"], data)
                elif action == "place":
                    result = personal.save_place(session, actor["id"], data)
                elif action == "record":
                    result = personal.record(session, actor, data)
                else:
                    result = personal.correct(session, actor, data)
            elif action == "plan":
                result = react_site_visits.create_plan(session, data, label, date.today(), owner_id=actor["id"])
            elif action == "reschedule":
                result = react_site_visits.reschedule(session, data, label)
            else:
                result = react_site_visits.save_visit(session, data, label)
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        session.commit()
    return JSONResponse(result)


def deferred_schedule_read(request):
    from src import react_deferred

    schema = workspace_schema(request)
    action = request.path_params["action"]
    if action not in {"assign", "scheduled", *react_deferred.DEFERRED_VIEWS}:
        raise ApiError(404, "Schedule view not found.")
    kind = request.query_params.get("format")
    allowed_formats = {"csv", "xlsx", "pdf"} if action == "reports" else ({"csv", "xlsx"} if action == "scheduled" else set())
    if kind is not None and kind not in allowed_formats:
        raise ApiError(400, "Choose a supported report format.")
    query, page = search_params(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            if action == "assign":
                data = react_deferred.assignment_options(session)
            elif action == "scheduled":
                data = react_deferred.scheduled(session, request.query_params, kind)
            else:
                data = react_deferred.work_view(session, action, page, kind, query, request.query_params.get("order"))
        except ValueError as error:
            raise ApiError(400, str(error)) from None
    if kind:
        content, filename = data
        mime = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "pdf": "application/pdf"}[kind]
        return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}.{kind}"'})
    return safe_json(data)


def deferred_import_template(request):
    from src.react_deferred import import_template

    workspace_schema(request)
    return Response(import_template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="deferred_wo_template.xlsx"'})


async def deferred_import(request):
    from src.react_deferred import IMPORT_LIMIT

    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, content = await read_file(request, IMPORT_LIMIT)
    return await run_in_threadpool(process_deferred_import, request, context, filename, content)


def process_deferred_import(request, context, filename, content):
    actor, slug, schema = context
    from src import react_deferred

    try:
        frame, details = react_deferred.prepare_import(filename, content)
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    if request.query_params.get("confirm") != "true":
        return JSONResponse(details)
    if details["errors"] or not details["rows"] or request.query_params.get("digest") != details["digest"]:
        raise ApiError(409, "Preview a valid work order file before importing.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = react_deferred.save_import(session, frame, actor["email"] or actor["username"])
            session.commit()
        except (DataError, IntegrityError):
            raise ApiError(409, "The import could not be saved. Review conflicting work order numbers or field lengths and try again.") from None
    return JSONResponse(result)


async def deferred_schedule_write(request):
    require_origin(request)
    return await run_in_threadpool(save_deferred_schedule, request, await json_payload(request, limit=48 * 1024))


def save_deferred_schedule(request, data):
    from src import react_deferred

    actor, slug, schema = workspace_context(request)
    action = request.path_params["action"]
    if action not in {"assign", "complete"}:
        raise ApiError(404, "Schedule action not found.")
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            result = react_deferred.change_schedule(session, action, data, actor["email"] or actor["username"])
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        session.commit()
    return JSONResponse(result)


def operation_form(request):
    service = operation_form_service(request.path_params["register"])
    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        form = service.form(session, request.path_params.get("record"))
    if form is None:
        raise ApiError(404, "Record not found.")
    return safe_json(form)


def followup_attachment_history(request):
    from src import react_followups

    schema = workspace_schema(request)
    query, page = search_params(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        return safe_json(react_followups.attachment_history(session, query, page))


def followup_options(request):
    from src import react_followups

    schema = workspace_schema(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            return JSONResponse(react_followups.list_options(session, request.path_params["kind"]))
        except ValueError as error:
            raise ApiError(400, str(error)) from None


async def followup_option_write(request):
    require_origin(request)
    return await run_in_threadpool(save_followup_option, request, await json_payload(request, limit=16 * 1024))


def save_followup_option(request, data):
    from src import react_followups

    actor, slug, schema = workspace_context(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            identifier = react_followups.save_option(session, request.path_params["kind"], data)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if identifier is None:
            raise ApiError(404, "Custom option not found.")
        session.commit()
    return JSONResponse({"id": identifier})


async def operation_form_write(request):
    require_origin(request)
    register = request.path_params["register"]
    service = operation_form_service(register)
    target = await run_in_threadpool(workspace_context, request)
    if request.headers.get("content-type", "").partition(";")[0] == "multipart/form-data":
        data, attachment = await operation_upload_payload(request)
    else:
        data, attachment = await json_payload(request, limit=32 * 1024), None
    return await run_in_threadpool(save_operation_form, request, target, register, service, data, attachment)


async def operation_upload_payload(request):
    async def bounded_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > workflows.ATTACHMENT_LIMIT + 48 * 1024:
                raise ApiError(413, "The upload exceeds the size limit.")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=1,
                                     max_part_size=32 * 1024).parse()
    except MultiPartException:
        raise ApiError(400, "Send one record and one attachment.") from None
    try:
        fields, attachment = form.get("record"), form.get("attachment")
        if not isinstance(fields, str) or not isinstance(attachment, UploadFile):
            raise ApiError(400, "Send one record and one attachment.")
        try:
            data = json.loads(fields)
        except ValueError:
            raise ApiError(400, "Send a valid record.") from None
        if not isinstance(data, dict):
            raise ApiError(400, "Send a valid record.")
        if attachment.size is not None and attachment.size > workflows.ATTACHMENT_LIMIT:
            raise ApiError(413, "The attachment exceeds the upload size limit.")
        return data, (attachment.filename or "", await attachment.read(workflows.ATTACHMENT_LIMIT + 1))
    finally:
        await form.close()


def save_operation_form(request, target, register, service, data, attachment):
    actor, slug, schema = target
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            # A newly attached record cannot be removed without orphaning its file.
            identifier = service.save(session, data, actor["email"] or actor["username"], request.path_params.get("record"),
                                      attaching=attachment is not None)
            if identifier is None:
                raise ApiError(404, "Record not found.")
            if attachment is not None:
                filename, content = attachment
                try:
                    workflows.add_attachment(session, register, identifier, filename, content, actor["id"])
                except RuntimeError:
                    raise ApiError(503, "Attachment storage is unavailable.") from None
        except territories.TerritoryConflict as error:
            raise ApiError(409, str(error)) from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        session.commit()
    return JSONResponse({"id": identifier})


def attachment_target(request):
    context = workspace_context(request)
    register = request.path_params["register"]
    if register not in {"deferred", "followups"}:
        raise ApiError(404, "Attachment record not found.")
    return context, register, request.path_params["record"]


def attachment_list(request):
    (_, _, schema), register, record = attachment_target(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            return safe_json(workflows.list_attachments(session, register, record))
        except LookupError:
            raise ApiError(404, "Attachment record not found.") from None


async def read_file(request, limit):
    filename = request.query_params.get("name", "")
    if not filename or len(filename) > 255 or any(ord(char) < 32 or char in "/\\" for char in filename):
        raise ApiError(400, "Enter a valid file name.")
    if request.headers.get("content-type") != "application/octet-stream":
        raise ApiError(415, "Upload the original file.")
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > limit:
            raise ApiError(413, "The file exceeds the upload size limit.")
        payload.extend(chunk)
    return filename, bytes(payload)


async def attachment_upload(request):
    require_origin(request)
    target = await run_in_threadpool(attachment_target, request)
    filename, payload = await read_file(request, workflows.ATTACHMENT_LIMIT)
    return await run_in_threadpool(save_attachment, request, target, filename, payload)


def save_attachment(request, target, filename, content):
    (actor, slug, schema), register, record = target
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        actor = confirm_workspace_access(request, session, actor, slug)
        try:
            identifier = workflows.add_attachment(session, register, record, filename, content, actor["id"])
        except LookupError:
            raise ApiError(404, "Attachment record not found.") from None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        except RuntimeError:
            raise ApiError(503, "Attachment storage is unavailable.") from None
        session.commit()
    return JSONResponse({"id": identifier}, status_code=201)


def attachment_download(request):
    (_, _, schema), register, record = attachment_target(request)
    with workflows.workspace_session(request.app.state.engine, schema) as session:
        try:
            item = workflows.get_attachment(session, register, record, request.path_params["attachment"])
        except LookupError:
            raise ApiError(404, "Attachment record not found.") from None
        return attachment_response(item)


def attachment_response(item):
    if item is None:
        raise ApiError(404, "The attachment content is unavailable.")
    return Response(bytes(item["content"]), media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(item["file_name"], safe=""),
    })


async def equipment_import(request):
    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, payload = await read_file(request, workflows.EQUIPMENT_UPLOAD_LIMIT)
    return await run_in_threadpool(process_equipment_import, request, context, filename, payload)


def process_equipment_import(request, context, filename, payload):
    actor, slug, schema = context
    params = request.query_params
    if not request.app.state.equipment_import_lock.acquire(blocking=False):
        raise ApiError(429, "An equipment workbook is already being processed. Try again shortly.")
    try:
        try:
            prepared = workflows.equipment_import_preview(filename, payload, params.get("sheet"))
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if params.get("confirm") != "true":
            return safe_json(prepared.details)
        if prepared.preview is None or params.get("digest") != prepared.details["digest"]:
            raise ApiError(409, "Validate this workbook and worksheet again before importing.")
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            try:
                result = workflows.save_equipment_import(session, actor, filename, prepared, params)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            session.commit()
        return JSONResponse(result)
    finally:
        request.app.state.equipment_import_lock.release()


async def equipment_reference_import(request):
    require_origin(request)
    context = await run_in_threadpool(workspace_context, request)
    filename, payload = await read_file(request, workflows.EQUIPMENT_UPLOAD_LIMIT)
    return await run_in_threadpool(process_equipment_reference, request, context, filename, payload)


def process_equipment_reference(request, context, filename, payload):
    actor, slug, schema = context
    lock = request.app.state.equipment_import_lock
    if not lock.acquire(blocking=False):
        raise ApiError(429, "Another workbook is being processed. Try again shortly.")
    try:
        params = request.query_params
        snapshot_id = request.path_params["snapshot"]
        with workflows.workspace_session(request.app.state.engine, schema) as session:
            actor = confirm_workspace_access(request, session, actor, slug)
            snapshot = next((row for row in workflows.reporting_snapshots(session) if row["id"] == snapshot_id), None)
            if snapshot is None:
                raise ApiError(404, "Reporting snapshot not found.")
            cycle = snapshot["cycle"].replace("-H", " H")
            kind = params.get("kind")
            preview, rows = workflows.equipment_reference_preview(filename, payload, kind, cycle, params.get("sheet"))
            if params.get("confirm") != "true":
                return JSONResponse(preview)
            if rows is None or params.get("digest") != preview["digest"]:
                raise ApiError(409, "Validate this reference and worksheet again before saving.")
            workflows.equipment_storage.save_reference(session, actor["email"] or actor["username"], kind, cycle, filename, rows)
            session.commit()
            return JSONResponse({"count": len(rows)})
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    finally:
        lock.release()


def safe_json(value):
    class DateResponse(JSONResponse):
        def render(self, content):
            return json.dumps(content, default=lambda date: date.isoformat(), allow_nan=False).encode("utf-8")
    return DateResponse(value)


@asynccontextmanager
async def lifespan(app):
    url = normalize_database_url(os.environ.get("FIELD_PLANNER_API_DATABASE_URL", ""))
    instance = os.environ.get("FIELD_PLANNER_DATABASE_INSTANCE_ID", "")
    origin = os.environ.get("FIELD_PLANNER_API_ORIGIN", "").rstrip("/")
    parsed = urlsplit(origin)
    loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    if not instance or not is_postgresql_url(url):
        raise RuntimeError("Configure an explicit API PostgreSQL URL and database instance ID.")
    if not parsed.netloc or parsed.path or parsed.query or parsed.fragment or not (
        parsed.scheme == "https" or (loopback and parsed.scheme == "http")
    ):
        raise RuntimeError("Configure the exact API origin. HTTPS is required outside localhost.")
    if loopback and instance == "field-planner-production":
        raise RuntimeError("Use an isolated database for local API development.")
    # Configuration errors can include raw driver input, even with query parameters hidden.
    try:
        engine = create_engine(remove_startup_search_path_options(url), pool_pre_ping=True, hide_parameters=True)
    except (SQLAlchemyError, ValueError, TypeError, ImportError, OverflowError):
        raise RuntimeError("Field Planner API database setup could not be verified.") from None
    try:
        with engine.connect() as connection:
            actual = connection.scalar(text("""
                select metadata_value from public.app_metadata where metadata_key = 'database_instance_id'
            """))
            if actual != instance:
                raise RuntimeError("Field Planner database identity mismatch.")
            connection.execute(text("select token_digest from public.fp_react_sessions limit 0"))
        app.state.engine = engine
        app.state.origin = origin
        app.state.secure_cookie = parsed.scheme == "https"
        app.state.attempt_lock = Lock()
        app.state.equipment_import_lock = Lock()
        app.state.pmt_trace_lock = Lock()
        app.state.attempts = {}
        yield
    except SQLAlchemyError:
        raise RuntimeError("Field Planner API database setup could not be verified.") from None
    finally:
        engine.dispose()


async def api_error(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


async def database_error(request, exc):
    return JSONResponse({"error": "Workspace data is temporarily unavailable."}, status_code=503)


async def missing_api(request):
    return JSONResponse({"error": "API endpoint not found."}, status_code=404)


def health(request):
    with request.app.state.engine.connect() as connection:
        connection.execute(text("select 1"))
    from src.build_info import build_identifier
    return JSONResponse({"status": "ok"}, headers={"X-Field-Planner-Build": build_identifier()})


def create_app(frontend=None):
    from src.section_exports import section_export
    from src.gps_api import gps_request
    from src.react_turnover import read_surveys, save_survey
    from src.react_forms import routes as forms_routes
    from src.turnover_templates import current_template, publish_template
    routes = [
        *forms_routes,
        Route("/api/turnover-template", current_template),
        Route("/api/turnover-template", publish_template, methods=["POST"]),
        Route("/api/workspaces/{workspace}/turnover", read_surveys),
        Route("/api/workspaces/{workspace}/turnover", save_survey, methods=["POST"]),
        Route("/api/managed-turnover", read_surveys),
        Route("/api/workspaces/{workspace}/section-export", section_export, methods=["POST"]),
        Route("/api/workspaces/{workspace}/gps/{operation}", gps_request, methods=["GET", "POST"]),
        Route("/api/health", health),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/register", registration_questions),
        Route("/api/register", register_account, methods=["POST"]),
        Route("/api/recover", recover_account, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/session", session),
        Route("/api/modules", module_controls),
        Route("/api/modules", update_modules, methods=["POST"]),
        Route("/api/my-modules", personal_modules),
        Route("/api/my-modules", update_personal_modules, methods=["POST"]),
        Route("/api/workspaces/{workspace}/setup", setup_summary),
        Route("/api/workspaces/{workspace}/dashboard", dashboard),
        Route("/api/workspaces/{workspace}/profile", workspace_profile),
        Route("/api/workspaces/{workspace}/profile", workspace_profile_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/anchors", settings_anchors),
        Route("/api/workspaces/{workspace}/settings/anchors/{action}", settings_anchor_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/backup", settings_backup),
        Route("/api/workspaces/{workspace}/settings/status", settings_status),
        Route("/api/workspaces/{workspace}/settings/folders", settings_folders, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/maintenance", settings_maintenance, methods=["POST"]),
        Route("/api/settings/managed-summary", settings_managed_summary),
        Route("/api/workspaces/{workspace}/settings/delete-record", settings_delete_records),
        Route("/api/workspaces/{workspace}/settings/delete-record", settings_delete_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/wipe", settings_wipe_preview),
        Route("/api/workspaces/{workspace}/settings/wipe", settings_wipe_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/sample", settings_sample_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/restore-preview", settings_restore_preview, methods=["POST"]),
        Route("/api/workspaces/{workspace}/settings/restore-apply", settings_restore_preview, methods=["POST"]),
        Route("/api/workspaces/{workspace}/dashboard/pmt", pmt_dashboard),
        Route("/api/workspaces/{workspace}/dashboard/readiness", dashboard_readiness),
        Route("/api/workspaces/{workspace}/dashboard/details/{section}", dashboard_details),
        Route("/api/workspaces/{workspace}/dashboard/cards/{metric}", dashboard_card),
        Route("/api/workspaces/{workspace}/dashboard/stop-removal", dashboard_stop_removal, methods=["POST"]),
        Route("/api/workspaces/{workspace}/dashboard/equipment", dashboard_equipment),
        Route("/api/workspaces/{workspace}/directory/{directory}", directory),
        Route("/api/workspaces/{workspace}/employee-register", employee_list),
        Route("/api/workspaces/{workspace}/undo", workspace_undo),
        Route("/api/workspaces/{workspace}/undo", undo_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-homes", missing_employee_homes),
        Route("/api/workspaces/{workspace}/employee-homes/{record:int}", employee_home_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/search", field_search),
        Route("/api/workspaces/{workspace}/support", support_directory, methods=["GET","POST"]),
        Route("/api/workspaces/{workspace}/employee-profile", employee_profile),
        Route("/api/workspaces/{workspace}/employee-profile", employee_profile_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}", employee_profile),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}", employee_profile_write, methods=["PATCH"]),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}", employee_delete, methods=["DELETE"]),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}/status", employee_status_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}/pmt-transfer", employee_pmt_preview),
        Route("/api/workspaces/{workspace}/employee-profile/{record:int}/pmt-transfer", employee_pmt_apply, methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-teams", employee_teams),
        Route("/api/workspaces/{workspace}/employee-teams", employee_team_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-teams/{record:int}", employee_team_write, methods=["PATCH"]),
        Route("/api/workspaces/{workspace}/store-register", store_register),
        Route("/api/workspaces/{workspace}/stores/territory", store_territory),
        Route("/api/workspaces/{workspace}/stores/territory", territory_request, methods=["POST"]),
        Route("/api/workspaces/{workspace}/store-import/result", workbook_result),
        Route("/api/workspaces/{workspace}/employee-import/result", partial(workbook_result, kind="employees")),
        Route("/api/workspaces/{workspace}/store-import/patterns", store_import_patterns),
        Route("/api/workspaces/{workspace}/store-import/patterns", store_import_pattern_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/store-import/patterns/recover", recover_import_patterns, methods=["POST"]),
        Route("/api/workspaces/{workspace}/store-import/{action}", store_import_preview, methods=["POST"]),
        Route("/api/workspaces/{workspace}/store-import/template", store_import_template),
        Route("/api/workspaces/{workspace}/store-import/bundled", store_import_bundled),
        Route("/api/workspaces/{workspace}/employee-import/patterns", partial(store_import_patterns, kind="employees")),
        Route("/api/workspaces/{workspace}/employee-import/patterns", partial(store_import_pattern_write, kind="employees"), methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-import/patterns/recover", partial(recover_import_patterns, kind="employees"), methods=["POST"]),
        Route("/api/workspaces/{workspace}/employee-import/template", partial(store_import_template, kind="employees")),
        Route("/api/workspaces/{workspace}/employee-import/{action}", partial(store_import_preview, kind="employees"), methods=["POST"]),
        Route("/api/workspaces/{workspace}/stores", store_form_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/stores/{record:int}", store_detail),
        Route("/api/workspaces/{workspace}/stores/{record:int}/related/{kind}", store_related_records),
        Route("/api/workspaces/{workspace}/stores/{record:int}/attachments/{attachment:int}", store_attachment_download),
        Route("/api/workspaces/{workspace}/stores/{record:int}", store_form_write, methods=["PATCH"]),
        Route("/api/workspaces/{workspace}/stores/coordinates", store_coordinate_lookup, methods=["POST"]),
        Route("/api/workspaces/{workspace}/directory/{directory}/{record:int}", directory_edit, methods=["PATCH"]),
        Route("/api/workspaces/{workspace}/reports/weekly-pm", weekly_pm_report_upload, methods=["POST"]),
        Route("/api/workspaces/{workspace}/reports", reports_options),
        Route("/api/workspaces/{workspace}/reports/{operation}", reports_generate, methods=["POST"]),
        Route("/api/workspaces/{workspace}/weather", weather_forecast),
        Route("/api/workspaces/{workspace}/schedule-view", combined_schedule),
        Route("/api/workspaces/{workspace}/schedule-view/past", review_past_stops, methods=["POST"]),
        Route("/api/workspaces/{workspace}/published-schedules", schedule_runs),
        Route("/api/workspaces/{workspace}/pmt-history", pmt_history),
        Route("/api/workspaces/{workspace}/pmt-history/{run:int}", pmt_history),
        Route("/api/workspaces/{workspace}/published-schedules/{run:int}/email", schedule_email, methods=["POST"]),
        Route("/api/workspaces/{workspace}/published-schedules/{run:int}", schedule_stops),
        Route("/api/workspaces/{workspace}/published-schedules/{run:int}/progress", schedule_progress),
        Route("/api/workspaces/{workspace}/map", workspace_map),
        Route("/api/workspaces/{workspace}/landscaping", landscaping_map),
        Route("/api/workspaces/{workspace}/bet-services", bet_service_tracker),
        Route("/api/workspaces/{workspace}/bet-services", bet_service_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/landscaping/import", landscaping_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/landscaping/{store:int}", landscaping_assignment, methods=["POST"]),
        Route("/api/workspaces/{workspace}/map/rebalance", map_rebalance, methods=["POST"]),
        Route("/api/workspaces/{workspace}/map/export", map_assignment_export),
        Route("/api/workspaces/{workspace}/map/options", map_assignment_options),
        Route("/api/workspaces/{workspace}/map/brand-team", brand_area_roster),
        Route("/api/workspaces/{workspace}/map/history", map_history),
        Route("/api/workspaces/{workspace}/map/{operation}/{territory:int}", map_edit, methods=["POST"]),
        Route("/api/workspaces/{workspace}/map/{operation}", map_edit, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-reconciliation/{run:int}/departure", departure_review, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-reconciliation/{run:int}/history", pmt_reconciled_schedule_report),
        Route("/api/workspaces/{workspace}/pmt-reconciliation/compare", pmt_reconciliation_compare, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-reconciliation", pmt_reconciliation_scan),
        Route("/api/workspaces/{workspace}/pmt-reconciliation", pmt_reconciliation_export, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-planning", calibration_planning_options),
        Route("/api/workspaces/{workspace}/calibration-published", calibration_published_runs),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}/email", schedule_email, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}", calibration_published_items),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}/{item:int}", calibration_published_edit, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}/delete", calibration_published_delete, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}/push", calibration_published_push, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-published/{run:int}/{item:int}/delete", calibration_published_delete, methods=["POST"]),
        Route("/api/workspaces/{workspace}/calibration-planning/{operation}", calibration_planning_action, methods=["POST"]),
        Route("/api/workspaces/{workspace}/bet-planning", bet_planning_options),
        Route("/api/workspaces/{workspace}/bet-planning/area/{team:int}", bet_weather_area),
        Route("/api/workspaces/{workspace}/bet-published", bet_published),
        Route("/api/workspaces/{workspace}/bet-published/{run:int}/email", schedule_email, methods=["POST"]),
        Route("/api/workspaces/{workspace}/bet-published/{run:int}", bet_published),
        Route("/api/workspaces/{workspace}/bet-published/{run:int}/state", bet_published_state, methods=["POST"]),
        Route("/api/workspaces/{workspace}/bet-published/{run:int}/delete", bet_published_delete, methods=["POST"]),
        Route("/api/workspaces/{workspace}/bet-published/{run:int}/stops/{stop:int}", bet_published_stop, methods=["POST"]),
        Route("/api/workspaces/{workspace}/bet-planning/{operation}", bet_planning_action, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-schedule-import", pmt_schedule_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-assignment-import", pmt_schedule_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-manage", pmt_manage_read),
        Route("/api/workspaces/{workspace}/pmt-manage/{run:int}", pmt_manage_read),
        Route("/api/workspaces/{workspace}/pmt-manage/{run:int}/{action}", pmt_manage_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-planning", pmt_planning_properties),
        Route("/api/workspaces/{workspace}/pmt-planning/{operation}", pmt_planning_action, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-carryover/{run:int}/equipment/{snapshot:int}/revision", final_equipment, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-carryover/{run:int}/equipment/{snapshot:int}", final_equipment, methods=["GET", "POST"]),
        Route("/api/workspaces/{workspace}/pmt-carryover", pmt_carryover_view),
        Route("/api/workspaces/{workspace}/pmt-carryover/records", pmt_carryover_records),
        Route("/api/workspaces/{workspace}/pmt-carryover/imports", pmt_import_choices),
        Route("/api/workspaces/{workspace}/pmt-carryover/imports", pmt_import_workbook, methods=["POST"]),
        Route("/api/workspaces/{workspace}/pmt-carryover/records/{record:int}", pmt_carryover_review, methods=["POST"]),
        Route("/api/workspaces/{workspace}/equipment", equipment_snapshots),
        Route("/api/workspaces/{workspace}/equipment/settings", equipment_settings),
        Route("/api/workspaces/{workspace}/equipment/settings", write_equipment_settings, methods=["POST"]),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}", equipment_snapshot),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/sources", equipment_sources),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/history", equipment_compare_snapshots),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/compare/{previous:int}", equipment_compare_snapshots),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/planned", equipment_planned_progress),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/report", equipment_report),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/store", equipment_store_detail),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/outstanding", equipment_outstanding),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/incomplete", equipment_incomplete),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/reference-review", equipment_reference_review),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/performance", equipment_performance),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/team/trend", equipment_trend),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/team", equipment_team),
        Route("/api/workspaces/{workspace}/equipment/{snapshot:int}/reference", equipment_reference_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/equipment/import", equipment_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/work-orders", work_order_register),
        Route("/api/workspaces/{workspace}/work-orders/history", work_order_history),
        Route("/api/workspaces/{workspace}/work-orders/schema", work_order_schema_diagnostic),
        Route("/api/workspaces/{workspace}/work-orders/changes", work_order_changes),
        Route("/api/workspaces/{workspace}/work-orders/import", work_order_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/work-orders/duration-rules", work_order_duration_rules),
        Route("/api/workspaces/{workspace}/work-orders/duration-rules", write_work_order_duration_rule, methods=["POST"]),
        Route("/api/managed-dashboard", managed_dashboard),
        Route("/api/managed-dashboard/equipment", managed_equipment_dashboard),
        Route("/api/managed-dashboard/pmt", managed_pmt_trend),
        Route("/api/managed-attendance", managed_attendance),
        Route("/api/managed-followups", managed_followups),
        Route("/api/managed-deferred", managed_deferred),
        Route("/api/managed-site-visits", managed_site_visits),
        Route("/api/managed-stores", managed_stores),
        Route("/api/managed-map", managed_map),
        Route("/api/managed-employees", managed_employees),
        Route("/api/managed-schedules", managed_schedules),
        Route("/api/managed-pmt-runs", managed_pmt_history),
        Route("/api/employee-claims", employee_claims),
        Route("/api/employee-claims/{record:int}", employee_claim_write, methods=["POST"]),
        Route("/api/admin/accounts", admin_accounts),
        Route("/api/admin/account-diagnostics", admin_account_diagnostics),
        Route("/api/admin/accounts/{record:int}", admin_account_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/attendance", attendance_read),
        Route("/api/workspaces/{workspace}/attendance", attendance_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/attendance/{record:int}", attendance_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/attendance/{view}", attendance_read),
        Route("/api/workspaces/{workspace}/operations/{register}", operation_register),
        Route("/api/workspaces/{workspace}/site-visits/{action}", site_visit_options),
        Route("/api/workspaces/{workspace}/site-visits/{action}", site_visit_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/deferred/schedule/{action}", deferred_schedule_read),
        Route("/api/workspaces/{workspace}/operations/deferred/import/template", deferred_import_template),
        Route("/api/workspaces/{workspace}/operations/deferred/import", deferred_import, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/deferred/schedule/{action}", deferred_schedule_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/{register}/form", operation_form),
        Route("/api/workspaces/{workspace}/operations/followups/attachment-history", followup_attachment_history),
        Route("/api/workspaces/{workspace}/operations/followups/options/{kind}", followup_options),
        Route("/api/workspaces/{workspace}/operations/followups/options/{kind}", followup_option_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/{register}/form", operation_form_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/{register}/{record:int}/form", operation_form),
        Route("/api/workspaces/{workspace}/operations/{register}/{record:int}/form", operation_form_write, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/{register}/{record:int}/attachments", attachment_list),
        Route("/api/workspaces/{workspace}/operations/{register}/{record:int}/attachments", attachment_upload, methods=["POST"]),
        Route("/api/workspaces/{workspace}/operations/{register}/{record:int}/attachments/{attachment:int}", attachment_download),
        Route("/api/{path:path}", missing_api),
    ]
    if frontend is not None:
        routes.append(Mount("/", StaticFiles(directory=frontend, html=True), name="frontend"))
    return Starlette(
        routes=routes, lifespan=lifespan,
        # A report read through pandas can wrap a driver failure with SQL text.
        exception_handlers={ApiError: api_error, SQLAlchemyError: database_error, PandasDatabaseError: database_error},
        middleware=[Middleware(BaseHTTPMiddleware, dispatch=private_responses)],
    )


async def private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https://tile.openstreetmap.org; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def production_app():
    frontend = Path(__file__).resolve().parents[1] / "prototype" / "dist"
    return create_app(frontend)
