"""Run history and saved-route formats shared by both PMT interfaces."""
from datetime import date

import pandas as pd

from src.pmt_planning import month_start
from src.pmt_schedule_reader import PMT_NON_EDITABLE_RUN_STATUSES
from src.pmt_schedule_writes import normalize_run_status


def schedule_history(query):
    history_runs = query(
        """
        select r.id, r.run_name, r.status, r.cycle_start, r.cycle_end, r.months,
               r.technician_count, r.store_count, r.unscheduled_count, r.created_by, r.created_at
        from pmt_schedule_runs r
        order by r.created_at desc, r.id desc
        """,
        use_cache=False,
    )
    if history_runs.empty:
        return history_runs
    cycle_end = pd.to_datetime(history_runs["cycle_end"], errors="coerce")
    past_run = cycle_end.lt(pd.Timestamp(month_start(date.today())))
    status = history_runs["status"].map(normalize_run_status)
    history_runs["Schedule Type"] = "Current or upcoming"
    history_runs.loc[past_run, "Schedule Type"] = "Past cycle"
    history_runs.loc[status.isin(PMT_NON_EDITABLE_RUN_STATUSES), "Schedule Type"] = "Historical / snapshot"
    history_runs.loc[status.eq("deleted"), "Schedule Type"] = "Deleted"
    return history_runs


def historical_route(history_items):
    return history_items.sort_values(["technician", "month_start", "sequence_number", "schedule_date"])[
        ["technician", "month", "schedule_date", "sequence_number", "store_number", "address", "city", "state", "status"]
    ].rename(columns={"sequence_number": "stop_number"})
