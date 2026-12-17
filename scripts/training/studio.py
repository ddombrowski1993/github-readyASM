"""Run only through the repository's short-lived browser test fixture."""
import os
from pathlib import Path
from test_react_api_postgres import (
    api_environment, private_postgres, react_test_url, run_browser_workflow,
)


def test_studio(api_environment, monkeypatch, private_postgres):
    assert private_postgres
    with api_environment.begin() as conn:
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
        if os.getenv("FIELD_PLANNER_COURSES") == "1":
            number = {12:2,13:3,14:4,15:6,16:6,17:9}.get(number,number)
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
