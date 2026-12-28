"""Replay two years of Ohio field visits in a private copy of the national fixture."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from io import BytesIO
from itertools import permutations
from math import acos, cos, radians, sin
from pathlib import Path
from random import Random
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import text

from . import lab


def distance(left, right):
    # Spherical law of cosines, independent of the scheduler's haversine helper.
    a, b = radians(left["latitude"]), radians(right["latitude"])
    c = radians(left["longitude"] - right["longitude"])
    return 3958.8 * acos(max(-1, min(1, sin(a)*sin(b) + cos(a)*cos(b)*cos(c))))


def miles(stops, start, end):
    points = [start, *stops] + ([end] if end else [])
    return sum(distance(a,b) for a,b in zip(points,points[1:]))


def geography(stores, post, home, hotel):
    cities = defaultdict(list)
    for s in stores:
        cities[s["city"]].append(s)
    sample = cities["Columbus"][:6] + cities["Wooster"][:1] + cities["Columbus"][6:7]
    assert len(sample) == 8
    result = {}
    for mode, end, locked in [("recommended",home,False),("recommended",hotel,False),
                              ("recommended",None,True),("closest",home,False),
                              ("furthest",home,False),("custom",home,False)]:
        def valid(order):
            if locked:
                return all(order[i]==sample[i] for i in (1,5))
            if mode=="custom":
                return list(order)==sample
            if mode in ("closest","furthest"):
                return order[0] == first
            return True

        first = (max if mode=="furthest" else min)(sample,key=lambda s:distance(home,s))
        best = min(miles(order,home,end) for order in permutations(sample) if valid(order))
        request = dict(mode=mode,day="2027-01-04",start=home,end=end or "last",preview=True,
                       stops=[dict(s,locked=locked and i in (1,5)) for i,s in enumerate(sample)])
        actual = post("route", **request)["route"]
        path = [next(s for s in sample if s["store_id"]==row["store_id"]) for row in actual["stops"]]
        assert len(path)==len(set(r["store_id"] for r in path))==8 and valid(path)
        assert abs(miles(path,home,end)-best)<.0001 and abs(actual["miles"]-best)<.1
        result[mode+"-"+(end["label"] if end else "locked")] = round(best,2)
    # Independent nearest-next alternative for a 45-stop route.
    source = Random(20270101).sample(stores,45)
    route, pool = [home], source.copy()
    while pool:
        stop = min(pool,key=lambda s:distance(route[-1],s))
        route.append(stop)
        pool.remove(stop)
    plan = post("route",mode="recommended",day="2027-01-04",start=home,preview=True,stops=source)["route"]
    assert sorted(s["store_id"] for s in plan["stops"]) == sorted(s["store_id"] for s in source)
    result["large"] = {"input":round(miles(source,home,home),1), "nearest":round(miles(route[1:],home,home),1),
                       "app":plan["miles"], "timeEstimate":plan["minutes"]}
    return result


def handoff(client, uid, operation, **options):
    path = f"/api/workspaces/{uid}/stores/territory"
    body = dict(action="handoff",operation=operation,**options)
    review = lab.checked(client.post(path,json=body))["review"]
    return lab.checked(client.post(path,json=dict(body,review=review,confirm=True)))["batch"]


def repeat_plan(app):
    """Check retries of the same annual planning attempt on a fresh branch."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = f"/api/workspaces/{lab.users(app.state.engine)['asm01']}/site-visits/"
    first, second = (lab.login(app,"asm01") for _ in range(2))
    if lab.checked(first.get(path+"list"))["total"]:
        raise ValueError("Repeat-submit trial requires a fresh branch")
    arguments = dict(start="2027-01-04",days=1,visits_per_day=2,workdays=["Monday"],
                     request_id=str(uuid5(NAMESPACE_URL, "2027-01-04#annual")))
    def submit(client):
        r = client.post(path+"plan",json=arguments)
        return dict(status=r.status_code, receipt=r.json())

    def state():
        appointments = lab.checked(first.get(path+"complete"))["visits"]
        keys = Counter((v["store_number"],v["scheduled_date"]) for v in appointments)
        return dict(rows=len(appointments), store_days=len(keys), repeats=sum(n-1 for n in keys.values()))

    sequential = [submit(first),submit(first)]
    assert [r["status"] for r in sequential] == [200, 200]
    assert [r["receipt"] for r in sequential] == [{"count":2}, {"count":2, "replayed":True}]
    after = state()
    assert after == dict(rows=2, store_days=2, repeats=0)
    arguments.update(start="2027-01-11", request_id=str(uuid5(NAMESPACE_URL, "2027-01-11#annual")))
    barrier = Barrier(2)
    def together(client):
        barrier.wait(timeout=15)
        return submit(client)

    with ThreadPoolExecutor(max_workers=2) as pool:
        concurrent = list(pool.map(together,[first,second]))
    assert sum(r == dict(status=200,receipt={"count":2}) for r in concurrent) == 1
    assert all(r["status"] == 409 or r["receipt"].get("count") == 2 for r in concurrent)
    recovered = submit(second)
    assert recovered == dict(status=200,receipt={"count":2,"replayed":True})
    final = state()
    assert final == dict(rows=4, store_days=4, repeats=0)
    return dict(sequential=sequential, after_sequential=after, concurrent=concurrent, recovered=recovered, final=final)


def territories(engine):
    """Compare actual PMT coverage with bounded exchanges. Never persist a proposal."""
    current, alternate, workload = [], [], []
    changes = 0
    for area in range(30):
        with lab.session(engine, f"asm{area+1:02}") as db:
            stores = db.execute(text("""
                select latitude,longitude,assigned_pmt_employee_id as owner from stores
                where active order by id
            """)).mappings().all()
            people = db.execute(text("""
                select id,home_latitude as latitude,home_longitude as longitude from employees
                where active and role='PMT' order by id
            """)).mappings().all()
        owners = [s["owner"] for s in stores]
        assert sorted(Counter(owners).values()) == [38]*7+[39]*6
        workload.extend(Counter(owners).values())
        costs = [{p["id"]:distance(store,p) for p in people} for store in stores]
        now = [c[o] for c,o in zip(costs,owners)]
        current.extend(now)
        offers = []
        for i, a in enumerate(owners):
            for j in range(i):
                b = owners[j]
                if a==b:
                    continue
                saving = now[i]+now[j]-costs[i][b]-costs[j][a]
                if saving>0 and max(costs[i][b],costs[j][a])<=max(now[i],now[j]):
                    offers.append((-saving,i,j))
        moved = set()
        future = owners.copy()
        for _, i,j in sorted(offers):
            if i not in moved and j not in moved:
                moved.update((i,j))
                future[i],future[j] = owners[j],owners[i]
                if len(moved)==24:
                    break
        assert Counter(owners)==Counter(future)
        changes += len(moved)
        alternate.extend(c[o] for c,o in zip(costs,future))

    def describe(values):
        return dict(mean=round(sum(values)/len(values),2),p95=round(sorted(values)[int(.95*len(values))-1],2),
                    maximum=round(max(values),2),over50=sum(x>50 for x in values))

    return dict(current=describe(current),alternate=describe(alternate),changed=changes,
                workload=dict(Counter(workload)))


def run(app):
    from src import react_api

    class Clock(date):
        current_day = date(2027,1,4)

        @classmethod
        def today(cls):
            return cls.current_day

    react_api.date = Clock
    engine = app.state.engine
    ids = lab.users(engine)
    uid, other = ids["asm01"], ids["asm02"]
    base = f"/api/workspaces/{uid}/site-visits/"
    asm = lab.login(app,"asm01")
    peer = lab.login(app,"asm02")
    rsm = lab.login(app,"rsm01")

    def post(endpoint, **body):
        return lab.checked(asm.post(base+endpoint,json=body))

    def get(action):
        return lab.checked(asm.get(base+action))

    def maintenance():
        with engine.connect() as db:
            return db.exec_driver_sql("select status,count(*) from fp_asm01.schedule_items group by status order by status").all()

    before = maintenance()
    overview = get("personal?day=2027-01-04")
    stores = overview["stores"]
    assert len(stores) == 500 and not overview["routes"] and get("list")["total"] == 0
    home = dict(label="Mentor",address="Private trial origin",latitude=41.667,longitude=-81.34)
    hotel = dict(label="Hotel",address="Private trial hotel",latitude=39.95,longitude=-83.03)
    result = dict(geography=geography(stores,post,home,hotel),months=[],transfers=0,rethought=0,exports=0)
    post("place", **home)
    post("place", **hotel)
    stale = dict(day="2027-01-04",start=home,mode="recommended",stops=[stores[0],stores[0]])
    assert asm.post(base+"route",json=stale).status_code==400
    assert peer.get(base+"personal?day=2027-01-04").status_code==403
    all_ids = {s["store_id"] for s in stores}
    for index in range(24):
        tick = perf_counter()
        year, month = 2027+index//12, 1+index%12
        day = date(year,month,29 if (year,month)==(2028,2) else 4)
        Clock.current_day = day
        stamp = day.isoformat()
        if month==1:
            completed = set()
            assert get("year")["metrics"]["visited"]==0
            annual = dict(start=stamp,days=1,visits_per_day=3,workdays=["Monday","Tuesday","Wednesday","Thursday","Friday"],
                          request_id=str(uuid5(NAMESPACE_URL, stamp+"#annual")))
            assert post("plan", **annual) == {"count":3}
            assert post("plan", **annual) == {"count":3, "replayed":True}
        current = get("personal?day="+stamp)
        appointments = current["appointments"]
        if appointments:
            stop = next(s for s in stores if s["store_id"]==appointments[0]["store_id"])
        else:
            stop = next(s for s in stores[10*index:] if s["store_id"] not in completed)
        reserved = completed | {stop["store_id"]} | {a["store_id"] for a in appointments}
        nearby = sorted((s for s in stores if s["store_id"] not in reserved), key=lambda s:distance(s,stop))
        walkin = nearby[2]
        plan = dict(name="Area review "+stamp,day=stamp,start=home,end=hotel if index%2 else "same",
                    mode="custom",stops=[stop,nearby[8],nearby[0],dict(nearby[4],skipped=True)])
        preview = post("route",preview=True,**plan)
        key = post("route",signature=preview["signature"],**plan)["id"]
        path = f"route?id={key}"
        saved = get(path)
        assert [r["store_id"] for r in saved["stops"]]==[s["store_id"] for s in plan["stops"]]
        record = dict(day=stamp,time="08:30",route_id=key,index=0,version=saved["version"],
                      request_id=str(uuid5(NAMESPACE_URL,stamp+"#route")),notes="Inventory review",**stop)
        if appointments:
            record.update(visit_id=appointments[0]["id"],visit_version=appointments[0]["updated_at"])
        post("record",**record)
        assert asm.post(base+"record",json=record).status_code==409
        assert asm.post(base+"route",json=dict(plan,id=key,version=saved["version"])).status_code==409
        done = get(path)
        revision = dict(id=key,version=done["version"])
        proposed = post("rethink",**revision)
        assert done==get(path)
        if proposed["improved"]:
            post("rethink",**revision,action="accept",signature=proposed["signature"])
            result["rethought"]+=1
        revised = get(path)
        assert revised["stops"][0]==done["stops"][0] and revised["stops"][-1]["skipped"]
        adhoc = dict(day=stamp,time="13:15",request_id=str(uuid5(NAMESPACE_URL,stamp+"#walkin")),notes="Access restored",**walkin)
        post("record",**adhoc)
        assert asm.post(base+"record",json=adhoc).status_code==409
        completed.update([stop["store_id"],walkin["store_id"]])
        if month==6:
            batch = handoff(asm,uid,"transfer",ids=[walkin["store_id"]],recipient=other,retain=False)
            handoff(peer,other,"accept",batch=batch)
            result["transfers"]+=1
            metrics = get("year")["metrics"]
            assert metrics["active_stores"]==499 and metrics["visited"]==len(completed)-1, metrics
            assert metrics["remaining"]==get("plan")["total"]==500-len(completed)
            with engine.connect() as db:
                receiving = db.scalar(text("select id from fp_asm02.stores where active and store_number=:n"),dict(n=walkin["store_number"]))
            # A new transfer into an inactive row with old assignments requires review.
            again = peer.post(f"/api/workspaces/{other}/stores/territory",json=dict(
                action="handoff",operation="transfer",ids=[receiving],recipient=uid,retain=False))
            assert again.status_code==409 and "existing assignments" in again.text
            handoff(peer,other,"reverse",batch=batch)
            result["reversals"]=result.get("reversals",0)+1
            assert {s["store_id"] for s in get("personal?day="+stamp)["stores"]} == all_ids
        if month in (1,6,12):
            assert rsm.get(base+path).status_code == 409
            private = lab.checked(rsm.get(base+"personal?day="+stamp))
            assert private["places"]==private["routes"]==private["today"]==[]
            assert "Private trial" not in rsm.get(base+"history?scope=workspace").text
            export = base+path+"&version="+str(revised["version"])+"&format="
            sheet = load_workbook(BytesIO(asm.get(export+"xlsx").content),read_only=True)
            rows = list(sheet.active.values)
            sheet.close()
            assert [r[1] for r in rows if isinstance(r[0],int)]==[s["store_number"] for s in revised["stops"][:-1]]
            pdf = PdfReader(BytesIO(asm.get(export+"pdf").content))
            body = " ".join(p.extract_text() for p in pdf.pages)
            assert all(s["store_number"] in body for s in revised["stops"][:-1])
            result["exports"]+=2
        history = get(f"history?from={year}-01-01&to={year}-12-31")["metrics"]
        assert history==dict(total=month*2,unique=len(completed),missing=500-len(completed)), history
        metrics = get("year")["metrics"]
        assert metrics["visited"]==len(completed) and metrics["remaining"]==get("plan")["total"]==500-len(completed)
        assert maintenance()==before
        result["months"].append(dict(day=stamp,annual=history,seconds=round(perf_counter()-tick,3)))
        print(result["months"][-1],flush=True)
    Clock.current_day = date(2029,1,2)
    assert get("year")["metrics"]["remaining"]==500
    assert len(get("personal?day=2029-01-02")["routes"])==24
    assert get("history?from=2027-01-01&to=2028-12-31")["metrics"]["total"]==48
    return result


if __name__=="__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root",type=Path)
    args.add_argument("output",type=Path)
    args.add_argument("--database",default="nationalfield")
    args.add_argument("--retry-check",action="store_true",help="Run the isolated duplicate plan probe only")
    options = args.parse_args()
    if not options.database.startswith("nationalfield"):
        raise ValueError("Run on a disposable field copy")
    lab.isolate()
    from src import react_api
    with lab.api(options.root,options.database) as app:
        if options.retry_check:
            data = repeat_plan(app)
        else:
            metrics = territories(app.state.engine)
            print(metrics, flush=True)
            data = run(app)
            data["territories"] = metrics
    options.output.write_text(json.dumps(data,indent=2))
    print({k:v for k,v in data.items() if k!="months"})
