"""An inspection handoff requires both Forms and current workspace permissions."""

from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import text

from test_forms_api import api_environment, call, clients, create, private_postgres, react_test_url
from test_role_lifecycle import personal


def test_deliberate_inspection_handoff(clients, api_environment):
    admin, manager, member, outside = map(clients, ("admin", "manager", "member", "outside"))
    gate = dict(
        id="gate",
        type="passfail",
        text="Condition",
        required=True,
        options=[dict(id="ok", label="Pass"), dict(id="issue", label="Fail", flag=True)],
        recommendation="Inspect the unit",
    )
    doc = dict(
        title="Private property checklist",
        category="Inspection",
        sections=[dict(id="s", title="Site", questions=[gate])],
    )
    f = create(admin, doc)
    plan = dict(form=f, mode="store", people=[3], areas=[3])
    call(admin, "assign", **plan, proof=call(admin, "plan", **plan)["proof"])
    (assignment,) = call(member, "library")["jobs"]
    ctx = dict(form=f, assignment=assignment["id"])
    r = call(member, "start", **ctx)
    target = dict(form=f, id=r["id"])
    call(admin, "followup", 404, **target)
    call(
        member,
        "submit",
        **ctx,
        id=r["id"],
        revision=0,
        requestId="send",
        data=dict(answers={"gate": "issue"}, notes={"gate": "Confidential inspection note"}),
    )
    detail = call(admin, "results", **target)
    assert detail["fields"][0]["recommendation"] == "Inspect the unit"
    sheet = load_workbook(BytesIO(call(admin, "results", **target, export="xlsx")))["Overview"]
    assert any("Suggested action" in str(v) for _, v in sheet.values)
    call(admin, "grant", form=f, people=[4], rights=["review"])
    call(admin, "grant", form=f, people=[2], rights=["aggregate"], regional=True)
    call(outside, "followup", 403, **target)
    call(member, "followup", 403, **target)
    call(manager, "followup", 403, **target)
    call(admin, "grant", form=f, people=[2], rights=["review"], regional=True)
    preview = call(manager, "followup", **target)
    assert preview["store"] == "101" and "linked" not in preview
    action = dict(
        **target,
        revision=preview["revision"],
        create=True,
        title="Arrange inspection",
        description="Review open issue",
        priority="High",
        due="2028-01-21",
        area=4,
        store_id=999,
    )
    call(manager, "followup", 409, **dict(action, revision=0))
    call(manager, "followup", 422, **dict(action, priority="invalid"))
    personal(manager, "Follow-Ups", False)
    call(manager, "followup", 403, **action)
    personal(manager, "Follow-Ups", True)
    with api_environment.connect() as db:
        assert db.scalar(text("select count(*) from public.fa_followups")) == 0
        before = db.scalar(text("select count(*) from fp_member.followups"))
    link = call(manager, "followup", **action)
    assert link["linked"]["status"] == "Open"
    assert call(manager, "followup", **action) == link
    assert call(admin, "followup", **target) == link
    with api_environment.connect() as db:
        assert db.scalar(text("select count(*) from fp_member.followups")) == before + 1
        assert db.scalar(text("select count(*) from public.fa_followups")) == 1
        assert (
            db.scalar(
                text("select count(*) from fp_outside.followups where issue_title='Arrange inspection'")
            )
            == 0
        )
        assert (
            db.scalar(
                text(
                    "select count(*) from fp_member.audit_log where table_name='followups' and record_id=:id"
                ),
                dict(id=link["linked"]["id"]),
            )
            == 1
        )
    saved = member.get(f"/api/workspaces/3/operations/followups/{link['linked']['id']}/form").json()["values"]
    assert saved["store_id"] == 1 and saved["issue_title"] == "Arrange inspection"
    assert saved["priority"] == "High" and saved["due_date"] == "2028-01-21"
    assert saved["issue_description"] == "Review open issue" and r["id"] in saved["internal_notes"]
    assert "Confidential" not in str(saved) and doc["title"] not in str(saved)
