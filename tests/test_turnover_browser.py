"""Synthetic mobile inspection through the production React build on loopback."""
from pathlib import Path
from sqlalchemy import text
from test_react_api_postgres import (
    api_environment, private_postgres, react_test_url, run_browser_workflow,
)


def test_turnover_browser(api_environment, monkeypatch):
    with api_environment.begin() as db:
        db.execute(text(Path("database_migrations/react_turnover_v1.sql").read_text()))
        db.execute(text("""
            update fp_member.stores set address='845 Lake Park Drive',city='Mentor',state='OH'
            where store_number='101'
        """))
    run_browser_workflow(monkeypatch, "turnover.cjs")
