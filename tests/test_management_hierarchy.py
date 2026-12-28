"""Cross-check nested, independently authenticated managers on disposable PostgreSQL."""
import csv
import json
import os
from datetime import date, timedelta
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader
from sqlalchemy import text
from test_react_api_postgres import (
    Base, EquipmentReportingBase, api_environment, private_postgres, react_test_url, run_browser_workflow,
)

PARENTS = {10: None, 20: None, 11: 10, 12: 10, 21: 20, 22: 20,
           101: 11, 102: 11, 103: 12, 104: 12, 105: 21, 106: 21, 107: 22, 108: 22}
ORIGIN = "https://field-planner.example.test"


def populate(db, area):
    # Re-use the same local primary keys across areas. Each schedule has a different denominator.
    n = area - 100
    db.exec_driver_sql(f"""
        insert into teams (team_name, team_type, active, created_at, updated_at)
        values ('Lake {area}', 'Brand Enhancement', true, now(), now());
        insert into employees (employee_number,full_name,role,team_id,active,created_at,updated_at)
        select 'T{area}-'||i, (array['Alex Reed','Blair Fox','Casey Park','Dana Green','Ellis Ray','Fin Lee'])[i],
               case when i<=3 then 'PMT' when i=4 then 'Calibration' else 'Brand Enhancement' end,
               case when i>4 then 1 end,true,now(),now() from generate_series(1,6) i;
        insert into stores (store_number,store_name,address,city,state,latitude,longitude,active,
                            assigned_pmt_employee_id,assigned_calibration_employee_id,assigned_brand_team_id,
                            created_at,updated_at)
        select ({area}00+i)::text, 'Station '||i,i||' Fictional Way','Lake '||{area},'OH',
               40+{n}*0.14+i/1000.0,-82+i/110.0,true,1+mod(i-1,3),4,1,now(),now()
        from generate_series(1,60) i;
        insert into schedules (schedule_name,start_date,end_date,created_at,updated_at)
        values ('Active',current_date,current_date+30,now(),now());
        insert into pmt_schedule_runs (run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
        select s,current_date,current_date+30,1,10,s,now(),now() from unnest(array['Published','Draft','Archived']) s;
        insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                                    work_type,status,rain_delay,created_at,updated_at)
        select 1,current_date,i,i,1+mod(i-1,3),1,'PMT',case when i<={n} then 'Completed' else 'Scheduled' end,
               false,now(),now() from generate_series(1,{10+n}) i;
        insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,team_id,pmt_schedule_run_id,
                                    work_type,status,rain_delay,created_at,updated_at)
        select 1,current_date,i,i,emp,team,run,kind,st,false,now(),now() from (values
          (21,1,null,2,'PMT','Completed'),(22,1,null,3,'PMT','Completed'),(23,1,null,1,'PMT','Archived'),
          (24,1,null,1,'PMT','Transferred'),(25,4,null,null,'Calibration','Scheduled'),
          (26,4,null,null,'Calibration','Completed'),(27,null,1,null,'Brand Enhancement','Completed'),
          (28,null,1,null,'Brand Enhancement','Scheduled'),(29,null,1,null,'Brand Enhancement','Scheduled')
        ) v(i,emp,team,run,kind,st);
        insert into pmt_schedule_backlog
          (pmt_schedule_run_id,employee_id,store_id,cycle_start,status,created_at,updated_at)
        select r,1,i,current_date,s,now(),now() from (values
          (1,31,'Carryover'),(1,32,'Not Scheduled'),(1,33,'Overdue'),(2,34,'Overdue'),(3,35,'Carryover')) v(r,i,s);
        insert into site_visits (store_id, visit_date, scheduled_date, status, visit_type, created_at, updated_at)
        values (1,current_date,null,'Completed','Site Visit',now(),now()),
               (2,null,current_date,'Planned','Site Visit',now(),now());
        insert into deferred_work_orders (work_order_number,title,status,store_id,date_created,work_order_type,created_at,updated_at)
        values ('D-{area}','Lighting','Available',5,current_date,'Lighting',now(),now());
        insert into followups (issue_title,status,due_date,created_at,updated_at)
        values ('Check filters {area}','Open',current_date-1,now(),now());
        insert into equipment_reporting_snapshots
            (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
        values ('2027-H1','Full regional snapshot','Lake {area}',current_date,'Fixture','example.xlsx','Data','abc',10,'{{}}','Validated');
        insert into equipment_reporting_work_orders
            (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,rsm,director,
             raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
        select 1,'EQ{area}-'||i,({area}00+i)::text,({area}00+i)::text,'PM','Alex Reed','alex reed',true,
               'Area {area}','area {area}','Region {PARENTS[area]}','Director {PARENTS[PARENTS[area]]}',
               st,st,'Oven','','','','','','',''
        from (select i, case when i<={n} then 'Closed Complete' else 'Accepted' end st from generate_series(1,10) i) v;
    """)


@pytest.fixture
def organization(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("alter table public.app_users add column updated_at timestamp")
        db.exec_driver_sql(Path("database_migrations/asm_store_transfers.sql").read_text())
        for uid, parent in PARENTS.items():
            role = "User" if uid >= 100 else "Manager"
            name = "Area" if uid >= 100 else "Region" if parent else "Director"
            db.execute(text("""
                insert into public.app_users
                    (id,username,email,first_name,last_name,account_slug,account_role,manager_user_id,active,password_hash)
                select :uid,:slug,:email,:name,:last,:slug,:role,:parent,1,password_hash
                from public.app_users where id=3
            """), dict(uid=uid, slug=f"lake{uid}", email=f"lake{uid}@example.test", name=name,
                       last=str(uid), role=role, parent=parent))
            db.exec_driver_sql(f"create schema fp_lake{uid}; set local search_path to fp_lake{uid}")
            Base.metadata.create_all(db)
            EquipmentReportingBase.metadata.create_all(db)
            db.exec_driver_sql("create table undo_snapshots (like fp_member.undo_snapshots including constraints); alter table undo_snapshots alter column id add generated by default as identity")
            if role == "User":
                populate(db, uid)
                db.exec_driver_sql(f"insert into public.fp_asm_members values ({uid},'Lake {PARENTS[parent]}')")
        db.exec_driver_sql("select setval('public.app_users_id_seq',108)")
    return api_environment


def login(client, uid):
    res = client.post("/api/login", json={"identifier": f"lake{uid}", "password": "test-password"})
    assert res.is_success, res.text


def get(client, path, **params):
    res = client.get("/api/managed-" + path, params=params)
    assert res.is_success, (path, res.status_code, res.text[:250])
    return res.json()


def client_for_test():
    from starlette.testclient import TestClient
    from src.react_api import create_app
    return TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN})


def transfer(client, uid, operation, **params):
    login(client, uid)
    url = f"/api/workspaces/{uid}/stores/territory"
    body = dict(action="handoff", operation=operation, **params)
    res = client.post(url,json=body)
    assert res.is_success, res.text
    res = client.post(url,json=dict(body,review=res.json()["review"],confirm=True))
    assert res.is_success, res.text
    return res.json()["batch"]


@pytest.mark.skipif(not os.environ.get("FIELD_PLANNER_BROWSER_DIST"), reason="Build the React test app first")
def test_nested_management_browser(organization, monkeypatch, tmp_path):
    report = tmp_path / "region.xlsx"
    monkeypatch.setenv("ORG_REPORT", str(report))
    run_browser_workflow(monkeypatch, "management_hierarchy.cjs")
    book = load_workbook(report, read_only=True)
    assert dict(book["Summary"].values)["Active Stores"] == 120
    assert {r[1] for r in list(book["Manager Summary"].values)[1:]} == {"Area 101", "Area 102"}
    book.close()
    with organization.begin() as db:
        for area in (101, 103):
            assert db.exec_driver_sql(f"select employee_id,status,event_type from fp_lake{area}.calloff_pto").one() == (1, "Approved", "PTO")



def report(client, uid, fmt="preview", *, params=None, kind="Manager Roll-Up", **body):
    response = client.post(f"/api/workspaces/{uid}/reports/{fmt}", params=params,
                           json=dict(scope="managed", type=kind, **body))
    assert response.is_success, (response.status_code, response.text[:250])
    return response.json() if fmt == "preview" else response.content


def check_exports(client, preview):
    # The manager report includes two empty intermediate manager workspaces.
    def download(fmt):
        return report(client, 10, fmt, revision=preview["revision"])

    csv_rows = list(csv.DictReader(StringIO(download("csv").decode("utf-8-sig"))))
    assert len(csv_rows) == 6
    assert sum(int(r["Active Stores"]) for r in csv_rows) == 240
    assert {r["Managed Area"] for r in csv_rows if r["Roll-Up Manager"] == "Region 11"} == {
        "Area 101", "Area 102", "Region 11"}
    book = load_workbook(BytesIO(download("xlsx")), read_only=True)
    summary = dict(book["Summary"].values)
    assert int(summary["Scheduled Items"]) == 70 and float(summary["PMT Month Progress"]) == 20
    schedules = list(book["Schedules By Manager"].values)[1:]
    assert sum(r[-1] for r in schedules if r[2] == "PMT" and r[3] == "Completed") == 10
    assert sum(r[-1] for r in schedules if r[0] == "Region 11") == 33
    assert {r[2] for r in list(book["Deferred WOs By Manager And Typ"].values)[1:]} == {"Lighting"}
    book.close()
    text = " ".join(page.extract_text() for page in PdfReader(BytesIO(download("pdf"))).pages)
    assert "Schedules By Manager - Region 11" in text and "Schedules By Manager - Region 12" in text
    assert "Area 104" in text and "Area 105" not in text and "Lighting" in text
    assert "25.7%" in text
    # Individual names must resolve uniquely. Never select a random local employee ID.
    assert client.post("/api/workspaces/10/reports/preview", json={
        "scope": "managed", "type": "Individual Performance", "employee": "Alex Reed"}).status_code == 400


def check_tree(client, uid, areas):
    login(client, uid)
    size = len(areas)
    done = sum(area - 100 for area in areas)
    planned = size * 10 + done
    dashboard = get(client, "dashboard")
    assert not dashboard["unavailable"]
    expected = {
        "Active Stores": size*60, "Active Employees": size*6, "Employees Off Today": size,
        "PMT Scheduled This Month": planned, "PMT Completed This Month": done,
        "PMT Remaining This Month": 10*size, "PMT Month Progress": round(done / planned * 100, 1),
        "Brand Completed This Week": size, "Brand Remaining This Week": 2*size,
        "Calibration Completed This Week": size, "Calibration Remaining This Week": size,
        "PMT Carryover Stores": size, "PMT Overdue Stores": size, "PMT Stores Not Scheduled": 60*size-planned,
        "Deferred WOs Available": size, "Open Follow-Ups": size, "Overdue Follow-Ups": size,
    }
    assert expected.items() <= dashboard["totals"].items()
    assert dashboard["distinct"]["off"] == size
    assert {int(r["id"]) for r in dashboard["rows"] if r["Active Stores"]} == set(areas)
    for r in dashboard["rows"]:
        if r["Active Stores"]:
            area = int(r["id"])
            assert r["PMT Completed This Month"] == area - 100
            assert r["Roll-Up Manager"] == (f"Region {PARENTS[area]}" if uid in (10, 20) else f"Area {area}")
    attendance = get(client, "attendance")["totals"]
    assert (attendance["active_off_today"], attendance["call_off"], attendance["pto"]) == (size, size//2, size//2)
    assert get(client, "employees")["totals"]["pmt"] == 3*size
    assert get(client, "stores")["total"] == 60*size
    expected_numbers = {str(a*100+i) for a in areas for i in range(1,61)}
    for service, assignment in [("pmt","pmt_technician"), ("bet","brand_team"), ("calibration","calibration_technician")]:
        rows = get(client, "map", service=service, status="assigned")["rows"]
        assert len(rows) == len(expected_numbers)
        assert {r["store_number"] for r in rows if r[assignment]} == expected_numbers
    assert get(client, "dashboard/pmt")["trend"][0]["scheduled"] == planned
    assert get(client, "pmt-runs")["total"] == 3*size  # History deliberately includes all three statuses.
    schedule = get(client, "schedules")
    assert schedule["total"] == planned + 5*size
    assert schedule["totals"]["completed"] == done + 2*size
    for service, key, left in [("Brand Enhancement","brand",2), ("Calibration","calibration",1)]:
        totals = get(client, "schedules", work_type=service)["totals"][key]
        assert (totals["completed"],totals["remaining"]) == (size,left*size)
    eq = get(client,"dashboard/equipment")
    assert eq["totals"] == {"closed":done, "outstanding":size*10-done, "eligible":10*size,
                            "total":10*size, "completion":done/(10*size)}
    assert {s["workspace"] for s in eq["sources"]} == set(map(str, areas))
    assert get(client,"deferred")["totals"]["available"] == size
    assert get(client,"followups")["totals"]["overdue"] == size
    visits = get(client,"site-visits")["totals"]
    assert (visits["active_stores"],visits["completed"],visits["planned"]) == (60*size,size,size)
    preview = report(client, uid)
    assert expected.items() <= preview["summary"].items()
    assert preview["summary"]["Completion Rate"] == f"{(done+2*size)/(planned+5*size):.1%}"
    if uid == 10:
        check_exports(client,preview)


def test_organization(organization):
    with client_for_test() as client:
        for area in range(101, 109):
            login(client, area)
            response = client.post(f"/api/workspaces/{area}/attendance", json={
                "employee_id": 1, "event_type": "Call Off" if area % 2 else "PTO",
                "event_date": date.today().isoformat(), "status": "Approved"})
            assert response.is_success, response.text
        with organization.connect() as db:
            for area in range(101,109):
                assert db.exec_driver_sql(f"""
                    select count(*), count(*) filter (where i.status='Completed')
                    from fp_lake{area}.schedule_items i join fp_lake{area}.pmt_schedule_runs r
                    on r.id=i.pmt_schedule_run_id where r.status='Published' and i.status in ('Completed','Scheduled')
                """).one() == (area-90, area-100)
                assert db.exec_driver_sql(f"select count(*) from fp_lake{area}.calloff_pto").scalar() == 1
        for uid, areas in [(10,[101,102,103,104]), (11,[101,102]), (12,[103,104]),
                           (20,[105,106,107,108]), (21,[105,106]), (22,[107,108])]:
            check_tree(client, uid, areas)
        login(client, 10)
        assert report(client,10,params={"reporting_manager":11})["summary"]["Scheduled Items"] == 33
        assert get(client,"dashboard",manager=12)["totals"]["PMT Scheduled This Month"] == 27
        assert get(client,"dashboard/equipment",manager=11,asm="Area 103")["totals"]["total"] == 0
        assert get(client,"schedules",reporting_manager=12,work_type="PMT")["total"] == 27


def test_handoff_and_label_collisions(organization):
    with client_for_test() as client:
        offer = transfer(client, 101, "transfer", ids=[1], recipient=103, retain=False)
        login(client, 11)
        assert get(client, "dashboard")["distinct"]["stores"] == 120
        transfer(client, 103, "accept", batch=offer)
        for uid, count, stops in [(10,240,50), (11,119,23), (12,121,27), (20,240,66)]:
            login(client, uid)
            dash = get(client, "dashboard")
            assert dash["totals"]["Active Stores"] == dash["distinct"]["stores"] == count
            assert dash["totals"]["PMT Scheduled This Month"] == stops
            points = get(client, "map")["rows"]
            assert len(points) == count
            assert [r["Managed Area"] for r in points if r["store_number"] == "10101"] == (
                ["Area 103"] if uid in (10,12) else [])
        with organization.begin() as db:
            assert db.exec_driver_sql("""
                select s.active,i.status,v.status from fp_lake101.stores s
                join fp_lake101.schedule_items i on i.store_id=s.id
                join fp_lake101.site_visits v on v.store_id=s.id where s.id=1
            """).one() == (False, "Completed", "Completed")
            # Same store with spreadsheet formatting, new visit, and namesake ASMs.
            db.exec_driver_sql("""
                update fp_lake103.stores set store_number='010101.0' where store_number='10101';
                insert into fp_lake103.schedule_items
                  (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                   work_type,status,rain_delay,created_at,updated_at)
                select 1,current_date,61,id,1,1,'PMT','Scheduled',false,now(),now()
                from fp_lake103.stores where store_number='010101.0';
                update public.app_users set last_name='101' where id=102;
            """)
        login(client, 10)
        month, = get(client, "dashboard/pmt")["trend"]
        assert (month["scheduled"], month["completed"], month["visits"], month["mixed"]) == (50,10,51,1)
        assert get(client, "schedules")["totals"]["areas"] == get(client, "map")["totals"]["areas"] == 4
        assert get(client, "map", owner="Area 101 · #102")["total"] == 60
        stores = next(t for t in report(client,10)["tables"] if t["name"] == "Stores By Manager")
        assert sorted(r["Store Count"] for r in stores["rows"]) == [59,60,60,61]
        # Simulate a legacy overlap without altering the ownership workflow.
        with organization.begin() as db:
            db.exec_driver_sql("update fp_lake102.stores set store_number='10301.0' where store_number='10201'")
        dash = get(client, "dashboard")
        assert dash["distinct"]["stores"] == 239 and dash["totals"]["Active Stores"] == 240


def test_claim_changes_in_live_sessions(organization):
    with client_for_test() as west, client_for_test() as east, client_for_test() as director:
        login(west, 11)
        login(east, 21)
        login(director, 10)
        assert west.get("/api/workspaces/101/dashboard").is_success
        assert east.get("/api/workspaces/101/dashboard").status_code == 403
        old = report(director, 10)
        claim = "/api/employee-claims/101"
        assert east.post(claim, json={"action":"claim"}).status_code == 409
        assert west.post(claim, json={"action":"release"}).is_success
        assert east.post(claim, json={"action":"claim"}).is_success
        assert east.get("/api/workspaces/101/dashboard").is_success
        assert get(east, "dashboard")["distinct"]["stores"] == 180
        for caller, count in [(west,60),(director,180)]:
            assert caller.get("/api/workspaces/101/dashboard").status_code == 403
            assert get(caller, "dashboard")["distinct"]["stores"] == count
            assert get(caller, "dashboard/equipment", asm="Area 101")["totals"]["total"] == 0
            assert get(caller, "map", owner="Area 101")["total"] == 0
            assert "Area 101" not in caller.get("/api/managed-employees?format=csv").text
            for endpoint in ("stores","schedules","map","attendance","employees","pmt-runs","followups",
                             "site-visits","deferred","dashboard/pmt"):
                assert caller.get(f"/api/managed-{endpoint}?reporting_manager=21").status_code == 403
            for path in ("dashboard","dashboard/equipment"):
                assert caller.get(f"/api/managed-{path}?manager=21").status_code == 403
        assert director.post("/api/workspaces/10/reports/xlsx", json={
            "scope":"managed","type":"Manager Roll-Up","revision":old["revision"]}).status_code == 409
        assert director.post("/api/workspaces/10/reports/preview?reporting_manager=21", json={
            "scope":"managed","type":"Manager Roll-Up"}).status_code == 403
        login(director, 20)
        assert get(director, "dashboard")["distinct"]["stores"] == 300
        login(west, 101)
        for path in ["managed-dashboard","managed-employees","managed-attendance","settings/managed-summary"]:
            assert west.get("/api/" + path).status_code == 403
        assert west.get("/api/workspaces/102/dashboard").status_code == 403


def submit(client, url, data, params, **headers):
    res = client.post(url, params=params, content=data, headers={"Content-Type":"application/octet-stream", **headers})
    assert res.is_success, (url, res.text[:300])
    return res.json()


def workbook(*rows):
    result = BytesIO()
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(result)
    return result.getvalue()


def test_imports_and_coverage(organization, monkeypatch):
    from test_gps_storage import HEAD, TRIP
    from src import react_snow

    with organization.begin() as db:
        db.execute(text(Path("database_migrations/gps.sql").read_text()))
        db.exec_driver_sql("""
            update fp_lake101.schedule_items set status='Scheduled' where pmt_schedule_run_id in (2,3);
            update fp_lake101.stores set latitude=95 where id=60;
        """)
    # Exercise the real weather streaming and access paths without external provider calls.
    monkeypatch.setattr(react_snow, "_forecast", lambda p, now, days: {"alerts": [{"snow":3}]})
    with client_for_test() as client:
        for n in [101,102,103,105]:
            login(client,n)
            base = f"/api/workspaces/{n}/"
            payload = workbook(["Work Order","Status","Store Number"], [f"HU-{n}", "Open", f"{n}01"])
            params = {"name":"example.xlsx"}
            url = base+"work-orders/import"
            review = submit(client,url,payload,params)
            assert submit(client,url,payload,dict(params,confirm="true",digest=review["digest"]))["baseline"]

            url = base+"reports/weekly-pm"
            payload = workbook(["Tech Name", "Work Order #", "Store", "Status", "Age", "Equipment"],
                               ["Alex Reed", f"PM-{n}", f"{n}01", "Closed" if n == 101 else "Open", "4", "Coffee PM"])
            params = {"name":"week.xlsx", "week":"2027-01-15"}
            review = submit(client,url,payload,params)
            assert review["matched"] == 1
            submit(client,url,payload,dict(params,confirm="true",review=review["review"],mapping=json.dumps(review["mapping"])))

            url = base+"equipment/import"
            payload = ("7-11 ID,Work Order,WO Description,Assigned Tech,ASM,RSM,Director,Functional Status\n"
                       f"{n}01,50{n},2027 1st half bean-to-cup PM,Alex Reed,Area {n},Region {PARENTS[n]},"
                       f"Director {PARENTS[PARENTS[n]]},Accepted\n").encode()
            review = submit(client,url,payload,{"name":"eq.csv"})
            params = dict(name="eq.csv",sheet="CSV",confirm="true",digest=review["digest"],date="2027-02-12",cycle="2027 H1")
            assert submit(client,url,payload,params)["created"]

            # The GPS upload is manager-only, even when the owner has other import privileges.
            payload = (HEAD + TRIP.replace("Field Technician","Alex Reed").replace(",101\n",f",{n}01\n")
                       .replace(",10,Base",f",{n-90},Base")).encode()
            url = base+"gps/upload"
            params = {"name":"Trip.csv"}
            config = {"profile":{"distance":"mi"}}
            headers = {"X-GPS-Profile":json.dumps(config)}
            assert client.post(url,params=params,content=payload,headers={
                "Content-Type":"application/octet-stream",**headers}).status_code == 403
            login(client, PARENTS[n])
            config["confirm"] = submit(client,url,payload,params,**headers)["token"]
            submit(client,url,payload,params,**{"X-GPS-Profile":json.dumps(config)})

        for uid, expected in [(11,{101:11,102:12}), (10,{101:11,102:12,103:13})]:
            login(client,uid)
            accounts = client.get("/api/settings/managed-summary").json()["rows"]
            assert next(r for r in accounts if r["id"] == 101)["open_stops"] == 13
            assert get(client,"map",status="missing")["total"] == get(client,"stores",setup="missing")["total"] == 1
            assert get(client,"dashboard")["distinct"]["missing"] == 1
            assert report(client,uid)["summary"]["Missing Coordinates"] == 1
            pm = report(client,uid,kind="PM Completion",report_week="2027-01-15")["summary"]
            assert (pm["PM Rows"],pm["PM Completed"],pm["PM Open"]) == (len(expected),1,len(expected)-1)
            assert pm["PMT Carryover / Not Scheduled"] == (6 if uid == 11 else 12)
            eq = get(client,"dashboard/equipment",period="2027-02-12 · 2027 H1")
            assert {int(r["workspace"]) for r in eq["sources"]} == set(expected)
            assert eq["totals"]["outstanding"] == len(expected)
            res = client.post("/api/workspaces/101/gps/report",json={
                "filters":{"start":"2026-11-19","end":"2026-11-22","service":"PMT","compare_areas":True},
                "tables":{"areas":1}})
            assert res.is_success,res.text
            gps = res.json()["tables"]["areas"]["rows"]
            assert {r["workspace"]:r["miles"] for r in gps if "miles" in r} == expected
            assert all("coverage" in r for r in gps)
            assert client.get("/api/workspaces/101/work-orders/history").json()["total"] == 1
            for path in ("work-orders/history","gps/options","weather?view=snow"):
                assert client.get("/api/workspaces/105/"+path).status_code == 403
            result = client.get("/api/workspaces/101/weather?view=snow&scope=managed")
            assert result.is_success
            batches = [json.loads(line) for line in result.text.splitlines()]
            rows = [r for batch in batches for r in batch.get("rows",[])]
            assert batches[-1]["done"] and len(rows) == batches[0]["total"] == (120 if uid == 11 else 240)
            assert sum(bool(r.get("alerts")) for r in rows) == len(rows)-1
            assert [r["store_number"] for r in rows if r.get("issue")] == ["10160"]


def test_operational_edits(organization):
    # Keep both levels signed in while an ASM closes work and deactivates a technician.
    with client_for_test() as asm, client_for_test() as rsm, client_for_test() as director:
        login(asm,101)
        login(rsm,11)
        login(director,10)
        base = "/api/workspaces/101/"
        pm = base+"pmt-manage/1"
        assert get(rsm,"dashboard")["totals"]["PMT Completed This Month"] == 3
        assert get(director,"dashboard")["totals"]["PMT Completed This Month"] == 10
        version = asm.get(pm).json()["version"]
        changes = {"version":version,"edits":[{"id":2,"completed_on":date.today().isoformat(),"note":"Verified"}]}
        check = asm.post(pm+"/review",json=changes)
        assert check.is_success, check.text
        commit = changes | {"confirm":True,"signature":check.json()["signature"]}
        assert asm.post(pm+"/save",json=commit).json()["updated"] == 1
        assert asm.post(pm+"/save",json=commit).status_code == 409
        with organization.begin() as db:
            db.exec_driver_sql("""
                update fp_lake101.schedules set status='Published';
                update fp_lake101.schedule_items set schedule_date=current_date-1 where sequence_number in (25,28);
            """)
        for group in ("bet","calibration"):
            path = base+"schedule-view/past"
            review = asm.post(path,json={"group":group}).json()
            item, = review["rows"]
            result = asm.post(path,json={"group":group,"selected":[item["id"]],"version":review["version"],"confirmed":True})
            assert result.json() == {"completed":1}
        profile = base+"employee-profile/3"
        emp = asm.get(profile).json()["employee"]
        request = {"active":False, "version":emp["updated_at"], "reason":"Test reassignment",
                   "unassign":True,"confirm_unassign":True,"assignment_count":20,"assignment_version":emp["assignment_version"]}
        changed = asm.post(profile+"/status",json=request)
        assert changed.is_success, changed.text
        assert changed.json()["cleared"] == 20
        with organization.connect() as db:
            assert db.exec_driver_sql("""
                select work_type,count(*) from fp_lake101.schedule_items where status='Completed'
                and (pmt_schedule_run_id is null or pmt_schedule_run_id=1) group by work_type order by work_type
            """).all() == [("Brand Enhancement",2),("Calibration",2),("PMT",2)]
            assert db.exec_driver_sql("select count(*) from fp_lake101.stores where assigned_pmt_employee_id is null").scalar() == 20
        for caller, uid, size, count in ((rsm,11,2,4), (director,10,4,11)):
            stats = get(caller,"dashboard")["totals"]
            assert stats["PMT Completed This Month"] == count
            assert stats["Active Employees"] == 6*size-1
            assert get(caller,"employees")["totals"]["active"] == 6*size-1
            assert get(caller,"map",status="unassigned",service="pmt")["total"] == 20
            assert report(caller,uid)["summary"]["PMT Completed This Month"] == count
            for group in ("Calibration","Brand Enhancement"):
                query = {"start": (date.today()-timedelta(days=1)).isoformat(),
                         "end": date.today().isoformat(), "work_type":group, "status":"Completed"}
                assert get(caller,"schedules",**query)["total"] == size+1


def test_inherited_schedule_status(organization):
    # A stop's own status may remain Scheduled/Completed after its header is archived.
    with organization.begin() as db:
        db.exec_driver_sql("""
            set local search_path to fp_lake101;
            insert into schedules (schedule_name,start_date,end_date,status,created_at,updated_at)
            select s,current_date,current_date,s,now(),now()
            from unnest(array['Draft','Archived','Historical','Snapshot','Deleted']) s;
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                                        work_type,status,rain_delay,created_at,updated_at)
            select s.id,current_date,n,n,1,null,kind,st,false,now(),now()
            from schedules s cross join (values (42,'Brand Enhancement','Scheduled'),
                (43,'Calibration','Completed'),(44,'PMT','Scheduled')) v(n,kind,st) where s.id>1;
            update schedule_items set status='In Progress' where schedule_id=1 and sequence_number=29;
            update schedules set notes='Workdays: Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday';
        """)
    with client_for_test() as client:
        login(client,101)
        asm = client.get("/api/workspaces/101/dashboard").json()
        assert (asm["scheduled_today"], asm["completed_week"]) == (3,2)
        for uid in (11,10):
            login(client,uid)
            size,pm = (2,23) if uid==11 else (4,50)
            totals = get(client,"dashboard")["totals"]
            counts = client.get("/api/settings/managed-summary").json()["rows"]
            actual = {
                "today":totals["Brand Scheduled Today"],
                "calibration":totals["Calibration Completed This Week"],
                "monthly":totals["PMT Scheduled This Month"],
                "coverage":get(client,"dashboard/pmt")["trend"][0]["scheduled"],
                "open":next(r for r in counts if r["id"] == 101)["open_stops"],
                "register":get(client,"schedules")["total"],
                "report":report(client,uid)["summary"]["Scheduled Items"],
            }
            assert actual == {"today":2*size, "calibration":size, "monthly":pm, "coverage":pm,
                              "open":13, "register":pm+size*5, "report":pm+size*5}, actual


def test_private_route_and_partial_reporting(organization):
    with organization.begin() as db:
        db.execute(text(Path("database_migrations/react_personal_visits.sql").read_text()))
        # Simulate the prior schema in one area. The operational rows remain intact.
        db.exec_driver_sql("alter table fp_lake102.pmt_schedule_runs rename to unavailable_runs")
    with client_for_test() as client:
        login(client,101)
        path = "/api/workspaces/101/site-visits/"
        day = date.today().isoformat()
        stores = client.get(path+"personal",params={"day":day}).json()["stores"]
        route = {"name":"Private itinerary","day":day,"mode":"recommended","stops":stores[:2],
                 "start":{"label":"Hotel","address":"Private meeting point","latitude":40.1,"longitude":-82.2}}
        saved = client.post(path+"route",json=route)
        assert saved.is_success,saved.text
        for uid in (11,10):
            login(client,uid)
            personal = client.get(path+"personal",params={"day":day}).json()
            assert personal["routes"] == personal["places"] == []
            assert client.get(path+"route",params={"id":saved.json()["id"]}).status_code == 409
            assert "Private" not in client.get("/api/managed-site-visits?format=csv").text
            assert get(client,"dashboard")["unavailable"] == ["Area 102"]
            assert get(client,"schedules")["totals"]["unavailable"] == ["Area 102"]
            assert get(client,"dashboard/pmt")["unavailable"] == ["Area 102"]
            accounts = client.get("/api/settings/managed-summary").json()["rows"]
            assert next(r for r in accounts if r["id"] == 102)["open_stops"] is None
            partial = report(client,uid)
            assert any("Area 102" in line and "unavailable" in line for line in partial["insights"])
            assert "Private" not in str(partial)
            assert get(client,"map",owner="Area 102")["total"] == 60
