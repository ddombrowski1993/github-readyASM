"""Run against the suite's private PostgreSQL only."""
import calendar
import json
import os
from datetime import date

from starlette.testclient import TestClient

from scripts.enterprise.analytics import month
from src.react_api import create_app
from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_gps_api import BASE, GPS, ORIGIN, login, migrate, ok


def test_monthly_source_replay(api_environment):
    migrate(api_environment)
    full = os.getenv("FIELD_PLANNER_ANALYTICS_LIFECYCLE") == "1"
    volume, trips = (48, 60) if full else (12, 8)
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path to fp_member;
            insert into employees (full_name, role, active, created_at, updated_at)
            select 'Technician '||i, 'PMT',true,now(),now() from generate_series(3,13) i;
            update employees set employee_number = 'P-' || id;
            insert into stores (store_number,store_name,city,active,latitude,longitude,assigned_pmt_employee_id,created_at,updated_at)
            select (17200+i)::text,'District '||i,'Canton',true,40.8+(i%%20)*.005,-81.4+(i/20)*.003,
                   1+i%%13,now(),now() from generate_series(1,499) i;
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as manager:
        login(manager)
        user = TestClient(manager.app, base_url=ORIGIN, headers={"Origin":ORIGIN})
        login(user, "member")
        assert user.get(GPS+"source?id=1").status_code == 403
        for i in range(24 if full else 1):
            first = date(2027 + i//12, i%12+1, 1)
            result = month(user, 3, first, manager=manager, equipment_stores=96 if full else 12,
                           work_orders=volume, gps_trips=trips, exports=i%6==0 or i==23)
            print(first, json.dumps(result), flush=True)
            # The fixture has one older order. The XLSX adds a fresh cohort each
            # month and one annual recurring ticket, even when temporarily absent.
            total = 1 + (i+1)*volume + i//12 + 1
            retained = ok(user.get(BASE+"work-orders?presence=retained"))
            assert retained["total"] == total - result["work_orders"]
            end = first.replace(day=calendar.monthrange(first.year, first.month)[1])
            period = f"{end} · {first.year} H{1 if first.month<=6 else 2}"
            managed = ok(manager.get("/api/managed-dashboard/equipment", params={"period":period}))
            eligible = result["equipment_eligible"]
            assert managed["totals"]["completion"] == result["equipment_closed"]/eligible
        if full:
            for start, end, n, annual in [
                ("2028-02-01", "2028-02-29", 1, 0), ("2027-10-01", "2027-12-31", 3, 0),
                ("2027-01-01", "2027-12-31", 12, 1), ("2028-01-01", "2028-12-31", 12, 1),
                ("2027-01-01", "2028-12-31", 24, 2)
            ]:
                report = ok(user.get(BASE+"work-orders", params=dict(created_start=start, created_end=end)))
                assert report["total"] == volume*n + annual
                scope = dict(start=start, end=end)
                overview = ok(manager.post(GPS+"report", json={"filters":scope,"tables":{"gps.overview":1}}))
                row = overview["tables"]["gps.overview"]["rows"][0]
                assert row["visits"] == trips*n and row["qualifying_visits"] == (trips*3//4)*n
            assert len(ok(user.get(BASE+"equipment"))) == 25
            assert ok(user.get(BASE+"work-orders?created_start=2029-01-01"))["total"] == 0
            with api_environment.connect() as db:
                changes = dict(db.exec_driver_sql("""
                    select event_type, count(*) from fp_member.pm_work_order_change_events
                    where work_order_id in ('X3-2027','X3-2028') group by event_type
                """).all())
                assert changes["REOPENED"] == 6
                assert changes["RECORD_RETURNED_TO_EXPORT"] == 6
                assert changes["RECORD_REMOVED_FROM_EXPORT"] == 7  # six gaps plus next January
                assert changes["TECHNICIAN_CHANGED"] >= 6
        user.close()


def test_negated_results_and_partial_months(api_environment):
    from test_analytics_suite import save_orders
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as manager:
        login(manager)
        rows = [
            ["J1", "101", "Has not been completed", "Feb 2028"],
            ["J2", "101", "Has not yet been closed", "02/2028"],
            ["J3", "101", "Closed Complete", "02/29/2028"],
            ["J4", "101", "Not been cancelled", "2028-02-29 23:59:59"],
        ]
        preview, _ = save_orders(manager, rows)
        expected = ["Other", "Other", "Completed", "Other"]
        assert [r["normalized_status"] for r in preview["rows"]] == expected
        latest = ok(manager.get(BASE+"work-orders?presence=latest"))
        assert latest["selection"]["completed"] == 1
        assert latest["selection"]["undated"] == 2
        current = ok(manager.get(BASE+"work-orders?created_start=2028-02-01&created_end=2028-02-29"))
        assert {r["work_order_id"] for r in current["rows"]} == {"J3", "J4"}


def test_midnight_stops_after_daylight_saving_changes():
    from src.gps_import import prepare
    from test_gps_storage import HEAD
    for day, zone in [("11/07/2027","EST"), ("03/12/2028","EDT"), ("11/05/2028","EST")]:
        report = HEAD + (
            f"004,Casey,{day},22:30,{zone},23:30,{zone},00:15,3600,2700,45m,0,12,Base,Shop,101\n"
            f"005,Casey,{day},23:30,{zone},00:30,{zone},01:15,3600,2700,45m,0,12,Base,Shop,101\n"
            f"006,Casey,{day},23:30,{zone},00:30,{zone},01:15,600,2700,45m,0,12,Base,Shop,101\n"
        )
        _, rows = prepare("Daily.csv", report.encode(), {"profile":{"dates":"MDY","distance":"mi"}})
        assert [row["outcome"] for row in rows] == ["accepted","accepted","invalid"]
        for row in rows[:2]:
            assert [e["duration_minutes"] for e in row["events"]] == [60,45]
