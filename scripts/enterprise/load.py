"""Bounded ASGI session waves with process and database observations."""
import math
import shutil
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

from sqlalchemy import event

from starlette.testclient import TestClient

from .lab import ORIGIN, PASSWORD, users


def percentile(values, fraction):
    return round(sorted(values)[math.ceil(len(values)*fraction)-1],2)


def resources():
    available = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])//1024
    resident = int(Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0])//1024
    ticks = list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return available, resident, sum(ticks), ticks[3]+ticks[4]


def guard(engine):
    available,rss,*_ = resources()
    with engine.connect() as db:
        count, waits, size = db.exec_driver_sql("""select count(*),count(*) filter(where wait_event_type='Lock'),
            pg_database_size(current_database())/1048576 from pg_stat_activity where datname=current_database()""").one()
    if available < 1400 or rss > 2900 or shutil.disk_usage("/tmp").free < 5*2**30 or count>=70:
        raise RuntimeError("Resource threshold reached. Stop and inspect the local lab.")
    return available,rss,count,waits,size


def wave(app, areas, sessions, rounds=6, *, paced=False):
    assert 1 <= sessions <= 50 and 1 <= rounds <= 50
    engine = app.state.engine
    ids = users(engine)
    names = [f"asm{i+1:02}" for i in range(areas)]
    if sessions>areas:
        names += [n for n in ids if n.startswith(("rsm","dir","vp"))]
    names = [names[i%len(names)] for i in range(sessions)]
    queries, samples, results = [], [guard(engine)], []
    stop = threading.Event()
    lock = threading.Lock()
    active = peak = 0

    def observe():
        while not stop.wait(.25):
            try:
                samples.append(guard(engine))
            except Exception:
                stop.set()
                break

    def before(conn,cursor,sql,params,ctx,many):
        ctx._national_begin = perf_counter()

    def after(conn,cursor,sql,params,ctx,many):
        queries.append((perf_counter()-ctx._national_begin)*1000)

    def worker(job):
        nonlocal active, peak
        i,name = job
        begin = perf_counter()
        client = TestClient(app,base_url=ORIGIN,headers={"Origin": ORIGIN})
        try:
            status = client.post("/api/login",json=dict(identifier=name,password=PASSWORD)).status_code
        except Exception as exc:
            status = type(exc).__name__
        results.append(("login", (perf_counter()-begin)*1000,status))
        if status != 200:
            client.close()
            return
        path = f"/api/workspaces/{ids[name]}/"
        for j in range(rounds):
            if stop.is_set():
                break
            pause = .1 + ((i*17+j*31)%55)/100
            if stop.wait(pause * (10 if paced else 1)):
                break
            if name.startswith("asm"):
                endpoint = ("dashboard","store-register?q=Trail","employee-register","store-register",
                            "dashboard","store-register?format=csv")[(i+j)%6]
                url = path+endpoint
            else:
                endpoint = "managed-dashboard"
                url = "/api/"+endpoint
            with lock:
                active += 1
                peak = max(active, peak)
            begin = perf_counter()
            try:
                res = client.get(url)
                status = res.status_code
                if status==200 and endpoint=="managed-dashboard" and res.json()["unavailable"]:
                    status = 206
            except Exception as exc:
                status = type(exc).__name__
            finally:
                with lock:
                    active -= 1
            results.append((endpoint,(perf_counter()-begin)*1000,status))
        client.close()

    event.listen(engine,"before_cursor_execute",before)
    event.listen(engine,"after_cursor_execute",after)
    watch = threading.Thread(target=observe)
    watch.start()
    _,_,cpu,idle = resources()
    begin = perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=sessions) as pool:
            list(pool.map(worker,enumerate(names)))
        if stop.is_set():
            raise RuntimeError("Interrupted load")
    finally:
        stop.set()
        watch.join()
        event.remove(engine,"before_cursor_execute",before)
        event.remove(engine,"after_cursor_execute",after)
    elapsed = perf_counter()-begin
    _,_,end,waiting = resources()
    groups = defaultdict(list)
    for key,duration,status in results:
        groups[key].append(duration)
        groups["all"].append(duration)
    errors = Counter(str(s) for _,_,s in results if s != 200)
    return dict(paced=paced,sessions=sessions,accounts=len(set(names)),peak_get=peak,seconds=round(elapsed,2),
        rps=round((len(results)-sum(errors.values()))/elapsed,2),errors=dict(errors),
        db_mb=samples[-1][-1],cpu=round(100*(1-(waiting-idle)/(end-cpu)),1),
        available_mb=min(v[0] for v in samples),rss_mb=max(v[1] for v in samples),
        connections=max(v[2] for v in samples),waits=max(v[3] for v in samples),
        ms={k:[len(v),percentile(v,.5),percentile(v,.95),percentile(v,.99) if len(v)>=100 else None]
            for k,v in dict(groups,sql=queries).items()})
