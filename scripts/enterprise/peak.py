"""One bounded mixed workload. Requires a fresh clone of the mature national fixture."""
import argparse
import csv
import json
import re
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from email import message_from_bytes, policy
from io import BytesIO, StringIO
from time import perf_counter, sleep

from openpyxl import load_workbook
from sqlalchemy import event

from . import analytics, lab, load


def require_clone(engine):
    with engine.connect() as db:
        name, host, identity = db.exec_driver_sql("""
            select current_database(), inet_server_addr(), metadata_value
            from public.app_metadata where metadata_key='database_instance_id'
        """).one()
        if (not __debug__ or host or not re.fullmatch("nationalpeak[0-9]*", name)
                or identity != "national-test" or db.exec_driver_sql("show listen_addresses").scalar()):
            raise RuntimeError("Requires a private nationalpeak clone with assertions enabled")
        assert db.exec_driver_sql("select max(as_of) from fp_asm30.equipment_reporting_snapshots").scalar() == date(2028,12,31)
        assert not db.exec_driver_sql("select count(*) from fp_asm28.gps_batches").scalar()
        for area in ("asm02", "asm03"):
            assert not db.exec_driver_sql(f"select count(*) from fp_{area}.schedule_items where schedule_date >= '2029-01-01'").scalar()


def run(app):
    engine = app.state.engine
    require_clone(engine)
    ids = lab.users(engine)
    samples = [load.guard(engine)]
    readings, sql_ms, sessions = [], [], []
    stop, lock = threading.Event(), threading.Lock()
    active = peak = 0

    def monitor():
        while not stop.wait(.2):
            try:
                samples.append(load.guard(engine))
            except Exception:
                stop.set()
                return

    def sign_in(name):
        client = lab.login(app, name)
        sessions.append((name, client))
        request = client.request

        def instrument(method, url, **kwargs):
            nonlocal active, peak
            endpoint = re.sub(r"^/api/(?:workspaces/\d+/)?", "", str(url).split("?")[0])
            for attempt in range(8):
                if stop.is_set():
                    raise RuntimeError("Resource monitor interrupted the workload")
                with lock:
                    active += 1
                    peak = max(active, peak)
                started = perf_counter()
                code = 0
                try:
                    result = request(method, url, **kwargs)
                    code = result.status_code
                finally:
                    with lock:
                        readings.append((endpoint, code, (perf_counter()-started)*1000))
                        active -= 1
                # These two endpoints explicitly decline when another workbook
                # owns the process lock. Never retry an ambiguous outcome.
                if code != 429 or endpoint not in ("equipment/import","work-orders/import") or attempt == 7:
                    return result
                sleep(min(4, .3 * 2**attempt))

        client.request = instrument
        return client

    def path(name):
        return f"/api/workspaces/{ids[name]}/"

    def rows(statement):
        with engine.connect() as db:
            return db.exec_driver_sql(statement).all()

    def inventory(name):
        return {s for s, in rows(f"select store_number from fp_{name}.stores where active")}

    def history(name):
        return rows(f"""select id, schedule_date, store_id, employee_id, status
            from fp_{name}.schedule_items where schedule_date<'2029-01-01' order by id""")

    def receipts(name):
        return [rows(f"select count(*) from fp_{name}.{table}")[0][0] for table in
                ("equipment_reporting_snapshots", "pm_work_order_upload_runs", "gps_batches", "gps_events")]

    plans, imports = ("asm02","asm03"), ("asm28","asm30")
    old = {name:history(name) for name in plans}
    prior = {name:receipts(name) for name in imports}
    east = sum(len(inventory(f"asm{i:02}")) for i in range(10,24))
    previous_ids = {r for r, in rows("select work_order_id from fp_asm30.pm_work_order_snapshots where present_in_latest_upload")}
    new_ids = {f"W{ids['asm30']}-2901-{i}" for i in range(48)} | {f"X{ids['asm30']}-2029"}
    directory = inventory("asm17")

    def schedule(name, client):
        from src.react_pmt_planning import MODES
        owners = defaultdict(list)
        for store, employee in rows(f"""select s.id,e.id from fp_{name}.stores s
                join fp_{name}.employees e on e.id=s.assigned_pmt_employee_id
                where s.active and e.active order by e.id,s.id"""):
            owners[employee].append(store)
        expected = {(person,store) for person,stores in owners.items() for store in stores}
        body = dict(start="2029-01", end="2029-06", default_target=8, name="January peak",
                    technicians=[dict(id=p,stores=stores) for p,stores in owners.items()],
                    mode=MODES[0], direction="North to South", publication="new-cycle")
        base = path(name)+"pmt-planning/"
        review = lab.checked(client.post(base+"publish-review",json=body))
        assert not review["blocked"] and not review["unscheduled"]
        saved = dict(body, signature=review["signature"], confirm=True)
        result = lab.checked(client.post(base+"publish-new-cycle",json=saved))
        assert client.post(base+"publish-new-cycle",json=saved).status_code == 409
        assert result["created"] == len(expected)
        return expected

    def report(client):
        base = path("dir02")+"reports/"
        body = dict(type="Manager Roll-Up", scope="managed", range="Custom Date Range",
                    start="2028-12-01", end="2028-12-31")
        preview = lab.checked(client.post(base+"preview",json=body))
        assert int(preview["summary"]["Active Stores"]) == east
        book = load_workbook(BytesIO(client.post(base+"xlsx",json=dict(body,revision=preview["revision"])).content),read_only=True)
        assert int(dict(book["Summary"].values)["Active Stores"]) == east
        book.close()
        return east

    def writer(name, client, manager):
        return analytics.month(client, ids[name], date(2029,1,1), manager=manager,
                               equipment_stores=48, work_orders=48, gps_trips=60, exports=True)

    def observer(client):
        states = []
        for _ in range(8):
            latest = lab.checked(client.get(path("asm30")+"work-orders?presence=latest&size=100"))
            reported = {item["work_order_id"] for item in latest["rows"]}
            assert reported in (previous_ids,new_ids) and latest["total"] == len(reported)
            states.append("prior" if reported == previous_ids else "new")
            sleep(.35)
        return states

    def regional(client):
        expected = sum(len(inventory(f"asm{i:02}")) for i in range(1,5))
        for _ in range(3):
            dashboard = lab.checked(client.get("/api/managed-dashboard"))
            assert not dashboard["unavailable"] and dashboard["distinct"]["stores"] == expected
            sleep(.3)
        return expected

    def email(client):
        run = rows("select max(id) from fp_asm17.pmt_schedule_runs where status='Published'")[0][0]
        url = path("asm17")+f"published-schedules/{run}/email"
        option = lab.checked(client.post(url,json=dict(action="options")))
        mail = message_from_bytes(client.post(url,json=dict(action="eml", version=option["version"],
            fields=["name","scheduled","store","address","city","month","date","stop"])).content, policy=policy.default)
        assert mail["X-Unsent"] == "1" and not mail.get("To")
        body = mail.get_body(("plain",)).get_content()
        numbers = rows(f"""select s.store_number from fp_asm17.schedule_items i
            join fp_asm17.stores s on s.id=i.store_id where i.pmt_schedule_run_id={int(run)}""")
        assert numbers and all(n in body for n, in numbers)
        stores = client.get(path("asm17")+"store-register?format=csv&activity=active")
        records = list(csv.DictReader(StringIO(stores.content.decode("utf-8-sig"))))
        assert {r["store_number"] for r in records} == directory and len(records) == len(directory)
        return len(numbers)

    def privacy(client):
        own = lab.checked(client.get(path("asm18")+"dashboard"))
        assert own["active_stores"] == len(inventory("asm18"))
        for endpoint in ("gps/source?id=1","dashboard","work-orders","equipment"):
            assert client.get(path("asm30")+endpoint).status_code == 403
        assert client.get("/api/managed-dashboard").status_code == 403
        return 5

    def before(conn, cursor, query, params, context, many):
        context._peak_start = perf_counter()

    def after(conn, cursor, query, params, context, many):
        sql_ms.append((perf_counter()-context._peak_start)*1000)

    jobs = {
        **{name:(schedule,name,sign_in(name)) for name in plans},
        **{name:(writer,name,sign_in(name),sign_in(manager)) for name,manager in zip(imports,("rsm04","vp01"))},
        "director":(report,sign_in("dir02")), "regional":(regional,sign_in("rsm01")),
        "reading":(observer,sign_in("asm30")), "correspondence":(email,sign_in("asm17")),
        "access":(privacy,sign_in("asm18")),
    }
    gate = threading.Barrier(len(jobs), timeout=10)
    def invoke(fn,*args):
        gate.wait()
        start = perf_counter()
        try:
            return fn(*args)
        except Exception as error:
            print(fn.__name__,type(error).__name__, str(error)[:300],flush=True)
            raise
        finally:
            print(fn.__name__,round(perf_counter()-start,3),flush=True)

    event.listen(engine,"before_cursor_execute",before)
    event.listen(engine,"after_cursor_execute",after)
    watch = threading.Thread(target=monitor)
    watch.start()
    _,_,start_cpu,idle = load.resources()
    started = perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = {name:pool.submit(invoke,*job) for name,job in jobs.items()}
            results = {k:f.result() for k,f in futures.items()}
        if stop.is_set():
            raise RuntimeError("Peak interrupted")
    finally:
        elapsed = perf_counter()-started
        stop.set()
        watch.join()
        event.remove(engine,"before_cursor_execute",before)
        event.remove(engine,"after_cursor_execute",after)
        for _,client in sessions:
            client.close()
        print(Counter((endpoint,status) for endpoint,status,_ in readings if status != 200),flush=True)

    _,_,end_cpu,waiting = load.resources()
    for name in plans:
        saved = rows(f"""select employee_id,store_id from fp_{name}.schedule_items
            where schedule_date between '2029-01-01' and '2029-06-30' and work_type='PMT'""")
        assert len(saved) == len(set(saved)) and set(saved) == results[name]
        assert history(name) == old[name]
        results[name] = len(saved)
    for name in imports:
        assert [a-b for a,b in zip(receipts(name),prior[name])] == [1,1,1,120]
    fresh = lab.login(app,"asm30")
    check = lab.checked(fresh.get(path("asm30")+"work-orders?presence=latest&size=100"))
    fresh.close()
    assert {r["work_order_id"] for r in check["rows"]} == new_ids
    assert results["reading"] == sorted(results["reading"],reverse=True)
    durations = [t for _,s,t in readings if s==200]
    codes = Counter(s for _,s,_ in readings)
    assert codes[400]==2 and codes[403]==5 and codes[409]==2 and set(codes) <= {200,400,403,409,429}
    print(json.dumps(dict(results=results, accounts=len({s for s,_ in sessions}), sessions=len(sessions),
        workers=len(jobs), peak=peak, duration=round(elapsed,2), codes=codes, successful_rps=round(len(durations)/elapsed,2),
        median_ms=load.percentile(durations,.5), p95_ms=load.percentile(durations,.95),
        sql_count=len(sql_ms), sql_p95_ms=load.percentile(sql_ms,.95),
        connections=max(s[2] for s in samples), waiting=max(s[3] for s in samples),
        cpu=round(100*(1-(waiting-idle)/(end_cpu-start_cpu)),1), available=min(s[0] for s in samples),
        peak_rss=max(s[1] for s in samples), db_mib=samples[-1][-1], history=sum(map(len,old.values())))))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("socket")
    parser.add_argument("--database",default="nationalpeak",type=str)
    args = parser.parse_args()
    if not re.fullmatch("nationalpeak[0-9]*",args.database):
        parser.error("Only a disposable nationalpeak clone can be used.")
    lab.isolate()
    with lab.api(args.socket,args.database) as application:
        run(application)
