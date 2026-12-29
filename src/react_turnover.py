"""Workspace-owned turnover inspections and read-only, authorized management views."""
from datetime import date
from hashlib import sha256
import json
import re
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from src import hybrid_modules as modules
from src.auth import _safe_identifier, accessible_accounts
from src.manager_rollup import distinguish_areas
from src.react_api import ApiError, auth_required, confirm_connection_access, json_payload, require_origin
from src.react_management import managed_scope
from src.turnover_templates import get_template

NTI = "New to Industry"
TYPES = (NTI, "Changeover")
SUMMARY = """
    id, workspace_id, surveyed_by, asm, store_id, store_number, address, city, state, survey_date,
    survey_type, status, created_at, updated_at, completed_at, template_version, version, section,
    answered, applicable, source_id
"""
DETAIL = SUMMARY + ", answers, notes"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise ApiError(400, "Use a valid survey or request identifier.") from None


def _string(value, limit):
    if (not isinstance(value, str) or len(value) > limit or
            re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value)):
        raise ApiError(400, f"Use valid text up to {limit} characters.")
    return value.strip()


def _day(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ApiError(400, "Choose a valid survey date.")


def _questionnaire(data, complete, template):
    questions = {q["id"]: q for section in template["sections"] for q in section["questions"]}
    raw, annotations = data.get("answers"), data.get("notes")
    if (not isinstance(raw, dict) or not isinstance(annotations, dict)
            or (raw.keys() | annotations.keys()) - questions.keys()):
        raise ApiError(400, "Use the questions in this survey template.")
    answers, notes, applicable, answered = {}, {}, 0, 0
    for key, question in questions.items():
        when = question.get("when")
        if when and raw.get(when[0]) != when[1]:
            # Recompute on every save. Never publish an old hidden value or note.
            continue
        # Cards and the completion gate track required responses only. An
        # optional answer or note is still validated, stored and exported.
        required = question.get("required", True)
        applicable += int(required)
        note = _string(annotations.get(key, ""), 2000)
        if note:
            notes[key] = note
        value = raw.get(key)
        if value in (None, ""):
            continue
        kind = question["type"]
        if kind == "store":
            if not isinstance(value, str) or not re.fullmatch("[0-9]{1,5}", value):
                raise ApiError(400, "Enter the five-digit store number.")
        elif kind in ("address", "text"):
            value = _string(value, 255 if kind == "address" else 500)
            if not value:
                continue
        elif kind == "quantity":
            if type(value) is not int or not 0 <= value <= 999999999:
                raise ApiError(400, "Use a whole number from 0 through 999999999.")
        elif value not in question["options"]:
            raise ApiError(400, f"Choose a listed response for question {key}.")
        answers[key] = value
        if required and (kind != "store" or len(value) == 5):
            answered += 1

    survey_type = data.get("survey_type", "")
    if survey_type not in ("", *TYPES):
        raise ApiError(400, "Choose New to Industry or Changeover.")
    day = data.get("survey_date")
    survey_date = None if day in (None, "") else _day(day)
    section = data.get("section", 0)
    if type(section) is not int or not 0 <= section <= len(template["sections"]):
        raise ApiError(400, "Choose a survey section.")
    number = answers.get("1", "")
    if complete and (answered != applicable or not survey_date or not survey_type):
        raise ApiError(400, "Review the survey date, type and unanswered questions before completion.")
    return dict(answers=json.dumps(answers), notes=json.dumps(notes), store_number=number,
                address=answers.get("2", ""), survey_date=survey_date, survey_type=survey_type,
                city=_string(data.get("city", ""), 120), state=_string(data.get("state", ""), 20),
                answered=answered, applicable=applicable, section=section,
                status="completed" if complete else "draft", store_id=data.get("store_id"))


def _label(account):
    return account.get("_area_label") or " ".join(
        s for s in (account.get("first_name"), account.get("last_name")) if s
    ).strip() or f"Area #{account['id']}"


def _schema(account):
    name = "fp_" + (account["account_slug"] or "")
    if name == "fp_" or _safe_identifier(name) != name:
        raise ApiError(503, "A survey workspace needs administrator review.")
    return name


def _scope(connection, actor, request):
    """Read account roles and selected branches from the same snapshot as survey rows."""
    params = request.query_params
    accounts = connection.execute(text("""
        select id, first_name, last_name, account_slug, manager_user_id, coalesce(active, 1) as active,
               coalesce(account_role, 'User') as role from public.app_users order by id
    """)).mappings().all()
    authorized = distinguish_areas(accessible_accounts(accounts, actor["id"], actor["account_role"]))
    people = {row["id"]: row for row in authorized}
    viewer = people.get(actor["id"])
    if not viewer or not viewer["active"] or viewer["role"] != actor["account_role"]:
        raise ApiError(403, "Your survey access changed. Reload the workspace.")
    selected = request.path_params.get("workspace")
    editable = selected == str(actor["id"])
    regions = []
    if selected is not None:
        areas = {k: row for k, row in people.items() if str(k) == selected}
        if not areas or (not editable and not request.state.modules[modules.MANAGER]):
            raise ApiError(403, "You cannot access these surveys.")
    else:
        if actor["account_role"] not in ("Manager", "Admin"):
            raise ApiError(403, "Only managers and administrators can view managed surveys.")
        try:
            _, _, areas = managed_scope(authorized, actor["id"], params.get("manager"))
            regions = [dict(id=k, name=_label(row)) for k, row in areas.items() if row["role"] == "Manager"]
            if params.get("region"):
                if params["region"] not in {str(row["id"]) for row in regions}:
                    raise PermissionError
                _, _, areas = managed_scope(authorized, actor["id"], params["region"])
        except PermissionError:
            raise ApiError(403, "Choose an authorized reporting manager.") from None
    workspaces = [dict(id=k, name=_label(row)) for k, row in areas.items()]
    if params.get("asm"):
        areas = {k: row for k, row in areas.items() if str(k) == params["asm"]}
        if not areas:
            raise ApiError(403, "Choose an authorized ASM workspace.")

    # Some accounts are only reporting identities and do not have operational schemas.
    # Never silently omit an operational area with a missing migration.
    schemas = {k: _schema(row) for k, row in areas.items() if row["account_slug"]}
    exist = connection.execute(text("""
        select n.nspname, c.relname from pg_namespace n join pg_class c on c.relnamespace=n.oid
        where n.nspname = any(:schemas) and c.relname in ('stores', 'turnover_surveys') and c.relkind='r'
    """), {"schemas": list(schemas.values())}).all() if schemas else []
    sources, labels = {}, {}
    for key, schema in schemas.items():
        if (schema, "turnover_surveys") not in exist:
            if (schema, "stores") in exist:
                raise ApiError(503, "Survey storage is unavailable. Ask an administrator to check the survey migration.")
            continue
        sources[key] = schema
        parent = people.get(areas[key]["manager_user_id"])
        labels[key] = _label(parent) if parent else ""
    if selected and not sources:
        if not editable or actor["account_role"] not in ("Manager", "Admin"):
            raise ApiError(404, "This workspace is unavailable.")
        # A reporting-only identity can navigate to Manager tools or the editor
        # without implying that it has an operational survey workspace.
        editable = False
    return sources, labels, dict(editable=editable, workspaces=workspaces, regions=regions)


def _record(row, labels):
    result = {key: (value.isoformat() if isinstance(value, date) else
                    str(value) if isinstance(value, UUID) else value)
              for key, value in row.items() if key not in ("request_id", "request_digest")}
    if "notes" in result:
        result["notes"] = {k: v for k,v in result["notes"].items() if k != "_removals"}
    result["region"] = labels.get(row["workspace_id"], "")
    return result


def _lookup(connection, schema, number, store_id=None):
    if not re.fullmatch("[0-9]{5}", number):
        raise ApiError(400, "Enter the five-digit store number.")
    # Use the ASM ownership key convention even on areas outside an ownership group,
    # where the shared function may not exist. Retain the typed leading zeros.
    lock = " for share" if store_id is not None else ""
    rows = connection.execute(text(f"""
        select id, address, city, state, store_number from "{schema}".stores
        where active and ltrim(
            case when btrim(store_number) ~ '^[0-9]+([.]0+)?$' then split_part(btrim(store_number), '.', 1)
                 else substring(regexp_replace(btrim(store_number),'[.]0$','')
                                from '(?<![0-9.])([0-9]{{4,6}})(?![0-9.])')
            end, '0') = :key
        order by store_number = :number desc, id limit 2{lock}
    """), dict(number=number, key=number.lstrip("0"))).mappings().all()
    ambiguous = len(rows) > 1 and rows[0]["store_number"] != number
    if store_id is not None and (ambiguous or not rows or rows[0]["id"] != store_id):
        raise ApiError(422, "The store match changed. Keep the entered address and link the store later.")
    if ambiguous:
        raise ApiError(409, "More than one store matches this number. Review the directory before linking.")
    return {k: v or "" for k, v in rows[0].items() if k != "store_number"} if rows else None


def _filters(params):
    where, values = [], {}
    if params.get("q"):
        where.append("strpos(lower(concat_ws(' ',store_number,address,city,state)),lower(:query)) > 0")
        values["query"] = _string(params["q"], 255)
    if params.get("number"):
        if not re.fullmatch("[0-9]{5}", params["number"]):
            raise ApiError(400, "Enter the five-digit store number.")
        where.append("store_number=:number")
        values["number"] = params["number"]
    if params.get("type"):
        if params["type"] not in TYPES:
            raise ApiError(400, "Choose New to Industry or Changeover.")
        where.append("survey_type=:survey_type")
        values["survey_type"] = params["type"]
    for param, op in (("from", ">="), ("to", "<=")):
        if params.get(param):
            values[param] = _day(params[param])
            where.append(f"survey_date {op} :{param}")
    if values.get("from", date.min) > values.get("to", date.max):
        raise ApiError(400, "The end date must follow the start date.")
    return " and ".join(where) or "true", values


def _download(content, name, fmt):
    return Response(content, media_type=XLSX if fmt == "xlsx" else "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})


def read_surveys(request):
    actor = auth_required(request)
    params = request.query_params
    output = params.get("export")
    if output not in (None, "xlsx", "pdf") or (output == "pdf" and not params.get("id")):
        raise ApiError(400, "Choose Excel or open a completed survey for PDF.")
    with request.app.state.engine.connect().execution_options(isolation_level="REPEATABLE READ") as db, db.begin():
        db.execute(text("set transaction read only"))
        sources, labels, page = _scope(db, actor, request)
        own = page["editable"]
        deleted = params.get("deleted") == "1"
        if deleted:
            _require_removal(request, actor)
            if output or "id" in params:
                raise ApiError(400, "Restore the survey before opening or exporting it.")
        if "lookup" in params:
            if not own:
                raise ApiError(403, "Only the responsible ASM can match a store.")
            return JSONResponse({"store": _lookup(db, next(iter(sources.values())), params["lookup"])})
        if params.get("template") == "1":
            page["template"] = get_template(db)
        status = params.get("status", "")
        if status not in ("", "draft", "completed"):
            raise ApiError(400, "Choose a valid survey status.")
        if not sources:
            if "id" in params:
                raise ApiError(404, "Survey not found.")
            if output:
                raise ApiError(400, "No surveys match your filters.")
            return JSONResponse(dict(page, total=0, counts=dict(draft=0, completed=0, nti=0, changeover=0), rows=[]))

        # Whitelisted schema names and database IDs only. Project summaries without answer JSON.
        removal_filter = "notes ? '_deleted'" if deleted else "not (notes ? '_deleted')"
        def union(columns):
            return " union all ".join(
                f'select {columns} from "{schema}".turnover_surveys where workspace_id={int(key)} and {removal_filter}'
                for key, schema in sources.items()
            )

        visible = "true" if own else "status='completed'"
        if "id" in params:
            records = db.execute(text(f"""
                select * from ({union(DETAIL)}) s where {visible} and id=cast(:id as uuid) limit 2
            """), {"id": _uuid(params["id"])}).mappings().all()
            if not records:
                raise ApiError(404, "Survey not found.")
            if len(records) > 1:
                raise ApiError(409, "Choose an ASM to identify this survey.")
            record = _record(records[0], labels)
            record["template"] = get_template(db, record["template_version"])
            if not output:
                return JSONResponse(record)
            if record["status"] != "completed":
                raise ApiError(400, "Complete the survey before exporting it.")
            from src.turnover_exports import individual
            category = "NTI" if record["survey_type"] == NTI else "Changeover"
            name = f"Store_{record['store_number']}_{category}_Survey_{record['survey_date']}"
            return _download(individual(record, output), name, output)

        criteria, values = _filters(params)
        visible += f" and ({criteria})"
        if status:
            visible += " and status=:filter_status"
            values["filter_status"] = status
        order = "updated_at desc" if own else "completed_at desc"
        columns = DETAIL if output else SUMMARY
        statement = f"select * from ({union(columns)}) s where {visible} order by {order}, id, workspace_id"
        if output:
            from src.turnover_exports import consolidated
            versions = db.scalars(text(f"""
                select distinct template_version from ({union(SUMMARY)}) s
                where {visible} order by template_version
            """), values)
            templates = {v: get_template(db, v) for v in versions}
            if not templates:
                raise ApiError(400, "No surveys match your filters.")
            rows = db.execution_options(yield_per=200).execute(text(statement), values).mappings()
            content = consolidated((dict(_record(row, labels), template=templates[row["template_version"]])
                                    for row in rows), templates=list(templates.values()))
            return _download(content, "New_Site_Turnover_Surveys", "xlsx")

        # Managers receive an area-level draft count only. Private draft metadata cannot
        # be inferred by filtering on the store, date or type and watching the count.
        draft_filter = "matches" if own else "true"
        counts = db.execute(text(f"""
            select count(*) filter (where status='draft' and ({draft_filter})) as draft,
                   count(*) filter (where status='completed' and matches) as completed,
                   count(*) filter (where survey_type='New to Industry' and status='completed' and matches) as nti,
                   count(*) filter (where survey_type='Changeover' and status='completed' and matches) as changeover
            from (select s.*, ({criteria}) as matches from
                  ({union("status,survey_type,store_number,address,city,state,survey_date")}) s) filtered
        """), values).mappings().one()
        total = (counts["draft"] if own and status != "completed" else 0) + (
            counts["completed"] if status != "draft" else 0)
        limit, offset = params.get("limit", "20"), params.get("offset", "0")
        if (not re.fullmatch("[0-9]{1,3}", limit) or not 0 < int(limit) <= 100 or
                not re.fullmatch("[0-9]{1,9}", offset)):
            raise ApiError(400, "Choose a valid survey page.")
        rows = db.execute(text(statement + " limit :limit offset :offset"),
                          dict(values, limit=int(limit), offset=int(offset))).mappings()
        return JSONResponse(dict(page, counts=dict(counts), total=total,
                                 rows=[_record(row, labels) for row in rows]))


def _locked_record(db, table, identifier, owner):
    return db.execute(text(f"""
        select {DETAIL}, request_id, request_digest from {table}
        where id=cast(:id as uuid) and workspace_id=:owner and surveyed_by=:owner for update
    """), dict(id=identifier, owner=owner)).mappings().first()


def _require_removal(request, actor):
    role = actor["account_role"]
    if not ((role == "Admin" and request.state.modules["Admin controls"]) or
            (role == "Manager" and request.state.modules[modules.MANAGER])):
        raise ApiError(403, "Only authorized managers and administrators can remove surveys.")


def _remove(request, data, actor):
    # Only question IDs are accepted by _questionnaire. Reserved metadata stays
    # server-side and never enters answers, exports or restored questionnaire notes.
    identifier = _uuid(data.get("id"))
    needs_deleted = data["action"] in ("restore", "purge")
    with request.app.state.engine.begin() as db:
        sources, _, _ = _scope(db, actor, request)
        owner = int(request.path_params["workspace"])
        if owner not in sources:
            raise ApiError(403, "Select an authorized workspace.")
        schema = sources[owner]
        actor = confirm_connection_access(request, db, actor, schema[3:])
        _require_removal(request, actor)
        if owner != actor["id"] and not request.state.modules[modules.MANAGER]:
            raise ApiError(403, "Manager tools are disabled.")
        table = f'"{schema}".turnover_surveys'
        row = _locked_record(db, table, identifier, owner)
        if not row or row["status"] != "completed":
            raise ApiError(404, "Completed survey not found.")
        if row["version"] != data.get("version") or needs_deleted != ("_deleted" in row["notes"]):
            raise ApiError(409, "This survey changed. Refresh and try again.")
        if data["action"] == "purge":
            from src import forms_cleanup
            if actor["account_role"] != "Admin" or not request.state.modules["Admin controls"]:
                raise ApiError(403, "Only administrators can permanently delete surveys.")
            forms_cleanup.confirm(data, identifier)
            if db.scalar(text(f"select exists(select from {table} where source_id=cast(:id as uuid))"),
                         dict(id=identifier)):
                raise ApiError(409, "A later revision depends on this survey. Keep the original while that revision exists.")
            forms_cleanup.audit(db, actor["id"], "turnover", identifier, workspace=owner)
            db.execute(text(f"delete from {table} where id=cast(:id as uuid) and workspace_id=:owner"),
                       dict(id=identifier, owner=owner))
            return JSONResponse({"ok": True})
        notes = dict(row["notes"])
        notes.setdefault("_removals", []).append(dict(actor=actor["id"], action=data["action"],
                                                      at=db.scalar(text("select now()")).isoformat()))
        if data["action"] == "restore":
            notes.pop("_deleted")
        else:
            notes["_deleted"] = True
            if db.scalar(text("select to_regclass('public.fa_turnover') is not null")):
                # Do not revive coordinator sharing when a deleted survey is restored.
                db.execute(text("delete from public.fa_turnover where area_id=:area and survey=cast(:id as uuid)"),
                           dict(area=owner, id=identifier))
        db.execute(text(f"""update {table} set notes=cast(:notes as jsonb),version=version+1
                           where workspace_id=:owner and id=cast(:id as uuid)"""),
                   dict(notes=json.dumps(notes), owner=owner, id=identifier))
    return JSONResponse({"ok": True})


def _save(request, data):
    actor = auth_required(request)
    if data.get("action") in ("delete", "restore", "purge"):
        return _remove(request, data, actor)
    owner = actor["id"]
    if str(owner) != request.path_params["workspace"]:
        raise ApiError(403, "Only the responsible ASM can edit a survey.")
    action = data.get("action")
    if action not in ("save", "complete", "revise", "link"):
        raise ApiError(400, "Choose a valid survey action.")
    version = data.get("version")
    if type(version) is not int or not 0 <= version < 2147483647:
        raise ApiError(400, "Use a valid survey version.")
    identifier, request_id = _uuid(data.get("id")), _uuid(data.get("request_id"))
    digest = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    schema = _schema(actor)
    table = f'"{schema}".turnover_surveys'
    with request.app.state.engine.begin() as db:
        actor = confirm_connection_access(request, db, actor, actor["account_slug"])
        # Serialize even the first insert, then use the same row's version on later saves.
        db.execute(text("select pg_advisory_xact_lock(hashtext(:key))"),
                   {"key": f"turnover:{owner}:{identifier}"})
        current = _locked_record(db, table, identifier, owner)
        if current and "_deleted" in current["notes"]:
            raise ApiError(404, "Survey not found.")
        if current and str(current["request_id"]) == request_id and current["request_digest"] == digest:
            return JSONResponse(dict(_record(current, {}), template=get_template(db, current["template_version"])))
        if version != (current["version"] if current else 0) or (current and str(current["request_id"]) == request_id):
            raise ApiError(409, "This survey changed. Review the latest saved copy before continuing.")
        if action == "link":
            if not current or current["status"] != "completed" or current["store_id"] is not None:
                raise ApiError(409, "Only a completed, unlinked survey can be linked.")
            if not request.state.modules["Stores"]:
                raise ApiError(403, "Stores is disabled.")
            store_id = data.get("store_id")
            if type(store_id) is not int or store_id < 1:
                raise ApiError(400, "Choose an active store in this workspace.")
            _lookup(db, schema, current["store_number"], store_id)
            # A confirmed link cannot rewrite inspection fields or the completion date.
            fields = dict(store_id=store_id)
            template = get_template(db, current["template_version"])
        else:
            if current and (current["status"] == "completed" or action == "revise"):
                raise ApiError(409, "Start a separate revision to correct a completed survey.")
            source_id = None
            if action == "revise":
                source_id = _uuid(data.get("source_id"))
                source = _locked_record(db, table, source_id, owner)
                if not source or source["status"] != "completed" or "_deleted" in source["notes"]:
                    raise ApiError(404, "Completed survey not found.")
                data = dict(_record(source, {}), section=0)
            template = get_template(db, current["template_version"] if current else data.get("template_version", 1))
            if "template_version" in data and data["template_version"] != template["version"]:
                raise ApiError(409, "Use the survey's saved question set. Refresh the survey before continuing.")
            fields = _questionnaire(data, action == "complete", template)
            if fields["store_id"] is not None:
                if type(fields["store_id"]) is not int or fields["store_id"] < 1:
                    raise ApiError(400, "Choose a valid store.")
                if action != "revise" and (not current or current["store_id"] != fields["store_id"]
                                            or current["store_number"] != fields["store_number"]):
                    if not request.state.modules["Stores"]:
                        raise ApiError(403, "Stores is disabled.")
                    _lookup(db, schema, fields["store_number"], fields["store_id"])
        common = dict(id=identifier, workspace_id=owner, request_id=request_id, request_digest=digest)
        if not current:
            statement = f"""
                insert into {table} (id,workspace_id,surveyed_by,asm,template_version,version,section,
                    store_id,store_number,address,city,state,survey_date,survey_type,status,answered,
                    applicable,answers,notes,source_id,completed_at,request_id,request_digest)
                values (cast(:id as uuid),:workspace_id,:workspace_id,:asm,:template_version,1,:section,
                    :store_id,:store_number,:address,:city,:state,:survey_date,:survey_type,:status,:answered,
                    :applicable,cast(:answers as jsonb),cast(:notes as jsonb),cast(:source_id as uuid),
                    case when :status='completed' then now() end,cast(:request_id as uuid),:request_digest)
                on conflict do nothing returning {DETAIL}
            """
            fields.update(asm=_label(actor), template_version=template["version"], source_id=source_id)
        else:
            changes = "store_id=:store_id" if action == "link" else """
                store_id=:store_id, store_number=:store_number, address=:address, city=:city, state=:state,
                survey_date=:survey_date, survey_type=:survey_type, status=:status, section=:section,
                answered=:answered, applicable=:applicable, answers=cast(:answers as jsonb), notes=cast(:notes as jsonb),
                completed_at=case when :status='completed' then now() end
            """
            statement = f"""
                update {table} set {changes}, version=version+1, updated_at=now(),
                    request_id=cast(:request_id as uuid), request_digest=:request_digest
                where id=cast(:id as uuid) and workspace_id=:workspace_id and surveyed_by=:workspace_id
                returning {DETAIL}
            """
        try:
            row = db.execute(text(statement), {**fields, **common}).mappings().first()
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) == "23505" or getattr(error.orig, "pgcode", None) == "23505":
                raise ApiError(409, "This save identifier was already used. Review the latest saved copy.") from None
            raise
        if not row:
            raise ApiError(409, "This survey was already saved. Review the saved copy.")
        result = _record(row, {})
    return JSONResponse(dict(result, template=template))


async def save_survey(request):
    require_origin(request)
    data = await json_payload(request, limit=3 * 1024 * 1024)
    return await run_in_threadpool(_save, request, data)
