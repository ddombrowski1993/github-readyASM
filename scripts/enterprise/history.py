"""Read-only closing reconciliation for the isolated national two-year replay."""
import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import psycopg2

from . import lab


SERVICES = {"PMT": "pmt", "Brand Enhancement": "bet", "Calibration": "calibration"}
VISITS = """
  select i.id, i.schedule_id, i.schedule_date, i.work_type, i.status, i.employee_id,
         i.team_id, i.schedule_source, i.store_id, p.schedule_mode, p.cycle_start,
         p.cycle_end, p.status, h.status, i.pmt_schedule_run_id
    from {schema}.schedule_items i
    left join {schema}.schedules h on h.id=i.schedule_id
    left join {schema}.pmt_schedule_runs p on p.id=i.pmt_schedule_run_id
"""


def read_checkpoints(folder):
    cfg = json.loads((folder / "configuration.json").read_text())
    if cfg["start"] != "2027-01-01" or cfg["months"] != 25 or cfg["areas"] != 30:
        raise ValueError("Use the complete 30-area January 2027 to January 2029 replay")
    results = {}
    actions = {}
    inactive = {}
    for i in range(25):
        month = date(2027 + i // 12, 1 + i % 12, 1)
        result = json.loads((folder / f"{month}-result.json").read_text())
        assert result["day"] == str(month)
        results[month] = result
        move = result["events"].get("move")
        if move:
            for n in move["numbers"]:
                key = (move["from"], move["to"], n)
                assert key not in actions
                actions[key] = move["state"]
                if move["state"] == "accepted":
                    inactive[n] = (month, "handoff")
        closed = result["events"].get("closure")
        if closed:
            n = closed["number"]
            if closed["active"]:
                inactive.pop(n)
            else:
                inactive[n] = (month, "closure")
    return results, actions, inactive


def reconcile(cur, folder):
    results, actions, inactive = read_checkpoints(folder)
    actual_transfers = {}
    cur.execute("""
        select a.username, b.username, t.details, t.state
        from public.fp_store_transfers t
        join public.app_users a on a.id=t.sender join public.app_users b on b.id=t.recipient
    """)
    for a, b, detail, state in cur:
        for item in detail["items"]:
            key = (a, b, item["store_number"])
            assert key not in actual_transfers
            actual_transfers[key] = state
    assert actual_transfers == actions

    inventory = defaultdict(dict)
    done, planned, per_area, releases = Counter(), Counter(), Counter(), Counter()
    inactive_latest, linked_absences = {}, set()
    live_days, cycles, open_groups = Counter(), Counter(), Counter()
    dated, undated, overlaps, overlap_events, absence_types = Counter(), Counter(), Counter(), set(), Counter()
    snapshots, history, inactive_staff = Counter(), defaultdict(list), Counter()
    placeholder_matches, short_crew, held = Counter(), Counter(), Counter()
    # The national scenario assigns T0419 to the first BET crew in ASM 04.
    # Use the original staffing events, never the final employee roster, to
    # identify the two vacancy windows for this specific simulation.
    understaffed = False
    vacancy_months = set()
    for month, result in results.items():
        staffing = result["events"].get("staffing", {})
        if staffing.get("inactive") == "T0419":
            understaffed = True
        if staffing.get("returned") == "T0419" or staffing.get("hired") == "NEW-B":
            understaffed = False
        if understaffed:
            vacancy_months.add(month)
    team_overlaps = Counter()
    backlog, carry, warnings, exceptions = [], [], [], []
    for i in range(1, 31):
        asm = f"asm{i:02}"
        schema = "fp_" + asm
        cur.execute(f"""
            select id, store_number, active, assigned_pmt_employee_id, assigned_brand_team_id,
                   assigned_calibration_employee_id from {schema}.stores
        """)
        stores = {}
        for sid, n, active, *owners in cur:
            assert asm not in inventory[n]
            inventory[n][asm] = (active, owners)
            stores[sid] = (n, active)
        cur.execute(f"select id, active from {schema}.employees")
        people = dict(cur.fetchall())
        # Recover the pairs from the seeded personnel numbers. Only the
        # explicitly recorded ASM04 replacement changes the occupied slots.
        cur.execute(f"select id, employee_number from {schema}.employees where role='Brand Enhancement'")
        staff = {number: uid for uid, number in cur}
        cur.execute(f"select id, team_name from {schema}.teams where team_name like 'District % Crew %'")
        crews = {}
        for key, label in cur:
            pair = int(label.split()[-1]) - 1
            crews[key] = [staff[f"T{i:02}{slot+pair*2}"] for slot in (19,20)]
        assert len(crews)==4
        # Never project current BET team membership backward onto older visits.
        cur.execute(f"""
            select a.id, a.employee_id, a.event_type, a.event_date, coalesce(a.end_date,a.event_date), e.role
            from {schema}.calloff_pto a join {schema}.employees e on e.id=a.employee_id
            where a.status='Approved'
        """)
        off = defaultdict(list)
        for eid, person, kind, start, end, role in cur:
            absence_types[kind, role] += 1
            for delta in range((end-start).days + 1):
                off[person, start+timedelta(days=delta)].append((asm, eid, kind))
        cur.execute(f"""
            select s.store_number,b.status,b.cycle_start,b.cycle_end from {schema}.pmt_schedule_backlog b
            join {schema}.stores s on s.id=b.store_id
        """)
        backlog.extend(cur.fetchall())
        cur.execute(f"""
            select store_number,status,source_start,source_end,routing_priority
            from {schema}.pmt_carryover_stores
        """)
        carry.extend(cur.fetchall())
        short_team = None
        if asm == "asm04" and vacancy_months:
            cur.execute(f"select id from {schema}.teams where team_name='District 04 Crew 1'")
            (short_team,), = cur.fetchall()
        cur.execute(VISITS.format(schema=schema))
        for row in cur:
            item, _, day, group, status, person, team, source, sid, mode, start, end, run_state, parent, run = row
            if parent == run_state == "Snapshot":
                snapshots[status] += 1
                continue
            if parent != "Published" or (run is not None and run_state != "Published"):
                exceptions.append((asm, item, parent, run_state))
                continue
            number, active = stores[sid]
            assert group in SERVICES and status in ("Scheduled", "Completed")
            month = day.replace(day=1)
            assert month in results
            planned[month, group] += 1
            history[number].append((day, asm, group, status))
            live_days[number, group, day] += 1
            # PMT releases are half-year or the controlled March release.
            # Calibration repeats annually. BET uses one two-year wave.
            period = (start, end) if group == "PMT" else day.year if group == "Calibration" else "wave"
            cycles[number, group, period] += 1
            if group == "PMT":
                assert start <= day <= end
            if status == "Completed":
                done[month, group] += 1
                per_area[asm, month, group] += 1
            else:
                open_groups[number, group] += 1
            month_only = mode == "Monthly store list only" or (source or "").endswith(" · Month only")
            if not active and status == "Scheduled":
                effective, reason = inactive[number]
                warnings.append((number, asm, group, str(day)[:7] if month_only else str(day), reason,
                                 "earlier" if day < effective else "after"))
            if person is not None and not people[person]:
                inactive_staff[asm, person, group, status] += 1
                identity = f"{asm}-{person}"
                inactive_latest[identity] = max(day, inactive_latest.get(identity, date.min))
            if group == "Brand Enhancement" and short_team and team == short_team and month in vacancy_months:
                short_crew[str(month)[:7], status] += 1
            if group == "Brand Enhancement":
                pair = list(crews[team])
                if team == short_team and day >= date(2028, 6, 1):
                    pair[0] = staff["NEW-B"]
                if any(off.get((uid, day)) for uid in pair):
                    team_overlaps[status] += 1
            if month_only:
                if off.get((person, day)):
                    placeholder_matches[status] += 1
                undated[group] += 1
                continue
            dated[group] += 1
            for event in off[person, day]:
                overlaps[group, event[2], status] += 1
                overlap_events.add(event)
                linked_absences.add((asm, item))
        for month in results:
            log = json.loads((folder / f"{month}-{asm}.json").read_text())
            for group, key in SERVICES.items():
                assert log.get(key+"_completed", 0) == per_area[asm, month, group], (asm, month, group)
                releases[group] += log.get(key+"_scheduled", 0)
                held[group] += log.get(key+"_held", 0)
    assert not exceptions, exceptions[:5]
    assert sum(overlaps.values()) == len(linked_absences), "More than one absence touches a visit"
    assert sum(absence_types.values()) == results[date(2029,1,1)]["attendance"]
    monthly = []
    for month, result in results.items():
        pairs = []
        for group in SERVICES:
            p, d = planned[month, group], done[month, group]
            assert (p, d) == (result["planned"].get(group, 0), result["done"].get(group, 0)), (month, group, p, d)
            pairs.append([p, d])
        monthly.append([str(month)[:7], *pairs])
    totals = {}
    for group in SERVICES:
        p = sum(planned[month, group] for month in results)
        d = sum(done[month, group] for month in results)
        assert p == releases[group]
        open_counts = [v for (_, service), v in open_groups.items() if service == group]
        assert sum(open_counts) == p - d
        totals[group] = dict(planned=p, completed=d, open=p-d, distinct_open=len(open_counts),
                             multiple_open=sum(v > 1 for v in open_counts), dated=dated[group], month_only=undated[group])

    active_owners = {n: [asm for asm, (active, _) in areas.items() if active] for n, areas in inventory.items()}
    assert all(len(v) <= 1 for v in active_owners.values())
    assert sum(map(len, active_owners.values())) == results[date(2029,1,1)]["stores"]
    assert {n for n, copies in inventory.items() if any(not s[0] for s in copies.values())} == set(inactive)
    moves = []
    for (old, new, n), state in sorted(actions.items()):
        if state != "accepted":
            assert active_owners[n] == [old]
            continue
        assert active_owners[n] == [new]
        assert inventory[n][new][1] == [None, None, None]
        assert all(asm == old for _, asm, _, _ in history[n])
        effective, _ = inactive[n]
        assert not any(day >= effective and status == "Completed" for day, _, _, status in history[n])
        moves.append([n, old, new, effective, Counter(v[-1] for v in history[n])])
    def sorted_rows(counter):
        return [list(k)+[v] for k, v in sorted(counter.items())]

    def pmt_history(n):
        return [[day, status] for day, _, group, status in sorted(history[n]) if group == "PMT"]

    return dict(months=monthly, totals=totals, snapshots=dict(snapshots), inactive_latest=inactive_latest,
                same_day_duplicate_groups=sum(v > 1 for v in live_days.values()),
                duplicate_release_groups=sum(v > 1 for v in cycles.values()),
                backlog=backlog, carryover=sorted(carry),
                pmt_followup={n:pmt_history(n) for n in sorted({r[0] for r in backlog+carry})},
                warnings=sorted(warnings), inactive_staff=sorted_rows(inactive_staff),
                inactive_stores=sorted(inactive), transfers=moves, actions=Counter(actions.values()),
                absence_types=sorted_rows(absence_types), overlap_events=len(overlap_events),
                overlaps=sorted_rows(overlaps), month_only_placeholders=placeholder_matches,
                short_crew=sorted_rows(short_crew), held=held, team_absence_visits=team_overlaps,
                conflicts_completed=team_overlaps["Completed"] + sum(v for (*_, status), v in overlaps.items() if status == "Completed") +
                                    sum(v for (_, status), v in short_crew.items() if status == "Completed"))


def run(root, name, folder, check_absences=False):
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    lab.isolate()
    lab.configure(root, name)
    path = (root / folder).resolve()
    if path.parent != root:
        raise ValueError("The ledger must be a direct subdirectory of the disposable cluster")
    with closing(psycopg2.connect(host=str(root), port=5432, dbname=name,
                                  options="-c default_transaction_read_only=on -c statement_timeout=15000")) as db:
        db.set_session(isolation_level="REPEATABLE READ", readonly=True)
        with db.cursor() as cur:
            cur.execute("""select current_setting('transaction_read_only'),current_database(),inet_server_addr(),
                        current_setting('listen_addresses'),metadata_value from public.app_metadata
                        where metadata_key='database_instance_id'""")
            assert cur.fetchone() == ("on", name, None, "", "national-test")
            output = reconcile(cur, path)
        db.rollback()
    print(json.dumps(dict(database=name, folder=path.name, **output), default=str, indent=2))
    if check_absences and output["conflicts_completed"]:
        raise AssertionError("Recorded completion overlaps a dated absence or the first ASM 04 BET crew vacancy")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--database", default="national", help="Database within the disposable national lab")
    parser.add_argument("--folder", default="ledger", help="Matching monthly checkpoint directory within the lab")
    parser.add_argument("--check-absences", action="store_true", help="Fail on completed dated absence or crew conflicts")
    args = parser.parse_args()
    run(args.root.resolve(), args.database, args.folder, args.check_absences)
