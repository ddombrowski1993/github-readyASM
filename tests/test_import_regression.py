"""Rejected directory imports must not alter assignments or people."""
import pytest
from starlette.testclient import TestClient

from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_personal_visits import ORIGIN, login
from src.react_api import create_app


@pytest.fixture
def directory(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path=fp_member;
            update stores set store_number='45574', latitude=41, longitude=-81 where id=1;
            update employees set employee_number='T1', home_latitude=41.2, home_longitude=-80.5 where id=1;
            insert into employees(full_name,employee_number,role,active,created_at,updated_at)
            values ('Pat Jones','P1','PMT',true,now(),now()), ('Pat Jones','P2','PMT',true,now(),now()),
                   ('Former Tech','T9','PMT',false,now(),now()),('Cal Tech','C1','Calibration',true,now(),now())
        """)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
        login(client,'member')
        def apply(kind, data):
            url = f'/api/workspaces/3/{kind}-import/'
            args = dict(headers={'Content-Type':'application/octet-stream'},content=data.encode())
            response = client.post(url+'preview',params={'name':'directory.csv'},**args)
            assert response.is_success, response.text
            return client.post(url+'apply',params={'name':'directory.csv','mode':'overwrite',
                                                    'fingerprint':response.json()['fingerprint']},**args)
        yield api_environment, apply


def test_import_store_assignment_requires_one_eligible_employee(directory):
    engine, apply = directory
    header = "Store Number,City,Assigned PMT\n"
    results = [apply("store", header+"45575,Example,Field Technician\n45574,Town,"+name+"\n")
               for name in ("Pat Jones","Former Tech","Cal Tech")]
    with engine.connect() as db:
        stores = db.exec_driver_sql("select store_number,assigned_pmt_employee_id from fp_member.stores order by id").all()
    assert stores == [("45574",1)]
    assert all(r.status_code in (400,409) and "PMT" in r.text for r in results)
    assert apply("store",header+"45574,Town,Second PMT\n").is_success
    with engine.connect() as db:
        assert db.exec_driver_sql("select assigned_pmt_employee_id from fp_member.stores where id=1").scalar_one()==2


def test_import_same_names_retain_distinct_numbers_and_history(directory):
    engine, apply = directory
    header = "Employee Name,Employee Number,Role,Phone\n"
    result = apply("employee", header+"Sam Miller,S1,PMT,111\nSam Miller,S2,PMT,222\n")
    assert result.is_success, result.text
    with engine.connect() as db:
        rows = db.exec_driver_sql("select employee_number,phone from fp_member.employees where full_name='Sam Miller' order by employee_number").all()
    assert rows == [("S1","111"),("S2","222")]
    assert apply("employee",header+"Sam Miller,S1,PMT,111\nSam Miller,S2,PMT,333\n").is_success
    assert apply("employee",header+"Pat Jones,,PMT,444\n").status_code in (400,409)
    with engine.connect() as db:
        assert db.exec_driver_sql("select employee_number,phone from fp_member.employees where full_name='Sam Miller' order by employee_number").all()==[("S1","111"),("S2","333")]
        assert db.exec_driver_sql("select count(phone) from fp_member.employees where full_name='Pat Jones'").scalar_one()==0


def test_import_out_of_range_coordinate_does_not_overwrite(directory):
    engine, apply = directory
    store = apply("store", "Store Number,Latitude,Longitude\n45574,92,-81\n")
    employee = apply("employee", "Employee Name,Employee Number,Home Latitude,Home Longitude\nField Technician,T1,42,193\n")
    with engine.connect() as db:
        gps = db.exec_driver_sql("select latitude,longitude from fp_member.stores where id=1").one()
        home = db.exec_driver_sql("select home_latitude,home_longitude from fp_member.employees where id=1").one()
    assert (gps,home)==((41,-81),(41.2,-80.5))
    assert store.status_code==employee.status_code==400


def test_conflicting_number_and_email_cannot_merge_existing_staff(directory):
    engine, apply = directory
    with engine.begin() as db:
        db.exec_driver_sql("update fp_member.employees set email='tech@example.test' where id=1")
    header = "Employee Name,Employee Number,Email,Phone\n"
    for number in ("P2", "P3"):
        result = apply("employee", header + f"Pat Jones,{number},TECH@example.test,444\n")
        assert result.status_code == 400 and "email" in result.text
    with engine.connect() as db:
        assert db.exec_driver_sql("select employee_number,email from fp_member.employees where id=1").one() == (
            "T1", "tech@example.test")
        assert db.exec_driver_sql("select count(phone) from fp_member.employees where full_name='Pat Jones'").scalar_one() == 0


def test_distinct_email_only_employee_imports_preserve_contacts():
    import pandas as pd
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from src.imports import import_employees
    from src.models import Employee

    engine = create_engine("sqlite://")
    Employee.__table__.create(engine)
    data = pd.DataFrame([dict(full_name="Jo Smith", email=user+"@example.test", phone=phone)
                         for user, phone in [("a", "111"), ("b", "222")]])
    with Session(engine) as session:
        for _ in range(2):
            import_employees(data, update_mode="overwrite", workspace_session=session)
            session.flush()
        rows = session.execute(select(Employee.email, Employee.phone).order_by(Employee.email)).all()
        assert rows == [("a@example.test", "111"), ("b@example.test", "222")]


def test_us_store_reversed_coordinates_require_correction(directory):
    engine, apply = directory
    header = "Store Number,State,Latitude,Longitude\n"
    rejected = apply("store",header+"45574,OH,-81.3,41.7\n")
    assert rejected.status_code == 400 and "reversed" in rejected.text
    with engine.connect() as db:
        assert db.exec_driver_sql("select latitude,longitude from fp_member.stores where id=1").one()==(41,-81)
    accepted = apply("store",header+"45574,OH,41.7,-81.3\n")
    assert accepted.is_success,accepted.text
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
        login(client,"member")
        path = "/api/workspaces/3/stores/1"
        before = client.get(path).json()
        response = client.patch(path,json=dict(version=before["updated_at"],latitude=-81.3,longitude=41.7))
        assert response.status_code==400 and "reversed" in response.text
        assert client.get(path).json()==before


def test_zero_store_point_is_missing_and_cannot_replace_saved_coordinates(directory):
    from src.manager_rollup import unmappable_stores
    import pandas as pd

    engine, apply = directory
    bad = apply("store", "Store Number,Latitude,Longitude\n45574,0,0\n")
    assert bad.status_code == 400 and "placeholder" in bad.text
    with engine.begin() as db:
        assert db.exec_driver_sql("select latitude,longitude from fp_member.stores where id=1").one()==(41,-81)
        db.exec_driver_sql("update fp_member.stores set latitude=0,longitude=0 where id=1")
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
        login(client,"member")
        path = "/api/workspaces/3/"
        assert client.get(path+"store-register").json()["options"]["missing_count"] == 1
        url = path+"stores/1"
        version = client.get(url).json()["updated_at"]
        bad = client.patch(url,json=dict(version=version,latitude=0,longitude=0))
        assert bad.status_code == 400 and "placeholder" in bad.text
        assert client.patch(url,json=dict(version=version,latitude=41,longitude=-81)).is_success
        assert client.get(path+"store-register").json()["options"]["missing_count"] == 0
    points = pd.DataFrame(dict(latitude=[0,0,1,91,None],longitude=[0,1,0,10,20]))
    assert unmappable_stores(points).tolist()==[True,False,False,True,True]
