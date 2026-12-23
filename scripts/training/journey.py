"""Opt-in, end-to-end acceptance tests. Requires the private browser fixture."""
from io import BytesIO
from pathlib import Path
import openpyxl
import pytest
from test_react_api_postgres import (
    api_environment, private_postgres, react_test_url, run_browser_workflow,
)


@pytest.mark.parametrize("established", [False, True])
def test_standard_schedule(api_environment, monkeypatch, private_postgres, established, tmp_path):
    assert private_postgres
    # Keep projections, markers and the workbook real without fetching public map tiles.
    try:
        from staticmap import StaticMap
    except ImportError:
        pass  # The exporter has a fallback for installations without staticmap.
    else:
        from PIL import Image
        tile = BytesIO()
        Image.new("RGB", (256, 256), "#eef2f5").save(tile, format="PNG")
        monkeypatch.setattr(StaticMap, "get", lambda self, url, **kwargs: (200, tile.getvalue()))

    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from fp_outside.stores")
        for kind in ("store", "employee"):
            conn.exec_driver_sql(Path(f"database_migrations/react_{kind}_import_patterns.sql").read_text())
        conn.exec_driver_sql("""
            create table fp_outside.undo_snapshots (id serial primary key, action_label varchar(255),
                table_names text, snapshot_json text, created_at timestamp)
        """)
        if established:
            from seed import prepare
            conn.exec_driver_sql("""
                insert into fp_outside.teams (team_name,team_type,active,created_at,updated_at)
                values ('Lakeside','Brand Enhancement',true,now(),now())
            """)
            prepare(conn, 6)
            conn.exec_driver_sql("""
                insert into stores (store_number,store_name,active,service_type,latitude,longitude,created_at,updated_at)
                select n::text,'Lake ' || n,true,'Standard',41.4+(n-5000)*0.0001,-81.7,now(),now()
                from generate_series(5000,5419) n
            """)
            conn.exec_driver_sql("update stores set address='' where store_number='4101'")
            conn.exec_driver_sql("update employees set monthly_pmt_store_target=2 where id=1")
    monkeypatch.setenv('JOURNEY', 'established' if established else 'new')
    workbook = tmp_path/'cycle.xlsx'
    monkeypatch.setenv('JOURNEY_EXPORT', str(workbook))
    run_browser_workflow(monkeypatch, str(Path(__file__).with_name('journey.cjs').resolve()))
    book = openpyxl.load_workbook(workbook,read_only=True)
    try:
        visits = [r for r in list(book['Full Team'].values)[1:] if r[3]]
        assert sorted(str(r[3]) for r in visits) == [str(n) for n in range(4101,4106)]
        assert all(r[0] == ('Avery Bell' if established and str(r[3])=='4104' else 'Maya Reed') for r in visits)
        assert {r[1] for r in visits} == {'January 2027','February 2027'}
    finally:
        book.close()
    with api_environment.begin() as conn:
        assert conn.exec_driver_sql("select count(*) from fp_outside.stores").scalar() == (426 if established else 6)
        assert conn.exec_driver_sql("select address from fp_outside.stores where store_number='4101'").scalar() == '10 Sample Quay'
        assert conn.exec_driver_sql("select monthly_pmt_store_target from fp_outside.employees where full_name='Maya Reed'").scalar() == 3
