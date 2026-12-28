"""Original dashboard checks and detail tables shared by Streamlit and React."""
from datetime import date, datetime, timedelta

from src.dashboard_schedule import PMT_READINESS_ROWS, as_date, scheduled_on_allowed_workday
from src.schedule_views import CURRENT_SCHEDULE
from src.scheduler import is_company_holiday


def dashboard_card_rows(session, metric, today, search, page):
    """Return the records behind a workspace KPI without the legacy top-25 truncation."""
    from sqlalchemy import text

    start = today - timedelta(days=today.weekday())
    schedule = """
        select si.id, si.schedule_date as date, si.work_type as service, s.store_number as store,
               e.full_name as technician, t.team_name as team, si.status, sc.schedule_name as plan,
               coalesce(sc.notes,'') as workdays
        from schedule_items si left join schedules sc on sc.id=si.schedule_id
        left join stores s on s.id=si.store_id left join employees e on e.id=si.employee_id
        left join teams t on t.id=si.team_id where """
    field_services = "si.work_type in ('Brand Enhancement','Calibration') and "
    statements = {
        **PMT_READINESS_ROWS,
        "scheduled_today": schedule + field_services + "si.schedule_date=:today and si.status in ('Scheduled','In Progress')",
        "completed_week": schedule + field_services + "si.schedule_date>=:start and si.schedule_date<:end and si.status='Completed'",
        "needs_rescheduled": schedule + "si.status='Needs Rescheduled'" + CURRENT_SCHEDULE,
        "active_off_today": """
            select e.id, e.full_name as employee, e.role, count(*) as events,
                   string_agg(distinct c.event_type, ', ' order by c.event_type) as attendance
            from employees e join calloff_pto c on c.employee_id=e.id
            where e.active is true and :today between c.event_date and coalesce(c.end_date,c.event_date)
              and lower(trim(coalesce(c.status,''))) not in ('denied','cancelled','canceled')
            group by e.id,e.full_name,e.role""",
        "open_followups": """
            select f.id, coalesce(f.due_date,f.next_followup_date) as date, f.issue_title as issue,
                   s.store_number as store, e.full_name as employee, f.priority, f.status
            from followups f left join stores s on s.id=f.store_id left join employees e on e.id=f.assigned_employee_id
            where f.status not in ('Completed','Cancelled')""",
        "deferred_available": """
            select d.id, d.due_date as date, d.work_order_number as order_number, s.store_number as store,
                   d.title, d.priority, d.status
            from deferred_work_orders d left join stores s on s.id=d.store_id where d.status='Available'""",
    }
    if metric not in statements:
        raise ValueError("Choose an available dashboard metric.")
    offset = ((page or 1) - 1) * 25
    order = {"active_off_today":"employee,id", "pmts_missing_home":"employee,id",
             "pmt_stores_missing_coordinates":"store,id", "unscheduled_pmt_stores":"store,id",
             "active_runs":"date desc,id desc"}.get(metric, "date,id")
    params = {"today": today, "start": start, "end": start + timedelta(days=7), "offset": offset}
    sql = f"select * from ({statements[metric]}) card"
    if page is not None and not search and metric != "completed_week":
        total = session.scalar(text(f"select count(*) from ({statements[metric]}) card"), params)
        result = session.execute(text(sql + f" order by {order} limit 25 offset :offset"), params)
        return {"rows": [{key: value for key,value in row.items() if key not in {"id","workdays"}}
                         for row in result.mappings()], "total": total}
    sql += f" order by {order}"
    rows, total = [], 0
    # Keep the exact Python workday rule, streaming instead of materializing all results.
    with session.execute(text(sql), {"today": today, "start": start, "end": start + timedelta(days=7)},
                         execution_options={"yield_per": 250}) as result:
        for record in result.mappings():
            row = dict(record)
            notes = row.pop("workdays", "")
            if metric == "completed_week" and not scheduled_on_allowed_workday(row["date"], notes):
                continue
            row.pop("id")
            if search and not any(search.casefold() in str(value).casefold() for value in row.values() if value is not None):
                continue
            if page is None or offset <= total < offset + 25:
                rows.append(row)
            total += 1
    return {"rows": rows, "total": total}


def weekday_name(value):
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%A")
    if isinstance(value, date):
        return value.strftime("%A")
    try:
        return datetime.fromisoformat(str(value)[:10]).strftime("%A")
    except ValueError:
        return ""


def add_day_of_week(df, date_column):
    if df.empty or date_column not in df.columns:
        return df
    df = df.copy()
    insert_at = df.columns.get_loc(date_column) + 1
    df.insert(insert_at, "day_of_week", df[date_column].apply(weekday_name))
    return df


def dashboard_health(query, today):
    future_schedule_check = query(
        f"""
        select si.id, si.schedule_date, coalesce(t.team_name, 'Unassigned') as team,
               s.store_number, s.city, si.status
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        where si.schedule_date >= :today
          {CURRENT_SCHEDULE}
          and si.status in ('Scheduled','Needs Rescheduled','Rescheduled','Rain Delay')
        order by si.schedule_date, t.team_name, s.store_number
        """,
        {"today": today},
    )
    if not future_schedule_check.empty and "schedule_date" in future_schedule_check.columns:
        future_schedule_check = future_schedule_check.copy()
        future_schedule_check["schedule_date"] = future_schedule_check["schedule_date"].apply(as_date)
        future_schedule_check = future_schedule_check.dropna(subset=["schedule_date"])
        weekend_or_holiday = future_schedule_check[
            future_schedule_check["schedule_date"].apply(lambda value: value.weekday() >= 5 or is_company_holiday(value))
        ].copy()
        weekend_or_holiday = add_day_of_week(weekend_or_holiday, "schedule_date")
    else:
        weekend_or_holiday = future_schedule_check

    duplicate_scheduled = query(
        f"""
        select s.store_number, s.city, si.work_type, si.schedule_date,
               coalesce(e.full_name, t.team_name, 'Unassigned') as assigned_to,
               count(*) as open_schedule_count,
               min(si.schedule_date) as first_date, max(si.schedule_date) as last_date
        from schedule_items si
        join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        left join teams t on t.id = si.team_id
        where si.status in ('Scheduled','Needs Rescheduled','Rescheduled','Rain Delay')
          and si.work_type != 'Deferred Work Order'
          {CURRENT_SCHEDULE}
        group by s.id, s.store_number, s.city, si.work_type, si.schedule_date, si.employee_id, si.team_id, e.full_name, t.team_name
        having count(*) > 1
        order by open_schedule_count desc, si.schedule_date, si.work_type, s.store_number
        """
    )
    inactive_scheduled = query(
        f"""
        select si.schedule_date, coalesce(t.team_name, 'Unassigned') as team, s.store_number, s.city, si.status
        from schedule_items si
        join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        where s.active = false
          {CURRENT_SCHEDULE}
          and si.status in ('Scheduled','Needs Rescheduled','Rescheduled','Rain Delay')
        order by si.schedule_date, s.store_number
        """
    )
    missing_coordinates = query(
        """
        select store_number, address, city, state
        from stores
        where active = true and (latitude is null or longitude is null)
        order by store_number
        """
    )
    unassigned_stores = query(
        """
        select store_number, address, city, state
        from stores
        where active = true
          and assigned_brand_team_id is null
          and assigned_pmt_team_id is null
          and assigned_calibration_team_id is null
          and assigned_pmt_employee_id is null
          and assigned_calibration_employee_id is null
        order by store_number
        """
    )
    brand_balance = query(
        """
        select coalesce(t.team_name, 'No Brand Team') as team, count(*) as stores
        from stores s
        left join teams t on t.id = s.assigned_brand_team_id
        where s.active = true and s.assigned_brand_team_id is not null
        group by coalesce(t.team_name, 'No Brand Team')
        order by stores desc
        """
    )
    if len(brand_balance) > 1:
        largest_team = brand_balance.iloc[0]
        smallest_team = brand_balance.iloc[-1]
        brand_gap = int(largest_team["stores"] or 0) - int(smallest_team["stores"] or 0)
    else:
        largest_team = None
        smallest_team = None
        brand_gap = 0
    return (weekend_or_holiday, duplicate_scheduled, inactive_scheduled, missing_coordinates,
            unassigned_stores, brand_balance, brand_gap, largest_team, smallest_team)


def dashboard_today(query, today):
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=7)
    today_schedule = query(
        f"""
        select si.id, si.schedule_date as date, si.sequence_number as stop, t.team_name as team, e.full_name as technician,
               s.store_number,
               trim(coalesce(s.address,'') || ', ' || coalesce(s.city,'') || ', ' || coalesce(s.state,''), ', ') as address,
               si.work_type, si.status, si.completion_notes as notes
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        left join teams t on t.id = si.team_id
        where si.schedule_date = :today
          {CURRENT_SCHEDULE}
        order by si.sequence_number
        """,
        {"today": today},
    )
    today_schedule = add_day_of_week(today_schedule, "date")

    week_schedule = query(
        f"""
        select si.schedule_date, t.team_name, e.full_name, s.store_number, s.city, si.work_type, si.status,
               coalesce(sc.notes, '') as schedule_notes
        from schedule_items si
        left join schedules sc on sc.id = si.schedule_id
        left join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        left join teams t on t.id = si.team_id
        where si.schedule_date >= :week_start
          and si.schedule_date < :week_end
          {CURRENT_SCHEDULE}
        order by si.schedule_date, si.sequence_number
        """,
        {"week_start": week_start, "week_end": week_end},
    )
    if not week_schedule.empty:
        week_schedule = week_schedule[
            week_schedule.apply(lambda row: scheduled_on_allowed_workday(row.get("schedule_date"), row.get("schedule_notes")), axis=1)
        ].copy()
        week_schedule = week_schedule.drop(columns=["schedule_notes"], errors="ignore")
    week_schedule = add_day_of_week(week_schedule, "schedule_date")

    deferred_week_schedule = query(
        f"""
        select si.schedule_date, si.sequence_number as stop, d.work_order_number,
               s.store_number, s.city, d.title, d.priority, si.status,
               coalesce(si.completion_notes, d.notes, '') as notes,
               coalesce(sc.notes, '') as schedule_notes
        from schedule_items si
        left join schedules sc on sc.id = si.schedule_id
        left join deferred_work_orders d on d.id = si.deferred_work_order_id
        left join stores s on s.id = coalesce(si.store_id, d.store_id)
        where si.work_type = 'Deferred Work Order'
          and si.schedule_date >= :week_start
          and si.schedule_date < :week_end
          and si.status not in ('Cancelled','Skipped')
          {CURRENT_SCHEDULE}
        order by si.schedule_date, si.sequence_number, d.work_order_number
        """,
        {"week_start": week_start, "week_end": week_end},
    )
    if not deferred_week_schedule.empty:
        deferred_week_schedule = deferred_week_schedule[
            deferred_week_schedule.apply(lambda row: scheduled_on_allowed_workday(row.get("schedule_date"), row.get("schedule_notes")), axis=1)
        ].copy()
        deferred_week_schedule = deferred_week_schedule.drop(columns=["schedule_notes"], errors="ignore")
    deferred_week_schedule = add_day_of_week(deferred_week_schedule, "schedule_date")

    off_today = query(
        """
        select e.full_name as employee, c.event_type, c.event_date, c.end_date, c.status, c.notes
        from calloff_pto c
        join employees e on e.id = c.employee_id
        where c.event_date <= :today and coalesce(c.end_date,c.event_date) >= :today
          and lower(trim(coalesce(c.status, ''))) not in ('denied','cancelled','canceled')
        order by e.full_name
        """,
        {"today": today},
    )
    return today_schedule, week_schedule, deferred_week_schedule, off_today


def dashboard_followups(query, today, *, limit=25):
    open_followups = query(
        """
        select f.priority, s.store_number, f.issue_title as issue, e.full_name as assigned_to,
               f.vendor, f.next_followup_date, f.status
        from followups f
        left join stores s on s.id = f.store_id
        left join employees e on e.id = f.assigned_employee_id
        where f.status not in ('Completed','Cancelled')
        order by (f.due_date is null), f.due_date, (f.next_followup_date is null), f.next_followup_date
        limit :row_limit
        """, {"row_limit": limit}
    )

    overdue = query(
        """
        select f.priority, s.store_number, f.issue_title as issue, e.full_name as assigned_to,
               f.vendor, f.next_followup_date, f.due_date, f.status
        from followups f
        left join stores s on s.id = f.store_id
        left join employees e on e.id = f.assigned_employee_id
        where f.status not in ('Completed','Cancelled')
          and coalesce(f.due_date, f.next_followup_date) < :today
        order by coalesce(f.due_date, f.next_followup_date)
        """,
        {"today": today},
    )

    needs_rescheduled = query(
        f"""
        select si.schedule_date, t.team_name, e.full_name, s.store_number, s.city, si.weather_notes
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        left join employees e on e.id = si.employee_id
        where si.status = 'Needs Rescheduled'
          {CURRENT_SCHEDULE}
        order by si.schedule_date
        """
    )
    needs_rescheduled = add_day_of_week(needs_rescheduled, "schedule_date")
    return open_followups, overdue, needs_rescheduled


def dashboard_progress(query, today, *, limit=25):
    deferred = query(
        """
        select d.work_order_number, s.store_number, d.title, d.priority, d.status, d.due_date
        from deferred_work_orders d
        left join stores s on s.id = d.store_id
        where d.status in ('Available','Assigned','In Progress')
        order by d.priority desc, (d.due_date is null), d.due_date
        limit :row_limit
        """, {"row_limit": limit}
    )
    progress = query(
        f"""
        select coalesce(t.team_name,'Unassigned') as team, si.status, count(*) as count
        from schedule_items si
        left join teams t on t.id = si.team_id
        where true {CURRENT_SCHEDULE}
        group by coalesce(t.team_name,'Unassigned'), si.status
        """
    )
    return deferred, progress
