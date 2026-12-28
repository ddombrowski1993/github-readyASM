"""Replay management changes on a constant, fictional 30-area inventory."""
from contextlib import ExitStack
from datetime import date
import json
import logging
import subprocess
from time import sleep

from . import directory, events, lab, lifecycle, load


def reserve(engine):
    for _ in range(60):
        if load.guard(engine)[0] >= 2400:
            return
        sleep(5)
    raise RuntimeError("Pause until more memory is available")


def expected_tree():
    # Explicit assignment ledger independent of the app's descendant calculation.
    parents = {"vp01": None, "dir01": "vp01", "dir02": "vp01", "dir03": "vp01",
               "rsm01": "dir01", "rsm02": "dir02", "rsm03": "dir01", "rsm04": "dir03"}
    for area in range(1, 31):
        region = 1 if area <= 8 else 2 if area <= 16 else 3 if area <= 23 else 4
        parents[f"asm{area:02}"] = f"rsm{region:02}"
    return parents


CHANGES = {
    date(2027, 1, 1): {},
    date(2027, 4, 1): {"asm08": "rsm02"},
    date(2027, 6, 1): {"asm08": "rsm01"},
    date(2027, 10, 1): {"rsm03": "dir02"},
    date(2028, 1, 1): {"rsm05": "dir01", "asm07": "rsm05", "asm08": "rsm05", "asm09": "rsm05"},
    date(2028, 2, 1): {"asm06": "dir01", "asm05": "asm06"},
    date(2028, 5, 1): {"rsm04": "vp01", "rsm05": "rsm04"},
    date(2028, 9, 1): {"rsm05": "dir03"},
}


def check(clients, ids, parents):
    # Disabled managers may retain inventory. Their own sessions are checked separately.
    scopes = {who: {ids[who]} for who in parents}
    for child, parent in parents.items():
        while parent:
            scopes[parent].add(ids[child])
            parent = parents[parent]
    count = 0
    for name, client in clients.items():
        if name == "steward":
            continue
        session = lab.checked(client.get("/api/session"))
        received = {int(row["id"]) for row in session["workspaces"]}
        assert received == scopes[name] and len(received) == len(session["workspaces"])
        count += 1
    data = lab.checked(clients["vp01"].get("/api/managed-dashboard"))
    assert not data["unavailable"]
    assert data["distinct"]["stores"] == 15000 and data["distinct"]["employees"] == 780
    return count


def run(root):
    cfg = lifecycle.CONFIG
    lab.bootstrap(root)
    with lab.api(root) as app, ExitStack() as stack:
        engine = app.state.engine

        def sign_in(name):
            client = lab.login(app, name)
            stack.callback(client.close)
            return client

        admin = sign_in("steward")
        parents = expected_tree()
        for name, parent in parents.items():
            reserve(engine)
            lab.onboard(admin, name, parent)
        print("38 reporting accounts ready", flush=True)
        for i in range(30):
            reserve(engine)
            directory.seed_area(app, i, files=(i == 0), **cfg["directory"])
            if (i + 1) % 5 == 0:
                print(i + 1, "areas verified", flush=True)
        ids = lab.users(engine)
        clients = {"steward": admin}
        for name in parents:
            clients[name] = sign_in(name)
        previous = clients["dir03"]
        for day, changes in CHANGES.items():
            reserve(engine)
            events.leadership(clients, ids, day, cfg)
            parents.update(changes)
            if day == date(2028, 1, 1):
                clients["rsm05"] = sign_in("rsm05")
            if day >= date(2028, 5, 1):
                assert previous.get("/api/session").status_code == 401
            if day == date(2028, 9, 1):
                clients["dir03"] = sign_in("dir03")
            # Only managers change. Always compare against the original inventory.
            ledger = events.audit(engine, cfg, date(2027, 1, 1), [])
            assert ledger["coverage"] == [15000] * 3 and ledger["people"] == 780
            n = check(clients, ids, parents)
            print(json.dumps(dict(day=str(day), sessions=n, stores=ledger["stores"],
                                  coverage=sum(ledger["coverage"]))), flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    lab.isolate()
    logging.disable(logging.CRITICAL)
    cluster = lab.start()
    try:
        run(cluster)
    except Exception as error:
        import traceback
        print("Stopped", type(error).__name__, [f.lineno for f in traceback.extract_tb(error.__traceback__)
                                               if f.filename.endswith("security_tree.py")])
        raise SystemExit(1) from None
    finally:
        subprocess.run(["pg_ctl", "-D", cluster / "data", "-w", "-m", "fast", "stop"], check=True)
