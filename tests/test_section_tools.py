"""Disposable PostgreSQL adapter and actual workbook checks for the shared tool catalog."""
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from test_react_api_postgres import (api_environment, private_postgres, react_test_url,
                                     isolated_weather_cache, seed_weather_provider)
from test_section_exports import PATH, signed_in
from src.section_tools import CATALOG


def download(client, group, filters, keys=None, fmt="xlsx"):
    ids = [group+"."+k for k in keys or CATALOG[group]["sections"]]
    result = client.post(PATH, json={"filters":filters,"sections":ids,"format":fmt})
    assert result.is_success, (group, result.status_code, result.text[:300])
    if fmt=="pdf":
        assert result.content.startswith(b"%PDF")
        return
    book = load_workbook(BytesIO(result.content))
    assert len(book.worksheets) >= len(ids)+1
    assert int(result.headers["X-Report-Records"]) == sum(
        sheet.max_row-1 for sheet in book.worksheets[1:] if sheet["A2"].value != "No matching records")
    return book


@pytest.mark.usefixtures("isolated_weather_cache")
def test_dashboard_sections(api_environment,monkeypatch):
    seed_weather_provider(api_environment,monkeypatch)
    with api_environment.begin() as conn:
        conn.execute(text("""
            INSERT INTO fp_member.followups(issue_title,status,created_at,updated_at)
            SELECT 'Queue ' || i::text,'Open',now(),now() FROM generate_series(1,40) i;
        """))
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        filters = {"views":{"pmt":{"month":"2027-01","scope":"current"},"equipment":{"snapshot":1}}}
        book = download(client,"dashboard",filters)
        assert any(sheet.max_row == 43 for sheet in book.worksheets[1:])
        book = download(client,"dashboard",{"views":{"open":{"q":"Queue 39"}}},["open"])
        assert book.worksheets[1].max_row == 2
        download(client,"dashboard",{},["coverage","field","open"],"pdf")
        with api_environment.begin() as conn:
            conn.execute(text("""UPDATE public.app_metadata SET metadata_value='{"Areas & Maps": false}'
                                WHERE metadata_key='hybrid.modules'"""))
        assert client.post(PATH,json={"filters":{},"sections":["dashboard.coverage"],"format":"pdf"}).status_code==403


@pytest.mark.usefixtures("isolated_weather_cache")
def test_weather_sections(api_environment,monkeypatch):
    seed_weather_provider(api_environment,monkeypatch)
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        scope = {"city":"Fixture Columbus, Ohio","scope":"workspace","hourly":True,
                 "start":"2026-12-04","end":"2026-12-04"}
        book = download(client,"weather",scope)
        assert book.worksheets[-1].max_row == 3
        assert client.post(PATH,json={"filters":{"scope":"managed"},"sections":["weather.daily"],"format":"pdf"}).status_code==403


def test_maps_and_additional_tools(api_environment):
    with api_environment.begin() as conn:
        conn.execute(text("""
            UPDATE fp_member.employees SET home_address='Private address' WHERE id=1;
            INSERT INTO fp_member.stores(store_number,store_name,service_type,active,created_at,updated_at)
            SELECT '00' || n::text,'Sample','Standard',true,now(),now() FROM generate_series(1000,1035) n
        """))
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        book = download(client,"maps",{"service":"pmt"})
        cells = [v for sheet in book.worksheets for row in sheet.values for v in row]
        assert "001035" in cells and "Private address" not in cells
        assert any(sheet.max_row==38 for sheet in book.worksheets)
        path = "/api/workspaces/3/stores/1"
        version = client.get(path).json()["updated_at"]
        assert client.patch(path, json={"version":version,"store_types":["Restaurant","Truck Stop"]}).is_success
        book = download(client,"maps",{"requiredTypes":["Restaurant","Truck Stop"]},["mapped"])
        assert "Restaurant, Truck Stop" in [v for row in book.worksheets[1].values for v in row]
        book = download(client,"maps",{"requiredTypes":["Restaurant","Turnpike"]},["mapped"])
        assert book.worksheets[1]["A2"].value == "No matching records"
        book = download(client,"maps",{"service":"pmt","category":"missing","q":"1035"},["overview"])
        assert book.worksheets[1].max_row == 2
        download(client,"maps",{"service":"bet"},["summary","coverage","unassigned","layer"],"pdf")
        for group,keys in (("visits",["year","list"]),("landscaping",["assignments","vendors"])):
            book = download(client,group,{},keys)
            assert any(sheet.max_row==38 for sheet in book.worksheets)
        for group in ("managed_map","managed_visits","manager"):
            section = next(iter(CATALOG[group]["sections"]))
            assert client.post(PATH,json={"filters":{},"sections":[group+"."+section],"format":"pdf"}).status_code==403


def test_managed_tools(api_environment):
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"manager","password":"test-password"}).is_success
        download(client,"manager",{"manager":"","views":{"trend":{"month":"2027-01"}}})
        download(client,"managed_visits",{})
        book = download(client,"managed_map",{"service":"bet"})
        assert book.worksheets[1].max_row==2
        assert client.post(PATH,json={"filters":{"manager":"9999"},"sections":["manager.operations"],"format":"pdf"}).status_code==403


def test_tool_export_browser(api_environment,monkeypatch):
    import os
    from test_react_api_postgres import run_browser_workflow

    if not os.getenv("FIELD_PLANNER_BROWSER_DIST"):
        pytest.skip("Requires a production React build and Playwright Chromium")
    run_browser_workflow(monkeypatch,"section_tools.cjs")


def test_pmt_month_deadline(api_environment, monkeypatch):
    from datetime import date

    class Today(date):
        @classmethod
        def today(cls):
            return as_of

    monkeypatch.setattr("src.react_workflows.date", Today)
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path to fp_member;
            update schedule_items set schedule_source='Imported · Month only' where id=1;
            insert into stores(store_number,active,assigned_pmt_employee_id,created_at,updated_at)
            values ('202',true,1,now(),now()), ('303',true,1,now(),now());
            insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,
                status,schedule_mode,created_at,updated_at)
            values ('Monthly','2027-01-01','2027-06-30',6,10,'Published','Monthly store list only',now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-01-11',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2027-01-04',1,3,1,3,'PMT','Scheduled',false,now(),now());
        """)
    as_of = Today(2027, 1, 31)
    with signed_in() as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        for as_of, expected in [(as_of, ["2027-01-11"]), (Today(2027, 2, 1), ["2027-01"]*2 + ["2027-01-11"])]:
            for scope in ("current", "original"):
                url = "/api/workspaces/3/dashboard/pmt?month=2027-01&scope=" + scope
                summary = client.get(url).json()
                assert summary["technicians"][0]["overdue"] == summary["trend"][0]["overdue"] == len(expected)
                detail = client.get(url + "&stops=overdue").json()
                assert detail["total"] == len(expected)
                assert sorted(row["schedule_date"] for row in detail["rows"]) == expected
            view = {"month":"2027-01","scope":"current","stops":"overdue"}
            book = download(client, "dashboard", {"views":{"stop_detail":view}}, ["stop_detail"])
            rows = list(book.worksheets[1].values)
            assert len(rows) == len(expected)+1
            dates = [value for row in rows[1:] for value in row if str(value).startswith("2027-")]
            assert sorted(str(value)[:10] for value in dates) == expected
