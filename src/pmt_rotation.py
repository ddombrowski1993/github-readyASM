"""Rotation coverage, carryover and missing-store rules shared between PMT interfaces."""
from datetime import date, timedelta

import pandas as pd

from src.models import PMTScheduleBacklog
from src.pmt_planning import add_months, month_start
from src.pmt_schedule_reader import clean
from src.pmt_schedule_writes import PMT_BACKLOG_OPEN_STATUSES, scalar_date, scalar_int

# Historical copies preserve active-looking statuses. They must not create carryover
# or hide a store missing from the live schedule. Unlinked PMT work is still valid.
LIVE_STOP = """
    not exists (
        select 1 from pmt_schedule_runs history where history.id = si.pmt_schedule_run_id
        and lower(trim(history.status)) in ('deleted','draft','snapshot','archived','historical')
    )
    and coalesce(lower(trim(si.status)), '') not in ('superseded','transferred','archived','deleted')
"""


def pmt_carryover_report(*, query):
    backlog = query(
        """
        select
            b.id as backlog_id,
            b.employee_id,
            b.store_id,
            null as schedule_item_id,
            'Backlog' as source,
            e.full_name as technician,
            s.store_number,
            s.city,
            b.status,
            b.reason,
            b.cycles_missed,
            b.priority_score,
            b.last_scheduled_month,
            b.last_completed_date,
            b.notes
        from pmt_schedule_backlog b
        left join employees e on e.id = b.employee_id
        left join stores s on s.id = b.store_id
        where b.status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped')
        """
    )
    exceptions = query(
        f"""
        select
            null as backlog_id,
            si.id as schedule_item_id,
            'Scheduled Item' as source,
            e.full_name as technician,
            s.store_number,
            s.city,
            si.status,
            coalesce(si.completion_notes, '') as reason,
            1 as cycles_missed,
            0 as priority_score,
            si.schedule_date as last_scheduled_month,
            null as last_completed_date,
            si.completion_notes as notes
        from schedule_items si
        left join employees e on e.id = si.employee_id
        left join stores s on s.id = si.store_id
        where si.work_type = 'PMT'
          and {LIVE_STOP}
          and si.status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Carryover','Overdue','Skipped')
        """
    )
    # Preserve the original report columns. IDs are only needed to distinguish
    # persisted backlog from the same unscheduled store in a live gap scan.
    saved_pairs = set(backlog[["employee_id", "store_id"]].dropna().itertuples(index=False, name=None)) if not backlog.empty else set()
    combined = pd.concat([backlog.drop(columns=["employee_id", "store_id"], errors="ignore"), exceptions], ignore_index=True)
    combined.attrs["saved_pairs"] = saved_pairs
    if combined.empty:
        return combined
    return combined.sort_values(["technician", "priority_score", "cycles_missed", "store_number"], ascending=[True, False, False, True])


def pmt_stores_not_in_run(run_id, *, query):
    return query(
        f"""
        select
            r.id as run_id,
            r.cycle_start,
            r.cycle_end,
            e.id as employee_id,
            e.full_name as technician,
            s.id as store_id,
            s.store_number,
            s.city,
            s.state,
            'Not Scheduled' as status,
            case
                when s.latitude is null or s.longitude is null then 'Store missing latitude/longitude'
                when e.home_latitude is null or e.home_longitude is null then 'Technician missing home latitude/longitude'
                else 'Assigned PMT store did not fit into this published run'
            end as reason
        from pmt_schedule_runs r
        join stores s on s.active = true
        join employees e on e.id = s.assigned_pmt_employee_id and e.active = true
        where r.id = :run_id
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and not exists (
              select 1
              from schedule_items si
              where si.work_type = 'PMT'
                and {LIVE_STOP}
                and si.employee_id = e.id
                and si.store_id = s.id
                and date(si.schedule_date) >= date(r.cycle_start)
                and date(si.schedule_date) <= date(r.cycle_end)
          )
        order by e.full_name, s.store_number
        """,
        {"run_id": int(run_id)},
    )


def pmt_rotation_gaps_for_period(cycle_start, months, *, query, sqlite=False):
    cycle_start = month_start(cycle_start)
    cycle_end = add_months(cycle_start, int(months)) - timedelta(days=1)
    params = {"cycle_start": cycle_start, "cycle_end": cycle_end}
    start_sql = "cast(:cycle_start as date)"
    end_sql = "cast(:cycle_end as date)"
    if sqlite:
        # SQLite's DATE cast returns a year number. Its date function returns ISO dates.
        start_sql = "date(:cycle_start)"
        end_sql = "date(:cycle_end)"
    not_scheduled = query(
        f"""
        select
            null as run_id,
            {start_sql} as cycle_start,
            {end_sql} as cycle_end,
            null as schedule_item_id,
            'Missing From Selected Period' as source,
            e.id as employee_id,
            e.full_name as technician,
            s.id as store_id,
            s.store_number,
            s.city,
            s.state,
            'Not Scheduled' as status,
            case
                when s.latitude is null or s.longitude is null then 'Store missing latitude/longitude'
                when e.home_latitude is null or e.home_longitude is null then 'Technician missing home latitude/longitude'
                else 'Assigned PMT store did not fit into the selected schedule period'
            end as reason
        from stores s
        join employees e on e.id = s.assigned_pmt_employee_id and e.active = true
        where s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and not exists (
              select 1
              from schedule_items si
              where si.work_type = 'PMT'
                and {LIVE_STOP}
                and si.employee_id = e.id
                and si.store_id = s.id
                and date(si.schedule_date) between {start_sql} and {end_sql}
          )
        """,
        params,
        use_cache=False,
    )
    not_completed = query(
        f"""
        select
            si.pmt_schedule_run_id as run_id,
            {start_sql} as cycle_start,
            {end_sql} as cycle_end,
            si.id as schedule_item_id,
            'Scheduled But Not Completed' as source,
            e.id as employee_id,
            e.full_name as technician,
            s.id as store_id,
            s.store_number,
            s.city,
            s.state,
            si.status,
            coalesce(si.completion_notes, si.status) as reason
        from schedule_items si
        left join employees e on e.id = si.employee_id
        left join stores s on s.id = si.store_id
        where si.work_type = 'PMT'
          and {LIVE_STOP}
          and date(si.schedule_date) between {start_sql} and {end_sql}
          and si.status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Carryover','Overdue','Skipped','Cancelled')
        """,
        params,
        use_cache=False,
    )
    combined = pd.concat([not_scheduled, not_completed], ignore_index=True)
    if combined.empty:
        return combined
    return combined.sort_values(["technician", "source", "store_number"])


def pmt_rotation_gap_summary(cycle_start, months, *, query):
    cycle_start = month_start(cycle_start)
    cycle_end_exclusive = add_months(cycle_start, int(months))
    return query(
        f"""
        with technician_rotation as (
            select
                e.id as employee_id,
                e.full_name as technician,
                count(distinct s.id) as assigned_stores,
                count(distinct si.store_id) as unique_stores_scheduled,
                max(coalesce(e.monthly_pmt_store_target, 10)) as monthly_target,
                max(coalesce(e.monthly_pmt_store_target, 10)) * cast(:months as bigint) as period_capacity,
                greatest(0::bigint, count(distinct s.id) - count(distinct si.store_id)) as assigned_stores_not_scheduled,
                count(distinct case when si.status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Carryover','Overdue','Skipped','Cancelled','Canceled') then si.id end) as scheduled_not_completed
            from employees e
            join stores s on s.assigned_pmt_employee_id = e.id and s.active = true and coalesce(s.service_type, 'Standard') = 'Standard'
            left join schedule_items si
              on si.work_type = 'PMT'
             and {LIVE_STOP}
             and si.employee_id = e.id
             and si.store_id = s.id
             and si.schedule_date >= cast(:cycle_start as date)
             and si.schedule_date < cast(:cycle_end_exclusive as date)
            where e.active = true
            group by e.id, e.full_name
        )
        select *
        from technician_rotation
        where assigned_stores_not_scheduled > 0
           or scheduled_not_completed > 0
        order by assigned_stores_not_scheduled desc, scheduled_not_completed desc, technician
        """,
        {"cycle_start": cycle_start, "cycle_end_exclusive": cycle_end_exclusive, "months": int(months)},
    )


def save_pmt_gap_rows(session, gap_rows, source_description):
    if gap_rows.empty:
        return {"created": 0, "updated": 0}
    created = 0
    updated = 0
    for _, row in gap_rows.iterrows():
        employee_id = scalar_int(row.get("employee_id"), 0)
        store_id = scalar_int(row.get("store_id"), 0)
        if not employee_id or not store_id:
            continue
        run_id = scalar_int(row.get("run_id"), 0) or None
        status = clean(row.get("status", "")) or "Not Scheduled"
        if status in ("Needs Rescheduled", "Rescheduled", "Rain Delay"):
            status = "Not Completed"
        existing = session.query(PMTScheduleBacklog).filter(
            PMTScheduleBacklog.employee_id == employee_id,
            PMTScheduleBacklog.store_id == store_id,
            PMTScheduleBacklog.status.in_(PMT_BACKLOG_OPEN_STATUSES),
        ).first()
        record = existing or PMTScheduleBacklog(
            pmt_schedule_run_id=run_id,
            employee_id=employee_id,
            store_id=store_id,
            cycle_start=scalar_date(row.get("cycle_start")) or month_start(date.today()),
            cycle_end=scalar_date(row.get("cycle_end")),
        )
        if not existing:
            session.add(record)
            created += 1
        else:
            updated += 1
        record.pmt_schedule_run_id = record.pmt_schedule_run_id or run_id
        record.status = status
        record.reason = clean(row.get("reason", "")) or source_description
        record.cycles_missed = max(int(record.cycles_missed or 0), 1)
        record.priority_score = max(int(record.priority_score or 0), 1000 if status == "Not Scheduled" else 900)
        record.notes = f"{source_description}: {record.reason}"
    return {"created": created, "updated": updated}


def save_run_gaps(session, missing_from_run):
    created = 0
    updated = 0
    for _, row in missing_from_run.iterrows():
        existing = session.query(PMTScheduleBacklog).filter(
            PMTScheduleBacklog.pmt_schedule_run_id == int(row["run_id"]),
            PMTScheduleBacklog.employee_id == int(row["employee_id"]),
            PMTScheduleBacklog.store_id == int(row["store_id"]),
            PMTScheduleBacklog.status == "Not Scheduled",
        ).first()
        if existing is None:
            # A period review can save this very gap before a run is selected.
            existing = session.query(PMTScheduleBacklog).filter(
                PMTScheduleBacklog.pmt_schedule_run_id.is_(None),
                PMTScheduleBacklog.employee_id == int(row["employee_id"]),
                PMTScheduleBacklog.store_id == int(row["store_id"]),
                PMTScheduleBacklog.status == "Not Scheduled",
                PMTScheduleBacklog.cycle_start <= scalar_date(row.get("cycle_end")),
                PMTScheduleBacklog.cycle_end >= scalar_date(row.get("cycle_start")),
            ).order_by(PMTScheduleBacklog.id).first()
            if existing:
                existing.pmt_schedule_run_id = int(row["run_id"])
                updated += 1
                continue
        record = existing or PMTScheduleBacklog(
            pmt_schedule_run_id=int(row["run_id"]),
            employee_id=int(row["employee_id"]),
            store_id=int(row["store_id"]),
            cycle_start=scalar_date(row.get("cycle_start")) or month_start(date.today()),
            cycle_end=scalar_date(row.get("cycle_end")),
        )
        if not existing:
            session.add(record)
            created += 1
        else:
            updated += 1
        record.status = "Not Scheduled"
        record.reason = clean(row.get("reason", "")) or "Assigned PMT store did not fit into this published run"
        record.cycles_missed = max(int(record.cycles_missed or 0), 1)
        record.priority_score = max(int(record.priority_score or 0), 1000)
        record.notes = f"Detected from published PMT run {int(row['run_id'])}."
    return {"created": created, "updated": updated}


def combined_carryover(pmt_carryover, period_gaps):
    if not period_gaps.empty:
        live_gap_rows = period_gaps.copy()
        saved_pairs = pmt_carryover.attrs.get("saved_pairs")
        if saved_pairs:
            covered = pd.MultiIndex.from_frame(live_gap_rows[["employee_id", "store_id"]]).isin(saved_pairs)
            live_gap_rows = live_gap_rows.loc[~(covered & live_gap_rows["source"].eq("Missing From Selected Period"))].copy()
        live_gap_rows["backlog_id"] = None
        if "schedule_item_id" not in live_gap_rows.columns:
            live_gap_rows["schedule_item_id"] = None
        if "schedule_item_id" in pmt_carryover.columns:
            # A scheduled exception is already editable in the base report. Showing
            # that same stop again with a different source would double count it.
            existing = pmt_carryover["schedule_item_id"].dropna()
            live_gap_rows = live_gap_rows[~live_gap_rows["schedule_item_id"].isin(existing)].copy()
        live_gap_rows["source"] = live_gap_rows["source"].replace({"Missing From Selected Period": "Live Period Gap"})
        live_gap_rows["cycles_missed"] = 1
        live_gap_rows["priority_score"] = live_gap_rows["status"].apply(lambda value: 1000 if value == "Not Scheduled" else 900)
        live_gap_rows["last_scheduled_month"] = None
        live_gap_rows["last_completed_date"] = None
        live_gap_rows["notes"] = "Live period gap. Save period gaps to make this permanent carryover."
        live_gap_rows = live_gap_rows[[col for col in pmt_carryover.columns if col in live_gap_rows.columns]] if not pmt_carryover.empty else live_gap_rows
        pmt_carryover = pd.concat([pmt_carryover, live_gap_rows], ignore_index=True)
    return pmt_carryover


def completed_notes(previous, completed_on, note):
    return " | ".join(part for part in (clean(previous), f"Completed on {completed_on}", note) if part)
