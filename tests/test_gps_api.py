"""Exercise GPS through the real role, transaction, report and download paths."""

import json
import os
from io import BytesIO
from pathlib import Path

import pytest
from sqlalchemy import text
from openpyxl import load_workbook
from starlette.testclient import TestClient

from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from test_gps_storage import HEAD, TRIP
from src.react_api import create_app
from src.gps_reports import TITLES

ORIGIN = "https://field-planner.example.test"
BASE = "/api/workspaces/3/"
GPS = BASE + "gps/"
FILTERS = {"start": "2026-11-01", "end": "2026-12-31", "service": "PMT"}


def login(client, name="manager"):
    assert client.post("/api/login", json=dict(identifier=name, password="test-password")).is_success


def ok(response):
    assert response.is_success, response.text[:400]
    return response.json()


def report(client, filters, *tables):
    data = ok(client.post(GPS + "report", json={"filters": filters, "tables": dict.fromkeys(tables, 1)}))
    return {k: v["rows"] for k, v in data["tables"].items()}


def upload(client, name, payload, **profile):
    def submit(options):
        return ok(
            client.post(
                GPS + "upload?name=" + name,
                content=payload,
                headers={"Content-Type": "application/octet-stream", "X-GPS-Profile": json.dumps(options)},
            )
        )

    body = {"profile": {"distance": "mi", **profile}}
    preview = submit(body)
    assert preview["token"], preview["problems"]
    return submit(dict(body, confirm=preview["token"]))


def migrate(engine):
    with engine.begin() as connection:
        connection.execute(text(Path("database_migrations/gps.sql").read_text()))


def seed(client):
    payload = (HEAD + TRIP).encode()
    upload(
        client,
        "Daily.csv",
        payload,
        **{"from": "2026-11-19", "to": "2026-11-22", "vehicles": "004", "coverage": "complete"}
    )
    upload(client, "Next.csv", (HEAD + TRIP + TRIP.replace("11/20", "12/18")).encode())
    ok(
        client.post(
            GPS + "mapping", json={"kind": "vehicle", "value": "004", "employee_id": 1, "from": "2026-11-01"}
        )
    )
    return payload


def test_periods_access_and_files(api_environment):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        assert not ok(client.get(GPS + "options"))["ready"]
        assert client.get(GPS.replace("/3/", "/4/") + "options").status_code == 403
        migrate(api_environment)
        payload = seed(client)
        options = ok(client.get(GPS + "options"))
        assert len(options["profiles"]) == 1
        assert client.get(GPS + "source?id=1").content == payload
        ok(client.post(GPS + "shared", json={"rules": {"short": 90, "qualifying": 10, "max_miles": 5}}))
        assert client.post(GPS + "shared", json={"rules": {"min_span": 10, "max_span": 5}}).status_code == 400
        data = report(client, FILTERS, *TITLES, "weekly", "timeline")
        assert [row["miles"] for row in data["gps.history"]] == [10, 10]
        assert data["gps.overview"][0]["miles"] == 20
        assert len(data["gps.visit_details"]) == 2
        assert len(data["weekly"]) == 10
        day = dict(FILTERS, start="2026-11-20", end="2026-11-20", employee_id="1")
        detail = report(client, day, "gps.daily_activity", "timeline", "gps.review_flags")
        assert len(detail["timeline"]) == 2
        travel = dict(day, timeline_kind="travel", sort="minutes", focus="timeline", descending=True)
        scoped = dict(day, location_type="store", match_quality="Confirmed", duration_band="60 or more", timeline_kind="stop")
        filtered = report(client, scoped, "timeline", "gps.visit_details", "gps.daily_activity")
        assert [r["minutes"] for r in filtered["timeline"]] == [60]
        assert len(filtered["gps.visit_details"]) == 1
        assert filtered["gps.daily_activity"] == detail["gps.daily_activity"]
        calendar = ok(client.post(GPS+"calendar", json=dict(filters=scoped)))
        assert calendar[0]["matching_intervals"] == 1
        store = dict(day, store="101")
        activity = report(client, store, "timeline", "gps.daily_activity")
        assert [(r["kind"],r["store_number"]) for r in activity["timeline"]] == [("travel","101"),("stop","101")]
        assert activity["gps.daily_activity"] == detail["gps.daily_activity"]
        assert ok(client.post(GPS+"calendar", json=dict(filters=store)))[0]["matching_intervals"] == 2
        absent = dict(day, store="999")
        assert not report(client, absent, "timeline")["timeline"]
        assert ok(client.post(GPS+"calendar", json=dict(filters=absent)))[0]["matching_intervals"] == 0
        workbook = client.post(BASE+"section-export", json=dict(
            format="xlsx", sections=["gps.daily_activity"], filters=dict(store, variant="timeline")))
        sheet = list(load_workbook(BytesIO(workbook.content))["Activity timeline"].values)
        assert [str(row[sheet[0].index("Store number")]) for row in sheet[1:]] == ["101","101"]
        shorter = dict(scoped, duration_band="15 to under 60")
        calendar = ok(client.post(GPS+"calendar", json=dict(filters=shorter)))
        assert calendar[0]["matching_intervals"] == 0 and calendar[0]["activity"]
        assert not report(client, shorter, "timeline")["timeline"]
        assert not report(client, dict(scoped, match_quality="Ambiguous"), "gps.visit_details")["gps.visit_details"]
        assert client.post(GPS+"calendar", json=dict(filters=dict(scoped, duration_band="invalid"))).status_code == 400
        exported = client.post(BASE+"section-export", json=dict(
            format="xlsx", sections=["gps.daily_activity"], filters=dict(scoped, variant="timeline")))
        sheet = list(load_workbook(BytesIO(exported.content))["Activity timeline"].values)
        assert [row[sheet[0].index("Kind")] for row in sheet[1:]] == ["stop"]
        trips = report(client, travel, "timeline", "gps.daily_activity")
        assert [row["kind"] for row in trips["timeline"]] == ["travel"]
        assert trips["gps.daily_activity"] == detail["gps.daily_activity"]
        exported = client.post(BASE + "section-export", json=dict(
            format="xlsx", sections=["gps.daily_activity"], filters=dict(travel, variant="timeline")))
        assert exported.is_success
        sheet = list(load_workbook(BytesIO(exported.content))["Activity timeline"].values)
        assert [row[sheet[0].index("Kind")] for row in sheet[1:]] == ["travel"]
        assert detail["gps.daily_activity"][0]["qualifying_visits"] == 1
        review = next(r for r in detail["gps.review_flags"] if r["rule"] == "max_miles")
        ok(
            client.post(
                GPS + "review",
                json=dict(
                    filters=day,
                    finding_id=review["finding_id"],
                    evidence_id=review["evidence_id"],
                    status="Explained",
                    note="Private manager note",
                ),
            )
        )
        ok(client.post(GPS + "hours", json=dict(date=day["start"], employee_id=1, source="Manual", hours=2)))
        week = dict(day, start="2026-11-16", end="2026-11-22")
        rows = report(client, week, "gps.daily_activity", "gps.management_notes", "gps.missing_dates")
        assert rows["gps.management_notes"][0]["note"] == "Private manager note"
        assert rows["gps.daily_activity"][0]["coverage"] == "Outside coverage"
        assert "No GPS activity" in rows["gps.daily_activity"][3]["state"]
        assert rows["gps.daily_activity"][4]["difference_hours"] == 0
        params = dict(sections=list(TITLES), filters=FILTERS, format="xlsx")
        response = client.post(BASE + "section-export", json=params)
        assert response.is_success, response.text[:400]
        book = load_workbook(BytesIO(response.content))
        assert len(book.worksheets) >= 20
        assert book["GPS Overview Summary"]["A2"].value
        rows = list(book["Daily Activity"].values)
        assert (
            len(rows) == 62
            and sum(
                r[rows[0].index("Miles")] for r in rows[1:] if isinstance(r[rows[0].index("Miles")], (int, float))
            )
            == 20
        )
        params.update(filters=day, sections=["gps.daily_activity", "gps.review_flags"], audience="employee")
        response = client.post(BASE + "section-export", json=params)
        assert response.is_success, response.text[:400]
        book = load_workbook(BytesIO(response.content))
        content = str([list(sheet.values) for sheet in book])
        assert (
            "Private manager note" not in content
            and "Attendance" not in content
            and "Reported hours" not in content
        )
        assert len(list(book["Daily Activity"].values)) == 2
        params.update(format="pdf")
        response = client.post(BASE + "section-export", json=params)
        assert response.content.startswith(b"%PDF")
        assert (
            client.post(BASE + "section-export", json=dict(params, sections=["gps.management_notes"])).status_code
            == 403
        )
        screen = ok(client.post(GPS + "report", json={"filters": day, "tables": {"gps.daily_activity": 1}}))
        params["filters"] = dict(day, revision=screen["revision"])
        assert client.post(BASE + "section-export", json=params).is_success
        ok(client.post(GPS + "shared", json={"rules": {"max_miles": 15}}))
        assert client.post(BASE + "section-export", json=params).status_code == 409
        ok(client.post(GPS + "shared", json={"rules": {"max_miles": 5}}))
        login(client, "member")
        assert client.get(GPS + "source?id=1").status_code == 403
        assert client.post(GPS + "review", json={}).status_code == 403
        assert client.post(GPS + "shared", json={}).status_code == 403
        assert client.post(GPS + "mapping", json={}).status_code == 403
        assert "note" not in report(client, day, "gps.review_flags")["gps.review_flags"][0]
        login(client, "admin")
        previous = ok(client.get("/api/modules"))["choices"]
        ok(
            client.post(
                "/api/modules", json=dict(previous=previous, module="GPS Activity & Store Visits", enabled=False)
            )
        )
        assert client.get(GPS + "options").status_code == 403
        assert client.post(BASE + "section-export", json=params).status_code == 403
        with api_environment.connect() as connection:
            assert connection.exec_driver_sql("select count(*) from fp_member.calloff_pto").scalar() == 0
            assert (
                connection.exec_driver_sql("select status from fp_member.schedule_items").scalar() == "Scheduled"
            )
            assert (
                connection.exec_driver_sql("select assigned_pmt_employee_id from fp_member.stores").scalar() == 1
            )


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_equipment_gps_browser(api_environment, monkeypatch):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        seed(client)
        login(client, "member")
        path = BASE + "equipment/1/team/trend"
        scope = dict(technician="Field Technician", months=3)
        assert ok(client.get(path,params=scope))["travel_employee"] == 1
        monkeypatch.setenv("FIELD_PLANNER_GPS_TREND_FIXTURE","1")
        run_browser_workflow(monkeypatch, "equipment_trend.cjs")
        with api_environment.begin() as conn:
            conn.execute(text("update public.app_metadata set metadata_value=:v where metadata_key='hybrid.modules'"),
                         {"v":'{"GPS Activity & Store Visits":false}'})
        assert "travel_employee" not in ok(client.get(path,params=scope))
        assert client.post(GPS+"report",json={"filters":FILTERS,"tables":{"gps.history":1}}).status_code==403


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_gps_browser(api_environment, monkeypatch):
    from src import store_addresses
    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.stores set store_name='Speedway'")
    monkeypatch.setattr(store_addresses, "check_chains", lambda points: {key: [] for key in points})
    monkeypatch.setattr(store_addresses, "suggestions", lambda points: [
        [dict(address="125 MAIN ST", city="TEST CITY", zip="43201", meters=5, latitude=40.10005, longitude=-82.4, checked=True),
         dict(address="123 MAIN ST", city="TEST CITY", zip="43201", historical="Speedway", meters=22,
              latitude=40.1002, longitude=-82.4, retailer="Speedway 1234", retailer_meters=30, checked=True)]
        for point in points])
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        seed(client)
    run_browser_workflow(monkeypatch, "gps.cjs")


def seed_schedule_coverage(engine):
    migrate(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update pmt_schedule_runs set cycle_start='2026-07-01',cycle_end='2026-12-31',run_name='Fall cycle' where id=1;
            update schedules set start_date='2026-07-01',end_date='2026-12-31' where id=1;
            update schedule_items set schedule_date='2026-11-20' where pmt_schedule_run_id=1;
            insert into stores(store_number,active,latitude,longitude,created_at,updated_at)
            values ('102',true,40.2,-82.5,now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2026-11-20',2,2,2,1,'PMT','Scheduled',false,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        upload(client,"November.csv",(HEAD+TRIP).encode(),
               **{"from":"2026-11-01","to":"2026-11-30","vehicles":"004","coverage":"complete"})
        ok(client.post(GPS+"mapping",json={"kind":"vehicle","value":"004","employee_id":1,"from":"2026-11-01"}))
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":90}}))


def seed_team_loan(api_environment):
    seed_schedule_coverage(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update schedules set status='Published' where id=1;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,team_id,
                                       work_type,status,rain_delay,created_at,updated_at)
            select 1, date '2026-11-18'+i, i, 1, 1, 'Brand Enhancement','Scheduled',false,now(),now()
            from generate_series(1,4) as i
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        ok(client.post(GPS+"mapping", json={"kind":"vehicle", "value":"004", "team_id":1,
                                           "from":"2026-11-19", "to":"2026-11-21"}))


def test_team_vehicle_browser(api_environment, monkeypatch):
    seed_team_loan(api_environment)
    monkeypatch.setenv("FIELD_PLANNER_GPS_TEAM_FIXTURE", "1")
    run_browser_workflow(monkeypatch, "gps.cjs")


def test_team_guest_driver(api_environment):
    seed_team_loan(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        # Same driver and truck, one trip during the team loan and one after its end.
        upload(client, "Returned.csv", (HEAD + TRIP.replace("11/20", "11/22")).encode())
        dates = dict(start="2026-11-19", end="2026-11-22", service="BET")
        team = dict(dates, team_id=1)
        driver, = [r for r in report(client, team, "comparison")["comparison"] if r["employee_id"]]
        assert driver["employee_id"] == 1 and driver["miles"] == 10
        assert report(client, dict(dates, employee_id=1), "gps.overview")["gps.overview"][0]["miles"] == 20
        both = dict(team, employee_id=driver["employee_id"])
        view = report(client, both, "calendar", "gps.overview", "timeline", "gps.review_flags")
        assert view["gps.overview"][0]["miles"] == driver["miles"]
        assert {r["date"] for r in view["timeline"]} == {"2026-11-20"}
        assert not any(r["rule"] == "no_activity" for r in view["gps.review_flags"])
        assert all(r["coverage"] == "Partial or uncertain" for r in view["calendar"])
        assert ok(client.post(GPS+"calendar", json=dict(filters=both))) == view["calendar"]
        output = client.post(BASE+"section-export", json=dict(sections=["gps.daily_activity"],
                             filters=dict(both, variant="timeline"), format="xlsx"))
        assert output.is_success
        header, *rows = load_workbook(BytesIO(output.content))["Activity timeline"].values
        assert len(rows) == 2
        assert {r[header.index("Date")].strftime("%Y-%m-%d") for r in rows} == {"2026-11-20"}
        assert sum(r[header.index("Miles")] for r in rows if r[header.index("Kind")] == "travel") == 10


def test_team_vehicle_loan_coverage(api_environment):
    seed_team_loan(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        dates = dict(start="2026-11-19", end="2026-11-22")
        scope = dict(dates, service="BET", schedule="1", team_id=1)
        data = report(client, scope, "calendar", "gps.schedule_comparison", "gps.review_flags", "comparison")
        assert [r["coverage"] for r in data["calendar"]] == ["Declared coverage"]*3 + ["Partial or uncertain"]
        rows = sorted(data["gps.schedule_comparison"], key=lambda r: r["start"])
        assert [r["covered_days"] for r in rows] == [1,1,1,0]
        assert [r["evidence"] for r in rows] == ["No qualifying evidence"]*3 + ["Evidence coverage insufficient"]
        assert not any(r["rule"] == "no_activity" for r in data["gps.review_flags"])
        assert [r["employee_id"] for r in data["comparison"] if r["employee_id"]] == [1]
        owner = report(client, dict(dates, employee_id=1), "calendar")["calendar"]
        assert [r["coverage"] for r in owner] == ["Partial or uncertain"]*3 + ["Declared coverage"]
        assert owner[1]["activity"]  # The confirmed driver still gets the trip.
        ok(client.post(GPS+"shared", json={"rules":{"qualifying":30}}))
        matched = report(client, dict(scope, vehicle="004"), "gps.schedule_comparison")["gps.schedule_comparison"]
        assert [r["start"] for r in matched if r["evidence"] == "Qualifying evidence"] == ["2026-11-20"]

        unnamed = TRIP.replace("Field Technician", "").replace("11/20", "11/21")
        upload(client, "Shared.csv", (HEAD + unnamed).encode())
        key = "gps.schedule_comparison"
        shared = report(client, scope, key, "by_subject", "gps.overview")
        assert sorted(r["start"] for r in shared[key] if r["qualifying_sessions"]) == ["2026-11-20", "2026-11-21"]
        assert shared["gps.overview"][0]["miles"] == 20
        observed = [r for r in shared["by_subject"] if r["observed"]]
        assert len(observed) == 2
        truck = next(r for r in observed if r["date"] == "2026-11-21")
        assert truck["employee_id"] is None and truck["coverage"] == "Declared coverage"
        assert truck["attribution"] == "Team/vehicle activity"

        # A second assigned truck without a report makes the team window incomplete.
        ok(client.post(GPS+"mapping", json={"kind":"vehicle", "value":"005", "team_id":1,
                                           "from":"2026-11-19", "to":"2026-11-19"}))
        missing = dict(scope, evidence_filter="missing")
        gaps = report(client, missing, "calendar", key)
        assert gaps["calendar"][0]["coverage"] == "Partial or uncertain"
        assert sorted(r["start"] for r in gaps[key]) == ["2026-11-19", "2026-11-22"]
        limited = report(client, dict(missing, vehicle="004"), key)[key]
        assert [(r["start"], r["limited_days"]) for r in limited] == [("2026-11-19",1),("2026-11-22",0)]
        response = client.post(BASE+"section-export", json=dict(sections=[key], filters=missing, format="xlsx"))
        assert response.is_success
        header, *records = load_workbook(BytesIO(response.content)).worksheets[1].values
        assert [r[header.index("Coverage")] for r in records] == ["0 of 1 day"] * 2
        assert sorted(str(r[header.index("Start")])[:10] for r in records) == ["2026-11-19", "2026-11-22"]


def second_vehicle(client):
    ok(client.post(GPS+"mapping", json={"kind":"vehicle", "value":"005", "employee_id":1,
                                       "from":"2026-11-19", "to":"2026-11-20"}))


def second_vehicle_report(client):
    other = TRIP.replace("004,Field Technician", "005,Field Technician").replace("11/20", "11/21")
    upload(client, "Second.csv", (HEAD+other).encode(),
           **{"from":"2026-11-19", "to":"2026-11-21", "vehicles":"005", "coverage":"complete"})


def test_schedule_assignee_coverage(api_environment):
    seed_schedule_coverage(api_environment)
    key = "gps.schedule_comparison"
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        filters = dict(start="2026-11-01",end="2026-11-30",schedule="1",service="PMT")
        rows = report(client,filters,key)[key]
        assert sorted((r["store_number"],r["evidence"],r["coverage"]) for r in rows) == [
            ("101","No qualifying evidence","30 of 30 days"),("102","Evidence coverage insufficient","0 of 30 days")
        ]
        for mode, number, days in (("unmatched","101",30),("missing","102",0)):
            scope = dict(filters,evidence_filter=mode)
            data = ok(client.post(GPS+"report",json={"filters":scope,"tables":{key:1}}))
            table = data["tables"][key]
            assert table["total"] == len(table["points"]) == 1, table["rows"]
            assert table["points"][0]["store_number"] == number
            assert table["rows"][0]["coverage"] == f"{days} of 30 days"
            response = client.post(BASE+"section-export",json=dict(sections=[key],filters=scope,format="xlsx"))
            assert response.is_success, response.text[:300]
            header, row = load_workbook(BytesIO(response.content)).worksheets[1].values
            assert row[header.index("Coverage")] == f"{days} of 30 days"
            assert str(row[header.index("Store number")]) == number
            from pypdf import PdfReader
            pdf = client.post(BASE+"section-export",json=dict(sections=[key],filters=scope,format="pdf"))
            assert pdf.is_success, pdf.text[:300]
            content = " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages).split())
            assert "Selected evidence filter" in content and table["rows"][0]["evidence"] in content
            assert f"{days} of 30 days" in content
        partial = report(client,dict(filters,start="2026-11-20",employee_id="1"),key)[key]
        assert partial[0]["coverage"] == "11 of 30 days"
        assert partial[0]["evidence"] == "Evidence coverage insufficient"
        second_vehicle(client)
        driver = dict(filters, employee_id="1")
        missing, = report(client, driver, key)[key]
        assert (missing["coverage"], missing["evidence"]) == ("28 of 30 days", "Evidence coverage insufficient")
        second_vehicle_report(client)
        restored, = report(client, driver, key)[key]
        assert (restored["coverage"], restored["evidence"]) == ("30 of 30 days", "No qualifying evidence")


def test_schedule_vehicle_filter(api_environment):
    from pypdf import PdfReader
    seed_schedule_coverage(api_environment)
    key = "gps.schedule_comparison"
    scope = dict(start="2026-11-01", end="2026-11-30", employee_id=1, schedule="1", service="PMT")
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
        login(client)
        second_vehicle(client)
        second_vehicle_report(client)
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":30}}))
        matched, = report(client,scope,key)[key]
        assert matched["evidence"] == "Qualifying evidence"
        # A complete feed for an unused truck does not cover the employee's other assigned vehicle.
        selected = dict(scope, vehicle="005")
        dated = dict(selected,start="2026-11-20",end="2026-11-20")
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pmt_schedule_runs set schedule_mode='Monthly schedule with dates' where id=1")
        row, = report(client,dated,key)[key]
        assert row["evidence"] == "Evidence coverage insufficient"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.pmt_schedule_runs set schedule_mode='Monthly store list only' where id=1")
        # The second truck visited the same store the next day for less than 90 minutes.
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":90}}))
        data = report(client,selected,key,"calendar")
        assert data["calendar"][19]["coverage"] == "Declared coverage"
        partial, = data[key]
        assert partial["covered_days"] == 0 and partial["limited_days"] == 2
        assert partial["evidence"] == "Evidence coverage insufficient"
        assert not report(client,dict(selected,evidence_filter="unmatched"),key)[key]
        visible = dict(selected,evidence_filter="missing")
        result = ok(client.post(GPS+"report",json=dict(filters=visible,tables={key:1})))
        point, = result["tables"][key]["points"]
        assert point["status"] == partial["evidence"]
        assert point["coverage"] == partial["coverage"]
        for fmt in ("xlsx","pdf"):
            response = client.post(BASE+"section-export",json=dict(sections=[key],filters=visible,format=fmt))
            assert response.is_success
            if fmt == "xlsx":
                header, row = load_workbook(BytesIO(response.content)).worksheets[1].values
                assert row[header.index("Limited days")] == 2
                assert row[header.index("Evidence")] == partial["evidence"]
            else:
                content = " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages).split())
                assert "Vehicle filter" in content
        # A real qualifying visit remains positive evidence even when coverage is partial.
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":30}}))
        observed, = report(client,dict(scope,vehicle="004"),key)[key]
        assert observed["evidence"] == "Qualifying evidence" and observed["covered_days"] == 27
        assert observed["limited_days"] == 3
        # An observed trip on 005 still limits coverage after the loan ended.
        after = dict(scope, vehicle="004", start="2026-11-21", end="2026-11-22")
        weekend, = report(client,after,key)[key]
        assert (weekend["covered_days"], weekend["limited_days"]) == (1, 1)


def test_mixed_schedule_evidence(api_environment):
    seed_schedule_coverage(api_environment)
    key = "gps.schedule_comparison"
    filters = dict(start="2026-11-01", end="2026-11-30", schedule="1", service="PMT")
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update pmt_schedule_runs set schedule_mode='Imported existing PMT schedule' where id=1;
            update schedule_items set schedule_date='2026-11-19' where store_id=1;
            update schedule_items set schedule_source='Imported · Month only',
                original_schedule_date='2026-10-01' where store_id=2;
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":30}}))
        result = ok(client.post(GPS+"report",json={"filters":filters,"tables":{key:1,"gps.visit_details":1}}))
        by_store = {r["store_number"]:r for r in result["tables"][key]["rows"]}
        dated, monthly = by_store["101"], by_store["102"]
        assert dated["start"] == dated["end"] == "2026-11-19"
        assert dated["coverage"] == "1 of 1 day" and dated["evidence"] == "No qualifying evidence"
        assert result["tables"]["gps.visit_details"]["rows"][0]["schedule"] == "Another date"
        assert (monthly["start"],monthly["end"],monthly["original_date"]) == ("2026-11-01","2026-11-30","2026-10")
        assert monthly["coverage"] == "0 of 30 days"
        alone = report(client,dict(filters,start="2026-11-20",employee_id="1"),key)
        assert not alone[key]
        params = dict(sections=[key],filters=dict(filters,revision=result["revision"]),format="xlsx")
        file = client.post(BASE+"section-export",json=params)
        assert file.is_success, file.text[:200]
        header, *rows = load_workbook(BytesIO(file.content)).worksheets[1].values
        assert {str(r[header.index("Store number")]):r[header.index("Coverage")] for r in rows} == {
            "101":"1 of 1 day","102":"0 of 30 days"}
        from pypdf import PdfReader
        pdf = client.post(BASE+"section-export",json=dict(params,format="pdf"))
        assert pdf.is_success, pdf.text[:200]
        content = " ".join(" ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages).split())
        assert "1 of 1 day" in content and "0 of 30 days" in content
        assert "Dated visits use the scheduled day" in content
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set schedule_date='2026-11-20' where store_id=1")
        assert client.post(BASE+"section-export",json=params).status_code == 409
        matched, = report(client,dict(filters,evidence_filter="matched"),key)[key]
        assert matched["store_number"] == "101" and matched["completion"] == "Scheduled"
        with api_environment.begin() as conn:
            conn.exec_driver_sql("""
                update fp_member.schedule_items set schedule_date='2026-11-19' where store_id=1;
                update fp_member.pmt_schedule_runs set schedule_mode='Monthly store list only' where id=1;
            """)
        matched, = report(client,dict(filters,evidence_filter="matched"),key)[key]
        assert matched["store_number"] == "101" and matched["coverage"] == "30 of 30 days"


def test_schedule_coverage_browser(api_environment, monkeypatch):
    seed_schedule_coverage(api_environment)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.pmt_schedule_runs set schedule_mode='Imported existing PMT schedule' where id=1;
            update fp_member.schedule_items set schedule_source='Imported · Month only' where store_id=2;
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        second_vehicle(client)
        second_vehicle_report(client)
    monkeypatch.setenv("FIELD_PLANNER_GPS_SCHEDULE_FIXTURE","1")
    run_browser_workflow(monkeypatch,"gps.cjs")


def test_selected_schedule_and_audience(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        day = "2027-01-19"
        payload = (
            HEAD
            + TRIP.replace("11/20/2026", "01/19/2027").replace("Base", "Private residence")
            + TRIP.replace("11/20/2026", "01/20/2027").replace("Shop,101", "Private residence,")
        ).encode()
        upload(client, "two.csv", payload)
        ok(
            client.post(
                GPS + "mapping",
                json={"kind": "location", "value": "Private residence", "category": "home", "employee_id": "1"},
            )
        )
        ok(client.post(GPS + "personal", json={"rules": {"qualifying": 30}}))
        filters = dict(start=day, end="2027-01-20", employee_id="1", schedule="1", preference="personal")
        rows = report(
            client,
            filters,
            "gps.overview",
            "gps.schedule_comparison",
            "gps.visit_details",
            "timeline",
            "gps.other_stops",
        )
        assert rows["gps.overview"][0]["schedule_percent"] == 100
        for mode, count in (("matched",1),("missing",0),("unmatched",0)):
            matches = report(client,dict(filters,evidence_filter=mode),"gps.schedule_comparison")
            assert len(matches["gps.schedule_comparison"]) == count
        assert rows["gps.schedule_comparison"][0]["completion"] == "Scheduled"
        for number, count in (("101",1),("999",0)):
            response = ok(client.post(GPS+"report",json={"filters":dict(filters,store=number),
                          "tables":{"gps.schedule_comparison":1}}))
            schedule = response["tables"]["gps.schedule_comparison"]
            assert schedule["total"] == len(schedule["points"]) == count
        assert rows["gps.visit_details"][0]["assignment"] == "Own"
        assert rows["gps.other_stops"] == []
        assert "Private residence" not in str(rows)
        assert rows["timeline"][-1]["lat"] is None
        params = dict(sections=["gps.daily_activity"], filters=dict(filters, end=day), format="pdf")
        from pypdf import PdfReader

        def pdf_text(params):
            response = client.post(BASE + "section-export", json=params)
            assert response.is_success, response.text[:300]
            pdf = PdfReader(BytesIO(response.content))
            assert all(p.extract_text().strip() for p in pdf.pages)
            return " ".join(p.extract_text() for p in pdf.pages)

        internal = pdf_text(params)
        assert "Recorded stop order" in internal and "Private residence" not in internal
        employee = pdf_text(dict(params, audience="employee"))
        assert "Recorded stop order" not in employee and "Private residence" not in employee
        assert "40.10" not in employee and "-82.40" not in employee
        result = client.post(
            BASE + "section-export",
            json=dict(
                params,
                format="xlsx",
                sections=["gps.visit_details"],
                filters=dict(filters, session_id=rows["gps.visit_details"][0]["session_id"]),
            ),
        )
        book = load_workbook(BytesIO(result.content))
        assert len(list(book.worksheets[1].values)) == 2
        supporting = list(book["Activity timeline"].values)
        assert [row[supporting[0].index("Kind")] for row in supporting[1:]] == ["travel", "stop"]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.schedule_items set status='Completed'")
        assert (
            report(client, filters, "gps.schedule_comparison")["gps.schedule_comparison"][0]["completion"]
            == "Completed"
        )


def test_real_period_exports(api_environment):
    import csv
    import os

    source = os.getenv("FIELD_PLANNER_GPS_SOURCE")
    if not source:
        pytest.skip("Requires owner-supplied Daily Report")
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        rows = list(csv.DictReader(Path(source).read_text(encoding="utf-8-sig").splitlines()))
        upload(client, "Daily.csv", Path(source).read_bytes())
        options = ok(client.get(GPS + "options"))
        profile = next(iter(options["profiles"].values()))
        assert not profile["windows"] and len(profile["dates"]) == 19
        for start, end, source_rows in [
            ("2026-11-12", "2026-11-12", [r for r in rows if r["Date"] == "11/12/2026"]),
            ("2026-11-01", "2026-11-30", rows),
        ]:
            filters = dict(start=start, end=end)
            data = report(client, filters, "gps.overview", "gps.daily_activity", "gps.history", "timeline")
            expected = sum(float(r["Distance"]) for r in source_rows)
            assert data["gps.overview"][0]["miles"] == pytest.approx(expected)
            assert data["gps.history"][0]["miles"] == pytest.approx(expected)
            response = client.post(
                BASE + "section-export",
                json=dict(sections=["gps.daily_activity", "gps.overview"], filters=filters, format="xlsx"),
            )
            assert response.is_success
            book = load_workbook(BytesIO(response.content), read_only=True)
            events = list(book["Activity timeline"].values)
            assert len(events) == 1 + len(source_rows) * 2
            assert sum(
                r[events[0].index("Miles")] for r in events[1:] if r[events[0].index("Kind")] == "travel"
            ) == pytest.approx(expected)
            assert sum(r[events[0].index("Minutes")] == "Unavailable" for r in events[1:]) == sum(
                r["Time There"].strip() == "--" for r in source_rows
            )
            book.close()


def test_scoped_comparisons_and_variants(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        seed(client)
        params = dict(FILTERS, compare_areas=True)
        areas = report(client, params, "areas")["areas"]
        assert {a["workspace"] for a in areas} == {2, 3}
        assert areas[1]["miles"] == 20
        params = dict(start="2026-12-01", end="2026-12-31", compare_start="2026-11-01", compare_end="2026-11-30")
        data = report(client, params, "periods", "weekly", "gps.history")
        assert [d["miles"] for d in data["periods"]] == [10, 10]
        assert [d["outside_days"] for d in data["periods"]] == [30, 26]
        assert data["weekly"][0]["coverage"] == "Outside coverage"
        assert data["weekly"][0]["visits"] is None
        assert data["weekly"][2]["coverage"] == "Partial or uncertain"
        assert data["weekly"][2]["visits"] == 1
        response = client.post(
            BASE + "section-export",
            json=dict(format="xlsx", sections=["gps.history"], filters=dict(params, variant="weekly")),
        )
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        assert book.sheetnames == ["Summary", "Weekly comparison"]
        assert len(list(book["Weekly comparison"].values)) == len(data["weekly"]) + 1
        login(client, "member")
        assert (
            client.post(
                GPS + "report", json={"filters": dict(FILTERS, compare_areas=True), "tables": {"areas": 1}}
            ).status_code
            == 403
        )
        assert (
            client.post(
                GPS + "report",
                json={"filters": dict(FILTERS, start="2026-11-23", end="2026-11-23"), "tables": {"timeline": 1}},
            ).status_code
            == 400
        )


def test_monthly_change_measurement_gaps():
    from src.gps_reports import monthly_changes

    def month(number, **values):
        return dict({"start": f"2026-{number:02}-01", "end": f"2026-{number:02}-30" if number in (4,6) else f"2026-{number:02}-31",
                     "coverage":"Declared coverage", "travel_percent":20, "miles":10, "incomplete_miles":0}, **values)

    rows = [month(3), month(4, incomplete_store=1), month(5), month(6, incomplete_miles=1),
            month(7, coverage="Outside coverage"), month(8), month(10)]
    monthly_changes(rows)
    assert [(r["driving_change_pp"], r["miles_change"]) for r in rows] == [
        (None,None), (None,0), (None,0), (0,None), (None,None), (None,None), (None,None)]
    assert rows[1]["comparison_note"] == "Insufficient measurements for driving share"
    assert rows[3]["comparison_note"] == "Insufficient measurements for mileage"
    assert rows[4]["comparison_note"] == "Coverage gap"
    mixed = [month(3), month(4, partly_included_days=1), month(5)]
    monthly_changes(mixed)
    assert [r["driving_change_pp"] for r in mixed] == [None, None, None]
    assert mixed[1]["miles_change"] == 0


def test_monthly_gps_changes(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        december = TRIP.replace("11/20/2026", "12/20/2026").replace(
            "9:00 AM,3600,3600,1h,900,10,", "10:00 AM,3600,7200,2h,900,17,")
        upload(client, "months.csv", (HEAD + TRIP + december).encode(),
               **{"from":"2026-11-01","to":"2026-12-31","coverage":"complete","vehicles":"004"})
        ok(client.post(GPS+"mapping",json={"kind":"vehicle","value":"004","employee_id":1,"from":"2026-11-01"}))
        scope = dict(FILTERS,employee_id="1")
        key = "gps.history"
        nov, dec = report(client, scope, key)[key]
        assert nov["travel_percent"] == 50 and nov["driving_change_pp"] is None
        assert dec["driving_change_pp"] == -16.67 and dec["miles_change"] == 7
        assert dec["comparison_note"] == "Compared with prior month"
        partial = report(client, dict(scope,start="2026-11-10"), key)[key]
        assert partial[0]["comparison_note"] == "Partial month"
        assert partial[1]["driving_change_pp"] is None and partial[1]["miles_change"] is None
        only = report(client, dict(scope,end="2026-11-30"), key, "gps.overview")
        assert "comparison_note" not in only["gps.overview"][0]
        reverse = dict(scope,sort="start",focus=key,descending=True)
        assert report(client,reverse,key)[key][0] == dec
        file = client.post(BASE+"section-export",json=dict(format="xlsx",sections=[key],filters=reverse))
        assert file.is_success, file.text[:300]
        header, latest, baseline = load_workbook(BytesIO(file.content)).worksheets[1].values
        assert latest[header.index("Driving change pp")] == -16.67
        assert latest[header.index("Miles change")] == 7
        assert baseline[header.index("Driving change pp")] == "Unavailable"
        from pypdf import PdfReader
        pdf = client.post(BASE+"section-export",json=dict(format="pdf",sections=[key],filters=scope))
        assert pdf.is_success, pdf.text[:300]
        content = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
        assert "-16.67" in content and "percentage points" in content


def test_annual_source_and_three_month_overlap(api_environment):
    """One annual source, one overlapping file and another year use a shared calendar."""
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        january = TRIP.replace("11/20/2026", "01/20/2026")
        december = TRIP.replace("11/20/2026", "12/20/2026")
        following = TRIP.replace("11/20/2026", "01/20/2027")
        upload(client, "annual.csv", (HEAD + january + TRIP + december).encode(),
               **{"from": "2026-01-01", "to": "2026-12-31", "coverage": "partial", "vehicles": "004"})
        overlap = upload(client, "across.csv", (HEAD + TRIP + december + following).encode())
        assert overlap["counts"]["linked"] == 4 and overlap["counts"]["added"] == 2
        full = report(client, dict(start="2026-01-01", end="2026-12-31"), "gps.history", "gps.overview")
        assert len(full["gps.history"]) == 12
        assert full["gps.overview"][0]["miles"] == 30
        assert full["gps.overview"][0]["uncertain_days"] == 365
        assert full["gps.history"][1]["visits"] is None
        dates = dict(start="2026-11-01", end="2027-01-31")
        data = report(client, dates, "gps.history", "gps.overview")
        assert [r["miles"] for r in data["gps.history"]] == [10, 10, 10]
        assert all(r["miles_change"] is None and r["driving_change_pp"] is None for r in data["gps.history"])
        assert data["gps.overview"][0]["visits"] == 3
        response = client.post(BASE + "section-export", json=dict(
            sections=["gps.history"], filters=dates, format="xlsx"))
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        month = list(book.worksheets[1].values)
        assert [r[month[0].index("Miles")] for r in month[1:]] == [10, 10, 10]


def test_multiple_vehicle_coverage(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        first, second = "2026-11-19", "2026-11-20"
        scope = dict(employee_id=1, start=first, end=second)
        for truck in ("004", "005"):
            ok(client.post(GPS+"mapping", json=dict(kind="vehicle", value=truck, employee_id=1, **{"from":first})))
        upload(client, "First.csv", (HEAD+TRIP).encode(),
               **{"from":first, "to":second, "vehicles":"004", "coverage":"complete"})

        def check(**filters):
            selection = dict(scope, **filters)
            rows = report(client, selection, "calendar", "gps.coverage", "gps.daily_activity",
                          "by_subject", "gps.review_flags", "gps.overview")
            assert ok(client.post(GPS+"calendar", json=dict(filters=selection))) == rows["calendar"]
            return rows

        partial = check()
        assert [r["coverage"] for r in partial["calendar"]] == ["Partial or uncertain"] * 2
        assert partial["gps.daily_activity"][0]["visits"] is None
        assert not any(r["rule"] == "no_activity" for r in partial["gps.review_flags"])
        assert len(check(end=first)["gps.coverage"]) == 2
        # A second declaration covers both dates, with its only trip outside the selection.
        second_vehicle_report(client)
        complete = check()
        assert [r["coverage"] for r in complete["calendar"]] == ["Declared coverage"] * 2
        assert complete["gps.overview"][0]["covered_days"] == 2
        assert complete["gps.daily_activity"][0]["visits"] == 0
        assert len(complete["by_subject"]) == 2
        assert complete["by_subject"][0]["vehicle"] == "004 · 005"
        assert [r["date"] for r in complete["gps.review_flags"] if r["rule"] == "no_activity"] == [first]
        assert len(check(end=first)["gps.coverage"]) == 3
        filtered = check(vehicle="005")
        assert not any(r["rule"] == "no_activity" for r in filtered["gps.review_flags"])
        assert filtered["gps.daily_activity"][1]["state"] == "No activity recorded for selected vehicle"
        assert len(filtered["gps.coverage"]) == 2
        output = client.post(BASE+"section-export", json=dict(sections=["gps.coverage"], filters=scope, format="xlsx"))
        assert output.is_success
        header, summary, *sources = load_workbook(BytesIO(output.content)).worksheets[1].values
        assert summary[header.index("Covered days")] == 2
        assert {r[header.index("Scope")] for r in sources} == {"Import #1", "Import #2"}
        ok(client.post(GPS+"mapping", json=dict(kind="driver", value="Field Technician", employee_id=2)))
        conflict = check()
        assert [r["coverage"] for r in conflict["calendar"]] == ["Declared coverage", "Partial or uncertain"]
        assert [r["date"] for r in conflict["gps.review_flags"] if r["rule"] == "no_activity"] == [first]


def test_scoped_calendar_and_vehicle_attribution(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        seed(client)
        day = dict(start="2026-11-20", end="2026-11-20")

        def preview(**filters):
            return ok(client.post(GPS + "calendar", json={"filters": {**day, **filters}}))

        assert preview(employee_id=1)[0]["activity"] is True
        # Both uploads support the same trip, but only one declared the preceding zero-trip day.
        evidence = report(client,dict(day,employee_id=1),"gps.coverage","timeline")
        assert [r["scope"] for r in evidence["gps.coverage"][1:]] == ["Import #2","Import #1"]
        assert len(evidence["timeline"]) == 2
        zero = report(client,dict(start="2026-11-19",end="2026-11-19",employee_id=1),"gps.coverage")
        assert [r["scope"] for r in zero["gps.coverage"][1:]] == ["Import #1"]
        assert preview(employee_id=2)[0] == dict(
            date=day["start"], activity=False, coverage="Partial or uncertain"
        )
        assert preview(start="2026-11-01", end="2026-11-02")[0]["coverage"] == "Outside coverage"
        assert client.post(GPS + "calendar", json={"filters": FILTERS}).status_code == 400
        assert client.post(GPS.replace("/3/", "/4/") + "calendar", json={"filters": day}).status_code == 403
        # A confirmed driver overrides the scheduled truck owner. Do not accuse
        # the assigned person of missing GPS when their vehicle was in use.
        ok(client.post(GPS + "mapping", json=dict(kind="driver", value="Field Technician", employee_id=2)))
        selection = dict(day, employee_id=1)
        data = report(client, selection, "calendar", "gps.daily_activity", "gps.review_flags")
        assert preview(employee_id=1) == data["calendar"]
        assert preview(employee_id=2)[0]["activity"] is True
        assert "without confirmed attribution" in data["gps.daily_activity"][0]["state"]
        assert data["gps.daily_activity"][0]["visits"] is None
        assert not any(r["rule"] == "no_activity" for r in data["gps.review_flags"])
        assert preview(employee_id=1, start="2026-11-19")[0]["coverage"] == "Declared coverage"


def test_empty_daily_report_requires_explicit_confirmation(api_environment):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        day = "2026-11-19"
        ok(client.post(GPS + "mapping", json={"kind": "vehicle", "value": "004", "employee_id": 1, "from": day}))
        profile = {"distance": "mi", "coverage": "complete", "vehicles": "004", "timezone": "America/New_York",
                   "from": day, "to": day, "dates": "MDY"}

        def submit(**options):
            return ok(client.post(GPS + "upload?name=NoTrips.csv", content=HEAD.encode(), headers={
                "Content-Type": "application/octet-stream", "X-GPS-Profile": json.dumps(dict(profile=profile, **options))
            }))

        assert not submit()["token"]
        preview = submit(confirm_empty=True)
        assert submit(confirm_empty=True, confirm=preview["token"])["id"]
        matches = ok(client.get(BASE+"search",params={"q":"004"}))["rows"]
        truck, = [r for r in matches if r["kind"] == "Vehicle"]
        assert truck["title"] == "004" and truck["exact"]
        filters = dict(employee_id=1, start=day, end=day)
        rows = report(client, filters, "calendar", "gps.daily_activity", "gps.review_flags")
        assert rows["calendar"] == [dict(date=day, coverage="Declared coverage", activity=False)]
        assert rows["gps.daily_activity"][0]["visits"] == 0
        assert rows["gps.daily_activity"][0]["miles"] is None
        assert [r["rule"] for r in rows["gps.review_flags"]] == ["no_activity"]
        fleet = report(client, dict(start=day, end=day), "gps.overview", "comparison", "gps.coverage",
                       "gps.missing_dates", "gps.review_flags")
        assert fleet["gps.coverage"][0]["covered_days"] == fleet["gps.overview"][0]["covered_days"] == 1
        summary, zero = report(client,filters,"gps.coverage")["gps.coverage"]
        assert summary["last_import"] == zero["imported_at"] and summary["last_import"]
        assert summary["unknown_intervals"] == 0
        assert fleet["gps.overview"][0]["visits"] == 0
        for table in ("comparison", "gps.missing_dates"):
            by_person = {r["employee_id"]: r for r in fleet[table]}
            assert by_person[1]["visits"] == 0 and by_person[1]["coverage"] == "Declared coverage"
            assert by_person[2]["visits"] is None and by_person[2]["coverage"] == "Partial or uncertain"
        assert [r["employee_id"] for r in fleet["gps.review_flags"]] == [1]
        assert client.post(BASE + "section-export", json=dict(
            filters=filters, sections=["gps.daily_activity", "gps.coverage"], format="pdf"
        )).content.startswith(b"%PDF")

        with api_environment.begin() as conn:
            conn.execute(text("update public.app_metadata set metadata_value=:v where metadata_key='hybrid.modules'"),
                         {"v":'{"GPS Activity & Store Visits":false}'})
        assert not any(r["kind"] == "Vehicle" for r in ok(client.get(BASE+"search",params={"q":"004"}))["rows"])


def test_gps_map_and_timeline_pagination(api_environment, monkeypatch):
    from datetime import datetime, timedelta

    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        header = "Vehicle,Driver Name,Kind,Date,Start,End,Location,Latitude,Longitude\n"
        rows = []
        start = datetime(2026, 11, 20, 6)
        for index in range(60):
            at = start + timedelta(minutes=index * 10)
            end = at + timedelta(minutes=5)
            rows.append(f"004,Field Technician,stop,2026-11-20,{at:%H:%M},{end:%H:%M},Site {index+1},"
                        f"{40 + (index % 6) / 100},{-82 - index / 100}\n")
        upload(client, "route.csv", (header + "".join(rows)).encode(), timezone="America/New_York")
        filters = dict(start="2026-11-20", end="2026-11-20", sort="number", focus="timeline", descending=True)
        screen = ok(client.post(GPS + "report", json={"filters": filters, "tables": {"timeline": 1}}))
        view = screen["tables"]["timeline"]
        assert len(view["rows"]) == 40 and view["rows"][0]["number"] == 60
        assert [p["number"] for p in view["points"]] == list(range(1, 61))
        # Map order stays chronological but jumps follow the sorted table.
        assert [p["page"] for p in view["points"]] == [2]*20 + [1]*40
        assert view["points"][-1]["event_id"] == view["rows"][0]["event_id"]
        response = client.post(BASE + "section-export", json=dict(
            format="xlsx", sections=["gps.daily_activity"],
            filters=dict(filters, variant="timeline", revision=screen["revision"])
        ))
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        sheet = list(book["Activity timeline"].values)
        assert [r[sheet[0].index("Number")] for r in sheet[1:]] == list(range(60, 0, -1))
    monkeypatch.setenv("FIELD_PLANNER_GPS_ROUTE_FIXTURE", "1")
    run_browser_workflow(monkeypatch, "gps.cjs")


def test_store_address_review(api_environment, monkeypatch):
    from src import store_addresses
    migrate(api_environment)
    calls = []
    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.stores set store_name='Speedway'")

    def lookup(points):
        calls.append(points)
        return [[dict(address="123 MAIN ST", city="TEST CITY", zip="43201", historical="Speedway", meters=10)]]

    monkeypatch.setattr(store_addresses, "suggestions", lookup)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        assert ok(client.post(GPS+"addresses", json={}))[0]["status"] == "Pending"
        assert client.post(GPS+"lookup", json={"ids":[[40, -83]]}).status_code == 400
        for _ in range(2):
            ok(client.post(GPS+"lookup", json={"ids":[1]}))
        assert calls == [((40.1, -82.4),)]
        row = ok(client.post(GPS+"addresses", json={}))[0]
        assert row["status"] == "Reliable"
        data = dict(selections={"1":dict(index=0, version=row["version"])})
        assert client.post(GPS+"approve", json=data).status_code == 400
        data["confirm"] = True
        assert ok(client.post(GPS+"approve", json=data)) == {"saved":1}
        assert client.post(GPS+"approve", json=data).status_code == 400
        assert ok(client.post(GPS+"addresses", json={})) == []
        with api_environment.connect() as connection:
            assert connection.exec_driver_sql("select address, city, state, zip, latitude, longitude, assigned_pmt_employee_id from fp_member.stores").one() == ("123 MAIN ST","TEST CITY","OH","43201",40.1,-82.4,1)
        ok(client.post(GPS+"radius",json={"meters":75}))
        assert ok(client.get(GPS+"options"))["radius"] == 75
        login(client, "member")
        for action in ("lookup","addresses","approve","radius","chains"):
            assert client.post(GPS+action,json={}).status_code == 403


def test_ohio_candidate_review_and_public_lookup(monkeypatch):
    from types import SimpleNamespace
    from src import store_addresses as addresses
    from urllib.parse import parse_qs, urlparse
    store = SimpleNamespace(city=None, zip=None, state="OH", store_name=None)
    def provider(request, timeout):
        params = parse_qs(urlparse(request.full_url).query)
        assert json.loads(params['geometry'][0]) == {'points':[[-82.4,40.1]]}
        assert 'where' not in params
        point = dict(geometry=dict(x=-82.4,y=40.10005),
                     attributes=dict(HOUSENUM='123',ST_NAME='MAIN',ST_TYPE='ST',USPS_CITY='COLUMBUS',ZIPCODE='43201'))
        return BytesIO(json.dumps(dict(features=[point,point])).encode())
    monkeypatch.setattr(addresses, "urlopen", provider)
    points = ((40.1,-82.4),)
    addresses.nearby.cache_clear()
    choices = addresses.nearby(points)
    addresses.nearby.cache_clear()
    assert len(choices[0]) == 1
    assert addresses.classify(store,choices[0])[0] == "Review"
    assert addresses.classify(store,choices[0],streets={"123 main street"})[0] == "Reliable"
    assert addresses.classify(store,choices[0],streets={"125 main street"})[0] == "Conflict"
    assert addresses.classify(store,choices[0],True)[0] == "Review"
    assert addresses.classify(store,[])[0] == "No result"
    addresses.crosscheck(points, choices, [dict(Address="123 Main Street", Zip_Code="43201", Latitude=40.1, Longitude=-82.4)])
    assert addresses.classify(store,choices[0])[0] == "Reliable"


def test_retailer_ranking():
    from types import SimpleNamespace
    from src import store_addresses as addresses
    store = SimpleNamespace(city=None, zip=None, state="OH", store_number="45678", store_name=None)
    choices = [dict(address="121 Main St", city="Columbus", zip="43201", meters=8),
               dict(address="123 N Main St", city="Columbus", zip="43201", meters=28)]
    retailer = dict(Store_Name="Speedway 45678", Store_Street_Address="123 North Main Street",
                    Zip_Code="43201", Latitude=40.1, Longitude=-82.4)
    assert addresses.needs_check(choices)
    addresses.retail_check([(40.1002,-82.4)], [choices], [retailer])
    assert not addresses.needs_check(choices)
    ranked = addresses.rank(store, choices, set(), set())
    assert ranked[0]["number_match"] and ranked[0]["meters"] == 28
    assert addresses.classify(store,ranked)[0] == "Reliable"
    assert addresses.classify(store,ranked,True)[0] == "Review"
    assert addresses.classify(store,ranked,streets={"121 main street"})[0] == "Conflict"
    assert choices[0]["meters"] == 8
    store.store_number="45679"
    assert addresses.classify(store,addresses.rank(store,[choices[1]],set(),set()))[0] == "Conflict"
    store.store_number="45678"
    store.store_name="Other business"
    assert addresses.classify(store,addresses.rank(store,[choices[1]],set(),set()))[0] == "Conflict"


def test_recheck_cached_addresses(api_environment, monkeypatch):
    from src import store_addresses
    migrate(api_environment)
    calls = []
    def lookup(points):
        calls.append(points)
        return [[dict(address="15 Park St", city="Columbus", zip="43201", meters=10,
                      checked=len(calls)>2)]]
    monkeypatch.setattr(store_addresses, "suggestions", lookup)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        body = {"ids":[1]}
        ok(client.post(GPS+"lookup", json=body))
        before = ok(client.post(GPS+"addresses", json={}))[0]
        assert before["upgrade"]
        body["upgrade"] = True
        assert client.post(GPS+"lookup", json=body).status_code == 502
        assert ok(client.post(GPS+"addresses", json={}))[0] == before
        assert ok(client.post(GPS+"lookup", json=body))["looked_up"] == 1
        assert ok(client.post(GPS+"lookup", json=body))["looked_up"] == 0
        after = ok(client.post(GPS+"addresses", json={}))[0]
        assert not after["upgrade"] and len(calls) == 3
        data = dict(selections={"1":dict(index=0, version=before["version"])}, confirm=True)
        assert client.post(GPS+"approve", json=data).status_code == 400


def test_chain_matching_and_approval(api_environment, monkeypatch):
    from src import store_addresses as addresses
    migrate(api_environment)
    with api_environment.begin() as connection:
        connection.exec_driver_sql("update fp_member.stores set store_name=null, store_number='45678'")
    retailers = [dict(Store_Name="7-11 Store 45678A", City="Columbus", Store_Street_Address="123 Main St",
                      Zip_Code="43201", Latitude=40.10045, Longitude=-82.4)]
    monkeypatch.setattr(addresses, "public_retailers", lambda: retailers)
    monkeypatch.setattr(addresses, "public_facilities", lambda: [])
    monkeypatch.setattr(addresses, "suggestions", lambda points: [[
        dict(address="121 Main St", city="Columbus", zip="43201", meters=10),
        dict(address="123 Main St", city="Columbus", zip="43201", meters=55)]])
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        def review():
            return ok(client.post(GPS+"addresses",json={"with_mode": True}))
        ok(client.post(GPS+"lookup",json={"ids":[1]}))
        old = review()["rows"][0]
        assert old["status"] == "Review"
        assert client.post(GPS+"chains",json={"enabled":"yes"}).status_code == 400
        ok(client.post(GPS+"chains",json={"enabled":True}))
        data = review()
        assert data["chains"]
        row = data["rows"][0]
        assert row["status"] == "Reliable" and row["name"] == "7-Eleven"
        assert row["choices"][0]["number_match"] and row["choices"][0]["address"] == "123 Main St"
        assert row["choices"][0]["meters"] > row["choices"][1]["meters"]
        save = {"confirm": True, "selections":{"1":{"version":old["version"],"index":0,"name":True}}}
        assert client.post(GPS+"approve",json=save).status_code == 400
        ok(client.post(GPS+"chains",json={"enabled":False}))
        assert not review()["chains"] and review()["rows"][0]["status"]=="Review"
        ok(client.post(GPS+"chains",json={"enabled":True}))
        save["selections"]["1"]["version"]=review()["rows"][0]["version"]
        assert ok(client.post(GPS+"approve",json=save))["saved"]==1
        with api_environment.connect() as c:
            assert c.exec_driver_sql("select store_number,store_name,address,latitude,longitude from fp_member.stores").one()==(
                "45678","7-Eleven","123 Main St",40.1,-82.4)


def test_chain_legacy_numbers_and_competition():
    from src import store_addresses as addresses
    from types import SimpleNamespace
    store = SimpleNamespace(store_number="45678",store_name=None,city=None,state="OH",zip=None)
    ohio = [dict(address="123 Main St",city="Columbus",zip="43201",meters=45)]
    public = [dict(Store_Name="Speedway 5678",Store_Street_Address="123 Main St",
                   City="Columbus", Zip_Code="43201", Latitude=40.10045,Longitude=-82.4)]
    def classify(points):
        choices = addresses.chain_choices(store, ohio, points)
        ranked = addresses.rank(store, choices, set(), set(), True)
        return ranked, addresses.classify(store, ranked)[0]
    listing=addresses.chain_matches({"a":(40.1,-82.4)},public,[])["a"]
    ranked,status=classify(listing)
    assert status=="Reliable" and not ranked[0]["number_match"]
    assert classify([dict(listing[0],retailer="Speedway 45679")])[1]=="Conflict"
    assert classify(listing+[dict(listing[0],address="122 Main St",retailer="7-Eleven 45678")])[1]=="Review"
    assert classify([dict(listing[0],meters=115,retailer_meters=115)])[1]=="Review"
    assert addresses.chain_name("Speedway Lanes") is None
    assert addresses.chain_name("7 Eleven Store")=="7-Eleven"


def seed_drive_minutes(client):
    gap = TRIP.replace("11/20","11/21").replace("9:00 AM,3600,3600,1h",",3600,,")
    upload(client,"minutes.csv",(HEAD+TRIP+gap).encode(),
           **{"from":"2026-11-20","to":"2026-11-21","vehicles":"004","coverage":"complete"})
    ok(client.post(GPS+"mapping",json=dict(kind="vehicle",value="004",employee_id=1,**{"from":"2026-11-01"})))


def seed_coverage_sources(client, engine):
    seed_drive_minutes(client)
    other = TRIP.replace("004,Field Technician","005,Second PMT")
    upload(client,"other.csv",(HEAD+other).encode(),
           **{"from":"2026-11-20","to":"2026-11-21","vehicles":"005","coverage":"complete"})
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.gps_batches set at = case when filename='minutes.csv'
            then timestamptz '2026-11-22 16:20:00+00' else timestamptz '2026-11-23 20:30:00+00' end
        """)


def test_coverage_sources(api_environment):
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_coverage_sources(client,api_environment)
        dates = dict(start="2026-11-18",end="2026-11-22")
        def screen(**filters):
            return ok(client.post(GPS+"report",json=dict(filters={**dates,**filters},tables={"gps.coverage":1})))
        fleet = screen()
        assert fleet["coverage_detail"]["last_import"] == "2026-11-23T15:30:00-05:00"
        for selection in (dict(vehicle="004"),dict(employee_id=1)):
            data = screen(**selection)
            detail = data["coverage_detail"]
            assert detail["last_import"] == "2026-11-22T11:20:00-05:00"
            assert detail["unknown_intervals"] == 1
            assert detail["gaps"] == ["2026-11-18 – 2026-11-19","2026-11-22"]
            assert detail["unknown_dates"] == ["2026-11-21"]
            summary, source = data["tables"]["gps.coverage"]["rows"]
            assert summary["unknown_intervals"] == 1
            assert source["imported_at"] == summary["last_import"] == detail["last_import"]
            assert source["scope"] == "Import #1"
        assert screen(vehicle="005")["coverage_detail"]["unknown_intervals"] == 0
        empty = screen(employee_id=1,vehicle="005")["coverage_detail"]
        assert empty["last_import"] is None
        assert screen(employee_id=1,end="2026-11-20")["coverage_detail"]["unknown_intervals"] == 0
        filters = dict(dates,employee_id=1)
        response = client.post(BASE+"section-export",json=dict(sections=["gps.coverage"],filters=filters,format="xlsx"))
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        header, selected, source = book.worksheets[1].values
        assert selected[header.index("Unknown intervals")] == 1
        assert selected[header.index("Last import")].strftime("%Y-%m-%d %H:%M") == "2026-11-22 11:20"
        assert source[header.index("Scope")] == "Import #1"
        revision = screen(employee_id=1)["revision"]
        with api_environment.begin() as conn:
            conn.exec_driver_sql("update fp_member.gps_batches set at=at+interval '1 hour' where id=1")
        assert client.post(BASE+"section-export",json=dict(sections=["gps.coverage"],
                           filters=dict(filters,revision=revision),format="xlsx")).status_code == 409


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_coverage_sources_browser(api_environment,monkeypatch):
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_coverage_sources(client,api_environment)
    monkeypatch.setenv("FIELD_PLANNER_COVERAGE_SOURCES","1")
    run_browser_workflow(monkeypatch,"gps.cjs")


def test_drive_day_pages(api_environment):
    from datetime import date, timedelta
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        start = date(2026,11,3)
        dates = [start+timedelta(days=n) for n in range(42)]
        gap = TRIP.replace("9:00 AM,3600,3600,1h",",3600,,")
        records = [(TRIP if day == dates[1] else gap).replace("11/20/2026",day.strftime("%m/%d/%Y")) for day in dates]
        upload(client,"omissions.csv",(HEAD+"".join(records)).encode(),
               **{"from":str(start),"to":str(dates[-1]),"vehicles":"004","coverage":"complete"})
        scope = dict(start=str(start),end=str(dates[-1]),vehicle="004",sort="date",focus="omitted_days",descending=True)
        tables = ok(client.post(GPS+"report",json=dict(filters=scope,tables={
            "omitted_days":2,"included_days":1,"gps.overview":1})))["tables"]
        overview, = tables["gps.overview"]["rows"]
        assert tables["omitted_days"]["total"] == overview["omitted_travel_days"] == 41
        assert tables["included_days"]["total"] == overview["travel_percent_days"] == 1
        assert [r["date"] for r in tables["omitted_days"]["rows"]] == [str(start)]
        assert [r["date"] for r in tables["included_days"]["rows"]] == [str(dates[1])]
        output = client.post(BASE+"section-export",json=dict(sections=["gps.travel_store_time"],
                              filters=dict(scope,variant="omitted_days"),format="xlsx"))
        assert output.is_success
        header,*rows = load_workbook(BytesIO(output.content))["Days omitted from driving share"].values
        assert [row[header.index("Date")].date() for row in rows] == [d for d in reversed(dates) if d != dates[1]]


def seed_mixed_driving(client):
    missing = TRIP.replace("9:00 AM,3600,3600,1h", ",3600,,")
    valid = TRIP.replace("004,Field Technician", "005,Second PMT")
    upload(client, "mixed.csv", (HEAD + missing + valid).encode(),
           **{"from":"2026-11-20","to":"2026-11-20","vehicles":"004,005","coverage":"complete"})


def test_mixed_driving(api_environment):
    from datetime import timedelta
    from pypdf import PdfReader

    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_mixed_driving(client)
        scope = dict(start="2026-11-20",end="2026-11-20")
        tables = report(client,scope,"gps.overview","comparison","included_days","omitted_days","timeline")
        summary, = tables["gps.overview"]
        assert (summary["travel_ratio_minutes"],summary["denominator_minutes"],summary["travel_percent"]) == (60,120,50)
        assert summary["partly_included_days"] == 1 and summary["omitted_travel_days"] == 0
        assert tables["omitted_days"] == []
        day, = tables["included_days"]
        assert day["travel_minutes"] == 120 and day["included_travel_minutes"] == 60
        assert day["included_measured_minutes"] == 120 and "Partly included" in day["driving_basis"]
        assert sum(r["travel_ratio_minutes"] or 0 for r in tables["comparison"]) == 60
        omitted = [r for r in tables["timeline"] if r["vehicle"]=="004"]
        assert len(omitted) == 2 and all("missing stop duration" in r["driving_basis"] for r in omitted)
        for fmt in ("xlsx","pdf"):
            response = client.post(BASE+"section-export",json=dict(sections=["gps.travel_store_time"],
                                   filters=dict(scope,variant="included_days"),format=fmt))
            assert response.is_success, response.text[:300]
            if fmt == "xlsx":
                header, row = load_workbook(BytesIO(response.content)).worksheets[1].values
                assert row[header.index("Included travel minutes")] == timedelta(minutes=60)
                assert row[header.index("Included measured minutes")] == timedelta(minutes=120)
                assert "Partly included" in row[header.index("Driving basis")]
            else:
                content = " ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
                assert "Partly included" in " ".join(content.split())


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_mixed_driving_browser(api_environment,monkeypatch):
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_mixed_driving(client)
    monkeypatch.setenv("FIELD_PLANNER_MIXED_DRIVING","1")
    run_browser_workflow(monkeypatch,"gps.cjs")


def test_drive_minutes(api_environment):
    from datetime import timedelta
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_drive_minutes(client)
        ok(client.post(GPS+"shared", json={"rules":{"pmt_travel_high":25}}))
        scope = dict(start="2026-11-20",end="2026-11-21",employee_id="1")
        data = report(client,scope,"gps.overview","gps.daily_activity","timeline")
        summary, = data["gps.overview"]
        assert (summary["travel_ratio_minutes"],summary["denominator_minutes"],summary["omitted_travel_days"]) == (60,120,1)
        omitted = "Day omitted · missing stop duration"
        assert data["gps.daily_activity"][1]["driving_basis"] == omitted
        assert [(r["included_travel_minutes"],r["included_measured_minutes"]) for r in data["timeline"]] == [
            (60,60),(None,60),(None,None),(None,None)]
        split = report(client,dict(scope,start="2026-11-19",end="2026-11-22"),"included_days","omitted_days")
        included, = split["included_days"]
        excluded, = split["omitted_days"]
        assert (included["date"],included["travel_minutes"],included["measured_minutes"]) == ("2026-11-20",60,120)
        assert excluded["date"] == "2026-11-21" and excluded["driving_basis"] == omitted
        assert excluded["travel_percent"] is None and excluded["travel_minutes"] == 60
        assert included["driving_target"] == "Above" and included["upper_percent"] == 25
        assert excluded["driving_target"] == summary["driving_target"] == "Insufficient coverage"
        for rows in (data["gps.daily_activity"], [included, excluded]):
            assert [(r["included_travel_minutes"], r["included_measured_minutes"], r["driving_target"])
                    for r in rows] == [(60, 120, "Above"), (None, None, "Insufficient coverage")]
        for other in (dict(service="BET"), dict(employee_id="")):
            daily = report(client, {**scope, **other}, "gps.travel_store_time")["gps.travel_store_time"]
            assert all(r["driving_target"] == "No target" and r["upper_percent"] is None for r in daily)
        output = client.post(BASE+"section-export", json=dict(sections=["gps.travel_store_time"], filters=scope, format="xlsx"))
        assert output.is_success
        header, valid, gap = load_workbook(BytesIO(output.content)).worksheets[1].values
        assert valid[header.index("Included travel minutes")] == timedelta(minutes=60)
        assert valid[header.index("Included measured minutes")] == timedelta(minutes=120)
        assert valid[header.index("Driving target")] == "Above"
        assert gap[header.index("Driving target")] == "Insufficient coverage"
        assert gap[header.index("Included travel minutes")] == "Unavailable"
        for fmt in ("xlsx","pdf"):
            response = client.post(BASE+"section-export",json=dict(sections=["gps.travel_store_time"],
                                   filters=dict(scope,variant="omitted_days"),format=fmt))
            assert response.is_success
            if fmt == "xlsx":
                header, only = load_workbook(BytesIO(response.content))["Days omitted from driving share"].values
                assert only[header.index("Driving basis")] == omitted
                assert only[header.index("Date")].strftime("%Y-%m-%d") == "2026-11-21"
            else:
                from pypdf import PdfReader
                content = " ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
                assert "missing stop duration" in " ".join(content.split())
                assert "Insufficient coverage" in " ".join(content.split())
        filters = dict(scope,timeline_kind="travel",variant="timeline")
        for fmt in ("xlsx","pdf"):
            response = client.post(BASE+"section-export",json=dict(sections=["gps.daily_activity"],filters=filters,format=fmt))
            assert response.is_success
            if fmt == "xlsx":
                header, trip, gap = load_workbook(BytesIO(response.content))["Activity timeline"].values
                assert trip[header.index("Included travel minutes")] == timedelta(minutes=60)
                assert trip[header.index("Included measured minutes")] == timedelta(minutes=60)
                assert gap[header.index("Driving basis")] == omitted
                assert gap[header.index("Included travel minutes")] == "Unavailable"
            else:
                from pypdf import PdfReader
                content = " ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
                assert "missing stop duration" in " ".join(content.split())


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright")
def test_drive_minutes_browser(api_environment,monkeypatch):
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed_drive_minutes(client)
        ok(client.post(GPS+"shared", json={"rules":{"pmt_travel_high":25}}))
    monkeypatch.setenv("FIELD_PLANNER_DRIVE_MINUTES","1")
    run_browser_workflow(monkeypatch,"gps.cjs")


def test_pmt_driving_target(api_environment):
    migrate(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        seed(client)
        ok(client.post(GPS+"personal",json={"rules":{"pmt_travel_low":20,"pmt_travel_high":25}}))
        filters = dict(start="2026-11-20",end="2026-11-20",employee_id="1",preference="personal")
        def overview(**scope):
            return report(client,{**filters,**scope},"gps.overview")["gps.overview"][0]
        row = overview()
        assert row["driving_target"] == "Above"
        assert row["travel_ratio_minutes"] == 60 and row["denominator_minutes"] == 120
        assert overview(service="BET")["driving_target"] == "No target"
        assert overview(employee_id="")["driving_target"] == "No target"
        assert overview(end="2026-12-18")["driving_target"] == "Insufficient coverage"
        for fmt in ("xlsx","pdf"):
            response = client.post(BASE+"section-export",json=dict(sections=["gps.overview"],filters=filters,format=fmt))
            assert response.is_success
            if fmt == "xlsx":
                book = load_workbook(BytesIO(response.content))
                assert any("Above" in row for sheet in book for row in sheet.values)
            else:
                from pypdf import PdfReader
                assert "Above" in " ".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)
