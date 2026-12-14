"""Run against a fresh, disposable PostgreSQL instance on a local Unix socket."""
import os
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from src.auth import hash_password
from src.models import Base
from src.equipment_reporting_models import EquipmentReportingBase


@pytest.fixture(scope="session")
def private_postgres():
    """Opt in to a temporary socket-only cluster owned by this pytest session."""
    if os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1":
        yield None
        return

    import subprocess
    import tempfile

    if os.getenv("FIELD_PLANNER_REACT_TEST_URL"):
        pytest.fail("Choose either disposable PostgreSQL or a fresh test URL, never both.")
    # A short, private socket path keeps Unix socket names below the OS limit.
    with tempfile.TemporaryDirectory(prefix="field-planner-react-test.", dir="/tmp") as root:
        data = Path(root) / "data"
        env = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
        subprocess.run(["initdb", "-D", data, "--auth-local=trust", "--auth-host=reject",
                        "--no-locale", "--encoding=UTF8"], check=True, env=env)
        with (data / "postgresql.conf").open("a") as config:
            config.write(f"\nlisten_addresses = ''\nunix_socket_directories = '{root}'\njit = off\n")
        ctl = ["pg_ctl", "-D", data, "-w"]
        subprocess.run([*ctl, "-l", Path(root) / "postgres.log", "start"], check=True, env=env)
        try:
            yield root
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True, env=env)


@pytest.fixture
def react_test_url(private_postgres, monkeypatch):
    if private_postgres is None:
        yield os.getenv("FIELD_PLANNER_REACT_TEST_URL")
        return

    import subprocess
    from uuid import uuid4

    # libpq can use a host address or service even with a socket host supplied.
    for key in list(os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    name = "fixture_" + uuid4().hex
    socket = ["-h", private_postgres, "-p", "5432"]
    subprocess.run(["createdb", *socket, name], check=True)
    try:
        url = f"postgresql+psycopg2:///{name}?host={private_postgres}&port=5432"
        monkeypatch.setenv("FIELD_PLANNER_REACT_TEST_URL", url)
        yield url
    finally:
        subprocess.run(["dropdb", *socket, name], check=True)


@pytest.fixture
def api_environment(monkeypatch, react_test_url):
    raw_url = react_test_url
    if not raw_url:
        pytest.skip("Configure the isolated PostgreSQL API test database.")
    pytest.importorskip("httpx2")
    url = make_url(raw_url)
    assert not url.host and Path(url.query["host"]).name.startswith("field-planner-react-test.")
    engine = create_engine(url)
    with engine.begin() as connection:
        assert not inspect(connection).has_table("app_users", schema="public"), "Requires a fresh test database"
        connection.execute(text("""
            CREATE TABLE public.app_metadata (metadata_key text PRIMARY KEY, metadata_value text NOT NULL, updated_at timestamp default now());
            INSERT INTO public.app_metadata (metadata_key, metadata_value) VALUES ('database_instance_id', 'react-test');
            -- Existing parity fixtures exercise optional workflows. Default-state tests remove this override.
            INSERT INTO public.app_metadata (metadata_key, metadata_value) VALUES
              ('hybrid.modules', '{"Follow-Ups": true,"Deferred Work Orders": true}');
            CREATE TABLE public.app_users (
                id serial PRIMARY KEY, username text, email text, first_name text, last_name text,
                account_slug text, account_role text, manager_user_id integer, active integer,
                password_hash text, last_login timestamptz, created_at timestamp not null default now()
            );
        """))
        for index, name, role, manager, active in [
            (1, "admin", "Admin", None, 1), (2, "manager", "Manager", None, 1),
            (3, "member", "User", 2, 1), (4, "outside", "User", None, 1),
            (5, "disabled", "User", None, 0),
        ]:
            connection.execute(text("""
                INSERT INTO public.app_users (id, username, email, first_name, last_name, account_slug, account_role, manager_user_id, active, password_hash, last_login) VALUES (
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
        connection.exec_driver_sql("SET LOCAL search_path TO fp_member")
        EquipmentReportingBase.metadata.create_all(connection)
        connection.exec_driver_sql("""
            CREATE TABLE undo_snapshots (
                id serial primary key, action_label varchar(255), table_names text, snapshot_json text, created_at timestamp
            );
            UPDATE stores SET latitude = 40.1, longitude = -82.4 WHERE store_number = '101';
            INSERT INTO teams (team_name, team_type, active, created_at, updated_at)
            VALUES ('Existing BET team','Brand Enhancement',true,now(),now());
            UPDATE stores SET assigned_brand_team_id=1 WHERE store_number='101';
            INSERT INTO employees (full_name, role, active, created_at, updated_at)
            VALUES ('Field Technician', 'PMT', true, now(), now()), ('Second PMT', 'PMT', true, now(), now());
            INSERT INTO schedules (schedule_name, start_date, end_date, created_at, updated_at)
            VALUES ('Published route', '2027-01-01', '2027-06-30', now(), now());
            INSERT INTO pmt_schedule_runs (run_name, cycle_start, cycle_end, months, default_monthly_target, status, created_at, updated_at)
            VALUES ('January cycle', '2027-01-01', '2027-06-30', 6, 8, 'Published', now(), now()),
                   ('Hidden draft', '2027-01-01', '2027-06-30', 6, 8, 'Draft', now(), now());
            UPDATE stores SET assigned_pmt_employee_id = 1;
            INSERT INTO schedule_items (schedule_id, schedule_date, sequence_number, store_id, employee_id, pmt_schedule_run_id,
                                        work_type, status, rain_delay, created_at, updated_at)
            VALUES (1, '2027-01-10', 1, 1, 1, 1, 'PMT', 'Scheduled', false, now(), now());
            INSERT INTO pmt_carryover_imports
                (filename, fingerprint, source_start, source_end, imported_by, raw_row_count, cancelled_pm_row_count,
                 unique_store_count, matched_count, unmatched_count, duplicate_wo_count, filters, created_at, updated_at)
            VALUES ('fixture.csv', 'fixture', '2026-07-01', '2026-12-31', 'Fixture', 1, 1, 1, 1, 0, 0, '{}', now(), now());
            INSERT INTO pmt_carryover_stores
                (import_id, store_id, source_start, source_end, source_store_key, store_number, cancelled_wo_count,
                 source_detail, status, routing_priority, priority_reason, created_at, updated_at)
            VALUES (1, 1, '2026-07-01', '2026-12-31', '101', '101', 1, '{"work_orders":["PM-1001"]}',
                    'Open Carryover', true, 'Prior-cycle cancelled WOs', now(), now());
            INSERT INTO pm_work_order_snapshots (workspace_key, work_order_id, store_number, normalized_status, first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            VALUES ('member', 'WO-member', '101', 'Open', now(), now(), true, now(), now()),
                   ('outside', 'WO-outside', '101', 'Open', now(), now(), true, now(), now());
            INSERT INTO equipment_reporting_snapshots
                (cycle, scope_kind, scope_label, as_of, imported_by, filename, worksheet, fingerprint, row_count, validation, status)
            VALUES ('2027-H1', 'Full regional snapshot', 'Ohio', '2027-01-31', 'Fixture', 'example.xlsx', 'Data', 'abc', 2, '{}', 'Validated');
            INSERT INTO equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES
                (1, 'WO-complete', '101', '101', 'PM', 'Field Technician', 'field technician', true,
                 'Area Manager', 'area manager', 'Regional Manager', 'Director', 'Closed Complete', 'Closed Complete',
                 'Bean-to-Cup', '', '', '', '', '', '', ''),
                (1, 'WO-open', '101', '101', 'PM', 'Field Technician', 'field technician', true,
                 'Area Manager', 'area manager', 'Regional Manager', 'Director', 'Accepted', 'Accepted',
                 'Bean-to-Cup', '', '', '', '', '', '', '');
        """)
        connection.exec_driver_sql("""
            INSERT INTO fp_member.followups (issue_title, status, created_at, updated_at)
            VALUES ('Inspect cooler', 'Open', now(), now()), ('Other task', 'Open', now(), now());
            INSERT INTO fp_member.uploaded_files (related_table, related_id, file_name, file_path_or_url, uploaded_at)
            VALUES ('followups', 1, 'missing.png', 'uploads/missing.png', now());
        """)
        connection.execute(text(Path("database_migrations/react_attachment_content.sql").read_text()))
        connection.execute(text(Path("database_migrations/react_attachment_content.sql").read_text()))
    monkeypatch.setenv("FIELD_PLANNER_API_DATABASE_URL", raw_url)
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "react-test")
    monkeypatch.setenv("FIELD_PLANNER_API_ORIGIN", "https://field-planner.example.test")
    try:
        yield engine
    finally:
        engine.dispose()


def test_store_workbook_preview_preserves_detection_and_remapping(api_environment, monkeypatch, tmp_path):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    import json

    origin = "https://field-planner.example.test"
    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    route = "/api/workspaces/3/store-import/preview"
    upload = b"Site Number,City,State,Assigned PMT,Alternate City\n45201,Dayton,OH,Fixture Technician,Columbus\n45201,Dayton,OH,Fixture Technician,Columbus\n"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        params = {"name": "store-fixture.csv"}
        assert client.post(route.replace("/3/", "/4/"), params=params, headers=headers, content=upload).status_code == 403
        preview = client.post(route, params=params, headers=headers, content=upload)
        assert preview.is_success, preview.text
        data = preview.json()
        assert data["summary"]["rows"] == 2
        assert data["mapping"]["store_number"] == "Site Number"
        assert any(row["Detected Column"] == "Site Number" and row["Confidence"].endswith("%")
                   for row in data["detection"])
        assert data["mapping"]["assigned_pmt"] == "Assigned PMT"
        assert data["rows"][0]["city"] == "Dayton"
        params["mapping"] = json.dumps({"city": "Alternate City"})
        remapped = client.post(route, params=params, headers=headers, content=upload)
        assert remapped.json()["rows"][0]["city"] == "Columbus"
        assert remapped.json()["detection"] == data["detection"]
        patterns = route.replace("/preview", "/patterns")
        saved = {"name": "Vendor workbook", "mapping": remapped.json()["mapping"]}
        assert client.post(patterns, json=saved).status_code == 403
        assert client.post(patterns.replace("/3/", "/4/"), headers={"Origin": origin}, json=saved).status_code == 403
        assert client.post(patterns, headers={"Origin": origin}, json=saved).is_success
        assert client.get(patterns).json() == {saved["name"]: saved["mapping"]}
        assert client.post(patterns, headers={"Origin": origin}, json={"name": "Invalid", "mapping": {"city": "City"}}).status_code == 400
        migration = Path("database_migrations/react_store_import_patterns.sql").read_text()
        with api_environment.begin() as connection:
            connection.exec_driver_sql(migration)
            connection.exec_driver_sql(migration)
        second = {"name": "Second workbook", "mapping": {"store_number": "Site Number"}}
        assert client.post(patterns, headers={"Origin": origin}, json=second).is_success
        (tmp_path / "fp_member").rename(tmp_path / "old-server-files")
        assert client.get(patterns).json() == {saved["name"]: saved["mapping"], second["name"]: second["mapping"]}
        updated = {**second, "mapping": {**second["mapping"], "city": "City"}}
        assert client.post(patterns, headers={"Origin": origin}, json=updated).is_success
        assert client.get(patterns).json()[second["name"]] == updated["mapping"]
        with TestClient(create_app(), base_url=origin) as independent:
            assert independent.post("/api/login", headers={"Origin": origin},
                                    json={"identifier": "outside", "password": "test-password"}).is_success
            assert independent.get(patterns.replace("/3/", "/4/")).json() == {}
            assert independent.get(patterns).status_code == 403
        review = client.post(route, params={**params, "format": "csv"}, headers=headers, content=upload)
        assert review.is_success and "Duplicate store number" in review.text
        assert client.get("/api/workspaces/3/store-import/template").content.startswith(b"PK")
        assert client.get("/api/workspaces/3/store-register").json()["total"] == 1
        apply = route.replace("/preview", "/apply")
        revised = remapped.json()
        commit = {**params, "sheet": revised["sheet"], "mapping": json.dumps(revised["mapping"]),
                  "fingerprint": revised["fingerprint"]}
        assert client.post(apply, params=commit, headers=headers, content=upload.replace(b"Dayton", b"Toledo")).status_code == 409
        assert client.post(apply, params={**commit, "replace": "true"}, headers=headers, content=upload).status_code == 400
        assert client.post(apply.replace("/3/", "/4/"), params=commit, headers=headers, content=upload).status_code == 403
        attempt = {**headers, "X-Import-Attempt": "ab"*16}
        status = route.replace("/preview", "/result")
        assert client.get(status, headers=attempt).json()["receipt"] is None
        imported = client.post(apply, params=commit, headers=attempt, content=upload)
        assert imported.is_success, imported.text
        assert imported.json()["created"] == 1
        assert imported.json()["duplicates"] == 1
        assert client.get(status, headers=attempt).json()["receipt"]["created"] == 1
        assert client.get(status.replace("/3/", "/4/"), headers=attempt).status_code == 403
        assert client.post(apply, params=commit, headers=attempt, content=upload).status_code == 409
        listing = client.get("/api/workspaces/3/store-register", params={"city": "Columbus"}).json()
        assert [row["store_number"] for row in listing["rows"]] == ["45201"]
        assert client.get("/api/workspaces/3/store-register").json()["total"] == 2
    with api_environment.connect() as connection:
        assert connection.scalar(text("""
            select e.full_name from fp_member.stores s join fp_member.employees e
            on e.id = s.assigned_pmt_employee_id where s.store_number = '45201'
        """)) == "Fixture Technician"
        assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1


@pytest.mark.parametrize("durable", [False, True])
def test_hybrid_workbook_mappings(api_environment, monkeypatch, tmp_path, durable):
    from streamlit.testing.v1 import AppTest
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import smart_import

    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    monkeypatch.setattr("src.auth._engine", lambda: api_environment)
    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path / "private")
    monkeypatch.setattr(smart_import, "MAPPING_PATH", tmp_path / "global.json")
    smart_import.MAPPING_PATH.write_text('{"stores":{"private legacy":{"store_number":"Hidden"}}}')
    if durable:
        with api_environment.begin() as conn:
            for kind in ("employee", "store"):
                conn.exec_driver_sql(Path(f"database_migrations/react_{kind}_import_patterns.sql").read_text())
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.post(base+"store-import/patterns", json={"name":"Local","mapping":{"store_number":"Site"}}).is_success
        for actor, workspace, slug, allowed in [(3,3,"member",True),(2,3,"member",True),(1,3,"member",True),
                                                 (4,3,"member",False),(3,4,"member",False),(5,3,"member",False)]:
            app = AppTest.from_string(f"""
import streamlit as st
from src.smart_import import load_saved_mappings, save_mapping_pattern
st.session_state.update(authenticated=True, authenticated_user_id={actor}, effective_user_id={workspace},
                        effective_account_slug={slug!r})
st.session_state["patterns"] = load_saved_mappings()
save_mapping_pattern("employees", "Roster{actor}", {{"full_name":"Tech"}})
""").run()
            assert not app.exception
            patterns = app.session_state["patterns"]
            if allowed:
                assert patterns["stores"] == {"Local":{"store_number":"Site"}}
                assert bool(app.warning) is not durable
            else:
                assert patterns == {} and app.warning
        assert client.get(base+"employee-import/patterns").json() == {
            f"Roster{actor}":{"full_name":"Tech"} for actor in (3,2,1)}
    assert "Roster" not in smart_import.MAPPING_PATH.read_text()


def test_store_template_matches_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager
    import pandas as pd
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from starlette.testclient import TestClient
    from src import database, imports, smart_import, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    def legacy_query(sql, params=None, **kwargs):
        with legacy_session() as session:
            return pd.read_sql_query(text(sql), session.connection(), params=params)

    def uploader(*args, **kwargs):
        stream = BytesIO(workbook)
        stream.name = "template.xlsx"
        return stream

    monkeypatch.setattr(database, "safe_query", legacy_query)
    monkeypatch.setattr(imports, "session_scope", legacy_session)
    monkeypatch.setattr(imports, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(smart_import, "load_saved_mappings", lambda: {})
    monkeypatch.setattr(st, "file_uploader", uploader)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "page_header", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    base = "/api/workspaces/3/store-import"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        workbook = client.get(base + "/template").content
        params = {"name": "template.xlsx"}
        response = client.post(base + "/preview", params=params, content=workbook, headers=headers)
        assert response.is_success, response.text
        preview = response.json()
        assert preview["assignments"]["brand_team"]["sample"] == ["Dallas Brand Enhancement Team"]
        assert preview["assignments"]["assigned_brand"]["sample"] == ["Angelo"]
        assert preview["active_stores"] == 1
        params.update(fingerprint=preview["fingerprint"], create_employees="false")
        refused = client.post(base + "/apply", params=params, headers=headers, content=workbook)
        assert refused.status_code == 400 and "No employee matches" in refused.text
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.stores")) == 1
            assert conn.scalar(text("select count(*) from fp_member.teams")) == 1
        result = client.post(base + "/apply", params={**params, "create_employees": "true"},
                             headers=headers, content=workbook)
        assert result.is_success, result.text

    legacy = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/3_Stores.py"), default_timeout=30)
    legacy.session_state["stores_section"] = "Upload Stores"
    legacy.run()
    assert not legacy.exception
    next(box for box in legacy.checkbox if box.label.startswith("Replace active")).uncheck()
    next(button for button in legacy.button if button.label == "Import Stores").click().run()
    assert not legacy.exception
    from src.react_stores import STORE_LIST
    with legacy_session() as original, workspace_session(api_environment, "fp_member") as modern:
        sql = text(STORE_LIST + " where s.store_number='45200'")
        actual = modern.execute(sql).mappings().one()
        # The refused transaction consumes a PostgreSQL sequence value in the React fixture.
        expected = original.execute(sql).mappings().one()
        assert all(actual[key] == expected[key] for key in expected if key != "id")
        assert actual["assigned_brand"] == "Angelo" and actual["brand_team"] == "Dallas Brand Enhancement Team"
        assert actual["assigned_pmt"] == "Brandon Keller" and actual["pmt_team"] == "Dallas PMT Team"


def test_store_workbook_team_isolation(api_environment):
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    base = "/api/workspaces/3/store-import"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success

        def upload(content, *, clear=False, expected=200):
            params = {"name": "team.csv", "mapping": json.dumps({"assigned_brand": "Brand Team"})}
            preview = client.post(base + "/preview", params=params, headers=headers, content=content)
            assert preview.is_success, preview.text
            data = preview.json()
            assert data["mapping"]["brand_team"] == "Brand Team"
            assert not data["mapping"].get("assigned_brand")
            params.update(fingerprint=data["fingerprint"], mapping=json.dumps(data["mapping"]),
                          confirm_clear_blanks=str(clear).lower())
            assert client.post(base.replace("/3/", "/4/") + "/apply", params=params, headers=headers,
                               content=content).status_code == 403
            response = client.post(base + "/apply", params=params, headers=headers, content=content)
            assert response.status_code == expected, response.text

        upload(b"Store Number,Brand Team,PMT Team,Assigned PMT,Calibration Team,Assigned Calibration\n"
               b"45205,Existing BET team,Field PMT,Field Technician,North Cal,Sam Calibration\n")
        row = client.get("/api/workspaces/3/store-register?q=45205").json()["rows"][0]

        def assignments():
            return client.get(f'/api/workspaces/3/stores/{row["id"]}').json()["assignments"]

        initial = assignments()
        assert initial == dict(brand_team="Existing BET team", assigned_brand=None, pmt_team="Field PMT",
                               assigned_pmt="Field Technician", calibration_team="North Cal",
                               assigned_calibration="Sam Calibration")
        upload(b"Store Number,Brand Team,PMT Team\n45205,Wrong,North Cal\n", expected=400)
        assert assignments() == initial
        changes = b"Store Number,Brand Team,Assigned PMT,PMT Team,Calibration Team\n45205,New BET,,,\n"
        upload(changes)
        assert assignments() == {**initial, "brand_team": "New BET"}
        upload(changes, clear=True)
        assert assignments() == {**initial, "brand_team": "New BET", "assigned_pmt": None,
                                 "pmt_team": None, "calibration_team": None}
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from fp_member.employees")) == 3
        assert not connection.scalar(text("select count(*) from fp_member.teams where team_name='Wrong'"))
        assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1


def test_store_workbook_update_modes_and_confirmed_replacement(api_environment, monkeypatch):
    from pathlib import Path
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    base = "/api/workspaces/3/store-import"
    monkeypatch.setattr("src.imports.reverse_geocode_coordinates", lambda *_: None)
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.custom_city_anchors (city, state, latitude, longitude, active, created_at, updated_at)
            values ('fixture town', 'OH', 39.76, -84.19, true, now(), now())
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        bundled = client.get(base + "/bundled")
        assert bundled.status_code == 200
        assert bundled.content == (Path(__file__).resolve().parents[1] / "data" / "stores.csv").read_bytes()
        assert client.get(base.replace("/3/", "/4/") + "/bundled").status_code == 403

        def upload(city, *, mode="fill_missing", replace=False, geocode=False, stale=False):
            payload = f"Site Number,Store Name,City,State,District,Priority,Notes\n45205,South,{city},OH,West,High,Fixture\n".encode()
            params = {"name": "fixture.csv"}
            preview = client.post(base + "/preview", params=params, headers=headers, content=payload)
            assert preview.is_success, preview.text
            params.update(fingerprint=preview.json()["fingerprint"], mode=mode,
                          replace=str(replace).lower(), confirm_replace=str(replace).lower(),
                          geocode=str(geocode).lower())
            impact = preview.json()["replacement"]
            assert impact["total"] == 1 and impact["rows"][0]["Store"] == "101"
            params["replacement_version"] = impact["version"]
            if stale:
                assert impact["counts"] == {"PMT":1,"BET":1,"Calibration":0}
                with api_environment.begin() as connection:
                    connection.exec_driver_sql("update fp_member.stores set assigned_calibration_employee_id=2 where id=1")
            response = client.post(base + "/apply", params=params, headers=headers, content=payload)
            if stale:
                assert response.status_code == 409
                return
            assert response.is_success, response.text
            return response.json()

        upload("Stale", replace=True, stale=True)
        with api_environment.connect() as connection:
            assert connection.exec_driver_sql("select store_number,active,assigned_calibration_employee_id from fp_member.stores").all() == [("101", True, 2)]
        first = upload("Fixture Town", geocode=True)
        assert first["created"] == first["coordinates_geocoded"] == 1
        assert upload("Columbus")["updated"] == 1
        index = "/api/workspaces/3/store-register"
        store = client.get(index, params={"q": "45205"}).json()["rows"][0]
        assert store["city"] == "Fixture Town"
        assert upload("Columbus", mode="overwrite", replace=True)["deactivated"] == 1
        details = client.get(f'/api/workspaces/3/stores/{store["id"]}').json()
        assert details["city"] == "Columbus" and details["latitude"] == 39.76
        assert (details["store_name"], details["district"], details["priority"], details["notes"]) == (
            "South", "West", "High", "Fixture")
        assert client.get(index).json()["total"] == 1
        assert client.get(index, params={"activity": "inactive"}).json()["rows"][0]["store_name"] == "Member store"
    with api_environment.connect() as connection:
        assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) is None
        assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1


def test_managed_pmt_history_and_bet_progress(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,team_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date,1,1,1,'Brand Enhancement','Scheduled',false,now(),now()),
                   (1,current_date,2,1,1,'Brand Enhancement','Completed',false,now(),now()),
                   (1,current_date,3,1,1,'Brand Enhancement','In Progress',true,now(),now()),
                   (1,current_date+20,4,1,1,'Brand Enhancement','Skipped',false,now(),now());
            insert into fp_member.pmt_schedule_runs (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
                select 'Archived cycle '||n, '2025-01-01', '2025-06-30', 6, 8, 'Snapshot',now(),now()
                from generate_series(1,27) n;
            insert into fp_outside.pmt_schedule_runs (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
                values ('Outside plan','2027-01-01','2027-06-30',6,8,'Published',now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/managed-pmt-runs"
    brand = "/api/managed-schedules?work_type=Brand+Enhancement&status=Completed"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        for name in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": name, "password": "test-password"}).is_success
            if name == "member":
                for target in (path, path + "?format=xlsx", brand):
                    assert client.get(target).status_code == 403
                continue
            response = client.get(path)
            assert response.is_success, response.text
            runs = response.json()
            assert len(runs["rows"]) == 25 and runs["total"] == (29 if name == "manager" else 30)
            assert runs["choices"]["statuses"] == ["Draft", "Published", "Snapshot"]
            assert client.get(path + "?status=Snapshot&page=2").json()["total"] == 27
            assert len(client.get(path + "?status=Snapshot&page=2").json()["rows"]) == 2
            assert client.get(path + "?status=Published&q=outside").json()["total"] == int(name == "admin")
            selected = {"sort": "cycle", "area": "member Sample", "q": "January", "status": "Published"}
            row, = client.get(path, params=selected).json()["rows"]
            assert row["run_name"] == "January cycle" and row["months"] == 6
            xlsx = client.get(path, params={**selected, "format": "xlsx"})
            header, values = list(load_workbook(BytesIO(xlsx.content)).active.values)
            assert values[header.index("run_name")] == "January cycle"
            csv = client.get(path + "?format=csv").text
            assert ("Outside plan" in csv) == (name == "admin")
            assert "Hidden draft" in csv and "Archived cycle 27" in csv
            data = client.get(brand).json()
            assert data["total"] == data["totals"]["completed"] == data["totals"]["areas"] == 1
            assert data["rows"][0]["team"] == "Existing BET team"
            expected = client.get("/api/managed-dashboard").json()["totals"]
            assert data["totals"]["brand"] == {"today": 2, "completed": 1, "remaining": 2, "delayed": 2}
            for key, column in (("today", "Scheduled Today"), ("completed", "Completed This Week"),
                                ("remaining", "Remaining This Week"), ("delayed", "Delayed")):
                assert data["totals"]["brand"][key] == expected["Brand " + column]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update public.app_users set manager_user_id=null where id=3")
        assert client.post("/api/login", json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(path).json()["total"] == client.get(brand).json()["total"] == 0


def test_managed_schedule_scope_breakdown_and_exports(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/managed-schedules"
    params = {"start": "2027-01-01", "end": "2027-01-31", "work_type": "PMT"}
    with api_environment.begin() as connection:
        connection.execute(text("""
            insert into fp_member.schedule_items
                (schedule_id, schedule_date, sequence_number, store_id, employee_id, work_type, status, rain_delay, created_at, updated_at)
            values (1, :today, 1, 1, 1, 'Calibration', 'Scheduled', false, now(), now()),
                   (1, :today, 2, 1, 1, 'Calibration', 'Completed', false, now(), now()),
                   (1, :today, 3, 1, 1, 'Calibration', 'Needs Rescheduled', false, now(), now())
        """), {"today": date.today()})
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(endpoint, params={**params, "format": "xlsx"}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        rollup = client.get(endpoint, params=params)
        assert rollup.is_success, rollup.text
        payload = rollup.json()
        assert payload["total"] == payload["totals"]["areas"] == 1
        assert payload["totals"]["breakdown"][0]["Count"] == 1
        assert payload["rows"][0]["technician"] == "Field Technician"
        assert client.get(endpoint, params={**params, "status": "Completed"}).json()["total"] == 0
        assert client.get(endpoint, params={**params, "end": "2026-12-31"}).status_code == 400
        exported = client.get(endpoint, params={**params, "format": "csv"})
        assert "Field Technician" in exported.text and "Outside store" not in exported.text
        assert client.get(endpoint, params={**params, "format": "xlsx"}).content.startswith(b"PK")
        calibration = {"start": date.today().isoformat(), "end": date.today().isoformat(),
                       "work_type": "Calibration", "status": "Completed"}
        summary = client.get(endpoint, params=calibration).json()
        assert summary["total"] == 1 and summary["rows"][0]["status"] == "Completed"
        assert summary["totals"]["calibration"] == {"today": 1, "completed": 1, "remaining": 1, "delayed": 1}
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.schedule_items(schedule_id,schedule_date,store_id,work_type,status,rain_delay,created_at,updated_at)
                values(1,current_date,1,'Calibration','In Progress',false,now(),now())
            """)
        active = {**calibration, "status": "Scheduled or in progress"}
        actual = client.get(endpoint, params=active).json()
        assert actual["total"] == actual["totals"]["calibration"]["today"] == 2
        assert {row["status"] for row in actual["rows"]} == {"Scheduled", "In Progress"}
        exported = client.get(endpoint, params={**active,"format":"csv"}).text
        assert "In Progress" in exported and "Scheduled" in exported and "Completed" not in exported


def test_settings_maintenance_is_additive_idempotent_and_scoped(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/settings/maintenance"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table fp_member.employees drop column truck_number;
            alter table fp_outside.employees drop column truck_number;
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.post(path, headers=headers, json={"confirmed": True}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        assert client.post(path, headers=headers, json={}).status_code == 400
        assert client.post(path, json={"confirmed": True}).status_code == 403
        first = client.post(path, headers=headers, json={"confirmed": True})
        assert first.is_success, first.text
        assert {"gps_batches","gps_rows","gps_events","gps_support","gps_analysis"} <= set(first.json()["created"])
        assert client.get("/api/workspaces/3/gps/options").json()["ready"]
        assert not client.get("/api/workspaces/4/gps/options").json()["ready"]
        assert client.post(path, headers=headers, json={"confirmed": True}).json()["created"] == []
        assert client.get("/api/workspaces/3/employee-profile/1").json()["employee"]["first_name"] == "Field"
    with api_environment.connect() as connection:
        inspector = inspect(connection)
        assert "truck_number" in {column["name"] for column in inspector.get_columns("employees", schema="fp_member")}
        assert "truck_number" not in {column["name"] for column in inspector.get_columns("employees", schema="fp_outside")}
        assert "ix_stores_active_store_number" in {row["name"] for row in inspector.get_indexes("stores", schema="fp_member")}
        assert connection.scalar(text("select count(*) from fp_member.stores")) == 1


def test_settings_wipe_preserves_accounts_and_other_workspaces(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/4/settings/wipe"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(path.replace("/4/", "/3/")).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        outside = client.get(path).json()
        assert outside["workspace"] == "outside" and not outside["blocked_by"]
        assert next(row for row in outside["rows"] if row["table"] == "stores")["count"] == 1
        member = client.get(path.replace("/4/", "/3/")).json()
        assert member["blocked_by"] == "pmt_carryover_stores"
        payload = {"password": "test-password", "confirmation": "WIPE", "acknowledged": True, "preview": outside["preview"]}
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path, headers=headers, json={**payload, "acknowledged": False}).status_code == 400
        assert client.post(path, headers=headers, json={**payload, "password": "wrong"}).status_code == 403
        assert client.post(path, headers=headers, json={**payload, "preview": member["preview"]}).status_code == 409
        assert client.post(path.replace("/4/", "/3/"), headers=headers, json={**payload, "preview": member["preview"]}).status_code == 409
        wiped = client.post(path, headers=headers, json=payload)
        assert wiped.is_success, wiped.text
        assert client.get("/api/workspaces/4/store-register").json()["total"] == 0
        assert client.get("/api/workspaces/3/store-register").json()["total"] == 1
        assert client.get("/api/session").is_success
    with api_environment.begin() as connection:
        assert connection.scalar(text("select count(*) from public.app_users")) == 5
        assert connection.scalar(text("select count(*) from fp_member.pmt_carryover_stores")) == 1
        assert connection.scalar(text("select count(*) from fp_outside.audit_log where action_type='workspace data wiped'")) == 1
        connection.exec_driver_sql("""
            insert into fp_outside.stores (store_number, store_name, active, created_at, updated_at)
            values ('45202', 'Disposable browser store', true, now(), now());
        """)


def test_settings_hard_delete_blocks_history_and_requires_confirmation(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/settings/delete-record"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.stores (store_number, store_name, active, created_at, updated_at)
            values ('45201', 'Disposable record', true, now(), now()),
                   ('45202', 'Browser disposable record', true, now(), now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(path).status_code == 403
        assert client.post(path, headers=headers, json={}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        values = {"kind": "store", "confirmation": "DELETE"}
        retained = client.get(path, params={"kind": "store", "q": "101"}).json()["rows"][0]
        assert client.post(path, headers=headers,
                           json={**values, "id": retained["id"], "version": retained["updated_at"]}).status_code == 409
        disposable = client.get(path, params={"kind": "store", "q": "45201"}).json()["rows"][0]
        data = {**values, "id": disposable["id"], "version": disposable["updated_at"]}
        assert client.post(path, headers=headers, json={**data, "confirmation": "delete"}).status_code == 400
        assert client.post(path, headers=headers, json={**data, "version": "stale"}).status_code == 409
        assert client.post(path, headers=headers, json=data).is_success
        assert client.get(path, params={"kind": "store", "q": "45201"}).json()["total"] == 0
        assert client.get("/api/workspaces/4/stores/1").json()["store_name"] == "Outside store"
        with api_environment.begin() as connection:
            assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
            assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1
            connection.exec_driver_sql("update fp_member.stores set notes='Independent update' where id=1")
        assert client.post("/api/login", headers=headers, json={"identifier":"manager","password":"test-password"}).is_success
        assert client.get("/api/workspaces/3/undo").status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier":"admin","password":"test-password"}).is_success
        _undo_operation(client, headers, "Admin record deletion")
        assert client.get(path, params={"kind": "store", "q": "45201"}).json()["total"] == 1
        assert client.get("/api/workspaces/3/stores/1").json()["notes"] == "Independent update"


def test_managed_account_summary_counts_and_workspace_scope(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/settings/managed-summary"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.followups (store_id, issue_title, status, created_at, updated_at)
            values (1, 'Summary issue', 'Open', now(), now()), (1, 'Closed issue', 'Completed', now(), now());
            insert into fp_member.deferred_work_orders (store_id, title, status, created_at, updated_at)
            values (1, 'Summary deferred', 'Available', now(), now());
        """)
    for user in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": user, "password": "test-password"}).is_success
            response = client.get(path)
            if user == "member":
                assert response.status_code == 403
                continue
            assert response.is_success, response.text
            accounts = {row["id"]: row for row in response.json()["rows"]}
            assert (4 in accounts) == (user == "admin")
            assert accounts[2]["stores"] is None
            member = accounts[3]
            assert (member["stores"], member["employees"], member["open_stops"],
                    member["open_followups"], member["deferred_orders"]) == (1, 2, 1, 3, 1)


def test_admin_mapping_diagnostics(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/settings/status"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            if user != "admin":
                assert client.get(path).status_code == 403
        result = client.get(path).json()
        assert result["reconciliation_temp"] is True
        assert result["mapping_storage"] == {"employees": "temporary", "stores": "temporary"}
        with api_environment.begin() as conn:
            conn.exec_driver_sql(Path("database_migrations/react_employee_import_patterns.sql").read_text())
            conn.exec_driver_sql("create table public.react_store_import_patterns (name text)")
        assert client.get(path).json()["mapping_storage"] == {"employees": "database", "stores": "definition"}
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from public.react_employee_import_patterns")) == 0


@pytest.mark.parametrize("kind", ["employee","store"])
def test_restore_missing_workbook_patterns(api_environment, monkeypatch, tmp_path, kind):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from deploy.workbook_mappings import prepare

    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    origin = "https://field-planner.example.test"
    route = "/api/workspaces/3/" + kind + "-import/patterns"
    endpoint = route + "/recover"
    header = "store_number" if kind=="store" else "full_name"
    backup = {"workspace":"3", "version":1, "record":kind,
              "patterns":{"One":{header:"First"}, "Two":{header:"Second"}}}
    headers = {"Origin":origin}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post(endpoint, headers=headers, json={"backup":backup}).status_code == 401
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        assert client.post(endpoint, json={"backup":backup}).status_code == 403
        assert client.post(endpoint.replace("/3/","/4/"), headers=headers, json={"backup":backup}).status_code == 403
        def review(source, **values):
            return client.post(endpoint, headers=headers, json={"backup":source, **values})
        assert review(backup).status_code == 503
        with api_environment.begin() as conn:
            prepare(conn, apply=True, expected="react-test")
        for invalid in ({"workspace":"4"},{"record":"wrong"},{"patterns":{"Bad":{"unexpected":"x"}}},
                        {"patterns":{"One":{header:"First"},"Two":{header:100}}}):
            assert review(backup|invalid).status_code == 400
        first = review(backup).json()
        assert first["missing"] == 2 and not client.get(route).json()
        assert review(backup,confirm=True,signature="wrong").status_code == 400
        assert client.post(route, headers=headers, json={"name":"One","mapping":{header:"Protected"}}).is_success
        assert review(backup,confirm=True,signature=first["signature"]).status_code == 400
        second = review(backup).json()
        assert second["missing"] == 1
        assert review(backup,confirm=True,signature=second["signature"]).json() == {"restored":1}
        assert review(backup).json()["missing"] == 0
        assert client.get(route).json() == {"One":{header:"Protected"},"Two":{header:"Second"}}
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.stores")) == 1
            assert conn.scalar(text("select count(*) from fp_member.employees")) == 2


def test_mapping_installer_preserves_files_across_restarts(api_environment, monkeypatch, tmp_path):
    from deploy.workbook_mappings import prepare
    from src import store_import_mapping as mappings

    root = tmp_path / "private"
    monkeypatch.setattr(mappings, "PATTERN_DIRECTORY", root)
    samples = [(3, "fp_member", "employees", {"full_name": "Employee"}),
               (3, "fp_member", "stores", {"store_number": "Location"}),
               (4, "fp_outside", "stores", {"store_number": "Facility"})]
    for _, schema, kind, mapping in samples:
        mappings.save_local_store_pattern(schema, "Roster", mapping, kind)
    original = {p: p.read_bytes() for p in root.rglob("*.json")}
    assert len(original) == 3
    with api_environment.begin() as conn:
        assert set(prepare(conn, expected="react-test").values()) == {"temporary"}
    with api_environment.begin() as conn:
        assert set(prepare(conn, apply=True, expected="react-test").values()) == {"database"}
    assert all(path.read_bytes() == content for path, content in original.items())
    with api_environment.begin() as conn:
        prepare(conn, apply=True, expected="react-test")
    mappings.save_local_store_pattern("fp_member", "New", {"store_number":"New column"}, "stores")
    mappings.save_local_store_pattern("fp_member", "Roster", {"full_name":"Conflict"}, "employees")
    with pytest.raises(ValueError, match="differs"), api_environment.begin() as conn:
        prepare(conn, apply=True, expected="react-test")
    mappings.save_local_store_pattern("fp_unknown", "Roster", {"full_name":"Unknown"}, "employees")
    with pytest.raises(ValueError, match="workspace"), api_environment.begin() as conn:
        prepare(conn, apply=True, expected="react-test")
    monkeypatch.setattr(mappings, "PATTERN_DIRECTORY", tmp_path / "empty-after-restart")
    with api_environment.begin() as conn:
        for identifier, schema, kind, mapping in samples:
            assert mappings.store_patterns(conn, identifier, schema, kind) == {"Roster": mapping}
        assert mappings.store_patterns(conn, 4, "fp_outside", "employees") == {}
        assert conn.scalar(text("select count(*) from fp_member.stores")) == 1
        assert conn.scalar(text("select count(*) from fp_member.employees")) == 2


def test_mapping_installer_checks_identity_and_atomicity(api_environment, monkeypatch):
    from sqlalchemy.engine import URL
    from deploy import workbook_mappings as installer
    from src.store_import_mapping import save_store_pattern, store_patterns

    internal = URL.create("postgresql", username="test", password="fixture", host="dpg-test-a",
                          database="fieldplanner")
    settings = {"FIELD_PLANNER_ENV":"production","FIELD_PLANNER_DATABASE_INSTANCE_ID":installer.PRODUCTION_ID}
    def endpoint(url):
        return installer.verified_endpoint({**settings, "DATABASE_URL":url.render_as_string(hide_password=False)})
    assert endpoint(internal).drivername == "postgresql+psycopg"
    for invalid in [internal.set(host="dpg-test-a.example.org"), internal.set(database="other"),
                    internal.update_query_dict({"host":"other"}), internal.set(port=15432)]:
        with pytest.raises(RuntimeError):
            endpoint(invalid)
    pending = {"employees":"temporary","stores":"temporary"}
    ready = {"employees":"database","stores":"database"}
    with api_environment.begin() as conn:
        assert installer.prepare(conn,expected="react-test") == pending
        assert conn.scalar(text("show transaction_read_only")) == "on"
    with pytest.raises(ValueError), api_environment.begin() as conn:
        installer.prepare(conn,apply=True)
    with monkeypatch.context() as altered:
        altered.setitem(installer.FILES,"employees","missing.sql")
        with pytest.raises(FileNotFoundError), api_environment.begin() as conn:
            installer.prepare(conn,apply=True,expected="react-test")
    with api_environment.begin() as conn:
        assert installer.prepare(conn,expected="react-test") == pending
    with api_environment.begin() as conn:
        assert installer.prepare(conn,apply=True,expected="react-test") == ready
        save_store_pattern(conn,3,"fp_member","Test",{"full_name":"Person"},"employees")
        save_store_pattern(conn,3,"fp_member","Test",{"store_number":"Site"})
    with api_environment.begin() as conn:
        assert installer.prepare(conn,apply=True,expected="react-test") == ready
        assert store_patterns(conn,3,"fp_member","employees")["Test"] == {"full_name":"Person"}
        assert store_patterns(conn,3,"fp_member")["Test"] == {"store_number":"Site"}


def test_restricted_mapping_and_preview_permissions(api_environment, monkeypatch, tmp_path):
    from uuid import uuid4
    from sqlalchemy.orm import Session
    from src.react_api import reconciliation_preview_available
    from src.react_pmt_projection import temporary_plan
    from src.store_import_mapping import mapping_storage_status, store_patterns, save_store_pattern

    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    role = "fixture_reader_" + uuid4().hex
    # The entire permission matrix is local to this uncommitted fixture transaction.
    with api_environment.connect() as conn:
        database = conn.scalar(text("select current_database()"))
        assert database.startswith("fixture_") and database.isidentifier()
        conn.exec_driver_sql(Path("database_migrations/react_store_import_patterns.sql").read_text())
        assert save_store_pattern(conn,3,"fp_member","Vendor",{"store_number":"Site"}) == "database"
        assert save_store_pattern(conn,4,"fp_outside","Private",{"store_number":"Hidden"}) == "database"
        conn.exec_driver_sql(f"""
            create role {role} nologin;
            grant usage on schema fp_member,public to {role};
            grant select on all tables in schema fp_member to {role};
            revoke temporary on database "{database}" from public;
            set local search_path to fp_member;
            set local role {role};
        """)
        assert mapping_storage_status(conn,"stores") == "permissions"
        assert store_patterns(conn,3,"fp_member",details=True) == {"storage":"unavailable","patterns":{}}
        assert not reconciliation_preview_available(conn)
        conn.exec_driver_sql(f"""
            reset role;
            grant select on public.react_store_import_patterns to {role};
            grant temporary on database "{database}" to {role};
            set local role {role};
        """)
        assert store_patterns(conn,3,"fp_member",details=True) == {
            "storage":"readonly","patterns":{"Vendor":{"store_number":"Site"}}}
        with pytest.raises(PermissionError):
            save_store_pattern(conn,3,"fp_member","Vendor",{"store_number":"Overwrite"})
        assert not list(tmp_path.rglob("*.json"))
        assert reconciliation_preview_available(conn)
        with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
            with temporary_plan(session) as copy:
                copy.execute(text("update schedule_items set status='Trial' where id=1"))
                assert copy.scalar(text("select status from schedule_items where id=1")) == "Trial"
            assert session.scalar(text("select status from schedule_items where id=1")) == "Scheduled"
        conn.exec_driver_sql(f"""
            reset role;
            grant insert,update on public.react_store_import_patterns to {role};
            set local role {role};
        """)
        assert save_store_pattern(conn,3,"fp_member","Vendor",{"store_number":"Changed"}) == "database"
        assert store_patterns(conn,3,"fp_member") == {"Vendor":{"store_number":"Changed"}}
        conn.rollback()


def test_workspace_settings_status_and_sample_actions(api_environment, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/settings/"
    monkeypatch.chdir(tmp_path)
    (tmp_path / "reports").symlink_to(tmp_path)
    (tmp_path / "sample_data").write_text("preserved")
    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.employees set active=false where id=2")
        connection.exec_driver_sql("update fp_outside.stores set active=false where id=1")
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(base + "status").status_code == 403
        assert client.post(base + "folders", headers=headers, json={"confirmed": True}).status_code == 403
        assert client.post(base + "sample", headers=headers, json={"action": "stores", "confirmation": "IMPORT"}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        status = client.get(base + "status").json()
        assert status["schema"] == status["active_schema"] == "fp_member"
        assert status["stores"] == status["schedules"] == 1
        assert status["attachments_ready"]
        assert status["folders"]["uploads"]["status"] == "Missing"
        assert client.post(base + "folders", headers=headers, json={}).status_code == 400
        assert client.post(base + "folders", json={"confirmed": True}).status_code == 403
        created = client.post(base + "folders", headers=headers, json={"confirmed": True}).json()
        assert created["reports"]["status"] == "Symbolic link blocked"
        assert created["uploads"]["status"] == "Available"
        assert (tmp_path / "sample_data").read_text() == "preserved"
        for action in ("employees", "stores"):
            result = client.post(base + "sample", headers=headers, json={"action": action, "confirmation": "IMPORT"})
            assert result.is_success, result.text
            assert result.json()["created"] == 1
            if action == "stores":
                assert any("Brandon Keller" in issue for issue in result.json()["review"])
        assert client.post(base + "sample", headers=headers, json={"action": "activate", "confirmation": "IMPORT"}).status_code == 400
        activated = client.post(base + "sample", headers=headers, json={"action": "activate", "confirmation": "ACTIVATE"})
        assert activated.json() == {"employees": 1, "stores": 0}
        with api_environment.begin() as connection:
            assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 3
            connection.exec_driver_sql("update fp_member.employees set notes='Later note' where id=1")
        for _ in range(3):
            _undo_operation(client, headers, "Settings sample data")
    with api_environment.connect() as connection:
        assert connection.scalar(text("select active from fp_outside.stores where id=1")) is False
        assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
        assert connection.scalar(text("select notes from fp_member.employees where id=1")) == "Later note"
        assert connection.scalar(text("select active from fp_member.employees where id=2")) is False
        assert connection.scalar(text("select count(*) from fp_member.employees")) == 2
        assert connection.scalar(text("select count(*) from fp_member.stores")) == 1


def test_workspace_backup_exports_only_selected_schema(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/settings/backup"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.stores set notes='=1+1' where id=1;
            insert into fp_member.audit_log (action_type, table_name, description, created_at)
            values ('Fixture audit', 'stores', 'Backup fixture', now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(path, params={"format": "xlsx"}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        assert client.get(path, params={"table": "app_users", "format": "csv"}).status_code == 400
        assert "stores" in client.get(path).json()["tables"]
        preview = client.get(path, params={"table": "audit_log"}).json()
        assert preview["rows"][0]["action_type"] == "Fixture audit"
        csv = client.get(path, params={"table": "stores", "format": "csv"})
        assert "Member store" in csv.text and "Outside store" not in csv.text
        exported = client.get(path, params={"format": "xlsx"})
        assert exported.is_success, exported.text[:100]
        workbook = load_workbook(BytesIO(exported.content))
        assert workbook.sheetnames[0] == "_manifest" and "app_users" not in workbook.sheetnames
        header, row = list(workbook["stores"].values)
        assert dict(zip(header, row))["store_name"] == "Member store"
        assert workbook["stores"].cell(2, header.index("notes") + 1).data_type == "s"
        assert list(workbook["_manifest"].values)[1][1] == "member"
        restore = path.replace("/backup", "/restore-preview")
        upload_headers = {**headers, "Content-Type": "application/octet-stream"}
        params = {"name": "fixture.xlsx"}
        response = client.post(restore, params=params, headers=upload_headers, content=exported.content)
        assert response.is_success, response.text
        stores = next(row for row in response.json()["rows"] if row["Table"] == "stores")
        assert stores["Ready"] and stores["Existing ID Matches"] == 1
        assert client.post(restore, params=params, headers=upload_headers, content=b"invalid").status_code == 400
        assert client.post(restore, params=params, headers={"Content-Type": "application/octet-stream"},
                           content=exported.content).status_code == 403
        import openpyxl
        update = openpyxl.Workbook()
        update.active.title = "stores"
        update.active.append(["id", "store_number", "store_name", "active", "created_at", "updated_at"])
        update.active.append([1, "101", "Restored fixture", True, "2026-12-01T00:00:00", "2026-12-01T00:00:00"])
        update.active.append([50, "45210", "Added fixture", True, "2026-12-01T00:00:00", "2026-12-01T00:00:00"])
        buffer = BytesIO()
        update.save(buffer)
        content = buffer.getvalue()
        preview = client.post(restore, params=params, headers=upload_headers, content=content).json()
        apply = restore.replace("-preview", "-apply")
        assert client.post(apply, params=params, headers=upload_headers, content=content).status_code == 400
        assert client.post(apply, params={**params, "preview": "stale", "confirm": "true"}, headers=upload_headers,
                           content=content).status_code == 409
        from src import react_api
        read_file = react_api.read_file

        async def demote_during_upload(request, limit):
            upload = await read_file(request, limit)
            with api_environment.begin() as connection:
                connection.exec_driver_sql("update public.app_users set account_role='Manager' where id=1")
            return upload

        with monkeypatch.context() as patch:
            patch.setattr(react_api, "read_file", demote_during_upload)
            rejected = client.post(apply, params={**params, "preview": preview["preview"], "confirm": "true"},
                                   headers=upload_headers, content=content)
            assert rejected.status_code == 403
        with api_environment.begin() as connection:
            assert connection.scalar(text("select store_name from fp_member.stores where id=1")) == "Member store"
            assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
            connection.exec_driver_sql("update public.app_users set account_role='Admin' where id=1")
        restored = client.post(apply, params={**params, "preview": preview["preview"], "confirm": "true"},
                               headers=upload_headers, content=content)
        assert restored.is_success, restored.text
        assert restored.json()["summary"] == [{"Table": "stores", "Created": 1, "Updated": 1, "Skipped": 0}]
        assert client.get("/api/workspaces/3/stores/1").json()["store_name"] == "Restored fixture"
        assert client.get("/api/workspaces/4/stores/1").json()["store_name"] == "Outside store"
        update.active["C2"] = "Must roll back"
        update.active.append([60, "45210", "Duplicate fixture", True, "2026-12-01T00:00:00", "2026-12-01T00:00:00"])
        buffer = BytesIO()
        update.save(buffer)
        conflict = buffer.getvalue()
        reviewed = client.post(restore, params=params, headers=upload_headers, content=conflict).json()
        assert client.post(apply, params={**params, "preview": reviewed["preview"], "confirm": "true"},
                           headers=upload_headers, content=conflict).status_code == 409
        assert client.get("/api/workspaces/3/stores/1").json()["store_name"] == "Restored fixture"
        undo = "/api/workspaces/3/undo"
        review = client.get(undo).json()
        assert review["label"] == "Workspace workbook restored"
        saved = client.post(undo, headers=headers, json={"version":review["version"], "confirmation":"UNDO"})
        assert saved.is_success, saved.text
        assert client.get("/api/workspaces/3/stores/1").json()["store_name"] == "Member store"
        assert client.get("/api/workspaces/3/stores/50").status_code == 404
        assert client.get("/api/workspaces/4/stores/1").json()["store_name"] == "Outside store"
    with api_environment.connect() as connection:
        assert connection.scalar(text("select last_value from fp_member.stores_id_seq")) == 50


def test_restore_linked_records_and_protected_metadata(api_environment):
    from openpyxl import Workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/"
    book = Workbook()
    book.remove(book.active)
    stamp = "2026-12-01T00:00:00"

    def sheet(name, **row):
        page = book.create_sheet(name)
        page.append(list(row))
        page.append(list(row.values()))

    sheet("employees", id=52, full_name="Linked", drop_ship_store_id=53, active=True, created_at=stamp, updated_at=stamp)
    sheet("stores", id=53, store_number="40601", assigned_pmt_employee_id=52, active=True, created_at=stamp, updated_at=stamp)
    sheet("reports", id=57, report_name="Linked report", created_at=stamp)
    sheet("custom_city_anchors", id=51, city="Fixture", state="OH", latitude=40, longitude=-82,
          active=True, created_at=stamp, updated_at=stamp)
    sheet("audit_log", id=59, action_type="Imported activity", created_at=stamp)
    sheet("uploaded_files", id=55, related_table="stores", related_id=53, file_name="Fixture.pdf",
          file_path_or_url="database:attachment_content", uploaded_at=stamp)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success

        # Preserve the previewed upload byte-for-byte. Re-saving a ZIP workbook
        # can change its timestamps even when the worksheet values are identical.
        content = BytesIO()
        def restore(token=None):
            if not token:
                content.seek(0)
                content.truncate()
                book.save(content)
            params = {"name":"linked.xlsx"}
            if token:
                params.update(confirm="true", preview=token)
            return client.post(base + "settings/restore-" + ("apply" if token else "preview"),
                               params=params, headers={"Content-Type":"application/octet-stream"}, content=content.getvalue())

        token = restore().json()["preview"]
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set notes='Later edit' where id=1")
        assert restore(token).status_code == 409
        restored = restore(restore().json()["preview"])
        assert restored.is_success, restored.text
        with api_environment.connect() as c:
            assert c.scalar(text("select drop_ship_store_id from fp_member.employees where id=52")) == 53
            assert c.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=53")) == 52
        book["uploaded_files"]["C2"] = 1
        conflict = restore(restore().json()["preview"])
        assert conflict.status_code == 409 and "attachment" in conflict.text
        undo = base + "undo"
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set notes='Unrelated change after merge' where id=1")
            c.exec_driver_sql("""insert into fp_member.uploaded_files
                (id,related_table,related_id,file_name,file_path_or_url,uploaded_at)
                values(99,'stores',1,'Unavailable.pdf','missing',now())""")
        preview = client.get(undo).json()
        assert preview["targeted"]
        result = client.post(undo, json={"version":preview["version"], "confirmation":"UNDO"})
        assert result.is_success, result.text
        with api_environment.connect() as c:
            assert c.scalar(text("select count(*) from fp_member.audit_log where action_type='Imported activity'")) == 1
            assert c.scalar(text("select notes from fp_member.stores where id=1")) == "Unrelated change after merge"
            assert c.scalar(text("select file_name from fp_member.uploaded_files where id=99")) == "Unavailable.pdf"
            for table in ("employees","stores","reports","custom_city_anchors","uploaded_files"):
                assert c.scalar(text(f"select count(*) from fp_member.{table} where id between 51 and 57")) == 0
        book["uploaded_files"]["C2"] = 53
        assert restore(restore().json()["preview"]).is_success
        with api_environment.begin() as c:
            c.exec_driver_sql("insert into fp_member.attachment_content values (55, decode('25504446', 'hex'))")
        preview = client.get(undo).json()
        guarded = client.post(undo, json={"version":preview["version"], "confirmation":"UNDO"})
        assert guarded.status_code == 409 and "attachment" in guarded.text
        with api_environment.connect() as c:
            assert c.scalar(text("select count(*) from fp_member.attachment_content where attachment_id=55")) == 1
            assert c.scalar(text("select count(*) from fp_member.uploaded_files where id=55 and related_id=53")) == 1
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set notes='New edit' where id=53")
        assert client.get(undo).status_code == 409
        assert client.post(undo, json={"version":preview["version"], "confirmation":"UNDO"}).status_code == 409


def test_settings_city_anchor_override_lookup_and_deactivation(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/settings/anchors"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(path).status_code == 403
        assert client.post(path + "/save", headers=headers, json={}).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        values = {"city": "Columbus", "state": "oh", "latitude": 40.123, "longitude": -83.456, "notes": "Fixture override"}
        assert client.post(path + "/save", json=values).status_code == 403
        assert client.post(path + "/save", headers=headers, json={**values, "latitude": 100}).status_code == 400
        assert client.post(path + "/save", headers=headers, json=values).is_success
        listing = client.get(path, params={"q": "Columbus", "state": "OH"}).json()
        row = next(row for row in listing["rows"] if row["city"] == "columbus")
        assert row["source"] == "Custom" and row["latitude"] == 40.123
        custom = listing["custom"][0]
        other = client.get(path.replace("/3/", "/4/"), params={"source": "Custom"}).json()
        assert not other["rows"]
        assert client.post(path + "/lookup", headers=headers, json={"city": "Columbus", "state": "OH"}).json()["latitude"] == 40.123
        assert client.post(path + "/deactivate", headers=headers, json={"id": custom["id"]}).is_success
        restored = client.get(path, params={"q": "Columbus", "state": "OH"}).json()
        assert next(row for row in restored["rows"] if row["city"] == "columbus")["source"] == "Built-in"
        assert restored["custom"][0]["active"] is False


def test_admin_account_access_status_and_password_are_protected(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/admin/accounts"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column secret_question text;
            update public.app_users set secret_question='Private fixture question' where id=3;
            alter table public.app_users add column street_address text, add column zip_code text,
                add column position_title text, add column s_number text, add column city text, add column state text;
            update public.app_users set s_number='S111' where id=2;
            update public.app_users set street_address='Admin-only fixture', zip_code='01001' where id=3;
        """)
    app = create_app()
    with TestClient(app, base_url=origin) as admin, TestClient(app, base_url=origin) as manager, TestClient(app, base_url=origin) as member:
        for client, user in ((admin, "admin"), (manager, "manager"), (member, "member")):
            assert client.post("/api/login", headers=headers, json={"identifier": user, "password": "test-password"}).is_success
        assert "password_hash" not in admin.get(path).text
        record = next(row for row in admin.get(path).json() if row["id"] == 3)
        assert record["account_slug"] == "member"
        assert record["street_address"] == "Admin-only fixture" and record["zip_code"] == "01001"
        assert member.get(path).status_code == 403
        assert manager.get(path).status_code == 403
        status = {"action": "status", "active": False, "confirmation": "DISABLE"}
        assert manager.post(path + "/3", headers=headers, json=status).status_code == 403
        assert admin.post(path + "/3", json=status).status_code == 403
        assert admin.post(path + "/1", headers=headers, json=status).status_code == 409
        assert admin.post(path + "/3", headers=headers, json={**status, "confirmation": ""}).status_code == 400
        assert admin.post(path + "/3", headers=headers, json=status).is_success
        assert member.get("/api/session").status_code == 401
        profile = dict(action="profile", first_name="Updated", last_name="Sample", position_title="Planner",
                       s_number="S222", street_address="1 Main", city="Columbus", state="oh", zip_code="43201",
                       active=True, account_role="Admin", manager_user_id=None)
        assert manager.post(path + "/3", headers=headers, json=profile).status_code == 403
        assert admin.post(path + "/3", headers=headers, json={**profile, "s_number": "s111"}).status_code == 400
        assert admin.post(path + "/3", headers=headers, json=profile).is_success
        edited = next(row for row in admin.get(path).json() if row["id"] == 3)
        assert edited["first_name"] == "Updated" and edited["state"] == "OH"
        for key in ("username", "email", "account_role", "manager_user_id"):
            assert edited[key] == record[key]
        assert not edited["active"]
        assert admin.post(path + "/3", headers=headers, json={"action": "status", "active": True}).is_success
        assert member.get("/api/session").status_code == 401
        role = {"action": "access", "role": "Manager", "manager_id": 2}
        assert admin.post(path + "/2", headers=headers, json={**role, "manager_id": 3}).status_code == 400
        assert admin.post(path + "/3", headers=headers, json=role).is_success
        password = {"action": "password", "password": "fixture-new-password", "confirmation": "fixture-new-password"}
        assert admin.post(path + "/3", headers=headers, json=password).is_success
        assert member.post("/api/login", headers=headers, json={"identifier": "member", "password": password["password"]}).is_success
        assert member.get("/api/session").json()["user"]["role"] == "Manager"
        diagnostics = "/api/admin/account-diagnostics"
        assert manager.get(diagnostics).status_code == 403
        assert admin.get(diagnostics).json()["workspaces"] == 2
        lookup = admin.get(diagnostics, params={"q": " MEMBER @Example.Test "})
        assert lookup.json()["normalized_search"] == "member@example.test"
        match = lookup.json()["matches"][0]
        assert match["id"] == 3 and match["secret_question_set"]
        assert "Private fixture question" not in lookup.text and "password_hash" not in lookup.text
        assignment = {"action": "assign_manager", "manager_id": 3}
        assert admin.post(path + "/1", headers=headers, json=assignment).is_success
        assert admin.get("/api/session").json()["user"]["role"] == "Admin"
        assert admin.post(path + "/2", headers=headers, json={**assignment, "manager_id": 1}).status_code == 409
        assert admin.post(path + "/1", headers=headers, json={"action": "remove_manager"}).is_success


def test_recovery_validates_question_and_revokes_existing_session(api_environment):
    from starlette.testclient import TestClient
    from src.auth import hash_password
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    question = "What was my custom fixture question?"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp,
                add column secret_question text, add column secret_answer_hash text;
        """)
        connection.execute(text("update public.app_users set secret_question=:q, secret_answer_hash=:hash where id in (3,5)"),
                           {"q": question, "hash": hash_password("fixture answer")})
    app = create_app()
    with TestClient(app, base_url=origin) as client, TestClient(app, base_url=origin) as other:
        credentials = {"identifier": "member", "password": "test-password"}
        assert client.post("/api/login", headers=headers, json=credentials).is_success
        assert other.post("/api/login", headers=headers, json=credentials).is_success
        recovery = {"identifier": "member", "question": question, "answer": "  Fixture  Answer ",
                    "password": "new-fixture-password", "confirmation": "new-fixture-password"}
        assert client.post("/api/recover", json=recovery).status_code == 403
        wrong = client.post("/api/recover", headers=headers, json={**recovery, "question": "Wrong question"})
        unknown = client.post("/api/recover", headers=headers, json={**recovery, "identifier": "unknown"})
        disabled = client.post("/api/recover", headers=headers, json={**recovery, "identifier": "disabled"})
        assert wrong.status_code == unknown.status_code == disabled.status_code == 400
        assert wrong.json() == unknown.json() == disabled.json()
        assert client.get("/api/session").is_success
        assert client.post("/api/recover", headers=headers, json=recovery).is_success
        assert client.get("/api/session").status_code == other.get("/api/session").status_code == 401
        assert client.post("/api/login", headers=headers, json=credentials).status_code == 401
        assert client.post("/api/login", headers=headers,
                           json={**credentials, "password": recovery["password"]}).is_success


def test_registration_provisions_isolated_workspace_and_regular_role(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src import auth
    from src.auth import OWNER_ADMIN_EMAIL
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column street_address text,
                add column position_title text, add column s_number text, add column city text,
                add column state text, add column zip_code text, add column secret_question text, add column secret_answer_hash text;
            select setval('public.app_users_id_seq', 5);
            create schema fp_registered_user;
            update public.app_metadata set metadata_value='{"Weather":false}' where metadata_key='hybrid.modules';
        """)
    with TestClient(create_app(), base_url=origin) as client:
        question = client.get("/api/register").json()["questions"][0]
        data = {"username": "registered-user", "email": "registered@example.test", "password": "fixture-password",
                "confirmation": "fixture-password", "secret_question": question, "secret_answer": " fixture city ",
                "first_name": "Registered", "last_name": "User", "position_title": "Operations",
                "s_number": "s 266", "street_address": "100 Fixture Drive", "city": "Dayton", "state": "oh", "zip_code": "45402",
                "account_role": "Admin"}
        assert client.post("/api/register", json=data).status_code == 403
        assert client.post("/api/register", headers=headers, json={**data, "email": OWNER_ADMIN_EMAIL}).status_code == 400
        assert client.post("/api/register", headers=headers, json={**data, "confirmation": "wrong"}).status_code == 400
        created = client.post("/api/register", headers=headers, json=data)
        assert created.status_code == 201, created.text
        assert client.post("/api/register", headers=headers, json=data).status_code == 400
        credentials = {"identifier": data["username"], "password": data["password"]}
        assert client.post("/api/login", headers=headers, json=credentials).is_success
        session = client.get("/api/session").json()
        assert session["user"]["role"] == "User" and [row["id"] for row in session["workspaces"]] == ["6"]
        assert not session["modules"]["Weather"] and not session["modules"]["Follow-Ups"]
        assert client.get("/api/workspaces/6/weather").status_code == 403
        assert client.get("/api/workspaces/6/dashboard").json()["active_stores"] == 0
        assert client.get("/api/workspaces/6/gps/options").json()["ready"]
        assert client.get("/api/workspaces/3/dashboard").status_code == 403
    with api_environment.connect() as connection:
        stored = connection.execute(text("""
            select account_slug, password_hash, secret_answer_hash from public.app_users where id=6
        """)).one()
        assert stored.account_slug == "registered_user_2"
        assert stored.password_hash != data["password"] and stored.secret_answer_hash != "fixture city"
        assert inspect(connection).has_table("attachment_content", schema="fp_registered_user_2")
        assert inspect(connection).has_table("undo_snapshots", schema="fp_registered_user_2")

    # Compare the Streamlit sign-in routine against the same disposable account store.
    monkeypatch.setattr(auth, "init_auth_db", lambda: None)
    monkeypatch.setattr(auth, "_engine", lambda: api_environment)
    monkeypatch.setattr(auth, "using_hosted_database", lambda: True)
    with TestClient(create_app(), base_url=origin) as client:
        for identifier, password, allowed in (
            (" REGISTERED @Example.test ", data["password"], True),
            ("registered-user", "incorrect", False), ("disabled", "test-password", False),
            ("manager", "test-password", True), ("admin", "test-password", True),
        ):
            legacy, _ = auth.authenticate_with_reason(identifier, password)
            response = client.post("/api/login", headers=headers, json={"identifier": identifier, "password": password})
            assert bool(legacy) == response.is_success == allowed
            if allowed:
                current = client.get("/api/session").json()["user"]
                assert current["id"] == legacy["id"] and current["role"] == legacy["account_role"]
                assert client.post("/api/logout", headers=headers).is_success
            assert client.get("/api/session").status_code == 401


def test_workspace_profile_reuses_validation_and_preserves_login(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/workspaces/3/profile"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column street_address text,
                add column position_title text, add column s_number text, add column city text,
                add column state text, add column zip_code text;
            update public.app_users set s_number='S123' where id=4;
        """)
    data = {"first_name": "Fixture", "last_name": "Updated", "position_title": "Operations",
            "s_number": "s 214", "street_address": "123 Fixture Ave", "city": "Dayton", "state": "oh", "zip_code": "45402"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(endpoint.replace("/3/", "/4/")).status_code == 403
        assert client.post(endpoint.replace("/3/", "/4/"), headers=headers, json=data).status_code == 403
        assert client.post(endpoint, json=data).status_code == 403
        assert client.post(endpoint, headers=headers, json={**data, "s_number": "s 123"}).status_code == 400
        assert client.post(endpoint, headers=headers, json={**data, "state": "O"}).status_code == 400
        saved = client.post(endpoint, headers=headers, json={**data, "email": "ignored@example.test", "account_role": "Admin"})
        assert saved.is_success, saved.text
        profile = client.get(endpoint).json()
        assert (profile["email"], profile["s_number"], profile["state"]) == ("member@example.test", "S214", "OH")
        assert client.get("/api/session").json()["user"] == {"id": 3, "name": "Fixture Updated", "role": "User"}
        assert client.post("/api/logout", headers=headers).is_success
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.get(endpoint).json()["street_address"] == "123 Fixture Ave"
        assert client.post(endpoint, headers=headers, json={**data, "position_title": "Field Operations"}).is_success
        assert client.get(endpoint).json()["position_title"] == "Field Operations"
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update public.app_users set first_name='Fixture', last_name='Updated' where id in (2,4)")
        labels = {row["id"]: row["name"] for row in client.get("/api/session").json()["workspaces"]}
        assert labels["2"] == "Fixture Updated · manager" and labels["3"] == "Fixture Updated · member"
        assert "4" not in labels
        assert client.post("/api/logout", headers=headers).is_success
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get("/api/session").json()["workspaces"] == [{"id": "3", "name": "Fixture Updated"}]


def test_manager_claims_guard_scope_addresses_and_hierarchy(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/employee-claims"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column street_address text;
            update public.app_users set street_address='Fixture private address' where id=4;
        """)
    with TestClient(create_app(), base_url=origin) as manager, TestClient(create_app(), base_url=origin) as admin, TestClient(create_app(), base_url=origin) as member:
        for client, user in ((manager, "manager"), (admin, "admin"), (member, "member")):
            assert client.post("/api/login", headers=headers, json={"identifier": user, "password": "test-password"}).is_success
        assert member.get(path).status_code == 403
        assert member.post(path + "/4", headers=headers, json={"action": "claim"}).status_code == 403
        assert "Fixture private address" not in manager.get(path).text
        assert "Fixture private address" in admin.get(path).text
        assert manager.post(path + "/4", json={"action": "claim"}).status_code == 403
        assert manager.post(path + "/2", headers=headers, json={"action": "claim"}).status_code == 409
        assert manager.post(path + "/5", headers=headers, json={"action": "claim"}).status_code == 409
        assert manager.post(path + "/4", headers=headers, json={"action": "claim"}).is_success
        assert "Fixture private address" in manager.get(path).text
        assert manager.get("/api/workspaces/4/dashboard").is_success
        assert admin.post(path + "/4", headers=headers, json={"action": "release"}).status_code == 409
        override = "/api/admin/accounts/4"
        remove = {"action": "remove_manager", "expected_manager": 2}
        assert manager.post(override, headers=headers, json=remove).status_code == 403
        assert admin.post(override, headers=headers, json={**remove, "expected_manager": 1}).status_code == 409
        assert manager.get("/api/workspaces/4/dashboard").is_success
        assert admin.post(override, headers=headers, json=remove).is_success
        assert manager.get("/api/workspaces/4/dashboard").status_code == 403
        assert "Fixture private address" not in manager.get(path).text
        assert manager.post(path + "/4", headers=headers, json={"action": "claim"}).is_success
        assert manager.post(path + "/4", headers=headers, json={"action": "release"}).is_success
        assert manager.get("/api/workspaces/4/dashboard").status_code == 403
        assert manager.post(path + "/1", headers=headers, json={"action": "claim"}).is_success
        assert admin.get("/api/session").json()["user"]["role"] == "Admin"
        assert admin.post(path + "/2", headers=headers, json={"action": "claim"}).status_code == 409
        assert manager.post(path + "/1", headers=headers, json={"action": "release"}).is_success


def test_employee_pmt_transfer_preview_export_and_apply(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-profile/1/pmt-transfer"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.employees set home_latitude=40.1, home_longitude=-82.4 where id=2;
            update fp_member.schedule_items set schedule_date=current_date + 30 where id=1;
            insert into fp_member.pmt_schedule_backlog (employee_id, store_id, cycle_start, status, created_at, updated_at)
            values (1, 1, current_date, 'Overdue', now(), now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.get(path, params={"mode": "unassigned"}).json()["rows"][0]["New Technician"] == "Unassigned"
        params = {"mode": "single", "split": "3"}
        preview = client.get(path, params=params).json()
        assert preview["rows"][0]["New Technician"] == "Second PMT"
        assert [run["id"] for run in preview["runs"]] == [1]
        assert client.get(path, params={**params, "mode": "split"}).json()["rows"][0]["New Technician"] == "Second PMT"
        exported = client.get(path, params={**params, "format": "xlsx"})
        workbook = load_workbook(BytesIO(exported.content))
        assert workbook.sheetnames == ["Transfer Summary", "Store Changes"]
        assert list(workbook["Store Changes"].values)[1][6] == "Second PMT"
        payload = {**params, "preview": preview["preview"], "reason": "Fixture territory transition"}
        assert client.post(path, headers=headers, json=payload).status_code == 409
        assert client.post(path, headers=headers, json={**payload, "mode": "unassigned", "confirm": True}).status_code == 409
        applied = client.post(path, headers=headers, json={**payload, "confirm": True})
        assert applied.is_success, applied.text
        assert applied.json() == {"stores_reassigned": 1, "stores_unassigned": 0,
                                  "future_items_transferred": 0, "backlog_transferred": 1}
    with api_environment.connect() as connection:
        assert tuple(connection.execute(text("select assigned_pmt_employee_id, assigned_brand_team_id from fp_member.stores where id=1")).one()) == (2, 1)
        assert connection.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1
        assert connection.scalar(text("select employee_id from fp_member.pmt_schedule_backlog where store_id=1")) == 2
        assert connection.scalar(text("select active from fp_member.employees where id=1")) is False
    with TestClient(create_app(), base_url=origin, headers=headers) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        undo = "/api/workspaces/3/undo"
        review = client.get(undo).json()
        assert review["label"] == "PMT territory redistributed"
        saved = client.post(undo, json={"version":review["version"], "confirmation":"UNDO"})
        assert saved.is_success, saved.text
    with api_environment.connect() as connection:
        assert tuple(connection.exec_driver_sql("select assigned_pmt_employee_id,assigned_brand_team_id from fp_member.stores where id=1").one()) == (1,1)
        assert connection.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1
        assert connection.scalar(text("select employee_id from fp_member.pmt_schedule_backlog where store_id=1")) == 1
        assert connection.scalar(text("select active from fp_member.employees where id=1")) is True


def test_employee_template_matches_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager
    import pandas as pd
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from starlette.testclient import TestClient
    from src import database, exports, imports, smart_import, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    def legacy_query(sql, params=None, **kwargs):
        with legacy_session() as session:
            return pd.read_sql_query(text(sql), session.connection(), params=params)

    def uploader(*args, **kwargs):
        stream = BytesIO(workbook)
        stream.name = "template.xlsx"
        return stream

    monkeypatch.setattr(database, "safe_query", legacy_query)
    monkeypatch.setattr(database, "session_scope", legacy_session)
    monkeypatch.setattr(database, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(exports, "download_table", lambda *args, **kwargs: None)
    monkeypatch.setattr(imports, "session_scope", legacy_session)
    monkeypatch.setattr(imports, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(smart_import, "load_saved_mappings", lambda: {})
    monkeypatch.setattr(st, "file_uploader", uploader)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "page_header", "section_header", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    base = "/api/workspaces/3/employee-import"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        workbook = client.get(base + "/template").content
        params = {"name": "template.xlsx"}
        response = client.post(base + "/preview", params=params, content=workbook, headers=headers)
        assert response.is_success, response.text
        preview = response.json()
        params.update(fingerprint=preview["fingerprint"])
        result = client.post(base + "/apply", params=params, headers=headers, content=workbook)
        assert result.is_success, result.text
        assert result.json()["created"] == 1

    legacy = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/2_Employees.py"), default_timeout=30)
    legacy.run()
    assert not legacy.exception
    next(button for button in legacy.button if button.label == "Import Employees").click().run()
    assert not legacy.exception and not legacy.error
    with legacy_session() as original, workspace_session(api_environment, "fp_member") as modern:
        sql = text("""
            select to_jsonb(e) - array['id', 'created_at', 'updated_at', 'team_id'] as employee, t.team_name
            from employees e left join teams t on t.id=e.team_id where e.employee_number='E1001'
        """)
        actual = modern.execute(sql).mappings().one()
        expected = original.execute(sql).mappings().one()
        assert actual == expected
        assert actual["employee"]["full_name"] == "Jane Tech" and actual["team_name"] == "Dallas PMT Team"


def test_employee_workbook_review_apply_and_patterns(api_environment, monkeypatch, tmp_path):
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app

    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    path = "/api/workspaces/3/employee-import"
    payload = b"Employee Name,Employee Number,Phone\nFixture Imported,E410,555-0141\nFixture Imported,E410,555-0141\n"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin}, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path + "/template").content.startswith(b"PK")
        params = {"name": "fixture.csv"}
        preview = client.post(path + "/preview", params=params, headers=headers, content=payload)
        assert preview.is_success, preview.text
        data = preview.json()
        assert data["identity_mapped"] and data["mapping"]["full_name"] == "Employee Name"
        assert any(row["Detected Column"] == "Employee Name" and row["Reason"] for row in data["detection"])
        assert data["summary"]["warnings"] + data["summary"]["must_fix"] == data["summary"]["needs_review"]
        duplicates = payload + b"Fixture Imported,E410,555-0141\n" * 99
        last = client.post(path + "/preview", params={**params, "page": 2}, headers=headers, content=duplicates).json()
        assert last["review_total"] == 101 and last["review_page"] == 2
        assert len(last["review"]) == 1 and last["review"][0]["Row Number"] == 102
        assert last["summary"]["needs_review"] == 0 and last["review"][0]["Severity"] == "Info"
        assert "Duplicate employee" in client.post(path + "/preview", headers=headers,
            params={**params, "format": "csv"}, content=payload).text
        pattern = {"name": "Fixture format", "mapping": data["mapping"]}
        assert client.post(path + "/patterns", headers={"Origin": origin}, json=pattern).json()["storage"] == "file"
        assert client.get(path + "/patterns").json() == {pattern["name"]: pattern["mapping"]}
        assert client.get(path.replace("employee-import", "store-import") + "/patterns").json() == {}
        migration = Path("database_migrations/react_employee_import_patterns.sql").read_text()
        with api_environment.begin() as connection:
            connection.exec_driver_sql(migration)
            connection.exec_driver_sql(migration)
        second = {"name": "Other mapping", "mapping": {"full_name": "Name"}}
        assert client.post(path + "/patterns", headers={"Origin": origin}, json=second).json()["storage"] == "database"
        (tmp_path / "fp_member").rename(tmp_path / "previous-deployment")
        assert client.get(path + "/patterns").json() == {pattern["name"]: pattern["mapping"], second["name"]: second["mapping"]}
        assert client.get(path.replace("employee-import", "store-import") + "/patterns").json() == {}
        assert client.get(path.replace("/3/", "/4/") + "/patterns").status_code == 403
        assert client.post(path.replace("/3/", "/4/") + "/patterns", headers={"Origin": origin}, json=second).status_code == 403
        params.update(sheet=data["sheet"], mapping=json.dumps(data["mapping"]), fingerprint=data["fingerprint"], default_role="PMT")
        assert client.post(path.replace("/3/", "/4/") + "/apply", params=params, headers=headers, content=payload).status_code == 403
        assert client.post(path + "/apply", params=params, headers=headers, content=payload.replace(b"E410", b"E411")).status_code == 409
        saved = client.post(path + "/apply", params=params, headers=headers, content=payload)
        assert saved.is_success, saved.text
        assert saved.json()["created"] == saved.json()["duplicates"] == 1
        registered = client.get("/api/workspaces/3/employee-register", params={"q": "555-0141"}).json()
        assert registered["total"] == 1 and registered["rows"][0]["role"] == "PMT"


def test_employee_workbook_geocoding_and_overwrite(api_environment, monkeypatch):
    import json
    from openpyxl import Workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    path = "/api/workspaces/3/employee-import"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set employee_number='E410', phone='original' where id=1;
            insert into fp_member.custom_city_anchors(city,state,latitude,longitude,active,created_at,updated_at)
            values ('dallas','TX',32.91,-96.81,true,now(),now());
        """)
    # No external geocoding. Exercise the real workspace anchor and isolate reverse lookups.
    monkeypatch.setattr("src.geocoding.urlopen", lambda *a, **kw: pytest.fail("Unexpected network request"))
    monkeypatch.setattr("src.imports.reverse_geocode_coordinates", lambda lat, lon: {
        "address": "Fixture address", "zip": "75001", "city": "Dallas", "state": "TX"})
    workbook = Workbook()
    workbook.active.append(["Employee Name","Employee Number","Phone","Home City","Home State","Home Latitude","Home Longitude",
                            "Truck Number","Hire Date","Monthly PMT Store Target","Notes"])
    workbook.active.append(["Field Technician","E410","replacement","Dallas","TX",None,None,"T11","2024-05-01","8","Sample"])
    workbook.active.append(["Another Tech","E420","other","Dallas","TX",32.1,-96.9])
    buffer = BytesIO()
    workbook.save(buffer)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin":origin}, json={"identifier":"member","password":"test-password"}).is_success
        params = {"name":"employees.xlsx"}
        content = buffer.getvalue()
        review = client.post(path + "/preview", params=params, headers=headers, content=content).json()
        params.update(sheet=review["sheet"], mapping=json.dumps(review["mapping"]), fingerprint=review["fingerprint"],
                      default_role="PMT", geocode="true")
        from src import react_api
        read_file = react_api.read_file

        async def change_area(request, limit):
            uploaded = await read_file(request, limit)
            with api_environment.begin() as conn:
                conn.exec_driver_sql("update public.app_users set manager_user_id=null where id=3")
            return uploaded

        assert client.post("/api/login", headers={"Origin":origin}, json={"identifier":"manager","password":"test-password"}).is_success
        with monkeypatch.context() as patch:
            patch.setattr(react_api, "read_file", change_area)
            assert client.post(path + "/apply", params=params | {"mode":"overwrite"}, headers=headers, content=content).status_code == 403
        with api_environment.connect() as conn:
            assert conn.scalar(text("select phone from fp_member.employees where id=1")) == "original"
            assert not conn.scalar(text("select count(*) from fp_member.employees where employee_number='E420'"))
        assert client.post("/api/login", headers={"Origin":origin}, json={"identifier":"member","password":"test-password"}).is_success
        for mode, phone in [("fill_missing","original"),("overwrite","replacement")]:
            result = client.post(path + "/apply", params=params | {"mode":mode}, headers=headers, content=content)
            assert result.is_success, result.text
            counts = result.json()
            assert counts["home_coordinates_geocoded"] == int(mode == "fill_missing")
            assert counts["home_addresses_from_coordinates"] == (2 if mode == "fill_missing" else 0)
            with api_environment.connect() as conn:
                assert conn.exec_driver_sql("""
                    select phone, home_latitude, home_longitude, home_zip, role from fp_member.employees
                    where employee_number in ('E410','E420') order by employee_number
                """).all() == [(phone,32.91,-96.81,"75001","PMT"), ("other",32.1,-96.9,"75001","PMT")]
                assert conn.scalar(text("select count(*) from fp_member.undo_snapshots where action_label='Employee workbook import'")) == (1 if mode == "fill_missing" else 2)
                if mode == "overwrite":
                    assert conn.exec_driver_sql("select truck_number,hire_date,monthly_pmt_store_target,notes from fp_member.employees where id=1").one() == (
                        "T11", date(2024,5,1), 8, "Sample")


def test_directory_fields_filters_and_sort(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.record_dependencies import related_record_count
    from src.react_workflows import workspace_session
    from openpyxl import load_workbook

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set active=false, inactive_reason='Retired', phone='555-1234',
                truck_number='Unit 1', drop_ship_store_id=1 where id=1;
            update fp_member.stores set area='South', assigned_calibration_employee_id=1, notes='Inspect';
            insert into fp_member.stores (store_number,store_name,active,created_at,updated_at)
            select (50000+i)::text,'Example '||i,true,now(),now() from generate_series(1,35) i;
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        staff = path + "employee-register"
        stores = path + "store-register"
        assert client.get(staff, params={"sort": "role,phone"}).status_code == 400
        assert client.get(stores, params={"sort": "address", "direction": "invalid"}).status_code == 400
        row, = client.get(staff, params={"activity": "inactive", "q": "Retired"}).json()["rows"]
        with workspace_session(api_environment, "fp_member") as session:
            assert row["related_records_count"] == related_record_count(session, "employees", 1) > 0
        assert (row["phone"], row["truck_number"], row["drop_ship_store"]) == ("555-1234", "Unit 1", "101")
        item, = client.get(stores, params={"q": "South"}).json()["rows"]
        assert item["notes"] == "Inspect" and item["brand_team"] == "Existing BET team"
        assert item["assigned_calibration"] == "Field Technician"
        order = {"sort": "store_number", "direction": "desc"}
        first = client.get(stores, params=order).json()["rows"]
        second = client.get(stores, params={**order, "page": 2}).json()["rows"]
        numbers = [r["store_number"] for r in first + second]
        assert len(first) == 25 and numbers == sorted(set(numbers), reverse=True)
        workbook = client.get(stores, params={**order, "format": "xlsx"})
        assert [row[1] for row in list(load_workbook(BytesIO(workbook.content)).active.values)[1:]] == numbers


def test_employee_register_and_managed_exports_match_filters(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-register"
    managed = "/api/managed-employees"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.employees set phone='555-0199', drop_ship_store_id=1 where id=1;
            insert into fp_member.employees (full_name, role, team_id, active, created_at, updated_at)
            values ('Fixture BET Tech', 'Brand Enhancement', 1, true, now(), now());
            insert into fp_outside.employees (full_name, role, active, created_at, updated_at)
            values ('Outside PMT', 'PMT', true, now(), now());
        """)
    for user in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers, json={"identifier": user, "password": "test-password"}).is_success
            if user == "member":
                assert client.get(managed).status_code == 403
                assert client.get(path.replace("/3/", "/4/"), params={"format": "xlsx"}).status_code == 403
                filters = {"role": "PMT", "q": "555-0199"}
                assert [row["full_name"] for row in client.get(path, params=filters).json()["rows"]] == ["Field Technician"]
                assert client.get(path, params={"team": "Existing BET team"}).json()["total"] == 1
                response = client.get(path, params={**filters, "format": "xlsx"})
                heading, row = list(load_workbook(BytesIO(response.content)).active.values)
                assert dict(zip(heading, row))["drop_ship_store"] == "101"
            else:
                result = client.get(managed, params={"role": "PMT"}).json()
                assert result["totals"]["pmt"] == (2 if user == "manager" else 3)
                assert result["total"] == (2 if user == "manager" else 3)
                exported = client.get(managed, params={"role": "Brand Enhancement", "format": "csv"})
                assert "Fixture BET Tech" in exported.text and "Field Technician" not in exported.text


def test_employee_status_preserves_history_and_independent_assignments(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-profile/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        employee = client.get(path).json()["employee"]
        assert employee["assignment_count"] == 1
        request = {"active": False, "version": employee["updated_at"], "reason": "Fixture turnover",
                   "unassign": True, "assignment_count": 1, "assignment_version": employee["assignment_version"]}
        assert client.post(path.replace("/3/", "/4/") + "/status", headers=headers, json=request).status_code == 403
        assert client.post(path + "/status", headers=headers, json=request).status_code == 400
        assert client.post(path + "/status", headers=headers, json={**request, "confirm_unassign": True, "assignment_count": 0}).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.stores (store_number,active,assigned_pmt_employee_id,created_at,updated_at)
                                    values ('4700',false,1,now(),now())""")
        assert client.post(path + "/status", headers=headers, json={**request, "confirm_unassign": True}).status_code == 409
        profile = client.get(path).json()["employee"]
        assert profile["assignment_count"] == profile["inactive_store_count"] == 1
        request["assignment_version"] = profile["assignment_version"]
        changed = client.post(path + "/status", headers=headers, json={**request, "confirm_unassign": True})
        assert changed.is_success and changed.json()["cleared"] == 2
        inactive = client.get("/api/workspaces/3/directory/employees", params={"activity": "inactive"}).json()
        assert [row["full_name"] for row in inactive["rows"]] == ["Field Technician"]
        employee = client.get(path).json()["employee"]
        assert employee["inactive_reason"] == "Fixture turnover"
        assert employee["related_records_count"] > 0
        deletion = {"confirmation": "DELETE", "version": employee["updated_at"]}
        assert client.request("DELETE", path, headers=headers, json=deletion).status_code == 409
        assert client.post(path + "/status", headers=headers,
                           json={"active": True, "version": employee["updated_at"]}).is_success
        assert client.get(path).json()["employee"]["inactive_reason"] == ""
        create_path = path.rsplit("/", 1)[0]
        created = client.post(create_path, headers=headers, json={"first_name": "Disposable record",
                             "role": "Calibration", "active": False})
        assert created.is_success, created.text
        disposable = f'{create_path}/{created.json()["id"]}'
        profile = client.get(disposable).json()["employee"]
        assert profile["related_records_count"] == 0
        deletion = {"confirmation": "DELETE", "version": profile["updated_at"]}
        assert client.request("DELETE", disposable.replace("/3/", "/4/"), headers=headers, json=deletion).status_code == 403
        assert client.request("DELETE", disposable, headers=headers, json={**deletion, "confirmation": "Delete"}).status_code == 400
        assert client.request("DELETE", disposable, headers=headers, json=deletion).is_success
        assert client.get(disposable).status_code == 404
    with api_environment.connect() as connection:
        record = connection.execute(text("select assigned_pmt_employee_id, assigned_brand_team_id from fp_member.stores where id=1")).one()
        assert tuple(record) == (None, 1)
        assert connection.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1


def test_employee_inactivation_matches_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager
    import pandas as pd
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import database, exports, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_outside.teams(team_name,team_type,active,created_at,updated_at)
            values ('Existing BET team','Brand Enhancement',true,now(),now());
            insert into fp_outside.employees(full_name,role,active,created_at,updated_at)
            values ('Field Technician','PMT',true,now(),now());
            update fp_outside.stores set assigned_brand_team_id=1, assigned_pmt_employee_id=1;
        """)

    @contextmanager
    def legacy_session(*args, **kwargs):
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    def legacy_query(sql, params=None, **kwargs):
        with legacy_session() as session:
            return pd.read_sql_query(text(sql), session.connection(), params=params)

    monkeypatch.setattr(database, "safe_query", legacy_query)
    monkeypatch.setattr(database, "session_scope", legacy_session)
    monkeypatch.setattr(database, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(exports, "download_table", lambda *args, **kwargs: None)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "page_header", "section_header", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    legacy = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/2_Employees.py"), default_timeout=30).run()
    assert not legacy.exception
    legacy.radio(key="employee_deactivation_unassign_stores").set_value("Yes")
    next(field for field in legacy.text_input if field.label == "Inactive reason" and not field.key).input("Fixture exit")
    next(button for button in legacy.button if button.label == "Mark Selected Employee Inactive").click().run()
    assert not legacy.exception

    def check(active):
        sql = text("""select e.active, e.inactive_reason, s.assigned_pmt_employee_id, s.assigned_brand_team_id
                      from employees e cross join stores s where e.id=1 and s.id=1""")
        with legacy_session() as original, workspace_session(api_environment, "fp_member") as modern:
            assert original.execute(sql).one() == modern.execute(sql).one() == (
                active, "" if active else "Fixture exit", None, 1)

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-profile/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        profile = client.get(path).json()["employee"]
        request = {"active": False, "version": profile["updated_at"], "reason": "Fixture exit",
                   "unassign": True, "confirm_unassign": True, "assignment_count": 1,
                   "assignment_version": profile["assignment_version"]}
        assert client.post(path + "/status", headers=headers, json=request).is_success
        check(False)
        next(button for button in legacy.button if button.label == "Reactivate Employee").click().run()
        assert not legacy.exception
        version = client.get(path).json()["employee"]["updated_at"]
        assert client.post(path + "/status", headers=headers, json={"active": True, "version": version}).is_success
        check(True)


def test_employee_teams_create_edit_and_scope(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-teams"
    payload = {"team_name": "Fixture Crew", "team_type": "Brand Enhancement", "city": "Dayton", "state": "OH", "notes": "Test team"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=payload).status_code == 403
        assert client.post(path, json=payload).status_code == 403
        saved = client.post(path, headers=headers, json=payload)
        assert saved.is_success, saved.text
        identifier = saved.json()["id"]
        row = next(row for row in client.get(path).json()["rows"] if row["id"] == identifier)
        assert row["active"] is True and row["notes"] == "Test team"
        assert client.post(path, headers=headers, json=payload).status_code == 409
        update = {**payload, "version": row["updated_at"], "city": "Toledo"}
        assert client.patch(f"{path}/{identifier}", headers=headers, json=update).is_success
        assert client.patch(f"{path}/{identifier}", headers=headers, json=update).status_code == 409
        assert next(row for row in client.get(path).json()["rows"] if row["id"] == identifier)["city"] == "Toledo"
        options = client.get("/api/workspaces/3/employee-profile").json()["teams"]
        assert {"value": str(identifier), "label": "Fixture Crew"} in options
    with api_environment.connect() as connection:
        assert connection.scalar(text("select assigned_brand_team_id from fp_member.stores where id=1")) == 1


def test_calibration_scheduler_team_and_area(api_environment):
    from starlette.testclient import TestClient
    from src.maps import stable_color
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-teams"
    fields = dict(calibration_area=True, team_type="Calibration", team_name="South",
                  city="Austin", state="tx", notes="Preserve")
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=fields).status_code == 403
        for invalid in (dict(city=""), dict(state="22"), dict(team_type="PMT")):
            assert client.post(path, headers=headers, json={**fields, **invalid}).status_code == 400
        team_id = client.post(path, headers=headers, json=fields).json()["id"]
        def team(key):
            return next(row for row in client.get(path).json()["rows"] if row["id"] == key)
        assert client.patch(path + "/1", headers=headers, json=dict(fields, version=team(1)["updated_at"])).status_code == 400
        with api_environment.begin() as c:
            area = c.execute(text("select color, home_base from fp_member.map_areas where team_id=:id"), dict(id=team_id)).one()
            assert area == (stable_color("South"), "Austin, TX")
            c.execute(text("update fp_member.teams set active=false where id=:id"),dict(id=team_id))
            c.execute(text("update fp_member.map_areas set color='#FF3300', team_members='[2]' where team_id=:id"),dict(id=team_id))
        changes = dict(fields, city="Dallas", notes="", version=team(team_id)["updated_at"])
        url = f"{path}/{team_id}"
        assert client.patch(url, headers=headers, json=changes).status_code == 400
        changes["reactivate"] = True
        assert client.patch(url, headers=headers, json=changes).is_success
        assert client.patch(url, headers=headers, json=changes).status_code == 409
        assert team(team_id)["active"] and team(team_id)["notes"] == "Preserve"
        with api_environment.connect() as c:
            assert c.execute(text("select home_base, color, team_members from fp_member.map_areas where team_id=:id"),
                             dict(id=team_id)).one() == ("Dallas, TX", "#FF3300", "[2]")


def test_schedule_undo_legacy_round_trip(api_environment, monkeypatch):
    from src import database
    from src.react_undo import track_schedule_changes
    from src.models import ScheduleItem
    from src.react_workflows import workspace_session

    with workspace_session(api_environment, "fp_member") as session:
        track_schedule_changes(session, "Schedule edit")
        session.get(ScheduleItem, 1).completion_notes = "Updated"
        session.commit()
    monkeypatch.setattr(database, "ensure_workspace_schema", lambda: "fp_member")
    monkeypatch.setattr(database, "get_database_url", lambda: "fixture")
    monkeypatch.setattr(database, "get_engine", lambda *a, **k: api_environment)
    monkeypatch.setattr(database, "ensure_undo_table", lambda engine: None)
    context = {"authenticated_account_slug": "manager", "effective_account_slug": "outside",
               "authenticated_user_id": 2, "effective_user_id": 3}
    monkeypatch.setattr(database, "get_effective_account_context", lambda: context)
    assert not database.restore_latest_undo_snapshot()[0]
    context["effective_account_slug"] = "member"
    assert not database.restore_latest_undo_snapshot(expected_id=99)[0]
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update public.app_users set manager_user_id=null where id=3")
    assert not database.restore_latest_undo_snapshot()[0]
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update public.app_users set manager_user_id=2 where id=3")
    assert database.restore_latest_undo_snapshot()[0]
    with api_environment.connect() as conn:
        assert conn.scalar(text("select completion_notes from fp_member.schedule_items where id=1")) is None
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
        assert conn.scalar(text("select count(*) from fp_member.audit_log where description like 'manager reversed%'")) == 1
    with api_environment.begin() as conn:
        conn.exec_driver_sql("set local search_path to fp_member")
        database.write_undo_snapshot(conn, ["stores"], "Admin record deletion")
        conn.exec_driver_sql("update stores set store_name='Edited'")
    for slug, key in [('manager',2), ('member',3), ('disabled',5), ('outside',4)]:
        context.update(authenticated_account_slug=slug, authenticated_user_id=key)
        assert not database.restore_latest_undo_snapshot()[0]
    with api_environment.connect() as conn:
        assert conn.scalar(text("select store_name from fp_member.stores")) == "Edited"
    context.update(authenticated_account_slug="admin", authenticated_user_id=1)
    assert database.restore_latest_undo_snapshot()[0]
    with api_environment.connect() as conn:
        assert conn.scalar(text("select store_name from fp_member.stores")) == "Member store"
        assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 1
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""insert into fp_member.undo_snapshots
            (action_label, table_names, snapshot_json, created_at)
            values ('PM work order upload','pm_work_order_snapshots','{"pm_work_order_snapshots":[]}',now())""")
    assert database.restore_latest_undo_snapshot() == (
        False, "This older undo point lacks upload history. Nothing was changed.")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.pm_work_order_snapshots")) == 2
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1


def test_undo_keeps_legacy_landscaping_links(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.database import write_undo_snapshot

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with api_environment.begin() as c:
        c.exec_driver_sql("set local search_path to fp_member")
        write_undo_snapshot(c, ["stores"], "Store import")
        c.exec_driver_sql("""
            insert into stores(id,store_number,active,created_at,updated_at) values(91,'91',true,now(),now());
            insert into store_landscaping_assignments(store_id,active,created_at,updated_at) values(91,true,now(),now());
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        review = client.get(path).json()
        response = client.post(path, json={"version":review["version"], "confirmation":"UNDO"})
        assert response.status_code == 409 and "Linked records" in response.text
        assert client.get(path).json()["version"] == review["version"]


def test_undo_circular_store_and_employee_references(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.database import write_undo_snapshot

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        with api_environment.begin() as c:
            c.exec_driver_sql("set local search_path to fp_member")
            write_undo_snapshot(c, ["employees","stores"], "Before pair")
            c.exec_driver_sql("""
                insert into employees(id,full_name,active,created_at,updated_at) values(50,'Circular',true,now(),now());
                insert into stores(id,store_number,assigned_pmt_employee_id,active,created_at,updated_at)
                values(50,'45001',50,true,now(),now());
                update employees set drop_ship_store_id=50 where id=50;
            """)
            write_undo_snapshot(c, ["employees","stores"], "With pair")
            c.exec_driver_sql("update employees set drop_ship_store_id=null where id=50; delete from stores where id=50; delete from employees where id=50")
        for expected in (1,0):
            review = client.get(path).json()
            response = client.post(path, json={"version":review["version"], "confirmation":"UNDO"})
            assert response.is_success, response.text
            with api_environment.connect() as c:
                assert c.scalar(text("""select count(*) from fp_member.employees e join fp_member.stores s
                    on e.drop_ship_store_id=s.id and s.assigned_pmt_employee_id=e.id where e.id=50""")) == expected
                assert c.scalar(text("select count(*) from fp_member.employees where id=50")) == expected
                assert c.scalar(text("select count(*) from fp_member.stores where id=50")) == expected


def test_account_and_mapping_session_revocation_at_commit(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src import react_api

    origin = "https://field-planner.example.test"
    profile = {"first_name":"Fixture", "last_name":"Updated", "position_title":"Operations",
               "s_number":"S214", "street_address":"123 Fixture Ave", "city":"Dayton", "state":"OH","zip_code":"45402"}
    cases = [
        ("admin", "admin_actor", "/api/admin/accounts/3", {"action":"deactivate"}),
        ("manager", "claims_actor", "/api/employee-claims/4", {"action":"claim"}),
        ("manager", "workspace_context", "/api/workspaces/3/profile", profile),
    ]
    for kind in ("employee", "store"):
        route = f"/api/workspaces/3/{kind}-import/patterns"
        cases.extend(("member", "workspace_context", route + suffix, {}) for suffix in ("", "/recover"))
    for user, guard, path, payload in cases:
        with TestClient(react_api.create_app(), base_url=origin, headers={"Origin":origin}) as client:
            assert client.post("/api/login", json={"identifier":user, "password":"test-password"}).is_success
            original = getattr(react_api, guard)

            def expire(request):
                result = original(request)
                with api_environment.begin() as conn:
                    conn.execute(text("delete from public.fp_react_sessions where user_id = "
                                      "(select id from public.app_users where username=:user)"), {"user":user})
                return result

            with monkeypatch.context() as patch:
                patch.setattr(react_api, guard, expire)
                assert client.post(path, json=payload).status_code == 401, path
    with api_environment.connect() as conn:
        assert conn.scalar(text("select active from public.app_users where id=3")) == 1
        assert conn.scalar(text("select first_name from public.app_users where id=3")) == "member"
        assert conn.scalar(text("select manager_user_id from public.app_users where id=4")) is None


def test_operational_write_authorization_in_transaction(api_environment, monkeypatch):
    """Revoke the actor's access immediately after the initial workspace selection."""
    from starlette.testclient import TestClient
    from src import react_api

    origin = "https://field-planner.example.test"
    original = react_api.workspace_context
    manager_actions = {
        "attendance": {}, "site-visits/complete": {},
        "site-visits/plan": {"start":"2027-01-04","visits_per_day":1,"days":1,"workdays":["Monday"]},
        "operations/followups/options/vendor": {"value":"Do not create"},
        "operations/deferred/schedule/assign": {}, "operations/deferred/schedule/complete": {},
        "employee-teams": {}, "employee-profile": {}, "employee-profile/1/status": {},
        "employee-profile/1/pmt-transfer": {}, "employee-homes/1": {}, "stores": {},
        "map/rebalance": {"apply":True}, "map/assign": {}, "bet-services": {}, "landscaping/1": {},
        "dashboard/stop-removal": {"action":"remove","id":1,"confirmation":"DELETE"},
        "pmt-carryover/records/1": {}, "bet-planning/publish": {}, "calibration-planning/publish": {},
        "bet-published/1/state": {"confirm":True}, "bet-published/1/stops/1": {},
        "bet-published/1/delete": {"confirmation":"DELETE"}, "calibration-published/1/1": {},
        "calibration-published/1/delete": {"confirmation":"DELETE"},
        "calibration-published/1/push": {"confirm":True},
        "work-orders/duration-rules": {"rule_name":"Do not create"},
    }
    for action in ("save", "archive-outside", "delete-plan", "apply-add", "apply-rebuild",
                   "resolve-conflicts", "apply-route"):
        manager_actions["pmt-manage/1/" + action] = {}
    for action in ("targets", "save-locations", "rotation-save", "rotation-edit", "apply-priority",
                   "publish-new-cycle", "publish-replace-unfinished", "publish-add-missing"):
        manager_actions["pmt-planning/" + action] = {}
    admin_actions = {
        "settings/folders": {"confirmed":True},
        "settings/maintenance": {"confirmed":True}, "settings/sample":{"action":"stores","confirmation":"IMPORT"},
        "settings/anchors/save": {}, "settings/wipe":{"confirmation":"WIPE","acknowledged":True,"password":"test-password"},
    }
    base = "/api/workspaces/3/"
    for user, actions in (("manager", manager_actions), ("admin", admin_actions)):
        def revoke(request):
            context = original(request)
            with api_environment.begin() as other:
                if user == "manager":
                    other.exec_driver_sql("update public.app_users set manager_user_id=null where id=3")
                else:
                    other.exec_driver_sql("update public.app_users set account_role='User' where id=1")
            return context

        with TestClient(react_api.create_app(), base_url=origin, headers={"Origin":origin}) as client:
            assert client.post("/api/login", json={"identifier": user, "password":"test-password"}).is_success
            for route, payload in actions.items():
                with monkeypatch.context() as patch:
                    patch.setattr(react_api, "workspace_context", revoke)
                    response = client.post(base + route, json=payload)
                assert response.status_code == 403, (route, response.status_code)
                with api_environment.begin() as conn:
                    conn.exec_driver_sql("update public.app_users set manager_user_id=2 where id=3")
                    conn.exec_driver_sql("update public.app_users set account_role='Admin' where id=1")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
        assert conn.scalar(text("select count(*) from fp_member.site_visits")) == 0
        assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 1


def test_workspace_undo_authorization_at_write(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src import react_api
    from src.database import write_undo_snapshot

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/undo"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("set local search_path to fp_member")
        write_undo_snapshot(conn, ["stores"], "Store edit")
        conn.exec_driver_sql("update stores set store_name='Keep me' where id=1")
    original = react_api.workspace_context
    with TestClient(react_api.create_app(), base_url=origin) as client:
        for change, expected in (
            ("update public.app_users set manager_user_id=null where id=3", 403),
            ("update public.app_users set account_role='User' where id=2", 403),
            ("update public.app_users set active=0 where id=2", 401),
            ("delete from public.fp_react_sessions where user_id=2", 401),
        ):
            assert client.post("/api/login", headers=headers,
                               json={"identifier": "manager", "password": "test-password"}).is_success
            body = {"version": client.get(path).json()["version"], "confirmation": "UNDO"}

            def after_access_check(request):
                context = original(request)
                with api_environment.begin() as other:
                    other.exec_driver_sql(change)
                return context

            with monkeypatch.context() as patch:
                patch.setattr(react_api, "workspace_context", after_access_check)
                assert client.post(path, headers=headers, json=body).status_code == expected
            with api_environment.begin() as conn:
                assert conn.scalar(text("select store_name from fp_member.stores where id=1")) == "Keep me"
                assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
                conn.exec_driver_sql("update public.app_users set manager_user_id=2 where id=3")
                conn.exec_driver_sql("update public.app_users set account_role='Manager',active=1 where id=2")
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "manager", "password": "test-password"}).is_success
        assert client.post(path, headers=headers, json=body).is_success
        with api_environment.connect() as conn:
            assert conn.scalar(text("select store_name from fp_member.stores where id=1")) == "Member store"


def test_workspace_undo_review_and_protection(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.database import write_undo_snapshot

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.get(path).status_code == 401
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.get(path).json() == {"available": False}
        with api_environment.begin() as conn:
            conn.exec_driver_sql("set local search_path to fp_member")
            write_undo_snapshot(conn, ["employees", "teams", "stores"], "Fixture change")
            conn.exec_driver_sql("""
                update employees set notes='New' where id=1;
                delete from employees where id=2;
                insert into teams(team_name,team_type,active,created_at,updated_at)
                values ('New PMT','PMT',true,now(),now());
                update stores set assigned_pmt_team_id=2;
            """)
        preview = client.get(path).json()
        assert preview["tables"] == [
            dict(table="teams", restore=0, update=0, remove=1),
            dict(table="employees", restore=1, update=1, remove=0),
            dict(table="stores", restore=0, update=1, remove=0)]
        assert "Field Technician" not in str(preview)
        payload = {"version": preview["version"], "confirmation": "UNDO"}
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), json=payload, headers=headers).status_code == 403
        assert client.post(path, json=dict(payload, confirmation=""), headers=headers).status_code == 400
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set notes='Changed' where id=1")
        assert client.post(path, json=payload, headers=headers).status_code == 409
        payload["version"] = client.get(path).json()["version"]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.uploaded_files
                (related_table,related_id,file_name,file_path_or_url,uploaded_at)
                values ('teams',2,'fixture','fixture',now())""")
        assert client.post(path, json=payload, headers=headers).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select notes from fp_member.employees where id=1")) == "Changed"
            conn.exec_driver_sql("delete from fp_member.uploaded_files where file_name='fixture'")
        result = client.post(path, json=payload, headers=headers)
        assert result.is_success, result.text
        assert client.post(path, json=payload, headers=headers).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("set local search_path to fp_member")
            assert conn.scalar(text("select notes from employees where id=1")) is None
            assert conn.scalar(text("select count(*) from employees")) == 2
            assert conn.scalar(text("select count(*) from teams")) == 1
            assert conn.scalar(text("select count(*) from schedule_items")) == 1
            assert conn.scalar(text("select count(*) from audit_log where action_type='Workspace undo'")) == 1
            write_undo_snapshot(conn, ["teams"], "Admin record deletion")
        assert client.get(path).status_code == 403
        assert client.post(path, json=payload, headers=headers).status_code == 403


def test_missing_employee_homes(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/employee-homes"
    with api_environment.begin() as conn:
        conn.execute(text("update fp_member.employees set home_address='Example', home_latitude=null, active=(id=1)"))
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(base.replace("/3/", "/4/")).status_code == 403
        rows = client.get(base).json()["rows"]
        assert [r["id"] for r in rows] == [1]
        payload = dict(method="manual", latitude=39, longitude=-84, version=rows[0]["version"])
        path = base + "/1"
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=payload).status_code == 403
        assert client.post(path, headers=headers, json=dict(payload, latitude=91)).status_code == 400
        monkeypatch.setattr("src.react_employees.workspace_geocoder", lambda session: lambda *args, **kw:
                            (None, [{"Attempt": "Fixture", "Result": "Error: private exception"}]))
        failed = client.post(path, headers=headers, json=dict(payload, method="lookup"))
        assert failed.json() == {"saved": False, "attempts": [{"source": "Fixture", "result": "Lookup failed"}]}

        def delayed(*args, **kwargs):
            with api_environment.begin() as conn:
                conn.execute(text("update fp_member.employees set home_address='Changed' where id=1"))
            return {"latitude": 30, "longitude": -90}, []

        monkeypatch.setattr("src.react_employees.workspace_geocoder", lambda session: delayed)
        assert client.post(path, headers=headers, json=dict(payload, method="lookup")).status_code == 409
        payload["version"] = client.get(base).json()["rows"][0]["version"]
        assert client.post(path, headers=headers, json=payload).json()["saved"]
        assert client.get(base).json()["rows"] == []
        assert client.post(path, headers=headers, json=payload).status_code == 409
    with api_environment.connect() as conn:
        assert tuple(conn.execute(text("select home_latitude, home_longitude from fp_member.employees where id=1")).one()) == (39, -84)


def test_employee_profile_create_edit_and_validate_workspace_references(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/employee-profile"
    payload = {"first_name": "Fixture", "last_name": "Employee", "employee_number": "E200",
               "role": "Brand Enhancement", "team_id": "1", "drop_ship_store_id": "1",
               "phone": "555-0100", "hire_date": "2024-01-02", "home_city": "Dayton",
               "home_latitude": "39.76", "home_longitude": "-84.19", "monthly_pmt_store_target": "8"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=payload).status_code == 403
        options = client.get(path).json()
        assert options["teams"] == [{"value": "1", "label": "Existing BET team"}]
        assert client.post(path, headers=headers, json={**payload, "team_id": "99999"}).status_code == 400
        assert client.post(path, headers=headers, json={**payload, "monthly_pmt_store_target": "101"}).status_code == 400
        saved = client.post(path, headers=headers, json=payload)
        assert saved.is_success, saved.text
        assert client.post(path, headers=headers, json=payload).status_code == 409
        profile = path + "/" + str(saved.json()["id"])
        data = client.get(profile).json()["employee"]
        assert (data["drop_ship_store_id"], data["team_id"], data["monthly_pmt_store_target"]) == (1, 1, 8)
        assert (data["home_latitude"], data["hire_date"]) == (39.76, "2024-01-02")
        update = {**payload, "version": data["updated_at"], "phone": "555-0101", "active": False}
        assert client.patch(profile, headers=headers, json=update).is_success
        assert client.patch(profile, headers=headers, json=update).status_code == 409
        current = client.get(profile).json()["employee"]
        assert current["phone"] == "555-0101" and current["active"] is True


def test_map_technician_profiles(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.city_anchors import city_center_for

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3"
    profile = base + "/employee-profile"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.get("/api/workspaces/4/map?roster=pmt").status_code == 403
        assert client.get(base + "/map?roster=bet").status_code == 400
        roster = client.get(base + "/map?roster=pmt").json()
        assert [(r["technician"],r["assigned_stores"],r["scheduled_this_cycle"],r["unscheduled"]) for r in roster] == [
            ("Field Technician",1,1,0),("Second PMT",0,0,0)]
        assert client.get(base + "/map?roster=calibration").json() == []
        values = dict(first_name="New",last_name="Tech",role="Calibration",map_profile=True,base_city="Dallas",base_state="tx")
        assert client.post(profile, json=values | {"base_state":""}).status_code == 400
        created = client.post(profile, json=values)
        assert created.is_success, created.text
        assert client.post(profile, json=values).status_code == 409
        url = profile + "/" + str(created.json()["id"])
        current = client.get(url).json()["employee"]
        assert (current["base_latitude"],current["base_longitude"]) == city_center_for("Dallas","TX")
        assert client.patch(url,json=values | {"version":current["updated_at"],"base_city":"Houston"}).is_success
        updated = client.get(url).json()["employee"]
        assert (updated["base_latitude"],updated["base_longitude"]) == city_center_for("Houston","TX")
        assert client.get(base + "/map?roster=calibration").json()[0]["base_city"] == "Houston"
        assert client.post(profile,json={"first_name":"New PMT","role":"PMT","map_profile":True}).is_success
        with api_environment.connect() as c:
            assert c.scalar(text("select count(*) from fp_member.teams where team_name='New PMT' and team_type='PMT'")) == 1


def test_brand_area_team_management(api_environment):
    import json
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/map/brand-team"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.employees(full_name,role,active,created_at,updated_at)
            values ('BET One','Brand Enhancement',true,now(),now()),('BET Two','AFM',true,now(),now());
            update fp_member.stores set assigned_brand_employee_id=3, assigned_calibration_employee_id=2;
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        def roster():
            return client.get(base).json()["rows"]
        team, = roster()
        assert team["total"] == 1
        action = {"action": "create", "name": team["name"], "city": "Austin", "state": "tx",
                  "members": [3, 4], "base": "Austin", "color": "#DD3311", "version": team["version"]}
        assert client.post(base + "/1", json=action).status_code == 403
        assert client.get(base.replace("/3/", "/4/")).status_code == 403
        assert client.post(base.replace("/3/", "/4/") + "/1", headers=headers, json=action).status_code == 403
        assert client.post(base + "/1", headers=headers, json=dict(action, members=[1])).status_code == 400
        assert client.post(base + "/1", headers=headers, json=action).is_success
        assert client.post(base + "/1", headers=headers, json=action).status_code == 409
        with api_environment.connect() as conn:
            area = conn.execute(text("select team_members,home_base,color from fp_member.map_areas")).one()
            assert (json.loads(area[0]),area[1],area[2]) == ([3,4], "Austin", "#DD3311")
        document = client.get("/api/workspaces/3/map/export?scope=team&layer=bet&recipient=1")
        header, values = list(load_workbook(BytesIO(document.content)).active.values)
        record = dict(zip(header, values))
        assert record["brand_person"] == "BET One" and record["brand_area"] == "Existing BET team"
        export = "/api/workspaces/3/map/export?scope=employee&layer=bet&recipient="
        assert client.get(export.replace("/3/", "/4/") + "3").status_code == 403
        assert list(load_workbook(BytesIO(client.get(export + "3").content)).active.values) == [header, values]
        assert load_workbook(BytesIO(client.get(export + "4").content)).active.max_row == 1
        request = {"action":"retire","version":roster()[0]["version"]}
        assert client.post(base + "/1", headers=headers, json=request).status_code == 400
        assert client.post(base + "/1", headers=headers, json=dict(request, confirmation="DELETE")).is_success
        assert not roster()
        query = text("""select assigned_brand_team_id, assigned_brand_employee_id, assigned_pmt_employee_id,
                         assigned_calibration_employee_id from fp_member.stores where id=1""")
        with api_environment.connect() as conn:
            assert conn.execute(query).one() == (None,None,1,2)
            assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 1
        undo = "/api/workspaces/3/undo"
        assert client.post(undo, headers=headers, json={"version":client.get(undo).json()["version"],
                                                      "confirmation":"UNDO"}).is_success
        with api_environment.connect() as conn:
            assert conn.execute(query).one() == (1,3,1,2)
            assert conn.scalar(text("select active from fp_member.map_areas"))
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.teams(team_name,team_type,active,created_at,updated_at)
                values ('North','PMT',true,now(),now()),('North (Brand Enhancement)','Calibration',true,now(),now());
            """)
        created = client.post(base, headers=headers, json=dict(action, name="North"))
        assert created.is_success, created.text
        label = "North (Brand Enhancement 2)"
        target = next(row for row in roster() if row["name"] == label)
        endpoint = base + "/" + str(target["id"])
        assert client.post(endpoint, headers=headers, json={"action":"retire","version":target["version"],
                                                            "confirmation":"DELETE"}).is_success
        inactive, = client.get(base).json()["inactive"]
        restore = dict(action, name=label, action="reactivate", version=inactive["version"])
        assert client.post(endpoint, headers=headers, json=restore).is_success
        assert client.post(endpoint, headers=headers, json=restore).status_code == 409
        assert next(row for row in roster() if row["name"] == label)["total"] == 0
        empty_area = next(area for area in client.get("/api/workspaces/3/map").json()["areas"]
                          if area["team_id"] == target["id"])
        assert empty_area["team_name"] == label and empty_area["area_type"] == "Brand Enhancement"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.stores set assigned_pmt_team_id=(select id from fp_member.teams where team_name='North'),
                assigned_calibration_team_id=(select id from fp_member.teams where team_type='Calibration' limit 1)
                where store_number='101';
            """)
            for column, layer in (("assigned_pmt_team_id", "pmt"), ("assigned_calibration_team_id", "calibration")):
                assert conn.scalar(text(f"select {column} from fp_member.stores where store_number='101'")) is not None
        with api_environment.connect() as conn:
            for column, layer in (("assigned_pmt_team_id", "pmt"), ("assigned_calibration_team_id", "calibration")):
                recipient = conn.scalar(text(f"select {column} from fp_member.stores where store_number='101'"))
                url = f"/api/workspaces/3/map/export?scope=team&layer={layer}&recipient="
                assert load_workbook(BytesIO(client.get(url + str(recipient)).content)).active.max_row == 2
                assert load_workbook(BytesIO(client.get(url + "1").content)).active.max_row == 1
        with api_environment.connect() as conn:
            assert conn.scalar(text("select team_type from fp_member.teams where team_name='North'")) == "PMT"
            assert conn.execute(query).one() == (1,3,1,2)


def test_drawn_team_assignment(api_environment):
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into teams(team_name,team_type,city,state,active,created_at,updated_at)
            values ('South','Brand Enhancement','Dallas','TX',true,now(),now()),
                   ('North','PMT','Dallas','TX',true,now(),now()),
                   ('Calibration group','Calibration','Dallas','TX',true,now(),now());
            insert into map_areas(area_type,area_name,team_id,employee_id,geometry_json,active,created_at,updated_at)
            values ('PMT','North',3,2,'{}',true,now(),now());
            update stores set latitude=32.79, longitude=-96.8;
            insert into stores(store_number,latitude,longitude,active,created_at,updated_at)
            values ('202',32.96,-96.8,true,now(),now()), ('303',32.78,-96.8,true,now(),now()),
                   ('404',33.1,-96.8,true,now(),now()), ('505',34.1,-96.8,true,now(),now());
            update stores set service_type='Not Serviced' where id=4;
        """)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        draft = dict(action="drawing", layer="bet", team=2, count=1, visible=[1,2,3,4,5], extras=[5],
                     points=[[-97,32.70],[-97,33],[-96,33],[-96,32.70]], stretch=[10,0,0,0])

        def submit(workspace=3, **opts):
            versions = sorted(client.get("/api/workspaces/3/map").json()["stores"], key=lambda s:s["id"])
            draft["versions"] = [s["updated_at"] for s in versions]
            return client.post(f"/api/workspaces/{workspace}/map/auto", headers=headers, json={**draft, **opts})

        assert submit(workspace=4).status_code == 403
        assert submit(team=3).status_code == 400
        assert submit(stretch=[251]*4).status_code == 400
        assert submit(visible=[1,2,3]).status_code == 400
        assert submit(versions=[]).status_code == 409
        assert submit(points=[[0,0]]).status_code == 400
        assert submit(points=[[-96.8,32.78]], radius=500, stretch=[0]*4).json()["ids"] == [3,5]
        preview = submit().json()
        assert preview["ids"] == [3,5] and preview["added"] == 1
        assert preview["reasons"] == {"1":"Moving disabled","2":"Outside target","3":"Included",
                                      "4":"Not serviced","5":"Extra"}
        assert submit(apply=True, signature=preview["signature"]).status_code == 400
        assert submit(apply=True, confirm=True, move=True, signature=preview["signature"]).status_code == 409
        for layer, team in [("bet",2), ("pmt",3), ("calibration",4)]:
            opts = dict(layer=layer, team=team, move=True, count=None)
            plan = submit(**opts).json()
            assert plan["ids"] == [1,2,3,5]
            save = dict(**opts, apply=True, confirm=True, signature=plan["signature"])
            assert submit(**save).json() == {"saved":4}
            assert submit(**save).status_code == 409
        clear = submit(action="erase-outline").json()
        assert submit(action="erase-outline", apply=True, confirm=True, signature=clear["signature"]).is_success
    with api_environment.connect() as conn:
        assert conn.execute(text("""select assigned_pmt_employee_id,assigned_pmt_team_id,assigned_brand_team_id,
            assigned_calibration_team_id from fp_member.stores where id=1""")).one() == (2,3,2,4)
        assert conn.scalar(text("select assigned_brand_team_id from fp_member.stores where id=4")) is None
        assert json.loads(conn.scalar(text("select geometry_json from fp_member.map_areas where team_id=2")))["coordinates"] == [[]]


def test_team_auto_assignment_and_clear(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            set local search_path to fp_member;
            insert into teams(team_name,team_type,city,state,active,created_at,updated_at)
            values ('South','Brand Enhancement','Houston','TX',true,now(),now()),
                   ('North','PMT','Dallas','TX',true,now(),now());
            insert into map_areas(area_type,area_name,team_id,employee_id,geometry_json,active,created_at,updated_at)
            values ('PMT','North',3,2,'{}',true,now(),now());
            update stores set latitude=32.78, longitude=-96.8;
            insert into stores(store_number,latitude,longitude,active,created_at,updated_at)
            values ('202',29.76,-95.37,true,now(),now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success

        def submit(layer="bet", workspace=3, **opts):
            return client.post(f"/api/workspaces/{workspace}/map/auto", headers=headers,
                               json={"layer":layer, **opts})

        assert submit(workspace=4, action="options").status_code == 403
        assert submit(teams=[3]).status_code == 400
        assert submit(teams=[1,2]).status_code == 400
        first = submit(action="options").json()["teams"][0]
        fix = dict(action="anchor", team=1, city="Dallas", state="TX", apply=True, confirm=True, version=first["version"])
        assert submit(**fix).is_success
        assert submit(**fix).status_code == 409
        assert [r["target"] for r in submit(teams=[1,2]).json()["rows"]] == [1,2]
        opts = dict(teams=[1,2], moves={"1":2})
        preview = submit(**opts).json()
        assert submit(teams=[1,2], apply=True, confirm=True, signature=preview["signature"]).status_code == 409
        assert submit(**opts, apply=True, confirm=True, signature=preview["signature"]).json() == {"updated":2}
        with api_environment.connect() as c:
            assert c.execute(text("select assigned_brand_team_id, assigned_pmt_employee_id from fp_member.stores order by id")).all() == [(2,1),(2,None)]
        pmt = submit("pmt", teams=[3]).json()
        assert submit("pmt", teams=[3], apply=True, confirm=True, signature=pmt["signature"]).is_success
        clear = submit(action="clear").json()
        assert clear["stores"] == 2
        removal = dict(action="clear", apply=True, confirm=True, signature=clear["signature"])
        assert submit(**removal).status_code == 409
        assert submit(**removal, text="CLEAR").json() == {"updated":2}
        assert submit(**removal, text="CLEAR").status_code == 409
        with api_environment.connect() as c:
            assert c.execute(text("select assigned_brand_team_id, assigned_pmt_employee_id from fp_member.stores")).all() == [(None,2),(None,2)]
            assert c.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == 2
            assert c.scalar(text("select count(*) from fp_member.map_areas where active")) == 1


def test_calibration_prepare_matches_legacy(api_environment):
    import ast
    from contextlib import contextmanager
    import json
    import re
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.react_workflows import workspace_session
    from src.maps import stable_color
    from src.models import Employee, MapArea, Team
    from src.territory_assignments import GROUPS

    with api_environment.begin() as c:
        for schema in ("fp_member", "fp_outside"):
            c.exec_driver_sql(f"""
                set local search_path to {schema};
                insert into employees(full_name,role,base_city,base_state,home_city,home_state,active,created_at,updated_at)
                values ('North','Calibration','New   Town','tx','Houston','TX',true,now(),now()),
                       ('South','Calibration',null,null,null,null,true,now(),now());
            """)

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    path = Path(__file__).resolve().parents[1] / "pages/4_Map_Center.py"
    module = ast.parse(path.read_text(encoding="utf-8-sig"))
    module.body = [node for node in module.body if isinstance(node, ast.FunctionDef)
                   and node.name in {"clean_person_name", "sync_calibration_technician_areas"}]
    context = dict(session_scope=legacy_session, Employee=Employee, Team=Team, MapArea=MapArea,
                   stable_color=stable_color, GROUPS=GROUPS, json=json, re=re)
    exec(compile(module, str(path), "exec"), context)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/workspaces/3/map/split"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        for expected in (1, 2):
            if expected == 2:
                with api_environment.begin() as c:
                    for schema in ("fp_member", "fp_outside"):
                        c.exec_driver_sql(f"""
                            update {schema}.map_areas set color='#AABBCC', assigned_store_ids='[1]',
                                geometry_json='{{"type":"Polygon","coordinates":[[[1,2],[1,3],[4,3],[1,2]]]}}';
                            update {schema}.employees set home_city='Houston',home_state='tx' where full_name='South';
                        """)
            assert context["sync_calibration_technician_areas"]() == expected
            preview = client.post(endpoint, headers=headers, json={"scope": "prepare"}).json()
            assert len(preview["rows"]) == expected
            assert preview["excluded"] == (["South"] if expected == 1 else [])
            request = dict(scope="prepare", apply=True, signature=preview["signature"])
            assert client.post(endpoint, headers=headers, json=request).status_code == 400
            request["confirm"] = True
            assert client.post(endpoint.replace("/3/", "/4/"), headers=headers, json=request).status_code == 403
            assert client.post(endpoint, headers=headers, json=dict(request, signature="stale")).status_code == 409
            assert client.post(endpoint, headers=headers, json=request).json() == {"updated": expected}
            query = text("""select e.full_name, t.team_name, t.city, t.state, t.active, a.area_name, a.assignment_type,
                a.home_base, a.color, a.geometry_json, a.assigned_store_ids, a.team_members::jsonb = jsonb_build_array(e.id)
                from map_areas a join employees e on a.employee_id=e.id join teams t on a.team_id=t.id
                where a.area_type='Calibration' order by e.full_name""")
            with legacy_session() as original, workspace_session(api_environment, "fp_member") as modern:
                assert modern.execute(query).all() == original.execute(query).all()
                assert modern.execute(text("""select assigned_pmt_employee_id, assigned_brand_team_id,
                    assigned_calibration_employee_id from stores where id=1""")).one() == (1, 1, None)


def test_calibration_split(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            set local search_path to fp_member;
            insert into employees(full_name,role,base_city,base_state,home_city,home_state,active,created_at,updated_at)
            values ('North','Calibration','Dallas','TX','Houston','TX',true,now(),now()),
                   ('South','Calibration',null,null,'Houston','TX',true,now(),now());
            update stores set latitude=32.78, longitude=-96.8;
            insert into stores(store_number,latitude,longitude,active,created_at,updated_at)
            values ('202',29.76,-95.37,true,now(),now()), ('303',null,null,true,now(),now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success

        def submit(workspace=3, **opts):
            return client.post(f"/api/workspaces/{workspace}/map/split", headers=headers,
                               json={"scope":"unassigned", **opts})

        assert submit(4).status_code == 403
        preview = submit().json()
        assert [r["target"] for r in preview["rows"]] == [3, 4]
        assert preview["missing"] == 1
        assert submit(moves={"1":1}).status_code == 400
        assert submit(moves={"3":3}).status_code == 400
        changes = {"2":3}
        adjusted = submit(moves=changes).json()
        assert submit(apply=True, signature=adjusted["signature"], moves=changes).status_code == 400
        assert submit(apply=True, confirm=True, signature=preview["signature"], moves=changes).status_code == 409
        with api_environment.connect() as c:
            assert c.scalar(text("select count(*) from fp_member.teams")) == 1
        assert submit(apply=True, confirm=True, signature=adjusted["signature"], moves=changes).json() == {"updated":2}
        assert submit(apply=True, confirm=True, signature=adjusted["signature"], moves=changes).status_code != 200
        with api_environment.connect() as c:
            assert c.execute(text("""
                select assigned_calibration_employee_id, assigned_pmt_employee_id, assigned_brand_team_id
                from fp_member.stores order by id
            """)).all() == [(3,1,1),(3,None,None),(None,None,None)]
            assert c.scalar(text("select assigned_store_ids from fp_member.map_areas where employee_id=3")) == "[1, 2]"
        fresh = submit(scope="all").json()
        assert submit(scope="all", apply=True, confirm=True, signature=fresh["signature"]).json() == {"updated":2}
        with api_environment.connect() as c:
            assert c.scalar(text("select assigned_calibration_employee_id from fp_member.stores where id=2")) == 4
            assert c.scalar(text("select count(*) from fp_member.map_areas")) == 2


def test_managed_store_rollup_filters_exports_and_scope(api_environment):
    from io import BytesIO
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    route = "/api/managed-stores"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            create schema fp_manager;
            create table fp_manager.stores as select * from fp_member.stores;
            update fp_manager.stores set store_number='OWN', latitude=41, longitude=-81, city='Akron', assigned_pmt_employee_id=null;
            create table fp_manager.teams as select * from fp_member.teams;
            create table fp_manager.employees as select * from fp_member.employees;
            alter table fp_member.stores drop column service_type;
            update fp_member.stores set city='Dayton', state='OH' where id=1;
            insert into fp_member.stores (store_number, store_name, city, state, active, created_at, updated_at)
            values ('4077', 'Managed unassigned store', 'Toledo', 'OH', true, now(), now());
        """)
    for user in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers={"Origin": origin},
                               json={"identifier": user, "password": "test-password"}).is_success
            response = client.get(route)
            assignment_map = "/api/managed-map"
            points = client.get(assignment_map)
            if user == "member":
                assert points.status_code == client.get(assignment_map + "?format=csv").status_code == 403
                assert response.status_code == client.get(route, params={"format": "xlsx"}).status_code == 403
                continue
            assert response.is_success, response.text
            data = response.json()
            assert data["totals"]["stores"] == (2 if user == "manager" else 4)
            combined = client.get(assignment_map + "?include_own=1").json()
            assert combined["total"] == (3 if user == "manager" else 4)
            assert "OWN" in {r["store_number"] for r in combined["rows"]}
            totals = combined["totals"]
            assert totals["own_stores"] == (1 if user == "manager" else None)
            assert totals["managed_stores"] == data["totals"]["stores"]
            assert totals["managed_areas"] == data["totals"]["areas"]
            assert totals["areas"] == (2 if user == "manager" else 3)
            filtered_map = client.get(assignment_map + "?include_own=1&city=Dayton").json()
            assert filtered_map["total"] == 1 and filtered_map["totals"] == totals
            assert next(row for row in data["rows"] if row["city"] == "Dayton")["service_type"] == "Standard"
            assert points.json()["total"] == data["totals"]["stores"]
            assert points.json()["totals"]["pmt"] == 1
            assert "Managed Email" not in points.text and "Managed S Number" not in points.text
            assert client.get(assignment_map + "?service=other").status_code == 400
            for service, field, name in [("bet", "brand_team", "Existing BET team"),
                                         ("pmt", "pmt_technician", "Field Technician"),
                                         ("calibration", "calibration_technician", None)]:
                params = {"city": "Dayton", "service": service, "status": "assigned" if name else "unassigned"}
                hit, = client.get(assignment_map, params=params).json()["rows"]
                assert hit[field] == name
                params["owner"] = hit["Managed Area"]
                book = load_workbook(BytesIO(client.get(assignment_map, params={**params, "format": "xlsx"}).content))
                titles, details = list(book.active.values)
                assert titles == ("Roll-Up Manager", "Managed Area", "store_number", "city", "state", field,
                                  "latitude", "longitude")
                assert details[2] == "101" and details[5] == name
                book.close()
            missing = client.get(assignment_map + "?status=missing&format=csv")
            assert "4077" in missing.text and "Dayton" not in missing.text
            if user == "manager":
                assert data["totals"]["missing_coordinates"] == 1
                assert set(data["choices"]["city"]) == {"Dayton", "Toledo"}
                assert "Outside store" not in response.text
            filters = {"setup": "unassigned", "number": "4077", "city": "Toledo", "state": "OH"}
            filtered = client.get(route, params=filters).json()
            assert [row["store_name"] for row in filtered["rows"]] == ["Managed unassigned store"]
            csv = client.get(route, params={**filters, "format": "csv"})
            assert "Managed unassigned store" in csv.text and "Member store" not in csv.text
            workbook = load_workbook(BytesIO(client.get(route, params={**filters, "format": "xlsx"}).content))
            header, row = list(workbook.active.values)
            assert dict(zip(header, row))["store_number"] == "4077"
            if user == "admin":
                with api_environment.begin() as connection:
                    connection.exec_driver_sql("""
                        insert into fp_member.stores (store_number, latitude, longitude, active, created_at, updated_at)
                        select n::text, 40 + n / 1000.0, -82, true, now(), now() from generate_series(1, 80) n
                    """)
                scoped = client.get(assignment_map, params={"reporting_manager": "2"}).json()
                assert len(scoped["rows"]) == scoped["total"] == 82
                assert client.get(assignment_map).json()["total"] == 84
                assert client.get(assignment_map + "?reporting_manager=2&include_own=1").json()["total"] == 82


def test_store_related_records_and_attachments_are_scoped(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/stores/1"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.followups (store_id, issue_title, external_contact, status, created_at, updated_at)
            values (1, 'Open fixture issue', 'Fixture contact', 'Open', now(), now()),
                   (1, 'Completed fixture issue', null, 'Completed', now(), now());
            insert into fp_member.deferred_work_orders (store_id, title, work_order_number, created_at, updated_at)
            values (1, 'Fixture deferred work', 'WO-1', now(), now());
            insert into fp_member.uploaded_files (id, related_table, related_id, file_name, file_path_or_url, uploaded_at)
            values (101, 'stores', 1, 'Available.pdf', 'database:attachment_content', now()),
                   (102, 'stores', 1, 'Historical.pdf', 'private/old/path', now()),
                   (103, 'followups', 1, 'Unrelated.pdf', 'database:attachment_content', now());
            insert into fp_member.attachment_content values (101, decode('25504446', 'hex')), (103, decode('25504446', 'hex'));
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assignments = client.get(base).json()["assignments"]
        assert assignments["assigned_pmt"] == "Field Technician" and assignments["brand_team"] == "Existing BET team"
        followups = client.get(base + "/related/followups").json()["rows"]
        assert [(row["issue_title"], row["external_contact"]) for row in followups] == [("Open fixture issue", "Fixture contact")]
        assert client.get(base + "/related/deferred").json()["rows"][0]["work_order_number"] == "WO-1"
        assert client.get(base + "/related/schedule").json()["rows"][0]["schedule_date"] == "2027-01-10"
        files = client.get(base + "/related/files")
        assert {row["id"]: row["available"] for row in files.json()["rows"]} == {101: True, 102: False}
        assert "private/old/path" not in files.text
        assert client.get(base + "/attachments/101").content == b"%PDF"
        assert client.get(base + "/attachments/102").status_code == 404
        assert client.get(base + "/attachments/103").status_code == 404
        assert client.get(base.replace("/3/", "/4/") + "/related/files").status_code == 403
        assert client.get(base.replace("/3/", "/4/") + "/attachments/101").status_code == 403


def test_store_lookup_results_and_reactivation(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/stores"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set store_number='4101', active=false, priority='High', store_status='Complete';
            insert into fp_member.custom_city_anchors (city,state,latitude,longitude,active,created_at,updated_at)
            values ('fixture town','OH',39.76,-84.19,true,now(),now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        lookup = {"city": "Fixture Town", "state": "OH", "include_match": True}
        point = client.post(base + "/coordinates", json=lookup, headers=headers).json()
        assert point["quality"] == "Offline city estimate" and "Fixture Town" in point["match"]
        result = client.post(base, json={"store_number": "4101", "latitude": point["latitude"],
                                        "longitude": point["longitude"], "priority": "", "store_status": ""},
                             headers=headers).json()
        assert result["action"] == "reactivated" and result["assigned"] and result["id"] == 1
        details = client.get(base + "/1").json()
        assert details["priority"] == "High" and details["store_status"] == "Complete"
        assert details["assignments"]["brand_team"] == "Existing BET team"
        assert details["assignments"]["assigned_pmt"] == "Field Technician"
        monkeypatch.setattr("src.react_stores.workspace_geocoder", lambda session: lambda *args, **kw:
                            (None, [{"Attempt": "Fixture", "Result": "Error: private diagnostic"}]))
        failed = client.post(base + "/coordinates", json=lookup, headers=headers)
        assert failed.json() == {"attempts": [{"source": "Fixture", "result": "Lookup failed"}]}
        assert client.post(base + "/coordinates", json={"city": "Example"}, headers=headers).status_code == 400


def test_workspace_store_forms_preserve_assignments_and_guard_reclassification(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/stores"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.custom_city_anchors (city, state, latitude, longitude, active, created_at, updated_at)
            values ('fixture town', 'OH', 39.76, -84.19, true, now(), now())
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(base.replace("/3/", "/4/") + "/1").status_code == 403
        located = client.post(base + "/coordinates", headers=headers, json={"city": "Fixture Town", "state": "OH"})
        assert located.json() == {"latitude": 39.76, "longitude": -84.19}
        payload = {"store_number": "45201", "store_name": "Fixture store", "city": "Dayton", "state": "OH",
                   "latitude": 39.76, "longitude": -84.19, "service_type": "Standard", "active": True}
        saved = client.post(base, headers=headers, json=payload)
        assert saved.is_success, saved.text
        assert client.post(base, headers=headers, json=payload).status_code == 409
        assert client.post(base, headers=headers, json={**payload, "store_number": "45202", "latitude": 95}).status_code == 400
        details = client.get(base + "/" + str(saved.json()["id"])).json()
        assert details["city"] == "Dayton" and details["latitude"] == 39.76
        from io import BytesIO
        from openpyxl import load_workbook
        register = "/api/workspaces/3/store-register"
        filters = {"city": "Dayton", "service": "Standard", "q": "Fixture"}
        listing = client.get(register, params=filters).json()
        assert listing["total"] == 1 and listing["rows"][0]["store_number"] == "45201"
        assert "Dayton" in listing["options"]["cities"]
        assert client.get(register.replace("/3/", "/4/"), params={"format": "csv"}).status_code == 403
        csv = client.get(register, params={**filters, "format": "csv"})
        assert csv.status_code == 200 and "Fixture store" in csv.text and "Member store" not in csv.text
        xlsx = client.get(register, params={**filters, "format": "xlsx"})
        assert xlsx.status_code == 200
        workbook = load_workbook(BytesIO(xlsx.content))
        headings, row = list(workbook["Report"].values)
        assert dict(zip(headings, row))["store_number"] == "45201"
        assert "assigned_calibration" in headings
        version = client.get(base + "/1").json()["updated_at"]
        edit = client.patch(base + "/1", headers=headers, json={"version": version, "notes": "New fixture note", "district": "West"})
        assert edit.is_success, edit.text
        assert client.patch(base + "/1", headers=headers, json={"version": version, "notes": "Stale"}).status_code == 409
        version = client.get(base + "/1").json()["updated_at"]
        reclassify = {"version": version, "service_type": "COCM"}
        assert client.patch(base + "/1", headers=headers, json=reclassify).status_code == 400
        with api_environment.connect() as connection:
            assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1
            assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1
        changed = client.patch(base + "/1", headers=headers, json={**reclassify, "confirm_service_change": True})
        assert changed.is_success, changed.text
        assert changed.json()["removed_stops"] == 1
        assert client.get(base + "/1").json()["notes"] == "New fixture note"
        with api_environment.begin() as connection:
            assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) is None
            assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 3
            connection.exec_driver_sql("""update fp_member.stores set notes='Later update' where store_number='45201';
                insert into fp_member.schedule_items(schedule_id,schedule_date,store_id,team_id,work_type,status,
                    rain_delay,created_at,updated_at)
                values(1,current_date,1,1,'Brand Enhancement','Scheduled',false,now(),now())""")
        assert client.get("/api/workspaces/3/undo").status_code == 409
        with api_environment.begin() as connection:
            connection.exec_driver_sql("delete from fp_member.schedule_items where work_type='Brand Enhancement'")
        _undo_operation(client, headers, "Store details updated")
        _undo_operation(client, headers, "Store details updated")
        with api_environment.connect() as connection:
            assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1
            assert connection.scalar(text("select count(*) from fp_member.schedule_items where work_type='PMT'")) == 1
            assert connection.scalar(text("select notes from fp_member.stores where store_number='45201'")) == "Later update"
        assert client.get("/api/workspaces/3/undo").status_code == 409


def _seed_dashboard_equipment(api_environment):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.equipment_reporting_snapshots SET as_of='2027-02-20', row_count=5;
            UPDATE fp_member.equipment_reporting_work_orders SET dispatched='January';
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            SELECT 1, id, '888', '888', 'PM', 'Unscheduled Tech', 'unscheduled tech', true, area, lower(area),
                   'Regional Manager', 'Director', state, state, category, '', '', month, '', '', '', ''
            FROM (VALUES ('WO-secondary', 'Area Manager', 'Work In Progress', 'Bean-to-Cup', 'February'),
                         ('WO-excluded', 'Area Manager', 'Cancelled', 'Bean-to-Cup', ''),
                         ('WO-different', 'Other ASM', 'Accepted', 'Ice Maker', 'Jan')) v(id,area,state,category,month);
            INSERT INTO fp_member.equipment_reporting_snapshots
                (cycle, scope_kind, scope_label, as_of, imported_by, filename, worksheet, fingerprint, row_count, validation, status)
            VALUES ('2027-H1', 'Full regional snapshot', 'Ohio', '2027-01-01', 'Fixture', 'prior.xlsx', 'Data', 'prior', 1, '{}', 'Validated');
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            SELECT 2, 'WO-prior', store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                   director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp
            FROM fp_member.equipment_reporting_work_orders WHERE wo='WO-excluded';
        """)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_dashboard_equipment_browser(api_environment, monkeypatch):
    _seed_dashboard_equipment(api_environment)
    run_browser_workflow(monkeypatch, "equipment_dashboard.cjs")


def test_dashboard_equipment_workload_and_order_links(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    _seed_dashboard_equipment(api_environment)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/dashboard/equipment"
    report = "/api/workspaces/3/equipment/1"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(endpoint).status_code == 401
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            quick = client.get(endpoint).json()
            assert quick["snapshot"]["id"] == 1 and "rankings" not in quick
            assert quick["totals"] == {"total": 5, "eligible": 4, "closed": 1, "open": 3, "completion": .25}
            expanded = client.get(endpoint, params={"detail": 1}).json()
            original = client.get(report).json()
            assert expanded["totals"] == original["totals"]
            assert "orders" not in expanded and "WO-secondary" not in str(expanded)
            assert expanded["rankings"]["technician"][0]["technician"] == "Unscheduled Tech"
            assert expanded["rankings"]["equipment"][0]["open"] == 2
            assert expanded["released"] == [
                {"month": "2027-01", "eligible": 3, "total": 3, "open": 2, "closed": 1},
                {"month": "2027-02", "eligible": 1, "total": 1, "open": 1, "closed": 0},
            ]
            scope = {"director": "Director", "rsm": "Regional Manager", "asm": "Area Manager", "equipment": "Bean-to-Cup"}
            selected = client.get(endpoint, params={**scope, "snapshot": 1}).json()
            assert selected["scope"] == scope and selected["filters"]["equipment"] == ["Bean-to-Cup"]
            assert selected["totals"]["completion"] == pytest.approx(1 / 3)
            january = {"dispatch_month": "2027-01-01", "order_scope": "open"}
            month = client.get(report, params=january).json()
            assert month["totals"] == original["totals"]
            assert {r["wo"] for r in month["orders"]} == {"WO-open", "WO-different"}
            scoped = client.get(report, params={**scope, **january, "orders_only": 1}).json()
            assert [r["wo"] for r in scoped["orders"]] == ["WO-open"]
            assert client.get(report, params={"dispatch_month": "2027-13-01"}).status_code == 400
            assert client.get(report, params={**january, "release_month": "2027-01-01", "reported_technician": ""}).status_code == 400
            assert len(selected["rankings"]["technician"]) == 2
            who = {**scope, "order_technician": "Unscheduled Tech"}
            register = client.get(report, params={**who, "order_scope": "open"}).json()
            assert register["totals"] == selected["totals"]
            assert [row["wo"] for row in register["orders"]] == ["WO-secondary"]
            assert client.get(report, params=who).json()["orders_total"] == 2
            assert client.get(report, params={**who, "q": "excluded"}).json()["orders_total"] == 1
            assert client.get(report, params={"order_scope": "bad"}).status_code == 400
            assert client.get(endpoint + "?snapshot=2&detail=1").json()["totals"]["completion"] is None
            assert client.get(endpoint + "?snapshot=2").json()["totals"]["completion"] is None
            assert client.get(endpoint + "?snapshot=3").status_code == 404
            assert client.get(endpoint + "?asm=unknown").status_code == 400
            other = client.get(endpoint.replace("/3/", "/4/"))
            if user == "admin":
                assert other.json() == {"snapshot": None}
            else:
                assert other.status_code == 403
                assert client.get(report.replace("/3/", "/4/"), params=who).status_code == 403


def test_managed_equipment_distinct_periods_and_scope(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE fp_outside.equipment_reporting_snapshots AS SELECT * FROM fp_member.equipment_reporting_snapshots;
            CREATE TABLE fp_outside.equipment_reporting_work_orders AS SELECT * FROM fp_member.equipment_reporting_work_orders;
            UPDATE fp_outside.equipment_reporting_work_orders SET technician='Different owner' WHERE wo='WO-open';
            INSERT INTO fp_outside.equipment_reporting_work_orders
                SELECT * FROM fp_member.equipment_reporting_work_orders WHERE wo='WO-open';
            UPDATE fp_outside.equipment_reporting_work_orders SET wo='UNIQUE-ICE', equipment='Ice Maker',
                director='Other director', rsm='Other region', asm='Outside area', technician='Outside tech'
                WHERE technician='Different owner';
            UPDATE fp_outside.equipment_reporting_work_orders SET status='Closed Complete' WHERE wo='WO-open';
            INSERT INTO fp_member.equipment_reporting_snapshots
                (cycle, scope_kind, scope_label, as_of, imported_by, filename, worksheet, fingerprint, row_count, validation, status)
            VALUES ('2027-H1','Full regional snapshot','Ohio','2027-02-12','Fixture','example.xlsx','Data','second',1,'{}','Validated'),
                   ('2027-H1','Full regional snapshot','Ohio','2027-02-12','Fixture','example.xlsx','Data','third',1,'{}','Validated');
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            SELECT case when wo='WO-open' then 2 else 3 end, wo, store, store_raw, description, technician, technician_key, is_person,
                   asm, asm_key, rsm, director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp
            FROM fp_member.equipment_reporting_work_orders WHERE snapshot_id=1;
        """)
    origin = "https://field-planner.example.test"
    path = "/api/managed-dashboard/equipment"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            result = client.get(path)
            if user == "member":
                assert result.status_code == client.get(path + "?manager=2").status_code == 403
                continue
            assert result.is_success, result.text
            latest = result.json()
            assert latest["periods"] == ["2027-02-12 · 2027-H1", "2027-01-31 · 2027-H1"]
            assert latest["totals"]["completion"] == 1 and latest["totals"]["total"] == 1
            assert [source["snapshot"] for source in latest["sources"]] == ["3"]
            assert client.get(path + "?period=invalid").status_code == 400
            assert client.get(path + "?manager=4").status_code == 403
            prior = {"period": latest["periods"][1]}
            older = client.get(path, params=prior)
            assert "WO-open" not in older.text and "UNIQUE-ICE" not in older.text
            data = older.json()
            assert data["totals"] == {"closed": 1, "eligible": 2, "total": 2, "outstanding": 1, "completion": .5}
            if user == "manager":
                assert data["conflicts"] == data["duplicates"] == 0
                assert "Outside tech" not in older.text
                assert data["rankings"]["director"][0]["total"] == 2
            else:
                assert data["conflicts"] == data["duplicates"] == 1
                assert len(data["rankings"]["director"]) == 2
                category = client.get(path, params={**prior, "equipment": "Ice Maker"}).json()
                assert category["rankings"]["technician"][0]["label"] == "Outside tech"
                assert category["totals"]["outstanding"] == 1 and category["conflicts"] == 1
                nested = client.get(path, params={**prior, "manager": "2"}).json()
                assert nested["conflicts"] == 0 and len(nested["sources"]) == 1
                assert nested["rankings"]["asm"][0]["outstanding"] == 1
                empty = client.get(path, params={**prior, "asm": "missing"}).json()
                assert empty["totals"]["completion"] is None and not empty["rankings"]["asm"]


def test_large_manager_counts_match_unbatched_report(api_environment):
    import time
    import tracemalloc
    from sqlalchemy import event
    from src.manager_rollup import _operational_counts, workspace_operational_counts
    from src.react_management import managed_dashboard
    from src.react_workflows import workspace_session

    account = dict(id=3, role="User", account_slug="member", email="member@example.test", manager_user_id=2)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number, active, created_at, updated_at)
            select i::text, true, now(), now() from generate_series(10000,14999) i;
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,work_type,status,rain_delay,created_at,updated_at)
            select 1, current_date, id, id, 1+mod(id,2),
                (array['PMT','Brand Enhancement','Calibration'])[1+mod(id,3)],
                (array['Scheduled','Completed','Rescheduled','Rain Delay','Not Completed'])[1+mod(id,5)],
                false,now(),now() from fp_member.stores;
        """)
    with workspace_session(api_environment, "fp_member") as session:
        conn = session.connection()
        tables = set(inspect(conn).get_table_names(schema="fp_member"))
        statements = []
        event.listen(conn, "before_cursor_execute", lambda *args: statements.append(1))

        def rows(sql, params=()):
            return conn.exec_driver_sql(sql.replace("?", "%s"), tuple(map(date.fromisoformat, params))).all()

        def scalar(table, sql, params=()):
            return rows(sql, params)[0][0] or 0

        expected = _operational_counts(account, scalar, rows, tables.__contains__)
        before = len(statements)
        statements.clear()
        actual = workspace_operational_counts(account, session, "fp_member", tables=tables)
        assert actual == expected
        assert before > 30 and len(statements) == 2
        print("Manager count statements", before, len(statements))
    tracemalloc.start()
    try:
        start = time.perf_counter()
        dashboard = managed_dashboard(api_environment, [account], 2, None)
        print("Manager seconds and peak Python bytes", time.perf_counter()-start, tracemalloc.get_traced_memory()[1])
    finally:
        tracemalloc.stop()
    assert dashboard["distinct"]["stores"] == 5001
    assert dashboard["distinct"]["missing"] == dashboard["distinct"]["unassigned"] == 5000
    assert dashboard["rows"][0]["PMT Completed This Month"] == expected["PMT Completed This Month"]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.usefixtures("isolated_weather_cache")
def test_managed_dashboard_browser(api_environment, monkeypatch):
    seed_weather_provider(api_environment, monkeypatch)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.calloff_pto(employee_id,event_date,event_type,status,created_at,updated_at)
            values (1,current_date,'PTO','Approved',now(),now()),(1,current_date,'Call-Off','Logged',now(),now());
            insert into fp_member.stores(store_number,active,created_at,updated_at) values (' ',true,now(),now());
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date,1,1,1,'Brand Enhancement','Scheduled',false,now(),now()),
                   (1,'2034-03-10',1,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2034-03-11',1,1,1,'PMT','Scheduled',false,now(),now());
        """)
    run_browser_workflow(monkeypatch, 'managed_dashboard.cjs')


def test_management_current_pmt_coverage(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_outside.stores set store_number=' 101 ' where id=1;
            insert into fp_outside.schedules(schedule_name,start_date,end_date,status,created_at,updated_at)
            values ('Regional','2031-01-01','2031-12-31','Published',now(),now());
            insert into fp_outside.schedule_items(schedule_id,schedule_date,store_id,work_type,status,rain_delay,created_at,updated_at)
            select id,'2031-02-08',1,'PMT','Completed',false,now(),now() from fp_outside.schedules where schedule_name='Regional';
            insert into fp_member.schedule_items(schedule_id,schedule_date,store_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2031-02-01',1,'PMT','Not Completed',false,now(),now()),
                   (1,'2031-02-05',1,'PMT','Scheduled',false,now(),now()),
                   (1,'2031-02-06',1,'Calibration','Completed',false,now(),now()),
                   (1,'2031-02-07',1,'PMT','Archived',false,now(),now()),
                   (1,'2030-02-28',1,'PMT','Scheduled',false,now(),now()),
                   (1,'2030-03-01',1,'PMT','Completed',false,now(),now());
        """)
    path = "/api/managed-dashboard/pmt?month=2031-02"
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user in ("member","manager","admin"):
            assert client.post("/api/login", json={"identifier":user,"password":"test-password"}).is_success
            response = client.get(path)
            if user == "member":
                assert response.status_code == 403
                continue
            rows = response.json()["trend"]
            assert [row["month"] for row in rows] == ["2030-03","2031-02"]
            assert rows[1] == {"month":"2031-02", "scheduled":1, "visits":3 if user=="admin" else 2,
                               "completed":int(user=="admin"), "exceptions":int(user=="manager"), "mixed":int(user=="admin")}
            assert "fp_member" not in response.text and "101" not in response.text
            if user=="manager":
                expected = rows
                assert client.get(path+"&reporting_manager=2").status_code == 403
            else:
                assert client.get(path+"&reporting_manager=2").json()["trend"] == expected
            assert client.get("/api/managed-dashboard/pmt?month=2031-13").status_code == 400


def test_managed_current_schedules_agree_across_dashboard_register_and_reports(api_environment):
    from io import BytesIO
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    today = date.today().isoformat()
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set assigned_pmt_employee_id=null, assigned_brand_team_id=null,
                assigned_brand_employee_id=2;
            update fp_member.schedule_items set schedule_date=current_date;
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                 work_type,status,rain_delay,created_at,updated_at)
            select 1,current_date,n,1,1,1,'PMT','Scheduled',false,now(),now() from generate_series(2,40) n;
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                 work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date,41,1,1,2,'PMT','Completed',false,now(),now()),
                   (1,current_date,42,1,1,1,'PMT','Archived',false,now(),now()),
                   (1,current_date,43,1,1,1,'PMT','Transferred',false,now(),now()),
                   (1,current_date,44,1,1,2,'Calibration','Completed',false,now(),now()),
                   (1,date_trunc('week',current_date)::date+7,45,1,1,null,'Calibration','Scheduled',false,now(),now());
            insert into fp_member.pmt_schedule_backlog
                (pmt_schedule_run_id,employee_id,store_id,cycle_start,status,created_at,updated_at)
            values (2,1,1,current_date,'Overdue',now(),now());
        """)
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        dashboard = client.get("/api/managed-dashboard?manager=2").json()
        assert dashboard["distinct"]["unassigned"] == 0
        metrics = {"Unassigned Stores":0, "PMT Scheduled This Month":40, "PMT Completed This Month":0,
                   "PMT Overdue Stores":0, "PMT Technicians Behind Pace":1, "Calibration Completed This Week":0}
        for key, count in metrics.items():
            assert dashboard["totals"][key] == count, key
        queue = "/api/managed-schedules?reporting_manager=2"
        assert client.get(queue).json()["total"] == 40
        assert client.get(queue + "&work_type=Calibration").json()["totals"]["calibration"]["completed"] == 0
        payload = {"scope":"managed", "type":"Manager Roll-Up", "range":"Custom Date Range",
                   "start":today, "end":today}
        path = "/api/workspaces/3/reports/"
        params = {"reporting_manager":"2"}
        response = client.post(path + "preview", params=params, json=payload)
        assert response.is_success, response.text
        report = response.json()
        assert report["scope"] == "Managed workspaces · Manager #2"
        for key, count in metrics.items():
            assert report["summary"][key] == count, key
        schedule = next(t for t in report["tables"] if t["name"] == "Schedules By Manager")
        assert [r["Count"] for r in schedule["rows"]] == [40]
        workbook = load_workbook(BytesIO(client.post(path+"xlsx", params=params, json=payload).content), read_only=True)
        assert list(workbook["Schedules By Manager"].values)[-1][-1] == 40
        assert client.post(path+"pdf", params=params, json=payload).content.startswith(b"%PDF")

        # Cross-area completion must be weighted by stops. Names can repeat.
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_outside.employees(full_name,role,active,created_at,updated_at)
                values ('Field Technician','PMT',true,now(),now());
                insert into fp_outside.schedules(schedule_name,start_date,end_date,status,created_at,updated_at)
                values ('Regional',current_date,current_date,'Published',now(),now());
                insert into fp_outside.schedule_items
                    (schedule_id,schedule_date,store_id,employee_id,work_type,status,rain_delay,created_at,updated_at)
                select s.id,current_date,1,e.id,'PMT',v.status,false,now(),now()
                from fp_outside.schedules s cross join fp_outside.employees e
                cross join (values ('Completed'),('Scheduled')) v(status);
            """)
        all_areas = client.get("/api/managed-dashboard").json()
        assert all_areas["totals"]["PMT Month Progress"] == 2.4
        team = client.post(path+"preview", json=payload | {"type":"Team Performance"}).json()
        owners = next(t for t in team["tables"] if t["name"] == "Schedule By Owner")
        assert {r["Managed Area"]:r["Count"] for r in owners["rows"] if r["status"] == "Scheduled"} == {
            "member Sample":40, "outside Sample":1,
        }


def test_managed_dashboard_subtrees_and_deduplicated_numbers(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.employees SET employee_number='TECH1' WHERE id=1;
            INSERT INTO fp_outside.employees (full_name,employee_number,role,active,created_at,updated_at)
            VALUES ('Other assignment','tech1','PMT',true,now(),now());
            INSERT INTO fp_member.calloff_pto(employee_id,event_date,end_date,event_type,status,created_at,updated_at)
            VALUES (1,current_date-1,current_date,'PTO','Approved',now(),now()),
                   (1,current_date,null,'Call-Off','Logged',now(),now()),
                   (2,current_date,null,'PTO',' Denied ',now(),now()),
                   (2,current_date,null,'PTO','Canceled',now(),now()),
                   (2,current_date-1,null,'PTO','Approved',now(),now());
            INSERT INTO fp_outside.calloff_pto(employee_id,event_date,event_type,status,created_at,updated_at)
            SELECT id,current_date,'PTO','Approved',now(),now() FROM fp_outside.employees WHERE employee_number='tech1';
            INSERT INTO fp_outside.stores (store_number, active, created_at, updated_at) VALUES ('OT1',true,now(),now());
            INSERT INTO fp_member.deferred_work_orders (work_order_number,title,status,created_at,updated_at)
            VALUES ('Test Number','Review','Available',now(),now());
            INSERT INTO fp_outside.deferred_work_orders (work_order_number,title,status,created_at,updated_at)
            VALUES ('TEST NUMBER','Duplicate entry','Available',now(),now());
            INSERT INTO fp_member.schedule_items
               (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            VALUES (1,current_date,1,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,current_date,2,1,1,1,'PMT','Not Completed',false,now(),now());
            UPDATE fp_member.schedule_items SET schedule_date=current_date - interval '2 months' WHERE id=1;
        """)
    origin = "https://field-planner.example.test"
    path = "/api/managed-dashboard"
    registers = ["/api/managed-" + key for key in ("employees", "stores", "deferred", "schedules", "followups", "attendance")]
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        for name in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": name, "password": "test-password"}).is_success
            if name == "member":
                assert client.get(path).status_code == client.get(path + "?manager=2").status_code == 403
                for register in registers:
                    assert client.get(register + "?reporting_manager=2").status_code == 403
                continue
            result = client.get(path)
            assert result.is_success, result.text
            data = result.json()
            assert "fp_member" not in result.text and "@example.test" not in result.text
            assert "TECH1" not in result.text and "Test Number" not in result.text
            assert data["totals"]["PMT Month Progress"] == 50
            assert data["totals"]["PMT Completed This Month"] == 1
            assert data["distinct"]["deferred"] == data["distinct"]["employees"] == 1
            assert data["unnumbered"]["employees"] == 1
            assert data["distinct"]["off"] == 1 and not data["unnumbered"].get("off")
            assert data["totals"]["Employees Off Today"] == (2 if name == "manager" else 3)
            assert all(r["Active employees off"] == 1 for r in data["rows"])
            attendance = client.get("/api/managed-attendance")
            assert attendance.json()["totals"]["active_off_today"] == 1
            assert attendance.json()["totals"]["off_today"] == (1 if name == "manager" else 2)
            assert "TECH1" not in attendance.text and "employee_number" not in attendance.text
            assert client.get("/api/managed-attendance?start=2020-01-01&end=2020-01-31").json()["totals"]["active_off_today"] is None
            assert client.get(path + "?manager=4").status_code == 403
            if name == "manager":
                assert [row["id"] for row in data["rows"]] == ["3"]
                assert "outside" not in result.text and data["distinct"]["stores"] == 1
                assert client.get(path + "?manager=2").status_code == 403
            else:
                assert {row["id"] for row in data["rows"]} == {"3", "4"}
                assert data["totals"]["Active Stores"] == 3 and data["distinct"]["stores"] == 2
                assert data["totals"]["Active Employees"] == 3 and data["totals"]["Deferred WOs Available"] == 2
                assert data["managers"] == {"2": "manager Sample"} and "manager Sample" in data["unavailable"]
                assert client.get(path + "?manager=2").json()["rows"][0]["id"] == "3"
                original = client.post("/api/workspaces/3/reports/preview",
                                       json={"type": "Manager Roll-Up", "scope": "managed"}).json()
                for key in ("PMT Scheduled", "Active Stores", "Active Employees"):
                    assert original["summary"][key] == data["totals"][key]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                UPDATE public.app_users SET manager_user_id=2, account_role='Manager' WHERE id=4;
                UPDATE public.app_users SET manager_user_id=4 WHERE id=3;
            """)
        assert client.post("/api/login", json={"identifier": "manager", "password": "test-password"}).is_success
        assert [row["id"] for row in client.get(path + "?manager=4").json()["rows"]] == ["3"]
        for register in registers:
            response = client.get(register + "?reporting_manager=4")
            assert response.is_success, (register, response.text[:200])
            assert "outside Sample" not in response.text
            assert client.get(register + "?reporting_manager=4&reporting_manager=2").status_code == 400
            assert client.get(register + "?reporting_manager=2").status_code == 403
        from openpyxl import load_workbook
        for register in ["employees", "stores", "deferred"]:
            output = client.get("/api/managed-" + register + "?reporting_manager=4&format=xlsx")
            book = load_workbook(BytesIO(output.content), read_only=True)
            sheet = str(list(book.active.values))
            book.close()
            assert "member Sample" in sheet and "outside Sample" not in sheet
        with api_environment.begin() as conn:
            conn.exec_driver_sql("UPDATE public.app_users SET manager_user_id=null WHERE id=4")
        for register in registers:
            assert client.get(register + "?reporting_manager=4&format=xlsx").status_code == 403
        assert client.get(path + "?manager=4").status_code == 403
        assert client.get(path).json()["totals"] is None


def test_dashboard_service_coverage_and_distinct_attendance(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as c:
        c.exec_driver_sql("""
          set local search_path to fp_member;
          insert into employees (full_name,role,active,created_at,updated_at) values
            ('Brand','BET',true,now(),now()), ('Retired','PMT',false,now(),now()), ('Cal','Cal Tech',true,now(),now());
          insert into calloff_pto (employee_id,event_date,event_type,status,created_at,updated_at) values
            (1,current_date,'PTO','Approved',now(),now()),(1,current_date,'Call Off','Approved',now(),now()),
            (3,current_date,'PTO','Denied',now(),now()),(4,current_date,'PTO','Approved',now(),now()),
            (5,current_date,'PTO','Canceled',now(),now());
          insert into stores(store_number,service_type,active,created_at,updated_at)
            values ('42510','Standard',true,now(),now()), ('42511','Excluded',true,now(),now()), ('42512','Standard',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        for role in ("member","manager","admin"):
            assert client.post("/api/login", json={"identifier":role,"password":"test-password"}).is_success
            base = "/api/workspaces/3/"
            dashboard = client.get(base + "dashboard").json()
            assert (dashboard["active_off_today"], dashboard["off_today"]) == (1,3)
            assert [(row["technicians"],row["off"]) for row in dashboard["coverage"]] == [(2,1),(1,0),(1,0)]
            for row in dashboard["coverage"]:
                summary = client.get(base + "map?summary=" + row["layer"]).json()
                assert (row["assigned"],row["stores"]) == (summary["assigned"],summary["total"])


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires React and Playwright")
def test_dashboard_card_records_browser(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update schedules set notes='Workdays: Monday';
            insert into employees(full_name,role,active,created_at,updated_at)
            values ('Retired staff','Calibration',false,now(),now());
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('204',1,true,now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,work_type,status,
                                       rain_delay,created_at,updated_at)
            select 1,day::date,1,1,1,service,status,false,now(),now()
            from (values (current_date,'Brand Enhancement','In Progress'),(current_date,'PMT','Scheduled'),
              (current_date,'PMT','Needs Rescheduled'),(date_trunc('week',current_date),'Calibration','Completed'),
              (date_trunc('week',current_date)+interval '1 day','Brand Enhancement','Completed')) v(day,service,status);
            insert into calloff_pto(employee_id,event_date,event_type,status,created_at,updated_at)
            values (1,current_date,'PTO','Approved',now(),now()),(1,current_date,'Call Off','Approved',now(),now()),
                   (2,current_date,'PTO','Cancelled',now(),now());
            insert into followups(issue_title,status,created_at,updated_at)
            select 'Item '||i,case when i=28 then 'Completed' else 'Open' end,now(),now() from generate_series(1,28) i;
            insert into deferred_work_orders(work_order_number,title,status,created_at,updated_at)
            values ('WO-available','Inspect','Available',now(),now()),('WO-assigned','Repair','Assigned',now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/dashboard"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.get(path + "/cards/active_off_today").status_code == 401
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        assert client.get(path.replace("/3/","/4/") + "/cards/active_off_today").status_code == 403
        assert client.get(path + "/cards/invalid").status_code == 400
        totals = client.get(path).json()
        totals.update(client.get(path + "/readiness").json()["readiness"])
        directory = "/api/workspaces/3/employee-register?activity=active"
        assert client.get(directory).json()["total"] == totals["active_employees"] == 2
        assert "Retired staff" not in client.get(directory + "&format=csv").text
        assert "Retired staff" in client.get(directory.replace("active", "all") + "&format=csv").text
        for name in ("active_off_today","scheduled_today","completed_week","needs_rescheduled","open_followups",
                     "deferred_available","active_runs","pmts_missing_home","pmt_stores_missing_coordinates","unscheduled_pmt_stores"):
            response = client.get(path + "/cards/" + name).json()
            assert response["total"] == totals[name] == (29 if name == "open_followups" else 1)
            assert not {"id","workdays"} & response["rows"][0].keys()
    run_browser_workflow(monkeypatch, "dashboard_cards.cjs")


def test_dashboard_detail_sections_and_territory_health(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.bet_services import working_today
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update schedules set notes='Workdays: Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday';
            insert into teams (team_name,team_type,active,created_at,updated_at)
                values ('Expansion','Brand Enhancement',true,now(),now());
            insert into stores(store_number,assigned_brand_team_id,active,created_at,updated_at)
                select 'M-'||n,case when n<=42 then 2 end,true,now(),now() from generate_series(1,44) n;
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,team_id,
                work_type,status,rain_delay,created_at,updated_at)
                select 1,current_date,seq,1,1,'Brand Enhancement','Scheduled',false,now(),now()
                from generate_series(1,2) seq;
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,team_id,
                work_type,status,rain_delay,created_at,updated_at)
                values (1,make_date(extract(year from current_date)::int+1,12,25),1,1,1,
                        'Brand Enhancement','Needs Rescheduled',false,now(),now());
            update followups set due_date=current_date-1 where id=1;
            insert into deferred_work_orders (title,status,created_at,updated_at)
                values ('Review sign','Available',now(),now());
        """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/dashboard/details/"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(base + "today").status_code == 401
        for name in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": name, "password": "test-password"}).is_success
            check = client.get(base + "health").json()
            assert check["gap"] == 41 and check["counts"]["duplicates"] == 1
            assert check["counts"]["coordinates"] == 44 and check["counts"]["unassigned"] == 2
            assert check["counts"]["weekend"] >= 1 and check["issues"] == sum(check["counts"].values()) - 2
            second = client.get(base + "health?table=coordinates&page=2").json()
            assert len(second["rows"]) == 19
            result = client.get(base + "health?table=coordinates&sort=store_number&q=M-41").json()
            assert [row["store_number"] for row in result["rows"]] == ["M-41"]
            assert client.get(base + "today?table=week").json()["total"] >= 2
            today = client.get(base + "today").json()
            assert today["total"] >= 2 and "day_of_week" in today["columns"]
            follow = client.get(base + "followups?table=overdue").json()
            assert follow["counts"] == {"open": 2, "overdue": 1, "reschedule": 1}
            assert follow["rows"][0]["issue"] == "Inspect cooler"
            progress = client.get(base + "progress").json()
            assert any(row["count"] == 2 and row["team"] == "Existing BET team" for row in progress["progress"])
            assert b"Review sign" in client.get(base + "progress?format=csv").content
            book = load_workbook(BytesIO(client.get(base + "progress?format=xlsx").content), read_only=True)
            assert any("Review sign" in row for row in book.active.values)
            assert client.get(base + "today?table=deferred").status_code == 400
            assert client.get(base + "today?sort=other").status_code == 400
            assert client.get(base + "health?format=xlsx").status_code == 400
            if name != "admin":
                assert client.get(base.replace("/3/", "/4/") + "progress?format=csv").status_code == 403
        path = "/api/workspaces/3/bet-services"
        current = working_today()
        payload = {"store_id": 1, "year": current.year, "date": current.isoformat(), "services": ["power_washing"],
                   "source": "map", "work_order_number": "WO-BET-1", "notes": "Fixture pressure wash"}
        assert client.post(path, json=payload).is_success
        snapshot = client.get(path).json()
        for period in ("Today", "This Week", "This Month", "Current BET Cycle", "Custom Date Range"):
            params = {"view": "dashboard", "period": period, "start": current.isoformat(), "end": current.isoformat()}
            result = client.get(path, params=params).json()
            assert result["totals"] == snapshot["totals"] and result["teams"] == snapshot["teams"]
            assert result["credit"] == snapshot["today_credit"] and result["stores"] == result["services"] == 1
        assert client.get(path, params={**params, "start": "bad"}).status_code == 400


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_dashboard_today_undo_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""set local search_path to fp_member;
            update schedules set status='Published';
            update schedule_items set schedule_date=current_date,work_type='Brand Enhancement',
            employee_id=null,team_id=1,pmt_schedule_run_id=null where id=1""")
    run_browser_workflow(monkeypatch, "today_undo.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.schedule_items where team_id=1")) == 1
        assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='Workspace undo'")) == 3


def test_dashboard_today_removal_protects_history_and_deferred_links(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update schedules set notes='Workdays: Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday',status='Published';
            insert into deferred_work_orders(work_order_number,title,assigned_date,assigned_team_id,status,created_at,updated_at)
                values ('TEMP-DW','Fixture order',current_date,1,'Assigned',now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,team_id,work_type,status,
                                       deferred_work_order_id,rain_delay,created_at,updated_at)
                values (1,current_date,2,1,1,'Brand Enhancement','Scheduled',null,false,now(),now()),
                       (1,current_date,3,1,1,'Deferred Work Order','Scheduled',1,false,now(),now()),
                       (1,current_date,4,1,1,'Calibration','Completed',null,false,now(),now()),
                       (1,current_date+2,5,1,1,'Brand Enhancement','Scheduled',null,false,now(),now());
            update pmt_schedule_runs set cycle_start=date_trunc('month',current_date)::date,
                cycle_end=(date_trunc('month',current_date)+interval '6 months - 1 day')::date, store_count=1 where id=1;
            update schedule_items set schedule_date=current_date where id=1;
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/dashboard/stop-removal"
    with TestClient(create_app(), base_url=origin) as client:
        headers = {"Origin": origin}

        def review(identifier):
            return client.post(path, headers=headers, json={"id": identifier, "action": "review"})

        def remove(identifier, signed, confirm="DELETE"):
            return client.post(path, headers=headers, json={"id": identifier, "action": "remove",
                               "confirmation": confirm, "signature": signed})

        assert review(2).status_code == 401
        for user, identifier in (("member", 2), ("manager", 3), ("admin", 1)):
            assert client.post("/api/login", headers=headers, json={"identifier": user, "password": "test-password"}).is_success
            assert client.post(path, json={"id": identifier, "action": "review"}).status_code == 403
            assert review(4).status_code == 409 and review(5).status_code == 409
            if user != "admin":
                assert client.post(path.replace("/3/", "/4/"), headers=headers,
                                   json={"id": identifier, "action": "review"}).status_code == 403
            response = review(identifier)
            assert response.is_success, response.text
            result = response.json()
            assert result["release"] == (identifier == 3)
            assert remove(identifier, result["signature"], "").status_code == 400
            assert remove(identifier, "bad").status_code == 409
            if identifier == 2:
                with api_environment.begin() as conn:
                    conn.exec_driver_sql("update fp_member.schedule_items set pmt_schedule_run_id=1 where id=2")
                assert review(identifier).status_code == 409
                with api_environment.begin() as conn:
                    conn.exec_driver_sql("update fp_member.schedule_items set pmt_schedule_run_id=null,completion_notes='Changed' where id=2")
                assert remove(identifier, result["signature"]).status_code == 409
                result = review(identifier).json()
            saved = remove(identifier, result["signature"])
            assert saved.is_success, saved.text
            assert remove(identifier, result["signature"]).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("set local search_path to fp_member")
            assert conn.exec_driver_sql("select count(*) from schedule_items where id in (1,2,3)").scalar() == 0
            assert conn.exec_driver_sql("select count(*) from schedule_items where id in (4,5)").scalar() == 2
            assert conn.exec_driver_sql("select count(*) from pmt_schedule_runs where status='Snapshot'").scalar() == 1
            assert conn.exec_driver_sql("select store_count from pmt_schedule_runs where id=1").scalar() == 0
            assert conn.exec_driver_sql("select status,assigned_team_id,assigned_date from deferred_work_orders where id=1").one() == ("Available", None, None)
            assert conn.exec_driver_sql("select action_label from undo_snapshots order by id").scalars().all() == [
                "Remove stop from today’s schedule", "Remove stop from today’s schedule", "PMT published stop changes"]
            assert conn.exec_driver_sql("select count(*) from audit_log where action_type='schedule item deleted from dashboard'").scalar() == 2
            conn.exec_driver_sql("update schedule_items set completion_notes='Later note' where id=4")
        _undo_operation(client, headers, "PMT published stop changes")
        _undo_operation(client, headers, "Remove stop from today’s schedule")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set schedule_date=current_date where id=5")
        assert client.get("/api/workspaces/3/undo").status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set schedule_date=current_date+2 where id=5")
        _undo_operation(client, headers, "Remove stop from today’s schedule")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where id between 1 and 5")) == 5
            assert conn.scalar(text("select completion_notes from fp_member.schedule_items where id=4")) == "Later note"
            assert conn.scalar(text("select status from fp_member.deferred_work_orders where id=1")) == "Assigned"
            assert conn.scalar(text("select store_count from fp_member.pmt_schedule_runs where id=1")) == 1


def test_dashboard_readiness_and_weekly_pm_report(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from reportlab import rl_config
    from starlette.testclient import TestClient
    from src.react_api import create_app

    monkeypatch.setattr(rl_config, "pageCompression", 0)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/dashboard/readiness"
    reports = "/api/workspaces/3/reports/"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(endpoint).status_code == 401
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(endpoint).json()["weekly"] is None
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                INSERT INTO fp_member.stores (store_number, assigned_pmt_employee_id, active, created_at, updated_at)
                VALUES ('999',2,true,now(),now()), ('998',1,true,now(),now()), ('997',2,false,now(),now());
                INSERT INTO fp_member.schedule_items
                    (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
                SELECT 1,'2027-02-01',1,id,1,1,'PMT','Scheduled',false,now(),now() FROM fp_member.stores WHERE store_number='999';
                INSERT INTO fp_member.pm_completion_report_rows
                    (report_week,employee_id,technician_name,work_order_number,status,days_open,created_at,updated_at)
                VALUES ('2027-02-01',1,'Field Technician','OLD111','Open',51,now(),now()),
                       ('2027-02-08',1,'Field Technician','NEW001','Completed',21,now(),now()),
                       ('2027-02-08',1,'Field Technician','NEW002','Open',3,now(),now()),
                       ('2027-02-08',2,'Second PMT','NEW003','Open',7,now(),now()),
                       ('2027-02-08',2,'Second PMT','NEW004','Open',NULL,now(),now());
            """)
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            result = client.get(endpoint).json()
            assert result["readiness"] == {
                "active_runs": 1, "pmts_missing_home": 2, "pmt_stores_missing_coordinates": 2,
                "unscheduled_pmt_stores": 1, "latest_gap": 2, "backlog": 0, "not_scheduled": 2,
            }
            weekly = result["weekly"]
            assert weekly["week"] == "2027-02-08" and weekly["avg_days_open"] == 5
            assert weekly["completion"] == 25 and weekly["open_wos"] == 3 and weekly["assigned"] == 4
            assert weekly["technicians"][0]["technician_name"] == "Second PMT"
            recipe = {"type": "PM Completion", "report_week": weekly["week"]}
            summary = client.post(reports + "preview", json=recipe).json()["summary"]
            assert summary["PM Rows"] == 4 and summary["PM Open"] == 3 and summary["PM Completed"] == 1
            assert client.post(reports + "preview", json={"type": "PM Completion"}).json()["summary"]["PM Rows"] == 5
            assert client.post(reports + "preview", json={**recipe, "report_week": "invalid"}).status_code == 400
            if user != "admin":
                assert client.get(endpoint.replace("/3/", "/4/")).status_code == 403
        workbook = load_workbook(BytesIO(client.post(reports + "xlsx", json=recipe).content), read_only=True)
        values = {str(value) for row in workbook["PM Detail"].values for value in row}
        assert "OLD111" not in values and {"NEW001", "NEW002", "NEW003", "NEW004"} <= values
        pdf = client.post(reports + "pdf", json=recipe).content
        assert pdf.startswith(b"%PDF") and b"NEW001" in pdf and b"OLD111" not in pdf
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                INSERT INTO fp_member.pmt_schedule_backlog
                    (employee_id, store_id, cycle_start, status, created_at, updated_at)
                SELECT assigned_pmt_employee_id,id,'2027-01-01','Not Scheduled',now(),now() FROM fp_member.stores WHERE active;
            """)
        assert client.get(endpoint).json()["readiness"]["not_scheduled"] == 3


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_dashboard_recorded_travel_browser(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.schedule_items(schedule_id, schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-09',2,1,2,1,'PMT','Canceled',false,now(),now());
            update fp_member.employees set full_name='Field Technician' where id=2;
            insert into fp_member.employees(full_name,role,monthly_pmt_store_target,active,created_at,updated_at)
            values ('Pending route','PMT',8,true,now(),now()),('Inactive PMT','PMT',12,false,now(),now()),
                   ('Other service','Calibration',10,true,now(),now());
            insert into fp_member.pm_work_order_snapshots(workspace_key, work_order_id, pm_technician,
                actual_travel_duration_minutes, actual_work_duration_minutes, actual_work_start,
                first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            select slug, wo, tech, travel, work, started::timestamp, now(), now(), present, now(), now()
            from (values
                ('member','a','North',20,80,'2027-01-01',true),
                ('member','b','North',60,140,'2027-01-31 23:59',true),
                ('member','c','South',0,100,'2027-01-02',true),
                ('member','d','East',null,120,'2027-01-14',true),
                ('member','e','East',0,0,'2027-01-14',true),
                ('member','f','East',1600,20,'2027-01-14',true),
                ('member','g','Later',10,10,'2027-02-01',true),
                ('member','h','Prior',80,20,'2027-01-20',false),
                ('outside','i','Excluded',80,20,'2027-01-15',true)
            ) as source(slug,wo,tech,travel,work,started,present)
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/dashboard/pmt?travel=1&month="
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.get(path + "invalid").status_code == 400
        assert client.get(path + "2027-03").json()["total"]["share"] is None
        data = client.get(path + "2027-01").json()
        assert data["total"]["share"] == 20 and data["total"]["paired"] == 3 and data["total"]["orders"] == 6
        assert {row["technician"]: row["share"] for row in data["technicians"]} == {
            "North": 26.7, "South": 0, "East": None}
    run_browser_workflow(monkeypatch, "recorded_travel.cjs")


def test_pmt_dashboard_trend_and_target_scope(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("set local search_path to fp_member")
        conn.exec_driver_sql("""
            update employees set monthly_pmt_store_target=case when id=1 then 2 else null end;
            insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('Service copy','2027-01-01','2027-06-30',6,10,'Snapshot',now(),now());
            insert into schedule_items(schedule_id, schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,d::date,1,1,employee,run,'PMT',status,false,now(),now()
            from (values ('2026-03-28',1,1,'Completed'),('2026-04-01',1,1,'Not Completed'),
                         ('2027-02-01',1,1,'Rain Delay'),('2027-03-01',1,1,'Completed'),
                         ('2027-03-02',1,1,'Completed'),('2027-03-03',1,1,'Skipped'),
                         ('2027-03-04',1,1,'Cancelled'),('2027-03-05',2,1,'Scheduled'),
                         ('2027-03-01',1,2,'Completed'),('2027-03-01',1,3,'Completed'),
                         ('2027-03-01',1,1,'Archived'),('2027-04-01',1,1,'Completed')) as v(d,employee,run,status);
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/dashboard/pmt?month=2027-03"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            result = client.get(endpoint + "&scope=current")
            assert result.is_success, result.text
            current = result.json()
            original = client.get(endpoint + "&scope=original").json()
            assert (original["scheduled"], original["completed"], original["exceptions"]) == (8, 4, 1)
            assert (current["scheduled"], current["completed"], current["exceptions"]) == (5, 2, 1)
            first, second = current["technicians"]
            assert (first["completed_stores"], first["profile_target"], first["cancelled"]) == (1, 2, 1)
            assert first["scheduled_stores"] == 1 and first["scheduled"] == 4
            assert [(row["employee_id"],row["assigned"]) for row in current["roster"]] == [(1,1),(2,0)]
            assert second["profile_target"] is None
            assert all(row["published_target"] is None for row in current["trend"])
            assert [row["month"] for row in current["trend"]] == ["2026-04", "2027-01", "2027-02", "2027-03", "2027-03"]
            assert current["trend"][2]["exceptions"] == 1
            def details(status, suffix="", scope="current"):
                return client.get(endpoint + "&scope=" + scope + "&stops=" + status + suffix)
            assert details("scheduled").json()["total"] == current["scheduled"]
            assert details("remaining").json()["total"] == current["scheduled"] - current["completed"]
            assert details("cancelled").json()["total"] == first["cancelled"] == 1
            assert details("active").json()["total"] == second["active"] == 1
            assert details("active", "&employee=1").json()["total"] == first["active"] == 0
            assert details("exceptions").json()["total"] == current["exceptions"]
            assert details("completed", scope="original").json()["total"] == original["completed"]
            completed = details("completed", "&employee=1&q=101").json()
            assert completed["stores"] == 1 and completed["total"] == 2
            assert {r["default_monthly_target"] for r in completed["rows"]} == {8}
            assert details("completed", "&employee=2").json()["total"] == 0
            assert details("scheduled", "&q=Service%20copy").json()["total"] == 0
            assert details("scheduled", "&employee=-1").status_code == 400
            assert details("invalid").status_code == 400
            if user == "member":
                assert client.get(endpoint.replace("/3/", "/4/") + "&stops=scheduled").status_code == 403
            assert client.get(endpoint + "&scope=other").status_code == 400
            if user == "member":
                assert client.get(endpoint.replace("/3/", "/4/") + "&scope=current").status_code == 403


def test_weekly_workday_dashboard(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("set local search_path to fp_member")
        conn.exec_driver_sql("""
            insert into schedules (schedule_name,start_date,end_date,notes,created_at,updated_at)
            values ('Alternate week',current_date-14,current_date+14,'Workdays: Tuesday, Saturday | other notes',now(),now());
            insert into schedule_items (schedule_id,schedule_date,original_schedule_date,sequence_number,store_id,
                         work_type,status,rain_delay,created_at,updated_at)
            select sid, monday+d, monday+d+shift,1,1,service,status,rain,now(),now()
            from (values (2,0,'Brand Enhancement','Completed',false,0),
                         (2,1,'Brand Enhancement','Completed',false,0),
                         (2,5,'Brand Enhancement','In Progress',false,0),
                         (1,6,'Brand Enhancement','Completed',false,0),
                         (1,7,'Brand Enhancement','Completed',false,0),
                         (1,2,'Brand Enhancement','Rain Delay',true,1),
                         (1,2,'Calibration','Scheduled',false,1),
                         (1,1,'Calibration','Completed',false,1),
                         (2,5,'Calibration','Completed',false,0),
                         (2,1,'Deferred Work Order','Scheduled',false,0),
                         (2,5,'Deferred Work Order','Cancelled',false,0),
                         (1,3,'Deferred Work Order','Skipped',false,0),
                         (1,6,'Deferred Work Order','Scheduled',false,0)) as v(sid,d,service,status,rain,shift)
            cross join (select date_trunc('week',current_date)::date as monday) dates;
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/dashboard"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            result = client.get(endpoint)
            assert result.is_success, result.text
            dashboard = result.json()
            activity = dashboard["activity"]
            counts = activity["counts"]
            assert dashboard["completed_week"] == 3
            assert counts["brand_completed_week"] == 1 and counts["brand_remaining_week"] == 1
            assert counts["calibration_completed_week"] == 2 and counts["calibration_remaining_week"] == 1
            assert counts["brand_delayed"] == 1 and counts["calibration_delayed"] == 1
            assert counts["deferred_wo_week"] == 1
            assert activity["services"]["bet"]["statuses"] == {"Completed": 1, "In Progress": 1, "Rain Delay": 1}
            assert "Sat" in activity["services"]["bet"]["dates"]
            assert "Mon" not in activity["services"]["bet"]["dates"]
            assert counts["brand_today"] == int(date.today().weekday() == 5)
            assert counts["calibration_today"] == int(date.today().weekday() == 2)
            assert "other notes" not in result.text
            if user == "member":
                assert client.get(endpoint.replace("/3/", "/4/")).status_code == 403


def test_prior_cycle_evidence_undo(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    workspace = "/api/workspaces/3"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        backlog = workspace + "/pmt-carryover"
        evidence = client.get(backlog + "/records").json()[0]
        review = {"status": "Resolved / Completed", "priority": False, "reason": "Completion evidence",
                  "version": evidence["version"]}
        assert client.post(backlog + "/records/1", json=review, headers=headers).status_code == 400
        assert client.post(backlog + "/records/1", json={**review, "confirm": True}, headers=headers).status_code == 200
        assert client.post(backlog + "/records/1", json={**review, "confirm": True}, headers=headers).status_code == 409
        assert client.get(backlog).json()["totals"]["Carryover Stores"] == 0
        with api_environment.begin() as connection:
            connection.exec_driver_sql("insert into fp_member.stores (store_number, assigned_pmt_employee_id, active, created_at, updated_at) values ('45555', 2, true, now(), now())")
        importer = backlog + "/imports"
        dates = {"name": "cancelled.csv", "start": "2025-01-01", "end": "2025-01-31"}
        upload = (b"Number,Site Number,State,Work type,PM Technician\n"
                  b"CWO-101,45555,Cancelled,Planned Maintenance,Prior PMT\n"
                  b"CWO-101,45555,Cancelled,Planned Maintenance,Prior PMT\n"
                  b"OTHER,45555,Cancelled,Corrective,Prior PMT\n")
        upload_headers = {**headers, "Content-Type": "application/octet-stream"}
        review = client.post(importer, params=dates, content=upload, headers=upload_headers)
        assert review.status_code == 200
        assert review.json()["counts"]["Matched stores"] == 1
        assert review.json()["counts"]["Duplicate work orders"] == 1
        params = {**dates, "confirm": "true", "review": review.json()["review"]}
        assert client.post(importer, params={**params, "end": "2025-02-01"},
                           content=upload, headers=upload_headers).status_code == 409
        assert client.post(importer.replace("/3/", "/4/"), params=params,
                           content=upload, headers=upload_headers).status_code == 403
        saved = client.post(importer, params=params, content=upload, headers=upload_headers)
        assert saved.status_code == 200 and saved.json()["created"]
        assert client.post(importer, params=params, content=upload, headers=upload_headers).json() == {
            "id": saved.json()["id"], "created": False,
        }
        assert client.get(backlog).json()["details"][0]["WO Numbers"] == "CWO-101"
        # Merge the existing store and create a second row in the same upload.
        with api_environment.begin() as connection:
            connection.exec_driver_sql("insert into fp_member.stores (store_number,active,created_at,updated_at) values ('45556',true,now(),now())")
        mixed = upload.replace(b"CWO-101", b"CWO-102") + b"CWO-103,45556,Cancelled,Planned Maintenance,Prior PMT\n"
        check = client.post(importer, params=dates, content=mixed, headers=upload_headers).json()
        assert client.post(importer, params=params | {"review":check["review"]},
                           content=mixed, headers=upload_headers).json()["created"]
        assert len(client.get(backlog).json()["details"]) == 2
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update fp_member.pmt_carryover_stores set review_reason='Later entry' where id=1")
        _undo_operation(client, headers, "Import prior-cycle cancelled PM work orders")
        assert [r["WO Numbers"] for r in client.get(backlog).json()["details"]] == ["CWO-101"]
        _undo_operation(client, headers, "Import prior-cycle cancelled PM work orders")
        assert client.get(workspace + "/undo").status_code == 409
        with api_environment.connect() as connection:
            assert connection.scalar(text("select review_reason from fp_member.pmt_carryover_stores where id=1")) == "Later entry"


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
        workspace = "/api/workspaces/3"
        current = member["rows"][0]
        edit_path = workspace + "/directory/stores/" + str(current["id"])
        change = {"version": current["updated_at"], "changes": {"store_name": "Renamed test store"}}
        assert client.patch(edit_path, json=change).status_code == 403
        assert client.patch(edit_path.replace("/3/", "/4/"), json=change, headers=headers).status_code == 403
        assert client.patch(edit_path, json={**change, "changes": {"latitude": 0}}, headers=headers).status_code == 400
        assert client.patch(edit_path, json=change, headers=headers).status_code == 200
        assert client.patch(edit_path, json=change, headers=headers).status_code == 409
        assert client.get(workspace + "/directory/stores").json()["rows"][0]["store_name"] == "Renamed test store"
        assert [run["id"] for run in client.get(workspace + "/published-schedules").json()] == [1]
        assert client.get(workspace + "/published-schedules/2").status_code == 404
        route = workspace + "/published-schedules/1"
        assert [stop["store_number"] for stop in client.get(route).json()] == ["101"]
        assert client.get(route, params={"start": "2027-02-01"}).json() == []
        assert client.get(route, params={"format": "xlsx"}).content.startswith(b"PK")
        assert client.get(route, params={"format": "pdf"}).content.startswith(b"%PDF")
        from openpyxl import load_workbook

        assignments = workspace + "/map/export"
        workbook = client.get(assignments, params={"layer": "all", "scope": "all"})
        assert workbook.is_success, workbook.text[:400]
        raw_rows = list(load_workbook(BytesIO(workbook.content), read_only=True).active.values)
        store = dict(zip(raw_rows[0], raw_rows[1]))
        assert (store["Assigned Brand Team"], store["Assigned PMT"]) == ("Existing BET team", "Field Technician")
        assert client.get(assignments.replace("/3/", "/4/"), params={"layer": "pmt", "scope": "all"}).status_code == 403
        for layer in ["pmt", "bet", "calibration"]:
            for scope in ["all", "unassigned", "coverage"]:
                exported = client.get(assignments, params={"layer": layer, "scope": scope})
                assert exported.is_success, exported.text[:300]
                assert exported.content.startswith(b"PK")
        mapped = client.get(workspace + "/map")
        assert mapped.json()["stores"][0]["pmt"] == "Field Technician"
        assert mapped.json()["stores"][0]["pmt_id"] == 1
        assert mapped.json()["stores"][0]["bet_id"] is None
        assert mapped.json()["stores"][0]["calibration_id"] is None
        assert "https://tile.openstreetmap.org" in mapped.headers["content-security-policy"]
        pmt = client.get(workspace + "/dashboard/pmt", params={"month": "2027-01"}).json()
        assert (pmt["scheduled"], pmt["completed"]) == (1, 0)
        assert pmt["technicians"][0]["technician"] == "Field Technician"
        assert client.get(workspace + "/dashboard/pmt", params={"month": "2027-99"}).status_code == 400
        assert client.get(workspace.replace("/3", "/4") + "/dashboard/pmt").status_code == 403
        assert client.get(workspace.replace("/3", "/4") + "/map").status_code == 403
        map_path = workspace + "/map"
        store = mapped.json()["stores"][0]
        proposal = {"layer": "pmt", "target": 2, "stores": [{"id": store["id"], "version": store["updated_at"]}]}
        assert client.get(map_path + "/options").json()["bet"] == [{"id": 1, "name": "Existing BET team"}]
        assert client.post(map_path + "/assign", headers=headers, json=proposal).status_code == 400
        assert client.post(map_path.replace("/3/", "/4/") + "/assign", headers=headers,
                           json={**proposal, "confirm": True}).status_code == 403
        preview = client.post(map_path + "/preview", headers=headers, json=proposal)
        assert preview.json()[0]["from"] == "Field Technician"
        assert preview.json()[0]["to"] == "Second PMT"
        assert client.get(map_path).json()["stores"][0]["pmt_id"] == 1
        assert client.post(map_path + "/assign", headers=headers, json={**proposal, "confirm": True}).status_code == 200
        assert client.post(map_path + "/assign", headers=headers, json={**proposal, "confirm": True}).status_code == 409
        reassigned = client.get(map_path).json()["stores"][0]
        assert reassigned["pmt_id"] == 2 and reassigned["bet_team_id"] == 1 and reassigned["calibration_id"] is None
        assert client.get(map_path + "/history").json()["pmt"][0]["new_technician"] == "Second PMT"
        territory = {"name": "Fixture territory", "type": "PMT", "color": "#007d57",
                     "vertices": [[-82.41, 40.1], [-82.39, 40.09], [-82.38, 40.11]]}
        created = client.post(map_path + "/territory", headers=headers, json=territory)
        assert created.status_code == 200
        area = client.get(map_path).json()["areas"][0]
        assert area["geometry"]["coordinates"][0][0] == area["geometry"]["coordinates"][0][-1]
        endpoint = map_path + "/territory/" + str(area["id"])
        assert client.post(endpoint, headers=headers, json={"name": "Edited territory", "color": "#123456",
                           "version": area["updated_at"]}).status_code == 200
        current_area = client.get(map_path).json()["areas"][0]
        assert current_area["geometry"] == area["geometry"]
        assert client.post(endpoint, headers=headers, json={"remove": True, "confirm": True,
                           "version": current_area["updated_at"]}).status_code == 200
        assert not client.get(map_path).json()["areas"]
        assert client.get(map_path).json()["stores"][0]["pmt_id"] == 2
        backlog = workspace + "/pmt-carryover"
        backlog_view = client.get(backlog, params={"technician": 2})
        assert backlog_view.status_code == 200
        assert backlog_view.json()["totals"]["Carryover Stores"] == 1
        assert backlog_view.json()["details"][0]["WO Numbers"] == "PM-1001"
        dashboard_path = backlog + "?summary=dashboard"
        assert client.get(dashboard_path.replace("/3/", "/4/")).status_code == 403
        prior = client.get(dashboard_path).json()
        assert prior["totals"] == backlog_view.json()["totals"]
        assert [row["employee_id"] for row in prior["summary"]] == [2]
        assert "PM-1001" not in str(prior)
        assert client.get(backlog, params={"scope": "unassigned"}).json()["details"] == []
        assert client.get(backlog.replace("/3/", "/4/")).status_code == 403
        from openpyxl import load_workbook
        export = client.get(backlog, params={"format": "xlsx", "technician": 2})
        book = load_workbook(BytesIO(export.content), read_only=True)
        assert book.sheetnames == ["Technician backlog", "Carryover stores", "Needs review"]
        assert "101" in list(book["Carryover stores"].values)[1]
        book.close()
        assert client.get(backlog, params={"format": "pdf"}).content.startswith(b"%PDF")
        evidence = client.get(backlog + "/records").json()[0]
        review = {"status": "Resolved / Completed", "priority": False, "reason": "Completion evidence",
                  "version": evidence["version"]}
        assert client.post(backlog + "/records/1", json=review, headers=headers).status_code == 400
        assert client.post(backlog + "/records/1", json={**review, "confirm": True}, headers=headers).status_code == 200
        assert client.post(backlog + "/records/1", json={**review, "confirm": True}, headers=headers).status_code == 409
        assert client.get(backlog).json()["totals"]["Carryover Stores"] == 0
        assert client.get(dashboard_path).json()["summary"] == []
        with api_environment.begin() as connection:
            connection.exec_driver_sql("insert into fp_member.stores (store_number, assigned_pmt_employee_id, active, created_at, updated_at) values ('45555', 2, true, now(), now())")
        importer = backlog + "/imports"
        dates = {"name": "cancelled.csv", "start": "2025-01-01", "end": "2025-01-31"}
        upload = (b"Number,Site Number,State,Work type,PM Technician\n"
                  b"CWO-101,45555,Cancelled,Planned Maintenance,Prior PMT\n"
                  b"CWO-101,45555,Cancelled,Planned Maintenance,Prior PMT\n"
                  b"OTHER,45555,Cancelled,Corrective,Prior PMT\n")
        upload_headers = {**headers, "Content-Type": "application/octet-stream"}
        review = client.post(importer, params=dates, content=upload, headers=upload_headers)
        assert review.status_code == 200
        assert review.json()["counts"]["Matched stores"] == 1
        assert review.json()["counts"]["Duplicate work orders"] == 1
        params = {**dates, "confirm": "true", "review": review.json()["review"]}
        assert client.post(importer, params={**params, "end": "2025-02-01"},
                           content=upload, headers=upload_headers).status_code == 409
        assert client.post(importer.replace("/3/", "/4/"), params=params,
                           content=upload, headers=upload_headers).status_code == 403
        saved = client.post(importer, params=params, content=upload, headers=upload_headers)
        assert saved.status_code == 200 and saved.json()["created"]
        assert client.post(importer, params=params, content=upload, headers=upload_headers).json() == {
            "id": saved.json()["id"], "created": False,
        }
        assert client.get(backlog).json()["details"][0]["WO Numbers"] == "CWO-101"
        planner = workspace + "/pmt-planning"
        technicians = client.get(planner).json()["technicians"]
        second = next(row for row in technicians if row["id"] == 2)
        selected = next(store["store_id"] for store in second["stores"] if store["store_number"] == "101")
        data = {"start": "2027-01", "end": "2027-02", "default_target": 1, "mode": "Monthly schedule with daily stops",
                "direction": "North to South", "technicians": [{"id": 2, "stores": [selected]}]}
        preview = client.post(planner + "/draft", json=data, headers=headers)
        assert preview.status_code == 200
        assert preview.json()["targets"][0]["total_cycle_capacity"] == 2
        assert [(row["store_number"], row["month_start"]) for row in preview.json()["draft"]] == [("101", "2027-01-01T00:00:00.000")]
        assert client.post(planner.replace("/3/", "/4/") + "/draft", json=data, headers=headers).status_code == 403
        assert client.post(planner + "/draft", json={**data, "technicians": [{"id": 2, "stores": [999999]}]},
                           headers=headers).status_code == 409
        saved_targets = {"confirm": True, "targets": [{"id": 2, "target": 8, "version": second["version"]}]}
        assert client.post(planner + "/targets", json=saved_targets, headers=headers).json() == {"saved": 1}
        assert client.post(planner + "/targets", json=saved_targets, headers=headers).status_code == 409
        assert next(row for row in client.get(planner).json()["technicians"] if row["id"] == 2)["saved_target"] == 8
        today = date.today()
        start = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        with api_environment.begin() as connection:
            connection.execute(text("""
                update fp_member.schedule_items set employee_id = 2, schedule_date = :start where id = 1
            """), {"start": start})
            connection.execute(text("update fp_member.pmt_schedule_runs set cycle_end = :start where id = 1"), {"start": start})
            connection.exec_driver_sql("update fp_member.stores set latitude = 40.2, longitude = -82.5 where store_number = '45555'")
        request = {"employee": 2, "start": start.strftime("%Y-%m"), "direction": "North to South"}
        conflict = client.post(planner + "/priority", json=request, headers=headers)
        assert conflict.status_code == 400 and "Reconcile" in conflict.json()["error"]
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update fp_member.pmt_schedule_runs set status='Deleted' where id=2")
        priority = client.post(planner + "/priority", json=request, headers=headers)
        assert priority.status_code == 200, priority.text
        reviewed = priority.json()
        assert [row["store_number"] for row in reviewed["route"]] == ["45555", "101"]
        order = [row["store_id"] for row in reviewed["route"]]
        assert not reviewed["issues"] and reviewed["assigned"] == 2 and reviewed["added"] == 1
        assert sum(reviewed["months"].values()) == 2 and reviewed["current"][0]["store_number"] == "101"
        for invalid in (order[::-1], [order[0]] * 2, [order[0]], [order[0], True], ["999", "101"]):
            assert client.post(planner + "/priority", json=request | {"order":invalid}, headers=headers).status_code == 400
        assert client.post(planner.replace("/3/", "/4/") + "/priority", json=request, headers=headers).status_code == 403
        assert client.post(planner + "/apply-priority", json={**request, "review": reviewed["review"]},
                           headers=headers).status_code == 409
        apply = {**request, "review": reviewed["review"], "confirm": True, "order": order}
        applied = client.post(planner + "/apply-priority", json=apply, headers=headers)
        assert applied.status_code == 200, applied.text
        assert applied.json() == {"saved": 2, "superseded": 1}
        assert client.post(planner + "/apply-priority", json=apply, headers=headers).status_code == 409
        with api_environment.connect() as connection:
            saved = connection.execute(text("""
                select st.store_number, si.status from fp_member.schedule_items si
                join fp_member.stores st on st.id = si.store_id
                order by si.id
            """)).all()
        assert saved == [("101", "Superseded"), ("45555", "Scheduled"), ("101", "Scheduled")]
        assert client.get(workspace + "/equipment").json()[0]["id"] == 1
        overview = client.get(workspace + "/equipment/1").json()
        assert overview["totals"]["completion"] == 0.5
        assert overview["summary"]["asm"][0]["open"] == 1
        assert client.get(workspace + "/equipment/1", params={"asm": "missing"}).json()["orders_total"] == 0
        assert client.get(workspace + "/work-orders").json()["rows"][0]["work_order_id"] == "WO-member"
        register = workspace + "/operations/followups"
        assert client.get(register, params={"q": "cooler"}).json()["total"] == 1
        attachment_path = register + "/1/attachments"
        assert not client.get(attachment_path).json()[0]["available"]
        assert client.get(attachment_path + "/1").status_code == 404
        pdf = b"%PDF-1.4\n%%EOF"
        mime = {"Content-Type": "application/octet-stream"}
        assert client.post(attachment_path, params={"name": "receipt.pdf"}, content=pdf, headers=mime).status_code == 403
        assert client.post(attachment_path, params={"name": "../receipt.pdf"}, content=pdf, headers={**headers, **mime}).status_code == 400
        assert client.post(attachment_path, params={"name": "receipt.pdf"}, content=b"not a PDF", headers={**headers, **mime}).status_code == 400
        upload = client.post(attachment_path, params={"name": "receipt.pdf"}, content=pdf, headers={**headers, **mime})
        assert upload.status_code == 201
        attachment_id = str(upload.json()["id"])
        downloaded = client.get(attachment_path + "/" + attachment_id)
        assert downloaded.content == pdf
        assert downloaded.headers["content-disposition"].endswith("receipt.pdf")
        assert client.get(register + "/2/attachments/" + attachment_id).status_code == 404
        assert client.get(attachment_path.replace("/3/", "/4/") + "/" + attachment_id).status_code == 403
        import_path = workspace + "/equipment/import"
        csv = (
            b"7-11 ID,Work Order,WO Description,Assigned Tech,ASM,RSM,Director,Functional Status\n"
            b"101,5001,2027 1st half bean-to-cup PM,Field Technician,Area Manager,Regional Manager,Director,Accepted\n"
        )
        import_headers = {**headers, **mime}
        preview = client.post(import_path, params={"name": "new.csv"}, content=csv, headers=import_headers)
        assert preview.status_code == 200
        validation = preview.json()
        assert validation["valid"] and validation["cycle"] == "2027 H1"
        assert len(client.get(workspace + "/equipment").json()) == 1
        options = {"name": "new.csv", "sheet": "CSV", "confirm": "true", "digest": validation["digest"],
                   "date": "2027-02-12", "cycle": "2027 H1"}
        assert client.post(import_path, params={**options, "digest": "invalid"}, content=csv, headers=import_headers).status_code == 409
        saved = client.post(import_path, params=options, content=csv, headers=import_headers)
        assert saved.status_code == 200 and saved.json()["created"]
        duplicate = client.post(import_path, params=options, content=csv, headers=import_headers)
        assert duplicate.json() == {"id": saved.json()["id"], "created": False}
        assert len(client.get(workspace + "/equipment").json()) == 2
        assert client.post(import_path.replace("/3/", "/4/"), params=options, content=csv, headers=import_headers).status_code == 403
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


def test_attendance_summary_equivalence(api_environment):
    from src.react_workflows import workspace_session
    from src.react_attendance import events, report
    from src.attendance import event_days_total
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""insert into fp_member.calloff_pto
            (employee_id,event_type,event_date,end_date,status,created_at,updated_at)
            values (1,' PTO ','2023-12-30','2024-02-01','Logged',now(),now()),
                   (1,'PTO','2024-02-29',null,'Approved',now(),now()),
                   (1,'PTO','2024-02-02',null,' Cancelled ',now(),now()),
                   (1,'Call Off','2024-02-02','2024-03-01','Denied',now(),now()),
                   (1,'Call Off','2024-02-25','2024-03-01','Approved',now(),now()),
                   (1,'No Call No Show','2024-12-31','2025-01-02','Logged',now(),now())""")
    with workspace_session(api_environment, 'fp_member') as session:
        data = events(session)
        result = report(session, '2024-02')
        row = next(entry for entry in result['summary'] if entry['id'] == 1)
        for category, key in [('PTO','pto'),('Call Off','call_off'),('No Call No Show','no_call_no_show')]:
            assert row[key+'_month'] == event_days_total(data, category, date(2024,2,1), date(2024,2,29))
            assert row[key+'_year'] == event_days_total(data, category, date(2024,1,1), date(2024,12,31))
        assert report(session, '2022-01')['summary'][0]['pto_year'] == 0


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_attendance_historical_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""insert into fp_member.calloff_pto(employee_id,event_type,event_date,status,notes,created_at,updated_at)
            values(1,'PTO','2027-01-12','Canceled','Historical absence',now(),now()),
                  (2,'PTO','2027-01-12','Cancelled','Another cancellation',now(),now()),
                  (2,'PTO','2027-01-12','Approved','Active absence',now(),now())""")
    run_browser_workflow(monkeypatch, "attendance_history.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("select status, notes from fp_member.calloff_pto order by id")).all() == [
            ("Canceled", "Correction admin"), ("Cancelled", "Another cancellation"), ("Approved", "Active absence")]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_attendance_shared_names_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from pypdf import PdfReader

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set full_name='Jordan Reed', employee_number='E' || id, team_id=1;
            insert into fp_member.calloff_pto(employee_id,event_type,event_date,end_date,status,created_at,updated_at)
            values(1,'PTO','2027-01-08','2027-01-09','Approved',now(),now()),
                  (1,'PTO','2027-03-08','2027-03-19','Approved',now(),now());
        """)
    monkeypatch.setenv("FIELD_PLANNER_ATTENDANCE_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "attendance_names.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("select employee_id, notes from fp_member.calloff_pto where employee_id=2")).one() == (2, "Updated PTO")
        assert conn.scalar(text("select count(*) from fp_outside.calloff_pto")) == 0
    book = load_workbook(tmp_path / "attendance.xlsx", read_only=True)
    rows = list(book.active.values)[1:]
    book.close()
    assert [r[0] for r in rows].count("Jordan Reed · E1") == 2
    assert [r[0] for r in rows].count("Jordan Reed · E2") == 1
    for source in ((tmp_path / "attendance.csv").read_text(),
                   " ".join(page.extract_text() for page in PdfReader(tmp_path / "attendance.pdf").pages)):
        assert "E1" in source and "E2" in source and "Updated PTO" in source


def test_attendance_create_edit_reports_and_workspace_permissions(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    route = "/api/workspaces/3/attendance"
    filters = {"start": "2027-01-01", "end": "2027-02-28", "employee": 1, "category": "Call Off"}
    body = {"employee_id": 1, "event_type": "Call Off", "event_date": "2027-01-31",
            "end_date": "2027-02-02", "status": "Approved", "approved_by": "Supervisor", "notes": "Fixture attendance"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.post(route, json=body).status_code == 403
        assert client.post(route.replace("/3/", "/4/"), headers=headers, json=body).status_code == 403
        assert client.post(route, headers=headers, json=body | {"status": "Cancelled"}).status_code == 400
        response = client.post(route, headers=headers, json=body)
        assert response.is_success, response.text
        record = response.json()["id"]
        response = client.get(route, params=filters)
        assert response.is_success, response.text
        attendance = response.json()
        row, = attendance["rows"]
        assert (row["employee"], row["notes"], row["days"]) == ("Field Technician", body["notes"], 3)
        assert attendance["totals"]["Call Off"] == 3
        assert attendance["calendar"][0]["id"] == record
        assert client.post(f"{route}/{record}", headers=headers, json=body | {
            "status": "Canceled", "version": row["version"]}).status_code == 400
        for month, days in [("2027-01", 1), ("2027-02", 2)]:
            response = client.get(route + "/report", params={"month": month})
            assert response.is_success, response.text
            assert response.json()["monthly"] == [{"employee": "Field Technician", "event_type": "Call Off", "days": days}]
        workbook = load_workbook(BytesIO(client.get(route + "/xlsx").content), read_only=True)
        assert list(workbook.active.values)[1][0] == "Field Technician"
        assert client.get(route + "/pdf").content.startswith(b"%PDF")
        assert b"Fixture attendance" in client.get(route + "/csv").content
        edit = body | {"event_type": "Left Early", "status": "Denied", "version": row["version"], "notes": "Updated note"}
        response = client.post(f"{route}/{record}", headers=headers, json=edit)
        assert response.is_success, response.text
        assert client.post(f"{route}/{record}", headers=headers, json=edit).status_code == 409
        updated = client.get(route, params=filters | {"category": "Left Early", "status": "Denied"}).json()
        assert updated["rows"][0]["notes"] == "Updated note"
        assert updated["calendar"] == []
        assert b"Updated note" not in client.get(route + "/csv").content
        assert client.post(f"{route}/{record}", headers=headers,
                           json={"remove": True, "confirm": True, "version": updated["rows"][0]["version"]}).is_success
        assert client.get(route, params=filters | {"category": ""}).json()["rows"] == []
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.calloff_pto
                (employee_id,event_type,event_date,end_date,status,created_at,updated_at)
                values(2,'Late','2027-02-01','2027-02-01','Logged',now(),now())""")
        _undo_operation(client, headers, "Delete call off / PTO event")
        _undo_operation(client, headers, "Update call off / PTO event")
        assert client.get(route, params=filters).json()["rows"][0]["notes"] == body["notes"]
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.calloff_pto where employee_id=2")) == 1
            conn.exec_driver_sql("update fp_member.calloff_pto set notes='Later edit' where employee_id=1")
        assert client.get("/api/workspaces/3/undo").status_code == 409


def test_managed_attendance_rollup_preserves_manager_scope(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    params = {"start": "2027-01-01", "end": "2027-01-31"}
    route = "/api/managed-attendance"
    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_outside.employees (full_name, role, active, created_at, updated_at)
            VALUES ('Outside Technician','PMT',true,now(),now());
            INSERT INTO fp_member.calloff_pto (employee_id, event_type, status, event_date, end_date, notes, created_at, updated_at)
            VALUES (1,'PTO','Approved','2027-01-30','2027-02-02','Managed absence',now(),now()),
                   (1,'PTO','Denied','2027-01-31',null,'Denied fixture',now(),now());
            INSERT INTO fp_outside.calloff_pto (employee_id, event_type, status, event_date, notes, created_at, updated_at)
            VALUES (1,'Call Off','Logged','2027-01-31','Outside absence',now(),now());
        """))
    for username in ["member", "manager", "admin"]:
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers, json={"identifier": username, "password": "test-password"}).is_success
            rollup = client.get(route, params=params | {"workspace": "4"})
            if username == "member":
                assert rollup.status_code == 403
                continue
            assert rollup.is_success, rollup.text
            payload = rollup.json()
            notes = {row["notes"] for row in payload["rows"]}
            expected = {"Managed absence"} if username == "manager" else {"Managed absence", "Outside absence"}
            assert notes == expected
            assert payload["totals"]["pto"] == 2
            assert payload["totals"]["call_off"] == (username == "admin")
            downloaded = client.get(route, params=params | {"format": "xlsx"})
            workbook = load_workbook(BytesIO(downloaded.content), read_only=True)
            assert "Managed absence" in next(row for row in workbook.active.values if "Managed absence" in row)
            assert (b"Outside absence" in client.get(route, params=params | {"format": "csv"}).content) == (username == "admin")
            assert client.post(route, headers=headers, json={}).status_code == 405


def test_hosted_legacy_manager_queries(api_environment, monkeypatch):
    import ast
    from src import database, manager_rollup as legacy
    from src.react_management import managed_dashboard
    from src.react_followups import followup_base_query
    from src.schedule_views import MANAGED_PMT_RUNS
    from src.weather import brand_weather_team_query

    with api_environment.connect() as conn:
        accounts = [dict(row) for row in conn.execute(text("""
            select id, username, email, first_name, last_name, account_slug, manager_user_id,
                   account_role, account_role as role from public.app_users where active=1
        """)).mappings()]
    monkeypatch.setattr(legacy, "using_hosted_database", lambda: True)
    monkeypatch.setattr(legacy, "accessible_accounts_for_current_user", lambda: accounts)
    monkeypatch.setattr(legacy, "list_app_users", lambda: accounts)
    monkeypatch.setattr(legacy, "_warn_unavailable", lambda account: pytest.fail("Unexpected excluded workspace"))
    monkeypatch.setattr(database, "get_engine", lambda schema: api_environment)
    scoped = managed_dashboard(api_environment, accounts, 1, "2")
    original = legacy.manager_rollup_dataframe(2)
    assert original["Managed Area"].tolist() == ["member Sample"]
    assert legacy.manager_rollup_totals(original) == scoped["totals"]
    assert legacy.manager_rollup_dataframe(3).empty
    from src.site_visit_planning import MANAGED_VISITS
    queries = [MANAGED_PMT_RUNS, brand_weather_team_query(), followup_base_query(), MANAGED_VISITS]
    for page in (Path(__file__).resolve().parents[1] / "pages").glob("*.py"):
        tree = ast.parse(page.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "manager_rollup_query"
                    and isinstance(node.args[1], ast.Constant)):
                queries.append(node.args[1].value)
    assert len(queries) >= 13
    for sql in queries:
        records = legacy.manager_rollup_query(2, sql, {
            "start_date":"2027-01-01", "end_date":"2027-01-31", "year_start":"2027-01-01", "year_end":"2027-12-31",
        })
        assert records.empty or set(records["Managed Area"]) == {"member Sample"}
    result = legacy.manager_rollup_query(2, "select current_setting('transaction_read_only') as mode, store_number from stores")
    assert result["mode"].tolist() == ["on"] and result["store_number"].tolist() == ["101"]
    accounts[:] = [row for row in accounts if row["id"] != 2]
    assert legacy.manager_rollup_query(2, "select store_number from stores").empty


def test_managed_followups_matches_streamlit_and_manager_scope(api_environment, monkeypatch, tmp_path):
    import sqlite3
    import pandas as pd
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import exports, manager_rollup, utils
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.followups set due_date = current_date - 1, priority = 'High'
                where issue_title = 'Inspect cooler';
            update fp_member.followups set status = 'Completed' where issue_title = 'Other task';
            insert into fp_outside.followups (issue_title, status, created_at, updated_at)
                values ('Unmanaged fixture', 'Open', now(), now());
        """)
        accounts = pd.read_sql_query("select * from public.app_users", connection).to_dict("records")
        for slug in ("member", "outside"):
            with sqlite3.connect(tmp_path / f"{slug}.db") as legacy_db:
                for table in ("followups", "employees", "stores"):
                    pd.read_sql_query(f"select * from fp_{slug}.{table}", connection).to_sql(table, legacy_db, index=False)
    for account in accounts:
        if pd.isna(account["manager_user_id"]):
            account["manager_user_id"] = None
    by_name = {account["username"]: account for account in accounts}
    monkeypatch.setattr(manager_rollup, "list_app_users", lambda: accounts)
    monkeypatch.setattr(manager_rollup, "account_db_path", lambda slug: tmp_path / f"{slug}.db")
    monkeypatch.setattr(manager_rollup, "using_hosted_database", lambda: False)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: True)
    for name in ("apply_theme", "sidebar_nav", "page_header"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    captured = {}
    monkeypatch.setattr(exports, "download_table", lambda frame, label: captured.update({
        label: (exports.csv_bytes(frame), exports.excel_bytes(frame)),
    }))
    legacy_page = Path(__file__).resolve().parents[1] / "pages/7_Follow_Ups.py"
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    route = "/api/managed-followups"
    for username in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": username, "password": "test-password"}).is_success
            response = client.get(route, params={"workspace": 4})
            if username == "member":
                assert response.status_code == 403
                assert client.get(route, params={"format": "xlsx"}).status_code == 403
                continue
            assert response.is_success
            payload = response.json()
            expected = {"Inspect cooler", "Other task"}
            if username == "admin":
                expected.add("Unmanaged fixture")
            assert {row["issue_title"] for row in payload["rows"]} == expected
            assert payload["totals"]["areas"] == (2 if username == "admin" else 1)
            assert payload["totals"]["open"] == (2 if username == "admin" else 1)
            assert payload["totals"]["overdue"] == payload["totals"]["completed"] == 1
            visible = ["manager", "member"] if username == "manager" else ["admin", "manager", "member", "outside"]
            monkeypatch.setattr(manager_rollup, "accessible_accounts_for_current_user",
                                lambda: [by_name[name].copy() for name in visible])
            monkeypatch.setattr(utils, "effective_rollup_user_id", lambda: by_name[username]["id"])
            legacy = AppTest.from_file(legacy_page, default_timeout=30).run()
            assert not legacy.exception
            assert {metric.label: int(metric.value) for metric in legacy.metric} == {
                "Managed Areas": payload["totals"]["areas"], "Open Follow-Ups": payload["totals"]["open"],
                "Overdue Follow-Ups": payload["totals"]["overdue"], "Completed": payload["totals"]["completed"],
            }
            next(control for control in legacy.checkbox if control.label == "Overdue only").check().run()
            assert not legacy.exception
            overdue = client.get(route, params={"overdue": "true", "priority": "High", "category": ""}).json()
            assert overdue["total"] == 1 and overdue["rows"][0]["issue_title"] == "Inspect cooler"
            workbook = client.get(route, params={"overdue": "true", "format": "xlsx"})
            rows = list(load_workbook(BytesIO(workbook.content), read_only=True)["Report"].values)
            assert len(rows) == 2 and rows[1][rows[0].index("issue_title")] == "Inspect cooler"
            original_csv, original_excel = captured["manager_rollup_followups"]
            root_csv = client.get(route, params={"overdue": "true", "format": "csv"}).content
            original_rows = list(load_workbook(BytesIO(original_excel), read_only=True)["Report"].values)
            assert rows[0] == original_rows[0]
            for field in ("Managed Area", "Roll-Up Manager", "issue_title", "status", "priority"):
                index = rows[0].index(field)
                assert rows[1][index] == original_rows[1][index]
            assert b"Inspect cooler" in original_csv and b"Inspect cooler" in root_csv
            assert b"Other task" not in original_csv and b"Other task" not in root_csv
            assert (b"Unmanaged fixture" in client.get(route, params={"format": "csv"}).content) == (username == "admin")
            assert client.post(route, headers=headers, json={}).status_code == 405


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_assignment_schedule_handoff_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import Workbook

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number, latitude, longitude, assigned_pmt_employee_id,
                assigned_calibration_employee_id, assigned_brand_team_id, active, created_at, updated_at)
            values ('202',40.1,-82.5,1,1,1,true,now(),now()),('303',40.3,-82.1,1,1,1,true,now(),now()),
                   ('404',40.2,-82.2,1,1,1,true,now(),now())
        """)
    for user, number in zip(("member", "manager", "admin"), ("202", "303", "404")):
        book = Workbook()
        book.active.title = "Addresses"
        book.active.append(["Location reference"])
        book.active.append(["Name", "Address", "Home Latitude", "Home Longitude"])
        book.active.append(["New Tech " + user, "1 Test Street", 40.1, -82.1])
        sheet = book.create_sheet("Route")
        sheet.append(["Preliminary assignments"])
        sheet.append(["Store Number", "Assigned PMT", "Schedule Date", "Notes"])
        sheet.append([number, "New Tech " + user, "2031-03-11", "Reviewed " + user])
        book.save(tmp_path / (user + ".xlsx"))
    monkeypatch.setenv("FIELD_PLANNER_ASSIGNMENT_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "pmt_assignment_schedule.cjs")
    with api_environment.connect() as conn:
        rows = conn.execute(text("""
            select s.store_number, e.full_name, e.home_latitude, s.assigned_brand_team_id, s.assigned_calibration_employee_id
            from fp_member.stores s join fp_member.employees e on s.assigned_pmt_employee_id=e.id
            join fp_member.schedule_items i on i.store_id=s.id and i.employee_id=e.id
            where i.schedule_date='2031-03-11' order by s.store_number
        """)).all()
        assert rows == [(n, "New Tech " + u, 40.1, 1, 1) for n, u in zip(("202", "303"), ("member", "manager"))]
        assert conn.execute(text("""
            select s.assigned_pmt_employee_id, s.assigned_brand_team_id, s.assigned_calibration_employee_id,
                   e.active, r.status from fp_member.stores s
            join fp_member.schedule_items i on i.store_id=s.id
            join fp_member.employees e on e.id=i.employee_id
            join fp_member.pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
            where s.store_number='404' and i.schedule_date='2031-03-11'
        """)).one() == (1, 1, 1, False, "Snapshot")


def test_pmt_assignment_workbook(api_environment, monkeypatch):
    import json
    from urllib.parse import quote
    from openpyxl import Workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            update fp_member.stores set assigned_calibration_employee_id=1;
            insert into fp_member.stores (store_number,active,assigned_pmt_employee_id,latitude,longitude,created_at,updated_at)
            values ('202',true,1,null,null,now(),now()), ('303',true,1,41,-81,now(),now());
            update fp_member.employees set active=false where id=2;
            insert into fp_member.map_areas (area_name,area_type,employee_id,geometry_json,assigned_store_ids,color,active,created_at,updated_at)
            values ('Original','PMT',1,'{"type":"Polygon","coordinates":[[]]}','[1,2,3]','green',true,now(),now())
        """))
    book = Workbook()
    sheet = book.active
    sheet.title = "Stores"
    sheet.append(["Preliminary assignments"])
    sheet.append(["Store Number", "Assigned PMT", "Schedule Date", "Latitude", "Longitude"])
    sheet.append(["00101", "Second PMT", "2027-01-18", 46, -81])
    sheet.append(["202", "New Technician", "2027-01-20", 40, -82])
    sheet.append(["998", "Unmatched Person", "2027-01-28"])
    home = book.create_sheet("Addresses")
    home.append(["Name", "Address", "Home Latitude", "Home Longitude"])
    home.append(["New Technician", "1 Test Street", "41", "-81"])
    home.append(["Second PMT", "2 Test Lane", "43", "-83"])
    buf = BytesIO()
    book.save(buf)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-assignment-import"
    with TestClient(create_app(), base_url=origin) as client:
        def upload(opts, endpoint=path, payload=buf.getvalue(), filename="test.xlsx"):
            return client.post(endpoint, headers={"Origin": origin, "Content-Type": "application/octet-stream",
                               "X-PMT-Options": quote(json.dumps(opts))}, params={"name": filename}, content=payload)
        assert client.post("/api/login", headers={"Origin": origin}, json={"identifier": "member", "password": "test-password"}).is_success
        options = {"sheet": "Stores", "home": "Addresses"}
        preview = upload(options)
        assert preview.is_success, preview.text
        result = preview.json()
        assert result["header"] == 2 and result["dated"] and not result["blocked"], result
        assert result["problems"][0]["Detail"] == "998"
        assert result["summary"]["Stores"] == 2 and result["summary"]["Missing Home Coordinates"] == 0
        assert [item["action"] for item in result["people"]] == ["Reactivate", "Create"]
        assert result["rows"][0]["current"] == "Field Technician"
        assert result["coordinates"] == [{"number": "202", "latitude": 40, "longitude": -82}]
        assert "Test Lane" not in preview.text
        save = options | {"mapping": result["mapping"], "addresses": result["addresses"], "signature": result["signature"],
                          "confirm": True, "confirmEmployees": True, "confirmOwnership": True, "acceptWarnings": True,
                          "fillCoordinates": True}
        settings = result["temporary"]
        proposal = {"source": save, "start": "2027-01", "end": "2027-02", "default_target": 1,
                    "name": "Proposed technicians", "mode": settings["modes"][0], "direction": settings["directions"][0],
                    "technicians": [{"id": row["id"]} for row in settings["technicians"]]}

        def draft(values, action="draft", workspace="3"):
            return client.post(f"/api/workspaces/{workspace}/pmt-planning/{action}", headers={"Origin": origin},
                               data={"plan": json.dumps(values)}, files={"workbook": ("assignments.xlsx", buf.getvalue())})

        assert draft(proposal, workspace="4").status_code == 403
        assert draft(proposal, "targets").status_code == 400
        from src import react_api
        read_plan = react_api.temporary_pmt_upload

        async def revoke_during_upload(request):
            data = await read_plan(request)
            with api_environment.begin() as connection:
                connection.exec_driver_sql("delete from public.fp_react_sessions where user_id=3")
            return data

        with monkeypatch.context() as patch:
            patch.setattr(react_api, "temporary_pmt_upload", revoke_during_upload)
            assert draft(proposal).status_code == 401
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert draft(proposal | {"source": save | {"signature": "stale"}}).status_code == 409
        temporary = draft(proposal)
        assert temporary.is_success, temporary.text
        rows = temporary.json()["draft"]
        assert {(row["technician"], row["store_number"]) for row in rows} == {
            ("Second PMT", "101"), ("New Technician", "202"),
        }
        assert next(row["latitude"] for row in rows if row["store_number"] == "101") == 46
        assert draft(proposal, "publish-review").status_code == 409
        assert draft(proposal | {"confirm": True}, "publish-new-cycle").status_code == 409
        edited = draft(proposal | {"edits": [rows[0] | {"schedule_date": "2027-01-14", "notes": "Temporary change"}]})
        assert edited.is_success, edited.text
        assert any(row["notes"] == "Temporary change" for row in edited.json()["draft"])
        report = draft(proposal | {"draft_version": temporary.json()["draft_version"]}, "draft-full")
        from openpyxl import load_workbook
        exported = list(load_workbook(BytesIO(report.content), read_only=True).active.values)
        assert len(exported) == 3 and {row[0] for row in exported[1:]} == {"Second PMT", "New Technician"}
        def draft_package(fmt, source=save):
            params = dict(source=source, sections=["pmtdraft.draft", "pmtdraft.targets"], format=fmt,
                          filters={"recipe": proposal, "version": temporary.json()["draft_version"]})
            return client.post("/api/workspaces/3/section-export", headers={"Origin": origin},
                               data={"plan": json.dumps(params)}, files={"workbook": ("assignments.xlsx", buf.getvalue())})

        selected = draft_package("xlsx")
        assert selected.is_success, selected.text[:200]
        package = load_workbook(BytesIO(selected.content), read_only=True)
        assert package.sheetnames == ["Summary", "PMT draft stops", "Monthly targets"]
        assert len(list(package.worksheets[1].values)) == 3
        assert "Test Lane" not in str([list(sheet.values) for sheet in package])
        assert draft_package("pdf").content.startswith(b"%PDF")
        assert draft_package("xlsx", save | {"signature": "stale"}).status_code == 409
        assert upload(save, path.replace("/3/", "/4/")).status_code == 403
        for key in ["confirmEmployees", "confirmOwnership", "acceptWarnings"]:
            assert upload(save | {key: False}).status_code == 400
        assert upload(save | {"signature": "stale"}).status_code == 409
        duplicate = upload({}, payload=b"Store,PMT\n101,Second PMT\n101,Field Technician\n", filename="test.csv")
        assert duplicate.json()["blocked"]
        tagged = upload({}, payload="Store,PMT\n101,Field Technician · PMT #1\n".encode(), filename="test.csv")
        assert tagged.status_code == 400 and "Import existing schedule" in tagged.text
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.employees")) == 2
            assert conn.scalar(text("select active from fp_member.employees where id=2")) is False
            assert conn.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == 0
        response = upload(save)
        assert response.is_success, response.text
        assert response.json() == {"stores": 2, "technicians": 2, "created": 1, "locations": 1}
        assert upload(save).status_code == 409
        assert draft(proposal).status_code == 409
        with api_environment.connect() as conn:
            assert conn.execute(text("""select assigned_pmt_employee_id,assigned_brand_team_id,assigned_calibration_employee_id
                                        from fp_member.stores where id=1""")).one() == (2, 1, 1)
            assert conn.execute(text("select full_name,home_address,active from fp_member.employees order by id")).all()[1:] == [
                ("Second PMT", "2 Test Lane", True), ("New Technician", "1 Test Street", True)]
            assert conn.execute(text("select employee_id,assigned_store_ids from fp_member.map_areas order by employee_id")).all() == [
                (1, "[3]"), (2, "[1]"), (3, "[2]")]
            assert conn.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == 2
            assert conn.execute(text("select latitude,longitude from fp_member.stores where id<=2 order by id")).all() == [
                (40.1, -82.4), (40, -82)]
            assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
            assert conn.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set city='Keep edit' where id=3")
            conn.exec_driver_sql("update fp_member.stores set assigned_calibration_employee_id=3 where id=3")
        assert client.get("/api/workspaces/3/undo").status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_calibration_employee_id=null where id=3")
        _undo_operation(client, {"Origin": origin}, "Import PMT store assignments")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select city from fp_member.stores where id=3")) == "Keep edit"
            assert conn.scalars(text("select active from fp_member.employees order by id")).all() == [True, False, False]
            assert conn.scalars(text("select assigned_pmt_employee_id from fp_member.stores order by id")).all() == [1, 1, 1]
            assert conn.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == 4
            assert conn.scalars(text("select assigned_store_ids from fp_member.map_areas")).all() == ["[1,2,3]"]


def test_pmt_import_existing_schedule(api_environment):
    import json
    from urllib.parse import quote
    from openpyxl import Workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    url = "/api/workspaces/3/pmt-schedule-import"
    workbook = Workbook()
    workbook.active.append(["Cover"])
    workbook.active.append(["Choose Routes"])
    routes = workbook.create_sheet("Routes")
    routes.append(["Assigned PMT", "Site Number", "Month", "Date", "Route Order", "Status", "Comments"])
    routes.append(["Technician, Field", "00101", "2028-01-01", "", 2, "Scheduled", "Visit"])
    routes.append(["Field Technician", "101", "2028-01-01", "", 3, "Scheduled", "Duplicate"])
    routes.append(["Second PMT", "Store #101", "", "2028-02-08", 4, "Completed", "Finished"])
    routes.append(["Missing Employee", "999", "", "invalid", 1, "", ""])
    buffer = BytesIO()
    workbook.save(buffer)

    with TestClient(create_app(), base_url=origin) as client:
        def upload(options=None, path=url, name="plan.xlsx", payload=buffer.getvalue()):
            return client.post(path, headers={
                "Content-Type": "application/octet-stream", "Origin": origin,
                "X-PMT-Options": quote(json.dumps(options or {})),
            }, params={"name": name}, content=payload)

        assert client.post("/api/login", headers={"Origin": origin}, json={"identifier": "member", "password": "test-password"}).is_success
        assert upload(name="bad.xls", payload=b"not a sheet").status_code == 400
        assert upload({"sheet": "Absent"}).status_code == 400
        assert upload().json()["missing"]
        book = Workbook()
        schedule_sheet = book.create_sheet("January")
        schedule_sheet.append(["PMT schedule"])
        for row in routes.values:
            schedule_sheet.append(row)
        file = BytesIO()
        book.save(file)
        empty = upload(payload=file.getvalue()).json()
        assert empty["missing"] and empty["sheets"] == ["Sheet", "January"]
        assert upload({"confirm": True}, payload=file.getvalue()).status_code == 400
        for invalid in [0, True, 31, "2"]:
            assert upload({"header_row": invalid}).status_code == 400
        assert upload({"sheet": "January", "header_row": 2}, payload=file.getvalue()).json()["ready"] == 2
        options = {"sheet": "Routes", "title": "Prior cycle"}
        preview = upload(options)
        assert preview.is_success, preview.text
        data = preview.json()
        assert data["ready"] == 2 and data["technicians"] == 2 and data["stores"] == 1
        assert len(data["problems"]) == 4 and not data["blocked"]
        assert [row["schedule_date"][:10] for row in data["rows"]] == ["2028-01-03", "2028-02-08"]
        assert [row["sequence_number"] for row in data["rows"]] == [1, 1]
        assert data["mapping"]["store_number"] == "Site Number"
        save = options | {"mapping": data["mapping"], "signature": data["signature"], "confirm": True}
        assert upload(save).status_code == 400
        save["acceptWarnings"] = True
        assert upload(save, path=url.replace("/3/", "/4/")).status_code == 403
        assert upload(save | {"title": "Changed"}).status_code == 409
        assert upload(save | {"mapping": data["mapping"] | {"notes": ""}}).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs")) == 2
            conn.execute(text("update fp_member.stores set active=false where id=1"))
        assert upload(save).status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.stores set active=true where id=1"))
        saved = upload(save)
        assert saved.is_success, saved.text
        assert saved.json()["created"] == 2
        assert upload(save).status_code == 409
        detail = client.get("/api/workspaces/3/pmt-manage/" + str(saved.json()["run_id"])).json()
        assert detail["name"] == "Prior cycle"
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select employee_id,store_id,status,completion_notes from fp_member.schedule_items
                where pmt_schedule_run_id=:id order by schedule_date
            """), {"id": saved.json()["run_id"]}).all() == [(1, 1, "Scheduled", "Visit"), (2, 1, "Completed", "Finished")]
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1
        csv = b"Tech,Branch,Date,State\nSecond PMT,101,2027-01-10,OH\n"
        overlap = upload(name="test.csv", payload=csv).json()
        assert overlap["mapping"]["status"] == ""
        assert "January cycle" in overlap["blocked"][0]
        assert upload({"confirm": True, "signature": overlap["signature"]}, name="test.csv", payload=csv).status_code == 409
        _undo_operation(client, {"Origin": origin}, "Import existing PMT schedule")
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select r.status, s.status, i.schedule_source, i.status, i.completion_notes
                from fp_member.schedule_items i join fp_member.schedules s on s.id=i.schedule_id
                join fp_member.pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
                where r.id=:id order by i.schedule_date
            """), {"id": saved.json()["run_id"]}).all() == [
                ("Snapshot", "Snapshot", "PMT Reconciliation Old Schedule Snapshot", status, note)
                for status, note in [("Scheduled", "Visit"), ("Completed", "Finished")]]
        assert not upload(options | {"title": "Replacement cycle"}).json()["blocked"]


def pmt_workbook_payload(extension, data):
    from zipfile import ZipFile

    if extension == "csv":
        return BytesIO("\n".join(",".join(row) for row in data).encode())
    payload = BytesIO()
    if extension == "xls":
        xlwt = pytest.importorskip("xlwt")
        book = xlwt.Workbook()
        sheet = book.add_sheet("Plan")
        for i, row in enumerate(data):
            for j, value in enumerate(row):
                sheet.write(i, j, value)
        book.save(payload)
    else:
        from openpyxl import Workbook
        workbook = Workbook()
        for row in data:
            workbook.active.append(row)
        source = BytesIO()
        workbook.save(source)
        if extension == "xlsx":
            return source
        with ZipFile(source) as original, ZipFile(payload, "w") as target:
            for name in original.namelist():
                entry = original.read(name)
                if name == "[Content_Types].xml":
                    entry = entry.replace(b"openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                                          b"ms-excel.sheet.macroEnabled.main+xml")
                target.writestr(name, entry)
    return payload


@pytest.mark.parametrize("extension", ["csv", "xls", "xlsm"])
def test_pmt_assignment_formats(api_environment, extension):
    from urllib.parse import quote
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app

    payload = pmt_workbook_payload(extension, [["Store Number", "Notes", "Assigned PMT"], ["101", "Field Technician", "Second PMT"]])
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-assignment-import?name=assignments." + extension
    with TestClient(create_app(), base_url=origin) as client:
        headers = {"Origin": origin}
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        headers["Content-Type"] = "application/octet-stream"
        preview = client.post(path, headers=headers, content=payload.getvalue())
        assert preview.is_success, preview.text
        assert preview.json()["rows"][0]["next"] == "Second PMT"
        assert preview.json()["mapping"]["technician_name"] == "Assigned PMT"
        assert preview.json()["temporary"]["technicians"][0]["id"] == 2
        headers["X-PMT-Options"] = quote(json.dumps({"confirm": True, "acceptWarnings": True,
                                                     "signature": preview.json()["signature"]}))
        result = client.post(path, headers=headers, content=payload.getvalue())
        assert result.is_success, result.text
        assert result.json()["stores"] == 1
        plan = client.get("/api/workspaces/3/pmt-planning").json()
        assert plan["technicians"][0]["name"] == "Second PMT"
        assert plan["technicians"][0]["stores"][0]["store_number"] == "101"
        with api_environment.connect() as conn:
            assert conn.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1
            assert conn.scalar(text("select assigned_brand_team_id from fp_member.stores where id=1")) == 1


@pytest.mark.parametrize("extension", ["xls", "xlsm"])
def test_pmt_import_excel_formats(api_environment, extension):
    from urllib.parse import quote
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app

    data = [["PMT", "Location", "Date"], ["Field Technician", "101", "2028-03-03"]]
    payload = pmt_workbook_payload(extension, data)
    origin = "https://field-planner.example.test"
    url = "/api/workspaces/3/pmt-schedule-import?name=test." + extension
    with TestClient(create_app(), base_url=origin) as client:
        headers = {"Origin": origin}
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        headers["Content-Type"] = "application/octet-stream"
        preview = client.post(url, headers=headers, content=payload.getvalue()).json()
        assert preview["rows"][0]["store_number"] == "101"
        headers["X-PMT-Options"] = quote(json.dumps({"confirm": True, "signature": preview["signature"]}))
        saved = client.post(url, headers=headers, content=payload.getvalue())
        assert saved.json()["created"] == 1
        detail = client.get("/api/workspaces/3/pmt-manage/" + str(saved.json()["run_id"])).json()
        assert detail["rows"][0]["schedule_date"] == "2028-03-03"


def test_pmt_selected_conflicts(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, created_at, updated_at)
            values ('202', true, 2, now(), now()), ('303', true, 1, now(), now());
            insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-04',1,1,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-05',2,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-01-06',5,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-02-01',5,3,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-07-01',5,3,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-04',6,1,2,1,'Calibration','Scheduled',false,now(),now())
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        plan = client.get(base).json()
        duplicate, mismatch, blocked = plan["cleanup"]["conflicts"]
        assert duplicate["keep"] == 1 and duplicate["owner"] == 1 and len(duplicate["rows"]) == 2
        assert mismatch["keep"] == 4 and mismatch["owner"] == 2 and blocked["issue"]
        endpoint = base + "/resolve-conflicts"
        body = {"confirm": True, "version": plan["version"], "stores": [1, 2], "notes": "Verified owners"}
        assert client.post(endpoint.replace("/3/", "/4/"), headers=headers, json=body).status_code == 403
        for invalid in ({"confirm": False}, {"stores": [1, 1]}, {"stores": []}):
            assert client.post(endpoint, headers=headers, json=body | invalid).status_code == 400
        for invalid in ({"version": "stale"}, {"stores": [1, 3]}, {"stores": [88]}):
            assert client.post(endpoint, headers=headers, json=body | invalid).status_code == 409
        response = client.post(endpoint, headers=headers, json=body)
        assert response.is_success, response.text
        assert response.json() == {"stores": 2, "moved": 1, "superseded": 1, "resequenced_rows": 2}
        assert client.post(endpoint, headers=headers, json=body).status_code == 409
        assert client.get(base).json()["cleanup"]["conflicts"] == [blocked]
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select id,employee_id,sequence_number,status from fp_member.schedule_items
                where pmt_schedule_run_id=1 order by id
            """)).all() == [(1, 1, 1, "Scheduled"), (2, 2, 1, "Transferred"), (3, 1, 2, "Completed"),
                            (4, 2, 1, "Scheduled"), (5, 2, 5, "Scheduled"), (6, 2, 5, "Scheduled"), (7, 2, 6, "Scheduled")]
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
        _undo_operation(client, headers, "Resolve PMT schedule conflicts")
        assert client.get(base).json()["cleanup"]["conflicts"] == [duplicate, mismatch, blocked]
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select id,employee_id,sequence_number,status from fp_member.schedule_items
                where pmt_schedule_run_id=1 order by id
            """)).all() == [(1, 1, 1, "Scheduled"), (2, 2, 1, "Scheduled"), (3, 1, 2, "Completed"),
                            (4, 1, 5, "Scheduled"), (5, 2, 5, "Scheduled"), (6, 2, 5, "Scheduled"), (7, 2, 6, "Scheduled")]
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1


def test_pmt_rebuild_balance(api_environment):
    from datetime import date
    from functools import partial
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.react_workflows import workspace_session
    from src.pmt_schedule_reader import read_query
    from src.pmt_planning import first_workday
    from src.pmt_reconciliation import rebuild_pmt_employee_from_current_assignments

    with api_environment.begin() as conn:
        conn.execute(text("""
            update fp_member.stores set assigned_pmt_employee_id=2;
            update fp_member.pmt_schedule_runs set direction='North to South';
            insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, latitude, longitude, created_at, updated_at)
            values ('202',true,2,42,-82,now(),now()), ('303',true,2,null,null,now(),now()),
                   ('404',true,1,39,-83,now(),now());
            insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-15',2,4,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-19',3,4,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-01-11',4,3,1,1,'Calibration','Scheduled',false,now(),now())
        """))
    with workspace_session(api_environment, "fp_member") as session:
        query = partial(read_query, session=session)
        expected = rebuild_pmt_employee_from_current_assignments(
            session, 1, 2, date(2027, 1, 1), 1, "Test", query=query, workday=partial(first_workday, query=query),
        )
        session.flush()
        stops = text("""select store_id,employee_id,schedule_date,sequence_number,status from fp_member.schedule_items
                        where pmt_schedule_run_id=1 order by store_id,employee_id,schedule_date""")
        expected_stops = session.execute(stops).all()
        session.rollback()

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        plan = client.get(base).json()
        data = {"employee": 2, "version": plan["version"], "start": "2027-01", "capacity": 1, "reason": "Test"}
        preview = base + "/preview-rebuild"
        apply = base + "/apply-rebuild"
        for invalid in [{"employee": 55}, {"capacity": 51}, {"start": "2027-07"}, {"reason": ""}]:
            assert client.post(preview, headers=headers, json=data | invalid).status_code == 400
        response = client.post(preview, headers=headers, json=data)
        assert response.is_success, response.text
        result = response.json()
        assert result["counts"]["assigned_scheduled_elsewhere_count"] == 1
        assert [row["action"] for row in result["rows"]] == ["Create", "Transfer"]
        assert [row["date"] for row in result["rows"]] == ["2027-01-04", "2027-02-01"]
        assert result["overflow"][0]["store_number"] == "303"
        assert result["removed"][0]["store_number"] == "404"
        assert client.get(base).json() == plan
        save = data | {"signature": result["signature"], "confirm": True}
        assert client.post(apply.replace("/3/", "/4/"), headers=headers, json=save).status_code == 403
        assert client.post(apply, json=save).status_code == 403
        for change in ({"confirm": False}, {"capacity": 2}, {"reason": "Changed"}):
            assert client.post(apply, headers=headers, json=save | change).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.teams where team_type='PMT'")) == 0
            conn.execute(text("update fp_member.stores set latitude=38 where id=2"))
        assert client.post(apply, headers=headers, json=save).status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.stores set latitude=42 where id=2"))
            conn.execute(text("""
                insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-01-21',4,2,2,'PMT','Completed',false,now(),now())
            """))
        blocked = client.post(preview, headers=headers, json=data).json()
        assert "Store 202" in blocked["conflicts"][0]
        assert client.post(apply, headers=headers, json=save | {"signature": blocked["signature"]}).status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set status='Cancelled' where store_id=2 and pmt_schedule_run_id is null"))
        response = client.post(apply, headers=headers, json=save)
        assert response.is_success, response.text
        assert response.json() == expected
        assert client.post(apply, headers=headers, json=save).status_code == 409
        with api_environment.connect() as conn:
            assert conn.execute(stops).all() == expected_stops
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.scalar(text("select store_id from fp_member.pmt_schedule_backlog where pmt_schedule_run_id=1")) == 3
            assert conn.scalar(text("select assigned_brand_team_id from fp_member.stores where id=1")) == 1
        _undo_operation(client, headers, "PMT rebuild and balance")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_backlog")) == 0
            assert conn.scalar(text("select count(*) from fp_member.teams where team_type='PMT'")) == 0
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where pmt_schedule_run_id=1")) == 4


def test_pmt_rotation_and_completion(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    peer = "/api/workspaces/4/pmt-planning/"
    manage = "/api/workspaces/3/pmt-manage/1"
    url = "/api/workspaces/3/pmt-planning/"
    with api_environment.begin() as conn:
        conn.execute(text("""
            insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, created_at, updated_at)
            values ('202',true,1,now(),now()), ('303',true,1,now(),now()), ('404',true,2,now(),now());
            update fp_member.schedule_items set completion_notes='Original' where id=1;
            insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-15',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-02-18',1,3,1,1,'PMT','Rain Delay',false,now(),now()),
                   (1,'2027-01-15',1,4,2,1,'Calibration','Scheduled',false,now(),now());
        """))
    with TestClient(create_app(), base_url=origin) as client:
        headers = {"Origin": origin}
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success

        def send(path, values):
            return client.post(path, json=values, headers=headers)

        def rotation(body, action=""):
            return send(url + "rotation" + action, body)

        version = client.get(manage).json()["version"]
        changes = {"version": version, "edits": [
            {"id": i, "completed_on": "2027-01-21", "note": "Service verified"} for i in (1, 2)]}
        for bad, status in (({"id": 1, "completed_on": "bad"}, 400), ({"id": 4, "completed_on": "2027-01-12"}, 409)):
            assert send(manage + "/review", {**changes, "edits": [bad]}).status_code == status
        check = send(manage + "/review", changes).json()
        assert check["rows"][0]["notes"] == "Original | Completed on 2027-01-21 | Service verified"
        commit = changes | {"confirm": True, "signature": check["signature"]}
        assert send(manage + "/save", commit).json()["updated"] == 2
        assert send(manage + "/save", commit).status_code == 409
        assert client.get(manage).json()["counts"]["manual"] == 2
        period = {"start": "2027-01", "months": 2}
        for bad, code in (({"run": 2}, 409), ({"months": 13}, 400)):
            assert rotation(period | bad).status_code == code
        result = rotation(period)
        assert result.is_success, result.text
        review = result.json()
        assert {(r["store_number"], r["status"]) for r in review["gaps"]} == {("404", "Not Scheduled"), ("303", "Rain Delay")}
        assert len(review["gaps"]) == 2
        assert [r["assigned_stores_not_scheduled"] for r in review["summary"]] == [1, 0]
        assert review["summary"][1]["scheduled_not_completed"] == 1
        assert len(review["backlog"]) == 2
        body = period | {"signature": review["signature"], "confirm": True}
        assert send(peer + "rotation-save", body).status_code == 403
        assert client.post(url + "rotation-save", json=body).status_code == 403
        assert rotation(body | {"confirm": False}, "-save").status_code == 400
        assert rotation(body | {"months": 1}, "-save").status_code == 409
        for action in ("-export", "-backlog"):
            workbook = load_workbook(BytesIO(rotation(body, action).content))
            rows = list(workbook["Report"].values)
            assert "priority_score" not in rows[0]
            assert {row[rows[0].index("store_number")] for row in rows[1:]} == {"404", "303"}
        assert rotation(body, "-save").json() == {"created": 2, "updated": 0}
        assert rotation(body, "-save").status_code == 409
        next_review = rotation(period).json()
        assert len(next_review["gaps"]) == 2
        assert [row["store_number"] for row in next_review["backlog"]].count("404") == 1
        assert sorted(row["source"] for row in next_review["backlog"] if row["store_number"] == "303") == ["Backlog", "Scheduled Item"]
        record = next(row for row in next_review["backlog"] if row["backlog_id"] and row["store_number"] == "303")
        assert record["status"] == "Not Completed"
        edits = [{"kind": "backlog", "id": record["backlog_id"], "status": "Overdue", "reason": "Changed", "notes": "Review"},
                 {"kind": "stop", "id": 3, "status": "Completed", "reason": "Completed on 2027-02-20"}]
        request = body | {"signature": next_review["signature"], "edits": edits}
        assert rotation(request | {"edits": [edits[1] | {"id": 1}]}, "-edit").status_code == 409
        assert rotation(request, "-edit").json() == {"updated": 2, "created": 0}
        assert rotation(request, "-edit").status_code == 409
        assert rotation(period).json()["gaps"][0]["store_number"] == "404"
        run = rotation({"run": 1}).json()
        assert len(run["gaps"]) == 1 and run["gaps"][0]["store_number"] == "404"
        run_body = {"run": 1, "signature": run["signature"], "confirm": True}
        assert rotation(run_body, "-save").json() == {"created": 0, "updated": 1}
        assert rotation(run_body, "-save").status_code == 409
        with api_environment.connect() as conn:
            assert conn.execute(text("select pmt_schedule_run_id from fp_member.pmt_schedule_backlog where store_id=4")).one() == (1,)
            assert conn.execute(text("select status, notes from fp_member.pmt_schedule_backlog where store_id=3")).one() == ("Overdue", "Review")
            assert conn.scalar(text("select status from fp_member.schedule_items where id=3")) == "Completed"
            assert conn.scalar(text("select status from fp_member.schedule_items where id=4")) == "Scheduled"
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2
        _undo_operation(client, headers, "Save PMT rotation gaps")
        with api_environment.connect() as conn:
            assert conn.execute(text("select pmt_schedule_run_id from fp_member.pmt_schedule_backlog where store_id=4")).one() == (None,)
        _undo_operation(client, headers, "Edit PMT carryover")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.schedule_items where id=3")) == "Rain Delay"
            assert conn.scalar(text("select status from fp_member.pmt_schedule_backlog where store_id=3")) == "Not Completed"
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2
        _undo_operation(client, headers, "Save PMT rotation gaps")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_backlog")) == 0
            assert conn.scalar(text("select status from fp_member.schedule_items where id=1")) == "Completed"


def test_pmt_cancelled_rotation_preserves_open_work(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.schedule_items set status='Cancelled' where id=1;
            insert into fp_member.stores(store_number, active, assigned_pmt_employee_id, created_at, updated_at)
            values ('202',true,1,now(),now()), ('303',true,2,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-16',2,2,1,1,'PMT','Canceled',false,now(),now());
            insert into fp_member.pmt_schedule_backlog(pmt_schedule_run_id,employee_id,store_id,cycle_start,
                cycle_end,status,reason,notes,created_at,updated_at)
            values (1,2,3,'2027-01-01','2027-06-30','Overdue','Reviewed','Keep this note',now(),now())
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/pmt-planning/rotation"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        for params in [{"start":"2027-01","months":1}, {"run":1}, {"start":"2027-01","months":1}]:
            result = client.post(endpoint, json=params).json()
            if "start" in params:
                assert len(result["gaps"]) == 3
                assert sum(row["scheduled_not_completed"] for row in result["summary"]) == 2
            response = client.post(endpoint + "-save", json={**params,"signature":result["signature"],"confirm":True})
            assert response.is_success, response.text
            assert response.json()["retained"] == len(result["gaps"]) - response.json()["created"]
    with api_environment.connect() as conn:
        assert conn.execute(text("select store_id,status from fp_member.pmt_schedule_backlog order by store_id")).all() == [
            (1,"Not Completed"),(2,"Not Completed"),(3,"Overdue")]
        assert conn.execute(text("select reason,notes from fp_member.pmt_schedule_backlog where store_id=3")).one() == (
            "Reviewed","Keep this note")
        assert conn.execute(text("select status from fp_member.schedule_items order by id")).scalars().all() == [
            "Cancelled","Canceled"]


def test_pmt_health(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    url = "/api/workspaces/3/pmt-manage/1?health=1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.get(url).status_code == 401
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(url.replace("/3/", "/4/")).status_code == 403
        assert client.get(url.replace("/1?", "/2?")).status_code == 409
        for invalid in ("employee=999", "employee=2&month=2026-12", "employee=1&month=abc"):
            assert client.get(url + "&" + invalid).status_code == 400
        first, second = client.get(url).json()
        assert first["Recommended Action"] == second["Recommended Action"] == "Protected - No Changes Needed"
        assert first["Monthly Target"] == 8 and first["months"] == {"January 2027": 1}
        assert second["Current Assigned Stores"] == 0 and second["months"] == {}
        trace_path = url + "&trace=1&employee="
        assert client.get(trace_path.replace("/3/", "/4/") + "1").status_code == 403
        assert client.get(trace_path + "999").status_code == 400
        trace = client.get(trace_path + "1").json()
        assert all(row["Pass"] for row in trace["validator"])
        assert all(row["missing"] == row["extra"] == 0 for row in trace["checks"])
        assert trace["store_trace"][0]["In Export Query"]
        assert trace["workbook_counts"][0]["Stores"] == 1
        assert client.get(trace_path + "2").json()["store_trace"] == []
        with api_environment.begin() as conn:
            conn.execute(text("""
                update fp_member.pmt_schedule_runs set default_monthly_target=1 where id=1;
                update fp_member.employees set monthly_pmt_store_target=3;
                insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, created_at, updated_at)
                values ('202',true,1,now(),now()), ('303',true,1,now(),now()), ('404',true,2,now(),now());
                insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                     pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-01-15',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                       (1,'2027-02-18',1,3,1,1,'PMT','Completed',false,now(),now()),
                       (1,'2027-07-01',1,4,2,1,'PMT','Scheduled',false,now(),now()),
                       (1,'2027-01-15',1,4,2,1,'Calibration','Scheduled',false,now(),now());
            """))
        first, second = client.get(url).json()
        assert first["Months Over Target"] == "January 2027: 2"
        assert first["Recommended Action"] == second["Recommended Action"] == "Rebuild / Balance Required"
        assert first["Accounted For"] == 3 and first["Completed"] == 1 and first["Missing From Schedule"] == 0
        assert second["Monthly Target"] == 3 and second["gaps"]["assigned_not_scheduled"] == ["404"]
        overview = url.replace("health=1", "overview=1&employee=1")
        assert client.get(overview.replace("/3/", "/4/")).status_code == 403
        assert client.get(overview + "&status=bad").status_code == 400
        completed = client.get(overview + "&status=Completed").json()
        assert completed["counts"]["completed_count"] == 1
        assert [row["store_number"] for row in completed["details"]["visible"]] == ["303"]
        january = client.get(overview + "&month=2027-01&future=1").json()
        assert january["counts"]["completed_count"] == 0 and len(january["future"]) == 2
        outside = client.get(overview.replace("employee=1", "employee=2")).json()
        assert not outside["details"]["visible"] and "2027-07" not in outside["months"]
        assert len(client.get(overview + "&status=All").json()["details"]["visible"]) == 3
        from io import BytesIO
        from openpyxl import load_workbook
        from src.react_pmt_manage import PLAN_COLUMNS
        records_path = url.split("?")[0] + "?records=xlsx"
        assert client.get(records_path.replace("/3/", "/4/")).status_code == 403
        assert client.get(records_path.replace("/1?", "/2?")).status_code == 409
        report = client.get(records_path)
        assert "pmt_schedule_plan_1.xlsx" in report.headers["content-disposition"]
        header, *stops = load_workbook(BytesIO(report.content))["Report"].values
        assert list(header) == PLAN_COLUMNS
        assert [row[4] for row in stops] == ["101", "202"]
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.stores set assigned_pmt_employee_id=2 where id=2"))
        first, second = client.get(url).json()
        assert first["Recommended Action"] == second["Recommended Action"] == "Territory Reconciliation Required"
        assert first["Future Scheduled Stores"] == 1 and first["Scheduled Not Assigned"] == 1
        assert first["gaps"]["scheduled_no_longer_assigned"] == second["gaps"]["assigned_scheduled_elsewhere"] == ["202"]
        changed = client.get(trace_path + "2").json()
        stale = client.get(overview).json()
        assert load_workbook(BytesIO(client.get(records_path).content))["Report"].max_row == 2
        assert stale["counts"]["scheduled_no_longer_assigned_count"] == 1
        assert stale["details"]["stale_scheduled"][0]["store_number"] == "202"
        assert client.get(overview.replace("employee=1","employee=2")).json()["counts"]["assigned_scheduled_elsewhere_count"] == 1
        assert any(row["store_number"] == "202" and row["Missing Stage"] for row in changed["store_trace"])
        check = client.get(url + "&employee=1").json()
        assert [r["Count"] for r in check["summary"]] == [2, 2, 1, 1, 1, 1, 0]
        assert check["assigned_missing_export"][0]["store_number"] == "303"
        assert check["stale_scheduled"][0]["assigned_technician"] == "Second PMT"
        feb = client.get(url + "&employee=1&month=2027-02").json()
        assert [r["Count"] for r in feb["summary"]] == [2, 0, 0, 0, 0, 2, 0]
        assert len(client.get(url + "&employee=2").json()["assigned_missing_export"]) == 2


def test_pmt_map_route_replacement(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            update fp_member.pmt_schedule_runs set cycle_start='2037-01-01',cycle_end='2037-06-30' where id=1;
            update fp_member.schedule_items set schedule_date='2037-01-10' where id=1;
            insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, latitude, longitude, created_at, updated_at)
            values ('202',true,1,40.3,-82.4,now(),now()), ('303',true,1,40.5,-82.4,now(),now()),
                   ('404',true,1,40.7,-82.4,now(),now()), ('505',true,1,41,-82.4,now(),now()),
                   ('606',true,2,40.4,-82.4,now(),now()), ('707',true,1,40.6,-82.4,now(),now());
            insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2037-02-09',1,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2037-04-12',1,5,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2037-02-18',2,7,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2037-03-09',1,6,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2037-02-09',1,3,1,1,'Calibration','Scheduled',false,now(),now())
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    url = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        plan = client.get(url).json()
        params = {"employee": 1, "start": "2037-02", "direction": "Store number", "version": plan["version"]}
        line = params | {"vertices": True, "points": [[-82.4, 40.7], [-82.4, 40.3]], "tolerance": 2}

        def post(action, values):
            return client.post(url + "/" + action, json=values, headers=headers)

        for bad in ({"points": [[1, 2]]}, {"points": [[0, 0], [181, 91]]}, {"tolerance": 31}):
            assert post("match-line", line | bad).status_code == 400
        clicked = post("match-line", line)
        assert clicked.is_success, clicked.text
        assert [row["store_id"] for row in clicked.json()["rows"]] == [4, 2]
        corridor = post("match-line", line | {"vertices": False}).json()
        ordered = [row["store_id"] for row in corridor["rows"]]
        assert ordered == [4, 3, 2]
        body = params | {"manual": ordered, "capacity": 2, "notes": "Map order"}
        for bad in ([6], [7], [1]):
            assert post("preview-route", body | {"manual": bad}).status_code == 409
        assert post("preview-route", body | {"start": "2020-01"}).status_code == 400
        review = post("preview-route", body)
        assert review.is_success, review.text
        data = review.json()
        comparison = data["comparison"]
        assert comparison["proposed"] == {"February 2037": 2, "March 2037": 1}
        assert comparison["saved"] == comparison["exported"] == {
            "January 2037": 1, "February 2037": 1, "April 2037": 1,
        }
        assert [(row["store_number"], row["saved"], row["exported"]) for row in comparison["missing"]] == [
            ("404", False, False), ("303", False, False),
        ]
        assert [(r["store_id"], r["Proposed Date"][:7], r["Proposed Stop"]) for r in data["rows"]] == [
            (4, "2037-02", 1), (3, "2037-02", 2), (2, "2037-03", 1)]
        assert [(r["store_id"], r["action"]) for r in data["current"]] == [(2, "Replace"), (5, "Remove from future route")]
        assert client.get(url).json() == plan
        save = body | {"signature": data["signature"], "confirm": True}
        assert client.post(url.replace("/3/", "/4/") + "/apply-route", headers=headers, json=save).status_code == 403
        for bad in ({"manual": [2, 3, 4]}, {"confirm": False}, {"capacity": 1}):
            assert post("apply-route", save | bad).status_code == 409
        result = post("apply-route", save)
        assert result.is_success, result.text
        assert result.json()["superseded"] == 2 and result.json()["export_visible_rows"] == 3
        assert post("apply-route", save).status_code == 409
        with api_environment.connect() as conn:
            assert conn.execute(text("""select status from fp_member.schedule_items where id<=6 order by id""")).scalars().all() == [
                "Scheduled", "Superseded", "Superseded", "Completed", "Scheduled", "Scheduled"]
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.execute(text("""select store_id,sequence_number from fp_member.schedule_items where pmt_schedule_run_id=1
                and employee_id=1 and work_type='PMT' and status='Scheduled' order by schedule_date,sequence_number""")).all() == [
                    (1, 1), (4, 1), (3, 2), (2, 1)]
        _undo_operation(client, headers, "PMT map route replacement")
        assert client.get(url).json()["rows"] == plan["rows"]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_transfer_preview_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set assigned_pmt_employee_id=2;
            insert into fp_member.stores(store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',40.1,-82.5,1,true,now(),now()),('303',40.3,-82.1,2,true,now(),now()),
                   ('404',40.2,-82.2,2,true,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-11',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-02-01',1,4,2,1,'PMT','Scheduled',false,now(),now());
        """)
    run_browser_workflow(monkeypatch, "pmt_transfer.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select employee_id from fp_member.schedule_items where store_id=1")) == 1
        assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 3


def test_pmt_assignment_conflict_dates_match_each_owner(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update stores set assigned_pmt_employee_id=2;
            insert into employees(full_name,role,active,created_at,updated_at)
            values ('Field Technician','PMT',true,now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-01',1,1,2,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-08',2,1,3,1,'PMT','Needs Rescheduled',false,now(),now()),
                   (1,'2027-01-09',3,1,3,1,'PMT','Skipped',false,now(),now()),
                   (1,'2027-01-11',4,1,3,2,'PMT','Scheduled',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-manage/1?employee=2&direction=Store+number"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        row, = client.get(path).json()
        assert row["scheduled_count"] == 3
        assert [(stop["technician"],stop["schedule_date"][:10]) for stop in row["conflicting_stops"]] == [
            ("Field Technician · PMT #3","2027-01-08"), ("Field Technician · PMT #1","2027-01-10")]


def test_pmt_add_transfer_and_fill(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            update fp_member.stores set assigned_pmt_employee_id=2;
            insert into fp_member.stores (store_number, active, assigned_pmt_employee_id, latitude, longitude, created_at, updated_at)
            values ('202',true,2,42,-82,now(),now()), ('303',true,2,39,-84,now(),now()),
                   ('404',true,1,39,-83,now(),now());
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin) as client:
        def preview(data):
            return client.post(base + "/preview-add", headers=headers, json=data)

        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        plan = client.get(base).json()
        options = {"employee": 2, "direction": "North to South"}
        pool = client.get(base, params=options).json()
        assert [item["store_number"] for item in pool] == ["202", "101", "303"]
        assert pool[1]["conflict"] and "home_latitude" not in pool[0]
        params = options | {"manual": [3], "auto": True, "capacity": 1, "start": "2027-01", "end": "2027-03",
                            "version": plan["version"], "notes": "Add and transfer"}
        assert preview(params | {"manual": [1]}).status_code == 409
        assert preview(params | {"manual": [4]}).status_code == 409
        assert preview(params | {"manual": [3,3]}).status_code == 400
        assert preview(params | {"capacity": 0}).status_code == 400
        with api_environment.begin() as conn:
            conn.execute(text("""
                insert into fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-01-25',3,3,2,'PMT','Scheduled',false,now(),now())
            """))
        assert preview(params).status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set status='Cancelled' where store_id=3"))
        manual = preview(params | {"auto": False})
        assert manual.is_success, manual.text
        assert [r["store_number"] for r in manual.json()["rows"]] == ["303"]
        params["transfer"] = True
        proposed = preview(params)
        assert proposed.is_success, proposed.text
        rows = proposed.json()["rows"]
        assert [r["store_number"] for r in rows] == ["303", "202", "101"]
        assert [r["Proposed Date"][:10] for r in rows] == ["2027-01-04", "2027-02-01", "2027-03-01"]
        assert proposed.json()["current"][0]["technician"] == "Field Technician"
        save = params | {"signature": proposed.json()["signature"], "confirm": True}
        assert client.get(base).json() == plan
        endpoint = base + "/apply-add"
        assert client.post(endpoint.replace("/3/", "/4/"), headers=headers, json=save).status_code == 403
        assert client.post(endpoint, headers=headers, json=save | {"confirm": False}).status_code == 409
        assert client.post(endpoint, headers=headers, json=save | {"notes": "Changed"}).status_code == 409
        result = client.post(endpoint, headers=headers, json=save)
        assert result.is_success, result.text
        assert result.json()["created"] == 3 and result.json()["superseded"] == 1
        assert client.post(endpoint, headers=headers, json=save).status_code == 409
        saved = client.get(base).json()
        assert saved["counts"]["active"] == 3 and saved["counts"]["technicians"] == 1
        assert all(row["employee_id"] == 2 and row["editable"] for row in saved["rows"])
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.schedule_items where id=1")) == "Transferred"
            assert conn.scalar(text("select assigned_brand_team_id from fp_member.stores where id=1")) == 1
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1

        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set status='Completed' where store_id=3 and pmt_schedule_run_id=1"))
        completed = client.get(base).json()
        options = params | {"version": completed["version"], "include_active": True}
        assert preview(options).status_code == 409
        assert len(preview(options | {"manual": []}).json()["rows"]) == 2
        assert client.get("/api/workspaces/3/undo").status_code == 409


def test_pmt_outside_period_and_plan_cleanup(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            VALUES (1,'2026-12-15',1,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-07-12',1,1,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-07-12',1,1,1,null,'Calibration','Scheduled',false,now(),now());
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        plan = client.get(base).json()
        assert [row["active"] for row in plan["cleanup"]["outside"]] == [False, True]
        assert plan["cleanup"]["breakdown"] == {"completed": 1, "scheduled": 2}
        archive = base + "/archive-outside"
        body = {"version": plan["version"], "ids": [3], "notes": "Outside June cycle", "confirm": True}
        for invalid in ([1], [2], [2, 3], [4], []):
            assert client.post(archive, headers=headers, json=body | {"ids": invalid}).status_code == 409
        assert client.post(archive.replace("/3/", "/4/"), headers=headers, json=body).status_code == 403
        assert client.post(archive, headers=headers, json=body | {"confirm": False}).status_code == 400
        assert client.post(archive, headers=headers, json=body).json()["count"] == 1
        assert client.post(archive, headers=headers, json=body).status_code == 409
        plan = client.get(base).json()
        assert plan["cleanup"]["total"] == 3 and plan["counts"]["active"] == 1
        assert [r["status"] for r in plan["cleanup"]["outside"]] == ["Completed", "Archived"]
        assert plan["cleanup"]["outside"][1]["notes"].endswith("Outside June cycle")
        delete = base + "/delete-plan"
        body = {"version": plan["version"], "confirm": True, "confirmation": "DELETE"}
        assert client.post(delete, headers=headers, json=body | {"confirmation": "no"}).status_code == 400
        assert client.post(delete, headers=headers, json=body | {"confirm": False}).status_code == 400
        assert client.post(delete, headers=headers, json=body | {"version": "stale"}).status_code == 409
        assert client.post(delete.replace("/3/", "/4/"), headers=headers, json=body).status_code == 403
        assert client.post(delete, headers=headers, json=body).json()["count"] == 3
        assert client.post(delete, headers=headers, json=body).status_code == 409
        assert client.get(base).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.pmt_schedule_runs where id=1")) == "Deleted"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where pmt_schedule_run_id=1")) == 0
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where work_type='Calibration'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.schedules where id=1")) == 1
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where status='Completed'")) == 2
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1
        undo = "/api/workspaces/3/undo"
        for label in ("PMT plan deletion", "PMT out-of-period cleanup"):
            point = client.get(undo).json()
            assert point["label"] == label and point["targeted"]
            body = {"version":point["version"], "confirmation":"UNDO"}
            assert client.post(undo, headers=headers, json=body).is_success
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where pmt_schedule_run_id=1")) == 3
            assert conn.scalar(text("select status from fp_member.schedule_items where id=3")) == "Scheduled"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where work_type='Calibration'")) == 1


def test_pmt_cross_month_moves_check_final_coverage(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',1,true,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-02-01',1,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-04-02',1,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-03-01',1,2,1,null,'PMT','Scheduled',false,now(),now())
        """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/pmt-manage/1"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        version = client.get(base).json()["version"]
        def review(first, second):
            edits = [{"id": i, "date": day, "status":"Scheduled", "sequence": i} for i, day in enumerate([first,second],1)]
            return client.post(base + "/review", json={"edits": edits, "version": version})
        overlap = review("2027-03-01", "2027-03-05")
        assert overlap.status_code == 409 and "Store 202" in overlap.text and "Published route" in overlap.text
        completed = review("2027-04-01", "2027-05-05")
        assert completed.status_code == 409 and "Store 101" in completed.text and "January cycle" in completed.text
        assert review("2027-02-01", "2027-01-05").is_success
        assert client.get(base).json()["version"] == version


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires React and Playwright")
def test_pmt_plan_summary_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('202',1,true,now(),now()),('303',1,true,now(),now()),('404',2,true,now(),now());
            update pmt_schedule_runs set store_count=8 where id=1;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,completion_notes,rain_delay,created_at,updated_at)
            values (1,'2027-01-11',2,2,1,1,'PMT','Completed','Completed on 2027-01-11',false,now(),now()),
                   (1,'2027-02-01',1,3,1,1,'PMT','Completed','Prior status',false,now(),now()),
                   (1,'2027-03-01',1,4,2,1,'PMT','Skipped','Deferred',false,now(),now());
        """)
    run_browser_workflow(monkeypatch, "pmt_summary.cjs")


def test_pmt_published_manual_review_and_removal(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, assigned_pmt_employee_id,
                                          active, created_at, updated_at)
            VALUES ('202','South',39.1,-82.5,1,true,now(),now()), ('303','West',40,-83,2,true,now(),now());
            INSERT INTO fp_member.schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            VALUES (1,'2027-01-12',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-13',3,3,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-14',4,1,1,null,'Brand Enhancement','Scheduled',false,now(),now());
            UPDATE fp_member.pmt_schedule_runs set store_count=3 where id=1;
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-manage"
    with TestClient(create_app(), base_url=origin) as client:
        def change(data, action="review"):
            return client.post(base + "/1/" + action, headers=headers, json=data)

        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert [run["id"] for run in client.get(base).json()] == [1]
        assert client.get(base + "/2").status_code == 409
        assert client.get(base.replace("/3/", "/4/")).status_code == 403
        run = client.get(base + "/1").json()
        assert run["counts"]["active"] == 3
        assert {row["schedule_item_id"] for row in run["rows"] if row["editable"]} == {1, 2}
        first = {"id": 1, "date": "2027-01-14", "status": "Scheduled", "sequence": 2, "notes": "Moved"}
        second = {"id": 2, "date": "2027-01-12", "status": "Scheduled", "sequence": 1}
        body = {"edits": [first, second], "version": run["version"]}
        assert change(body | {"edits": [first]}).status_code == 400
        for invalid in [3, 4, 999]:
            assert change(body | {"edits": [{"id": invalid, "remove": True}]}).status_code == 409
        for invalid in [{"date": "2028-01-02"}, {"status": "Archived"}, {"sequence": 0}]:
            assert change(body | {"edits": [first | invalid, second]}).status_code == 400
        review = change(body)
        assert review.is_success, review.text
        assert client.get(base + "/1").json() == run
        body.update(signature=review.json()["signature"], confirm=True)
        assert client.post(base.replace("/3/", "/4/") + "/1/save", headers=headers, json=body).status_code == 403
        assert change(body | {"confirm": False}, "save").status_code == 409
        assert change(body | {"edits": [{"id": 1, "remove": True}]}, "save").status_code == 409
        saved = change(body, "save")
        assert saved.is_success, saved.text
        assert saved.json() == {"updated": 2, "removed": 0, "snapshots": 1}
        assert change(body, "save").status_code == 409
        result = client.get(base + "/1").json()
        updated = next(row for row in result["rows"] if row["schedule_item_id"] == 1)
        assert (updated["schedule_date"], updated["sequence_number"], updated["notes"]) == ("2027-01-14", 2, "Moved")
        delete = {"version": result["version"], "edits": [{"id": 2, "remove": True},
                  first | {"status": "Completed", "notes": "Completed on 2027-01-14"}]}
        delete.update(signature=change(delete).json()["signature"], confirm=True)
        assert change(delete, "save").json() == {"updated": 1, "removed": 1, "snapshots": 1}
        final = client.get(base + "/1").json()
        assert final["counts"]["manual"] == 1 and final["counts"]["active"] == 1
        assert change({"version": final["version"], "edits": [{"id": 1, "remove": True}]}).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=2")) == 1
            assert conn.scalar(text("select original_schedule_date from fp_member.schedule_items where id=1")) == date(2027,1,10)
            assert conn.scalar(text("select store_count from fp_member.pmt_schedule_runs where id=1")) == 2
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where work_type='Brand Enhancement'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.audit_log where record_id=1 and table_name='pmt_schedule_runs'")) == 2
        assert client.get(base + "/3").status_code == 409

        undo = "/api/workspaces/3/undo"
        point = client.get(undo).json()
        assert point["label"] == "PMT published stop changes"
        body = {"version":point["version"], "confirmation":"UNDO"}
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-01-12',1,2,1,'PMT','Scheduled',false,now(),now())
            """)
        assert client.post(undo, headers=headers, json=body).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("delete from fp_member.schedule_items where work_type='PMT' and pmt_schedule_run_id is null and store_id=2")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=2")
        assert client.post(undo, headers=headers, json=body).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=1 where id=2")
            conn.exec_driver_sql("update fp_member.schedule_items set completion_notes='Other service' where id=4")
        assert client.post(undo, headers=headers, json=body).is_success
        assert client.get(base + "/1").json()["counts"]["active"] == 3
        point = client.get(undo).json()
        assert client.post(undo, headers=headers, json={**body, "version":point["version"]}).is_success
        with api_environment.connect() as conn:
            assert conn.scalar(text("select schedule_date from fp_member.schedule_items where id=1")) == date(2027,1,10)
            assert conn.scalar(text("select completion_notes from fp_member.schedule_items where id=4")) == "Other service"
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_work_order_large_browser_export(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from src.react_workflows import WORK_ORDER_EXPORT_SIZE

    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(tmp_path))
    with api_environment.begin() as connection:
        connection.execute(text("""
            insert into fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, original_status, normalized_status,
                 first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            select 'member', 'bulk-' || i, '101', 'New', 'Open', now(), now(), true, now(), now()
            from generate_series(1, :n) i
        """), {"n": WORK_ORDER_EXPORT_SIZE})
    run_browser_workflow(monkeypatch, "work_order_parts.cjs")
    for index, count in [(1, WORK_ORDER_EXPORT_SIZE), (2, 1)]:
        book = load_workbook(tmp_path / f"part-{index}.xlsx", read_only=True)
        rows = iter(book["Report"].values)
        assert next(rows)[0] == "work_order_id"
        for row_index in range(count):
            expected = f"bulk-{count - row_index}" if index == 1 else "WO-member"
            assert next(rows)[0] == expected
        assert next(rows, None) is None
        book.close()


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_work_order_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    from openpyxl import Workbook, load_workbook

    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(tmp_path))
    for name, status in [("first", "Open"), ("second", "Closed Complete")]:
        book = Workbook()
        book.active.append(["Work Order", "Status", "Store Number", "Line of Service", "Closed By", "Actual Work Duration"])
        book.active.append(["WO-member", status, "101", "Maintenance", "Fixture operator", 75])
        if name == "first":
            book.active.append(["WO-member", status, "101", "Maintenance", "Fixture operator", 75])
        book.save(tmp_path / f"{name}.xlsx")
    run_browser_workflow(monkeypatch, "work_order_lifecycle.cjs")
    for name, count, expected in [
        ("duplicates", 2, "WO-member"), ("history", 2, "second.xlsx"),
        ("changes", 1, "NEWLY_COMPLETED"), ("filtered", 1, "Completed"),
        ("summary", 1, "second.xlsx"), ("orders", 1, "Completed"), ("events", 1, "NEWLY_COMPLETED"),
    ]:
        workbook = load_workbook(tmp_path / f"{name}.xlsx", read_only=True)
        rows = list(workbook["Report"].values)
        assert len(rows) == count + 1 and expected in rows[1]
        assert not set(rows[0]) & {"file_hash","source_hash","workspace_key"}
        workbook.close()
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from fp_member.pm_work_order_upload_runs")) == 0
        archived = connection.scalars(text("""select snapshot_json::jsonb from fp_member.undo_snapshots
            where action_label='Archived work order reversal' order by id""")).all()
        assert [item["run"]["id"] for item in archived] == [2, 1]
        parts = connection.scalars(text("""select snapshot_json::jsonb from fp_member.undo_snapshots
            where action_label='Work order data part v1' order by id""")).all()
        assert parts[0][0]["normalized_status"] == "Completed"
        assert parts[1][0]["upload_run_id"] == 2
        assert all(len(part) == 1 for part in parts)
        assert connection.scalar(text("select count(*) from fp_member.pm_work_order_snapshots where normalized_status='Open'")) == 2
        assert connection.scalar(text("select count(*) from fp_outside.pm_work_order_upload_runs")) == 0
        assert connection.scalar(text("select count(*) from fp_member.pm_work_order_duration_rules")) == 0


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_admin_browser_lifecycle(api_environment, monkeypatch):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column secret_question text;
            update fp_member.employees set active=false where id=2;
        """)
    run_browser_workflow(monkeypatch, "admin_lifecycle.cjs")
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 3
        assert connection.scalar(text("select count(*) from fp_member.stores")) == 2
        assert connection.scalar(text("select count(*) from fp_outside.stores")) == 1
        assert connection.execute(text(
            "select account_role, manager_user_id, active from public.app_users where id=3"
        )).one() == ("User", 2, 1)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_settings_browser_lifecycle(api_environment, monkeypatch):
    with api_environment.begin() as connection:
        connection.exec_driver_sql(Path("database_migrations/react_store_import_patterns.sql").read_text())
        connection.exec_driver_sql("""
            insert into fp_member.stores (store_number, store_name, active, created_at, updated_at)
            values ('45201', 'Disposable fixture', true, now(), now());
        """)
    run_browser_workflow(monkeypatch, "settings_lifecycle.cjs")
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from public.app_users")) == 5
        assert connection.scalar(text("select count(*) from fp_member.stores")) == 1
        assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1
        assert connection.scalar(text("select count(*) from fp_outside.stores")) == 0
        assert connection.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
        assert connection.scalar(text("select count(*) from fp_outside.audit_log where action_type='workspace data wiped'")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_workbook_undo_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import Workbook
    book = Workbook()
    book.active.title = "stores"
    book.active.append(["id", "store_number", "store_name", "active", "created_at", "updated_at"])
    book.active.append([1, "101", "Merged", True, "2026-12-01T00:00:00", "2026-12-01T00:00:00"])
    book.save(tmp_path / "restore.xlsx")
    monkeypatch.setenv("TEST_RESTORE_SHEET", str(tmp_path / "restore.xlsx"))
    run_browser_workflow(monkeypatch, "workbook_undo.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select store_name from fp_member.stores where id=1")) == "Member store"
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
        assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='workspace restore imported'")) == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_equipment_browser_parts(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from src import react_api

    pdf_reader = pytest.importorskip("pypdf").PdfReader
    monkeypatch.setenv("FIELD_PLANNER_REPORT_FIXTURE", str(tmp_path))
    monkeypatch.setattr(react_api, "EQUIPMENT_EXPORT_LIMITS", {"pdf": 1, "xlsx": 1})
    run_browser_workflow(monkeypatch, "equipment_parts.cjs")
    for label, count in [("Store", 2), ("Outstanding Equipment", 3), ("equipment", 2)]:
        ids = []
        for part in range(1, count + 1):
            name = f"{label}-{part}"
            workbook = load_workbook(tmp_path / f"{name}.xlsx", read_only=True)
            rows = list(workbook.active.values)
            assert f"Part {part} of {count}" in rows[1][0]
            workbook.close()
            pdf = pdf_reader(tmp_path / f"{name}.pdf")
            content = " ".join(page.extract_text() for page in pdf.pages)
            assert f"Part {part} of {count}" in content
            for value in ("WO-complete", "WO-open"):
                if value in rows[5]:
                    assert value in content.replace("\n", "")
                    ids.append(value)
        assert sorted(ids) == (["WO-open"] if count == 3 else ["WO-complete", "WO-open"])


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_equipment_population_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook

    export = tmp_path / "equipment.xlsx"
    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(export))
    run_browser_workflow(monkeypatch, "equipment_population.cjs", timeout=480)
    workbook = load_workbook(export, read_only=True)
    values = [str(cell) for sheet in workbook for row in sheet.values for cell in row if cell is not None]
    assert any("All outstanding work orders in reporting scope" in value for value in values)
    assert any("Bean-to-Cup" in value for value in values)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_equipment_browser_lifecycle(api_environment, monkeypatch):
    from src.build_info import build_identifier
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef1234567890abcdef1234567890abcdef12")
    build_identifier.cache_clear()
    # Three roles each import two snapshots and exercise every schedule-based panel.
    run_browser_workflow(monkeypatch, "equipment_lifecycle.cjs", timeout=900)
    build_identifier.cache_clear()
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from fp_member.equipment_reporting_snapshots")) == 7
        assert connection.scalar(text("select count(*) from fp_member.equipment_reporting_work_orders")) == 8


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_unavailable_mapping_store_import_browser(api_environment, monkeypatch, tmp_path):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    monkeypatch.setenv("FIELD_PLANNER_MAPPING_UNAVAILABLE", "1")
    with api_environment.begin() as conn:
        conn.exec_driver_sql("create table public.react_store_import_patterns (name text)")
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/store-import/patterns"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.get(path+"?details=1").json() == {"storage":"unavailable","patterns":{}}
        assert client.post(path, json={"name":"Bad","mapping":{"store_number":"Site"}}).status_code == 503
    run_browser_workflow(monkeypatch, "store_lifecycle.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.stores where store_number in ('3001','3002','3003')")) == 3
        assert conn.scalar(text("select count(*) from public.react_store_import_patterns")) == 0
        assert conn.scalar(text("select count(*) from fp_outside.stores")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_store_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql(Path("database_migrations/react_store_import_patterns.sql").read_text())
    _store_directory_browser(api_environment, monkeypatch, tmp_path)


def _store_directory_browser(api_environment, monkeypatch, tmp_path):
    import csv
    from openpyxl import load_workbook
    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    monkeypatch.setenv("FIELD_PLANNER_STORE_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "store_lifecycle.cjs")
    for number, user in enumerate(("member", "manager", "admin"), start=3001):
        affected = load_workbook(tmp_path / f"{user}-deactivation.xlsx", read_only=True)
        rows = list(affected.active.values)[1:]
        affected.close()
        assert rows[0][0] == "101" and rows[0][-1] == "PMT, BET"
        assert len(rows) == number - 3000
        assert "Duplicate store number" in (tmp_path / f"{user}-review.csv").read_text()
        with (tmp_path / f"{user}-list.csv").open(encoding="utf-8-sig") as f:
            data = csv.DictReader(f)
            row, = data
        book = load_workbook(tmp_path / f"{user}-list.xlsx", read_only=True)
        try:
            headers, values = book.active.values
            assert list(headers) == data.fieldnames
            assert values[headers.index("store_number")] == row["store_number"] == str(number)
            assert values[headers.index("store_name")] == row["store_name"] == "Edited " + user
        finally:
            book.close()


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_employee_import_browser(api_environment, monkeypatch, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql(Path("database_migrations/react_employee_import_patterns.sql").read_text())
    _employee_directory_browser(api_environment, monkeypatch, tmp_path)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.parametrize("directory", ["employees", "stores"])
def test_temporary_directory_browser(api_environment, monkeypatch, tmp_path, directory):
    monkeypatch.setenv("FIELD_PLANNER_TEMPORARY_MAPPING_FIXTURE", "1")
    run = _employee_directory_browser if directory == "employees" else _store_directory_browser
    run(api_environment, monkeypatch, tmp_path)
    with api_environment.connect() as conn:
        for kind in ("store", "employee"):
            assert not inspect(conn).has_table(f"react_{kind}_import_patterns", schema="public")
        assert conn.scalar(text("select count(*) from fp_outside.stores")) == 1


def _employee_directory_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    monkeypatch.setattr("src.store_import_mapping.PATTERN_DIRECTORY", tmp_path)
    monkeypatch.setenv("FIELD_PLANNER_EMPLOYEE_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "employee_import.cjs")
    for user in ("member", "manager", "admin"):
        book = load_workbook(tmp_path / f"{user}-employees.xlsx", read_only=True)
        try:
            header, row = book.active.values
            assert row[header.index("full_name")] == "Imported " + user
            assert row[header.index("role")] == "Calibration"
        finally:
            book.close()


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_employee_homes_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update employees set full_name='Same Name', home_address='Fixture ' || id,
                home_latitude=null, home_longitude=null, updated_at=now();
            insert into employees(full_name,role,home_address,active,created_at,updated_at)
            values ('Third Employee','PMT','Fixture 3',true,now(),now())
        """)
    def lookup(address, *args, **kwargs):
        if address == "Fixture 3":
            return {"latitude":40, "longitude":-83}, []
        return None, [{"Attempt":"Fixture source","Result":"Error: internal provider detail"}]
    monkeypatch.setattr("src.react_employees.workspace_geocoder", lambda session: lookup)
    run_browser_workflow(monkeypatch, "employee_homes.cjs")
    with api_environment.connect() as conn:
        assert conn.exec_driver_sql("select home_latitude,home_longitude from fp_member.employees order by id").all() == [
            (None,None),(39,-84),(40,-83)]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_employee_browser_lifecycle(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "employee_lifecycle.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_carryover_review_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from pypdf import PdfReader
    monkeypatch.setenv("FIELD_PLANNER_ROTATION_DIR", str(tmp_path))
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('45556',2,true,now(),now());
            insert into pmt_carryover_stores(import_id,store_id,source_start,source_end,source_store_key,
                store_number,cancelled_wo_count,source_detail,status,routing_priority,priority_reason,created_at,updated_at)
            values (1,2,'2026-07-01','2026-12-31','45556','45556',2,'{}','Open Carryover',true,'Prior PM',now(),now())
        """)
    run_browser_workflow(monkeypatch, "carryover_review.cjs")
    for user in ("member","manager","admin"):
        book = load_workbook(tmp_path / f"{user}.xlsx", read_only=True)
        assert [r[0] for r in list(book["Carryover stores"].values)[1:]] == ["101"]
        book.close()
        contents = " ".join(page.extract_text() for page in PdfReader(tmp_path / f"{user}.pdf").pages)
        assert "101" in contents and "45556" not in contents


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_rotation_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    monkeypatch.setenv("FIELD_PLANNER_ROTATION_DIR", str(tmp_path))
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores (store_number, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',1,true,now(),now()), ('321',2,true,now(),now()), ('322',2,true,now(),now())
        """)
    run_browser_workflow(monkeypatch, "pmt_rotation.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("select status, completion_notes from fp_member.schedule_items where id=1")).one() == (
            "Completed", "Completed on 2027-02-03 | Work checked")
        assert conn.execute(text("select status, notes from fp_member.pmt_schedule_backlog where store_id=2")).one() == (
            "Overdue", "Manager priority")
    files = list(tmp_path.glob("*.xlsx"))
    assert len(files) == 6
    for path in files:
        sheet = list(load_workbook(path)["Report"].values)
        assert "priority_score" not in sheet[0]
        assert {str(row[sheet[0].index("store_number")]) for row in sheet[1:]} == {"202", "321", "322"}


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.parametrize("role", ["member", "manager", "admin"])
def test_pmt_staged_previews_browser(api_environment, monkeypatch, role):
    monkeypatch.setenv("PMT_REPAIR_ROLE", role)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',40.1,-82.5,1,true,now(),now()),('303',40.3,-82.1,1,true,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-11',2,2,1,1,'PMT','Scheduled',false,now(),now());
            update fp_member.pmt_schedule_runs set direction='North to South' where id=1
        """)
    run_browser_workflow(monkeypatch, "pmt_previews.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 3
        assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='pmt schedule rebuilt' and record_id=1")) == 1
        assert conn.execute(text("""
            select to_char(schedule_date,'YYYY-MM'),count(*) from fp_member.schedule_items
            where pmt_schedule_run_id=1 and employee_id=1 and status='Scheduled' group by 1 order by 1
        """)).all() == [("2027-01",2),("2027-02",1)]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_import_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',null,null,1,true,now(),now()),('303',40.3,-82.1,1,true,now(),now()),('404',40.5,-82,1,true,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-11',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-12',3,3,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-02-01',1,4,1,1,'PMT','Scheduled',false,now(),now())
        """)
    run_browser_workflow(monkeypatch, "pmt_import.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("""
            select r.status, count(*) from fp_member.schedule_items i
            join fp_member.pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
            where i.completion_notes like '%Imported note%' and extract(day from i.schedule_date)=18
            group by r.status order by r.status
        """)).all() == [("Published", 3), ("Snapshot", 3)]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_browser_lifecycle(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores (store_number, latitude, longitude, assigned_pmt_employee_id,
                                          active, created_at, updated_at)
            values ('202',40.5,-82.6,1,true,now(),now()), ('321',40.3,-82.3,2,true,now(),now()),
                   ('322',40.3,-82.3,2,true,now(),now())
        """)

    run_browser_workflow(monkeypatch, "pmt_lifecycle.cjs", timeout=480)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_map_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    monkeypatch.setenv("FIELD_PLANNER_MAP_FIXTURE", str(tmp_path))
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number,city,latitude,longitude,active,created_at,updated_at)
            select (90000+i)::text,'Sample',38.0+i*0.001,-83.0-i*0.001,true,now(),now() from generate_series(1,520) i
        """)
    run_browser_workflow(monkeypatch, "map_lifecycle.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("""select count(*) from fp_member.stores where city='Sample'
            and assigned_pmt_employee_id is null and assigned_brand_team_id is null
            and assigned_calibration_employee_id is null""")) == 520
        assert conn.scalar(text("""select count(*) from fp_member.audit_log
            where action_type='Reversed PMT assignment'""")) == 3 * 520


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_guide_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "guide.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_pmt_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('Newer plan','2028-01-01','2028-06-30',6,10,'Published',now(),now()),
                   ('Later snapshot','2028-01-01','2028-06-30',6,10,'Snapshot',now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-02-10',1,1,2,2,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-03-10',1,1,2,2,'PMT','Scheduled',false,now(),now())
        """)
    run_hybrid_browser(tmp_path, "hybrid_pmt.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_excel_mapping_hybrid_restart(api_environment, monkeypatch, tmp_path):
    from openpyxl import Workbook
    from deploy.workbook_mappings import prepare
    from src import store_import_mapping as mappings

    monkeypatch.setattr(mappings, "PATTERN_DIRECTORY", tmp_path / "old-instance")
    mappings.save_local_store_pattern("fp_member", "Original", {"full_name":"Employee Name"}, "employees")
    mappings.save_local_store_pattern("fp_member", "Original", {"store_number":"Store Number"}, "stores")
    with api_environment.begin() as conn:
        prepare(conn, apply=True, expected="react-test")
    for kind, headers, values in [
        ("Employee", ["Employee Name", "Employee Number", "Roster label"], ["First Person", "123", "Second Person"]),
        ("Store", ["Store Number", "Store Name", "City", "State", "Latitude", "Longitude", "Location reference"],
         ["42101", "Fixture", "Dallas", "TX", 32.9, -96.8, "42102"]),
    ]:
        book = Workbook()
        book.active.append(headers)
        book.active.append(values)
        book.save(tmp_path / f"{kind}.xlsx")
    monkeypatch.setenv("FIELD_PLANNER_MAPPING_FILES", str(tmp_path))
    # Separate service processes, browser sessions and filesystems share only the test database.
    for phase in ("save", "reload"):
        root = tmp_path / phase
        root.mkdir()
        monkeypatch.setenv("FIELD_PLANNER_MAPPING_PHASE", phase)
        run_hybrid_browser(root, "excel_restart.cjs", timeout=300, startup_timeout=120)
        assert not list((root / "data" / "workspace_import_mappings").rglob("*.json"))
    with api_environment.connect() as conn:
        for kind in ("employee", "store"):
            assert conn.scalar(text(f"select count(*) from public.react_{kind}_import_patterns where workspace_user_id=3")) == 2
        assert conn.scalar(text("select count(*) from fp_member.employees")) == 2
        assert conn.scalar(text("select count(*) from fp_member.stores")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_directory_browser(api_environment, tmp_path):
    run_hybrid_browser(tmp_path, "hybrid_directory.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_operations_browser(api_environment, tmp_path):
    run_hybrid_browser(tmp_path, "hybrid_operations.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_landscaping_browser(api_environment, tmp_path):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.stores set state='OH', market='Area 1' where id=1")
    run_hybrid_browser(tmp_path, "hybrid_landscaping.cjs", timeout=480)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_map_layers_browser(api_environment, tmp_path):
    run_hybrid_browser(tmp_path, "hybrid_map_layers.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("""select area_type,active from fp_member.map_areas order by id""")).all() == [
            ("Brand Enhancement",False), ("Calibration",False), ("PMT",False)]
        assert conn.scalar(text("""select count(*) from fp_member.map_areas
            where jsonb_array_length(geometry_json::jsonb->'coordinates'->0)=5""")) == 3
        assert conn.execute(text("""select assigned_brand_team_id, assigned_calibration_employee_id,
            assigned_pmt_employee_id from fp_member.stores""")).one() == (1,None,1)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_undo_browser(api_environment, tmp_path):
    from src.database import write_undo_snapshot
    with api_environment.begin() as conn:
        conn.exec_driver_sql("set local search_path to fp_member")
        write_undo_snapshot(conn, ["stores"], "Admin record deletion")
        conn.exec_driver_sql("update stores set store_name='Edited'")
    run_hybrid_browser(tmp_path, "hybrid_undo.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select store_name from fp_member.stores")) == "Member store"
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 0
        assert conn.scalar(text("select count(*) from fp_member.audit_log where description like 'admin reversed%'")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_attendance_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("create schema fp_manager; set local search_path to fp_manager")
        Base.metadata.create_all(conn)
        conn.exec_driver_sql("""insert into fp_member.calloff_pto(employee_id,event_type,event_date,end_date,status,created_at,updated_at)
            values(1,'PTO','2024-02-28','2024-03-02','Approved',now(),now())""")
    run_hybrid_browser(tmp_path, "hybrid_attendance.cjs", timeout=480)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_managed_sections_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("create schema fp_manager; set local search_path to fp_manager")
        Base.metadata.create_all(conn)
        EquipmentReportingBase.metadata.create_all(conn)
        conn.exec_driver_sql("update fp_member.teams set active=false")
    run_hybrid_browser(tmp_path, "hybrid_managed_sections.cjs", timeout=540)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_manager_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("create schema fp_manager; set local search_path to fp_manager")
        Base.metadata.create_all(conn)
        EquipmentReportingBase.metadata.create_all(conn)
    run_hybrid_browser(tmp_path, "hybrid_manager.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_equipment_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.equipment_reporting_snapshots
                (cycle, scope_kind, scope_label, as_of, imported_by, filename, worksheet, fingerprint, row_count, validation, status)
            values ('2027-H1','Full regional snapshot','Ohio','2027-02-12','Fixture','recent.xlsx','Data','second',1,'{}','Validated');
            insert into fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            select 2, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp
            from fp_member.equipment_reporting_work_orders where snapshot_id=1 and wo='WO-open';
        """)
    run_hybrid_browser(tmp_path, "hybrid_equipment.cjs")


def run_hybrid_browser(tmp_path, script, *, timeout=180, startup_timeout=40):
    import shutil
    import socket
    import subprocess
    import sys
    import time
    from urllib.request import urlopen
    from contextlib import ExitStack

    # Run the actual supervisor without developer secrets or production settings.
    for folder in ("src", "pages", "deploy"):
        (tmp_path / folder).mkdir()
        for source in Path(folder).iterdir():
            if source.suffix in (".py", ".mjs"):
                shutil.copy(source, tmp_path / source)
    shutil.copy("app.py", tmp_path)
    (tmp_path / "prototype/src").mkdir(parents=True)
    for catalog in Path("prototype/src").glob("*.json"):
        shutil.copy(catalog, tmp_path / "prototype/src")
    (tmp_path / "prototype/dist").symlink_to(Path(os.environ["FIELD_PLANNER_BROWSER_DIST"]).resolve())
    with ExitStack() as scope:
        ports = []
        for _ in range(3):
            sock = scope.enter_context(socket.socket())
            sock.bind(("127.0.0.1", 0))
            ports.append(str(sock.getsockname()[1]))
    origin = "http://127.0.0.1:" + ports[0]
    env = {k: os.environ[k] for k in ("PATH", "PYTHONPATH", "LD_LIBRARY_PATH", "LANG") if k in os.environ}
    env.update(HOME=str(tmp_path), PORT=ports[0], FIELD_PLANNER_INTERNAL_API_PORT=ports[1],
               STREAMLIT_GLOBAL_DEVELOPMENT_MODE="false",
               FIELD_PLANNER_INTERNAL_LEGACY_PORT=ports[2], FIELD_PLANNER_API_ORIGIN=origin,
               FIELD_PLANNER_DATABASE_INSTANCE_ID="react-test", FIELD_PLANNER_ENV="test",
               DATABASE_URL=os.environ["FIELD_PLANNER_REACT_TEST_URL"], FIELD_PLANNER_PYTHON=sys.executable)
    server = subprocess.Popen(["node", "deploy/serve.mjs"], cwd=tmp_path, env=env)
    try:
        deadline = time.monotonic() + startup_timeout
        while server.poll() is None and time.monotonic() < deadline:
            try:
                with urlopen(origin + "/healthz", timeout=3) as response:
                    assert response.read() == b"ok"
                    break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("Local hybrid gateway failed its health check")
        subprocess.run(["node", "tests/browser/" + script, ports[0]], check=True, timeout=timeout)
    finally:
        server.terminate()
        server.wait(timeout=20)


def run_browser_workflow(monkeypatch, filename, *, timeout=300):
    import socket
    import subprocess
    import threading
    import time
    import uvicorn
    from src.react_api import create_app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        monkeypatch.setenv("FIELD_PLANNER_API_ORIGIN", f"http://127.0.0.1:{port}")
        app = create_app(os.environ["FIELD_PLANNER_BROWSER_DIST"])
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert server.started
            script = Path(__file__).parent / "browser" / filename
            subprocess.run(["node", str(script), str(port)], check=True, timeout=timeout)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def test_pmt_transfer_preserves_other_cycles(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    with api_environment.begin() as conn:
        conn.exec_driver_sql("SET LOCAL search_path TO fp_member")
        conn.exec_driver_sql("""
            update pmt_schedule_runs set cycle_start='2035-01-01', cycle_end='2035-06-30' where id=1;
            update schedule_items set schedule_date='2035-01-08' where id=1;
            update stores set assigned_pmt_employee_id=2 where id=1;
            insert into pmt_schedule_runs (run_name, cycle_start, cycle_end, months, default_monthly_target,
                                           status, created_at, updated_at)
            values ('Earlier','2034-01-01','2034-06-30',6,4,'Published',now(),now()),
                   ('Later','2036-01-01','2036-06-30',6,4,'Published',now(),now());
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                        pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2034-01-03',1,1,2,3,'PMT','Scheduled',false,now(),now()),
                   (1,'2036-01-07',1,1,2,4,'PMT','Scheduled',false,now(),now());
        """)

    def visits():
        with api_environment.connect() as conn:
            return conn.execute(text("""
                select pmt_schedule_run_id, employee_id, schedule_date from fp_member.schedule_items
                where store_id=1 and status='Scheduled' and pmt_schedule_run_id in (1,3,4)
                order by pmt_schedule_run_id
            """)).all()

    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success

        def compare(**extra):
            return client.post("/api/workspaces/3/pmt-reconciliation/compare", headers=headers,
                               params={"date": "2035-01-01", "all-dates": "true", "run": 1},
                               json={"stops": [1], "target": 4, **extra})

        before = visits()
        preview = compare().json()
        assert preview["impact"]["transferred"] == 1 and preview["impact"]["superseded"] == 0
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.equipment_reporting_snapshots
                    (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
                values ('2035 H1','Full regional snapshot','Ohio','2035-01-02','Fixture','correction.xlsx','Data','correction',0,'{}','Validated')
            """)
        assert compare(apply=True, signature=preview["signature"]).status_code == 409
        preview = compare().json()
        assert visits() == before
        assert compare(apply=True, signature=preview["signature"]).json() == preview["impact"]
        current, *other = visits()
        assert current[:2] == (1, 2) and date(2035, 1, 1) <= current[2] <= date(2035, 6, 30)
        assert other == before[1:] and len(other) == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_reconciliation_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.equipment_reporting_work_orders set dispatched='January';
            insert into fp_member.stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('202',40.5,-82.6,1,true,now(),now()), ('321',40.3,-82.3,2,true,now(),now()),
                   ('322',40.4,-82.4,2,true,now(),now());
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2026-12-15',1,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-07-12',1,1,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-20',2,3,1,1,'PMT','Scheduled',false,now(),now())
        """)
    monkeypatch.setenv("FIELD_PLANNER_RECON_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "reconciliation.cjs")
    for user in ("member", "manager", "admin"):
        paths = list(tmp_path.glob(f"{user}-*.xlsx"))
        assert len(paths) == 4
        for path in paths:
            workbook = load_workbook(path, read_only=True)
            try:
                assert any(str(cell) == "321" for sheet in workbook for row in sheet.values for cell in row), path.name
            finally:
                workbook.close()
    with api_environment.connect() as conn:
        assert conn.scalar(text("""select employee_id from fp_member.schedule_items
            where store_id=3 and pmt_schedule_run_id=1 and status='Scheduled'""")) == 2
        assert conn.scalar(text("select status from fp_member.schedule_items where id=2")) == "Completed"


def test_pmt_large_transfer_review(api_environment):
    import time
    from starlette.testclient import TestClient
    from src.react_api import create_app
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/pmt-reconciliation"
    params = {"date": "2027-01-01", "run": 1, "all-dates": "true"}
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            select (61000+i)::text,40.0+i/1000.0,-82.4,2,true,now(),now() from generate_series(1,120) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2027-01-01'+id,id,id,1,1,'PMT','Scheduled',false,now(),now() from stores where id>1
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        scan = client.get(base, params=params).json()
        ids = [row["schedule_item_id"] for row in scan["conflicts"]]
        assert len(ids) == 120
        payload = {"target":20,"stops":ids}
        # The rebuild also moves unselected store 101, initially missing its release month.
        blocked = client.post(base + "/compare", params=params, json=payload).json()
        assert [(r["store_number"],r["status"]) for r in blocked["overlaps"]] == [("101","Check reporting coverage")]
        assert client.post(base + "/compare", params=params,
                           json=payload | {"apply":True,"signature":blocked["signature"]}).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.equipment_reporting_work_orders set dispatched='January'")
        start = time.monotonic()
        review = client.post(base + "/compare", params=params, json=payload)
        assert review.is_success, review.text[:250]
        data = review.json()
        print(f"120 transfers previewed in {time.monotonic()-start:.2f}s")
        assert data["impact"]["transferred"] == 120
        assert not data["overlaps"]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where employee_id=2")) == 0
        start = time.monotonic()
        result = client.post(base + "/compare", params=params,
                             json=payload | {"apply":True,"signature":data["signature"],"reason":"Bulk fixture"})
        assert result.is_success, result.text[:250]
        assert result.json() == data["impact"]
        print(f"120 transfers applied in {time.monotonic()-start:.2f}s")
        with api_environment.connect() as conn:
            rows = conn.execute(text("""
                select s.store_number, i.schedule_date, i.sequence_number from fp_member.schedule_items i
                join fp_member.stores s on i.store_id=s.id
                where i.pmt_schedule_run_id=1 and i.employee_id=2 and i.status='Scheduled'
            """)).all()
        assert len(rows) == len({row.store_number for row in rows}) == 120
        assert sorted(rows) == sorted((row["store_number"], date.fromisoformat(row["schedule_date"][:10]),
                                       row["sequence_number"]) for row in data["new_schedule"]
                                      if row["technician"] == "Second PMT")


def test_pmt_transfer_projection(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-reconciliation"
    params = {"date": "2035-01-01", "all-dates": "true"}
    with api_environment.begin() as conn:
        conn.exec_driver_sql("SET LOCAL search_path TO fp_member")
        conn.exec_driver_sql("""
            update pmt_schedule_runs set cycle_start='2035-01-01', cycle_end='2035-06-30',
                direction='North to South' where id=1;
            update schedule_items set schedule_date='2035-01-08' where id=1;
            update stores set assigned_pmt_employee_id=2;
            insert into stores (store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',40.2,-82,1,true,now(),now()), ('303',40.3,-82,2,true,now(),now()),
                   ('404',null,null,2,true,now(),now()), ('505',40,-82,2,true,now(),now());
            insert into pmt_schedule_runs (run_name, cycle_start, cycle_end, months, default_monthly_target,
                                           status, created_at, updated_at)
            values ('Other run','2035-07-01','2035-12-31',6,2,'Published',now(),now());
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                        pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2034-09-02',1,5,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2035-07-05',1,5,2,3,'PMT','Scheduled',false,now(),now()),
                   (1,'2034-05-01',1,3,1,1,'PMT','Completed',false,now(),now()),
                   (1,'2035-01-08',1,1,1,null,'Calibration','Scheduled',false,now(),now());
        """)

    def state():
        with api_environment.connect() as conn:
            return [(conn.scalar(text(f"select count(*) from fp_member.{table}")),
                     conn.execute(text(f"select last_value, is_called from fp_member.{table}_id_seq")).one())
                    for table in ("teams", "schedules", "schedule_items", "pmt_schedule_runs", "pmt_schedule_backlog")]

    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        before = state()
        def compare(**extra):
            return client.post(base + "/compare", params=params, headers=headers,
                               json={"stops": [1, 2], "target": 1, **extra})

        assert compare(stops=[1, 1]).status_code == 400
        assert compare(stops=[2**64]).status_code == 400
        with monkeypatch.context() as restricted:
            restricted.setattr("src.react_api.reconciliation_preview_available", lambda _: False)
            assert client.get(base, params=params).json()["preview_available"] is False
            assert compare().status_code == 503
            assert compare(apply=True, signature="a" * 64).status_code == 503
            assert state() == before
        assert client.get(base, params=params).json()["preview_available"] is True
        preview = compare().json()
        assert preview["impact"]["transferred"] == 1 and preview["impact"]["superseded"] == 1
        assert preview["impact"]["rebuild_overflow"] == 1
        assert [row["store_number"] for row in preview["overflow"]] == ["404"]
        assert {row["store_number"] for row in preview["compare"] if row["change_status"] == "Added by rebuild"} == {
            "202", "303", "505"}
        assert any(row["store_number"] == "505" and row["change_status"] == "Removed from active route"
                   for row in preview["compare"])
        assert {row["technician"] for row in preview["new_schedule"]} == {"Field Technician", "Second PMT"}
        book = load_workbook(BytesIO(compare(export=True, signature=preview["signature"]).content), read_only=True)
        assert "Backlog Changes" in book.sheetnames
        assert "404" in list(book["Backlog Changes"].values)[1]
        book.close()
        assert state() == before
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set schedule_date='2035-05-31' where id=4"))
        blocked = compare().json()
        assert blocked["overlaps"][0]["store_number"] == "303"
        assert blocked["overlaps"][0]["status"] == "Completed"
        assert compare(apply=True, signature=blocked["signature"]).status_code == 409
        assert state() == before
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set schedule_date='2034-05-01' where id=4"))
            conn.execute(text("update fp_member.stores set store_number='222' where id=2"))
        assert compare(apply=True, signature=preview["signature"]).status_code == 409
        assert state() == before
        preview = compare().json()
        outcome = compare(apply=True, signature=preview["signature"])
        assert outcome.json() == preview["impact"]
        with api_environment.connect() as conn:
            actual = conn.execute(text("""
                select s.store_number, e.full_name, i.schedule_date, i.sequence_number
                from fp_member.schedule_items i join fp_member.stores s on s.id=i.store_id
                join fp_member.employees e on e.id=i.employee_id
                where i.pmt_schedule_run_id=1 and i.status='Scheduled'
            """)).all()
            assert sorted(actual) == sorted((row["store_number"], row["technician"],
                                             date.fromisoformat(row["schedule_date"][:10]), row["sequence_number"])
                                            for row in preview["new_schedule"])
            assert conn.execute(text("select status, employee_id from fp_member.schedule_items where id in (3,4,5) order by id")).all() == [
                ("Scheduled", 2), ("Completed", 1), ("Scheduled", 1)]
            assert conn.scalar(text("select store_id from fp_member.pmt_schedule_backlog where status='Not Scheduled'")) == 4
        _undo_operation(client, headers, "Reconcile PMT schedules")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_backlog")) == before[-1][0]
            assert conn.execute(text("select id,employee_id,status from fp_member.schedule_items where id<=5 order by id")).all() == [
                (1, 1, "Scheduled"), (2, 1, "Scheduled"), (3, 2, "Scheduled"), (4, 1, "Completed"), (5, 1, "Scheduled")]


def test_pmt_home_and_daily_routes(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_planning import DAILY_LIMIT, HOME_ROUTE, NEXT_ROUTE, FAR_RELEASE
    from openpyxl import load_workbook

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("SET LOCAL search_path TO fp_member")
        conn.exec_driver_sql("""
            insert into stores (store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',40.2,-82,1,true,now(),now()), ('303',40.21,-82.4,1,true,now(),now()),
                   ('404',40.6,-82,1,true,now(),now());
            insert into calloff_pto(employee_id,event_date,end_date,event_type,status,created_at,updated_at)
            values(1,'2030-03-04','2030-03-04','PTO','Approved',now(),now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        def plan(action="draft", **options):
            payload = {"start": "2030-03", "end": "2030-03", "default_target": 4,
                       "direction": HOME_ROUTE, "technicians": [{"id": 1}], "name": "March routing",
                       "mode": DAILY_LIMIT, "daily_limit": 1, **options}
            return client.post(base + "/" + action, headers=headers, json=payload)

        assert not client.get(base).json()["technicians"][0]["has_home"]
        assert plan().status_code == 400
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set home_latitude=40, home_longitude=-82 where id=1")
        assert plan(daily_limit=True).status_code == 400
        assert plan(daily_limit=0).status_code == 400
        first = plan().json()["draft"]
        assert [r["store_number"] for r in first] == ["101", "202", "303", "404"]
        assert [r["schedule_date"][:10] for r in first] == ["2030-03-01", "2030-03-05", "2030-03-06", "2030-03-07"]
        far = plan(default_target=2, direction=FAR_RELEASE + HOME_ROUTE).json()
        assert [r["store_number"] for r in far["draft"]] == ["101", "404"]
        assert {r["Store Number"] for r in far["unscheduled"]} == {"202", "303"}
        for day in ("2030-03-01", "2030-03-02", "2030-03-04"):
            edit = {"employee_id": 1, "store_id": 2, "sequence_number": 2, "schedule_date": day}
            assert plan(edits=[edit]).status_code == 400
        options = {"daily_limit": 2, "technicians": [{"id": 1, "direction": NEXT_ROUTE}]}
        route = plan(**options).json()
        assert [r["store_number"] for r in route["draft"]] == ["101", "303", "202", "404"]
        assert [r["schedule_date"][:10] for r in route["draft"]] == ["2030-03-01"] * 2 + ["2030-03-05"] * 2
        book = load_workbook(BytesIO(plan("draft-routes", **options).content), read_only=True)
        assert [r[3] for r in list(book.active.values)[1:]] == ["101", "303", "202", "404"]
        book.close()
        book = load_workbook(BytesIO(plan("draft-options", **options).content), read_only=True)
        fields, *results = book.active.values
        assert [row[fields.index("Route Type")] for row in results] == [HOME_ROUTE] * 4 + [NEXT_ROUTE] * 4
        assert [row[fields.index("Store Number")] for row in results] == ["101", "202", "303", "404", "101", "303", "202", "404"]
        from src.scheduler import haversine_miles
        assert results[1][fields.index("Distance From Previous Stop")] == round(haversine_miles(40.1, -82.4, 40.2, -82), 1)
        book.close()
        review = plan("publish-review", **options).json()
        published = plan("publish-new-cycle", confirm=True, signature=review["signature"], **options).json()
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select store_id, schedule_date from fp_member.schedule_items
                where pmt_schedule_run_id=:run order by sequence_number
            """), {"run": published["run_id"]}).all() == [
                (1, date(2030, 3, 1)), (3, date(2030, 3, 1)), (2, date(2030, 3, 5)), (4, date(2030, 3, 5))]
            mode, notes = conn.execute(text("""
                select schedule_mode, notes from fp_member.pmt_schedule_runs where id=:run
            """), {"run": published["run_id"]}).one()
            assert "2 per day" in mode and "PTO" in mode and NEXT_ROUTE in notes
        manage = f"/api/workspaces/3/pmt-manage/{published['run_id']}"
        preview = client.post(manage + "/preview-rebuild", headers=headers, json={
            "employee": 1, "version": client.get(manage).json()["version"], "start": "2030-03",
            "capacity": 4, "reason": "Check persisted route choices",
        })
        assert preview.is_success, preview.text
        assert [(row["store"], row["date"]) for row in preview.json()["rows"]] == [
            (row["store_number"], row["schedule_date"][:10]) for row in route["draft"]]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_priority_route_browser(api_environment, monkeypatch, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update pmt_schedule_runs set cycle_start='2035-01-01',cycle_end='2035-06-30' where id=1;
            update pmt_schedule_runs set status='Archived' where id=2;
            update schedule_items set schedule_date='2035-01-02' where id=1;
            update employees set monthly_pmt_store_target=2 where id=1;
            update pmt_carryover_stores set source_start='2024-01-01', source_end='2024-06-30';
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('45202',40.5,-82.4,1,true,now(),now()),('303',40.3,-82.4,1,true,now(),now()),
                   ('404',40.2,-82.4,1,true,now(),now()),('505',null,null,1,true,now(),now()),
                   ('606',40.6,-82.4,2,true,now(),now());
            update employees set full_name='Field Technician' where id=2
        """)
    for ext in ("csv", "xlsx", "xls"):
        content = pmt_workbook_payload(ext, [
            ["Number","Site Number","State","Work type","PM Technician","Location"],
            ["WO-"+ext,"45202","Canceled","PM","Previous technician","Test location"],
            ["R-"+ext,"303","Canceled","Corrective","Previous technician","Ignored"],
        ])
        (tmp_path / f"prior.{ext}").write_bytes(content.getvalue())
    monkeypatch.setenv("FIELD_PLANNER_PRIORITY_FIXTURE", str(tmp_path))
    with monkeypatch.context() as browser_env:
        run_browser_workflow(browser_env, "priority_route.cjs")
    with api_environment.connect() as conn:
        rows = conn.execute(text("""
            select s.store_number, extract(month from i.schedule_date), i.sequence_number
            from fp_member.schedule_items i join fp_member.stores s on i.store_id=s.id
            where i.pmt_schedule_run_id=1 and i.status='Scheduled' order by i.schedule_date, i.sequence_number
        """)).all()
        assert rows == [("101",1,1),("45202",1,2),("404",2,1),("303",2,2)]
        assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_backlog where store_id=5")) == 1
    from starlette.testclient import TestClient
    from src.react_api import create_app
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        _undo_operation(client, {"Origin":origin}, "Apply PMT priority route")
        from openpyxl import load_workbook
        path = "/api/workspaces/3/pmt-carryover"
        labels = ["Field Technician · PMT #1", "Field Technician · PMT #2"]
        mapped = client.get(path, params={"map":"true"}).json()
        assert len({mapped["colors"][name] for name in labels}) == 2
        second = client.get(path, params={"map":"true","q":"PMT #2"}).json()
        assert [point["store_number"] for point in second["territory"]] == ["606"]
        assert second["details"] == []
        book = load_workbook(BytesIO(client.get(path, params={"format":"xlsx"}).content), read_only=True)
        assert [row[0] for row in list(book["Technician backlog"].values)[1:]] == labels
        assert {row[3] for row in list(book["Carryover stores"].values)[1:]} == {labels[0]}
        book.close()
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                set local search_path to fp_member;
                update schedule_items set status='Completed' where pmt_schedule_run_id in
                    (select id from pmt_schedule_runs where status='Snapshot');
                insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    work_type,status,rain_delay,created_at,updated_at)
                values (1,'2024-05-03',1,1,1,'PMT','Complete',false,now(),now())
            """)
        evidence = {r["Store"]:r["Last Completed"] for r in client.get(path).json()["details"]}
        assert evidence == {"101":"2024-05-03","45202":None}
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_backlog")) == 0
        assert conn.execute(text("select store_id,status from fp_member.schedule_items where pmt_schedule_run_id=1")).all() == [(1,"Scheduled")]


def test_prior_cycle_review_formats_and_paging(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_carryover import parse_cancelled_import, import_review
    from src.react_workflows import workspace_session

    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/pmt-carryover/imports"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores(store_number,active,created_at,updated_at,assigned_pmt_employee_id)
            values ('45555',true,now(),now(),1),('46666',true,now(),now(),null)
        """)
    header = ["Number", "Site Number", "State", "Work type", "PM Technician", "Location", "PM Classification"]
    first = ["WO100", "45555", "Cancelled", "Planned Maintenance", "Old PMT", "First", ""]
    rows = [header, first, first,
            ["WO200", "46666", "Canceled", "", "Old PMT", "North", "PM"],
            ["IGNORE", "45555", "Cancelled", "Corrective", "", "Ignored", "PM"]]
    rows += [[f"WO-{i}", str(50000+i), "Cancelled", "PM", "", "West", ""] for i in range(249)]
    rows.append(["LAST", "Unknown", "Cancelled", "PM", "Old PMT", "Last location", ""])
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user, ext in (("member", "csv"), ("manager", "xlsx"), ("admin", "xls")):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            name = "prior." + ext
            payload = pmt_workbook_payload(ext, rows).getvalue()
            dates = dict(name=name, start="2025-02-01", end="2025-04-30")
            def send(**options):
                return client.post(endpoint, params=dates | options, content=payload,
                                   headers={"Content-Type": "application/octet-stream"})

            result = send()
            assert result.is_success, result.text
            start = result.json()
            assert start["needs_review"] == 251 and start["row_count"] == 252
            assert start["counts"]["Currently unassigned stores"] == 1
            assert start["counts"]["Duplicate work orders"] == 1
            assert start["filters"][0]["fallback"] == ["PM Classification"]
            with workspace_session(api_environment, "fp_member") as session:
                expected = import_review(session, parse_cancelled_import(name, payload))
            review = start["review"]
            assert send(page=2, review="stale").status_code == 409
            assert send(page=0).status_code == 400
            assert send(page=3, review=review).status_code == 400
            assert start["rows"] + send(page=2, review=review).json()["rows"] == expected
            flagged = [row for page in [1, 2] for row in send(scope="review", page=page, review=review).json()["rows"]]
            assert flagged == [row for row in expected if row["Reason"]]
            assert flagged[-1]["Location"] == "Last location"
            assert send(confirm="true", scope="review", review=review).status_code == 400
            if user == "member":
                assert client.post(endpoint.replace("/3/", "/4/"), params=dates, content=payload).status_code == 403
            assert send(confirm="true", review=review).json()["created"]
            assert not send(confirm="true", review=review).json()["created"]
            history = client.get(endpoint).json()["history"][0]
            assert (history["file"], history["uploaded"], history["matched"]) == (name, 254, 2)
            with api_environment.connect() as conn:
                # The same evidence uploaded in another file format retains the initial
                # import_id and appends the later batches without duplicating WOs.
                records = conn.exec_driver_sql("""
                    select cancelled_wo_count, source_detail from fp_member.pmt_carryover_stores
                    where source_start='2025-02-01' and source_end='2025-04-30'
                """).all()
                assert len(records) == 252
                assert all(count == 1 and history["id"] in detail["import_ids"] for count, detail in records)


def test_pmt_receiver_without_stores(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_planning import HOME_ROUTE

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.employees SET monthly_pmt_store_target=1,home_latitude=40,home_longitude=-82.4 WHERE id=2;
            INSERT INTO fp_member.employees(full_name,role,active,created_at,updated_at)
            VALUES ('Inactive PMT','PMT',false,now(),now()), ('Unassigned BET','BET',true,now(),now());
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/pmt-planning"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        properties = client.get(endpoint).json()
        assert properties["receivers"] == [{"id": 2, "name": "Second PMT", "saved_target": 1, "has_home": True}]
        transfer = dict(employee_id=1, target_employee_id=2, store_id=1, sequence_number=1, schedule_date="2031-03-05")
        params = dict(start="2031-03", end="2031-03", direction="North to South", default_target=3, use_saved=True,
                      technicians=[{"id": 1}], receivers=[{"id": 2, "direction": HOME_ROUTE}],
                      mode="Monthly store list only", name="First PMT route")

        def post(action="draft", **extra):
            return client.post(endpoint + "/" + action, json=params | extra)

        for identifier in (1, 3, 4, 999):
            assert post(receivers=[{"id": identifier}]).status_code == 409
        assert post(receivers=[{"id": 2, "target": 0}]).status_code == 400
        assert post(receivers=[{"id": 2}, {"id": 2}]).status_code == 400
        assert post(receivers=[], edits=[transfer]).status_code == 400
        unchanged = post().json()
        assert [(row["assigned_stores"], row["monthly_target"]) for row in unchanged["targets"]] == [(1, 10), (0, 1)]
        assert unchanged["draft"] == post(receivers=[]).json()["draft"]
        params["edits"] = [transfer]
        result = post()
        assert result.is_success, result.text
        draft = result.json()
        assert [(row["assigned_stores"], row["monthly_target"]) for row in draft["targets"]] == [(0, 10), (1, 1)]
        stop, = draft["draft"]
        assert (stop["employee_id"], stop["distance_from_home"], stop["route_direction"]) == (2, 6.9, HOME_ROUTE)
        params["draft_version"] = draft["draft_version"]
        workbook = load_workbook(BytesIO(post("draft-xlsx").content))
        assert any(cell.value == "Second PMT" for sheet in workbook for row in sheet for cell in row)
        reviewed = post("publish-review").json()
        assert not reviewed["issues"] and reviewed["owner_changes"][0]["to"] == "Second PMT"
        params.update(confirm=True, signature=reviewed["signature"])
        assert post("publish-new-cycle").status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set active=false where id=2")
        assert post("publish-new-cycle", confirm_assignments=True).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set active=true where id=2")
        saved = post("publish-new-cycle", confirm_assignments=True)
        assert saved.is_success, saved.text
        assert post("publish-new-cycle", confirm_assignments=True).status_code == 409
        assert client.get(endpoint).json()["receivers"][0]["id"] == 1
        with api_environment.connect() as conn:
            assert conn.exec_driver_sql("select assigned_pmt_employee_id,assigned_brand_team_id from fp_member.stores").one() == (2, 1)
            assert conn.exec_driver_sql("select employee_id from fp_member.schedule_items where schedule_date='2031-03-05'").scalar_one() == 2


def test_pmt_draft_ownership(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import pmt_schedule_writes

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("SET LOCAL search_path TO fp_member")
        conn.exec_driver_sql("""
            update stores set assigned_calibration_employee_id=1;
            insert into stores (store_number, latitude, longitude, assigned_pmt_employee_id, active, created_at, updated_at)
            values ('202',40.2,-82,2,true,now(),now());
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        transfer = {"employee_id": 1, "target_employee_id": 2, "store_id": 1, "sequence_number": 2,
                    "schedule_date": "2031-03-05"}
        def plan(action="draft", path=base, **options):
            payload = {"start": "2031-03", "end": "2031-03", "default_target": 2,
                       "direction": "North to South", "technicians": [{"id": 1}, {"id": 2}],
                       "name": "Draft reassignment", "mode": "Monthly store list only", "edits": [transfer], **options}
            return client.post(path + "/" + action, headers=headers, json=payload)

        def state():
            with api_environment.connect() as connection:
                return (connection.execute(text("select assigned_pmt_employee_id, assigned_brand_team_id, "
                                                "assigned_calibration_employee_id from fp_member.stores where id=1")).one(),
                        connection.scalar(text("select count(*) from fp_member.pmt_assignment_changes")))

        assert plan(path=base.replace("/3/", "/4/")).status_code == 403
        assert plan(edits=[transfer | {"target_employee_id": 999}]).status_code == 400
        assert plan(edits=[transfer | {"status": "Completed"}]).status_code == 400
        assert plan(default_target=1).status_code == 400
        assert plan("publish-review", publication="add-missing").status_code == 400
        draft = plan().json()
        assert [row["assigned_stores"] for row in draft["targets"]] == [0, 2]
        assert [r["technician"] for r in draft["draft"]] == ["Second PMT"] * 2
        review = plan("publish-review", draft_version=draft["draft_version"]).json()
        assert not review["issues"]
        change, = review["owner_changes"]
        assert (change["from"], change["to"]) == ("Field Technician", "Second PMT")
        action = "publish-new-cycle"
        options = {"confirm": True, "signature": review["signature"]}
        assert plan(action, **options).status_code == 409
        assert state() == ((1, 1, 1), 0)
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set updated_at=now() where id=1")
        assert plan(action, **options, confirm_assignments=True).status_code == 409
        options.update(signature=plan("publish-review").json()["signature"], confirm_assignments=True)
        with monkeypatch.context() as patch:
            def fail(*args, **kwargs):
                raise ValueError("Test publication failure")
            patch.setattr(pmt_schedule_writes, "publish_draft", fail)
            assert plan(action, **options).status_code == 400
        assert state() == ((1, 1, 1), 0)
        saved = plan(action, **options)
        assert saved.is_success, saved.text
        assert state() == ((2, 1, 1), 1)
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where employee_id=2 "
                                    "and pmt_schedule_run_id=:id"), {"id": saved.json()["run_id"]}) == 2
            assert conn.scalar(text("select change_source from fp_member.pmt_assignment_changes")) == "React PMT cycle publication"
        _undo_operation(client, headers, "Publish PMT cycle")
        assert state() == ((1, 1, 1), 2)
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.pmt_schedule_runs where id=:id"),
                               {"id": saved.json()["run_id"]}) == "Snapshot"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where employee_id=2 "
                                    "and pmt_schedule_run_id=:id"), {"id": saved.json()["run_id"]}) == 2
            assert conn.scalar(text("select new_employee_id from fp_member.pmt_assignment_changes order by id desc limit 1")) == 1


def test_pmt_target_reversal_preserves_other_profiles(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        def save():
            row = next(r for r in client.get(base).json()["technicians"] if r["id"] == 1)
            body = {"confirm": True, "targets": [{"id": 1, "target": 7, "version": row["version"]}]}
            assert client.post(base + "/targets", headers=headers, json=body).is_success
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.employees set monthly_pmt_store_target=9 where id=1"))
        save()
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.employees set monthly_pmt_store_target=11 where id=2"))
        _undo_operation(client, headers, "PMT Monthly targets saved")
        with api_environment.connect() as conn:
            assert conn.scalars(text("select monthly_pmt_store_target from fp_member.employees where id in (1,2) order by id")).all() == [9, 11]
        save()
        undo = "/api/workspaces/3/undo"
        version = client.get(undo).json()["version"]
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.employees set monthly_pmt_store_target=12 where id=1"))
        assert client.post(undo, headers=headers, json={"confirmation": "UNDO", "version": version}).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select monthly_pmt_store_target from fp_member.employees where id=1")) == 12


def test_pmt_locations(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.scheduler import haversine_miles
    from src import react_stores

    with api_environment.begin() as conn:
        conn.execute(text("update fp_member.stores set zip='43000', city='Fixture', state='OH'"))
        conn.execute(text("update fp_member.employees set home_address='Private location' where id=1"))
        conn.execute(text("""insert into fp_member.stores (store_number, latitude, longitude, assigned_pmt_employee_id,
                              active, created_at, updated_at, zip, city, state)
                             values ('202',40.5,-82.6,2,true,now(),now(),'43000','Fixture','OH')"""))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning"
    peer = base.replace("/3/", "/4/")
    calls = []

    def geocode(**address):
        calls.append(address)
        return {"latitude": 42, "longitude": -82, "match_quality": "Fixture match"}

    monkeypatch.setattr(react_stores, "workspace_geocoder", lambda session: geocode)
    with TestClient(create_app(), base_url=origin) as client:
        def save(*rows, confirm=True, path=base):
            return client.post(path + "/save-locations", headers=headers, json={"confirm": confirm, "locations": rows})

        def locate(**data):
            return client.post(base + "/locate", headers=headers, json=data)

        assert client.get(base + "?locations=1").status_code == 401
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert "Private location" not in client.get(base).text
        assert client.get(peer + "?locations=1").status_code == 403
        first, second = client.get(base + "?locations=1").json()["missing"]
        assert first["address"] == "Private location"
        assert locate(method="local", zip="43000", state="IN").status_code == 400
        estimate = locate(method="local", zip="43000", state="OH").json()
        assert estimate["quality"] == "Local ZIP estimate"
        assert estimate["latitude"] == pytest.approx(40.3) and estimate["longitude"] == pytest.approx(-82.5)
        assert locate(method="local", city="fixture").json()["quality"] == "Local city estimate"
        public = {"method": "public", "base": {"city": "Public", "state": "OH"}}
        assert locate(**public).status_code == 400
        assert not calls
        match = locate(**public, confirm=True, **first).json()
        assert calls == [{"city": "Public", "state": "OH", "address": "", "zip_code": ""}]
        assert match["quality"] == "Fixture match"
        first.update(estimate, address="", city="Fixture", state="OH")
        second.update(match)
        assert save(first, path=peer).status_code == 403
        assert save(first, confirm=False).status_code == 400
        assert save(first, first).status_code == 400
        assert save(first, second | {"latitude": 91}).status_code == 400
        assert save(first, second | {"version": "stale"}).status_code == 409
        assert len(client.get(base + "?locations=1").json()["missing"]) == 2
        assert save(first, second).json() == {"saved": 2}
        assert save(first).status_code == 409
        assert client.get(base + "?locations=1").json() == {"missing": []}
        draft = client.post(base + "/draft", headers=headers, json={
            "start": "2027-02", "end": "2027-03", "mode": "Monthly store list only", "direction": "North to South",
            "technicians": [{"id": 1}], "default_target": 5,
        }).json()
        assert draft["draft"][0]["distance_from_home"] == round(haversine_miles(40.3, -82.5, 40.1, -82.4), 1)
        _undo_operation(client, headers, "PMT home coordinates saved")
        assert len(client.get(base + "?locations=1").json()["missing"]) == 2
    with api_environment.connect() as conn:
        assert conn.execute(text("select home_address, home_city from fp_member.employees where id=1")).one() == (
            "Private location", None)
        audit = conn.scalar(text("select description from fp_member.audit_log where action_type='PMT home coordinates saved'"))
        assert audit and "Private" not in audit and "Fixture" not in audit


def test_pmt_month_range_and_draft_downloads(api_environment):
    import csv
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.scheduler import haversine_miles

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, assigned_pmt_employee_id,
                                          active, created_at, updated_at)
            VALUES ('202','South',39.1,-82.5,1,true,now(),now()), ('303','West',40,-83,2,true,now(),now())
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning/"
    params = {"start": "2027-01", "end": "2027-02", "default_target": 1,
              "mode": "Monthly schedule with dates", "direction": "North to South",
              "technicians": [{"id": 1}, {"id": 2}], "map_employee": 1,
              "map_start": "2027-01", "map_end": "2027-02"}
    with TestClient(create_app(), base_url=origin) as client:
        def post(action, data):
            return client.post(base + action, headers=headers, json=data)

        def workbook(action, data):
            response = post(action, data)
            assert response.is_success, response.text[:300] if not response.is_success else ""
            book = load_workbook(BytesIO(response.content), read_only=True)
            try:
                fields, *rows = book.active.values
                return [dict(zip(fields, row)) for row in rows]
            finally:
                book.close()

        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        preview = post("draft", params).json()
        monthly = [row for row in preview["months"] if row["employee_id"] == 1]
        assert [row["within"] for row in monthly] == [0, 0]
        assert [row["direction"] for row in monthly] == ["North to South"] * 2
        assert preview["routes"][0]["within"] == 0
        assert preview["routes"][0]["miles"] == round(monthly[1]["bridge"], 1)
        assert monthly[1]["bridge"] == pytest.approx(haversine_miles(40.1, -82.4, 39.1, -82.5))
        first, second = [row for row in preview["draft"] if row["employee_id"] == 1]
        edit = {"employee_id": 1, "store_id": first["store_id"], "schedule_date": "2027-01-28",
                "sequence_number": 1, "status": "Needs Rescheduled", "notes": "Review access", "estimated_drive_time": "45 min"}
        assert post("draft", params | {"edits": [edit | {"status": "Archived"}]}).status_code == 400
        feb = edit | {"planned_month": "2027-02", "schedule_date": "2027-02-28"}
        jan = {"employee_id": 1, "store_id": second["store_id"], "sequence_number": 1,
               "planned_month": "2027-01", "schedule_date": "2027-01-07"}
        assert post("draft", params | {"edits": [feb | {"sequence_number": 2}]}).status_code == 400
        assert post("draft", params | {"edits": [feb | {"planned_month": "2027-03",
                                                         "schedule_date": "2027-03-01"}]}).status_code == 400
        assert post("draft", params | {"edits": [feb | {"sequence_number": 2}, jan]}).status_code == 400
        swap = params | {"edits": [feb, jan], "name": "Swap January and February"}
        assert post("draft", swap | {"source_version": "stale"}).status_code == 409
        swap["source_version"] = preview["draft_version"]
        moved = post("draft", swap).json()
        assert [row["stores"] for row in moved["months"] if row["employee_id"] == 1] == [
            second["store_number"], first["store_number"]]
        assert next(r for r in workbook("draft-full", swap) if r["store_id"] == first["store_id"])["month"] == "February 2027"
        assert first["store_number"] in post("draft-map", swap | {"map_start": "2027-02"}).text
        params["edits"] = [edit]
        assert post("draft-full", params | {"draft_version": preview["draft_version"]}).status_code == 409
        params["draft_version"] = post("draft", params).json()["draft_version"]
        full = workbook("draft-full", params)
        row = next(row for row in full if row["store_id"] == first["store_id"])
        assert row["notes"] == "Review access" and row["status"] == "Needs Rescheduled"
        assert row["estimated_drive_time"] == "45 min" and row["schedule_date"].day == 28
        routes = workbook("draft-routes", params)
        assert len(routes) == 3 and "Store Address" in routes[0] and "Route Order" in routes[0]
        overflow = workbook("draft-unscheduled", {
            key: value for key, value in (params | {"end": "2027-01"}).items() if key != "draft_version"
        })
        assert len(overflow) == 1 and "Priority Score" not in overflow[0]
        html = post("draft-map", params)
        assert html.is_success and "Store 303" not in html.text
        assert html.text.index("Store " + first["store_number"]) < html.text.index("Store " + second["store_number"])
        csv_rows = list(csv.DictReader(post("draft-route-csv", params).content.decode("utf-8-sig").splitlines()))
        assert [(r["monthly_stop"], r["route_order"]) for r in csv_rows] == [("1", "1"), ("1", "2")]
        february = post("draft-map", params | {"map_start": "2027-02"}).text
        assert "Store " + first["store_number"] not in february and "Store " + second["store_number"] in february
        assert post("draft-map", params | {"map_employee": 9999}).status_code == 400
        assert client.post(base.replace("/3/", "/4/") + "draft-full", headers=headers, json=params).status_code == 403
        assert client.post(base.replace("/3/", "/4/") + "draft-map", headers=headers, json=params).status_code == 403
        swap["draft_version"] = moved["draft_version"]
        reviewed = post("publish-review", swap).json()
        assert not reviewed["issues"]
        saved = post("publish-new-cycle", swap | {"confirm": True, "signature": reviewed["signature"]}).json()
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select store_id, schedule_date, sequence_number from fp_member.schedule_items
                where pmt_schedule_run_id=:run and employee_id=1 order by schedule_date
            """), {"run": saved["run_id"]}).all() == [
                (second["store_id"], date(2027, 1, 7), 1), (first["store_id"], date(2027, 2, 28), 1)]


def test_pmt_append_and_replace_with_individual_routes(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_planning import pmt_full_route_miles
    import pandas as pd

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, assigned_pmt_employee_id,
                                          active, created_at, updated_at)
            VALUES ('202','South',39.1,-82.5,1,true,now(),now()), ('303','West',40,-83,2,true,now(),now()),
                   ('404','East',40,-82,2,true,now(),now())
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/pmt-planning/"
    params = {"start": "2027-01", "end": "2027-02", "default_target": 2,
              "mode": "Monthly schedule with daily stops", "direction": "Recommended Route",
              "technicians": [{"id": 1, "direction": "North to South"}, {"id": 2, "direction": "East to West", "target": 5}],
              "publication": "add-missing", "name": "January additions"}
    with TestClient(create_app(), base_url=origin) as client:
        def post(action, data):
            return client.post(base + action, headers=headers, json=data)

        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        assert post("draft", params | {"technicians": [{"id": 1, "direction": "Invalid"}]}).status_code == 400
        draft = post("draft", params).json()
        assert [r["direction"] for r in draft["routes"]] == ["North to South", "East to West"]
        for route in draft["routes"]:
            stops = [r for r in draft["draft"] if r["employee_id"] == route["employee_id"]]
            assert all(row["route_direction"] == route["direction"] for row in stops)
            assert route["within"] == round(pd.DataFrame(stops)["miles_from_previous_stop"].sum(), 1)
            assert route["recommended"] == route["miles"] == round(pmt_full_route_miles(pd.DataFrame(stops)), 1)
        assert [row["store_number"] for row in draft["draft"] if row["employee_id"] == 2] == ["404", "303"]
        review = post("publish-review", params).json()
        assert [row["action"] for row in review["overlaps"]] == ["Keep and skip duplicate"]
        save = params | {"signature": review["signature"], "confirm": True}
        assert post("publish-new-cycle", save).status_code == 400
        assert post("publish-replace-unfinished", save | {"publication": "replace-unfinished"}).status_code == 409
        assert client.post(base.replace("/3/", "/4/") + "publish-add-missing", headers=headers, json=save).status_code == 403
        result = post("publish-add-missing", save)
        assert result.is_success, result.text
        assert (result.json()["created"], result.json()["skipped"]) == (3, 1)
        assert post("publish-add-missing", save).status_code == 409
        duplicate = post("publish-review", params).json()
        assert duplicate["blocked"]
        assert post("publish-add-missing", save | {"signature": duplicate["signature"]}).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select status from fp_member.schedule_items where id=1")) == "Scheduled"
            assert conn.scalar(text("select direction from fp_member.pmt_schedule_runs where id=:id"),
                               {"id": result.json()["run_id"]}) == "Per technician"
            conn.execute(text("update fp_member.schedule_items set status='Completed' where id=1"))
            conn.execute(text("update fp_member.employees set monthly_pmt_store_target=9 where id=2"))
            notes = conn.scalar(text("select notes from fp_member.pmt_schedule_runs where id=:id"),
                                {"id": result.json()["run_id"]})
            import json
            assert json.loads(notes.partition("\nRoute directions: ")[2])["2"] == "East to West"
        dashboard = "/api/workspaces/3/dashboard/pmt?month=2027-01&scope=current"
        goals = {r["employee_id"]: r for r in client.get(dashboard).json()["technicians"]}
        assert goals[1]["published_target"] is None  # two overlapping plans
        assert goals[2]["published_target"] == 5 and goals[2]["profile_target"] == 9
        details = client.get(dashboard + "&stops=scheduled&employee=2").json()["rows"]
        assert len(details) == 2 and all(r["published_target"] == 5 and r["default_monthly_target"] == 2 for r in details)
        assert all("notes" not in r for r in details)
        replace = params | {"technicians": params["technicians"][:1], "name": "Team one replacement",
                            "publication": "replace-unfinished"}
        review = post("publish-review", replace).json()
        assert {row["store_number"]: row["action"] for row in review["overlaps"]} == {
            "101": "Keep and skip duplicate", "202": "Supersede"}
        replace |= {"signature": review["signature"], "confirm": True}
        assert post("publish-replace-unfinished", replace | {"confirm": False}).status_code == 409
        result = post("publish-replace-unfinished", replace)
        assert result.is_success, result.text
        assert (result.json()["created"], result.json()["skipped"]) == (1, 1)
        assert post("publish-replace-unfinished", replace).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.schedule_items where id=1")) == "Completed"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where status='Superseded'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.scalar(text("""
                select count(*) from fp_member.schedule_items i join fp_member.pmt_schedule_runs r on i.pmt_schedule_run_id=r.id
                where employee_id=2 and i.status='Scheduled' and r.status='Published'
            """)) == 2
        run = result.json()["run_id"]
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set status='Completed' where pmt_schedule_run_id=:run"), {"run": run})
        assert client.get("/api/workspaces/3/undo").status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set status='Scheduled' where pmt_schedule_run_id=:run"), {"run": run})
        _undo_operation(client, headers, "Publish PMT cycle")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.schedule_items where id=1")) == "Completed"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where status='Superseded'")) == 0
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 2


def test_publish_new_pmt_cycle_preserves_overlapping_schedule_history(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from src import pmt_schedule_exports

    monkeypatch.setattr(pmt_schedule_exports, "pmt_route_map_png", lambda *args, **kwargs: None)
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude,
                                          assigned_pmt_employee_id, active, created_at, updated_at)
            VALUES ('202', 'Second assigned store', 40.2, -82.5, 1, true, now(), now())
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/workspaces/3/pmt-planning"
    proposal = {"start": "2027-01", "end": "2027-02", "default_target": 2,
                "mode": "Monthly schedule with daily stops", "direction": "North to South",
                "technicians": [{"id": 1}], "name": "Reviewed test cycle"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={
            "identifier": "member", "password": "test-password",
        }).is_success
        draft = client.post(endpoint + "/draft", headers=headers, json=proposal).json()["draft"]
        assert len(draft) == 2
        edits = [{"employee_id": row["employee_id"], "store_id": row["store_id"],
                  "schedule_date": "2027-01-20", "sequence_number": 3 - row["sequence_number"]} for row in draft]
        invalid = edits[:1] + [edits[1] | {"schedule_date": "2027-02-20"}]
        assert client.post(endpoint + "/draft", headers=headers, json=proposal | {"edits": invalid}).status_code == 400
        assert client.post(endpoint + "/draft", headers=headers, json=proposal | {"edits": edits[:1]}).status_code == 400
        proposal["edits"] = edits
        draft_export = client.post(endpoint + "/draft-xlsx", headers=headers, json=proposal)
        assert draft_export.is_success, draft_export.text[:300]
        draft_workbook = load_workbook(BytesIO(draft_export.content), read_only=True)
        assert [row[3] for row in list(draft_workbook["Full Team"].values)[1:]] == [draft[1]["store_number"], draft[0]["store_number"]]
        assert client.post(endpoint + "/draft-pdf", headers=headers, json=proposal).content.startswith(b"%PDF")
        assert client.post(endpoint.replace("/3/", "/4/") + "/draft-xlsx", headers=headers, json=proposal).status_code == 403
        response = client.post(endpoint + "/publish-review", headers=headers, json=proposal)
        assert response.is_success, response.text
        reviewed = response.json()
        assert reviewed["issues"] == []
        assert reviewed["overlaps"][0]["store_number"] == "101"
        assert reviewed["overlaps"][0]["can_archive"] is True
        publish = proposal | {"confirm": True, "signature": reviewed["signature"]}
        assert client.post(endpoint.replace("/3/", "/4/") + "/publish-new-cycle", headers=headers, json=publish).status_code == 403
        assert client.post(endpoint + "/publish-new-cycle", headers=headers, json=publish | {"confirm": False}).status_code == 409
        response = client.post(endpoint + "/publish-new-cycle", headers=headers, json=publish)
        assert response.is_success, response.text
        published = response.json()
        assert (published["created"], published["archived"]) == (2, 1)
        assert client.post(endpoint + "/publish-new-cycle", headers=headers, json=publish).status_code == 409
        reports = "/api/workspaces/3/published-schedules/"
        snapshots = [run for run in client.get(reports.rstrip("/")).json() if run["status"] == "Snapshot"]
        assert len(snapshots) == 1
        historical = reports + str(snapshots[0]["id"])
        params = {"variant": "route-report", "employee": 1, "format": "xlsx"}
        workbook_response = client.get(historical, params=params)
        assert workbook_response.is_success, workbook_response.text[:300]
        workbook = load_workbook(BytesIO(workbook_response.content), read_only=True)
        assert list(workbook["Full Team"].values)[1][3] == "101"
        assert dict(list(workbook["Schedule Details"].values)[1:])["Run ID"] == snapshots[0]["id"]
        assert client.get(historical, params=params | {"format": "pdf"}).content.startswith(b"%PDF")
        assert client.get(historical, params=params | {"employee": 999}).status_code == 400
        assert client.get(historical.replace("/3/", "/4/"), params=params).status_code == 403
        with api_environment.connect() as conn:
            assert conn.execute(text("select status from fp_member.schedule_items where id=1")).scalar_one() == "Archived"
            assert conn.execute(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")).scalar_one() == 1
            assert conn.execute(text("select run_name from fp_member.pmt_schedule_runs where id=:id"),
                                {"id": published["run_id"]}).scalar_one() == proposal["name"]
            rows = conn.execute(text("""
                select store_id, schedule_date, sequence_number from fp_member.schedule_items
                where pmt_schedule_run_id=:id order by sequence_number
            """), {"id": published["run_id"]}).all()
            assert rows == [(draft[index]["store_id"], date(2027, 1, 20), sequence)
                            for index, sequence in [(1, 1), (0, 2)]]
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.stores set assigned_pmt_employee_id=2 where store_number='101'"))
        reconciliation = "/api/workspaces/3/pmt-reconciliation"
        selection = {"date": "2027-01-17", "run": published["run_id"]}
        scanned = client.get(reconciliation, params=selection)
        assert scanned.is_success, scanned.text[:500]
        changed, = scanned.json()["conflicts"]
        assert changed["color"] == "Blue"
        assert "scheduled_home_latitude" not in changed
        assert "assignment_source" not in scanned.json()["diagnostics"]
        assert len(scanned.json()["legend"]) == 6
        assert scanned.json()["assigned_not_scheduled"][0]["color"] == "Yellow"
        assert client.get(reconciliation, params={"preset": "invalid"}).status_code == 400
        for key, expected in scanned.json()["presets"].items():
            scope = selection | {"preset": key, "all-dates": "true"}
            assert client.get(reconciliation, params=scope).json()["diagnostics"]["effective_date"] == expected
        assert (changed["store_number"], changed["scheduled_technician"], changed["assigned_technician"]) == (
            "101", "Field Technician", "Second PMT",
        )
        assert [row["store_number"] for row in scanned.json()["assigned_not_scheduled"]] == ["101"]
        assert client.get(reconciliation.replace("/3/", "/4/"), params=selection).status_code == 403
        assert client.get(reconciliation, params=selection | {"run": "2"}).status_code == 404
        report = client.post(reconciliation, params=selection, headers=headers, json={"reason": "=2+2"})
        assert report.is_success, report.text[:400]
        workbook = load_workbook(BytesIO(report.content))
        assert workbook["Summary"]["B3"].value == "=2+2"
        assert workbook["Summary"]["B3"].data_type == "s"
        assert workbook["Schedule Conflicts"]["A2"].value == "Blue"
        assert client.post(reconciliation, params=selection, json={"reason": "Example"}).status_code == 403
        request_data = {"stops": [changed["schedule_item_id"]], "target": 2}
        assert client.post(reconciliation + "/compare", params=selection, headers=headers,
                           json=request_data | {"target": 51}).status_code == 400
        compare = client.post(reconciliation + "/compare", params=selection, headers=headers, json=request_data)
        assert compare.is_success, compare.text
        comparison, = [row for row in compare.json()["compare"] if row["store_number"] == "101"]
        assert (comparison["old_technician"], comparison["new_technician"]) == ("Field Technician", "Second PMT")
        assert client.post(reconciliation + "/compare", params=selection, headers=headers,
                           json=request_data | {"stops": [99999]}).status_code == 409
        exported = client.post(reconciliation + "/compare", params=selection, headers=headers,
                               json=request_data | {"export": True, "signature": compare.json()["signature"]})
        assert exported.is_success, exported.text[:400]
        comparison_book = load_workbook(BytesIO(exported.content), read_only=True)
        assert comparison_book.sheetnames == [
            "Compare Old vs New", "Old Schedule", "New Schedule Preview", "Protected Techs",
        ]
        sheet = iter(comparison_book["Compare Old vs New"].values)
        columns = next(sheet)
        assert any(row[columns.index("store_number")] == "101" and row[columns.index("new_technician")] == "Second PMT"
                   for row in sheet)
        stale = request_data | {"apply": True, "signature": "0" * 64, "reason": "Fixture transfer"}
        assert client.post(reconciliation + "/compare", params=selection, headers=headers, json=stale).status_code == 409
        transfer = stale | {"signature": compare.json()["signature"]}
        applied = client.post(reconciliation + "/compare", params=selection, headers=headers, json=transfer)
        assert applied.is_success, applied.text
        assert applied.json()["transferred"] == 1
        assert applied.json()["snapshots_created"] == 1
        with api_environment.connect() as conn:
            employee_id = conn.execute(text("select employee_id from fp_member.schedule_items where id=:id"),
                                       {"id": changed["schedule_item_id"]}).scalar_one()
            assert employee_id == 2
        assert client.post(reconciliation + "/compare", params=selection, headers=headers, json=transfer).status_code == 409
        recon_history = reconciliation + f"/{published['run_id']}/history"
        snapshot_options = client.get(reconciliation, params=selection).json()["snapshots"]
        transfer_snapshot = next(row for row in snapshot_options if "before reconciliation" in row["run_name"])
        assert len(snapshot_options) == 1
        assert client.get(recon_history, params={"snapshot": snapshots[0]["id"]}).status_code == 409
        summary = client.get(recon_history, params={"format": "preview", "snapshot": transfer_snapshot["id"]}).json()
        assert summary["snapshot"] and summary["new"] == summary["old"] == 2
        assert summary["changed"] == len(summary["rows"]) >= 1
        assert any(row["store_number"] == "101" and row["New Technician"] == "Second PMT" for row in summary["rows"])
        assert not client.get(recon_history, params={"format": "preview"}).json()["snapshot"]
        fresh_scan = client.get(reconciliation, params={"all-dates": "true"}).json()
        assert transfer_snapshot["id"] not in {row["pmt_schedule_run_id"] for row in fresh_scan["conflicts"]}
        assert not fresh_scan["conflicts"]
        assert fresh_scan["diagnostics"]["schedule_items_loaded"] == 2
        package = client.get(recon_history, params={"snapshot": transfer_snapshot["id"]})
        assert package.is_success, package.text[:400]
        package_book = load_workbook(BytesIO(package.content), read_only=True)
        assert {"New Schedule Changes", "Old Schedule Snapshot"}.issubset(package_book.sheetnames)
        headings, *saved_changes = package_book["New Normal Schedule"].values
        assert len(saved_changes) == summary["new"]
        assert len(list(package_book["New Schedule Changes"].values)) - 1 == summary["changed"]
        assert len(list(package_book["Old Schedule Snapshot"].values)) - 1 == summary["old"]
        assert sum(row[headings.index("Change Type")] != "Unchanged" for row in saved_changes) == summary["changed"]
        assert client.get(recon_history, params={"snapshot": published["run_id"]}).status_code == 404
        assert client.get(recon_history.replace("/3/", "/4/")).status_code == 403
        updated = client.get(recon_history, params={"format": "updated"})
        assert updated.is_success
        content = list(load_workbook(BytesIO(updated.content), read_only=True)["Report"].values)
        assert content[0] == ("schedule_date", "sequence_number", "technician", "assigned_technician",
                              "store_number", "address", "city", "state", "zip", "status", "cycle_label",
                              "schedule_source", "notes")
        assert any(row[2:5] == ("Second PMT", "Second PMT", "101") for row in content[1:])
        assert client.get(recon_history.replace("/3/", "/4/"), params={"format": "updated"}).status_code == 403
    for role in ("admin", "manager"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers, json={
                "identifier": role, "password": "test-password",
            }).is_success
            diagnostics = client.get(reconciliation, params=selection).json()["diagnostics"]
            assert ("assignment_source" in diagnostics) == (role == "admin")
            assert diagnostics["assignments_loaded"] == 2


def seed_map_audit(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.audit_log(action_type,table_name,description,created_at)
            select 'Boundary updated','map_areas','Boundary ' || n,now() from generate_series(1,101) n;
            insert into fp_member.audit_log(action_type,table_name,description,created_at) values
              ('Bulk area assignment','stores','Review old transfer',now()),
              ('Team anchor updated','teams','Review east anchor',now()),
              ('Assignments cleared','stores','Review cleared',now()),
              ('pmt technician deactivated','employees','Review inactive',now()),
              ('Bulk area assignment','settings','Review private settings',now());
        """)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.usefixtures("isolated_weather_cache")
def test_react_navigation_browser(api_environment, monkeypatch):
    seed_weather_provider(api_environment, monkeypatch)
    run_browser_workflow(monkeypatch, "react_navigation.cjs", timeout=480)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_map_audit_browser(api_environment, monkeypatch):
    seed_map_audit(api_environment)
    run_browser_workflow(monkeypatch, "map_audit.cjs")


def test_assignment_history_reports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map/history"
    filters = {"report": "consolidated", "start": "2029-01-01", "end": "2029-01-31"}
    seed_map_audit(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.pmt_assignment_changes (store_id,store_number,city,state,previous_technician,
                new_technician,changed_at,changed_by,change_source,change_action,batch_id)
            select 1,'101','Sample','OH','Previous','New',timestamp '2029-01-01' + i * interval '1 hour',
                   '=2+2','Assignment Import','Reassigned','sample' from generate_series(0,100) i;
            insert into fp_member.pmt_assignment_changes (store_id,store_number,previous_technician,
                new_technician,changed_at,changed_by,change_source,change_action)
            values (1,'101','New','Final','2029-01-31 23:59:59','Fixture','PMT Map','Removed'),
                   (1,'101','Final','Outside','2029-02-01','Fixture','PMT Map','Assigned');
        """)
    for role in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers={"Origin": origin},
                               json={"identifier": role, "password": "test-password"}).is_success
            history = client.get(path).json()
            assert "Previous" in history["technicians"] and "PMT Map" in history["sources"]
            audit = {"report":"audit"}
            assert client.get(path, params=audit | {"page":0}).status_code == 400
            assert client.get(path, params=audit | {"q":"REVIEW"}).json()["total"] == 4
            last_events = client.get(path, params=audit | {"page":5}).json()
            assert last_events["total"] == 105
            assert last_events["rows"][-1]["description"] == "Boundary 1"
            assert not client.get(path, params={"options":1}).json()["events"]
            if role == "member":
                assert client.get(path.replace("/3/", "/4/"), params=audit).status_code == 403
                assert client.get(path.replace("/3/", "/4/"), params=filters | {"export": "xlsx"}).status_code == 403
            assert client.get(path, params=filters | {"start": "2029-02-01"}).status_code == 400
            assert client.get(path, params=filters | {"page": "-1"}).status_code == 400
            summary = client.get(path, params=filters).json()
            assert (summary["events"], summary["stores"], summary["total"]) == (102, 1, 1)
            row, = summary["rows"]
            assert (row["Original PMT Technician"], row["Final PMT Technician"]) == ("Previous", "Final")
            assert row["Number of Assignment Changes"] == 102
            details = filters | {"report": "detailed", "technician": "Previous", "source": "Assignment Import", "store": "01"}
            last = client.get(path, params=details | {"page": "5"}).json()
            assert last["total"] == 101 and len(last["rows"]) == 1
            assert client.get(path, params=details | {"store": "999"}).json()["total"] == 0
            for params, expected in ((filters, 1), (details, 101)):
                response = client.get(path, params=params | {"export": "xlsx"})
                assert response.is_success
                book = load_workbook(BytesIO(response.content), read_only=True)
                headers, *rows = book["Report"].values
                assert len(rows) == expected and rows[0][0] == "101"
                if expected == 1:
                    assert rows[0][3:5] == ("Previous", "Final") and rows[0][7] == 102
                else:
                    assert rows[0][headers.index("Changed By")] == "'=2+2"
                    assert rows[0][headers.index("Batch ID")] == "sample"
                book.close()


@pytest.mark.parametrize("layer,action", [("pmt","transfer"), ("calibration","transfer"), ("calibration","clear"), ("pmt","keep")])
def test_map_technician_replacement(api_environment, layer, action):
    from base64 import b64decode
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            insert into fp_member.employees(full_name,role,active,created_at,updated_at)
            values ('East','Calibration',true,now(),now()), ('West','Calibration',true,now(),now());
            update fp_member.stores set assigned_calibration_employee_id=3;
        """)
    source = 1 if layer == "pmt" else 3
    target = source + 1 if action == "transfer" else None
    payload = dict(source=source, target=target, action=action, layer=layer)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success

        def send(workspace=3, **fields):
            return client.post(f"/api/workspaces/{workspace}/map/replacement", json=payload | fields)

        assert send(4).status_code == 403
        assert send(action="transfer", target=4 if layer=="pmt" else 2).status_code == 400
        preview = send().json()
        sheet = load_workbook(BytesIO(b64decode(preview["workbook"]))).active
        assert sheet["C2"].value == "101" and sheet["H2"].value == preview["rows"][0]["proposed_technician"]
        assert send(apply=True, signature=preview["signature"]).status_code == 400
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set updated_at=now()")
        assert send(apply=True, confirm=True, signature=preview["signature"]).status_code == 409
        fresh = send().json()
        assert send(apply=True, confirm=True, signature=fresh["signature"]).is_success
        assert send(apply=True, confirm=True, signature=fresh["signature"]).status_code == 400
        with api_environment.connect() as c:
            assert not c.scalar(text("select active from fp_member.employees where id=:id"), {"id":source})
            assert c.exec_driver_sql("select assigned_pmt_employee_id,assigned_calibration_employee_id,assigned_brand_team_id from fp_member.stores").one() == (
                2 if layer=="pmt" and action=="transfer" else 1, target if layer=="calibration" else 3, 1)
            assert c.exec_driver_sql("select employee_id,status from fp_member.schedule_items").one() == (1,"Scheduled")
            assert c.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == int(layer=="pmt" and action=="transfer")


@pytest.mark.parametrize("layer,target", [("pmt", 2), ("calibration", 4)])
def test_manual_boundary_refresh(api_environment, layer, target):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/map"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            insert into fp_member.employees(full_name,role,active,created_at,updated_at)
              values ('East','Calibration',true,now(),now()), ('West','Calibration',true,now(),now());
            update fp_member.stores set assigned_calibration_employee_id=3, latitude=40, longitude=-82;
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success

        def payload(owner):
            store = client.get(base).json()["stores"][0]
            return dict(layer=layer, refresh=True, target=owner, stores=[dict(id=store["id"], version=store["updated_at"])])

        plan = payload(target)
        assert client.post(base.replace("/3/", "/4/") + "/preview", json=plan).status_code == 403
        assert client.post(base + "/preview", json=plan | {"layer":"bet"}).status_code == 400
        review = client.post(base + "/preview", json=plan).json()
        assert review["areas"][0]["id"] == target and review["areas"][0]["stores"] == 1
        assert client.post(base + "/assign", json=plan | {"confirm":True}).status_code == 409
        plan.update(signature=review["signature"], confirm=True)
        with api_environment.begin() as c:
            c.execute(text("update fp_member.employees set updated_at=now() where id=:id"), {"id":target})
        assert client.post(base + "/assign", json=plan).status_code == 409
        plan["signature"] = client.post(base + "/preview", json=plan).json()["signature"]
        assert client.post(base + "/assign", json=plan).json()["areas"] == 1
        with api_environment.connect() as c:
            assert c.exec_driver_sql("select assigned_pmt_employee_id, assigned_calibration_employee_id, assigned_brand_team_id from fp_member.stores").one() == (
                (2,3,1) if layer == "pmt" else (1,4,1))
            assert c.scalar(text("select count(*) from fp_member.map_areas where employee_id=:id"), {"id":target}) == 1
        clear = payload(None)
        result = client.post(base + "/preview", json=clear).json()
        assert result["areas"] == []
        assert client.post(base + "/assign", json=clear | {"signature":result["signature"], "confirm":True}).is_success
        for _ in range(2):
            undo = "/api/workspaces/3/undo"
            check = client.get(undo).json()
            result = client.post(undo, json={"version":check["version"], "confirmation":"UNDO"})
            assert result.is_success, result.text
        with api_environment.connect() as c:
            assert c.exec_driver_sql("select assigned_pmt_employee_id, assigned_calibration_employee_id, assigned_brand_team_id from fp_member.stores").one() == (1,3,1)
            assert c.scalar(text("select count(*) from fp_member.map_areas where employee_id=:id"), {"id":target}) == 0


def test_map_bulk_query_count(api_environment):
    from sqlalchemy import event
    from src.react_workflows import workspace_session
    from src.react_territories import assignment_changes

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.employees(full_name,role,active,created_at,updated_at)
            select 'Previous '||i,'PMT',true,now(),now() from generate_series(1,13) i;
            insert into fp_member.stores(store_number,assigned_pmt_employee_id,assigned_pmt_team_id,active,created_at,updated_at)
            select (90000+i)::text,e.id,1,true,now(),now() from generate_series(1,520) i
            join fp_member.employees e on e.full_name='Previous '||(1+mod(i,13))
        """)
    statements = []

    def record(conn, cursor, statement, *args):
        statements.append(statement.split()[0])

    with workspace_session(api_environment, "fp_member") as session:
        payload = {"layer": "pmt", "target": 2, "confirm": True, "stores": [
            {"id": row.id, "version": row.updated_at.isoformat()} for row in
            session.execute(text("select id, updated_at from stores where store_number like '90%'"))]}
        for save in (False, True):
            statements.clear()
            event.listen(api_environment, "before_cursor_execute", record)
            try:
                changes = assignment_changes(session, payload, "member", save=save)
                session.flush()
            finally:
                event.remove(api_environment, "before_cursor_execute", record)
            assert len(changes) == 520
            assert all(row["from"] == f"Previous {1+(int(row['store'])-90000)%13}"
                       and row["to"] == "Second PMT" for row in changes)
            print("Bulk assignment", save, len(statements), "statements")
            assert len(statements) <= (30 if save else 5)
        assert session.scalar(text("""select count(*) from pmt_assignment_changes
            where previous_technician like 'Previous %' and new_technician='Second PMT'""")) == 520


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_all_store_map_browser(api_environment, monkeypatch):
    from src.react_api import create_app
    from starlette.testclient import TestClient
    from openpyxl import load_workbook
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""set local search_path to fp_member;
            insert into stores(store_number,service_type,address,assigned_brand_team_id,active,created_at,updated_at)
            select (90000+i)::text,'Standard','Gap '||i,1,true,now(),now() from generate_series(1,27)i;
            insert into stores(store_number,service_type,latitude,longitude,active,created_at,updated_at)
            values('33333','COCM',39.8,-83,true,now(),now()),('88888','Standard',null,null,false,now(),now())""")
    path = "/api/workspaces/3/map"
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        assert client.get(path.replace("/3/","/4/")+"?overview=missing").status_code == 403
        assert client.get(path+"?overview=invalid").status_code == 400
        assert client.get(path+"?overview=missing&q=%25").json()["total"] == 0
        data = client.get(path+"?overview=missing&page=2").json()
        assert {key:value for key,value in data.items() if key!='rows'} == dict(
            active=29,serviced=28,missing=27,pmt=1,bet=28,calibration=0,total=27)
        assert [row["store_number"] for row in data["rows"]] == ['90026','90027']
        book = load_workbook(BytesIO(client.get(path+"/export?layer=all&scope=all").content))
        assert book.active.max_row == 30
    run_browser_workflow(monkeypatch, "all_store_map.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("""select assigned_pmt_employee_id,assigned_brand_team_id,assigned_calibration_employee_id
            from fp_member.stores where store_number in ('90025','90026','90027')""")).all() == [(2,1,None)]*3


def test_map_store_layer_editor(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            insert into fp_member.employees(full_name,role,active,created_at,updated_at)
              values ('East','Calibration',true,now(),now());
            update fp_member.stores set latitude=40,longitude=-82;
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success

        def payload(**targets):
            row = client.get(path).json()["stores"][0]
            return dict(stores=[{"id":row["id"], "version":row["updated_at"]}], targets=targets, refresh=True)

        def assignment():
            with api_environment.connect() as c:
                return tuple(c.exec_driver_sql("select assigned_pmt_employee_id, assigned_calibration_employee_id, assigned_brand_team_id from fp_member.stores").one())

        request = payload(pmt=2, calibration=3)
        assert client.post(path.replace("/3/", "/4/") + "/preview", json=request).status_code == 403
        assert client.post(path + "/preview", json=payload(pmt=2, calibration=1)).status_code == 400
        response = client.post(path + "/preview", json=request)
        assert response.is_success, response.text
        preview = response.json()
        assert len(preview["changes"]) == len(preview["areas"]) == 2
        assert client.post(path + "/assign", json=request).status_code == 400
        request.update(confirm=True, signature=preview["signature"])
        assert client.post(path + "/assign", json=request | {"targets":{"pmt":2,"bet":None}}).status_code == 409
        assert assignment() == (1,None,1)
        saved = client.post(path + "/assign", json=request)
        assert saved.is_success, saved.text
        assert assignment() == (2,3,1)
        assert client.post(path + "/assign", json=request).status_code == 409
        undo = "/api/workspaces/3/undo"
        check = client.get(undo).json()
        assert client.post(undo, json={"version":check["version"], "confirmation":"UNDO"}).is_success
        assert assignment() == (1,None,1)
        change = payload(bet=None, calibration=3, pmt=None)
        response = client.post(path + "/preview", json=change).json()
        change.update(confirm=True, signature=response["signature"])
        assert client.post(path + "/assign", json=change).is_success
        assert assignment() == (None,3,None)
        version = client.get(undo).json()["version"]
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.employees set active=false where id=1")
        refused = client.post(undo, json={"version":version, "confirmation":"UNDO"})
        assert refused.status_code == 409 and "eligibility" in refused.text
        assert assignment() == (None,3,None)


def test_large_territory_batch(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/map"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            update fp_member.employees set home_latitude=40.1, home_longitude=-82.4 where id=2;
            insert into fp_member.stores (store_number,latitude,longitude,active,assigned_brand_team_id,created_at,updated_at)
            select (80000+i)::text,40.1+i*0.001,-82.4,true,1,now(),now() from generate_series(1,125) i;
        """)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier":"member","password":"test-password"}).is_success
        plan = {"layer":"pmt", "targets":[2], "sources":[], "source_mode":"Unassigned stores only",
                "count":125, "distance":None, "initial":True}
        preview = client.post(base + "/rebalance", headers=headers, json=plan).json()
        selected = [row["store_id"] for row in preview["rows"]]
        assert len(selected) == 125
        plan.update(selected=selected, signature=preview["signature"], apply=True, confirm=True)
        response = client.post(base + "/rebalance", headers=headers, json=plan)
        assert len(response.json()["changes"]) == 125
        assert client.post(base + "/rebalance", headers=headers, json=plan).status_code == 409

        def batch():
            rows = client.get(base).json()["stores"]
            return {"layer":"pmt", "target":1, "confirm":True, "stores":[
                {"id":r["id"], "version":r["updated_at"]} for r in rows if r["id"] in selected]}

        payload = batch()
        assert len(client.post(base + "/preview", headers=headers, json=payload).json()) == 125
        with api_environment.begin() as c:
            prior_timestamp = c.scalar(text("select updated_at from fp_member.stores where id=126"))
            c.exec_driver_sql("update fp_member.stores set updated_at=now() where id=126")
        assert client.post(base + "/assign", headers=headers, json=payload).status_code == 409
        undo = "/api/workspaces/3/undo"
        assert client.get(undo).status_code == 409
        with api_environment.begin() as c:
            c.execute(text("update fp_member.stores set updated_at=:ts where id=126"), {"ts":prior_timestamp})
            assert c.scalar(text("select count(*) from fp_member.stores where assigned_pmt_employee_id=2")) == 125
        assert len(client.post(base + "/assign", headers=headers, json=batch()).json()) == 125
        with api_environment.connect() as c:
            assert c.scalar(text("select count(*) from fp_member.stores where assigned_pmt_employee_id=1 and assigned_brand_team_id=1")) == 126
            assert c.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == 250
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set city='Later edit' where id=1")
        for expected in (125, 0):
            review = client.get(undo).json()
            assert review["targeted"] and review["territory"]
            response = client.post(undo, headers=headers, json={"version": review["version"], "confirmation": "UNDO"})
            assert response.is_success, response.text
            with api_environment.connect() as c:
                assert c.scalar(text("select count(*) from fp_member.stores where assigned_pmt_employee_id=2")) == expected
                assert c.scalar(text("select count(*) from fp_member.stores where assigned_brand_team_id=1")) == 126
                assert c.scalar(text("select count(*) from fp_member.pmt_assignment_changes")) == expected
                assert c.scalar(text("select city from fp_member.stores where id=1")) == 'Later edit'
                assert c.scalar(text("select count(*) from fp_member.audit_log where action_type='Reversed PMT assignment'")) == 250 - expected
                assert c.scalar(text("select count(*) from fp_member.schedule_items")) == 1


def test_territory_rebalance_preserves_existing_assignment_layers(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/workspaces/3/map/rebalance"
    with api_environment.begin() as conn:
        conn.execute(text("""
            UPDATE fp_member.employees SET home_latitude=40.1, home_longitude=-82.4 WHERE id=1;
            UPDATE fp_member.employees SET home_latitude=40.2, home_longitude=-82.6 WHERE id=2;
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, active, created_at, updated_at)
            VALUES ('202','Unassigned near second PMT',40.2,-82.6,true,now(),now());
        """))
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        proposal = {"layer": "pmt", "targets": [2], "sources": [1], "source_mode": "Pull from selected technicians",
                    "count": 1, "distance": 50, "initial": True}
        multi = proposal | {"targets": [1, 2], "sources": [], "source_mode": "Unassigned stores only"}
        roster = endpoint.replace("/rebalance", "?roster=pmt&staffing=1")
        assert client.get(roster.replace("/3/", "/4/")).status_code == 403
        staffing = client.get(roster).json()
        assert staffing["average"] == 0
        assert [row["technician"] for row in staffing["staff"] if row["assigned_stores"] == 0] == ["Second PMT"]
        spread = client.post(endpoint, headers=headers, json=multi | {"targets": [2], "spread": True})
        assert [(row["store_number"], row["proposed_employee_id"]) for row in spread.json()["rows"]] == [("202", 2)]
        response = client.post(endpoint, headers=headers, json=multi)
        assert response.is_success, response.text
        assert [(row["store_number"], row["proposed_employee_id"]) for row in response.json()["rows"]] == [("202", 2)]
        reviewed = client.post(endpoint, headers=headers, json=proposal)
        assert reviewed.is_success, reviewed.text
        change, = reviewed.json()["rows"]
        assert (change["store_number"], change["current_technician"], change["proposed_technician"]) == (
            "101", "Field Technician", "Second PMT",
        )
        apply = proposal | {"apply": True, "confirm": True, "selected": [change["store_id"]],
                            "signature": reviewed.json()["signature"]}
        assert client.post(endpoint.replace("/3/", "/4/"), headers=headers, json=apply).status_code == 403
        assert client.post(endpoint, headers=headers, json=apply | {"confirm": False}).status_code == 400
        actual = client.post(endpoint, headers=headers, json=apply)
        assert actual.is_success, actual.text
        assert actual.json()["changes"][0]["to"] == "Second PMT"
        with api_environment.connect() as conn:
            assignment = conn.execute(text("""
                select assigned_pmt_employee_id, assigned_brand_team_id, assigned_calibration_employee_id
                from fp_member.stores where store_number='101'
            """)).one()
            assert assignment == (2, 1, None)
            assert conn.execute(text("select count(*) from fp_member.pmt_assignment_changes")).scalar_one() == 1
        assert client.post(endpoint, headers=headers, json=apply).status_code == 409


def test_technician_area_refresh(api_environment, monkeypatch):
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import territory_rebalance

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.stores SET latitude=40, longitude=-82;
            INSERT INTO fp_member.employees (full_name, role, active, created_at, updated_at)
            VALUES ('Calibration A', 'Calibration', true, now(), now());
            INSERT INTO fp_member.stores (store_number, latitude, longitude, assigned_pmt_employee_id,
                assigned_calibration_employee_id, active, created_at, updated_at)
            VALUES ('202', 41, -82, 1, 3, true, now(), now()), ('303', 41, -83, 1, 3, true, now(), now()),
                   ('404', null, null, 2, null, true, now(), now()), ('505', 42, -84, 2, 3, false, now(), now());
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/map/refresh"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.post(endpoint, json={"layer": "bet"}).status_code == 400
        assert client.post(endpoint.replace("/3/", "/4/"), json={"layer": "pmt"}).status_code == 403
        review = client.post(endpoint, json={"layer": "pmt"}).json()
        first, second = review["rows"]
        assert (first["stores"], first["mapped"], second["stores"], second["mapped"]) == (3, 3, 1, 0)
        assert first["geometry"]["coordinates"] == [[[-82, 40], [-82, 41], [-83, 41], [-82, 40]]]
        assert second["geometry"] is None
        save = dict(layer="pmt", apply=True, signature=review["signature"])
        assert client.post(endpoint, json=save).status_code == 400
        save["confirm"] = True
        with api_environment.begin() as conn:
            assert conn.exec_driver_sql("select count(*) from fp_member.map_areas").scalar_one() == 0
            conn.exec_driver_sql("update fp_member.stores set latitude=39 where id=1")
        assert client.post(endpoint, json=save).status_code == 409
        save["signature"] = client.post(endpoint, json={"layer": "pmt"}).json()["signature"]
        with monkeypatch.context() as patch:
            original = territory_rebalance.save_technician_area

            def fail_after_write(*args):
                original(*args)
                raise ValueError("Test interrupted area save")

            patch.setattr(territory_rebalance, "save_technician_area", fail_after_write)
            assert client.post(endpoint, json=save).status_code == 400
        with api_environment.connect() as conn:
            assert conn.exec_driver_sql("select count(*) from fp_member.teams").scalar_one() == 1
            assert conn.exec_driver_sql("select count(*) from fp_member.undo_snapshots").scalar_one() == 0
        assert client.post(endpoint, json=save).json() == {"updated": 2}
        assert client.post(endpoint, json=save).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.map_areas set color='#123456' where employee_id=1")
        for layer in ("pmt", "calibration"):
            review = client.post(endpoint, json={"layer": layer}).json()
            if layer == "pmt":
                assert review["rows"][0]["color"] == "#123456"
                assert review["rows"][1]["boundary"] == "Keep current"
            else:
                assert review["rows"][0]["geometry"]["coordinates"][0][0] == [-83.05, 40.95]
            assert client.post(endpoint, json=save | {"layer": layer, "signature": review["signature"]}).is_success
            # Repeating an identical PMT refresh preserves the earlier undo point.
            with api_environment.connect() as conn:
                assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == (1 if layer == "pmt" else 2)
        with api_environment.connect() as conn:
            rows = conn.exec_driver_sql("select employee_id, assigned_store_ids from fp_member.map_areas order by employee_id")
            assert [(owner, json.loads(ids)) for owner, ids in rows] == [(1, [1, 2, 3]), (2, [4]), (3, [2, 3])]
            assert conn.exec_driver_sql("""
               select assigned_pmt_employee_id, assigned_brand_team_id, assigned_calibration_employee_id
               from fp_member.stores order by id
            """).all() == [(1, 1, None), (1, None, 3), (1, None, 3), (2, None, None), (2, None, 3)]
            assert conn.exec_driver_sql("select count(*) from fp_member.pmt_assignment_changes").scalar_one() == 0


def test_assignment_bases_and_unassigned_preview(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.employees SET home_address='Fixture home',home_latitude=40,home_longitude=-82;
            UPDATE fp_member.employees SET active=false WHERE id=2;
            INSERT INTO fp_member.stores (store_number, active, created_at, updated_at)
            SELECT (n + 300)::text, true, now(), now() FROM generate_series(1,26) n;
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/map"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(endpoint + "?bases=pmt").status_code == 401
        assert client.get(endpoint + "?summary=pmt").status_code == 401
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            assert "Fixture home" not in client.get(endpoint).text
            base, = client.get(endpoint + "?bases=pmt").json()
            assert base["name"] == "Field Technician" and base["address"] == "Fixture home"
            assert client.get(endpoint + "?bases=calibration").json() == []
            assert client.get(endpoint + "?bases=unknown").status_code == 400
            for layer, total in [("pmt", 26), ("calibration", 27), ("bet", 26)]:
                summary = client.get(endpoint + "?summary=" + layer).json()
                assert summary["unassigned"] == total and summary["missing"] == 26
                if layer == "pmt":
                    assert summary["largest"] == ["Field Technician", 1]
                missing = client.get(endpoint + "?summary=" + layer + "&page=2").json()
                assert [r["store_number"] for r in missing] == ["326"]
                coverage = client.get(endpoint + "/export?scope=coverage&layer=" + layer)
                header, *values = load_workbook(BytesIO(coverage.content), read_only=True).active.values
                assert [dict(zip(header, row)) for row in values] == summary["coverage"]
                report = endpoint + "/export?scope=unassigned&layer=" + layer
                assert client.get(report + "&preview=0").status_code == 400
                first = client.get(report + "&preview=1").json()
                last = client.get(report + "&preview=2").json()
                assert first["total"] == total and len(first["rows"]) == 25
                assert len(last["rows"]) == total - 25
                assert last["rows"][-1]["Latitude"] is None
                rows = list(load_workbook(BytesIO(client.get(report).content))["Report"].values)
                assert list(rows[0]) == first["columns"]
                assert [row[0] for row in rows[1:]] == [
                    item["Store Number"] for item in first["rows"] + last["rows"]
                ]
            if user == "member":
                assert client.get(endpoint.replace("/3/", "/4/") + "?bases=pmt").status_code == 403
                assert client.get(report.replace("/3/", "/4/") + "&preview=1").status_code == 403


def test_edited_rebalance_and_filtered_exports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.maps import haversine_miles

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE fp_member.employees SET home_latitude=40+id*0.1, home_longitude=-82.4;
            INSERT INTO fp_member.employees (full_name, role, active, home_latitude, home_longitude, created_at, updated_at)
            VALUES ('Calibration A', 'Calibration', true, 40, -82.4, now(), now()),
                   ('Calibration B', 'Calibration', true, 41, -82.4, now(), now());
            INSERT INTO fp_member.stores (store_number, address, latitude, longitude, active, created_at, updated_at)
            VALUES ('202','=1+1',40.2,-82.4,true,now(),now()), ('303','Other',40.35,-82.4,true,now(),now());
        """)
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/map/rebalance"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        def request(**fields):
            return client.post(endpoint, json=proposal | fields)

        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        proposal = {"layer": "pmt", "targets": [2], "sources": [], "source_mode": "Unassigned stores only",
                    "count": 1, "distance": 1, "initial": True}
        original = request().json()
        assert [row["store_number"] for row in original["rows"]] == ["202"]
        for changes in [[(1, 1)], [(999, 1)], [(2, 3)], [(2, 1), (2, 2)], [(2, True)]]:
            assert request(overrides=[dict(id=i, target=t) for i, t in changes]).status_code == 400
        proposal["overrides"] = [dict(id=2, target=1), dict(id=1, target=2)]
        result = request()
        assert result.is_success, result.text
        reviewed = result.json()
        assert reviewed["counts"] == {"1": 1, "2": 0}
        added, moved = reviewed["rows"]
        assert (added["proposed_employee_id"], moved["proposed_employee_id"]) == (1, 2)
        assert moved["distance_from_target_home"] == round(haversine_miles(40.1, -82.4, 40.2, -82.4), 1)
        assert moved["review_flag"] == "Manual move exceeds distance limit"
        assert moved["distance_from_current_home"] == 0
        proposal.update(signature=reviewed["signature"], selected=[2])
        assert request(export="selected", signature=original["signature"]).status_code == 409
        assert request(export="all", apply=True, confirm=True).status_code == 400
        assert request(export="all", selected=[3]).status_code == 400
        assert request(export="selected", selected=[]).status_code == 400
        assert client.post(endpoint.replace("/3/", "/4/"), json=proposal | {"export": "all"}).status_code == 403
        for mode, expected in [("all", [True, False]), ("selected", [True])]:
            response = request(export=mode)
            assert response.is_success
            sheet = load_workbook(BytesIO(response.content))["Report"]
            assert [row[0] for row in list(sheet.values)[1:]] == expected
            assert sheet["D2"].data_type == "s" and sheet["D2"].value.endswith("=1+1")
            assert sheet["G2"].value == "Unassigned" and sheet["H2"].value == "Field Technician"
            assert sheet["K1"].value == "Mileage Difference"
        assert request(apply=True, confirm=True, overrides=[]).status_code == 409
        assert request(apply=True, confirm=True, refresh=True).status_code == 409
        proposal["refresh"] = True
        proposal["signature"] = request().json()["signature"]
        saved = request(apply=True, confirm=True, workbook=True)
        assert saved.is_success, saved.text
        from base64 import b64decode
        assert saved.json()["areas"] == 1
        actual = load_workbook(BytesIO(b64decode(saved.json()["workbook"])))["Report"]
        assert list(actual.values) == list(sheet.values)
        with api_environment.connect() as conn:
            assert conn.exec_driver_sql("select employee_id,assigned_store_ids from fp_member.map_areas").all() == [(1, "[1, 2]")]
        assert [change["store"] for change in saved.json()["changes"]] == ["202"]
        assert request(export="all").status_code == 409
        proposal = {"layer": "calibration", "targets": [3], "sources": [], "source_mode": "Unassigned stores only",
                    "count": 1, "initial": True, "overrides": [dict(id=1, target=4)]}
        assert request(overrides=[dict(id=1, target=2)]).status_code == 400
        calibration = request().json()
        assert request(apply=True, confirm=True, selected=[1], signature=calibration["signature"]).is_success
        with api_environment.connect() as conn:
            assert conn.exec_driver_sql("""
                select assigned_pmt_employee_id, assigned_brand_team_id, assigned_calibration_employee_id
                from fp_member.stores order by id
            """).all() == [(1, 1, 4), (1, None, None), (None, None, None)]
            assert conn.exec_driver_sql("select store_id, change_source from fp_member.pmt_assignment_changes").all() == [
                (2, "Territory Rebalance")
            ]


def test_pmt_export_catalog_integrity_and_individual_downloads(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from reportlab import rl_config
    from starlette.testclient import TestClient
    from src.react_api import create_app

    monkeypatch.setattr(rl_config, "pageCompression", 0)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.pmt_schedule_runs
                (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('January cycle','2027-01-01','2027-06-30',6,8,'Published',now()+interval '1 second',now()),
                   ('Two technicians','2027-01-01','2027-06-30',6,8,'Published',now(),now()),
                   ('Conflicting plan','2027-01-01','2027-06-30',6,8,'Published',now(),now());
            insert into fp_member.stores (store_number,city,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('303','Review',40,-83,2,true,now(),now()), ('404','Review',40.1,-82.9,1,true,now(),now());
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-10',1,1,1,3,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-10',1,1,1,4,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-12',2,(select id from fp_member.stores where store_number='404'),1,4,'PMT','Completed',false,now(),now()),
                   (1,'2027-02-11',1,(select id from fp_member.stores where store_number='303'),2,4,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-03-10',1,1,1,5,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-04-10',2,1,2,5,'PMT','Scheduled',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/published-schedules"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            catalog = client.get(base + "?catalog=exports").json()
            assert catalog[0]["id"] == 4 and catalog[0]["active_people"] == 2
            assert {row["id"] for row in catalog} == {3, 4, 5}
            assert 1 in [row["id"] for row in client.get(base + "?catalog=exports&selected=1").json()]
            info = client.get(base + "/4?variant=active").json()
            assert info["valid"] and info["saved"] == 3 and info["export_rows"] == 2
            assert [row["stores"] for row in info["monthly"]] == [1, 1]
            assert client.get(base + "/4?variant=active&employee=999&format=xlsx").status_code == 400
            if user != "admin":
                assert client.get(base.replace("/3/", "/4/") + "/4?variant=raw&format=xlsx").status_code == 403
            def book(query):
                response = client.get(base + "/4?" + query + "&format=xlsx")
                assert response.is_success, response.text[:150] if not response.is_success else ""
                return load_workbook(BytesIO(response.content))

            saved = book("variant=route-report")
            for extension in ("xlsx", "pdf"):
                empty = client.get(base + "/4?variant=route-report&employee=2&end=2027-01-31&format=" + extension)
                assert empty.status_code == 400 and "No stops match" in empty.text
            scoped = book("variant=route-report&employee=1&start=2027-01-01&end=2027-01-11")
            assert {row[3] for row in list(scoped["Full Team"].values)[1:]} == {"101"}
            headers, *stops = book("variant=table&employee=1").active.values
            assert [stop[headers.index("Store")] for stop in stops] == ["101", "404"]
            assert client.get(base + "/4?employee=2&end=2027-01-31&format=xlsx").status_code == 400
            table_pdf = client.get(base + "/4?employee=2&format=pdf").content
            assert table_pdf.startswith(b"%PDF") and b"Second PMT" in table_pdf and b"Field Technician" not in table_pdf
            assert dict(list(saved["Schedule Details"].values)[1:])["Run ID"] == 4
            assert {row[3] for row in list(saved["Full Team"].values)[1:]} == {"101", "303", "404"}
            individual = book("variant=active&employee=2")
            assert list(individual["Full Team"].values)[1:] == [
                ("Second PMT", "February 2027", 1, "303", None, "Review", None, None)]
            headers, *rows = book("variant=raw").active.values
            assert [row[headers.index("store_number")] for row in rows] == ["101", "303"]
            pdf = client.get(base + "/4?variant=active&employee=2&format=pdf").content
            assert pdf.startswith(b"%PDF") and b"Second PMT" in pdf and b"Field Technician" not in pdf
            problem = client.get(base + "/5?variant=active").json()
            assert not problem["valid"] and len(problem["conflicts"]) == 2
            assert problem["duplicate_store_count"] == 1
            assert "previous technician" in problem["conflicts"][1]["conflict_type"]
            for variant in ("route-report", "active", "raw", "table"):
                assert client.get(base + "/5?variant=" + variant + "&format=xlsx").status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.employees set full_name='Field Technician' where id=2;
                update fp_member.schedule_items set schedule_date='2027-01-11'
                where pmt_schedule_run_id=4 and employee_id=2;
            """)
        names = {"Field Technician · PMT #1", "Field Technician · PMT #2"}
        plan = client.get("/api/workspaces/3/pmt-manage/4").json()
        assert {row["technician"] for row in plan["rows"]} == names
        assert {row["technician_name"] for row in plan["people"]} == names
        planning = "/api/workspaces/3/pmt-planning"
        assert {row["name"] for row in client.get(planning).json()["technicians"]} == names
        proposal = client.post(planning + "/draft", json={
            "start": "2028-01", "end": "2028-02", "mode": "Monthly store list only",
            "direction": "North to South", "technicians": [{"id": 1}, {"id": 2}], "default_target": 5,
        }).json()
        assert {row["technician"] for row in proposal["draft"]} == names
        assert {row["technician_name"] for row in proposal["targets"]} == names
        def preview_tagged(payload):
            return client.post("/api/workspaces/3/pmt-schedule-import?name=routes.xlsx",
                               headers={"Content-Type": "application/octet-stream"}, content=payload).json()

        exported = client.get(base + "/4?variant=route-report&format=xlsx").content
        checked = preview_tagged(exported)
        assert checked["ready"] == 3 and checked["technicians"] == 2
        assert checked["mapping"]["store_number"] == "Store/Site Number"
        assert {r["technician"] for r in checked["rows"]} == names
        changed = load_workbook(BytesIO(exported))
        changed["Full Team"]["A2"] = "Field Technician · PMT #999"
        changed["Full Team"]["A3"] = "Field Technician"
        output = BytesIO()
        changed.save(output)
        checked = preview_tagged(output.getvalue())
        assert checked["ready"] == 1
        assert {issue["Problem"] for issue in checked["problems"]} == {
            "Ambiguous technician name", "Technician not matched to an active employee"}
        assert {r["technician"] for r in client.get(base + "/4").json()} == names
        assert {r["technician"] for r in client.get("/api/workspaces/3/pmt-history/4").json()["rows"]} == names
        for variant in ("route-report", "active"):
            team = book("variant=" + variant)
            assert {r[0] for r in list(team["Full Team"].values)[1:]} == names
            assert len(team["January"]._images) == 2
            content = client.get(base + "/4?variant=" + variant + "&format=pdf").content
            assert b"PMT #1" in content and b"PMT #2" in content
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=1")
        assert client.get(base + "/4?variant=route-report&format=xlsx&employee=2").status_code == 409


def test_pmt_saved_history_preserves_inactive_stops_and_workbook(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.pmt_schedule_runs
                (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('Saved review','2025-01-01','2025-06-30',6,8,'Snapshot',now(),now()),
                   ('Removed plan','2024-01-01','2024-06-30',6,8,'Deleted',now(),now());
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2025-01-01',4,1,1,3,'PMT','Cancelled',false,now(),now()),
                   (1,'2025-01-10',3,1,1,3,'PMT','Completed',false,now(),now()),
                   (1,'2025-02-01',1,1,1,3,'PMT','Archived',false,now(),now()),
                   (1,'2025-02-06',2,1,2,3,'PMT','Skipped',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-history"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            if user != "admin":
                assert client.get(path.replace("/3/", "/4/")).status_code == 403
                assert client.get(path.replace("/3/", "/4/") + "/3?format=xlsx").status_code == 403
            runs = client.get(path).json()
            assert len(runs) == 4
            assert {row["id"]: row["Schedule Type"] for row in runs if row["id"] >= 3} == {
                3: "Historical / snapshot", 4: "Deleted",
            }
            assert all("notes" not in row for row in runs)
            assert client.get(path + "/2").json()["rows"] == []
            assert client.get(path + "/99").status_code == 404
            assert client.get(path + "/3?employee=999&format=xlsx").status_code == 400
            assert client.get(path + "/3?format=html").status_code == 400
            export = client.get(path + "/3?employee=1&format=csv")
            assert export.status_code == 200 and "Archived" in export.text and "Skipped" not in export.text
            pdf = client.get(path + "/3?employee=1&format=pdf")
            assert pdf.status_code == 200
            from pypdf import PdfReader
            contents = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
            assert all(value in contents for value in ("Completed", "Cancelled", "Archived", "2025-02-01"))
            assert "Skipped" not in contents
            stops = client.get(path + "/3").json()["rows"]
            assert [stop["status"] for stop in stops] == ["Completed", "Cancelled", "Archived", "Skipped"]
            assert [stop["stop_number"] for stop in stops] == [3, 4, 1, 2]
            assert all("home_latitude" not in row for row in stops)
            book = load_workbook(BytesIO(client.get(path + "/3?employee=1&format=xlsx").content))
            header, *records = book.active.values
            assert header == ("technician", "month", "schedule_date", "stop_number", "store_number",
                              "address", "city", "state", "status")
            assert [(row[0], row[2].date(), row[3], row[-1]) for row in records] == [
                ("Field Technician", date(2025, 1, 10), 3, "Completed"),
                ("Field Technician", date(2025, 1, 1), 4, "Cancelled"),
                ("Field Technician", date(2025, 2, 1), 1, "Archived"),
            ]
            assert client.get("/api/workspaces/3/published-schedules/2").status_code == 404


def test_pmt_run_register_preview_and_exports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.execute(text("""
            INSERT INTO fp_member.pmt_schedule_runs
                (run_name, cycle_start, cycle_end, months, default_monthly_target, status, created_at, updated_at)
            VALUES ('Prior cycle', '2026-07-01', '2026-12-31', 6, 8, 'Historical', now(), now());
            INSERT INTO fp_member.schedule_items
                (schedule_id, schedule_date, sequence_number, store_id, employee_id, pmt_schedule_run_id,
                 work_type, status, rain_delay, completion_notes, created_at, updated_at)
            VALUES (1, '2026-12-15', 2, 1, 2, 3, 'PMT', 'Completed', false, 'Prior stop', now(), now());
        """))
    origin = "https://field-planner.example.test"
    endpoint = "/api/workspaces/3/published-schedules"
    params = {"variant": "run-register"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert [row["id"] for row in client.get(endpoint).json()] == [1, 3]
        preview = client.get(endpoint + "/3", params=params)
        assert preview.is_success, preview.text
        assert preview.json()["total"] == 1
        row, = preview.json()["rows"]
        assert (row["Service Month"], row["Day"], row["Technician"], row["Notes"]) == (
            "December 2026", "Tuesday", "Second PMT", "Prior stop")
        csv = client.get(endpoint + "/3", params={**params, "format": "csv"})
        assert csv.text.splitlines()[0] == "Service Month,Schedule Date,Day,Stop Number,Technician,Store,Address,City,State,ZIP,Status,Cycle,Notes"
        assert "Second PMT,101" in csv.text
        xlsx = client.get(endpoint + "/3", params={**params, "format": "xlsx"})
        workbook = load_workbook(BytesIO(xlsx.content), read_only=True)
        try:
            assert list(workbook.active.values)[1][4:6] == ("Second PMT", "101")
        finally:
            workbook.close()
        assert client.get(endpoint + "/2", params=params).status_code == 404
        with api_environment.begin() as c:
            c.exec_driver_sql("""insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,
                store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,completion_notes,created_at,updated_at)
                select 1,'2026-12-16',i,1,2,3,'PMT','Completed',false,'Visit '||i,now(),now()
                from generate_series(1,27) i""")
        second = client.get(endpoint + "/3", params=dict(params, page=2)).json()
        assert second["total"] == 28 and [r["Notes"] for r in second["rows"]] == ["Visit 25","Visit 26","Visit 27"]
        assert client.get(endpoint + "/3", params=dict(params, search="VISIT 27")).json()["total"] == 1
        assert client.get(endpoint + "/3", params=dict(params, search="%")).json()["total"] == 0
        assert client.get(endpoint + "/3", params=dict(params, page=0)).status_code == 400
        assert client.get(endpoint + "/3", params=dict(params, page=3)).status_code == 400
        assert len(client.get(endpoint + "/3", params=dict(params, format="csv")).text.splitlines()) == 29
        with api_environment.begin() as c:
            c.exec_driver_sql("""
                update fp_member.employees set full_name='Field Technician' where id=2;
                update fp_member.schedule_items set employee_id=1 where completion_notes='Prior stop';
            """)
        second = client.get(endpoint + "/3", params=dict(params, page=2)).json()
        assert {row["Technician"] for row in second["rows"]} == {"Field Technician · PMT #2"}
        first = client.get(endpoint + "/3", params=dict(params, search="PMT #1")).json()
        assert first["total"] == 1 and first["rows"][0]["Technician"] == "Field Technician · PMT #1"
        tagged = client.get(endpoint + "/3", params=dict(params, format="xlsx"))
        book = load_workbook(BytesIO(tagged.content), read_only=True)
        assert {row[4] for row in list(book.active.values)[1:]} == {"Field Technician · PMT #1", "Field Technician · PMT #2"}
        book.close()
        assert client.get(endpoint.replace("/3/", "/4/") + "/3", params=params).status_code == 403


def seed_combined_schedule(api_environment):
    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, active, created_at, updated_at)
            VALUES ('202','Unscheduled fixture',true,now(),now());
            INSERT INTO fp_member.schedule_items (schedule_id, schedule_date, sequence_number, store_id,
                                         employee_id, team_id, work_type, status, rain_delay, created_at, updated_at)
            VALUES (1,'2027-01-10',1,1,null,1,'Brand Enhancement','Needs Rescheduled',false,now(),now()),
                   (1,'2027-01-10',1,1,2,null,'Calibration','Completed',false,now(),now()),
                   (1,'2027-01-11',1,1,2,null,'PMT','Scheduled',false,now(),now());
            UPDATE fp_member.schedule_items SET pmt_schedule_run_id=2 WHERE schedule_date='2027-01-11';
            UPDATE fp_member.schedule_items SET completion_notes='Revisit' WHERE work_type='Brand Enhancement';
        """))


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_schedule_view_browser(api_environment, monkeypatch, tmp_path):
    import csv
    from openpyxl import load_workbook
    reader = pytest.importorskip("pypdf").PdfReader
    seed_combined_schedule(api_environment)
    monkeypatch.setenv("FIELD_PLANNER_VIEW_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "view_schedule.cjs")
    for user in ("member", "manager", "admin"):
        for group, service in (("all", None), ("pmt", "PMT"), ("bet", "Brand Enhancement"), ("calibration", "Calibration")):
            prefix = tmp_path / f"{user}-{group}"
            with prefix.with_suffix(".csv").open(encoding="utf-8-sig") as f:
                data = csv.DictReader(f)
                row, = data
            book = load_workbook(prefix.with_suffix(".xlsx"), read_only=True)
            try:
                headers, values = book.active.values
                assert list(headers) == data.fieldnames
                key = "store_number" if service else "Store Number"
                assert values[headers.index(key)] == row[key] == "101"
            finally:
                book.close()
            if service:
                assert row["work_type"] == service
                pages = reader(prefix.with_suffix(".pdf")).pages
                report = " ".join(page.extract_text() for page in pages)
                assert service in report and "101" in report
            else:
                assert row["Same-Day Overlap"] == "01/10/2027: Brand Enhancement, Calibration, PMT"


def seed_past_stops(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update schedules set status='Published' where id=1;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,work_type,status,
                                       rain_delay,created_at,updated_at)
            select 1,current_date-(case when i=6 then 0 else 1 end),i,1,1,service,
                   case when i=1 then 'In Progress' when i=5 then 'Skipped' else 'Scheduled' end,i=4,now(),now()
            from generate_series(1,6) i cross join (values ('Brand Enhancement'),('Calibration')) s(service);
        """)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires React and Playwright")
def test_past_stops_browser(api_environment, monkeypatch):
    seed_past_stops(api_environment)
    run_browser_workflow(monkeypatch, "past_stops.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.schedule_items where status='Completed'")) == 6
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 6


def test_past_stops_review(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.database import auto_complete_schedule_items
    from src.react_workflows import workspace_session
    from datetime import date

    seed_past_stops(api_environment)
    with workspace_session(api_environment, "fp_member") as session:
        assert auto_complete_schedule_items(session, date.today()) == 6
        session.flush()
        original = set(session.scalars(text("select id from schedule_items where status='Completed'")))
        session.rollback()
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/schedule-view/past"
    with TestClient(create_app(), base_url=origin) as client:
        def post(url, **data):
            return client.post(url, headers={"Origin": origin}, json=data)

        assert post(path,group="bet").status_code == 401
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.post(path,json={"group":"bet"}).status_code == 403
        assert post(path.replace("/3/","/4/"),group="bet").status_code == 403
        assert post(path,group="pmt").status_code == 400
        review = post(path,group="bet").json()
        other = post(path,group="calibration").json()
        assert {r["id"] for r in review["rows"] + other["rows"]} == original
        item = review["rows"][0]["id"]
        payload = dict(group="bet", selected=[item], version=review["version"])
        assert post(path,**payload).status_code == 400
        payload["confirmed"] = True
        assert post(path,**(payload | {"selected":[other["rows"][0]["id"]]})).status_code == 409
        with api_environment.begin() as conn:
            conn.execute(text("update fp_member.schedule_items set completion_notes='Reviewed' where id=:id"),{"id":item})
        assert post(path,**payload).status_code == 409
        payload["version"] = post(path,group="bet").json()["version"]
        assert post(path,**payload).json() == {"completed":1}
        assert post(path,**payload).status_code == 409
        undo = "/api/workspaces/3/undo"
        assert post(undo,confirmation="UNDO",version=client.get(undo).json()["version"]).is_success
        with api_environment.connect() as conn:
            assert conn.execute(text("select status,completion_notes from fp_member.schedule_items where id=:id"),
                                {"id":item}).one() == ("In Progress","Reviewed")


def test_combined_schedule_lists_services_and_filters_owner(api_environment, monkeypatch):
    import csv
    from openpyxl import load_workbook
    from reportlab import rl_config
    from starlette.testclient import TestClient
    from src import react_api

    class FixtureDate(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(react_api, "date", FixtureDate)
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    seed_combined_schedule(api_environment)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    endpoint = "/api/workspaces/3/schedule-view"
    period = {"start": "2027-01-01", "end": "2027-01-31"}
    with TestClient(react_api.create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        overall = client.get(endpoint, params=period)
        assert overall.is_success, overall.text
        row, = overall.json()["rows"]
        assert row["PMT Technician"] == "Field Technician"
        assert row["Brand Enhancement Team"] == "Existing BET team"
        assert row["Calibration Technician"] == "Second PMT"
        assert row["Same-Day Overlap"] == "01/10/2027: Brand Enhancement, Calibration, PMT"
        assert overall.json()["totals"] == {"pmt": 1, "bet": 1, "calibration": 1}
        ordered = period | dict(active="true", order="store", descending="true")
        assert [r["Store Number"] for r in client.get(endpoint, params=ordered).json()["rows"]] == ["202","101"]
        for service in ("all", "bet", "calibration", "pmt"):
            assert client.get(endpoint, params=period | dict(group=service, order="owner", search="101")).is_success
        assert client.get(endpoint, params=period | dict(order="invalid")).status_code == 400
        assert client.get(endpoint, params=ordered | dict(search="%")).json()["rows"] == []
        assert client.get(endpoint, params=ordered | dict(search="Second PMT")).json()["totals"] == overall.json()["totals"]
        result = client.get(endpoint, params=ordered | dict(search="Second PMT",format="xlsx"))
        assert load_workbook(BytesIO(result.content)).active.max_row == 2
        issues = client.get(endpoint, params=dict(group="bet", exceptions="true", search="REVISIT")).json()["rows"]
        assert len(issues) == 1 and issues[0]["work_type"] == "Brand Enhancement"
        projection = client.get(endpoint, params=period | {"group": "pmt", "status": "Completed"}).json()["projection"]
        assert projection["active_stores"] == 1
        assert projection["scheduled_by_year_end"] == 1
        assert projection["completed_stores"] == projection["unscheduled"] == 0
        assert projection["current_finish_date"][:10] == "2027-01-10"
        assert len(client.get(endpoint, params=period | {"active": "true"}).json()["rows"]) == 2
        bet = client.get(endpoint, params=period | {"group": "bet", "team": 1, "problems": "true"})
        assert bet.is_success, bet.text
        assert bet.json()["rows"][0]["status"] == "Needs Rescheduled"
        team_progress, = bet.json()["progress"]
        assert (team_progress["owner"], team_progress["completed"], team_progress["needs_rescheduled"]) == (
            "Existing BET team", 0, 1)
        status = client.get(endpoint, params={"group": "bet", "start": "2027-02-01", "end": "2027-02-28"}).json()
        assert status["rows"] == []
        assert status["bet_status"] == {"week_start": "2026-12-28", "scheduled": 0, "completed": 0,
                                        "not_completed": 0, "rain_delays": 0, "needs_rescheduled": 1, "rescheduled": 0}
        pmt_progress, = client.get(endpoint, params=period | {"group": "pmt", "status": "Completed"}).json()["progress"]
        assert (pmt_progress["owner"], pmt_progress["stops"], pmt_progress["completed"]) == ("Field Technician", 1, 0)
        exceptions = client.get(endpoint, params={"group": "bet", "exceptions": "true",
                                                   "start": "2027-02-01", "end": "2027-02-28"})
        assert exceptions.is_success, exceptions.text
        issue, = exceptions.json()["rows"]
        assert issue["problem"] == "Schedule exception"
        assert issue["schedule_date"][:10] == "2027-01-10"
        assert client.get(endpoint.replace("/3/", "/4/"),
                          params={"group": "bet", "exceptions": "true"}).status_code == 403
        cal = client.get(endpoint, params=period | {"group": "calibration", "employee": 2, "status": "Completed"})
        assert cal.json()["totals"] == {"completed": 1, "problems": 0}
        workbook = client.get(endpoint, params=period | {"format": "xlsx"})
        assert load_workbook(BytesIO(workbook.content), read_only=True).active["A2"].value == "101"
        pdf = client.get(endpoint, params=period | {"group": "bet", "format": "pdf"}).content
        assert pdf.startswith(b"%PDF")
        assert b"Brand Enhancement: 2027-01-01 to 2027-01-31" in pdf
        for token in (b"(Status)", b"(Notes)", b"Needs", b"Reschedul", b"Revisit"):
            assert token in pdf
        assert client.get(endpoint.replace("/3/", "/4/"), params=period).status_code == 403
    columns = ["schedule_date", "day_of_week", "sequence_number", "team_name", "technician",
               "store_number", "address", "city", "work_type", "status", "completion_notes"]
    for identifier in ("member", "manager", "admin", "outside"):
        with TestClient(react_api.create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": identifier, "password": "test-password"}).is_success
            filters = period | {"group": "bet", "team": "1", "status": "Needs Rescheduled"}
            exported = client.get(endpoint, params=filters | {"format": "csv"})
            if identifier == "outside":
                assert exported.status_code == 403
                continue
            assert exported.is_success, exported.text
            reader = csv.DictReader(exported.text.splitlines())
            assert reader.fieldnames == columns
            stop, = reader
            assert (stop["day_of_week"], stop["team_name"], stop["store_number"], stop["status"]) == (
                "Sunday", "Existing BET team", "101", "Needs Rescheduled")
            excel = client.get(endpoint, params=filters | {"format": "xlsx"})
            with BytesIO(excel.content) as content:
                workbook = load_workbook(content, read_only=True)
                try:
                    header, row = workbook.active.values
                    assert list(header) == columns
                    assert row[3:6] == ("Existing BET team", None, "101")
                finally:
                    workbook.close()


def test_bet_city_radius_and_fallback(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import weather

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.teams set city='Columbus', state='OH' where id=1;
            update fp_member.stores set latitude=40, longitude=-83 where id=1;
            insert into fp_member.deferred_work_orders(work_order_number,store_id,title,status,created_at,updated_at)
            values ('Nearby',1,'Shop','Available',now(),now()),('Unknown',null,'Other','Available',now(),now())
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/bet-planning/area/1?nearby=1"
    area = {"label": "Columbus, OH", "latitude": 40, "longitude": -83}
    calls = []
    monkeypatch.setattr(weather, "geocode_weather_city", lambda city, state: calls.append((city,state)) or area)
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.get(path.replace("area/1", "area/999")).status_code == 404
        assert not calls
        local = client.get(path).json()
        assert local["filtered"] and local["radius"] == 50 and calls == [("Columbus", "OH")]
        assert [(r["work_order_number"], r["Miles From City Center"]) for r in local["orders"]] == [("Nearby", 0)]
        area["latitude"] = 32
        distant = client.get(path).json()
        assert not distant["filtered"] and len(distant["orders"]) == 2
        monkeypatch.setattr(weather, "geocode_weather_city", lambda *args: None)
        failed = client.get(path).json()
        assert not failed["label"] and failed["orders"] == distant["orders"]


def test_bet_mixed_team_revision_scope(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/bet-published/98"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            insert into fp_member.teams (id, team_name,team_type,active,created_at,updated_at)
            values (11,'Mixed crew','Brand Enhancement',true,now(),now());
            insert into fp_member.schedules(id,schedule_name,start_date,end_date,team_id,status,created_at,updated_at)
            values (98,'Mixed route','2027-01-01','2027-05-31',1,'Published',now(),now());
            insert into fp_member.schedule_items(schedule_id,team_id,schedule_date,sequence_number,store_id,work_type,status,rain_delay,created_at,updated_at)
            select 98,t,date '2027-01-18',1,1,'Brand Enhancement','Scheduled',false,now(),now() from (values(1),(11)) as teams(t);
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        details = client.get(path + "?team=11").json()
        stop = details["stops"][0]
        endpoint = path + "/stops/" + str(stop["id"])
        edit = dict(status="Completed", date="2027-01-18", sequence=2, version=details["versions"][str(stop["id"])], area=11)
        assert client.post(endpoint, json=edit | {"area":1}).status_code == 409
        assert client.post(endpoint.replace("/3/", "/4/"), json=edit).status_code == 403
        assert client.post(endpoint, json=edit).is_success
        assert client.post(endpoint, json=edit).status_code == 409
        first = client.get(path + "?team=1").json()
        second = client.get(path + "?team=11").json()
        assert first["history"] == [] and first["summary"]["completed"] == 0
        assert second["summary"]["completed"] == 1 and second["summary"]["revision"] == 1
        assert second["history"] == client.get(path).json()["history"]
        content = client.get(path + "?team=11&export=schedule").content
        header, row = list(load_workbook(BytesIO(content)).active.values)
        assert "version" not in header and dict(zip(header,row))["team_name"] == "Mixed crew"
        status = dict(action="adjust", reason="Mark selected stops Not Completed", ids=[stop["id"]],
                      affected="2027-01-18", expected={str(stop["id"]):"Completed"}, confirm=True)
        assert client.post(path + "/state", json=status | {"area":1}).status_code == 409
        assert client.get(path + "?team=11").json()["summary"]["completed"] == 1
        assert client.post(path + "/state", json=status | {"area":11}).is_success
        assert client.get(path + "?team=1").json()["history"] == []
        assert client.get(path + "?team=11").json()["summary"]["revision"] == 2
        undo = "/api/workspaces/3/undo"
        review = client.get(undo).json()
        assert review["targeted"] and review["tables"] == [
            {"table": "schedule_items", "restore": 0, "update": 1, "remove": 0}]
        body = {"version": review["version"], "confirmation": "UNDO"}
        assert client.post(undo.replace("/3/", "/4/"), json=body).status_code == 403
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.schedule_items set completion_notes='Other area' where schedule_id=98 and team_id=1")
        assert client.post(undo, json=body).is_success
        assert client.get(path + "?team=11").json()["summary"]["completed"] == 1
        prior = client.get(undo).json()
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.schedule_items set completion_notes='Later edit' where schedule_id=98 and team_id=11")
        assert client.post(undo, json={**body, "version": prior["version"]}).status_code == 409
        with api_environment.connect() as c:
            assert c.execute(text("select completion_notes from fp_member.schedule_items where schedule_id=98 order by team_id")).scalars().all() == ["Other area", "Later edit"]
            assert c.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_bet_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    import csv
    from openpyxl import load_workbook
    reader = pytest.importorskip("pypdf").PdfReader
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.teams(team_name,team_type,active,created_at,updated_at)
            values ('manager','Brand Enhancement',true,now(),now()),('admin','Brand Enhancement',true,now(),now());
            insert into fp_member.stores(store_number,latitude,longitude,assigned_brand_team_id,active,created_at,updated_at)
            select num,40.5,-82.6,team,true,now(),now() from (values
                ('202',1),('321',2),('322',2),('331',3),('332',3)) t(num,team)
        """)
    monkeypatch.setenv("FIELD_PLANNER_BET_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "bet_lifecycle.cjs")
    for user, numbers in (("member", {"101","202"}), ("manager", {"321","322"}), ("admin", {"331","332"})):
        for kind in ("draft", "published", "history", "daily"):
            book = load_workbook(tmp_path / f"{user}-{kind}.xlsx", read_only=True)
            try:
                rows = list(book.active.values)
                assert len(rows) > 1
                if kind in ("published", "draft"):
                    assert {row[rows[0].index("store_number")] for row in rows[1:]} == numbers
                if kind == "published":
                    assert sorted(row[rows[0].index("status")] for row in rows[1:]) == ["Completed", "Not Completed"]
                if kind == "daily":
                    assert sorted(row[-2:] for row in rows[1:]) == [("Completed", 1), ("Not Completed", 1)]
                if kind == "history":
                    assert rows[1][2] == "BET schedule stop edited"
                    assert "Road closure" in rows[2][3]
            finally:
                book.close()
        pages = reader(tmp_path / f"{user}-draft.pdf").pages
        report = " ".join(page.extract_text() for page in pages)
        assert all(number in report for number in numbers)
        for kind in ("draft", "route"):
            with (tmp_path / f"{user}-{kind}.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            assert {row["store_number"] for row in rows} == numbers
        route = (tmp_path / f"{user}-route.html").read_text()
        assert all("Store " + number in route for number in numbers)


def test_bet_route_drafts_and_publication_use_original_algorithms(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, assigned_brand_team_id,
                                         active, created_at, updated_at)
            VALUES ('202','Northern assigned store',40.5,-82.6,1,true,now(),now());
        """))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/bet-planning"
    payload = {"team": 1, "start": "2027-01-11", "end": "2027-01-15", "capacity": 1,
               "weekdays": ["Monday", "Tuesday"], "direction": "start north", "name": "Fixture BET route"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        options = client.get(path, params={"manual": "true"}).json()
        assert [row["store_number"] for row in options["stores"]] == ["101", "202"]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.stores(store_number,latitude,longitude,service_type,active,created_at,updated_at)
                                    values ('9999',40.1,-82.4,'CODO',true,now(),now())""")
        context = client.get(path, params={"manual": "true"}).json()
        assert context["stores"] == options["stores"]
        excluded, = context["excluded"]
        assert excluded["store_number"] == "9999"
        assert client.post(path + "/draft", headers=headers, json=payload | {"manual": [excluded["id"]]}).status_code == 409
        check = client.post(path + "/check", headers=headers, json=payload).json()
        assert check == {"assigned": 2, "remaining": 2, "eligible": 2, "missing": [], "existing": [],
                         "default_days": 5, "workdays": 2, "weekly_capacity": 2, "days_needed": 2,
                         "finish": "2027-01-12", "deferred": 0}
        holiday = payload | {"start": "2027-01-18", "end": "2027-01-18"}
        skipped = client.post(path + "/check", headers=headers, json=holiday).json()
        assert skipped["workdays"] == 0 and skipped["finish"] == "2027-01-25"
        assert client.post(path + "/draft", headers=headers, json=holiday).status_code == 400
        drawing = payload | {"points": [[-82.7, 40], [-82.3, 40], [-82.3, 40.2], [-82.7, 40.2]], "target": 2}
        assert client.post(path + "/area-route", headers=headers, json=drawing).json()["ids"] == [1]
        circle = drawing | {"points": [[-82.4, 40.1]], "radius": 1000}
        assert client.post(path + "/area-route", headers=headers, json=circle).json()["ids"] == [1]
        assert client.post(path + "/area-route", headers=headers, json=circle | {"radius": 60000}).json()["ids"] == [2, 1]
        assert client.post(path + "/area-route", headers=headers, json=circle | {"radius": -5}).status_code == 400
        assert client.post(path + "/area-route", headers=headers, json=circle | {"stretch":[35,0,12,12]}).json()["added"] == 1
        expanded = drawing | {"stretch": [30, 0, 0, 0]}
        ordered = client.post(path + "/area-route", headers=headers, json=expanded).json()
        assert ordered["ids"] == [2, 1] and ordered["added"] == 1 and ordered["eligible"] == 2
        assert client.post(path + "/area-route", headers=headers, json=expanded | {"target": 1}).json()["ids"] == [2]
        assert client.post(path + "/area-route", headers=headers, json=expanded | {"stretch": [251]*4}).status_code == 400
        assert client.post(path + "/area-route", headers=headers, json=expanded | {"points": []}).status_code == 400
        import csv
        manual_csv = client.post(path + "/manual-csv", headers=headers, json={"manual": [2, 1]})
        records = list(csv.DictReader(manual_csv.content.decode("utf-8-sig").splitlines()))
        assert [(r["Route Stop"], r["store_number"], r["brand_area"]) for r in records] == [
            ("1", "202", "Existing BET team"), ("2", "101", "Existing BET team")]
        for operation in ("area-route", "manual-csv", "check", "html"):
            assert client.post(path.replace("/3/", "/4/") + "/" + operation, headers=headers, json=expanded).status_code == 403
        auto = client.post(path + "/draft", headers=headers, json=payload)
        assert auto.is_success, auto.text
        assert [row["store_number"] for row in auto.json()["rows"]] == ["202", "101"]
        manual = payload | {"manual": [1, 2]}
        reviewed = client.post(path + "/draft", headers=headers, json=manual)
        assert reviewed.is_success, reviewed.text
        assert [(row["store_number"], row["schedule_date"][:10]) for row in reviewed.json()["rows"]] == [
            ("101", "2027-01-11"), ("202", "2027-01-12"),
        ]
        signed = manual | {"signature": reviewed.json()["signature"], "confirm": True}
        route_csv = client.post(path + "/route-csv", headers=headers, json=signed)
        assert "brand_enhancement_draft_route.csv" in route_csv.headers["content-disposition"]
        rows = list(csv.DictReader(route_csv.text.splitlines()))
        assert [(r["route_stop"], r["store_number"], r["schedule_date"]) for r in rows] == [
            ("1", "101", "2027-01-11"), ("2", "202", "2027-01-12")]
        assert client.post(path + "/route-csv", headers=headers, json=manual).status_code == 409
        workbook = client.post(path + "/xlsx", headers=headers, json=signed)
        assert workbook.is_success, workbook.text[:400]
        assert load_workbook(BytesIO(workbook.content), read_only=True).active["C2"].value == "101"
        route_map = client.post(path + "/html", headers=headers, json=signed)
        assert route_map.is_success and "bet_route_map.html" in route_map.headers["content-disposition"]
        assert "Scheduled stop order (straight lines)" in route_map.text
        assert route_map.text.index("Store 101") < route_map.text.index("Store 202")
        assert client.post(path + "/html", headers=headers, json=manual).status_code == 409
        assert client.post(path + "/pdf", headers=headers, json=signed).content.startswith(b"%PDF")
        assert client.post(path.replace("/3/", "/4/") + "/publish", headers=headers, json=signed).status_code == 403
        assert client.post(path + "/publish", headers=headers, json=signed | {"confirm": False}).status_code == 409
        published = client.post(path + "/publish", headers=headers, json=signed)
        assert published.is_success, published.text
        assert published.json()["created"] == 2
        assert client.post(path + "/manual-csv", headers=headers, json=manual).status_code == 409
        after = client.post(path + "/check", headers=headers, json=payload).json()
        assert after["eligible"] == 0 and len(after["existing"]) == 2
        assert client.post(path + "/publish", headers=headers, json=signed).status_code == 409
        with api_environment.connect() as conn:
            rows = conn.execute(text("""
                select store_id, work_type, team_id from fp_member.schedule_items where schedule_id=:id order by schedule_date
            """), {"id": published.json()["id"]}).all()
            assert rows == [(1, "Brand Enhancement", 1), (2, "Brand Enhancement", 1)]
            assert conn.execute(text("select count(*) from fp_member.schedule_items where work_type='PMT'")).scalar_one() == 1
        run = published.json()["id"]
        with api_environment.begin() as conn:
            conn.execute(text("""
                insert into fp_member.audit_log (action_type, table_name, description, created_at)
                values ('Fixture change','schedule_items',:description,now()),
                       ('Unrelated change','schedule_items',:unrelated,now())
            """), {"description": f"Changed route; schedule_id={run}; team_id=1",
                   "unrelated": f"Changed route; schedule_id={run}0; team_id=1"})
        endpoint = "/api/workspaces/3/bet-published"
        assert [row["id"] for row in client.get(endpoint).json()] == [run]
        detail = endpoint + "/" + str(run)
        saved = client.get(detail).json()
        assert [row["store_number"] for row in saved["stops"]] == ["101", "202"]
        assert "Fixture change" in [row["adjustment_type"] for row in saved["history"]]
        assert "Unrelated change" not in [row["adjustment_type"] for row in saved["history"]]
        assert client.get(detail + "?team=1").json()["history"] == saved["history"]
        assert client.get(detail + "?team=11").status_code == 404
        for kind in ("schedule", "history", "daily", "deferred"):
            response = client.get(detail, params={"export": kind})
            assert response.is_success, response.text[:200]
            book = load_workbook(BytesIO(response.content), read_only=True)
            try:
                assert book.active.max_row == (1 if kind == "deferred" else 3)
            finally:
                book.close()
        assert client.get(endpoint + "/1").status_code == 404
        assert client.get(detail.replace("/3/", "/4/"), params={"export": "history"}).status_code == 403
        pause = {"action": "pause", "affected": "2027-01-11", "notes": "Crew unavailable", "confirm": True}
        assert client.post(detail + "/state", headers=headers, json=pause | {"confirm": False}).status_code == 400
        assert client.post(detail.replace("/3/", "/4/") + "/state", headers=headers, json=pause).status_code == 403
        assert client.post(detail + "/state", headers=headers, json=pause).json()["status"] == "Paused"
        assert client.get(endpoint).json()[0]["status"] == "Paused"
        assert client.post(detail + "/state", headers=headers, json=pause).status_code == 409
        resume = pause | {"action": "resume", "resume": "2027-01-19", "capacity": 1, "weekdays": ["Tuesday", "Wednesday"]}
        assert client.post(detail + "/state", headers=headers, json=resume).json() == {
            "status": "Published", "items": 2, "end_date": "2027-01-20",
        }
        resumed = client.get(detail).json()
        assert [row["schedule_date"][:10] for row in resumed["stops"]] == ["2027-01-19", "2027-01-20"]
        assert [row["adjustment_type"] for row in resumed["history"][:2]] == ["schedule resumed", "schedule paused"]
        with api_environment.begin() as conn:
            dwo_id = conn.scalar(text("""
                insert into fp_member.deferred_work_orders (work_order_number, store_id, title, status, created_at, updated_at)
                values ('DWO-BET', 1, 'Indoor repair', 'Available', now(), now()) returning id
            """))
        assert client.get(detail).json()["deferred_choices"][0]["id"] == dwo_id
        adjust = resume | {"action": "adjust", "affected": "2027-01-19", "resume": "2027-01-20",
                           "reason": "Rain Delay", "ids": [resumed["stops"][0]["id"]], "deferred_ids": [dwo_id]}
        assert client.post(detail + "/state", headers=headers, json=adjust | {"ids": [1]}).status_code == 409
        plan = client.post(detail + "/state", headers=headers, json=adjust | {"preview": True, "confirm": False}).json()
        assert {row["impact"] for row in plan["changes"]} >= {"Deferred", "Selected"}
        assert client.get(detail).json()["stops"] == resumed["stops"]
        assert client.post(detail + "/state", headers=headers, json=adjust | {"review": "stale"}).status_code == 409
        assert client.get(detail).json()["stops"] == resumed["stops"]
        assert client.post(detail + "/state", headers=headers, json=adjust | {"review": plan["review"]}).json() == {
            "status": "Published", "items": 1, "deferred_added": 1}
        adjusted = client.get(detail).json()
        assert [row["schedule_date"][:10] for row in adjusted["stops"]] == ["2027-01-19", "2027-01-20", "2027-01-26"]
        assert adjusted["stops"][0]["work_type"] == "Deferred Work Order" and adjusted["deferred_choices"] == []
        assert client.post(detail + "/state", headers=headers, json=adjust | {"ids": []}).status_code == 409
        assert adjusted["history"][0]["adjustment_type"] == "Rain Delay"
        pull = adjust | {"reason": "Pull Future Work Forward", "affected": "2027-01-26",
                         "resume": "2027-01-25", "weekdays": ["Monday", "Tuesday"],
                         "ids": [adjusted["stops"][-1]["id"]], "deferred_ids": []}
        preview = client.post(detail + "/state", headers=headers, json=pull | {"preview": True, "confirm": False})
        assert preview.json()["end_date"] == "2027-01-25"
        assert client.get(detail).json()["stops"][-1]["schedule_date"][:10] == "2027-01-26"
        assert client.post(detail + "/state", headers=headers, json=pull).json()["end_date"] == "2027-01-25"
        assert client.get(detail).json()["stops"][-1]["schedule_date"][:10] == "2027-01-25"
        stop_path = detail + "/stops/" + str(pull["ids"][0])
        edit = {"date": "2027-01-27", "sequence": 3, "status": "Completed", "notes": "BET fixture completed"}
        assert client.post(stop_path.replace("/3/", "/4/"), headers=headers, json=edit).status_code == 403
        assert client.post(detail + "/stops/1", headers=headers, json=edit).status_code == 404
        assert client.post(stop_path, headers=headers, json=edit | {"sequence": 0}).status_code == 400
        assert client.post(stop_path, headers=headers, json=edit).is_success
        edited = client.get(detail).json()
        stop = edited["stops"][-1]
        assert (stop["schedule_date"][:10], stop["stop"], stop["status"], stop["notes"]) == (
            "2027-01-27", 3, "Completed", "BET fixture completed")
        assert edited["history"][0]["adjustment_type"] == "BET schedule stop edited"
        assert edited["summary"]["total"] == 2
        assert edited["summary"]["completed"] == edited["summary"]["remaining"] == 1
        assert edited["summary"]["original_finish"][:10] == "2027-01-12"
        assert edited["summary"]["current_finish"][:10] == "2027-01-20"
        assert sum(row["Count"] for row in edited["daily"]) == 3
        deferred_stop = detail + "/stops/" + str(edited["stops"][0]["id"])
        completion = {"date": "2027-01-19", "sequence": 1, "status": "Completed", "notes": "Indoor repair done"}
        for _ in range(2):
            assert client.post(deferred_stop, headers=headers, json=completion).is_success
        with api_environment.connect() as conn:
            order = conn.execute(text("""
                select status, completed_date, completed_team_id, notes from fp_member.deferred_work_orders where id=:id
            """), {"id": dwo_id}).one()
            assert order == ("Completed", date(2027, 1, 19), 1, "Completed note: Indoor repair done")
        assert client.post(deferred_stop, headers=headers, json=completion | {"status": "Scheduled"}).is_success
        with api_environment.connect() as conn:
            order = conn.execute(text("""
                select status, completed_date, completed_team_id from fp_member.deferred_work_orders where id=:id
            """), {"id": dwo_id}).one()
            assert order == ("Assigned", None, None)
        # Manual adjustment can reverse recorded completion without cascading any dates.
        assert client.post(deferred_stop, headers=headers, json=completion | {"date": "2027-01-27"}).is_success
        before = client.get(detail).json()["stops"]
        mark = {"action": "adjust", "affected": "2027-01-27", "reason": "Mark selected stops Not Completed",
                "ids": [stop["id"], edited["stops"][0]["id"]], "confirm": True}
        mark["expected"] = {str(i): "Completed" for i in mark["ids"]}
        assert client.post(detail + "/state", headers=headers, json=mark | {"confirm": False}).status_code == 400
        assert client.post(detail.replace("/3/", "/4/") + "/state", headers=headers, json=mark).status_code == 403
        for invalid in [{"ids": [1]}, {"affected": "2027-01-20"}, {"expected": {}}, {"ids": mark["ids"] * 2}]:
            assert client.post(detail + "/state", headers=headers, json=mark | invalid).status_code == 409
        assert client.post(detail + "/state", headers=headers, json=mark | {"deferred_ids": [dwo_id]}).status_code == 400
        assert client.get(detail).json()["stops"] == before
        assert client.post(detail + "/state", headers=headers, json=mark).json() == {
            "status": "Published", "items": 2, "marked": "Not Completed"}
        assert client.post(detail + "/state", headers=headers, json=mark).status_code == 409
        marked = client.get(detail).json()
        assert marked["stops"] == [row | {"status": "Not Completed"} if row["id"] in mark["ids"] else row
                                   for row in before]
        assert marked["history"][0]["adjustment_type"] == "BET stops marked Not Completed"
        assert marked["summary"]["completed"] == 0
        # Re-complete the BET store so the deletion test still exercises the optional reset.
        assert client.post(stop_path, headers=headers, json=edit).is_success
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select status, completed_date, completed_team_id from fp_member.deferred_work_orders where id=:id
            """), {"id": dwo_id}).one() == ("Assigned", None, None)
        with api_environment.begin() as conn:
            assert conn.scalar(text("select rain_delay from fp_member.schedule_items where id=:id"),
                               {"id": adjust["ids"][0]}) is True
            conn.execute(text("update fp_member.stores set store_status='Completed' where store_number='202'"))
        deletion = {"confirmation": "DELETE", "reset_completed_stores": True}
        assert client.post(detail + "/delete", headers=headers, json={}).status_code == 400
        assert client.post(detail.replace("/3/", "/4/") + "/delete", headers=headers, json=deletion).status_code == 403
        assert client.post(endpoint + "/1/delete", headers=headers, json=deletion).status_code == 404
        removed = client.post(detail + "/delete", headers=headers, json=deletion)
        assert removed.is_success, removed.text
        assert removed.json() == {"deleted": True, "name": "Fixture BET route", "items": 3, "released_dwo": 1, "reset_stores": 1}
        assert client.get(detail).status_code == 404
        with api_environment.connect() as conn:
            assert conn.scalar(text("select status from fp_member.deferred_work_orders where id=:id"), {"id": dwo_id}) == "Available"
            assert conn.scalar(text("select store_status from fp_member.stores where store_number='202'")) == "Not Started"
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where work_type='PMT'")) == 1
        _undo_operation(client, headers, "Delete BET schedule")
        assert len(client.get(detail).json()["stops"]) == 3
        with api_environment.connect() as conn:
            assert conn.scalar(text("select store_status from fp_member.stores where store_number='202'")) == "Completed"
            assert conn.scalar(text("select status from fp_member.deferred_work_orders where id=:id"), {"id": dwo_id}) != "Available"


def seed_calibration_route(api_environment):
    with api_environment.begin() as conn:
        conn.execute(text("""
            UPDATE fp_member.employees SET role='Calibration', home_latitude=40.1, home_longitude=-82.4,
                                              base_latitude=40.9, base_longitude=-82.8 WHERE id=2;
            UPDATE fp_member.stores SET assigned_calibration_employee_id=2 WHERE id=1;
            INSERT INTO fp_member.stores (store_number, store_name, latitude, longitude, assigned_calibration_employee_id,
                                          active, created_at, updated_at)
            VALUES ('202','Calibration store near base',40.9,-82.8,2,true,now(),now());
        """))


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_calibration_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    import csv
    from openpyxl import load_workbook
    reader = pytest.importorskip("pypdf").PdfReader
    seed_calibration_route(api_environment)
    monkeypatch.setenv("FIELD_PLANNER_CAL_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "calibration_lifecycle.cjs")
    for user in ("member", "manager", "admin"):
        for kind in ("draft", "published"):
            book = load_workbook(tmp_path / f"{user}-{kind}.xlsx", read_only=True)
            try:
                rows = list(book.active.values)
                assert [row[rows[0].index("store_number")] for row in rows[1:]] == ["202", "101"]
                if kind == "published":
                    assert rows[2][rows[0].index("completion_notes")] == f"Review {user}"
            finally:
                book.close()
            pages = reader(tmp_path / f"{user}-{kind}.pdf").pages
            report = " ".join(page.extract_text() for page in pages)
            assert "101" in report and "202" in report
        for kind in ("draft", "route"):
            with (tmp_path / f"{user}-{kind}.csv").open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            assert [row["store_number"] for row in rows] == ["202", "101"]
            assert rows[-1]["schedule_date"].startswith("2027-01-12")
        route = (tmp_path / f"{user}-route.html").read_text()
        assert route.index("Store 202") < route.index("Store 101")


def test_calibration_route_edit_export_and_publication_are_workspace_scoped(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_calibration_route(api_environment)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/calibration-planning"
    payload = {"employee": 2, "start": "2027-01-11", "end": "2027-01-15", "capacity": 2,
               "weekdays": ["Monday", "Tuesday"], "direction": "closest to start",
               "basis": "Assigned Base City", "name": "Fixture Calibration"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert [row["id"] for row in client.get(path).json()["technicians"]] == [2]
        base = client.post(path + "/draft", headers=headers, json=payload)
        assert base.is_success, base.text
        assert [row["store_number"] for row in base.json()["rows"]] == ["202", "101"]
        assert base.json()["capacity"] == {"stores_per_week": 4, "workdays": 2, "days_needed": 1,
                                           "estimated_finish": "2027-01-11", "exceeds_range": False}
        assert base.json()["first_leg_miles"] == 0
        assert base.json()["route_miles"] == base.json()["total_miles"]
        home = client.post(path + "/draft", headers=headers, json=payload | {"basis": "Technician Home Address"})
        assert [row["store_number"] for row in home.json()["rows"]] == ["101", "202"]
        proposal = payload | {"edits": [{"store_id": 1, "schedule_date": "2027-01-12", "sequence_number": 1, "status": "Rescheduled"}]}
        updated = client.post(path + "/draft", headers=headers, json=proposal)
        assert updated.is_success, updated.text
        assert updated.json()["rows"][1]["schedule_date"].startswith("2027-01-12")
        signed = proposal | {"signature": updated.json()["signature"], "confirm": True}
        import csv
        route_csv = client.post(path + "/route-csv", headers=headers, json=signed)
        assert "calibration_route.csv" in route_csv.headers["content-disposition"]
        rows = list(csv.DictReader(route_csv.text.splitlines()))
        assert [r["store_number"] for r in rows] == ["202", "101"]
        assert rows[-1]["route_stop"] == "2" and rows[-1]["schedule_date"] == "2027-01-12"
        assert float(rows[-1]["longitude"]) == -82.4
        assert client.post(path.replace("/3/", "/4/") + "/route-csv", headers=headers, json=signed).status_code == 403
        workbook = client.post(path + "/xlsx", headers=headers, json=signed)
        assert workbook.is_success, workbook.text[:400]
        assert load_workbook(BytesIO(workbook.content), read_only=True).active["C3"].value == "101"
        assert client.post(path + "/pdf", headers=headers, json=signed).content.startswith(b"%PDF")
        route_map = client.post(path + "/html", headers=headers, json=signed)
        assert route_map.is_success, route_map.text[:300]
        assert "calibration_route_map.html" in route_map.headers["content-disposition"]
        assert "Scheduled stop order (straight lines)" in route_map.text
        assert route_map.text.index("Store 202") < route_map.text.index("Store 101")
        assert client.post(path + "/html", headers=headers, json=signed | {"signature": ""}).status_code == 409
        assert client.post(path.replace("/3/", "/4/") + "/html", headers=headers, json=signed).status_code == 403
        assert client.post(path.replace("/3/", "/4/") + "/publish", headers=headers, json=signed).status_code == 403
        result = client.post(path + "/publish", headers=headers, json=signed)
        assert result.is_success, result.text
        assert result.json()["created"] == 2
        published = "/api/workspaces/3/calibration-published"
        run_id = result.json()["id"]
        assert [(row["id"], row["schedule_name"]) for row in client.get(published).json()] == [(run_id, "Fixture Calibration")]
        detail = published + "/" + str(run_id)
        assert [row["store_number"] for row in client.get(detail).json()] == ["202", "101"]
        excel = client.get(detail, params={"format": "xlsx"})
        book = load_workbook(BytesIO(excel.content), read_only=True)
        try:
            assert book.active["I3"].value == "Rescheduled"
        finally:
            book.close()
        assert client.get(detail, params={"format": "pdf"}).content.startswith(b"%PDF")
        assert client.get(published + "/1").status_code == 404
        assert client.get(detail.replace("/3/", "/4/")).status_code == 403
        assert client.post(path + "/publish", headers=headers, json=signed).status_code == 409
        with api_environment.connect() as conn:
            rows = conn.execute(text("""
                select store_id, schedule_date, status from fp_member.schedule_items
                where schedule_id=:id and employee_id=2 and work_type='Calibration' order by schedule_date
            """), {"id": result.json()["id"]}).all()
            assert rows == [(2, date(2027, 1, 11), "Scheduled"), (1, date(2027, 1, 12), "Rescheduled")]
            assert conn.execute(text("select count(*) from fp_member.schedule_items where work_type='PMT'")).scalar_one() == 1

        first = client.get(detail).json()[0]
        push = {"ids": [first["id"]], "affected": "2027-01-11", "resume": "2027-01-12",
                "capacity": 1, "weekdays": ["Tuesday", "Wednesday"], "reason": "Call Off"}
        assert client.post(detail + "/push", headers=headers, json=push).status_code == 400
        assert client.post(detail.replace("/3/", "/4/") + "/push", headers=headers,
                           json=push | {"confirm": True}).status_code == 403
        preview = client.post(detail + "/push", headers=headers, json=push | {"preview": True})
        projected = preview.json()
        assert (projected["stops"], projected["workdays"], projected["selected_finish"], projected["finish"]) == (
            1, 1, "2027-01-12", "2027-01-13")
        assert [(row["source"], row["previous"], row["date"], row["status"]) for row in projected["changes"]] == [
            ("Selected", "2027-01-11", "2027-01-12", "Needs Rescheduled"),
            ("Downstream", "2027-01-12", "2027-01-13", "Rescheduled")]
        push.update(confirm=True, review=projected["review"])
        assert client.post(detail + "/push", headers=headers, json=push | {"capacity": 2}).status_code == 409
        assert client.post(detail + "/push", headers=headers, json=push | {"review": ""}).status_code == 409
        assert client.get(detail).json()[0]["schedule_date"][:10] == "2027-01-11"
        assert client.post(detail + "/push", headers=headers, json=push | {"confirm": True}).json() == {"moved": 1}
        after_push = client.get(detail).json()
        assert [(row["schedule_date"][:10], row["sequence_number"], row["status"]) for row in after_push] == [
            ("2027-01-12", 1, "Needs Rescheduled"), ("2027-01-13", 1, "Rescheduled")]
        assert client.get(published).json()[0]["end_date"][:10] == "2027-01-13"
        assert client.post(detail + "/push", headers=headers, json=push | {"confirm": True}).status_code == 409

        item = next(row for row in after_push if row["store_number"] == "101")
        edit = {"date": "2027-01-19", "status": "Completed", "sequence": 3, "notes": "Calibration verified"}
        stop_path = detail + "/" + str(item["id"])
        assert client.post(stop_path.replace("/3/", "/4/"), headers=headers, json=edit).status_code == 403
        assert client.post(detail + "/1", headers=headers, json=edit).status_code == 404
        assert client.post(stop_path, headers=headers, json=edit | {"sequence": 0}).status_code == 400
        assert client.post(stop_path, headers=headers, json=edit).is_success
        updated = client.get(detail).json()[-1]
        assert (updated["schedule_date"][:10], updated["status"], updated["sequence_number"], updated["completion_notes"]) == (
            "2027-01-19", "Completed", 3, "Calibration verified")
        book = load_workbook(BytesIO(client.get(detail, params={"format": "xlsx"}).content), read_only=True)
        try:
            assert book.active["J3"].value == "Calibration verified"
        finally:
            book.close()
        confirmation = {"confirmation": "DELETE"}
        assert client.post(stop_path + "/delete", headers=headers, json={}).status_code == 400
        assert client.post(stop_path.replace("/3/", "/4/") + "/delete", headers=headers, json=confirmation).status_code == 403
        assert client.post(published + "/1/delete", headers=headers, json=confirmation).status_code == 404
        assert client.post(stop_path + "/delete", headers=headers, json=confirmation).json()["items"] == 1
        assert [row["store_number"] for row in client.get(detail).json()] == ["202"]
        removed = client.post(detail + "/delete", headers=headers, json=confirmation)
        assert removed.is_success, removed.text
        assert removed.json()["items"] == 1
        assert client.get(detail).status_code == 404
        assert client.get(published).json() == []
        with api_environment.connect() as conn:
            assert conn.execute(text("select count(*) from fp_member.schedule_items where work_type='PMT'")).scalar_one() == 1
            assert conn.execute(text("select count(*) from fp_member.audit_log where action_type like 'Calibration % deleted'")).scalar_one() == 2
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set completion_notes='Keep this' where work_type='PMT'")
        _undo_operation(client, headers, "Delete Calibration schedule")
        _undo_operation(client, headers, "Delete Calibration stop")
        assert client.get(detail).json()[-1] == updated
        _undo_operation(client, headers, "Edit Calibration stop")
        assert client.get(detail).json() == after_push
        _undo_operation(client, headers, "Push Calibration schedule")
        assert client.get(detail).json()[0] == first
        _undo_operation(client, headers, "Publish Calibration schedule")
        assert client.get(detail).status_code == 404
        with api_environment.connect() as conn:
            assert conn.scalar(text("select completion_notes from fp_member.schedule_items where work_type='PMT'")) == "Keep this"


@pytest.fixture
def isolated_weather_cache():
    """Independent provider fixtures reuse cities with different forecast dates and lengths."""
    from src import weather

    providers = (weather.geocode_weather_city, weather.fetch_weekly_weather, weather.fetch_hourly_weather)
    for provider in providers:
        provider.clear()
    try:
        yield
    finally:
        for provider in providers:
            provider.clear()


@pytest.mark.usefixtures("isolated_weather_cache")
def test_dashboard_alerts_and_weather_drilldown(api_environment, monkeypatch):
    import pandas as pd
    from starlette.testclient import TestClient
    from src.react_api import create_app
    import json
    from datetime import datetime, timedelta
    from urllib.parse import parse_qs, urlsplit
    from zoneinfo import ZoneInfo
    from src import weather

    today = datetime.now(ZoneInfo("America/New_York")).date()
    dates = [(today + timedelta(days=i)).isoformat() for i in range(-1, 6)]

    def provider(request, timeout):
        url = urlsplit(request.full_url)
        args = parse_qs(url.query)
        if "geocoding" in url.netloc:
            name = args["name"][0]
            if name == "Missing City":
                raise OSError("Unavailable")
            payload = {"results": [{"name": name, "admin1": "Ohio", "country_code": "US",
                                    "latitude": 40.1, "longitude": -82.4}]}
        elif "daily" in args:
            payload = {"daily": {"time": dates, "weather_code": [95, 0, 95, 61, 0, 0, 0],
                                 "temperature_2m_max": [55]*7, "temperature_2m_min": [37]*7,
                                 "precipitation_probability_max": [90, 0, 73, 70, 45, 0, 0],
                                 "precipitation_sum": [0]*7, "wind_gusts_10m_max": [12]*7}}
        else:
            payload = {"hourly": {"time": [day+"T10:00" for day in dates],
                                  "weather_code": [0]*7, "precipitation": [0]*7,
                                  "precipitation_probability": [0, 0, 0, 0, 0, 40, 0]}}
        return BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(weather, "urlopen", provider)
    with api_environment.begin() as conn:
        conn.execute(text("""
            UPDATE fp_member.teams SET city='Fixture Columbus', state='OH';
            INSERT INTO fp_member.teams (team_name, team_type, city, state, active, created_at, updated_at)
            VALUES ('Extra team','Other','Fixture Lake','OH',true,now(),now()),
                   ('Offline team','Other','Missing City','OH',true,now(),now()),
                   ('Inactive team','Other','Hidden City','OH',false,now(),now());
            INSERT INTO fp_outside.teams (team_name, team_type, city, state, active, created_at, updated_at)
            VALUES ('Outside weather team','Brand Enhancement','Outside Erie','OH',true,now(),now());
        """))
        teams = pd.read_sql(text("""
            select * from fp_member.teams where active=true and team_type in ('Brand Enhancement','Other')
        """), conn)
    alerts, failures = weather.weather_alerts(teams, today)
    assert len(alerts) == 8 and len(failures) == 1
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/weather"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user in ("member", "manager", "admin"):
            assert client.post("/api/login", json={"identifier": user, "password": "test-password"}).is_success
            result = client.get(path, params={"view": "alerts"}).json()
            assert result["covered"] == 2 and result["teams"] == 3 and result["expired"] == 2
            assert result["failures"] == 1 and result["count"] == 8 and result["forecasts"] == 12
            assert result["totals"] == {key: 2 for key in (
                "Severe Weather Watch", "High Rain Chance", "Medium Rain Chance", "Small Rain Chance")}
            assert [(row["Weather Alert"], row["City"], row["Date"][:10]) for row in result["rows"]] == [
                (row["Weather Alert"], row["City"], row["Date"].isoformat()) for _, row in alerts.iterrows()]
            scoped = {"coverage": "dashboard", "area": "Extra team", "start": dates[2], "end": dates[2]}
            assert len(client.get(path, params=scoped).json()["rows"]) == 1
            assert not client.get(path, params={"area": "Extra team"}).json()["rows"]
            managed = client.get(path, params={"scope": "managed", "view": "alerts"})
            if user == "member":
                assert managed.status_code == 403
            elif user == "manager":
                assert managed.json()["count"] == 8 and "Outside Erie" not in managed.text
                assert client.get(path.replace("/3/", "/4/") + "?view=alerts").status_code == 403
            else:
                assert managed.json()["count"] == 12 and "Outside Erie" in managed.text
        monkeypatch.setattr(weather, "fetch_weekly_weather", lambda *args: pd.DataFrame())
        missing = client.get(path + "?view=alerts").json()
        assert not missing["forecasts"] and missing["covered"] == 0 and not missing["rows"]


def test_weather_weekly_requests_and_provider_errors(monkeypatch):
    import pandas as pd
    from src import weather

    calls = []
    def unavailable(*args):
        calls.append(args)
        raise OSError("private provider detail")

    days = pd.date_range("2026-12-01", periods=7).date
    source = pd.DataFrame([{"City":"Dallas", "Area Latitude":lat, "Area Longitude":-96.8, "Date":day}
                           for lat in (32.78, 32.9) for day in days])
    monkeypatch.setattr(weather, "fetch_hourly_weather", unavailable)
    assert weather.add_rain_timeframes(source)["Rain Timeframes"].eq("Unavailable").all()
    assert len(calls) == 2

    def working(*args):
        calls.append(args)
        return pd.DataFrame([dict(Date=d, Hour=9, weather_code=61, precipitation=0.2,
                                  precipitation_probability=80) for d in days])

    monkeypatch.setattr(weather, "fetch_hourly_weather", working)
    assert weather.add_rain_timeframes(source)["Rain Timeframes"].eq("9 AM-10 AM").all()
    assert len(calls) == 4
    teams = pd.DataFrame([{"team_name":"North","city":"Dallas","state":"TX"}])
    monkeypatch.setattr(weather, "geocode_weather_city", unavailable)
    _, errors = weather.weekly_weather_for_brand_areas(teams)
    assert errors and "private provider detail" not in str(errors)
    monkeypatch.setattr(weather, "geocode_weather_city", lambda *_:dict(key="Dallas", label="Dallas",
                                                                   latitude=32.78, longitude=-96.8))
    monkeypatch.setattr(weather, "fetch_weekly_weather", unavailable)
    _, errors = weather.weekly_weather_for_brand_areas(teams)
    assert errors == ["Dallas: Daily forecast unavailable."]


def test_weather_same_city_risk_and_hourly_scope(monkeypatch):
    import pandas as pd
    from src import react_weather, weather

    day = date.today()
    frame = pd.DataFrame([{"City":"Shared", "Date":day, "Day":day.strftime("%A"), "Weather Alert":"No Major Weather",
                           "Forecast":"Rain", "Rain Chance %":75, "Rain/Snow Total":0.1,
                           "Max Wind Gust":wind, "Owner / Managed User":"Owner", "Area / Team":area,
                           "Area Latitude":lat, "Area Longitude":-82.4}
                          for wind, area, lat in [(8,"North",41), (18,"South",40)]])
    monkeypatch.setattr(react_weather, "weekly_weather_for_brand_areas", lambda _: (frame, []))
    monkeypatch.setattr(weather, "rain_timeframes", lambda *args: "No clear rain window")
    seen = []
    def hourly(key, city, lat, lon):
        seen.append(lat)
        return pd.DataFrame([{"Date":day, "Hour":9, "time":"09:00", "weather_code":61,
                              "precipitation_probability":75, "precipitation":0.1}])
    monkeypatch.setattr(react_weather, "fetch_hourly_weather", hourly)
    risk = {}
    filters = dict(hourly="true",city="Shared")
    _, _, errors, hours = react_weather.weather_window(None, filters, summary=risk)
    assert not seen and not hours and "single location" in errors[0]
    assert risk["areas"] == 1 and risk["worst"]["Area / Team"] == "South"
    for direction in react_weather.SORT_DIRECTIONS:
        rows, _, _, _ = react_weather.weather_window(None, dict(sort="Max Wind Gust", direction=direction), summary=risk)
        assert rows.iloc[risk["daily"][0]]["Area / Team"] == risk["worst"]["Area / Team"] == "South"
    _, _, errors, hours = react_weather.weather_window(None, dict(filters,area="North"))
    assert seen == [41] and not errors and len(hours) == 1
    monkeypatch.setattr(react_weather, "fetch_hourly_weather", lambda *_:pd.DataFrame([{"Date":day}]))
    _, _, errors, hours = react_weather.weather_window(None, dict(filters,area="North"))
    assert not hours and "unavailable" in errors[-1]


@pytest.mark.skipif(os.getenv("FIELD_PLANNER_PUBLIC_CITY_CHECK") != "1", reason="Opt-in public weather and Census requests")
def test_public_city_providers(api_environment):
    import time
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.teams set city='Seattle', state='WA';
            insert into fp_member.teams (team_name,team_type,city,state,active,created_at,updated_at)
            values ('Second area','Brand Enhancement','Tacoma','WA',true,now(),now())
        """)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "manager", "password": "test-password"}).is_success
        location = client.post(base + "/stores/coordinates", headers=headers, json={
            "address": "1000 4th Ave", "city": "Seattle", "state": "WA", "zip": "98104", "include_match": True,
        }).json()
        assert "Census" in location["quality"]
        assert abs(location["latitude"] - 47.61) < .02 and abs(location["longitude"] + 122.33) < .02
        area = client.get(base + "/bet-planning/area/1").json()
        assert area["label"] == "Seattle, Washington"
        start = time.monotonic()
        daily = client.get(base + "/weather").json()
        elapsed = time.monotonic() - start
        assert not daily["errors"] and len(daily["rows"]) == 14 and daily["risk"]["areas"] == 2
        start = time.monotonic()
        managed = client.get(base + "/weather", params={"scope": "managed"}).json()
        print(f"Two-area forecast {elapsed:.2f}s, managed repeat {time.monotonic()-start:.2f}s")
        assert managed["rows"] == daily["rows"]
        hourly = client.get(base + "/weather", params={"hourly": "true", "city": area["label"]}).json()
        assert len(hourly["rows"]) == 7 and len(hourly["hourly"]) >= 167


def seed_weather_provider(api_environment, monkeypatch, *, full_week=False):
    import json
    from urllib.parse import parse_qs, urlsplit
    from src import weather

    def provider(request, timeout):
        url = urlsplit(request.full_url)
        args = parse_qs(url.query)
        if "geocoding" in url.netloc:
            name = args["name"][0]
            payload = {"results": [{"name": name, "admin1": "Ohio", "country_code": "US",
                                    "latitude": 40.1, "longitude": -82.4}]}
        elif "daily" in args:
            payload = {"daily": {"time": ["2026-12-04", "2026-12-05"], "weather_code": [95, 0],
                                 "temperature_2m_max": [55, 48], "temperature_2m_min": [37, 31],
                                 "precipitation_probability_max": [73, 0], "precipitation_sum": [0.51, 0],
                                 "wind_gusts_10m_max": [42, 12]}}
            if full_week:
                for name, values in payload["daily"].items():
                    values.extend([f"2026-12-{day:02}" for day in range(6, 11)] if name == "time" else [values[-1]] * 5)
        else:
            payload = {"hourly": {"time": ["2026-12-04T10:00", "2026-12-04T11:00"],
                                  "weather_code": [95, 61], "precipitation": [0.2, 0.1],
                                  "precipitation_probability": [80, 65]}}
        return BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(weather, "urlopen", provider)
    with api_environment.begin() as conn:
        conn.execute(text("""
            UPDATE fp_member.teams SET city='Fixture Columbus', state='OH';
            INSERT INTO fp_outside.teams (team_name, team_type, city, state, active, created_at, updated_at)
            VALUES ('Outside weather team','Brand Enhancement','Outside Erie','OH',true,now(),now());
        """))


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.usefixtures("isolated_weather_cache")
def test_weather_browser_lifecycle(api_environment, monkeypatch, tmp_path):
    import csv
    from openpyxl import load_workbook
    seed_weather_provider(api_environment, monkeypatch, full_week=True)
    monkeypatch.setenv("FIELD_PLANNER_WEATHER_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "weather_lifecycle.cjs")
    for user in ("member", "manager", "admin"):
        with (tmp_path / f"{user}-weather.csv").open(encoding="utf-8-sig") as f:
            row, = csv.DictReader(f)
        book = load_workbook(tmp_path / f"{user}-weather.xlsx", read_only=True)
        try:
            headers, values = book.active.values
            assert values[headers.index("Severity")] == row["Severity"] == "Severe / Major Weather"
            assert values[headers.index("Rain Timeframes")] == row["Rain Timeframes"] == "10 AM-12 PM"
        finally:
            book.close()


@pytest.mark.usefixtures("isolated_weather_cache")
def test_weather_uses_original_risk_rules_and_workspace_scope(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    seed_weather_provider(api_environment, monkeypatch)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    route = "/api/workspaces/3/weather"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        daily = client.get(route)
        assert daily.is_success, daily.text
        assert [row["Severity"] for row in daily.json()["rows"]] == ["Severe / Major Weather", "Good / Low Concern"]
        assert daily.json()["rows"][0]["Rain Timeframes"] == "10 AM-12 PM"
        risk = daily.json()["risk"]
        assert risk["areas"] == 1 and risk["worst"]["City"] == "Fixture Columbus, Ohio"
        assert risk["first"]["Date"] == "2026-12-04"
        friday = client.get(route, params={"end": "2026-12-04"}).json()
        assert friday["options"]["day"] == [daily.json()["rows"][0]["Day"]]
        assert friday["options"]["alert"] == [daily.json()["rows"][0]["Weather Alert"]]
        assert len(friday["rows"]) == 1
        no_severity = client.get(route, params={"severity": ""}).json()
        assert no_severity["options"]["day"] == [] and no_severity["options"]["city"] == daily.json()["options"]["city"]
        assert client.get(route, params={"start":"2026-12-05","end":"2026-12-04"}).status_code == 400
        clear = client.get(route, params={"start":"2026-12-05"}).json()["risk"]
        assert clear["first"] is None and clear["worst"]["Severity"] == "Good / Low Concern"
        params = {"city": "Fixture Columbus, Ohio", "severity": "Severe / Major Weather"}
        hourly = client.get(route, params=params | {"hourly": "true"})
        assert hourly.is_success, hourly.text
        assert len(hourly.json()["hourly"]) == 2
        assert client.get(route, params={"scope": "managed"}).status_code == 403
        workbook = client.get(route, params=params | {"format": "xlsx"})
        frame = list(load_workbook(BytesIO(workbook.content), read_only=True).active.values)
        assert len(frame) == 2 and "Severe / Major Weather" in frame[1]
        assert client.post("/api/logout", headers=headers).is_success
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        managed = client.get(route, params={"scope": "managed"})
        assert managed.is_success, managed.text
        assert {row["City"] for row in managed.json()["rows"]} == {"Fixture Columbus, Ohio"}
        assert client.get(route.replace("/3/", "/4/")).status_code == 403
        reports = "/api/workspaces/3/reports"
        payload = {"scope": "managed", "type": "Manager Roll-Up"}
        scope = {"reporting_manager": "2"}
        assert client.get(route, params={"scope": "managed", **scope}).status_code == 403
        assert client.post(reports + "/xlsx", headers=headers, params=scope, json=payload).status_code == 403
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        options = {"scope": "managed", **scope}
        all_areas = client.get(route, params={"scope": "managed"}).json()
        assert any("Outside Erie" in city for city in all_areas["options"]["city"])
        owner = next(row["Owner / Managed User"] for row in all_areas["rows"] if "Fixture Columbus" in row["City"])
        scoped = client.get(route, params={"scope": "managed", "owner": owner}).json()
        assert scoped["options"]["city"] == ["Fixture Columbus, Ohio"]
        outlook = client.get(route, params=options)
        assert "Outside Erie" not in outlook.text and "Fixture Columbus" in outlook.text
        forecast = client.get(route, params={**options, "format": "xlsx"})
        rows = str(list(load_workbook(BytesIO(forecast.content), read_only=True).active.values))
        assert "Outside Erie" not in rows and "Fixture Columbus" in rows
        assert client.get(reports, params=options).is_success
        preview = client.post(reports + "/preview", headers=headers, params=scope, json=payload)
        assert preview.json()["summary"]["Active Stores"] == 1 and "outside Sample" not in preview.text
        report = client.post(reports + "/xlsx", headers=headers, params=scope, json=payload)
        workbook = load_workbook(BytesIO(report.content), read_only=True)
        rows = str([list(sheet.values) for sheet in workbook])
        assert "member Sample" in rows and "outside Sample" not in rows
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update public.app_users set account_role='User' where id=2")
        assert client.get(route, params=options).status_code == 403
        assert client.get(reports, params=options).status_code == 403
        for action in ("preview", "detail", "xlsx", "pdf", "csv"):
            assert client.post(reports + "/" + action, headers=headers, params=scope, json=payload).status_code == 403


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_report_generation_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from pypdf import PdfReader

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            with technicians as (
                insert into fp_member.employees(full_name,role,active,created_at,updated_at)
                select 'Territory tech ' || n,'PMT',true,now(),now() from generate_series(1,25) n
                returning id
            )
            insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                work_type,status,rain_delay,created_at,updated_at)
            select 1,'2027-01-11',1,1,id,'PMT','Scheduled',false,now(),now() from technicians
        """)
    monkeypatch.setenv("FIELD_PLANNER_REPORT_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "report_generation.cjs")
    for user in ("member", "manager", "admin"):
        workbook = load_workbook(tmp_path / f"{user}.xlsx", read_only=True)
        try:
            assert dict(list(workbook["Summary"].values)[1:])["Scheduled Items"] == 26
            assert len(list(workbook["Schedule By Owner"].values)) == 27
        finally:
            workbook.close()
        assert "101" in (tmp_path / f"{user}.csv").read_text(encoding="utf-8-sig")
        pdf = PdfReader(tmp_path / f"{user}.pdf")
        assert "Executive Summary" in " ".join(page.extract_text() for page in pdf.pages)


def test_workspace_report_types_preview_details_and_export(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    path = "/api/workspaces/3/reports"
    base = {"range": "Custom Date Range", "start": "2027-01-01", "end": "2027-01-31"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        options = client.get(path)
        assert options.is_success, options.text
        kinds = options.json()["types"]
        assert len(kinds) == 12
        for kind in kinds:
            response = client.post(path + "/preview", headers=headers, json=base | {"type": kind, "employee": "Field Technician"})
            assert response.is_success, f"{kind}: {response.text}"
            assert response.json()["title"] == kind
        payload = base | {"type": "Executive Summary"}
        preview = client.post(path + "/preview", headers=headers, json=payload).json()
        assert preview["summary"]["Scheduled Items"] == 1
        detail = next(table for table in preview["tables"] if table["name"] == "Schedule Detail")
        assert detail["rows"][0]["store_number"] == "101"
        payload = payload | {"revision": preview["revision"]}
        xlsx = client.post(path + "/xlsx", headers=headers, json=payload)
        assert xlsx.is_success, xlsx.text[:400]
        workbook = load_workbook(BytesIO(xlsx.content), read_only=True)
        assert dict(list(workbook["Summary"].values)[1:])["Scheduled Items"] == 1
        assert client.post(path + "/pdf", headers=headers, json=payload).content.startswith(b"%PDF")
        assert b"101" in client.post(path + "/csv", headers=headers, json=payload).content
        payload.pop("revision")
        assert client.post(path + "/preview", headers=headers, json=base | {"type": "Individual Performance"}).status_code == 400
        assert client.post(path.replace("/3/", "/4/") + "/preview", headers=headers, json=payload).status_code == 403
        managed = payload | {"scope": "managed"}
        assert client.get(path, params={"scope": "managed"}).status_code == 403
        assert client.post(path + "/preview", headers=headers, json=managed).status_code == 403
        assert client.post("/api/logout", headers=headers).is_success
        assert client.post("/api/login", headers=headers, json={"identifier": "manager", "password": "test-password"}).is_success
        view = client.post(path + "/preview", headers=headers, json=managed)
        assert view.is_success, view.text
        assert view.json()["scope"] == "All Managed Users"
        assert view.json()["summary"]["Active Stores"] == 1
        schedule = next(table for table in view.json()["tables"] if table["name"] == "Schedule Detail")
        assert schedule["rows"][0]["Managed Area"] == "member Sample"
        manager = managed | {"type": "Manager Roll-Up"}
        rollup = client.post(path + "/preview", headers=headers, json=manager)
        assert rollup.is_success, rollup.text
        result = rollup.json()
        assert result["summary"]["Active Employees"] == 2
        assert result["summary"]["PMT Scheduled"] == 1
        manager_table = next(table for table in result["tables"] if table["name"] == "Manager Summary")
        assert [row["Managed Area"] for row in manager_table["rows"]] == ["member Sample"]
        manager_file = client.post(path + "/xlsx", headers=headers, json=manager)
        assert manager_file.is_success, manager_file.text[:400]
        assert "Manager Summary" in load_workbook(BytesIO(manager_file.content), read_only=True).sheetnames
        assert client.post("/api/logout", headers=headers).is_success
        assert client.post("/api/login", headers=headers, json={"identifier": "admin", "password": "test-password"}).is_success
        admin_report = client.post(path + "/preview", headers=headers, json=managed)
        assert admin_report.is_success, admin_report.text
        assert admin_report.json()["summary"]["Active Stores"] == 2
        with api_environment.begin() as conn:
            conn.execute(text("""
                INSERT INTO fp_member.schedule_items (schedule_id, schedule_date, sequence_number, store_id,
                    employee_id, work_type, status, rain_delay, created_at, updated_at)
                SELECT 1, '2027-01-11', stop, 1, 1, 'PMT', 'Scheduled', false, now(), now()
                FROM generate_series(1, 30) stop
            """))
        stale = managed | {"revision": admin_report.json()["revision"], "table": "Schedule Detail", "page": 2}
        for operation in ("detail", "xlsx", "pdf", "csv"):
            assert client.post(path + "/" + operation, headers=headers, json=stale).status_code == 409
        page = client.post(path + "/detail", headers=headers, json=payload | {"table": "Schedule Detail", "page": 2})
        assert page.is_success, page.text
        data = page.json()
        assert (data["total"], data["page"], len(data["rows"])) == (31, 2, 6)
        assert data["rows"][0]["sequence_number"] == 25
        assert client.post(path + "/detail", headers=headers, json=payload | {"table": "bogus", "page": 1}).status_code == 400


def test_weekly_pm_upload_previews_maps_and_updates_existing_rows(api_environment):
    import json
    from openpyxl import Workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    workbook = Workbook()
    workbook.active.title = "DATA"
    workbook.active.append(["Tech Name", "Work Order #", "Store", "Status", "Age", "Equipment"])
    workbook.active.append(["Field Technician", "WO-PM-1", "101", "Closed", "4", "Coffee PM"])
    workbook.active.append(["Outside Technician", "WO-OUTSIDE", "999", "Open", "25", "Cold Beverage"])
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    payload = output.getvalue()
    origin = "https://field-planner.example.test"
    origin_headers = {"Origin": origin}
    headers = {**origin_headers, "Content-Type": "application/octet-stream"}
    path = "/api/workspaces/3/reports/weekly-pm"
    settings = {"name": "weekly-fixture.xlsx", "week": "2027-01-15"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=origin_headers, json={"identifier": "member", "password": "test-password"}).is_success
        reviewed = client.post(path, params=settings, headers=headers, content=payload)
        assert reviewed.is_success, reviewed.text
        data = reviewed.json()
        assert data["matched"] == 1 and data["row_count"] == 2
        assert data["missing"] == []
        with api_environment.connect() as conn:
            assert conn.execute(text("select count(*) from fp_member.pm_completion_report_rows")).scalar_one() == 0
        confirmed = settings | {"confirm": "true", "review": data["review"], "mapping": json.dumps(data["mapping"])}
        assert client.post(path.replace("/3/", "/4/"), params=confirmed, headers=headers, content=payload).status_code == 403
        assert client.post(path, params=confirmed | {"week": "2027-01-16"}, headers=headers, content=payload).status_code == 409
        imported = client.post(path, params=confirmed, headers=headers, content=payload)
        assert imported.is_success, imported.text
        assert imported.json()["created"] == 1 and imported.json()["skipped"] == 1
        repeated = client.post(path, params=confirmed, headers=headers, content=payload)
        assert repeated.is_success, repeated.text
        assert repeated.json()["updated"] == 1 and repeated.json()["created"] == 0
        with api_environment.connect() as conn:
            assert conn.execute(text("""
                select work_order_number, status, category, days_open
                from fp_member.pm_completion_report_rows
            """)).one() == ("WO-PM-1", "Completed", "Coffee", 4)
        _undo_operation(client, {"Origin":origin}, "Import weekly PM report")
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pm_completion_report_rows")) == 0


def test_equipment_release_heatmap_and_drilldown(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.execute(text("""
            update fp_member.equipment_reporting_work_orders
            set dispatched = case when wo = 'WO-complete' then 'January' else '2027-02' end
        """))
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        overview = client.get(path).json()
        assert overview["release_months"] == [f"2027-{month:02d}-01" for month in range(1, 7)]
        january, february = overview["released_progress"]
        assert overview["reported_people"] == ["Field Technician"]
        assert (january["closed"], january["completion"], february["open"], february["completion"]) == (1, 1, 1, 0)
        response = client.get(path, params={"release_month": "2027-02-01", "reported_technician": "Field Technician"})
        assert response.status_code == 200
        assert [row["wo"] for row in response.json()["orders"]] == ["WO-open"]
        assert response.json()["orders"][0]["dispatched"] == "2027-02"
        assert response.json()["totals"]["completion"] == 0.5
        from src import react_workflows
        def reject_full_analysis(*args, **kwargs):
            pytest.fail("Register pagination must not rerun employee and reporting configuration queries")
        for params in [{"release_month": "2027-02-01", "reported_technician": "Field Technician"},
                       {"director": "Director", "rsm": "Regional Manager", "dispatch_month": "2027-01-01"},
                       {"status": "Accepted", "order_scope": "open", "q": "wo"},
                       {"asm": "Area Manager", "technician": "Field Technician", "equipment": "Bean-to-Cup"},
                       {"order_technician": "Missing"}, {"page": 2}, {"q": "%"}]:
            overview = client.get(path, params=params).json()
            with monkeypatch.context() as patch:
                patch.setattr(react_workflows, "equipment_reporting_data", reject_full_analysis)
                orders = client.get(path, params={**params, "orders_only": 1}).json()
            assert orders == {key: overview[key] for key in ("orders_total", "orders")}
        assert client.get("/api/workspaces/4/equipment/1?orders_only=1").status_code == 403
        assert client.get(path, params={"release_month": "2027-02-01"}).status_code == 400
        assert client.get("/api/workspaces/4/equipment/1").status_code == 403


def test_equipment_planned_progress_and_earlier_unfinished(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO fp_member.stores (store_number, store_name, active, created_at, updated_at)
            VALUES ('202', 'February store', true, now(), now()),
                   ('303', 'Unreported store', true, now(), now());
            INSERT INTO fp_member.schedule_items
                (schedule_id, schedule_date, sequence_number, store_id, employee_id,
                 pmt_schedule_run_id, work_type, status, rain_delay, created_at, updated_at)
            VALUES (1, '2027-02-10', 1, 2, 1, 1, 'PMT', 'Scheduled', false, now(), now()),
                   (1, '2027-01-11', 1, 3, 1, 1, 'PMT', 'Scheduled', false, now(), now());
            UPDATE fp_member.equipment_reporting_work_orders
            SET store = '202', store_raw = '202', dispatched = 'March' WHERE wo = 'WO-complete';
            INSERT INTO fp_member.pmt_schedule_runs
                (run_name, cycle_start, cycle_end, months, default_monthly_target, status, created_at, updated_at)
            VALUES ('Original cycle', '2027-01-01', '2027-06-30', 6, 8, 'Historical', now(), now());
            INSERT INTO fp_member.schedule_items
                (schedule_id, schedule_date, sequence_number, store_id, employee_id,
                 pmt_schedule_run_id, work_type, status, rain_delay, created_at, updated_at)
            VALUES (1, '2027-03-10', 1, 2, 2, 3, 'PMT', 'Scheduled', false, now(), now());
            INSERT INTO fp_member.equipment_reporting_references (kind, cycle, filename, imported_by, rows)
            VALUES ('schedule', '2027 H1', 'sample.xlsx', 'Fixture',
                    '[{"store":"101","technician":"Reference tech","month":"2027-04-01"}]');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/planned"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        response = client.get(path)
        assert response.status_code == 200
        result = response.json()
        assert result["source"] == "1"
        assert [source["value"] for source in result["sources"]] == ["1", "3", "reference", "none"]
        choices = path.replace("/planned", "/sources")
        assert client.get(choices).json() == result["sources"]
        assert client.get(choices.replace("/3/", "/4/")).status_code == 403
        assert client.get(choices.replace("/1/", "/999/")).status_code == 404
        assert result["coverage"] == {
            "scheduled_technicians": 1, "reporting_technicians": 1, "matched_technicians": 1,
            "scheduled_stores": 3, "matched_stores": 2, "unmatched_scheduled_stores": 1,
            "unscheduled_reporting_stores": 0,
        }
        assert result["reconciliation"][0]["current_roster_stores"] == 1
        assert result["reconciliation"][0]["reconciliation"] == "Matched"
        history = client.get(path, params={"source": "3"}).json()
        assert history["stores"][0]["scheduled_technician"] == "Second PMT"
        assert history["applicable_pmts"] == ["Field Technician", "Second PMT"]
        narrowed = client.get(path, params={"source": "3", "overview_technician": "Field Technician"}).json()
        assert narrowed["applicable_pmts"] == ["Field Technician"] and narrowed["stores"] == []
        assert history["coverage"]["matched_technicians"] == 0
        assert history["coverage"]["matched_stores"] == 1
        reference = client.get(path, params={"source": "reference"}).json()
        assert reference["stores"][0]["scheduled_technician"] == "Reference tech"
        assert reference["stores"][0]["scheduled_month"].startswith("2027-04")
        unscheduled = client.get(path, params={"source": "none"}).json()
        assert unscheduled["coverage"]["unscheduled_reporting_stores"] == 2
        assert unscheduled["stores"] == []
        january, february = result["monthly"]
        assert (january["scheduled_stores"], january["no_data"], january["store_completion"]) == (2, 1, 0)
        assert (february["closed"], february["completion"], february["store_completion"]) == (1, 1, 1)
        assert result["earlier"][0]["remaining_stores"] == 1
        assert result["earlier"][0]["later_completed_wos"] == 1
        assert sum(result["states"].values()) == 3
        early = client.get(path, params={"earliest": 1}).json()
        assert [row["store"] for row in early["stores"]] == ["101"]
        assert sum(early["states"].values()) == 1
        reported = client.get(path, params={"detail": "reported", "source": "3"}).json()
        assert (reported["total"], reported["pairs"], reported["matched"]) == (2, 2, 1)
        assert sum(reported["states"].values()) == 2
        unplanned = client.get(path, params={"detail": "unscheduled", "source": "3"}).json()
        assert [(row["store"], row["open"]) for row in unplanned["rows"]] == [("101", 1)]
        assert client.get(path, params={"detail": "reported", "asm": "missing"}).json()["total"] == 0
        assert client.get(path.replace("/3/", "/4/"), params={"detail": "reported"}).status_code == 403
        detail = client.get(path, params={"month": "2027-01-01", "technician": "Field Technician"}).json()
        assert {row["store"] for row in detail["stores"]} == {"101", "303"}
        missing_status = next(row["completion_status"] for row in detail["stores"] if row["store"] == "303")
        assert [row["store"] for row in client.get(path, params={"store_status": missing_status}).json()["stores"]] == ["303"]
        assert client.get(path, params={"store_status": "Only 1–3 WOs remaining"}).json()["stores"][0]["store"] == "101"
        assert client.get(path, params={"store_status": "Work In Progress"}).json()["total"] == 0
        for period in ("Prior months", "Current month", "Future months"):
            assert client.get(path, params={"month": period}).status_code == 200
        with api_environment.begin() as connection:
            connection.exec_driver_sql("""
                UPDATE fp_member.equipment_reporting_work_orders
                SET technician = 'Second PMT', technician_key = 'second pmt' WHERE wo = 'WO-open'
            """)
        params = {"month": "2027-01-01", "technician": "Field Technician", "detail": "orders"}
        orders = client.get(path, params=params).json()["orders"]
        assert [(row["wo"], row["technician"]) for row in orders] == [("WO-open", "Second PMT")]
        mismatches = client.get(path, params={"store_status": "Assignment discrepancies"}).json()["stores"]
        assert [(row["store"], row["eligible_assigned"], row["eligible"]) for row in mismatches] == [("101", 0, 1)]
        assert client.get(path, params={**params, "month": "2027-02-01"}).json()["orders"] == []
        assert client.get(path, params={"detail": "orders"}).status_code == 400
        assert client.get(path, params={"asm": "unmatched"}).json()["total"] == 0
        assert client.get(path, params={"source": "2"}).status_code == 400
        assert client.get("/api/workspaces/4/equipment/1/planned").status_code == 403


def test_equipment_reference_import_validates_and_updates_cycle_source(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    path = "/api/workspaces/3/equipment/1/reference"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        params = {"name": "plan.csv", "kind": "schedule"}
        body = b"Store Number,Technician,Scheduled Month\n101,Reference PMT,2027-04-01\n"
        assert client.post(path, params=params, headers=headers,
                           content=body.replace(b"2027-04", b"2027-08")).status_code == 400
        result = client.post(path, params=params, headers=headers, content=body)
        assert result.status_code == 200
        preview = result.json()
        assert (preview["sheet"], preview["count"], preview["sample"][0]["store"]) == ("CSV", 1, "101")
        planned = "/api/workspaces/3/equipment/1/planned"
        assert "reference" not in [source["value"] for source in client.get(planned).json()["sources"]]
        confirmed = {**params, "confirm": "true", "sheet": "CSV", "digest": preview["digest"]}
        assert client.post(path, params=confirmed, headers=headers,
                           content=body.replace(b"101", b"202")).status_code == 409
        assert client.post(path.replace("/3/", "/4/"), params=confirmed, headers=headers, content=body).status_code == 403
        assert client.post(path, params=confirmed, headers=headers, content=body).json()["count"] == 1
        stores = client.get(planned, params={"source": "reference"}).json()["stores"]
        assert [(row["store"], row["scheduled_technician"]) for row in stores] == [("101", "Reference PMT")]
        org = b"Store Number,PMT,ASM,RSM,Area\n101,Org PMT,Area Manager,Regional Manager,Ohio\n"
        org_params = {"name": "org.csv", "kind": "organization"}
        org_preview = client.post(path, params=org_params, headers=headers, content=org).json()
        assert org_preview["sample"][0]["rsm"] == "Regional Manager"
        saved = client.post(path, params={**org_params, "confirm": "true", "digest": org_preview["digest"]},
                            headers=headers, content=org)
        assert saved.status_code == 200
    with api_environment.begin() as connection:
        rows = connection.execute(text("""
            select kind, cycle, rows from fp_member.equipment_reporting_references order by id
        """)).all()
        assert [(row.kind, row.cycle) for row in rows] == [("schedule", "2027 H1"), ("organization", "2027 H1")]
        assert rows[1].rows[0]["asm_key"] == "area manager"


def test_equipment_snapshot_comparison_scope_and_assignee_changes(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO fp_member.equipment_reporting_snapshots
                (cycle, scope_kind, scope_label, as_of, imported_by, filename, worksheet, fingerprint, row_count, validation, status)
            VALUES ('2027-H1', 'Full regional snapshot', 'Ohio', '2027-01-01', 'Fixture', 'older.xlsx', 'Data', 'older', 1, '{}', 'Validated'),
                   ('2027-H1', 'Full regional snapshot', 'Indiana', '2027-01-01', 'Fixture', 'other.xlsx', 'Data', 'other', 1, '{}', 'Validated');
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES (2, 'WO-complete', '101', '101', 'PM', 'Second PMT', 'second pmt', true,
                 'Area Manager', 'area manager', 'Regional Manager', 'Director', 'Accepted', 'Accepted',
                 'Bean-to-Cup', '', '', '', '', '', '', '');
        """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/equipment"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        assert client.get(base).json()[1]["file"] == "other.xlsx"
        path = base + "/1/compare/2"
        response = client.get(path)
        assert response.status_code == 200
        result = response.json()
        assert [row["completion"] for row in result["totals"]] == [0, 0.5]
        history = base + "/1/history"
        rows = client.get(history).json()
        assert [row["id"] for row in rows] == [1, 2]
        for row, original in zip(rows, reversed(result["totals"])):
            for key in ("total", "open", "eligible", "closed", "completion"):
                assert row[key] == original[key]
        assert len(client.get(base + "/2/history").json()) == 1
        assert client.get(history.replace("/3/", "/4/")).status_code == 403
        assert client.get(base + "/999/history").status_code == 404
        scoped = client.get(history, params={"technician": "Second PMT", "equipment": "Bean-to-Cup"}).json()
        assert [row["completion"] for row in scoped] == [None, 0]
        assert result["changed_assignees"] == 1
        assert (result["relationships_added"], result["relationships_absent"]) == (1, 1)
        assert (result["new_people"], result["missing_people"]) == (["field technician"], ["second pmt"])
        assert result["ranks"][0]["completion_rank_current"] == 1
        filtered = client.get(path, params={"technician": "Second PMT"}).json()
        assert [row["total"] for row in filtered["totals"]] == [1, 0]
        assert client.get(base + "/1/compare/3").status_code == 400
        assert client.get(base + "/2/compare/1").status_code == 400
        assert client.get(base + "/1/compare/999").status_code == 404
        assert client.get(path.replace("/3/", "/4/")).status_code == 403


def test_equipment_report_templates_preview_and_download(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/report"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        options = client.get(path).json()
        assert len(options["templates"]) == 11
        for template in options["templates"]:
            params = {"template": template, "technician": "Field Technician", "section": "All Work Orders"}
            response = client.get(path, params=params)
            assert response.status_code == 200, (template, response.text)
            assert response.json()["title"] == template
            assert response.json()["sections"]
        params = {"template": "Custom Report", "section": "All Work Orders", "scope": "Individual store", "store": "00101"}
        preview = client.get(path, params=params).json()
        assert {row["wo"] for row in preview["sections"][0]["rows"]} == {"WO-complete", "WO-open"}
        excel = client.get(path, params={**params, "format": "xlsx"})
        assert excel.status_code == 200
        workbook = load_workbook(BytesIO(excel.content), read_only=True)
        assert "All Work Orders" in workbook.sheetnames
        assert "WO-open" in {str(value) for row in workbook["All Work Orders"].values for value in row}
        pdf = client.get(path, params={**params, "format": "pdf"})
        assert pdf.status_code == 200
        assert pdf.content.startswith(b"%PDF") and pdf.content.rstrip().endswith(b"%%EOF")
        assert client.get(path, params={**params, "source": "none"}).status_code == 200
        assert client.get(path, params={**params, "section": "unknown"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        with api_environment.begin() as connection:
            connection.exec_driver_sql("""
                insert into fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
                select 1, 'Sample-'||n, '101', '101', 'PM', 'Second PMT', 'second pmt', true, 'Area Manager',
                  'area manager','Regional Manager','Director','Accepted','Accepted','Ice Maker','','','January','','','',''
                from generate_series(1,21) n
            """)
        assert client.get(path, params={**params, "format": "xlsx", "review": preview["review"]}).status_code == 409
        params = {"template": "Custom Report", "section": "All Work Orders", "overview_technician": "Second PMT"}
        first = client.get(path, params=params).json()
        assert first["row_count"] == 21 and len(first["sections"][0]["rows"]) == 20
        reviewed = {**params, "review": first["review"]}
        second = {**reviewed, "preview_section": "All Work Orders", "page": 2}
        last = client.get(path, params=second).json()
        assert {row["wo"] for row in first["sections"][0]["rows"] + last["rows"]} == {f"Sample-{n}" for n in range(1,22)}
        assert client.get(path, params={**second, "page": 3}).status_code == 400
        assert client.get(path, params={**second, "preview_section": "Team Performance"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=second).status_code == 403
        assert client.get(path, params={**reviewed, "format": "pdf"}).content.startswith(b"%PDF")
        book = load_workbook(BytesIO(client.get(path, params={**reviewed, "format": "xlsx"}).content), read_only=True)
        assert {cell for row in book.active.values for cell in row if str(cell).startswith("Sample-")} == {f"Sample-{n}" for n in range(1,22)}
        book.close()


def test_equipment_settings_persist_and_affect_report_calculations(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    root = "/api/workspaces/3/equipment"
    path = root + "/settings"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        before = client.get(path).json()
        assert before["values"]["completion_green"] == 90
        assert client.get(root + "/1").json()["totals"]["technicians"] == 1
        valid = {**before["values"], "completion_green": 85, "completion_yellow": 75, "completion_orange": 65,
                 "aliases": "Field Technician = Second PMT", "assignee_classifications": "Field Technician = Vendor",
                 "vendors": "Vendor A\nVendor B"}
        payload = {"revision": before["revision"], "values": valid}
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=payload).status_code == 403
        for key, value in [("completion_orange", 80), ("aliases", "invalid"), ("assignee_classifications", "Field Technician = Invalid")]:
            rejected = {**payload, "values": {**valid, key: value}}
            assert client.post(path, headers=headers, json=rejected).status_code == 400
        saved = client.post(path, headers=headers, json=payload)
        assert saved.status_code == 200
        assert client.post(path, headers=headers, json=payload).status_code == 409
        after = client.get(path).json()
        assert after["values"]["aliases"] == "field technician = second pmt"
        selected = client.get(root + "/1/planned", params={"overview_technician": "Second PMT"}).json()
        assert selected["applicable_pmts"] == ["Field Technician"] and selected["total"] == 1
        assert after["values"]["vendors"] == "Vendor A\nVendor B"
        report = client.get(root + "/1").json()
        assert report["thresholds"] == [.85, .75, .65]
        assert report["totals"]["technicians"] == 0
        assert report["totals"]["completion"] == .5
        planned = client.get(root + "/1/planned").json()
        assert planned["stores"][0]["other_assignee_wos"] == 2


def test_equipment_store_detail_and_quick_exports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/store"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        all_orders = client.get(path, params={"store": "00101"}).json()
        assert all_orders["number"] == "101"
        assert all_orders["location"]["current_pmt"] == "Field Technician"
        assert all_orders["schedule"][0]["scheduled_technician"] == "Field Technician"
        assert all_orders["totals"]["completion"] == .5
        scoped = client.get(path, params={"store": "101", "equipment": "Bean-to-Cup", "status": "Accepted"}).json()
        assert scoped["totals"]["eligible"] == scoped["schedule"][0]["eligible_assigned"] == 1
        assert scoped["schedule"][0]["assigned_completion"] == 0
        assert client.get(path, params={"store": "101", "status": "Cancelled"}).json()["total"] == 0
        assert {row["wo"] for row in all_orders["orders"]} == {"WO-complete", "WO-open"}
        params = {"store": "101", "mode": "open"}
        filtered = client.get(path, params=params).json()
        assert filtered["total"] == 1 and filtered["orders"][0]["wo"] == "WO-open"
        assert filtered["totals"]["total"] == 2
        for fmt in ("xlsx", "pdf"):
            assert client.get(path, params={**params, "format": fmt, "review": all_orders["parts"]["review"]}).status_code == 409
        params["review"] = filtered["parts"]["review"]
        excel = client.get(path, params={**params, "format": "xlsx"})
        workbook = load_workbook(BytesIO(excel.content), read_only=True)
        values = {str(value) for row in workbook["Work Orders"].values for value in row}
        assert "WO-open" in values and "WO-complete" not in values
        assert 'filename="equipment-store-101.xlsx"' in excel.headers["content-disposition"]
        pdf = client.get(path, params={**params, "format": "pdf"})
        assert pdf.content.startswith(b"%PDF") and pdf.content.rstrip().endswith(b"%%EOF")
        assert client.get(path, params={"store": "404"}).status_code == 404
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403


def test_equipment_outstanding_populations_and_quick_exports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES (1, 'WO-unscheduled', '202', '202', 'Ice maker PM', 'Second PMT', 'second pmt', true,
                 'Area Manager', 'area manager', 'Regional Manager', 'Director', 'Accepted', 'Accepted',
                 'Ice Maker', '', '', '', '', '', '', '');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/outstanding"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        default = client.get(path).json()
        assert default["totals"]["open"] == 1
        assert default["equipment"][0]["equipment"] == "Bean-to-Cup"
        assert default["orders"][0]["wo"] == "WO-open"
        assert client.get(path, params={"population": "All incomplete scheduled stores"}).json()["totals"]["open"] == 1
        params = {"population": "All outstanding work orders in reporting scope", "category": "Ice Maker",
                  "technician": "Second PMT", "measure": "Completion percentage"}
        expanded = client.get(path, params=params).json()
        assert expanded["totals"]["open"] == 2
        assert expanded["technicians"][0]["team_backlog_share"] == 1
        assert expanded["orders"][0]["wo"] == "WO-unscheduled"
        assert expanded["stores"] == ["202"]
        assert client.get(path, params={**params, "q": "no match"}).json()["stores"] == []
        assert client.get(path, params={**params, "q": "UNSCHE"}).json()["total"] == 1
        assert client.get(path, params={**params, "q": "WO-.*"}).json()["total"] == 0
        assert expanded["matrix"]["rows"][-1]["Bean-to-Cup"] == .5
        assert client.get(path, params={**params, "format": "xlsx", "review": default["parts"]["review"]}).status_code == 409
        params["review"] = expanded["parts"]["review"]
        assert client.get(path, params={"asm": "Unknown scope"}).json()["total"] == 0
        assert client.get(path, params={**params, "category": "Unknown category"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        workbook = load_workbook(BytesIO(client.get(path, params={**params, "format": "xlsx"}).content), read_only=True)
        assert workbook.sheetnames == ["Team Equipment Totals", "Outstanding Equipment by Techni", "Outstanding Work Orders"]
        values = {str(value) for row in workbook["Outstanding Work Orders"].values for value in row}
        assert "WO-unscheduled" in values and "WO-open" not in values
        pdf = client.get(path, params={**params, "format": "pdf"})
        assert pdf.content.startswith(b"%PDF") and pdf.content.rstrip().endswith(b"%%EOF")

        with api_environment.begin() as connection:
            connection.exec_driver_sql("""
                UPDATE fp_member.equipment_reporting_work_orders SET equipment='Bean-to-Cup' WHERE wo='WO-unscheduled';
                INSERT INTO fp_member.equipment_reporting_work_orders
                    (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                     director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
                SELECT snapshot_id, 'WO-extra', store, store_raw, description, technician, technician_key, is_person, asm,
                       asm_key, rsm, director, raw_status, status, equipment, priority, vendor, dispatched, al, ml,
                       regional_director, zone_vp FROM fp_member.equipment_reporting_work_orders WHERE wo='WO-open';
            """)
        ranking = {"population": params["population"], "sort": "Highest percentage outstanding"}
        ranked = client.get(path, params=ranking).json()
        assert [(row["technician"], row["open"]) for row in ranked["technicians"]] == [
            ("Second PMT", 1), ("Field Technician", 2)]
        assert client.get(path, params={**ranking, "q": "extra"}).json()["stores"] == ["101"]
        response = client.get(path, params={**ranking, "format": "xlsx", "review": ranked["parts"]["review"]})
        sheet = load_workbook(BytesIO(response.content), read_only=True)["Outstanding Equipment by Techni"]
        names = [cell for row in sheet.values for cell in row if cell in ("Second PMT", "Field Technician")]
        assert names == ["Second PMT", "Field Technician"]


def test_equipment_performance_comparison_cohorts_and_vendor_dispatch(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE public.app_users SET first_name = 'Area', last_name = 'Manager' WHERE id = 3;
            UPDATE fp_member.equipment_reporting_work_orders
            SET vendor = 'Vixxo Service', dispatched = 'January' WHERE wo = 'WO-open';
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES (1, 'WO-other-1', '202', '202', 'PM', 'Second PMT', 'second pmt', true,
                 'Other ASM', 'other asm', 'Other RSM', 'Other Director', 'Accepted', 'Accepted',
                 'Ice Maker', '', 'Outside Vendor', 'February', '', '', '', ''),
                   (1, 'WO-other-2', '202', '202', 'PM', 'Second PMT', 'second pmt', true,
                 'Other ASM', 'other asm', 'Other RSM', 'Other Director', 'Accepted', 'Accepted',
                 'Ice Maker', '', 'Outside Vendor', 'February', '', '', '', '');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/performance"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        result = client.get(path).json()
        assert result["benchmarks"]["completion"] == .25
        assert [(row["name"], row["completion_rank"]) for row in result["rows"]] == [("Area Manager", 1), ("Other ASM", 2)]
        assert result["rows"][0]["completion_difference_pp"] == 25
        assert result["rows"][0]["closed_share"] == .5
        assert "My RSM group" in result["populations"]
        own = client.get(path, params={"group": "Technician", "cohort": "My RSM group"}).json()
        assert own["rows"][0]["name"] == "Field Technician"
        assert own["total"] == 1
        rsm = client.get(path, params={"group": "Director / RSM Group", "cohort": "Selected RSM", "rsm": "Other RSM"}).json()
        assert rsm["rows"][0]["name"] == "Other Director · Other RSM"
        assert rsm["benchmarks"]["completion"] == .25
        vendor = client.get(path, params={"vendor": "Vixxo Service", "dispatched": "January",
                                          "dimension": "technician", "status": "Accepted"}).json()
        assert vendor["vendors"][0]["configured_list_status"] == "On configured list"
        assert vendor["dispatch"] == [{"technician": "Field Technician", "dispatched": "January", "open": 1}]
        assert vendor["benchmarks"]["completion"] == 0
        assert client.get(path, params={"group": "Unknown"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/")).status_code == 403


def test_equipment_hierarchy_rollup_and_operational_priorities(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.equipment_reporting_snapshots SET as_of = '2027-02-15' WHERE id = 1;
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES (1, 'WO-other-director', '404', '404', 'PM', 'Second PMT', 'second pmt', true,
                 'Other ASM', 'other asm', 'Regional Manager', 'Other Director', 'Accepted', 'Accepted',
                 'Bean-to-Cup', '', '', '', '', '', '', '');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        full = client.get(path).json()
        directors = {row["director"]: row for row in full["hierarchy"]["directors"]}
        assert full["my_team"] is None
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update public.app_users set first_name='Other', last_name='ASM' where id=3")
        assert directors["Director"]["completion"] == .5
        assert full["hierarchy"]["grand"][0]["completion"] == pytest.approx(1/3)
        assert directors["Other Director"]["completion"] == 0
        pairs = {(row["director"], row["rsm"]) for row in full["hierarchy"]["rsms"]}
        assert pairs == {("Director", "Regional Manager"), ("Other Director", "Regional Manager")}
        scoped = client.get(path, params={"director": "Other Director", "rsm": "Regional Manager", "asm": "Other ASM",
                                          "order_scope": "open", "order_technician": "Second PMT"}).json()
        assert scoped["totals"]["eligible"] == 1
        assert scoped["my_team"] == "Other ASM"
        assert scoped["benchmarks"]["eligible"] == 3
        assert scoped["benchmarks"]["completion"] == pytest.approx(1/3)
        assert scoped["asm_rank"]["completion_rank"] == 2
        assert scoped["insight"]["points"] == pytest.approx(-100/3)
        assert [row["completion"] for row in scoped["comparisons"]] == [0, 0, 0, pytest.approx(1/3)]
        selected = client.get(path, params={"technician": "Field Technician", "status": "Accepted"}).json()
        assert selected["totals"]["total"] == 1 and selected["benchmarks"]["total"] == 2
        assert selected["population"] == {"director": 1, "rsm": 1, "technician_key": 1}
        assert selected["filters"]["status"] == ["Accepted", "Closed Complete"]
        assert client.get(path, params={"asm": "Other ASM", "status": "Cancelled"}).json()["asm_rank"] is None
        assert client.get(path + "/team", params={"status": "Closed Complete"}).json()["workload"][0]["accepted"] == 0
        assert client.get(path + "/planned", params={"status": "Accepted"}).json()["stores"][0]["closed"] == 0
        assert scoped["criteria"] == {"heavy": 1.15, "low": .85, "gap": .03}
        assert [row["wo"] for row in scoped["orders"]] == ["WO-other-director"]
        scoped = client.get(path, params={"director": "Director", "asm": "Unknown"}).json()
        assert scoped["totals"]["total"] == 0
        assert scoped["hierarchy"]["asms"][0]["asm"] == "Area Manager"
        planned = path + "/planned"
        priority = client.get(planned, params={"priority": "Prior-month incomplete"}).json()
        assert priority["priorities"] == {"Prior-month incomplete": 1, "Partially complete": 1,
                                          "One to three remaining": 1, "Missing reporting data": 0,
                                          "Assignment discrepancies": 0}
        assert priority["frequently_unfinished"] == ["Bean-to-Cup"]
        assert [row["store"] for row in priority["stores"]] == ["101"]
        coverage = client.get(planned).json()["coverage"]
        subset = client.get(path, params={"asm": "Area Manager"}).json()
        outstanding = client.get(path + "/outstanding").json()
        assert client.get(planned, params={"priority": "Missing reporting data"}).json()["total"] == 0
        assert client.get(planned, params={"priority": "Unknown"}).status_code == 400
        assert client.get(planned.replace("/3/", "/4/")).status_code == 403

    from streamlit.testing.v1 import AppTest
    from src import equipment_reporting_ui as legacy

    scoped_db = create_engine(api_environment.url, connect_args={"options": "-csearch_path=fp_member"})
    monkeypatch.setattr(legacy, "can_edit_current_scope", lambda: True)
    monkeypatch.setattr(legacy, "authenticated_user_id", lambda: 3)
    monkeypatch.setattr(legacy, "effective_account_slug", lambda: "member")
    monkeypatch.setattr(legacy, "can_access_account_slug", lambda slug: slug == "member")
    monkeypatch.setattr(legacy, "current_account_schema", lambda: "fp_member")
    monkeypatch.setattr(legacy.db, "get_database_url", lambda: "fixture")
    monkeypatch.setattr(legacy.db, "get_engine", lambda *args, **kwargs: scoped_db)
    app = AppTest.from_string(
        "from src.equipment_reporting_ui import render_equipment_reporting\nrender_equipment_reporting()",
        default_timeout=60,
    )
    app.session_state["authenticated"] = True
    app.session_state["user_id"] = 3
    app.session_state["account_slug"] = "member"

    def metric(name):
        return next(row.value for row in app.metric if row.label == name)

    def compare_overview(result):
        assert not app.exception and not app.error
        for label, field in [("Total WOs", "total"), ("Closed Complete", "closed"),
                             ("Outstanding WOs", "open"), ("Unique stores", "stores")]:
            assert int(metric(label)) == result["totals"][field]
        assert metric("Completion") == f"{result['totals']['completion']:.1%}"
        assert int(metric("Grand total")) == result["hierarchy"]["grand"][0]["total"]

    legacy.cached_orders.clear()
    try:
        app.run()
        compare_overview(full)
        next(widget for widget in app.selectbox if widget.label == "ASM").set_value("Area Manager").run()
        compare_overview(subset)
        next(widget for widget in app.button if widget.label == "Back to All Teams").click().run()
        compare_overview(full)
        for section in legacy.SECTIONS[1:]:
            app.radio[0].set_value(section).run()
            assert not app.exception and not app.error, section
            if section == "Schedule & Store Progress":
                for key, value in coverage.items():
                    if key != "unscheduled_reporting_stores":
                        assert int(metric(key.replace("_", " ").capitalize())) == value
            if section == "Incomplete Stores & Work Orders":
                assert int(metric("Team outstanding equipment WOs")) == outstanding["totals"]["open"]
    finally:
        legacy.cached_orders.clear()
        scoped_db.dispose()


def test_work_order_export_parts_are_complete_and_consistent(api_environment, monkeypatch):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src import react_workflows
    from src.react_api import create_app

    monkeypatch.setattr(react_workflows, "WORK_ORDER_EXPORT_SIZE", 2)
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, original_status, normalized_status, duration_status,
                 category, subcategory, first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            select 'member', 'part-' || i, '101', 'Canceled', 'Canceled', 'Below Expected Range',
                   'Pump', i::text, now(), now(), true, now(), now()
              from generate_series(1, 5) i
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        for filters in [{"q": "part-"}, {"analysis": "cancellations"}, {"analysis": "duration"},
                        {"analysis": "category", "analysis_category": "Pump"}]:
            preview = dict(filters)
            if filters.get("analysis") == "category":
                preview.update(analysis_subcategory="2")
            parts = client.get(path, params=preview).json()["export_parts"]
            assert parts["total"] == 5 and parts["size"] == 2
            params = dict(filters, format="xlsx", version=parts["version"])
            assert client.get(path, params=params).status_code == 400
            orders = []
            for index in (1, 2, 3):
                response = client.get(path, params=dict(params, part=index))
                assert f"_part_{index}.xlsx" in response.headers["content-disposition"]
                rows = list(load_workbook(BytesIO(response.content), read_only=True)["Report"].values)
                orders.extend(row[0] for row in rows[1:])
            assert orders == [f"part-{i}" for i in range(5, 0, -1)]
        assert client.get(path, params=dict(params, part=4)).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=dict(params, part=1)).status_code == 403
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update fp_member.pm_work_order_snapshots set priority='High'")
        assert client.get(path, params=dict(params, part=2)).status_code == 400


def test_work_order_status_source_precedence_and_pagination(api_environment):
    from time import perf_counter
    from src import react_workflows as workflows
    from src.pm_work_order_analytics import normalize_status

    labels = ["Closed - Cancelled", "ON   SITE", "Working", "Pending", "Complete", "Review"]
    with api_environment.begin() as connection:
        connection.execute(text("""
            insert into fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, original_status, normalized_status,
                 first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            select 'member', 'generated-' || i, '202.0', label, 'Stale', now(), now(), true, now(), now()
              from unnest(cast(:labels as text[])) with ordinality t(label, n)
              cross join lateral generate_series(1000*n, 1000*n+999) i
        """), {"labels": labels})
    with workflows.workspace_session(api_environment, "fp_member") as session:
        started = perf_counter()
        data = workflows.work_order_register(session, "member", "generated-", 2)
        print("6,001 work orders, filtered register seconds", round(perf_counter() - started, 3))
        assert data["total"] == 6000 and len(data["rows"]) == 25
        assert {row["store_number"] for row in data["rows"]} == {"202"}
        assert {row["status"]: row["total"] for row in data["statuses"]} == {
            status: sum(normalize_status(label) == status for label in labels) * 1000
            for status in map(normalize_status, labels)
        }
        assert session.scalar(text("select count(*) from pm_work_order_snapshots where normalized_status='Stale'")) == 6000


def test_work_order_explorer_filters_and_workspace_isolation(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.work_order_detail import DETAIL_COLUMNS

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.pm_work_order_snapshots
            set pm_technician = 'Field Technician', work_type = 'PM', priority = 'High',
                close_notes = 'Pump inspection', created_at_source = '2027-01-31 23:59',
                short_description = '=1+1', actual_work_duration_minutes = 75,
                category = 'Equipment', subcategory = 'Pump', line_of_service = 'Maintenance'
            where work_order_id = 'WO-member'
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        params = {"work_type_group": "Planned Maintenance", "pm_technician": "Field Technician",
                  "short_description": "inspection", "created_end": "2027-01-31", "size": "50"}
        response = client.get(path, params=params)
        assert response.status_code == 200
        result = response.json()
        assert result["page_size"] == 50 and result["total"] == 1
        assert result["facets"]["priority"] == ["High"]
        assert result["rows"][0]["work_order_id"] == "WO-member"
        assert result["rows"][0]["close_notes"] == "Pump inspection"
        assert result["rows"][0]["present_in_latest_upload"] is True
        assert result["rows"][0]["first_seen_at"] and result["rows"][0]["last_seen_at"]
        assert result["rows"][0]["duration_display"] == "1 hr 15 min"
        assert result["rows"][0]["duration_minutes_display"] == 75
        assert result["work_types"] == [{"pm_technician": "Field Technician", "work_type_group": "Planned Maintenance", "total": 1}]
        assert result["overview"] == {"total": 1, "closed_latest": 0, "duration_flags": 0}
        technician_filters = {"analysis": "technician", "analysis_technician": "Field Technician"}
        technician = client.get(path, params=technician_filters).json()
        assert technician["total"] == 1 and technician["summary"][0]["planned"] == 1
        assert technician["outcomes"] == [{"pm_technician": "Field Technician", "normalized_status": "Open", "count": 1}]
        assert technician["summary"][0]["completion_rate"] == "0.0%"
        assert technician["summary"][0]["median_duration_display"] == "1 hr 15 min"
        assert technician["rows"][0]["duration_display"] == "1 hr 15 min"
        empty = client.get(path, params={**technician_filters, "analysis_technician": "Absent"}).json()
        assert empty["total"] == 0 and empty["outcomes"] == []
        tech_export = client.get(path, params={**technician_filters, "format": "xlsx"})
        assert "pm_work_order_technician_summary.xlsx" in tech_export.headers["content-disposition"]
        tech_rows = list(load_workbook(BytesIO(tech_export.content), read_only=True)["Report"].values)
        assert tech_rows[1][0] == "Field Technician" and tech_rows[1][tech_rows[0].index("avg_duration")] == 75
        category_filters = {"analysis": "category", "analysis_category": "Equipment", "analysis_subcategory": "Pump"}
        category = client.get(path, params=category_filters).json()
        assert category["services"] == [{"name": "Maintenance", "status": "Open", "total": 1}]
        assert category["summary"][0]["technicians"] == 1
        assert category["rows"][0]["work_order_id"] == "WO-member"
        assert category["rows"][0]["duration_display"] == "1 hr 15 min"
        assert category["rows"][0]["close_notes"] == "Pump inspection"
        assert client.get(path, params={**category_filters, "analysis_mode": "Corrective"}).json()["total"] == 0
        category_download = client.get(path, params={**category_filters, "format": "xlsx"})
        assert "pm_work_order_category_detail.xlsx" in category_download.headers["content-disposition"]
        diagnostics = client.get(path, params={"format": "diagnostics"})
        assert diagnostics.status_code == 200
        diagnostics_rows = list(load_workbook(BytesIO(diagnostics.content), read_only=True)["Report"].values)
        assert diagnostics_rows == [("status", "normalized_status", "Count"), (None, "Open", 1)]
        assert client.get(path, params={**params, "created_end": "2027-01-30"}).json()["total"] == 0
        assert client.get(path, params={"created_start": "2027-02-01", "created_end": "2027-01-30"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        with api_environment.begin() as connection:
            connection.exec_driver_sql("""
                insert into fp_member.pm_work_order_snapshots
                    (workspace_key, work_order_id, pm_technician, work_type, close_notes, created_at_source,
                     first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
                select 'member', 'WO-fixture-' || n, 'Field Technician', 'PM', 'Pump inspection', '2027-01-01',
                    now(), now(), true, now(), now() from generate_series(1, 52) as n
            """)
        export = client.get(path, params={**params, "page": 2, "format": "xlsx"})
        assert export.status_code == 200
        sheet = load_workbook(BytesIO(export.content), read_only=True)["Report"]
        header, member, *remaining = list(sheet.rows)
        assert [cell.value for cell in header] == DETAIL_COLUMNS
        assert len(remaining) == 52 and member[0].value == "WO-member"
        description = member[DETAIL_COLUMNS.index("short_description")]
        assert description.value == "=1+1" and description.data_type == "s"
        assert member[DETAIL_COLUMNS.index("duration_display")].value == "1 hr 15 min"
        assert client.get(path.replace("/3/", "/4/"), params={"format": "xlsx"}).status_code == 403


def test_work_order_overview_matches_legacy_and_enforces_roles(api_environment, monkeypatch):
    import streamlit as st
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import pm_work_order_analytics as legacy, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.pm_work_order_snapshots
            SET original_status = 'Accepted', normalized_status = 'Other', duration_status = 'Above Expected Range',
                pm_technician = 'Field Technician', category = 'Equipment', subcategory = 'Pump',
                line_of_service = 'Maintenance', work_type = 'PM', actual_work_duration_minutes = 75, expected_max_minutes = 60
            WHERE work_order_id = 'WO-member';
            INSERT INTO fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, original_status, normalized_status, duration_status,
                 first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            VALUES ('member', 'WO-missing-duration', '101', 'Closed Complete', 'Completed', 'Missing Duration',
                    now(), now(), true, now(), now()),
                   ('member', 'WO-canceled-a', '101', 'Canceled', 'Canceled', 'No Rule Configured',
                    now(), now(), true, now(), now()),
                   ('member', 'WO-canceled-b', '101.0', 'Closed - Cancelled', 'Completed', 'No Rule Configured',
                    now(), now(), true, now(), now());
        """)
    monkeypatch.setattr(legacy, "ensure_analytics_ready", lambda: None)
    monkeypatch.setattr(legacy, "workspace_key", lambda: "member")
    monkeypatch.setattr(legacy, "analytics_session", lambda *_: workspace_session(api_environment, "fp_member"))
    for name in ("apply_theme", "sidebar_nav", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda script="app.py": None)
    monkeypatch.setattr(utils, "require_login", lambda: True)
    monkeypatch.setattr(utils, "metric_help_card", lambda label, value, _: st.metric(label, value))
    legacy_file = Path(__file__).resolve().parents[1] / "pages/19_PM_Work_Order_Analytics.py"
    legacy_page = AppTest.from_file(legacy_file, default_timeout=30).run()
    assert not legacy_page.exception, [exception.message for exception in legacy_page.exception]
    legacy_metrics = {metric.label: int(metric.value.replace(",", "")) for metric in legacy_page.metric
                      if metric.label in {"Total Work Orders", "Open", "Completed", "Duration Flags"}}
    assert legacy_metrics == {"Total Work Orders": 4, "Open": 1, "Completed": 1, "Duration Flags": 1}
    legacy_page.button(key="view_open").click().run()
    assert not legacy_page.exception
    assert legacy_page.session_state["pm_wo_filters"]["normalized_status"] == "Open"
    active_tables = [item.value for item in legacy_page.dataframe if "work_order_id" in item.value.columns]
    assert active_tables and active_tables[0]["work_order_id"].tolist() == ["WO-member"]
    legacy_summary = next(item.value for item in legacy_page.dataframe if "median_duration_display" in item.value.columns)
    assert legacy_summary.iloc[0]["median_duration_display"] == "1 hr 15 min"
    legacy_page.button(key="pm_wo_clear_filters").click().run()
    assert not legacy_page.session_state["pm_wo_filters"]
    next(widget for widget in legacy_page.selectbox if widget.label == "Drill into Category").select("Equipment").run()
    next(widget for widget in legacy_page.selectbox if widget.label == "Optional Subcategory Drill-Down").select("Pump").run()
    assert not legacy_page.exception
    legacy_category = next(item.value for item in legacy_page.dataframe if "technician_count" in item.value.columns)
    assert legacy_category.iloc[0]["line_of_service"] == "Maintenance"
    legacy_duration = next(item.value for item in legacy_page.dataframe if "expected_max_minutes" in item.value.columns)
    assert legacy_duration["work_order_id"].tolist() == ["WO-member"]
    next(widget for widget in legacy_page.number_input if widget.label == "Repeat cancellation threshold").set_value(2)
    next(widget for widget in legacy_page.button if widget.label == "Apply Cancellation Filters").click().run()
    assert not legacy_page.exception
    legacy_cancellations = {metric.label: int(metric.value) for metric in legacy_page.metric
                            if metric.label in {"Canceled Work Orders", "Repeat Cancellation Stores"}}
    assert legacy_cancellations == {"Canceled Work Orders": 2, "Repeat Cancellation Stores": 1}

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders"
    routes = ("", "/history", "/changes", "/duration-rules", "/schema")
    for identifier, expected_other in (("member", 403), ("manager", 403), ("admin", 200)):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.get(path).status_code == 401
            assert client.post("/api/login", headers={"Origin": origin},
                               json={"identifier": identifier, "password": "test-password"}).status_code == 200
            for suffix in routes:
                assert client.get(path + suffix).status_code == 200
                assert client.get(path.replace("/3/", "/4/") + suffix).status_code == expected_other
            react = client.get(path).json()
            diagnostic = client.get(path + "/schema").json()
            assert diagnostic["total"] == legacy_metrics["Total Work Orders"]
            assert diagnostic["missing_required"] == diagnostic["missing_optional"] == []
            assert diagnostic["duplicate_columns"] == []
            legacy_schema = next(item.value for item in legacy_page.dataframe if "dtype" in item.value.columns)
            assert [row["column"] for row in diagnostic["columns"]] == legacy_schema["column"].tolist()
            assert [row["report_type"] for row in diagnostic["columns"]] == legacy_schema["dtype"].tolist()
            assert {row["column"] for row in diagnostic["columns"]} >= {"status", "created_at", "duration_display"}
            assert react["overview"]["total"] == legacy_metrics["Total Work Orders"]
            assert react["overview"]["duration_flags"] == legacy_metrics["Duration Flags"]
            assert {row["status"]: row["total"] for row in react["statuses"]} == {"Open": 1, "Completed": 1, "Canceled": 2}
            filtered = client.get(path, params={"normalized_status": "Open"}).json()
            assert [row["work_order_id"] for row in filtered["rows"]] == active_tables[0]["work_order_id"].tolist()
            assert filtered["statuses"] == [{"status": "Open", "total": 1}]
            assert filtered["snapshot_statuses"] == react["snapshot_statuses"]
            tech = client.get(path, params={"normalized_status": "Open", "analysis": "technician"}).json()
            assert tech["summary"][0]["median_duration_display"] == legacy_summary.iloc[0]["median_duration_display"]
            category = client.get(path, params={"analysis": "category", "analysis_mode": "Planned Maintenance",
                                                "analysis_category": "Equipment", "analysis_subcategory": "Pump"}).json()
            assert category["services"][0]["name"] == legacy_category.iloc[0]["line_of_service"]
            assert category["services"][0]["total"] == int(legacy_category.iloc[0]["total"])
            duration = client.get(path, params={"analysis": "duration"}).json()
            assert [row["work_order_id"] for row in duration["rows"]] == legacy_duration["work_order_id"].tolist()
            assert duration["rows"][0]["expected_max_minutes"] == legacy_duration.iloc[0]["expected_max_minutes"]
            cancellations = client.get(path, params={"analysis": "cancellations", "repeat_threshold": 2}).json()
            assert cancellations["total"] == legacy_cancellations["Canceled Work Orders"]
            assert cancellations["repeat_total"] == legacy_cancellations["Repeat Cancellation Stores"]
            assert "pm_work_order_filtered_overview.xlsx" in client.get(path, params={"format": "overview"}).headers["content-disposition"]
            assert "pm_work_order_active_filter_detail.xlsx" in client.get(path, params={"format": "active"}).headers["content-disposition"]

    # A separate process recorded a new upload. The comparison page must refresh without a cache clear.
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.pm_work_order_upload_runs
                (workspace_key, uploaded_at, original_filename, validation_status, created_at, updated_at)
            values ('member', now(), 'next.xlsx', 'Validated', now(), now());
            update fp_member.pm_work_order_snapshots set normalized_status='Completed', original_status='Closed Complete'
            where workspace_key='member' and work_order_id='WO-member';
        """)
    legacy_page.run()
    assert not legacy_page.exception
    assert next(metric.value for metric in legacy_page.metric if metric.label == 'Completed') == '2'


def test_managed_site_visits_matches_streamlit_scope_and_totals(api_environment, monkeypatch, tmp_path):
    import sqlite3
    import pandas as pd
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import exports, manager_rollup, utils
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.site_visits (store_id, visit_date, scheduled_date, status, next_action, created_at, updated_at)
            values (1, current_date, current_date, 'Completed', 'Check awning', now(), now()),
                   (1, null, current_date, 'Planned', null, now(), now()),
                   (1, current_date - interval '1 year', null, 'Completed', 'Previous year', now(), now());
            insert into fp_outside.site_visits (store_id, scheduled_date, status, next_action, created_at, updated_at)
            values (1, current_date, 'Planned', 'Outside workspace', now(), now());
        """)
        accounts = pd.read_sql_query("select * from public.app_users", connection).to_dict("records")
        for slug in ("member", "outside"):
            with sqlite3.connect(tmp_path / f"{slug}.db") as legacy_db:
                pd.read_sql_query(f"select * from fp_{slug}.stores", connection).to_sql("stores", legacy_db, index=False)
                pd.read_sql_query(f"select *, next_action as followup_needed from fp_{slug}.site_visits", connection).to_sql(
                    "site_visits", legacy_db, index=False,
                )
    for account in accounts:
        if pd.isna(account["manager_user_id"]):
            account["manager_user_id"] = None
    by_name = {account["username"]: account for account in accounts}
    monkeypatch.setattr(manager_rollup, "list_app_users", lambda: accounts)
    monkeypatch.setattr(manager_rollup, "account_db_path", lambda slug: tmp_path / f"{slug}.db")
    monkeypatch.setattr(manager_rollup, "using_hosted_database", lambda: False)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: True)
    for name in ("apply_theme", "sidebar_nav", "page_header"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    captured = {}
    monkeypatch.setattr(exports, "download_table", lambda frame, label: captured.update({label: frame.copy()}))
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    route = "/api/managed-site-visits"
    for username in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": username, "password": "test-password"}).is_success
            response = client.get(route, params={"workspace": 4})
            if username == "member":
                assert response.status_code == 403
                assert client.get(route, params={"format": "xlsx"}).status_code == 403
                continue
            assert response.is_success
            data = response.json()
            visible = ["manager", "member"] if username == "manager" else ["admin", "manager", "member", "outside"]
            monkeypatch.setattr(manager_rollup, "accessible_accounts_for_current_user",
                                lambda: [by_name[name].copy() for name in visible])
            monkeypatch.setattr(utils, "effective_rollup_user_id", lambda: by_name[username]["id"])
            legacy = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/11_Site_Visits.py")).run()
            assert not legacy.exception
            totals = data["totals"]
            assert {metric.label: int(metric.value) for metric in legacy.metric} == {
                "Managed Areas": totals["areas"], "Active Stores": totals["active_stores"],
                "Completed Visits YTD": totals["completed"], "Planned Visits": totals["planned"],
            }
            assert totals["completed"] == 1 and totals["planned"] == (2 if username == "admin" else 1)
            assert client.get(route, params={"q": "Check awning"}).json()["total"] == 1
            report = client.get(route, params={"format": "xlsx"})
            table = list(load_workbook(BytesIO(report.content), read_only=True)["Report"].values)
            original = captured["manager_rollup_site_visits"]
            assert table[0] == tuple(original.columns)
            details = ["Managed Area", "store_number", "status", "followup_needed"]
            indices = [table[0].index(field) for field in details]
            legacy_table = list(load_workbook(BytesIO(exports.excel_bytes(original)), read_only=True)["Report"].values)
            assert {tuple(row[i] for i in indices) for row in table[1:]} == {
                tuple(row[i] for i in indices) for row in legacy_table[1:]
            }
            csv = client.get(route, params={"format": "csv"}).content
            assert b"Previous year" not in csv and (b"Outside workspace" in csv) == (username == "admin")
            assert client.post(route, headers=headers, json={}).status_code == 405


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_team_drawing_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.teams set city='Dallas', state='TX';
            update fp_member.stores set city='Dallas', state='TX', latitude=32.78, longitude=-96.8;
            insert into fp_member.teams(team_name,team_type,city,state,active,created_at,updated_at)
            values ('Southern team','Brand Enhancement','Houston','TX',true,now(),now());
        """)
    run_browser_workflow(monkeypatch, "team_drawing.cjs")
    with api_environment.connect() as conn:
        assert conn.execute(text("""select assigned_pmt_employee_id, assigned_brand_team_id, assigned_calibration_employee_id
            from fp_member.stores""")).one() == (1,1,None)
        assert conn.scalar(text("select count(*) from fp_member.map_areas where active and team_id=1")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_map_completion_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "map_completion.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("""select count(*) from fp_member.bet_service_completions
            where source='Map entry' and active is false""")) == 3
        assert conn.execute(text("""select assigned_pmt_employee_id, assigned_brand_team_id, assigned_calibration_employee_id
            from fp_member.stores""")).one() == (1,1,None)
        assert conn.scalar(text("select count(*) from fp_member.schedule_items where status='Scheduled'")) == 1


def test_bet_tracker_uses_existing_assignments_and_preserves_completion_history(api_environment, monkeypatch):
    from contextlib import contextmanager

    import streamlit as st
    from starlette.testclient import TestClient
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.testing.v1 import AppTest
    from src import bet_service_map, bet_service_store, utils
    from src.bet_services import ServiceActor, working_today
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/bet-services"
    today = working_today()
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.map_areas (area_name, area_type, team_id, geometry_json, color, active, created_at, updated_at)
            values ('BET fixture boundary', 'Brand Enhancement', 1,
              '{"type":"Polygon","coordinates":[[[-83,40],[-82,40],[-82,41],[-83,40]]]}',
              '#2563eb', true, now(), now())
        """)
        connection.execute(text("update fp_member.stores set address = :address where id = 1"),
                           {"address": "Fixture ` ${label} <address>"})
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        response = client.get(base)
        assert response.is_success, response.text
        data = response.json()
        assert data["totals"]["expected_services"] == 2
        assert data["teams"][0]["owner_label"] == "Existing BET team"
        assert client.get(base.replace("/3/", "/4/")).status_code == 403
        payload = {"store_id": 1, "year": today.year, "date": today.isoformat(), "services": ["power_washing"], "source": "map",
                   "work_order_number": "WO-BET-1", "notes": "Fixture pressure wash"}
        assert client.post(base, headers=headers, json={**payload, "override": True, "override_reason": "Fixture"}).status_code == 403
        saved = client.post(base, headers=headers, json=payload)
        assert saved.is_success, saved.text
        completion = saved.json()["created"][0]
        assert client.post(base, headers=headers, json=payload).json() == {"created": []}
        data = client.get(base).json()
        assert data["totals"]["power_washing_applicable_completed"] == 1
        assert data["stores"][0]["power_washing_credited_to"] == "Existing BET team"
        assert data["corrections"][0]["id"] == completion
        drill = {"view": "overview-stores", "group": "teams", "owner": "team:1", "status": "Power Wash Only"}
        rows = client.get(base, params=drill).json()["stores"]
        assert rows[0]["Store"] == "101" and rows[0]["Power Wash Status"] == "Completed"
        assert client.get(base, params={**drill, "group": "technicians"}).json()["stores"] == rows
        assert client.get(base, params={**drill, "status": "Both Complete"}).json()["stores"] == []
        assert client.get(base, params={**drill, "owner": "team:999"}).json()["stores"] == []
        map_filters = {"view": "map", "owner": "team:1", "mode": "Power Washing", "status": "Power Wash Only", "q": "101"}
        map_result = client.get(base, params=map_filters).json()
        assert map_result["stores"][0]["completion_color"] == "#16a34a"
        assert map_result["stores"][0]["assignment_color"] == "#16a34a"
        assert map_result["areas"][0]["geometry"]["type"] == "Polygon"
        assert client.get(base, params={**map_filters, "status": "Both Complete"}).json()["stores"] == []
        assert client.get(base.replace("/3/", "/4/"), params=map_filters).status_code == 403
        exported = client.get(base, params={**map_filters, "format": "html"})
        assert exported.is_success, exported.text
        assert exported.headers["content-disposition"] == f'attachment; filename="bet_service_map_{today.year}.html"'
        assert "BET fixture boundary" in exported.text and "tile.openstreetmap.org" in exported.text
        assert "&#36;{label}" in exported.text and "${label}" not in exported.text
        assert client.get(base, params={**map_filters, "q": "no matches", "format": "html"}).status_code == 400
        assert client.get(base.replace("/3/", "/4/"), params={**map_filters, "format": "html"}).status_code == 403
        void = {"completion_id": completion, "reason": "Wrong date", "confirmed": True}
        assert client.post(base, headers=headers, json={**void, "confirmed": False}).status_code == 400
        assert client.post(base, headers=headers, json=void).json() == {"voided": True}
        assert client.get(base).json()["totals"]["power_washing_applicable_completed"] == 0
        filters = {"view": "history", "period": "Today", "q": "101"}
        history = client.get(base, params=filters).json()
        assert history["audit"][0]["Entry Status"] == "Voided"
        assert history["audit"][0]["Correction Reason"] == "Wrong date"
        assert history["audit"][0]["Source"] == "Map entry"
        assert history["productivity"] == []
        assert client.get(base, params={**filters, "voided": "false"}).json()["audit"] == []
        csv = client.get(base, params={**filters, "format": "history"})
        assert b"Wrong date" in csv.content and b"WO-BET-1" in csv.content
        assert b"Still Needed" in client.get(base, params={**filters, "format": "status"}).content
        assert client.get(base, params={**filters, "period": "Custom Date Range", "start": today.isoformat(),
                                       "end": "2000-01-01"}).status_code == 400
        assert client.get(base.replace("/3/", "/4/"), params={**filters, "format": "history"}).status_code == 403
    with api_environment.connect() as connection:
        entry = connection.execute(text("select active, void_reason from fp_member.bet_service_completions")).one()
        assert tuple(entry) == (False, "Wrong date")
        assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id = 1")) == 1
        assert connection.scalar(text("select count(*) from fp_member.schedule_items")) == 1
    for username in ("manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": username, "password": "test-password"}).is_success
            save = client.post(base, headers=headers, json={**payload, "services": ["lot_striping"], "override": True,
                                                           "team_id": 1, "override_reason": "Verified team credit"})
            assert save.is_success and len(save.json()["created"]) == (1 if username == "manager" else 0)
            rows = client.get(base, params={"view": "history", "historical_service": "lot_striping",
                                            "credit": "Existing BET team"}).json()["audit"]
            assert rows[0]["Entered By"] == "manager Sample"

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_member") as transaction:
            yield transaction
            transaction.commit()

    monkeypatch.setattr(bet_service_store, "bet_service_session", legacy_session)
    monkeypatch.setattr(bet_service_store, "current_service_actor", lambda: ServiceActor(3, "member Sample", "User"))
    monkeypatch.setattr(utils, "require_login", lambda: True)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(DeltaGenerator, "page_link", lambda *args, **kwargs: None)
    monkeypatch.setattr(bet_service_map, "st_folium", lambda *args, **kwargs: {})
    downloads = {}
    monkeypatch.setattr(st, "download_button", lambda label, data, **kwargs: downloads.update({kwargs["file_name"]: data}))
    legacy_path = Path(__file__).resolve().parents[1] / "pages/21_BET_Service_Tracker.py"
    legacy = AppTest.from_file(str(legacy_path), default_timeout=30).run()
    assert not legacy.exception
    legacy.text_input(key="bet_store_search").set_value("101").run()
    assert not legacy.exception
    checkbox = next(control for control in legacy.checkbox if control.label == "Power Washing Completed" and "_search_" in control.key)
    checkbox.check()
    next(button for button in legacy.button if button.label == "Save Service Completion").click().run()
    assert not legacy.exception
    metrics = {metric.label: metric.value for metric in legacy.metric}
    assert metrics["Power Washing"] == metrics["Lot Striping"] == "1 / 1"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        totals = client.get(base).json()["totals"]
        assert f"{totals['power_washing_applicable_completed']} / {totals['power_washing_expected']}" == metrics["Power Washing"]
        assert int(metrics["Total Services Completed"]) == totals["total_services_completed"] == 2
        for kind in ("status", "history"):
            response = client.get(base, params={"view": "history", "format": kind})
            assert response.content == downloads[f"bet_service_{kind}_{today.year}.csv"].encode()
        legacy_map = downloads[f"bet_service_map_{today.year}.html"]
        react_map = client.get(base, params={"view": "map", "format": "html"}).content
        for marker in (b"BET fixture boundary", b"Store 101", b"Green ring = Both services completed"):
            assert marker in legacy_map and marker in react_map


def test_landscaping_filtered_map_and_exports_match_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    import pandas as pd
    import streamlit.components.v1 as components
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from streamlit.delta_generator import DeltaGenerator
    from src import database, landscaping, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.stores set state = 'OH', market = 'Central' where id = 1;
            insert into fp_member.stores (store_number, latitude, longitude, state, market, active, created_at, updated_at)
            values ('42102', 40.17, -82.44, 'OH', 'Central', true, now(), now()),
                   ('42103', 40.13, -82.36, 'OH', 'Central', true, now(), now()),
                   ('42104', 41.2, -83.1, 'IN', 'West', true, now(), now());
            insert into fp_member.landscaping_vendors (vendor_name, normalized_name, display_color, active, created_at, updated_at)
            values ('Central Lawn', 'central lawn', '#2563eb', true, now(), now());
            insert into fp_member.store_landscaping_assignments
                (store_id, landscaping_vendor_id, landscaping_schedule, active, created_at, updated_at)
            values (1, 1, 'Thursday', true, now(), now()), (2, 1, 'Monday', true, now(), now()),
                   (3, 1, 'Friday', true, now(), now());
        """)

    @contextmanager
    def legacy_begin():
        with workspace_session(api_environment, "fp_member") as session:
            yield session.connection()
            session.commit()

    def legacy_query(sql, params=None, **_):
        with legacy_begin() as connection:
            return pd.read_sql_query(text(sql), connection, params=params)

    monkeypatch.setattr(database, "get_engine", lambda *args, **kwargs: SimpleNamespace(
        dialect=api_environment.dialect, begin=legacy_begin,
    ))
    monkeypatch.setattr(database, "get_database_url", lambda: "")
    monkeypatch.setattr(database, "ensure_workspace_schema", lambda: "fp_member")
    monkeypatch.setattr(database, "safe_query", legacy_query)
    for helper in ("apply_theme", "sidebar_nav", "ensure_database_or_stop", "page_header"):
        monkeypatch.setattr(utils, helper, lambda *args, **kwargs: None)
    downloads, map_frames, legacy_shapes = {}, [], []
    monkeypatch.setattr(DeltaGenerator, "download_button", lambda self, label, data, **kwargs: downloads.update({
        kwargs["file_name"]: data,
    }))
    monkeypatch.setattr(components, "html", lambda html, **kwargs: map_frames.append(html))
    territory_shapes = landscaping.territory_shapes

    def record_shapes(frame):
        shapes = territory_shapes(frame)
        legacy_shapes[:] = shapes
        return shapes

    monkeypatch.setattr(landscaping, "territory_shapes", record_shapes)
    page = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/20_Landscaping_Map.py"), default_timeout=30).run()
    assert not page.exception
    next(control for control in page.selectbox if control.label == "State").select("OH").run()
    assert not page.exception
    assert len(legacy_shapes) == 1 and "L.polygon(" in map_frames[-1]
    shape = legacy_shapes[0]
    assert "Store 42102" in map_frames[-1] and "Store 42104" not in map_frames[-1]
    origin = "https://field-planner.example.test"
    route = "/api/workspaces/3/landscaping"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        response = client.get(route, params={"state": "OH"})
        assert response.is_success
        result = response.json()
        assert (result["total"], result["assigned"], result["vendors"]) == (4, 3, 1)
        assert {row["store_number"] for row in result["stores"]} == {"101", "42102", "42103"}
        area = result["areas"][0]
        assert area["area_name"] == shape["vendor"] and area["color"] == shape["color"]
        assert area["center"] == list(shape["center"])
        assert area["geometry"]["coordinates"][0][:-1] == [[lon, lat] for lat, lon in shape["hull"]]
        csv = client.get(route, params={"state": "OH", "format": "csv"})
        assert csv.content == downloads["landscaping_assignments.csv"]
        excel = client.get(route, params={"state": "OH", "format": "xlsx"})
        rows = lambda content: list(load_workbook(BytesIO(content), read_only=True).active.values)
        assert rows(excel.content) == rows(downloads["landscaping_assignments.xlsx"])

    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    compare = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/20_Landscaping_Map.py"),
                                default_timeout=30)
    compare.session_state["effective_user_id"] = 3
    compare.query_params.update(fp_page="Landscaping", fp_workspace="3", fp_view="unassigned-IN-1011")
    compare.run()
    assert not compare.exception
    selectors = {field.label: field.value for field in compare.selectbox}
    assert selectors["Assignment Status"] == "Unassigned" and selectors["State"] == "IN"
    assert not next(field.value for field in compare.toggle if field.label == "Vendor Territory Shading")
    assert "Store 42104" in map_frames[-1] and "Store 42102" not in map_frames[-1]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_landscaping_edits_browser(api_environment, monkeypatch):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.stores set store_number='42101' where id=1;
            insert into fp_member.stores (store_number, store_name, active, created_at, updated_at)
                select n::text, 'Fixture', true, now(), now() from generate_series(42102,42201) n;
        """)
    run_browser_workflow(monkeypatch, "landscaping_edits.cjs", timeout=480)
    with api_environment.connect() as connection:
        assert connection.scalar(text("select count(*) from fp_member.landscaping_import_runs")) == 1
        assert connection.scalar(text("select count(*) from fp_member.store_landscaping_assignments")) == 101
        assert connection.scalar(text("select count(*) from fp_member.landscaping_vendors where vendor_name='Stale Vendor'")) == 0
        assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1


def test_landscaping_map_filters_and_export_are_workspace_scoped(api_environment):
    from openpyxl import Workbook, load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.landscaping_vendors (vendor_name, normalized_name, display_color, active, created_at, updated_at)
                values ('Test vendor', 'test vendor', '#2563eb', true, now(), now());
            insert into fp_member.store_landscaping_assignments
                (store_id, landscaping_vendor_id, landscaping_schedule, active, created_at, updated_at)
                values (1, 1, 'Thursday', true, now(), now());
        """)
    origin = "https://field-planner.example.test"
    route = "/api/workspaces/3/landscaping"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        data = client.get(route).json()
        assert data["assigned"] == 1 and data["stores"][0]["landscaping_schedule"] == "Thursday"
        assert data["areas"][0]["center"] == [40.1, -82.4]
        assert client.get(route, params={"vendor": "Unknown"}).json()["stores"] == []
        assert client.get(route, params={"vendor": "Unknown", "q": "101"}).json()["stores"][0]["store_number"] == "101"
        workbook = client.get(route, params={"format": "xlsx"})
        rows = list(load_workbook(BytesIO(workbook.content), read_only=True)["Report"].values)
        assert rows[1][rows[0].index("Landscaping Vendor")] == "Test vendor"
        assert client.get(route.replace("/3/", "/4/")).status_code == 403
        headers = {"Origin": origin}
        change = {"vendor": "Fixture Lawn", "schedule": "Friday", "version": data["stores"][0]["version"]}
        assert client.post(route.replace("/3/", "/4/") + "/1", headers=headers, json=change).status_code == 403
        assert client.post(route + "/1", headers=headers, json=change).is_success
        changed = client.get(route).json()["stores"][0]
        assert (changed["landscaping_vendor"], changed["landscaping_schedule"]) == ("Fixture Lawn", "Friday")
        assert client.post(route + "/1", headers=headers, json=change).status_code == 409
        assert client.post(route + "/1", headers=headers, json={"vendor": ""}).status_code == 409
        assert client.post(route + "/1", headers=headers, json={"vendor": "", "schedule": "",
                                                                "version": changed["version"]}).is_success
        changed = client.get(route).json()["stores"][0]
        assert (changed["vendor_label"], changed["landscaping_schedule"]) == ("Unassigned", "Friday")
        change["version"] = changed["version"]
        assert client.post(route + "/1", headers=headers, json=change).is_success
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update fp_member.stores set store_number = '42101' where id = 1")
        upload = route + "/import"
        raw = b"Store Number,Landscaping Vendor,Landscaping Schedule\n42101,,Saturday\n42888,Other Vendor,Monday\n"
        headers["Content-Type"] = "application/octet-stream"
        scanned = client.post(upload, headers=headers, params={"name": "vendors.csv"}, content=raw)
        assert scanned.is_success, scanned.text
        sheets = scanned.json()["sheets"]
        assert sheets["CSV file"]["mapping"]["store_number"] == "Store Number"
        import json

        params = {"name": "vendors.csv", "sheet": "CSV file", "mapping": json.dumps(sheets["CSV file"]["mapping"])}
        preview = client.post(upload, headers=headers, params={**params, "stage": "preview"}, content=raw)
        assert preview.is_success, preview.text
        assert preview.json()["summary"]["matched_stores"] == 1
        assert client.post(upload, headers=headers, params={**params, "stage": "apply", "token": "stale"},
                           content=raw).status_code == 409
        applied = client.post(upload, headers=headers, params={**params, "stage": "apply", "token": preview.json()["token"]}, content=raw)
        assert applied.is_success, applied.text
        assert applied.json()["unmatched_stores"] == 1
        assert client.get(route).json()["stores"][0]["landscaping_vendor"] == "Fixture Lawn"
        workbook = Workbook()
        workbook.active.title = "Other region"
        sheet = workbook.create_sheet("Selected region")
        for page, vendor in ((workbook.active, "Other sheet vendor"), (sheet, "Selected sheet vendor")):
            page.append(["Regional landscaping roster"])
            page.append(["Store Number", "Landscaping Vendor", "Service Schedule", "Address"])
            page.append(["42101", vendor, "Wednesday", "Fixture street"])
        sheet.append(["99999", "Unknown store vendor", "", "Unmatched fixture street"])
        output = BytesIO()
        workbook.save(output)
        raw = output.getvalue()
        scanned = client.post(upload, headers=headers, params={"name": "regions.xlsx"}, content=raw)
        assert scanned.is_success, scanned.text
        sheets = scanned.json()["sheets"]
        assert set(sheets) == {"Other region", "Selected region"}
        assert sheets["Selected region"]["header"] == 2
        params = {"name": "regions.xlsx", "sheet": "Selected region", "mapping": json.dumps(sheets["Selected region"]["mapping"])}
        review = client.post(upload, headers=headers, params={**params, "stage": "preview"}, content=raw).json()
        assert review["unmatched"][0]["Address From Upload"] == "Unmatched fixture street"
        assert review["unmatched"][0]["Normalized Uploaded Store Number"] == "99999"
        assert review["rows"][0]["Current vendor"] == "Fixture Lawn"
        assert review["rows"][0]["Current schedule"] == "Friday"
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update fp_member.store_landscaping_assignments set landscaping_schedule='Tuesday' where store_id=1")
        stale = client.post(upload, headers=headers, params={**params, "stage": "apply", "token": review["token"]},
                            content=raw)
        assert stale.status_code == 409
        review = client.post(upload, headers=headers, params={**params, "stage": "preview"}, content=raw).json()
        assert review["rows"][0]["Current schedule"] == "Tuesday"
        confirmed = client.post(upload, headers=headers, params={**params, "stage": "apply", "token": review["token"]},
                                content=raw)
        assert confirmed.is_success, confirmed.text
        assert client.get(route).json()["stores"][0]["landscaping_vendor"] == "Selected sheet vendor"
    with api_environment.connect() as connection:
        assert connection.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id = 1")) == 1


def test_site_visit_workspace_workflows_match_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager

    import pandas as pd
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import database, exports, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    with api_environment.begin() as connection:
        for schema in ("fp_member", "fp_outside"):
            connection.exec_driver_sql(f"""
                insert into {schema}.stores (store_number, city, active, created_at, updated_at)
                values ('102', 'Dayton', true, now(), now()), ('103', 'Columbus', false, now(), now());
            """)

    def legacy_query(sql, params=None, **_):
        with workspace_session(api_environment, "fp_outside") as session:
            return pd.read_sql_query(text(sql), session.connection(), params=params)

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    monkeypatch.setattr(database, "safe_query", legacy_query)
    monkeypatch.setattr(database, "session_scope", legacy_session)
    monkeypatch.setattr(database, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "page_header", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    captured = {}
    monkeypatch.setattr(exports, "download_table", lambda frame, label, **kwargs: captured.update({
        label: exports.excel_bytes(frame),
    }))
    legacy_path = Path(__file__).resolve().parents[1] / "pages/11_Site_Visits.py"
    legacy = AppTest.from_file(str(legacy_path), default_timeout=30).run()
    assert not legacy.exception
    start = date(2027, 1, 2)
    legacy.date_input(key="site_visit_plan_start_date").set_value(start)
    legacy.number_input(key="site_visit_plan_visits_per_day").set_value(1)
    legacy.number_input(key="site_visit_plan_work_days").set_value(2)
    legacy.multiselect(key="site_visit_plan_workdays").set_value(["Monday", "Wednesday"])
    legacy.run()
    legacy.button(key="site_visit_create_plan").click().run()
    assert not legacy.exception
    assert legacy_query("select scheduled_date from site_visits order by id")["scheduled_date"].tolist() == [
        date(2027, 1, 4), date(2027, 1, 6),
    ]
    legacy.selectbox(key="site_visit_planned_visit").select(1)
    legacy.selectbox(key="site_visit_type").select("Full Store Audit")
    legacy.selectbox(key="site_visit_landscaping").select("Needs Attention")
    legacy.text_area(key="site_visit_comments").set_value("Check shrubs")
    legacy.text_area(key="site_visit_next_action").set_value("Call landscaping")
    legacy.run()
    legacy.button(key="site_visit_save").click().run()
    assert not legacy.exception

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/site-visits"
    today = date.today()
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        assert client.post(base + "/plan", headers=headers, json={
            "start": start.isoformat(), "visits_per_day": 1, "days": 2, "workdays": ["Monday", "Wednesday"],
        }).json() == {"count": 2}
        visit = client.get(base + "/complete").json()["visits"][0]
        assert client.post(base + "/complete", headers=headers, json={
            "visit_id": visit["id"], "version": visit["updated_at"], "visit_date": today.isoformat(),
            "visit_type": "Full Store Audit", "status": "Completed", "lot_striping": "Not Checked",
            "landscaping": "Needs Attention", "equipment_audit": "Not Checked", "pest_issues": "Not Checked",
            "fire_extinguishers": "Not Checked", "comments": "Check shrubs", "next_action": "Call landscaping",
        }).json() == {"id": 1}
        data = client.get(base + "/year").json()["metrics"]
        expected = {"Active Stores": "active_stores", "Visited This Year": "visited", "Remaining": "remaining",
                    "Planned Future": "planned_future", "Needed / Week": "needed_per_week"}
        legacy_metrics = {metric.label: metric.value for metric in legacy.metric}
        assert {label: str(data[key]) for label, key in expected.items()} == {
            label: legacy_metrics[label] for label in expected
        }
        for view, export_name in (("year", "site_visit_coverage"), ("list", "site_visits")):
            react_file = client.get(f"{base}/{view}", params={"format": "xlsx"})
            assert react_file.is_success
            workbook_rows = lambda content: list(load_workbook(BytesIO(content), read_only=True)["Report"].values)
            assert workbook_rows(react_file.content) == workbook_rows(captured[export_name])
    with api_environment.connect() as connection:
        fields = "store_id, scheduled_date, visit_date, status, visit_type, landscaping, comments, next_action"
        visits = [connection.execute(text(f"select {fields} from fp_{slug}.site_visits order by id")).all()
                  for slug in ("member", "outside")]
        assert visits[0] == visits[1] and len(visits[0]) == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_site_visit_undo_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "visit_undo.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.site_visits")) == 0
        assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='Workspace undo'")) == 12


def _undo_operation(client, headers, label):
    path = "/api/workspaces/3/undo"
    review = client.get(path).json()
    assert review["label"] == label
    body = {"version": review["version"], "confirmation": "UNDO"}
    saved = client.post(path, headers=headers, json=body)
    assert saved.is_success, saved.text


def test_operational_pdf_rows_and_fields(api_environment):
    from pypdf import PdfReader
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.followups(issue_title,organization,vendor,status,created_at,updated_at)
            select 'Issue' || n,'Office' || n,'Vendor' || n,'Open',now(),now() from generate_series(101,185) n;
            insert into fp_member.deferred_work_orders(work_order_number,title,status,created_at,updated_at)
            select 'WO' || n, 'Service' || n, 'Completed', now(),now() from generate_series(101,185) n;
            insert into fp_member.site_visits(store_id,visit_type,status,comments,next_action,created_at,updated_at)
            select 1, 'Visit' || n, 'Completed',
                case when n=101 then repeat('A<&>', 1200) || repeat(chr(10),90) || 'EndOfNote' else 'Checked' end,
                'Action' || n,now(),now() from generate_series(101,185) n
        """)
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin":origin},
                           json={"identifier":"member","password":"test-password"}).is_success
        for path, prefixes in (("operations/followups", ("Issue", "Vendor")),
                               ("operations/deferred/schedule/reports", ("WO", "Service")),
                               ("site-visits/list", ("Visit", "Action"))):
            response = client.get("/api/workspaces/3/" + path, params={"format":"pdf"})
            assert response.is_success, response.content[:100]
            pdf = PdfReader(BytesIO(response.content))
            contents = " ".join(page.extract_text() for page in pdf.pages)
            for prefix in prefixes:
                assert all(contents.count(f"{prefix}{n}") == 1 for n in range(101,186)), prefix
            if path == "site-visits/list":
                assert "EndOfNote" in contents
            if path == "operations/deferred/schedule/reports":
                assert contents.count("Completed") >= 85
            assert client.get("/api/workspaces/4/" + path, params={"format":"pdf"}).status_code == 403


def test_reschedule_site_visit_and_undo(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.site_visits(store_id,scheduled_date,visit_date,visit_type,status,comments,created_at,updated_at)
            values (1,'2027-01-11','2027-01-11','Other','In Progress','Retain',now(),now()),
                   (1,'2027-01-12','2027-01-12','Other','Completed','Keep closed',now(),now())
        """)
        conn.exec_driver_sql("""
            update fp_member.site_visits set lot_striping='Good', landscaping='Critical',
              equipment_audit='Needs Attention', pest_issues='No Issue', fire_extinguishers='Current',
              next_action='Check with vendor' where id=1
        """)
    origin = "https://field-planner.example.test"
    headers = {"Origin":origin}
    base = "/api/workspaces/3/site-visits/"
    path = base + "reschedule"
    with TestClient(create_app(), base_url=origin, headers=headers) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        detail = base + "complete?visit=1"
        before = client.get(detail).json()
        change = {"visit_id":1, "scheduled_date":"2027-01-13", "confirmed":True, "version":before["updated_at"]}
        assert client.post(path.replace("/3/", "/4/"), json=change).status_code == 403
        for invalid in ({"confirmed":False},{"scheduled_date":"2027-02-30"},{"scheduled_date":"2027-01-11"}):
            assert client.post(path, json=change | invalid).status_code == 400
        assert client.post(path, json=change | {"visit_id":2}).status_code == 409
        assert client.post(path, json=change).is_success
        assert client.post(path, json=change | {"scheduled_date":"2027-01-14"}).status_code == 409
        after = client.get(detail).json()
        assert after["scheduled_date"] == "2027-01-13"
        for key in ("comments","visit_date","status","visit_type","store_number","lot_striping","landscaping",
                    "equipment_audit","pest_issues","fire_extinguishers","next_action"):
            assert after[key] == before[key]
        assert b"2027-01-13" in client.get(base + "list?format=csv").content
        _undo_operation(client, headers, "Reschedule site visit")
        assert client.get(detail).json()["scheduled_date"] == "2027-01-11"
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='site visit rescheduled'")) == 1
        assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 1


def test_site_visits_plan_and_complete_in_workspace(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.stores (store_number, active, created_at, updated_at)
            values ('102', true, now(), now()), ('103', false, now(), now())
        """)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/site-visits"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        plan = {"start": "2027-01-02", "visits_per_day": 1, "days": 2, "workdays": ["Monday", "Wednesday"]}
        assert client.post(base.replace("/3/", "/4/") + "/plan", headers=headers, json=plan).status_code == 403
        assert client.post(base + "/plan", headers=headers, json={**plan, "workdays": []}).status_code == 400
        assert client.get(base + "/plan").json()["total"] == 2
        assert client.post(base + "/plan", headers=headers, json=plan).json() == {"count": 2}
        options = client.get(base + "/complete").json()
        assert [row["scheduled_date"] for row in options["visits"]] == ["2027-01-04", "2027-01-06"]
        assert {row["store_number"] for row in options["stores"]} == {"101", "102"}
        visit = options["visits"][0]
        detail = base + "/complete?visit=" + str(visit["id"])
        assert "comments" not in visit and client.get(detail).json()["status"] == "Planned"
        assert client.get(detail.replace("/3/", "/4/")).status_code == 403
        for invalid in ("0", "abc", "2147483648", "1&visit=2", ""):
            assert client.get(base + "/complete?visit=" + invalid).status_code == 400
        complete = {"visit_id": visit["id"], "version": visit["updated_at"], "visit_date": date.today().isoformat(),
                    "visit_type": "Full Store Audit", "status": "Completed", "lot_striping": "Good",
                    "landscaping": "Needs Attention", "equipment_audit": "Good", "pest_issues": "No Issue",
                    "fire_extinguishers": "Current", "comments": "Check parking lot", "next_action": "Call the vendor"}
        assert client.post(base + "/complete", headers=headers, json={**complete, "status": "In Progress"}).is_success
        current = client.get(detail).json()
        assert current["status"] == "In Progress"
        for key in ("visit_date", "comments", "next_action", "visit_type", "landscaping"):
            assert current[key] == complete[key]
        assert client.post(base + "/complete", headers=headers, json=complete).status_code == 409
        complete["version"] = current["updated_at"]
        assert client.post(base + "/complete", headers=headers, json=complete).json() == {"id": visit["id"]}
        assert client.get(detail).status_code == 404
        assert client.post(base + "/complete", headers=headers, json=complete).status_code == 409
        assert client.get(base + "/plan").json()["total"] == 1
        year = client.get(base + "/year").json()
        assert year["metrics"]["active_stores"] == 2
        assert year["metrics"]["visited"] == year["metrics"]["remaining"] == 1
        assert year["rows"][0]["store_number"] == "102"
        assert year["rows"][1]["last_completed_visit"] == date.today().isoformat()
        coverage = client.get(base + "/year", params={"format": "xlsx", "q": "101"})
        rows = list(load_workbook(BytesIO(coverage.content), read_only=True)["Report"].values)
        assert len(rows) == 2 and rows[1][rows[0].index("store_number")] == "101"
        assert client.get(base + "/year", params={"format": "csv"}).content.startswith(b"id,store_number,")
        direct = {**complete, "visit_id": None, "store_id": options["stores"][1]["id"], "status": "Needs Follow-Up"}
        assert client.post(base + "/complete", headers=headers, json=direct).is_success
        history = client.get(base + "/list", params={"q": "Call the vendor"}).json()
        assert history["total"] == 2 and {row["landscaping"] for row in history["rows"]} == {"Needs Attention"}
        report = client.get(base + "/list", params={"format": "xlsx"})
        rows = list(load_workbook(BytesIO(report.content), read_only=True)["Report"].values)
        assert rows[0][-2:] == ("comments", "next_action") and len(rows) == 4
        assert b"Call the vendor" in client.get(base + "/list", params={"format": "csv"}).content
        assert client.get(base + "/list", params={"format": "pdf"}).content.startswith(b"%PDF-")
        assert client.get(base.replace("/3/", "/4/") + "/list", params={"format": "xlsx"}).status_code == 403
    with api_environment.connect() as connection:
        row = connection.execute(text("""
            select scheduled_date, status, landscaping, next_action from fp_member.site_visits where id = :id
        """), {"id": visit["id"]}).one()
        assert tuple(row) == (date(2027, 1, 4), "Completed", "Needs Attention", "Call the vendor")
        assert connection.scalar(text("select count(*) from fp_outside.site_visits")) == 0


def test_managed_deferred_matches_streamlit_and_authorized_scope(api_environment, monkeypatch, tmp_path):
    import sqlite3
    import pandas as pd
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import exports, manager_rollup, utils
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.deferred_work_orders (title, status, created_at, updated_at)
                values ('Available fixture', 'Available', now(), now()),
                       ('In progress fixture', 'In Progress', now(), now()),
                       ('Completed fixture', 'Completed', now(), now());
            insert into fp_outside.deferred_work_orders (title, status, created_at, updated_at)
                values ('Outside fixture', 'Completed', now(), now());
        """)
        accounts = pd.read_sql_query("select * from public.app_users", connection).to_dict("records")
        for slug in ("member", "outside"):
            with sqlite3.connect(tmp_path / f"{slug}.db") as legacy_db:
                for table in ("deferred_work_orders", "stores"):
                    pd.read_sql_query(f"select * from fp_{slug}.{table}", connection).to_sql(table, legacy_db, index=False)
    for account in accounts:
        if pd.isna(account["manager_user_id"]):
            account["manager_user_id"] = None
    by_name = {account["username"]: account for account in accounts}
    monkeypatch.setattr(manager_rollup, "list_app_users", lambda: accounts)
    monkeypatch.setattr(manager_rollup, "account_db_path", lambda slug: tmp_path / f"{slug}.db")
    monkeypatch.setattr(manager_rollup, "using_hosted_database", lambda: False)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: True)
    for name in ("apply_theme", "sidebar_nav", "page_header"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    captured = {}
    monkeypatch.setattr(exports, "download_table", lambda frame, label: captured.update({
        label: (exports.csv_bytes(frame), exports.excel_bytes(frame)),
    }))
    legacy_page = Path(__file__).resolve().parents[1] / "pages/8_Deferred_Work_Orders.py"
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    route = "/api/managed-deferred"
    for username in ("member", "manager", "admin"):
        with TestClient(create_app(), base_url=origin) as client:
            assert client.post("/api/login", headers=headers,
                               json={"identifier": username, "password": "test-password"}).is_success
            response = client.get(route, params={"workspace": 4})
            if username == "member":
                assert response.status_code == 403
                assert client.get(route, params={"format": "csv"}).status_code == 403
                continue
            assert response.is_success
            report = response.json()
            expected = {"Available fixture", "In progress fixture", "Completed fixture"}
            if username == "admin":
                expected.add("Outside fixture")
            assert {row["title"] for row in report["rows"]} == expected
            visible = ["manager", "member"] if username == "manager" else ["admin", "manager", "member", "outside"]
            monkeypatch.setattr(manager_rollup, "accessible_accounts_for_current_user",
                                lambda: [by_name[name].copy() for name in visible])
            monkeypatch.setattr(utils, "effective_rollup_user_id", lambda: by_name[username]["id"])
            legacy = AppTest.from_file(legacy_page, default_timeout=30).run()
            assert not legacy.exception
            assert {metric.label: int(metric.value) for metric in legacy.metric} == {
                "Managed Areas": report["totals"]["areas"], "Available": report["totals"]["available"],
                "In Progress": report["totals"]["in_progress"], "Completed": report["totals"]["completed"],
            }
            next(control for control in legacy.selectbox if control.label == "Status").select("Completed").run()
            assert not legacy.exception
            original_csv, original_excel = captured["manager_rollup_deferred_work_orders"]
            params = {"status": "Completed"}
            assert client.get(route, params={**params, "format": "csv"}).content == original_csv
            workbook = client.get(route, params={**params, "format": "xlsx"})
            workbook_rows = lambda content: list(load_workbook(BytesIO(content), read_only=True)["Report"].values)
            assert workbook_rows(workbook.content) == workbook_rows(original_excel)
            assert client.post(route, headers=headers, json={}).status_code == 405


def test_deferred_workspace_assignment_completion_and_reports_match_streamlit(api_environment, monkeypatch):
    from contextlib import contextmanager

    import pandas as pd
    import streamlit as st
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from streamlit.testing.v1 import AppTest
    from src import database, exports, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_outside.employees (full_name, role, active, created_at, updated_at)
                values ('Field Technician', 'PMT', true, now(), now());
            insert into fp_outside.teams (team_name, team_type, active, created_at, updated_at)
                values ('Existing BET team', 'Brand Enhancement', true, now(), now());
        """)
        for schema in ("fp_member", "fp_outside"):
            connection.exec_driver_sql(f"""
                insert into {schema}.deferred_work_orders
                    (work_order_number, store_id, title, work_order_type, priority, status, created_at, updated_at)
                values ('P-1', 1, 'Cooler repair', 'Repair', 'High', 'Available', now(), now()),
                       ('P-2', 1, 'Filter inspection', 'Inspection', 'Medium', 'Available', now(), now()),
                       ('P-3', 1, 'Leave available', 'Maintenance', 'Low', 'Available', now(), now());
            """)

    def legacy_query(sql, params=None, **_):
        with workspace_session(api_environment, "fp_outside") as session:
            return pd.read_sql_query(text(sql), session.connection(), params=params)

    @contextmanager
    def legacy_session():
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    monkeypatch.setattr(database, "safe_query", legacy_query)
    monkeypatch.setattr(database, "session_scope", legacy_session)
    monkeypatch.setattr(database, "log_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    for name in ("apply_theme", "sidebar_nav", "page_header", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda *args, **kwargs: None)
    captured = {}
    monkeypatch.setattr(exports, "download_table", lambda frame, label: captured.update({label: exports.excel_bytes(frame)}))
    selected = set()
    data_editor = st.data_editor

    def choose_completion_rows(frame, **kwargs):
        if selected:
            return frame.assign(completed=frame["completed"] | frame["work_order_number"].isin(selected))
        return data_editor(frame, **kwargs)

    monkeypatch.setattr(st, "data_editor", choose_completion_rows)
    page = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/8_Deferred_Work_Orders.py"), default_timeout=30).run()
    assert not page.exception
    next(widget for widget in page.multiselect if widget.label == "Work orders").set_value([2, 1])
    next(widget for widget in page.selectbox if widget.label == "Technician").select(1)
    next(widget for widget in page.selectbox if widget.label == "Team").select(1)
    next(widget for widget in page.text_area if widget.label == "Assignment notes").set_value("Shared dispatch note")
    page.run()
    assert not page.exception
    next(widget for widget in page.button if widget.label == "Assign Work").click().run()
    assert not page.exception
    assigned = legacy_query("select deferred_work_order_id, sequence_number, status from schedule_items order by sequence_number")
    assert assigned["deferred_work_order_id"].tolist() == [2, 1]
    selected.add("P-1")
    page.run()
    assert not page.exception
    next(widget for widget in page.text_input if widget.label == "Completion note").set_value("Verified repair")
    next(widget for widget in page.button if widget.label == "Save Completed Scheduled WOs").click().run()
    assert not page.exception

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/operations/deferred/schedule"
    today = date.today().isoformat()
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers, json={"identifier": "member", "password": "test-password"}).is_success
        options = client.get(base + "/assign").json()
        versions = {str(row["id"]): row["version"] for row in options["work_orders"]}
        assignment = {"ids": [2, 1], "versions": versions, "employee_id": 1, "team_id": 1,
                      "date": today, "notes": "Shared dispatch note"}
        assert client.post(base + "/assign", headers=headers, json=assignment).is_success
        assert client.post(base + "/complete", headers=headers, json={
            "ids": [1], "date": today, "notes": "Verified repair",
        }).json() == {"count": 1}
        reports = client.get(base + "/reports").json()
        assert reports["metrics"] == {"total": 3, "completed": 1, "active": 2, "types": 3}
        exports_to_compare = (
            ("reports", {}, captured["deferred_work_orders"]),
            ("scheduled", {}, next(value for key, value in captured.items() if key.startswith("scheduled_deferred_wos_"))),
        )
        for view, params, original in exports_to_compare:
            generated = client.get(f"{base}/{view}", params={**params, "format": "xlsx"})
            assert generated.is_success
            rows = lambda content: list(load_workbook(BytesIO(content), read_only=True)["Report"].values)
            legacy_rows, react_rows = rows(original), rows(generated.content)
            assert legacy_rows[0] == react_rows[0]
            # The existing member fixture has a published PMT run and stop, so local row ids differ.
            ignore = {"schedule_item_id"} if view == "scheduled" else set()
            indices = [index for index, name in enumerate(legacy_rows[0]) if name not in ignore]
            assert [tuple(row[i] for i in indices) for row in legacy_rows[1:]] == [
                tuple(row[i] for i in indices) for row in react_rows[1:]
            ]
    with api_environment.connect() as connection:
        fields = "work_order_number, status, assigned_employee_id, assigned_team_id, completed_team_id, assigned_date, completed_date, notes"
        rows = [connection.execute(text(f"select {fields} from fp_{slug}.deferred_work_orders order by work_order_number")).all()
                for slug in ("member", "outside")]
        assert rows[0] == rows[1] and rows[0][0][1] == "Completed"
        schedules = [connection.execute(text(f"""
            select schedule_name, employee_id, team_id, start_date, end_date, status, notes
            from fp_{slug}.schedules where schedule_type = 'Deferred Work'
        """)).all() for slug in ("member", "outside")]
        assert len(schedules[0]) == 1 and schedules[0] == schedules[1]


def test_deferred_import_preview_create_update_and_template(api_environment):
    from openpyxl import Workbook, load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.stores set store_number = '45200' where store_number = '101'")
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    base = "/api/workspaces/3/operations/deferred/import"
    columns = ["work_order_number", "store_number", "title", "notes"]
    workbook = Workbook()
    workbook.active.append(columns)
    workbook.active.append(["WO-1234", "45200", "Matched work order", "Inspect light"])
    workbook.active.append(["WO-5678", "99999", "Unmatched work order", "Confirm address"])
    workbook.active.append(["", "45200", "Missing number"])
    buffer = BytesIO()
    workbook.save(buffer)
    raw = buffer.getvalue()
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).is_success
        template = client.get(base + "/template")
        assert next(load_workbook(BytesIO(template.content), read_only=True).active.values)[:3] == (
            "work_order_number", "store_number", "title",
        )
        params = {"name": "orders.xlsx"}
        preview = client.post(base, params=params, headers=headers, content=raw).json()
        assert preview["rows"] == 3 and preview["columns"] == columns
        register = base.removesuffix("/import")
        assert client.get(register).json()["total"] == 0
        assert client.post(base.replace("/3/", "/4/"), params=params, headers=headers, content=raw).status_code == 403
        assert client.post(base, params={**params, "confirm": "true", "digest": "wrong"}, headers=headers, content=raw).status_code == 409
        imported = client.post(base, params={**params, "confirm": "true", "digest": preview["digest"]}, headers=headers, content=raw)
        assert imported.is_success, imported.text
        summary = imported.json()
        assert (summary["created"], summary["updated"], summary["skipped"]) == (2, 0, 1)
        assert "99999" in summary["warnings"][0] and "WO number is required" in summary["errors"][0]
        repeat = b"work_order_number,store_number,title\nWO-1234,45200,Updated repair\n"
        params = {"name": "update.csv"}
        preview = client.post(base, params=params, headers=headers, content=repeat).json()
        changed = client.post(base, params={**params, "confirm": "true", "digest": preview["digest"]},
                              headers=headers, content=repeat)
        assert changed.json()["updated"] == 1 and changed.json()["created"] == 0
        assert client.get(register, params={"q": "Updated repair"}).json()["total"] == 1
        with api_environment.connect() as connection:
            assert connection.scalar(text("select store_id from fp_member.deferred_work_orders where title = 'Updated repair'")) == 1
            assert connection.scalar(text("select store_id from fp_member.deferred_work_orders where title = 'Unmatched work order'")) is None
        _undo_operation(client, {"Origin":origin}, "Import deferred orders")
        assert client.get(register, params={"q": "Matched work order"}).json()["total"] >= 1
        assert client.get(register, params={"q": "Updated repair"}).json()["total"] == 0
        _undo_operation(client, {"Origin":origin}, "Import deferred orders")
        assert client.get(register).json()["total"] == 0


def test_deferred_create_and_edit_with_attachment(api_environment):
    import json
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    base = "/api/workspaces/3/operations/deferred"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        form = client.get(base + "/form").json()
        fields = {**form["values"], "work_order_number": "DEFER-100", "title": "Repair sign",
                  "work_order_type": "Repair", "priority": "High", "store_id": form["stores"][0]["id"]}
        pdf = ("reference.pdf", b"%PDF-1.4\nFixture", "application/pdf")
        assert client.post(base.replace("/3/", "/4/") + "/form", headers=headers, json=fields).status_code == 403
        invalid = client.post(base + "/form", headers=headers, data={"record": json.dumps(fields)},
                              files={"attachment": ("bad.csv", b"a,b", "text/csv")})
        assert invalid.status_code == 400
        assert client.get(base).json()["total"] == 0
        response = client.post(base + "/form", headers=headers, data={"record": json.dumps(fields)},
                               files={"attachment": pdf})
        assert response.is_success, response.text
        identifier = response.json()["id"]
        assert client.get(base).json()["rows"][0]["status"] == "Available"
        available = base + "/schedule/available"
        assert client.get(available).json()["rows"][0]["id"] == identifier
        assert client.post(base + "/form", headers=headers, json=fields).status_code == 409
        path = f"{base}/{identifier}/form"
        record = client.get(path).json()["values"]
        assert client.post(path, headers=headers, json={**record, "notes": "Vendor confirmed"}).is_success
        assert client.post(path, headers=headers, json=record).status_code == 409
        assert client.get(path).json()["values"]["notes"] == "Vendor confirmed"
        files = f"{base}/{identifier}/attachments"
        file = client.get(files).json()[0]
        assert client.get(f"{files}/{file['id']}").content == pdf[1]
        assign = base + "/schedule/assign"
        complete = base + "/schedule/complete"
        choices = client.get(assign).json()
        choice = choices["work_orders"][0]
        payload = {"ids": [identifier], "versions": {str(identifier): choice["version"]},
                   "employee_id": choices["employees"][0]["id"], "team_id": choices["teams"][0]["id"],
                   "date": date.today().isoformat(), "notes": "Dispatch notes"}
        assert client.post(complete, headers=headers, json=payload).status_code == 409
        assert client.post(assign.replace("/3/", "/4/"), headers=headers, json=payload).status_code == 403
        assert client.post(assign, headers=headers, json={**payload, "employee_id": 99999}).status_code == 400
        assigned = client.post(assign, headers=headers, json=payload)
        assert assigned.is_success, assigned.text
        assert client.post(assign, headers=headers, json=payload).status_code == 409
        assert client.get(available).json()["total"] == 0
        scheduled = base + "/schedule/scheduled"
        rows = client.get(scheduled).json()["rows"]
        assert len(rows) == 1 and rows[0]["work_order_id"] == identifier and rows[0]["wo_status"] == "Assigned"
        assert rows[0]["assigned_to"] == choices["employees"][0]["label"]
        latest = client.get(assign).json()["work_orders"][0]["version"]
        repeated_assignment = {**payload, "versions": {str(identifier): latest}}
        assert client.post(assign, headers=headers, json=repeated_assignment).is_success
        assert client.post(assign, headers=headers, json=repeated_assignment).status_code == 409
        done = {"ids": [identifier], "date": payload["date"], "notes": "Sign repaired"}
        assert client.post(complete, headers=headers, json=done).json() == {"count": 1}
        assert client.post(complete, headers=headers, json=done).json() == {"count": 0}
        schedule_report = client.get(scheduled).json()
        after = schedule_report["rows"]
        assert len(after) == 2
        assert all(row["wo_status"] == row["schedule_status"] == "Completed" for row in after)
        assert all(row["notes"] == "Sign repaired" for row in after)
        assert schedule_report["metrics"] == {"scheduled": 2, "completed": 2, "active": 0, "stores": 1}
        view = client.get(base + "/schedule/completed").json()
        assert view["total"] == 1 and view["by_type"] == [{"work_order_type": "Repair", "count": 1}]
        reports = base + "/schedule/reports"
        report = client.get(reports).json()
        assert report["metrics"] == {"total": 1, "completed": 1, "active": 0, "types": 1}
        assert report["by_team"][0]["completed_team"] == choices["teams"][0]["label"]
        assert client.get(reports, params={"format": "pdf"}).content.startswith(b"%PDF-")
        assert b"Repair sign" in client.get(reports, params={"format": "csv"}).content
        rows = list(load_workbook(BytesIO(client.get(reports, params={"format": "xlsx"}).content),
                                  read_only=True)["Report"].values)
        assert rows[1][rows[0].index("status")] == "Completed"
        schedule_sheet = client.get(scheduled, params={"format": "xlsx", "start": payload["date"], "end": payload["date"]})
        rows = list(load_workbook(BytesIO(schedule_sheet.content), read_only=True)["Report"].values)
        assert len(rows) == 3 and rows[0][:2] == ("schedule_item_id", "dwo_id")
        assert client.get(reports.replace("/3/", "/4/"), params={"format": "xlsx"}).status_code == 403
        _undo_operation(client, headers, "Complete deferred orders")
        assert client.get(scheduled).json()["metrics"]["active"] == 2
        for remaining in (1, 0):
            _undo_operation(client, headers, "Schedule deferred orders")
            assert len(client.get(scheduled).json()["rows"]) == remaining
        _undo_operation(client, headers, "Edit deferred order")
        assert client.get(path).json()["values"]["notes"] == record["notes"]
        assert client.get(f"{files}/{file['id']}").content == pdf[1]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 1
            assert conn.scalar(text("select count(*) from fp_member.schedules")) == 1


def seed_sorted_operations(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.followups(issue_title,status,created_at,updated_at)
                select 'Fixture-' || n,'Open',now(),now() from generate_series(101,131) n;
            insert into fp_member.deferred_work_orders(work_order_number,title,status,created_at,updated_at)
                select 'WO-' || n, 'Fixture-' || n, case when n < 132 then 'Available' else 'Completed' end,
                       now(),now() from generate_series(101,162) n;
            insert into fp_member.site_visits(store_id,visit_type,status,visit_date,comments,lot_striping,created_at,updated_at)
                select 1,'Site Visit','Completed',current_date,'Fixture-' || n,
                    case when n=131 then 'Critical' else 'Good' end,now(),now() from generate_series(101,131) n;
        """)


def test_sorted_operations_and_exports(api_environment):
    import csv
    from io import StringIO
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_sorted_operations(api_environment)
    origin = "https://field-planner.example.test"
    root = "/api/workspaces/3/"
    deferred = root + "operations/deferred"
    visits = root + "site-visits/list"
    followups = root + "operations/followups"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        for user in ("member", "manager"):
            assert client.post("/api/login", json={"identifier":user,"password":"test-password"}).is_success
            cases = [(followups, "issue_title", 131), (visits,"comments",131), (deferred,"title",162),
                     (deferred+"/schedule/reports","title",162), (deferred+"/schedule/available","title",131),
                     (deferred+"/schedule/completed","title",162)]
            if user == "manager":
                cases += [("/api/managed-site-visits","comments",131), ("/api/managed-deferred","title",162),
                          ("/api/managed-followups","issue_title",131)]
            else:
                assert client.get("/api/managed-site-visits?order=comments").status_code == 403
                assert client.get(visits.replace("/3/","/4/")+"?order=comments").status_code == 403
            for path, key, last in cases:
                params = {"q":"Fixture-", "order":"-"+key}
                first = client.get(path, params=params).json()
                assert first["rows"][0][key] == f"Fixture-{last}", path
                second = client.get(path, params=params | {"page":2}).json()
                assert second["rows"][0][key] == f"Fixture-{last-25}", path
                assert client.get(path, params={"order":"not_a_column"}).status_code == 400
                if path != deferred and not path.endswith(("/available","/completed")):
                    export = client.get(path, params=params | {"format":"csv","page":2})
                    records = list(csv.DictReader(StringIO(export.content.decode("utf-8-sig"))))
                    assert len(records) == first["total"] and records[0][key] == f"Fixture-{last}"
            assert client.get(visits, params={"q":"Critical"}).json()["total"] == 1
            assert client.get(root + "site-visits/year?order=-last_completed_visit").is_success


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_sorted_operations_browser(api_environment, monkeypatch):
    seed_sorted_operations(api_environment)
    run_browser_workflow(monkeypatch, "sorted_operations.cjs")


def test_deferred_paginated_totals_and_export(api_environment):
    import csv
    from io import StringIO
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/operations/deferred/schedule/"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier":"member","password":"test-password"}).is_success
        empty = client.get(base + "reports").json()
        assert empty["rows"] == empty["by_type"] == empty["by_team"] == []
        assert empty["metrics"] == {"total": 0, "completed": 0, "active": 0, "types": 0}
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.deferred_work_orders
                    (work_order_number,title,work_order_type,status,assigned_team_id,created_at,updated_at)
                select 'Test-' || n, 'Repair', case when n <= 25 then 'Cleaning' end,
                       case when n <= 51 then 'Completed' when n=52 then 'Cancelled' else 'Available' end,
                       case when mod(n,2)=0 then 1 end, now(), now() from generate_series(1,81) n
            """)
        for view, total in (("reports",81), ("completed",51), ("available",29)):
            numbers = []
            for page in range(1, 6):
                result = client.get(base + view, params={"page": page}).json()
                assert result["total"] == total
                assert len(result["rows"]) == min(25, max(0, total - (page - 1) * 25))
                numbers.extend(row["work_order_number"] for row in result["rows"])
                if view == "reports":
                    assert result["metrics"] == {"total":81, "completed":51, "active":29, "types":2}
                    assert sum(r["count"] for r in result["by_team"]) == 81
                    assert sum(r["count"] for r in result["by_type"] if r["status"] == "Completed") == 51
                elif view == "completed":
                    assert {r["work_order_type"]:r["count"] for r in result["by_type"]} == {"Other":26, "Cleaning":25}
            assert len(set(numbers)) == total
            term = "Test-81" if view == "available" else "Test-51"
            filtered = client.get(base + view, params={"q": term.lower()}).json()
            assert filtered["total"] == 1 and filtered["rows"][0]["work_order_number"] == term
            if view == "reports":
                assert filtered["metrics"] == {"total":1, "completed":1, "active":0, "types":1}
                assert filtered["by_team"][0]["count"] == 1
                filtered_csv = client.get(base + view, params={"q": term, "format":"csv"})
                assert [r["work_order_number"] for r in csv.DictReader(StringIO(filtered_csv.text))] == [term]
                response = client.get(base + view, params={"page": 3, "format":"csv"})
                assert [r["work_order_number"] for r in csv.DictReader(StringIO(response.text))] == numbers


def test_same_name_assignment_choices_and_exports(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set full_name='Jordan Reed', employee_number='E' || id;
            update fp_member.followups set assigned_employee_id=1 where id=1;
            insert into fp_member.followups(issue_title,assigned_employee_id,status,created_at,updated_at)
                values ('Second assignment',2,'Open',now(),now());
            insert into fp_member.deferred_work_orders(work_order_number,store_id,title,status,created_at,updated_at)
                values ('Dispatch',1,'Repair','Available',now(),now());
        """)
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}
    followups = "/api/workspaces/3/operations/followups"
    schedule = "/api/workspaces/3/operations/deferred/schedule"
    first, second = "Jordan Reed · E1", "Jordan Reed · E2"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier":"member","password":"test-password"}).is_success
        options = client.get(schedule + "/assign").json()
        for form in (options, client.get(followups + "/form").json()):
            labels = {e["id"]: e["label"] for e in form["employees"]}
            assert labels[1] == first and labels[2] == second
        filtered = client.get(followups, params={"owner": second}).json()
        assert filtered["total"] == 1 and filtered["rows"][0]["issue_title"] == "Second assignment"
        assert first in filtered["choices"]["owner"]
        export = client.get(followups, params={"owner": second, "format": "csv"}).text
        assert second in export and first not in export
        order = options["work_orders"][0]
        data = {"ids": [order["id"]], "versions": {str(order["id"]): order["version"]},
                "employee_id": 2, "team_id": None, "date": date.today().isoformat(), "notes": "Dispatch"}
        assert client.post(schedule + "/assign", headers=headers, json=data).is_success
        for view in ("scheduled", "reports"):
            export = client.get(schedule + "/" + view, params={"format":"csv"}).text
            assert second in export and first not in export
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set active=false where id=1")
        retained = client.get(followups + "/1/form").json()["employees"]
        assert {"id": 1, "label": first} in retained
        assert all(e["id"] != 1 for e in client.get(followups + "/form").json()["employees"])
        assert client.get(schedule.replace("/3/", "/4/") + "/assign").status_code == 403


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_deferred_pages_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.deferred_work_orders(work_order_number,title,status,created_at,updated_at)
            select 'Order-' || n, 'Floor service', case when n <= 28 then 'Available' else 'Completed' end,
                   now(), now() from generate_series(1,56) n
        """)
    run_browser_workflow(monkeypatch, "deferred_pages.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_operation_edit_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set full_name='Field Technician', employee_number='E' || id;
            insert into fp_member.deferred_work_orders(title,status,created_at,updated_at)
            values('Unclassified order','Available',now(),now());
            update fp_member.followups set vendor='Fixture vendor' where id=1;
        """)
    run_browser_workflow(monkeypatch, "operation_edits.cjs")
    with api_environment.connect() as conn:
        assert conn.exec_driver_sql("""select followup_type,category,priority,organization,internal_notes
            from fp_member.followups where id=1""").one() == (None,None,None,None,"Checked by admin")
        assert conn.exec_driver_sql("""select work_order_type,priority,description,notes
            from fp_member.deferred_work_orders""").one() == (None,None,None,"Updated by admin")
        assert conn.scalar(text("""select count(*) from fp_member.followups where status='Completed'
            and assigned_employee_id=1 and completed_date is not null and priority='Urgent'""")) == 3
        assert conn.scalar(text("select count(*) from fp_member.uploaded_files where file_name='missing.png'")) == 1


def test_followup_create_complete_and_workspace_isolation(api_environment, monkeypatch):
    import json
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/operations/followups"
    headers = {"Origin": origin}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        form = client.get(base + "/form").json()
        options = base + "/options/vendor"
        created = client.post(options, headers=headers, json={"value": "Fixtures - Repair", "notes": "Preferred vendor"})
        assert created.status_code == 200
        option_id = created.json()["id"]
        assert client.get(options.replace("/3/", "/4/")).status_code == 403
        assert client.post(options.replace("/3/", "/4/"), headers=headers, json={"deactivate": option_id}).status_code == 403
        assert client.post(base + "/options/category", headers=headers, json={"deactivate": option_id}).status_code == 404
        assert "Fixtures - Repair" in client.get(base + "/form").json()["lookups"]["vendor"]
        assert client.post(options, headers=headers, json={"deactivate": option_id}).status_code == 200
        assert client.get(options).json()[0]["active"] is False
        assert "Fixtures - Repair" not in client.get(base + "/form").json()["lookups"]["vendor"]
        assert client.post(options, headers=headers, json={"value": "fixtures repair"}).json()["id"] == option_id
        assert client.get(options).json() == [{"id": option_id, "value": "fixtures repair", "notes": "", "active": True}]
        data = {**form["values"], "issue_title": "Confirm cooler repair", "issue_description": "Call the vendor",
                "followup_type": form["lookups"]["followup_type"][0], "category": "Maintenance", "priority": "High",
                "status": "Open", "store_id": form["stores"][0]["id"], "assigned_employee_id": form["employees"][0]["id"]}
        assert client.post(base.replace("/3/", "/4/") + "/form", headers=headers, json=data).status_code == 403
        assert client.post(base + "/form", headers=headers, json={**data, "store_id": 99999}).status_code == 400
        attachment = ("work-note.csv", b"record,note\n1,Fixture\n", "text/csv")
        invalid = client.post(base + "/form", headers=headers, data={"record": json.dumps(data)},
                              files={"attachment": ("bad.pdf", b"Not a PDF", "application/pdf")})
        assert invalid.status_code == 400
        assert client.get(base, params={"q": data["issue_title"]}).json()["total"] == 0
        response = client.post(base + "/form", headers=headers, data={"record": json.dumps(data)},
                               files={"attachment": attachment})
        assert response.status_code == 200
        identifier = response.json()["id"]
        url = f"{base}/{identifier}/form"
        attachment_url = f"{base}/{identifier}/attachments"
        files = client.get(attachment_url).json()
        assert len(files) == 1 and files[0]["file_name"] == "work-note.csv"
        assert client.get(f"{attachment_url}/{files[0]['id']}").content == attachment[1]
        from src import react_api
        read_file = react_api.read_file

        async def disconnect_manager(request, limit):
            upload = await read_file(request, limit)
            with api_environment.begin() as conn:
                conn.exec_driver_sql("update public.app_users set manager_user_id=null where id=3")
            return upload

        assert client.post("/api/login", headers=headers,
                           json={"identifier": "manager", "password": "test-password"}).is_success
        upload_headers = {**headers, "Content-Type": "application/octet-stream"}
        with monkeypatch.context() as patch:
            patch.setattr(react_api, "read_file", disconnect_manager)
            assert client.post(attachment_url, headers=upload_headers, params={"name": "later.csv"},
                               content=attachment[1]).status_code == 403
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(attachment_url).json() == files
        history = base + "/attachment-history"
        rows = client.get(history).json()["rows"]
        assert any(row["file_name"] == "missing.png" and not row["available"] for row in rows)
        match = client.get(history, params={"q": data["issue_title"]}).json()
        assert match["total"] == 1 and match["rows"][0]["available"] is True
        assert match["rows"][0]["related_id"] == identifier
        assert client.get(history.replace("/3/", "/4/")).status_code == 403
        assert client.get(base, params={"category": ""}).json()["total"] == 2
        assert client.get(base, params={"category": "Maintenance"}).json()["rows"][0]["id"] == identifier
        matching = {"queue": "attention", "store": "101", "priority": "High"}
        assert client.get(base, params=matching).json()["rows"][0]["id"] == identifier
        assert client.get(base, params={**matching, "overdue": "true"}).json()["total"] == 0
        workbook = client.get(base, params={**matching, "format": "xlsx"})
        assert workbook.status_code == 200
        rows = list(load_workbook(BytesIO(workbook.content), read_only=True)["Report"].values)
        assert rows[1][rows[0].index("issue_title")] == data["issue_title"]
        assert rows[1][rows[0].index("owner")] == form["employees"][0]["label"]
        assert client.get(base, params={**matching, "format": "csv"}).content.count(b"Confirm cooler repair") == 1
        assert client.get(base, params={"format": "pdf"}).content.startswith(b"%PDF-")
        assert client.get(base.replace("/3/", "/4/"), params={"format": "xlsx"}).status_code == 403
        record = client.get(url).json()["values"]
        assert record["issue_description"] == "Call the vendor" and record["status"] == "Open"
        assert client.post(url, headers=headers, json={**record, "status": "Completed"}).status_code == 200
        assert client.post(url, headers=headers, json=record).status_code == 409
        assert client.get(url).json()["values"]["status"] == "Completed"
        assert client.get(base, params=matching).json()["total"] == 0
        assert client.get(base, params={"queue": "completed"}).json()["rows"][0]["id"] == identifier
        assert client.get(base, params={"q": "Confirm cooler repair"}).json()["rows"][0]["id"] == identifier
        with api_environment.connect() as connection:
            assert connection.scalar(text("select completed_date from fp_member.followups where id = :id"),
                                     {"id": identifier}) == date.today()
        _undo_operation(client, headers, "Edit follow-up")
        assert client.get(url).json()["values"]["status"] == "Open"
        assert client.get(f"{attachment_url}/{files[0]['id']}").content == attachment[1]
        _undo_operation(client, headers, "Change follow-up dropdown")
        assert client.get(options).json()[0]["active"] is False
    with api_environment.connect() as connection:
        assert connection.scalar(text("select completed_date from fp_member.followups where id = :id"),
                                 {"id": identifier}) is None
        assert connection.scalar(text("select count(*) from fp_member.audit_log where record_id = :id and table_name = 'followups'"),
                                 {"id": identifier}) == 2


def _seed_work_order_groups(engine):
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, normalized_status, pm_technician,
                 category, subcategory, work_type, first_seen_at, last_seen_at,
                 present_in_latest_upload, created_at, updated_at)
            SELECT 'member', 'cancel-' || n || '-' || i, n::text, 'Canceled',
                   CASE WHEN i=1 THEN '' ELSE 'Field Technician' END,
                   'Fixtures', 'Group ' || n, 'Planned Maintenance', now(), now(), true, now(), now()
            FROM generate_series(1001,1101) n CROSS JOIN generate_series(1,3) i
        """)


def test_work_order_group_pages(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    _seed_work_order_groups(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        filters = {"analysis": "cancellations", "summary_page": 2, "repeat_page": 4}
        result = client.get(path, params=filters).json()
        assert result["summary_total"] == result["repeat_total"] == 101
        assert result["total"] == 303 and len(result["rows"]) == 25
        assert len(result["summary"]) == 1 and result["summary"][0]["store_number"] == "1101"
        assert result["summary"][0]["technicians_involved"] == "Field Technician, Unassigned"
        assert [row["store_number"] for row in result["repeats"]] == [str(n) for n in range(1091, 1102)]
        download = client.get(path, params={**filters, "format": "repeats"})
        rows = list(load_workbook(BytesIO(download.content), read_only=True)["Report"].values)
        assert len(rows) == 102 and rows[-1] == ("1101", 3)
        assert client.get(path.replace("/3/", "/4/"), params=filters).status_code == 403
        for field in ("repeat_page", "summary_page"):
            assert client.get(path, params={**filters, field: "0"}).status_code == 400
        category = {"analysis": "category", "analysis_mode": "Planned Maintenance",
                    "analysis_category": "Fixtures", "analysis_subcategory": "Group 1001", "summary_page": 2}
        result = client.get(path, params=category).json()
        assert result["total"] == 3 and result["summary_total"] == 101
        assert result["summary"][0]["subcategory"] == "Group 1101"
        download = client.get(path, params={**category, "format": "xlsx"})
        assert len(list(load_workbook(BytesIO(download.content), read_only=True)["Report"].values)) == 4
        # The category button deliberately omits the optional chart drill-down, as on Streamlit.
        del category["analysis_subcategory"]
        download = client.get(path, params={**category, "format": "xlsx"})
        assert len(list(load_workbook(BytesIO(download.content), read_only=True)["Report"].values)) == 304


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_work_order_group_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook

    _seed_work_order_groups(api_environment)
    export = tmp_path / "category.xlsx"
    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(export))
    run_browser_workflow(monkeypatch, "work_order_groups.cjs", timeout=480)
    headers, *rows = load_workbook(export, read_only=True)["Report"].values
    assert len(rows) == 303
    assert {row[headers.index("subcategory")] for row in rows} == {f"Group {n}" for n in range(1001, 1102)}


def test_work_order_review_panels_and_exports(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.pm_work_order_snapshots
            SET normalized_status = 'Canceled', pm_technician = 'Field Technician', close_notes = 'Rain delay',
                duration_status = 'Above Expected Range', actual_work_duration_minutes = 75, expected_max_minutes = 60
            WHERE work_order_id = 'WO-member';
            INSERT INTO fp_member.pm_work_order_snapshots
                (workspace_key, work_order_id, store_number, normalized_status, pm_technician, close_notes, duration_status,
                 first_seen_at, last_seen_at, present_in_latest_upload, created_at, updated_at)
            VALUES ('member', 'WO-repeat', '101', 'Canceled', 'Field Technician', 'Rain delay', 'Missing Duration',
                    now(), now(), true, now(), now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        duration = client.get(path, params={"analysis": "duration"}).json()
        assert duration["total"] == 1 and duration["rows"][0]["expected_max_minutes"] == 60
        assert duration["rows"][0]["duration_display"] == "1 hr 15 min"
        blank_filter = {"analysis": "category", "analysis_category": "Blank"}
        blank_rows = client.get(path, params=blank_filter).json()["rows"]
        assert len(blank_rows) == 2 and all(row["line_of_service"] == "Blank" for row in blank_rows)
        blank_export = client.get(path, params=blank_filter | {"format": "xlsx"})
        headers, *details = load_workbook(BytesIO(blank_export.content), read_only=True)["Report"].values
        for key in ("category", "subcategory", "line_of_service"):
            assert [row[headers.index(key)] for row in details] == ["Blank", "Blank"]
        assert {row["status"] for row in duration["counts"]} == {"Above Expected Range", "Missing Duration"}
        duration_file = client.get(path, params={"analysis": "duration", "format": "xlsx"})
        assert len(list(load_workbook(BytesIO(duration_file.content), read_only=True)["Report"].values)) == 2
        filters = {"analysis": "cancellations", "repeat_threshold": 2, "cancel_short_description": "rain"}
        canceled = client.get(path, params=filters).json()
        assert canceled["total"] == 2 and canceled["repeat_total"] == 1
        assert canceled["summary"][0]["technicians_involved"] == "Field Technician"
        assert client.get(path, params={**filters, "repeat_threshold": 3}).json()["repeat_total"] == 0
        assert client.get(path, params={**filters, "analysis_technician": "someone else"}).json()["total"] == 0
        repeats = client.get(path, params={**filters, "format": "repeats"})
        assert list(load_workbook(BytesIO(repeats.content), read_only=True)["Report"].values)[1] == ("101", 2)
        assert client.get(path.replace("/3/", "/4/"), params=filters).status_code == 403


def test_work_order_import_persists_baseline_and_changes(api_environment, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from openpyxl import Workbook, load_workbook
    from starlette.testclient import TestClient
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from src import pm_work_order_analytics as legacy, utils
    from src.react_api import create_app
    from src.react_workflows import workspace_session

    def workbook(status, duplicates=False):
        output = BytesIO()
        book = Workbook()
        book.active.append(["Work Order", "WO ID", "Status", "Store Number"])
        book.active.append(["WO-member", "alternate", status, "101"])
        if duplicates:
            for _ in range(100):
                book.active.append(["WO-member", "alternate", status, "101"])
        book.save(output)
        return output.getvalue()

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders/import"
    headers = {"Origin": origin, "Content-Type": "application/octet-stream"}
    params = {"name": "work-orders.xlsx"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        first = workbook("Open")
        preview = client.post(path, params=params, headers=headers, content=first)
        assert preview.status_code == 200
        assert preview.json()["validation"]["can_import"]
        assert preview.json()["rows"][0]["store_number"] == "101"
        assert {"line_of_service", "actual_work_duration_minutes", "closed_by"} <= preview.json()["rows"][0].keys()
        assert preview.json()["validation"]["ambiguous"]["work_order_id"]["other_candidates"] == ["WO ID"]
        duplicate_body = workbook("Open", duplicates=True)
        duplicate = client.post(path, params=params, headers=headers, content=duplicate_body).json()
        assert len(duplicate["duplicates"]) == 100 and duplicate["duplicate_preview_count"] == 101
        assert duplicate["validation"]["duplicate_unique_work_order_ids"] == 1
        assert duplicate["validation"]["duplicate_row_count"] == 100
        duplicate_params = {**params, "format": "duplicates", "digest": duplicate["digest"]}
        download = client.post(path, params=duplicate_params, headers=headers, content=duplicate_body)
        assert download.status_code == 200
        duplicate_rows = list(load_workbook(BytesIO(download.content), read_only=True)["Report"].values)
        assert len(duplicate_rows) == 102 and duplicate_rows[-1][1] == "WO-member"
        assert client.post(path, params=duplicate_params, headers=headers, content=first).status_code == 400
        assert client.get(path.replace("/import", "/history")).json()["total"] == 0
        confirm = {**params, "confirm": "true", "digest": preview.json()["digest"]}
        assert client.post(path.replace("/3/", "/4/"), params=confirm, headers=headers, content=first).status_code == 403
        second = workbook("Closed Complete")
        assert client.post(path, params=confirm, headers=headers, content=second).status_code == 400
        assert client.post(path, params=confirm, headers=headers, content=first).json()["baseline"]
        replay = client.post(path, params=confirm, headers=headers, content=first)
        assert replay.status_code == 400 and "latest upload" in replay.text
        repeat = client.post(path, params=params, headers=headers, content=first).json()
        assert repeat["same_worksheet"] and repeat["previous_upload"] == 1
        assert repeat["digest"] != confirm["digest"]
        assert client.get(path.replace("/import", "/history")).json()["total"] == 1
        second_digest = client.post(path, params=params, headers=headers, content=second).json()["digest"]
        updated = client.post(path, params={**confirm, "digest": second_digest}, headers=headers, content=second)
        assert updated.status_code == 200 and updated.json()["newly_closed_count"] == 1
        assert client.get(path.replace("/import", "")).json()["rows"][0]["normalized_status"] == "Completed"
        assert client.get(path.replace("/import", "/history")).json()["total"] == 2
        changes = path.replace("/import", "/changes")
        filters = {"run": updated.json()["upload_run_id"], "event_type": "NEWLY_COMPLETED"}
        data = client.get(changes, params=filters).json()
        assert data["total"] == 1 and data["rows"][0]["work_order_id"] == "WO-member"
        default = client.get(changes, params={"default_event_type": "completed"}).json()
        assert default["selected_types"] == ["NEWLY_COMPLETED"] and default["rows"] == data["rows"]
        assert client.get(changes).json()["selected_types"] == []
        assert client.get(changes, params={"run": 1, "default_event_type": "completed"}).json()["selected_types"] == []
        assert data["daily"][0]["total"] == data["technicians"][0]["total"] == 1
        assert client.get(changes, params={"run": 1}).json()["total"] == 0
        assert client.get(changes, params={"run": 999}).status_code == 404
        assert client.get(changes.replace("/3/", "/4/")).status_code == 403
        excel = client.get(changes, params={**filters, "format": "xlsx"})
        assert excel.status_code == 200
        default_excel = client.get(changes, params={"default_event_type": "completed", "format": "xlsx"})
        assert default_excel.status_code == 200
        rows = list(load_workbook(BytesIO(excel.content), read_only=True)["Report"].values)
        assert list(load_workbook(BytesIO(default_excel.content), read_only=True)["Report"].values) == rows
        assert len(rows) == 2 and rows[1][2] == "WO-member" and rows[1][5] == "NEWLY_COMPLETED"
        react_history = client.get(path.replace("/import", "/history")).json()["rows"]
        history_file = client.get(path.replace("/import", "/history"), params={"format": "xlsx"})
        history_sheet = load_workbook(BytesIO(history_file.content))["Report"]
        assert history_sheet.freeze_panes == "A2" and history_sheet.auto_filter.ref == "A1:M3"
        assert history_sheet["A1"].font.bold and history_sheet.sheet_view.showGridLines is False

    @contextmanager
    def isolated_legacy_session(*_):
        with workspace_session(api_environment, "fp_outside") as session:
            yield session
            session.commit()

    monkeypatch.setattr(legacy, "analytics_session", isolated_legacy_session)
    monkeypatch.setattr(legacy, "ensure_analytics_ready", lambda: None)
    monkeypatch.setattr(legacy, "workspace_key", lambda: "outside")
    monkeypatch.setattr(legacy, "current_user_label", lambda: "Fixture")
    for name in ("apply_theme", "sidebar_nav", "ensure_database_or_stop"):
        monkeypatch.setattr(utils, name, lambda script="app.py": None)
    monkeypatch.setattr(utils, "require_login", lambda: True)
    upload = SimpleNamespace(name=params["name"], getvalue=lambda: first)
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: upload)
    legacy_file = Path(__file__).resolve().parents[1] / "pages/19_PM_Work_Order_Analytics.py"
    page = AppTest.from_file(legacy_file, default_timeout=30).run()
    assert not page.exception
    next(button for button in page.button if button.label == "Import and Compare").click().run()
    assert not page.exception
    upload.getvalue = lambda: second
    page.run()
    next(button for button in page.button if button.label == "Import and Compare").click().run()
    assert not page.exception
    fields = ["row_count", "work_order_count", "new_count", "changed_count", "newly_closed_count", "newly_canceled_count", "validation_status"]
    assert legacy.upload_runs_df()[fields].to_dict("records") == [{key: row[key] for key in fields} for row in react_history]
    assert list(next(history_sheet.values)) == legacy.upload_runs_df().columns.tolist()
    assert [dict(zip(next(history_sheet.values), row))["work_order_count"]
            for row in list(history_sheet.values)[1:]] == legacy.upload_runs_df().work_order_count.tolist()
    legacy_events = legacy.query_events_df()
    assert list(rows[0]) == legacy_events.columns.tolist()
    completed = legacy_events[legacy_events.event_type == "NEWLY_COMPLETED"]
    assert [row[2:] for row in rows[1:]] == [
        tuple(value or None for value in event[2:]) for event in completed.itertuples(index=False, name=None)
    ]


def test_work_order_reversal_guards(api_environment, monkeypatch):
    from openpyxl import Workbook, load_workbook
    from starlette.testclient import TestClient
    from src import react_workflows
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    root = "/api/workspaces/3/"
    path = root + "work-orders/import"
    undo = root + "undo"
    history = root + "work-orders/history?archive=reversed"
    book = Workbook()
    book.active.append(["Work Order", "Status", "Store Number"])
    book.active.append(["WO-member", "Completed", "101"])
    book.active.append(["WO-second", "Open", "303"])
    monkeypatch.setattr("src.work_order_undo.PART_ROWS", 1)
    output = BytesIO()
    book.save(output)
    monkeypatch.setattr(react_workflows, "WORK_ORDER_EXPORT_SIZE", 1)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        def login(user):
            assert client.post("/api/login", json={"identifier":user, "password":"test-password"}).is_success

        login("manager")
        params = {"name":"review.xlsx"}
        headers = {"Content-Type":"application/octet-stream"}
        preview = client.post(path, params=params, headers=headers, content=output.getvalue()).json()
        saved = client.post(path, params={**params, "digest":preview["digest"], "confirm":"true"},
                            headers=headers, content=output.getvalue())
        assert saved.json()["undo_available"]
        version = client.get(undo).json()["version"]
        action = {"version":version, "confirmation":"UNDO"}
        assert client.post(undo, json=dict(action, confirmation="")).status_code == 400
        assert client.post(undo, json=dict(action, version="old")).status_code == 409
        assert client.post(undo.replace("/3/", "/4/"), json=action).status_code == 403
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pm_work_order_snapshots set location='Edited' where work_order_id='WO-second'")
        assert client.post(undo, json=action).status_code == 409
        assert client.get(history).json()["total"] == 0
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pm_work_order_snapshots set location='' where work_order_id='WO-second'")
        login("admin")
        restored = client.post(undo, json=action)
        assert restored.is_success, restored.text
        assert client.post(undo, json=action).status_code == 409
        login("member")
        summary = client.get(history).json()
        assert summary["total"] == 1 and summary["rows"][0]["orders"] == 2
        link = history + "&format=xlsx&id=" + str(summary["rows"][0]["id"]) + "&section=orders"
        assert client.get(link.replace("/3/", "/4/")).status_code == 403
        assert client.get(link + "&page=3").status_code == 404
        assert client.get(link.replace("section=orders","section=users")).status_code == 404
        for page, code in [(1,"WO-member"), (2,"WO-second")]:
            report = client.get(link + "&page=" + str(page))
            rows = list(load_workbook(BytesIO(report.content), read_only=True).active.values)
            assert len(rows) == 2 and code in rows[1] and "WO-outside" not in rows[1]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pm_work_order_snapshots where normalized_status='Open'")) == 2


def test_work_order_undo_chunks_and_failure_rollback(api_environment):
    from src import work_order_undo as rollback
    from src.react_workflows import workspace_session
    from src.react_territories import TerritoryConflict
    from src.react_undo import latest

    actor = {"username":"member"}
    with workspace_session(api_environment, "fp_member") as session:
        session.execute(text("""
            insert into pm_work_order_snapshots (workspace_key, work_order_id, normalized_status, first_seen_at,
                last_seen_at,present_in_latest_upload,created_at,updated_at)
            select 'member','PM-'||i,'Open',now(),now(),true,now(),now() from generate_series(1,1000) i
        """))
        run = session.scalar(text("""insert into pm_work_order_upload_runs (workspace_key,uploaded_at,created_at,
            updated_at,work_order_count,changed_count) values ('member',now(),now(),now(),1001,0) returning id"""))
        point = rollback.remember(session, "member", run)
        assert len(point[1]) == 3
        session.execute(text("update pm_work_order_snapshots set normalized_status='Completed' where workspace_key='member'"))
        rollback.seal(session, "member", run, point)
        session.commit()
    with workspace_session(api_environment, "fp_member") as session:
        review = latest(session, "fp_member", actor, slug="member")
        body = {"version":review["version"], "confirmation":"UNDO"}
        with pytest.raises(TerritoryConflict):
            latest(session, "fp_member", actor, body, slug="outside")
        with session.begin_nested() as trial:
            session.execute(text("delete from undo_snapshots where id=:id"), {"id":point[1][1][0]})
            with pytest.raises(TerritoryConflict, match="incomplete"):
                latest(session, "fp_member", actor, body, slug="member")
            assert session.scalar(text("select count(*) from pm_work_order_snapshots where normalized_status='Completed'")) == 1001
            trial.rollback()
        latest(session, "fp_member", actor, body, slug="member")
        session.commit()
    with workspace_session(api_environment, "fp_member") as session:
        assert not latest(session, "fp_member", actor, slug="member")["available"]
        assert session.scalar(text("select count(*) from pm_work_order_snapshots where normalized_status='Open'")) == 1002
        assert session.scalar(text("""select max(jsonb_array_length(snapshot_json::jsonb))
            from undo_snapshots where action_label='Work order data part v1'""")) == 500


def test_work_order_duration_rules_persist_and_are_workspace_scoped(api_environment):
    from starlette.testclient import TestClient
    from src.pm_work_order_analytics import matching_rule
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders/duration-rules"
    headers = {"Origin": origin}
    rule = {"rule_name": "Pump inspection", "category": "Equipment", "short_description_pattern": "pump",
            "min_minutes": 10, "max_minutes": 60, "notes": "Fixture"}
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers=headers,
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        assert client.get(path).json() == []
        assert client.post(path, json=rule).status_code == 403
        assert client.post(path.replace("/3/", "/4/"), headers=headers, json=rule).status_code == 403
        assert client.post(path, headers=headers, json={**rule, "min_minutes": 120}).status_code == 400
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.pm_work_order_duration_rules
                    (workspace_key, rule_name, active, created_at, updated_at)
                values ('outside', 'Other rule', true, now(), now())
            """)
        assert client.post(path, headers=headers, json=rule).status_code == 201
        saved = client.get(path).json()
        assert len(saved) == 1 and saved[0]["rule_name"] == "Pump inspection"
        assert matching_rule({"category": "Equipment", "short_description": "Check pump"}, saved)["max_minutes"] == 60
        undo = "/api/workspaces/3/undo"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pm_work_order_duration_rules set rule_name='Keep' where workspace_key='outside'")
        review = client.get(undo).json()
        assert review["targeted"]
        assert review["tables"] == [dict(table="pm_work_order_duration_rules", restore=0, update=0, remove=1)]
        body = {"confirmation": "UNDO", "version": review["version"]}
        assert client.post(undo, headers=headers, json=body).is_success
        assert client.get(path).json() == []
        with api_environment.begin() as conn:
            assert conn.scalar(text("select rule_name from fp_member.pm_work_order_duration_rules")) == "Keep"


def test_prior_analytics_current_comparison(api_environment):
    from starlette.testclient import TestClient
    from src.database import write_undo_snapshot
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update pm_work_order_snapshots set pm_technician='Previous technician',
                actual_work_start='2026-03-01 15:20:35', actual_work_duration_minutes=55.5;
            insert into pm_work_order_snapshots
                (workspace_key,work_order_id,store_number,normalized_status,first_seen_at,last_seen_at,
                 present_in_latest_upload,created_at,updated_at)
            values ('member','WO-missing','102','Completed',now(),now(),true,now(),now()),
                   ('member','WO-same','103','Open',now(),now(),true,now(),now());
        """)
        write_undo_snapshot(conn, ["pm_work_order_snapshots"], "PM work order upload")
        conn.exec_driver_sql("""
            update pm_work_order_snapshots set workspace_key='outside', pm_technician='Other area'
                where work_order_id='WO-missing';
            update pm_work_order_snapshots set pm_technician='Current technician',
                actual_work_duration_minutes=66, present_in_latest_upload=false
                where work_order_id='WO-member';
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        version = client.get(path).json()["version"]
        params = {"comparison":version, "section":"orders"}
        response = client.get(path, params=params)
        assert response.is_success and "Other area" not in response.text
        rows = {row["work_order_id"]: row for row in response.json()["rows"]}
        assert set(rows) == {"WO-member", "WO-same", "WO-missing"}
        assert rows["WO-same"]["differences"] == []
        assert rows["WO-missing"]["presence"] == "No current record"
        assert rows["WO-missing"]["differences"] is None
        changed = rows["WO-member"]
        assert changed["presence"] == "Absent from latest upload"
        assert changed["current_technician"] == "Current technician"
        assert [event["event_type"] for event in changed["differences"]] == [
            "TECHNICIAN_CHANGED", "WORK_DURATION_CHANGED"]
        assert client.post(path, json={"confirmation":"UNDO","version":version}).status_code == 409


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_prior_analytics_recovery_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.database import write_undo_snapshot
    from src.react_api import create_app

    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(tmp_path))
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into pm_work_order_change_events
                (workspace_key,work_order_id,event_type,new_value,detected_at,created_at,updated_at)
            select workspace_key,work_order_id,'STATUS_CHANGED','=1+1',now(),now(),now()
            from pm_work_order_snapshots
        """)
        write_undo_snapshot(conn, ["pm_work_order_snapshots", "pm_work_order_change_events"], "PM work order upload")
        conn.exec_driver_sql("update pm_work_order_snapshots set normalized_status='Completed'")
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        review = client.get(path).json()
        assert review["analytics"] == {"orders": 1, "events": 1}
        for section, field, value in (("orders","normalized_status","Open"), ("events","new_value","=1+1")):
            params = {"comparison": review["version"], "section":section, "q":"WO-member"}
            result = client.get(path, params=params).json()
            assert result["total"] == 1 and result["rows"][0][field] == value
            assert "workspace_key" not in result["rows"][0] and "source_hash" not in result["rows"][0]
            assert client.get(path, params=params | {"q":"outside"}).json()["total"] == 0
            assert client.get(path, params=params | {"page":2}).json()["rows"] == []
            assert client.get(path, params=params | {"comparison":"stale"}).status_code == 409
            assert client.get(path, params=params | {"section":"invalid"}).status_code == 400
            assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        for part in ["0", "2", "bad"]:
            assert client.get(path + "?recovery=orders-" + review["version"] + "-" + part).status_code == 409
        assert client.get(path + "?recovery=orders-stale").status_code == 409
        assert client.get("/api/workspaces/4/undo?recovery=orders-" + review["version"]).status_code == 403
        assert client.post(path, json={"confirmation":"UNDO", "version":review["version"]}).status_code == 409
    run_browser_workflow(monkeypatch, "prior_analytics.cjs")
    for role in ["member", "manager", "admin"]:
        for key, expected in [("orders","Open"), ("events","=1+1")]:
            sheet = load_workbook(tmp_path / f"{role}-{key}.xlsx")["Report"]
            rows = list(sheet.values)
            assert len(rows) == 2 and expected in rows[1] and "WO-member" in rows[1]
            assert "workspace_key" not in rows[0] and all(cell.data_type != "f" for cell in sheet[2])
    with api_environment.connect() as conn:
        assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
        assert conn.scalar(text("select count(*) from fp_member.pm_work_order_snapshots where normalized_status='Completed'")) == 2


def seed_prior_assignments(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""insert into fp_member.undo_snapshots
            (action_label,table_names,snapshot_json,created_at)
            values ('PMT cycle assignment changes','stores, teams, map_areas, pmt_assignment_changes',
            '{"stores":[{"id":1,"store_number":"101","assigned_pmt_employee_id":null},
            {"id":99,"store_number":"=1+1","assigned_pmt_employee_id":42}],
            "teams":[],"map_areas":[],"pmt_assignment_changes":[]}',now())""")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_prior_assignments_browser(api_environment, monkeypatch):
    seed_prior_assignments(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                 work_type,status,rain_delay,created_at,updated_at)
            select 1,'2027-01-10',n,1,2,1,'PMT','Completed',false,now(),now()
            from generate_series(2,26) n;
        """)
        conn.exec_driver_sql("""
            update fp_member.undo_snapshots set snapshot_json = jsonb_set(snapshot_json::jsonb, '{stores}',
                (snapshot_json::jsonb->'stores') || (select jsonb_agg(jsonb_build_object(
                 'id', n, 'store_number', 'Lost-' || n, 'assigned_pmt_employee_id', null))
                 from generate_series(200,228) n))::text
        """)
    run_browser_workflow(monkeypatch, "prior_assignments.cjs")


def test_prior_assignments(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    seed_prior_assignments(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        data = client.get(path).json()
        assert data["changed"] == data["unmatched"] == 1
        params = {"comparison": data["version"], "status": "Changed", "q": "field TECH"}
        matches = client.get(path, params=params).json()
        assert matches["total"] == 1 and matches["rows"][0]["Store"] == "101"
        assert client.get(path, params=params | {"page": 2}).json()["rows"] == []
        assert client.get(path, params=params | {"status": "Unmatched"}).json()["total"] == 0
        assert client.get(path, params=params | {"status": "invalid"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        link = path + "?recovery=assignments-" + data["version"] + "-1"
        assert client.get(link.replace("/3/", "/1/")).status_code in (403,404)
        sheet = load_workbook(BytesIO(client.get(link).content)).active
        assert sheet["A2"].value == "101" and sheet["B2"].value == "Unassigned"
        assert sheet["A3"].data_type == "s" and sheet["D3"].value == "Unmatched"
        assert client.post(path, json={"confirmation":"UNDO", "version":data["version"]}).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores")) == 1
            assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=null")
        assert client.get(link).status_code == 409
        assert client.get(path, params=params).status_code == 409
        assert client.get(path).json()["changed"] == 0


def test_prior_assignment_plan_review(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_prior_assignments(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                 work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-02-10',2,1,2,1,'PMT','Completed',false,now(),now()),
                   (1,'2027-02-11',3,1,2,1,'PMT','Cancelled',false,now(),now()),
                   (1,'2027-02-12',4,1,2,1,'Calibration','Scheduled',false,now(),now()),
                   (1,'2027-08-15',5,1,2,1,'PMT','Scheduled',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        owners = client.get(path).json()["version"]
        params = {"prior_run": "1", "owners_version": owners}
        review = client.get(path, params=params).json()
        assert review["total"] == review["changed"] == 2
        first, second = review["priorOwners"]
        assert first["Scheduled PMT"] == first["Current PMT"] == "Field Technician (#1)"
        assert second["Scheduled PMT"] == "Second PMT (#2)" and second["Previous PMT"] == "Unassigned"
        assert second["Date"] == "2027-02-10" and second["Status"] == "Completed"
        query = dict(params, comparison=review["version"], q="second")
        assert client.get(path, params=query).json()["rows"] == [second]
        assert client.get(path, params=dict(query, page=2)).json()["rows"] == []
        assert client.get(path, params=dict(params, prior_run=2)).status_code == 409
        assert client.get(path, params=dict(params, prior_run=-1)).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        assert client.post(path, params=params, json={"confirmation":"UNDO","version":owners}).status_code == 400
        export = dict(params, recovery="assignments-" + review["version"] + "-1")
        sheet = load_workbook(BytesIO(client.get(path, params=export).content)).active
        assert list(sheet.values)[2] == tuple(second.values())
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set schedule_date='2027-01-15' where id=1")
        assert client.get(path, params=export).status_code == 409
        assert client.get(path, params=query).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pmt_schedule_runs set status='Snapshot' where id=1")
        history = client.get(path, params=params).json()
        assert history["total"] == 2 and history["priorOwners"][0]["Selected plan"].endswith("Snapshot")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2")
        assert client.get(path, params=params).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 1
            assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 5


def test_legacy_undo_incompatible_snapshots_are_preserved(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/undo"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        for tables, raw in [
            ("stores", "{"),
            ("employees, stores", '{"stores":[]}'),
            ("stores", '{"stores":[{"id":1,"obsolete":true}]}'),
            ("app_users", '{"app_users":[]}'),
        ]:
            with api_environment.begin() as conn:
                conn.execute(text("""insert into fp_member.undo_snapshots
                    (action_label,table_names,snapshot_json,created_at) values ('Fixture',:tables,:raw,now())"""),
                    {"tables": tables, "raw": raw})
            for response in (client.get(path), client.post(path, json={"confirmation":"UNDO", "version":"invalid"})):
                assert response.status_code == 409
                assert "not compatible" in response.text
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 4
            assert conn.scalar(text("select store_number from fp_member.stores")) == "101"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.undo_snapshots
                (action_label,table_names,snapshot_json,created_at)
                values ('PMT cycle assignment changes','stores','{"stores":[]}',now())""")
        for response in (client.get(path), client.post(path, json={"confirmation":"UNDO", "version":"invalid"})):
            assert response.status_code == 409 and "omits the published route" in response.text
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.undo_snapshots")) == 5
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores")) == 1
            assert conn.scalar(text("select employee_id from fp_member.schedule_items")) == 1


def test_work_order_history_and_excel_are_workspace_scoped(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.pm_work_order_upload_runs
                (workspace_key, uploaded_at, original_filename, row_count, work_order_count, created_at, updated_at)
            select 'member', '2027-01-01'::timestamp + n * interval '1 hour', 'run-' || n || '.xlsx',
                   n, n, now(), now() from generate_series(1, 26) as n;
            insert into fp_member.pm_work_order_upload_runs
                (workspace_key, uploaded_at, original_filename, created_at, updated_at)
            values ('outside', now(), 'outside.xlsx', now(), now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/work-orders/history"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        first = client.get(path).json()
        assert first["total"] == 26 and len(first["rows"]) == 25
        assert first["rows"][0]["original_filename"] == "run-26.xlsx"
        assert client.get(path, params={"page": 2}).json()["rows"][0]["original_filename"] == "run-1.xlsx"
        result = client.get(path, params={"format": "xlsx"})
        assert result.status_code == 200
        rows = list(load_workbook(BytesIO(result.content), read_only=True)["Report"].values)
        assert len(rows) == 27 and rows[-1][3] == "run-1.xlsx"
        assert client.get(path.replace("/3/", "/4/"), params={"format": "xlsx"}).status_code == 403


def test_equipment_team_rankings_and_technician_drilldown(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/team"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        response = client.get(path)
        assert response.status_code == 200
        data = response.json()
        assert data["leaderboard"][0]["completion"] == .5
        assert data["workload"] == [{"technician": "Field Technician", "closed": 1, "accepted": 1, "wip": 0}]
        assert data["scheduled"][0]["partial"] == 1
        assert client.get(path, params={"view": "No open work orders"}).json()["ranked"] == []
        detail = client.get(path, params={"technician": "Field Technician", "mode": "Open only", "store": "00101"}).json()["detail"]
        assert detail["totals"]["total"] == 2
        assert detail["monthly"][0]["scheduled_stores"] == 1
        assert [row["wo"] for row in detail["rows"]] == ["WO-open"]
        assert client.get(path, params={"technician": "Other"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""insert into fp_member.equipment_reporting_work_orders
            (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
             director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            select 1,'TEST-'||i,(800+i)::text,(800+i)::text,'PM','Tech Person '||i,'tech person '||i,true,'Area Manager','area manager',
             'Regional Manager','Director','Accepted','Accepted','Bean-to-Cup','','','','','','',''
            from generate_series(1,14) i""")
        assert client.get(path).json()["total"] == 1
        ordered = client.get(path, params={"view":"Highest workload", "rank":"Lowest completion",
                                          "population":"Field and unverified assignees (exclude management-held)"}).json()
        assert len(ordered["leaderboard"]) == 15
        assert ordered["leaderboard"][0]["completion"] == 0
        assert ordered["leaderboard"][-1]["technician"] == "Field Technician"
        assert ordered["workload"][0]["technician"] == "Field Technician"
        assert [r["technician"] for r in ordered["ranked"]] == [r["technician"] for r in ordered["leaderboard"]]
        assert client.get(path, params={"ranking_page":0}).status_code == 400
        assert client.get(path, params={"technician":"Field Technician", "ranking_page":2}).json()["ranked"] == []
        from src.equipment_report_tables import MONTH_COLUMNS
        assert set(MONTH_COLUMNS) <= detail["monthly"][0].keys()
        assert detail["monthly"][0]["completion"] == .5 and detail["monthly"][0]["store_completion"] == 0


def test_equipment_incomplete_stores_and_reference_review(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.equipment_reporting_snapshots SET as_of = '2027-02-15' WHERE id = 1;
            INSERT INTO fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            VALUES (1, 'WO-unscheduled', '202', '202', 'Refrigeration PM', 'Second PMT', 'second pmt', true,
                 'Area Manager', 'area manager', 'Regional Manager', 'Director', 'Accepted', 'Accepted',
                 'Refrigeration', '', '', '', '', '', '', '');
            INSERT INTO fp_member.equipment_reporting_references (kind, cycle, filename, imported_by, rows)
            VALUES ('organization', '2027 H1', 'fixture.csv', 'Fixture',
                    '[{"store":"101","technician":"Reference PMT","asm":"Area Manager","rsm":"Regional Manager"},
                      {"store":"202","technician":"Second PMT","asm":"Area Manager","rsm":"Regional Manager"}]');
        """)
    origin = "https://field-planner.example.test"
    root = "/api/workspaces/3/equipment/1"
    path = root + "/incomplete"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin": origin},
                           json={"identifier": "member", "password": "test-password"}).status_code == 200
        scheduled = client.get(path, params={"month": "Prior months", "store_status": "Only 1–3 WOs remaining"})
        assert scheduled.status_code == 200
        assert scheduled.json()["counts"]["Prior-month incomplete"] == 1
        assert scheduled.json()["rows"][0]["outstanding_equipment"] == "Bean-to-Cup"
        assert scheduled.json()["store_choices"] == ["101"]
        assert scheduled.json()["scope_totals"]["open"] == 2
        assert client.get(path, params={"overview_technician": "Second PMT"}).json()["rows"] == []
        all_outside = client.get(path, params={"all_unscheduled": 1, "source": "none"}).json()
        assert [row["wo"] for row in all_outside["rows"]] == ["WO-open", "WO-unscheduled"]
        just_second = client.get(path, params={"all_unscheduled": 1, "source": "none", "overview_technician": "Second PMT"}).json()
        assert [row["wo"] for row in just_second["rows"]] == ["WO-unscheduled"]
        assert scheduled.json()["by_technician"] == [{"scheduled_technician": "Field Technician", "incomplete_stores": 1, "open_wos": 1}]
        reported = client.get(path, params={"population": "All reported stores"}).json()
        assert {row["store"] for row in reported["rows"]} == {"101", "202"}
        overdue = client.get(path, params={"population": "All reported stores", "store_status": "Overdue incomplete"}).json()
        assert [row["store"] for row in overdue["rows"]] == ["101"]
        outside = client.get(path, params={"unscheduled_store": "202"}).json()
        assert [row["wo"] for row in outside["rows"]] == ["WO-unscheduled"]
        assert client.get(path, params={"month": "Invalid"}).status_code == 400
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        review = client.get(root + "/reference-review").json()
        assert review["has_reference"] and review["total"] == 1
        assert (review["rows"][0]["reference_pmt"], review["rows"][0]["technician"]) == ("Reference PMT", "Field Technician")
        assert client.get(root.replace("/3/", "/4/") + "/reference-review").status_code == 403


def test_equipment_current_and_historical_roster(api_environment):
    from src import react_workflows as reports
    from src.equipment_reporting_store import save_configuration
    from src.react_equipment_roster import HISTORICAL

    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update employees set active=false where id=2;
            insert into employees (full_name, role, active, created_at, updated_at)
            values ('Shared Name','PMT',true,now(),now()), ('Shared Name','PMT',false,now(),now());
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1, name,'101','101','PM',name,lower(name),name!='Assigned to Vendor','Area','area','Regional',
                   'Director','Closed Complete','Closed Complete','Ice Maker','','','January','','','',''
            from unnest(array['Field T','Second PMT','Shared Name','Assigned to Vendor']) name
        """)
        save_configuration(session, {"aliases": {"field technician": "field t"}})
        session.flush()
        snapshot = reports.reporting_snapshots(session)[0]
        current = reports.equipment_team(session, snapshot, {}, {"technician": "Field Technician"}, 1)
        assert current["total"] == 1 and current["ranked"][0]["completion"] == pytest.approx(2/3)
        assert current["detail"]["total"] == 3
        assert current["identity_review"] == [{"technician": "Shared Name", "directory_state": "Ambiguous", "orders": 1}]
        comparison = reports.equipment_performance(session, snapshot, "", {}, {"group": "Technician", "roster": HISTORICAL}, 1)
        assert comparison["total"] == 2 and comparison["benchmarks"]["completion"] == .75
        assert comparison["rows"][0]["name"] == "Second PMT" and comparison["rows"][0]["completion"] == 1
        session.execute(text("update equipment_reporting_work_orders set dispatched='01' where wo like 'WO-%'"))
        overview = reports.equipment_overview(session, snapshot, {}, "", 1, schedule_source="1")
        assert overview["totals"]["total"] == 6
        january = [row for row in overview["released_progress"] if row["technician"] == "Field Technician"]
        assert len(january) == 1 and january[0]["completion"] == pytest.approx(2/3)
        for only in (False, True):
            release = reports.equipment_overview(session, snapshot, {}, "", 1, "2027-01-01", "Field Technician",
                                                 orders_only=only)
            assert {row["wo"] for row in release["orders"]} == {"WO-complete", "WO-open", "Field T"}
        assert overview["scheduled_evidence"] == {"Field Technician":["2027-01-01"]}
        from starlette.datastructures import QueryParams
        for mode, expected in (("", ["Field Technician"]), (HISTORICAL, ["Field Technician","Second PMT"])):
            params = QueryParams({"template":"Team Performance Report","roster":mode})
            _, (_, context, tables, _) = reports.equipment_report(session,snapshot,{},params)
            assert sorted(tables["Team Performance"]["technician"]) == expected
            assert tables["Executive Summary"]["total"].iloc[0] == 6
            assert tables["WO Completion Matrix"]["Feb 2027"].iloc[0] == "Not Assigned"
            assert "Team rankings" in context
        session.execute(text("update employees set active=false"))
        assert reports.equipment_team(session, snapshot, {}, {}, 1)["ranked"] == []


def test_equipment_large_population_coverage(api_environment):
    from src import react_workflows as reports

    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            insert into stores (store_number,active,created_at,updated_at)
            select n::text,true,now(),now() from generate_series(1000,1499) n;
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1,'Ice-'||n,(1000+mod(n,500))::text,(1000+mod(n,500))::text,'Ice Maker PM','Field Technician','field technician',
                   true,'Area','area','Regional','Director',state,state,'Ice Maker','','','January','','','',''
            from (select n, case when mod(n,4)=0 then 'Closed Complete' else 'Accepted' end state
                  from generate_series(1,100000) n) source
        """)
        snapshot = reports.reporting_snapshots(session)[0]
        data, _, tables = reports.equipment_outstanding(session, snapshot, {}, {
            "population": reports.EQUIPMENT_POPULATIONS[-1], "category": "Ice Maker"}, 1)
        ice = data["overall_equipment"][0]
        assert [ice[k] for k in ("assigned", "completed", "open", "stores", "scheduled_stores", "completion")] == [
            100000, 25000, 75000, 500, 0, .25]
        assert data["totals"]["total"] == 100002
        assert len(tables["Outstanding Work Orders"]) == 75000 and len(data["orders"]) == 25


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_assignment_appearance_browser(api_environment, monkeypatch):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            set local search_path to fp_member;
            insert into teams (team_name,team_type,active,created_at,updated_at)
              values ('Field Technician','PMT',true,now(),now());
            update stores set assigned_pmt_team_id=2;
            insert into stores (store_number,latitude,longitude,assigned_pmt_employee_id,service_type,active,created_at,updated_at)
              values ('102',40.1,-82.4,2,'Standard',true,now(),now()),
                     ('103',40.4,-82.1,null,'Standard',true,now(),now()),
                     ('104',39.8,-82.2,null,'CODO',true,now(),now());
            insert into map_areas (area_name,area_type,employee_id,team_id,geometry_json,color,active,created_at,updated_at)
              select name,layer,emp,team,'{"type":"Polygon","coordinates":[[[-83,40],[-82,40],[-82,41],[-83,40]]]}',
                     '#ffffff',true,now(),now()
              from (values ('North','PMT',null,2),('South','PMT',2,null),
                           ('West','Brand Enhancement',null,1)) areas(name,layer,emp,team)
        """)
    run_browser_workflow(monkeypatch, "assignment_appearance.cjs")
    with api_environment.connect() as connection:
        assert connection.execute(text("select store_number, assigned_pmt_employee_id, assigned_pmt_team_id "
                                      "from fp_member.stores order by id")).all() == [
            ("101", 1, 2), ("102", 2, None), ("103", None, None), ("104", None, None)]
        assert connection.scalar(text("select count(*) from fp_member.map_areas where color='#ffffff'")) == 3


def test_module_controls_persistence_and_access(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.hybrid_modules import DEFAULT_OFF, MODULES, FOLLOW, DEFERRED

    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from public.app_metadata where metadata_key='hybrid.modules'")
    origin = "https://field-planner.example.test"
    headers = {"Origin": origin}

    def login(client, name):
        assert client.post("/api/login", headers=headers, json={"identifier": name, "password": "test-password"}).is_success

    with TestClient(create_app(), base_url=origin) as admin, TestClient(create_app(), base_url=origin) as user:
        login(user, "member")
        login(admin, "admin")
        path = "/api/workspaces/3/operations/followups"
        choices = user.get("/api/session").json()["modules"]
        assert {key for key, value in choices.items() if not value} == DEFAULT_OFF
        assert user.get("/api/modules").status_code == 403
        assert user.post("/api/modules", headers=headers, json={"module": FOLLOW, "enabled": True}).status_code == 403
        assert admin.get(path).status_code == user.get(path).status_code == 403
        assert user.get(path + "/1/attachments").status_code == 403
        assert user.get("/api/workspaces/3/operations/deferred").status_code == 403
        dashboard = user.get("/api/workspaces/3/dashboard").json()
        assert "active_stores" in dashboard and "open_followups" not in dashboard and "deferred_available" not in dashboard
        assert "Follow-Up Report" not in user.get("/api/workspaces/3/reports").json()["types"]
        assert user.post("/api/workspaces/3/reports/preview", headers=headers, json={"type": "Follow-Up Report"}).status_code == 403
        config = admin.get("/api/modules").json()
        assert config["choices"] == choices and set(choices) == MODULES

        def set_module(key, enabled, previous, confirm=False):
            return admin.post("/api/modules", headers=headers, json={
                "previous": previous, "module": key, "enabled": enabled, "confirm": confirm})

        updated = set_module(FOLLOW, True, choices).json()
        assert updated["history"][0]["actor"] == "admin" and updated["history"][0]["previous"] is False
        assert user.get(path).json()["total"] == 2
        assert user.get(path.replace("/3/", "/4/")).status_code == 403
        assert set_module(DEFERRED, True, choices).status_code == 409
        choices = set_module("Admin controls", False, updated["choices"]).json()["choices"]
        assert admin.get("/api/admin/accounts").status_code == 403
        assert admin.get("/api/modules").is_success
        assert set_module("*", True, choices).status_code == 409
    with TestClient(create_app(), base_url=origin) as admin:
        login(admin, "admin")
        assert admin.get("/api/modules").json()["choices"] == choices
        result = set_module("*", True, choices, True).json()
        assert all(result["choices"].values()) and len(result["history"]) == 4
        assert admin.get(path).json()["total"] == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_module_controls_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from public.app_metadata where metadata_key='hybrid.modules'")
    run_browser_workflow(monkeypatch, "modules.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_hybrid_module_controls_browser(api_environment, tmp_path):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from public.app_metadata where metadata_key='hybrid.modules'")
        conn.exec_driver_sql("""
            insert into public.app_metadata(metadata_key,metadata_value,updated_at)
            values ('hybrid.modules','{"Published schedules":false,"Schedule reconciliation":false}',now())
        """)
    run_hybrid_browser(tmp_path, "hybrid_modules.cjs", startup_timeout=120, timeout=360)


def test_team_export_columns_and_revision(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_schedule_exports import WORKBOOK_COLUMNS

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/published-schedules/1"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.stores (store_number,address,city,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('303','Hidden address','Review',40,-83,2,true,now(),now());
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-02-11',1,2,2,1,'PMT','Completed',false,now(),now())
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        info = client.get(path + "?variant=active&snapshots=1").json()
        assert info["columns"] == list(WORKBOOK_COLUMNS)
        assert info["saved"] == 2 and info["export_rows"] == 1
        params = {"variant": "route-report", "format": "xlsx", "version": info["version"]}

        def book(selected):
            response = client.get(path, params={**params, "column": selected})
            assert response.status_code == 200, response.text[:180] if response.status_code != 200 else ""
            return load_workbook(BytesIO(response.content))

        basic = book(["Store/Site Number", "Technician", "Month"])
        assert list(basic["Full Team"].values) == [
            ("Technician", "Month", "Store/Site Number"), ("Field Technician", "January 2027", "101"),
            ("Second PMT", "February 2027", "303")]
        for sheet in basic:
            if sheet.title == "Schedule Details":
                assert dict(list(sheet.values)[1:])["Stops in Workbook"] == 2
                continue
            assert sheet.max_column == 3 and sheet.auto_filter.ref and not sheet._images
            assert sheet.max_row == (2 if sheet.title in {"January", "February"} else 3)
            assert all(cell.value != "Hidden address" for row in sheet for cell in row)
        custom = book(["Status", "Store/Site Number"])
        assert list(custom["Full Team"].values) == [("Store/Site Number", "Status"), ("101", None), ("303", "Completed")]
        assert list(custom["Recommended Routes"].values) == [("Store Number",), ("101",), ("303",)]
        assert list(book(["Route Type"])["Full Team"].values) == [("Route Type",), ("Saved Schedule Order",), ("Saved Schedule Order",)]
        full = book(list(WORKBOOK_COLUMNS))
        assert full["Full Team"].max_row == 3 and full["Full Team"].max_column == 10
        assert full["January"]._images and full["February"]._images
        # Even an entirely blank selected column must preserve every stop.
        aliases = {"Stop Number":"Route Order", "Store/Site Number":"Store Number", "Address":"Store Address"}
        for name in WORKBOOK_COLUMNS:
            single = book([name])
            route_name = aliases.get(name,name)
            team = list(full["Full Team"].values)
            routes = list(full["Recommended Routes"].values)
            source = team if name in team[0] else routes
            index = source[0].index(name)
            expected = [row[index] for row in source[1:]]
            assert ("Recommended Routes" in single.sheetnames) == (route_name in routes[0])
            for title, values in (("Full Team",expected),("January",expected[:1]),("February",expected[1:])):
                sheet = single[title]
                assert list(sheet.values) == [(name,), *((value,) for value in values)], (name,title)
                assert sheet.auto_filter.ref == f"A1:A{len(values)+1}" and not sheet._images
            if "Recommended Routes" in single.sheetnames:
                position = routes[0].index(route_name)
                assert list(single["Recommended Routes"].values) == [(row[position],) for row in routes]
        for invalid in ("", "bad", ["Month", "Month"]):
            assert client.get(path, params={**params, "column": invalid}).status_code == 400
        assert client.get(path, params={**params, "column": "Month", "employee": 1}).status_code == 400
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403
        pdf = {**params, "format": "pdf"}
        assert client.get(path, params=pdf).content.startswith(b"%PDF")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set sequence_number=3, updated_at=now() where id=1")
        assert client.get(path, params=pdf).status_code == 409
        assert client.get(path, params=params).status_code == 409
        assert client.get(path + "?variant=active").json()["version"] != info["version"]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_team_export_center_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.pmt_schedule_runs
                (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('February cycle','2028-02-01','2028-05-31',4,8,'Published',now(),now());
            insert into fp_member.schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2028-02-11',1,1,1,3,'PMT','Scheduled',false,now(),now())
        """)
    monkeypatch.setenv("TEAM_TEST_OUTPUT", str(tmp_path))
    run_browser_workflow(monkeypatch, "pmt_export_center.cjs", timeout=420)
    for name, width in (("basic", 3), ("custom", 4), ("full", 10)):
        workbook = load_workbook(tmp_path / (name + ".xlsx"))
        assert workbook["Full Team"].max_column == width
        assert workbook["Full Team"].max_row == 2
        assert "101" in list(workbook["January"].values)[1]
        assert dict(list(workbook["Schedule Details"].values)[1:])["Run ID"] == 1
    package = load_workbook(tmp_path / "package.xlsx")
    assert any("101" in map(str, row) for sheet in package for row in sheet.values)
    pdf = (tmp_path / "team.pdf").read_bytes()
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000


def seed_draft_routes(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update employees set home_latitude=40, home_longitude=-82 where id=1;
            update pmt_carryover_stores set routing_priority=false;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('202',40.2,-82,1,true,now(),now()),('303',40.21,-82.4,1,true,now(),now()),
                   ('404',40.6,-82,1,true,now(),now()),('505',41,-82,2,true,now(),now());
            insert into calloff_pto(employee_id,event_date,end_date,event_type,status,created_at,updated_at)
            values(1,'2030-03-04','2030-03-04','PTO','Approved',now(),now());
        """)


def test_draft_route_sequences(api_environment, monkeypatch):
    import csv
    from openpyxl import load_workbook
    from reportlab import rl_config
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_planning import DAILY_LIMIT
    from src.scheduler import haversine_miles

    seed_draft_routes(api_environment)
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/pmt-planning/"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        params = {"start":"2030-03","end":"2030-04","default_target":2,"direction":"North to South",
                  "mode":DAILY_LIMIT,"daily_limit":1,"technicians":[{"id":1},{"id":2}],"name":"Route test"}

        def post(operation="draft", **extra):
            return client.post(base + operation, json={**params, **extra})

        def route(data, key=1):
            return sorted([row for row in data["draft"] if row["employee_id"] == key],
                          key=lambda r:(r["month_start"],r["sequence_number"]))

        generated = post().json()
        original = route(generated)
        ids = [row["store_id"] for row in original]
        assert len(ids) == 4 and len(set(ids)) == 4
        params["source_version"] = generated["draft_version"]
        reverse = {"employee_id":1,"mode":"reverse"}
        check = post(preview_route=reverse).json()
        assert check["stores"] == ids[::-1] and not check["conflicts"], check
        assert post(preview_route={**reverse,"locked":[ids[0]]}).json()["conflicts"]
        assert post(route_choices=[{**reverse,"locked":[ids[0]]}]).status_code == 400
        result = post(route_choices=[reverse]).json()
        assert [row["store_id"] for row in route(result)] == ids[::-1]
        assert [row["schedule_date"][:10] for row in route(result)] == ["2030-03-01","2030-03-05","2030-04-01","2030-04-02"]
        assert route(result,2) == route(generated,2)
        assert check["after"]["outbound"] == round(haversine_miles(40,-82,original[-1]["latitude"],original[-1]["longitude"]),1)
        assert post(route_choices=[{"employee_id":1,"mode":"recommended"}]).json()["draft"] == generated["draft"]
        custom = {"employee_id":1,"mode":"custom","stores":[ids[1],ids[3]]}
        partial = post(preview_route=custom).json()
        assert partial["remaining"] == 2 and partial["difference"] is None
        assert post(preview_route={**custom,"stores":[]}).json()["remaining"] == 4
        filled = post(preview_route={**custom,"complete":True}).json()
        assert filled["stores"][:2] == custom["stores"] and set(filled["stores"]) == set(ids)
        for malformed in (custom["stores"],ids[:-1]+[5],ids[:-1]+[ids[0]],ids[:-1]+[True],ids[:-1]+[999]):
            assert post("publish-review",route_choices=[{**custom,"stores":malformed}]).status_code == 400
        pending = post("save-route",pending=custom).json()["saved_route"]
        assert pending["pending"] == custom
        unedited = post("publish-review").json()
        assert post("publish-new-cycle", confirm=True, signature=unedited["signature"],
                    saved_version=pending["version"]).status_code == 409
        assert client.get(base[:-1]).json()["saved_route"] == pending
        params["saved_version"] = pending["version"]
        another = {"employee_id":2,"mode":"custom","stores":[]}
        for invalid in (custom, {**another,"stores":[ids[0]]}, {**another,"locked":[ids[1]]},
                        {**another,"employee_id":999}, {**another,"complete":True}):
            assert post("save-route",pending=custom,other_pending=[invalid]).status_code == 400
        assert post("save-route",other_pending=[another]).status_code == 400
        both = post("save-route",pending=another,other_pending=[custom]).json()["saved_route"]
        assert client.get(base[:-1]).json()["saved_route"] == both
        assert both["pending"] == another and both["other_pending"] == [custom]
        assert post("save-route",pending=custom).status_code == 409
        params["saved_version"] = both["version"]
        assert post("publish-new-cycle",confirm=True,signature=unedited["signature"]).status_code == 409
        assert post("publish-review").status_code == 409
        assert post("save-route",pending=custom).status_code == 409
        params["route_choices"] = [{**custom,"stores":filled["stores"]}]
        assert post("save-route",applied_employee=1).status_code == 409
        assert client.get(base[:-1]).json()["saved_route"] == both
        one = post("save-route",pending=another,applied_employee=1).json()["saved_route"]
        assert one["pending"] == another and "other_pending" not in one
        params["saved_version"] = one["version"]
        assert post("publish-review").status_code == 409
        params["route_choices"].append({**another,"stores":[row["store_id"] for row in route(generated,2)]})
        updated = post("save-route",applied_employee=2).json()
        saved_route = updated["saved_route"]
        assert client.get(base[:-1]).json()["saved_route"] == saved_route
        assert post("save-route").status_code == 409
        assert post("discard-route",saved_version=saved_route["version"]).status_code == 400
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        assert client.get(base[:-1]).json()["saved_route"] is None
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.post(base+"draft",json=saved_route["inputs"]).json()["draft"] == updated["draft"]
        assert [row["store_id"] for row in route(updated)] == filled["stores"]
        params["saved_version"] = saved_route["version"]
        assert post("publish-review",route_choices=[]).status_code == 409
        assert post("publish-new-cycle",route_choices=[],draft_version=generated["draft_version"],
                    confirm=True,signature=unedited["signature"]).status_code == 409
        assert client.get(base[:-1]).json()["saved_route"] == saved_route
        params["draft_version"] = updated["draft_version"]
        assert post("publish-review",saved_version=pending["version"]).status_code == 409
        # Technician 2 has one stop. Removing this choice leaves all stops identical
        # but changes protection against skipping overlaps.
        assert post("publish-review",route_choices=params["route_choices"][:1]).status_code == 409
        assert post("publish-review",pending=custom).status_code == 400
        assert post(source_version="stale").status_code == 409
        expected = [row["store_number"] for row in route(updated)]
        filters = {"map_employee":1,"map_start":"2030-03","map_end":"2030-04"}
        csv_rows = csv.DictReader(post("draft-route-csv",**filters).content.decode("utf-8-sig").splitlines())
        assert [row["store_number"] for row in csv_rows] == expected
        html = post("draft-map",**filters).text
        assert sorted(expected,key=lambda n:html.index("Store "+n)) == expected
        book = load_workbook(BytesIO(post("draft-xlsx",report_employee=1).content))
        assert [r[3] for r in list(book["Full Team"].values)[1:]] == expected
        pdf = post("draft-pdf",report_employee=1).content
        def verify_pdf(content):
            import re
            assert content.startswith(b"%PDF")
            # ReportLab emits each store table cell as its own text object.
            cells = [value.decode() for value in re.findall(rb"\(([0-9]{3})\) Tj", content)]
            assert [value for value in cells if value in expected][:len(expected)] == expected, cells[:20]

        verify_pdf(pdf)
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=1")
        for stale in ("draft","draft-xlsx","publish-review"):
            assert post(stale).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=1 where id=1")
        review = post("publish-review").json()
        assert not review["issues"] and not review["blocked"]
        assert post("publish-new-cycle",confirm=False,signature=review["signature"]).status_code == 409
        assert client.get(base[:-1]).json()["saved_route"] == saved_route
        saved = post("publish-new-cycle",confirm=True,signature=review["signature"]).json()
        assert client.get(base[:-1]).json()["saved_route"] is None
        with api_environment.connect() as conn:
            actual = conn.execute(text("""select store_id from fp_member.schedule_items where pmt_schedule_run_id=:run
                and employee_id=1 order by schedule_date,sequence_number"""),{"run":saved["run_id"]}).scalars().all()
            assert actual == filled["stores"]
            assert conn.scalar(text("select count(*) from fp_member.stores where assigned_pmt_employee_id=1")) == 4
        published = "/api/workspaces/3/published-schedules/" + str(saved["run_id"])
        for selection in ("","&employee=1"):
            query = published + "?variant=route-report" + selection + "&format="
            workbook = load_workbook(BytesIO(client.get(query+"xlsx").content))
            rows = list(workbook["Full Team"].values)[1:]
            assert [r[3] for r in rows if r[3] in expected] == expected
            verify_pdf(client.get(query+"pdf").content)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_sequences_browser(api_environment, monkeypatch):
    seed_draft_routes(api_environment)
    run_browser_workflow(monkeypatch, "pmt_sequences.cjs", timeout=480)


def test_equipment_combined_cycle_scope(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            set local search_path to fp_member;
            insert into stores (store_number, active, created_at, updated_at)
            values ('202',true,now(),now()),('303',true,now(),now()),('404',true,now(),now());
            insert into pmt_schedule_runs
                (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('Overflow','2027-01-01','2027-12-31',12,8,'Current',now(),now()),
                   ('Other route','2027-01-01','2027-06-30',6,8,'Active',now(),now()),
                   ('Original','2027-01-01','2027-06-30',6,8,'Historical',now(),now());
            insert into schedule_items
                (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                 pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-01',1,2,2,3,'PMT','Completed',false,now(),now()),
                   (1,'2027-09-01',1,2,1,3,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-04-01',1,1,2,4,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-05-01',1,3,2,4,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-05-02',1,4,2,5,'PMT','Scheduled',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/planned"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.get(path).json()["source"] == "1"
        current = client.get(path, params={"source":"3"}).json()["stores"]
        assert len(current) == 1 and current[0]["store"] == "202" and not current[0]["ambiguous_schedule"]
        response = client.get(path, params={"source":"combined"})
        assert response.is_success, response.text
        report = response.json()
        assert report["coverage"]["scheduled_technicians"] == 2
        assert report["coverage"]["scheduled_stores"] == 3
        assert report["coverage"]["unmatched_scheduled_stores"] == 2
        stores = {row["store"]:row for row in report["stores"]}
        assert set(stores) == {"101","202","303"}
        assert stores["101"]["scheduled_technician"] == "Field Technician"
        assert stores["101"]["ambiguous_schedule"]
        assert stores["202"]["scheduled_month"].startswith("2027-01")
        assert stores["303"]["completion_status"] == "No Matching Data"
        evidence = client.get(path.removesuffix("/planned"), params={"source":"combined"}).json()["scheduled_evidence"]
        assert evidence == {"Field Technician":["2027-01-01"], "Second PMT":["2027-01-01", "2027-05-01"]}
        assert client.get(path.replace("/3/", "/4/"), params={"source":"combined"}).status_code == 403


def test_scenario_publication_and_rollback(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import react_territories

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map/scenarios"
    with api_environment.begin() as c:
        c.exec_driver_sql("""
            set local search_path to fp_member;
            insert into employees(full_name,role,active,created_at,updated_at)
              values ('Cal','Calibration',true,now(),now());
            insert into stores(store_number,active,assigned_pmt_employee_id,created_at,updated_at)
              values ('202',true,2,now(),now());
            insert into stores(store_number,active,service_type,created_at,updated_at)
              values ('303',true,'CODO',now(),now());
        """)
    def state():
        with api_environment.connect() as c:
            return [tuple(row) for row in c.exec_driver_sql("""
                select assigned_pmt_employee_id,assigned_pmt_team_id,assigned_brand_team_id,assigned_calibration_employee_id
                from fp_member.stores order by id""")]
    initial = state()
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        def call(action, plan=None, status=200, **fields):
            response = client.post(path, json={**(plan or {}), **fields, "action":action})
            assert response.status_code == status, (action, response.text[:280])
            return response.json()
        for method in ("list","create","assign","review","publish","rollback","history","view"):
            assert client.post(path.replace("/3/","/4/"),json={"action":method}).status_code == 403
        current = call("create", initial="live", name="West")
        empty = call("create", initial="empty", name="Empty")
        assert len(call("view",empty)["changes"]) == 2
        assert len(call("view",current)["stores"]) == 2
        assert not call("view",current)["changes"]
        old = current
        current = call("placeholder",current,name="Future technician",target=12, latitude=40,longitude=-82, date="2030-01-01")
        call("rename",old,status=409,name="Stale")
        key = next(r["id"] for r in call("view",current)["recipients"] if r["name"]=="Future technician")
        call("assign",current,stores=[1,1],target=key,status=400)
        call("assign",current,stores=[3],target=key,status=400)
        call("assign",current,stores=[1],layer="bet",target=key,status=400)
        current = call("assign",current,stores=[1],target=key)
        alternate = call("duplicate", current, name="Different base")
        alternate = call("placeholder", alternate, person=key, name="Future technician",
                         target=8, latitude=40.1, longitude=-82.4)
        distance = next(row for row in call("view", current, compare=alternate["id"])["distribution"]
                        if row["id"] == key)
        from src.scheduler import haversine_miles
        assert distance["prior_located"] == distance["located"] == 1
        assert distance["prior_miles"] == 0
        assert distance["miles"] == round(haversine_miles(40, -82, 40.1, -82.4), 1)
        assert (distance["prior_target"], distance["target"]) == (8, 12)
        blocked = call("review",current)
        assert blocked["blocked"] and len(blocked["schedules"]) == 1
        call("publish",current,signature=blocked["signature"],confirm=True,status=409)
        current = call("resolve",current,person=key,target=2)
        current = call("assign",current,stores=[2],target=1)
        current = call("assign",current,layer="calibration",stores=[1],target=3)
        current = call("assign",current,layer="bet",stores=[1],target=None)
        other = call("duplicate",current,name="Alternate")
        other = call("assign",other,stores=[2],target=None)
        assert len(call("view",current,compare=other["id"])["changes"]) == 1
        assert state() == initial
        review = call("review",current)
        assert not review["blocked"] and len(review["changes"]) == 2
        call("publish",current,signature=review["signature"],status=400)
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=null where id=1")
        call("publish",current,signature=review["signature"],confirm=True,status=409)
        conflict = call("review",current)["conflicts"][0]
        assert conflict["id"] == 1
        current = call("resolve-conflict",current,store=1,current=conflict["current"],decision="proposed",confirm=True)
        review = call("review",current)
        before = state()
        with monkeypatch.context() as m:
            original = react_territories.assignment_changes
            calls = []
            def fail_second(*args,**kwargs):
                if calls:
                    raise ValueError("Simulate failed second assignment")
                calls.append(1)
                return original(*args,**kwargs)
            m.setattr(react_territories,"assignment_changes",fail_second)
            call("publish",current,signature=review["signature"],confirm=True,status=400)
            assert calls and state() == before and not call("list")["history"]
        published = call("publish",current,signature=review["signature"],confirm=True)
        event = published.pop("event")
        assert [s[0] for s in state()] == [2,1,None]
        assert [s[2:] for s in state()] == [s[2:] for s in initial]
        assert call("history",event=event["id"])["before"] == event["before"]
        rollback = call("rollback-review",event=event["id"])
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=1 where id=1")
        call("rollback",event=event["id"],confirm=True,signature=rollback["signature"],status=409)
        assert call("rollback-review",event=event["id"])["blocked"]
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=1")
        fresh = call("rollback-review",event=event["id"])
        call("rollback",event=event["id"],confirm=True,signature=fresh["signature"])
        assert state() == before
        call("rollback-review",event=event["id"],status=409)
        assert len(call("list")["history"]) == 2
        archived = call("archive",published)
        call("assign",archived,stores=[1],target=2,status=400)
        call("delete",archived,confirm=True,name="Wrong",status=400)
        call("delete",archived,confirm=True,name="West")
        assert len(call("list")["scenarios"]) == 3 and call("history",event=event["id"]) == event
        with api_environment.connect() as c:
            assert c.scalar(text("select employee_id from fp_member.schedule_items where store_id=1")) == 1
            assert c.scalar(text("select count(*) from fp_member.employees")) == 3


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_scenario_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "territory_scenarios.cjs", timeout=480)
    with api_environment.connect() as c:
        assert c.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1
        assert c.scalar(text("select count(*) from fp_member.audit_log where action_type like 'Scenario %'")) == 2


def test_disabled_mixed_reports_and_planning_tools(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import hybrid_modules as modules

    origin = "https://field-planner.example.test"
    workspace = "/api/workspaces/3/"
    reports = workspace + "reports"
    body = {"type":"Executive Summary","range":"Custom Date Range","start":"2027-01-01","end":"2027-01-31"}
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        initial = client.post(reports+"/preview",json=body).json()
        choices = client.get("/api/modules").json()["choices"]
        for key in (modules.FOLLOW,modules.DEFERRED,modules.CARRYOVER,modules.ROUTES,modules.SCENARIOS,"Weather"):
            if choices[key]:
                choices = client.post("/api/modules",json={"module":key,"enabled":False,"previous":choices}).json()["choices"]
        assert client.get(workspace+"map").is_success
        assert client.post(workspace+"map/scenarios",json={"action":"list"}).status_code == 403
        assert client.post(workspace+"pmt-planning/save-route",json={}).status_code == 403
        assert "saved_route" not in client.get(workspace+"pmt-planning").json()
        assert client.post(workspace+"pmt-planning/draft",json={"preview_route":{}}).status_code == 403
        assert client.post(workspace+"pmt-planning/draft",json={}).status_code == 400
        options = client.get(reports).json()
        assert not set(options["groups"]).intersection((modules.FOLLOW, modules.DEFERRED))
        assert "Weather Impact" not in options["types"]
        assert client.post(reports+"/preview",json={**body,"work_group":modules.FOLLOW}).status_code == 403
        assert client.post(reports+"/xlsx",json={**body,"revision":initial["revision"]}).status_code == 409
        hidden = ("Follow-Up","Deferred","Carryover","Backlog")
        preview = client.post(reports+"/preview",json=body).json()
        assert preview["summary"]["Scheduled Items"] == 1
        assert not any(key in str(preview["summary"]) for key in hidden)
        assert not any(key in table["name"] for key in hidden for table in preview["tables"])
        assert "weather_notes" not in next(t for t in preview["tables"] if t["name"]=="Schedule Detail")["rows"][0]
        book = load_workbook(BytesIO(client.post(reports+"/xlsx",json=body).content),read_only=True)
        assert not any(key in title for key in hidden for title in book.sheetnames)
        assert not any(key in str(item) for key in hidden for item in book["Summary"].values)
        assert client.post("/api/modules",json={"module":"*","enabled":True,"previous":choices,"confirm":True}).is_success
        assert client.post(workspace+"map/scenarios",json={"action":"list"}).is_success
        assert "Open Follow-Ups" in client.post(reports+"/preview",json=body).json()["summary"]


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_all_modules_disabled_browser(api_environment, monkeypatch):
    import json
    from src.hybrid_modules import MODULES
    with api_environment.begin() as conn:
        conn.execute(text("update public.app_metadata set metadata_value=:value where metadata_key='hybrid.modules'"),
                     {"value": json.dumps({name:False for name in MODULES})})
    run_browser_workflow(monkeypatch, "no_modules.cjs", timeout=360)


def test_scenario_layer_isolation_at_scale(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map/scenarios"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            set local search_path to fp_member;
            insert into employees(full_name, role, active, created_at, updated_at)
                values ('Cal West', 'Calibration', true, now(), now()),
                       ('Brand West', 'Brand Enhancement', true, now(), now());
            insert into teams(team_name, team_type, active, created_at, updated_at)
                values ('West team', 'Brand Enhancement', true, now(), now()),
                       ('Original calibration team', 'Calibration', true, now(), now());
            update stores set assigned_brand_employee_id=4, assigned_calibration_team_id=3 where id=1;
            insert into stores(store_number, active, assigned_pmt_employee_id, assigned_brand_team_id, created_at, updated_at)
                select n::text, true, 1, 1, now(), now() from generate_series(1001,1500) n;
        """)

    def audit():
        with api_environment.connect() as connection:
            assert connection.scalar(text("select count(*) from fp_member.schedule_items where employee_id=1 and store_id=1")) == 1
            return connection.exec_driver_sql("""
                select distinct assigned_pmt_employee_id,assigned_brand_team_id,assigned_calibration_employee_id
                from fp_member.stores""").one()

    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        def login(user):
            assert client.post("/api/login", json={"identifier":user, "password":"test-password"}).is_success

        def call(action, plan=None, **params):
            response = client.post(path, json={**(plan or {}), "action":action, **params})
            assert response.is_success, (action, response.status_code, response.text[:240])
            return response.json()

        login("member")
        plan = call("create", name="Five hundred and one", initial="live")
        ids = [item["id"] for item in call("view",plan)["stores"]]
        assert len(ids) == 501
        plan = call("assign",plan,layer="bet",target=2,stores=ids)
        plan = call("assign",plan,layer="calibration",target=3,stores=ids)
        assert audit() == (1,1,None)
        login("manager")
        assert client.post(path.replace("/3/","/4/"),json={"action":"list"}).status_code == 403
        assert len(call("export",plan,layer="bet")["changes"]) == 501
        login("outside")
        for action in ("list","view","export","assign","review","publish","rollback-review","rollback","history"):
            assert client.post(path,json={**plan,"action":action}).status_code == 403
        login("member")
        events = []
        for layer, expected in (("bet",(1,2,None)),("calibration",(1,2,3))):
            review = call("review",plan,layer=layer)
            assert len(review["changes"]) == 501 and not review["blocked"]
            assert len(review["schedules"]) == 1
            plan = call("publish",plan,layer=layer,signature=review["signature"],confirm=True)
            event = plan.pop("event")
            assert event["layer"] == layer and len(event["before"]) == len(event["after"]) == 501
            assert audit() == expected
            events.append(event["id"])
        login("admin")
        assert len(call("list")["history"]) == 2
        login("member")
        for event, expected in zip(events, ((1,1,3),(1,1,None))):
            rollback = call("rollback-review",event=event)
            assert not rollback["blocked"]
            link = next(row["restore_link"] for row in rollback["changes"] if row["id"] == 1)
            if event == events[0]:
                assert link == "Brand West (#4)"
                with api_environment.begin() as connection:
                    connection.exec_driver_sql("update fp_member.employees set active=false where id=4")
                assert any("employee #4" in issue for issue in call("rollback-review",event=event)["blocked"])
                assert client.post(path,json={"action":"rollback","event":event,"signature":rollback["signature"],
                                              "confirm":True}).status_code == 409
                assert audit() == (1,2,3)
                with api_environment.begin() as connection:
                    connection.exec_driver_sql("update fp_member.employees set active=true where id=4")
                rollback = call("rollback-review",event=event)
            else:
                assert link == "Original calibration team (#3)"
            call("rollback",event=event,signature=rollback["signature"],confirm=True)
            assert audit() == expected
        with api_environment.connect() as connection:
            assert connection.exec_driver_sql("""
                select assigned_brand_employee_id,assigned_calibration_team_id from fp_member.stores where id=1
            """).one() == (4,3)
            assert connection.scalar(text("""select count(*) from fp_member.stores where id<>1 and
                (assigned_brand_employee_id is not null or assigned_calibration_team_id is not null)""")) == 0


def test_equipment_distinct_employee_numbers_and_aliases(api_environment):
    from src import react_workflows as reports
    from src.equipment_reporting_store import save_configuration

    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update employees set full_name='Shared Name', employee_number='EMP-'||id;
            insert into employees (full_name,role,active,created_at,updated_at) values ('Terry West','PMT',true,now(),now());
            update equipment_reporting_work_orders set technician='EMP-1', technician_key='emp-1', dispatched='January';
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1, name,'101','101','PM',name,lower(name),true,'Area','area','Regional',
                   'Director','Closed Complete','Closed Complete','Ice Maker','','','January','','','',''
            from unnest(array['EMP-2','Shared Name','West, Terry','Terry W']) name
        """)
        save_configuration(session, {"aliases":{"terry west":"terry w"}})
        session.flush()
        snapshot = reports.reporting_snapshots(session)[0]
        team = reports.equipment_team(session, snapshot, {}, {"technician":"Shared Name (#1)"}, 1)
        assert team["identity_review"] == [{"technician":"Shared Name","directory_state":"Ambiguous","orders":1}]
        assert {row["technician"]:row["total"] for row in team["ranked"]} == {
            "Shared Name (#1)":2, "Shared Name (#2)":1, "Terry West":2}
        assert team["detail"]["total"] == 2 and len(team["workload"]) == 3
        assert team["detail"]["monthly"][0]["scheduled_stores"] == 1
        assert {r["reported_technician"] for r in team["detail"]["rows"]} == {"EMP-1"}
        overview = reports.equipment_overview(session,snapshot,{},"",1,schedule_source="1")
        assert overview["scheduled_evidence"] == {"Shared Name (#1)":["2027-01-01"]}
        assert overview["totals"]["total"] == 6
        assert {r["technician"]:r["total"] for r in overview["released_progress"]} == {
            "Shared Name (#1)":2, "Shared Name (#2)":1, "Shared Name":1, "Terry West":2}
        register = reports.equipment_overview(session,snapshot,{},"Terry W",1,orders_only=True)
        assert register["orders_total"] == 2
        history = reports.equipment_history(session,[snapshot],snapshot,{"technician":"Terry West"})
        assert history[0]["total"] == history[0]["closed"] == 2
        assert reports.equipment_history(session,[snapshot],snapshot,{"technician":"Shared Name (#1)"})[0]["total"] == 2
        progress = reports.equipment_planned_progress(session,snapshot,{},"1",None,None,1)
        assert progress["stores"][0]["eligible_assigned"] == 2
        assert progress["stores"][0]["other_assignee_wos"] == 4
        assert session.scalar(text("select technician from equipment_reporting_work_orders where wo='WO-open'")) == "EMP-1"


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
@pytest.mark.usefixtures("isolated_weather_cache")
def test_responsive_workspace_pages(api_environment, monkeypatch):
    seed_weather_provider(api_environment, monkeypatch)
    monkeypatch.setenv("FIELD_PLANNER_LAYOUT_CHECK", "1")
    run_browser_workflow(monkeypatch, "react_navigation.cjs", timeout=720)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_profile_security_browser(api_environment, monkeypatch):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column street_address text,
                add column position_title text, add column s_number text, add column city text,
                add column state text, add column zip_code text, add column secret_question text, add column secret_answer_hash text;
            select setval('public.app_users_id_seq',5);
        """)
    run_browser_workflow(monkeypatch, "account_lifecycle.cjs", timeout=480)
    with api_environment.connect() as connection:
        for width in (390,1280):
            assert connection.scalar(text(f"select count(*) from fp_fixture{width}.employees")) == 0


def test_pmt_cycle_coverage_and_shortfall(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_draft_routes(api_environment)
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            set local search_path to fp_member;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            select (1000+i)::text,40.0 + i*0.01,-82,1,true,now(),now() from generate_series(1,30) i;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('Missing',null,null,1,true,now(),now()), ('Invalid',95,-82,1,true,now(),now());
        """)
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        path = "/api/workspaces/3/pmt-planning"
        options = client.get(path).json()
        stores = next(person["stores"] for person in options["technicians"] if person["id"] == 1)
        inventory = {row["store_id"] for row in stores}
        assert len(inventory) == 36
        for end, counts in (("2030-06", [10,10,10,4]), ("2030-04", [10,10])):
            params = {"start":"2030-03", "end":end, "default_target":10, "direction":"North to South",
                      "mode":"Monthly store list only", "technicians":[{"id":1}]}
            result = client.post(path+"/draft", json=params)
            assert result.is_success, result.text[:300]
            draft = result.json()
            assert [month["stops"] for month in draft["months"]] == counts
            assert draft["targets"][0]["assigned_stores"] == 36
            assert len(draft["unscheduled"]) == 36 - sum(counts)
            assert {row["Store Number"] for row in draft["unscheduled"] if "latitude" in row["Reason"]} == {"Missing","Invalid"}
            assert {row["store_id"] for row in draft["draft"]+draft["unscheduled"]} == inventory
            result = client.post(path+"/draft", json={**params, "source_version":draft["draft_version"],
                                 "route_choices":[{"employee_id":1,"mode":"reverse"}]})
            assert result.is_success, result.text[:300]
            reversed_draft = result.json()
            assert reversed_draft["unscheduled"] == draft["unscheduled"]
            assert [row["store_id"] for row in reversed_draft["draft"]] == [row["store_id"] for row in draft["draft"]][::-1]


def test_independent_dashboard_sources(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src import hybrid_modules as modules

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/dashboard/"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        choices = client.get("/api/modules").json()["choices"]

        def disable(key):
            response = client.post("/api/modules", json={"module":key,"enabled":False,"previous":choices})
            assert response.is_success
            choices.update(response.json()["choices"])

        assert "backlog" in client.get(path+"pmt").json()
        assert "backlog" in client.get(path+"readiness").json()["readiness"]
        disable(modules.CARRYOVER)
        summary = client.get(path+"pmt").json()
        assert "backlog" not in summary and "technicians" in summary
        checks = client.get(path+"readiness").json()["readiness"]
        assert not {"not_scheduled", "backlog", "latest_gap"}.intersection(checks)
        assert "unscheduled_pmt_stores" in checks
        disable(modules.PMT)
        assert client.get(path+"pmt").status_code == 403
        assert client.get(path+"readiness").json() == {"weekly":None}
        assert client.get(path+"pmt?travel=1").is_success
        disable(modules.ORDERS)
        assert client.get(path+"pmt?travel=1").status_code == 403
        disable(modules.REPORTS)
        assert client.get(path+"readiness").status_code == 403


def test_pmt_no_available_workdays(api_environment):
    from functools import partial
    from starlette.testclient import TestClient
    from src import pmt_planning
    from src.react_api import create_app
    from src.react_pmt_planning import read_query
    from src.react_workflows import workspace_session

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            insert into fp_member.calloff_pto(employee_id,event_date,end_date,event_type,status,created_at,updated_at)
            values(1,'2030-03-01','2030-03-31','PTO','Approved',now(),now())
        """)
    with workspace_session(api_environment, "fp_member") as session:
        query = partial(read_query, session=session)
        start = date(2030, 3, 1)
        assert not list(pmt_planning.workdays(start, True, True, 1, True, query=query))
        assert pmt_planning.first_workday(start, employee_id=1, query=query) == start
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-planning/"
    params = {"start":"2030-03","end":"2030-03","default_target":10,
              "direction":"North to South","technicians":[{"id":1}],"mode":"Monthly schedule with dates"}
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        for action in ("draft", "publish-review", "draft-xlsx"):
            rejected = client.post(path+action, json=params)
            assert rejected.status_code == 400 and "No available workday" in rejected.text
        allowed = client.post(path+"draft", json={**params,"avoid_pto":False})
        assert allowed.is_success and allowed.json()["draft"][0]["schedule_date"].startswith("2030-03-01")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
                select (2000+i)::text,40.0+i*0.01,-82,1,true,now(),now() from generate_series(1,30) i
            """)
        overflow = client.post(path+"draft", json={**params,"mode":"Monthly schedule with daily stops",
                                                   "default_target":31,"avoid_pto":False,"avoid_weekends":False,
                                                   "start":"2030-04","end":"2030-04"})
        assert overflow.status_code == 400 and "stops outside" in overflow.text


def test_imported_schedule_identity_and_release_coverage(api_environment):
    from src import react_workflows as reports
    from src.equipment_reporting_store import save_configuration, reference

    # Synthetic fall cycle. One person has two spellings in an imported reference,
    # one scheduled technician has no facts and a different person finished store 303.
    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update employees set full_name='Alex West', employee_number='AX12' where id=1;
            update employees set full_name='Blair North' where id=2;
            insert into employees(full_name,role,active,created_at,updated_at)
            values ('Casey South','PMT',true,now(),now()), ('Dana East','PMT',true,now(),now()),
                   ('Same Name','PMT',false,now(),now()), ('Same Name','PMT',true,now(),now());
            update equipment_reporting_snapshots set cycle='2026-H2', as_of='2026-10-31', row_count=5 where id=1;
            update equipment_reporting_work_orders set technician='A. West',technician_key='a. west',dispatched='Sept.';
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1,wo,store,store,'PM',name,lower(name),true,'Area Manager','area manager','Regional Manager',
                   'Director',status,status,'Ice Maker','','',release_label,'','','',''
            from (values ('Earlier','202','Blair North','Accepted','August'),
                         ('Other','303','AX12','Closed Complete','2026-09'),
                         ('Unclear','505','Same Name','Closed Complete','09')) x(wo,store,name,status,release_label);
            insert into equipment_reporting_references(kind,cycle,filename,imported_by,rows)
            values ('schedule','2026 H2','fixture.csv','Fixture',
                    '[{"store":"101","technician":"WEST, Alex","month":"2026-09-01"},
                      {"store":"101","technician":"AX12","month":"2026-09-01"},
                      {"store":"202","technician":"Blair North","month":"2026-08-01"},
                      {"store":"303","technician":"Casey South","month":"2026-09-01"},
                      {"store":"404","technician":"Dana East","month":"2026-09-01"},
                      {"store":"505","technician":"Same Name","month":"2026-09-01"}]');
        """)
        save_configuration(session, {"aliases":{"alex west":"a. west"}})
        session.flush()
        snapshot = reports.reporting_snapshots(session)[0]
        result = reports.equipment_planned_progress(session,snapshot,{},"reference",None,None,1)
        assert result["coverage"]["scheduled_technicians"] == result["coverage"]["scheduled_stores"] == 5
        assert result["coverage"]["unmatched_scheduled_stores"] == 1
        stores = {row["store"]:row for row in result["stores"]}
        assert stores["101"]["scheduled_technician"] == "Alex West"
        assert stores["101"]["ambiguous_schedule"] is False
        assert stores["101"]["assigned_completion"] == .5
        assert stores["202"]["completion"] == 0
        assert stores["303"]["completion"] == 1 and stores["303"]["assigned_completion"] is None
        assert stores["404"]["completion"] is None
        assert "ambiguous" in stores["505"]["scheduled_technician"] and stores["505"]["assigned_completion"] is None
        info = reports.equipment_overview(session,snapshot,{},"",1,schedule_source="reference")
        assert info["scheduled_evidence"]["Dana East"] == ["2026-09-01"]
        alex = next(row for row in info["released_progress"] if row["technician"]=="Alex West")
        assert alex["release_month"].startswith("2026-09") and alex["completion"] == pytest.approx(2/3)
        assert info["totals"]["completion"] == pytest.approx(3/5)
        from starlette.datastructures import QueryParams
        from src.equipment_reporting_exports import excel_report, pdf_report
        from openpyxl import load_workbook

        matrix = info["release_matrix"]
        assert matrix["Alex West"]["2026-09-01"] == pytest.approx(2/3)
        assert matrix["Blair North"]["2026-08-01"] == 0
        assert matrix["Blair North"]["2026-09-01"] == "Not Assigned"
        assert matrix["Dana East"]["2026-09-01"] == "No Reporting Data"
        assert matrix["Casey South"]["2026-09-01"] == "No Reporting Data"
        assert matrix["Alex West"]["2026-12-01"] == "No Reporting Data"
        params = QueryParams({"template":"Team Performance Report","source":"reference"})
        _, (title, context, tables, _) = reports.equipment_report(session, snapshot, {}, params)
        release = tables["Release Month Completion"].set_index("technician")
        scheduled = tables["WO Completion Matrix"].set_index("scheduled_technician")
        assert scheduled.loc["Casey South","Sep 2026"] == 1
        assert release.loc["Casey South","Sep 2026"] == "No Reporting Data"
        assert "Month Dispatched" in context
        book = load_workbook(BytesIO(excel_report(title, context, tables)), read_only=True)
        exported = {row[0]:row[1:] for row in list(book["Release Month Completion"].values)[5:]}
        assert set(exported) == set(matrix)
        for name, values in matrix.items():
            for actual, expected in zip(exported[name], values.values(), strict=True):
                assert actual == (pytest.approx(expected) if isinstance(expected, float) else expected)
        book.close()
        pdf = pytest.importorskip("pypdf").PdfReader(BytesIO(pdf_report(title,context,tables)))
        content = " ".join(page.extract_text() for page in pdf.pages)
        assert "Release Month Completion" in content and "66.7%" in content and "Not Assigned" in content
        assert len(reference(session,"2026 H2","schedule")) == 6


def test_work_order_long_timestamp_duration(api_environment):
    from openpyxl import load_workbook
    from src.react_workflows import work_order_register, workspace_session
    from src.work_order_detail import format_duration, inferred_duration_minutes

    with workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update pm_work_order_snapshots set pm_technician='Field Technician',
              actual_work_start='2027-01-12 06:00', actual_work_end='2027-01-12 19:00',
              actual_work_duration_minutes=null where work_order_id='WO-member'
        """)
        args = session, "member", "", 1
        row = work_order_register(*args)["rows"][0]
        assert row["duration_minutes_display"] == 780
        assert format_duration(inferred_duration_minutes(row)) == "13 min"  # legacy conversion applied twice
        assert row["duration_display"] == "13 hr 0 min"
        filters = {"analysis": "technician", "analysis_technician": "Field Technician"}
        tech = work_order_register(*args, filters)["summary"][0]
        assert tech["avg_duration"] == tech["median_duration"] == 780
        assert tech["average_duration"] == tech["median_duration_display"] == "13 hr 0 min"
        for params, column in (({}, "duration_display"), (filters, "average_duration")):
            content = work_order_register(*args, params, export="xlsx")
            book = load_workbook(BytesIO(content), read_only=True)
            header, values = list(book["Report"].values)
            assert values[header.index(column)] == "13 hr 0 min"
            book.close()


def test_shared_technician_does_not_expand_asm_schedule(api_environment):
    from src import react_workflows as reports
    from src.equipment_reporting_store import save_reference

    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update equipment_reporting_snapshots set cycle='2026-H2', as_of='2026-10-31' where id=1;
            update equipment_reporting_work_orders set technician='Field Technician', technician_key='field technician',
              dispatched='September';
            update equipment_reporting_work_orders set asm='Second Area',asm_key='second area',
              store='202', store_raw='202' where wo='WO-open'
        """)
        save_reference(session, 'Fixture', 'schedule', '2026 H2', 'plan.csv', [
            dict(store=store, technician='Field Technician', month='2026-09-01')
            for store in ('101','202','303','404')
        ])
        save_reference(session, 'Fixture', 'organization', '2026 H2', 'areas.csv', [
            dict(store='303', technician='Field Technician', asm='Second Area', rsm='Regional Manager')
        ])
        session.flush()
        snapshot = reports.reporting_snapshots(session)[0]
        for selection, expected, missing in [
            ({}, {'101','202','303','404'}, 2),
            ({"asm":"Area Manager"}, {'101'}, 0),
            ({"asm":"Second Area"}, {'202','303'}, 1),
        ]:
            result = reports.equipment_planned_progress(session,snapshot,selection,'reference',None,None,1)
            assert {row['store'] for row in result['stores']} == expected
            assert result['coverage']['scheduled_stores'] == len(expected)
            assert result['coverage']['unmatched_scheduled_stores'] == missing
            if selection:
                assert result["coverage"]["uncertain_area_stores"] == 1
                assert result["coverage"]["inferred_area_stores"] == 0


def test_module_route_inventory(api_environment):
    """New routes must declare a gate or explain the shared access explicitly."""
    from types import SimpleNamespace
    from src import hybrid_modules as modules
    from src.react_api import ApiError, check_modules, create_app
    from src.react_workflows import OPERATION_REGISTERS

    shared = {"/api/" + name for name in (
        "health", "login", "register", "recover", "logout", "session", "modules", "{path:path}",
        "workspaces/{workspace}/section-export",  # Section IDs in the POST body determine all originating gates.
        "workspaces/{workspace}/stores/coordinates",  # Also used by employee home location.
    )}
    disabled = dict.fromkeys(modules.MODULES, False)
    enabled = dict.fromkeys(modules.MODULES, True)
    covered = set()
    for route in create_app().routes:
        path = route.path
        variants = [path]
        if "{directory}" in path:
            variants = [path.replace("{directory}", key) for key in ("employees", "stores")]
        if "{register}" in path:
            variants = [path.replace("{register}", key) for key in OPERATION_REGISTERS]
        for variant in variants:
            request = SimpleNamespace(scope={"path": variant}, query_params={})
            check_modules(request, enabled)
            if variant in shared:
                check_modules(request, disabled)
                continue
            with pytest.raises(ApiError) as exc:
                check_modules(request, disabled)
            assert exc.value.status == 403 and "disabled" in exc.value.message, variant
            covered.update(modules.required(variant, {}))
    # These tools share another route and have additional operation-specific checks.
    assert modules.MODULES - covered <= {"Help", modules.ROUTES, modules.SCENARIOS}
    for path, module in [
        ("managed-pmt-runs", modules.PUBLISHED), ("managed-pmt-runs", modules.PMT),
        ("workspaces/3/pmt-planning/save-route", modules.ROUTES),
        ("workspaces/3/map/scenarios", modules.SCENARIOS),
        ("workspaces/3/operations/deferred/1/attachments", modules.DEFERRED),
        ("workspaces/3/operations/followups/1/attachments/1", modules.FOLLOW),
    ]:
        with pytest.raises(ApiError) as exc:
            check_modules(SimpleNamespace(scope={"path": "/api/" + path}, query_params={}), {**enabled, module:False})
        assert exc.value.status == 403 and module in exc.value.message


def test_deferred_availability_in_bet_scheduler(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.hybrid_modules import DEFERRED

    origin = "https://field-planner.example.test"
    root = "/api/workspaces/3/"
    path = root + "bet-published/98"
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.schedules(id,schedule_name,start_date,end_date,team_id,status,created_at,updated_at)
            values (98,'BET route','2027-01-01','2027-05-31',1,'Published',now(),now());
            insert into fp_member.schedule_items(schedule_id,team_id,schedule_date,sequence_number,store_id,work_type,
                status,rain_delay,created_at,updated_at)
            values (98,1,'2027-01-18',1,1,'Brand Enhancement','Scheduled',false,now(),now());
            insert into fp_member.deferred_work_orders(work_order_number,store_id,title,status,created_at,updated_at)
            values ('Future work',1,'Shop','Available',now(),now())
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"admin","password":"test-password"}).is_success
        choices = client.get("/api/modules").json()["choices"]
        before = client.get(path).json()
        assert before["deferred_choices"] and before["stops"]
        for enabled in (False, True):
            choices = client.post("/api/modules",json={"module":DEFERRED,"enabled":enabled,"previous":choices}).json()["choices"]
            current = client.get(path).json()
            assert current["stops"] == before["stops"]
            if enabled:
                assert current["deferred_choices"] == before["deferred_choices"]
            else:
                assert current["deferred_choices"] == []
                assert client.get(path+"?export=deferred").status_code == 403
                assert client.get(root+"bet-planning/area/1?nearby=1").status_code == 403
                assert client.get(path+"?export=schedule").is_success
                for review in (False,True):
                    response = client.post(path+"/state",json={"action":"adjust", "preview":review,
                        "confirm":True, "reason":"Rain Delay", "deferred_ids":[before["deferred_choices"][0]["id"]]})
                    assert response.status_code == 403


@pytest.mark.parametrize("team_type, active", [("Brand Enhancement", True), ("Other", True), ("PMT", False)])
def test_map_technician_team_collision(api_environment, team_type, active):
    from src.react_workflows import workspace_session
    from src.react_territories import assignment_changes

    with api_environment.begin() as conn:
        conn.execute(text("""insert into fp_member.teams(team_name,team_type,active,created_at,updated_at)
            values ('Second PMT', :role, :active, now(), now())"""), {"role":team_type,"active":active})
    with workspace_session(api_environment, "fp_member") as session:
        row = session.execute(text("select id, updated_at from stores")).one()
        payload = {"layer":"pmt", "target":2, "confirm":True,
                   "stores":[{"id":row.id, "version":row.updated_at.isoformat()}]}
        for save in (False, True):
            with pytest.raises(ValueError, match="team"):
                assignment_changes(session, payload, "member", save=save)
        session.flush()
        assert session.execute(text("""select team_type,active from teams where team_name='Second PMT'""")).one() == (team_type, active)
        assert session.execute(text("select assigned_pmt_employee_id,assigned_brand_team_id from stores")).one() == (1,1)


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_navigation_keyboard_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "navigation_keyboard.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_reporting_drafts_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "reporting_drafts.cjs")


def test_disabled_module_http_routes(api_environment):
    """Exercise registered handlers and middleware in the same signed-in admin session."""
    import json
    import re
    from starlette.testclient import TestClient
    from src import hybrid_modules as modules
    from src.react_api import create_app
    from src.react_workflows import OPERATION_REGISTERS

    origin = "https://field-planner.example.test"
    app = create_app()
    shared = {"/api/" + name for name in (
        "health", "login", "register", "recover", "logout", "session", "modules", "{path:path}",
        "workspaces/{workspace}/section-export",  # Section IDs in the POST body determine all originating gates.
        "workspaces/{workspace}/stores/coordinates",
    )}
    requests = set()
    for route in app.routes:
        if route.path in shared:
            continue
        path = re.sub(r"\{\w+:int\}", "1", route.path).replace("{workspace}", "3")
        for method in route.methods - {"HEAD"}:
            fields = dict(metric="active_stores", view="report", section="today", kind="schedule" if "/related/" in path
                          else "categories", operation="preview" if "/reports/" in path else
                          "scenarios" if "/map/" in path else "draft", action="preview")
            if "/site-visits/" in path:
                fields["action"] = "list" if method == "GET" else "save"
            elif "/deferred/schedule/" in path:
                fields["action"] = "assign"
            elif "/pmt-manage/" in path:
                fields["action"] = "review"
            for directory in ("stores", "employees") if "{directory}" in path else ("",):
                registers = OPERATION_REGISTERS if path.endswith("/{register}") else ("deferred", "followups")
                for register in registers if "{register}" in path else ("",):
                    requests.add((method, path.format(**fields, directory=directory, register=register)))
    with TestClient(app, base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"admin","password":"test-password"}).is_success
        assert client.get("/api/admin/accounts").is_success
        gates = {}
        requests.update(("POST", "/api/workspaces/3/pmt-planning/" + action)
                        for action in ("save-route", "discard-route", "priority", "apply-priority"))
        for method, path in requests:
            required = modules.required(path, {})
            assert required, path
            for gate in required:
                gates.setdefault(gate, []).append((method,path))
        failures = []
        count = 0
        for gate, cases in [(None, requests), *sorted(gates.items())]:
            disabled = modules.MODULES if gate is None else {gate}
            if gate == "Settings":
                # The manager and settings destinations share the summary.
                disabled.add(modules.MANAGER)
            choices = {key:key not in disabled for key in modules.MODULES}
            with api_environment.begin() as conn:
                conn.execute(text("""insert into public.app_metadata(metadata_key,metadata_value,updated_at)
                    values (:key,:choices,now()) on conflict(metadata_key) do update set metadata_value=excluded.metadata_value"""),
                    {"key":modules.KEY,"choices":json.dumps(choices)})
            for method, path in sorted(cases):
                body = {"target":10, "stops":[1]} if path.endswith("/pmt-reconciliation/compare") else {}
                response = client.request(method,path,**({} if method == "GET" else {"json":body}))
                count += 1
                if (response.status_code != 403 or "disabled by an administrator" not in response.text
                        or (gate and gate not in response.json()["error"])):
                    failures.append((gate,method,path,response.status_code))
            assert client.get("/api/modules").is_success
            assert client.get("/api/session").is_success
        print("Disabled module requests",count,"distinct",len(requests),"gates",len(gates),"unexpected",failures)
        assert not failures


def test_pmt_legacy_draft_publication(api_environment):
    """A pre-digest saved draft must still publish only its reviewed schedule."""
    import json
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.pmt_planning import DAILY_LIMIT

    seed_draft_routes(api_environment)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/pmt-planning/"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        params = {"start":"2030-03","end":"2030-04","default_target":2,"direction":"North to South",
                  "mode":DAILY_LIMIT,"daily_limit":1,"technicians":[{"id":1},{"id":2}],"name":"Earlier draft"}

        def post(operation, **extra):
            return client.post(base + operation, json={**params, **extra})

        generated = post("draft").json()
        validated = post("save-route", source_version=generated["draft_version"],route_choices=[]).json()
        record = validated["saved_route"]
        record.pop("draft_version")
        with api_environment.begin() as conn:
            assert conn.execute(text("""update public.app_metadata set metadata_value=:saved
                where metadata_key like 'hybrid.pmt.route.%' and metadata_value::jsonb->>'version'=:version"""),
                {"saved":json.dumps(record), "version":record["version"]}).rowcount == 1
        assert client.get(base[:-1]).json()["saved_route"] == record
        restored = client.post(base+"draft",json=record["inputs"]).json()
        assert restored["draft"] == generated["draft"]
        # Manual-only drafts have no route choices. React sends their output digest.
        params.update(saved_version=record["version"],draft_version=restored["draft_version"])
        assert post("publish-review",draft_version="wrong").status_code == 409
        assert post("publish-review",route_choices=[{"employee_id":1,"mode":"reverse"}]).status_code == 409
        review = post("publish-review")
        assert review.is_success, review.text
        assert review.json()["draft"] == restored["draft"]
        assert client.get(base[:-1]).json()["saved_route"] == record
        assert post("publish-new-cycle",confirm=True,signature=review.json()["signature"]).is_success
        assert client.get(base[:-1]).json()["saved_route"] is None


def test_equipment_verified_operational_roles(api_environment):
    from src import react_workflows as reports
    from src.equipment_reporting_store import save_configuration

    with reports.workspace_session(api_environment, "fp_member") as session:
        session.connection().exec_driver_sql("""
            update employees set role='PMT', employee_number='EMP-1' where id=1;
            insert into employees (full_name,role,active,created_at,updated_at) values
                ('Brand Employee','Brand Enhancement',true,now(),now()),
                ('Calibration Employee','Calibration',true,now(),now()),
                ('Area Owner','ASM',true,now(),now()), ('Regional Owner','RSM',true,now(),now());
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1, name,'101','101','PM',name,lower(name),true,'Area','area','Regional',
                   'Director','Closed Complete','Closed Complete','Ice Maker','','','January','','','',''
            from unnest(array['EMP-1','Brand Alias','Employee, Calibration','Area Owner','Regional Owner','Outside']) name
        """)
        save_configuration(session, {"aliases":{"brand employee":"brand alias"},
                                     "assignee_classifications":{"outside":"Vendor"}})
        session.flush()
        snapshot = reports.reporting_snapshots(session)[0]
        verified = "Verified field technicians only"
        team = reports.equipment_team(session,snapshot,{},{"population":verified},1)
        assert {row["assignee_class"]:row["total_wos"] for row in team["classification"]} == {
            "Field Technician":5,"Management-held":2,"Vendor":1}
        assert {row["technician"]:row["total"] for row in team["ranked"]} == {
            "Field Technician":3,"Brand Employee":1,"Calibration Employee":1}
        comparison = reports.equipment_performance(session,snapshot,"",{},{"group":"Technician","roster":verified},1)
        benchmark = comparison["benchmarks"]
        assert benchmark["eligible"] == 5 and benchmark["closed"] == 4 and benchmark["completion"] == .8
        overview = reports.equipment_overview(session,snapshot,{},"",1)
        assert overview["totals"]["total"] == 8 and overview["totals"]["closed"] == 7
        assert overview["totals"]["technicians"] == 3
        save_configuration(session, {"aliases":{"brand employee":"brand alias"},
                                     "assignee_classifications":{"brand alias":"Vendor","outside":"Vendor"}})
        session.flush()
        team = reports.equipment_team(session,snapshot,{},{"population":verified},1)
        assert {row["technician"] for row in team["ranked"]} == {"Field Technician","Calibration Employee"}


def test_scenario_rollback_original_team_links(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map/scenarios"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            insert into teams(team_name,team_type,active,created_at,updated_at)
                values ('North coverage','PMT',true,now(),now());
            update stores set assigned_pmt_team_id=2 where id=1;
            insert into stores(store_number,active,assigned_pmt_employee_id,created_at,updated_at)
                values ('202',true,1,now(),now())
        """)

    def state():
        with api_environment.connect() as conn:
            return conn.exec_driver_sql("""
                select assigned_pmt_employee_id,assigned_pmt_team_id
                from fp_member.stores order by id""").all()

    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success

        def call(action, status=200, **fields):
            response = client.post(path,json={"action":action,**fields})
            assert response.status_code == status, response.text[:240]
            return response.json()

        assert state() == [(1,2),(1,None)]
        plan = call("create",name="North reassignment",initial="live")
        plan = call("assign",**plan,target=2,stores=[1,2])
        review = call("review",**plan)
        publication = call("publish",**plan,signature=review["signature"],confirm=True)
        event = publication["event"]["id"]
        saved = state()
        first = call("rollback-review",event=event)
        assert not first["blocked"]
        assert {row["store"]:row["restore_link"] for row in first["changes"]} == {
            "101":"North coverage (#2)", "202":"No linked team"}
        for active, service in ((False,"PMT"),(True,"Calibration")):
            with api_environment.begin() as conn:
                conn.execute(text("update fp_member.teams set active=:active,team_type=:service where id=2"),
                             {"active":active,"service":service})
            blocked = call("rollback-review",event=event)
            assert any("team" in message.lower() for message in blocked["blocked"])
            call("rollback",409,event=event,signature=first["signature"],confirm=True)
            assert state() == saved and len(call("list")["history"]) == 1
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.teams set team_type='PMT' where id=2")
        current = call("rollback-review",event=event)
        assert not current["blocked"]
        call("rollback",event=event,signature=current["signature"],confirm=True)
        assert state() == [(1,2),(1,None)]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.teams where team_name='Field Technician'")) == 0
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where store_id=1 and employee_id=1")) == 1


def test_scenario_duplicate_recipient_labels(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.employees set full_name='Same Name' where id in (1,2)")
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success

        def call(action, **params):
            result = client.post("/api/workspaces/3/map/scenarios",json={"action":action,**params})
            assert result.is_success, result.text[:240]
            return result.json()

        plan = call("create",name="Same names",initial="live")
        plan = call("assign",**plan,target=2,stores=[1])
        for action in ("view","review","export"):
            change, = call(action,**plan)["changes"]
            assert (change["before"], change["after"]) == ("Same Name (#1)","Same Name (#2)")
        plan = call("placeholder",**plan,name="Same Name")
        report = call("view",**plan)
        choices = report["recipients"]
        assert len({item["display_name"] for item in choices}) == 3
        profile = next(item for item in choices if isinstance(item["id"],str))
        assert "planning" in profile["display_name"]
        plan = call("assign",**plan,target=profile["id"],stores=[1])
        assert call("review",**plan)["changes"][0]["after"] == profile["display_name"]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 1


def test_individual_report_assignment_scope(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/reports"
    body = {"type": "Individual Performance", "employee": "Field Technician",
            "range": "Custom Date Range", "start": "2027-01-01", "end": "2027-01-31"}
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update public.app_users set manager_user_id=2 where id=4;
            insert into fp_outside.employees (full_name,role,active,created_at,updated_at)
            values ('Outside technician','PMT',true,now(),now());
            insert into fp_outside.pm_completion_report_rows
                (report_week,employee_id,technician_name,work_order_number,status,created_at,updated_at)
            values ('2027-01-05',1,'Outside technician','COLLISION','Completed',now(),now());
            set local search_path to fp_member;
            insert into followups (assigned_employee_id,issue_title,status,due_date,created_at,updated_at)
            values (1,'Assigned issue','Open','2027-01-05',now(),now()),
                   (2,'Other issue','Open','2027-01-05',now(),now());
            insert into deferred_work_orders (assigned_employee_id,title,status,due_date,created_at,updated_at)
            values (1,'Assigned order','Available','2027-01-05',now(),now()),
                   (2,'Other order','Available','2027-01-05',now(),now());
            insert into pm_completion_report_rows
                (report_week,employee_id,technician_name,work_order_number,status,created_at,updated_at)
            values ('2027-01-05',1,'Former Name','HISTORIC','Completed',now(),now()),
                   ('2027-01-05',2,'Field Technician','OTHER','Open',now(),now()),
                   ('2027-01-05',1,' FIELD   technician ','CURRENT','Open',now(),now());
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        for user, scope in (("member","workspace"), ("manager","managed")):
            assert client.post("/api/login", json={"identifier":user,"password":"test-password"}).is_success
            payload = {**body, "scope":scope}
            response = client.post(path+"/preview", json=payload)
            assert response.is_success, response.text
            preview = response.json()
            for name in ("Scheduled Items", "Active Employees", "Open Follow-Ups", "Open Deferred WOs"):
                assert preview["summary"][name] == 1
            tables = {t["name"]: t["rows"] for t in preview["tables"]}
            assert [row["issue_title"] for row in tables["Follow-Ups"]] == ["Assigned issue"]
            assert [row["title"] for row in tables["Deferred WOs"]] == ["Assigned order"]
            assert {row["work_order_number"] for row in tables["PM Rows"]} == {"CURRENT","HISTORIC"}
            workbook = load_workbook(BytesIO(client.post(path+"/xlsx",json={**payload,"revision":preview["revision"]}).content),read_only=True)
            for sheet, column, expected in (("Follow-Ups","issue_title",["Assigned issue"]),
                                            ("Deferred WOs","title",["Assigned order"]),
                                            ("PM Rows","work_order_number",["CURRENT","HISTORIC"])):
                header, *rows = workbook[sheet].values
                assert sorted(row[header.index(column)] for row in rows) == expected
            assert client.post("/api/logout").is_success
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.employees set full_name=' FIELD  Technician ' where id=2")
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        ambiguous = client.post(path+"/preview", json=body)
        assert ambiguous.status_code == 400 and "unique employee" in ambiguous.text


def test_disabled_report_findings_and_employee_exceptions(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set latitude=null, assigned_brand_team_id=null, assigned_pmt_employee_id=null;
            update fp_member.employees set home_address='Private home fixture';
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/reports/"
    body = {"type":"Data Quality", "range":"Custom Date Range", "start":"2027-01-01", "end":"2027-01-31"}
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"admin","password":"test-password"}).is_success
        original = client.post(path+"preview", json=body).json()
        assert original["summary"]["Missing Coordinates"] == 1
        assert original["summary"]["Unassigned Stores"] == 1
        assert original["summary"]["Exception Items"] == 4
        choices = client.get("/api/modules").json()["choices"]
        for key in ("Employees", "Areas & Maps"):
            choices = client.post("/api/modules",json={"module":key,"enabled":False,"previous":choices}).json()["choices"]
        filtered = client.post(path+"preview", json=body).json()
        assert filtered["summary"]["Exception Items"] == 0
        assert filtered["summary"]["Scheduled Items"] == 1
        workbook = load_workbook(BytesIO(client.post(path+"xlsx",json=body).content),read_only=True)
        content = str(filtered) + str(workbook.sheetnames) + str([row for sheet in workbook for row in sheet.values])
        for removed in ("missing coordinates","unassigned stores","assignment layer","areas and maps",
                        "employees missing home","private home fixture","geographic coverage ranking"):
            assert removed not in content.lower()


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_brand_area_drafts_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "brand_area_drafts.cjs")
    with api_environment.connect() as conn:
        assert conn.exec_driver_sql("select team_name from fp_member.teams order by id").scalars().all() == [
            "Existing BET team", "Fixture North"]
        assert conn.exec_driver_sql("select area_name,area_type from fp_member.map_areas").all() == [
            ("Fixture North","Brand Enhancement")]
        assert conn.exec_driver_sql("select assigned_pmt_employee_id,assigned_brand_team_id from fp_member.stores").one() == (1,1)


def test_equipment_report_schedule_only_technician(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.equipment_reporting_references(kind,cycle,filename,imported_by,rows)
            values ('schedule','2027 H1','plan.csv','Fixture',
                    '[{"store":"101","technician":"Field Technician","month":"2027-01-01"},
                      {"store":"303","technician":"Second PMT","month":"2027-02-01"},
                      {"store":"404","technician":"Outside Area","month":"2027-02-01"}]'),
                   ('organization','2027 H1','areas.csv','Fixture',
                    '[{"store":"303","technician":"Second PMT","asm":"Area Manager","rsm":"Regional Manager"},
                      {"store":"404","technician":"Outside Area","asm":"Other","rsm":"Other Manager"}]');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/report"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        choices = client.get(path,params={"asm":"Area Manager","source":"reference"}).json()["choices"]
        assert "Second PMT" in choices["technicians"] and "Outside Area" not in choices["technicians"]
        for scope, detail, expected in [
            ("ASM", {"dimension":"Area Manager"}, {"101","303"}),
            ("RSM", {"dimension":"Regional Manager"}, {"101","303"}),
            ("Individual technician", {"technician":"Second PMT"}, {"303"}),
        ]:
            params = {"template":"Custom Report", "source":"reference", "scope":scope,
                      "section":["Store Progress","WO Completion Matrix"], **detail}
            response = client.get(path, params=params)
            assert response.is_success, response.text
            body = response.json()
            assert body["has_data"]
            stores, matrix = [section["rows"] for section in body["sections"]]
            assert {row["store"] for row in stores} == expected
            missing = next(row for row in matrix if row["scheduled_technician"]=="Second PMT")
            assert missing["Jan 2027"] == "Not Assigned" and missing["Feb 2027"] == "No Reporting Data"
            download = client.get(path,params={**params,"review":body["review"],"format":"xlsx"})
            assert download.is_success
            book = load_workbook(BytesIO(download.content),read_only=True)
            cells = [value for sheet in book for row in sheet.values for value in row]
            assert "No Reporting Data" in cells and "Second PMT" in cells and "Outside Area" not in cells
            book.close()
        individual = {"template":"Individual Technician Action Report", "source":"reference", "technician":"Second PMT"}
        preview = client.get(path, params=individual).json()
        month, = next(section["rows"] for section in preview["sections"] if section["title"]=="Monthly Progress")
        assert month["Stores with missing reporting data"] == 1
        assert month["Whole-store WO completion %"] == month["Fully completed stores %"] == "No Reporting Data"
        download = client.get(path, params={**individual, "review":preview["review"], "format":"xlsx"})
        book = load_workbook(BytesIO(download.content),read_only=True)
        assert sum(cell=="No Reporting Data" for row in book["Monthly Progress"].values for cell in row) == 2
        book.close()


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_equipment_overview_requests_browser(api_environment, monkeypatch):
    run_browser_workflow(monkeypatch, "equipment_overview_requests.cjs")


def test_equipment_trends_follow_population_and_retain_full_backlog(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.equipment_reporting_work_orders
                (snapshot_id, wo, store, store_raw, description, technician, technician_key, is_person, asm, asm_key, rsm,
                 director, raw_status, status, equipment, priority, vendor, dispatched, al, ml, regional_director, zone_vp)
            select snapshot_id, 'ICE-'||number, number, number, 'Ice maker PM', 'Second PMT', 'second pmt', true,
                   asm, asm_key, rsm, director, 'Accepted', 'Accepted', 'Ice Maker', '', '', 'January', '', '', '', ''
            from fp_member.equipment_reporting_work_orders cross join unnest(array['101','202','303']) number
            where wo='WO-open';
            insert into fp_member.equipment_reporting_references(kind,cycle,filename,imported_by,rows)
            values ('schedule','2027 H1','plan.csv','Fixture',
                    '[{"store":"101","technician":"Field Technician","month":"2027-01-01"},
                      {"store":"202","technician":"Second PMT","month":"2027-02-01"}]');
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/1/"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        for count, mode in enumerate(["Partially completed stores only", "All incomplete scheduled stores",
                                      "All outstanding work orders in reporting scope"], 1):
            params = {"source":"reference", "population":mode}
            custom = {"template":"Custom Report", "section":["Equipment Trends", "Equipment Outstanding Work Orders"]}
            summary, details = client.get(path+"report", params={**params, **custom}).json()["sections"]
            ice = next(row for row in summary["rows"] if row["equipment"]=="Ice Maker")
            assert ice["open"] == ice["stores"] == count
            assert {row["wo"] for row in details["rows"] if row["equipment"]=="Ice Maker"} == set(
                ["ICE-101","ICE-202","ICE-303"][:count])
            quick = client.get(path+"outstanding", params={**params, "category":"Ice Maker"}).json()
            assert quick["total"] == count
            params["template"] = "Team Performance Report"
            preview = client.get(path+"report", params=params).json()
            tables = {section["title"]: section["rows"] for section in preview["sections"]}
            assert tables["Equipment Trends"] == summary["rows"]
            assert {row["wo"] for row in tables["Outstanding Work Orders"]} == {"WO-open","ICE-101","ICE-202","ICE-303"}
            assert "Outstanding Work Orders includes all open orders" in preview["context"]
            if count < 3:
                total = next(row for row in tables["Overall Equipment"] if row["equipment"]=="Ice Maker")
                assert total["open"] == total["stores"] == 3 and total["scheduled_stores"] == 2
                quick_export = client.get(path+"outstanding", params={"source":"reference", "category":"Ice Maker",
                    "population":mode, "format":"xlsx","review":quick["parts"]["review"]})
                book = load_workbook(BytesIO(quick_export.content), read_only=True)
                assert "Overall Equipment" in book.sheetnames
                book.close()
            params["review"] = preview["review"]
            book = load_workbook(BytesIO(client.get(path+"report", params={**params,"format":"xlsx"}).content), read_only=True)
            assert next(row for row in book["Equipment Trends"].values if row[1]=="Ice Maker")[2:4] == (count,count)
            assert {row[2] for row in list(book["Outstanding Work Orders"].values)[5:]} == {"WO-open","ICE-101","ICE-202","ICE-303"}
            book.close()
            if count == 1:
                pdf = client.get(path+"report", params={**params,"format":"pdf"})
                reader = pytest.importorskip("pypdf").PdfReader(BytesIO(pdf.content))
                contents = " ".join(page.extract_text() for page in reader.pages)
                assert "Equipment Trends" in contents and "ICE-303" in contents and "Overall Equipment" in contents
        filters = {"source":"reference","overview_technician":"Field Technician",
                   "population":"All outstanding work orders in reporting scope"}
        quick = client.get(path+"outstanding", params=filters).json()
        # A reported-only employee stays in the release export even without a schedule.
        unscheduled = {"source":"none","template":"Team Performance Report"}
        unplanned = client.get(path+"report", params=unscheduled).json()
        sheets = {section["title"]:section["rows"] for section in unplanned["sections"]}
        assert not sheets["WO Completion Matrix"]
        assert {row["technician"] for row in sheets["Release Month Completion"]} == {"Field Technician","Second PMT"}
        assert next(row for row in sheets["Release Month Completion"] if row["technician"]=="Second PMT")["Jan 2027"] == 0
        assert all(row["scheduled_stores"]=="No schedule" for row in sheets["Overall Equipment"])
        assert quick["totals"]["open"] == 1 and quick["categories"] == ["Bean-to-Cup"]
        assert client.get(path.replace("/3/", "/4/")+"report", params=params).status_code == 403


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_release_schedule_evidence_browser(api_environment, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            update fp_member.equipment_reporting_work_orders set
                dispatched = case when wo='WO-open' then 'February' else 'January' end,
                technician = case when wo='WO-open' then 'Field Technician' else 'Second PMT' end,
                technician_key = case when wo='WO-open' then 'field technician' else 'second pmt' end
        """)
    workbook = tmp_path / "team.xlsx"
    monkeypatch.setenv("FIELD_PLANNER_ORDER_FIXTURE", str(workbook))
    run_browser_workflow(monkeypatch, "release_evidence.cjs")
    from contextlib import closing
    with closing(load_workbook(workbook, read_only=True)) as book:
        rows = {row[0]:row[1:4] for row in list(book["Release Month Completion"].values)[5:]}
        assert rows == {"Field Technician":("No Reporting Data",0,"No Reporting Data"),
                        "Second PMT":(1,"Not Assigned","No Reporting Data")}
        assert list(book["WO Completion Matrix"].values)[5][:2] == ("Field Technician",.5)
        assert list(book["Outstanding Work Orders"].values)[5][2] == "WO-open"


def test_setup_summary_scope_and_readiness(api_environment):
    import json
    import time
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.hybrid_modules import MAPS, PMT, PUBLISHED

    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/setup"

    def disable(*keys):
        with api_environment.begin() as conn:
            conn.execute(text("update public.app_metadata set metadata_value=:v where metadata_key='hybrid.modules'"),
                         {"v": json.dumps(dict.fromkeys(keys, False))})

    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get("/api/workspaces/4/setup").status_code == 403
        facts = client.get(path).json()
        assert facts["stores"] == {"active": 1, "total": 1}
        assert facts["employees"]["active"] == 2
        pmt = facts["services"]["pmt"]
        assert pmt["published"] == {"id": 1, "start": "2027-01-01", "end": "2027-06-30", "count": 1}
        assert pmt["coverage"]["assigned"] == 1
        assert "draft" not in pmt
        assert facts["services"]["bet"]["coverage"]["assigned"] == 1
        assert facts["services"]["calibration"]["coverage"]["unassigned"] == 1
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.employees set active=false where id=1;
                insert into fp_member.stores(store_number, service_type, active, created_at, updated_at)
                select 'Extra ' || i, case when i=1 then 'Excluded' else 'Standard' end,true,now(),now()
                from generate_series(1,5000) i
            """)
        start = time.perf_counter()
        large = client.get(path).json()
        print("Setup summary for 5,001 stores (seconds)", time.perf_counter()-start)
        assert large["stores"]["active"] == 5001
        assert large["services"]["pmt"]["coverage"] == {
            "assigned": 0, "review": 1, "excluded": 1, "unassigned": 4999, "missing": 0}
        assert large["services"]["pmt"]["published"] == pmt["published"]
        disable("Stores", MAPS, PUBLISHED)
        scoped = client.get(path).json()
        assert "stores" not in scoped and "published" not in scoped["services"]["pmt"]
        assert all("coverage" not in row for row in scoped["services"].values())
        disable(PMT, "Employees")
        scoped = client.get(path).json()
        assert "employees" not in scoped and "pmt" not in scoped["services"]
        disable("Getting Started")
        assert client.get(path).status_code == 403
        assert client.get("/api/workspaces/3/dashboard").is_success


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_setup_journey_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from fp_outside.stores")
    run_browser_workflow(monkeypatch, "setup_journey.cjs")


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium")
def test_pmt_store_correction_browser(api_environment, monkeypatch):
    seed_draft_routes(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update fp_member.stores set latitude=null where store_number='202'")
    run_browser_workflow(monkeypatch, "pmt_store_correction.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select latitude from fp_member.stores where store_number='202'")) == 40.2
        assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Published'")) == 1


def test_schedule_editor_links_follow_service_switches(api_environment):
    import csv
    import json
    from starlette.testclient import TestClient
    from src import hybrid_modules as modules
    from src.react_api import create_app

    seed_combined_schedule(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.schedules set status='Published' where id=1;
            insert into fp_member.schedules
                (schedule_name, schedule_type, status, start_date, end_date, created_at, updated_at)
            values ('Calibration run', 'Calibration Scheduler', 'Published', '2027-01-01', '2027-01-31', now(), now());
            update fp_member.schedule_items set schedule_id=2 where work_type='Calibration';
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/schedule-view"
    groups = {"pmt": 1, "bet": 1, "calibration": 2}
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        for group, run in groups.items():
            params = {"group": group, "start": "2027-01-01", "end": "2027-01-31"}
            row, = client.get(path, params=params).json()["rows"]
            assert row["editor_id"] == run
            response = client.get(path, params=params | {"format": "csv"})
            exported, = csv.DictReader(response.content.decode("utf-8-sig").splitlines())
            assert "editor_id" not in exported and exported["store_number"] == "101"
        with api_environment.begin() as conn:
            conn.execute(text("update public.app_metadata set metadata_value=:v where metadata_key='hybrid.modules'"),
                         {"v": json.dumps(dict.fromkeys((modules.PMT, modules.BET, "Calibration"), False))})
        for group in groups:
            row, = client.get(path, params=params | {"group": group}).json()["rows"]
            assert "editor_id" not in row
        assert client.get(path.replace("/3/", "/4/"), params=params).status_code == 403


def seed_store_territory(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set store_number='4101' where id=1;
            insert into fp_member.stores(store_number,city,state,latitude,longitude,active,created_at,updated_at)
            values ('4201','Dayton','OH',39.76,-84.19,true,now(),now()),
                   ('4202','Cincinnati','OH',39.10,-84.51,true,now(),now()),
                   ('4203','Cleveland','OH',41.50,-81.69,true,now(),now()),
                   ('4204','Canton','OH',40.79,-81.38,true,now(),now()),
                   ('4205','Akron','OH',41.08,-81.52,true,now(),now()),
                   ('4206','Unknown','OH',null,null,true,now(),now()),
                   ('4207','Inactive','OH',41.08,-81.52,false,now(),now());
        """)


def test_store_territory_release(api_environment):
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_store_territory(api_environment)
    origin = 'https://field-planner.example.test'
    path = '/api/workspaces/3/stores/territory'
    with TestClient(create_app(), base_url=origin, headers={'Origin':origin}) as client:
        def login(user):
            assert client.post('/api/login', json={'identifier':user, 'password':'test-password'}).is_success
        login('member')
        assert client.get(path.replace('/3/', '/4/')).status_code == 403
        data = client.get(path).json()
        assert [r['metro'] for r in data['stores']] == [
            'Columbus, OH','Dayton, OH','Cincinnati, OH','Cleveland, OH','Akron/Canton, OH','Akron/Canton, OH',None]
        body = dict(ids=[1, 2], version=data['version'])
        assert client.post(path, json=dict(body, action='review', ids=[1,1])).status_code == 400
        assert client.post(path, json=dict(body, action='review', ids=[8])).status_code == 400
        preview = client.post(path, json=dict(body, action='review')).json()
        assert preview['counts'] == {'PMT':1,'BET':1,'Calibration':0}
        xlsx = client.post(path, json=dict(body, action='download'))
        sheet = load_workbook(BytesIO(xlsx.content)).active
        assert [row[0] for row in list(sheet.values)[1:]] == ['4101','4201']
        assert client.post('/api/workspaces/3/store-import/preview?name=handoff.xlsx',
                           content=xlsx.content, headers={'Content-Type':'application/octet-stream'}).json()['replacement']['total'] == 5
        save = dict(body, action='apply', review=preview['version'])
        assert client.post(path, json=save).status_code == 400
        save['confirm'] = True
        assert client.post(path, json=dict(save, ids=[2])).status_code == 409
        login('manager')
        assert client.post(path, json=save).status_code == 403
        login('member')
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set latitude=40.15 where id=1")
        assert client.post(path, json=save).status_code == 409
        save['version'] = client.get(path).json()['version']
        save['review'] = client.post(path, json=dict(save, action='review')).json()['version']
        assert client.post(path, json=save).json() == {'released':2,'remaining':5}
        assert client.post(path, json=save).status_code == 409
        with api_environment.begin() as conn:
            assert conn.exec_driver_sql('select active,assigned_pmt_employee_id,assigned_brand_team_id from fp_member.stores where id=1').one() == (False,None,None)
            assert conn.exec_driver_sql('select status from fp_member.schedule_items where store_id=1').scalar() == 'Scheduled'
            assert conn.exec_driver_sql('select active from fp_outside.stores where id=1').scalar()
        undo = '/api/workspaces/3/undo'
        version = client.get(undo).json()['version']
        assert client.post(undo, json={'version':version,'confirmation':'UNDO'}).is_success
        assert len(client.get(path).json()['stores']) == 7


def test_store_territory_browser(api_environment, monkeypatch):
    seed_store_territory(api_environment)
    run_browser_workflow(monkeypatch, 'store_territory.cjs')


def seed_sharing(engine):
    seed_store_territory(engine)
    with engine.begin() as conn:
        sql = Path('database_migrations/asm_store_transfers.sql').read_text()
        conn.exec_driver_sql(sql)
        conn.exec_driver_sql(sql)
        conn.exec_driver_sql("""
            insert into public.fp_asm_members values (3,'OH'),(4,'OH'),(2,'another group');
            update fp_outside.stores set store_number='5100';
            update fp_member.employees set employee_number='PM123' where id=1;
            insert into fp_outside.employees(full_name,employee_number,role,active,created_at,updated_at)
            values ('Another employee','321','PMT',true,now(),now()),('Local PMT','PM123','PMT',true,now(),now());
        """)


def test_asm_transfers(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_sharing(api_environment)
    origin = 'https://field-planner.example.test'
    with TestClient(create_app(), base_url=origin, headers={'Origin':origin}) as client:
        def login(name,number):
            assert client.post('/api/login', json={'identifier':name,'password':'test-password'}).is_success
            return f'/api/workspaces/{number}/stores/territory'
        def send(path,op,**kw):
            return client.post(path,json=dict(action='handoff',operation=op,**kw))
        def apply(path,op,**kw):
            preview = send(path,op,**kw)
            assert preview.is_success,preview.text
            response = send(path,op,**kw,review=preview.json()['review'],confirm=True)
            assert response.is_success,response.text
            return response.json()['batch']
        src = login('member',3)
        assert len(client.get(src+'?view=all').json()['stores'])==8
        assert len(client.get(src+'?view=inactive').json()['stores'])==1
        assert send(src,'transfer',ids=[1],recipient=2).status_code==403
        offer = apply(src,'transfer',ids=[1],recipient=4,retain=True)
        assert send(src,'pool',ids=[1]).status_code==409
        def replace(numbers):
            content=('Store Number,City\n'+''.join(n+',Test\n' for n in numbers)).encode()
            path='/api/workspaces/3/store-import/'
            headers={'Content-Type':'application/octet-stream'}
            params={'name':'stores.csv'}
            scan=client.post(path+'preview',content=content,params=params,headers=headers).json()
            assert scan['replacement']['active_after']==len(numbers)
            params.update(fingerprint=scan['fingerprint'],replace='true',confirm_replace='true',
                          replacement_version=scan['replacement']['version'])
            return client.post(path+'apply',content=content,params=params,headers=headers)
        assert replace(['4201']).status_code==409
        assert len(client.get(src).json()['stores'])==7
        bad = login('manager',2)
        assert client.get(bad+'?view=transfers').json()['batches']==[]
        assert send(bad,'accept',batch=offer).status_code==403
        dst = login('outside',4)
        details = send(dst,'accept',batch=offer).json()
        assert details['rows'][0]['scheduled']==1 and details['target_after']==2
        assert 'retained' in details['rows'][0]['assignments']
        assert 'unassigned' in details['rows'][0]['assignments']
        apply(dst,'accept',batch=offer)
        assert send(dst,'accept',batch=offer).status_code==403
        with api_environment.begin() as c:
            assert c.exec_driver_sql("select assigned_pmt_employee_id,assigned_brand_team_id from fp_outside.stores where store_number='4101'").one()==(2,None)
            assert c.exec_driver_sql('select active,assigned_pmt_employee_id from fp_member.stores where id=1').one()==(False,1)
            assert c.exec_driver_sql('select status from fp_member.schedule_items where store_id=1').scalar()=='Scheduled'
        src = login('member',3)
        assert replace(['4101']).status_code==409
        dst = login('outside',4)
        apply(dst,'reverse',batch=offer)
        src = login('member',3)
        pool = apply(src,'pool',ids=[2,3])
        assert len(client.get(src).json()['stores'])==5
        assert send(src,'claim',batch=pool).status_code==403
        assert replace(['4201']).status_code==409
        assert len(client.get(src+'?view=inactive').json()['stores'])==1
        dst = login('outside',4)
        assert len(client.get(dst+'?view=transfers').json()['batches'])==2
        apply(dst,'claim',batch=pool)
        with api_environment.begin() as c:
            c.exec_driver_sql("update fp_outside.stores set city='Edited' where store_number='4201'")
        assert send(dst,'reverse',batch=pool).status_code==409
        src = login('member',3)
        apply(src,'return',batch=apply(src,'pool',ids=[4]))
        apply(src,'cancel',batch=apply(src,'transfer',ids=[4],recipient=4))
        decline = apply(src,'transfer',ids=[4],recipient=4)
        dst = login('outside',4)
        apply(dst,'decline',batch=decline)
        assert len(client.get(dst).json()['stores'])==3


def test_asm_transfer_browser(api_environment, monkeypatch):
    seed_sharing(api_environment)
    run_browser_workflow(monkeypatch, 'asm_transfers.cjs')


def test_pmt_release_evidence(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from src.hybrid_modules import required, PUBLISHED

    path = "/api/workspaces/3/published-schedules/1/progress"
    assert {"equipment", PUBLISHED} <= required(path, {})
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.get(path).status_code == 401
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        assert client.get(path.replace("/3/", "/4/")).status_code == 403
        assert client.get(path.replace("/1/", "/2/")).status_code == 404
        assert client.get(path + "?snapshot=999").status_code == 404
        assert client.get(path).json()["rows"][0]["progress"] == "Check evidence"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.equipment_reporting_work_orders set dispatched='January';
                update fp_member.equipment_reporting_work_orders set technician='Helper' where wo='WO-open';
            """)
        first = client.get(path).json()["rows"][0]
        assert first["completion"] == .5 and first["progress"] == "Partly complete"
        assert [o["wo"] for o in first["outstanding"]] == ["WO-open"]
        assert "home_latitude" not in first and "notes" not in first
        from openpyxl import load_workbook
        from pypdf import PdfReader
        report = client.get(path + "?checklist=1").json()
        assert report["groups"] == {"Confirmed open work": 1}
        params = {"format": "xlsx", "review": report["parts"]["review"]}
        workbook = client.get(path, params=params)
        sheet = load_workbook(BytesIO(workbook.content)).active
        assert sheet.max_row == 6 and sheet.cell(6, 8).value == "WO-open"
        pdf = client.get(path, params={**params, "format": "pdf"})
        content = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert "WO-open" in content and "WO-complete" not in content
        assert client.get(path, params={**params, "employee":"99"}).status_code == 400
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                set local search_path = fp_member;
                insert into equipment_reporting_snapshots
                    (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
                values ('2027 H1','Full regional snapshot','Ohio','2027-02-01','Fixture','new.xlsx','Data','new',1,'{}','Validated'),
                       ('2027 H1','Full regional snapshot','Ohio','2027-01-01','Fixture','old.xlsx','Data','old',0,'{}','Validated');
                insert into equipment_reporting_work_orders
                select 2,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                       raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp
                from equipment_reporting_work_orders where snapshot_id=1 and wo='WO-complete';
            """)
        latest = client.get(path).json()
        assert latest["source"]["id"] == 2
        assert client.get(path, params=params).status_code == 409
        assert client.get(path, params={**params, "snapshot":"1"}).is_success
        row = latest["rows"][0]
        assert row["progress"] == "Check evidence" and row["completion"] is None
        assert row["outstanding"][0]["status"] == "Missing"
        assert client.get(path + "?snapshot=1").json()["rows"][0] == first


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_remaining_map_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            update stores set latitude=40.1, longitude=-82.9;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            select (100+i)::text,case when i=10 then null else 40.1 end,-82.9,1,true,now(),now()
            from generate_series(2,10) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2027-01-09'+i,i,i,1,1,'PMT','Scheduled',false,now(),now()
            from generate_series(2,10) i;
            update equipment_reporting_work_orders set dispatched='January';
            insert into equipment_reporting_work_orders
            select 1,wo||i,(100+i)::text,(100+i)::text,description,technician,technician_key,is_person,asm,asm_key,rsm,
                director,raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp
            from equipment_reporting_work_orders cross join generate_series(2,9) i
            where i<=3 or (i<=7 and wo='WO-complete') or (i>7 and wo='WO-open');
            update equipment_reporting_snapshots set row_count=12;
        """)
    run_browser_workflow(monkeypatch, "remaining_map.cjs")


def test_equipment_change_records(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from openpyxl import load_workbook
    from pypdf import PdfReader

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            update equipment_reporting_work_orders set dispatched='January';
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            values ('2027-H1','Full regional snapshot','Ohio','2027-01-31','Fixture','new.xlsx','Data','new',2,'{}','Validated');
            insert into equipment_reporting_work_orders
            select 2,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                   'Closed Complete','Closed Complete',equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp
            from equipment_reporting_work_orders where snapshot_id=1;
        """)
    base = "/api/workspaces/3/equipment"
    path = base + "/2/compare/1"
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        assert client.get(base + "/1/compare/2").status_code == 400
        report = client.get(path).json()
        row, = report["changes"]
        assert row["matched"] == 2 and row["gain"] == 50 and row["stores_gain"] == 100
        assert row["newly"] == 1 and row["new_stores"] == 1
        params = {"assignment": row["key"], "change": "new"}
        item, = client.get(path, params=params).json()["rows"]
        assert item["wo"] == "WO-open" and item["prior"] == "Accepted" and item["completed_by"] == "Unknown"
        assert client.get(path, params={**params,"measure":"stores"}).json()["total"] == 2
        export = {"review":report["parts"]["review"],"format":"xlsx"}
        workbook = load_workbook(BytesIO(client.get(path,params=export).content))
        assert workbook["Work orders"].cell(6,9).value == 50
        assert workbook["Stores"].cell(6,9).value == 100
        assert client.get(path, params={**export,"name":"Other"}).status_code == 409
        pdf = client.get(path,params={**params,"format":"pdf"})
        content = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert "WO-open" in content and "WO-complete" not in content


@pytest.mark.skipif(os.getenv("FIELD_PLANNER_OPERATIONS_SCALE") != "1", reason="Opt-in 200,402-row scale test")
def test_operations_scale(api_environment):
    from time import perf_counter
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from openpyxl import load_workbook

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            insert into stores(store_number,latitude,longitude,assigned_pmt_employee_id,active,created_at,updated_at)
            select (100+i)::text,40+i*.0001,-82.9,1,true,now(),now() from generate_series(2,501) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2027-01-10',i,i,1,1,'PMT','Scheduled',false,now(),now()
            from generate_series(2,501) i;
            update equipment_reporting_snapshots set row_count=100202;
            update equipment_reporting_work_orders set dispatched='January';
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            values ('2027-H1','Full regional snapshot','Ohio','2027-02-02','Fixture','new.xlsx','Data','scale',100200,'{}','Validated');
            insert into equipment_reporting_work_orders
            select v,'fixture-'||i||'-'||num,(100+i)::text,(100+i)::text,'PM','Field Technician','field technician',
                true,'Ohio','ohio','Region','Director',outcome,outcome,'Ice Maker','','','January','','','',''
            from generate_series(1,501) i cross join generate_series(1,200) num cross join generate_series(1,2) v
            cross join lateral (select case when num<=3-v then 'Accepted' else 'Closed Complete' end as outcome) s;
        """)
    base = "/api/workspaces/3/"
    path = base + "published-schedules/1/progress"
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success

        def timed(label, endpoint, **params):
            start = perf_counter()
            response = client.get(endpoint, params=params)
            print(label, round(perf_counter()-start, 3), "s", len(response.content), "bytes")
            assert response.is_success
            return response

        rows = timed("Map", path).json()["rows"]
        assert len(rows) == 501 and sum(row["open"] for row in rows) == 501
        assert sum(row["unknown"] for row in rows) == 2
        report = timed("Checklist filter", path, employee=1, checklist=1).json()
        assert report["groups"] == {"Review exceptions":3, "Confirmed open work":500}
        download = timed("Excel", path, employee=1, format="xlsx", review=report["parts"]["review"])
        sheet = load_workbook(BytesIO(download.content),read_only=True)["Confirmed open work"]
        assert sheet.max_row == 505
        assert len({row[7] for row in sheet.iter_rows(min_row=6,values_only=True)}) == 500
        result = timed("Comparison", base+"equipment/2/compare/1").json()
        assert result["changes"][0]["newly"] == 501 and result["changes"][0]["matched"] == 100200


def test_filtered_dispatch(api_environment, monkeypatch):
    from starlette.testclient import TestClient
    from src import react_api
    from openpyxl import load_workbook
    from pypdf import PdfReader

    class Clock(date):
        @classmethod
        def today(cls):
            return date(2027, 1, 8)

    monkeypatch.setattr(react_api, "date", Clock)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            update equipment_reporting_work_orders set dispatched='January';
            update schedule_items set sequence_number=9 where pmt_schedule_run_id=1;
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            values ('102',1,true,now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-10',4,2,1,1,'PMT','Scheduled',false,now(),now());
        """)
    path = "/api/workspaces/3/published-schedules/1/progress?dispatch=1"
    origin = "https://field-planner.example.test"
    with TestClient(react_api.create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        preview = client.get(path).json()
        included, = preview["visits"]
        assert included["orders"] == 1 and included["remaining_stop"] == 1 and included["original_stop"] == 9
        assert preview["excluded"][0]["reason"] == "No reporting data"
        review = preview["parts"]["review"]
        assert client.get(path + "&format=xlsx").status_code == 409
        for fmt in ["xlsx","pdf","html"]:
            download = client.get(path + "&format=" + fmt + "&review=" + review)
            assert download.status_code == 200
            if fmt == "xlsx":
                sheet = load_workbook(BytesIO(download.content)).active
                assert sheet.max_row == 6
                content = str(list(sheet.values)[-1])
            elif fmt == "pdf":
                content = " ".join(page.extract_text() for page in PdfReader(BytesIO(download.content)).pages)
            else:
                content = download.text
            assert "WO-open" in content and "WO-complete" not in content and "2027-01-10" in content
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-04-10',1,1,2,2,'PMT','Scheduled',false,now(),now());
            """)
        assert client.get(path + "&employee=1").json()["visits"] == []
        assert client.get(path + "&format=xlsx&review=" + review).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.schedule_items set status='Superseded' where pmt_schedule_run_id=2;
                update fp_member.schedule_items set schedule_date='2027-01-07' where store_id=1 and pmt_schedule_run_id=1;
            """)
        assert client.get(path).json()["visits"] == []


def seed_departure(api_environment):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            update pmt_schedule_runs set cycle_start='2035-01-01',cycle_end='2035-06-30';
            update schedule_items set schedule_date='2035-01-10';
            update stores set assigned_pmt_employee_id=2;
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            select (100+i)::text,2,true,now(),now() from generate_series(2,10) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,case when i=10 then date '2035-01-01' else date '2035-04-01' end,i,i,1,
                1,'PMT','Scheduled',false,now(),now() from generate_series(2,10) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2035-05-01',i-4,i,2,1,'PMT','Scheduled',false,now(),now() from generate_series(5,7) i;
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            values ('2035 H1','Full regional snapshot','Ohio','2035-02-02','Fixture','feb.xlsx','Data','feb',9,'{}','Validated');
            insert into equipment_reporting_work_orders
            select 2,'fixture-'||i,(100+i)::text,(100+i)::text,'PM','Field Technician','field technician',
                true,'Ohio','ohio','Region','Director',outcome,outcome,'Ice Maker','','','January','','','',''
            from generate_series(1,9) i cross join lateral
                (select case when i<=4 then 'Closed Complete' else 'Accepted' end as outcome) s;
        """)


def test_departure_ten_obligations(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from concurrent.futures import ThreadPoolExecutor
    from collections import Counter

    seed_departure(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-reconciliation/1/departure"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        scope = dict(employee=1, effective="2035-02-03")
        assert client.post(path.replace("/3/","/4/"),json=scope).status_code == 403
        scan = client.post(path,json=scope).json()
        assert Counter(row["state"] for row in scan["rows"]) == {
            "Completed":4, "Already scheduled":3, "Ready to schedule":2, "Missing evidence":1}
        assert client.post(path,json=dict(scope,selected=[1])).status_code == 409
        move = dict(scope,selected=[8,9])
        preview = client.post(path,json=move).json()
        assert [row["proposed_stop"] for row in preview["changes"]] == [1,2]
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs")) == 2
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=1 where id=8")
        apply = dict(move,confirm=True,signature=preview["signature"])
        assert client.post(path,json=apply).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=8")
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _:client.post(path,json=apply).status_code,range(2))) == [200,409]
        with api_environment.connect() as conn:
            assert conn.scalars(text("""select id from fp_member.schedule_items
                where pmt_schedule_run_id=1 and id<=10 and employee_id=2 order by id""")).all() == [8,9]
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
            assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='PMT remaining work reassigned'")) == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_departure_browser(api_environment, monkeypatch):
    seed_departure(api_environment)
    run_browser_workflow(monkeypatch, "departure.cjs")


def test_departure_duplicate_withdrawal(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_departure(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-reconciliation/1/departure"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        scope = dict(employee=1, effective="2035-02-03")
        for ids in ([1], [8], [10], [11]):
            assert client.post(path,json=dict(scope,withdraw=ids)).status_code == 409
        request = dict(scope, withdraw=[5])
        preview = client.post(path,json=request).json()
        change, = preview["changes"]
        assert change["action"] == "Withdraw duplicate" and change["survivor"] == 11
        assert change["orders"] == ["fixture-5"]
        apply = dict(request, confirm=True, signature=preview["signature"])
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set status='Completed' where id=11")
        assert client.post(path,json=apply).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set status='Scheduled' where id=11")
            conn.exec_driver_sql("update fp_member.schedule_items set schedule_source='Targeted return' where id=12")
        assert client.post(path,json=dict(scope,withdraw=[6])).status_code == 409
        preview = client.post(path,json=request).json()
        result = client.post(path,json=dict(apply,signature=preview["signature"]))
        assert result.json() == {"moved":0,"withdrawn":1,"run":1}
        assert client.post(path,json=apply).status_code == 409
        with api_environment.connect() as conn:
            assert conn.execute(text("""select id,status from fp_member.schedule_items where store_id=5
                and pmt_schedule_run_id=1 order by id""")).all() == [(5,"Superseded"),(11,"Scheduled")]
            assert conn.scalar(text("""select count(*) from fp_member.schedule_items i join fp_member.pmt_schedule_runs r
                on r.id=i.pmt_schedule_run_id where i.store_id=5 and r.status='Snapshot' and i.status='Scheduled'""")) == 2
            assert conn.scalar(text("select count(*) from fp_member.audit_log where action_type='PMT duplicate withdrawn'")) == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_employee_departure_browser(api_environment, monkeypatch):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update fp_member.employees set home_latitude=40.1,home_longitude=-82.4 where id=2")
    run_browser_workflow(monkeypatch, "employee_departure.cjs")
    with api_environment.connect() as conn:
        assert conn.scalar(text("select assigned_pmt_employee_id from fp_member.stores where id=1")) == 2
        assert conn.scalar(text("select employee_id from fp_member.schedule_items where id=1")) == 1


def install_review(engine, suffix=""):
    with engine.begin() as conn:
        conn.execute(text(Path(f"database_migrations/pmt_equipment_review{suffix}.sql").read_text()))


def seed_review(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path = fp_member;
            insert into stores(store_number,assigned_pmt_employee_id,active,created_at,updated_at)
            select (100+i)::text,2,true,now(),now() from generate_series(2,5) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2027-01-10',i,i,1,1,'PMT','Scheduled',false,now(),now() from generate_series(2,5) i;
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            values ('2027 H1','Full regional snapshot','East','2027-01-15','Fixture','first.xlsx','Data','base',48,'{}','Validated'),
                   ('2027 H1','Full regional snapshot','East','2027-01-31','Fixture','last.xlsx','Data','last',47,'{}','Validated');
            insert into equipment_reporting_work_orders
            select v,'PM-'||i||'-'||num,(100+i)::text,(100+i)::text,'PM','Field Technician','field technician',
                true,'Ohio','ohio','Region','Director',outcome,outcome,'Cappuccino','','','January','','','',''
            from generate_series(1,4) i cross join generate_series(1,12) num cross join generate_series(2,3) v
            cross join lateral (select case when i=3 or (i=2 and num=12) then 'Accepted'
                else 'Closed Complete' end as outcome) s where not(v=3 and i=4 and num=12)
        """)


def test_final_review(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_review(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-carryover/1/equipment/3?month=2027-01"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        login = {"identifier":"member","password":"test-password"}
        assert client.post("/api/login",json=login).is_success
        assert client.get(path.replace("/3/pmt","/4/pmt")).status_code == 403
        assert client.get(path).json()["warnings"]
        install_review(api_environment)
        install_review(api_environment)
        review = client.get(path).json()
        assert not review["warnings"]
        a,b,c,d,e = sorted(review["rows"],key=lambda r:r["store"])
        assert a["completion"] == 1 and a["decision"] == "Complete"
        assert b["completion"] == pytest.approx(11/12) and len(b["orders"]) == 1
        assert c["completion"] == 0 and c["open"] == 12
        assert d["closed"] == 11 and d["unknown"] == 1 and d["completion"] is None
        assert e["reason"] == "No Reporting Data" and e["completion"] is None
        final = dict(action="Final",revision=review["revision"],confirm=True)
        assert client.post(path,json=final).is_success
        assert client.post(path,json=final).status_code == 409
        review = client.get(path).json()
        assert review["final"]
        decision = dict(action="Deferred",store=2,revision=review["revision"],confirm=True,
                        reason="Repair pending",responsible="Manager",review_date=date.today().isoformat())
        for store in (1,4,5):
            assert client.post(path,json={**decision,"store":store}).status_code == 400
        assert client.post(path,json=decision).is_success
        assert client.post("/api/logout").is_success
        assert client.post("/api/login",json=login).is_success
        review = client.get(path).json()
        deferred = next(r for r in review["rows"] if r["store_id"] == 2)
        assert deferred["due"] and deferred["decision"] == "Deferred"
        for fmt in ("xlsx","pdf"):
            response = client.get(path+"&format="+fmt+"&review="+review["parts"]["review"])
            assert response.is_success, response.content[:200]
            if fmt == "xlsx":
                from openpyxl import load_workbook
                book = load_workbook(BytesIO(response.content))
                assert book["Decision history"].cell(6,3).value == "Deferred"
                assert book["Remaining orders"].cell(6,6).value == "PM-2-12"
            else:
                from pypdf import PdfReader
                report = " ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
                assert "Cappuccino" in report and "Deferred" in report
        install_review(api_environment,"_rollback")
        assert client.get(path).json()["warnings"]
        install_review(api_environment)
        assert client.get(path).json()["revision"] == review["revision"]
        progress = "/api/workspaces/3/published-schedules/1/progress?snapshot="
        def held(snapshot):
            rows = client.get(progress+str(snapshot)).json()["rows"]
            return next(r for r in rows if r["store_id"] == 2)["outstanding"]
        assert held(3)[0]["action"] == "Deferred"
        dispatch = client.get(progress+"3&dispatch=1").json()
        assert any(r["reason"] == "Deferred" for r in dispatch["excluded"])
        for snapshot,status in [(4,"Closed Complete"),(5,"Accepted")]:
            with api_environment.begin() as conn:
                conn.execute(text("set local search_path=fp_member"))
                conn.execute(text("""
                    insert into equipment_reporting_snapshots
                        (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
                    select cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,:key,row_count,validation,status
                    from equipment_reporting_snapshots where id=3
                """), {"key":str(snapshot)})
                conn.execute(text("""
                    insert into equipment_reporting_work_orders
                    select :id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                        raw_status,case when wo='PM-2-12' then :outcome else status end,equipment,priority,vendor,
                        dispatched,al,ml,regional_director,zone_vp
                    from equipment_reporting_work_orders where snapshot_id=3
                """), dict(id=snapshot,outcome=status))
            corrected = client.get(path.replace("equipment/3","equipment/"+str(snapshot))).json()
            row = next(r for r in corrected["rows"] if r["store_id"] == 2)
            assert row["stale"] and not corrected["final"]
            if snapshot == 4:
                assert row["category"] == "Complete" and held(4) == []
            else:
                assert row["reopened"] == 1 and held(5)[0]["action"] == "Review correction"
        assert held(3)[0]["action"] == "Deferred"
        assert client.post(path,json=decision).status_code == 409
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 5
            conn.execute(text("update public.app_metadata set metadata_value=:v where metadata_key='hybrid.modules'"),
                         {"v":'{"Carryover & Backlog":false}'})
        assert client.get(path).status_code == 403
        assert client.post(path,json=decision).status_code == 403
        assert held(5)[0]["action"] == "Held for review"


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_final_review_browser(api_environment, monkeypatch):
    seed_review(api_environment)
    install_review(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update fp_member.pmt_schedule_runs set schedule_mode='Monthly store list only' where id=1")
    run_browser_workflow(monkeypatch, "final_review.cjs")


def test_rebuild_evidence_guards(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from openpyxl import load_workbook

    seed_review(api_environment)
    install_review(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update stores set assigned_pmt_employee_id=2,latitude=40,longitude=-82;
            update equipment_reporting_snapshots set scope_label='East',cycle='2027 H2' where id=1;
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-carryover/1/equipment/3?month=2027-01"
    compare = "/api/workspaces/3/pmt-reconciliation/compare?run=1&date=2027-01-01&all-dates=true"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        for action in ("Final","Deferred"):
            revision = client.get(path).json()["revision"]
            assert client.post(path,json=dict(action=action,confirm=True,revision=revision,store=2,
                review_date="2030-01-01",responsible="Manager",reason="Parts pending")).is_success
        payload = dict(stops=[1,2],target=5)
        preview = client.post(compare,json=payload).json()
        assert {"Completed","Order held for review"} <= {row["status"] for row in preview["overlaps"]}
        payload["signature"] = preview["signature"]
        book = load_workbook(BytesIO(client.post(compare,json={**payload,"export":True}).content))
        assert any("Order held for review" in row for row in book["Overlapping Stops"].values)
        assert client.post(compare,json={**payload,"apply":True}).status_code == 409
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where employee_id=1")) == 5


def test_departure_previous_cycle(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_departure(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            values ('Previous','2034-07-01','2034-12-31',6,8,'Published',now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2034-12-11',1,8,1,3,'PMT','Scheduled',false,now(),now());
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            values ('2034 H2','Full regional snapshot','Ohio','2034-12-31','Fixture','earlier.xlsx','Data','earlier',1,'{}','Validated');
            insert into equipment_reporting_work_orders
            select 3,'old-8',store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                raw_status,status,equipment,priority,vendor,'December',al,ml,regional_director,zone_vp
            from equipment_reporting_work_orders where snapshot_id=2 and wo='fixture-8'
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/pmt-reconciliation/1/departure"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        scope = dict(employee=1, effective="2035-02-03", earlier=True)
        scan = client.post(path,json=scope).json()
        assert len(scan["rows"]) == 11
        old,new = [r for r in scan["rows"] if r["store"] == "108"]
        assert old["state"] == "Earlier unfinished" and old["orders"] == ["old-8"]
        assert new["state"] == "Ready to schedule" and new["orders"] == ["fixture-8"]
        assert client.post(path,json=dict(scope,selected=[old["id"]])).status_code == 409
        preview = client.post(path,json=dict(scope,selected=[new["id"]])).json()
        assert client.post(path,json=dict(scope,selected=[new["id"]],confirm=True,signature=preview["signature"])).is_success
        with api_environment.connect() as conn:
            assert conn.scalar(text("select employee_id from fp_member.schedule_items where pmt_schedule_run_id=3")) == 1


def test_targeted_revision(api_environment):
    check_targeted_revision(api_environment, False)


def test_combined_revision(api_environment):
    check_targeted_revision(api_environment, True)


def check_targeted_revision(api_environment, combine):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from openpyxl import load_workbook

    seed_review(api_environment)
    install_review(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update fp_member.pmt_schedule_runs set schedule_mode='Monthly store list only' where id=1")
    if combine:
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-04-01',1,2,2,1,'PMT','Scheduled',false,now(),now())
            """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/pmt-carryover/1/equipment/3"
    path = base+"?month=2027-01"
    revision = base+"/revision?month=2027-01"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        for action in ("Final","Combine" if combine else "Return"):
            payload = dict(action=action,confirm=True,revision=client.get(path).json()["revision"],
                           reason="Cappuccino repair",store=2)
            if combine and action == "Combine":
                assert client.post(path,json=dict(payload,action="Return")).status_code == 409
            assert client.post(path,json=payload).is_success
        scope = dict(revision=client.get(path).json()["revision"],month="2027-04",store=2)
        preview = client.post(revision,json=scope).json()
        assert preview.get("proposal",{}).get("orders") == ["PM-2-12"], preview
        approval = dict(scope,confirm=True,signature=preview["signature"])
        with api_environment.begin() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items")) == 5+int(combine)
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=1 where id=2")
        assert client.post(revision,json=approval).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.stores set assigned_pmt_employee_id=2 where id=2")
            conn.exec_driver_sql("""
                insert into fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                    pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
                values (1,'2027-05-01',1,2,2,2,'PMT','Scheduled',false,now(),now())
            """)
        assert client.post(revision,json=approval).status_code == 409
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set status='Canceled' where pmt_schedule_run_id=2")
        saved = client.post(revision,json=approval)
        assert saved.is_success, saved.text
        assert client.post(revision,json=approval).status_code == 409
        assert next(row for row in client.get(path).json()["rows"] if row["store_id"]==2)["decision"] == "Scheduled orders"
        progress = "/api/workspaces/3/published-schedules/1/progress?snapshot=3&dispatch=1"
        result = client.get(progress).json()
        assert [(r["store"],r["orders"]) for r in result["visits"]] == [("102",1)]
        book = load_workbook(BytesIO(client.get(progress+"&format=xlsx&review="+result["parts"]["review"]).content))
        values = list(book["Remaining route"].values)
        assert len(values) >= 6 and "PM-2-12" in values[5]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where pmt_schedule_run_id=1")) == 6
            assert conn.scalar(text("select count(*) from fp_member.pmt_schedule_runs where status='Snapshot'")) == 1
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                set local search_path=fp_member;
                insert into equipment_reporting_snapshots
                    (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
                select cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,'corrected',row_count,validation,status
                from equipment_reporting_snapshots where id=3;
                insert into equipment_reporting_work_orders
                select 4,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                    raw_status,case when wo='PM-2-12' then 'Closed Complete' else status end,equipment,priority,vendor,
                    dispatched,al,ml,regional_director,zone_vp
                from equipment_reporting_work_orders where snapshot_id=3;
            """)
        corrected = client.get(path.replace("equipment/3","equipment/4")).json()
        assert next(r for r in corrected["rows"] if r["store_id"] == 2)["decision"] == "Review correction"
        assert not client.get(progress.replace("snapshot=3","snapshot=4")).json()["visits"]
        assert client.get(progress+"&format=xlsx&review="+result["parts"]["review"]).status_code == 409


def test_staffing_balance(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    seed_review(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/map/scenarios"
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update employees set monthly_pmt_store_target=1;
            update stores set assigned_pmt_employee_id=1;
        """)
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        def call(action, plan=None, status=200, **fields):
            response = client.post(path,json={**(plan or {}),**fields,"action":action})
            assert response.status_code == status,response.text[:300]
            return response.json()
        current = call("create",initial="live",name="Staffing")
        current = call("staffing",current,date="2027-03-01",person=1,limit=0)
        assert len(call("view",current)["changes"]) == 5
        assert call("review",current)["blocked"]
        assert not call("balance",current,objective="coverage",people=[2])["moves"]
        assert len(call("balance",current,objective="coverage",stores=[1,2])["moves"]) == 3
        preview = call("balance",current,objective="coverage")
        assert len(preview["moves"]) == 4 and len(preview["unresolved"]) == 1
        choice = dict(objective="coverage",signature=preview["signature"],selected=[r["id"] for r in preview["moves"][:2]])
        call("accept-balance",current,status=400,**{**choice,"selected":[99]})
        partial = call("accept-balance",current,**choice)
        assert sum(r["target"] == 2 for r in call("view",partial)["stores"]) == 2
        call("accept-balance",current,status=409,**choice)
        undo = call("undo-planning",partial)
        assert all(r["target"] is None for r in call("view",undo)["stores"])
        current = call("staffing",undo,date="2027-03-01",person=2,limit=5)
        preview = call("balance",current,objective="coverage")
        saved = call("accept-balance",current,objective="coverage",signature=preview["signature"],selected=[1,2,3,4,5])
        assert not call("review",saved)["blocked"]
        with api_environment.connect() as conn:
            assert conn.scalar(text("select count(*) from fp_member.stores where assigned_pmt_employee_id=1")) == 5
            assert conn.scalar(text("select count(*) from fp_member.employees where active")) == 2
            assert conn.scalar(text("select count(*) from fp_member.schedule_items where employee_id=1")) == 5


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_staffing_browser(api_environment, monkeypatch):
    seed_review(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.employees set monthly_pmt_store_target=1;
            update fp_member.stores set assigned_pmt_employee_id=1;
        """)
    run_browser_workflow(monkeypatch, "scenario_staffing.cjs")


def test_equipment_monthly_trend(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app
    from openpyxl import load_workbook

    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            insert into equipment_reporting_snapshots
                (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
            select cycle,scope_kind,scope_label,d,imported_by,filename,worksheet,d::text,row_count,validation,status
            from equipment_reporting_snapshots cross join (values(date '2027-02-28'),(date '2027-04-09')) dates(d)
            order by dates.d;
            insert into equipment_reporting_work_orders
            select v,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                'Closed Complete','Closed Complete',equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp
            from equipment_reporting_work_orders cross join generate_series(2,3) v
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/equipment/3/team/trend"
    with TestClient(create_app(),base_url=origin,headers={"Origin":origin}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        scope = {"technician":"Field Technician","months":"custom","from":"2027-01","to":"2027-04"}
        assert client.get(path.replace("/3/equipment","/4/equipment"),params=scope).status_code == 403
        data = client.get(path,params=scope).json()
        a,b,c,d = data["rows"]
        assert a["completion"] == 50 and b["change_pp"] == 50 and b["complete_stores"] == 1
        assert c["coverage"] == "Gap" and d["coverage"] == "Partial month" and d["change_pp"] is None
        for months in (3,6,12):
            assert len(client.get(path,params=dict(scope,months=months)).json()["rows"]) == months
        export = dict(scope,format="xlsx",review=data["parts"]["review"])
        book = load_workbook(BytesIO(client.get(path,params=export).content))
        assert "2027-02" in list(book["Monthly observations"].values)[6]
        assert client.get(path,params=dict(export,technician="Unknown")).status_code == 409


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_equipment_trend_browser(api_environment,monkeypatch):
    run_browser_workflow(monkeypatch, "equipment_trend.cjs")
