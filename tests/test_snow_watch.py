"""Exercise snowfall totals, public grid lookups and private Weather access."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from src import react_snow as snow
from src import react_snow_model as model
from test_react_api_postgres import api_environment, private_postgres, react_test_url, run_browser_workflow

UTC = timezone.utc
START = datetime(2026, 12, 26, 18, tzinfo=UTC)


def layer(start, totals, unit="wmoUnit:mm"):
    return {"uom": unit, "values": [
        {"validTime": (start + timedelta(hours=i*6)).isoformat()+"/PT6H", "value": v}
        for i, v in enumerate(totals)
    ]}


@pytest.mark.parametrize("mm,level", [(0, None), (50.79, None), (50.8, "yellow"), (76.19, "yellow"),
                                        (76.2, "orange"), (101.59, "orange"), (101.6, "red"), (300, "red")])
def test_plow_boundaries(mm, level):
    alerts = snow.outlook(layer(START, [mm]), START, UTC)["alerts"]
    assert [a["level"] for a in alerts] == ([level] if level else [])


def test_snow_overnight_and_separate_events():
    data = layer(START, [25.4, 25.4, 25.4, 25.4, 0, 0, 0, 0, 50.8])
    first, second = snow.outlook(data, START, UTC)["alerts"]
    assert first["level"] == "red" and first["inches"] == "4"
    assert first["by"] == "Sun, Dec 27 · 06:00 AM UTC"
    assert second["level"] == "yellow"
    separate = snow.outlook(layer(START, [25.4, 0, 0, 0, 25.4]), START, UTC)
    assert separate["next24"] and not separate["partial"] and not separate["alerts"]
    for values in ([25.4, None, 25.4], [None, -1, 12]):
        summary = snow.outlook(layer(START,values),START,UTC)
        assert summary["partial"] and not summary["alerts"]
    assert not snow.outlook(layer(START, [100,0,0]), START+timedelta(hours=6), UTC)["alerts"]
    assert not snow.outlook(layer(START, [0]*28), START, UTC)["partial"]
    for bad in [layer(START,[101],"rain"),layer(START,[None]),layer(START,[-1]),layer(START,[float('nan')])]:
        with pytest.raises((KeyError,ValueError)):
            snow.outlook(bad, START, UTC)


@pytest.mark.parametrize("hours", [24, 67, 163])
def test_snow_continuous_coverage(hours):
    # A current period can have started several hours before Check snowfall.
    start = START - timedelta(hours=(-hours) % 6)
    result = snow.outlook(layer(start, [0]*((hours+5)//6)), START, UTC)
    assert result["next24"] and not result["partial"] and result["coverage_note"] is None
    assert result["end_time"] == (START + timedelta(hours=hours)).timestamp()
    assert "2026-12-26" in result["covered_days"]
    assert ("2026-12-28" in result["covered_days"]) == (hours >= 54)
    assert not result["alerts"]


def test_snow_short_forecasts_and_real_gaps():
    short = snow.outlook(layer(START-timedelta(hours=1), [50.8, 0, 0, 0]), START, UTC)
    assert short["partial"] and not short["next24"]
    assert "Less than 24 hours" in short["coverage_note"]
    assert short["alerts"][0]["level"] == "yellow"
    assert short["covered_days"] == ["2026-12-26"]
    late = snow.outlook(layer(START, [None] + [0]*12), START, UTC)
    assert not late["next24"] and late["coverage_note"].startswith("Forecast begins")
    assert "2026-12-26" not in late["covered_days"]
    gap = snow.outlook(layer(START, [0, 0, 0, 25.4, None, 25.4] + [0]*7), START, UTC)
    assert gap["next24"] and gap["partial"] and not gap["alerts"]
    assert "Missing forecast" in gap["coverage_note"]
    assert "2026-12-27" not in gap["covered_days"] and "2026-12-28" in gap["covered_days"]
    assert gap["through_day"] == "2026-12-29"  # Ends at midnight on the 30th.


@pytest.mark.parametrize("month,day,utc_hour,covered", [(3,8,5,True), (11,1,4,False)])
def test_snow_local_day_across_dst(month, day, utc_hour, covered):
    midnight = datetime(2026, month, day, utc_hour, tzinfo=UTC)
    result = snow.outlook(layer(midnight, [0]*4), midnight, ZoneInfo("America/New_York"))
    assert result["next24"]
    assert (midnight.date().isoformat() in result["covered_days"]) == covered


@pytest.mark.parametrize("days", range(1, 15))
def test_snow_outlook_cutoffs(days):
    values = [0] * 56
    values[days*4-1] = 50.8
    if days < 14:
        values[days*4] = 101.6
    result = snow.outlook(layer(START, values), START, UTC, days)
    assert result["complete"] and result["alerts"][0]["level"] == "yellow"
    assert result["alerts"][0]["order"] == (START + days * snow.DAY).timestamp()
    # A forecast period crossing the cutoff must not turn into an early warning.
    shifted = snow.outlook(layer(START, values), START-timedelta(minutes=1), UTC, days)
    assert shifted["boundary"] and not shifted["alerts"]


def test_snow_extension_uses_only_new_intervals():
    def extended():
        return START, [(START+timedelta(hours=i*6), START+timedelta(hours=(i+1)*6), Decimal(str(v)))
                       for i,v in enumerate([150]*8 + [25.4, 0, 0, 0, 0, 0, 0, 0])]
    local = layer(START, [0]*7 + [25.4])
    result = snow.outlook(local, START, UTC, 4, extended)
    assert result["complete"] and result["nws_through"] and result["model_run"]
    alert, = result["alerts"]
    assert alert["estimate"] and alert["level"] == "yellow"
    unavailable = snow.outlook(local, START, UTC, 4, lambda: None)
    assert unavailable["extension_missing"]
    assert not unavailable["complete"] and not unavailable["partial"] and not unavailable["alerts"]
    short = snow.outlook(layer(START,[0]), START, UTC, 4, lambda: pytest.fail("short local data"))
    assert short["partial"] and not short["model_run"]


def test_snow_grid_conversion_and_cache(monkeypatch):
    calls = []
    class PublicGrid:
        def __getitem__(self, key):
            assert key[:2] == (527,395)  # nearest 0.25 degree cell for Mentor
            return [1.5, float("nan"), -1]
    def fake_open(run):
        calls.append(run)
        return run, PublicGrid(), [(START, START+timedelta(hours=3))]*3
    monkeypatch.setattr(model, "_open", fake_open)
    monkeypatch.setattr(model, "_active", None)
    monkeypatch.setattr(model, "_retry", None)
    for _ in range(2):
        run, intervals = model.forecast("41.6600,-81.3400", START)
        assert run.hour == 0 and len(intervals) == 1 and intervals[0][-1] == Decimal("10.5")
    assert len(calls) == 1
    def offline(run):
        calls.append(run)
        raise OSError("No public model available")
    monkeypatch.setattr(model, "_open", offline)
    for _ in range(2):
        assert model.forecast("41.6600,-81.3400", START+snow.DAY) is None
    assert len(calls) == 2


def test_snow_missing_stale_and_invalid_data(monkeypatch):
    def stale(path, seconds):
        if path.startswith("points/"):
            return "gridpoints/CLE/95,74", UTC, "Mentor", "OH"
        return layer(START,[101.6]), START - timedelta(days=2), None
    monkeypatch.setattr(snow, "_cached", stale)
    assert snow._forecast("41.66,-81.34", START) == {"issue": "Forecast outdated"}
    for lat, lon in [(None,0), (0,0), (91,-81), (40,-181), (float('nan'),0)]:
        assert snow._point(dict(latitude=lat, longitude=lon)) is None
    invalid = layer(START, [50.8, 76.2])
    invalid['values'][0]['validTime'] = START.isoformat() + "/PT12H"
    with pytest.raises(ValueError):
        snow.outlook(invalid, START, UTC)


@pytest.fixture
def sample(api_environment, monkeypatch):
    now = datetime.now(UTC)
    requests = []
    def fetch(path):
        requests.append(path)
        if path.startswith("points/"):
            assert path.startswith("points/41.") and ",-81." in path
            idx = int(path.split(".")[1][0])
            return {"gridId":"CLE","gridX":idx,"gridY":10,"timeZone":"America/New_York",
                    "relativeLocation":{"properties":{"city":"Fairport","state":"OH"}}}, None
        idx = int(path.split("/")[-1].split(",")[0])
        if idx == 5:
            raise OSError("Offline")
        x, y = -81.5, 41+idx/10
        geometry = {"type":"Polygon","coordinates":[[[x-.02,y-.02],[x+.02,y-.02],[x+.02,y+.02],[x-.02,y+.02],[x-.02,y-.02]]]}
        totals = [0] * (29 if idx == 1 else 8)
        totals[16 if idx == 1 else 0] = [0, 50.8, 76.2, 101.6, 0][idx]
        return {"updateTime":now.isoformat(), "snowfallAmount":layer(now, totals)}, geometry
    snow._public_data.cache_clear()
    monkeypatch.setattr(snow, "_fetch", fetch)
    def extended(point, checked):
        if not point.startswith("41.1"):
            return None
        return now, [(now+timedelta(hours=6*i),now+timedelta(hours=6*(i+1)),Decimal(120 if i==49 else 0))
                     for i in range(60)]
    monkeypatch.setattr(model, "forecast", extended)
    from src import react_weather
    monkeypatch.setattr(react_weather,"weekly_weather_for_brand_areas",lambda teams:(pd.DataFrame(),[]))
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
          update fp_member.stores set latitude=41.1,longitude=-81.5,city='Cleveland',state='OH',assigned_brand_team_id=null;
          update fp_member.teams set active=false;
          insert into fp_member.stores(store_number,city,state,latitude,longitude,active,created_at,updated_at) values
            ('102','Mentor','OH',41.2,-81.5,true,now(),now()),
            ('103','Mentor','OH',41.3,-81.5,true,now(),now()),
            ('104',' MENTOR ','Ohio',41.3,-81.5,true,now(),now()),
            ('105',null,null,41.4,-81.5,true,now(),now()),
            ('106','Cleveland','OH',41.5,-81.5,true,now(),now()),
            ('107','Erie','PA',null,null,true,now(),now()),
            ('108','Inactive','OH',41.5,-81.5,false,now(),now());
          update fp_outside.stores set city='Private outside',state='OH',latitude=41.2,longitude=-81.5;
        """)
    yield requests
    snow._public_data.cache_clear()


def test_snow_286_stores_with_shorter_outlook(api_environment, sample):
    from src.react_api import create_app
    with api_environment.begin() as conn:
        conn.exec_driver_sql("""
            update fp_member.stores set active=false;
            insert into fp_member.stores(store_number,city,state,latitude,longitude,active,created_at,updated_at)
            select i::text,'Mentor','OH',case when i<=1010 then 41.2 else 41.4 end,-81.5,true,now(),now()
            from generate_series(1001,1286) i;
        """)
    origin = "https://field-planner.example.test"
    with TestClient(create_app(), base_url=origin) as client:
        assert client.post("/api/login", headers={"Origin":origin},
                           json={"identifier":"member","password":"test-password"}).is_success
        response = client.get("/api/workspaces/3/weather?view=snow")
        assert response.is_success
        batches = [json.loads(line) for line in response.text.splitlines()]
        rows = [r for batch in batches for r in batch.get("rows", [])]
        assert batches[-1]["done"] and batches[0]["total"] == len(rows) == 286
        assert all(r["next24"] and not r["partial"] and not r.get("issue") for r in rows)
        assert sum(bool(r["alerts"]) for r in rows) == 10


def test_snow_weather_scope(api_environment, sample):
    from src.react_api import create_app
    origin = "https://field-planner.example.test"
    headers = {"Origin":origin}
    url = "/api/workspaces/3/weather?view=snow"
    with TestClient(create_app(),base_url=origin) as client:
        def login(name):
            assert client.post('/api/login',headers=headers,json={'identifier':name,'password':'test-password'}).is_success
        def records(path):
            response = client.get(path)
            assert response.is_success and response.headers['Cache-Control']=='no-store'
            first, *batches, last = [json.loads(line) for line in response.text.splitlines()]
            assert last['done']
            rows = [s for batch in [first,*batches] for s in batch['rows']]
            assert first['total']==len(rows)
            return rows
        assert client.get(url).status_code==401
        login("member")
        rows=records(url)
        assert len(rows)==7 and len(sample)==10
        assert {r['store_number'] for r in rows if r.get('alerts')}=={'101','102','103','104'}
        assert {r['store_number'] for r in rows if r.get('issue')}=={'106','107'}
        assert 'Private outside' not in str(rows)
        assert client.get(url+'&scope=managed').status_code==403
        assert client.get(url.replace('/3/','/4/')).status_code==403
        for days in ('-1', '0', '15', '3.5', 'abc'):
            assert client.get(url+'&days='+days).status_code==400
        login("manager")
        assert len(records(url+'&scope=managed'))==7
        assert len(sample)==11  # Only the failed forecast is fetched again.
        assert client.get(url.replace('/3/','/4/')).status_code==403
        login("admin")
        assert len(records(url+'&scope=managed&reporting_manager=2'))==7
        assert 'Private outside' in str(records(url+'&scope=managed'))
        with api_environment.begin() as conn:
            conn.execute(text("update public.app_metadata set metadata_value=:settings where metadata_key='hybrid.modules'"),
                         {"settings":json.dumps({"Stores":False})})
        assert client.get(url).status_code==403
        assert client.get(url.split('?')[0]).is_success


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_BROWSER_DIST"),reason="Requires built client")
def test_snow_browser(sample,monkeypatch):
    run_browser_workflow(monkeypatch,'snow_watch.cjs')
