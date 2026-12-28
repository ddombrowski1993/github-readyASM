"""Upgrade an existing isolated workspace through the same command used for a release."""
import sys

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from deploy import database
from src.react_api import create_app
from test_asm_ownership import ORIGIN, login
from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_turnover_api import AREA, complete


def test_turnover_release(api_environment, monkeypatch, react_test_url, tmp_path):
    monkeypatch.setenv("DATABASE_URL", react_test_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")

    def run(*options):
        monkeypatch.setattr(sys, "argv", ["database.py", "--turnover", *options])
        return database.main()

    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        assert run() == 2
        before = client.get(AREA)
        assert before.status_code == 503 and "survey migration" in before.json()["error"]
        with monkeypatch.context() as patch:
            patch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "another-database")
            with pytest.raises(ValueError, match="identity mismatch"):
                run("--apply")
        with monkeypatch.context() as patch:
            folder = tmp_path / "database_migrations"
            folder.mkdir()
            name = "react_turnover_v1.sql"
            sql = (database.ROOT / "database_migrations" / name).read_text()
            (folder / name).write_text(sql.replace("turnover_recent", "wrong_index"))
            patch.setattr(database, "ROOT", tmp_path)
            with pytest.raises(ValueError, match="rolled back"):
                run("--apply")
        with api_environment.connect() as db:
            assert db.scalar(text("select to_regclass('public.react_turnover_templates')")) is None
            assert db.scalar(text("select to_regclass('fp_member.turnover_surveys')")) is None
        assert run("--apply") == 0 and run() == 0
        page = client.get(AREA)
        assert page.status_code == 200 and page.json()["total"] == 0
        saved = client.post(AREA, json=complete())
        assert saved.is_success
        with api_environment.begin() as db:
            db.execute(text("drop index fp_outside.turnover_completed"))
        assert run() == 2
        assert run("--apply") == 0 and run() == 0
        assert run("--apply") == 0
        assert client.get(AREA, params={"id": saved.json()["id"]}).json() == saved.json()
        with api_environment.connect() as db:
            assert db.scalar(text("select count(*) from fp_member.stores")) == 1
            assert db.scalar(text("select to_regclass('fp_member.gps_batches')")) is None
