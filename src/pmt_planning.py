"""Existing PMT route and planning algorithms shared by Streamlit and React."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select

from src.models import ScheduleItem
from src.pmt_carryover import REASON as CANCELLED_WO_REASON, carryover_records, coordinates_available, priority_store_ids, validate_route_store_set
from src.pmt_schedule_reader import (
    PMT_COMPLETED_STATUSES, release_bounds, current_assignments_from_database, current_pmt_run, editable_pmt_runs,
    get_current_active_pmt_schedule_rows, month_label, to_float,
)
from src.scheduler import TERRITORY_DIRECTIONS, haversine_miles, is_company_holiday, order_territory_stores

PMT_RECOMMENDED_ROUTE = "Recommended Route"
DAILY_LIMIT = "Workdays with a stop limit"


class RouteConfigurationError(ValueError):
    """A technician needs a home location or a change in daily availability."""


def assigned_pmt_store_candidates(employee_id, run_id=None, include_scheduled=False, *, query, period=None):
    params = {"employee_id": int(employee_id)}
    run_filter = ""
    schedule_join = ""
    schedule_columns = "null as scheduled_item_id, null as scheduled_employee_id, null as scheduled_technician, null as scheduled_date, 0 as scheduled_count"
    if run_id is not None:
        params["run_id"] = int(run_id)
        schedule_columns = """
               min(si.id) as scheduled_item_id,
               coalesce(
                   max(case when si.employee_id <> :employee_id then si.employee_id end),
                   min(si.employee_id)
               ) as scheduled_employee_id,
               coalesce(
                   max(case when si.employee_id <> :employee_id then se.full_name end),
                   max(se.full_name)
               ) as scheduled_technician,
               min(si.schedule_date) as scheduled_date,
               count(si.id) as scheduled_count
        """
        date_filter = "and si.schedule_date between :first and :last" if period else ""
        if period:
            params["first"], params["last"] = period
        schedule_join = f"""
        left join schedule_items si
          on si.pmt_schedule_run_id = :run_id
         and si.store_id = s.id
         and si.work_type = 'PMT'
         and si.status in ('Scheduled','Needs Rescheduled','Rescheduled','Rain Delay','Not Completed')
         {date_filter}
        left join employees se on se.id = si.employee_id
        """
        if not include_scheduled:
            run_filter = f"""
          and not exists (
              select 1 from schedule_items si
              where si.pmt_schedule_run_id = :run_id
                and si.store_id = s.id
                and si.work_type = 'PMT'
                and si.status in ('Scheduled','Needs Rescheduled','Rescheduled','Rain Delay','Not Completed')
                {date_filter}
          )
            """
    df = query(
        f"""
        select s.id as store_id, s.store_number, s.address, s.city, s.state, s.zip,
               s.latitude, s.longitude, e.full_name as technician,
               e.home_latitude, e.home_longitude,
               {schedule_columns}
        from stores s
        join employees e on e.id = s.assigned_pmt_employee_id
        {schedule_join}
        where s.active = true
          and coalesce(s.service_type, 'Standard') = 'Standard'
          and s.assigned_pmt_employee_id = :employee_id
          {run_filter}
        group by s.id, s.store_number, s.address, s.city, s.state, s.zip,
                 s.latitude, s.longitude, e.full_name, e.home_latitude, e.home_longitude
        order by s.store_number
        """,
        params,
    )
    if df.empty:
        return df
    df = df.copy()
    df["distance_from_home"] = df.apply(
        lambda row: round(haversine_miles(float(row["home_latitude"]), float(row["home_longitude"]), float(row["latitude"]), float(row["longitude"])), 1)
        if pd.notna(row.get("home_latitude"))
        and pd.notna(row.get("home_longitude"))
        and pd.notna(row.get("latitude"))
        and pd.notna(row.get("longitude"))
        else None,
        axis=1,
    )
    return df


def add_preview_leg_distances(preview_df):
    if preview_df.empty:
        return preview_df
    preview_df = preview_df.copy()
    preview_df["Distance From Previous Stop"] = None
    previous_lat = previous_lon = None
    for index, row in preview_df.iterrows():
        lat = to_float(row.get("latitude"))
        lon = to_float(row.get("longitude"))
        if previous_lat is not None and previous_lon is not None and lat is not None and lon is not None:
            preview_df.at[index, "Distance From Previous Stop"] = round(haversine_miles(previous_lat, previous_lon, lat, lon), 1)
        previous_lat, previous_lon = lat, lon
    return preview_df


def manual_add_preview(route_source, fill_store_ids, selected_set, selected_employee, selected_tech_name,
                       add_month, selected_method, fill_capacity, fill_end_month, *, first_workday):
    preview_source = route_source.copy()
    preview_source["move_from_employee_id"] = preview_source["scheduled_employee_id"]
    preview_source["move_from_technician"] = preview_source["scheduled_technician"]
    order_lookup = {int(store_id): index for index, store_id in enumerate(fill_store_ids)}
    preview_source["_proposed_order"] = preview_source["store_id"].astype(int).map(order_lookup)
    preview_source = preview_source.sort_values("_proposed_order").drop(columns=["_proposed_order"], errors="ignore")
    preview_source["Manual or Auto-Filled"] = preview_source.apply(
        lambda row: (
            f"{'Manual' if int(row['store_id']) in selected_set else 'Auto-filled'} - move from {row.get('scheduled_technician') or 'another PMT'}"
            if bool(row.get("already_scheduled")) and (int(row["scheduled_employee_id"]) if pd.notna(row["scheduled_employee_id"]) else 0) != int(selected_employee)
            else ("Manual" if int(row["store_id"]) in selected_set else "Auto-filled")
        ),
        axis=1,
    )
    proposed_dates = []
    proposed_month_labels = []
    proposed_stops = []
    kept_indices = []
    cursor_month = add_month
    month_stop = 0
    for row_index in preview_source.index:
        if selected_method == "Manual First + Auto-Fill Remaining" and month_stop >= int(fill_capacity):
            cursor_month = add_months(cursor_month, 1)
            month_stop = 0
        if selected_method == "Manual First + Auto-Fill Remaining" and cursor_month > fill_end_month:
            continue
        month_stop += 1
        kept_indices.append(row_index)
        proposed_month_labels.append(month_label(cursor_month))
        proposed_dates.append(first_workday(cursor_month, employee_id=int(selected_employee)))
        proposed_stops.append(month_stop)
    preview_source = preview_source.loc[kept_indices].copy()
    preview_source["Proposed Month"] = proposed_month_labels
    preview_source["Proposed Date"] = proposed_dates
    preview_source["Proposed Stop"] = proposed_stops
    preview_source["technician"] = selected_tech_name
    preview_source["schedule_date"] = preview_source["Proposed Date"]
    preview_source["sequence_number"] = preview_source["Proposed Stop"]
    preview_source["status"] = preview_source["Manual or Auto-Filled"]
    preview_source = add_preview_leg_distances(preview_source)
    return preview_source


def month_start(value):
    return date(value.year, value.month, 1)


def add_months(value, months):
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def pmt_monthly_target_summary(technicians, default_target, months, use_saved_targets):
    summary = technicians.copy()
    baseline = summary["saved_target"] if use_saved_targets else pd.Series(default_target, index=summary.index)
    summary["monthly_target"] = summary["target_override"].fillna(baseline).fillna(default_target).astype(int)
    summary["total_cycle_capacity"] = summary["monthly_target"] * int(months)
    summary["leftover_stores"] = (summary["assigned_stores"] - summary["total_cycle_capacity"]).clip(lower=0)
    return summary[["employee_id", "technician_name", "assigned_stores", "monthly_target", "total_cycle_capacity", "leftover_stores"]]


def apply_pmt_rotation_priority(stores_df, schedule_history, backlog_history, cycle_start):
    priority = stores_df.copy()
    if not schedule_history.empty:
        priority = priority.merge(schedule_history, on=["employee_id", "store_id"], how="left")
    if not backlog_history.empty:
        priority = priority.merge(backlog_history, on=["employee_id", "store_id"], how="left")
    for column in ["exception_count", "backlog_cycles_missed", "not_scheduled_count", "carryover_count"]:
        if column not in priority.columns:
            priority[column] = 0
        priority[column] = pd.to_numeric(priority[column], errors="coerce").fillna(0)
    for column in ["last_scheduled_month", "last_completed_date", "backlog_last_scheduled_month", "backlog_last_completed_date"]:
        if column not in priority.columns:
            priority[column] = pd.NaT
        priority[column] = pd.to_datetime(priority[column], errors="coerce")
    priority["last_scheduled_month"] = priority["last_scheduled_month"].fillna(priority["backlog_last_scheduled_month"])
    priority["last_completed_date"] = priority["last_completed_date"].fillna(priority["backlog_last_completed_date"])
    cycle_ts = pd.to_datetime(cycle_start)
    priority["days_since_completed"] = (cycle_ts - priority["last_completed_date"]).dt.days
    priority["days_since_completed"] = priority["days_since_completed"].fillna(9999).clip(lower=0)
    priority["cycles_missed"] = priority[["backlog_cycles_missed", "exception_count"]].max(axis=1).astype(int)
    priority["rotation_priority_score"] = (
        (priority["not_scheduled_count"] > 0).astype(int) * 1000
        + (priority["carryover_count"] > 0).astype(int) * 900
        + (priority["exception_count"] > 0).astype(int) * 800
        + priority["last_completed_date"].isna().astype(int) * 700
        + priority["cycles_missed"].clip(upper=12) * 50
        + (priority["days_since_completed"].clip(upper=730) / 10).round().astype(int)
    )
    priority["rotation_reason"] = "Normal rotation"
    priority.loc[priority["last_completed_date"].isna(), "rotation_reason"] = "Never completed"
    priority.loc[priority["exception_count"] > 0, "rotation_reason"] = "Prior month not completed or exception"
    priority.loc[priority["carryover_count"] > 0, "rotation_reason"] = "Carryover from prior cycle"
    priority.loc[priority["not_scheduled_count"] > 0, "rotation_reason"] = "Did not fit prior schedule"
    priority["front_of_line_carryover"] = (
        (priority["not_scheduled_count"] > 0)
        | (priority["carryover_count"] > 0)
        | (priority["exception_count"] > 0)
    )
    priority["rotation_priority_group"] = priority["front_of_line_carryover"].apply(lambda value: 0 if value else 1)
    return priority


def pmt_stop_miles(stops):
    points = list(stops[["latitude", "longitude"]].itertuples(index=False, name=None))
    if not points:
        return []
    return [float("nan")] + [
        haversine_miles(*previous, *current)
        if all(pd.notna(value) for value in (*previous, *current)) else float("nan")
        for previous, current in zip(points, points[1:])
    ]


def directional_pmt_stops(stores, target, direction):
    ordered = order_territory_stores(stores, direction).sort_values(
        ["imported_carryover", "rotation_priority_group"], ascending=[False, True], kind="stable"
    )
    months = [
        order_territory_stores(ordered.iloc[offset:offset + target], direction).sort_values(
            "imported_carryover", ascending=False, kind="stable"
        )
        for offset in range(0, len(ordered), target)
    ]
    return pd.concat(months) if months else ordered


def optimize_open_store_route(coordinates, priorities, baseline_orders):
    """Improve an open path using compass baselines and nearby-stop paths."""
    points = np.asarray(coordinates, dtype=float)
    size = len(points)
    if size < 3:
        return np.arange(size)

    lat, lon = np.radians(points).T
    lat_gap = lat[:, None] - lat
    lon_gap = lon[:, None] - lon
    haversine = np.sin(lat_gap / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat) * np.sin(lon_gap / 2) ** 2
    # The extra zero-distance node represents the free start and end of the route.
    distance = np.zeros((size + 1, size + 1))
    distance[:size, :size] = 2 * 3958.8 * np.arcsin(np.sqrt(np.clip(haversine, 0, 1)))
    priorities = np.asarray(priorities)

    first_tier = np.flatnonzero(priorities == priorities.min())
    starts = set()
    for axis in (0, 1):
        values = points[first_tier, axis]
        starts.update((first_tier[values.argmin()], first_tier[values.argmax()]))

    candidates = list(baseline_orders)
    for start in sorted(starts):
        order = [start]
        unused = np.ones(size, dtype=bool)
        unused[start] = False
        for _ in range(1, size):
            remaining = np.flatnonzero(unused)
            tier = priorities[remaining].min()
            eligible = remaining[priorities[remaining] == tier]
            next_stop = eligible[distance[order[-1], eligible].argmin()]
            order.append(next_stop)
            unused[next_stop] = False
        candidates.append(order)

    def length(order):
        order = np.asarray(order, dtype=int)
        return distance[order[:-1], order[1:]].sum()

    order = np.array(min(candidates, key=length), dtype=int)
    # Reversals may shorten the route within a priority block while keeping its stops ahead of the next block.
    levels = priorities[order]
    blocks = np.r_[0, np.cumsum(levels[1:] != levels[:-1])]
    reversible = np.triu(blocks[:, None] == blocks, k=1)
    for _ in range(32):
        before = np.r_[size, order[:-1]]
        after = np.r_[order[1:], size]
        gain = (
            distance[before, order][:, None] + distance[order, after]
            - distance[before[:, None], order] - distance[order[:, None], after]
        )
        gain[~reversible] = 0
        left, right = np.unravel_index(gain.argmax(), gain.shape)
        if gain[left, right] <= 1e-8:
            break
        order[left:right + 1] = order[left:right + 1][::-1]
    return order


def recommended_pmt_stops(stores, target):
    stores = stores.reset_index(drop=True)
    if stores.empty:
        return stores
    baseline_orders = [directional_pmt_stops(stores, target, direction).index.tolist() for direction in TERRITORY_DIRECTIONS]
    priorities = (~stores["imported_carryover"]).astype(int) * 2 + stores["rotation_priority_group"]
    order = optimize_open_store_route(stores[["latitude", "longitude"]], priorities, baseline_orders)
    return stores.iloc[order]


# Original PMT route helpers from pages/13_PMT_Monthly_Scheduler.py at 54563aa.
def nearest_neighbor_route(stores_df, start_lat, start_lon, limit=None):
    remaining = stores_df.copy()
    ordered_rows = []
    current_lat = float(start_lat)
    current_lon = float(start_lon)
    stop_limit = len(remaining) if limit is None else min(int(limit), len(remaining))
    while not remaining.empty and len(ordered_rows) < stop_limit:
        remaining = remaining.copy()
        remaining["_route_distance"] = remaining.apply(
            lambda row: haversine_miles(current_lat, current_lon, float(row["latitude"]), float(row["longitude"])),
            axis=1,
        )
        next_index = remaining["_route_distance"].idxmin()
        next_row = remaining.loc[next_index].drop(labels=["_route_distance"], errors="ignore").copy()
        next_row["miles_from_previous_stop"] = round(float(remaining.loc[next_index, "_route_distance"]), 1)
        ordered_rows.append(next_row)
        current_lat = float(next_row["latitude"])
        current_lon = float(next_row["longitude"])
        remaining = remaining.drop(index=next_index)
    return ordered_rows


def home_distance_route(stores_df, start_lat, start_lon, limit=None):
    ordered = stores_df.sort_values(["distance_from_home", "store_number"], ascending=[True, True]).copy()
    if limit is not None:
        ordered = ordered.head(int(limit)).copy()
    current_lat = float(start_lat)
    current_lon = float(start_lon)
    routed_rows = []
    for _, row in ordered.iterrows():
        next_row = row.copy()
        next_row["miles_from_previous_stop"] = round(
            haversine_miles(current_lat, current_lon, float(next_row["latitude"]), float(next_row["longitude"])),
            1,
        )
        routed_rows.append(next_row)
        current_lat = float(next_row["latitude"])
        current_lon = float(next_row["longitude"])
    return routed_rows


HOME_ROUTE = "Home-Based Route"
NEXT_ROUTE = "Next-Closest Store Route"
FAR_RELEASE = "Farthest release · "
HOME_OPTIONS = (HOME_ROUTE, NEXT_ROUTE, FAR_RELEASE + HOME_ROUTE, FAR_RELEASE + NEXT_ROUTE)


def home_route_stops(pool, route_type, lat, lon):
    """Use the original publication order, visiting imported carryover first."""
    route = nearest_neighbor_route if route_type == NEXT_ROUTE else home_distance_route
    imported = pool["imported_carryover"].fillna(False)
    ordered = route(pool[imported], lat, lon)
    if ordered and route_type == NEXT_ROUTE:
        lat, lon = ordered[-1]["latitude"], ordered[-1]["longitude"]
    ordered.extend(route(pool[~imported], lat, lon))
    result = pd.DataFrame(ordered)
    if route_type == HOME_ROUTE and ordered:
        # The legacy comparison workbook recomputes every leg in final stop
        # order, including the transition from carryover to ordinary work.
        result["miles_from_previous_stop"] = [
            ordered[0]["miles_from_previous_stop"], *[round(miles, 1) for miles in pmt_stop_miles(result)[1:]]
        ]
    return result


def home_monthly_routes(prioritized, target, months, direction):
    if prioritized.empty:
        return [], prioritized
    lat, lon = (to_float(prioritized.iloc[0][key]) for key in ("home_latitude", "home_longitude"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        name = prioritized.iloc[0]["technician_name"]
        raise RouteConfigurationError(f"Set home coordinates for {name} or choose a route that does not require a starting point.")
    ranked = prioritized.assign(distance_from_home=[
        haversine_miles(lat, lon, point.latitude, point.longitude) for point in prioritized.itertuples()
    ]).sort_values(["imported_carryover", "rotation_priority_group", "distance_from_home", "store_number"],
                   ascending=[False, True, not direction.startswith(FAR_RELEASE), True])
    routes = []
    for offset in range(0, min(target * months, len(ranked)), target):
        pool = ranked.iloc[offset:offset + target]
        stops = home_route_stops(pool, direction.removeprefix(FAR_RELEASE), lat, lon)
        # The modern mileage comparison excludes home travel for all route types.
        routes.append(stops.assign(miles_from_previous_stop=pmt_stop_miles(stops)))
    return routes, ranked.iloc[target * months:]


def pmt_monthly_routes(prioritized, target, months, direction):
    if direction in HOME_OPTIONS:
        return home_monthly_routes(prioritized, target, months, direction)
    ranked = prioritized.sort_values(
        ["imported_carryover", "rotation_priority_group", "rotation_priority_score", "store_number"],
        ascending=[False, True, False, True],
    )
    capacity = target * months
    selected = ranked.head(capacity)
    ordered = (
        recommended_pmt_stops(selected, target) if direction == PMT_RECOMMENDED_ROUTE
        else directional_pmt_stops(selected, target, direction)
    )
    routes = []
    for offset in range(0, len(ordered), target):
        stops = ordered.iloc[offset:offset + target]
        routes.append(stops.assign(miles_from_previous_stop=pmt_stop_miles(stops)))
    return routes, ranked.iloc[capacity:]


def refresh_pmt_draft_miles(draft):
    draft = draft.copy()
    for _, stops in draft.groupby(["employee_id", "month_start"]):
        ordered = stops.sort_values(["sequence_number", "store_number"])
        draft.loc[ordered.index, "miles_from_previous_stop"] = pmt_stop_miles(ordered)
    return draft


def pmt_full_route_miles(stops):
    return float(pd.Series(pmt_stop_miles(stops), dtype=float).sum())


def priority_route_context(session, employee_id, start, today):
    run = current_pmt_run(session)
    if run is None:
        raise ValueError("Publish or import a PMT schedule in Build Schedule before applying a priority route.")
    assignments = current_assignments_from_database(session)
    territory = assignments[assignments["employee_id"] == employee_id].reset_index(drop=True)
    if territory.empty:
        raise ValueError("This technician has no currently assigned stores.")
    assigned = set(territory["store_id"].astype(int))
    priority = priority_store_ids(carryover_records(session, open_only=True, before=start)) & assigned
    first, last = release_bounds(start)
    window = dict(start_date=max(today, first), end_date=last, session=session, deduplicate=False)
    current = get_current_active_pmt_schedule_rows(run.id, **window)
    relevant = current[(current["employee_id"] == employee_id) | current["store_id"].isin(assigned)]
    for other_run_id in editable_pmt_runs(session, end_on_or_after=today)["id"]:
        if int(other_run_id) == int(run.id):
            continue
        other = get_current_active_pmt_schedule_rows(other_run_id, **window)
        if ((other["employee_id"] == employee_id) | other["store_id"].isin(assigned)).any():
            raise ValueError(f"Future stops also exist in PMT run #{other_run_id}. Reconcile those stops before applying this route.")
    if relevant["store_id"].duplicated().any():
        raise ValueError("Duplicate future stops exist for this territory. Resolve them in Territory Reconciliation.")
    effective = relevant[relevant["schedule_date"] >= start]
    conflicts = effective[
        (effective["employee_id"] != employee_id) | ~effective["store_id"].isin(assigned)
    ]
    if not conflicts.empty:
        numbers = ", ".join(conflicts["store_number"].astype(str))
        raise ValueError(f"Resolve current assignment conflicts in Territory Reconciliation for stores {numbers}.")
    upcoming = relevant[relevant["schedule_date"] < start]
    early_conflicts = upcoming[upcoming["store_id"].isin(assigned) & (upcoming["employee_id"] != employee_id)]
    if not early_conflicts.empty:
        numbers = ", ".join(early_conflicts["store_number"].astype(str))
        raise ValueError(f"Resolve earlier upcoming assignment conflicts for stores {numbers}.")
    run_start, run_end = (pd.Timestamp(value).date() for value in (run.cycle_start, run.cycle_end))
    completed_ids = set()
    if start <= run_end:
        completed_ids = set(session.scalars(
            select(ScheduleItem.store_id).where(
                ScheduleItem.pmt_schedule_run_id == int(run.id),
                ScheduleItem.work_type == "PMT",
                func.lower(func.trim(ScheduleItem.status)).in_(PMT_COMPLETED_STATUSES),
                ScheduleItem.schedule_date.between(max(run_start, first), min(run_end, last)),
            )
        )) & assigned
    # Open carryover remains eligible after a schedule completion until its evidence is reviewed.
    handled = (set(upcoming["store_id"].dropna().astype(int)) | (completed_ids - priority)) & assigned
    target = max(1, int(territory.iloc[0]["monthly_target"]))
    geography = frozenset(
        tuple(None if pd.isna(value) else value for value in row)
        for row in territory[["store_id", "latitude", "longitude", "home_latitude", "home_longitude"]]
        .itertuples(index=False, name=None)
    )
    signature = (
        int(run.id), target, frozenset(assigned), frozenset(priority), frozenset(handled), geography,
        frozenset((int(row.schedule_item_id), int(row.store_id), int(row.employee_id), row.schedule_date,
                   row.sequence_number, row.status) for row in effective.itertuples(index=False)),
    )
    return run, territory, priority, handled, target, effective, signature


def first_workday(value, avoid_weekends=True, avoid_holidays=True, employee_id=None, avoid_pto=True, *,
                  query, require_in_month=False):
    day = next(workdays(value, avoid_weekends, avoid_holidays, employee_id, avoid_pto, query=query), None)
    # Preserve the legacy caller's fallback. React-generated dates must actually
    # be available in the proposed month, including on a resumed draft.
    if require_in_month and (day is None or month_start(day) != month_start(value)):
        raise RouteConfigurationError(
            f"No available workday on or after {value:%Y-%m-%d} in {month_label(value)} for technician #{employee_id}. "
            "Review time off, the monthly target and the selected dates."
        )
    return day if day is not None else value


def workdays(value, avoid_weekends, avoid_holidays, employee_id, avoid_pto, *, query):
    current = value
    end = add_months(value, 1)
    pto_dates = set()
    if employee_id and avoid_pto:
        pto = query(
            """
            select event_date, coalesce(end_date, event_date) as end_date
            from calloff_pto
            where employee_id = :employee_id
              and event_date < :end_date
              and coalesce(end_date, event_date) >= :start_date
              and lower(trim(coalesce(status, ''))) not in ('denied','cancelled','canceled')
            """,
            {"employee_id": int(employee_id), "start_date": value, "end_date": end},
        )
        for _, row in pto.iterrows():
            start = pd.to_datetime(row["event_date"]).date()
            stop = pd.to_datetime(row["end_date"]).date()
            for item in pd.date_range(start, stop):
                pto_dates.add(item.date())
    while current < end:
        if avoid_weekends and current.weekday() >= 5:
            current += timedelta(days=1)
            continue
        if avoid_holidays and is_company_holiday(current):
            current += timedelta(days=1)
            continue
        if current in pto_dates:
            current += timedelta(days=1)
            continue
        yield current
        current += timedelta(days=1)


def daily_settings(mode):
    """Read the limit and exclusions without loading an employee calendar."""
    if not mode or not mode.startswith(DAILY_LIMIT + " · "):
        return None
    try:
        _, capacity, exclusions = mode.split(" · ")
        limit = int(capacity.split()[0])
        if not 1 <= limit <= 60:
            raise ValueError
    except (ValueError, IndexError):
        raise RouteConfigurationError("Review the daily stop limit and calendar settings.") from None
    return limit, exclusions


def limited_workdays(mode, month, employee_id, *, query):
    """Return the per-day capacity and eligible dates only for the opt-in daily mode."""
    settings = daily_settings(mode)
    if not settings:
        return None
    limit, exclusions = settings
    dates = list(workdays(month, "weekends" in exclusions, "holidays" in exclusions, employee_id,
                          "PTO" in exclusions, query=query))
    return limit, dates


def limited_stop_date(calendar, position, month, technician):
    limit, days = calendar
    index = (position - 1) // limit
    if index >= len(days):
        raise RouteConfigurationError(f"{technician} has only {len(days)} available days in {month_label(month)}. "
                                      "Review time off, monthly targets or stops per day.")
    return days[index]


def pmt_store_history(query):
    schedule_history = query(
        """
        select
            employee_id,
            store_id,
            max(schedule_date) as last_scheduled_month,
            max(case when status = 'Completed' then schedule_date end) as last_completed_date,
            sum(case when status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Carryover','Overdue','Skipped') then 1 else 0 end) as exception_count
        from schedule_items
        where work_type = 'PMT'
          and employee_id is not null
          and store_id is not null
          and (pmt_schedule_run_id is null or pmt_schedule_run_id not in (
              select id from pmt_schedule_runs
              where lower(trim(status)) in ('snapshot','archived','historical','deleted')
          ))
        group by employee_id, store_id
        """
    )
    backlog_history = query(
        """
        select
            employee_id,
            store_id,
            max(cycles_missed) as backlog_cycles_missed,
            sum(case when status = 'Not Scheduled' then 1 else 0 end) as not_scheduled_count,
            sum(case when status in ('Not Completed','Carryover','Overdue','Skipped') then 1 else 0 end) as carryover_count,
            max(last_scheduled_month) as backlog_last_scheduled_month,
            max(last_completed_date) as backlog_last_completed_date
        from pmt_schedule_backlog
        where status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped')
        group by employee_id, store_id
        """
    )
    return schedule_history, backlog_history


def distribute_route_across_months(route_df, start_month, monthly_target, employee_id, *, workday):
    if route_df.empty:
        return route_df.copy()
    start_month = month_start(start_month)
    monthly_target = max(1, int(monthly_target))
    distributed = route_df.copy()
    if "Route Order" in distributed.columns:
        distributed["Route Order"] = pd.to_numeric(distributed["Route Order"], errors="coerce")
        sort_cols = ["Route Order", "Proposed Stop", "store_number"]
    else:
        sort_cols = ["Proposed Stop", "store_number"]
    distributed = distributed.sort_values([col for col in sort_cols if col in distributed.columns]).reset_index(drop=True)
    proposed_dates = []
    proposed_months = []
    proposed_stops = []
    for index in range(len(distributed)):
        schedule_month = add_months(start_month, index // monthly_target)
        proposed_dates.append(workday(schedule_month, employee_id=int(employee_id)))
        proposed_months.append(month_label(schedule_month))
        proposed_stops.append((index % monthly_target) + 1)
    distributed["Route Order"] = range(1, len(distributed) + 1)
    distributed["Proposed Date"] = proposed_dates
    distributed["Proposed Month"] = proposed_months
    distributed["Proposed Stop"] = proposed_stops
    return distributed


def build_priority_route(territory, priority, handled, start, target, employee_id, direction="North to South", *, history, backlog, distribute):
    eligible = territory[~territory["store_id"].isin(handled)].copy()
    if eligible.empty:
        return eligible, eligible
    has_coordinates = eligible.apply(coordinates_available, axis=1)
    overflow = eligible[~has_coordinates].copy()
    overflow["Reason"] = "Store missing usable coordinates"
    routable = eligible[has_coordinates].copy()
    if routable.empty:
        return routable, overflow
    routable = apply_pmt_rotation_priority(routable, history, backlog, start)
    routable["Priority"] = routable["store_id"].isin(priority)
    routable["Reason"] = routable.apply(
        lambda row: " · ".join(dict.fromkeys([
            *([CANCELLED_WO_REASON] if row["Priority"] else []),
            *(["Did not fit prior schedule"] if row["not_scheduled_count"] > 0 else []),
            *(["Carryover from prior cycle"] if row["carryover_count"] > 0 else []),
            *(["Prior month not completed or exception"] if row["exception_count"] > 0 else []),
            *(["Never completed"] if pd.isna(row["last_completed_date"]) else []),
        ])) or "Current assigned store",
        axis=1,
    )
    groups = (
        routable[routable["Priority"]],
        routable[~routable["Priority"] & routable["front_of_line_carryover"]],
        routable[~routable["Priority"] & ~routable["front_of_line_carryover"]],
    )
    route = pd.concat([order_territory_stores(group, direction) for group in groups], ignore_index=True)
    route["Route Order"] = range(1, len(route) + 1)
    route["assigned_pmt_employee_id"] = employee_id
    route = distribute(route, start, target, employee_id)
    validate_route_store_set(territory["store_id"], route["store_id"], overflow["store_id"], handled, priority)
    return route, overflow


def prioritize_territories(assignments, start_month, schedule_history, backlog_history, imported_owners):
    territories = {}
    for employee_id, stores in assignments.groupby("employee_id"):
        mappable = stores.apply(coordinates_available, axis=1)
        prioritized = apply_pmt_rotation_priority(stores[mappable], schedule_history, backlog_history, start_month)
        imported = prioritized["store_id"].map(imported_owners).eq(employee_id)
        prioritized["imported_carryover"] = imported
        prioritized.loc[imported, "front_of_line_carryover"] = True
        prioritized.loc[imported, "rotation_priority_score"] += 10000
        prioritized.loc[imported, "rotation_reason"] = CANCELLED_WO_REASON + " · " + prioritized.loc[imported, "rotation_reason"]
        territories[int(employee_id)] = (prioritized, stores[~mappable])
    return territories


def build_pmt_draft(
    assignments, start_month, months, targets, direction, avoid_weekends, avoid_holidays, avoid_pto,
    schedule_mode, territories, *, workday, query=None,
):
    rows = []
    unscheduled = []
    for employee_id, tech_df in assignments.groupby("employee_id"):
        employee_id = int(employee_id)
        tech_name = tech_df.iloc[0]["technician_name"]
        home_lat = to_float(tech_df.iloc[0]["home_latitude"])
        home_lon = to_float(tech_df.iloc[0]["home_longitude"])
        selected_direction = direction.get(employee_id, "North to South") if isinstance(direction, dict) else direction
        prioritized, missing_store_coords = territories[employee_id]
        for _, row in missing_store_coords.iterrows():
            unscheduled.append({
                "employee_id": int(employee_id),
                "store_id": int(row["store_id"]),
                "Technician": tech_name,
                "Store Number": row["store_number"],
                "City": row.get("store_city", ""),
                "Reason": "Store missing latitude/longitude",
                "Status": "Not Scheduled",
                "Priority Score": 0,
                "Cycles Missed": 1,
            })
        target = int(targets.get(employee_id, 10))
        capacity = target * int(months)
        routes, left = pmt_monthly_routes(prioritized, target, int(months), selected_direction)
        assigned_count = int(prioritized["store_id"].nunique())
        for _, row in left.iterrows():
            unscheduled.append({
                "employee_id": int(employee_id),
                "store_id": int(row["store_id"]),
                "Technician": tech_name,
                "Store Number": row["store_number"],
                "City": row.get("store_city", ""),
                "Reason": f"Too many stores to fit into selected months. Assigned: {assigned_count}; capacity: {capacity}",
                "Status": "Not Scheduled",
                "Priority Score": int(row.get("rotation_priority_score", 0) or 0),
                "Cycles Missed": int(row.get("cycles_missed", 0) or 0) + 1,
                "Last Scheduled Month": row.get("last_scheduled_month"),
                "Last Completed Date": row.get("last_completed_date"),
            })
        for month_index, stops in enumerate(routes):
            cycle_month = add_months(start_month, month_index)
            calendar = limited_workdays(schedule_mode, cycle_month, employee_id, query=query)
            first_date = None if calendar else workday(cycle_month, avoid_weekends, avoid_holidays, employee_id, avoid_pto)
            for sequence_number, (_, row) in enumerate(stops.iterrows(), start=1):
                schedule_date = first_date
                if calendar:
                    schedule_date = limited_stop_date(calendar, sequence_number, cycle_month, tech_name)
                elif schedule_mode == "Monthly schedule with daily stops":
                    schedule_date = workday(cycle_month + timedelta(days=(sequence_number - 1)), avoid_weekends, avoid_holidays, int(employee_id), avoid_pto)
                rows.append(
                    {
                        "technician": tech_name,
                        "employee_id": int(employee_id),
                        "month": month_label(cycle_month),
                        "month_start": cycle_month,
                        "schedule_date": schedule_date,
                        "sequence_number": sequence_number,
                        "store_id": int(row["store_id"]),
                        "store_number": row["store_number"],
                        "address": row.get("store_address", ""),
                        "city": row.get("store_city", ""),
                        "state": row.get("store_state", ""),
                        "zip": row.get("store_zip", ""),
                        "home_latitude": home_lat,
                        "home_longitude": home_lon,
                        "latitude": row.get("latitude"),
                        "longitude": row.get("longitude"),
                        "distance_from_home": round(haversine_miles(home_lat, home_lon, row["latitude"], row["longitude"]), 1)
                        if home_lat is not None and home_lon is not None else None,
                        "miles_from_previous_stop": row["miles_from_previous_stop"],
                        "route_direction": selected_direction,
                        "estimated_drive_time": "",
                        "work_type": "PMT",
                        "status": "Scheduled",
                        "rotation_priority_score": int(row.get("rotation_priority_score", 0) or 0),
                        "imported_carryover": bool(row["imported_carryover"]),
                        "front_of_line_carryover": bool(row.get("front_of_line_carryover", False)),
                        "rotation_priority_group": int(row.get("rotation_priority_group", 1) or 1),
                        "rotation_reason": row.get("rotation_reason", "Normal rotation"),
                        "cycles_missed": int(row.get("cycles_missed", 0) or 0),
                        "last_completed_date": row.get("last_completed_date"),
                        "last_scheduled_month": row.get("last_scheduled_month"),
                        "notes": row.get("rotation_reason", "Normal rotation"),
                    }
                )
    return pd.DataFrame(rows), pd.DataFrame(unscheduled)
