"""Use the PostgreSQL test harness. Real CSV is an opt-in local input only."""
from datetime import datetime, timezone
from pathlib import Path
import csv
import io
import os
import time

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from test_react_api_postgres import api_environment, private_postgres, react_test_url
from src import gps_storage as db
from src.gps_metrics import analyze

UTC = timezone.utc
START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 12, 1, tzinfo=UTC)
HEAD = "Vehicle Number,Driver Name,Date,Start Time,Start Time Zone,Arrival Time,Arrival Time Zone,Departure Time,Travel Time Seconds,Time There (Seconds),Time There,Idle Time (Seconds),Distance,Start Location,Stop Location,Store Number\n"
TRIP = "004,Field Technician,11/20/2026,7:00 AM,EST,8:00 AM,EST,9:00 AM,3600,3600,1h,900,10,Base,Shop,101\n"


@pytest.fixture
def workspace(api_environment):
    with Session(api_environment) as session:
        session.execute(text("SET LOCAL search_path TO fp_member"))
        assert not db.ready(session)
        with pytest.raises(ValueError, match="setup required"):
            db.imports(session)
        for _ in range(2):
            session.execute(text(Path("database_migrations/gps.sql").read_text()))
        assert db.ready(session)
        yield session


def ingest(session, payload, **params):
    opts = {"profile": {"distance": "mi"}, **params}
    receipt = db.upload(session, 3, "Daily.csv", payload, opts)
    assert receipt["token"], receipt["problems"]
    return db.upload(session, 3, "Daily.csv", payload, dict(opts, confirm=receipt["token"]))


def test_daily(workspace):
    batch = ingest(workspace, (HEAD+TRIP).encode())
    assert batch["counts"]["events"] == 2
    rows = db.events(workspace, START, END)
    assert rows[0]["employee_id"] == 1 and rows[1]["store_id"] == 1
    report = analyze(rows, "2026-11-20", "2026-11-20", "America/New_York")
    day = report["gps.daily_activity"][0]
    assert day["miles"] == 10 and day["travel_minutes"] == day["store_minutes"] == 60
    assert day["idle_minutes"] == 15 and day["visits"] == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_GPS_SOURCE"), reason="Requires authorized private CSV")
def test_original_source(workspace):
    source = Path(os.environ["FIELD_PLANNER_GPS_SOURCE"])
    payload = source.read_bytes()
    start = time.perf_counter()
    batch = ingest(workspace, payload)
    recorded = time.perf_counter()
    rows = db.events(workspace, START, END)
    loaded = time.perf_counter()
    report = analyze(rows, "2026-11-01", "2026-11-30", "America/New_York")
    finished = time.perf_counter()
    print("Preview+commit, query+mapping, report seconds",
          [round(t, 3) for t in (recorded-start, loaded-recorded, finished-loaded)])
    print("Counts", batch["counts"])
    original = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
    assert batch["counts"]["accepted"] == len(original) == 696
    assert len(rows) == len(original)*2
    assert db.source(workspace, batch["id"])[1] == payload
    assert sum(r["end"] is None for r in rows) == 168
    summary = report["gps.overview"][0]
    assert summary["observed_days"] == 19
    assert summary["miles"] == pytest.approx(sum(float(r["Distance"]) for r in original))
    assert summary["travel_minutes"] == pytest.approx(sum(int(r["Travel Time Seconds"]) for r in original)/60)
    assert summary["idle_minutes"] == pytest.approx(sum(int(r["Idle Time (Seconds)"]) for r in original)/60)


def test_lifecycle(workspace):
    first = (HEAD+TRIP).encode()
    a = ingest(workspace, first)
    duplicate = db.upload(workspace, 3, "again.csv", first, {})
    assert not duplicate["token"] and duplicate["duplicate_of"] == a["id"]
    second = (HEAD + TRIP + TRIP.replace("11/20", "11/24")).encode()
    b = ingest(workspace, second)
    assert b["counts"]["linked"] == 2 and b["counts"]["duplicates"] == 1
    rows = db.events(workspace, START, END)
    assert len(rows) == 4 and sum(r["miles"] or 0 for r in rows) == 20
    assert rows[0]["source"] == "#1 row 2, #2 row 2"
    changed = second.replace(b",10,Base", b",12,Base")
    conflict = db.upload(workspace, 3, "new.csv", changed, {"profile": {"distance":"mi"}, "replace": b["id"]})
    assert conflict["token"] is None and conflict["conflicts"] == [{"row": 2, "imports": [a["id"]]}]
    removal = db.remove(workspace, 3, a["id"])
    assert removal["impact"]["retained_events"] == 2
    db.record(workspace, 3, "review", {"date":"2026-11-20", "vehicle":"004", "note":"Reviewed"})
    with pytest.raises(ValueError, match="impact changed"):
        db.remove(workspace, 3, a["id"], removal["token"])
    impact = db.remove(workspace, 3, a["id"])
    assert len(impact["impact"]["reviews"]) == 1
    assert db.remove(workspace, 3, a["id"], impact["token"])["removed"]
    assert len(db.events(workspace, START, END)) == 4
    with pytest.raises(ValueError, match="unavailable"):
        db.source(workspace, a["id"])
    replacement = ingest(workspace, changed, replace=b["id"])
    assert replacement["impact"]["unsupported_events"] == 4
    assert sum(r["miles"] or 0 for r in db.events(workspace, START, END)) == 24
    assert len(db.records(workspace, "review")) == 1
    assert workspace.scalar(text("SELECT count(*) FROM gps_rows")) == 2
    assert workspace.scalar(text("SELECT count(*) FROM gps_batches WHERE removed_at IS NULL")) == 1
    assert workspace.scalar(text("SELECT count(*) FROM employees")) == 2
    assert workspace.scalar(text("SELECT status FROM schedule_items")) == "Scheduled"
    assert workspace.scalar(text("SELECT assigned_pmt_employee_id FROM stores")) == 1
    workspace.execute(text("SET LOCAL search_path TO fp_outside"))
    assert not db.imports(workspace) and not db.events(workspace, START, END)
    with pytest.raises(ValueError, match="unavailable"):
        db.source(workspace, replacement["id"])


def test_identity_and_mapping(workspace):
    workspace.execute(text("""
        UPDATE employees SET truck_number='004' WHERE id=1;
        UPDATE employees SET full_name='Field Technician',employee_number='E2',active=false WHERE id=2;
    """))
    row = TRIP.replace("Field Technician", "  FIELD  technician ").replace("Shop,101", "Parts,")
    tomorrow = row.replace("  FIELD  technician ", "").replace("11/20", "11/21")
    batch = ingest(workspace, (HEAD+row+tomorrow+tomorrow.replace("11/21", "11/22")).encode())
    assert not any(e["employee_id"] for e in db.events(workspace, START, END))
    assert any(r["kind"]=="driver" and r["candidates"]==[1,2] for r in db.unresolved(workspace, batch["id"]))
    with pytest.raises(ValueError, match="start date"):
        db.mapping(workspace, 1, dict(kind="vehicle", value="004", employee_id=2))
    db.mapping(workspace, 1, dict(kind="driver", value="field technician", employee_id=2))
    db.mapping(workspace, 1, {"kind":"vehicle","value":"004","employee_id":1,"from":"2026-11-21"})
    db.mapping(workspace, 1, {"kind":"vehicle","value":"004","team_id":1,"from":"2026-11-22"})
    db.mapping(workspace, 1, dict(kind="location",value="Parts",category="warehouse",base=True))
    db.mapping(workspace, 1, dict(kind="location",value="Base",category="home"))
    rows = db.events(workspace, START, END)
    assert [e["employee_id"] for e in rows] == [2,2,1,1,None,None]
    assert rows[4]["team_id"] == 1
    assert rows[0]["origin"] == "Home"
    assert rows[1]["category"] == "warehouse" and rows[1]["base"]
    assert not any(r["kind"]=="location" for r in db.unresolved(workspace, batch["id"]))
    assert len(db.records(workspace, "mapping")) == 5


def test_periods_and_profiles(workspace):
    from datetime import date, timedelta
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    beginning = date(2026, 11, 11)
    def subset(first, length, **changes):
        end = first + timedelta(days=length-1)
        data = (HEAD + "".join(TRIP.replace("11/20/2026", (first+timedelta(days=i)).strftime("%m/%d/%Y"))
                               for i in range(length))).encode()
        profile = {"distance":"mi","dates":"MDY","from":str(first),"to":str(end), **changes}
        preview = db.upload(workspace, 3, "period.csv", data, {"profile":profile})
        assert preview["token"], preview["problems"]
        return db.upload(workspace, 3, "period.csv", data, {"profile":profile,"confirm":preview["token"]})
    for week in (3,1,0,2):
        settings = {"coverage":"complete", "vehicles":"004"} if week == 0 else {}
        subset(beginning+timedelta(days=7*week), 7, **settings)
    combined = subset(beginning, 28)
    assert combined["counts"]["linked"] == 56 and combined["counts"]["added"] == 0
    assert len(combined["vehicle_dates"]["004"]) == 28
    assert len(combined["overlaps"]) == 4
    assert len({b["profile_id"] for b in db.imports(workspace)}) == 1
    for offset,length in ((0,28),(19,1),(16,11),(1,7)):
        first = datetime(2026,11,11, tzinfo=zone) + timedelta(days=offset)
        last = first + timedelta(days=length)
        rows = db.events(workspace,first,last)
        report = analyze(rows,str(first.date()),str((last-timedelta(days=1)).date()),zone.key)
        assert len(rows) == length*2
        assert report["gps.overview"][0]["miles"] == 10*length
        assert len(report["gps.daily_activity"]) == length
    subset(beginning, 6, suppression="Fewer than three minutes")
    with pytest.raises(ValueError, match="profile"):
        db.events(workspace, START, END)
    assert len(db.events(workspace, START, END, combined["profile_id"])) == 40


def test_validation_and_xlsx():
    import openpyxl
    from src.gps_import import prepare
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Daily report"])
    for row in csv.reader(io.StringIO(HEAD+TRIP+HEAD+TRIP.replace(",10,Base", ",-1,Base"))):
        sheet.append(row)
    sheet.append(["Grand Total"])
    buf = io.BytesIO()
    workbook.save(buf)
    preview, rows = prepare("report.xlsx",buf.getvalue(),{"profile":{"distance":"km"}})
    assert preview["header"] == 2
    assert [r["outcome"] for r in rows] == ["ignored","accepted","ignored","invalid","ignored"]
    assert rows[1]["events"][0]["miles"] == pytest.approx(10/1.609344)
    with pytest.raises(ValueError):
        prepare("bad.xlsx",b"Not Excel",{})
    with pytest.raises(ValueError):
        prepare("bad.csv",b"\x00",{})
    with pytest.raises(ValueError):
        prepare("report.csv",(HEAD+TRIP).encode(), {"mapping":{"start":"invented"}})
    with pytest.raises(ValueError):
        prepare("report.csv",(HEAD+TRIP).encode(), {"profile":{"coverage":"complete"}})
    profile = {"profile":{"timezone":"America/New_York", "dates":"MDY"}}
    data = b"""Vehicle,Kind,Date,Start,End,Latitude,Longitude
1,stop,11/01/2026,01:10,01:20,40,-82
1,stop,03/08/2026,02:10,03:20,40,-82
1,stop,11/01/2026,04:10,04:20,99,-82
1,stop,11/01/2026,04:10,04:20,40,-82
1,stop,11/01/2026,01:10-04:00,01:20-05:00,40,-82
"""
    _, rows = prepare("daily.csv", data, profile)
    assert [r["outcome"] for r in rows] == ["invalid"]*3 + ["accepted"]*2
    assert rows[-1]["events"][0]["duration_minutes"] == 70


def test_mapping_and_overnight(workspace):
    data = b"""Vehicle,Kind,Date,Start,End,Latitude,Longitude,Stop Place IDs,Place,Employee ID
1,stop,2026-10-31,2026-10-31T23:50-04:00,2026-11-01T00:30-04:00,40.1,-82.4,101,Shop,1234
1,stop,2026-11-01,11:00,12:00,40,-82,"101, 102",Road,1234
1,stop,2026-11-02,11:00,12:00,40.1001,-82.4,101,Mall,1234
"""
    workspace.execute(text("UPDATE employees SET employee_number='1234' WHERE id=2"))
    opts = {"profile":{"timezone":"America/New_York","proximity_meters":50}, "mapping":{"location":"Place","idle":""}}
    batch = db.upload(workspace,3,"events.csv",data,opts)
    assert batch["dates"] == ["2026-10-31", "2026-11-01", "2026-11-02"]
    db.upload(workspace,3,"events.csv",data,dict(opts,confirm=batch["token"]))
    saved = db.upload(workspace,3,"more.csv",data,{"profile":opts["profile"]})
    assert saved["mapping"]["location"] == "Place" and saved["mapping"]["idle"] == ""
    rows = db.events(workspace,START,END)
    assert all(r["employee_id"] == 2 for r in rows)
    assert [r["store_id"] for r in rows] == [1,None,1]
    assert rows[1]["match"] == "Unmatched"
    db.mapping(workspace, 3, dict(kind="location",value="Road",category="store",store_id=1))
    assert db.events(workspace,START,END)[1]["store_id"] == 1


@pytest.mark.skipif(not os.getenv("FIELD_PLANNER_GPS_SCALE"), reason="Opt in to the GPS scale fixture")
def test_multimonth(workspace):
    import resource
    from datetime import date, timedelta
    from sqlalchemy import event
    workspace.execute(text("""
        INSERT INTO stores(store_number, store_name, active, created_at, updated_at)
            SELECT n::text, 'Shop ' || n::text, true, now(), now() FROM generate_series(1000,1449) n;
    """))
    first = date(2026, 1, 1)
    def rows():
        for offset in range(90):
            d = (first+timedelta(days=offset)).strftime("%m/%d/%Y")
            for truck in range(12):
                for i in range(4):
                    num = 1000+(offset*48 + truck*4 + i)%450
                    a = 7+i*2
                    start,arrival,end = (datetime(2026,1,1,hour=h).strftime("%I:%M %p") for h in range(a,a+3))
                    yield (f"T{truck:03},Driver {truck},{d},{start},EST,{arrival},EST,{end},3600,3600,"
                           f"1h,300,10,Fuel,Shop {num},{num}\n")
    # Use UTC for synthetic fixed-offset clocks throughout the DST transition.
    payload = (HEAD+"".join(rows())).replace(",EST,",",UTC,").encode()
    profile = dict(timezone="UTC", dates="MDY", distance="mi")
    opts = dict(profile=profile)
    calls = []
    points = []
    def stamp(label):
        points.append((label,time.perf_counter(),len(calls),resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
    @event.listens_for(workspace.connection(), "before_cursor_execute")
    def count(*args):
        calls.append(1)
    stamp("initial")
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    preview = db.upload(workspace,3,"multi.csv",payload,opts)
    assert preview["counts"]["accepted"] == 4320
    stamp("preview")
    receipt = db.upload(workspace,3,"multi.csv",payload,dict(opts,confirm=preview["token"]))
    assert len(receipt["dates"]) == 90 and len(receipt["vehicles"]) == 12
    stamp("confirm")
    overlap = db.upload(workspace,3,"multi2.csv",payload+b"\n",opts)
    assert overlap["counts"]["linked"] == 8640
    stamp("overlap")
    db.mapping(workspace,3,dict(kind="driver",value="Driver 1",employee_id=1))
    stamp("mapping")
    data = db.events(workspace,datetime(2026,1,1,tzinfo=UTC),datetime(2026,4,1,tzinfo=UTC))
    assert len(data)==8640 and sum(e["employee_id"]==1 for e in data)==720
    stamp("load")
    result = analyze(data,"2026-01-01","2026-03-31","UTC")
    stamp("analyze")
    assert len(result["gps.daily_activity"]) == 90 and len(result["gps.history"]) == 3
    assert result["gps.overview"][0]["miles"] == 43200
    assert len(result["gps.store_summary"]) == 450
    print("GPS scale phase, seconds, DB statements, process high-water KiB (initial",peak,")")
    for prev, current in zip(points,points[1:]):
        print(current[0], round(current[1]-prev[1],3), current[2]-prev[2], current[3])


def test_confirmed_empty_windows_and_removal(workspace):
    from hashlib import sha256

    payload = HEAD.encode()
    window = {"from": "2026-11-19", "to": "2026-11-19", "vehicles": "004", "distance": "mi",
              "coverage": "complete", "timezone": "America/New_York", "dates": "MDY"}
    alias = dict(kind="vehicle", value="004", employee_id=1)
    db.mapping(workspace, 3, {**alias, "from": "2026-11-01"})
    def preview(data, **options):
        return db.upload(workspace, 3, "empty.csv", data, {"profile": window, **options})

    assert not preview(payload)["token"]
    assert not preview(payload, confirm_empty=True, profile={**window, "coverage": "unknown"})["token"]
    assert not preview(payload + b"Grand Total,30\n", confirm_empty=True)["token"]
    assert not preview(payload + b"broken,row\n", confirm_empty=True)["token"]
    assert not preview(b"Arbitrary,Heading\n", confirm_empty=True)["token"]
    first = ingest(workspace, payload, profile=window, confirm_empty=True)
    assert first["confirmed_empty"] and not first["dates"] and first["counts"]["events"] == 0
    assert not preview(payload, confirm_empty=True)["token"]
    next_window = {**window, "from": "2026-11-20", "to": "2026-11-20"}
    second = ingest(workspace, payload, profile=next_window, confirm_empty=True)
    assert first["batch_key"] != second["batch_key"]
    assert {b["fingerprint"] for b in db.imports(workspace)} == {sha256(payload).hexdigest()}
    assert db.source(workspace, first["id"])[1] == payload
    review = db.record(workspace, 3, "review", {"date":"2026-11-19", "vehicle":"004"})
    removal = db.remove(workspace, 3, first["id"])
    impact = removal["impact"]
    assert impact["declared_start"] == "2026-11-19"
    assert impact["employees"] == [1] and impact["reviews"] == [review["id"]]
    db.remove(workspace, 3, first["id"], removal["token"])
    assert db.source(workspace, second["id"])[1] == payload


def test_home_redaction_is_independent_of_commuting(workspace):
    ingest(workspace, (HEAD + TRIP).encode())
    home = dict(kind="location", value="Base", category="home")
    for owner, expected in (({}, False), ({"employee_id": 2}, False), ({"employee_id": 1}, True)):
        db.mapping(workspace, 3, {**home, **owner})
        events = db.events(workspace, START, END)
        assert events[0]["origin"] == "Home"
        result = analyze(events, "2026-11-20", "2026-11-20", "America/New_York", exclude_commute=True)
        day = result["gps.daily_activity"][0]
        assert bool(day["home_base_departure"]) is expected
        assert result["timeline"][0]["excluded"] is expected
        if not expected:
            assert day["miles"] == 10
            assert day["unknown_segment_miles"] == 10


def test_parking_and_adjacent_stores(workspace):
    point = dict(location="123 Main St, Columbus, OH 43201", lat=40.1003, lon=-82.4, labels="", places="")
    subject = dict(employee_id=None, team_id=None)
    directory = db.Directory(workspace)
    def resolve(radius=50):
        return directory.resolve(point, "2026-11-15", subject, radius)
    assert resolve()["store_id"] is None
    point.update(places="101")
    assert resolve(20)["store_id"] is None
    assert resolve()["store_id"] == 1 and 32 < resolve()["match_meters"] < 35
    workspace.execute(text("INSERT INTO stores(store_number,latitude,longitude,active,created_at,updated_at) VALUES ('102',40.1004,-82.4,true,now(),now())"))
    directory = db.Directory(workspace)
    assert resolve()["match"] == "Ambiguous" and resolve()["store_id"] is None
    db.mapping(workspace, 3, dict(kind="location", value=point["location"], category="home"))
    directory = db.Directory(workspace)
    assert resolve()["location"] == "Home" and resolve()["address"] is None and resolve()["lat"] is None
