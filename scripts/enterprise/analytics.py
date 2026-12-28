"""Replay a simulated reporting month using real, signed-in API clients.

Only synthetic PostgreSQL workspaces served in-process are eligible. SQL reads
select actors and check persisted evidence. All imports go through the API.
"""
import calendar
import csv
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO
from time import perf_counter
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook
from sqlalchemy import text
from starlette.testclient import TestClient

EQ_HEADER = ("7-11 ID", "Work Order", "WO Description", "Assigned Tech", "ASM", "RSM",
             "Director", "Functional Status", "Month Dispatched")
WO_HEADER = ("Work Order", "Store Number", "Status", "Created Date", "PM Technician",
             "Category", "Line of Service", "Actual Work Duration", "Short Description")
GPS_HEADER = ("Vehicle Number", "Driver Name", "Date", "Start Time", "Start Time Zone",
              "Arrival Time", "Arrival Time Zone", "Departure Time", "Travel Time Seconds",
              "Time There (Seconds)", "Time There", "Idle Time (Seconds)", "Distance",
              "Start Location", "Stop Location", "Store Number", "Driver Number",
              "Stop Latitude", "Stop Longitude")


def _engine(client):
    if not __debug__ or not isinstance(client, TestClient):
        raise RuntimeError("Analytics replay requires assertions and an in-process test client.")
    engine = client.app.state.engine
    url = engine.url
    if (url.get_backend_name() != "postgresql" or url.host
            or not re.fullmatch(r"/tmp/field-planner-react-test\.[\w.-]+", url.query.get("host", ""))
            or set(url.query) - {"host", "port"}):
        raise RuntimeError("Only disposable test sockets are supported.")
    with engine.connect() as db:
        identity = db.scalar(text("select metadata_value from public.app_metadata where metadata_key='database_instance_id'"))
        if identity not in ("react-test", "national-test") or db.scalar(text("select inet_server_addr()")):
            raise RuntimeError("Unexpected analytics database.")
    return engine


def _ok(response):
    assert response.is_success, (response.request.url, response.status_code, response.text[:400])
    return response.json()


def _workbook(header, rows):
    book = Workbook()
    book.active.append(header)
    for row in rows:
        book.active.append(row)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def _directory(engine, workspace, first, last):
    with engine.begin() as db:
        slug, *names = db.execute(text("""
            select a.account_slug, a.username, r.username, d.username
            from public.app_users a left join public.app_users r on r.id=a.manager_user_id
            left join public.app_users d on d.id=r.manager_user_id where a.id=:id
        """), {"id": workspace}).one()
        assert re.fullmatch("[a-z0-9_]+", slug)
        db.exec_driver_sql(f'SET LOCAL search_path TO "fp_{slug}"')
        assert db.scalar(text("select current_schema()")) == "fp_" + slug
        rows = db.execute(text("""
            select s.store_number, e.full_name, e.employee_number,
                   exists (select 1 from schedule_items i where i.store_id=s.id
                           and i.work_type='PMT' and i.schedule_date between :first and :last) scheduled
            from stores s join employees e on e.id=s.assigned_pmt_employee_id
            where s.active and e.active order by scheduled desc, s.store_number
        """), dict(first=first, last=last)).all()
    assert rows, "Assign PMT technicians before replaying analytics."
    return slug, names, rows


def _equipment(workspace, names, stores, last):
    half = 1 if last.month <= 6 else 2
    cycle = f"{last.year} H{half}"
    period = "1st" if half == 1 else "2nd"
    rows = []
    for i, (number, person, *_) in enumerate(stores):
        # The two jobs share a store. Only closed, accepted and WIP are eligible.
        for j, item in enumerate(("Ice Maker", "Oven" if i % 2 else "Refrigeration")):
            status = ("Closed Complete", "Closed Complete", "Closed Complete", "Accepted",
                      "Work In Progress", "Cancelled", "Unverified")[(2*i+j+last.month+workspace) % 7]
            rows.append((number, f"E{workspace}-{last:%y%m}-{i}-{j}", f"{last.year} {period} half {item} PM",
                         person, *names, status, calendar.month_name[last.month]))
    eligible = [r for r in rows if r[7] not in ("Cancelled", "Unverified")]
    closed = sum(r[7] == "Closed Complete" for r in eligible)
    count = len(eligible)
    expected = dict(total=len(rows), closed=closed, eligible=count, open=count-closed,
                    completion=closed/count if count else None)
    return cycle, rows, expected


def _orders(workspace, stores, last, volume):
    states = (("Closed Complete", "Completed"), ("Open", "Open"), ("Working", "In Progress"),
              ("Cancelled", "Canceled"), ("Closed Complete", "Completed"), ("Not completed", "Other"))
    rows, ledger = [], {}
    for i in range(volume):
        store, employee, *_ = stores[(i//2) % len(stores)]
        status, label = states[(i + last.month) % len(states)]
        key = f"W{workspace}-{last:%y%m}-{i}"
        created = last.replace(day=last.day - i % last.day)
        rows.append([key, store, status, f"{created} 23:59:59", employee, "Cooling" if i % 2 else "Electrical",
                     "Repair", "01:30" if i % 2 else 45, "Inspect unit"])
        ledger[key] = label
    # A separate ticket changes assignment, disappears in Q1's last upload, then returns.
    if last.month % 4 != 3:
        key = f"X{workspace}-{last.year}"
        status = "Closed Complete" if last.month % 4 == 1 else "Reopened"
        rows.append([key, stores[0][0], status, f"{last.year}-01-01", stores[last.month % len(stores)][1],
                     "Cooling", "Repair", None, "Recall inspection"])
        ledger[key] = "Completed" if status == "Closed Complete" else "Open"
    return rows, ledger


def _gps(stores, first, last, volume):
    zone = ZoneInfo("America/New_York")
    stream = StringIO()
    out = csv.writer(stream)
    out.writerow(GPS_HEADER)
    seen, travel, dwell, qualifying = set(), 0, 0, 0
    for i in range(volume):
        fleet, slot = divmod(i, (last.day-1)*3)
        number, person, identifier, _ = stores[i % min(4, len(stores))]
        seen.add(number)
        start = datetime(first.year, first.month, slot//3+1, (7, 13, 22)[slot % 3], 30, tzinfo=zone)
        arrival = start + timedelta(hours=1)
        minutes = 7 if i % 4 == 1 else 45
        miles = 55 if i % 7 == 0 else 12
        departure = arrival + timedelta(minutes=minutes)
        travel += miles
        dwell += minutes
        qualifying += minutes >= 10
        row = [f"Van-{fleet}", person, start.date(), start.strftime("%H:%M"), start.tzname(),
               arrival.strftime("%H:%M"), arrival.tzname(), departure.strftime("%H:%M"), 3600,
               minutes*60, f"{minutes} minutes", 0, miles, "Depot", "Shop", number, identifier, "", ""]
        out.writerow(row)
        if not i:
            out.writerow(row)
            out.writerow([*row[:-2], 95, -82])
    return stream.getvalue().encode(), dict(visits=volume, unique_stores=len(seen),
        repeat_visits=volume-len(seen), qualifying_visits=qualifying, store_minutes=dwell,
        travel_minutes=volume*60, miles=travel)


def _download(client, base, section, filters, count, tokens):
    from pypdf import PdfReader
    for fmt in ("xlsx", "pdf"):
        result = client.post(base+"section-export", json=dict(sections=[section], format=fmt, filters=filters))
        assert result.is_success, result.text[:400]
        assert int(result.headers["X-Report-Records"]) == count
        stream = BytesIO(result.content)
        if fmt == "xlsx":
            book = load_workbook(stream, read_only=True)
            rows = list(book.worksheets[1].values)[1:]
            assert len(rows) == count
            assert set(tokens) <= {str(value) for row in rows for value in row}
            book.close()
        else:
            content = "".join(page.extract_text() for page in PdfReader(stream).pages)
            assert all(str(token) in content for token in tokens)


def month(client, workspace, when, *, manager=None, equipment_stores=12, work_orders=12,
          gps_trips=8, exports=False, gps_source=_gps):
    """Run after schedule publication. Pass a Manager authorized for this workspace for GPS."""
    engine = _engine(client)
    manager = manager or client
    assert _engine(manager).url == engine.url
    assert min(equipment_stores, work_orders, gps_trips) > 0
    workspace = int(workspace)
    first = date(when.year, when.month, 1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    slug, names, directory = _directory(engine, workspace, first, last)
    assert equipment_stores <= len(directory)
    cycle, eq, expected = _equipment(workspace, names, directory[:equipment_stores], last)
    orders, statuses = _orders(workspace, directory, last, work_orders)
    gps, visits = gps_source(directory, first, last, gps_trips)
    base = f"/api/workspaces/{workspace}/"
    headers = {"Content-Type": "application/octet-stream"}
    times = {}

    def submit(module, payload, **options):
        return client.post(base+module+"/import", params={"name":f"{last}.xlsx", **options},
                           content=payload, headers=headers)

    start = perf_counter()
    workbook = _workbook(EQ_HEADER, eq + eq[:1])
    preview = _ok(submit("equipment", workbook))
    assert preview["valid"] and preview["counts"]["identical_duplicates"] == 1
    confirm = dict(confirm="true", sheet=preview["sheet"], digest=preview["digest"], cycle=cycle, date=str(last))
    saved = _ok(submit("equipment", workbook, **confirm))
    snapshot = saved["id"]
    assert saved["created"]
    assert _ok(submit("equipment", workbook, **confirm)) == dict(created=False, id=snapshot)
    times["equipment_ms"] = round(1000*(perf_counter()-start), 1)

    start = perf_counter()
    book = _workbook(WO_HEADER, orders + orders[:1])
    preview = _ok(submit("work-orders", book))
    assert preview["validation"]["duplicate_row_count"] == 1
    confirmed = dict(confirm="true", digest=preview["digest"])
    uploaded = _ok(submit("work-orders", book, **confirmed))
    assert uploaded["work_order_count"] == len(statuses)
    assert submit("work-orders", book, **confirmed).status_code == 400
    times["orders_ms"] = round(1000*(perf_counter()-start), 1)

    def upload(**options):
        profile = {"timezone":"America/New_York", "dates":"ISO", "distance":"mi", "coverage":"partial"}
        return _ok(manager.post(base+"gps/upload", params={"name":f"Daily-{last}.csv"}, content=gps,
                                headers={**headers, "X-GPS-Profile":json.dumps(dict(profile=profile, **options))}))

    start = perf_counter()
    preferences = _ok(manager.get(base+"gps/options"))["shared"]
    if preferences is None:
        _ok(manager.post(base+"gps/shared", json={"rules":{"qualifying":10}}))
    else:
        assert preferences["rules"]["qualifying"] == 10, "Use a dedicated synthetic GPS workspace."
    preview = upload()
    assert preview["token"], preview["problems"]
    batch = upload(confirm=preview["token"])
    counts = batch["counts"]
    assert (counts["added"], counts["invalid"], counts["duplicates"]) == (2*gps_trips, 1, 1)
    assert upload()["duplicate_of"] == batch["id"]
    times["gps_ms"] = round(1000*(perf_counter()-start), 1)

    start = perf_counter()
    dashboard = _ok(client.get(base+"dashboard/equipment", params={"snapshot":snapshot}))
    assert dashboard["totals"] == expected
    details = _ok(client.get(base+f"equipment/{snapshot}"))
    assert details["open_stores"] == len({r[0] for r in eq if r[7] in ("Accepted", "Work In Progress")})
    assert sum(row["open"] for row in details["summary"]["technician"]) == expected["open"]
    assert details["orders_total"] == len(eq)
    report = _ok(client.get(base+"work-orders", params=dict(presence="latest", size=250)))
    assert report["total"] == len(statuses)
    assert {r["status"]:r["total"] for r in report["statuses"]} == Counter(statuses.values())
    if len(statuses) <= 250:
        assert {r["work_order_id"]:r["normalized_status"] for r in report["rows"]} == statuses
    window = {"start":str(first), "end":str(last)}
    data = _ok(manager.post(base+"gps/report", json={"filters":window, "tables":{"gps.overview":1}}))
    actual = data["tables"]["gps.overview"]["rows"][0]
    assert {key:actual[key] for key in visits} == visits, (visits, actual)
    times["reports_ms"] = round(1000*(perf_counter()-start), 1)

    with engine.begin() as db:
        db.exec_driver_sql(f'SET LOCAL search_path TO "fp_{slug}"')
        assert dict(db.execute(text("""
            select work_order_id, normalized_status from pm_work_order_snapshots
            where workspace_key=:slug and present_in_latest_upload
        """), dict(slug=slug)).all()) == statuses
        assert set(db.execute(text("""
            select wo, store, raw_status from equipment_reporting_work_orders where snapshot_id=:id
        """), dict(id=snapshot))) == {(r[1],r[0],r[7]) for r in eq}
        assert db.scalar(text("select count(distinct event_id) from gps_support where batch_id=:id"),
                         dict(id=batch["id"])) == 2*gps_trips
    if exports:
        start = perf_counter()
        _download(client, base, "equipment.orders", {"snapshot":snapshot}, len(eq), [r[1] for r in eq])
        _download(client, base, "orders.detail", {"presence":"latest"}, len(orders), list(statuses))
        _download(manager, base, "gps.visit_details", window, gps_trips, [directory[0][0]])
        times["exports_ms"] = round(1000*(perf_counter()-start), 1)
    return dict(equipment=len(eq), equipment_closed=expected["closed"], equipment_eligible=expected["eligible"],
                work_orders=len(orders), gps_trips=gps_trips, gps_events=2*gps_trips, gps_invalid=1,
                gps_qualifying=visits["qualifying_visits"], reports=4, exports=6 if exports else 0, **times)
