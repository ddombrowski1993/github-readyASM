"""Opt-in PostgreSQL survey load check. No hosted API, external data or persistent test database."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
import subprocess
from statistics import median
from threading import Barrier, Lock
from time import perf_counter
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text

from scripts.enterprise.load import guard, percentile, resources
from test_management_hierarchy import client_for_test, login
from test_react_api_postgres import Base, EquipmentReportingBase, api_environment, private_postgres, react_test_url
from test_turnover_api import MIGRATION, complete

pytestmark = pytest.mark.skipif(
    os.getenv("FIELD_PLANNER_TURNOVER_SCALE") != "1" or os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1",
    reason="Opt in with both disposable PostgreSQL and turnover scale flags on a Linux test host.",
)
AREAS = range(101, 131)
HIERARCHY = {10: None, 11: 10, 12: 10, 13: 10, 21: 11, 22: 12, 23: 11, 24: 13}
HIERARCHY.update({k: 21 if k <= 108 else 22 if k <= 116 else 23 if k <= 123 else 24 for k in AREAS})
AREA = "/api/workspaces/101/turnover"
MANAGED = "/api/managed-turnover"


def organization(engine):
    for uid, parent in HIERARCHY.items():
        guard(engine)
        with engine.begin() as db:
            # Use the existing disposable test account verifier for synthetic management identities.
            db.execute(text("""
                insert into public.app_users
                    (id,username,email,first_name,last_name,account_slug,account_role,manager_user_id,active,password_hash)
                select :uid,:slug,:email,:name,:last,:slug,:role,:parent,1,password_hash
                from public.app_users where id=3
            """), dict(uid=uid, slug=f"lake{uid}", email=f"lake{uid}@example.test",
                       name="Area" if uid in AREAS else "Manager", last=str(uid),
                       role="User" if uid in AREAS else "Manager", parent=parent))
            db.exec_driver_sql(f"create schema fp_lake{uid}; set local search_path to fp_lake{uid}")
            Base.metadata.create_all(db)
            EquipmentReportingBase.metadata.create_all(db)
            if uid in AREAS:
                db.execute(text("""
                    insert into employees (employee_number,full_name,role,active,created_at,updated_at)
                    select 'T'||:district||'-'||i, 'Fixture '||:district||' Worker '||i,
                           case when i<=13 then 'PMT' when i<=21 then 'Brand Enhancement'
                                else 'Calibration' end, true, now(), now()
                    from generate_series(1,26) i;
                    insert into stores (store_number,store_name,address,city,state,active,created_at,updated_at)
                    select (:start+i)::text, 'Station '||i, i||' Fiction Road','Lake '||:district,
                           'OH',true,now(),now()
                    from generate_series(1,500) i
                """), {"district": str(uid), "start": 10000 + (uid - 101) * 500})
    print("National fixture ready", flush=True)


def seed_surveys(engine):
    """Populate the read workload directly. Write-path behavior has separate API tests."""
    sample = complete()
    fixed = {k: v for k, v in sample["answers"].items() if k not in ("1", "2")}
    unfinished = {k: v for k, v in fixed.items() if int(k) < 45}
    with engine.begin() as db:
        db.execute(text(MIGRATION))
    for uid in AREAS:
        guard(engine)
        with engine.begin() as db:
            db.execute(text(f"""
                insert into fp_lake{uid}.turnover_surveys
                    (id, workspace_id, surveyed_by, asm, store_id, store_number, address, city, state, survey_date,
                     survey_type, status, created_at, updated_at, completed_at, template_version, version, section,
                     answered, applicable, answers, notes, request_id, request_digest)
                select gen_random_uuid(), :uid, :uid, :label, id, store_number, address, city, state, day,
                       case when mod(id, 2)=0 then 'New to Industry' else 'Changeover' end,
                       case when pending then 'draft' else 'completed' end, day,
                       day + interval '30 minutes', case when not pending then day + interval '30 minutes' end,
                       1, 3, case when pending then 4 else 6 end, case when pending then :partial else 47 end,
                       47, jsonb_build_object('1', store_number,'2', address) ||
                       case when pending then cast(:partial_answers as jsonb) else cast(:answers as jsonb) end,
                       jsonb_build_object('1','Fictional inspection '||store_number,'11','Checked the exterior label'),
                       gen_random_uuid(), 'fixture'
                from (select *, mod(id,20)=0 pending, date '2027-01-01'+((id-1)*731/500) as day
                      from fp_lake{uid}.stores) s
            """), dict(uid=uid, label=f"Area {uid}", answers=json.dumps(fixed),
                       partial_answers=json.dumps(unfinished), partial=len(unfinished)+2))
            db.exec_driver_sql(f"analyze fp_lake{uid}.turnover_surveys")
    print("15,000 records ready", flush=True)


class Run:
    def __init__(self, engine, stack):
        self.engine = engine
        self.clients = {}
        self.calls = defaultdict(int)
        self.samples = defaultdict(list)
        self.operations = defaultdict(set)
        self.sizes = defaultdict(list)
        self.cpu = defaultdict(list)
        self.lock = Lock()
        self.active = self.peak = 0
        for uid in (101, 21, 24, 11, 10):
            client = stack.enter_context(client_for_test())
            login(client, uid)
            self.clients[uid] = client

            def observe(*args, key=uid):
                self.calls[key] += 1

            event.listen(client.app.state.engine, "before_cursor_execute", observe)

    def request(self, uid, path, label, **params):
        first = self.calls[uid]
        with self.lock:
            self.active += 1
            self.peak = max(self.active, self.peak)
        _, _, begin, idle = resources()
        start = perf_counter()
        response = self.clients[uid].get(path, params=params)
        elapsed = (perf_counter() - start) * 1000
        _, _, end, rest = resources()
        assert response.is_success, (path, response.status_code)
        with self.lock:
            self.active -= 1
            self.samples[label].append(elapsed)
            self.operations[label].add(self.calls[uid] - first)
            self.sizes[label].append(len(response.content))
            self.cpu[label].append(100*(1-(rest-idle)/max(end-begin, 1)))
        return response.json()

    def dashboards(self, phase):
        guard(self.engine)
        asm = self.request(101, "/api/workspaces/101/dashboard", "asm " + phase)
        national = self.request(10, "/api/managed-dashboard", "national " + phase)
        assert (asm["active_stores"], asm["active_employees"]) == (500, 26)
        assert not national["unavailable"]
        assert (national["distinct"]["stores"], national["distinct"]["employees"]) == (15000, 780)
        return asm, national

    def register(self):
        for i in range(20):
            guard(self.engine)
            own = self.request(101, AREA, "asm page", offset=i*20)
            assert own["editable"] and own["total"] == 500 and len(own["rows"]) == 20
            assert own["counts"] == dict(completed=475, draft=25, nti=225, changeover=250)
            hit = self.request(101, AREA, "store lookup", lookup=f"{10001+i}")
            assert hit["store"]["id"] == i+1
            national = self.request(10, MANAGED, "national page", offset=i*700)
            assert national["total"] == 14250 and len(national["rows"]) == 20
            assert national["counts"] == dict(completed=14250, draft=750, nti=6750, changeover=7500)
            for row in own["rows"] + national["rows"]:
                assert "answers" not in row and "notes" not in row
            result = self.request(10, MANAGED, "national search", q=str(10001 + i*500))
            assert result["total"] == 1
            record = self.request(10, MANAGED, "national detail", id=result["rows"][0]["id"])
            assert record["workspace_id"] == 101+i
            assert record["answers"]["1"] == str(10001+i*500) and len(record["answers"]) == 47
        for year, per_area in ((2027, 238), (2028, 237)):
            params = {"from": f"{year}-01-01", "to": f"{year}-12-31"}
            result = self.request(10, MANAGED, "annual", **params)
            assert result["total"] == per_area*30
        scoped = self.request(10, MANAGED, "branch", manager=11, region=23)
        assert scoped["total"] == 7*475

    def simultaneous(self):
        people = {10: 30, 11: 15, 21: 8, 24: 7, 101: 1}
        barrier = Barrier(len(people), timeout=20)

        def read(uid):
            barrier.wait()
            managed = uid != 101
            page = self.request(uid, MANAGED if managed else AREA, f"overlap {uid}", offset=offset)
            assert page["total"] == (people[uid]*475 if managed else 500)
            assert page["counts"]["draft"] == people[uid]*25
            assert len(page["rows"]) == 20
            if managed:
                assert all(row["status"] == "completed" for row in page["rows"])

        with ThreadPoolExecutor(max_workers=len(people)) as pool:
            for offset in range(0, 400, 20):
                guard(self.engine)
                list(pool.map(read, people))
        assert self.peak > 1

    def report(self):
        for label, values in self.samples.items():
            print("SURVEY", label, len(values), "median", round(median(values), 2),
                  "p95", percentile(values, .95), "max", round(max(values), 2),
                  "SQL", sorted(self.operations[label]), "bytes", max(self.sizes[label]),
                  "host busy", round(median(self.cpu[label]), 1), flush=True)
        print("SURVEY peak in flight", self.peak, flush=True)


def test_national_turnover_scale(private_postgres, api_environment, monkeypatch):
    assert private_postgres is not None
    organization(api_environment)
    # Compare two otherwise identical organizations in alternating order so
    # unrelated host activity is less likely to favor one database consistently.
    source = api_environment.url
    assert not source.host and source.query["host"] == str(private_postgres)
    duplicate = source.set(database="with_surveys_" + uuid4().hex)
    socket = ["-h", str(private_postgres), "-p", "5432"]
    api_environment.dispose()
    subprocess.run(["createdb", *socket, "--template", source.database, duplicate.database], check=True)
    updated = create_engine(duplicate)
    try:
        seed_surveys(updated)
        with ExitStack() as stack:
            original = Run(api_environment, stack)
            with monkeypatch.context() as env:
                env.setenv("FIELD_PLANNER_API_DATABASE_URL", duplicate.render_as_string(hide_password=False))
                run = Run(updated, stack)
            assert original.clients[101].get(AREA).status_code == 503
            assert run.clients[101].get(AREA).is_success
            print("SURVEY resources before", guard(api_environment), flush=True)
            for i in range(20):
                pair = [(original, "before"), (run, "after")]
                first, second = [client.dashboards(stage) for client, stage in pair[::1 if i%2 else -1]]
                assert first == second
            original.report()
            run.register()
            run.simultaneous()
            run.report()
            print("SURVEY resources after", guard(updated), flush=True)
    finally:
        updated.dispose()
        subprocess.run(["dropdb", *socket, duplicate.database], check=True)
