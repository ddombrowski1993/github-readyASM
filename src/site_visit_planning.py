"""Calendar rules shared by both Site Visits interfaces."""
from datetime import timedelta


def plan_visit_dates(start, workdays, days_to_plan):
    dates = []
    while len(dates) < days_to_plan:
        if start.strftime("%A") in workdays:
            dates.append(start)
        start += timedelta(days=1)
    return dates


def managed_visits_sql(followup):
    return f"""
    select s.store_number, s.address, s.city, s.state, sv.visit_date, sv.scheduled_date, sv.status,
           sv.visit_type, sv.comments, {followup} as followup_needed
    from site_visits sv left join stores s on s.id = sv.store_id
    where coalesce(sv.visit_date, sv.scheduled_date) between :year_start and :year_end
    order by coalesce(sv.visit_date, sv.scheduled_date) desc, sv.id
"""


MANAGED_VISITS = managed_visits_sql("coalesce(to_jsonb(sv)->>'followup_needed', sv.next_action)")


def visits_needed_per_week(remaining, today, year_end):
    days_left = max((year_end - today).days + 1, 1)
    return remaining / max(days_left / 7, 1)
