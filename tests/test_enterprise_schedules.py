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
