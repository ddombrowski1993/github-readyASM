"""Compare the same schedule from two React builds using one private fixture."""
import json
import os
from pathlib import Path

from seed import prepare
from test_react_api_postgres import (
    api_environment, private_postgres, react_test_url, run_browser_workflow,
)


def test_recommended_cycle(api_environment, monkeypatch, private_postgres, tmp_path):
    assert private_postgres
    with api_environment.begin() as conn:
        conn.exec_driver_sql("delete from fp_outside.stores")
        conn.exec_driver_sql("""
            insert into fp_outside.teams (team_name,team_type,active,created_at,updated_at)
            values ('Lakeside','Brand Enhancement',true,now(),now())
        """)
        prepare(conn, 6)
    revised = os.environ['FIELD_PLANNER_BROWSER_DIST']
    before = os.environ['FIELD_PLANNER_BASELINE_DIST']
    assert Path(before).resolve() != Path(revised).resolve()
    results = []
    for name, dist in [('baseline', before), ('current', revised)]:
        output = tmp_path / name
        monkeypatch.setenv('FIELD_PLANNER_BROWSER_DIST', dist)
        monkeypatch.setenv('CYCLE_RESULT', str(output))
        run_browser_workflow(monkeypatch, str(Path(__file__).with_suffix('.cjs').resolve()))
        results.append(json.loads(output.read_text()))
    assert results[0] == results[1]
    for cycle, count in zip(results[1], [5, 3], strict=True):
        assert len(cycle['draft']) == count
        assert len(cycle['unscheduled']) == 5 - count
        assert cycle['targets'][0]['monthly_target'] == 3
        assert cycle['routes'][0]['stops'] == count
