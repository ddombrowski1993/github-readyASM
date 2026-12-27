"""Personal routes use only the disposable PostgreSQL workspace fixture."""
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from starlette.testclient import TestClient

from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from src.react_api import create_app

ORIGIN = "https://field-planner.example.test"
BASE = "/api/workspaces/3/site-visits/"
HOME = dict(label="Home", address="Private Avenue", latitude=40, longitude=-82.4)
DAY = "2026-12-26"


@pytest.fixture
def personal(api_environment):
    with api_environment.begin() as conn:
        for _ in range(2):
            conn.execute(text(Path("database_migrations/react_personal_visits.sql").read_text()))
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update stores set address='12 Lake Road',city='Dover',state='OH',zip='44622';
            insert into stores (store_number,address,city,state,latitude,longitude,active,created_at,updated_at) values
            ('202','15 South St','Dover','OH',40.3,-82.4,true,now(),now()),
            ('303','15 South St','Newton','OH',40.6,-82.4,true,now(),now()),
            ('404','22 Hill Drive','Newton','OH',null,null,true,now(),now()),
            ('505','10 Valley Way','Newton','OH',40.2,-82.4,false,now(),now()),
            ('45574','11 Market Lane','Newton','OH',40.7,-82.4,true,now(),now());
            insert into site_visits(store_id,status,visit_date,scheduled_date,visit_type,comments,landscaping,created_at,updated_at)
            values (1,'In Progress','2026-01-01','2026-02-01','Equipment Audit','Original','Good',now(),now()),
                   (2,'Completed','2025-03-01','2025-03-01','Site Visit','Historical',null,now(),now());
        """)
    return api_environment


def login(client, user):
    assert client.post("/api/login", json=dict(identifier=user, password="test-password")).is_success


def test_personal_route(personal, monkeypatch):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")

        def save(action, data, code=200):
            r = client.post(BASE + action, json=data)
            assert r.status_code == code, r.text
            return r.json()

        def get(path):
            r = client.get(BASE + path)
            assert r.is_success, r.text
            return r.json()

        state = get("personal?day=" + DAY)
        a, b, c, missing, walkin = state["stores"]
        assert state["asm"] == "member Sample"
        assert missing["latitude"] is None and walkin["store_number"] == "45574"
        monkeypatch.setattr("src.geocoding.census_geocode_oneline", lambda value: HOME)
        assert save("locate", dict(address="Private Avenue")) == HOME
        place_id = save("place", HOME)["id"]
        route = dict(name="Private route", day=DAY, start=HOME, stops=[b, a, c], mode="recommended")
        for patch in [dict(stops=[a,a]), dict(start={**HOME, "latitude": 91}), dict(stops=[missing])]:
            save("route", {**route, **patch}, 400)
        save("route", {**route, "stops": [{**a, "store_id": 5}]}, 409)
        key = save("route", route)["id"]
        path = f"route?id={key}"
        saved = get(path)
        assert 82 < saved["miles"] < 84
        for mode, first in [("furthest", c), ("closest", a), ("custom", b)]:
            save("route", dict(route, id=key, version=saved["version"], mode=mode, end="last"))
            saved = get(path)
            assert saved["stops"][0]["store_id"] == first["store_id"]
            assert "return_miles" not in saved
        visit = dict(day=DAY, time="08:45", request_id=str(uuid4()), route_id=key, version=saved["version"])
        save("record", {**visit, **a, "index": 1, "visit_id": 1, "visit_version": state["appointments"][0]["updated_at"], "notes": "New"})
        save("record", {**visit, **a, "index": 1}, 409)
        save("route", dict(route, id=key, version=saved["version"]), 409)
        saved = get(path)
        meeting = dict(HOME, label="Warehouse", latitude=40.4)
        save("route", dict(route, id=key, version=saved["version"], stops=[meeting, b, dict(c, skipped=True)], end=meeting))
        saved = get(path)
        assert saved["stops"][0]["visit_id"] == 1
        index = next(i for i,s in enumerate(saved["stops"]) if "label" in s)
        save("record", dict(route_id=key, version=saved["version"], index=index))
        assert get(path)["stops"][1]["arrived"]
        assert get("history")["metrics"]["total"] == 1
        for clock in ("10:00", "10:40"):
            quick = dict(walkin, day=DAY, time=clock, request_id=str(uuid4()), notes="=1+2")
            save("record", quick)
            save("record", quick, 409)
        result = get("history?from=2026-12-01&to=2026-12-31")
        assert result["metrics"] == {"total": 3, "unique": 2, "missing": 3}
        recent, _, linked = result["rows"]
        assert recent["source"] == "Unplanned" and linked["source"] == "Planned"
        assert linked["comments"] == "Original\nNew"
        assert get("history?view=stores&city=Newton&store=45574")["rows"][0]["visits"] == 2
        assert len(get("history?view=missing&state=OH")["rows"]) == 3
        assert get("history?scope=workspace")["metrics"]["total"] == 4
        assert client.get(BASE + "history?format=pdf").content.startswith(b"%PDF")
        book = load_workbook(BytesIO(client.get(BASE + "history?format=xlsx&city=Newton").content))
        assert book.active.max_row == 3 and "'=1+2" in list(book.active.values)[1]
        correction = dict(visit_id=linked["id"], visit_version=linked["updated_at"], version=linked["version"], undo=True)
        assert client.get(BASE.replace("/3/", "/4/") + "personal?day=" + DAY).status_code == 403
        with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as other:
            login(other, "manager")
            other_state = other.get(BASE + "personal?day=" + DAY).json()
            assert other_state["routes"] == other_state["places"] == other_state["today"] == []
            assert other.get(BASE + path).status_code == 409
            assert "Private" not in other.get(BASE + "history?scope=workspace").text
            assert other.post(BASE + "correct", json=correction).status_code == 409
            assert other.post(BASE + "route", json=dict(route, id=key, version=linked["version"])).status_code == 409
            other.post(BASE + "place", json={"remove": place_id})
        assert get("personal?day=" + DAY)["places"][0]["place"] == HOME
        save("correct", correction)
        save("correct", dict(visit_id=recent["id"], visit_version=recent["updated_at"], day=DAY, time="11:00", notes="Fixed"))
        fixed = get("history")["rows"][0]
        assert fixed["local_time"] == "11:00:00"
        time_only = dict(visit_id=fixed["id"], visit_version=fixed["updated_at"], day=DAY, time="11:05", notes="Fixed")
        save("correct", time_only)
        save("correct", dict(time_only, time="11:10"), 409)
        assert get("history")["rows"][0]["local_time"] == "11:05:00"
        assert get(path)["stops"][0]["arrived"]
        assert get("personal?day=" + DAY)["routes"][0]["visited"] == 0
        with personal.connect() as conn:
            assert conn.exec_driver_sql("select status,comments,landscaping from fp_member.site_visits where id=1").one() == ("In Progress","Original","Good")
            assert conn.exec_driver_sql("select count(*) from fp_outside.site_visits").scalar() == 0
            assert conn.exec_driver_sql("select status,employee_id from fp_member.schedule_items").one() == ("Scheduled",1)
            assert conn.exec_driver_sql("select count(*) from fp_member.stores").scalar() == 6


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_personal_visits_browser(personal, monkeypatch):
    run_browser_workflow(monkeypatch, "personal_visits.cjs")


def test_existing_workspace_release(api_environment, monkeypatch, react_test_url, tmp_path):
    import subprocess
    import sys
    from deploy import database

    monkeypatch.setenv("DATABASE_URL", react_test_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")

    def preflight(*args):
        monkeypatch.setattr(sys, "argv", ["database.py", "--personal-visits", *args])
        return database.main()

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set latitude=40.1, longitude=-82;
            insert into fp_member.site_visits(store_id,status,visit_date,scheduled_date,visit_type,comments,created_at,updated_at)
            values (1,'Planned','2026-01-01','2026-02-01','Equipment Audit','Keep this',now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        assert client.get("/api/health").headers["X-Field-Planner-Build"]
        path = BASE + "personal?day=" + DAY
        assert client.get(path).status_code == 409 and "workspace upgrade" in client.get(path).text
        annual = client.get(BASE + "plan")
        assert annual.is_success
        assert preflight() == 2
        # Use the same socket-only fixture and check that the archive includes legacy data.
        backup = tmp_path / "fixture.dump"
        subprocess.run(["pg_dump", "-Fc", "-f", backup, react_test_url.replace("+psycopg2", "")], check=True)
        listing = subprocess.check_output(["pg_restore", "-l", backup], text=True)
        assert "TABLE DATA fp_member site_visits" in listing
        with monkeypatch.context() as patch:
            folder = tmp_path / "database_migrations"
            folder.mkdir()
            file = "react_personal_visits.sql"
            sql = (database.ROOT / "database_migrations" / file).read_text()
            (folder / file).write_text(sql.replace("request_id uuid", "request_id text"))
            patch.setattr(database, "ROOT", tmp_path)
            with pytest.raises(ValueError, match="rolled back"):
                preflight("--apply")
        with api_environment.connect() as conn:
            assert not conn.scalar(text("select to_regclass('fp_member.personal_routes')"))
        assert preflight("--apply") == preflight() == 0
        state = client.get(path).json()
        assert state["appointments"][0]["visit_type"] == "Equipment Audit"
        store = state["stores"][0]
        route = dict(day=DAY, start=HOME, stops=[store], mode="recommended")
        key = client.post(BASE + "route", json=route).json()["id"]
        assert preflight("--apply") == 0
        assert client.get(path).json()["routes"][0]["id"] == key
        assert client.get(BASE + "plan").json() == annual.json()
        with api_environment.begin() as conn:
            assert conn.scalar(text("select comments from fp_member.site_visits")) == "Keep this"
            conn.exec_driver_sql("alter table fp_member.personal_places rename column place to broken")
        assert client.get(path).status_code == 409
        assert preflight() == 2
