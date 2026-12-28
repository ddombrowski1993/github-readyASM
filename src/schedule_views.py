"""Shared View Schedule report calculations."""
from datetime import date, datetime
from io import BytesIO

import pandas as pd

from src.exports import csv_bytes, excel_bytes
from src.pdf_reports import build_pdf_document


def draft_map(rows, *, preserve_order=False):
    import folium

    from src.bet_service_map import map_text
    from src.maps import map_html

    ordered = rows if preserve_order else sorted(rows, key=lambda row: (row["schedule_date"], row["sequence_number"], row["store_number"]))
    stops = [(row, [row["latitude"], row["longitude"]]) for row in ordered
             if row.get("latitude") is not None and row.get("longitude") is not None
             and abs(row["latitude"]) <= 90 and abs(row["longitude"]) <= 180]
    if not stops:
        raise ValueError("No draft stops have valid coordinates.")
    coordinates = [point for _, point in stops]
    fmap = folium.Map(location=coordinates[0], zoom_start=13, tiles="OpenStreetMap", control_scale=True)
    if len(stops) > 1:
        fmap.fit_bounds(coordinates, padding=(24, 24), max_zoom=13)
        folium.PolyLine(coordinates, color="#064e3b", weight=3,
                        tooltip="Scheduled stop order (straight lines)").add_to(fmap)
    for index, (row, point) in enumerate(stops, start=1):
        label = f"Stop {index} · Store {row['store_number']}"
        if "monthly_stop" in row:
            label += f" · {row['month']} stop {row['monthly_stop']}"
        tooltip = map_text(label)
        details = "<br>".join(map_text(row.get(key) or "") for key in ("address", "city", "schedule_date", "status"))
        folium.Marker(point, tooltip=tooltip, popup=folium.Popup(details, max_width=300),
                      icon=folium.DivIcon(html=f'<strong style="background:#064e3b;color:white;padding:4px;border-radius:6px">{index}</strong>')).add_to(fmap)
    return map_html(fmap)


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


def add_schedule_day(df):
    if df.empty or "schedule_date" not in df.columns:
        return df
    df = df.copy()
    if "day_of_week" not in df.columns:
        df.insert(df.columns.get_loc("schedule_date") + 1, "day_of_week", df["schedule_date"].apply(weekday_name))
    return df


def _format_date(value):
    if not value:
        return ""
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return ""
    return parsed.strftime("%m/%d/%Y")


def _format_month(value):
    if not value:
        return ""
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return ""
    return parsed.strftime("%B %Y")


def _unique_join(values):
    cleaned = []
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text or text.lower() in {"nan", "none"}:
            continue
        if text not in cleaned:
            cleaned.append(text)
    return ", ".join(cleaned)


VALID_STATE_CODES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
    "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY",
    "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY", "DC",
}


ZIP_STATE_PREFIXES = {
    "OH": range(430, 459),
    "MI": range(480, 500),
    "IN": range(460, 480),
    "PA": range(150, 197),
    "KY": range(400, 428),
    "WV": range(247, 269),
}


CITY_STATE_FALLBACKS = {
    "CHAGRIN FALLS": "OH",
    "PENINSULA": "OH",
    "GALION": "OH",
    "LORAIN": "OH",
    "NORWOOD": "OH",
    "COLUMBUS": "OH",
}


STATE_BOUNDS = {
    "OH": {"lat": (38.0, 42.5), "lon": (-85.0, -80.0)},
    "MI": {"lat": (41.5, 48.5), "lon": (-90.5, -82.0)},
    "IN": {"lat": (37.5, 42.0), "lon": (-88.2, -84.5)},
    "PA": {"lat": (39.5, 42.5), "lon": (-80.7, -74.5)},
    "KY": {"lat": (36.4, 39.5), "lon": (-89.8, -81.8)},
    "WV": {"lat": (37.0, 40.8), "lon": (-82.8, -77.5)},
}


def _clean_city(city_value, state_value=""):
    city = str(city_value or "").strip()
    if city:
        return city
    state_text = str(state_value or "").strip()
    if state_text and state_text.upper() not in VALID_STATE_CODES:
        return state_text.title()
    return ""


def _clean_state(value, zip_code="", latitude=None, longitude=None, city_value=""):
    text = str(value or "").strip().upper()
    if text in VALID_STATE_CODES:
        return text
    digits = "".join(ch for ch in str(zip_code or "") if ch.isdigit())
    if len(digits) >= 3:
        prefix = int(digits[:3])
        for state_code, prefixes in ZIP_STATE_PREFIXES.items():
            if prefix in prefixes:
                return state_code
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        lat = lon = None
    if lat is not None and lon is not None:
        for state_code, bounds in STATE_BOUNDS.items():
            if bounds["lat"][0] <= lat <= bounds["lat"][1] and bounds["lon"][0] <= lon <= bounds["lon"][1]:
                return state_code
    city_text = str(city_value or text or "").strip().upper()
    if city_text in CITY_STATE_FALLBACKS:
        return CITY_STATE_FALLBACKS[city_text]
    return ""


def _aggregate_work_group(group, work_type, date_mode="dates"):
    work = group[group["work_type"] == work_type].copy()
    if work.empty:
        return "", "", ""
    if date_mode == "months":
        service_when = _unique_join(_format_month(value) for value in work["schedule_date"])
    else:
        service_when = _unique_join(_format_date(value) for value in work["schedule_date"])
    service_dates = _unique_join(_format_date(value) for value in work["schedule_date"])
    owners = _unique_join(work["owner"])
    return service_when, service_dates, owners


def build_all_in_one_schedule(start_date, end_date, row_mode, *, query, current_only=False):
    columns = [
        "Store Number",
        "Latitude",
        "Longitude",
        "PMT Service Month",
        "PMT Technician",
        "PMT Service Date",
        "Brand Enhancement Date",
        "Brand Enhancement Team",
        "Calibration Date",
        "Calibration Technician",
        "Same-Day Overlap",
        "Address",
        "City",
        "State",
        "ZIP",
    ]
    live_condition = """
        and lower(trim(coalesce(si.status, ''))) not in ('archived', 'superseded', 'transferred', 'deleted')
        and not exists (
            select 1 from pmt_schedule_runs r where r.id = si.pmt_schedule_run_id
            and lower(trim(coalesce(r.status, ''))) in ('snapshot', 'archived', 'historical', 'deleted', 'draft')
        )
    """ if current_only else ""
    schedule = query(
        f"""
        select s.id as store_id, s.store_number, s.address, s.city, s.state, s.zip,
               s.latitude, s.longitude,
               si.schedule_date, si.work_type, si.status, si.sequence_number,
               coalesce(t.team_name, '') as team_name,
               coalesce(e.full_name, '') as technician
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        left join employees e on e.id = si.employee_id
        where si.schedule_date between :start and :end
          and si.work_type in ('PMT', 'Brand Enhancement', 'Calibration')
          and s.id is not null
          {live_condition}
        order by s.store_number, si.schedule_date, si.work_type, si.sequence_number
        """,
        {"start": start_date, "end": end_date},
    )
    if schedule.empty and row_mode == "Stores with any schedule in range":
        return pd.DataFrame(columns=columns)

    schedule = schedule.copy()
    schedule["owner"] = schedule["team_name"].fillna("").astype(str).str.strip()
    technician_owner = schedule["technician"].fillna("").astype(str).str.strip()
    schedule.loc[schedule["owner"] == "", "owner"] = technician_owner

    if row_mode == "All active stores":
        stores_df = query(
            """
            select id as store_id, store_number, address, city, state, zip, latitude, longitude
            from stores
            where active = true
            order by store_number
            """
        )
    else:
        stores_df = schedule[
            ["store_id", "store_number", "address", "city", "state", "zip", "latitude", "longitude"]
        ].drop_duplicates(subset=["store_id"]).sort_values("store_number")

    if stores_df.empty:
        return pd.DataFrame(columns=columns)

    schedule_groups = {store_id: group for store_id, group in schedule.groupby("store_id", dropna=False)}
    rows = []
    for store in stores_df.to_dict("records"):
        group = schedule_groups.get(store["store_id"], pd.DataFrame(columns=schedule.columns))
        pmt_months, pmt_dates, pmt_owner = _aggregate_work_group(group, "PMT", "months")
        brand_dates, _, brand_owner = _aggregate_work_group(group, "Brand Enhancement", "dates")
        calibration_dates, _, calibration_owner = _aggregate_work_group(group, "Calibration", "dates")

        overlap_notes = []
        if not group.empty:
            for schedule_date, day_group in group.groupby("schedule_date", dropna=False):
                work_types = sorted({str(value) for value in day_group["work_type"].dropna().tolist()})
                if len(work_types) > 1:
                    overlap_notes.append(f"{_format_date(schedule_date)}: {_unique_join(work_types)}")

        rows.append(
            {
                "Store Number": store.get("store_number"),
                "Latitude": store.get("latitude"),
                "Longitude": store.get("longitude"),
                "PMT Service Month": pmt_months,
                "PMT Technician": pmt_owner,
                "PMT Service Date": pmt_dates,
                "Brand Enhancement Date": brand_dates,
                "Brand Enhancement Team": brand_owner,
                "Calibration Date": calibration_dates,
                "Calibration Technician": calibration_owner,
                "Same-Day Overlap": _unique_join(overlap_notes),
                "Address": store.get("address"),
                "City": _clean_city(store.get("city"), store.get("state")),
                "State": _clean_state(
                    store.get("state"),
                    store.get("zip"),
                    store.get("latitude"),
                    store.get("longitude"),
                    store.get("city"),
                ),
                "ZIP": store.get("zip"),
            }
        )
    return pd.DataFrame(rows, columns=columns)


WORK_GROUPS = {"pmt": "PMT", "bet": "Brand Enhancement", "calibration": "Calibration"}


def year_end_projection(query, work_type, today, *, current_only=False):
    assignment = {
        "PMT": "assigned_pmt_employee_id",
        "Brand Enhancement": "assigned_brand_team_id",
        "Calibration": "assigned_calibration_employee_id",
    }[work_type]
    scope = "and si.work_type = :work_type"
    finish_status = "in ('Scheduled','Needs Rescheduled','Rescheduled')"
    if work_type == "PMT":
        finish_status = "= 'Scheduled'"
        scope += " and si.status in ('Scheduled','Completed','Not Completed','Skipped','Cancelled')"
        if current_only:
            scope += """ and (si.pmt_schedule_run_id is null or exists (
                select 1 from pmt_schedule_runs r where r.id = si.pmt_schedule_run_id
                and lower(trim(r.status)) = 'published'))"""
    if current_only:
        # A store can have a completed visit and another future visit. Work at
        # store grain so that overlap never conceals a different uncovered store.
        return query(
            f"""
            with coverage as (
                select s.id,
                       bool_or(si.schedule_date between :today and :year_end
                               and si.status {finish_status}) as scheduled,
                       bool_or(si.status = 'Completed') as completed,
                       max(si.schedule_date) filter (where si.status {finish_status}) as finish
                from stores s
                left join schedule_items si on si.store_id = s.id {scope} {CURRENT_SCHEDULE}
                where s.active and s.{assignment} is not null
                group by s.id
            )
            select count(*) as active_stores,
                   count(*) filter (where scheduled) as scheduled_by_year_end,
                   count(*) filter (where completed) as completed_stores,
                   count(*) filter (where scheduled is not true and completed is not true) as unscheduled,
                   max(finish) as current_finish_date
            from coverage
            """,
            {"today": today, "year_end": date(today.year, 12, 31), "work_type": work_type},
        )
    return query(
        f"""
        select
            (select count(*) from stores s where s.active = true and s.{assignment} is not null) as active_stores,
            (select count(distinct si.store_id) from schedule_items si
             where si.schedule_date between :today and :year_end {scope}) as scheduled_by_year_end,
            (select count(distinct si.store_id) from schedule_items si
             where si.status = 'Completed' {scope}) as completed_stores,
            (select max(si.schedule_date) from schedule_items si
             where si.status {finish_status} {scope}) as current_finish_date
        """,
        {"today": today, "year_end": date(today.year, 12, 31), "work_type": work_type},
    )


INACTIVE_RUN_STATUSES = "('snapshot','archived','historical','deleted','draft')"


def current_schedule_condition(alias="si", runs="pmt_schedule_runs"):
    """SQL identifiers here are internal table references, never request parameters."""
    return f"""
    and lower(trim(coalesce({alias}.status, ''))) not in ('archived','superseded','transferred','deleted')
    and not exists (
        select 1 from {runs} r where r.id = {alias}.pmt_schedule_run_id
        and lower(trim(coalesce(r.status, ''))) in {INACTIVE_RUN_STATUSES}
    )
"""


def current_stop_condition(schema=None):
    """Live stop counts must also respect the parent schedule, including non-PMT work."""
    prefix = ""
    if schema:
        from src.database import _quote_identifier
        prefix = _quote_identifier(schema) + "."
    return current_schedule_condition(runs=prefix + "pmt_schedule_runs") + f"""
    and not exists (
        select 1 from {prefix}schedules parent where parent.id = si.schedule_id
        and lower(trim(coalesce(parent.status, ''))) in {INACTIVE_RUN_STATUSES}
    )
"""


CURRENT_SCHEDULE = current_stop_condition()


def current_rollup_tables(schema):
    """Scope the batched operational counts and latest-cycle lookup to current work."""
    from src.database import _quote_identifier

    area = _quote_identifier(schema)
    current = current_schedule_condition(runs=f"{area}.pmt_schedule_runs")
    return f"""
        with schedule_items as (
            select si.* from {area}.schedule_items si where true {current_stop_condition(schema)}
        ), pmt_schedule_backlog as (
            select si.* from {area}.pmt_schedule_backlog si where true {current}
        ), pmt_schedule_runs as (
            select * from {area}.pmt_schedule_runs
            where lower(trim(coalesce(status,''))) not in {INACTIVE_RUN_STATUSES}
        )
    """


def bet_week_status(query, week_start):
    return query(f"""
        select count(*) filter (where si.status = 'Scheduled') as scheduled,
               count(*) filter (where si.status = 'Completed') as completed,
               count(*) filter (where si.status = 'Not Completed') as not_completed,
               count(*) filter (where si.status = 'Rain Delay' or si.rain_delay = true) as rain_delays,
               count(*) filter (where si.status = 'Needs Rescheduled') as needs_rescheduled,
               count(*) filter (where si.status = 'Rescheduled') as rescheduled
        from schedule_items si
        where si.work_type = 'Brand Enhancement' and si.schedule_date >= :week_start
        {CURRENT_SCHEDULE}
    """, {"week_start": week_start})


def service_progress(query, group, today):
    from src.pmt_schedule_reader import PMT_OVERDUE_SQL

    run_join = "left join pmt_schedule_runs r on r.id = si.pmt_schedule_run_id" if group == "PMT" else ""
    overdue = PMT_OVERDUE_SQL if group == "PMT" else (
        "si.schedule_date < :today and si.status in ('Scheduled','Rescheduled') and si.rain_delay is not true"
    )
    bet = group == "Brand Enhancement"
    owner = "t.team_name" if bet else "e.full_name"
    scope = "and si.status in ('Scheduled','Completed','Not Completed','Skipped','Cancelled')" if group == "PMT" else ""
    exception = "si.status in ('Not Completed','Needs Rescheduled','Skipped','Cancelled')"
    if bet:
        exception += " or si.status = 'Rain Delay' or si.rain_delay = true"
    return query(f"""
        select coalesce({owner}, 'Unassigned') as owner, count(*) as stops,
               count(*) filter (where si.status = 'Completed') as completed,
               count(*) filter (where si.status = 'Not Completed') as not_completed,
               count(*) filter (where {exception}) as exceptions,
               count(*) filter (where si.status = 'Rain Delay' or si.rain_delay = true) as rain_delays,
               count(*) filter (where si.status = 'Needs Rescheduled') as needs_rescheduled,
               count(*) filter (where si.status = 'Rescheduled') as rescheduled,
               count(*) filter (where {overdue}) as overdue_scheduled
        from schedule_items si
        {run_join}
        left join teams t on t.id = si.team_id
        left join employees e on e.id = si.employee_id
        where si.work_type = :group {scope} {CURRENT_SCHEDULE}
        group by coalesce({owner}, 'Unassigned')
        order by (count(*) filter (where si.status = 'Completed'))::numeric / count(*) desc,
                 count(*) desc, coalesce({owner}, 'Unassigned')
    """, {"group": group, "today": today})


def agenda(query, group, start=None, end=None, *, exception_register=False, editor=False, complete=False):
    # Only link records present in that service's management catalog. The
    # legacy report and download projections never request this metadata.
    link = ""
    if editor:
        link = {
            "PMT": """(select r.id from pmt_schedule_runs r where r.id=si.pmt_schedule_run_id
                       and r.status='Published') as editor_id,""",
            "Brand Enhancement": """(select r.id from schedules r where r.id=si.schedule_id
                       and r.status in ('Published','Draft','Paused')) as editor_id,""",
            "Calibration": """(select r.id from schedules r where r.id=si.schedule_id
                       and r.schedule_type='Calibration Scheduler') as editor_id,""",
        }[group]
    problem_statuses = (
        "'Needs Rescheduled','Rain Delay','Not Completed'" if group == "Brand Enhancement"
        else "'Not Completed','Skipped','Cancelled','Needs Rescheduled'"
    )
    exception = f"si.status in ({problem_statuses})"
    if group == "Brand Enhancement":
        exception += " or si.rain_delay"
    if not exception_register:
        exception = "si.status in ('Not Completed','Skipped','Cancelled','Needs Rescheduled','Rain Delay') or si.rain_delay"
    missing_coordinates = "s.latitude is null or s.longitude is null"
    scope = (
        f"and (s.active = false or {exception} or {missing_coordinates})"
        if exception_register else "and si.schedule_date between :start and :end"
    )
    order = (
        "si.schedule_date desc, si.id desc" + ("" if complete else " limit 1000") if exception_register
        else "si.schedule_date, t.team_name, e.full_name, si.sequence_number, si.id"
    )
    return add_schedule_day(query(f"""
        select {link} si.id, si.schedule_date, si.sequence_number, si.employee_id, si.team_id, si.store_id,
               t.team_name, e.full_name as technician, s.store_number, s.address, s.city, s.state,
               s.latitude, s.longitude, si.work_type, si.status, si.rain_delay, si.completion_notes,
               case
                 when s.active = false then 'Inactive store scheduled'
                 when {exception} then 'Schedule exception'
                 when {missing_coordinates} then 'Missing store coordinates'
               end as problem
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        left join employees e on e.id = si.employee_id
        where si.work_type = :group {scope}
          {CURRENT_SCHEDULE}
        order by {order}
    """, {"start": start, "end": end, "group": group}))


def pmt_run_export(run_id, *, query, page=None, search=""):
    from src.pmt_schedule_reader import distinguish_technicians

    params = {"run_id": int(run_id)}
    # Resolve shared names across the entire run before search or pagination.
    roster = query("""
        select distinct si.employee_id, e.full_name as technician
        from schedule_items si join employees e on e.id = si.employee_id
        where si.pmt_schedule_run_id = :run_id and si.work_type = 'PMT'
    """, params)
    labels = distinguish_technicians(roster)
    technician = "e.full_name"
    if labels is not roster:
        cases = []
        for index in labels.index[labels["technician"].ne(roster["technician"])]:
            key = len(cases)
            cases.append(f"when :employee{key} then :label{key}")
            params[f"employee{key}"] = int(labels.at[index, "employee_id"])
            params[f"label{key}"] = labels.at[index, "technician"]
        if cases:
            technician = "case si.employee_id " + " ".join(cases) + " else e.full_name end"
    condition = ""
    pagination = ""
    if page is not None:
        params["offset"] = (page - 1) * 25
        pagination = "limit 25 offset :offset"
    if search:
        condition = f"""and strpos(lower(concat_ws(' ', s.store_number, {technician}, s.address, s.city,
                     s.state, s.zip, si.status, si.cycle_label, si.completion_notes)), lower(:search)) > 0"""
        params["search"] = search
    df = query(
        f"""
        select {"count(*) over() as match_count," if page is not None else ""}
               si.schedule_date, si.schedule_source, r.schedule_mode, si.sequence_number, {technician} as technician,
               s.store_number, s.address, s.city, s.state, s.zip,
               si.status, si.cycle_label, coalesce(si.completion_notes, '') as notes
        from schedule_items si
        left join employees e on e.id = si.employee_id
        left join stores s on s.id = si.store_id
        left join pmt_schedule_runs r on r.id = si.pmt_schedule_run_id
        where si.pmt_schedule_run_id = :run_id
          and si.work_type = 'PMT'
          {condition}
        order by si.schedule_date, e.full_name, si.sequence_number, s.store_number, si.id
        {pagination}
        """,
        params,
    )
    if df.empty:
        return df if page is None else (df, 0)
    df = add_schedule_day(df)
    df["service_month"] = pd.to_datetime(df["schedule_date"], errors="coerce").dt.strftime("%B %Y").fillna("")
    from src.pmt_schedule_reader import display_schedule_dates
    df = display_schedule_dates(df, df["schedule_mode"].iloc[0])
    display_cols = [
        "service_month",
        "schedule_date",
        "day_of_week",
        "sequence_number",
        "technician",
        "store_number",
        "address",
        "city",
        "state",
        "zip",
        "status",
        "cycle_label",
        "notes",
    ]
    display = df[[col for col in display_cols if col in df.columns]].rename(
        columns={
            "service_month": "Service Month",
            "schedule_date": "Schedule Date",
            "day_of_week": "Day",
            "sequence_number": "Stop Number",
            "technician": "Technician",
            "store_number": "Store",
            "address": "Address",
            "city": "City",
            "state": "State",
            "zip": "ZIP",
            "status": "Status",
            "cycle_label": "Cycle",
            "notes": "Notes",
        }
    )
    return display if page is None else (display, int(df["match_count"].iloc[0]))


def report_bytes(frame, format_name, title, *, notes="", max_columns=9):
    clean = frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    if format_name == "csv":
        return csv_bytes(clean)
    if format_name == "xlsx":
        return excel_bytes(clean)
    output = BytesIO()
    build_pdf_document(output, title, clean, notes=notes, max_rows=None, max_columns=max_columns)
    return output.getvalue()
MANAGED_PMT_RUNS = """
    select r.run_name, r.cycle_start, r.cycle_end, r.months,
           r.technician_count, r.store_count, r.unscheduled_count,
           r.status, r.created_at
    from pmt_schedule_runs r
    order by r.created_at desc, r.id desc
"""


def managed_pmt_runs(engine, accounts, user_id, query, params):
    from src.react_workflows import managed_workspace_frame

    frame, unavailable = managed_workspace_frame(engine, accounts, user_id, MANAGED_PMT_RUNS, {"pmt_schedule_runs"})
    choices = {"areas": [], "statuses": []}
    if not frame.empty:
        choices["areas"] = sorted(frame["Managed Area"].dropna().unique())
        choices["statuses"] = sorted(frame["status"].dropna().unique())
        for field, column in (("area", "Managed Area"), ("status", "status")):
            if params.get(field):
                frame = frame[frame[column].eq(params[field])]
        if query and not frame.empty:
            frame = frame[frame.fillna("").astype(str).apply(
                lambda column: column.str.contains(query, case=False, regex=False)
            ).any(axis=1)]
        sort = {"cycle": "cycle_start", "area": "Managed Area", "stores": "store_count"}.get(params.get("sort"), "created_at")
        frame = frame.sort_values(sort, ascending=sort == "Managed Area", kind="stable")
    return frame, {"unavailable": unavailable}, choices


def managed_schedule_queue(engine, accounts, user_id, query, params):
    from datetime import date, timedelta

    from src.react_workflows import date_range, json_records, managed_workspace_frame

    start, end = date_range(params.get("start"), params.get("end"))
    today = date.today()
    start = start or today - timedelta(days=today.weekday())
    end = end or start + timedelta(days=6)
    if not 0 <= (end - start).days <= 370:
        raise ValueError("Choose an ordered date range up to one year.")
    frame, unavailable = managed_workspace_frame(engine, accounts, user_id, f"""
        select si.schedule_date, si.work_type, si.status, coalesce(t.team_name, '') as team,
               coalesce(e.full_name, '') as technician, s.store_number, s.city, s.state,
               si.sequence_number, si.completion_notes
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        left join teams t on t.id = si.team_id
        where si.schedule_date between :start and :end {CURRENT_SCHEDULE}
        order by si.schedule_date, si.work_type, si.sequence_number, si.id
    """, {"schedule_items", "schedules", "pmt_schedule_runs", "stores", "employees", "teams"}, {"start": start, "end": end})
    totals = {"completed": 0, "reschedule": 0, "areas": 0, "breakdown": [], "unavailable": unavailable}
    service = params.get("work_type")
    if service in {"Calibration", "Brand Enhancement"} and not params.get("format"):
        monday = today - timedelta(days=today.weekday())
        summary, missing = managed_workspace_frame(engine, accounts, user_id, f"""
            select count(*) filter (where schedule_date = :today and status in ('Scheduled','In Progress')) as today,
                   count(*) filter (where schedule_date between :monday and :sunday and status = 'Completed') as completed,
                   count(*) filter (where schedule_date between :monday and :sunday and status in ('Scheduled','In Progress')) as remaining,
                   count(*) filter (where status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Skipped','Cancelled')
                       or rain_delay or (original_schedule_date <> schedule_date and status <> 'Completed')) as delayed
            from schedule_items si where work_type = :service {CURRENT_SCHEDULE}
        """, {"schedule_items", "schedules", "pmt_schedule_runs"}, {"today": today, "monday": monday, "sunday": monday + timedelta(days=6), "service": service})
        totals["calibration" if service == "Calibration" else "brand"] = {
            key: int(summary[key].sum()) if not summary.empty else None
            for key in ("today", "completed", "remaining", "delayed")
        }
        totals["unavailable"] = sorted(set(unavailable) | set(missing))
    if frame.empty:
        return frame, totals, {}
    for field in ("work_type", "status"):
        if field == "status" and params.get(field) == "Scheduled or in progress":
            frame = frame[frame[field].isin(["Scheduled", "In Progress"])]
        elif params.get(field):
            frame = frame[frame[field].eq(params[field])]
    if query:
        frame = frame[frame.fillna("").astype(str).apply(
            lambda column: column.str.contains(query, case=False, regex=False)
        ).any(axis=1)]
    breakdown = frame.groupby(["Managed Area", "work_type", "status"], dropna=False).size().reset_index(name="Count")
    totals.update(completed=int(frame["status"].eq("Completed").sum()),
                  reschedule=int(frame["status"].eq("Needs Rescheduled").sum()),
                  areas=frame["Managed Area"].nunique(), breakdown=json_records(breakdown))
    return frame, totals, {}
