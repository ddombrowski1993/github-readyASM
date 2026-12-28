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


def test_annual_plan_attempts_are_scoped_and_retry_safe(personal):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    url = BASE + "plan"
    plan = dict(start="2028-02-29", workdays=["Tuesday"], days=1, visits_per_day=2,
                request_id=str(uuid4()))
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as first, \
            TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as other:
        login(first, "member")
        login(other, "member")
        barrier = Barrier(2)

        def submit(client):
            barrier.wait(timeout=15)
            return client.post(url, json=plan)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, [first, other]))
        assert all(r.status_code in (200, 409) for r in results)
        assert sum(r.json() == {"count": 2} for r in results) == 1
        assert first.post(url, json=plan).json() == {"count": 2, "replayed": True}
        assert first.post(url, json=dict(plan, days=2)).status_code == 409
        assert first.post(url, json=dict(plan, request_id="invalid")).status_code == 400
        with personal.connect() as db:
            assert db.scalar(text("select count(*) from fp_member.site_visits where status='Planned'")) == 2
        assert first.post(url, json=dict(plan, request_id=str(uuid4()))).json() == {"count": 2}
        login(other, "admin")
        assert other.post(url, json=plan).json() == {"count": 2}
        # Complete the second fixture's write path before testing a cross-workspace UUID.
        with personal.begin() as db:
            db.execute(text("""create table fp_outside.undo_snapshots (
                id serial primary key, action_label varchar(255), table_names text, snapshot_json text, created_at timestamp
            )"""))
        assert other.post(url.replace("/3/", "/4/"), json=plan).json() == {"count": 1}
        with personal.connect() as db:
            assert db.scalar(text("select count(*) from fp_member.site_visits where status='Planned'")) == 6
            assert db.scalar(text("select count(*) from fp_member.audit_log where action_type like 'visit plan receipt %'")) == 3


def test_annual_coverage_follows_active_stores_without_erasing_history(personal, monkeypatch):
    from datetime import date

    class LeapDay(date):
        @classmethod
        def today(cls):
            return date(2028, 2, 29)

    monkeypatch.setattr("src.react_api.date", LeapDay)
    with personal.begin() as db:
        db.exec_driver_sql("""
            insert into fp_member.site_visits
                (store_id,status,visit_date,scheduled_date,visit_type,created_at,updated_at)
            values (5,'Completed','2028-02-29','2028-02-29','Site Visit',now(),now()),
                   (5,'Planned',null,'2028-03-01','Site Visit',now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        for active in (False, True):
            with personal.begin() as db:
                db.execute(text("update fp_member.stores set active=:active where id=5"), {"active":active})
            metrics = client.get(BASE + "year").json()["metrics"]
            assert metrics["remaining"] == client.get(BASE + "plan").json()["total"] == 5
            assert metrics["visited"] == metrics["planned_future"] == int(active)
            assert metrics["active_stores"] == 5 + int(active)
            archive = client.get(BASE + "history", params={"scope":"workspace", "store":"505",
                                                          "from":LeapDay.today(), "to":LeapDay.today()})
            assert archive.json()["metrics"]["total"] == 1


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
        monkeypatch.setattr("src.geocoding.census_geocode_oneline", lambda value, require_unique: HOME)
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


def test_personal_workbook_and_exports(personal):
    from openpyxl import Workbook
    from pypdf import PdfReader

    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        headers = {"Content-Type": "application/octet-stream"}

        def upload(name, data, code=200):
            res = client.post(BASE + "workbook?name=" + name, headers=headers, content=data)
            assert res.status_code == code, res.text
            return res.json()

        path = BASE + "personal?day=" + DAY
        state = client.get(path).json()
        book = Workbook()
        book.active.title = "Numbers"
        book.active.append(["Store #"])
        book.active.append(["00101"])
        book.active.append([303])
        addresses = book.create_sheet("Addresses")
        addresses.append(["Full Address"])
        addresses.append(["12 Lake Road, Dover, OH 44622"])
        both = book.create_sheet("Both")
        both.append(["Store Number", "Street Address", "City", "State", "ZIP Code"])
        both.append([101, "12 Lake Road", "Dover", "OH", 44622])
        both.append([202, "12 Lake Road", "Dover", "OH", 44622])
        stream = BytesIO()
        book.save(stream)
        raw = stream.getvalue()
        assert [r["store_number"] for r in upload("list.xlsx", raw)["rows"]] == ["00101", "303"]
        assert upload("list.xlsx&sheet=Addresses", raw)["rows"][0]["address"].startswith("12 Lake")
        assert upload("list.xlsx&sheet=Both", raw)["rows"][1] == dict(
            row=3, store_number="202", address="12 Lake Road", city="Dover", state="OH", zip="44622")
        assert upload("list.csv", b"Store Number\n101\n303")["rows"][1]["store_number"] == "303"
        assert upload("list.csv", b'Address\n"12 Lake Road, Dover, OH"')["rows"][0]["address"].endswith("OH")
        assert upload("list.csv", b"101\n303")["rows"][0]["input"] == "101"
        upload("list.xlsx", b"bad", 400)
        upload("list.csv", b"Store,Store Number\n101,303", 400)
        assert client.get(path).json() == state

        a, b, c, _, extra = state["stores"]
        end = dict(HOME, label="Hotel", address="86 Valley Drive", latitude=40.9)
        plan = dict(day=DAY, name="=Untrusted", start=HOME, end=end, mode="outward", stops=[c, a, b, dict(extra, skipped=True)])
        key = client.post(BASE + "route", json=plan).json()["id"]
        url = BASE + f"route?id={key}"
        route = client.get(url).json()
        assert [s["store_number"] for s in route["stops"]] == ["101", "202", "303", "45574"]
        assert route["return_miles"] > 0
        visit = dict(day=DAY, time="09:45", request_id=str(uuid4()), route_id=key, version=route["version"])
        assert client.post(BASE + "record", json=dict(visit, **a, index=0)).is_success
        assert client.get(url + "&version=1&format=pdf").status_code == 409
        route = client.get(url).json()
        export = url + "&version=" + str(route["version"]) + "&format="
        rows = list(load_workbook(BytesIO(client.get(export + "xlsx").content)).active.values)
        assert [r[0] for r in rows[1:]] == ["Start", 1, 2, 3, "End", None, "Total"]
        assert [r[1] for r in rows[2:5]] == ["101", "202", "303"]
        assert rows[1][3] == HOME["address"] and rows[5][3] == end["address"]
        assert rows[2][3:7] == ("12 Lake Road, Dover, OH 44622", "Dover", "OH", "44622")
        assert rows[2][11] == "Visited" and rows[6][11] == "Skipped"
        assert rows[-1][2] == "'=Untrusted"
        for i, stop in enumerate(route["stops"][:3], 2):
            assert rows[i][9:11] == (stop["miles"], stop["minutes"])
        assert rows[-1][9:11] == (route["miles"], route["minutes"])
        pdf = PdfReader(BytesIO(client.get(export + "pdf").content))
        body = " ".join(page.extract_text() for page in pdf.pages)
        for value in ["Private Avenue", "86 Valley Drive", "Visited", "Skipped", "12 Lake Road", "NORTH",
                      str(route["miles"]) + " mi", str(route["minutes"]) + " min"]:
            assert value in body
        assert body.index("Store 101") < body.index("Store 202") < body.index("Store 303")
        assert client.post(BASE.replace("/3/", "/4/") + "workbook?name=list.xlsx", content=raw, headers=headers).status_code == 403
        assert client.get(export.replace("/3/", "/4/") + "pdf").status_code == 403
        assert client.post("/api/logout").is_success
        assert client.get(url).status_code == 401
        login(client, "member")
        assert client.get(url).json() == route
        assert client.get(path).json()["today"][0]["route_id"] == key
        assert client.get(BASE + "personal?day=2026-12-27").json()["today"] == []
        assert client.get(BASE + "history").json()["metrics"]["total"] == 1


def test_location_checks_and_feature_gate(personal, monkeypatch):
    import json

    # Exercise the actual Census parser without transmitting a personal address.
    matches = [{"matchedAddress": "12 Sample Road, Dover, OH", "coordinates": {"x": -82.4, "y": 40.1}}]
    calls = []

    def lookup(request, timeout):
        calls.append(request.full_url)
        return BytesIO(json.dumps({"result": {"addressMatches": matches}}).encode())

    monkeypatch.setattr("src.geocoding.urlopen", lookup)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        payload = dict(address="12 Sample Road, Dover, OH")
        result = client.post(BASE + "locate", json=payload).json()
        assert result["latitude"] == 40.1 and result["longitude"] == -82.4
        assert result["display_name"] == payload["address"]
        matches.append({"matchedAddress": "Another Road", "coordinates": {"x": -83, "y": 42}})
        assert client.post(BASE + "locate", json=payload).status_code == 400
        matches.clear()
        assert client.post(BASE + "locate", json=payload).status_code == 400
        assert client.post(BASE.replace("/3/", "/4/") + "locate", json=payload).status_code == 403
        with personal.begin() as conn:
            conn.exec_driver_sql("""update public.app_metadata set metadata_value='{"Site Visits":false}'
                                    where metadata_key='hybrid.modules'""")
        for action in ("personal?day=" + DAY, "history", "route?id=1"):
            assert client.get(BASE + action).status_code == 403
        for action in ("locate", "workbook", "route", "rethink", "place", "record", "correct"):
            assert client.post(BASE + action, json=payload).status_code == 403
        assert len(calls) == 3


def test_rethink_preview_accept_restore_and_resume(personal):
    from pypdf import PdfReader

    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")

        def post(action, payload, status=200):
            response = client.post(BASE + action, json=payload)
            assert response.status_code == status, response.text
            return response.json()

        state = BASE + "personal?day=" + DAY
        a, b, c, _, d = client.get(state).json()["stores"]
        hotel = dict(HOME, label="Finish", latitude=40.85)
        plan = dict(day=DAY, start=HOME, end=hotel, mode="custom",
                    stops=[a, d, dict(c, locked=True), b, dict(hotel, latitude=40.92, skipped=True)])
        preview = post("route", dict(plan, preview=True))
        proposed = post("rethink", {"draft": preview["route"]})
        assert proposed["improved"] and proposed["percent"] > 0
        assert client.get(state).json()["routes"] == []
        post("route", dict(plan, signature="old"), 409)
        key = post("route", dict(plan, signature=preview["signature"]))["id"]
        url = BASE + "route?id=" + str(key)

        def read():
            return client.get(url).json()

        saved = read()
        post("record", dict(day=DAY, time="08:35", notes="Original notes", request_id=str(uuid4()),
                            route_id=key, version=saved["version"], index=0, **a))
        original = read()
        request = dict(id=key, version=original["version"], origin=dict(HOME, label="Restart", latitude=40.15))
        proposal = post("rethink", request)
        assert read() == original and proposal["improved"] and proposal["exact"]
        assert proposal["proposed"][0] < proposal["current"][0]
        assert client.post(BASE.replace("/3/", "/4/") + "rethink", json=request).status_code == 403
        with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as other:
            login(other, "manager")
            assert other.post(BASE + "rethink", json=request).status_code == 409
        post("rethink", dict(request, action="accept", signature="stale"), 409)
        post("rethink", dict(request, action="accept", signature=proposal["signature"]))
        post("rethink", request, 409)
        updated = read()
        assert updated == dict(proposal["route"], version=updated["version"])
        assert updated["stops"][0] == original["stops"][0]
        assert updated["stops"][2]["locked"] and updated["stops"][2]["store_number"] == "303"
        assert updated["stops"][-1]["skipped"] and updated["end"] == hotel
        assert updated["restarts"][0]["after"] == 1
        assert client.get(state).json()["today"][0]["comments"] == "Original notes"
        assert not post("rethink", dict(id=key, version=updated["version"]))["improved"]
        download = url + "&version=" + str(updated["version"]) + "&format="
        rows = list(load_workbook(BytesIO(client.get(download + "xlsx").content)).active.values)
        assert [r[0] for r in rows[1:]] == ["Start", 1, "R", 2, 3, 4, "End", None, "Total"]
        assert rows[-1][9:11] == (updated["miles"], updated["minutes"])
        pdf = PdfReader(BytesIO(client.get(download + "pdf").content))
        body = " ".join(page.extract_text() for page in pdf.pages)
        assert "Restart" in body and str(updated["miles"]) + " mi" in body
        for n, i in enumerate((2, 4, 5, 6)):
            assert rows[i][1] == updated["stops"][n]["store_number"]
        assert body.index("Store 101") < body.index("Restart") < body.index("Store 202") < body.index("Store 303") < body.index("Store 45574")
        post("rethink", dict(id=key, version=updated["version"], action="restore"))
        restored = read()
        assert restored == dict(original, version=restored["version"])
        assert len(client.get(BASE + "history").json()["rows"]) == 1
        draft = proposed["route"]
        new_id = post("route", dict(draft, as_shown=True, signature=proposed["route_signature"]))["id"]
        assert client.get(BASE + f"route?id={new_id}").json()["stops"] == draft["stops"]


def test_private_road_estimates_survive_reload_and_export(personal, monkeypatch):
    from src.personal_routing import coords
    from pypdf import PdfReader

    calls = []

    def table(points):
        keys = list(dict.fromkeys(map(coords, points)))
        calls.append(keys)
        assert len(keys) == 3
        # Order in the table is home, A, B. Visiting B first has a shorter road trip.
        return dict(points=keys, distances=[[0, 6000, 1000], [1000, 0, 5000], [5000, 1000, 0]],
                    durations=[[0, 600, 120], [60, 0, 480], [480, 60, 0]])

    monkeypatch.setattr("src.react_personal_visits.road_table", table)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        a, b = client.get(BASE + "personal?day=" + DAY).json()["stores"][:2]
        plan = dict(day=DAY, start=HOME, stops=[a, b], mode="custom", speed=5, preview=True)
        view = client.post(BASE + "route", json=plan).json()["route"]
        assert not view["road"] and not calls
        key = client.post(BASE + "route", json=dict(plan, road=True, preview=False)).json()["id"]
        url = BASE + "route?id=" + str(key)
        route = client.get(url).json()
        assert route["road"] and "roads" not in route and route["minutes"] == 26
        ref = dict(id=key, version=route["version"])
        proposal = client.post(BASE + "rethink", json=ref).json()
        assert proposal["proposed"] == [1.9, 4] and proposal["current"] == [9.9, 26]
        assert client.post(BASE + "rethink", json=dict(ref, action="accept", signature=proposal["signature"])).is_success
        assert client.post("/api/logout").is_success
        login(client, "member")
        route = client.get(url).json()
        assert route["minutes"] == 4 and route["return_minutes"] == 1
        assert [s["store_number"] for s in route["stops"]] == ["202", "101"]
        download = url + "&version=" + str(route["version"]) + "&format="
        rows = list(load_workbook(BytesIO(client.get(download + "xlsx").content)).active.values)
        assert rows[-1][9:11] == (1.9, 4) and "OSRM" in rows[-1][11]
        pdf = PdfReader(BytesIO(client.get(download + "pdf").content))
        assert "OSRM" in pdf.pages[0].extract_text()
        assert len(calls) == 1


def test_daily_brief_is_private(personal):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        store = client.get(BASE + "personal?day=" + DAY).json()["stores"][0]
        route = dict(name="Private trip", day=DAY, start=HOME, stops=[store], mode="recommended")
        assert client.post(BASE + "route", json=route).is_success
        response = client.get(BASE + "brief?day=" + DAY)
        assert response.json()["next"]["stop"]["store_number"] == "101"
        assert HOME["address"] not in response.text
        assert client.get(BASE+"brief?day=2026-12-27").json()["recent"]["day"] == DAY
        assert not client.get(BASE+"brief?day=2027-02-01").json()["recent"]
        assert not client.get(BASE + "brief?day=2025-12-01").json()["next"]
        login(client, "manager")
        assert not client.get(BASE + "brief?day=" + DAY).json()["next"]


def test_daily_browser(personal, monkeypatch):
    run_browser_workflow(monkeypatch, "daily.cjs")


def test_daily_before_upgrade(api_environment):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        assert client.get(BASE + "brief?day=" + DAY).json() == {"available": False}
        assert client.get(BASE + "personal?day=" + DAY).status_code == 409


def test_directory_context_and_coverage(personal):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        root = "/api/workspaces/3/"
        with personal.begin() as conn:
            conn.exec_driver_sql("""
                set local search_path=fp_member;
                update employees set team_id=1 where id=1;
                insert into schedule_items(schedule_id, schedule_date, store_id, employee_id, team_id,
                    work_type,status,pmt_schedule_run_id,rain_delay,created_at,updated_at)
                values(1,'2027-01-10',1,1,null,'PMT','Scheduled',2,false,now(),now()),
                      (1,'2027-01-10',1,1,null,'PMT','Completed',1,false,now(),now()),
                      (1,'2027-01-10',1,null,1,'Brand Enhancement','Scheduled',null,false,now(),now())
            """)
        store = client.get(root+"stores/1?summary=1").json()
        assert store["equipment"]["orders"] == 1
        assert store["mine"] is None
        employee = client.get(root+"employee-profile/1?summary=1").json()
        assert employee["assignments"] == 1 and not employee["off"]
        path = "attendance/impact?start=2027-01-10&end=2027-01-10&employee=1"
        rows = client.get(root+path).json()["rows"]
        assert sorted((r["work_type"],r["stops"],r["shared"]) for r in rows) == [
            ("Brand Enhancement", 1, True), ("PMT", 1, False)]
        assert client.get("/api/workspaces/4/"+path).status_code == 403
        with personal.begin() as conn:
            conn.exec_driver_sql("""update public.app_metadata set metadata_value=
                '{"Site Visits":false,"equipment":false,"View Schedule":false}' where metadata_key='hybrid.modules'""")
        assert client.get(root+path).status_code == 403
        choices = client.get(root+"site-visits/finder")
        assert choices.status_code == 403
        assert {"mine","last_visit","equipment","followups","schedule"}.isdisjoint(
            client.get(root+"stores/1?summary=1").json())


def test_field_mode_browser(personal, monkeypatch):
    run_browser_workflow(monkeypatch, "field_mode.cjs")
