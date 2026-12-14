"""Exercise GPS through the real role, transaction, report and download paths."""

import json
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


def test_gps_browser(api_environment, monkeypatch):
    migrate(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        seed(client)
    run_browser_workflow(monkeypatch, "gps.cjs")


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
        assert rows["gps.schedule_comparison"][0]["completion"] == "Scheduled"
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
        assert data["gps.overview"][0]["visits"] == 3
        response = client.post(BASE + "section-export", json=dict(
            sections=["gps.history"], filters=dates, format="xlsx"))
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        month = list(book.worksheets[1].values)
        assert [r[month[0].index("Miles")] for r in month[1:]] == [10, 10, 10]
