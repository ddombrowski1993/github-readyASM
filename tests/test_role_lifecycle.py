"""Ordinary account lifecycle checks against an opt-in, throwaway PostgreSQL fixture."""
from contextlib import ExitStack
import os
import secrets
import socket

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from test_react_api_postgres import api_environment, private_postgres, react_test_url

ORIGIN = "https://field-planner.example.test"


@pytest.fixture(autouse=True)
def require_local_lab():
    if os.environ.get("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Only for a disposable PostgreSQL cluster")


@pytest.fixture
def login(api_environment, private_postgres, monkeypatch):
    from src.auth import hash_password
    assert private_postgres
    from src.react_api import create_app

    connect = socket.socket.connect

    def only_unix(sock, dest):
        if sock.family != socket.AF_UNIX:
            raise RuntimeError("Only local sockets are available")
        return connect(sock, dest)

    monkeypatch.setattr(socket.socket, "connect", only_unix)
    # New synthetic login material per test. Never print or persist it in reports.
    credential = secrets.token_urlsafe(24)
    with api_environment.begin() as conn:
        assert conn.exec_driver_sql("show listen_addresses").scalar_one() == ""
        assert conn.exec_driver_sql("show unix_socket_directories").scalar_one() == private_postgres
        assert conn.exec_driver_sql("select current_database()").scalar_one().startswith("fixture_")
        conn.exec_driver_sql("alter table public.app_users add column if not exists updated_at timestamp")
        conn.execute(text("update public.app_users set password_hash=:value where active=1"),
                     {"value": hash_password(credential)})
    app = create_app()
    with ExitStack() as stack:
        def sign_in(name):
            client = stack.enter_context(TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}))
            response = client.post("/api/login", json=dict(identifier=name, password=credential))
            assert response.status_code == 200
            return client
        yield sign_in


def success(response):
    assert response.status_code == 200
    return response.json()


def tree(client):
    session = success(client.get("/api/session"))
    return session["user"]["role"], {int(row["id"]) for row in session["workspaces"]}


def store(client, account_id):
    register = success(client.get(f"/api/workspaces/{account_id}/directory/stores"))
    assert register["total"] == 1
    row, = register["rows"]
    assert row["store_number"] == "101"
    return row


def account(admin, identifier, **params):
    success(admin.post(f"/api/admin/accounts/{identifier}", json=params))


def personal(client, module, enabled):
    current = success(client.get("/api/my-modules"))
    return success(client.post("/api/my-modules", json=dict(module=module, enabled=enabled, previous=current["hidden"])))


def organization(admin, module, enabled):
    current = success(admin.get("/api/modules"))
    success(admin.post("/api/modules", json=dict(module=module, enabled=enabled, previous=current["choices"])))


def test_promotion_temporary_coverage_return_and_edit(login):
    """P1. All reads and edits use only the current actor's assigned workspaces."""
    admin, lead, area, peer = map(login, ("admin", "manager", "member", "outside"))
    assert tree(area) == ("User", {3})
    assert tree(lead) == ("Manager", {2, 3})
    assert tree(peer) == ("User", {4})
    account(admin, 3, action="access", role="Manager", manager_id=2)
    account(admin, 4, action="assign_manager", manager_id=3)
    assert tree(area) == ("Manager", {3, 4})
    assert tree(lead) == ("Manager", {2, 3, 4})
    national = success(lead.get("/api/managed-dashboard"))
    assert {int(s["id"]) for s in national["rows"]} == {3, 4} and not national["unavailable"]
    assert national["totals"]["Active Stores"] == 2 and national["distinct"]["stores"] == 1
    for view in (lead.get("/api/managed-dashboard?manager=3"), area.get("/api/managed-dashboard")):
        assert [int(s["id"]) for s in success(view)["rows"]] == [4]
    assert "Manager tools" in success(area.get("/api/my-modules"))["catalog"]["Administration"]
    assert store(area, 3)["store_name"] == "Member store"
    target = store(area, 4)
    assert target["store_name"] == "Outside store"
    response = area.patch(f"/api/workspaces/4/directory/stores/{target['id']}",
                          json=dict(version=target["updated_at"], changes={"store_name": "Fictional Ridge"}))
    assert response.status_code == 200
    assert store(peer, 4)["store_name"] == store(lead, 4)["store_name"] == "Fictional Ridge"
    assert store(area, 3)["store_name"] == "Member store"
    account(admin, 4, action="remove_manager", expected_manager=3)
    assert tree(area) == ("Manager", {3})
    assert success(area.get("/api/managed-dashboard"))["rows"] == []
    account(admin, 4, action="assign_manager", manager_id=2)
    account(admin, 3, action="access", role="User", manager_id=2)
    assert tree(area) == ("User", {3})
    assert "Manager tools" not in success(area.get("/api/my-modules"))["catalog"]["Administration"]
    assert tree(lead) == ("Manager", {2, 3, 4})
    assert store(lead, 4)["store_name"] == "Fictional Ridge"
    assert store(area, 3)["store_name"] == "Member store"


def test_account_disable_return_and_preferences(login):
    """P2. Disable two signed-in clients, then resume work with a fresh sign-in."""
    admin, first, second = map(login, ("admin", "member", "member"))
    assert personal(first, "Weather", False)["hidden"] == ["Weather"]
    assert success(second.get("/api/session"))["modules"]["Weather"] is False
    account(admin, 3, action="status", active=False, confirmation="DISABLE")
    assert all(client.get("/api/session").status_code == 401 for client in (first, second))
    account(admin, 3, action="status", active=True)
    assert all(client.get("/api/session").status_code == 401 for client in (first, second))
    returned = login("member")
    assert tree(returned) == ("User", {3})
    assert success(returned.get("/api/my-modules"))["hidden"] == ["Weather"]
    assert store(returned, 3)["store_name"] == "Member store"
    assert personal(returned, "Weather", True)["hidden"] == []


def test_module_inheritance_across_workspaces(login):
    """P3. A manager's own choices follow the actor and respect administrator changes."""
    admin, lead, owner = map(login, ("admin", "manager", "member"))
    account(admin, 4, action="assign_manager", manager_id=2)
    assert tree(lead) == ("Manager", {2, 3, 4})
    parent, child = "Areas & Maps", "Territory scenarios"
    assert personal(lead, child, False)["choices"][child] is False
    assert success(owner.get("/api/my-modules"))["choices"][child] is True
    organization(admin, parent, False)
    for client in (lead, owner):
        choices = success(client.get("/api/session"))["modules"]
        assert not choices[parent] and not choices[child]
        assert store(client, 3)["store_name"] == "Member store"
    assert store(lead, 4)["store_name"] == "Outside store"
    organization(admin, parent, True)
    assert success(owner.get("/api/session"))["modules"][child] is True
    assert success(lead.get("/api/session"))["modules"][child] is False
    assert personal(lead, child, True)["choices"][child] is True
    account(admin, 4, action="remove_manager", expected_manager=2)
    assert tree(lead) == ("Manager", {2, 3})


def test_acting_administrator_handover_and_audit(login, api_environment):
    """P4. Temporary admins perform real changes, recorded in their own workspace."""
    admin, acting, recipient = map(login, ("admin", "outside", "member"))
    controls = "/api/modules"
    assert acting.get(controls).status_code == 403
    account(admin, 4, action="access", role="Admin")
    assert tree(acting)[0] == "Admin"
    assert acting.get(controls).status_code == 200
    account(acting, 3, action="access", role="Manager", manager_id=2)
    assert tree(recipient) == ("Manager", {3})
    account(acting, 3, action="access", role="User", manager_id=2)
    account(admin, 4, action="access", role="User")
    assert tree(acting) == ("User", {4})
    assert acting.get(controls).status_code == 403
    assert tree(recipient) == ("User", {3})
    assert store(recipient, 3)["store_name"] == "Member store"
    with api_environment.connect() as db:
        entries = db.exec_driver_sql("""
            select action_type, record_id from fp_outside.audit_log
            where table_name='app_users' order by id
        """).all()
        assert entries == [("account role updated", 3)] * 2
        assert db.exec_driver_sql("""
            select count(*) from fp_member.audit_log where table_name='app_users'
        """).scalar_one() == 0
