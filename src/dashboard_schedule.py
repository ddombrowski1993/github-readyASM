"""Original daily exceptions and saved-workday dashboard metrics, shared by both interfaces."""
from datetime import date, datetime, timedelta

DEFAULT_DASHBOARD_WORKDAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
VALID_WEEKDAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}


LATEST_UNSCHEDULED_SQL = """
select count(*) as not_scheduled_stores
from (
    select id, cycle_start, cycle_end
    from pmt_schedule_runs
    order by created_at desc, id desc
    limit 1
) r
join stores s on s.active = true
join employees e on e.id = s.assigned_pmt_employee_id and e.active = true
where not exists (
    select 1
    from schedule_items si
    where si.work_type = 'PMT'
      and si.employee_id = e.id
      and si.store_id = s.id
      and date(si.schedule_date) >= date(r.cycle_start)
      and date(si.schedule_date) <= date(r.cycle_end)
)
"""

PMT_READINESS_ROWS = {
    "active_runs": """select id, cycle_start as date, cycle_end, run_name as plan, status
                       from pmt_schedule_runs where status = 'Published'""",
    "pmts_missing_home": """select id, full_name as employee, home_city, home_state from employees
     where active = true
       and (home_latitude is null or home_longitude is null)
       and exists (
           select 1 from stores
           where stores.assigned_pmt_employee_id = employees.id
             and stores.active = true
       )""",
    "pmt_stores_missing_coordinates": """select id, store_number as store, address, city, state from stores
     where active = true
       and assigned_pmt_employee_id is not null
       and (latitude is null or longitude is null)""",
    "unscheduled_pmt_stores": """select id, store_number as store, address, city, state from stores
     where active = true
       and assigned_pmt_employee_id is not null
       and not exists (
           select 1 from schedule_items si
           where si.store_id = stores.id
             and si.work_type = 'PMT'
             and si.status in ('Scheduled','Completed','Needs Rescheduled','Rescheduled','Rain Delay')
       )""",
}
PMT_READINESS_SQL = "select " + ", ".join(
    f"(select count(*) from ({sql}) qualifying) as {key}" for key, sql in PMT_READINESS_ROWS.items()
)

PM_SUMMARY_SQL = """
select
    count(*) as assigned,
    sum(case when status = 'Completed' then 1 else 0 end) as completed,
    sum(case when status <> 'Completed' then 1 else 0 end) as open_wos,
    avg(case when status <> 'Completed' then days_open else null end) as avg_days_open
from pm_completion_report_rows
where report_week = :report_week
"""

PM_TECH_SQL = """
select technician_name,
       count(*) as assigned,
       sum(case when status = 'Completed' then 1 else 0 end) as completed,
       sum(case when status <> 'Completed' then 1 else 0 end) as open_wos
from pm_completion_report_rows
where report_week = :report_week
group by technician_name
order by open_wos desc, completed asc
"""


def as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value)[:10]).date()
    except ValueError:
        return None


def schedule_workdays_from_notes(notes):
    text = str(notes or "")
    if "Workdays:" not in text:
        return set(DEFAULT_DASHBOARD_WORKDAYS)
    raw = text.split("Workdays:", 1)[1].split("|", 1)[0]
    days = {part.strip() for part in raw.split(",") if part.strip() in VALID_WEEKDAYS}
    return days or set(DEFAULT_DASHBOARD_WORKDAYS)


def scheduled_on_allowed_workday(schedule_date, notes):
    actual_date = as_date(schedule_date)
    if not actual_date:
        return False
    return actual_date.strftime("%A") in schedule_workdays_from_notes(notes)


def included_dates_text(df, date_column="schedule_date"):
    if df.empty or date_column not in df.columns:
        return "No included schedule work dates this week"
    dates = sorted({as_date(value) for value in df[date_column].tolist() if as_date(value)})
    if not dates:
        return "No included schedule work dates this week"
    return ", ".join(f"{value.strftime('%a')} {value.strftime('%b')} {value.day}" for value in dates)


def schedule_activity(query, today, *, current_only=False):
    from src.schedule_views import CURRENT_SCHEDULE

    current = CURRENT_SCHEDULE if current_only else ""
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=7)
    daily_work = query(
        f"""
        select
            sum(case when work_type = 'Brand Enhancement' and schedule_date = :today and status in ('Scheduled','In Progress') then 1 else 0 end) as brand_today,
            sum(case when work_type = 'Calibration' and schedule_date = :today and status in ('Scheduled','In Progress') then 1 else 0 end) as calibration_today,
            sum(case when work_type = 'Brand Enhancement' and (
                status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Skipped','Cancelled')
                or coalesce(rain_delay, false) = true
                or (original_schedule_date is not null and original_schedule_date <> schedule_date and status <> 'Completed')
            ) then 1 else 0 end) as brand_delayed,
            sum(case when work_type = 'Calibration' and (
                status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Skipped','Cancelled')
                or coalesce(rain_delay, false) = true
                or (original_schedule_date is not null and original_schedule_date <> schedule_date and status <> 'Completed')
            ) then 1 else 0 end) as calibration_delayed
        from schedule_items si where true {current}
        """,
        {"today": today},
    )
    daily_row = daily_work.fillna(0).iloc[0].to_dict() if not daily_work.empty else {}
    weekly_items = query(
        f"""
        select si.work_type, si.status, si.schedule_date, coalesce(sc.notes, '') as schedule_notes
        from schedule_items si
        left join schedules sc on sc.id = si.schedule_id
        where si.schedule_date >= :week_start
          and si.schedule_date < :week_end
          and si.work_type in ('Brand Enhancement', 'Calibration', 'Deferred Work Order')
          {current}
        """,
        {"week_start": week_start, "week_end": week_end},
    )
    if not weekly_items.empty:
        weekly_items = weekly_items[
            weekly_items.apply(lambda row: scheduled_on_allowed_workday(row.get("schedule_date"), row.get("schedule_notes")), axis=1)
        ].copy()
    weekly_status_counts = {}
    if not weekly_items.empty:
        for _, status_row in weekly_items.groupby(["work_type", "status"]).size().reset_index(name="count").iterrows():
            work_type = str(status_row.get("work_type") or "")
            status = str(status_row.get("status") or "Blank")
            weekly_status_counts.setdefault(work_type, {})[status] = int(status_row.get("count") or 0)

    brand_week_status = weekly_status_counts.get("Brand Enhancement", {})
    calibration_week_status = weekly_status_counts.get("Calibration", {})
    deferred_week_status = weekly_status_counts.get("Deferred Work Order", {})
    brand_week_items = weekly_items[weekly_items["work_type"] == "Brand Enhancement"] if not weekly_items.empty else weekly_items.copy()
    calibration_week_items = weekly_items[weekly_items["work_type"] == "Calibration"] if not weekly_items.empty else weekly_items.copy()
    deferred_week_items = weekly_items[weekly_items["work_type"] == "Deferred Work Order"] if not weekly_items.empty else weekly_items.copy()
    if not weekly_items.empty:
        daily_row["brand_completed_week"] = int((brand_week_items["status"] == "Completed").sum())
        daily_row["brand_remaining_week"] = int(brand_week_items["status"].isin(["Scheduled", "In Progress"]).sum())
        daily_row["calibration_completed_week"] = int((calibration_week_items["status"] == "Completed").sum())
        daily_row["calibration_remaining_week"] = int(calibration_week_items["status"].isin(["Scheduled", "In Progress"]).sum())
        daily_row["deferred_wo_week"] = int((~deferred_week_items["status"].isin(["Cancelled", "Skipped"])).sum())
    else:
        daily_row["brand_completed_week"] = 0
        daily_row["brand_remaining_week"] = 0
        daily_row["calibration_completed_week"] = 0
        daily_row["calibration_remaining_week"] = 0
        daily_row["deferred_wo_week"] = 0
    return {
        "today": today.isoformat(), "start": week_start.isoformat(), "end": (week_end - timedelta(days=1)).isoformat(),
        "counts": {key: int(value or 0) for key, value in daily_row.items()},
        "services": {
            "bet": {"dates": included_dates_text(brand_week_items), "statuses": brand_week_status},
            "calibration": {"dates": included_dates_text(calibration_week_items), "statuses": calibration_week_status},
            "deferred": {"dates": included_dates_text(deferred_week_items), "statuses": deferred_week_status},
        },
    }
