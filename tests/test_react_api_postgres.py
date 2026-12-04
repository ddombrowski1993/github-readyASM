"""Run against a fresh, disposable PostgreSQL instance on a local Unix socket."""
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from src.auth import hash_password
from src.models import Base


@pytest.fixture
def api_environment(monkeypatch):
    raw_url = os.environ.get("FIELD_PLANNER_REACT_TEST_URL")
    if not raw_url:
        pytest.skip("Configure the isolated PostgreSQL API test database.")
    pytest.importorskip("httpx2")
    url = make_url(raw_url)
    assert not url.host and Path(url.query["host"]).name.startswith("field-planner-react-test.")
    engine = create_engine(url)
    with engine.begin() as connection:
        assert not inspect(connection).has_table("app_users", schema="public"), "Requires a fresh test database"
        connection.execute(text("""
            CREATE TABLE public.app_metadata (metadata_key text PRIMARY KEY, metadata_value text NOT NULL);
            INSERT INTO public.app_metadata VALUES ('database_instance_id', 'react-test');
            CREATE TABLE public.app_users (
                id integer PRIMARY KEY, username text, email text, first_name text, last_name text,
                account_slug text, account_role text, manager_user_id integer, active integer,
                password_hash text, last_login timestamptz
            );
        """))
        for index, name, role, manager, active in [
            (1, "admin", "Admin", None, 1), (2, "manager", "Manager", None, 1),
            (3, "member", "User", 2, 1), (4, "outside", "User", None, 1),
            (5, "disabled", "User", None, 0),
        ]:
            connection.execute(text("""
                INSERT INTO public.app_users VALUES (
                    :id, :name, :email, :name, 'Sample', :slug, :role, :manager, :active, :password, null
                )
            """), dict(id=index, name=name, email=f"{name}@example.test", slug=name, role=role,
                       manager=manager, active=active, password=hash_password("test-password")))
        migration = Path("database_migrations/react_api_sessions.sql").read_text()
        connection.exec_driver_sql(migration)
        for schema, label in [("fp_member", "Member store"), ("fp_outside", "Outside store")]:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            Base.metadata.create_all(connection)
            connection.execute(text("INSERT INTO stores (store_number, store_name, active, created_at, updated_at) VALUES ('101', :label, true, now(), now())"),
                               {"label": label})
    monkeypatch.setenv("FIELD_PLANNER_API_DATABASE_URL", raw_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")
    monkeypatch.setenv("FIELD_PLANNER_API_ORIGIN", "https://field-planner.example.test")
    try:
        yield engine
    finally:
        engine.dispose()


def test_real_login_dashboard_and_workspace_isolation(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.get("/api/session").status_code == 401
        assert client.get("/api/workspaces/3/dashboard").status_code == 401
        credentials = {"identifier": "member", "password": "test-password"}
        assert client.post("/api/login", json=credentials).status_code == 403
        assert client.post("/api/login", json={**credentials, "password": "wrong"}, headers=headers).status_code == 401
        assert client.post("/api/login", json={**credentials, "identifier": "disabled"}, headers=headers).status_code == 401
        response = client.post("/api/login", json=credentials, headers=headers)
        assert response.status_code == 200
        for flag in ["HttpOnly", "Secure", "SameSite=strict"]:
            assert flag in response.headers["set-cookie"]
        assert response.headers["cache-control"] == "no-store"
        session = client.get("/api/session")
        assert [row["id"] for row in session.json()["workspaces"]] == ["3"]
        assert "password" not in session.text.lower()
        dashboard = client.get("/api/workspaces/3/dashboard")
        assert dashboard.json()["active_stores"] == 1
        assert client.get("/api/workspaces/4/dashboard").status_code == 403
        member = client.get("/api/workspaces/3/directory/stores", params={"q": "member"}).json()
        assert [row["store_name"] for row in member["rows"]] == ["Member store"]
        assert client.get("/api/workspaces/3/directory/stores", params={"q": "outside"}).json()["total"] == 0
        assert client.get("/api/workspaces/4/directory/stores").status_code == 403
        assert client.post("/api/logout", headers={"Origin": "https://other.example.test"}).status_code == 403
        raw_session = client.cookies.get("fp_react_session")
        assert client.post("/api/logout", headers=headers).status_code == 200
        client.cookies.set("fp_react_session", raw_session)
        assert client.get("/api/session").status_code == 401
        client.cookies.clear()
        for username, allowed, denied in [("manager", "3", "4"), ("admin", "4", None)]:
            response = client.post("/api/login", headers=headers, json={**credentials, "identifier": username})
            assert response.status_code == 200
            assert client.get(f"/api/workspaces/{allowed}/dashboard").status_code == 200
            if denied:
                assert client.get(f"/api/workspaces/{denied}/directory/stores").status_code == 403
            assert client.post("/api/logout", headers=headers).status_code == 200
        assert client.post("/api/login", json=credentials, headers=headers).status_code == 200
        with api_environment.begin() as connection:
            connection.execute(text("update public.app_users set password_hash=:hash where id=3"),
                               {"hash": hash_password("changed-test-password")})
        assert client.get("/api/session").status_code == 401
