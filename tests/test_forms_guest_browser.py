"""Exercise tab-scoped guest recovery and link revocation on loopback."""

from sqlalchemy import text

from test_forms_api import api_environment, call, clients, create, private_postgres, react_test_url
from test_react_api_postgres import run_browser_workflow


def test_guest_private_tab_edit_and_revocation(clients, api_environment, monkeypatch):
    owner, admin = clients("member"), clients("admin")
    call(admin, "external", enabled=True)
    question = dict(id="visit", type="text", text="What did you notice?", required=True)
    section = dict(id="arrival", title="Arrival", questions=[question])
    form = create(owner, dict(title="Walkthrough", category="Survey", sections=[section]))
    editable = call(owner, "link", form=form, audience="anyone", name=True, edit=True)
    stopped = call(owner, "link", form=form, audience="anyone", recipient="Paused invitation")
    monkeypatch.setenv("FORMS_EDITABLE_GUEST", editable["token"])
    monkeypatch.setenv("FORMS_PAUSED_GUEST", stopped["token"])
    run_browser_workflow(monkeypatch, "forms_guest.cjs")

    links = {link["id"]: link for link in call(owner, "open", form=form)["links"]}
    assert links[editable["id"]]["completed"] == 1
    assert links[stopped["id"]]["completed"] == 0 and not links[stopped["id"]]["active"]
    totals = call(owner, "results", form=form)["totals"]
    assert totals["submissions"] == 1 and totals["drafts"] == 1
    with api_environment.connect() as db:
        records = db.execute(
            text("""select link_id, status, superseded, data->'answers'->>'visit', identity->>'name'
                    from public.fa_responses where form_id=:form"""),
            dict(form=form),
        ).all()
        assert len(records) == 3
        assert set(records) == {
            (editable["id"], "draft", True, "Old private note", "First visitor"),
            (editable["id"], "submitted", False, "Updated observation", "Next visitor"),
            (stopped["id"], "draft", False, "Awaiting submission", None),
        }
        assert db.scalars(
            text("""select snapshot->'data'->'answers'->>'visit' from public.fa_edits e
                    join public.fa_responses r on r.id=e.response_id where r.form_id=:form"""),
            dict(form=form),
        ).all() == ["Initial observation"]
