"""Bounded opt-in service workload over the disposable enterprise organization."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
import json
import os
from pathlib import Path
from threading import Barrier
from time import perf_counter
from zipfile import ZipFile
from io import BytesIO

import pytest
from sqlalchemy import event, text

from scripts.enterprise.load import guard, percentile, resources
from src import hybrid_modules as modules
from src.forms_access import assignments, people, periods
from src.forms_collect import collect
from src.forms_engine import validate, evaluate
from src.forms_reports import report
from src.react_forms import library
from test_react_api_postgres import api_environment, private_postgres, react_test_url
from test_turnover_scale import organization, AREAS

pytestmark = pytest.mark.skipif(
    os.getenv("FIELD_PLANNER_FORMS_SCALE") != "1" or os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1",
    reason="Run the bounded scale study with both Forms and disposable PostgreSQL flags.",
)


def deep(n):
    questions = []
    for i in range(n):
        q = dict(
            id=f"q{i}",
            type="yesno",
            text=f"Inspect unit {i + 1}",
            required=True,
            options=[dict(id="yes", label="Yes"), dict(id="no", label="No")],
        )
        if i:
            q.update(when=dict(id=f"q{i - 1}", op="eq", value="yes"))
        questions.append(q)
    doc = dict(
        title=f"Nationwide quality check · {n}",
        sections=[dict(id="s", title="Inspection", questions=questions)],
    )
    validate(doc)
    values = dict(answers={q["id"]: "yes" for q in questions})
    result = evaluate(doc, values, True)
    assert len(result["answers"]) == n
    return doc, values, result


@contextmanager
def measure(engine, label):
    guard(engine)
    calls = 0

    def observe(*_):
        nonlocal calls
        calls += 1

    event.listen(engine, "before_cursor_execute", observe)
    start = perf_counter()
    _, _, machine, idle = resources()
    try:
        yield
    finally:
        elapsed = (perf_counter() - start) * 1000
        _, rss, end, rest = resources()
        event.remove(engine, "before_cursor_execute", observe)
        print(
            label,
            round(elapsed, 1),
            "ms",
            calls,
            "calls",
            rss,
            "MiB RSS",
            round(100 * (1 - (rest - idle) / max(end - machine, 1)), 1),
            "% machine busy",
            flush=True,
        )


def replay(engine, f, values):
    barrier = Barrier(8)

    def request(user, body, action):
        barrier.wait(timeout=60)
        now = perf_counter()
        with engine.begin() as db:
            result = collect(db, f, user, {"respond"}, body, action)
        return result, (perf_counter() - now) * 1000

    users = [dict(id=i, name=f"Area {i}") for i in range(101, 109)]
    batch = [{} for _ in users]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for action in ("start", "save", "submit"):
            with measure(engine, "8 simultaneous " + action):
                results = list(pool.map(request, users, batch, [action] * len(users)))
            times = [ms for _, ms in results]
            print(action, "p50", percentile(times, 0.5), "max", percentile(times, 1), flush=True)
            batch = [
                dict(
                    id=b.get("id", r.get("id")),
                    revision=r["revision"],
                    data=values,
                    requestId=f"after-{action}-{i}",
                )
                for i, (b, (r, _)) in enumerate(zip(batch, results))
            ]
            if action == "submit":
                assert all(r["submitted"] for r, _ in results)


def test_forms_national(api_environment):
    engine = api_environment
    enabled = {modules.MANAGER: True, "Stores": True, modules.TURNOVER: True}
    organization(engine)
    with engine.begin() as db:
        db.execute(text(Path("database_migrations/react_forms_v1.sql").read_text()))
        db.execute(
            text("""
          insert into fa_members(login,name,password_hash,area_id,creator)
            values('coord1','Coordinator 1','disabled',101,true),('coord2','Coordinator 2','disabled',102,true);
          insert into fa_members(login,name,password_hash,area_id,employee)
            values('tech1','Technician 1','disabled',101,1)
        """)
        )
        for n in (5, 25, 100, 200):
            doc, values, data = deep(n)
            db.execute(
                text("insert into fa_forms(id,version,owner,status,draft) values(:id,1,10,'published',:doc)"),
                dict(id=str(n), doc=json.dumps(doc)),
            )
            db.execute(
                text("insert into fa_versions(form_id,version,doc) values(:id,1,:doc)"),
                dict(id=str(n), doc=json.dumps(doc)),
            )
        db.execute(
            text("insert into fa_versions(form_id,version,doc) values('5',2,:doc)"),
            dict(doc=json.dumps(deep(5)[0])),
        )
    f = dict(id="5", version=1, status="published")
    with engine.begin() as db:

        def scope(i):
            return people(db, dict(id=i, role="Manager"), enabled)

        directory = scope(10)
        assert set(AREAS) <= directory.keys() and {-1, -2, -3} <= directory.keys()
        assert 109 not in scope(21)
        batch = dict(people=list(AREAS), mode="store", start="2027-01-01", due="2027-01-31")
        with measure(engine, "preview"):
            p = assignments(db, f, directory, batch, enabled, False)
        assert (p["people"], p["stores"], p["expected"], p["duplicates"], p["missing"]) == (
            30,
            15000,
            15000,
            0,
            [],
        )
        with measure(engine, "issue"):
            assignments(db, f, directory, dict(batch, proof=p["proof"]), enabled, True)
        assert assignments(db, f, directory, batch, enabled, False)["duplicates"] == 15000
        assert db.execute(
            text("select count(distinct store),count(distinct area_id) from fa_assignments")
        ).one() == (15000, 30)
        assert (
            db.scalar(
                text("""select count(*) from fa_assignments where area_id <> user_id
            or (cast(store as int)-10001)/500+101 <> area_id""")
            )
            == 0
        )
        months = dict(mode="person", people=list(AREAS), start="2027-01-31", frequency="monthly", count=24)
        dates = list(periods(months))
        assert dates[13][0] == date(2028, 2, 29) and dates[-1][0] == date(2028, 12, 31)
        f2 = dict(f, id="25")
        pv = assignments(db, f2, directory, months, enabled, False)
        assert pv["expected"] == 720
        assignments(db, f2, directory, dict(months, proof=pv["proof"]), enabled, True)
        db.execute(
            text(
                """update fa_assignments set status='completed' where form_id='25' and period='2027-01-31'"""
            )
        )
        assert report(db, "25", {"period": "2027-02-28"}, True)["totals"]["outstanding"] == 30
        technician = dict(people=[-3], mode="person")
        p = assignments(db, f2, directory, technician, enabled, False)
        assignments(db, f2, directory, dict(technician, proof=p["proof"]), enabled, True)
    with measure(engine, "seed 100000"), engine.begin() as db:
        db.execute(
            text("""
          update fa_assignments set status='completed' where form_id='5' and mod(cast(store as int),3)<>0;
          insert into fa_responses(id,form_id,version,user_id,respondent,assignment_id,status,attempt,
                                   participant,submitted_at,data)
          select id,'5',1,user_id,respondent,id,'submitted',1,'u'||user_id,date '2027-01-20',:data
          from fa_assignments where form_id='5' and status='completed';
          insert into fa_responses(id,form_id,version,respondent,status,attempt,participant,submitted_at,data)
          select 'public'||i,'5',2,'Anonymous','submitted',1,'guest'||i,date '2028-01-01'+mod(i,366),:data
          from generate_series(1,90000) i;
          analyze fa_assignments; analyze fa_responses
        """),
            dict(data=json.dumps(deep(5)[2])),
        )
    with engine.connect() as db:
        with measure(engine, "ASM library"):
            assert len(library(db, dict(id=101, role="User", creator=True), enabled, {}, False)["jobs"]) == 25
        with measure(engine, "owner library"):
            assert any(
                f["responses"] == 100000
                for f in library(db, dict(id=10, role="Manager", creator=True), enabled, {}, False)["items"]
            )
        for area, n in [(21, 4000), (11, 7500), (10, 15000)]:
            ids = list(set(scope(area)) & set(AREAS))
            with measure(engine, f"regional report {area}"):
                t = report(db, "5", {}, False, ids)["totals"]
            stores = [10001 + (a - 101) * 500 + i for a in ids for i in range(500)]
            assert (t["assigned"], t["submissions"]) == (n, sum(s % 3 != 0 for s in stores))
        with measure(engine, "national report"):
            national = report(db, "5", {}, True)
        t = national["totals"]
        assert (t["assigned"], t["completed"], t["outstanding"], t["submissions"], t["completion"]) == (
            15000,
            10000,
            5000,
            100000,
            66.7,
        )
        assert len(national["rows"]) == 25 and len(national["charts"]) == 10
        with measure(engine, "summary panel"):
            assert report(db, "5", dict(panel="Summary"), True)["totals"] == t
        with measure(engine, "record page 100"):
            records = report(db, "5", dict(page=99, panel="Records"), True)
            assert len(records["rows"]) == 25 and records["totals"]["records"] == 105000
        with measure(engine, "national xlsx"):
            book = report(db, "5", dict(export="xlsx"), True)
        assert ZipFile(BytesIO(book.body)).testzip() is None
        print("Excel bytes", len(book.body), flush=True)
    for n in (5, 25, 100, 200):
        replay(engine, dict(f, id=str(n)), deep(n)[1])
    with engine.begin() as db:
        # Exercise personnel and inventory changes against frozen assignments.
        db.execute(
            text("""
          update fp_lake101.stores set active=false where store_number='10002';
          insert into fp_lake102.stores (store_number,store_name,address,city,state,active,created_at,updated_at)
              values('10002','Station 2','2 Fiction Road','Lake 101','OH',true,now(),now());
          update fp_lake101.employees set active=false where id=1;
          update fa_members set active=false where id=-3;
          insert into fa_members(login,name,password_hash,area_id,employee)
              values('replacement','Replacement','disabled',101,2);
          update app_users set account_role='Manager', manager_user_id=11 where id=101;
        """)
        )
        directory = scope(10)
        assert -3 not in directory and -4 in directory and 101 not in scope(21)
        assert db.scalar(text("select count(*) from fa_assignments where user_id=-3")) == 1
        assert db.scalar(text("select area_id from fa_assignments where store='10002'")) == 101
        assert report(db, "5", dict(store="10001"), True)["rows"][0]["rsm"] == "Manager 21"
        moved = dict(batch, stores=["10002"], start="2028-01-01", due="2028-01-31")
        p = assignments(db, f, directory, moved, enabled, False)
        assert p["expected"] == 1
        assignments(db, f, directory, dict(moved, proof=p["proof"]), enabled, True)
        assert (
            db.scalar(text("select area_id from fa_assignments where store='10002' and period='2028-01-01'"))
            == 102
        )
    print("Final guard", guard(engine), flush=True)
