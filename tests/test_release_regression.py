"""Reliability checks against the disposable PostgreSQL and production browser fixtures."""
import subprocess
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from test_personal_visits import personal
from src.personal_schema import ready


def test_visit_release_rejects_incomplete_defaults(personal):
    from deploy.database import visit_readiness

    with personal.begin() as db:
        assert visit_readiness(db)
        for table, column in (("personal_routes", "version"), ("personal_routes", "id"),
                              ("personal_routes", "updated_at"), ("personal_places", "id")):
            altered = db.begin_nested()
            db.exec_driver_sql(f"alter table fp_member.{table} alter column {column} drop default")
            with pytest.raises(IntegrityError), db.begin_nested():
                if table == "personal_routes":
                    db.exec_driver_sql("""insert into fp_member.personal_routes(owner_id,day,name,plan)
                                         values(3,current_date,'Example','{}')""")
                else:
                    db.exec_driver_sql("insert into fp_member.personal_places(owner_id,place) values(3,'{}')")
            assert not ready(db, "fp_member"), f"Preflight accepted missing {table}.{column} default"
            assert not visit_readiness(db)
            assert ready(db, "fp_outside")
            altered.rollback()
        assert visit_readiness(db)


def test_visit_backup_restores_rows_and_sequences(personal, private_postgres, react_test_url, tmp_path):
    if not private_postgres:
        pytest.skip("Requires the disposable local cluster for a separate restore.")
    import psycopg2

    name = "fixture_" + uuid4().hex
    socket = ["-h", private_postgres, "-p", "5432"]
    with personal.begin() as db:
        place = db.exec_driver_sql("""insert into fp_member.personal_places(owner_id,place)
            values (3,'{"label":"Example base"}') returning id""").scalar_one()
        records = db.exec_driver_sql("select id,store_id,status,comments from fp_member.site_visits order by id").all()
    backup = tmp_path / "restore.dump"
    subprocess.run(["pg_dump", "-Fc", "-f", backup, react_test_url.replace("+psycopg2", "")], check=True)
    subprocess.run(["createdb", *socket, name], check=True)
    try:
        subprocess.run(["pg_restore", *socket, "--exit-on-error", "--single-transaction", "-d", name, backup], check=True)
        conn = psycopg2.connect(host=private_postgres, port=5432, dbname=name)
        try:
            with conn.cursor() as cursor:
                cursor.execute("select id,store_id,status,comments from fp_member.site_visits order by id")
                assert cursor.fetchall() == records
                cursor.execute("select owner_id, place from fp_member.personal_places where id=%s", (place,))
                assert cursor.fetchone() == (3, {"label":"Example base"})
                cursor.execute("insert into fp_member.personal_places(owner_id,place) values (3,'{}') returning id")
                assert cursor.fetchone()[0] > place
        finally:
            conn.close()
    finally:
        subprocess.run(["dropdb", *socket, name], check=True)


def test_browser_calendar_and_interrupted_visits(personal, monkeypatch):
    run_browser_workflow(monkeypatch, "reliability.cjs")
    with personal.connect() as db:
        assert db.execute(text("""select v.comments, v.visit_date::text, c.owner_id
            from fp_member.personal_checkins c join fp_member.site_visits v on v.id=c.visit_id
            order by v.id""")).all() == [("Saved once", "2028-02-29", 3)]


def test_api_database_identity_and_health(api_environment, react_test_url, monkeypatch):
    from starlette.testclient import TestClient
    from src.build_info import build_identifier
    from src.react_api import create_app

    monkeypatch.setenv("DATABASE_URL", react_test_url)
    for variable, value, message in (
        ("FIELD_PLANNER_API_DATABASE_URL", "", "explicit API PostgreSQL"),
        ("FIELD_PLANNER_API_DATABASE_URL", "sqlite:///:memory:", "explicit API PostgreSQL"),
        ("FIELD_PLANNER_DATABASE_INSTANCE_ID", "other-instance", "identity mismatch"),
        ("FIELD_PLANNER_API_ORIGIN", "http://field-planner.example.test", "HTTPS"),
    ):
        with monkeypatch.context() as patch:
            patch.setenv(variable, value)
            with pytest.raises(RuntimeError, match=message), TestClient(create_app()):
                pytest.fail("Unsafe database or origin accepted")

    monkeypatch.setenv("RENDER_GIT_COMMIT", "ad014b55f119434a")
    build_identifier.cache_clear()
    try:
        app = create_app()
        with TestClient(app) as client:
            response = client.get("/api/health")
            assert response.json() == {"status": "ok"}
            assert response.headers["X-Field-Planner-Build"] == "ad014b55f119"
            # Drop an idle socket from this disposable pool and check the next request.
            with app.state.engine.connect() as conn:
                pid = conn.scalar(text("select pg_backend_pid()"))
            with api_environment.begin() as db:
                assert db.scalar(text("select pg_terminate_backend(:pid)"), {"pid": pid})
            assert client.get("/api/health").json() == {"status": "ok"}
        assert app.state.engine.pool.checkedout() == 0
    finally:
        build_identifier.cache_clear()
