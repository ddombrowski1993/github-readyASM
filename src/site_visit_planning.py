"""Calendar rules shared by both Site Visits interfaces."""
from datetime import timedelta


def plan_visit_dates(start, workdays, days_to_plan):
    dates = []
    while len(dates) < days_to_plan:
        if start.strftime("%A") in workdays:
            dates.append(start)
        start += timedelta(days=1)
    return dates
