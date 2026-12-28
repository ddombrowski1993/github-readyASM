"""Equipment Reporting unit, workbook, PostgreSQL, UI, and export contracts."""
from datetime import date
from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, event, insert, select, text
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src import equipment_reporting as reporting
from src import equipment_reporting_schedule as schedule
from src import equipment_reporting_store as storage
from src.equipment_reporting_exports import excel_report, pdf_report
from src.equipment_reporting_models import EquipmentSnapshot
from src.models import Base, Employee, PMTScheduleRun, Schedule, ScheduleItem, Store

COLUMNS = list(reporting.HEADERS)
DAY = date(2026, 7, 15)
ACTOR = "123"

def item(store, wo, tech="Angel", asm="A", status=reporting.CLOSED, description=None, vendor="", dispatched="July"):
    return (store, wo, "P5", description or "2026 - 2nd Half - Slurpee Equipment PM", tech, "", "", "", "", asm,
            "North", "Director", status, vendor, dispatched)


def parsed(*items):
    return reporting.parse_rows(iter([COLUMNS, *items]))


def prepared(*items):
    return reporting.prepared(pd.DataFrame(parsed(*items).rows))


def test_parser_status_duplicates_future_cycle_and_long_descriptions():
    rows = [item(" 0045555.0 ", "wo1"), item(45556, "wo2", status="  work in  progress "), item(45557, "wo3", status="Cancelled"),
            item(45558, "wo4", status="Unexpected", description="2026 - 2nd Half - Glass Pot Coffee PM\nSave the complete value")]
    preview = parsed(*rows, rows[0])
    assert preview.valid and preview.counts["identical_duplicates"] == 1
    assert preview.rows[0]["store"] == "45555" and preview.rows[0]["store_raw"] == "0045555.0"
    assert preview.rows[3]["description"].endswith("\nSave the complete value")
    assert preview.rows[3]["equipment"] == "Coffee Brewer"
    assert preview.counts[reporting.CANCELLED] == 1 and preview.counts[reporting.OTHER] == 1
    totals = reporting.totals(reporting.prepared(pd.DataFrame(preview.rows)))
    assert (totals["total"], totals["eligible"], totals["open"], totals["completion"]) == (4, 2, 1, .5)
    # Status sums must stay on the same distinct-WO basis as total if a caller
    # accidentally joins the frame and duplicates one WO.
    duplicated = pd.concat([reporting.prepared(pd.DataFrame(preview.rows)),
                            reporting.prepared(pd.DataFrame(preview.rows)).iloc[[0]]], ignore_index=True)
    reconciled = reporting.totals(duplicated)
    assert (reconciled["total"], reconciled["eligible"], reconciled["closed"], reconciled["open"]) == (4, 2, 1, 1)
    assert reconciled["eligible"] == reconciled["closed"] + reconciled["open"]
    assert reconciled["total"] == reconciled["eligible"] + reconciled["cancelled"] + reconciled["unknown"]
    assert not parsed(rows[0], item(45555, "WO1", status=reporting.ACCEPTED)).valid
    assert not parsed(item("", "WO1")).valid
    assert parsed(item(45555, "WO1", description="2027 - 1st Half - Roller Grill PM")).detected_cycles == ("2027 H1",)
    assert pd.isna(reporting.totals(prepared(*rows).iloc[0:0])["completion"])


def test_weighting_benchmarks_cross_asm_and_ties():
    data = prepared(item(1, "a"), item(2, "b"), item(3, "c", status=reporting.ACCEPTED),
                    item(4, "d", asm="B", status=reporting.ACCEPTED),
                    item(5, "e", tech="Berta", asm="B", status=reporting.ACCEPTED),
                    item(6, "f", tech="Assigned to Vendor", asm="B", status=reporting.WIP))
    regional = reporting.totals(data)
    assert (regional["total"], regional["technicians"], regional["workload"]) == (6, 2, 2.5)
    assert regional["completion"] == pytest.approx(2 / 6)
    team = data[data["asm"].eq("A")]
    comparison = reporting.technician_comparison(team, data).iloc[0]
    assert comparison["regional_total"] == 4 and comparison["other_asm_workload"] == 1
    assert comparison["share_under_selection"] == .75 and comparison["primary_asm"] == "A"
    assert comparison["completion_difference_pp"] == pytest.approx(100 / 3)
    assert reporting.insight(1.15, -.03, reporting.Thresholds()) == "Heavy workload and lower completion"
    assert reporting.insight(.85, -.04, reporting.Thresholds()) == "Below-average workload and lower completion"
    tied = reporting.comparison(data.iloc[:2], data, ["store"])
    assert tied["completion_rank"].tolist() == [1, 1]


def test_employee_roles_separate_management_from_staffing_without_dropping_work():
    data = reporting.prepared(pd.DataFrame(parsed(
        item(1, "manager-wo", tech="Morgan Manager"),
        item(2, "tech-wo", tech="Taylor Tech"),
    ).rows), {"morgan manager": "Area Service Manager", "taylor tech": "PMT Technician"})
    totals = reporting.totals(data)
    assert totals["total"] == 2 and totals["closed"] == 2
    assert totals["technicians"] == 1 and totals["workload"] == 1
    assert reporting.benchmarks(data)["median_workload"] == 1
    assert data.set_index("technician")["assignee_class"].to_dict() == {
        "Morgan Manager": "Management-held", "Taylor Tech": "Field Technician",
    }
    override = reporting.prepared(pd.DataFrame(parsed(item(1, "override", tech="Morgan Manager")).rows),
                                 {"morgan manager": "Area Service Manager"},
                                 {"morgan manager": "Field Technician"})
    assert reporting.totals(override)["technicians"] == 1


def test_asm_identity_comparison_consolidates_across_management_groups():
    records = []
    for group, total, completed in (("Kent / Quantres", 194, 190), ("Other / RSM", 3810, 3591)):
        director, rsm = group.split(" / ")
        for index in range(total):
            row = list(item(30000 + index, f"{group}-{index}", asm="Logan Darby",
                            status=reporting.CLOSED if index < completed else reporting.ACCEPTED))
            row[10], row[11] = rsm, director
            records.append(tuple(row))
    data = reporting.prepared(pd.DataFrame(parsed(*records).rows))
    comparison = reporting.comparison(data, data, ["asm_key"])
    assert len(comparison) == 1
    assert comparison.iloc[0]["total"] == 4004
    assert comparison.iloc[0]["closed"] == 3781
    assert comparison.iloc[0]["completion"] == pytest.approx(3781 / 4004)


def test_schedule_progress_preserves_overall_and_assigned_coverage():
    plan = schedule.reference_schedule([
        {"store": str(store), "technician": "Angel A.", "month": "2026-07-01"}
        for store in range(1, 7)
    ] + [
        {"store": "7", "technician": "Angel A.", "month": "2026-09-01"},
        {"store": "2", "technician": "Angel A.", "month": "2026-10-01"},
    ])
    wos = prepared(item(1, "a"), item(2, "b"), item(2, "c", tech="Berta", status=reporting.ACCEPTED),
                   item(3, "d", status=reporting.ACCEPTED), item(4, "e", status=reporting.WIP),
                   item(6, "f", tech="Berta"), item(7, "g"))
    progress = schedule.scheduled_progress(plan, wos, {"angel a.": "angel"}).set_index("store")
    assert list(progress.loc[["1", "2", "3", "4", "5"], "completion_status"]) == [
        schedule.COMPLETE, schedule.PARTIAL, schedule.NOT_STARTED, schedule.STARTED, schedule.MISSING,
    ]
    assert progress.loc["2", "assigned_completion"] == 1 and progress.loc["2", "completion"] == .5
    assert progress.loc["2", "ambiguous_schedule"] and progress.loc["2", "assignment_mismatch"]
    assert progress.loc["6", "assignment_mismatch"] and not progress.loc["6", "total_assigned"]
    assert progress.loc["7", "scheduled_month"].month == 9 and wos.loc[wos["wo"].eq("G"), "dispatched"].item() == "July"
    monthly = schedule.monthly_progress(progress.reset_index())
    assert monthly.iloc[0]["completion"] == .5 and monthly.iloc[0]["no_data"] == 1
    assert monthly.iloc[0]["partial"] == 1 and monthly.iloc[0]["in_progress"] == 1
    assert monthly.iloc[0][["fully_complete", "partial", "not_started", "in_progress", "no_data"]].sum() == monthly.iloc[0]["scheduled_stores"]
    assert schedule.earlier_incomplete(monthly).iloc[0]["open"] == 3
    action = schedule.action_orders(wos, progress.reset_index(), True)
    assert action["wo"].tolist() == ["C"] and schedule.equipment_trends(action).iloc[0]["equipment"] == "Slurpee"
    # Repeated store/month references cannot duplicate a WO in an action list.
    repeated_schedule = pd.concat([progress.reset_index(), progress.reset_index().iloc[[0]]], ignore_index=True)
    all_open = schedule.action_orders(wos, repeated_schedule, False)
    assert all_open["wo"].is_unique and set(all_open["wo"]) == {"C", "D", "E"}


def test_schedule_heatmap_distinguishes_no_assignment_from_no_schedule():
    from src.equipment_reporting_ui import completion_band, completion_leaderboard, heat_color, heatmap_matrix

    plan = schedule.reference_schedule([
        {"store": "1", "technician": "Angel", "month": "2026-07-01"},
        {"store": "2", "technician": "Angel", "month": "2026-08-01"},
    ])
    data = prepared(item(1, "closed", tech="Angel"))
    monthly = schedule.monthly_progress(schedule.scheduled_progress(plan, data))
    matrix = heatmap_matrix(monthly, "2026 H2", "completion", ["Angel", "Berta"])
    angel = matrix.set_index("scheduled_technician").loc["Angel"]
    berta = matrix.set_index("scheduled_technician").loc["Berta"]
    assert angel["Jul 2026"] == 1
    assert angel["Aug 2026"] == "Missing data"
    assert angel["Sep 2026"] == "—"
    assert (berta == "No schedule found").all()
    assert [completion_band(value) for value in (.95, .85, .75, .69)] == ["Green", "Yellow", "Orange", "Red"]
    assert "#fed7a4" in heat_color(.75)
    assert "#f7b0aa" in heat_color(.69)
    leaderboard = completion_leaderboard(pd.DataFrame([
        {"technician": "My name", "completion": .65},
        {"technician": "Higher performer", "completion": .82},
    ]))
    assert leaderboard["technician"].tolist() == ["Higher performer", "My name"]
    assert leaderboard["completion"].tolist() == [.82, .65]


def test_dispatched_month_progress_uses_release_month_not_schedule_month():
    released = schedule.released_monthly_progress(
        prepared(item(1, "a", tech="Angel", dispatched="July"),
                 item(2, "b", tech="Angel", status=reporting.ACCEPTED, dispatched="2026-07"),
                 item(3, "c", tech="Berta", dispatched="August")),
        "2026 H2",
    )
    angel_july = released[(released["technician"].eq("Angel")) & released["release_month"].eq(date(2026, 7, 1))].iloc[0]
    assert angel_july["total"] == 2 and angel_july["closed"] == 1 and angel_july["open"] == 1
    assert angel_july["completion"] == .5
    assert schedule.release_month("August", "2026 H2") == date(2026, 8, 1)
    for label in ("Sept", "SEPT.", "Sep.", "Sept 2026", "09", "9.0", "2026-09-25"):
        assert schedule.release_month(label, "2026 H2") == date(2026, 9, 1)
    assert schedule.release_month("2025-09-01", "2026 H2") is None


def test_all_reported_store_progress_does_not_depend_on_schedule_coverage():
    data = prepared(item(1, "a", tech="Angel"), item(1, "b", tech="Berta", status=reporting.ACCEPTED),
                    item(2, "c", tech="Berta", status=reporting.WIP))
    plan = schedule.reference_schedule([{"store": "1", "technician": "Angel", "month": "2026-07-01"}])
    operational = pd.DataFrame([{"store": "1", "current_pmt": "Angel"}])
    progress = schedule.reported_store_progress(data, operational, plan).set_index("store")
    assert len(progress) == 2
    assert progress.loc["1", "total"] == 2
    assert progress.loc["1", "reported_technician"] == "Angel, Berta"
    assert pd.isna(progress.loc["2", "scheduled_month"])
    assert progress.loc["1", "assignment_mismatch"]
    aliased = schedule.reported_store_progress(data, operational, plan, {"berta": "angel"})
    assert not aliased.loc[aliased["store"].eq("1"), "assignment_mismatch"].any()
    totals = reporting.totals(data)
    assert (totals["total"], totals["eligible"], totals["closed"], totals["open"]) == (3, 3, 1, 2)
    assert totals["eligible"] == totals["closed"] + totals["open"]


def test_schedule_reconciliation_reports_missing_roster_data_and_schedule():
    plan = schedule.reference_schedule([
        {"store": "1", "technician": "Angel", "month": "2026-07-01"},
        {"store": "2", "technician": "Berta", "month": "2026-08-01"},
    ])
    reporting_frame = reporting.prepared(pd.DataFrame(parsed(item(1, "a", tech="Angel"),
                                                           item(4, "d", tech="Dora")).rows))
    operational = pd.DataFrame([
        {"store": "1", "current_pmt": "Angel"}, {"store": "2", "current_pmt": "Berta"},
        {"store": "3", "current_pmt": "Cara"},
    ])
    result = schedule.technician_reconciliation(plan, reporting_frame, operational, {"1", "2", "3"})
    states = result.set_index("technician")["reconciliation"].to_dict()
    assert states["Angel"] == "Matched"
    assert states["Berta"] == "No matching reporting data"
    assert states["Cara"] == "No schedule found for selected period"
    assert states["Dora"] == "No schedule found for selected period"


def test_equipment_population_modes_and_combined_team_metrics():
    rows = parsed(
        item(1, "a", tech="Angel", status=reporting.CLOSED, description="Slurpee Equipment PM"),
        item(1, "b", tech="Angel", status=reporting.WIP, description="Slurpee Equipment PM"),
        item(2, "c", tech="Berta", status=reporting.ACCEPTED, description="Ice Maker Equipment PM"),
        item(3, "d", tech="Berta", status=reporting.WIP, description="Ice Maker Equipment PM"),
    )
    frame = reporting.prepared(pd.DataFrame(rows.rows))
    plan = schedule.reference_schedule([
        {"store": "1", "technician": "Angel", "month": "2026-07-01"},
        {"store": "2", "technician": "Berta", "month": "2026-08-01"},
    ])
    progress = schedule.scheduled_progress(plan, frame)
    partial = schedule.equipment_population(frame, progress, "Partially completed stores only")
    scheduled = schedule.equipment_population(frame, progress, "All incomplete scheduled stores")
    all_scope = schedule.equipment_population(frame, progress, "All outstanding work orders in reporting scope")
    assert set(partial["store"]) == {"1"}
    assert set(scheduled["store"]) == {"1", "2"}
    assert set(all_scope["store"]) == {"1", "2", "3"}
    totals = schedule.equipment_totals(all_scope).set_index("equipment")
    assert totals.loc["Slurpee", "open"] == 1 and totals.loc["Slurpee", "technicians"] == 1
    assert totals.loc["Ice Maker", "open"] == 2 and totals.loc["Ice Maker", "stores"] == 2
    tech = schedule.equipment_breakdown(all_scope)
    assert set(tech.columns) >= {"assigned", "completed", "open", "completion", "open_pct"}


@pytest.fixture(scope="module")
def reference_workbook():
    location = os.getenv("EQUIPMENT_TEST_WORKBOOK")
    if not location:
        pytest.skip("Set EQUIPMENT_TEST_WORKBOOK to the reference XLSM path.")
    path = Path(location)
    payload = path.read_bytes()
    assert reporting.detect_sheets("Renamed future upload.xlsm", payload) == ["DATA"]
    return path, payload, reporting.parse_upload("Renamed future upload.xlsm", payload, "DATA")


def test_actual_workbook_reconciles(reference_workbook):
    path, payload, preview = reference_workbook
    assert preview.valid and preview.detected_cycles == ("2026 H2",)
    assert [preview.counts[key] for key in ("unique_work_orders", reporting.CLOSED, reporting.ACCEPTED, reporting.WIP,
                                           "unique_stores", "assignees", "named_asms", "director_rsm_groups")] == [
        107170, 66016, 40688, 466, 10849, 376, 26, 4,
    ]
    frame = reporting.prepared(pd.DataFrame(preview.rows))
    selected_asm = os.environ.get("EQUIPMENT_TEST_ASM")
    if not selected_asm:
        pytest.fail("Set EQUIPMENT_TEST_ASM to the reference ASM name to verify the provided team totals.")
    own = frame[frame["asm_key"].eq(reporting.person_key(selected_asm))]
    totals = reporting.totals(own)
    assert [totals[key] for key in ("total", "closed", "accepted", "wip", "open", "technicians")] == [4251, 2203, 2009, 39, 2048, 14]
    refs = schedule.read_reference(payload, path.name, "CURRENT SCHEDULE", "schedule", "2026 H2")
    region_plan = schedule.reference_schedule(refs)
    progress = schedule.scheduled_progress(region_plan, frame)
    assert len(progress) == 381
    assert progress["total_assigned"].eq(0).sum() == 96
    assert progress["total"].eq(0).sum() == 11
    assert (progress["total"].gt(0) & progress["total_assigned"].eq(0)).sum() == 85
    assert schedule.read_reference(payload, path.name, "RSM-ASM Data", "organization", "2026 H2")


@pytest.fixture
def postgres():
    url = os.getenv("EQUIPMENT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set EQUIPMENT_TEST_POSTGRES_URL to a disposable PostgreSQL database.")
    schema = "fp_equipment_test_" + uuid4().hex[:15]
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'create schema "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        storage.migrate_schema(engine, schema)
        storage.migrate_schema(engine, schema)
        with engine.connect() as connection:
            storage.require_schema(connection, schema)
        yield engine, schema
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'drop schema "{schema}" cascade'))
        admin.dispose()


def commit_import(engine, preview, scope=storage.SCOPES[0], as_of=DAY, filename="test.xlsx"):
    with Session(engine) as session, session.begin():
        return storage.save_snapshot(session, ACTOR, preview, filename, "DATA", "2026 H2", as_of, scope, "Region")


def test_postgres_snapshots_are_atomic_scoped_and_persistent(postgres):
    engine, _ = postgres
    first = parsed(item(1, "a"), item(2, "b", asm="B", status=reporting.WIP))
    first_id, created = commit_import(engine, first)
    assert created
    assert commit_import(engine, first, filename="renamed.xlsx") == (first_id, False)
    newer, created = commit_import(engine, parsed(item(1, "a"), item(2, "b", asm="B")), as_of=date(2026, 7, 18))
    assert created and newer != first_id
    partial, _ = commit_import(engine, parsed(item(1, "a")), storage.SCOPES[1], date(2026, 7, 20))
    assert partial not in (first_id, newer)
    with Session(engine) as session, session.begin():
        storage.save_reference(session, ACTOR, "organization", "2026 H2", "org.xlsx", [
            {"store": "1", "area": "East", "technician": "Angel", "asm": "A", "rsm": "North"},
            {"store": "2", "area": "West", "technician": "Berta", "asm": "B", "rsm": "North"},
        ])
    failure = parsed(item(1, "a", status=reporting.WIP), item(2, "x" * 129, asm="B"))
    with pytest.raises(DataError):
        commit_import(engine, failure, as_of=date(2026, 7, 25))
    with pytest.raises(ValueError):
        commit_import(engine, parsed(item(1, "a"), item(2, "a")))
    with Session(engine) as session:
        history = storage.snapshots(session)
        assert [row.id for row in history if row.scope_kind == storage.SCOPES[0]] == [newer, first_id]
        assert len(storage.work_orders(session, newer)) == 2
        assert sorted(storage.work_orders(session, newer)["asm"]) == ["A", "B"]
        assert [row["store"] for row in storage.reference(session, "2026 H2", "organization")] == ["1", "2"]
    engine.dispose()
    with Session(engine) as session:
        assert session.scalar(select(EquipmentSnapshot.id).where(EquipmentSnapshot.id == newer)) == newer


def test_actual_workbook_persists_to_postgres(postgres, reference_workbook, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src import equipment_reporting_ui as ui

    engine, schema = postgres
    path, payload, preview = reference_workbook
    workspace = schema.removeprefix("fp_")
    protected, _ = commit_import(engine, parsed(item(1, "PROTECTED")), filename="Existing full regional.xlsx")
    with Session(engine) as session, session.begin():
        storage.save_reference(session, ACTOR, "schedule", "2026 H2", path.name,
                               schedule.read_reference(payload, path.name, "CURRENT SCHEDULE", "schedule", "2026 H2"))
    monkeypatch.setattr(ui, "can_access_account_slug", lambda slug: slug == workspace)
    monkeypatch.setattr(ui, "current_account_schema", lambda: schema)
    monkeypatch.setattr(ui.db, "get_database_url", lambda: str(engine.url))
    monkeypatch.setattr(ui.db, "get_engine", lambda *args, **kwargs: engine)
    def open_app():
        app = AppTest.from_string(
            "from src.equipment_reporting_ui import render_equipment_reporting\nrender_equipment_reporting()",
            default_timeout=120,
        )
        app.session_state["authenticated"] = True
        app.session_state["user_id"] = int(ACTOR)
        app.session_state["account_slug"] = workspace
        return app.run()

    app = open_app()
    assert not app.exception and len(app.file_uploader) == 1
    app.file_uploader[0].set_value((path.name, payload, "application/vnd.ms-excel.sheet.macroEnabled.12")).run()
    assert not app.exception and not app.error
    assert any("DATA · Detected cycle 2026 H2" in element.value for element in app.caption)
    assert any("Multi-team snapshot" in element.value for element in app.caption)
    assert not any(box.label == "Reporting scope" for box in app.selectbox)
    app.radio[0].set_value("Import & Reports").run()
    next(button for button in app.button if button.label == "Import and Update Analytics").click().run()
    assert not app.exception and not app.error
    assert any("saved" in notice.value for notice in app.success)
    assert app.radio[0].value == "Overview"
    assert any(metric.label == "Total WOs" and metric.value == "107,170" for metric in app.metric)
    with Session(engine) as session:
        history = storage.snapshots(session)
        snapshot = next(row for row in history if row.id != protected)
        snapshot_id = snapshot.id
        assert snapshot.scope_kind == storage.SCOPES[1] and snapshot.as_of == (preview.report_date or date.today())
        assert any(row.id == protected and row.scope_kind == storage.SCOPES[0] for row in history)
    with Session(engine) as session:
        full = reporting.prepared(storage.work_orders(session, snapshot_id))
        assert len(full) == 107170 and reporting.totals(full)["open"] == 41154
        scoped = full[full["asm_key"].eq(reporting.person_key(os.environ["EQUIPMENT_TEST_ASM"]))]
        assert len(scoped) == 4251 and reporting.totals(scoped)["open"] == 2048
    def box(name):
        return next(entry for entry in app.selectbox if entry.label == name)

    expected_asm = scoped["asm"].iat[0]
    my_rsm = scoped["rsm"].iat[0]
    box("RSM").select(my_rsm).run()
    assert expected_asm in box("ASM").options
    box("ASM").select(expected_asm).run()
    assert set(box("Technician").options) == {"All", *scoped["technician"]}
    app.radio[0].set_value("Team & Technician Analysis").run()
    chosen_tech = scoped.loc[scoped["is_person"], "technician"].iat[0]
    box("Drill-down technician").select(chosen_tech).run()
    assert any("WO Number" in element.value.columns and not element.value.empty for element in app.dataframe)
    app.radio[0].set_value("Performance Comparison").run()
    assert any("ASM" in element.value and element.value["ASM"].nunique() == 26 for element in app.dataframe)
    for dimension in ("RSM", "Director"):
        box("Compare by").select(dimension).run()
        assert any(dimension in element.value and element.value[dimension].nunique() >= 3 for element in app.dataframe)
    for section in ("Schedule & Store Progress", "Incomplete Stores & Work Orders", "Import & Reports"):
        app.radio[0].set_value(section).run()
        assert app.dataframe and not app.exception and not app.error
    box("Format").select("Both")
    next(button for button in app.button if button.label == "Generate Report").click().run()
    assert not app.exception and not app.error
    assert app.session_state["equipment_generated"][1].startswith(b"PK")
    assert app.session_state["equipment_generated"][2].startswith(b"%PDF")
    reopened = open_app()
    assert any(metric.label == "Total WOs" and metric.value == "107,170" for metric in reopened.metric)


def test_report_date_and_automatic_coverage():
    assert reporting.report_date_in("2026 H2") is None
    assert reporting.report_date_in("Equipment Reporting 2026-11-30") == date(2026, 11, 30)
    assert reporting.report_date_in("Equipment Reporting 11.30.26") == date(2026, 11, 30)
    assert storage.detected_scope(parsed(item(1, "a"), item(2, "b", asm="B"))) == (storage.SCOPES[1], "uploaded teams")
    assert storage.detected_scope(parsed(item(1, "a"), item(2, "b", asm="No ASM Listed"))) == (storage.SCOPES[2], "a")


def test_preview_contract_invalidation_reparses_legacy_session_object(monkeypatch):
    from types import SimpleNamespace
    from src import equipment_reporting_ui as ui

    payload = b"workbook contents"
    stale = SimpleNamespace(rows=[], counts={}, issues=[], fingerprint="old", detected_cycles=())
    monkeypatch.setattr(ui.st, "session_state", {"equipment_import_preview": (
        (ui.PREVIEW_CONTRACT_VERSION, "workspace", __import__("hashlib").sha256(payload).hexdigest(), "report.xlsm", "DATA"),
        stale,
    )})
    expected = parsed(item(1, "a"))
    monkeypatch.setattr(ui.metrics, "parse_upload", lambda *args: expected)

    actual = ui.preview_cache("report.xlsm", payload, "workspace", "DATA")

    assert actual is expected
    assert all(hasattr(actual, name) for name in ui.PREVIEW_REQUIRED_ATTRIBUTES)


def test_historical_schedule_opt_in_is_read_only(postgres):
    engine, _ = postgres
    with Session(engine) as session, session.begin():
        session.add_all([Employee(id=1, full_name="Angel", active=True), Store(id=1, store_number="00001", active=True)])
        session.add_all([
            PMTScheduleRun(id=1, run_name="Current", cycle_start=DAY, cycle_end=date(2026, 12, 31), status="Published"),
            PMTScheduleRun(id=2, run_name="Earlier revision", cycle_start=DAY, cycle_end=date(2026, 12, 31), status="Snapshot"),
            Schedule(id=1, schedule_name="PMT", start_date=DAY, end_date=date(2026, 12, 31)),
        ])
        session.flush()
        session.add_all([
            ScheduleItem(id=1, schedule_id=1, pmt_schedule_run_id=1, employee_id=1, store_id=1, schedule_date=DAY, work_type="PMT", status="Scheduled"),
            ScheduleItem(id=2, schedule_id=1, pmt_schedule_run_id=2, employee_id=1, store_id=1, schedule_date=date(2026, 8, 1),
                         work_type="PMT", status="Scheduled", schedule_source="PMT Reconciliation Old Schedule Snapshot"),
        ])
    from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows

    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.split()[0].lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        with Session(engine) as session:
            runs = schedule.schedule_runs(session, "2026 H2")
            assert len(runs) == 2
            assert [run.status for run in runs] == ["Published", "Snapshot"]
            assert schedule.schedule_runs(session, "2026 H2", []) == []
            assert schedule.operational_stores(session, {"1"})["store"].tolist() == ["1"]
            assert get_current_active_pmt_schedule_rows(2, session=session).empty
            old = schedule.read_schedule(session, next(run for run in runs if run.id == 2), "2026 H2", [1])
            current = schedule.read_schedule(session, next(run for run in runs if run.id == 1), "2026 H2")
            assert old.iloc[0]["scheduled_month"].month == 8 and current.iloc[0]["scheduled_month"].month == 7
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert set(statements) == {"select"}


def test_workbook_and_pdf_formatting_preserve_full_details():
    from src.equipment_reporting_ui import report_tables

    rows = prepared(item(1, "a"), item(1, "b", status=reporting.WIP, description="=A1"),
                    item(2, "c", tech="Berta", status=reporting.ACCEPTED, description="Long explanation " * 45))
    plan = schedule.reference_schedule([{"store": "1", "technician": "Angel", "month": "2026-07-01"}])
    progress = schedule.scheduled_progress(plan, rows)
    tables = report_tables(rows, rows, progress, "2026 H2", reporting.Thresholds(), {})
    assert tables["Executive Summary"].iloc[0]["closed"] == 1
    assert tables["Outstanding Work Orders"]["wo"].tolist() == ["B", "C"]
    selected = {name: tables[name] for name in ("Executive Summary", "Team Performance", "Outstanding Work Orders")}
    excel = excel_report("Team Report", "2026 H2", selected)
    excel_tables = load_workbook(BytesIO(excel))
    assert excel_tables.sheetnames == list(selected)
    assert len(excel_tables["Executive Summary"]._charts) == 1
    assert len(excel_tables["Team Performance"]._charts) == 1
    assert any("Done" in str(cell.value) for cell in excel_tables["Executive Summary"][5])
    assert excel_tables["Team Performance"].freeze_panes == "A6"
    assert excel_tables["Team Performance"].conditional_formatting
    assert excel_tables["Outstanding Work Orders"]["D6"].value == "=A1"
    assert excel_tables["Outstanding Work Orders"]["D6"].data_type == "s"
    assert len(excel_tables["Outstanding Work Orders"]["D7"].value) > 600
    team_pdf = pdf_report("Team Report", "2026 H2", selected)
    assert team_pdf.startswith(b"%PDF") and len(team_pdf) > 5000
    assert pdf_report("Technician Report", "2026 H2", {"Outstanding Work Orders": tables["Outstanding Work Orders"].iloc[:1]}).startswith(b"%PDF")
    assert pdf_report("Incomplete Stores", "2026 H2", {"Incomplete Stores": tables["Incomplete Stores"]}).startswith(b"%PDF")


def test_actual_team_report_totals_and_exports(reference_workbook):
    from src.equipment_reporting_ui import TEMPLATES, report_tables

    path, payload, preview = reference_workbook
    baseline = reporting.prepared(pd.DataFrame(preview.rows))
    frame = baseline[baseline["asm_key"].eq(reporting.person_key(os.environ["EQUIPMENT_TEST_ASM"]))]
    reference = schedule.read_reference(payload, path.name, "CURRENT SCHEDULE", "schedule", "2026 H2")
    plan = schedule.reference_schedule(reference)
    progress = schedule.scheduled_progress(plan, baseline[baseline["store"].isin(plan["store"])])
    team = report_tables(frame, baseline, progress, "2026 H2", reporting.Thresholds(), {})
    template = "Team Performance Report"
    sheets = {name: team[name] for name in TEMPLATES[template]}
    workbook = load_workbook(BytesIO(excel_report(template, "2026 H2", sheets)), read_only=True)
    summary = list(workbook["Executive Summary"].values)
    assert summary[5][:3] == (4251, 2203, 2048)
    assert pdf_report(template, "2026 H2", sheets).startswith(b"%PDF")
    selected = frame.loc[frame["is_person"], "technician_key"].iat[0]
    person = frame[frame["technician_key"].eq(selected)]
    individual = report_tables(person, baseline, progress[progress["scheduled_key"].eq(selected)], "2026 H2", reporting.Thresholds(), {})
    template = "Individual Technician Action Report"
    sheets = {name: individual[name] for name in TEMPLATES[template]}
    assert sheets["Outstanding Work Orders"]["technician"].nunique() <= 1
    assert excel_report(template, "2026 H2", sheets).startswith(b"PK")
    assert pdf_report(template, "2026 H2", sheets).startswith(b"%PDF")


def test_equipment_workspace_sections_and_exports(postgres, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src import equipment_reporting_ui as ui

    engine, schema = postgres
    commit_import(engine, parsed(item(1, "a"), item(2, "b", tech="Berta", asm="B", status=reporting.WIP)))
    with Session(engine) as session, session.begin():
        storage.save_reference(session, ACTOR, "schedule", "2026 H2", "schedule.xlsx", [
            {"store": "1", "technician": "Angel", "month": "2026-07-01"},
            {"store": "2", "technician": "Berta", "month": "2026-08-01"},
            {"store": "3", "technician": "Angel", "month": "2026-08-01"},
        ])
    from src import auth
    workspace = schema.removeprefix("fp_")
    monkeypatch.delenv("FIELD_PLANNER_EQUIPMENT_GRANTS", raising=False)
    monkeypatch.setattr(auth, "init_auth_db", lambda: None)
    monkeypatch.setattr(auth, "list_app_users", lambda: [
        {"id": int(ACTOR), "account_slug": workspace},
        {"id": 900, "account_slug": "other_workspace"},
    ])
    monkeypatch.setattr(auth, "using_hosted_database", lambda: True)
    monkeypatch.setattr(ui.db, "get_database_url", lambda: str(engine.url))
    def get_authorized_engine(*args, **kwargs):
        assert kwargs["schema"] == schema
        return engine
    monkeypatch.setattr(ui.db, "get_engine", get_authorized_engine)

    def open_app(user_id=ACTOR, signed_in=True, rollup=False):
        app = AppTest.from_string(
            "from src.equipment_reporting_ui import render_equipment_reporting\nrender_equipment_reporting()",
            default_timeout=40,
        )
        app.session_state["authenticated"] = signed_in
        app.session_state["user_id"] = int(user_id)
        app.session_state["account_role"] = "Manager" if rollup else "User"
        app.session_state["manager_rollup_active"] = rollup
        app.session_state["account_slug"] = workspace if user_id == ACTOR else "other_workspace"
        app.session_state["effective_account_slug"] = workspace
        return app.run()

    denied = open_app("900")
    assert any("do not have access" in notice.value for notice in denied.info)
    assert not denied.metric and not denied.get("file_uploader")
    guest = open_app(signed_in=False)
    assert any("Sign in" in notice.value for notice in guest.info)
    rollup = open_app(rollup=True)
    assert not rollup.file_uploader and not rollup.metric
    assert any(button.label == "Open My Workspace" for button in rollup.button)
    executed = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        executed.append(statement.split()[0].lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        app = open_app()
        assert not app.exception and not app.error
        assert any(metric.label == "Total WOs" and metric.value == "2" for metric in app.metric)
        for section in ui.SECTIONS[1:]:
            app.radio[0].set_value(section).run()
            assert not app.exception, [exc.message for exc in app.exception]
            assert not app.error, [error.value for error in app.error]
        app.selectbox(key=next(box.key for box in app.selectbox if box.label == "Format")).select("Both")
        app.button(key=next(button.key for button in app.button if button.label == "Generate Report")).click().run()
        assert not app.exception and not app.error
        assert app.session_state["equipment_generated"][1][:2] == b"PK"
        assert app.session_state["equipment_generated"][2][:4] == b"%PDF"
        regional = open_app()
        assert not regional.exception and not regional.error
        assert any(metric.label == "Total WOs" and metric.value == "2" for metric in regional.metric)
        asm = next(box for box in regional.selectbox if box.label == "ASM")
        assert asm.options == ["All", "A", "B"]
        asm.select("A").run()
        technician = next(box for box in regional.selectbox if box.label == "Technician")
        assert technician.options == ["All", "Angel"]
        technician.select("Angel").run()
        regional.selectbox(key=asm.key).select("B").run()
        technician = next(box for box in regional.selectbox if box.label == "Technician")
        assert technician.value == "All" and technician.options == ["All", "Berta"]
        regional.radio[0].set_value(ui.SECTIONS[3]).run()
        assert not regional.exception and not regional.error
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert set(executed) == {"select"}


def test_equipment_reporting_streamlit_upload_sections_and_exports_sqlite(monkeypatch):
    """Exercise the actual Streamlit controls without requiring a live PG service."""
    from streamlit.testing.v1 import AppTest
    from src import equipment_reporting_ui as ui
    from src.equipment_reporting_models import EquipmentReportingBase, EquipmentSnapshot, EquipmentWorkOrder

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    EquipmentReportingBase.metadata.create_all(engine)
    monkeypatch.setattr(ui, "can_edit_current_scope", lambda: True)
    monkeypatch.setattr(ui, "authenticated_user_id", lambda: ACTOR)
    monkeypatch.setattr(ui, "effective_account_slug", lambda: "test")
    monkeypatch.setattr(ui, "can_access_account_slug", lambda slug: slug == "test")
    monkeypatch.setattr(ui, "current_account_schema", lambda: "fp_test")
    monkeypatch.setattr(ui.db, "get_database_url", lambda: str(engine.url))
    monkeypatch.setattr(ui.db, "get_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr(ui.storage, "require_schema", lambda connection, schema: None)
    monkeypatch.setattr(ui.schedule, "schedule_runs", lambda *args, **kwargs: [])
    monkeypatch.setattr(ui.schedule, "operational_stores", lambda *args, **kwargs:
                        pd.DataFrame(columns=["store_id", "store", "address", "current_pmt"]))

    def sqlite_save(session, actor, preview, filename, sheet, cycle, as_of, scope=None, label=None):
        scope, label = scope or storage.detected_scope(preview)[0], label or "uploaded teams"
        snapshot = EquipmentSnapshot(cycle=cycle, scope_kind=scope, scope_label=label, as_of=as_of,
                                     imported_by=actor, filename=filename, worksheet=sheet,
                                     fingerprint=preview.fingerprint, row_count=len(preview.rows),
                                     validation=preview.counts, status="Validated")
        session.add(snapshot)
        session.flush()
        session.execute(insert(EquipmentWorkOrder), [dict(row, snapshot_id=snapshot.id) for row in preview.rows])
        return snapshot.id, True

    monkeypatch.setattr(ui.storage, "save_snapshot", sqlite_save)
    source = BytesIO()
    second_director = list(item(200, "b", tech="Berta", asm="B", status=reporting.ACCEPTED))
    second_director[11] = "Director Two"
    pd.DataFrame([dict(zip(COLUMNS, item(100, "a", tech="Angel", asm="A"))),
                  dict(zip(COLUMNS, second_director))]).to_excel(source, index=False)
    app = AppTest.from_string("from src.equipment_reporting_ui import render_equipment_reporting\nrender_equipment_reporting()",
                              default_timeout=60)
    app.session_state["authenticated"] = True
    app.session_state["user_id"] = int(ACTOR)
    app.session_state["account_slug"] = "test"
    app.run()
    assert not app.exception and len(app.file_uploader) == 1
    app.file_uploader[0].set_value(("report.xlsx", source.getvalue(),
                                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")).run()
    assert not app.exception and not app.error
    app.radio[0].set_value("Import & Reports").run()
    next(button for button in app.button if button.label == "Import and Update Analytics").click().run()
    assert not app.exception and not app.error
    assert any(metric.label == "Total WOs" and metric.value == "2" for metric in app.metric)
    assert len(app.get("plotly_chart")) > 0
    assert any("Director" in table.value and set(table.value["Director"]) == {"Director", "Director Two"}
               for table in app.dataframe)
    with Session(engine) as session, session.begin():
        storage.save_reference(session, ACTOR, "schedule", "2026 H2", "schedule.xlsx", [
            {"store": "100", "technician": "Angel", "month": "2026-07-01"},
            {"store": "200", "technician": "Berta", "month": "2026-08-01"},
        ])
    app.radio[0].set_value("Schedule & Store Progress").run()
    app.selectbox(key=next(box.key for box in app.selectbox if box.label == "Schedule source")).select(
        "Imported schedule reference (read-only)").run()
    for section in ui.SECTIONS[1:]:
        app.radio[0].set_value(section).run()
        assert not app.exception, [error.message for error in app.exception]
        assert not app.error, [error.value for error in app.error]
        if section == "Team & Technician Analysis":
            assert any(item.value == "Completion leaderboard" for item in app.subheader)
            assert any(item.value == "Work-order volume by technician" for item in app.subheader)
            assert any(item.value == "Scheduled-store progress by technician" for item in app.subheader)
            assert any(item.label == "Graph height" for item in app.slider)
            assert len(app.get("plotly_chart")) >= 2
    app.radio[0].set_value("Schedule & Store Progress").run()
    app.selectbox(key=next(box.key for box in app.selectbox if box.label == "Heatmap mode")).select(
        "Reported Work Order Completion by Release Month").run()
    assert not app.exception and not app.error
    assert any(item.value == "Released work by technician, month, and store" for item in app.subheader)
    app.radio[0].set_value("Import & Reports").run()
    app.selectbox(key=next(box.key for box in app.selectbox if box.label == "Format")).select("Both")
    next(button for button in app.button if button.label == "Generate Report").click().run()
    assert not app.exception and not app.error
    assert app.session_state["equipment_generated"][1][:2] == b"PK"
    assert app.session_state["equipment_generated"][2][:4] == b"%PDF"
    with Session(engine) as session:
        assert len(storage.work_orders(session, storage.snapshots(session)[0].id)) == 2
    refreshed = AppTest.from_string(
        "from src.equipment_reporting_ui import render_equipment_reporting\nrender_equipment_reporting()",
        default_timeout=60,
    )
    refreshed.session_state["authenticated"] = True
    refreshed.session_state["user_id"] = int(ACTOR)
    refreshed.session_state["account_slug"] = "test"
    refreshed.run()
    assert not refreshed.exception and not refreshed.error
    assert any(metric.label == "Total WOs" and metric.value == "2" for metric in refreshed.metric)
    engine.dispose()


def test_original_work_order_analytics_upload_dashboard_and_export(postgres, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src import pm_work_order_analytics as legacy, utils

    engine, schema = postgres

    @contextmanager
    def use_workspace(*args):
        with Session(engine) as session, session.begin():
            yield session

    monkeypatch.setattr(legacy, "ensure_analytics_ready", lambda: None)
    monkeypatch.setattr(legacy, "analytics_session", use_workspace)
    monkeypatch.setattr(legacy, "workspace_key", lambda: schema)
    monkeypatch.setattr(utils, "sidebar_nav", lambda script: None)
    monkeypatch.setattr(utils, "ensure_database_or_stop", lambda: None)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages/19_PM_Work_Order_Analytics.py"))
    app.session_state["authenticated"] = True
    app.session_state["account_slug"] = schema.removeprefix("fp_")
    app.run()
    assert not app.exception and len(app.file_uploader) == 1

    source = BytesIO()
    pd.DataFrame([{"Work Order": "WO-LEGACY-1", "Status": "Closed Complete", "Store Number": "10001",
                   "PM Technician": "Example Technician", "Short Description": "PM test"}]).to_excel(source, index=False)
    app.file_uploader[0].set_value(("legacy-report.xlsx", source.getvalue(),
                                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")).run()
    assert not app.exception
    next(button for button in app.button if button.label == "Import and Compare").click().run()
    assert not app.exception and not app.error
    assert any("Baseline created" in notice.value for notice in app.success)
    assert legacy.query_snapshot_df()["work_order_id"].tolist() == ["WO-LEGACY-1"]
    assert any(tab.label == "Overview" for tab in app.tabs)
    assert any(button.proto.label == "Export Upload History" for button in app.get("download_button"))


def test_abbreviated_roster_titles_do_not_inflate_technician_capacity():
    frame = pd.DataFrame(parsed(
        item(1, "a", tech="Jordan East", status=reporting.ACCEPTED),
        item(2, "b", tech="Casey West", status=reporting.WIP),
        item(3, "c", tech="Kelly North"),
        item(4, "d", tech="Kelly North", status=reporting.ACCEPTED),
        item(5, "e", tech="Robin South", status=reporting.CANCELLED),
    ).rows)
    roles = {"jordan east": "ASM - East", "casey west": "Acting RSM (West)",
             "kelly north": "HVAC Tech", "robin south": "Technical Coordinator"}
    data = reporting.prepared(frame, roles)
    totals = reporting.totals(data)
    assert (totals["total"], totals["open"], totals["completion"]) == (5, 3, .25)
    # Four eligible orders. Only Kelly's two count toward default technician workload.
    assert (totals["technicians"], totals["workload"], totals["open_per_tech"]) == (1, 2, 1)
    assert data.assignee_class.tolist() == [
        "Management-held", "Management-held", "Field Technician", "Field Technician", "Unverified Assignee",
    ]
    expanded = reporting.totals(reporting.assignee_population(data, "Include management-held assignments"))
    assert expanded["technicians"] == 3 and expanded["completion"] == .25
