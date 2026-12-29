"""Rehearse the Render startup migration on socket-only PostgreSQL."""
import sys

import pytest
from sqlalchemy import text

from deploy import database
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def test_forms_release(api_environment, monkeypatch, react_test_url, tmp_path):
    monkeypatch.setenv("DATABASE_URL", react_test_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")

    def run(*options):
        monkeypatch.setattr(sys, "argv", ["database.py", "--forms", *options])
        return database.main()

    assert run() == 2
    with monkeypatch.context() as patch:
        patch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "wrong")
        with pytest.raises(ValueError, match="identity mismatch"):
            run("--apply")
    with monkeypatch.context() as patch:
        directory = tmp_path / "database_migrations"
        directory.mkdir()
        (directory / "react_forms_v1.sql").write_text("select 1")
        patch.setattr(database, "ROOT", tmp_path)
        with pytest.raises(ValueError, match="approved release"):
            run("--apply")
    assert run("--apply") == run() == 0
    with api_environment.begin() as db:
        assert db.scalar(text("select external from public.fa_settings")) is False
        db.execute(text("drop index public.fa_queue"))
    assert run() == 2
    assert run("--apply") == run() == 0
    with monkeypatch.context() as patch:
        patch.setattr(database, "ROOT", tmp_path)
        assert run("--apply") == 0  # ready schema skips SQL on restart
