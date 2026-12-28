"""Disposable PostgreSQL checks for the schedule lifecycle."""
from time import perf_counter

from sqlalchemy import event, text

from src import react_pmt_manage as manage, react_pmt_planning as planning
from src.react_workflows import workspace_session
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def test_rebuild_after_technician_replacement(api_environment):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            update stores set assigned_pmt_employee_id=2;
            update schedule_items set status='Completed';
            update pmt_schedule_runs set direction='North to South';
            insert into stores (store_number,active,assigned_pmt_employee_id,latitude,longitude,created_at,updated_at)
            values ('202',true,2,42,-82,now(),now());
            insert into schedule_items (schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2027-03-15',1,2,1,1,'PMT','Scheduled',false,now(),now());
        """)
    with workspace_session(api_environment, "fp_member") as session:
        data = dict(employee=2, capacity=1, start="2027-03", reason="Replacement",
                    version=manage.route(session, 1)["version"])
        preview = manage.rebuild(session, 1, data, "member", save=False)
        assert not preview["conflicts"], preview
        assert preview["counts"]["completed_elsewhere_count"] == 1
        assert preview["counts"]["assigned_not_scheduled_count"] == 1
        assert preview["counts"]["completed_count"] == 0
        assert [r["store"] for r in preview["rows"]] == ["202"]
        manage.rebuild(session, 1, dict(data, signature=preview["signature"], confirm=True), "member", save=True)
    with workspace_session(api_environment, "fp_member") as session:
        assert session.execute(text("""
            select employee_id,store_id,status from schedule_items where pmt_schedule_run_id=1 order by id
        """)).all() == [(1, 1, "Completed"), (2, 2, "Scheduled")]


def test_publish_500_stores(api_environment):
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            set local search_path=fp_member;
            insert into employees(full_name,role,active,created_at,updated_at)
            select 'PMT '||i, 'PMT',true,now(),now() from generate_series(3,13) i;
            insert into stores(store_number,active,assigned_pmt_employee_id,latitude,longitude,created_at,updated_at)
            select (10000+i)::text,true,1+mod(i,13),40+mod(i,10)/10.,-82-i/1000.,now(),now()
            from generate_series(1,499) i;
        """)
    data = dict(technicians=[dict(id=i) for i in range(1, 14)], start="2028-01", end="2028-06",
                default_target=8, mode="Monthly store list only", direction="North to South", name="Midwest")
    with workspace_session(api_environment, "fp_member") as session:
        preview = planning.draft_preview(session, data, review=True)
    statements = []

    def count(conn, cursor, statement, *args):
        statements.append(statement.split()[0])

    event.listen(api_environment, "before_cursor_execute", count)
    try:
        started = perf_counter()
        with workspace_session(api_environment, "fp_member") as session:
            result = planning.draft_preview(session, dict(data, signature=preview["signature"], confirm=True), actor="member")
        print("Publish 500 elapsed s, statements", perf_counter() - started, len(statements))
    finally:
        event.remove(api_environment, "before_cursor_execute", count)
    assert result["created"] == 500
    with workspace_session(api_environment, "fp_member") as session:
        assert session.execute(text("""
            select count(*),count(distinct store_id) from schedule_items where pmt_schedule_run_id=:run
        """), {"run": result["run_id"]}).one() == (500, 500)
    assert len(statements) < 250


def test_projection_counts_union_and_excludes_other_assignments(api_environment, monkeypatch):
    from datetime import date
    from io import BytesIO
    from openpyxl import load_workbook
    from starlette.testclient import TestClient
    from src import react_api, section_schedules

    class Clock(date):
        @classmethod
        def today(cls):
            return cls(2028, 2, 29)
    monkeypatch.setattr(react_api, "date", Clock)
    monkeypatch.setattr(section_schedules, "date", Clock)
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path to fp_member;
            update schedules set status='Published',end_date='2028-12-31';
            update pmt_schedule_runs set cycle_end='2028-12-31' where id=1;
            update schedule_items set status='Completed',schedule_date='2027-01-01';
            insert into stores(store_number,active,assigned_pmt_employee_id,created_at,updated_at)
            values ('202',true,1,now(),now()),('303',true,1,now(),now()),('404',false,1,now(),now()),
                   ('505',true,null,now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,'2028-07-10',1,1,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2028-07-11',2,2,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2028-08-12',3,4,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2028-07-13',4,5,1,1,'PMT','Scheduled',false,now(),now()),
                   (1,'2028-07-14',5,3,1,2,'PMT','Scheduled',false,now(),now()),
                   (1,'2028-07-15',6,3,1,1,'PMT','Cancelled',false,now(),now());
        """)
    origin = "https://field-planner.example.test"
    base = "/api/workspaces/3/"
    with TestClient(react_api.create_app(),base_url=origin,headers={"Origin":origin}) as client:
        assert client.post("/api/login",json=dict(identifier="member",password="test-password")).is_success
        p = client.get(base+"schedule-view",params={"group":"pmt"}).json()["projection"]
        assert p["unscheduled"]==1, p
        assert p["active_stores"]==3 and p["scheduled_by_year_end"]==2 and p["completed_stores"]==1
        assert p["current_finish_date"][:10]=="2028-07-11"
        response = client.post(base+"section-export",json=dict(sections=["agenda.projection"],
            format="xlsx",filters=dict(group="pmt",start="2028-02-01",end="2028-03-01")))
        assert response.is_success, response.text[:250]
        workbook = load_workbook(BytesIO(response.content),read_only=True)
        header, row = workbook.worksheets[1].values
        assert row[[h.lower() for h in header].index("unscheduled")] == 1, header
        workbook.close()



def test_bet_resume_rejects_partial_placement_and_can_retry(api_environment):
    from starlette.testclient import TestClient
    from src import react_api

    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update schedules set status='Paused',start_date='2027-01-01',end_date='2027-12-31',team_id=1 where id=1;
            update schedule_items set status='Scheduled',work_type='Brand Enhancement',employee_id=null,
                team_id=1,pmt_schedule_run_id=null;
            insert into stores(store_number,active,assigned_brand_team_id,created_at,updated_at)
            select (10000+i)::text,true,1,now(),now() from generate_series(1,199) i;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,team_id,
                work_type,status,rain_delay,created_at,updated_at)
            select 1,'2027-01-11'::date + i,1,i+1,1,'Brand Enhancement','Scheduled',false,now(),now()
            from generate_series(1,199) i;
        """)
        baseline = db.exec_driver_sql("select * from schedule_items order by id").all()
    origin = "https://field-planner.example.test"
    with TestClient(react_api.create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json=dict(identifier="member", password="test-password")).is_success
        path = "/api/workspaces/3/bet-published/1/state"
        args = dict(action="resume", affected="2027-01-01", resume="2027-12-30", capacity=1,
                    weekdays=["Monday"], confirm=True)
        failed = client.post(path, json=args)
        assert failed.status_code == 400 and "still paused" in failed.json()["error"]
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select status from fp_member.schedules where id=1").scalar() == "Paused"
            assert db.exec_driver_sql("select * from fp_member.schedule_items order by id").all() == baseline
        saved = client.post(path, json=dict(args, capacity=2))
        assert saved.is_success and saved.json()["items"] == 200
        with api_environment.connect() as db:
            assert db.exec_driver_sql("""
                select count(*),count(distinct schedule_date),count(distinct store_id)
                from fp_member.schedule_items where schedule_date>='2027-12-30'
            """).one() == (200, 100, 200)


def test_bet_existing_placeholder_and_short_manual_window(api_environment):
    from starlette.testclient import TestClient
    from src.react_api import create_app

    with api_environment.begin() as db:
        db.exec_driver_sql("""
            insert into fp_member.stores
                (store_number, latitude, longitude, assigned_brand_team_id, active, created_at, updated_at)
            values ('202',0,0,1,true,now(),now()), ('303',40.4,-82.5,1,true,now(),now());
        """)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/bet-planning"
    data = dict(team=1, start="2028-02-29", end="2028-02-29", capacity=2, weekdays=["Tuesday"],
                direction="start north", name="Boundary")
    with TestClient(create_app(), base_url=origin, headers={"Origin": origin}) as client:
        assert client.post("/api/login", json=dict(identifier="member", password="test-password")).is_success

        def post(action, **params):
            return client.post(path + "/" + action, json={**data, **params})

        short = post("draft", manual=[3, 1], capacity=1)
        assert short.status_code == 400 and "2 selected" in short.json()["error"]
        assert post("draft", manual=[1, 2]).status_code == 409
        options = client.get(path + "?manual=true").json()
        assert [s["id"] for s in options["stores"]] == [1, 3]
        assert [(s["id"], s["latitude"], s["longitude"]) for s in options["excluded"]] == [(2, None, None)]
        assert post("manual-csv", manual=[1, 2]).status_code == 409
        assert post("area-route", points=[[0, 0]], radius=1000, target=3).json()["ids"] == []
        counts = post("check").json()
        assert (counts["assigned"], counts["remaining"], counts["eligible"]) == (3, 3, 2)
        assert [s["store_number"] for s in counts["missing"]] == ["202"]
        automatic = post("draft").json()
        assert {s["store_id"] for s in automatic["rows"]} == {1, 3}
        assert automatic["missing_coordinates"] == counts["missing"]
        ready = post("draft", manual=[3, 1]).json()
        assert [s["store_id"] for s in ready["rows"]] == [3, 1]
        assert post("publish", manual=[3, 1], signature=ready["signature"], confirm=True).json()["created"] == 2
