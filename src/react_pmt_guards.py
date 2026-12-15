"""Cycle-wide checks shared by React PMT writers. A draft never proves service."""
from calendar import monthrange
from collections import Counter, defaultdict
from functools import lru_cache, partial
from datetime import date
from hashlib import sha256
import json

from sqlalchemy import text

from src.pmt_evidence import cycle_for, group_sources, release_evidence, sources, summarize
from src.pmt_equipment_review import action_labels, events
from src.equipment_reporting import store_number
from src.pmt_schedule_reader import release_bounds as bounds
from src.pmt_schedule_writes import pmt_new_cycle_conflicts
from src.react_territories import TerritoryConflict


def lock(session):
    from src.pmt_carryover import lock_import_writes
    lock_import_writes(session)
    session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('equipment_reporting_import'))"))
    session.execute(text("lock table schedule_items, pmt_schedule_runs, stores, employees, calloff_pto, schedules in share row exclusive mode"))


def other_service_days(session, start, end):
    """Check explicit employee dates only. Team membership alone cannot prove overlap."""
    return set(session.execute(text("""
        select distinct i.employee_id,i.schedule_date
        from schedule_items i join schedules s on s.id=i.schedule_id
        where i.employee_id is not null and i.schedule_date between :start and :end
          and lower(trim(i.work_type)) in ('bet','brand enhancement','calibration')
          and lower(trim(coalesce(s.status,''))) not in
            ('snapshot','historical','deleted','void','voided','archived','superseded','cancelled','canceled')
          and lower(trim(coalesce(i.status,''))) not in
            ('deleted','void','voided','archived','skipped','superseded','cancelled','canceled','transferred')
    """),dict(start=start,end=end)).all())


def availability_check(session, start, end, *, effective=None, hold_pending_dates=False):
    """Check dated work and month-only work without inventing a visit day."""
    from src.territory_assignments import employee_role_matches

    people = {r.id: r for r in session.execute(text("select id,active,role,hire_date from employees"))}
    occupied = other_service_days(session, start, end)
    leave = defaultdict(list)
    for person, first, last, status in session.execute(text("""
        select employee_id,event_date,coalesce(end_date,event_date),lower(trim(coalesce(status,''))) from calloff_pto
        where lower(trim(coalesce(status,''))) not in ('denied','cancelled','canceled')
          and event_date <= :end and coalesce(end_date,event_date) >= :start
        order by event_date
    """), dict(start=start,end=end)):
        leave[person].append((first,last,status))

    def check(person, day, monthly):
        employee = people.get(person)
        if not employee or not employee.active or not employee_role_matches(employee.role,"PMT"):
            return "Choose an active PMT technician"
        first = day.replace(day=1) if monthly else day
        last = day.replace(day=monthrange(day.year,day.month)[1]) if monthly else day
        if monthly and effective:
            first = max(first, effective)
        first = max(first, employee.hire_date or first)
        if first > last:
            return "Visit precedes technician start date"
        if not monthly and (person,day) in occupied:
            return "Another service is scheduled on this date"
        for left,right,status in leave[person]:
            if status != "approved" and (monthly or not hold_pending_dates):
                continue
            if left > first:
                break
            if right >= last:
                return "Technician unavailable for this period"
            if right >= first:
                first = date.fromordinal(right.toordinal()+1)
        return ""

    return check


def protected_visit(source, deferred):
    return bool(deferred or any(tag in (source or "").lower()
                                for tag in ("locked", "targeted return", "combined", "split")))


class DailyStops:
    """A dated addition must fit every retained daily limit for that technician and day."""
    def __init__(self):
        self.counts = Counter()
        self.modes = defaultdict(set)

    def add(self, person, day, mode):
        self.counts[person, day] += 1
        self.modes[person, day].add(mode)

    def conflict(self, person, day, mode, additional=0):
        from src.pmt_planning import daily_settings
        modes = self.modes.get((person, day), set()) | {mode}
        limits = [settings[0] for value in modes if (settings := daily_settings(value))]
        if limits and self.counts[person, day] + additional > min(limits):
            return f"Daily limit of {min(limits)} exceeded on {day}."
        return ""


def placement_issues(session, placements, replaced, *, effective=None):
    """Validate the complete proposed set, excluding old visits from retained daily loads."""
    from src import pmt_planning as planning, pmt_schedule_reader as reader
    from src.models import PMTScheduleRun, Schedule
    from sqlalchemy import func

    if not placements:
        return
    start = min(day for _,_,day,_,_ in placements).replace(day=1)
    last = max(day for _,_,day,_,_ in placements)
    end = last.replace(day=monthrange(last.year,last.month)[1])
    available = availability_check(session,start,end,effective=effective)
    daily = DailyStops()
    for _, person, day, mode, monthly in placements:
        if not monthly:
            daily.add(person, day, mode)
    if daily.counts:
        people = {person for person, _ in daily.counts}
        query = pmt_new_cycle_conflicts(sorted(people),start,end).add_columns(PMTScheduleRun.schedule_mode)
        retired = reader.PMT_NON_EDITABLE_RUN_STATUSES | {"draft"}
        query = query.where(func.lower(func.trim(func.coalesce(Schedule.status, ""))).not_in(retired),
                            func.lower(func.trim(func.coalesce(PMTScheduleRun.status, ""))) != "draft")
        excluded = set(replaced)
        for row in session.execute(query).mappings():
            key = row["employee_id"], row["schedule_date"]
            if key in daily.counts and row["item_id"] not in excluded and not reader.month_only_visit(
                    row["schedule_mode"], row["schedule_source"]):
                daily.add(*key, row["schedule_mode"])
    calendar = lru_cache(maxsize=None)(partial(planning.limited_workdays,query=partial(reader.read_query,session=session)))
    for key,person,day,mode,monthly in placements:
        issue = available(person,day,monthly)
        if issue:
            yield key, issue
        elif not monthly:
            settings = calendar(mode,day.replace(day=1),person)
            if settings and day not in settings[1]:
                yield key, f"{day} is excluded by the published calendar."
            elif issue := daily.conflict(person, day, mode):
                yield key, issue


def route_holds(session, mode, employee, proposed, replaced):
    """Check only the affected stops, counting retained work against daily limits."""
    from sqlalchemy import select
    from src.models import ScheduleItem

    issues = []
    if replaced:
        protected = session.execute(select(ScheduleItem.id, ScheduleItem.schedule_source,
            ScheduleItem.deferred_work_order_id).where(ScheduleItem.id.in_(replaced)))
        for visit in protected:
            if protected_visit(visit.schedule_source, visit.deferred_work_order_id):
                issues.append(f"Visit #{visit.id} is locked or linked to specific work. Review it separately.")
    placements = [(store,employee,day,mode,monthly) for store,day,monthly in proposed]
    issues.extend(f"Store {store} · {issue}" for store,issue in placement_issues(session,placements,replaced))
    return issues


class DraftCoverage:
    def __init__(self):
        self.stores = set()
        self.unverified = set()

    def __contains__(self, pair):
        return pair in self.stores or pair[1] in self.unverified


WORKSPACE_DRAFTS = """
    from public.app_metadata
    where metadata_key like 'hybrid.pmt.route.%'
      and split_part(metadata_key,'.',5) in
          (select id::text from public.app_users where 'fp_'||account_slug=current_schema())
"""


def draft_coverage(session):
    rows = session.execute(text("select metadata_key,metadata_value " + WORKSPACE_DRAFTS))
    covered = DraftCoverage()
    for key, value in rows:
        if key == session.info.get("publishing_draft"):
            continue
        record = json.loads(value)
        if "coverage" in record:
            covered.stores.update((store,cycle) for store,cycle in record["coverage"])
            continue
        # Older drafts stored the generation inputs but omitted unedited stops.
        # Replay only the read-only planner, never the HTTP conflict scan.
        from src.react_pmt_planning import draft_preview
        inputs = record["inputs"]
        try:
            restored = draft_preview(session, inputs)
            if not record.get("draft_version") and not inputs.get("source_version"):
                raise ValueError("No saved input or output fingerprint")
            if record.get("draft_version", restored["draft_version"]) != restored["draft_version"]:
                raise ValueError("Saved stop order changed")
            covered.stores.update((r["store_id"], cycle_for(date.fromisoformat(r["schedule_date"][:10])))
                                  for r in restored["draft"])
        except (ValueError, KeyError, TypeError):
            # The store list is no longer provable. Only hold overlapping cycles.
            day = date.fromisoformat(inputs["start"]+"-01")
            end = date.fromisoformat(inputs["end"]+"-01")
            while day <= end:
                covered.unverified.add(cycle_for(day))
                day = date(day.year,7,1) if day.month <= 6 else date(day.year+1,1,1)
    return covered


def competing(session, placements, excluded=()):
    if not placements:
        return []
    skip = set(excluded)
    start = bounds(min(placements.values()))[0]
    end = bounds(max(placements.values()))[1]
    query = pmt_new_cycle_conflicts([],start,end,list(placements))
    rows = session.execute(query).mappings()
    return [r for r in rows if r["item_id"] not in skip and
            cycle_for(r["schedule_date"]) == cycle_for(placements[r["store_id"]])]


def guard(session, placements):
    """Return an evidence fingerprint and holds for proposed (store id, date) pairs."""
    scope = defaultdict(dict)
    for store,day in placements:
        if store and day:
            day = date.fromisoformat(str(day)[:10])
            scope[bounds(day)][int(store)] = day
    if not scope:
        return "",[]
    from src import hybrid_modules
    visible = hybrid_modules.read(session.connection())['equipment']
    drafts = draft_coverage(session)
    versions, blocked = [], []
    for (first,last), days in sorted(scope.items()):
        cycle = cycle_for(first)
        numbers = dict(session.execute(text("select id,store_number from stores where id=any(:ids)"),
                                       {"ids":list(days)}).all())
        matches = defaultdict(list)
        incomplete_cycle = False
        for group in group_sources(sources(session,{"cycle_start":first,"cycle_end":last})):
            records = events(session,group[0])
            versions.append(([r["id"] for r in group], [e.id for e in records]))
            _, holds = action_labels(session,group[0],records)
            evidence,incomplete = release_evidence(session,group)
            incomplete_cycle |= incomplete
            for store, raw in numbers.items():
                items = evidence.get(store_number(raw))
                if items:
                    matches[store].append((items,holds,incomplete))
        for store,day in days.items():
            reason = None
            if cycle in drafts.unverified:
                reason = "Reopen and save the older route draft to verify its stores"
            elif (store,cycle) in drafts:
                reason = "Review a competing saved route draft"
            elif not matches[store] and incomplete_cycle:
                reason = "Check incomplete release evidence"
            elif len(matches[store]) > 1:
                reason = "Review overlapping reporting areas"
            elif matches[store]:
                items, holds, incomplete = matches[store][0]
                outcome = summarize(list(items.values()))
                if any(o.get("reopened") or (store,o["release"],o["wo"]) in holds for o in items.values()):
                    reason = "Review held work before scheduling"
                elif not outcome["reason"] and not outcome["open"]:
                    reason = "No outstanding eligible orders"
                elif incomplete or (outcome["reason"] and outcome["releases"]):
                    reason = "Check incomplete release evidence"
                elif any(m > day.isoformat()[:7] for m in outcome["releases"]):
                    reason = "Before the release month"
            if reason:
                if not visible:
                    reason = 'Hold for review'
                blocked.append(f"Store {numbers.get(store) or store} · {cycle} · {reason}")
    return sha256(json.dumps(versions).encode()).hexdigest(),blocked


def require_clear(session, placements):
    revision, blocked = guard(session,placements)
    if blocked:
        raise TerritoryConflict(" | ".join(blocked[:10]))
    return revision


def publication_holds(session, frame, replaced=(), *, monthly=False, mode=None):
    if frame.empty:
        return guard(session, [])
    placements = []
    cycles = defaultdict(dict)
    issues = []
    for row in frame.itertuples():
        day = date.fromisoformat(str(row.schedule_date)[:10])
        placements.append((row.store_number, int(row.employee_id), day, mode, monthly or getattr(row, "month_only", False)))
        group = cycles[cycle_for(day)]
        if row.store_id in group:
            issues.append(f"Review multiple proposed visits for store {row.store_number} in {cycle_for(day)}.")
        group[int(row.store_id)] = day
    issues.extend(f"Store {store} · {issue}" for store, issue in placement_issues(session, placements, replaced))
    for group in cycles.values():
        for row in competing(session,group,replaced):
            issues.append(f"Store {row['store_number']} · {row['schedule_date']} · {row['saved_schedule']} already has work.")
    revision, holds = guard(session, (item for group in cycles.values() for item in group.items()))
    return revision, issues + holds
