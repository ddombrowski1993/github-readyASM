"""Prove owner-issued links and a shared turnover inspection in separate browser contexts."""

from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create
from test_react_api_postgres import run_browser_workflow
from test_turnover_api import AREA, complete


def test_collect_and_review_browser(clients, monkeypatch):
    owner, admin = clients("member"), clients("admin")
    call(admin, "external", enabled=True)
    call(
        admin,
        "member",
        login="inspection-review",
        name="Turnover Reviewer",
        password="sample-restricted-review",
        area=3,
        creator=True,
    )
    record = owner.post(AREA, json=complete())
    assert record.status_code == 200
    f = create(
        owner,
        dict(
            title="Invitation test",
            category="Survey",
            sections=[
                dict(
                    id="visit",
                    title="Arrival",
                    questions=[
                        dict(
                            id="check",
                            text="Is the entrance clear?",
                            type="yesno",
                            required=True,
                            options=[dict(id="yes", label="Yes"), dict(id="no", label="No")],
                        ),
                        dict(
                            id="why",
                            text="What needs attention?",
                            type="text",
                            required=True,
                            when=dict(id="check", op="eq", value="no"),
                        ),
                    ],
                )
            ],
        ),
    )
    run_browser_workflow(monkeypatch, "forms_invite.cjs")
    links = call(owner, "open", form=f)["links"]
    assert len(links) == links[0]["completed"] == 1
    assert links[0]["recipient"] == "Walkthrough A"
    assert call(owner, "results", form=f)["totals"]["submissions"] == 1


def test_share_without_ownership(clients, monkeypatch):
    owner, manager = clients("member"), clients("manager")
    form = create(owner)
    call(owner, "grant", form=form, people=[2], rights=["share"])
    run_browser_workflow(monkeypatch, "delegated_link.cjs")
    assert len(call(owner, "open", form=form)["links"]) == 1
    call(manager,"results",403,form=form)
    call(owner,"grant",form=form,people=[2],rights=[])
    call(manager,"link",403,form=form,audience="authenticated")
