"""Read-only operational context for one authorized GPS workspace."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from src import hybrid_modules as modules, react_attendance, react_workflows
from src.attendance import countable_attendance_events
from src.dashboard_schedule import DEFAULT_DASHBOARD_WORKDAYS, schedule_workdays_from_notes
from src.gps_import import norm
from src.models import Employee, Store, StoreAssignment, Team, PMTAssignmentChange
from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows, month_only_visit
from src.scheduler import is_company_holiday

DAY = timedelta(days=1)
SERVICES = {"PMT": "pmt", "Calibration": "calibration", "BET": "brand"}


def directory(session):
    names = {row["id"]: row["full_name"] for row in react_attendance.employees(session)}
    employees = {
        row.id: dict(id=row.id, name=names[row.id], active=row.active, team_id=row.team_id, hire=row.hire_date, role=row.role)
        for row in session.execute(select(Employee.id, Employee.active, Employee.team_id, Employee.hire_date, Employee.role))
    }
    teams = dict(session.execute(select(Team.id, Team.team_name).order_by(Team.team_name)).all())
    stores = {row.id: row for row in session.scalars(select(Store).order_by(Store.store_number))}
    return employees, teams, stores


def schedules(session, enabled):
    choices = []
    if enabled[modules.PUBLISHED]:
        for run in react_workflows.published_runs(session):
            choices.append(
                dict(
                    id=str(run["id"]),
                    service="PMT",
                    schedule_mode=run["schedule_mode"],
                    name=run["run_name"],
                    status=run["status"],
                    start=run["cycle_start"],
                    end=run["cycle_end"],
                )
            )
    if enabled["View Schedule"]:
        for row in session.execute(text("""
            select distinct s.id, s.schedule_name, s.start_date, s.end_date, s.status, i.work_type
              from schedules s join schedule_items i on i.schedule_id=s.id
             where s.status='Published' and i.work_type in ('Brand Enhancement','Calibration')
             order by s.start_date desc, s.id desc
        """)):
            choices.append(
                dict(
                    id=str(row.id),
                    service="BET" if row.work_type == "Brand Enhancement" else "Calibration",
                    name=row.schedule_name,
                    status=row.status,
                    start=row.start_date,
                    end=row.end_date,
                )
            )
    return choices


def schedule_items(session, selected, people, teams, stores):
    if not selected:
        return []
    run = int(selected["id"])
    service = selected["service"]
    version = f'{service} #{run} · {selected["name"]} · {selected["status"]}'
    if service == "PMT":
        frame = get_current_active_pmt_schedule_rows(
            run,
            session=session,
            include_completed=True,
            include_snapshot=selected["status"].strip().lower() != "published",
        )
        rows = frame.astype(object).where(frame.notna(), None).to_dict("records")
    else:
        rows = session.execute(
            text("""
            select id as schedule_item_id, employee_id, team_id, store_id, schedule_date,
                   sequence_number, original_schedule_date, status, updated_at
              from schedule_items where schedule_id=:run and work_type=:service
               and lower(coalesce(status,'')) not in ('cancelled','canceled','skipped','deleted','transferred','superseded','archived')
             order by schedule_date, sequence_number, id
        """),
            {"run": run, "service": "Brand Enhancement" if service == "BET" else service},
        ).mappings()
    results = []
    for row in rows:
        day = row["schedule_date"]
        employee = int(row["employee_id"]) if row["employee_id"] is not None else None
        team = row.get("team_id")
        store = stores.get(row["store_id"])
        if store is None:
            continue
        # Legacy PMT runs without a saved mode used monthly evidence windows.
        mode = selected.get("schedule_mode")
        month = service == "PMT" and (not mode or month_only_visit(mode, row.get("schedule_source")))
        results.append(
            dict(
                store_id=store.id,
                store_number=store.store_number,
                employee_id=employee,
                team_id=team,
                assignee=people.get(employee, {}).get("name") or teams.get(team),
                start=str(day.replace(day=1) if month else day),
                end=str(day.replace(day=monthrange(day.year, day.month)[1]) if month else day),
                service=service,
                version=f'{version} · stop {row["schedule_item_id"]} · {row.get("updated_at")}',
                order=row["sequence_number"],
                completion=row["status"],
                original_date=str(row.get("original_schedule_date") or "")[:7 if month else 10],
                lat=store.latitude,
                lon=store.longitude,
            )
        )
    return results


def assignments(session, service, people, teams, stores, zone):
    def owner(store, employee, team, start=None, end=None):
        return dict(
            store_id=store,
            employee_id=employee,
            team_id=team,
            service=service,
            assignee=people.get(employee, {}).get("name") or teams.get(team),
            start=str(start) if start else None,
            end=str(end) if end else None,
        )

    prefix = "assigned_" + SERVICES[service]
    result = [
        owner(row.id, getattr(row, prefix + "_employee_id"), getattr(row, prefix + "_team_id"))
        for row in stores.values()
    ]
    dated = set()
    for row in session.scalars(
        select(StoreAssignment).where(
            StoreAssignment.assignment_type.in_([service, "Brand Enhancement" if service == "BET" else service]),
            StoreAssignment.start_date.is_not(None),
        )
    ):
        if row.active or row.end_date:
            result.append(owner(row.store_id, row.employee_id, row.team_id, row.start_date, row.end_date))
            dated.add(row.store_id)
    if service != "PMT":
        return result
    changes = defaultdict(list)
    for row in session.scalars(
        select(PMTAssignmentChange).order_by(PMTAssignmentChange.changed_at, PMTAssignmentChange.id)
    ):
        if row.store_id not in dated:
            instant = row.changed_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
            changes[row.store_id].append((instant, row))
    for store, history in changes.items():
        for i, (instant, change) in enumerate(history):
            # Preserve instant precision on a transfer day. Never backdate the first known change.
            until = history[i + 1][0] if i + 1 < len(history) else None
            if until is None and stores[store].assigned_pmt_employee_id != change.new_employee_id:
                continue
            result.append(
                dict(
                    owner(store, change.new_employee_id, None, instant.date(), until.date() if until else None),
                    start_at=instant.isoformat(),
                    end_at=until.isoformat() if until else None,
                )
            )
    return result


def covered_vehicles(windows, day):
    """Only explicit, all-day coverage establishes vehicle inactivity."""
    key = day.isoformat()
    return {
        norm(truck)
        for w in windows
        if w.get("coverage") == "complete" and w.get("from") and w.get("to")
        and w["from"] <= key <= w["to"]
        and (not w.get("weekdays") or day.strftime("%A") in w["weekdays"])
        and w.get("hours", "") in ("", "00:00-24:00")
        for truck in w["vehicles"].split(",") if truck.strip()
    }


def work_calendar(session, enabled, start, end, people, mappings, imports, duties, vehicle, *, employee=None, team=None):
    attendance = defaultdict(list)
    if enabled[modules.ATTENDANCE]:
        frame = countable_attendance_events(react_attendance.events(session, start, end))
        for row in frame.itertuples():
            if row.status in ("Approved", "Logged"):
                day = max(row.event_date, start)
                while day <= min(row.end_date or row.event_date, end):
                    attendance[row.employee_id, day].append(row.event_type)
                    day += DAY
    calendars = defaultdict(list)
    if enabled["View Schedule"]:
        for row in session.execute(
            text("""
            select employee_id, team_id, start_date, end_date, notes from schedules
            where status='Published' and start_date <= :last and end_date >= :first and notes like '%Workdays:%'
        """),
            {"first": start, "last": end},
        ):
            for person in people.values():
                if row.employee_id == person["id"] or (row.team_id and row.team_id == person["team_id"]):
                    calendars[person["id"]].append(
                        (row.start_date, row.end_date, schedule_workdays_from_notes(row.notes))
                    )
    windows = [b["profile"] for b in imports]
    # Resolve dated ownership once per day, including overrides for a loaned truck.
    days = []
    ownership, coverage = {}, {}
    hidden_team_vehicles = set()
    for offset in range((end - start).days + 1):
        day = start + offset * DAY
        key = day.isoformat()
        latest = {
            norm(m["value"]): m for m in mappings
            if m["kind"] == "vehicle" and m.get("from", "") <= key <= m.get("to", "9999-12-31")
        }
        assignments = defaultdict(list)
        coverage[key] = covered_vehicles(windows, day)
        for truck, mapping in latest.items():
            if vehicle and truck != norm(vehicle):
                owner = people.get(mapping.get("employee_id"), {})
                hidden_team = owner.get("team_id") if mapping.get("employee_id") else mapping.get("team_id")
                if hidden_team:
                    hidden_team_vehicles.add((key, hidden_team))
            if mapping.get("employee_id"):
                assignments[mapping["employee_id"]].append(mapping["value"])
            elif vehicle and truck != norm(vehicle):
                continue
            elif not employee and mapping.get("team_id") and (not team or team == mapping["team_id"]):
                # A shared truck establishes vehicle coverage, never individual attendance.
                days.append(dict(date=key, employee_id=None, team_id=mapping["team_id"],
                                 vehicle=mapping["value"], covered=True if truck in coverage[key] else None,
                                 team_vehicle=True))
        ownership[key] = assignments
    for person in people.values():
        identifier = person["id"]
        for offset in range((end - start).days + 1):
            day = start + offset * DAY
            key = day.isoformat()
            notes = list(attendance[identifier, day])
            sets = [days for first, last, days in calendars[identifier] if first <= day <= last]
            weekday = day.strftime("%A")
            expected = weekday in (set.union(*sets) if sets else DEFAULT_DASHBOARD_WORKDAYS)
            if is_company_holiday(day):
                expected = False
                notes.append("Holiday")
            elif not expected:
                notes.append("Scheduled day off")
            elif person["hire"] and day < person["hire"]:
                expected = False
                notes.append("Before employment")
            elif not person["active"]:
                expected = None
                notes.append("Inactive · effective date unavailable")
            if set(notes).intersection({"PTO", "Sick", "Call Off", "No Call No Show"}):
                expected = False
            duty = duties.get((identifier, key))
            if duty:
                notes.append(duty)
            trucks = ownership[key][identifier]
            assigned = sorted(v for v in trucks if not vehicle or norm(v) == norm(vehicle))
            if vehicle and not assigned:
                continue
            # One calendar row per person, even when several vehicles cover the day.
            covered = bool(assigned) and all(norm(v) in coverage[key] for v in assigned)
            days.append(
                dict(
                    date=key,
                    employee_id=identifier,
                    employee=person["name"],
                    team_id=person["team_id"],
                    expected=expected,
                    driving=False if duty else expected,
                    attendance=" · ".join(notes),
                    covered=True if covered else None,
                    vehicle=" · ".join(assigned) or None,
                    assigned_vehicles=assigned,
                    limited_vehicle=len(assigned) < len(trucks),
                )
            )
    for row in days:
        if (row["date"], row["team_id"]) in hidden_team_vehicles:
            row["limited_team_vehicle"] = True
    return days
