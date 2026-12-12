"""Functional checks for cancelled PM imports, territory routing, and canonical apply."""
import ast
import csv
import io
import os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import folium
import pandas as pd
import pytest
from openpyxl import Workbook
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import sessionmaker

from src.maps import stable_color
from src.models import Base, Employee, PMTCarryoverImport, PMTCarryoverStore, PMTScheduleBacklog, PMTScheduleRun, Schedule, ScheduleItem, Store
from src.pmt_carryover import (
    EXCLUDED, OPEN, RESOLVED, SCHEDULED, backlog_totals, carryover_records, import_review,
    load_backlog, parse_cancelled_import, review_carryover, save_cancelled_import, validate_route_store_set,
)
from src.pmt_carryover_map import HALO, carryover_map
from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows

TODAY = date.today()
START = (TODAY.replace(day=1) + timedelta(days=32)).replace(day=1)
SOURCE_END = TODAY.replace(day=1) - timedelta(days=1)
SOURCE_START = SOURCE_END.replace(day=1)
HEADER = ("Number", "Site Number", "Store Details", "Location", "State", "Work type", "PM Technician", "Category")


def cancelled(wo, store, details="", location="", state="Cancelled", work_type="Planned Maintenance", category=""):
    return (wo, store, details, location, state, work_type, "Dennis Perry", category)


def csv_export(rows):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(HEADER)
    writer.writerows(rows)
    return parse_cancelled_import("service.csv", stream.getvalue().encode("utf-8-sig"))


def workbook_export(rows):
    book = Workbook(write_only=True)
    instructions = book.create_sheet("Instructions")
    instructions.append(["Service desk export"])
    sheet = book.create_sheet("Work orders")
    sheet.append(["Work Order extract"])
    sheet.append(HEADER)
    for row in rows:
        sheet.append(row)
    stream = io.BytesIO()
    book.save(stream)
    return parse_cancelled_import("large.xlsx", stream.getvalue())


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path):
    schema = None
    if request.param == "postgresql":
        url = os.getenv("PMT_TEST_POSTGRES_URL") or os.getenv("BET_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("Set PMT_TEST_POSTGRES_URL to a disposable PostgreSQL database.")
        admin = create_engine(url)
        schema = "pmt_test_" + uuid4().hex
        with admin.begin() as conn:
            conn.execute(text(f'create schema "{schema}"'))
        engine = create_engine(url, connect_args={"options": "-csearch_path=" + schema})
    else:
        engine = create_engine(f"sqlite:///{tmp_path / 'carryover.db'}")
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        with factory.begin() as session:
            session.add_all([
                Employee(id=1, full_name="Jason", active=True, monthly_pmt_store_target=10, home_latitude=41.4, home_longitude=-82.0),
                Employee(id=2, full_name="Anthony", active=True, monthly_pmt_store_target=10, home_latitude=41.2, home_longitude=-81.9),
            ])
            session.flush()
            session.add_all([
                Store(
                    id=index, store_number=str(45554 + index), active=True,
                    assigned_pmt_employee_id=1, latitude=41 + index / 100, longitude=-82,
                    address="123 Maple Road", city="Columbus",
                ) for index in range(1, 41)
            ])
            session.add_all([
                Store(id=41, store_number="17481", assigned_pmt_employee_id=None, latitude=41.5, longitude=-81.7),
                Store(id=42, store_number="17555", active=False, assigned_pmt_employee_id=1),
                Store(id=43, store_number="17777", assigned_pmt_employee_id=2, latitude=41.5, longitude=-81.8),
                PMTScheduleRun(id=1, run_name="Current", cycle_start=START, cycle_end=START + timedelta(days=150), status="Published"),
                Schedule(id=1, schedule_name="Current", start_date=START, end_date=START + timedelta(days=150)),
            ])
            session.flush()
            session.add_all([
                ScheduleItem(id=1, schedule_id=1, pmt_schedule_run_id=1, store_id=1, employee_id=1,
                             work_type="PMT", schedule_date=START + timedelta(days=2), status="Scheduled"),
                ScheduleItem(id=2, schedule_id=1, pmt_schedule_run_id=1, store_id=43, employee_id=2,
                             work_type="PMT", schedule_date=SOURCE_START, status="Completed",
                             completion_notes="Verified completion evidence"),
            ])
            if schema:
                session.flush()
                session.execute(text("select setval(pg_get_serial_sequence('schedule_items', 'id'), 2)"))
        yield factory, engine
    finally:
        engine.dispose()
        if schema:
            with admin.begin() as conn:
                conn.execute(text(f'drop schema "{schema}" cascade'))
            admin.dispose()


@pytest.fixture
def scheduler(database):
    factory, engine = database
    path = Path(__file__).resolve().parents[1] / "pages" / "13_PMT_Monthly_Scheduler.py"
    parsed = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    # Load the page's production functions without executing the Streamlit page widgets.
    constants = {"SAVED_ROUTE", "PMT_RECOMMENDED_ROUTE", "PMT_ACTIVE_STATUS_VALUES", "PMT_SCHEDULE_SORT_COLUMNS", "PMT_BACKLOG_OPEN_STATUSES"}
    parsed.body = [
        node for node in parsed.body
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef))
        or (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in constants)
    ]
    namespace = {"__name__": "pmt_scheduler_test"}

    def query(sql, params=None, **kwargs):
        with engine.connect() as conn:
            return pd.read_sql_query(text(sql), conn, params=params)

    exec(compile(parsed, str(path), "exec"), namespace)
    namespace.update(session_scope=lambda *args: factory.begin(), safe_query=query, log_action=lambda *args, **kwargs: None)
    return namespace


def persist(factory, preview):
    with factory.begin() as session:
        return save_cancelled_import(session, preview, SOURCE_START, SOURCE_END, "test", TODAY)


def test_trace_counts_full_team_rows_per_month():
    from src.pmt_export_trace import generated_workbook_month_counts

    book = Workbook()
    sheet = book.active
    sheet.title = "Full Team"
    sheet.append(["Month", "Technician", "Store/Site Number"])
    for month, tech, store in [("January", "A", "101"), ("January", "A", "102"), ("January", "A", "102"),
                               ("February", "A", "103"), ("February", "B", "104")]:
        sheet.append([month, tech, store])
    output = io.BytesIO()
    book.save(output)
    result = generated_workbook_month_counts(output.getvalue(), "A")
    assert result.set_index("Month").Stores.to_dict() == {"January": 2, "February": 1}
    assert generated_workbook_month_counts(b"", "A").empty


def test_export_trace_matches_original_page(database, scheduler, monkeypatch):
    from functools import partial
    from src import react_pmt_manage
    from src.pmt_schedule_reader import read_query

    factory, _ = database
    with factory() as session:
        monkeypatch.setitem(scheduler, "get_current_active_pmt_schedule_rows",
                            partial(get_current_active_pmt_schedule_rows, session=session))
        original = scheduler["pmt_employee_pipeline_diagnostic"]("Jason", 1)
        result = react_pmt_manage.export_trace(session, 1, 1, partial(read_query, session=session))
        assert original["stage_counts"]["Stores"].tolist() == [row["Stores"] for row in result["stages"]]
        for key in ("workbook_counts", "pipeline_counts", "store_trace", "individual_schedule_view", "full_team_schedule_view"):
            assert result[key] == react_pmt_manage.json_records(original[key])
        assert len(result["store_trace"]) == 40
        assert sum(bool(row["Missing Stage"]) for row in result["store_trace"]) == 39


def test_rotation_gaps_use_inclusive_date_parameters(database, scheduler, monkeypatch):
    from src import database as db

    factory, engine = database
    start, end = date(2026, 7, 1), date(2026, 12, 31)
    with factory.begin() as session:
        session.add_all([
            ScheduleItem(id=item_id, schedule_id=1, pmt_schedule_run_id=1, store_id=store_id,
                         employee_id=1, work_type="PMT", schedule_date=day, status="Rain Delay")
            for item_id, store_id, day in [(3, 2, start), (4, 3, end), (5, 4, date(2027, 1, 1))]
        ])

    monkeypatch.setitem(scheduler, "configured_database_url", lambda: str(engine.url))
    monkeypatch.setitem(scheduler, "safe_query", db.safe_query)
    monkeypatch.setattr(db, "get_database_url", lambda: str(engine.url))
    monkeypatch.setattr(db, "current_account_schema", lambda: None)
    monkeypatch.setattr(db, "get_engine", lambda *args, **kwargs: engine)
    statements = []

    def record_query(conn, cursor, statement, parameters, context, executemany):
        statements.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", record_query)
    try:
        result = scheduler["pmt_rotation_gaps_for_period"](pd.Timestamp(start), 6)
    finally:
        event.remove(engine, "before_cursor_execute", record_query)

    assert all(statement.split()[0].lower() == "select" for statement, _ in statements)
    gap_queries = [parameters for statement, parameters in statements if "as cycle_start" in statement]
    assert len(gap_queries) == 2
    for parameters in gap_queries:
        bound_dates = parameters.values() if isinstance(parameters, dict) else parameters
        assert all(type(value) is date for value in bound_dates)
    assert set(pd.to_datetime(result["cycle_start"]).dt.date) == {start}
    assert set(pd.to_datetime(result["cycle_end"]).dt.date) == {end}
    if engine.dialect.name == "postgresql":
        assert all(type(value) is date for column in ("cycle_start", "cycle_end") for value in result[column])
    exceptions = result[result["source"] == "Scheduled But Not Completed"]
    assert set(exceptions["schedule_item_id"]) == {3, 4}
    missing = set(result.loc[result["source"] == "Missing From Selected Period", "store_id"])
    assert 4 in missing and missing.isdisjoint({2, 3})


def test_preview_normalization_dedupe_current_assignment_and_unmatched(database):
    factory, _ = database
    preview = csv_export([
        cancelled("A", ' "45555" '),
        cancelled("B", "45555.0", state="canceled"),
        cancelled("C", "", "Store #45555"),
        cancelled("C", "", "", "7-ELEVEN STORE - 45555"),
        cancelled("", "", "", "7-ELEVEN STORE - 17481", work_type="", category="Preventive Maintenance"),
        cancelled("D", "98999"),
        cancelled("E", "17555"),
        cancelled("F", "45555", work_type="Reactive", category="Planned Maintenance"),
        cancelled("G", "45555", state="Completed"),
    ])
    assert (preview.raw_count, preview.cancelled_count, len(preview.stores), preview.duplicates) == (9, 7, 4, 1)
    with factory() as session:
        rows = {row["Store"]: row for row in import_review(session, preview)}
    assert rows["45555"]["Cancelled WOs"] == 3
    assert rows["45555"]["Current PMT"] == "Jason"
    assert rows["45555"]["Previous PM Tech"] == "Dennis Perry"
    assert rows["17481"]["Reason"].startswith("Unassigned Carryover")
    assert rows["98999"]["Match"] == "Unmatched"
    assert rows["17555"]["Reason"] == "Inactive or outside current PM scope"
    assert persist(factory, preview) == (1, True)
    assert persist(factory, preview) == (1, False)
    with factory.begin() as session:
        assert session.scalar(select(func.count()).select_from(Store)) == 43
        assert session.scalar(select(func.count()).select_from(PMTCarryoverStore)) == 4
        assert session.scalar(select(func.count()).select_from(PMTCarryoverImport)) == 1
        summary, details, review, _, _ = load_backlog(session, TODAY)
        assert backlog_totals(summary, details) == {
            "Carryover Stores": 2, "PMTs With Carryover": 1, "Unassigned": 1,
            "Carryover Scheduled": 1, "Carryover Unscheduled": 1,
        }
        assert {row["Store"] for row in review} == {"17555", "98999"}
        assert next(row for row in details if row["Store"] == "45555")["Status"] == SCHEDULED
        session.get(Store, 1).assigned_pmt_employee_id = 2
    with factory() as session:
        summary, details, _, _, _ = load_backlog(session, TODAY)
        moved = next(row for row in details if row["Store"] == "45555")
        assert moved["Current PMT"] == "Anthony"
        assert moved["Previous PM Tech"] == "Dennis Perry"
        assert moved["Status"] == OPEN
        assert "Assignment conflict" in moved["Current Schedule Status"]
        assert next(row for row in summary if row["Current PMT"] == "Anthony")["Carryover Stores"] == 1


def test_large_workbook_queries_and_overlapping_import(database):
    factory, engine = database
    tracked = []

    def listen(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            tracked.append(statement)

    event.listen(engine, "before_cursor_execute", listen)
    try:
        preview = workbook_export(
            cancelled(f"WOT{index}", 45555 + index % 5) if index < 24000 else
            cancelled(f"WOT{index}", 45555, work_type="Reactive")
            for index in range(30000)
        )
        assert (preview.raw_count, preview.cancelled_count, len(preview.stores)) == (30000, 24000, 5)
        with factory() as session:
            rows = import_review(session, preview)
        assert len(tracked) == 1
        assert all(row["Current PMT"] == "Jason" and row["Cancelled WOs"] == 4800 for row in rows)
        assert persist(factory, preview) == (1, True)
        assert len(tracked) <= 5
        overlapping = csv_export([cancelled("WOT0", 45555), cancelled("EXTRA", 45555)])
        assert persist(factory, overlapping) == (2, True)
        with factory() as session:
            records = carryover_records(session)
            assert len(records) == 5
            assert next(row for row in records if row.store_number == "45555").cancelled_wo_count == 4801
    finally:
        event.remove(engine, "before_cursor_execute", listen)


def test_legacy_xls():
    xlwt = pytest.importorskip("xlwt")
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("Cancelled work")
    for index, row in enumerate((HEADER, cancelled("A", 45555.0))):
        for column, value in enumerate(row):
            sheet.write(index, column, value)
    stream = io.BytesIO()
    workbook.save(stream)
    preview = parse_cancelled_import("input.xls", stream.getvalue())
    assert preview.stores["45555"].cancelled_count == 1


@pytest.mark.parametrize("carryover_count", [5, 14])
def test_full_route_monthly_cap_exact_store_set_and_map(database, scheduler, carryover_count):
    factory, _ = database
    priority_numbers = {45555 + index for index in range(carryover_count)}
    rows = [cancelled(f"WO{index}", 45555 + index % carryover_count)
            for index in range(13 if carryover_count == 5 else carryover_count)]
    persist(factory, csv_export(rows))
    with factory() as session:
        summary, details, _, assignments, _ = load_backlog(session, TODAY)
        run, territory, priority, handled, target, current, signature = scheduler["priority_route_context"](session, 1, START, TODAY)
    jason = next(row for row in summary if row["Current PMT"] == "Jason")
    assert (jason["Assigned Stores"], jason["Carryover Stores"], jason["Cancelled WOs"], jason["Normal Stores"]) == (
        40, carryover_count, len(rows), 40 - carryover_count,
    )
    fmap = carryover_map(territory, {row["store_id"]: row for row in details})
    circles = [child for child in fmap._children.values() if isinstance(child, folium.CircleMarker)]
    assert sum(child.options["color"] == HALO for child in circles) == carryover_count
    assert sum(child.options["fillColor"] == stable_color("Jason") for child in circles) == 40
    route, overflow = scheduler["build_priority_route"](territory, priority, handled, START, target, 1)
    assert target == 10 and overflow.empty and not handled
    assert route["store_id"].is_unique and set(route["store_id"]) == set(territory["store_id"])
    assert set(route.iloc[:carryover_count]["store_number"].astype(int)) == priority_numbers
    assert int(route.iloc[0]["store_number"]) == max(priority_numbers)
    assert route.groupby("Proposed Month", sort=False)["store_id"].size().tolist() == [10, 10, 10, 10]
    assert route.iloc[:10]["Priority"].sum() == min(10, carryover_count)
    assert route.iloc[10:20]["Priority"].sum() == max(0, carryover_count - 10)
    route_map = carryover_map(route, {row["store_id"]: row for row in details}, route)
    assert sum(type(child) is folium.Marker for child in route_map._children.values()) == 40
    assert sum(isinstance(child, folium.PolyLine) for child in route_map._children.values()) == 1
    with pytest.raises(ValueError, match="reconcile"):
        validate_route_store_set(territory["store_id"], route["store_id"].iloc[:-1], [], [], priority)
    with pytest.raises(ValueError, match="more than once"):
        validate_route_store_set(territory["store_id"], [*route["store_id"], route["store_id"].iloc[0]], [], [], priority)
    result = scheduler["apply_priority_route"](int(run.id), 1, route, [], START, target, signature)
    assert result["error"] == "" and result["saved"] == 40
    with factory() as session:
        saved = get_current_active_pmt_schedule_rows(run.id, session=session)
        assert set(saved["store_id"].astype(int)) == set(territory["store_id"])
        assert session.scalar(select(func.count()).select_from(PMTScheduleRun)) == 1
        assert session.get(ScheduleItem, 2).status == "Completed"
        assert session.get(ScheduleItem, 2).completion_notes == "Verified completion evidence"
        assert session.get(ScheduleItem, 2).schedule_date == SOURCE_START
        assert all(row.status == OPEN for row in carryover_records(session))
        summary, details, _, _, _ = load_backlog(session, TODAY)
        assert backlog_totals(summary, details)["Carryover Scheduled"] == carryover_count


def test_stale_route_is_rejected_and_manual_review_preserves_evidence(database, scheduler):
    factory, _ = database
    persist(factory, csv_export([cancelled("WOT001", 45555), cancelled("WOT002", 45556)]))
    with factory() as session:
        run, territory, priority, handled, target, _, signature = scheduler["priority_route_context"](session, 1, START, TODAY)
    route, overflow = scheduler["build_priority_route"](territory, priority, handled, START, target, 1)
    with factory.begin() as session:
        records = {row.store_number: row for row in carryover_records(session)}
        review_carryover(session, records["45555"].id, EXCLUDED, False, "Invalid cancellation", "test")
        review_carryover(session, records["45556"].id, RESOLVED, True, "Verified completion #123", "test")
    with pytest.raises(ValueError, match="changed"):
        scheduler["apply_priority_route"](int(run.id), 1, route, [], START, target, signature)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ScheduleItem)) == 2
        records = {row.store_number: row for row in carryover_records(session)}
        assert records["45555"].source_detail["work_orders"] == ["WOT001"]
        assert records["45555"].status == EXCLUDED and records["45555"].resolved_at is None
        assert records["45556"].status == RESOLVED and records["45556"].resolved_at is not None


def test_regular_builder_keeps_carryover_first_with_directional_routing(database, scheduler):
    factory, _ = database
    with factory() as session:
        _, _, _, assignments, _ = load_backlog(session, TODAY)
    territory = assignments[assignments["employee_id"] == 1].assign(home_latitude=None, home_longitude=None)
    args = (territory, START, 4, {1: 10}, "North to South", True, True, False, "Monthly store list only")
    baseline, baseline_overflow = scheduler["build_pmt_draft"](*args)
    assert not baseline["imported_carryover"].any() and baseline_overflow.empty
    persist(factory, csv_export([cancelled("A", 45555), cancelled("B", 45556), cancelled("C", 45555)]))
    draft, overflow = scheduler["build_pmt_draft"](*args)
    assert len(draft) == 40 and overflow.empty
    assert set(draft.iloc[:2]["store_id"]) == {1, 2}
    regular = draft[~draft["imported_carryover"]]
    for _, month in regular.groupby("month_start"):
        assert month["latitude"].is_monotonic_decreasing
    assert draft["distance_from_home"].isna().all()
    view = scheduler["saved_route_rows"](draft)
    assert view["store_id"].tolist() == draft["store_id"].tolist()


def test_pmt_draft_uses_each_technicians_direction_and_compares_mileage(database, scheduler):
    factory, _ = database
    with factory() as session:
        _, _, _, assignments, _ = load_backlog(session, TODAY)
    north_south = assignments[assignments["employee_id"] == 1].head(4)
    east_west = north_south.assign(
        employee_id=2, technician_name="Anthony", store_id=[51, 52, 53, 54],
        store_number=["51", "52", "53", "54"], latitude=41.4, longitude=[-83, -80, -82, -81],
    )
    assignments = pd.concat([north_south, east_west], ignore_index=True)
    territories = scheduler["pmt_route_inputs"](assignments, START)
    miles = scheduler["recommended_pmt_miles"](territories[2][0], 4, 1)
    route_options = ["North to South", "South to North", "East to West", "West to East"]
    route_totals = []
    for direction in route_options:
        routes, left = scheduler["pmt_monthly_routes"](territories[2][0], 4, 1, direction)
        assert left.empty and set(routes[0]["store_id"]) == {51, 52, 53, 54}
        route_totals.append(routes[0]["miles_from_previous_stop"].sum())
    assert miles == pytest.approx(min(route_totals))

    draft, overflow = scheduler["build_pmt_draft"](
        assignments, START, 1, {1: 4, 2: 4}, {1: "South to North", 2: "East to West"},
        True, True, False, "Monthly store list only", territories=territories,
    )
    jason = draft[draft["employee_id"] == 1]
    anthony = draft[draft["employee_id"] == 2]
    assert overflow.empty
    assert jason["latitude"].is_monotonic_increasing
    assert anthony["longitude"].is_monotonic_decreasing
    assert anthony["route_direction"].unique().tolist() == ["East to West"]
    assert anthony["miles_from_previous_stop"].sum() == pytest.approx(route_totals[2])
    assert pd.isna(anthony.iloc[0]["miles_from_previous_stop"])

    draft.loc[anthony.index, "sequence_number"] = [1, 4, 2, 3]
    refreshed = scheduler["refresh_pmt_draft_miles"](draft)
    assert refreshed.loc[anthony.index, "miles_from_previous_stop"].sum() > route_totals[2]


def test_recommended_route_follows_c_shaped_territory_across_months(database, scheduler):
    from math import cos, radians, sin

    angles = [50, 75, 100, 125, 150, 175, 200, 225, 250, 275, 300]
    territory = pd.DataFrame({
        "store_id": range(1, 12),
        "store_number": [str(value) for value in range(1, 12)],
        "latitude": [40 + sin(radians(angle)) for angle in angles],
        "longitude": [-82 + cos(radians(angle)) for angle in angles],
        "imported_carryover": False,
        "rotation_priority_group": 1,
        "rotation_priority_score": 0,
    })
    monthly_routes = scheduler["pmt_monthly_routes"]
    full_miles = scheduler["pmt_full_route_miles"]
    auto = scheduler["PMT_RECOMMENDED_ROUTE"]
    routes, leftover = monthly_routes(territory, 4, 3, auto)
    ordered = pd.concat(routes)
    assert [len(route) for route in routes] == [4, 4, 3]
    assert leftover.empty
    assert ordered["store_id"].tolist() in [list(range(1, 12)), list(range(11, 0, -1))]
    directional_miles = [
        full_miles(pd.concat(monthly_routes(territory, 4, 3, direction)[0]))
        for direction in scheduler["TERRITORY_DIRECTIONS"]
    ]
    assert full_miles(ordered) < min(directional_miles)
    assert scheduler["recommended_pmt_miles"](territory, 4, 3) == pytest.approx(full_miles(ordered))

    territory.loc[territory["store_id"].isin([4, 6]), "imported_carryover"] = True
    with_carryover, _ = monthly_routes(territory, 4, 3, auto)
    assert set(with_carryover[0].head(2)["store_id"]) == {4, 6}


def test_draft_route_map_range_keeps_month_and_stop_order(database, scheduler, monkeypatch):
    from src import maps

    december, january, february = date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)
    draft = pd.DataFrame(
        [
            (1, "Jason", january, "January 2027", 1, "JAN-1", 41.1),
            (1, "Jason", december, "December 2026", 2, "DEC-2", 40.2),
            (2, "Jason", december, "December 2026", 1, "OTHER", 39.0),
            (1, "Jason", december, "December 2026", 1, "DEC-1", 40.1),
            (1, "Jason", february, "February 2027", 1, "FEB-1", 42.1),
        ],
        columns=["employee_id", "technician", "month_start", "month", "sequence_number", "store_number", "latitude"],
    ).assign(longitude=-82.0)
    get_route = scheduler["draft_route_for_month_range"]
    selected = get_route(draft, 1, december, january)
    assert selected["store_number"].tolist() == ["DEC-1", "DEC-2", "JAN-1"]
    assert selected["route_order"].tolist() == [1, 2, 3]
    assert selected["monthly_stop"].tolist() == [1, 2, 1]
    assert get_route(draft, 1, january, january)["store_number"].tolist() == ["JAN-1"]

    monkeypatch.setattr(maps.components, "html", lambda *args, **kwargs: None)
    map_rows = selected.rename(columns={"route_order": "sequence_number", "schedule_date": "planned_date"})
    fmap, _ = maps.render_store_map(map_rows, show_route_path=True, static_preview=True, fit_route_bounds=True)
    line = next(child for child in fmap._children.values() if isinstance(child, folium.PolyLine))
    bounds = next(child for child in fmap._children.values() if isinstance(child, folium.FitBounds))
    assert line.locations == [[40.1, -82.0], [40.2, -82.0], [41.1, -82.0]]
    assert bounds.bounds == [[40.1, -82.0], [41.1, -82.0]]


def test_schedule_default_recalculates_monthly_capacity_despite_saved_targets(database, scheduler):
    technicians = pd.DataFrame({
        "employee_id": [1, 2],
        "technician_name": ["Jason", "Anthony"],
        "assigned_stores": [100, 20],
        "saved_target": pd.Series([10, 10], dtype="Int64"),
        "target_override": pd.Series([pd.NA, 7], dtype="Int64"),
    })
    summarize = scheduler["pmt_monthly_target_summary"]
    assert summarize(technicians, 10, 12, False)["total_cycle_capacity"].tolist() == [120, 84]
    updated = summarize(technicians, 8, 12, False)
    assert updated["monthly_target"].tolist() == [8, 7]
    assert updated["total_cycle_capacity"].tolist() == [96, 84]
    assert updated["leftover_stores"].tolist() == [4, 0]
    assert summarize(technicians, 8, 6, False)["total_cycle_capacity"].tolist() == [48, 42]
    assert summarize(technicians, 8, 12, True)["monthly_target"].tolist() == [10, 7]

    factory, _ = database
    with factory() as session:
        _, _, _, assignments, _ = load_backlog(session, TODAY)
    territory = assignments[assignments["employee_id"] == 1]
    draft, overflow = scheduler["build_pmt_draft"](
        territory, START, 4, updated.set_index("employee_id")["monthly_target"].to_dict(),
        "North to South", True, True, False, "Monthly store list only",
    )
    assert draft.groupby("month_start").size().tolist() == [8, 8, 8, 8]
    assert len(overflow) == 8


def test_new_year_keeps_previous_saved_route_and_replacement_keeps_snapshot(database, scheduler):
    factory, engine = database
    if engine.dialect.name == "postgresql":
        with factory.begin() as session:
            session.execute(text("select setval(pg_get_serial_sequence('pmt_schedule_runs', 'id'), 1)"))
            session.execute(text("select setval(pg_get_serial_sequence('schedules', 'id'), 1)"))
    with factory.begin() as session:
        for store in session.scalars(select(Store).where(Store.id != 1)):
            store.assigned_pmt_employee_id = None
    new_start = date(START.year + 1, 1, 1)
    draft = pd.DataFrame([{
        "employee_id": 1, "store_id": 1, "month_start": new_start,
        "schedule_date": new_start, "sequence_number": 2,
    }])

    def publish(name, replace=False, *, new_cycle=False):
        return scheduler["publish_draft"](
            draft, pd.DataFrame(), name, new_start, 12, 10,
            "West to East", "Monthly store list only", replace, new_cycle=new_cycle,
        )

    first = publish("New year", new_cycle=True)
    assert first["created"] == 1 and first["skipped"] == 0
    overlap_details = scheduler["pmt_new_cycle_overlap_details"]
    month_end = date(new_start.year, 1, 31)
    matching_stop = overlap_details(draft, new_start, month_end).iloc[0]
    assert matching_stop["store_number"] == "45555"
    assert matching_stop["technician"] == "Jason"
    assert matching_stop["saved_schedule"] == "New year"
    assert matching_stop["source_label"] == f"Run #{first['run_id']} · New year"
    assert matching_stop["schedule_source"] == "PMT Monthly Auto-Scheduler"
    assert matching_stop["can_archive"]
    assert matching_stop["month"] == new_start.strftime("%B %Y")
    assert matching_stop["same_draft_stop"]
    assert len(scheduler["pmt_duplicate_draft_stops"](pd.concat([draft, draft], ignore_index=True))) == 2
    assert scheduler["pmt_duplicate_draft_stops"](draft).empty

    draft.loc[0, "store_id"] = 2
    other_store = overlap_details(draft, new_start, month_end).iloc[0]
    assert other_store["store_number"] == "45555"
    assert not other_store["same_draft_stop"]
    with pytest.raises(ValueError, match="current store assignments or monthly targets"):
        publish("Overlapping cycle with a different store", new_cycle=True)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(PMTScheduleRun)) == 2
        assert session.scalar(select(func.count()).select_from(ScheduleItem)) == 3

    draft.loc[0, "store_id"] = 1
    draft.loc[0, "sequence_number"] = 1
    replaced = publish("New year revision", replace=True)

    with factory() as session:
        original = session.get(ScheduleItem, 1)
        assert (original.schedule_date, original.status) == (START + timedelta(days=2), "Scheduled")
        assert session.get(ScheduleItem, 2).status == "Completed"
        saved = session.scalar(select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == first["run_id"]))
        snapshot = session.scalar(select(PMTScheduleRun).where(PMTScheduleRun.status == "Snapshot"))
        historical = session.scalar(select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == snapshot.id))
        revised = session.scalar(select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == replaced["run_id"]))
        assert (saved.status, historical.status, historical.sequence_number) == ("Superseded", "Scheduled", 2)
        assert (revised.status, revised.sequence_number) == ("Scheduled", 1)


def test_verified_new_cycle_clears_only_unfinished_overlaps(database, scheduler):
    factory, engine = database
    with factory.begin() as session:
        if engine.dialect.name == "postgresql":
            session.execute(text("select setval(pg_get_serial_sequence('pmt_schedule_runs', 'id'), 1)"))
            session.execute(text("select setval(pg_get_serial_sequence('schedules', 'id'), 1)"))
        for store in session.scalars(select(Store).where(Store.id.not_in([1, 2, 43]))):
            store.assigned_pmt_employee_id = None

    new_start = date(START.year + 1, 1, 1)
    draft = pd.DataFrame([
        {"employee_id": employee, "store_id": store, "month_start": new_start,
         "schedule_date": new_start, "sequence_number": sequence}
        for employee, store, sequence in [(1, 1, 1), (1, 2, 2), (2, 43, 1)]
    ])

    def publish(rows, name, targets={1: 2, 2: 1}):
        return scheduler["publish_draft"](
            rows, pd.DataFrame(), name, new_start, 12, 10, "West to East",
            "Monthly store list only", False, new_cycle=True, monthly_targets=targets,
        )

    old = publish(draft, "Earlier published cycle")
    with factory.begin() as session:
        completed = session.scalar(
            select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == old["run_id"], ScheduleItem.store_id == 2)
        )
        completed.status = "Completed"
        wrong_owner = ScheduleItem(
            schedule_id=completed.schedule_id, pmt_schedule_run_id=old["run_id"], store_id=1,
            employee_id=2, work_type="PMT", schedule_date=new_start, sequence_number=2, status="Scheduled",
        )
        session.add(wrong_owner)
        session.flush()
        completed_id, wrong_owner_id = completed.id, wrong_owner.id

    wrong_assignment = draft.copy()
    wrong_assignment.loc[[1, 2], "employee_id"] = [2, 1]
    for invalid in (draft.iloc[:2], wrong_assignment):
        with pytest.raises(ValueError, match="current store assignments or monthly targets"):
            publish(invalid, "Invalid cycle")
    with pytest.raises(ValueError, match="monthly targets"):
        publish(draft, "Over capacity", targets={1: 1, 2: 1})
    with factory() as session:
        assert session.get(ScheduleItem, wrong_owner_id).status == "Scheduled"
        assert session.scalar(select(func.count()).select_from(PMTScheduleRun)) == 2

    result = publish(draft, "Verified new cycle")
    assert (result["created"], result["completed_kept"], result["archived"]) == (2, 1, 3)
    with factory() as session:
        assert session.get(ScheduleItem, 1).status == "Scheduled"
        assert session.get(ScheduleItem, completed_id).status == "Completed"
        assert session.get(ScheduleItem, wrong_owner_id).status == "Archived"
        current = session.scalars(select(ScheduleItem).where(ScheduleItem.pmt_schedule_run_id == result["run_id"])).all()
        assert {(row.employee_id, row.store_id) for row in current} == {(1, 1), (2, 43)}
        snapshot = session.scalar(
            select(PMTScheduleRun).where(PMTScheduleRun.run_name.like("Snapshot before publishing the new cycle%"))
        )
        assert session.scalar(select(func.count(ScheduleItem.id)).where(ScheduleItem.pmt_schedule_run_id == snapshot.id)) == 4



def test_excel_route_map_renders_line_and_numbered_markers_in_same_projection(database, scheduler, monkeypatch):
    import sys
    from types import SimpleNamespace

    from PIL import Image, ImageDraw

    positions = {(-82.0, 40.0): (55, 60), (-81.2, 40.1): (220, 105), (-82.1, 41.0): (75, 190)}
    drawn = {}

    class StaticMap:
        def __init__(self, width, height, **kwargs):
            self.width, self.height = width, height
            self.markers = []

        def add_line(self, line):
            self.line = line

        def add_marker(self, marker):
            self.markers.append(marker)

        def render(self):
            drawn["line"] = self.line
            drawn["markers"] = self.markers
            image = Image.new("RGB", (self.width, self.height), "white")
            ImageDraw.Draw(image).line([positions[point] for point in self.line.coords], fill=self.line.color, width=4)
            for marker in self.markers:
                x, y = positions[marker.coord]
                image.paste(marker.image, (x - marker.offset_x, y - marker.offset_y), marker.image)
            return image

    monkeypatch.setitem(sys.modules, "staticmap", SimpleNamespace(
        StaticMap=StaticMap,
        Line=lambda coords, color, width, simplify=True: SimpleNamespace(coords=coords, color=color, simplify=simplify),
        IconMarker=lambda coord, icon, x, y: SimpleNamespace(coord=coord, image=Image.open(icon), offset_x=x, offset_y=y),
    ))
    stops = pd.DataFrame([
        {"latitude": lat, "longitude": lon, "sequence_number": stop, "store_number": str(200 + stop)}
        for stop, (lon, lat) in enumerate(positions, 1)
    ]).iloc[::-1]
    result = scheduler["pmt_route_map_png"](stops, "January route", width=340, height=300)
    assert drawn["line"].coords == [marker.coord for marker in drawn["markers"]] == list(positions)
    assert not drawn["line"].simplify
    with Image.open(result) as image:
        for x, y in positions.values():
            assert image.getpixel((x + 7, y + 44)) == (239, 68, 68)


def test_full_team_workbook_uses_selected_run_dates_and_saved_stops(database, scheduler, monkeypatch):
    from openpyxl import load_workbook

    factory, engine = database
    start, end = date(2027, 1, 1), date(2027, 6, 30)
    with factory.begin() as session:
        if engine.dialect.name == "postgresql":
            session.execute(text("select setval(pg_get_serial_sequence('pmt_schedule_runs', 'id'), 1)"))
            session.execute(text("select setval(pg_get_serial_sequence('schedules', 'id'), 1)"))
        selected = PMTScheduleRun(run_name="January–June 2027", cycle_start=start, cycle_end=end)
        other = PMTScheduleRun(run_name="January–June 2027", cycle_start=start, cycle_end=end)
        schedule = Schedule(schedule_name="PMT", start_date=start, end_date=end)
        session.add_all([selected, other, schedule])
        session.flush()
        metadata = {"id": selected.id, "run_name": selected.run_name, "cycle_start": start, "cycle_end": end}
        for run, store, stop, status, scheduled in [
            (selected, 1, 3, "Completed", start),
            (selected, 2, 8, "Scheduled", end),
            (other, 3, 1, "Scheduled", start),
            (selected, 4, 1, "Scheduled", date(2027, 7, 1)),
        ]:
            session.add(ScheduleItem(
                schedule_id=schedule.id, pmt_schedule_run_id=run.id, store_id=store, employee_id=1,
                work_type="PMT", schedule_date=scheduled, sequence_number=stop, status=status,
            ))

    with factory() as session:
        rows = scheduler["pmt_selected_full_team_rows"](metadata, session=session)
    assert rows["pmt_schedule_run_id"].unique().tolist() == [metadata["id"]]
    from PIL import Image
    image = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(image, "PNG")
    from src import pmt_schedule_exports
    monkeypatch.setattr(pmt_schedule_exports, "pmt_route_map_png", lambda *args, **kwargs: io.BytesIO(image.getvalue()))
    rows["notes"] = "Carryover | Priority score: 750 | Review completed"
    rows["rotation_priority_score"] = 750
    workbook = load_workbook(io.BytesIO(scheduler["pmt_schedule_workbook_bytes"](rows, saved_run=metadata)))
    try:
        heading, *stops = workbook["Full Team"].values
        stores = [dict(zip(heading, stop)) for stop in stops]
        assert [(stop["Store/Site Number"], stop["Stop Number"], stop["Status"]) for stop in stores] == [
            ("45555", 3, "Completed"), ("45556", 8, None),
        ]
        for sheet_name in ("January", "June"):
            sheet = workbook[sheet_name]
            assert sheet["J1"].value == "Status"
            assert sheet["L1"].value == "Route Map Screenshots"
            assert sheet._images[0].anchor._from.col == 11
        assert "July" not in workbook.sheetnames
        assert [stop["Schedule Date"].date() for stop in stores] == [start, end]
        details = dict(list(workbook["Schedule Details"].values)[1:])
        assert details["Run ID"] == metadata["id"]
        assert (details["Cycle Start"], details["Cycle End"]) == (str(start), str(end))
        route_values = list(workbook["Recommended Routes"].values)
        assert route_values[1][route_values[0].index("Notes")] == "Carryover | Review completed"
        assert all("priority score" not in str(cell).lower() for sheet in workbook for row in sheet.values for cell in row)
    finally:
        workbook.close()

    raw = scheduler["pmt_excel_output_rows"](rows.assign(**{"Priority Score": 750}))
    assert {"rotation_priority_score", "Priority Score"}.isdisjoint(raw.columns)
    assert raw["notes"].tolist() == ["Carryover | Review completed"] * 2
    assert rows["rotation_priority_score"].tolist() == [750, 750]

    monkeypatch.setitem(scheduler, "get_current_active_pmt_schedule_rows", lambda *args, **kwargs: rows.assign(pmt_schedule_run_id=-1))
    with pytest.raises(ValueError, match="do not belong"):
        scheduler["pmt_selected_full_team_rows"](metadata)


def test_export_lists_only_the_newest_identical_active_run(database, scheduler, monkeypatch):
    cycle = date(2027, 1, 1)
    runs = pd.DataFrame([
        {
            "id": run_id, "run_name": "PMT January", "status": status, "created_at": date(2026, 12, day),
            "cycle_start": cycle, "cycle_end": date(2027, 1, 31), "technician_count": 6, "store_count": 40,
        }
        for run_id, status, day in [
            (1, "Published", 1), (2, "Published", 2), (3, "Published", 3),
            (4, "Snapshot", 4), (5, "Published", 2),
        ]
    ])
    route = pd.DataFrame([{
        "employee_id": 1, "store_id": 1, "schedule_date": cycle, "sequence_number": 1,
    }])
    by_run = {1: pd.DataFrame(), 2: route, 3: route.copy(), 5: route.assign(store_id=2)}
    monkeypatch.setitem(scheduler, "published_pmt_run_export_draft", by_run.__getitem__)
    options, active_routes = scheduler["pmt_published_export_options"](runs)
    assert options["id"].tolist() == [3, 5]
    assert options["store_count"].tolist() == [1, 1]
    assert options["technician_count"].tolist() == [1, 1]
    assert set(active_routes) == {3, 5}
    assert len(runs) == 5


def test_overflow_is_explicit_in_the_existing_backlog(database, scheduler):
    factory, _ = database
    with factory.begin() as session:
        session.get(Store, 1).latitude = None
    persist(factory, csv_export([cancelled("A", 45555), cancelled("B", 45556)]))
    with factory() as session:
        run, territory, priority, handled, target, _, signature = scheduler["priority_route_context"](session, 1, START, TODAY)
    route, overflow = scheduler["build_priority_route"](territory, priority, handled, START, target, 1)
    assert len(route) == 39 and overflow["store_id"].tolist() == [1]
    assert scheduler["apply_priority_route"](int(run.id), 1, route, [1], START, target, signature)["error"] == ""
    with factory() as session:
        assert session.get(ScheduleItem, 1).status == "Superseded"
        backlog = session.scalar(select(PMTScheduleBacklog))
        assert backlog.store_id == 1 and backlog.status == "Not Scheduled"
        assert session.get(PMTScheduleRun, 1).unscheduled_count == 1


def test_backlog_panel_renders_with_live_store_and_map(database, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from src import pmt_carryover_ui

    factory, _ = database
    persist(factory, csv_export([cancelled("A", 45555)]))
    monkeypatch.setattr(pmt_carryover_ui, "session_scope", lambda *args: factory.begin())
    app = AppTest.from_string(
        "from src.pmt_carryover_ui import render_cancelled_carryover\nrender_cancelled_carryover()"
    ).run()
    assert not app.exception
    assert any(metric.label == "Carryover Stores" and metric.value == "1" for metric in app.metric)
    app.selectbox(key="pmt_cancelled_technician").select(1).run()
    assert not app.exception
    assert app.selectbox(key="pmt_cancelled_technician").value == 1


def test_route_preview_requires_confirmation_in_streamlit(database, scheduler, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from src import pmt_carryover_ui

    factory, _ = database
    persist(factory, csv_export([cancelled("A", 45555), cancelled("B", 45556)]))
    monkeypatch.setattr(pmt_carryover_ui, "session_scope", lambda *args: factory.begin())
    monkeypatch.setattr(pmt_carryover_ui, "current_account_schema", lambda: "pmt_test")
    for name in ("priority_route_context", "build_priority_route", "distribute_route_across_months",
                 "validate_pmt_schedule_proposal", "apply_priority_route"):
        monkeypatch.setattr(pmt_carryover_ui, name, scheduler[name], raising=False)
    app = AppTest.from_string(
        """
from src import pmt_carryover_ui as ui
ui.render_priority_route(
    1, {}, ui.priority_route_context, ui.build_priority_route, ui.distribute_route_across_months,
    ui.validate_pmt_schedule_proposal, ui.apply_priority_route,
)
"""
    ).run()
    assert not app.exception
    app.button(key="pmt_build_cancelled_route").click().run()
    assert not app.exception
    assert app.button(key="pmt_apply_cancelled_route").disabled
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ScheduleItem)) == 2
    app.checkbox[0].check().run()
    assert not app.exception and not app.button(key="pmt_apply_cancelled_route").disabled
    app.button(key="pmt_apply_cancelled_route").click().run()
    assert not app.exception
    with factory() as session:
        assert len(get_current_active_pmt_schedule_rows(1, session=session)) == 40
