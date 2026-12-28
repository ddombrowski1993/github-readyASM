"""Rehearse one store lockout in an isolated clone of the mature first replay."""
import argparse
import re
from datetime import date
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

from . import lab


class OperationalDate(date):
    day = 1

    @classmethod
    def today(cls):
        return cls(2028, 12, cls.day)


def rehearse(app):
    engine = app.state.engine
    with engine.connect() as db:
        if db.scalar(text("show listen_addresses")) or db.scalar(text(
            "select metadata_value from public.app_metadata where metadata_key='database_instance_id'"
        )) != "national-test":
            raise RuntimeError("Expected the socket-only national fixture")
        if db.scalar(text("select count(*) from fp_asm01.followups")):
            raise RuntimeError("Use a fresh clone with no ASM01 follow-ups")
        run = db.execute(text("""
            select id from fp_asm01.pmt_schedule_runs
            where cycle_start='2028-07-01' and status='Published'
        """)).scalar_one()

    uid = lab.users(engine)["asm01"]
    base = f"/api/workspaces/{uid}"
    route = f"{base}/pmt-manage/{run}"
    queue = f"{base}/operations/followups"
    asm = lab.login(app, "asm01")
    admin = lab.login(app, "steward")
    choices = lab.checked(admin.get("/api/modules"))["choices"]
    if not choices["Follow-Ups"]:
        assert asm.get(queue + "/form").status_code == 403
        lab.checked(admin.post("/api/modules", json=dict(previous=choices, module="Follow-Ups", enabled=True)))
    rsm = lab.login(app, "rsm01")
    outside = lab.login(app, "asm02")
    assert outside.get(route).status_code == 403
    assert outside.get(queue).status_code == 403
    initial = lab.checked(asm.get(route))
    stop = next(r for r in initial["rows"] if r["editable"] and r["status"] == "Scheduled"
                and r["schedule_date"] == "2028-12-01" and not r["month_only"])
    number = stop["store_number"]
    item = stop["schedule_item_id"]
    note = "December 1 access denied. Equipment room locked. Arrange a return."
    title = f"Confirm equipment room access for {number}"

    def rows():
        with engine.connect() as db:
            return dict((r.id, tuple(r[1:])) for r in db.execute(text("""
                select id, store_id, employee_id, schedule_date, sequence_number, status, completion_notes
                from fp_asm01.schedule_items where pmt_schedule_run_id=:run
            """), {"run": run}))

    def snapshot_count():
        with engine.connect() as db:
            return db.scalar(text("select count(*) from fp_asm01.pmt_schedule_runs where status='Snapshot'"))

    original = rows()
    snapshots = snapshot_count()

    def edit(expected, **fields):
        before = rows()
        current = lab.checked(asm.get(route))
        args = dict(version=current["version"], edits=[dict(id=item, **fields)])
        preview = lab.checked(asm.post(route + "/review", json=args))
        assert len(preview["rows"]) == 1 and preview["rows"][0]["store"] == number
        assert rows() == before
        body = dict(args, confirm=True, signature=preview["signature"])
        result = lab.checked(asm.post(route + "/save", json=body))
        assert result == dict(snapshots=1, updated=1, removed=0)
        assert asm.post(route + "/save", json=body).status_code == 409
        after = rows()
        assert after.keys() == original.keys()
        assert [i for i in after if after[i] != original[i]] == [item]
        assert after[item][:2] == original[item][:2]
        assert after[item][4] == expected and note in after[item][5]
        return after[item]

    def manager(status):
        data = lab.checked(rsm.get("/api/managed-followups", params={"q": title, "store": number}))
        assert data["total"] == 1 and data["rows"][0]["status"] == status
        assert not data["totals"]["unavailable"]

    reason = " | ".join(filter(None, [stop["notes"], note]))
    edit("Needs Rescheduled", status="Needs Rescheduled", date=stop["schedule_date"],
         sequence=stop["sequence_number"], notes=reason)
    form = lab.checked(asm.get(queue + "/form"))
    task = dict(form["values"], issue_title=title, issue_description=note, category="Maintenance",
                followup_type="Store / National Account", priority="High", status="Open",
                next_followup_date="2028-12-04", due_date="2028-12-04",
                store_id=stop["store_id"], assigned_employee_id=stop["employee_id"])
    key = lab.checked(asm.post(queue + "/form", json=task))["id"]
    path = f"{queue}/{key}/form"
    manager("Open")
    OperationalDate.day = 4
    record = lab.checked(asm.get(path))["values"]
    assert record["issue_description"] == note and record["date_opened"] == "2028-12-01"
    cleared = "Access arranged for December 5."
    lab.checked(asm.post(path, json=dict(record, status="Completed", issue_description=note + " " + cleared)))
    assert asm.post(path, json=record).status_code == 409
    manager("Completed")
    assert rows()[item][4] == "Needs Rescheduled"
    moved = edit("Rescheduled", status="Rescheduled", date="2028-12-05",
                 sequence=stop["sequence_number"], notes=reason + " " + cleared)
    assert moved[2] == date(2028, 12, 5)
    OperationalDate.day = 5
    final = edit("Completed", completed_on="2028-12-05", note="Access restored. Simulated PM service recorded.")
    assert "Completed on 2028-12-05" in final[5] and cleared in final[5]
    assert snapshot_count() == snapshots + 3
    restored = lab.checked(lab.login(app, "asm01").get(route))
    assert sum(r["schedule_item_id"] == item and r["status"] == "Completed" for r in restored["rows"]) == 1
    if not choices["Follow-Ups"]:
        current = lab.checked(admin.get("/api/modules"))["choices"]
        config = lab.checked(admin.post("/api/modules", json=dict(previous=current, module="Follow-Ups", enabled=False)))
        assert config["choices"] == choices
    print(dict(store=number, changed=1, unchanged=len(original)-1, snapshots=3, followups=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--database", default="nationalaccess")
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch("nationalaccess[0-9]*", args.database):
        raise RuntimeError("Requires assertions and an isolated nationalaccess clone")
    lab.isolate()
    from src import react_api, react_followups
    with lab.api(args.root, args.database) as api, patch.object(react_followups, "date", OperationalDate):
        rehearse(api)
