"""Ownership boundaries on the disposable PostgreSQL fixture only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy.exc import IntegrityError
from starlette.testclient import TestClient

from test_react_api_postgres import (api_environment, private_postgres, react_test_url, run_browser_workflow,
                                     seed_sharing)

SQL = Path("database_migrations/asm_store_ownership.sql").read_text()
ORIGIN = 'https://field-planner.example.test'


def enroll(engine, duplicate=False):
    seed_sharing(engine)
    with engine.begin() as db:
        db.exec_driver_sql("create table fp_outside.undo_snapshots (like fp_member.undo_snapshots including all)")
    with engine.begin() as db:
        db.exec_driver_sql("create schema fp_manager; create table fp_manager.stores (like fp_member.stores including all)")
        if duplicate:
            db.exec_driver_sql("update fp_outside.stores set store_number='04101'")
        db.exec_driver_sql(SQL)
        db.exec_driver_sql(SQL)


def test_asm_ownership_database(api_environment):
    enroll(api_environment, duplicate=True)
    with api_environment.begin() as db:
        assert db.exec_driver_sql("select copies from public.fp_asm_active_keys where group_key='OH' and store_key='4101'").scalar() == 2
        db.exec_driver_sql("insert into fp_manager.stores(id,store_number,active,created_at,updated_at) values (1,'4101',true,now(),now())")
        db.exec_driver_sql("update fp_outside.stores set active=false")
        assert db.exec_driver_sql("select copies from public.fp_asm_active_keys where group_key='OH' and store_key='4101'").scalar() == 1
    for sql in ["update fp_outside.stores set active=true",
                "insert into fp_outside.stores(store_number,active,created_at,updated_at) values ('Store #4101',true,now(),now())",
                "update fp_member.stores set store_number='4101.0' where id=2"]:
        with pytest.raises(IntegrityError), api_environment.begin() as db:
            db.exec_driver_sql(sql)
    # Regrouping an existing owner cannot silently introduce an overlap.
    with pytest.raises(IntegrityError), api_environment.begin() as db:
        db.exec_driver_sql("update public.fp_asm_members set group_key='OH' where user_id=2")
    with api_environment.connect() as db:
        assert db.exec_driver_sql("select group_key from public.fp_asm_members where user_id=2").scalar_one() != 'OH'
    barrier = Barrier(2)
    def claim(schema):
        try:
            with api_environment.begin() as db:
                barrier.wait(timeout=10)
                db.exec_driver_sql(f"insert into {schema}.stores(store_number,active,created_at,updated_at) values ('4999',true,now(),now())")
            return True
        except IntegrityError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(claim, ['fp_outside','fp_member'])) == [False,True]
    with api_environment.begin() as db:
        db.exec_driver_sql("create schema fp_disabled; create table fp_disabled.stores (like fp_member.stores including all)")
        db.exec_driver_sql("insert into public.fp_asm_members values(5,'OH')")
    with pytest.raises(IntegrityError), api_environment.begin() as db:
        db.exec_driver_sql("insert into fp_disabled.stores(id,store_number,active,created_at,updated_at) values (1,'4101',true,now(),now())")


def login(client, user):
    assert client.post("/api/login", json={"identifier":user,"password":"test-password"}).is_success
    return "/api/workspaces/" + str({"member":3,"outside":4,"manager":2,"admin":1}[user])


def action(client, path, operation, **kw):
    return client.post(path+"/stores/territory",json=dict(action="handoff",operation=operation,**kw))


def confirm(client, path, operation, **kw):
    preview = action(client, path, operation, **kw)
    assert preview.is_success, preview.text
    response = action(client,path,operation,**kw,confirm=True,review=preview.json()["review"])
    assert response.is_success, response.text
    return response.json()


def upload(client, path, data, apply=None, **args):
    return client.post(path+"/store-import/"+("apply" if apply else "preview"),
                       params=dict(name="Stores.csv", fingerprint=apply or "", **args),
                       content=data.encode(), headers={"Content-Type":"application/octet-stream"})


def test_asm_overlap_and_review(api_environment):
    from src.react_api import create_app
    enroll(api_environment)
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            update fp_member.stores set address='1 Test Lane',notes='source private' where id=1;
            update fp_member.schedule_items set schedule_date=current_date+10 where store_id=1;
            insert into fp_member.deferred_work_orders(store_id,title,status,created_at,updated_at)
            values(1,'Private order','Available',now(),now());
            insert into fp_member.site_visits(store_id,status,comments,visit_date,created_at,updated_at)
            values(1,'Completed','Private details',current_date-5,now(),now());
            insert into fp_member.pm_work_order_snapshots(workspace_key,work_order_id,store_number,
                normalized_status,first_seen_at,last_seen_at,present_in_latest_upload,created_at,updated_at)
            values('member','Private order','04101','Open',now(),now(),true,now(),now());
            insert into fp_member.equipment_reporting_work_orders
                (snapshot_id,wo,store,store_raw,description,technician,technician_key,is_person,asm,asm_key,
                rsm,director,raw_status,status,equipment,priority,vendor,dispatched,al,ml,regional_director,zone_vp)
            values(1,'Private order','4101','4101','Example','','',false,'','','','','Accepted','Accepted','HVAC','','','','','','','');
        """)
    data = "Store Number,City\n#4101,Changed\n04201,Other\n5100,City\n6100,Example\n06100,Again\ninvalid,Nowhere\n"
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        dst = login(c,"outside")
        preview = upload(c,dst,data)
        assert preview.is_success,preview.text
        report = preview.json()["ownership"]
        assert (report["existing"],report["unclaimed"],report["invalid"],report["duplicates"]) == (1,1,1,1)
        assert len(report["conflicts"]) == 2 and report["conflicts"][0]["request_from"] == 3
        assert '1 Test Lane' in preview.text and 'private' not in preview.text.lower()
        assert not c.get(dst+"/stores/territory?view=transfers").json()["batches"]
        assert upload(c,dst,data,preview.json()["fingerprint"],replace="true",confirm_replace="true").status_code==409
        saved = upload(c,dst,data,preview.json()["fingerprint"])
        assert saved.is_success,saved.text
        assert saved.json()["created"]==1 and saved.json()["skipped"]==3
        assert c.post(dst+"/stores",json={"store_number":"04101.0","latitude":41,"longitude":-81}).status_code == 409
        assert action(c,dst,'request',owner=2,numbers=['4101']).status_code==403
        assert action(c,dst,'request',owner=3,numbers=['5100']).status_code==409
        req = dict(owner=3, numbers=['4101','04201'],reason='New districts')
        proposal = action(c,dst,"request",**req)
        assert proposal.is_success and "scheduled" not in proposal.text and "private" not in proposal.text.lower()
        batch = confirm(c,dst,'request',**req)["batch"]
        assert action(c,dst,'request',**req).status_code==409
        assert action(c,dst,'approve',batch=batch).status_code==403
        assert action(c,dst,'accept',batch=batch).status_code==403
        assert c.get(dst+"/stores/territory?view=counts").json()==dict(incoming=0,outgoing=1)
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select count(*) from fp_outside.stores where active").scalar()==2
        manager = login(c,"manager")
        assert action(c,"/api/workspaces/3","approve",batch=batch).status_code==403
        assert action(c,manager,"approve",batch=batch).status_code==403
        assert c.get(manager+"/stores/territory?view=counts").json()["incoming"]==0
        src = login(c,"member")
        assert c.get(src+"/stores/territory?view=counts").json()==dict(incoming=1,outgoing=0)
        row, = c.get(src+"/stores/territory?view=transfers").json()["batches"]
        assert row["actions"]==["approve","reject"] and row["reason"]=="New districts" and not row["outgoing"]
        assert action(c,src,'cancel',batch=batch).status_code==403
        impact = action(c,src,'approve',batch=batch)
        assert '1 upcoming stop' in impact.text and '1 open deferred order' in impact.text
        assert '1 open PM order' in impact.text and '1 open equipment order' in impact.text
        assert "Private order" not in impact.text
        confirm(c,src,'approve',batch=batch)
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select count(*) from fp_outside.stores where active").scalar()==4
            assert db.exec_driver_sql("select assigned_pmt_employee_id,notes from fp_outside.stores where store_number='4101'").one()==(None,None)
            assert db.exec_driver_sql("select count(*) from fp_member.stores where active").scalar()==5
            assert db.exec_driver_sql("select comments from fp_member.site_visits where store_id=1").scalar()=="Private details"
            assert db.exec_driver_sql("select title from fp_member.deferred_work_orders where store_id=1").scalar()=="Private order"
            assert db.exec_driver_sql("select equipment from fp_member.equipment_reporting_work_orders where wo='Private order'").scalar()=="HVAC"
            assert db.exec_driver_sql("select status from fp_member.schedule_items where store_id=1").scalar()=="Scheduled"
        dst = login(c,"outside")
        confirm(c,dst,'reverse',batch=batch)
        row, = c.get(dst+"/stores/territory?view=transfers").json()["batches"]
        assert [e["action"] for e in row["events"]]==["pending","accepted","reversed"]


def test_asm_bulk_stale_and_racing_import(api_environment):
    from src.react_api import create_app
    enroll(api_environment)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        dst = login(c,"outside")
        ids = [confirm(c,dst,"request",owner=3,numbers=[n])["batch"] for n in ["4201","4202","4203"]]
        confirm(c,dst,"cancel",batch=ids.pop())
        src = login(c,"member")
        confirm(c,src,"reject",batches=ids)
        offers = [confirm(c,src,"transfer",recipient=4,ids=[i],reason="Bulk")["batch"] for i in [2,3]]
        dst = login(c,"outside")
        reviews = action(c,dst,'accept',batches=offers).json()['review']
        with api_environment.begin() as db:
            db.exec_driver_sql("update fp_member.stores set address='Changed' where id=3")
        assert action(c,dst,"accept",batches=offers,review=reviews,confirm=True).status_code==409
        assert c.get(dst+"/stores/territory?view=counts").json()["incoming"]==2
        confirm(c,dst,"decline",batches=offers)
        src = login(c,"member")
        offers = [confirm(c,src,"transfer",recipient=4,ids=[i])["batch"] for i in [2,3]]
        dst = login(c,"outside")
        confirm(c,dst,"accept",batches=offers)
    barrier = Barrier(2)
    def claim(user):
        with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
            base = login(c,user)
            data = "Store Number,City\n"+("04999" if user=="member" else "4999")+",Town\n"
            digest = upload(c,base,data).json()["fingerprint"]
            barrier.wait(timeout=15)
            return upload(c,base,data,digest).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(claim,["member","outside"])) == [200,409]


def test_asm_unresolved_conflict(api_environment):
    from src.react_api import create_app
    enroll(api_environment,duplicate=True)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        src=login(c,"member")
        conflict, = c.get(src+"/stores/territory?view=transfers").json()["conflicts"]
        assert conflict["store"]=="4101"
        assert action(c,src,"transfer",recipient=4,ids=[1]).status_code==409
        assert action(c,src,"pool",ids=[1]).status_code==409
        row, = upload(c,src,"Store Number,City\n4101,Test\n").json()["ownership"]["conflicts"]
        assert not row["request_from"]


def test_asm_ownership_browser(api_environment, monkeypatch):
    enroll(api_environment)
    run_browser_workflow(monkeypatch, "asm_ownership.cjs")


def test_asm_xlsx_permissions_pool_and_reactivation(api_environment):
    from io import BytesIO
    from openpyxl import Workbook
    from src.react_api import create_app
    enroll(api_environment)
    workbook = Workbook()
    for line in (["Store Number","City"],["#4101","Lake"],[5100,"East"],[6399,"West"]):
        workbook.active.append(line)
    buf=BytesIO()
    workbook.save(buf)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        dst=login(c,"outside")
        def excel(action, **args):
            return c.post(dst+"/store-import/"+action, params={"name":"Territory.xlsx",**args},
                          content=buf.getvalue(),headers={"Content-Type":"application/octet-stream"})
        scan=excel("preview").json()
        assert scan["ownership"]["conflicts"][0]["owner"]=="member Sample (#3)"
        assert excel("apply",fingerprint=scan["fingerprint"]).json()["created"]==1
        with api_environment.begin() as db:
            db.exec_driver_sql("""insert into fp_outside.stores(store_number,active,created_at,updated_at)
                        values ('04101',false,now(),now())""")
            identifier,stamp=db.exec_driver_sql("select id,updated_at from fp_outside.stores where store_number='04101'").one()
        assert c.patch(dst+f"/stores/{identifier}",json=dict(version=stamp.isoformat(),active=True)).status_code==409
        src=login(c,"member")
        draft=action(c,src,'transfer',ids=[1],recipient=4,reason='A').json()
        assert action(c,src,'transfer',ids=[1],recipient=4,reason='B',review=draft['review'],confirm=True).status_code==409
        pool=confirm(c,src,"pool",ids=[1])["batch"]
        login(c,"outside")
        assert excel("preview").json()["ownership"]["conflicts"][0]["reason"]=="Unassigned Stores"
        assert c.post(dst+"/stores",json={"store_number":"4101","latitude":41,"longitude":-81}).status_code==409
        confirm(c,dst,"claim",batch=pool)
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select id,store_number from fp_outside.stores where active and store_number='04101'").one()==(identifier,'04101')
        login(c,"manager")
        restricted=upload(c,src,"Store Number,City\n5100,East\n").json()["ownership"]["conflicts"][0]
        assert not restricted["owner"] and not restricted["request_from"] and not restricted["address"]
        assert c.get(src+"/stores/territory?view=counts").status_code==403


def test_asm_simultaneous_pool_claims(api_environment):
    from src.models import Base
    from src.react_api import create_app
    seed_sharing(api_environment)
    with api_environment.begin() as db:
        db.exec_driver_sql("create schema fp_manager; set local search_path to fp_manager")
        Base.metadata.create_all(db)
        db.exec_driver_sql("update public.fp_asm_members set group_key='OH' where user_id=2")
        db.exec_driver_sql(SQL)
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        batch=confirm(c,login(c,'member'),'pool',ids=[2,3])["batch"]
    barrier=Barrier(2)
    def claim(user):
        with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
            path=login(c,user)
            review=action(c,path,"claim",batch=batch).json()["review"]
            barrier.wait(timeout=15)
            return action(c,path,"claim",batch=batch,review=review,confirm=True).status_code
    with ThreadPoolExecutor(2) as pool:
        statuses=sorted(pool.map(claim,["manager","outside"]))
        assert statuses in ([200,403],[200,409])
    with api_environment.connect() as db:
        assert db.exec_driver_sql("""select count(*) from public.fp_asm_active_keys
            where group_key='OH' and store_key in ('4201','4202') and copies=1""").scalar()==2
        assert db.exec_driver_sql("""select count(*) from (
            select store_number from fp_outside.stores where active and store_number in ('4201','4202')
            union all select store_number from fp_manager.stores where active and store_number in ('4201','4202')
            ) active""").scalar()==2
        assert db.exec_driver_sql("select jsonb_array_length(events) from public.fp_store_transfers where state='claimed'").scalar()==2


def test_asm_return_transfer_preserves_local_number(api_environment):
    from src.react_api import create_app
    enroll(api_environment)
    with api_environment.begin() as db:
        db.exec_driver_sql("""insert into fp_outside.stores(store_number,active,created_at,updated_at)
                        values ('04201',false,now(),now())""")
    with TestClient(create_app(),base_url=ORIGIN,headers={"Origin":ORIGIN}) as c:
        src = login(c,"member")
        batch = confirm(c,src,"transfer",ids=[2],recipient=4)["batch"]
        dst = login(c,"outside")
        confirm(c,dst,"accept",batch=batch)
        with api_environment.connect() as db:
            identifier = db.exec_driver_sql("select id from fp_outside.stores where active and store_number='04201'").scalar_one()
        returning = confirm(c,dst,"transfer",ids=[identifier],recipient=3)["batch"]
        login(c,"member")
        confirm(c,src,"accept",batch=returning)
        content = "Store Number,City\n04201,Home\n"
        preview = upload(c,src,content).json()
        assert preview["ownership"]["existing"] == 1
        assert upload(c,src,content,preview["fingerprint"]).is_success
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select store_number,active from fp_member.stores where id=2").one()==("4201",True)
            assert not db.exec_driver_sql("select active from fp_outside.stores where store_number='04201'").scalar_one()


def test_asm_application_guards_before_ownership_migration(api_environment):
    from src.react_api import create_app
    seed_sharing(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as c:
        dst = login(c, "outside")
        stores = "Store Number,City\n04101,Town\n"
        rejected = upload(c, dst, stores).json()
        assert rejected["ownership"]["conflicts"][0]["request_from"] == 3
        assert upload(c, dst, stores, rejected["fingerprint"]).status_code == 409
        assert c.post(dst+"/stores", json=dict(store_number="04101", latitude=41, longitude=-81)).status_code == 409
        assert c.post("/api/my-modules", json=dict(previous=[], module="Areas & Maps", enabled=False)).is_success
        conflict, = upload(c, dst, stores).json()["ownership"]["conflicts"]
        assert not any(conflict.get(k) for k in ("address", "owner", "request_from"))
        assert action(c, dst, "request", owner=3, numbers=["4101"]).status_code == 403
        assert c.get(dst+"/stores/territory?view=counts").status_code == 403
        src = login(c, "member")
        assert c.get(src+"/stores/territory?view=counts").json() == dict(incoming=0, outgoing=0)


def test_asm_new_work_blocks_stale_approval(api_environment):
    from src.react_api import create_app
    enroll(api_environment)
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as c:
        batch = confirm(c, login(c,"outside"), "request", owner=3, numbers=["4101"])["batch"]
        src = login(c,"member")
        preview = action(c, src, "approve", batch=batch).json()
        with api_environment.begin() as db:
            db.exec_driver_sql("""insert into fp_member.deferred_work_orders(store_id,title,status,created_at,updated_at)
                            values(1,'New responsibility','Available',now(),now())""")
        stale = action(c, src, "approve", batch=batch, review=preview["review"], confirm=True)
        assert stale.status_code == 409 and "responsibilities changed" in stale.text
        assert c.get(src+"/stores/territory?view=counts").json()["incoming"] == 1
        confirm(c, src, "reject", batch=batch)
        with api_environment.connect() as db:
            assert db.exec_driver_sql("select active from fp_member.stores where id=1").scalar_one()
            assert db.exec_driver_sql("select count(*) from fp_outside.stores where store_number='4101'").scalar() == 0
