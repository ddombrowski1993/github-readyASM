"""Exercise the opt-in deployment path against isolated workspace schemas."""

import sys

import pytest
from sqlalchemy import text

from deploy import database, windows_database
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def test_gps_preflight_and_apply(api_environment, monkeypatch, react_test_url, tmp_path):
    monkeypatch.setenv("DATABASE_URL", react_test_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["database.py", *args])
        return database.main()

    def tables():
        with api_environment.connect() as conn:
            return conn.scalar(text("""
                select count(*) from pg_tables where schemaname in ('fp_member','fp_outside')
                and tablename like 'gps_%'
            """))

    assert run() == 0
    assert run("--gps") == 2 and tables() == 0
    with monkeypatch.context() as patch:
        patch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "different-instance")
        with pytest.raises(ValueError, match="identity mismatch"):
            run("--gps", "--apply")
    with monkeypatch.context() as patch:
        # A transaction with a missing support index must roll back all tables.
        folder = tmp_path / "database_migrations"
        folder.mkdir()
        sql = (database.ROOT / "database_migrations" / "gps.sql").read_text()
        (folder / "gps.sql").write_text(sql.replace("gps_event_lineage", "other_index"))
        patch.setattr(database, "ROOT", tmp_path)
        with pytest.raises(ValueError, match="rolled back"):
            run("--gps", "--apply")
    assert tables() == 0
    assert run("--gps", "--apply") == 0 and tables() == 10
    assert run("--gps") == 0
    assert run("--gps", "--apply") == 0 and tables() == 10
    assert run() == 0
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.stores")) == 1
        assert conn.scalar(text("select count(*) from fp_member.gps_batches")) == 0


@pytest.mark.parametrize("flags", [
    [], ["--gps"], ["--gps", "--apply"], ["--turnover"], ["--turnover", "--apply"],
    ["--personal-visits"], ["--personal-visits", "--apply"],
])
def test_windows_forwards_only_selected_scope(monkeypatch, flags):
    from sqlalchemy.engine import URL
    from types import SimpleNamespace

    calls = []
    monkeypatch.setattr(sys, "argv", ["windows_database.py", *flags])
    local = URL.create("postgresql", username="fixture", host="localhost", database="fixture")
    monkeypatch.setattr(windows_database, "read_render_url", lambda: str(local))

    def command(args, **kwargs):
        calls.append(args[2:])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(windows_database.subprocess, "run", command)
    assert windows_database.main() == 0
    assert calls == [flags]
