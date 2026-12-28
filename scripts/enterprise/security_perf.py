"""Compare approved in-process operations in new, temporary PostgreSQL labs.

Run as a module from an isolated test checkout. Output contains aggregates only.
"""
import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from time import perf_counter, process_time
from unittest.mock import patch

from sqlalchemy import URL, event
from starlette.testclient import TestClient

from . import analytics, directory, lab, load


@contextmanager
def private_lab():
    # Use a dedicated temporary subtree, even for PostgreSQL and generated files.
    base = Path(tempfile.gettempdir()).resolve()
    root = Path(tempfile.mkdtemp(prefix="field-planner-react-test.", dir=base))
    data = root/"pg"
    assert root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0
    assert root.parent == base and len(str(root)) < 80
    ctl = ["pg_ctl", "-D", data, "-w", "-t", "40"]
    args = ["-h", root, "-p", "5432"]

    def pg(*cmd):
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def configure(path, database="national"):
        # Bind the fixture helpers to this exact newly allocated private directory.
        assert path == root and re.fullmatch("national[0-9]*", database)
        url = URL.create("postgresql+psycopg2", database=database, query={"host": str(root), "port": "5432"})
        os.environ.update(FIELD_PLANNER_API_DATABASE_URL=str(url),
                          FIELD_PLANNER_DATABASE_INSTANCE_ID="national-test",
                          FIELD_PLANNER_API_ORIGIN=lab.ORIGIN)
        return str(url)

    def clone(db):
        assert re.fullmatch("national[0-9]+", db)
        pg("createdb", *args, "-T", "national", db)

    try:
        pg("initdb", "-D", data, "--auth-local=trust", "--auth-host=reject", "--no-locale", "--encoding=UTF8")
        pg(*ctl, "-l", root/"server.log", "-o",
           f"-h '' -k {root} -c jit=off -c max_locks_per_transaction=256", "start")
        pg("createdb", *args, "national")
        with patch.object(lab, "configure", configure):
            lab.bootstrap(root)
            yield root, clone
    finally:
        if (data/"postmaster.pid").exists():
            pg(*ctl, "-m", "fast", "stop")
        if not (data/"postmaster.pid").exists():
            shutil.rmtree(root)


def guard(engine):
    sample = load.guard(engine)
    if sample[0] < 2048:
        raise RuntimeError("Low memory")
    return sample


class Meter:
    def __init__(self, engine):
        self.engine = engine
        self.records = []
        self.queries = []
        self.tag = ""
        self.active = False
        event.listen(engine, "before_cursor_execute", self.before)
        event.listen(engine, "after_cursor_execute", self.after)

    def before(self, conn, cursor, stmt, params, ctx, many):
        if self.active:
            ctx._timer = perf_counter()

    def after(self, conn, cursor, stmt, params, ctx, many):
        if self.active:
            self.queries.append(1000*(perf_counter()-ctx._timer))

    def call(self, tag, method, path, **kw):
        self.tag = tag
        self.queries.clear()
        mem, rss, total, idle = load.resources()
        guard(self.engine)
        self.active = True
        cpu, start = process_time(), perf_counter()
        try:
            response = method(path, **kw)
            ms, cpu_ms = 1000*(perf_counter()-start), 1000*(process_time()-cpu)
        finally:
            self.active = False
        available, resident, end, rest = load.resources()
        host = round(100*(1-(rest-idle)/max(1, end-total)), 1)
        assert response.status_code == 200
        self.records.append(dict(operation=tag, ms=round(ms,2), cpu_ms=round(cpu_ms,2),
            sql=len(self.queries), sql_ms=round(sum(self.queries),2), size=len(response.content),
            rss_mib=max(rss,resident), available_mib=min(mem,available), host_busy=host))
        return response

    def user(self, app, name):
        client = TestClient(app, base_url=lab.ORIGIN, headers={"Origin":lab.ORIGIN})
        self.call("Login", client.post, "/api/login", json=dict(identifier=name,password=lab.PASSWORD))
        return client


def run(app, meter):
    from src.react_pmt_planning import MODES

    ids = lab.users(meter.engine)
    uid = ids["asm01"]
    area = f"/api/workspaces/{uid}/"
    client, manager = meter.user(app, "asm01"), meter.user(app, "rsm01")
    call = meter.call
    with meter.engine.connect() as conn:
        pairs = conn.exec_driver_sql("""
            select id, assigned_pmt_employee_id, store_number from fp_asm01.stores where active order by id
        """).all()
    employees = defaultdict(list)
    for store, person, _ in pairs:
        employees[person].append(store)
    numbers = {r[2] for r in pairs}
    assert len(employees) == 13 and len(numbers) == 500
    plan = dict(start="2027-01", end="2027-06", default_target=8, name="January control",
                technicians=[dict(id=person, stores=stores) for person, stores in employees.items()],
                mode=MODES[0], direction="North to South", publication="new-cycle")
    review = call("Review PMT", client.post, area+"pmt-planning/publish-review", json=plan).json()
    assert not review["blocked"] and not review["unscheduled"]
    saved = call("Publish PMT", client.post, area+"pmt-planning/publish-new-cycle",
                 json=dict(plan, signature=review["signature"], confirm=True)).json()
    assert saved["created"] == 500
    with meter.engine.connect() as conn:
        stops = conn.exec_driver_sql("""
            select store_id,employee_id,schedule_date,sequence_number from fp_asm01.schedule_items
        """).all()
    assert len(stops) == 500
    assert {(r[0],r[1]) for r in stops} == {(r[0],r[1]) for r in pairs}
    assert set(stops) == {(r["store_id"],r["employee_id"],date.fromisoformat(str(r["schedule_date"])[:10]),
                           r["sequence_number"]) for r in review["draft"]}

    first,last = date(2027,1,1),date(2027,1,31)
    _, names, stores = analytics._directory(meter.engine, uid, first, last)
    cycle, equipment, totals = analytics._equipment(uid, names, stores[:48], last)
    orders, statuses = analytics._orders(uid, stores, last, 48)
    gps, visits = analytics._gps(stores, first, last, 60)
    headers = {"Content-Type":"application/octet-stream"}
    snapshot = None
    for module, columns, rows in [("equipment",analytics.EQ_HEADER,equipment), ("work-orders",analytics.WO_HEADER,orders)]:
        path = area+module+"/import"
        payload = analytics._workbook(columns, rows)
        params = dict(name="January.xlsx")
        preview = call(module+" XLSX review",client.post,path,content=payload,headers=headers,params=params).json()
        params.update(confirm="true", digest=preview["digest"])
        if module == "equipment":
            params.update(sheet=preview["sheet"],cycle=cycle,date=str(last))
        result = call(module+" XLSX save",client.post,path,content=payload,headers=headers,params=params).json()
        if module == "equipment":
            assert result["created"]
            snapshot = result["id"]
        else:
            assert result["work_order_count"] == len(statuses)
    call("GPS rules",manager.post,area+"gps/shared",json={"rules":{"qualifying":10}})
    profile = {"profile":{"timezone":"America/New_York","dates":"ISO","distance":"mi","coverage":"partial"}}
    for op in ("review","save"):
        result = call("GPS CSV "+op,manager.post,area+"gps/upload",content=gps,
            params={"name":"Daily.csv"},headers={**headers,"X-GPS-Profile":json.dumps(profile)}).json()
        if op == "review":
            profile["confirm"] = result["token"]
    assert result["counts"]["added"] == 120
    print("Published and imported", flush=True)

    for _ in range(3):
        dash = call("Dashboard",client.get,area+"dashboard").json()
        assert dash["active_stores"] == 500 and dash["active_employees"] == 26
        number = pairs[123][2]
        search = call("Store search",client.get,area+"store-register",params={"q":number}).json()
        assert [r["store_number"] for r in search["rows"]] == [number]
        managed = call("RSM dashboard",manager.get,"/api/managed-dashboard").json()
        assert not managed["unavailable"] and managed["distinct"]["stores"] == 1000
        report = call("RSM report",manager.post,f"/api/workspaces/{ids['rsm01']}/reports/preview",
            json=dict(type="Manager Roll-Up",scope="managed",range="Custom Date Range",
                      start=str(first),end=str(last))).json()
        assert int(report["summary"]["Active Stores"]) == 1000
        loaded = call("Load PMT",client.get,area+"published-schedules/"+str(saved["run_id"])).json()
        assert len(loaded) == 500 and {r["store_number"] for r in loaded} == numbers
        eq = call("Equipment report",client.get,area+"dashboard/equipment",params={"snapshot":snapshot}).json()
        assert eq["totals"] == totals
        wo = call("Work order analytics",client.get,area+"work-orders",params={"presence":"latest","size":100}).json()
        assert {r["work_order_id"]:r["normalized_status"] for r in wo["rows"]} == statuses
        summary = call("GPS analytics",manager.post,area+"gps/report",
            json={"filters":{"start":str(first),"end":str(last)},"tables":{"gps.overview":1}}).json()
        actual = summary["tables"]["gps.overview"]["rows"][0]
        assert {k:actual[k] for k in visits} == visits
    post = client.post
    client.post = lambda url, **kw: call("Export "+kw["json"]["format"],post,url,**kw)
    analytics._download(client,area,"equipment.orders",{"snapshot":snapshot},96,[r[1] for r in equipment])
    client.close()
    manager.close()
    return dict(stores=len(numbers), employees=dash["active_employees"], scheduled=len(stops),
        regional_stores=managed["distinct"]["stores"],equipment=totals, orders=len(statuses),
        gps=visits, xlsx_records=96, pdf_records=96)


def benchmark(output, repeats):
    for key in list(os.environ):
        if key not in {"LANG", "LC_ALL", "PATH", "PYTHONPATH", "LD_LIBRARY_PATH", "TMPDIR",
                       "HOME", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VIRTUAL_ENV"}:
            del os.environ[key]
    lab.isolate()
    logging.disable(logging.CRITICAL)
    with private_lab() as (root, clone):
        print("New private lab", flush=True)
        with lab.api(root) as app:
            engine = app.state.engine
            guard(engine)
            with engine.connect() as db:
                assert db.exec_driver_sql("show data_directory").scalar() == str(root/"pg")
                assert not db.exec_driver_sql("show listen_addresses").scalar()
            admin = lab.login(app,"steward")
            for name, parent in lab.hierarchy(2,1,1).items():
                lab.onboard(admin,name,parent)
            admin.close()
            for area in range(2):
                directory.seed_area(app,area)
                guard(engine)
        results = []
        for i in range(repeats):
            print("Trial", i+1, flush=True)
            target = f"national{i+1}"
            clone(target)
            with lab.api(root,target) as app:
                meter = Meter(app.state.engine)
                current = guard(meter.engine)
                try:
                    checks = run(app,meter)
                except Exception:
                    print("Check failed after", meter.tag, flush=True)
                    raise
                if i:
                    assert checks == results[0]["checks"]
                results.append(dict(checks=checks, measurements=meter.records, start_mib=current[-1],
                                    end_mib=guard(meter.engine)[-1]))
                output.write_text(json.dumps(results,indent=2)+"\n")
            print("Complete",len(meter.records),"calls",flush=True)


def summarize(paths):
    """Summarize one or more independent trials. Publish only aggregate values."""
    from statistics import median

    runs = [r for path in paths for r in json.loads(path.read_text())]
    assert runs and all(r["checks"] == runs[0]["checks"] for r in runs)
    metrics = defaultdict(list)
    counts = [len(trial["measurements"]) for trial in runs]
    assert min(counts) == max(counts) == 37
    for trial in runs:
        for record in trial["measurements"]:
            metrics[record["operation"]].append(record)
    med = {}
    for name, records in metrics.items():
        assert re.fullmatch(r"[A-Za-z -]+", name)
        med[name] = {key: median(r[key] for r in records)
                     for key in ("ms", "cpu_ms", "sql", "sql_ms", "size")}
        med[name].update(count=len(records), low=min(r["ms"] for r in records),
                         high=max(r["ms"] for r in records))
    return runs, med


def table(paths, other):
    from statistics import median

    runs, first = summarize(paths)
    following, second = summarize(other) if other else ([], {})
    if following:
        assert runs[0]["checks"] == following[0]["checks"]
        assert first.keys() == second.keys()
    for label, group in [("Reference", runs), ("Comparison", following)]:
        if not group:
            continue
        records = [record for trial in group for record in trial["measurements"]]
        print(f"{label} • {len(group)} copies, {len(records)} responses. "
              f"Median host busy sample {median(r['host_busy'] for r in records):.1f}%, "
              f"peak sampled RSS {max(r['rss_mib'] for r in records)} MiB, "
              f"minimum available memory {min(r['available_mib'] for r in records)} MiB. "
              f"SQL statements per trial ranged from "
              f"{min(sum(m['sql'] for m in t['measurements']) for t in group)} to "
              f"{max(sum(m['sql'] for m in t['measurements']) for t in group)}.")
        print()
    print("| Workflow | Samples | Wall ms | Range ms | CPU ms | SQL calls | SQL ms |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for name in first:
        def fmt(row):
            return [str(row["count"]), f'{row["ms"]:.1f}',
                    f'{row["low"]:.1f}–{row["high"]:.1f}', f'{row["cpu_ms"]:.1f}',
                    f'{row["sql"]:g}', f'{row["sql_ms"]:.1f}']
        cells = fmt(first[name])
        if second:
            cells = [f"{a} → {b}" for a,b in zip(cells,fmt(second[name]))]
        print(f"| {name} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--summary", type=Path, nargs="+")
    parser.add_argument("--compare", type=Path, nargs="+")
    parser.add_argument("--repeats",type=int,choices=range(1,7),default=3)
    options = parser.parse_args()
    if __debug__ and options.summary and not options.output:
        table(options.summary, options.compare)
        raise SystemExit(0)
    if not __debug__ or not options.output or options.output.exists() or options.summary or options.compare:
        parser.error("Enable assertions and specify a new output file")
    try:
        benchmark(options.output, options.repeats)
    except Exception as exc:
        import traceback
        print("Stopped",type(exc).__name__, [f.lineno for f in traceback.extract_tb(exc.__traceback__)
              if f.filename.endswith("security_perf.py")], flush=True)
        raise SystemExit(1) from None
