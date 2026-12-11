"""Store classification rules shared by both interfaces."""
from src.models import PMTScheduleBacklog, ScheduleItem

STORE_SERVICE_TYPES = ("Standard", "COCM", "CODO")
NON_FIELD_SERVICE_TYPES = {"COCM", "CODO"}
FIELD_SERVICE_WORK_TYPES = ("PMT", "Brand Enhancement", "Calibration")
OPEN_SCHEDULE_STATUSES = ("Scheduled", "Needs Rescheduled", "Rescheduled", "Rain Delay",
                          "Not Completed", "Carryover", "Overdue", "Skipped")


def clear_field_service_for_store(session, store):
    store.assigned_pmt_employee_id = None
    store.assigned_brand_employee_id = None
    store.assigned_calibration_employee_id = None
    store.assigned_pmt_team_id = None
    store.assigned_brand_team_id = None
    store.assigned_calibration_team_id = None

    schedule_items = session.query(ScheduleItem).filter(
        ScheduleItem.store_id == int(store.id),
        ScheduleItem.work_type.in_(FIELD_SERVICE_WORK_TYPES),
        ScheduleItem.status.in_(OPEN_SCHEDULE_STATUSES),
    ).all()
    schedule_count = len(schedule_items)
    for item in schedule_items:
        session.delete(item)

    backlog_items = session.query(PMTScheduleBacklog).filter(
        PMTScheduleBacklog.store_id == int(store.id),
        PMTScheduleBacklog.status.in_(["Not Scheduled", "Not Completed", "Carryover", "Overdue", "Skipped"]),
    ).all()
    backlog_count = len(backlog_items)
    for item in backlog_items:
        session.delete(item)
    return schedule_count, backlog_count
