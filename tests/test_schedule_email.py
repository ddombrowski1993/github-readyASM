import os
from email import message_from_bytes, policy
from io import BytesIO
from zipfile import ZipFile

import pytest
from starlette.testclient import TestClient
from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow
from src.react_api import create_app

ORIGIN = "https://field-planner.example.test"
BASE = "/api/workspaces/3/"
PMT = BASE + "published-schedules/1/email"
FIELDS = "name scheduled released remaining stop store address city date month totals carry time miles".split()


@pytest.fixture
def district(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path to fp_member;
            update employees set home_latitude=43.12345,home_longitude=-82.43210;
            update employees set full_name='Avery Bell' where id=2;
            update pmt_schedule_runs set schedule_mode='Monthly store list only' where id=1;
            update schedule_items set sequence_number=4, completion_notes='Carryover from prior cycle';
            insert into stores(store_number,assigned_pmt_employee_id,city,state,address,latitude,longitude,active,created_at,updated_at)
            values ('302',1,'Newark','OH','12 Main St',40.03,-82.41,true,now(),now()),
                   ('303',2,'Hilliard','OH','14 Oak St',40.07,-82.42,true,now(),now()),
                   ('304',2,'Dayton','OH','16 East St',40.17,-82.52,true,now(),now()),
                   ('305',2,'Troy','OH','18 River St',40.16,-82.54,true,now(),now());
            insert into schedules(id,schedule_name,schedule_type,start_date,end_date,status,created_at,updated_at)
            values(8,'Calibration run','Calibration Scheduler','2027-01-01','2027-01-31','Published',now(),now()),
                  (9,'BET run','Brand Enhancement','2027-01-01','2027-01-31','Published',now(),now());
            insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,team_id,pmt_schedule_run_id,
                                      work_type,status,rain_delay,created_at,updated_at)
            values(1,'2027-01-11',2,2,1,null,1,'PMT','Scheduled',false,now(),now()),
                  (1,'2027-02-11',1,3,2,null,1,'PMT','Scheduled',false,now(),now()),
                  (1,'2027-03-11',1,4,2,null,1,'PMT','Scheduled',false,now(),now()),
                  (8,'2027-01-20',1,1,1,null,null,'Calibration','Scheduled',false,now(),now()),
                  (9,'2027-01-21',1,1,null,1,null,'Brand Enhancement','Scheduled',false,now(),now());
            insert into pmt_schedule_backlog(pmt_schedule_run_id,employee_id,store_id,cycle_start,status,created_at,updated_at)
            values(1,2,5,'2027-01-01','Not Scheduled',now(),now());
        """)
    return api_environment


def test_saved_email(district):
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
        assert client.post("/api/login",json={"identifier":"member","password":"test-password"}).is_success

        def request(path=PMT, action="options", **kw):
            response = client.post(path,json=dict(action=action,**kw))
            assert response.status_code == 200, response.text[:300]
            assert "no-store" in response.headers["cache-control"]
            return response.json() if action in ("options","preview") else response.content

        def snapshot():
            with district.connect() as db:
                return [db.exec_driver_sql("select * from fp_member."+table+" order by id").all()
                        for table in ("schedule_items","pmt_schedule_backlog","schedules","pmt_schedule_runs")]
        before = snapshot()
        options = request()
        assert not options["dated"]
        args = dict(version=options["version"], fields=FIELDS, intro="Hi <script> & friends", signature="Renée")
        result = request(action="preview", **args)
        body = result["text"]
        assert body.index("Avery Bell") < body.index("Field Technician")
        assert body.index("Stop 2 · Store 302") < body.index("Stop 4 · Store 101")
        assert "5 released" in body and "4 scheduled stores" in body and "1 unscheduled" in body
        assert "No assigned dates · 305" in body and "Carryover" in body
        assert "2027-01-10" not in body and "43.12345" not in str(result) and "<script>" not in result["html"]
        selected = request(action="preview", months=["2027-02","2027-01"], people=["2","1"], **args)["text"]
        assert "303" in selected and "302" in selected and "304" not in selected and "305" not in selected
        args.update(months=["2027-01"],people=["1"])
        preview = request(action="preview", **args)
        assert "Avery Bell" not in preview["text"] and "January 2027 | PMT" in preview["subject"]
        for mode in ("attached","inline"):
            mail = message_from_bytes(request(action="eml",maps=mode,**args),policy=policy.default)
            assert mail["X-Unsent"]=="1" and not mail.get("To") and mail["Subject"]==preview["subject"]
            assert "Renée" in mail.get_body(("plain",)).get_content()
            html = mail.get_body(("html",)).get_content()
            assert ("cid:" in html)==(mode=="inline") and "http" not in html
            image, = [p for p in mail.walk() if p.get_content_type()=="image/png"]
            assert image.get_content_disposition()==("inline" if mode=="inline" else "attachment")
            with ZipFile(BytesIO(request(action="maps",maps=mode,**args))) as archive:
                assert archive.read(image.get_filename())==image.get_payload(decode=True)
        for resource, name, day in [("bet-published/9/email?team=1","Existing BET team","2027-01-21"),
                                    ("calibration-published/8/email","Field Technician","2027-01-20")]:
            path = BASE+resource
            preview = request(path,"preview",version=request(path)["version"],fields=FIELDS,maps="inline")
            assert name in preview["text"] and day in preview["text"] and preview["maps"]==1
            assert "released" not in preview["text"]
        assert before == snapshot()
        assert client.post(PMT.replace("/3/", "/4/"),json={"action":"options"}).status_code==403
        assert client.post(PMT.replace("/1/", "/2/"),json={"action":"options"}).status_code==409
        with district.begin() as db:
            db.exec_driver_sql("update fp_member.schedule_items set sequence_number=8 where id=1")
        assert client.post(PMT,json=dict(action="eml",**args)).status_code==409


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"),reason="Build React first")
def test_email_browser(district,monkeypatch,tmp_path):
    monkeypatch.setenv("EMAIL_OUTPUT",str(tmp_path))
    run_browser_workflow(monkeypatch,"schedule_email.cjs")
    for width in (390,1380):
        eml = message_from_bytes((tmp_path/f"{width}.eml").read_bytes(),policy=policy.default)
        assert not eml.defects and not eml.get("To") and eml["X-Unsent"] == "1"
        assert "Sample Manager" in eml.get_body(("plain",)).get_content()
        with ZipFile(tmp_path/f"{width}.zip") as archive:
            image, = [part for part in eml.walk() if part.get_content_type()=="image/png"]
            assert archive.read(image.get_filename()) == image.get_payload(decode=True)


def test_partial_and_long_routes():
    from src.schedule_email import compose, output, Changed
    from PIL import Image
    catalog = dict(people={"1":"Avery"}, period=["2027-01-01","2027-01-31"],months=["2027-01"])
    rows = [dict(person="1",month="2027-01",day="",stop=i,store_id=i,store=str(500+i),
                 lat=40,lon=-82,address="",notes="Prior-cycle cancelled WOs",city="Test",status="Scheduled")
            for i in range(1,15)]
    def preview():
        return compose("PMT",1,catalog,rows,[],dict(fields=FIELDS,maps="inline"))
    # Fourteen shops at one location still have distinct markers and a numbered key.
    bundle = preview()
    assert len(bundle[3]) == 2 and bundle[1].count("Carryover")==14
    for image in bundle[3].values():
        with Image.open(BytesIO(image)) as png:
            assert png.size == (720,410)
            png.verify()
    mail = message_from_bytes(output(bundle,"eml",True),policy=policy.default)
    assert len([part for part in mail.walk() if part.get_content_type()=="image/png"])==2
    rows[0]["lat"] = None
    bundle = preview()
    assert not bundle[3] and bundle[4] and "Estimate unavailable" in bundle[1]
    rows[1]["stop"] = 1
    with pytest.raises(Changed, match="Duplicate stop"):
        preview()
