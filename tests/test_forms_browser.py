"""Drive the built application on loopback. Capture only synthetic data."""

import os

from sqlalchemy import text

from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create
from test_react_api_postgres import run_browser_workflow


def test_forms_workspace_browser(clients, api_environment, monkeypatch):
    owner, admin = clients("member"), clients("admin")
    call(admin, "external", enabled=True)
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set latitude=41.66,longitude=-81.33,state='OH'"))
    quiz = dict(
        title="Service readiness",
        category="Quiz or Test",
        passing=80,
        release=True,
        sections=[
            dict(
                id="s",
                title="Before a visit",
                questions=[
                    dict(
                        id="a",
                        type="yesno",
                        text="Should you check the site number before starting?",
                        required=True,
                        options=[dict(id="y", label="Yes"), dict(id="n", label="No")],
                        correct=["y"],
                        points=5,
                    )
                ],
            )
        ],
    )
    f = create(owner, quiz)
    args = dict(form=f, people=[3], mode="store")
    plan = call(owner, "plan", **args)
    call(owner, "assign", **args, proof=plan["proof"])
    j = call(owner, "library")["jobs"][0]
    r = call(owner, "start", assignment=j["id"], form=f)
    call(
        owner,
        "submit",
        assignment=j["id"],
        form=f,
        id=r["id"],
        revision=0,
        requestId="one",
        data={"answers": {"a": "y"}},
    )
    link = call(owner, "link", form=f, audience="anyone")
    # Keep the separately shared quiz unchanged. A failed store inspection and
    # a passing on-demand visit make the report drill-down observable.
    gate = dict(
        id="gate",
        type="passfail",
        text="Is the grille secure?",
        required=True,
        options=[dict(id="yes", label="Pass"), dict(id="no", label="Fail", flag=True)],
        recommendation="Inspect the loose grille",
    )
    inspection = create(
        owner,
        dict(
            title="Rooftop inspection",
            category="Inspection",
            sections=[dict(id="site", title="Roof", questions=[gate])],
        ),
    )
    audience = dict(form=inspection, people=[3], mode="store", areas=[3])
    call(owner, "assign", **audience, proof=call(owner, "plan", **audience)["proof"])
    (job,) = [job for job in call(owner, "library")["jobs"] if job["form_id"] == inspection]
    context = dict(form=inspection, assignment=job["id"])
    failed = call(owner, "start", **context)
    call(
        owner,
        "submit",
        **context,
        id=failed["id"],
        revision=0,
        requestId="roof",
        data=dict(answers={"gate": "no"}, notes={"gate": "Private inspection note"}),
    )
    passed = call(owner, "start", form=inspection)
    call(
        owner,
        "submit",
        form=inspection,
        id=passed["id"],
        revision=0,
        requestId="pass",
        data=dict(answers={"gate": "yes"}),
    )
    target = dict(form=inspection, id=failed["id"])
    assert "linked" not in call(owner, "followup", **target)
    monkeypatch.setenv("FORMS_FIXTURE_LINK", link["token"])
    run_browser_workflow(monkeypatch, "forms.cjs", timeout=420)
    assert call(owner, "results", form=f)["totals"]["submissions"] == 2

    task = call(owner, "followup", **target)["linked"]
    assert task["status"] == "Open" and task["issue_title"] == "Secure rooftop grille"
    saved = owner.get(f"/api/workspaces/3/operations/followups/{task['id']}/form").json()["values"]
    assert saved["store_id"] == 1 and saved["priority"] == "High"
    assert saved["issue_description"] == "Check the retaining clips."
    assert failed["id"] in saved["internal_notes"] and "Private inspection note" not in str(saved)
    with api_environment.connect() as db:
        assert (
            db.scalar(
                text("select count(*) from fp_member.followups where issue_title='Secure rooftop grille'")
            )
            == 1
        )
