"""Refresh a recurring plan through the built UI and reconcile its underlying responsibilities."""

from datetime import date, timedelta

from sqlalchemy import text

from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create
from test_react_api_postgres import run_browser_workflow


def test_refresh_membership_browser(clients, api_environment, monkeypatch):
    owner, admin = clients("member"), clients("admin")
    call(
        admin,
        "member",
        login="former-inspector",
        password="local-fixture-only",
        name="Alex Sample",
        area=3,
        employee=1,
    )
    form = create(owner)
    monkeypatch.setenv("FORMS_START", (date.today() + timedelta(days=9)).isoformat())
    run_browser_workflow(monkeypatch, "forms_refresh.cjs")

    assert call(owner, "open", form=form)["version"] == 2
    with api_environment.connect() as db:
        current = db.execute(
            text("""select period, respondent, version from public.fa_assignments
                    where form_id=:f order by period"""),
            dict(f=form),
        ).all()
        retired = db.execute(
            text("""select snapshot->>'period', snapshot->>'respondent', (snapshot->>'version')::int
                    from public.fa_membership_history where snapshot->>'form_id'=:f order by 1"""),
            dict(f=form),
        ).all()
    assert len(current) == len(retired) == 2
    assert current[0].period != current[1].period
    assert [(person, version) for _, person, version in current] == [("Casey Sample", 1)] * 2
    assert retired == [(period, "Alex Sample", 1) for period, _, _ in current]
