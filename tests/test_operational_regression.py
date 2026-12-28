"""Independently cross-check operational summaries against known saved records."""
from datetime import date, timedelta

from starlette.testclient import TestClient

from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_personal_visits import ORIGIN, login
from src.react_api import create_app


ROOT = "/api/workspaces/3/"


def test_dashboard_reschedule_counts_exclude_history_and_drafts(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
            select name, date '2027-01-01', date '2027-06-30', 6, 4, name, now(), now()
            from unnest(array['Snapshot','Archived','Historical','Deleted']) name;
            update schedule_items set status='Needs Rescheduled' where pmt_schedule_run_id=1;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                       pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            select 1,date '2027-01-11',1,1,1,id,'PMT','Needs Rescheduled',false,now(),now()
            from pmt_schedule_runs where status<>'Published';
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                       work_type,status,rain_delay,created_at,updated_at)
            values (1,date '2027-01-12',1,1,1,'Calibration','Needs Rescheduled',false,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        total = client.get(ROOT+"dashboard").json()["needs_rescheduled"]
        details = client.get(ROOT+"dashboard/details/followups?table=reschedule").json()
        card = client.get(ROOT+"dashboard/cards/needs_rescheduled").json()
        # A published PMT stop and a non-PMT stop. Five non-current copies stay in history.
        assert (total, card["total"], details["total"]) == (2, 2, 2)
        assert {r["date"] for r in card["rows"]} == {"2027-01-10", "2027-01-12"}
    with api_environment.connect() as db:
        assert db.exec_driver_sql("select count(*) from fp_member.schedule_items").scalar_one() == 7


def test_rescheduled_visits_count_for_absence_and_directory(api_environment):
    today = date.today()
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update schedule_items set schedule_date=current_date, status='Rescheduled';
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                       pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date,1,1,1,2,'PMT','Rescheduled',false,now(),now()),
                   (1,current_date,2,1,1,1,'PMT','Cancelled',false,now(),now()),
                   (1,current_date,3,1,1,1,'PMT','Completed',false,now(),now()),
                   (1,current_date+1,1,1,2,1,'PMT','Scheduled',false,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        impact = client.get(ROOT+"attendance/impact", params={"employee": 1, "start": today,
                                                               "end": today+timedelta(days=1)})
        rows = impact.json()["rows"]
        emp = client.get(ROOT+"employee-profile/1?summary=1").json()["schedule"]
        store = client.get(ROOT+"stores/1?summary=1").json()["schedule"]
        assert (len(rows), emp["today"], store["today"]) == (1, 1, 1)
        assert rows[0]["stops"] == 1 and rows[0]["shared"] is False
        assert emp["upcoming"] == store["upcoming"] == str(today)
        assert client.get("/api/workspaces/4/employee-profile/1?summary=1").status_code == 403


def test_today_and_health_do_not_count_archived_copies(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update schedule_items set schedule_date=current_date;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                       pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date,1,1,1,2,'PMT','Scheduled',false,now(),now()),
                   (1,current_date,1,1,1,1,'PMT','Archived',false,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        def read(path):
            result = client.get(ROOT+"dashboard/details/"+path)
            assert result.is_success
            return result.json()
        today = read("today?table=stops")
        duplicates = read("health?table=duplicates")
        progress = read("progress")["progress"]
        assert (today["total"], duplicates["total"], sum(r["count"] for r in progress)) == (1, 0, 1)
        assert today["rows"][0]["status"] == "Scheduled"


def test_asm_review_separates_upcoming_work_from_history(api_environment):
    from test_asm_ownership import enroll, action, confirm, login as asm_login

    enroll(api_environment)
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update schedule_items set schedule_date=current_date+5;
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,
                                       pmt_schedule_run_id,work_type,status,rain_delay,created_at,updated_at)
            values (1,current_date+5,1,1,1,2,'PMT','Scheduled',false,now(),now()),
                   (1,current_date+5,1,1,1,1,'PMT','Archived',false,now(),now()),
                   (1,current_date+5,1,1,1,1,'PMT','Completed',false,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        batch = confirm(client, asm_login(client, "outside"), "request", owner=3, numbers=["4101"])["batch"]
        src = asm_login(client, "member")
        review = action(client, src, "approve", batch=batch).json()
        row = review["rows"][0]
        assert row["scheduled"] == 4
        assert "1 upcoming stop" in row["work"]
        with api_environment.begin() as db:
            db.exec_driver_sql("update fp_member.pmt_schedule_runs set status='Published' where id=2")
        assert action(client, src, "approve", batch=batch, confirm=True, review=review["review"]).status_code == 409
        fresh = action(client, src, "approve", batch=batch).json()
        assert "2 upcoming stops" in fresh["rows"][0]["work"]
