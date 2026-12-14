"""Read-only setup facts. Scheduling validation and all edits stay in the planners."""
from sqlalchemy import func, select

from src import hybrid_modules as modules, react_brand_schedule, react_pmt_routes
from src.models import Employee, PMTScheduleRun, Schedule, ScheduleItem, Store
from src.territory_assignments import employee_role_matches


def counts(session, model):
    return dict(session.execute(select(model.active, func.count()).group_by(model.active)).all())


def publication(session, service):
    if service == "pmt":
        runs = select(PMTScheduleRun.id, PMTScheduleRun.cycle_start.label("start"),
                      PMTScheduleRun.cycle_end.label("end")).where(PMTScheduleRun.status == "Published")
    else:
        runs = select(Schedule.id, Schedule.start_date.label("start"), Schedule.end_date.label("end"))
        if service == "bet":
            runs = runs.where(Schedule.status.in_(("Published", "Paused")), select(ScheduleItem.id).where(
                ScheduleItem.schedule_id == Schedule.id, ScheduleItem.work_type == "Brand Enhancement").exists())
        else:
            runs = runs.where(Schedule.status == "Published", Schedule.schedule_type == "Calibration Scheduler")
    runs = runs.subquery()
    latest = session.execute(select(runs, func.count().over().label("count")).order_by(
        runs.c.start.desc(), runs.c.id.desc()).limit(1)).mappings().first()
    return dict(latest) if latest else None


def summary(session, actor, workspace, enabled):
    result = {"services": {}}
    for key, model in (("Stores", Store), ("Employees", Employee)):
        if enabled[key]:
            totals = counts(session, model)
            result[key.lower()] = {"active": totals.get(True, 0), "total": sum(totals.values())}
    if enabled["Employees"]:
        people = session.execute(select(Employee.id, Employee.role).where(Employee.active.is_(True))).all()
    for service, planner, owner in (
        ("pmt", modules.PMT, Store.assigned_pmt_employee_id),
        ("bet", modules.BET, Store.assigned_brand_team_id),
        ("calibration", "Calibration", Store.assigned_calibration_employee_id),
    ):
        if not enabled[planner]:
            continue
        facts = result["services"][service] = {}
        if service != "pmt" or enabled[modules.PUBLISHED]:
            facts["published"] = publication(session, service)
        if service == "pmt" and enabled[modules.ROUTES]:
            saved = react_pmt_routes.stored(session, react_pmt_routes.draft_key(actor, workspace))
            if saved:
                inputs = saved["inputs"]
                facts["draft"] = {"id": saved["version"][:8], "start": inputs["start"], "end": inputs["end"],
                                  "unfinished": len(react_pmt_routes.unfinished(saved))}
        if not enabled["Employees"]:
            continue
        if service == "bet":
            roster = {team["id"] for team in react_brand_schedule.options(session)["teams"]}
        elif service == "calibration":
            roster = {person.id for person in people if person.role == "Calibration"}
        else:
            roster = {person.id for person in people if employee_role_matches(person.role, "PMT")}
            # The PMT planner also retains active owners of existing standard assignments.
            if enabled[modules.MAPS] and enabled["Stores"]:
                roster.update(session.scalars(select(owner).join(Employee, Employee.id == owner).where(
                    Store.active.is_(True), Employee.active.is_(True),
                    func.coalesce(Store.service_type, "Standard") == "Standard").distinct()))
        facts["people"] = len(roster)
        if not enabled[modules.MAPS] or not enabled["Stores"]:
            continue
        standard = func.coalesce(Store.service_type, "Standard") == "Standard"
        missing = Store.latitude.is_(None) | Store.longitude.is_(None)
        assigned = standard & owner.in_(roster)
        row = session.execute(select(
            func.count().filter(assigned).label("assigned"),
            func.count().filter(standard & owner.is_(None)).label("unassigned"),
            func.count().filter(~standard).label("excluded"),
            func.count().filter(standard & owner.is_not(None) & ~owner.in_(roster)).label("review"),
            func.count().filter(assigned & missing).label("missing"),
        ).where(Store.active.is_(True))).mappings().one()
        facts["coverage"] = dict(row)
    return result
