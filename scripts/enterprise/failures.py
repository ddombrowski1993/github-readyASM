"""Run bounded failure controls in a newly created, socket-only PostgreSQL lab."""
import json
import re
import subprocess
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from time import perf_counter

from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.testclient import TestClient

from . import analytics, directory, lab, load


@contextmanager
def interrupt_after(engine, sql_pattern):
    """Interrupt the application after PostgreSQL executed the named statement."""
    hits = []

    def interrupt(conn, cursor, statement, params, context, many):
        if not hits and re.search(sql_pattern, statement.replace('"', ''), re.I):
            hits.append(cursor.rowcount)
            raise SQLAlchemyError("Synthetic interruption after SQL")

    event.listen(engine, "after_cursor_execute", interrupt)
    try:
        yield
        assert hits, sql_pattern
    finally:
        event.remove(engine, "after_cursor_execute", interrupt)


def unavailable(result):
    assert result.status_code == 503, result.status_code
    assert result.json() == {"error": "Workspace data is temporarily unavailable."}
    assert not result.headers.get("Content-Disposition")


def suppress_response(app, client, endpoint, options):
    """Discard a committed response at the ASGI boundary before the caller sees it."""
    status = []

    async def disconnect(scope, receive, send):
        async def drop(message):
            if message["type"] == "http.response.start":
                status.append(message["status"])
        await app(scope, receive, drop)
        raise ConnectionError("Lost confirmation")

    transport = TestClient(disconnect, base_url=lab.ORIGIN, headers={"Origin": lab.ORIGIN})
    transport.cookies.update(client.cookies)
    try:
        transport.post(endpoint, **options)
    except ConnectionError:
        assert status == [200]
    else:
        raise AssertionError("Confirmation reached client")
    finally:
        transport.close()


def state(engine):
    """Compare actual row values. PostgreSQL sequence gaps after rollback are valid."""
    tables = ("stores", "employees", "teams", "schedules", "schedule_items", "pmt_schedule_runs",
              "equipment_reporting_snapshots", "equipment_reporting_work_orders",
              "pm_work_order_snapshots", "pm_work_order_upload_runs", "gps_batches", "gps_events")
    with engine.begin() as db:
        db.exec_driver_sql("set transaction isolation level repeatable read, read only")
        return {name: db.exec_driver_sql(f"select t::text from fp_asm01.{name} t order by 1").scalars().all()
                for name in tables}


def schedule(app, client, path):
    from src.react_pmt_planning import MODES

    engine = app.state.engine
    with engine.connect() as db:
        pairs = db.exec_driver_sql("select assigned_pmt_employee_id,id from fp_asm01.stores order by id").all()
    people = defaultdict(list)
    for emp, store in pairs:
        people[emp].append(store)
    body = dict(start="2028-01", end="2028-06", default_target=8, name="Recovery control",
                technicians=[dict(id=emp, stores=stores) for emp, stores in people.items()],
                mode=MODES[0], direction="North to South", publication="new-cycle")
    url = path+"pmt-planning/"
    review = lab.checked(client.post(url+"publish-review", json=body))
    assert not review["blocked"] and not review["unscheduled"]
    body.update(confirm=True, signature=review["signature"])
    publish = url+"publish-new-cycle"
    before = state(engine)
    with interrupt_after(engine, r"insert into (?:fp_asm01\.)?schedule_items\b"):
        unavailable(client.post(publish, json=body))
    assert state(engine) == before
    assert lab.checked(client.post(publish, json=body))["created"] == len(pairs)
    assert client.post(publish, json=body).status_code == 409
    with engine.connect() as db:
        saved = db.exec_driver_sql("select employee_id,store_id from fp_asm01.schedule_items").all()
    assert len(pairs) == len(saved) and set(pairs) == set(saved)


def run(root):
    with lab.api(root) as app:
        engine = app.state.engine
        load.guard(engine)
        admin = lab.login(app, "steward")
        for name, parent in lab.hierarchy(1, 1, 1).items():
            lab.onboard(admin, name, parent)
        admin.close()
        directory.seed_area(app, 0, size=60, pmt=2, bet=2, teams=1, calibration=1)
        uid = lab.users(engine)["asm01"]
        path = f"/api/workspaces/{uid}/"
        dashboard = path+"dashboard"
        manager = lab.login(app, "rsm01")
        client = lab.login(app, "asm01")
        analytics.month(client, uid, date(2027, 1, 1), manager=manager)
        schedule(app, client, path)
        print("PMT rollback, resubmission and conflict verified", flush=True)

        last = date(2027, 2, 28)
        _, names, stores = analytics._directory(engine, uid, last.replace(day=1), last)
        cycle, rows, totals = analytics._equipment(uid, names, stores[:12], last)
        payload = analytics._workbook(analytics.EQ_HEADER, rows)
        endpoint = path+"equipment/import"
        params = {"name": "February.xlsx"}
        options = dict(content=payload, params=params, headers={"Content-Type": "application/octet-stream"})
        before = state(engine)
        malformed = client.post(endpoint, **dict(options, content=payload[:200]))
        assert malformed.status_code == 400 and malformed.json()["error"]
        preview = lab.checked(client.post(endpoint, **options))
        assert preview["valid"]
        params.update(confirm="true", sheet=preview["sheet"], digest=preview["digest"], cycle=cycle, date=str(last))
        with interrupt_after(engine, r"insert into (?:fp_asm01\.)?equipment_reporting_work_orders\b"):
            unavailable(client.post(endpoint, **options))
        assert state(engine) == before
        print("Malformed workbook and interrupted import verified", flush=True)

        with engine.begin() as db:
            expired = db.execute(text("""
                update public.fp_react_sessions set expires_at=now()-interval '1 minute'
                where user_id=:uid and expires_at>now()
            """), {"uid": uid})
            assert expired.rowcount > 0
        for result in (client.get(dashboard), client.post(endpoint, **options)):
            assert result.status_code == 401 and result.json()["error"] == "Sign in to continue."
        assert state(engine) == before
        stale = client.cookies
        client.close()
        client = lab.login(app, "asm01")
        assert lab.checked(client.get(dashboard))["active_stores"] == 60
        with engine.connect() as db:
            assert db.exec_driver_sql("show data_directory").scalar() == str(root/"data")
            assert not db.exec_driver_sql("show listen_addresses").scalar()
        stop(root)
        try:
            unavailable(client.get("/api/health"))
            unavailable(client.get(dashboard))
            unavailable(client.post(endpoint, **options))
        finally:
            started = perf_counter()
            subprocess.run(["pg_ctl", "-D", root/"data", "-l", root/"server.log", "-w", "-t", "30",
                            "-o", f"-h '' -k {root} -c jit=off -c max_locks_per_transaction=256", "start"],
                           check=True, stdout=subprocess.DEVNULL)
        assert lab.checked(client.get("/api/health"))["status"] == "ok"
        assert lab.checked(client.get(dashboard))["active_stores"] == 60
        recovery_seconds = round(perf_counter()-started, 3)
        assert state(engine) == before
        print("Expired session, database stop and restart verified", flush=True)

        suppress_response(app, client, endpoint, options)
        expected = state(engine)
        assert len(expected["equipment_reporting_snapshots"]) == 2
        assert len(expected["equipment_reporting_work_orders"]) == 48
        for key, values in before.items():
            assert set(values) <= set(expected[key])
        current = client.cookies
        client.close()
        manager.close()

    with lab.api(root) as app:
        engine = app.state.engine
        client = TestClient(app, base_url=lab.ORIGIN, headers={"Origin": lab.ORIGIN},
                            raise_server_exceptions=False)
        client.cookies.update(stale)
        assert client.get(dashboard).status_code == 401
        client.cookies.clear()
        client.cookies.update(current)
        assert lab.checked(client.get(dashboard))["active_stores"] == 60
        receipt = lab.checked(client.post(endpoint, **options))
        assert receipt["created"] is False
        snapshot = receipt["id"]
        assert lab.checked(client.get(dashboard+"/equipment", params={"snapshot": snapshot}))["totals"] == totals
        filters = {"snapshot": snapshot}
        with interrupt_after(engine, r"from (?:fp_asm01\.)?equipment_reporting_work_orders\b"):
            failure = client.post(path+"section-export",
                json=dict(sections=["equipment.orders"], format="xlsx", filters=filters))
        unavailable(failure)
        analytics._download(client, path, "equipment.orders", filters, len(rows), [r[1] for r in rows])
        client.close()
        manager = lab.login(app, "rsm01")
        rollup = lab.checked(manager.get("/api/managed-dashboard"))
        assert not rollup["unavailable"] and rollup["distinct"]["stores"] == 60
        manager.close()
        assert expected == state(engine)
        print(json.dumps(dict(restart_to_dashboard_seconds=recovery_seconds, failed_export_status=failure.status_code,
                              saved={key: len(values) for key, values in expected.items()}, totals=totals)))


def stop(root):
    subprocess.run(["pg_ctl", "-D", root/"data", "-w", "-t", "30", "-m", "fast", "stop"],
                   check=True, stdout=subprocess.DEVNULL)


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    lab.isolate()
    root = lab.start()
    print("Fresh disposable recovery lab", root, flush=True)
    try:
        lab.bootstrap(root)
        run(root)
    finally:
        if (root/"data/postmaster.pid").exists():
            stop(root)
        assert not (root/"data/postmaster.pid").exists()
        print("Disposable lab stopped", flush=True)


if __name__ == "__main__":
    main()
