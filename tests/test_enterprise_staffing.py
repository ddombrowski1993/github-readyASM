from sqlalchemy import text
from starlette.testclient import TestClient
from src.react_api import create_app
from test_react_api_postgres import api_environment, private_postgres, react_test_url, seed_bet_destinations


def test_repair_crew_after_departure(api_environment):
    seed_bet_destinations(api_environment)
    origin = "https://field-planner.example.test"
    path = "/api/workspaces/3/employee-teams"
    with TestClient(create_app(), base_url=origin, headers={"Origin":origin}) as c:
        assert c.post("/api/login",json=dict(identifier="member",password="test-password")).is_success
        catalog = c.get(path).json()
        crew = dict(team_name="Paired",team_type="Brand Enhancement",members=[3,4],
                    roster_version=catalog["roster_version"])
        key = c.post(path,json=crew).json()["id"]
        with api_environment.begin() as db:
            db.execute(text("update fp_member.stores set assigned_brand_team_id=:k where id=1"),dict(k=key))
            db.exec_driver_sql("""update fp_member.employees set active=false where id=4;
                insert into fp_member.employees(full_name,role,active,created_at,updated_at)
                    values('New Hire','Brand Enhancement',true,now(),now())""")
        catalog = c.get(path).json()
        assert [r["id"] for r in catalog["rows"]]==[key]
        assert catalog["rows"][0]["members"]==[3]
        new = next(p["id"] for p in catalog["people"] if p["name"]=="New Hire")
        revised = dict(crew,version=catalog["rows"][0]["updated_at"],roster_version=catalog["roster_version"])
        assert c.patch(f"{path}/{key}",json=dict(revised,members=[3])).status_code==400
        accepted = c.patch(f"{path}/{key}",json=dict(revised,members=[3,new]))
        assert accepted.is_success,accepted.text
        assert c.get(path).json()["rows"][0]["members"]==[3,new]
    with api_environment.connect() as db:
        assert db.scalar(text("select assigned_brand_team_id from fp_member.stores where id=1"))==key
        assert not db.scalar(text("select active from fp_member.employees where id=4"))
