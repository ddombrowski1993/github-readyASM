"""Independent arithmetic and browser checks against a disposable organization."""
import os
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from starlette.testclient import TestClient
from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from test_gps_api import BASE, GPS, ORIGIN, HEAD, TRIP, migrate, login, ok, report, upload

from src.react_api import create_app


def save_orders(client, rows):
    book = Workbook()
    book.active.append(["Work Order", "Store Number", "Status", "Created Date", "PM Technician",
                        "Category", "Line of Service", "Actual Work Duration", "Short Description"])
    for row in rows:
        book.active.append(row)
    buffer = BytesIO()
    book.save(buffer)

    def submit(**params):
        return ok(client.post(BASE + "work-orders/import", content=buffer.getvalue(),
                              headers={"Content-Type": "application/octet-stream"},
                              params={"name": "District.xlsx", **params}))

    preview = submit()
    return preview, submit(confirm="true", digest=preview["digest"])


@pytest.fixture
def district(api_environment):
    migrate(api_environment)
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update employees set full_name=case id when 1 then 'Maya Reed' else 'Avery Bell' end;
            update stores set assigned_pmt_employee_id=1;
            insert into stores (store_number,store_name,city,active,latitude,longitude,assigned_pmt_employee_id,created_at,updated_at)
            select (101+i)::text,'Lake '||i,'Canton',true,40.1+i*.01,-82.4+i*.015,1,now(),now()
            from generate_series(1,8) i;
            update equipment_reporting_snapshots set row_count=36, filename='Winter PM.xlsx',scope_label='Lake District';
            update equipment_reporting_work_orders set technician='Maya Reed', technician_key='maya reed', dispatched='January';
            insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1,'EQ-'||i,(101+i%%9)::text,(101+i%%9)::text,'Winter PM',tech,lower(tech),true,
                'Area Manager','area manager','Regional Manager','Director',st,st,
                (array['Ice Maker','Oven','Coffee Brewer','Fountain'])[i%%4+1],'','','January','','','',''
            from (select i,case when i<=20 then 'Closed Complete' when i<=28 then 'Accepted'
                  when i<=32 then 'Work In Progress' when i=33 then 'Cancelled' else 'Other' end st,
                  case when i%%3=0 then 'Maya Reed' else 'Avery Bell' end tech from generate_series(1,34) i) v;
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client)
        rows = [[f"WO-{i}", ("00101" if i==1 else "101.0" if i<=6 else str(102+i%8)),
                 "Open" if i<=10 else "Working" if i<=14 else "Closed Complete" if i<=36 else "Cancelled",
                 f"2026-{9+i%3:02}-{1+i%25:02} 17:12:00", "Maya Reed" if i%3 else "Avery Bell",
                 ["Lighting","Cooling","Electrical","Cooling"][i%4],"Repair",30,"Check unit"]
                for i in range(1,41)]
        save_orders(client, rows)
        ok(client.post(GPS+"shared",json={"rules":{"qualifying":45}}))
        ok(client.post(GPS+"mapping",json={"kind":"vehicle","value":"004","employee_id":1,"from":"2026-11-01"}))
        trips = [TRIP.replace("Field Technician", "Maya Reed").replace("11/20",f"11/{20+i}")
                 .replace("101",str(101+i%4)) for i in range(9)]
        upload(client,"Stops.csv",(HEAD+"".join(trips)).encode())
        yield client


def test_order_import_boundaries(api_environment):
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        rows = [["A","00101","Incomplete","2026-12-31 23:59:59","Alex","Cooling","Repair","13:00"],
                ["B","101.0","Reopened","2027-01-01","Alex","Cooling","Repair",30],
                ["C","","Not completed","bad"]]
        preview, _ = save_orders(client, rows + rows[:1])
        assert preview["validation"]["duplicate_row_count"] == 1
        assert [x["normalized_status"] for x in preview["rows"][:3]] == ["Other","Open","Other"]
        scoped = ok(client.get(BASE+"work-orders?created_end=2026-12-31"))
        assert scoped["total"] == 1 and scoped["rows"][0]["duration_minutes_display"] == 780
        _, changed = save_orders(client, rows[:2])
        assert changed["changed_count"] == 1
        _, repeated = save_orders(client, rows[:2])
        assert repeated["changed_count"] == 0
        rows[0][2] = "Closed Complete"
        _, closed = save_orders(client, rows)
        assert closed["newly_closed_count"] == 1 and closed["new_count"] == 0
        def changes(run):
            return {r["event_type"] for r in ok(client.get(
                BASE+"work-orders/changes",params={"run":run["upload_run_id"]}))["rows"]}
        assert changes(closed) == {"NEWLY_COMPLETED","RECORD_RETURNED_TO_EXPORT"}
        rows[0][2] = "Reopened"
        _, reopened = save_orders(client, rows)
        assert changes(reopened) == {"REOPENED"}
        orders = BASE+"work-orders?stores=000101.0"
        assert {row["work_order_id"] for row in ok(client.get(orders))["rows"]} == {"A","B","WO-member"}
        assert ok(client.get(orders+"&presence=latest"))["total"] == 2


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"),reason="Build the React app first")
def test_analytics_walkthrough(district,monkeypatch,tmp_path):
    export = tmp_path / "orders.xlsx"
    monkeypatch.setenv("ANALYTICS_EXPORT",str(export))
    run_browser_workflow(monkeypatch,"analytics_suite.cjs",timeout=600)
    book = load_workbook(export,read_only=True)
    assert {r[0] for r in list(book["Report"].values)[1:]} == {"WO-1","WO-2","WO-4","WO-5"}
    book.close()


def assert_delivery(client, section, filters, expected, token):
    from pypdf import PdfReader

    def download(fmt):
        result = client.post(BASE+"section-export",json={
            "sections":[section],"format":fmt,"filters":filters,
        })
        assert result.is_success, result.text[:500]
        assert int(result.headers["X-Report-Records"]) == expected
        return BytesIO(result.content)

    book = load_workbook(download("xlsx"),read_only=True)
    details = list(book.worksheets[1].values)
    assert len(details) == expected + 1
    assert token in str(details)
    book.close()
    pdf = PdfReader(download("pdf"))
    assert token in " ".join(page.extract_text() for page in pdf.pages)


def test_district_arithmetic_and_downloads(district,api_environment):
    # 34 orders in the generated set plus one accepted and one closed from the base fixture.
    with api_environment.connect() as db:
        assert db.exec_driver_sql("""
            select count(*), count(*) filter(where status='Closed Complete'),
                   count(*) filter(where status in ('Accepted','Work In Progress'))
            from fp_member.equipment_reporting_work_orders where snapshot_id=1
        """).one() == (36,21,13)
        assert db.exec_driver_sql("""
            select count(*),sum(present_in_latest_upload::integer) from fp_member.pm_work_order_snapshots
            where workspace_key='member'
        """).one() == (41,40)
    equipment = ok(district.get(BASE+"equipment/1"))
    assert equipment["totals"]["completion"] == pytest.approx(21/34)
    assert equipment["open_stores"] == 9
    for name, count in [("eligible",34),("excluded",2),("open",13)]:
        items = ok(district.get(BASE+"equipment/1",params={"orders_only":1,"order_scope":name}))
        assert items["orders_total"] == count
    assert_delivery(district, "equipment.orders", {"snapshot":1,"views":{"orders":{"order_scope":"excluded"}}},2,"EQ-33")
    assert sum(row["open"] for row in equipment["summary"]["technician"]) == 13
    scope = {"order_store":"101,104", "order_scope":"open"}
    items = ok(district.get(BASE+"equipment/1",params={**scope,"orders_only":1}))
    assert {row["wo"] for row in items["orders"]} == {"WO-open","EQ-21","EQ-27","EQ-30"}
    assert_delivery(district,"equipment.orders",{"snapshot":1,"views":{"orders":scope}},4,"EQ-27")
    excluded = ok(district.get(BASE+"equipment/1?status=Cancelled"))
    assert excluded["totals"]["completion"] is None and excluded["totals"]["total"] == 1
    current = ok(district.get(BASE+"work-orders?presence=latest&size=25"))
    assert len(current["rows"]) == 25
    assert {r["status"]:r["total"] for r in current["statuses"]} == {
        "Open":10,"In Progress":4,"Completed":22,"Canceled":4,
    }
    summary = current["selection"]
    assert (summary["total"],summary["stores"],summary["outstanding"],summary["completed"]) == (40,9,14,22)
    assert summary["rankings"]["store_number"][0]["total"] == 6
    assert [row["total"] for row in summary["months"]] == [13,14,13]
    assert ok(district.get(BASE+"work-orders?presence=retained"))["total"] == 1
    filters = dict(presence="latest",stores=["101"],categories=["Cooling"],services=["Repair"],
                   normalized_status=["Open","In Progress"])
    result = ok(district.get(BASE+"work-orders",params=filters))
    assert {row["work_order_id"] for row in result["rows"]} == {"WO-1","WO-3","WO-5"}
    assert result["selection"]["outstanding"] == result["total"] == 3
    assert_delivery(district,"orders.detail",filters,3,"WO-3")
    export = district.post(BASE+"section-export",json={
        "sections":["orders.overview"],"format":"xlsx","filters":filters})
    assert export.is_success
    with BytesIO(export.content) as file:
        book = load_workbook(file,read_only=True)
        selected = next(sheet for sheet in book if "Selected orders" in sheet.title)
        header, values = list(selected.values)
        assert values[header.index("total")] == 3
        assert values[header.index("completion_rate")] == 0
        assert all("Full snapshot" not in sheet.title for sheet in book)
        book.close()
    for store in summary["rankings"]["store_number"]:
        selected = ok(district.get(BASE+"work-orders",params={"presence":"latest","stores":store["name"]}))
        assert selected["total"] == len(selected["rows"]) == store["total"]
    scope = {"start":"2026-11-20","end":"2026-11-28","employee_id":1}
    data = ok(district.post(GPS+"report",json={"filters":scope,"tables":{"gps.overview":1,"gps.store_summary":1}}))
    activity = data["tables"]["gps.overview"]["rows"][0]
    assert [activity[key] for key in ("visits","unique_stores","repeat_visits","qualifying_visits")] == [9,4,5,9]
    assert activity["store_minutes"] == activity["travel_minutes"] == 540
    assert activity["miles"] == 90 and activity["travel_percent"] == 50
    assert data["visit_scope"]["current_gaps"] == ["105","106","107","108","109"]
    returns = ok(district.post(GPS+"report",json={
        "filters":dict(scope,visit_kind="returns"),"tables":{"gps.visit_details":1,"gps.store_summary":1}}))
    assert len(returns["tables"]["gps.visit_details"]["rows"]) == 5
    assert returns["visit_scope"]["repeat_visits"] == 5
    assert returns["visit_scope"]["minutes"] == 300
    assert sum(r["elapsed_presence_minutes"] for r in returns["tables"]["gps.store_summary"]["rows"]) == 300
    selected = dict(scope,store="00101.0, 103")
    rows = report(district,selected,"gps.store_summary","gps.visit_details")
    assert sorted(r["visits"] for r in rows["gps.store_summary"]) == [2,3]
    assert len(rows["gps.visit_details"]) == 5
    assert_delivery(district,"gps.visit_details",selected,5,"Maya Reed")
    scoped = report(district, selected, "gps.overview", "gps.history")
    overall = scoped["gps.overview"][0]
    assert (overall["visits"],overall["unique_stores"],overall["repeat_visits"]) == (5,2,3)
    assert (overall["store_minutes"],overall["travel_minutes"],overall["miles_per_visit"]) == (300,540,None)
    assert scoped["gps.history"][0]["visits"] == 9
    download = district.post(BASE+"section-export",json={
        "sections":["gps.overview"],"format":"xlsx","filters":selected})
    assert download.is_success
    book = load_workbook(BytesIO(download.content),read_only=True)
    header, values = list(book.worksheets[1].values)
    assert values[header.index("Visits")] == 5
    book.close()
    assert report(district,dict(scope,duration_band="Under 15"),"gps.store_summary")["gps.store_summary"] == []


def test_repeat_cancellations_require_known_store(api_environment):
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        rows = [[str(i),store,"Closed - Cancelled","2026-10-31"] for i,store in enumerate(
            ("",None,"00103","103.00","104"))]
        save_orders(client,rows)
        result = ok(client.get(BASE+"work-orders?analysis=cancellations&repeat_threshold=2"))
        assert result["total"] == 5
        assert [(r["store_number"],r["canceled_count"]) for r in result["repeats"]] == [("103",2)]


def test_midnight_session_and_overlapping_evidence():
    from test_gps_metrics import event,calc
    # An unknown stop exactly at midnight belongs only to the second day.
    events = [event(1,1410,30),event(2,1440,None)]
    data = calc(events,end="2026-11-03",rules={"qualifying":10})
    assert [row["visits"] for row in data["gps.daily_activity"]] == [1,0]
    assert data["gps.visit_details"][0]["incomplete"]
    assert data["gps.overview"][0]["qualifying_visits"] == 0
    events = [event(1,10,40),event(2,35,45),event(3,100,10)]
    data = calc([*events,*events],rules={"qualifying":30})
    summary = data["gps.overview"][0]
    assert (summary["visits"],summary["qualifying_visits"],summary["repeat_visits"]) == (2,1,1)
    assert data["gps.store_summary"][0]["minutes"] == summary["store_minutes"] == 80


def test_source_clocks_and_ambiguous_durations(api_environment):
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as client:
        login(client)
        rows = [[str(i),"101","Open",clock,"Alex","Cooling","Repair",duration] for i,(clock,duration) in enumerate([
            ("2026-12-31T23:45:00-05:00","13:00"),("2027-01-01 00:00","10:75"),
            ("2027-01-01T00:15:00+02:00","-12"),("2027-01-03","30 mins")])]
        preview,_ = save_orders(client,rows)
        assert [r["actual_work_duration_minutes"] for r in preview["rows"]] == [780,None,None,30]
        assert ok(client.get(BASE+"work-orders?created_start=2027-01-01&created_end=2027-01-01"))["total"] == 2


def test_mixed_reporting_areas(district, api_environment):
    # Local snapshot and row IDs coincide. One order has a second, padded copy.
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            create table fp_outside.equipment_reporting_snapshots as
                select * from fp_member.equipment_reporting_snapshots;
            create table fp_outside.equipment_reporting_work_orders as
                select * from fp_member.equipment_reporting_work_orders where wo in ('WO-open','EQ-1');
            update fp_outside.equipment_reporting_work_orders set store='000101.0' where wo='WO-open';
            update fp_outside.equipment_reporting_work_orders set wo='Other-Region', asm='South' where wo='EQ-1';
        """)
    dashboard = "/api/managed-dashboard/equipment"
    area = ok(district.get(dashboard))
    assert area["totals"]["eligible"] == 34 and "South" not in str(area)
    ok(district.post("/api/login",json={"identifier":"admin","password":"test-password"}))
    combined = ok(district.get(dashboard))
    assert combined["duplicates"] == 1 and combined["conflicts"] == 0
    assert combined["totals"] == dict(total=37,eligible=35,closed=22,outstanding=13,completion=22/35)
    assert ok(district.get(dashboard,params={"asm":"South"}))["totals"]["completion"] == 1
    with api_environment.begin() as db:
        db.exec_driver_sql("update fp_outside.equipment_reporting_work_orders set store='99999' where wo='WO-open'")
    conflict = ok(district.get(dashboard))
    assert conflict["conflicts"] == 1 and conflict["totals"]["outstanding"] == 12

def test_incomplete_times_and_clock_changes():
    import pandas as pd
    from src import react_order_metrics as metrics

    assert all(pd.isna(metrics.timestamp(v)) for v in ("15:20", "now", "2027", "2027-01"))
    raw = pd.DataFrame([
        ["A", "2026-11-01 01:15-04:00", "2026-11-01 01:45-05:00"],
        ["B", "2026-11-01 01:15-04:00", "2026-11-01 01:45"],
    ], columns=["work_order_id","actual_work_start","actual_work_end"])
    data = metrics.normalize(raw, {c:c for c in raw.columns})
    assert data.actual_work_duration_minutes.iloc[0] == 90
    assert pd.isna(data.actual_work_duration_minutes.iloc[1])
    row = data.iloc[1].to_dict()
    assert metrics.display_minutes(dict(row, duration_status="Missing Duration")) is None


def test_filtered_overlap_keeps_clock_and_session_time_distinct():
    from datetime import date
    from zoneinfo import ZoneInfo
    from test_gps_metrics import event, calc, DATE
    from src.gps_reports import filter_visits

    # Same person, two vehicles, one half-hour of overlap.
    events = [event(1, 60, 60), event(2, 90, 60, vehicle="Car")]
    data = calc(events, rules={"qualifying":30})
    day = date.fromisoformat(DATE)
    filter_visits(data, {"visit_kind":"qualifying"}, {"qualifying":30}, events, day, day, ZoneInfo("UTC"))
    assert data["gps.overview"][0]["store_minutes"] == 90
    assert data["gps.store_summary"][0]["elapsed_presence_minutes"] == 90
    assert data["gps.store_summary"][0]["minutes"] == 120
