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
        if int(os.getenv("LESSON", "1")) >= 3:
            from seed import prepare
            prepare(conn, int(os.environ["LESSON"]))
    script = 'playback.cjs' if os.environ.get('FILM_VERIFY') else 'record.cjs'
    run_browser_workflow(monkeypatch, str(Path(__file__).with_name(script).resolve()), timeout=2400)
