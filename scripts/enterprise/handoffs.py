"""Small concurrency and ownership rehearsal. Only a fresh nationalmoves clone can be modified."""
import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import perf_counter

from sqlalchemy import text

from . import lab


SENDER, PEERS = "asm30", ("asm02", "asm16")
TARGET, CLOSURE = "27733", "32761"
NAMES = [f"asm{i:02}" for i in range(1, 31)]


def inventory(engine):
    """Compare the entire active owner map, including unaffected areas."""
    owners = {}
    with engine.connect() as db:
        for name in NAMES:
            for n, in db.exec_driver_sql(f"select store_number from fp_{name}.stores where active"):
                assert n not in owners, ("Two owners", n, name, owners.get(n))
                owners[n] = name
    return owners


def history(engine):
    """Record complete ordered row values within each of the three participating schemas."""
    result = {}
    with engine.connect() as db:
        for name in (SENDER, *PEERS):
            for table, order in (("schedule_items", "id"), ("pm_work_order_snapshots", "id"),
                                 ("equipment_reporting_work_orders", "snapshot_id,wo,store"),
                                 ("gps_events", "id"), ("pmt_schedule_backlog", "id")):
                result[name, table] = db.exec_driver_sql(
                    f"select * from fp_{name}.{table} order by {order}"
                ).all()
    return result


def together(commands):
    """Release two independent authenticated sessions after both previews."""
    start = Barrier(2, timeout=20)
    def call(request):
        start.wait()
        return request()
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(call, commands))


def run(root):
    if not __debug__:
        raise RuntimeError("Run with assertions enabled.")
    lab.isolate()
    lab.configure(root, "nationalmoves")
    with lab.api(root, "nationalmoves") as app:
        engine = app.state.engine
        ids = lab.users(engine)
        with engine.connect() as db:
            assert db.exec_driver_sql("""
                select current_database(), inet_server_addr(), current_setting('listen_addresses'), metadata_value
                from public.app_metadata where metadata_key='database_instance_id'
            """).one() == ("nationalmoves", None, "", "national-test")
            prior = db.exec_driver_sql("select count(*) from public.fp_store_transfers").scalar()
            assert not db.exec_driver_sql("""
                select count(*) from public.fp_store_transfers where state='accepted'
                  and details->'numbers' @> '["27733"]'::jsonb
            """).scalar()
            assert not db.exec_driver_sql("""
                select count(*) from public.fp_store_transfers where state='pending'
            """).scalar()
            keys = dict(db.exec_driver_sql(
                "select store_number,id from fp_asm30.stores where active"
            ).all())
        expected = inventory(engine)
        assert len(expected) == 15899 and expected[TARGET] == expected[CLOSURE] == SENDER
        original = history(engine)
        source_jobs = [r for r in original[SENDER,"schedule_items"] if r.store_id == keys[TARGET]]
        source_wo = [r for r in original[SENDER,"pm_work_order_snapshots"] if r.store_number == TARGET]
        equipment = [r for r in original[SENDER,"equipment_reporting_work_orders"] if r.store == TARGET]
        states = Counter(r.status for r in source_jobs)
        assert states["Scheduled"] and states["Completed"] and source_wo and equipment
        clients = {name:lab.login(app,name) for name in (SENDER, *PEERS)}
        second = lab.login(app, SENDER)
        output = dict(target=TARGET, source_stops=states, equipment=len(equipment), orders=len(source_wo),
                      owners=[SENDER], checked_inventories=1)
        def check_owner(owner):
            expected[TARGET] = owner
            assert inventory(engine) == expected
            output["checked_inventories"] += 1
            output["owners"].append(owner)

        def prefix(name):
            return f"/api/workspaces/{ids[name]}/stores/"

        def send(who, payload, client=None):
            return (client or clients[who]).post(prefix(who)+"territory", json=payload)

        def preview(who, operation, **data):
            payload = dict(action="handoff", operation=operation, **data)
            review = lab.checked(send(who, payload))
            if operation == "request":
                assert all(set(r) == {"store", "address"} for r in review["rows"])
            if operation == "approve":
                assert review["rows"][0]["scheduled"] == len(source_jobs)
            return dict(payload, review=review["review"], confirm=True)

        def apply(who, operation, **data):
            return lab.checked(send(who, preview(who,operation,**data)))

        def blocked(who, status, operation, **data):
            res = send(who, dict(action="handoff",operation=operation,**data))
            assert res.status_code == status, (operation, res.status_code, res.text[:120])
            return res.json()["error"]

        def row(who, number):
            with engine.connect() as db:
                return db.execute(text(f"""
                    select * from fp_{who}.stores where store_number=:n and active
                """), dict(n=number)).one()

        def unassigned(who):
            s = row(who, TARGET)
            assert not any(value for key, value in s._mapping.items() if key.startswith("assigned_"))
            related = lab.checked(clients[who].get(prefix(who)+str(s.id)+"/related/schedule"))
            assert not related["rows"]
            return s.id

        # Exercise stale version handling without overlapping an unrelated transfer.
        path = prefix(SENDER) + str(keys[CLOSURE])
        source = clients[SENDER]
        before = lab.checked(source.get(path))
        disable = dict(version=before["updated_at"], active=False)
        assert clients[PEERS[0]].patch(path, json=disable).status_code == 403
        assert lab.checked(source.patch(path, json=disable))["removed_stops"] == 0
        del expected[CLOSURE]
        check_owner(SENDER)
        closed = lab.checked(source.get(path))
        assert not closed["active"]
        assert source.patch(path, json=dict(disable, active=True)).status_code == 409
        assert lab.checked(source.patch(path, json=dict(version=closed["updated_at"], active=True)))["removed_stops"] == 0
        expected[CLOSURE] = SENDER
        check_owner(SENDER)
        after = lab.checked(source.get(path))
        assert after["id"] == before["id"] and after["assignments"] == before["assignments"]
        output["closed_and_reopened"] = CLOSURE

        requests = {p:preview(p,"request",owner=ids[SENDER],numbers=[TARGET]) for p in PEERS}
        started = perf_counter()
        responses = together([lambda p=p: send(p,requests[p]) for p in PEERS])
        output["request_ms"] = round(1000*(perf_counter()-started))
        statuses = [r.status_code for r in responses]
        assert sorted(statuses) == [200,409], statuses
        winner, other = PEERS[statuses.index(200)], PEERS[statuses.index(409)]
        batch = lab.checked(responses[statuses.index(200)])["batch"]
        output["requests"] = sorted(statuses)
        # A loser can reach the nonblocking group lock during the save or
        # arrive after the winning request is already pending. Retry after
        # both responses to prove the pending request itself is protected.
        output["request_conflict"] = responses[statuses.index(409)].json()["error"]
        retry = send(other, requests[other])
        assert retry.status_code == 409 and "pending" in retry.text
        check_owner(SENDER)
        blocked(winner,403,"approve",batch=batch)
        blocked(other,403,"approve",batch=batch)
        target_path = prefix(SENDER)+str(keys[TARGET])
        version = lab.checked(source.get(target_path))["updated_at"]
        assert source.patch(target_path,json=dict(version=version,active=False)).status_code == 409
        check_owner(SENDER)

        decision = preview(SENDER,"approve",batch=batch)
        started = perf_counter()
        approved = together([lambda: send(SENDER,decision), lambda: send(SENDER,decision,second)])
        output["approval_ms"] = round(1000*(perf_counter()-started))
        output["approvals"] = sorted(r.status_code for r in approved)
        assert output["approvals"] in ([200,403], [200,409]), output["approvals"]
        output["approval_conflict"] = next(r.json()["error"] for r in approved if r.status_code != 200)
        assert send(SENDER, decision, second).status_code == 403
        check_owner(winner)
        receiving = unassigned(winner)
        assert clients[winner].get(target_path+"/related/schedule").status_code == 403
        assert len(lab.checked(source.get(target_path+"/related/schedule"))["rows"]) == len(source_jobs)
        check_owner(winner)

        # A second accepted handoff supersedes the older recipient's right
        # to reverse. Only the present, unchanged recipient can undo its leg.
        onward = apply(winner,"transfer",ids=[receiving],recipient=ids[other],retain=False)["batch"]
        apply(other,"accept",batch=onward)
        check_owner(other)
        third = unassigned(other)
        blocked(winner,409,"reverse",batch=batch)
        refusal = blocked(other,409,"transfer",ids=[third],recipient=ids[SENDER],retain=False)
        assert "existing assignments" in refusal
        check_owner(other)
        apply(other,"reverse",batch=onward)
        check_owner(winner)
        assert unassigned(winner) == receiving
        output["earlier_reversal"] = blocked(winner,409,"reverse",batch=batch)
        check_owner(winner)

        with engine.connect() as db:
            assert db.exec_driver_sql("select count(*) from public.fp_store_transfers").scalar() == prior + 2
            for key, trail in ((batch,["pending","accepted"]), (onward,["pending","accepted","reversed"])):
                state, entries = db.execute(text("""
                    select state,events from public.fp_store_transfers where id=:batch
                """), dict(batch=key)).one()
                assert [e["action"] for e in entries] == trail and state == trail[-1]
        assert history(engine) == original
        output["preserved"] = dict(Counter({table:sum(len(v) for (_, t),v in original.items() if t==table)
                                             for _,table in original}))
        print(json.dumps(output, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root.resolve())
