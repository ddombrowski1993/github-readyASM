"""One larger synthetic reporting month on a fresh private nationalvolume clone."""
import argparse
import csv
import json
import re
import threading
from collections import defaultdict
from contextlib import ExitStack
from datetime import date, timedelta
from io import StringIO
from time import perf_counter

from . import analytics, lab, load

FIRST, LAST = date(2029, 1, 1), date(2029, 1, 31)


def fleet(stores, first, last, volume):
    """Twenty working days per technician with short and return stops."""
    groups = defaultdict(list)
    for number, person, identifier, _ in stores:
        groups[person, identifier].append(number)
    assert len(groups) == 13 and min(map(len, groups.values())) >= 32
    dates = [first+timedelta(days=i) for i in range(1, last.day)]
    days = [d for d in dates if d.weekday() < 5][:20]
    stream = StringIO()
    output = csv.writer(stream)
    output.writerow(analytics.GPS_HEADER)
    for vehicle, ((name, identifier), assigned) in enumerate(sorted(groups.items())):
        for i, day in enumerate(days):
            for j, hour in enumerate((8, 13)):
                index = i*2+j
                store = assigned[index % 32]
                minutes = 7 if index % 5 == 0 else 45
                row = [f"Van-{vehicle}", name, day, f"{hour:02}:00", "EST", f"{hour+1:02}:00", "EST",
                       f"{hour+1:02}:{minutes:02}", 3600, 60*minutes, f"{minutes} minutes", 0,
                       30 if not j else 12, "Depot" if not j else "Shop", "Shop",
                       store, identifier, "", ""]
                output.writerow(row)
                if not (vehicle or i or j):
                    output.writerow(row)
                    output.writerow([*row[:-2], 95, -82])
    assert volume == 520
    return stream.getvalue().encode(), dict(visits=520, unique_stores=416, repeat_visits=104,
        qualifying_visits=416, store_minutes=416*45+104*7, travel_minutes=520*60, miles=260*42)


def compare(manager, client, uid, engine, primary):
    _, names, stores = analytics._directory(engine, uid, FIRST, LAST)
    cycle, rows, _ = analytics._equipment(uid, names, stores[:60], LAST)
    # Deliberately higher completion in a smaller reporting sample.
    rows = [(*r[:7], "Accepted" if i % 10 == 0 else "Closed Complete", r[8]) for i, r in enumerate(rows)]
    payload = analytics._workbook(analytics.EQ_HEADER, rows)
    path = f"/api/workspaces/{uid}/equipment/import"

    def upload(**options):
        return lab.checked(client.post(path, params=dict(name="small.xlsx", **options),
            headers={"Content-Type": "application/octet-stream"}, content=payload))

    preview = upload()
    assert preview["valid"] and len(rows) == 120
    assert upload(confirm="true", digest=preview["digest"], sheet=preview["sheet"],
                  cycle=cycle, date=str(LAST))["created"]
    result = lab.checked(manager.get("/api/managed-dashboard/equipment",
        params={"period": f"{LAST} · {cycle}"}))
    assert len(result["sources"]) == 2 and not (result["conflicts"] or result["duplicates"])
    eligible = primary["equipment_eligible"]+120
    closed = primary["equipment_closed"]+108
    assert result["totals"] == dict(eligible=eligible, closed=closed, completion=closed/eligible,
        total=primary["equipment"]+120, outstanding=eligible-closed)
    assert sorted((row["closed"], row["eligible"]) for row in result["rankings"]["asm"]) == sorted(
        [(108,120), (primary["equipment_closed"],primary["equipment_eligible"])])
    return dict(summary=result["totals"], missing_areas=len(result["missing"]))


def run(app):
    engine = app.state.engine
    ids = lab.users(engine)
    with engine.connect() as db:
        assert not db.exec_driver_sql("show listen_addresses").scalar()
        assert db.exec_driver_sql("select metadata_value from public.app_metadata where metadata_key='database_instance_id'").scalar() == "national-test"
        assert db.exec_driver_sql("select count(*) from fp_asm30.equipment_reporting_snapshots").scalar() == 24
        assert not db.exec_driver_sql("select count(*) from fp_asm29.equipment_reporting_snapshots").scalar()
        old = dict(db.exec_driver_sql("select work_order_id, normalized_status from fp_asm30.pm_work_order_snapshots").all())
        assert len(old) == 1154
    samples = []
    stop = threading.Event()

    def sample():
        values = load.guard(engine)
        if values[0] < 2304 or stop.is_set():
            raise RuntimeError("Stop and inspect memory before another trial")
        samples.append(values)

    def watch():
        while not stop.wait(.25):
            try:
                sample()
            except Exception:
                stop.set()
                break

    measures = []
    with ExitStack() as stack:
        def session(name):
            sample()
            client = lab.login(app, name)
            stack.callback(client.close)
            original = client.request

            def timed(method, url, **kwargs):
                sample()
                start = perf_counter()
                response = original(method, url, **kwargs)
                ms = round((perf_counter()-start)*1000, 1)
                endpoint = url.split("/")[-1]
                if endpoint == "import":
                    endpoint = url.split("/")[-2]+"."+endpoint
                if endpoint == "section-export":
                    endpoint = kwargs["json"]["sections"][0]+"."+kwargs["json"]["format"]
                measures.append((endpoint, response.status_code, ms, len(kwargs.get("content") or b""), len(response.content)))
                print(measures[-1], flush=True)
                return response

            client.request = timed
            return client

        primary, small, manager = session("asm30"), session("asm29"), session("rsm04")
        observer = threading.Thread(target=watch)
        observer.start()
        try:
            _, _, stores = analytics._directory(engine, ids["asm30"], FIRST, LAST)
            _, expected = analytics._orders(ids["asm30"], stores, LAST, 1060)
            result = analytics.month(primary, ids["asm30"], FIRST, manager=manager,
                equipment_stores=500, work_orders=1060, gps_trips=520, gps_source=fleet, exports=True)
            print(result, flush=True)
            for presence, truth in (("latest", expected), ("retained", old)):
                found = {}
                for i in range(0, len(truth), 250):
                    reply = lab.checked(primary.get(f"/api/workspaces/{ids['asm30']}/work-orders",
                        params=dict(presence=presence, size=250, page=1+i//250)))
                    assert reply["total"] == len(truth)
                    for row in reply["rows"]:
                        assert row["work_order_id"] not in found
                        found[row["work_order_id"]] = row["normalized_status"]
                assert found == truth
            weighted = compare(manager, small, ids["asm29"], engine, result)
            sample()
        finally:
            stop.set()
            observer.join()
        assert sum(status == 400 for _, status, *_ in measures) == 1
        print(json.dumps(dict(primary=result, regional=weighted, requests=len(measures),
            initial_mib=samples[0][-1], final_mib=samples[-1][-1], peak_rss=max(s[1] for s in samples),
            min_available=min(s[0] for s in samples), peak_connections=max(s[2] for s in samples),
            lock_waiters=max(s[3] for s in samples))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("socket")
    parser.add_argument("--database", default="nationalvolume")
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch("nationalvolume[0-9]*", args.database):
        parser.error("Requires assertions enabled and a fresh nationalvolume clone")
    lab.isolate()
    with lab.api(args.socket, args.database) as application:
        run(application)
