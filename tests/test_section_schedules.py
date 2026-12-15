"""Run the schedule export catalog against the existing disposable workspace."""

from io import BytesIO
import os

from openpyxl import load_workbook
import pytest
from starlette.testclient import TestClient
from test_react_api_postgres import (
    api_environment,
    private_postgres,
    react_test_url,
    seed_calibration_route,
    seed_combined_schedule,
    seed_past_stops,
    run_browser_workflow,
)
from src.react_api import create_app
from src.section_schedules import CATALOG

ORIGIN = "https://field-planner.example.test"
BASE = "/api/workspaces/3/"
PERIOD = {"start": "2027-01-01", "end": "2027-01-31"}


@pytest.fixture
def logged(api_environment):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/login", json={"identifier": "manager", "password": "test-password"}).is_success
        yield client


def download(client, group, filters, names=None, fmt="xlsx", expected=200):
    names = names or list(CATALOG[group]["titles"])
    response = client.post(
        BASE + "section-export",
        json={"sections": [group + "." + name for name in names], "format": fmt, "filters": filters},
    )
    assert response.status_code == expected, response.text[:300]
    if expected != 200:
        return
    if fmt == "pdf":
        assert response.content.startswith(b"%PDF")
        return
    book = load_workbook(BytesIO(response.content))
    assert len(book.worksheets) == len(names) + 1
    return {name: list(ws.values) for name, ws in zip(names, book.worksheets[1:])}


def test_agenda_scope_and_complete_register(logged, api_environment):
    seed_combined_schedule(api_environment)
    seed_past_stops(api_environment)
    p = dict(PERIOD, group="bet", team="1", problems=True, search="101", exceptions={"search": "Revisit"})
    rows = download(logged, "agenda", p)
    assert rows["owners"][1][-1] == 0
    assert rows["dates"][1][1:4] == (1, 0, 1)
    assert "Revisit" in rows["exceptions"][1]
    assert len(rows["past"]) == 4
    download(logged, "agenda", p, fmt="pdf")
    rows = download(
        logged, "agenda", dict(PERIOD, group="all", active=True, order="store", descending=True), ["list"]
    )
    assert [r[rows["list"][0].index("Store Number")] for r in rows["list"][1:]] == ["202", "101"]
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO fp_member.schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                work_type,status,rain_delay,completion_notes,created_at,updated_at)
            SELECT 1, '2027-01-12',i,1,2,'Calibration','Not Completed',false,'Review '||i,now(),now()
            FROM generate_series(1,1002) i;
        """)
    rows = download(
        logged, "agenda", dict(PERIOD, group="calibration", exceptions={"search": "Review "}), ["exceptions"]
    )
    assert len(rows["exceptions"]) == 1003
    assert "Review 1" in rows["exceptions"][-1]


def test_saved_and_managed(logged, api_environment):
    seed_combined_schedule(api_environment)
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.schedules SET status='Published',schedule_type='Calibration Scheduler' where id=1;
        """)
    assert "101" in download(logged, "published", dict(PERIOD, run=1, employee=1))["stops"][1]
    rows = download(logged, "pmthistory", dict(run=1, search="January"), ["runs", "route"])
    assert len(rows["runs"]) == 2 and "101" in rows["route"][1]
    assert len(download(logged, "pmthistory", dict(run=1, search="Missing"), ["register"])["register"]) <= 2
    assert "101" in download(logged, "pmthistory", dict(run=1, search="101"), ["register"])["register"][1]
    assert "101" in download(logged, "backlog", dict(technician=1, scope="assigned", q="101"))["details"][1]
    download(logged, "reconcile", dict(run=1, date="2027-01-01", all_dates=True))
    assert "101" in download(logged, "calsaved", dict(run=1, search="route"))["schedule"][1]
    assert "101" in download(logged, "betsaved", dict(run=1, team="1"))["schedule"][1]
    download(logged, "betsaved", dict(run=1, team="2"), expected=400)
    download(logged, "managedschedule", dict(PERIOD, work_type="Calibration"))
    download(logged, "managedruns", dict(q="January"))
    download(logged, "managedpmt", {})
    assert logged.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
    download(logged, "managedruns", {}, expected=403)


@pytest.mark.parametrize(
    "group,endpoint,recipe",
    [
        (
            "pmtdraft",
            "pmt",
            dict(
                start="2027-01",
                end="2027-02",
                default_target=2,
                mode="Monthly schedule with dates",
                direction="North to South",
                technicians=[{"id": 1}],
            ),
        ),
        (
            "betdraft",
            "bet",
            dict(
                start="2027-01-11",
                end="2027-01-15",
                capacity=1,
                weekdays=["Monday", "Tuesday"],
                team=1,
                direction="start north",
            ),
        ),
        (
            "caldraft",
            "calibration",
            dict(
                start="2027-01-11",
                end="2027-01-15",
                capacity=2,
                weekdays=["Monday", "Tuesday"],
                employee=2,
                direction="closest to start",
                basis="Assigned Base City",
            ),
        ),
    ],
)
def test_draft_versions(logged, api_environment, group, endpoint, recipe):
    if endpoint == "calibration":
        seed_calibration_route(api_environment)
    response = logged.post(BASE + endpoint + "-planning/draft", json=recipe)
    assert response.is_success, response.text[:300]
    draft = response.json()
    p = {"recipe": recipe, "version": draft.get("draft_version") or draft["signature"]}
    rows = download(logged, group, p)
    name = "draft" if endpoint == "pmt" else "rows"
    assert len(rows[name]) == len(draft[name]) + 1
    if endpoint == "pmt":
        monthly = dict(recipe, mode="Monthly store list only")
        fresh = logged.post(BASE + "pmt-planning/draft", json=monthly).json()
        result = download(logged, group, dict(recipe=monthly, version=fresh["draft_version"]), [name])
        header, *stops = result[name]
        assert stops
        assert all(stop[header.index("schedule_date")] == stop[header.index("month_start")] == "2027-01"
                   for stop in stops)
    assert "home_latitude" not in str(rows)
    download(logged, group, dict(p, version="stale"), [name], expected=400)


def test_pmt_nested(logged, api_environment):
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            UPDATE fp_member.pmt_schedule_runs
            SET notes=E'Published\\nMonthly PMT targets: {"1": 7, "2": 12}' WHERE id=1
        """)
        connection.exec_driver_sql("update fp_member.schedule_items set schedule_source='Imported · Month only' where id=1")
    plan = logged.get(BASE + "pmt-manage/1").json()
    p = dict(run=1, version=plan["version"])
    rows = download(logged, "pmtplan", p)
    assert "101" in rows["records"][1] and "2027-01" in rows["records"][1]
    target = rows["health"][0].index("published_target")
    assert {row[target] for row in rows["health"][1:]} == {7, 12}
    download(logged, "pmtplan", dict(p, version="stale"), ["records"], expected=400)
    rows = download(
        logged, "pmtoverview", dict(run=1, employee="1", month="", status="Active", detail="visible", search="101")
    )
    assert "101" in rows["visible"][1] and "2027-01" in rows["visible"][1]
    download(logged, "pmtcheck", dict(run=1, employee="1", month=""))
    review = logged.post(BASE + "pmt-planning/rotation", json={"run": 1}).json()
    rotation = dict(run=1, version=review["signature"])
    download(logged, "rotation", rotation)
    download(logged, "rotation", dict(rotation, version="stale"), expected=400)


@pytest.mark.skipif(
    not os.getenv("FIELD_PLANNER_BROWSER_DIST"), reason="Requires built React and Playwright Chromium"
)
def test_schedule_sections_browser(api_environment, monkeypatch, tmp_path):
    reader = pytest.importorskip("pypdf").PdfReader
    seed_combined_schedule(api_environment)
    monkeypatch.setenv("FIELD_PLANNER_VIEW_FIXTURE", str(tmp_path))
    run_browser_workflow(monkeypatch, "schedule_sections.cjs")
    for filename in ("all.pdf", "bet.pdf"):
        content = " ".join(page.extract_text() for page in reader(tmp_path / filename).pages)
        assert "101" in content
    for filename in ("owner.xlsx", "selection.xlsx"):
        book = load_workbook(tmp_path / filename)
        assert len(book.worksheets) == 2
        assert len(list(book.worksheets[1].values)) == 2
        if filename == "selection.xlsx":
            assert "schedule_date" in next(book.worksheets[1].values)
