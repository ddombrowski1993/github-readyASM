"""Local Chromium walkthrough. Only for a quiescent disposable national fixture."""
import argparse
import json
import os
import re
import socket
import subprocess
import threading
import time
from datetime import date, timedelta
from email import message_from_bytes, policy
from pathlib import Path

import uvicorn
from openpyxl import load_workbook
from sqlalchemy import create_engine, text

from . import lab


def cases(engine, names, day, email=False):
    """Cross-check rendered counts against raw source rows from active descendants."""
    with engine.connect() as db:
        if db.scalar(text("show listen_addresses")) or db.scalar(text(
            "select metadata_value from public.app_metadata where metadata_key='database_instance_id'"
        )) != "national-test":
            raise ValueError("Expected the socket-only national cluster")
        users = {r.username: r for r in db.exec_driver_sql(
            "select * from public.app_users where active=1 and account_role in ('User','Manager')"
        )}
        stats = {}
        month = day.replace(day=1)
        for row in users.values():
            if not re.fullmatch(r"[a-z]+[0-9]+", row.account_slug):
                raise ValueError("Unknown simulation workspace")
            db.exec_driver_sql("set local search_path to fp_" + row.account_slug)
            stores = list(db.scalars(text("select store_number from stores where active order by id")))
            employees = list(db.scalars(text("select employee_number from employees where active")))
            stops = db.execute(text("""
                select i.status, s.status, r.status from schedule_items i
                left join schedules s on i.schedule_id=s.id left join pmt_schedule_runs r on i.pmt_schedule_run_id=r.id
                where i.work_type='PMT' and i.schedule_date>=:start and i.schedule_date<:end
            """), dict(start=month, end=(month+timedelta(days=32)).replace(day=1)))
            retired = {"snapshot", "archived", "historical", "deleted", "draft"}
            counted = [status for status, schedule, run in stops
                       if not {(run or "").strip().lower(), (schedule or "").strip().lower()} & retired
                       and (status or "").strip().lower() not in {"archived","superseded","transferred","deleted"}]
            stats[row.id] = (stores, employees, counted)
        for user, width, height, dark in names:
            person = users[user]
            scope = {person.id}
            if person.account_role == "Manager":
                while more := {r.id for r in users.values() if r.manager_user_id in scope} - scope:
                    scope.update(more)
                scope.remove(person.id)
            stores = [s for uid in scope for s in stats[uid][0]]
            staff = [s for uid in scope for s in stats[uid][1]]
            stops = [s for uid in scope for s in stats[uid][2]]
            if not stores or len(stores) != len(set(stores)):
                raise ValueError(f"{user} requires unique active stores")
            draft = None
            if email and person.account_role == "User":
                db.exec_driver_sql("set local search_path to fp_" + person.account_slug)
                rows = db.execute(text("""
                    select r.id, e.full_name, s.store_number, i.sequence_number
                    from schedule_items i join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
                    join employees e on e.id=i.employee_id join stores s on s.id=i.store_id
                    where i.work_type='PMT' and r.status='Published' and i.schedule_date>=:start
                      and i.schedule_date<:end and lower(i.status) in ('completed','scheduled','in progress')
                    order by r.id desc,e.full_name,i.sequence_number
                """), dict(start=month,end=(month+timedelta(days=32)).replace(day=1))).all()
                if not rows:
                    raise ValueError(f"No published PMT stops for {user} in {month}")
                plan, name = rows[0][:2]
                draft = dict(run=str(plan), name=name, month=month.strftime("%B %Y"),
                             stops=[number for run, who, number, seq in rows if run==plan and who==name])
            yield dict(width=width, height=height, dark=dark, user=user, role=person.account_role, draft=draft,
                       id=str(person.id), stores=len(stores), employees=len(set(staff)),
                       pmt=dict(scheduled=len(stops), completed=stops.count("Completed")), sample=stores[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dist", type=Path, default=Path("prototype/dist"))
    parser.add_argument("--database", default="national")
    parser.add_argument("--day", type=date.fromisoformat, default=date(2027, 1, 4))
    parser.add_argument("--baseline", action="store_true", help="Measure filter loss in a pre-fix bundle")
    parser.add_argument("--users", nargs="+", help="One desktop run for each listed account")
    parser.add_argument("--email", action="store_true", help="Verify one published PMT technician and month per ASM")
    args = parser.parse_args()
    names = [(user,1440,900,False) for user in args.users] if args.users else [
        ("asm01",1366,768,False), ("asm01",390,844,True), ("rsm01",820,1180,True),
        ("dir01",1440,900,False), ("vp01",1440,900,False)]
    lab.isolate()
    from src import database, react_api, react_management, manager_rollup, report_builder
    url = lab.configure(args.root, args.database)

    class OperationalDate(date):
        @classmethod
        def today(cls):
            return args.day

    # Only these dashboard modules and the browser use this day. Wall time,
    # session expiry and the PostgreSQL system clock are deliberately unchanged.
    for module in (database, react_api, react_management, manager_rollup, report_builder):
        module.date = OperationalDate
    engine = create_engine(url)
    try:
        scenarios = list(cases(engine,names,args.day,args.email))
    finally:
        engine.dispose()
    args.output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        os.environ["FIELD_PLANNER_API_ORIGIN"] = f"http://127.0.0.1:{port}"
        app = react_api.create_app(args.dist)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 30
            while not server.started and thread.is_alive() and time.monotonic() < until:
                time.sleep(.04)
            if not server.started:
                raise RuntimeError("Local server unavailable")
            config = dict(cases=scenarios, date=args.day.isoformat(), output=str(args.output),
                          password=lab.PASSWORD, port=port, baseline=args.baseline)
            subprocess.run(["node", Path(__file__).with_suffix(".cjs")], input=json.dumps(config),
                           text=True, check=True, timeout=120 + 120*len(names))
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    for case in scenarios:
        if draft := case["draft"]:
            filename = args.output / f'{case["user"]}-{case["width"]}.eml'
            mail = message_from_bytes(filename.read_bytes(),policy=policy.default)
            assert mail["X-Unsent"] == "1" and not any(mail.get(k) for k in ("To","Cc","Bcc"))
            body = mail.get_body(("plain",)).get_content()
            assert re.findall(r"Stop \d+ · Store (\d+)",body) == draft["stops"]
            assert draft["month"] in mail["Subject"]
            print(f"{filename.name} verified {len(draft['stops'])} ordered stops")
        if case["role"] != "Manager" or case["width"] <= 1000:
            continue
        workbook = args.output / f'{case["user"]}-{case["width"]}.xlsx'
        book = load_workbook(workbook, read_only=True)
        try:
            actual = dict(book["Summary"].values)
            expected = {"Active Stores": case["stores"], "Active Employees": case["employees"],
                        "PMT Scheduled This Month": case["pmt"]["scheduled"],
                        "PMT Completed This Month": case["pmt"]["completed"]}
            for key, value in expected.items():
                if int(actual[key]) != value:
                    raise AssertionError((workbook.name, key, actual[key], value))
            print(f"{workbook.name} verified {expected}")
        finally:
            book.close()


if __name__ == "__main__":
    main()
