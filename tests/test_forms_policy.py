"""Fine-grained editing, administrator locks, and handover of fictional forms."""

from copy import deepcopy
import json

import pytest
from sqlalchemy import text

from src.forms_policy import EDIT, RIGHTS, check_draft, permissions, readable
from src.react_api import ApiError
from test_forms_api import ANS, DOC, api_environment, call, clients, create, private_postgres, react_test_url


def scored():
    return dict(
        title="Inspection",
        theme="forest",
        passing=80,
        release=False,
        category="Quiz or Test",
        sections=[
            dict(
                id="intake",
                title="Check",
                weight=100,
                questions=[
                    dict(
                        id="condition",
                        text="Is the latch closed?",
                        type="yesno",
                        correct=["yes"],
                        points=2,
                        partial=False,
                        feedback="Private explanation",
                        recommendation="Review latch",
                        options=[dict(id="yes", label="Yes"), dict(id="no", label="No", flag=True)],
                    ),
                    dict(
                        id="explain",
                        type="text",
                        text="Observation",
                        when=dict(id="condition", op="eq", value="no"),
                    ),
                ],
            ),
            dict(
                id="other",
                title="Follow-up",
                questions=[
                    dict(id="later", type="text", text="More details"),
                ],
            ),
        ],
    )


def questions(doc):
    return doc["sections"][0]["questions"]


def assert_private(doc):
    for key in (
        "correct",
        "points",
        "partial",
        "feedback",
        "weight",
        "passing",
        "release",
        "flag",
        "recommendation",
    ):
        assert f'"{key}"' not in json.dumps(doc)


def denied(old, new, permission):
    with pytest.raises(ApiError) as exc:
        check_draft(old, new, {permission})
    assert exc.value.status == 403


def test_lock_precedence_and_minimal_respondent_rights():
    creator = dict(id=3, creator=True)
    form = dict(owner=3, locked=False, rules={}, allow_copy=True)
    assert permissions(form, creator, []) == RIGHTS
    assert "approve" not in RIGHTS
    peer = dict(id=4, creator=True)
    assert permissions(form, peer, ["edit"]) == EDIT | {"edit"}
    assert permissions(form, peer, ["manage", "visibility"]) == {"manage", "visibility"}
    assert permissions(form, dict(id=-1, creator=False), RIGHTS) == {
        "respond",
        "aggregate",
        "review",
        "export",
    }
    form.update(locked=True, allow_copy=False, rules={"scoring": [4], "approve": [4]})
    assert permissions(form, creator, []) == {"view", "aggregate", "review", "respond", "export", "assign"}
    assert permissions(form, peer, ["edit", "manage", "visibility", "assign", "copy"]) == {
        "scoring",
        "assign",
    }
    form.update(admin_editors=[4], rules={"assign": []})
    assert permissions(form, peer, ["assign"]) == EDIT | {"edit"}
    assert "assign" not in permissions(form, creator, [])


def test_independent_edit_permissions_protect_structure_signals_and_secrets():
    old = scored()
    # A reader never receives data to test a guess against the grading key.
    for permission in ("view", "logic", "settings", "questions", "publish"):
        assert_private(readable(old, {permission}))
    denied(old, readable(old, {"view"}), "view")
    redacted = readable(old, {"questions"})
    questions(redacted)[0]["text"] = "Please check the latch."
    questions(redacted)[0]["options"].reverse()
    merged = check_draft(old, redacted, {"questions"})
    assert questions(merged)[0]["text"] == "Please check the latch."
    assert questions(merged)[0]["correct"] == ["yes"]
    assert questions(merged)[0]["options"][0]["flag"] is True
    assert merged["passing"] == 80 and merged["sections"][0]["weight"] == 100
    assert_private(redacted)
    assert old == scored()
    denied(old, redacted, "logic")
    denied(old, redacted, "settings")
    for guess in (["yes"], ["no"]):
        attempt = deepcopy(redacted)
        questions(attempt)[0]["correct"] = guess
        denied(old, attempt, "questions")
    for mutation in (
        lambda d: d.update(passing=100),
        lambda d: d.update(title="Changed title"),
        lambda d: d["sections"][0].update(weight=80),
        lambda d: questions(d).pop(0),
        lambda d: questions(d).pop(1),
        lambda d: questions(d)[0]["options"][0].update(points=1),
        lambda d: questions(d)[0]["options"].pop(),
        lambda d: questions(d)[0].update(type="text"),
        lambda d: questions(d)[1]["when"].update(value="yes"),
        lambda d: questions(d)[0].update(jump=dict(to="other", when=dict(id="condition", op="answered"))),
    ):
        attempt = deepcopy(redacted)
        mutation(attempt)
        denied(old, attempt, "questions")

    settings = readable(old, {"settings"})
    settings.update(title="Revised", timeLimit=15)
    assert check_draft(old, settings, {"settings"}) == dict(old, title="Revised", timeLimit=15)
    logic = readable(old, {"logic"})
    questions(logic)[1]["when"]["value"] = "yes"
    updated = check_draft(old, logic, {"logic"})
    assert questions(updated)[1]["when"]["value"] == "yes" and questions(updated)[0]["points"] == 2
    denied(old, logic, "settings")
    grading = readable(old, {"scoring"})
    grading.update(passing=75)
    questions(grading)[0].update(points=3)
    assert check_draft(old, grading, {"scoring"}) == grading
    questions(grading)[1].update(text="Different prompt")
    denied(old, grading, "scoring")


def test_live_partial_editor_uses_stable_ids_and_cannot_guess_grading_keys(clients):
    owner, editor = clients("member"), clients("manager")
    f = create(owner, scored())
    grant = dict(form=f, people=[2])
    call(owner, "grant", **grant, rights=["questions"])
    info = call(editor, "open", form=f)
    assert_private(info["doc"])
    assert_private(call(editor, "history", form=f, version=1))
    patch = dict(form=f, revision=info["revision"], doc=info["doc"], requestId="text-edit")
    questions(patch["doc"])[0].update(text="Has the latch been secured?")
    saved = call(editor, "draft", **patch)
    assert call(editor, "draft", **patch) == saved
    saved_doc = call(owner, "open", form=f)["doc"]
    assert questions(saved_doc)[0]["correct"] == ["yes"]
    assert questions(saved_doc)[0]["text"] == "Has the latch been secured?"
    call(editor, "publish", 403, form=f, revision=saved["revision"])
    call(editor, "results", 403, form=f)
    questions(patch["doc"])[0].update(correct=["yes"])
    call(editor, "draft", 403, form=f, revision=saved["revision"], doc=patch["doc"])
    call(owner, "grant", **grant, rights=["logic"])
    logic = call(editor, "open", form=f)["doc"]
    questions(logic)[1]["when"]["value"] = "yes"
    ack = call(editor, "draft", form=f, revision=saved["revision"], doc=logic)
    call(owner, "grant", **grant, rights=["settings"])
    config = call(editor, "open", form=f)["doc"]
    assert_private(config)
    ack = call(editor, "draft", form=f, revision=ack["revision"], doc=dict(config, title="Annual checklist"))
    call(owner, "grant", **grant, rights=["scoring"])
    rubric = call(editor, "open", form=f)["doc"]
    assert questions(rubric)[0]["feedback"] == "Private explanation"
    questions(rubric)[0]["points"] = 4
    ack = call(editor, "draft", form=f, revision=ack["revision"], doc=rubric)
    call(owner, "publish", form=f, revision=ack["revision"])
    assert call(owner, "history", form=f, version=1) == scored()
    assert call(owner, "history", form=f, version=2) == rubric


def test_admin_policy_requires_governance_and_enforces_explicit_exceptions(clients):
    owner, admin, manager, peer = (clients(k) for k in ("member", "admin", "manager", "outside"))
    f = create(owner, scored())
    call(admin, "policy", 403, form=f)
    proposal = dict(
        mode="template",
        scope="organization",
        category="Inspection",
        benefit="Repeatable inspection",
        visibility="Owner only",
        purpose="Verify fixtures",
        audience="Managers",
    )
    call(owner, "listing", form=f, version=1, operation="nominate", proposal=proposal)
    call(owner, "grant", form=f, people=[2], rights=["edit", "assign", "review"])
    before = call(admin, "policy", form=f)
    assert before["owner"] == 3 and before["policyRevision"] == 0
    assert {p["id"] for p in before["people"]} == {1, 2, 3, 4}
    assert "doc" not in before and "responses" not in before
    policy = dict(
        form=f,
        editors=[],
        rules=dict(questions=[4], approve=[2]),
        allowCopy=False,
        locked=True,
        policyRevision=0,
    )
    for unauthorized in (manager, owner, peer):
        call(unauthorized, "policy", 403, form=f)
        call(unauthorized, "edit-policy", 403, **policy)
    for invalid in (
        dict(editors=[5]),
        dict(editors=[True]),
        dict(rules={"approve": [4]}),
        dict(rules={"review": [2]}),
        dict(rules={"publish": [999]}),
    ):
        call(admin, "edit-policy", 422, **dict(policy, **invalid))
    assert call(admin, "edit-policy", **policy)["policyRevision"] == 1
    call(admin, "edit-policy", 409, **policy)
    assert call(admin, "policy", form=f)["rules"] == policy["rules"]
    call(admin, "results", 403, form=f)
    for blocked in (owner, manager):
        info = call(blocked, "open", form=f)
        assert info["locked"] and "assign" in info["rights"] and "review" in info["rights"]
        assert not set(info["rights"]) & (EDIT | {"publish", "manage", "share", "copy"})
        call(blocked, "draft", 403, form=f, revision=info["revision"], doc=DOC)
    call(owner, "grant", 403, form=f, people=[2], rights=["edit"])
    public = call(peer, "open", form=f)
    assert_private(public["doc"])
    assert "questions" in public["rights"] and "assign" not in public["rights"]
    assert any(x["id"] == f for x in call(peer, "library")["items"])
    questions(public["doc"])[0]["text"] = "Revised latch question"
    call(peer, "draft", form=f, revision=public["revision"], doc=public["doc"])
    call(admin, "edit-policy", **dict(policy, rules=dict(assign=[]), policyRevision=1))
    assert "assign" not in call(manager, "open", form=f)["rights"]
    call(peer, "open", 403, form=f)
    call(admin, "edit-policy", **dict(policy, locked=False, rules={}, policyRevision=2))
    assert call(admin, "policy", form=f)["allowCopy"] is True
    assert "edit" in call(manager, "open", form=f)["rights"]


def test_deactivated_creator_handover_keeps_assignments_links_and_original_versions(clients, api_environment):
    owner, admin, manager, successor = (clients(k) for k in ("member", "admin", "manager", "outside"))
    f = create(owner)
    call(owner, "grant", form=f, people=[2], rights=["respond", "review"])
    args = dict(form=f, mode="person", people=[2])
    plan = call(owner, "plan", **args)
    call(owner, "assign", proof=plan["proof"], **args)
    job = dict(form=f, assignment=call(manager, "library")["jobs"][0]["id"])
    response = call(manager, "start", **job)
    call(manager, "save", **job, id=response["id"], requestId="unfinished", revision=0, data=ANS)
    link = call(owner, "link", form=f, audience="selected")
    call(owner, "draft", form=f, revision=2, doc=dict(DOC, title="Next edition"))
    call(owner, "publish", form=f, revision=3)
    transfer = dict(form=f, previous=3, owner=4, policyRevision=0)
    call(admin, "ownership", 403, **transfer)
    with api_environment.begin() as db:
        db.execute(text("update public.app_users set active=0 where id=3"))
    access = call(admin, "policy", form=f)
    assert access["owner"] == 3 and access["creator"]
    call(manager, "ownership", 403, **transfer)
    call(admin, "ownership", 422, **dict(transfer, owner=5))
    call(admin, "ownership", 409, **dict(transfer, previous=2))
    assert call(admin, "ownership", **transfer)["policyRevision"] == 1
    call(admin, "ownership", 409, **transfer)
    after = call(successor, "open", form=f)
    assert after["owned"] and after["owner"] == 4 and after["creator"] == access["creator"]
    assert after["version"] == 2 and after["doc"]["title"] == "Next edition"
    assert call(successor, "history", form=f, version=1) == DOC
    assert call(manager, "start", token=link["token"])["doc"] == DOC
    resumed = call(manager, "start", **job)
    assert resumed["id"] == response["id"] and resumed["data"]["answers"] == ANS["answers"]
    call(manager, "submit", **job, id=resumed["id"], requestId="finish", revision=1, data=ANS)
    assert call(successor, "results", form=f)["totals"]["submissions"] == 1
    with api_environment.begin() as db:
        db.execute(text("update public.app_users set active=1 where id=3"))
        event = db.execute(
            text("""select actor,details from public.fa_catalog_events
            where form_id=:f and operation='ownership'"""),
            dict(f=f),
        ).one()
        assert event.actor == 1 and event.details == dict(previous=3, owner=4)
    call(clients("member"), "open", 403, form=f)


def test_indirect_branch_and_weight_changes_require_appropriate_rights():
    old = scored()
    relocated = readable(old, {"questions"})
    relocated["sections"][1]["questions"].append(questions(relocated).pop(0))
    denied(old, relocated, "questions")
    plain = readable(old, {"questions"})
    questions(plain)[1]["jump"] = dict(to="other", when=dict(id="condition", op="answered"))
    for mutation in (
        lambda d: questions(d).pop(0),
        lambda d: questions(d)[0].update(type="text"),
        lambda d: questions(d)[0]["options"].pop(),
        lambda d: d["sections"].pop(),
    ):
        changed = deepcopy(plain)
        mutation(changed)
        denied(plain, changed, "questions")
    extended = deepcopy(plain)
    questions(extended).append(
        dict(
            id="applicable",
            type="yesna",
            text="Available?",
            options=[
                dict(id="y", label="Yes"),
                dict(id="n", label="No"),
                dict(id="na", label="Not applicable", exclude=True),
            ],
        )
    )
    first = check_draft(plain, extended, {"questions"})
    assert check_draft(first, extended, {"questions"}) == first
    reloaded = readable(first, {"questions"})
    assert check_draft(first, reloaded, {"questions"}) == first
    assert check_draft(first, plain, {"questions"}) == plain


def test_admin_draft_policy_has_no_published_version_and_cannot_grant_response_access(
    clients, api_environment
):
    admin, manager, anonymous = clients("admin"), clients("manager"), clients()
    form = call(admin, "create", doc=DOC)["id"]
    call(anonymous, "policy", 401, form=form)
    policy = dict(form=form, policyRevision=0, locked=True, editors=[2], rules={}, allowCopy=True)
    call(admin, "edit-policy", **policy)
    # Only questionnaire editing was delegated, no sharing, publication or grading of responses.
    assert set(call(manager, "open", form=form)["rights"]) == EDIT | {"edit"}
    call(manager, "publish", 403, form=form, revision=1)
    call(manager, "results", 403, form=form)
    call(manager, "link", 403, form=form, audience="authenticated")
    with api_environment.connect() as db:
        assert db.execute(
            text("""select operation,version from public.fa_catalog_events where form_id=:f"""), dict(f=form)
        ).one() == ("edit-policy", None)
