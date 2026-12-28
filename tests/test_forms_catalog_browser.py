"""Verify catalog controls in Chromium or WebKit and reconcile the saved PostgreSQL records."""

from test_forms_api import ANS, DOC, api_environment, call, clients, create, private_postgres, react_test_url
from test_react_api_postgres import run_browser_workflow


def test_forms_catalog_browser(clients, monkeypatch):
    owner = clients("member")
    form = create(owner)
    session = call(owner, "start", form=form)
    call(owner, "submit", form=form, id=session["id"], revision=0, requestId="first", data=ANS)
    assert not call(clients("outside"), "catalog", section="shared")["items"]
    # A second listing exercises regional visibility, live responses and transfer.
    walk = create(owner, dict(DOC, title="Regional floor walk", description="Record five observations."))
    with monkeypatch.context() as browser_env:
        run_browser_workflow(browser_env, "forms_catalog.cjs", timeout=420)

    # Compare the independent private copy, locked original, approved version and new draft.
    owner, manager, peer, admin = (clients(name) for name in ("member", "manager", "outside", "admin"))
    info = call(owner, "open", form=form)
    assert info["approved_version"] == info["version"] == 1 and info["dirty"] and info["locked"]
    assert "edit" not in info["rights"]
    call(owner, "draft", 403, form=form, revision=info["revision"], doc=DOC)
    assert call(owner, "results", form=form)["totals"]["submissions"] == 1
    editor = call(manager, "open", form=form)
    assert "edit" in editor["rights"] and editor["doc"]["title"] == "Team check · Next edition"
    official = call(peer, "catalog-copy", section="main", form=form, version=1)
    assert official["doc"]["title"] == "Team check"
    for person in (peer, manager):
        call(person, "results", 403, form=form)
    (copy,) = (item for item in call(peer, "library")["items"] if item["owned"])
    assert copy["id"] != form and copy["status"] == "draft"
    assert copy["title"] == "Local check" and copy["responses"] == 0
    assert call(peer, "open", form=copy["id"])["doc"]["sections"] == DOC["sections"]

    assert {i["id"] for i in call(peer, "catalog", section="main")["items"]} == {form}
    transferred = call(admin, "open", form=walk)
    assert transferred["owned"] and transferred["version"] == 1
    assert transferred["creator"].lower() == "member sample"
    assert call(admin, "results", form=walk)["totals"]["submissions"] == 1
    call(owner, "results", 403, form=walk)
