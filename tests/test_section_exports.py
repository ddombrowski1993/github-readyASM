"""Run with the same disposable PostgreSQL fixture as test_react_api_postgres."""
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from starlette.testclient import TestClient
from test_react_api_postgres import api_environment, private_postgres, react_test_url

from src import section_render
from src.react_api import create_app

ORIGIN = "https://field-planner.example.test"
PATH = "/api/workspaces/3/section-export"


def signed_in():
    return TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN})


def test_release_download(api_environment):
    with api_environment.begin() as connection:
        connection.execute(text("""
            update fp_member.equipment_reporting_work_orders
            set dispatched = case when wo = 'WO-complete' then 'January' else '2027-02' end;
            insert into fp_member.equipment_reporting_work_orders
                (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
                 raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1,'Extra '||n,'0001','0001','PM','Worker '||n,'worker '||n,true,'Area Manager','area manager',
                   'Regional Manager','Director','Accepted','Accepted','Ice Maker','','','January','','','',''
            from generate_series(1,24) n
        """))
    with signed_in() as client:
        assert client.post("/api/login", json={"identifier": "member", "password": "test-password"}).is_success
        params = {"sections": ["equipment.release"], "filters": {"snapshot": 1, "views": {
            "orders": {"q":"unselected-search-term"}}}, "format": "xlsx"}
        assert client.post(PATH.replace("/3/", "/4/"), json=params).status_code == 403
        assert client.post(PATH, json={**params, "sections": []}).status_code == 400
        response = client.post(PATH, json=params)
        assert response.is_success, response.text[:200]
        assert response.headers["X-Report-Records"] == response.headers["X-Report-Expected"] == "51"
        book = load_workbook(BytesIO(response.content))
        assert "unselected-search-term" not in str(list(book["Summary"].values))
        matrix = list(book.worksheets[1].values)
        assert len(matrix) == 26 and matrix[-1][0] == "Worker 9"
        assert matrix[1][1:4] == (1, 0, "No Reporting Data")
        assert matrix[2][1:4] == (0, "Not Assigned", "No Reporting Data")
        assert book.worksheets[1]["C2"].number_format == "0.0%"
        assert book.worksheets[2]["B2"].is_date
        response = client.post(PATH, json={**params, "format": "pdf"})
        assert response.is_success
        pdf = pytest.importorskip("pypdf").PdfReader(BytesIO(response.content))
        content = " ".join(page.extract_text() for page in pdf.pages)
        assert all(term in content for term in ("Worker 9", "100.0%", "0.0%", "Not Assigned", "No Reporting Data"))
        params["filters"]["technician"] = "Worker 8"
        selected = client.post(PATH, json=params)
        assert selected.headers["X-Report-Records"] == "2"
        assert list(load_workbook(BytesIO(selected.content)).worksheets[1].values)[1][0] == "Worker 8"
        with api_environment.begin() as connection:
            connection.execute(text("""update public.app_metadata set metadata_value='{"equipment": false}'
                                       where metadata_key='hybrid.modules'"""))
        assert client.post(PATH, json=params).status_code == 403


def test_typed_states_and_long_duration(monkeypatch):
    states = ["Not Assigned", "No Reporting Data", "Unavailable", "Incomplete GPS Information", "Not Applicable"]
    metadata = {"Audience": "Internal", "Generated": "2026-01-01 UTC"}
    reports = [{"title": "A / report", "formats": {"Store": "id", "Duration": "minutes", "Rate": "percent"},
                "rows": [{"Store": "00123", "Duration": 1800, "Rate": 0, "Note": "=1+1", "State": state}
                         for state in states]}]
    monkeypatch.setattr(section_render, "SHEET_ROWS", 3)
    book = load_workbook(BytesIO(section_render.workbook(reports, metadata)))
    assert len(book.sheetnames) == 3
    sheet = book.worksheets[1]
    assert sheet["A2"].value == "00123"
    assert sheet["B2"].value.total_seconds() == 108000
    assert sheet["D2"].data_type == "s"
    assert [row[-1] for sheet in book.worksheets[1:] for row in list(sheet.values)[1:]] == states
    pdf = pytest.importorskip("pypdf").PdfReader(BytesIO(section_render.pdf(reports, metadata)))
    content = " ".join(" ".join(page.extract_text().split()) for page in pdf.pages)
    assert all(term in content for term in [*states, "30:00:00", "0.0%"])


def test_wide_pdf_and_visuals():
    metadata = {"Audience": "Internal", "Generated": "2026-01-01 UTC"}
    row = {"Date": "2026-03-01", **{f"field_{i}":f"value-{i}" for i in range(69)}}
    report = {"title":"Daily data", "rows":[row]}
    reader = pytest.importorskip("pypdf").PdfReader
    pdf = reader(BytesIO(section_render.pdf([report], metadata)))
    content = " ".join(page.extract_text() for page in pdf.pages)
    assert len(pdf.pages) <= 2 and content.count("Row") == 12
    assert content.count("2026-03-01") == 12 and "value-68" in content
    visual = {"title":"Trend", "visual":"miles", "rows":[{"Date":"2026-02-11","Miles":0.1}]}
    matrix = {"title":"Monthly", "rows":[{"technician":str(i), "completion":i/10} for i in range(5)],
              "formats":{"completion":"percent"}}
    pdf = reader(BytesIO(section_render.pdf([visual, matrix], metadata)))
    content = " ".join(page.extract_text() for page in pdf.pages)
    assert "Reported miles by period" in content
    assert "Completion by technician" in content and "40.0%" in content


def test_section_catalog_contracts(api_environment):
    from src.section_adapters import CATALOG
    from src.bet_schema import migrate_bet_schema
    migrate_bet_schema(api_environment, "fp_member")
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
          update fp_member.equipment_reporting_work_orders set dispatched='January';
          insert into fp_member.equipment_reporting_snapshots
              (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
          values ('2027-H1','Full regional snapshot','Ohio','2027-01-30','Fixture','earlier.xlsx','Data','old',2,'{}','Validated');
          insert into fp_member.equipment_reporting_work_orders
              (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,
               director,raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
          select 2,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,
               director,raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp
          from fp_member.equipment_reporting_work_orders where snapshot_id=1;
          insert into fp_member.pm_work_order_snapshots
              (workspace_key, work_order_id, store_number, normalized_status, first_seen_at, last_seen_at,
               present_in_latest_upload, created_at, updated_at, category, pm_technician)
          select 'member','WORK-'||n, '00'||n, 'Canceled',now(),now(),true,now(),now(),'Ice','Field Technician'
          from generate_series(1,105) n;
        """)
    with signed_in() as client:
        assert client.post("/api/login", json={"identifier":"member","password":"test-password"}).is_success
        builder = {"scope":"workspace","range":"This Week","type":"Executive Summary"}
        preview = client.post("/api/workspaces/3/reports/preview", json=builder).json()
        builder["revision"] = preview["revision"]
        template = {"source":"1", "template":"Team Performance Report"}
        generated = client.get("/api/workspaces/3/equipment/1/report", params=template).json()
        template.update(snapshot=1, review=generated["review"])
        settings = {
            "builder": builder,
            "templates": template,
            "equipment": {"snapshot":1, "source":"1", "views":{
                "team":{"technician":"Field Technician", "source":"1"},
                "store":{"store":"101","mode":"all","source":"1"},
                "history":{"peer":"2"}}},
            "performance": {"snapshot":1, "employee_id":"1","start":"2027-01-01","end":"2027-01-31","schedule":"1"},
            "attendance": {"month":"2027-01"},
            "deferred": {"views":{"records":{"order":"priority"}, "completed":{"order":"notes"},
                                  "scheduled":{"start":"2027-01-01","end":"2027-01-02"}}},
            "bet": {"year":"2027", "owner":"team:1"},
            "orders": {"views":{"category":{"analysis_category":"Ice"}, "cancellations":{"repeat_threshold":"1"}}},
        }
        for group, definition in CATALOG.items():
            if group.startswith("managed_"):
                continue
            sections = [group+"."+name for name in definition["titles"]]
            if group == "templates":
                sections.extend("templates."+t["title"] for t in generated["sections"])
            if group == "builder":
                sections.extend("builder.table."+t["name"] for t in preview["tables"])
            payload = {"sections":sections, "filters":settings.get(group,{}),"format":"xlsx"}
            response = client.post(PATH,json=payload)
            assert response.is_success, (group, response.text[:500])
            book = load_workbook(BytesIO(response.content), read_only=True)
            summary = dict(list(book["Summary"].values))
            for name in definition["titles"].values():
                assert name in summary, (group,name)
            if group == "orders":
                assert len(list(book["Work Order Explorer"].values)) == 107
                assert len(list(book["Stores with repeat cancellations"[:31]].values)) == 106
                assert not any("WO-outside" in str(row) for row in book["Work Order Explorer"].values)
            if group == "performance":
                assert list(book["Equipment completion"].values)[1][1] == "Bean-to-Cup"
            book.close()
        assert client.post(PATH,json={"sections":["managed_followups.records"],"format":"pdf"}).status_code == 403
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"manager","password":"test-password"}).is_success
        for group in ("managed_followups","managed_attendance","managed_deferred"):
            response = client.post(PATH,json={"sections":[group+".records"],"format":"pdf"})
            assert response.is_success, (group,response.text[:200])


def test_section_browser(api_environment, monkeypatch, tmp_path):
    import os
    if not os.environ.get("FIELD_PLANNER_BROWSER_DIST"):
        pytest.skip("Build the production frontend to test browser downloads.")
    from test_react_api_postgres import run_browser_workflow
    with api_environment.begin() as conn:
        conn.exec_driver_sql("update fp_member.equipment_reporting_work_orders set dispatched='January'")
    path = tmp_path / "section.pdf"
    monkeypatch.setenv("FIELD_PLANNER_SECTION_PDF", str(path))
    run_browser_workflow(monkeypatch, "section_exports.cjs")
    pdf = pytest.importorskip("pypdf").PdfReader(path)
    contents = " ".join(page.extract_text() for page in pdf.pages)
    assert "50.0%" in contents and "Release details" in contents and "Reporting coverage" not in contents


def test_job_reauthorizes_after_generation(api_environment, monkeypatch):
    from threading import Event, Thread
    building, resume = Event(), Event()
    writer = section_render.workbook

    def slow(*args):
        building.set()
        assert resume.wait(timeout=15)
        return writer(*args)

    monkeypatch.setattr(section_render, "workbook", slow)
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        request = {"sections":["orders.detail"],"format":"xlsx"}
        results = []
        thread = Thread(target=lambda:results.append(client.post(PATH,json=request)))
        thread.start()
        try:
            assert building.wait(timeout=15)
            assert client.post(PATH,json=request).status_code == 409
            with api_environment.begin() as connection:
                connection.exec_driver_sql("""update public.app_metadata set metadata_value='{"Work Order Analytics": false}'
                                              where metadata_key='hybrid.modules'""")
        finally:
            resume.set()
            thread.join(timeout=15)
        assert results[0].status_code == 403
        with api_environment.begin() as connection:
            connection.exec_driver_sql("update public.app_metadata set metadata_value='{}' where metadata_key='hybrid.modules'")
        assert client.post(PATH,json=request).is_success


def test_large_section_download(api_environment):
    resource = pytest.importorskip("resource")
    import time
    with api_environment.begin() as connection:
        connection.exec_driver_sql("""
            insert into fp_member.stores(store_number,active,created_at,updated_at)
            select n::text,true,now(),now() from generate_series(1000,1499) n;
            insert into fp_member.equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            select 1,'Ice-'||n,(1000+mod(n,500))::text,(1000+mod(n,500))::text,'Ice Maker PM','Field Technician','field technician',
                   true,'Area','area','Regional','Director',state,state,'Ice Maker','','','January','','','',''
            from (select n,case when mod(n,4)=0 then 'Closed Complete' else 'Accepted' end state
                  from generate_series(1,100000) n) source
        """)
    with signed_in() as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success
        start = time.monotonic()
        result = client.post(PATH,json={"sections":["equipment.orders"], "format":"xlsx", "filters":{"snapshot":1}})
        assert result.is_success
        print("100,002 equipment orders, XLSX seconds", round(time.monotonic()-start,2),
              "bytes",len(result.content),"process peak KiB",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        book = load_workbook(BytesIO(result.content),read_only=True)
        rows = iter(book["Equipment work orders"].values)
        fields = next(rows)
        count = 0
        for row in rows:
            count += 1
        assert count == 100002
        assert row[fields.index("wo")] == "Ice-99999"
        book.close()


def test_managed_report_snapshot(api_environment):
    from types import SimpleNamespace
    from starlette.requests import Request
    from src.section_exports import snapshot_request
    from src.react_workflows import workspace_session
    request = Request(dict(type="http", app=SimpleNamespace(state=SimpleNamespace(engine=api_environment))))
    with workspace_session(api_environment, "fp_member") as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        query = text("select full_name from fp_member.employees where id=1")
        before = session.scalar(query)
        context = snapshot_request(request,session)
        with api_environment.begin() as transaction:
            transaction.execute(text("update fp_member.employees set full_name='Updated' where id=1"))
        with context.app.state.engine.connect() as connection:
            assert connection.scalar(query)==before
            assert connection.scalar(text("show transaction_read_only"))=="on"
    with api_environment.connect() as connection:
        assert connection.scalar(query)=="Updated"
