"""Immutable published inspection templates. Version 1 matches the original workbook."""
import json
from pathlib import Path
import re

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from src.react_api import ApiError, admin_actor, confirm_connection_access, json_payload, require_origin


ORIGINAL = dict(json.loads(Path(__file__).with_name("turnover_template.json").read_text(encoding="utf8")),
                next_id=51)


def get_template(db, version=None):
    if version is None:
        return db.scalar(text("""
            select form from public.react_turnover_templates order by version desc limit 1
        """)) or ORIGINAL
    if type(version) is not int or not 1 <= version <= 2147483647:
        raise ApiError(400, "Choose a valid survey version.")
    if version == 1:
        return ORIGINAL
    form = db.scalar(text("select form from public.react_turnover_templates where version=:version"),
                     {"version": version})
    if not form:
        raise ApiError(409, "That survey template is unavailable. Refresh and review the saved survey.")
    return form


def current_template(request):
    admin_actor(request)
    with request.app.state.engine.connect() as db:
        return JSONResponse(get_template(db))


def _label(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum or
            re.search(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]", value)):
        raise ApiError(400, f"Use a label from 1 through {maximum} characters.")
    return value.strip()


def _choice_options(values):
    if not isinstance(values, list) or not 2 <= len(values) <= 8:
        raise ApiError(400, "Provide two to eight choices.")
    options = [_label(value, 32) for value in values]
    if len(set(value.casefold() for value in options)) != len(options) or any(
            ',' in value or '"' in value for value in options) or len(",".join(options)) > 253:
        raise ApiError(400, "Use distinct choices without commas or quotation marks that fit the Excel answer list.")
    return options


def _next_form(prior, data):
    if type(data.get("version")) is not int or data["version"] != prior["version"]:
        raise ApiError(409, "The template changed. Reload before publishing.")
    supplied, order = data.get("sections"), data.get("order")
    if (not isinstance(supplied, list) or len(supplied) != len(prior["sections"]) or
            not isinstance(order, list) or not 2 <= len(order) <= 100 or
            not all(isinstance(key, str) for key in order)):
        raise ApiError(400, "Keep the six walkthrough sections and up to 100 questions.")
    next_id = prior["next_id"]
    existing = {q["id"]: q for section in prior["sections"] for q in section["questions"]}
    sections, active = [], {}
    for source, old in zip(supplied, prior["sections"]):
        if not isinstance(source, dict) or not isinstance(source.get("questions"), list):
            raise ApiError(400, "Check the questions in each section.")
        questions = []
        for raw in source["questions"]:
            key = raw.get("id") if isinstance(raw, dict) else None
            if (not isinstance(key, str) or not re.fullmatch("[1-9][0-9]{0,6}", key)
                    or key in active or (key not in existing and int(key) < prior["next_id"])):
                raise ApiError(400, "Use each question ID once and a new ID for additions.")
            saved = existing.get(key, {})
            kind = raw.get("type")
            required = raw.get("required", saved.get("required", True))
            if not isinstance(required, bool):
                raise ApiError(400, "Select required or optional for each question.")
            # Omitting the property preserves a saved trigger. Explicit null removes it.
            when = raw.get("when", saved.get("when"))
            if key in ("1", "2"):
                if kind != saved["type"] or when is not None or not required:
                    raise ApiError(400, "The store number and address must keep their original required formats.")
            elif kind not in ("choice", "quantity", "text"):
                raise ApiError(400, "Choose buttons, whole number or text for the response.")
            item = dict(id=key, text=_label(raw.get("text"), 160), type=kind)
            if not required:
                item["required"] = False
            if saved.get("source") and item["text"] == saved["text"]:
                item["source"] = saved["source"]
            if when is not None:
                if not isinstance(when, list) or len(when) != 2 or not all(isinstance(v, str) for v in when):
                    raise ApiError(400, f"Choose a valid follow-up rule for question {key}.")
                # Only earlier unconditional choices can be parents. This prevents
                # cycles and makes eligibility independent of stale hidden responses.
                parent = active.get(when[0])
                if not parent or "when" in parent or when[1] not in parent.get("options", []):
                    raise ApiError(400, f"Question {key} needs a choice from an earlier unconditional question.")
                item["when"] = when
            if kind == "choice":
                item["options"] = _choice_options(raw.get("options"))
            active[key] = item
            questions.append(item)
            next_id = max(next_id, int(key) + 1)
        sections.append(dict(title=old["title"], questions=questions))
    if (set(order) != active.keys() or len(order) != len(active) or order[:2] != ["1", "2"]
            or [q["id"] for q in sections[0]["questions"][:2]] != ["1", "2"]):
        raise ApiError(400, "Keep the store number and address first and list every question once.")
    return dict(version=prior["version"] + 1, next_id=next_id, sections=sections, order=order)


def _publish(request, data):
    actor = admin_actor(request)
    with request.app.state.engine.begin() as db:
        confirm_connection_access(request, db, actor)
        if "preview" in request.query_params:
            if request.query_params.getlist("preview") != ["1"]:
                raise ApiError(400, "Choose a valid survey preview.")
            return JSONResponse(_next_form(get_template(db), data))
        db.execute(text("select pg_advisory_xact_lock(hashtext('react_turnover_templates'))"))
        form = _next_form(get_template(db), data)
        db.execute(text("""
            insert into public.react_turnover_templates (version, published_by, form)
            values (:version, :actor, cast(:form as jsonb))
        """), dict(version=form["version"], actor=actor["id"], form=json.dumps(form)))
    return JSONResponse(form)


async def publish_template(request):
    require_origin(request)
    return await run_in_threadpool(_publish, request, await json_payload(request, limit=512 * 1024))
