"""Isolated, offline Ohio weather and attendance or 25-month projection replay."""
import argparse
import calendar
import subprocess
import json
from collections import Counter
from datetime import date, datetime, timezone
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from sqlalchemy import text

from . import lab

NOW = datetime(2028, 2, 29, 0, tzinfo=timezone.utc)
CITIES = {"Mentor": (41.67, -81.34), "Akron": (41.08, -81.51), "Columbus": (39.96, -83.0)}


class StormClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def provider(request, timeout):
    url = urlsplit(request.full_url)
    args = parse_qs(url.query)
    if "geocoding" in url.netloc:
        name = args["name"][0]
        if name not in CITIES:
            raise OSError("Simulated unavailable city")
        x,y = CITIES[name]
        result = dict(name=name,country_code="US",admin1="Ohio",latitude=x,longitude=y)
        payload = dict(results=[result])
    else:
        dates = ["2028-02-27","2028-02-28","2028-02-29","2028-03-01"]
        if "daily" in args:
            payload = dict(daily=dict(time=dates, weather_code=[0,0,75,0],
                temperature_2m_max=[30]*4, temperature_2m_min=[15]*4,
                precipitation_probability_max=[0,0,90,0],precipitation_sum=[0,0,.6,0],
                wind_gusts_10m_max=[12,12,48,12]))
        else:
            payload = dict(hourly=dict(time=[day+"T10:00" for day in dates], weather_code=[0,0,75,0],
                                      precipitation=[0,0,.6,0],precipitation_probability=[0,0,90,0]))
    return BytesIO(json.dumps(payload).encode())


def weather_checks(client, base, stores, counts, others):
    from src import weather, react_snow, react_weather
    path = base+"employee-teams"
    teams = lab.checked(client.get(path))["rows"]
    assert len(teams) == 4
    for team, city in zip(teams, [*CITIES, "Canton"]):
        version = lab.checked(client.get(path))["roster_version"]
        data = dict(team, version=team["updated_at"], state="OH", city=city, notes="",roster_version=version)
        lab.checked(client.patch(path+"/"+str(team["id"]), json=data))
    path = base+"weather"
    for fun in weather.geocode_weather_city, weather.fetch_weekly_weather, weather.fetch_hourly_weather:
        fun.clear()
    with patch.object(weather,"urlopen",provider), patch.object(react_weather,"datetime",StormClock):
        alerts = lab.checked(client.get(path,params={"view":"alerts"}))
        # Dashboard also covers active Other groups, even without any stores.
        assert (alerts["teams"],alerts["covered"],alerts["expired"],alerts["failures"]) == (4+others,3,3,1+others), alerts
        assert alerts["totals"] == {"Severe Weather Watch":3}
        assert {r["City"] for r in alerts["rows"]} == {name+", Ohio" for name in CITIES}
        filters = dict(start="2028-02-29", end="2028-02-29")
        selected = lab.checked(client.get(path, params=filters))
        assert len(selected["rows"])==3 and all(r["Forecast"]=="Heavy snow" for r in selected["rows"])
        wb = load_workbook(BytesIO(client.get(path,params=dict(filters,format="xlsx")).content),read_only=True)
        header,*rows = wb.active.values
        assert len(rows)==3 and all(r[header.index("Forecast")]=="Heavy snow" for r in rows)
        wb.close()
        assert client.get(path,params={"scope":"managed"}).status_code==403
    counts.update(team_alerts=3, provider_failures=1, other_teams_unavailable=others)
    # Inject only point/grid responses. Scope, grouping, conversions, thresholds
    # and streamed output are all handled by the live application path.
    inches = dict(Mentor=5, Cleveland=3, Akron=2)
    expected = {s.store_number:inches.get(s.city,0) for s in stores}
    points = {f"{s.latitude:.4f},{s.longitude:.4f}":s.city for s in stores}
    def synthetic(path, seconds):
        query, key = path.split("/",1)
        if query=="points":
            return "gridpoints/"+key,ZoneInfo("America/New_York"),points[key],"OH"
        assert query=="gridpoints"
        mm = round(inches.get(points[key],0)*25.4,1)
        return {"uom":"wmoUnit:mm","values":[dict(validTime=f"2028-02-29T{hour:02}:00:00Z/PT6H",value=mm/2 if hour<12 else 0)
            for hour in (0,6,12,18)]}, NOW, None
    with patch.object(react_snow,"_cached",synthetic), patch.object(react_snow,"datetime",StormClock):
        snow = client.get(path,params={"view":"snow","days":1})
        chunks = [json.loads(s) for s in snow.text.splitlines()]
        assert chunks[0]["total"]==len(stores) and chunks[-1]["done"]
        rows = [row for block in chunks for row in block.get("rows",[])]
        assert len(rows)==len(stores) and {r["store_number"] for r in rows} == set(expected)
        for row in rows:
            level = expected[row["store_number"]]
            assert row["next24"] and not row["partial"]
            assert len(row["alerts"])==int(bool(level)), row
            if level:
                alert = row["alerts"][0]
                assert alert["level"]=={5:"red",3:"orange",2:"yellow"}[level], row
                assert alert["day"]=="2028-02-29" and float(alert["inches"])==level
                counts[alert["level"]] += 1
    counts["snow_stores"] = len(stores)
    return teams[0]["members"]


def attendance_checks(client, base, employees, records, counts):
    path = base+"attendance"
    team = employees[0]
    first, last = "2027-03-01", "2027-03-04"
    planned = dict(event_type="PTO",event_date=first,end_date=last,status="Approved")
    call = dict(planned,event_type="Call Off",employee_id=team)
    record = lab.checked(client.post(path,json=call))["id"]
    lab.checked(client.post(path,json=dict(call,employee_id=employees[1],end_date=first)))
    scope = dict(employee=team,start=first,end=last)
    entry, = lab.checked(client.get(path,params=scope))["rows"]
    assert entry["days"]==4
    impact = lab.checked(client.get(path+"/impact",params=scope))["rows"]
    expected = Counter((str(r.schedule_date),r.work_type) for r in records if r.team_id==employees[2]
        and r.employee_id is None and first<=str(r.schedule_date)<=last and r.status=="Scheduled")
    assert expected and all(r["shared"] for r in impact)
    assert {(r["schedule_date"][:10],r["work_type"]):r["stops"] for r in impact} == expected
    edit = dict(call,end_date="2027-03-02",version=entry["version"])
    lab.checked(client.post(f"{path}/{record}",json=edit))
    assert client.post(f"{path}/{record}",json=edit).status_code==409
    assert lab.checked(client.get(path,params=scope))["totals"]["Call Off"]==2
    for a,b,state in [("2027-12-30","2028-01-02","Approved"),("2028-02-28","2028-03-01","Approved"),
                      ("2028-02-29","2028-03-03","Denied")]:
        lab.checked(client.post(path,json=dict(planned,event_date=a,end_date=b,status=state,employee_id=team)))
    for month, days, year_days in (("2027-12",2,2),("2028-01",2,5),("2028-02",2,5),("2028-03",1,5)):
        report = lab.checked(client.get(path+"/report",params=dict(month=month)))
        data, = [r for r in report["summary"] if r["id"]==team]
        assert (data["pto_month"],data["pto_year"])==(days,year_days)
    counts.update(shared_stops=sum(expected.values()),calloffs=2,approved_pto=2,denied_pto=1,stale_rejected=1)


def crew_recovery(client, base, crew, before, counts):
    """Manager confirms the BET changes separately after the crew returns early."""
    future = [r for r in before if r.team_id==crew and r.work_type=="Brand Enhancement"
              and r.schedule_date>=date(2027,3,1) and r.status=="Scheduled"]
    run, = {r.schedule_id for r in future}
    detail = base + f"bet-published/{run}"
    path = detail + "/state"
    pause = dict(action="pause",affected="2027-03-01",notes="Both crew members unavailable",confirm=True)
    assert lab.checked(client.post(path,json=pause))["status"] == "Paused"
    assert client.post(path,json=pause).status_code == 409
    resume = dict(pause,action="resume",resume="2027-03-08",capacity=2,weekdays=["Monday","Thursday"])
    resumed = lab.checked(client.post(path,json=resume))
    assert resumed["status"]=="Published" and resumed["items"]==len(future)
    rows = lab.checked(client.get(detail))["stops"]
    selected = [r for r in rows if r["id"] in {s.id for s in future}]
    assert len(selected)==len(future)
    assert min(r["schedule_date"][:10] for r in selected)=="2027-03-08"
    assert max(Counter(r["schedule_date"] for r in selected).values())==2
    pull = dict(resume,action="adjust",affected="2027-03-08",resume="2027-03-03",weekdays=["Wednesday","Thursday","Monday"],
                notes="Both crew members available",reason="Pull Future Work Forward",ids=[selected[0]["id"]])
    preview = lab.checked(client.post(path,json=dict(pull,preview=True,confirm=False)))
    assert client.post(path,json=dict(pull,review="stale")).status_code == 409
    assert lab.checked(client.get(detail))["stops"]==rows
    lab.checked(client.post(path,json=dict(pull,review=preview["review"])))
    latest = lab.checked(client.get(detail))["stops"]
    assert len(latest)==len(rows) and {r["id"] for r in rows}=={r["id"] for r in latest}
    assert [r["schedule_date"][:10] for r in latest if r["id"]==selected[0]["id"]]==["2027-03-03"]
    counts.update(pauses=1,duplicate_pauses_rejected=1,resumed=len(future),pull_forward=1,stale_rejected=1)
    return {r.id for r in future}


def projection_checks(app, client, base, moment, counts):
    # In this controlled area all stores are active with three assignments.
    # Draft and snapshot records are deliberately omitted from the source.
    with app.state.engine.connect() as db:
        stores = set(db.scalars(text("select id from fp_asm01.stores where active")))
        assert len(stores) == 500
        visits = db.execute(text("""
            select i.store_id, i.schedule_date, i.work_type, i.status
            from fp_asm01.schedule_items i join fp_asm01.schedules s on i.schedule_id=s.id
            left join fp_asm01.pmt_schedule_runs r on i.pmt_schedule_run_id=r.id
            where s.status='Published' and (r.id is null or r.status='Published')
        """)).all()
    class Clock(date):
        @classmethod
        def today(cls):
            return moment

    with patch("src.react_api.date",Clock):
        for service, kind in [("pmt","PMT"),("bet","Brand Enhancement"),("calibration","Calibration")]:
            items = [v for v in visits if v.work_type == kind]
            completed = {r.store_id for r in items if r.status=="Completed"}
            upcoming = {r.store_id for r in items if r.status=="Scheduled" and
                        moment <= r.schedule_date <= date(moment.year,12,31)}
            expected = stores - completed - upcoming
            data = lab.checked(client.get(base+"schedule-view", params={"group":service}))["projection"]
            assert data["active_stores"] == len(stores)
            assert data["completed_stores"] == len(completed)
            assert data["scheduled_by_year_end"] == len(upcoming)
            assert data["unscheduled"] == len(expected), (service, moment, data, len(expected))
            counts["projection_checks"] += 1
            counts["overlapping_sets"] += bool(completed & upcoming)
            if moment.year == 2029:
                counts[service+"_unique_completed"] = len(completed)
                counts[service+"_outstanding_visits"] = sum(r.status=="Scheduled" for r in items)


def run(lifecycle):
    if not __debug__:
        raise RuntimeError("Run without -O so safety checks remain active.")
    lab.isolate()
    from . import directory, schedules

    root = lab.start()
    print("Private cluster", root, flush=True)
    try:
        lab.bootstrap(root)
        with lab.api(root) as app:
            lab.onboard(lab.login(app,"steward"),"asm01")
            directory.seed_area(app,0,files=True)
            engine = app.state.engine
            client = lab.login(app,"asm01")
            base = f"/api/workspaces/{lab.users(engine)['asm01']}/"
            counts = Counter()
            for k in range(25 if lifecycle else 2):
                start = date(2027 + k//12, 1 + k%12, 1)
                with lab.session(engine,"asm01") as db:
                    counts.update(schedules.month(db,"asm01",start,0))
                day = start.replace(day=calendar.monthrange(start.year,start.month)[1])
                projection_checks(app,client,base,day,counts)
                print(start, json.dumps(counts,sort_keys=True), flush=True)
            if lifecycle:
                return
            counts = Counter()
            sql = text("select * from fp_asm01.schedule_items order by id")
            with engine.connect() as db:
                assert not db.scalar(text("show listen_addresses"))
                assert not db.scalar(text("select count(*) from fp_asm01.calloff_pto"))
                stores = db.execute(text("select store_number,city,latitude,longitude from fp_asm01.stores where active")).all()
                before = db.execute(sql).all()
                others = db.scalar(text("select count(*) from fp_asm01.teams where active and team_type='Other'"))
                members = weather_checks(client,base,stores,counts,others)
                crew = db.scalar(text("select team_id from fp_asm01.employees where id=:id"),dict(id=members[0]))
                attendance_checks(client,base,[*members, crew],before,counts)
                assert db.execute(sql).all()==before
                counts["unchanged_schedule_rows"] = len(before)
                revised = crew_recovery(client,base,crew,before,counts)
                after = db.execute(sql).all()
                assert len(after)==len(before)
                assert [r for r in after if r.id not in revised]==[r for r in before if r.id not in revised]
                counts["protected_rows"] = len(after)-len(revised)
            print(json.dumps(counts,sort_keys=True))
    finally:
        subprocess.run(["pg_ctl","-D",root/"data","-m","fast","stop"],check=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lifecycle",action="store_true",help="Replay 25 months instead of weather and absence checks")
    run(parser.parse_args().lifecycle)
