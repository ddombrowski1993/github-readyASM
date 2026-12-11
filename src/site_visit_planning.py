"""Calendar rules shared by both Site Visits interfaces."""
from datetime import timedelta


def plan_visit_dates(start, workdays, days_to_plan):
    dates = []
    while len(dates) < days_to_plan:
        if start.strftime("%A") in workdays:
            dates.append(start)
        start += timedelta(days=1)
    return dates


def visits_needed_per_week(remaining, today, year_end):
    days_left = max((year_end - today).days + 1, 1)
    return remaining / max(days_left / 7, 1)
