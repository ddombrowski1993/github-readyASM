"""Replay on one clock and one continuous database. Keep checkpoint evidence outside Git."""
import calendar
import json
from collections import Counter
from datetime import date
from time import perf_counter
from unittest.mock import patch

from . import analytics, cycle, directory, events, lab, load

CONFIG = dict(areas=30,regions=4,directors=3,workers=4,start="2027-01-01",months=25,
              directory=dict(size=500,seed=20270101,pmt=13,teams=4,bet=8,calibration=5),
              equipment_stores=48,work_orders=48,gps_trips=60,completion=.8,
              openings=30,absences=1,transfers=[2,3,5,9],turnover=True,
              temporary_closure=True,permanent_closure=True)


class Clients(dict):
    def __init__(self,app):
        super().__init__()
        self.app=app

    def __missing__(self,name):
        self[name]=lab.login(self.app,name)
        return self[name]


def save(folder,key,action):
    path=folder/(key+".json")
    if path.exists():
        return json.loads(path.read_text())
    value=action()
    pending=path.with_suffix(".tmp")
    pending.write_text(json.dumps(value))
    pending.replace(path)
    return value


def monitor(clients,ids,day,ledger):
    last=day.replace(day=calendar.monthrange(day.year,day.month)[1])
    class Clock(date):
        @classmethod
        def today(cls):
            return last
    timings={}
    def get(key,client,url):
        begin=perf_counter()
        data=lab.checked(clients[client].get(url))
        timings[key]=round(1000*(perf_counter()-begin),1)
        return data
    with patch("src.manager_rollup.date",Clock), patch("src.react_management.date",Clock):
        data=get("vp_ms","vp01","/api/managed-dashboard")
        assert not data["unavailable"],data["unavailable"]
        totals=data["totals"]
        planned=ledger["planned"].get("PMT",0)
        complete=ledger["done"].get("PMT",0)
        expected={"Active Stores":ledger["stores"],"Active Employees":ledger["people"],
                  "PMT Scheduled This Month":planned,"PMT Completed This Month":complete,
                  "PMT Month Progress":round(100*complete/planned,1) if planned else 0}
        assert expected.items()<=totals.items(),[(k,v,totals[k]) for k,v in expected.items() if totals[k]!=v]
        assert data["distinct"]["stores"]==ledger["stores"] and data["distinct"]["employees"]==ledger["people"]
        asm=f"/api/workspaces/{ids['asm01']}/"
        get("dashboard_ms","asm01",asm+"dashboard")
        get("search_ms","asm01",asm+"store-register?q=Trail")
        if day.month in (1,3,6,12):
            trend=get("trend_ms","vp01",f"/api/managed-dashboard/pmt?month={day:%Y-%m}")
            assert not trend["unavailable"]
            point=next((p for p in trend["trend"] if p["month"]==str(day)[:7]),dict(visits=0,completed=0))
            assert (point["visits"],point["completed"])==(planned,complete),(point,planned,complete)
    return timings


def replay(app,root,database,folder,cfg,through=None):
    engine=app.state.engine
    ids=lab.users(engine)
    clients=Clients(app)
    moves=[]
    start=date.fromisoformat(cfg["start"])
    current=save(folder,"configuration",lambda:cfg)
    assert current==cfg
    with cycle.pool(root,database,cfg["workers"]) as executor:
        for k in range(min(through or cfg["months"],cfg["months"])):
            y,m=divmod(start.month-1+k,12)
            day=date(start.year+y,m+1,1)
            prefix=str(day)
            def step(label,action):
                return save(folder,prefix+"-"+label,action)
            def operations():
                load.guard(engine)
                return dict(leadership=events.leadership(clients,ids,day,cfg),
                            staffing=events.staffing(engine,day,cfg),closure=events.closures(engine,day,cfg),
                            move=events.move(clients,ids,day,cfg,moves))
            previous=step("operations",operations) if day.year<2029 else {}
            if previous.get("move",{}).get("state")=="accepted":
                moves.append(previous["move"])
            if day==date(2028,1,1) and cfg["openings"]:
                for i in range(cfg["areas"]):
                    created=step("growth"+str(i),lambda:directory.mapped_import(
                        engine,events.name(i),"store",events.growth(i,cfg)))
                    assert created==cfg["openings"]
            if (folder/(prefix+"-result.json")).exists():
                continue
            print("begin",day,flush=True)
            began=perf_counter()
            if day.year<2029:
                step("attendance",lambda:events.attendance(engine,day,cfg))
            stats=cycle.operate(executor,folder,day,cfg["areas"],cfg["completion"],cfg["turnover"])
            counts=Counter()
            for s in stats:
                counts.update(s)
            reports={}
            if day.year<2029:
                if cfg["areas"]>1:
                    owner=events.name(cfg["areas"]-1)
                    reports=step("analytics",lambda:analytics.month(clients[owner],ids[owner],day,
                        manager=clients["vp01"],exports=day.month in (1,3,6,12),
                        **{key:cfg[key] for key in ("equipment_stores","work_orders","gps_trips")}))
            ledger=events.audit(engine,cfg,day,moves)
            for service,kind in [("pmt","PMT"),("bet","Brand Enhancement"),("calibration","Calibration")]:
                assert counts[service+"_completed"]==ledger["done"].get(kind,0),(service,counts,ledger)
            expected=(min(k+1,24)*cfg["areas"]*cfg["absences"])
            assert ledger["attendance"]==expected,(ledger["attendance"],expected)
            measured=monitor(clients,ids,day,ledger)
            ram,rss,conns,locks,size=load.guard(engine)
            result=dict(day=prefix,**ledger,**measured,db_mb=size,available=ram,rss=rss,events=previous,
                        schedules=dict(counts),reports=reports,seconds=round(perf_counter()-began,2))
            step("result",lambda:result)
            print(json.dumps(result),flush=True)
