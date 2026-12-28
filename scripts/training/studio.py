"""Run only through the repository's short-lived browser test fixture."""
import os
from pathlib import Path
from test_react_api_postgres import (
    api_environment, private_postgres, react_test_url, run_browser_workflow,
)


def test_studio(api_environment, monkeypatch, private_postgres):
    assert private_postgres
    with api_environment.begin() as conn:
        from sqlalchemy import text
        conn.execute(text(Path("database_migrations/react_personal_visits.sql").read_text()))
        conn.exec_driver_sql("delete from fp_outside.stores")
        for kind in ("store", "employee"):
            conn.exec_driver_sql(Path(f"database_migrations/react_{kind}_import_patterns.sql").read_text())
        conn.exec_driver_sql("""
            create table fp_outside.undo_snapshots (id serial primary key, action_label varchar(255),
                table_names text, snapshot_json text, created_at timestamp);
            insert into fp_outside.teams (team_name, team_type, active, created_at, updated_at)
                values ('Lakeside', 'Brand Enhancement', true, now(), now());
        """)
        conn.exec_driver_sql("update public.app_users set first_name='Lake', last_name='District' where id=4")
        number = int(os.getenv("LESSON","1"))
        if number in (47, 48) or os.getenv('FILM_VERIFY'):
            conn.execute(text(Path("database_migrations/react_turnover_v1.sql").read_text()))
        if number == 48 or os.getenv('FILM_VERIFY'):
            conn.execute(text(Path("database_migrations/react_forms_v1.sql").read_text()))
        if os.getenv("FIELD_PLANNER_COURSES") == "1":
            number = {12:2,13:3,14:4,15:6,16:6,17:9,42:9,43:6,44:7,45:8}.get(number,number)
            if number == 1:
                conn.exec_driver_sql("delete from fp_outside.teams")
        if number >= 18:
            from operations import populate
            populate(conn, number, api_environment, monkeypatch)
        elif number >= 3:
            from seed import prepare
            prepare(conn, number)
    script = 'playback.cjs' if os.environ.get('FILM_VERIFY') else 'record.cjs'
    run_browser_workflow(monkeypatch, str(Path(__file__).with_name(script).resolve()), timeout=2400)
    if number == 47 and not os.getenv("FILM_VERIFY"):
        with api_environment.connect() as conn:
            inspection = conn.exec_driver_sql("""
                select store_number, survey_type, status, answered, applicable, answers, notes
                from fp_outside.turnover_surveys
            """).one()
            assert inspection[:5] == ("20405", "New to Industry", "completed", 37, 37)
            assert inspection.answers["13"] == 0 and inspection.answers["43"] == 3
            assert inspection.notes["41"] == "One by each pump island."
    if os.getenv("LESSON") == "42" and not os.getenv("FILM_VERIFY"):
        with api_environment.connect() as conn:
            visits = conn.exec_driver_sql("""
                select s.store_number, i.schedule_date::date::text, i.sequence_number
                from fp_outside.schedule_items i join fp_outside.stores s on s.id=i.store_id
                where i.pmt_schedule_run_id=1 and i.employee_id=1 order by s.store_number
            """).all()
            assert visits == [
                ("4101", "2027-01-11", 1), ("4102", "2027-01-12", 2),
                ("4103", "2027-01-13", 3), ("4104", "2027-01-14", 4),
                ("4105", "2027-02-03", 2),
            ]
