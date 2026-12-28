"""Safety controls for automatic React employee workbook mapping."""
import json

from starlette.testclient import TestClient

from scripts.enterprise.analytics import _workbook
from src.react_api import create_app
from src.store_import_mapping import inspect_workbook
from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_gps_api import BASE, ORIGIN, login, ok


def test_optional_memo_cannot_assign_a_team(api_environment):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login(client, "member")
        path = BASE+"employee-import/"
        payload = _workbook(["Region memo", "Role", "Employee Number", "Full Name"], [
            ["Trial", "Brand Enhancement", "BET101", "Avery Example"],
            ["Trial", "PMT", "PMT401", "Avery Example"],
        ])

        def submit(action, **params):
            response = client.post(path+action, content=payload, headers={"Content-Type":"application/octet-stream"},
                                   params={"name":"district.xlsx", "mode":"overwrite", **params})
            return ok(response)

        def teams():
            with api_environment.connect() as db:
                return db.exec_driver_sql("""
                    select employee_number,t.team_name from fp_member.employees e
                    left join fp_member.teams t on t.id=e.team_id
                    where e.employee_number is not null order by e.employee_number
                """).all()

        for mapping, expected in [({}, None), ({"team":"Region memo"}, "Trial"), ({}, "Trial")]:
            preview = submit("preview", mapping=json.dumps(mapping))
            assert preview["mapping"].get("team") == mapping.get("team")
            assert all(row["Detected Column"] != "Region memo" for row in preview["detection"])
            submit("apply", mapping=json.dumps(preview["mapping"]), fingerprint=preview["fingerprint"])
            assert teams() == [("BET101", expected), ("PMT401", expected)]
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select count(*) from fp_member.teams where team_name='Trial'").scalar() == 1


def test_employee_identity_header_is_required_for_auto_selection():
    for header in ("Team", "Crew", "Group", "Team Name"):
        payload = _workbook(["First Name", "Last Name", "Memo", header],
                            [["Avery", "Example", "Trial", "East"]])
        info, _, mapped = inspect_workbook("test.xlsx", payload, "", {}, "employees")
        assert info["identity_mapped"]
        assert info["mapping"]["team"] == header
        assert "employee_number" not in mapped
        assert mapped.iloc[0]["full_name"] == "Avery Example"


def test_repeated_column_scoring_matches_original():
    import os
    from io import BytesIO
    from time import perf_counter, process_time
    from src.smart_import import scan_workbook

    scale = os.getenv("FIELD_PLANNER_MAPPING_SCALE") == "1"
    for kind, header, rows in [
        ("employees", ["Full Name", "Employee Number", "Role", "Home City", "Home State",
                       "Home Latitude", "Home Longitude", "Region memo"],
         [[f"Avery Example {i}", f"P{i:04}", "PMT", "Mentor", "OH", 41.7, -81.38, "Trial"]
          for i in range(26 if scale else 3)]),
        ("stores", ["Store Number", "Store Name", "Address", "City", "State", "Zip",
                    "Latitude", "Longitude", "Assigned PMT", "Brand Team", "Assigned Calibration", "Region memo"],
         [[17000+i, f"District {i}", "12 Trial Street", "Mentor", "OH", "44060", 41.7, -81.38,
           f"Avery Example {i%13}", f"Group {i%4}", f"Casey {i%5}", "Trial" if i%3 else None]
          for i in range(500 if scale else 4)])
    ]:
        payload = _workbook(header, rows)
        previous = None
        for sample_once in ([False, True, True, False] if scale else [False, True]):
            file = BytesIO(payload)
            file.name = "directory.xlsx"
            started, cpu = perf_counter(), process_time()
            result, = scan_workbook(file, kind, sample_once=sample_once)
            print(kind, len(rows), sample_once, round(perf_counter()-started,3), round(process_time()-cpu,3),
                  flush=True)
            assert result.pop("df").shape == (len(rows), len(header))
            if previous is not None:
                assert result == previous
            previous = result
