"""Workspace-scoped readers for the React application."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import PurePath
from io import BytesIO
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException

import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from src import equipment_reporting as metrics
from src import react_order_metrics as order_metrics
from src import react_equipment_roster as roster
from src import equipment_reporting_schedule as equipment_schedule
from src import equipment_reporting_store as equipment_storage
from src.build_info import build_identifier
from src.database import _quote_identifier
from src.exports import excel_bytes
from src.manager_rollup import _account_label, _rollup_manager_label
from src.pdf_reports import build_pdf_document
from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows


@contextmanager
def workspace_session(engine, schema):
    with Session(engine) as session:
        session.execute(text(f"SET LOCAL search_path TO {_quote_identifier(schema)}"))
        yield session


def managed_workspace_frame(engine, accounts, user_id, sql, required_tables, params=None, *, include_own=False, record_counts=None):
    areas = {int(account["id"]): account for account in accounts}
    frames, unavailable = [], []
    metadata = (
        ("Managed Email", "email"), ("Managed Position", "position_title"), ("Managed S Number", "s_number"),
        ("Managed City", "city"), ("Managed State", "state"),
    )
    for identifier, account in areas.items():
        if identifier == user_id and not include_own:
            continue
        label = _account_label(account)
        schema = "fp_" + (account["account_slug"] or "")
        with workspace_session(engine, schema) as session:
            tables = inspect(session.connection()).get_table_names(schema=schema)
            if not required_tables.issubset(tables):
                unavailable.append(label)
                continue
            result = session.execute(text(sql), params or {})
            frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        if record_counts is not None:
            # A successful empty query is different from an unavailable workspace.
            record_counts[identifier] = len(frame)
        if frame.empty:
            continue
        frame.insert(0, "Roll-Up Manager", _rollup_manager_label(account, user_id, areas))
        frame.insert(1, "Managed Area", label)
        for index, (heading, key) in enumerate(metadata, start=2):
            frame.insert(index, heading, account.get(key) or "")
        frames.append(frame)
    return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()), unavailable


def json_records(frame):
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def records(result):
    return [dict(row) for row in result.mappings()]


def published_runs(session):
    return records(session.execute(text("""
        select id, run_name, cycle_start, cycle_end, status, store_count, technician_count, created_at, schedule_mode
        from pmt_schedule_runs
        where lower(trim(status)) in ('published', 'snapshot', 'archived', 'historical')
        order by cycle_start desc, id desc
    """)))


SCHEDULE_FIELDS = {
    "schedule_date": "Date", "sequence_number": "Stop", "technician": "Technician",
    "store_number": "Store", "city": "City", "state": "State", "status": "Status",
    "miles_from_previous_stop": "Miles from previous stop",
}


def published_stops(session, run, start=None, end=None):
    from src.pmt_schedule_reader import distinguish_technicians, display_schedule_dates
    historical = run["status"].strip().lower() in {"snapshot", "archived", "historical"}
    # Never choose between archived visits by ranking today's assigned owner.
    result = get_current_active_pmt_schedule_rows(
        run["id"], start_date=start, end_date=end, include_completed=True, session=session, month_overlap=True,
        include_snapshot=historical, deduplicate=not historical,
    )
    result = display_schedule_dates(result, run.get("schedule_mode"))
    return distinguish_technicians(result).reindex(columns=[*SCHEDULE_FIELDS, "schedule_item_id", "employee_id", "latitude", "longitude"])


def saved_schedule_report(session, run, format_name, start=None, end=None, employee=None, checked=None, columns=None):
    from src.pmt_schedule_exports import pmt_schedule_workbook_bytes, render_pmt_schedule_pdf
    from src.pmt_schedule_reader import display_schedule_dates

    if checked is None:
        stops = get_current_active_pmt_schedule_rows(
            run["id"], employee_id=employee, start_date=start, end_date=end, include_completed=True, month_overlap=True,
            session=session, deduplicate=False,
            include_snapshot=run["status"].strip().lower() in {"snapshot", "archived", "historical"},
        )
    else:
        stops = checked
        if start or end:
            from src.pmt_schedule_reader import MONTH_ONLY_SUFFIX
            monthly = stops["schedule_source"].fillna("").str.endswith(MONTH_ONLY_SUFFIX) | (
                run.get("schedule_mode") == "Monthly store list only")
            days = pd.to_datetime(stops["schedule_date"])
            first = days.dt.to_period("M").dt.start_time
            last = days.dt.to_period("M").dt.end_time
            if start:
                stops = stops[days.mask(monthly, last) >= pd.Timestamp(start)]
            if end:
                stops = stops.loc[days.mask(monthly, first) <= pd.Timestamp(end)]
        if employee:
            stops = stops[stops["employee_id"] == employee]
    if stops.empty:
        return None
    stops = display_schedule_dates(stops, run.get("schedule_mode"))
    if format_name == "xlsx":
        return pmt_schedule_workbook_bytes(stops, saved_run=run, columns=columns)
    output = BytesIO()
    render_pmt_schedule_pdf(stops, output, run["run_name"], saved_run=True)
    return output.getvalue()


def schedule_download(frame, run, format_name):
    displayed = frame.reindex(columns=list(SCHEDULE_FIELDS)).rename(columns=SCHEDULE_FIELDS)
    # Source strings are literal cells, including names and store identifiers that begin with '='.
    displayed = displayed.map(lambda value: "'" + value if isinstance(value, str) and value.startswith("=") else value)
    if format_name == "xlsx":
        return excel_bytes(displayed)
    output = BytesIO()
    build_pdf_document(output, "Published PMT schedule · " + run["run_name"], displayed, max_rows=None)
    return output.getvalue()


def map_overview(session, category, query, page):
    """Include active stores not plottable on Leaflet, without sending full profiles."""
    params = {"category":category, "query":query.lower(), "offset":((page or 1)-1)*25,
              "page_size":25 if page is not None else None}
    source = """
        with locations as (
            select id, store_number, address, city, state, zip,
                   trim(coalesce(service_type, 'Standard')) = 'Standard' as serviced,
                   (latitude between -90 and 90 and longitude between -180 and 180) is not true as missing,
                   assigned_pmt_employee_id, assigned_calibration_team_id, assigned_brand_team_id,
                   strpos(lower(concat_ws(' ',store_number,store_name,address,city,state,zip)), :query)>0 as matches
            from stores where active is true
        ), selected as (
            select * from locations where matches and
                (:category='all' or (:category='missing' and missing) or (:category='outside' and not serviced))
        )
    """
    totals = session.execute(text(source + """
        select count(*) as active, count(*) filter(where serviced) as serviced,
               count(*) filter(where missing) as missing,
               count(assigned_pmt_employee_id) as pmt, count(assigned_brand_team_id) as bet,
               count(assigned_calibration_team_id) as calibration,
               (select count(*) from selected) as total from locations
    """), params).mappings().one()
    rows = records(session.execute(text(source + """
        select s.id,s.store_number,s.address,s.city,s.state,s.zip,s.updated_at,
               coalesce(s.service_type,'Standard') as service_type,l.missing,
               p.full_name as pmt, b.full_name as bet, c.full_name as calibration,
               pt.team_name as pmt_team,bt.team_name as bet_team,ct.team_name as calibration_team
        from (select * from selected order by store_number,id limit :page_size offset :offset) l
        join stores s on s.id=l.id
        left join employees p on p.id=s.assigned_pmt_employee_id
        left join employees b on b.id=s.assigned_brand_employee_id
        left join employees c on c.id=s.assigned_calibration_employee_id
        left join teams pt on pt.id=s.assigned_pmt_team_id
        left join teams bt on bt.id=s.assigned_brand_team_id
        left join teams ct on ct.id=s.assigned_calibration_team_id
        order by s.store_number,s.id
    """), params))
    return {**totals, "rows":rows}


def map_overlays(session):
    areas = records(session.execute(text("""
        select a.id, a.area_name, a.area_type, a.assignment_type, a.employee_id, a.team_id,
               a.color, a.geometry_json, a.updated_at, t.team_name, e.full_name as employee_name
        from map_areas a
        left join teams t on t.id = a.team_id
        left join employees e on e.id = a.employee_id
        where a.active = true order by a.area_type, a.area_name, a.id
    """)))
    for area in areas:
        try:
            area["geometry"] = json.loads(area.pop("geometry_json"))
        except (ValueError, TypeError):
            area["geometry"] = None
    stores = records(session.execute(text("""
        select s.id, s.store_number, s.store_name, s.address, s.city, s.state, s.zip, s.latitude, s.longitude, s.updated_at,
               coalesce(s.service_type, 'Standard') as service_type,
               trim(coalesce(s.service_type, 'Standard')) = 'Standard' as eligible,
               p.id as pmt_id, b.id as bet_id, c.id as calibration_id,
               p.full_name as pmt, b.full_name as bet, c.full_name as calibration,
               pt.id as pmt_team_id, pt.team_name as pmt_team,
               bt.id as bet_team_id, bt.team_name as bet_team,
               ct.id as calibration_team_id, ct.team_name as calibration_team
        from stores s
        left join employees p on p.id = s.assigned_pmt_employee_id
        left join employees b on b.id = s.assigned_brand_employee_id
        left join employees c on c.id = s.assigned_calibration_employee_id
        left join teams pt on pt.id = s.assigned_pmt_team_id
        left join teams bt on bt.id = s.assigned_brand_team_id
        left join teams ct on ct.id = s.assigned_calibration_team_id
        where s.active = true and s.latitude between -90 and 90 and s.longitude between -180 and 180
        order by s.store_number, s.id
    """)))
    from src import react_store_types
    react_store_types.annotate(session, stores)
    from src.react_bet_colors import bet_colors
    colors = bet_colors([a for a in areas if a["area_type"] == "Brand Enhancement"], stores)
    return {"areas": areas, "stores": stores, "betColors": colors}


def reporting_snapshots(session):
    if not inspect(session.connection()).has_table("equipment_reporting_snapshots"):
        return []
    return [
        {"id": snapshot.id, "cycle": snapshot.cycle, "date": snapshot.as_of,
         "scope": snapshot.scope_kind, "label": snapshot.scope_label, "work_orders": snapshot.row_count,
         "file": snapshot.filename, "imported_by": snapshot.imported_by, "imported_at": snapshot.imported_at}
        for snapshot in equipment_storage.snapshots(session) if snapshot.status == "Validated"
    ]


ORG_FILTERS = ("director", "rsm", "asm", "equipment")
ORDER_FIELDS = [*metrics.DETAIL_COLUMNS, "reported_technician"]


def _options(frame, column):
    return sorted(frame[column].dropna().unique().tolist(), key=str.casefold)


def equipment_reporting_data(session, snapshot):
    raw = equipment_storage.work_orders(session, snapshot["id"])
    raw["store"] = raw.store.map(lambda value: metrics.store_number(value) or value)
    config = equipment_storage.configuration(session)
    index = roster.directory_index(session, config)
    roles = roster.reporting_roles(index, raw["technician_key"].unique())
    prepared = metrics.prepared(raw, roles, config.get("assignee_classifications", {}))
    prepared["reported_technician"] = raw["technician"]
    return roster.reconcile(session, prepared, config, index=index)


def equipment_snapshot_comparison(session, previous, current, filters, *, detail=None, visits=None):
    before, _ = equipment_reporting_data(session, previous)
    after, config = equipment_reporting_data(session, current)
    original = (before, after)
    for key in ORG_FILTERS:
        if key in filters:
            before = before[before[key].eq(filters[key])]
            after = after[after[key].eq(filters[key])]
    choices = {key: _options(pd.concat([before[[key]], after[[key]]]), key) for key in ("technician", "status")}
    for key, value in filters.items():
        if key not in ORG_FILTERS:
            before = before[before[key].eq(value)]
            after = after[after[key].eq(value)]
    from src.equipment_changes import compare_work
    selected = (set(before.wo), set(after.wo)) if filters else None
    changes = compare_work(*original, current["cycle"], detail=detail, selected=selected, visits=visits)
    if detail is not None:
        return changes
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    result = metrics.snapshot_comparison(before, after, thresholds)
    result["changes"] = changes
    result["ranks"] = json_records(result["ranks"])
    result["filters"] = choices
    result["totals"] = json_records(pd.DataFrame([
        {"version": "Previous", "date": previous["date"], **metrics.totals(before).to_dict()},
        {"version": "Current", "date": current["date"], **metrics.totals(after).to_dict()},
    ]))
    return result


def equipment_status_totals(counts):
    eligible = sum(counts.get(status, 0) for status in metrics.ELIGIBLE)
    closed = counts.get(metrics.CLOSED, 0)
    return {"total": sum(counts.values()), "closed": closed, "eligible": eligible,
            "open": sum(counts.get(status, 0) for status in metrics.OPEN),
            "completion": closed / eligible if eligible else None}


def equipment_history(session, snapshots, current, filters):
    rows = [row for row in snapshots if (row["date"], row["id"]) <= (current["date"], current["id"])
            and all(current[key] == row[key] for key in ("cycle", "scope", "label"))]
    resolve = roster.resolver(session, equipment_storage.configuration(session)) if "technician" in filters else None
    counts = equipment_storage.snapshot_history_counts(session, [row["id"] for row in rows], filters, resolve=resolve)
    return [{"id": row["id"], "date": row["date"], **equipment_status_totals(counts[row["id"]])}
            for row in rows]


def dashboard_equipment(session, snapshot, filters, detailed):
    """Return only summaries. Keep expensive hierarchy and release analysis opt-in."""
    info = {key: snapshot[key] for key in ("id", "date", "cycle", "scope", "label")}
    if not detailed:
        counts = equipment_storage.snapshot_status_counts(session, snapshot["id"])
        return {"snapshot": info, "totals": equipment_status_totals(counts)}

    frame, config = equipment_reporting_data(session, snapshot)
    choices = {}
    for key in ORG_FILTERS:
        choices[key] = _options(frame, key)
        if key in filters:
            if filters[key] not in choices[key]:
                raise ValueError("Choose a reporting group in the selected snapshot.")
            frame = frame[frame[key].eq(filters[key])]
    totals = metrics.totals(frame)
    rankings = {}
    for field in (*ORG_FILTERS, "technician"):
        grouped = metrics.aggregate(frame, [field]).sort_values(["open", field], ascending=[False, True])
        rankings[field] = json_records(grouped[[field, "open", "closed", "eligible", "completion"]])
    cycle = snapshot["cycle"].replace("-H", " H")
    try:
        months = metrics.cycle_months(cycle)
    except ValueError:
        months = []
    released = []
    if months:
        # Parse each distinct dispatch label once. An unknown dispatch month stays out
        # of the month chart but still contributes to the selected population's totals.
        labels = {label: equipment_schedule.release_month(label, cycle) for label in frame["dispatched"].unique()}
        dated = frame.assign(month=frame["dispatched"].map(labels)).dropna(subset=["month"])
        for month, subset in dated.groupby("month"):
            stats = metrics.totals(subset)
            released.append({"month": month.isoformat()[:7], "closed": int(stats.closed), "open": int(stats.open),
                             "eligible": int(stats.eligible), "total": int(stats.total)})
    return {
        "snapshot": info, "filters": choices, "rankings": rankings, "released": released,
        "totals": json_records(pd.DataFrame([totals]))[0],
        "thresholds": metrics.configured_completion_thresholds(config),
    }


def _report_slice(page):
    """Page numbers originate in the API. Only internal report adapters pass None."""
    return slice(None) if page is None else slice((page - 1) * 25, page * 25)


def _equipment_orders(frame, cycle, release_months, release_month, technician, order_technician, order_scope, query, page, order_store):
    if release_month in release_months:
        if technician is not None:
            frame = frame[frame["technician"].eq(technician)]
        months = {value: equipment_schedule.release_month(value, cycle) for value in frame["dispatched"].unique()}
        dispatched_month = frame["dispatched"].map(months)
        frame = frame[dispatched_month.astype(str).eq(release_month)]
    elif release_month is not None:
        frame = frame.iloc[:0]
    # Register-only filters must leave the organizational totals and heatmap intact.
    if order_store:
        stores = [metrics.store_number(value) or value.strip() for value in str(order_store).split(",")]
        frame = frame[frame.store.isin(stores)]
    if order_technician:
        frame = frame[frame["technician"].eq(order_technician)]
    if order_scope == "open":
        frame = frame[frame["open"]]
    elif order_scope in ("eligible", "excluded"):
        frame = frame[frame["status"].isin(metrics.ELIGIBLE) == (order_scope == "eligible")]
    elif order_scope != "all":
        raise ValueError("Choose a valid equipment order scope.")
    if query:
        keys = ["wo", "store", "technician", "reported_technician", "equipment"]
        matches = frame[keys].fillna("").apply(lambda column: column.str.contains(query, case=False, regex=False))
        frame = frame[matches.any(axis=1)]
    lookup = frame.sort_values(["store", "wo"]).iloc[_report_slice(page)]
    return {"orders_total": len(frame), "orders": json_records(lookup[ORDER_FIELDS])}


def _release_evidence(plan, regional, aliases, selected_names=None):
    """Schedule months indicate expected evidence, never a dispatch date."""
    labels = dict(zip(regional.technician_key, regional.technician))
    expected = {}
    for stop in plan.itertuples():
        key = metrics.person_key(stop.scheduled_technician)
        if not key:
            continue
        name = labels.get(key, labels.get(aliases.get(key), stop.scheduled_technician))
        if selected_names is None or name in selected_names:
            expected.setdefault(name, set()).add(str(stop.scheduled_month)[:10])
    return {name: sorted(values) for name, values in expected.items()}


def _release_results(frame, cycle, expected):
    """Use the same evidence for the clickable overview and exported cells."""
    progress = equipment_schedule.released_monthly_progress(frame, cycle)
    invalid = {label for label in frame.dispatched.unique() if not equipment_schedule.release_month(label, cycle)}
    uncertain = set(frame.loc[frame.dispatched.isin(invalid), "technician"])
    reported = _options(frame[frame["is_person"]], "technician")
    people = dict.fromkeys([*reported, *progress.technician, *expected])
    covered = set(progress.release_month)
    matrix = {}
    for name in people:
        matrix[name] = {
            month.isoformat(): "No Reporting Data" if (
                month not in covered or name in uncertain or month.isoformat() in expected.get(name, ())
            ) else "Not Assigned"
            for month in metrics.cycle_months(cycle)
        }
    for row in progress.itertuples():
        matrix[row.technician][row.release_month.isoformat()] = (
            row.completion if pd.notna(row.completion) else "No eligible WOs"
        )
    return progress, reported, sorted(uncertain), matrix


def equipment_overview(session, snapshot, filters, query, page, release_month=None, technician=None,
                       *, order_technician=None, order_store=None, order_scope="all", profile="", orders_only=False, schedule_source=None):
    cycle = snapshot["cycle"].replace("-H", " H")
    try:
        release_months = [month.isoformat() for month in metrics.cycle_months(cycle)]
    except ValueError:
        release_months = []
    if orders_only:
        # Keep the register independent of hierarchy, metrics and benchmark work.
        fields = [*metrics.DETAIL_COLUMNS, "director", "rsm", "technician_key", "is_person"]
        frame = equipment_storage.work_orders(session, snapshot["id"], columns=fields)
        frame["store"] = frame.store.map(lambda value: metrics.store_number(value) or value)
        frame["reported_technician"] = frame.technician
        metrics.normalize_reporting_names(frame)
        frame, _ = roster.reconcile(session, frame, equipment_storage.configuration(session))
        frame["open"] = frame.status.isin(metrics.OPEN)
        for key in (*ORG_FILTERS, "status", "technician"):
            if key in filters:
                frame = frame[frame[key].eq(filters[key])]
        return _equipment_orders(frame, cycle, release_months, release_month, technician, order_technician, order_scope, query, page, order_store)
    frame, configuration = equipment_reporting_data(session, snapshot)
    regional_orders = frame
    profile_key = metrics.person_key(profile)
    matches = frame.loc[frame["asm_key"].eq(profile_key), "asm"].dropna().unique()
    my_team = matches[0] if profile_key and len(matches) == 1 else None
    baseline = frame
    for key in ("equipment", "status"):
        if key in filters:
            baseline = baseline[baseline[key].eq(filters[key])]
    thresholds = metrics.Thresholds(**{key: configuration[key] for key in ("heavy", "low", "gap") if key in configuration})
    hierarchy = baseline
    for key in ("director", "rsm"):
        if key in filters:
            hierarchy = hierarchy[hierarchy[key].eq(filters[key])]
    hierarchy_levels = {}
    for level, columns in (
        ("grand", []), ("directors", ["director"]), ("rsms", ["director", "rsm"]), ("asms", ["director", "rsm", "asm_key"]),
    ):
        rows = metrics.hierarchy_rows(hierarchy, columns)
        if level == "asms" and not rows.empty:
            names = hierarchy.drop_duplicates("asm_key").set_index("asm_key")["asm"]
            rows["asm"] = rows["asm_key"].map(names)
        hierarchy_levels[level] = json_records(rows)
    choices = {key: _options(frame, key) for key in ("equipment", "status")}
    for key in ("director", "rsm", "asm", "technician"):
        choices[key] = _options(frame, key)
        if key in filters:
            frame = frame[frame[key].eq(filters[key])]
    for key in ("equipment", "status"):
        if key in filters:
            frame = frame[frame[key].eq(filters[key])]
    totals = metrics.totals(frame)
    benchmark = metrics.benchmarks(baseline)
    groups = frame[["director", "rsm"]].drop_duplicates()
    director = filters.get("director", groups.iloc[0]["director"] if len(groups) == 1 else None)
    rsm = filters.get("rsm", groups.iloc[0]["rsm"] if len(groups) == 1 else None)
    comparison = {"Selected scope": totals}
    region = baseline[baseline["director"].eq(director)] if director is not None else baseline
    if rsm is not None:
        comparison["Director / RSM group"] = metrics.totals(region[region["rsm"].eq(rsm)])
    if director is not None:
        comparison["Director"] = metrics.totals(region)
    comparison["Authorized population"] = benchmark
    ranks = []
    if filters.get("asm") and not baseline.empty:
        ranking = metrics.comparison(baseline, baseline, ["asm_key"], thresholds)
        ranks = json_records(ranking[ranking["asm_key"].eq(metrics.person_key(filters["asm"]))])
    insight = None
    if (pd.notna(benchmark["workload"]) and benchmark["workload"] > 0 and pd.notna(totals["workload"])
            and pd.notna(totals["completion"]) and pd.notna(benchmark["completion"])):
        ratio = totals["workload"] / benchmark["workload"]
        gap = totals["completion"] - benchmark["completion"]
        insight = {"description": metrics.insight(ratio, gap, thresholds), "workload": float(ratio - 1), "points": float(100 * gap)}
    summaries = {key: json_records(metrics.aggregate(frame, [key]).sort_values("completion", ascending=False))
                 for key in (*ORG_FILTERS, "technician")}
    open_stores = frame[frame.open].groupby("store").wo.nunique().sort_values(ascending=False, kind="stable")
    filtered = frame
    expected = {}
    if release_months and schedule_source and schedule_source != "none":
        catalog = equipment_schedule_choices(session, cycle)
        if any(option["value"] == schedule_source for option in catalog[0]):
            _, _, plan = equipment_schedule_source(session, cycle, schedule_source, catalog=catalog)
            _, _, plan = equipment_schedule_scope(session, cycle, regional_orders, filters, plan)
            selected_names = set(filtered.technician) if "technician" in filters else None
            expected = _release_evidence(plan, regional_orders, configuration.get("aliases") or {}, selected_names)
    if release_months:
        progress, reported, undated, matrix = _release_results(filtered, cycle, expected)
    else:
        progress, reported, undated, matrix = pd.DataFrame(), _options(filtered[filtered.is_person], "technician"), [], {}
    return {
        "open_stores": int(len(open_stores)),
        "store_options": sorted(set(frame.store)),
        "open_leaders": [{"name":key, "total":int(value)} for key,value in open_stores.head(6).items()],
        "ambiguous_orders": int(frame.directory_state.eq("Ambiguous").sum()),
        "scheduled_evidence": expected, "release_matrix": matrix,
        "undated_assignees": undated,
        "thresholds": metrics.configured_completion_thresholds(configuration), "totals": json_records(pd.DataFrame([totals]))[0],
        "filters": choices, "summary": summaries,
        "population": {"technician_key": int(filtered["technician_key"].nunique()),
                       **{key: int(filtered[key].replace("", pd.NA).nunique()) for key in ("director", "rsm")}},
        "comparisons": json_records(pd.DataFrame([
            {"scope": label, **{key: row[key] for key in ("completion", "workload", "open_per_tech")}}
            for label, row in comparison.items()
        ])),
        "asm_rank": ranks[0] if ranks else None, "insight": insight,
        "hierarchy": hierarchy_levels,
        "my_team": my_team,
        "build": build_identifier(),
        "benchmarks": json_records(pd.DataFrame([benchmark]))[0],
        "criteria": {"heavy": thresholds.heavy, "low": thresholds.low, "gap": thresholds.gap},
        "release_months": release_months,
        "reported_people": reported,
        "released_progress": json_records(progress),
        **_equipment_orders(filtered, cycle, release_months, release_month, technician, order_technician, order_scope, query, page, order_store),
    }


def equipment_schedule_choices(session, cycle):
    runs = equipment_schedule.schedule_runs(session, cycle)
    reference_count = session.scalar(text("""
        select json_array_length(cast(rows as json)) from equipment_reporting_references
        where cycle = :cycle and kind = 'schedule' order by id desc limit 1
    """), {"cycle": cycle})
    sources = [{"value": str(run.id), "label": f"{run.run_name} · {run.status} · #{run.id} · {run.cycle_start:%b %Y}–{run.cycle_end:%b %Y}",
                "start": str(run.cycle_start), "end": str(run.cycle_end),
                "revised": str(run.updated_at or run.created_at or "")[:10], "stores": run.store_count,
                "technicians": run.technician_count} for run in runs]
    current = [run for run in runs if run.status.strip().casefold() in equipment_schedule.CURRENT_SCHEDULES]
    if len(current) > 1:
        sources.append({"value": "combined", "label": f"Combined current schedules · {len(current)} runs",
                        "runs": [run.id for run in current]})
    if reference_count:
        sources.append({"value": "reference", "label": "Imported schedule reference"})
    sources.append({"value": "none", "label": "No schedule selected"})
    return sources, runs


def equipment_schedule_source(session, cycle, source, *, catalog=None):
    sources, runs = catalog or equipment_schedule_choices(session, cycle)
    source = source or sources[0]["value"]
    if source not in {row["value"] for row in sources}:
        raise ValueError("That schedule source is unavailable in this reporting cycle.")
    _, labels = roster.directory(session)
    if source == "none":
        plan = equipment_schedule.reference_schedule([])
    elif source == "combined":
        current = [run for run in runs if run.status.strip().casefold() in equipment_schedule.CURRENT_SCHEDULES]
        plan = equipment_schedule.read_schedules(session, current, cycle, labels=labels)
    elif source == "reference":
        rows = equipment_storage.reference(session, cycle, "schedule")
        plan = equipment_schedule.reference_schedule(roster.schedule_reference(session, rows))
    else:
        run = next(run for run in runs if str(run.id) == source)
        plan = equipment_schedule.read_schedules(session, [run], cycle, labels=labels)
    return sources, source, plan


def equipment_technician_plan(plan, aliases, name):
    if not name:
        return plan
    keys = plan["scheduled_technician"].map(metrics.person_key)
    return plan[keys.map(lambda key: aliases.get(key, key)).eq(metrics.person_key(name))]


def equipment_schedule_scope(session, cycle, frame, filters, plan, *, coverage=None):
    team = frame
    org_filters = {key: filters[key] for key in ("director", "rsm", "asm") if key in filters}
    for key, value in org_filters.items():
        team = team[team[key].eq(value)]
    stores = set(team["store"])
    if org_filters:
        # A shared technician is evidence only for otherwise unlocated stores.
        # A known store in another area must not appear as missing here solely
        # because the same person works across multiple ASMs.
        known = set(frame["store"])
        if "director" not in org_filters:
            # The reference workbook has no Director field.
            references = equipment_storage.reference(session, cycle, "organization")
            known.update(ref["store"] for ref in references)
            stores.update(
                ref["store"] for ref in references
                if all(metrics.person_key(ref.get(key)) == metrics.person_key(value) for key, value in org_filters.items())
            )
        people = set(team.loc[team["is_person"], "technician_key"])
        others = frame.loc[~frame.index.isin(team.index)]
        shared = people.intersection(others.loc[others["is_person"], "technician_key"])
        assigned = plan["scheduled_technician"].map(metrics.person_key)
        unlocated = ~plan["store"].isin(known) & assigned.isin(people)
        inferred = unlocated & ~assigned.isin(shared)
        if coverage is not None:
            coverage["inferred_area_stores"] = int(inferred.sum())
            coverage["uncertain_area_stores"] = int((unlocated & ~inferred).sum())
        plan = plan[plan["store"].isin(stores) | inferred]
    return team, stores, plan


EQUIPMENT_COMPARISON_GROUPS = {
    "ASM": ["asm_key"], "RSM": ["rsm"], "Director / RSM Group": ["director", "rsm"],
    "Director": ["director"], "Technician": ["technician_key"],
}
EQUIPMENT_COMPARISON_SORTS = {
    "Highest completion": ("completion", False), "Lowest completion": ("completion", True),
    "Highest workload": ("workload", False), "Lowest workload": ("workload", True),
    "Most open work orders": ("open", False), "Average WOs per technician": ("workload", False),
}


def equipment_team(session, snapshot, filters, params, page):
    ranking_page = int(params.get("ranking_page", 1 if params.get("technician") else page or 1))
    if not 1 <= ranking_page <= 10000:
        raise ValueError("Choose a valid ranking page.")
    cycle = snapshot["cycle"].replace("-H", " H")
    regional, config = equipment_reporting_data(session, snapshot)
    sources, source, plan = equipment_schedule_source(session, cycle, params.get("source"))
    team, _, plan = equipment_schedule_scope(session, cycle, regional, filters, plan)
    plan = equipment_technician_plan(plan, config.get("aliases") or {}, params.get("overview_technician"))
    baseline = regional
    for key in ("equipment", "status"):
        if key in filters:
            team = team[team[key].eq(filters[key])]
            baseline = baseline[baseline[key].eq(filters[key])]
    populations = roster.POPULATIONS
    population = params.get("population", populations[0])
    views = ["All", "Highest workload", "Lowest completion", "Heavy workload",
             "Multiple ASM relationships", "No open work orders"]
    view = params.get("view", "All")
    ranks = {"Highest completion": ("completion", False), "Lowest completion": ("completion", True),
             "Most completed WOs": ("closed", False), "Most open WOs": ("open", False),
             "Highest workload": ("total", False)}
    rank = params.get("rank", "Highest completion")
    if population not in populations or view not in views or rank not in ranks:
        raise ValueError("Choose valid technician ranking filters.")
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    team_population = roster.ranking(team, population)
    table = metrics.technician_comparison(team_population, roster.ranking(baseline, population), thresholds)
    if view == "Heavy workload":
        table = table[table["workload_vs_region"].ge(thresholds.heavy - 1)]
    elif view == "Multiple ASM relationships":
        table = table[table["asm_relationships"].gt(1)]
    elif view == "No open work orders":
        table = table[table["open"].eq(0)]
    if view in {"Highest workload", "Lowest completion"} and not params.get("rank"):
        rank = view
    field, ascending = ranks[rank]
    table = table.sort_values([field, "technician"], ascending=[ascending, True], na_position="last")
    classified = team.groupby("assignee_class", as_index=False).agg(
        assignees=("technician_key", "nunique"), total_wos=("wo", "nunique"), open_wos=("open", "sum"), stores=("store", "nunique"),
    )
    staffing = team_population[team_population["staffing_contributor"]]
    workload = staffing.groupby("technician", as_index=False).agg(
        closed=("completed", "sum"), accepted=("accepted", "sum"), wip=("in_progress", "sum"),
    )
    workload = workload.assign(volume=workload[["closed", "accepted", "wip"]].sum(axis=1)).sort_values(
        ["volume", "technician"], ascending=[False, True]).drop(columns="volume")
    progress = equipment_schedule.scheduled_progress(plan, baseline[baseline["store"].isin(plan["store"])], config.get("aliases"))
    monthly = equipment_schedule.monthly_progress(progress)
    counts = monthly.groupby("scheduled_technician", as_index=False)[
        ["fully_complete", "partial", "not_started", "in_progress", "no_data"]
    ].sum()
    names = _options(team_population[team_population["is_person"]], "technician")
    review = team[team.is_person & team.directory_state.isin(["Ambiguous", "Unmatched"])]
    review = review.groupby(["technician", "directory_state"], as_index=False).agg(orders=("wo", "nunique"))
    selected = params.get("technician")
    mode = params.get("mode", "All")
    if mode not in {"All", "Open only", metrics.CLOSED, metrics.WIP} or (selected and selected not in names):
        raise ValueError("Choose a supported technician or work-order status.")
    detail = None
    if selected:
        individual = team_population[team_population["technician"].eq(selected)]
        totals = json_records(pd.DataFrame([metrics.totals(individual)]))[0]
        if mode == "Open only":
            individual = individual[individual["open"]]
        elif mode != "All":
            individual = individual[individual["status"].eq(mode)]
        if params.get("store"):
            number = metrics.store_number(params["store"])
            if not number:
                raise ValueError("Enter a store number.")
            individual = individual[individual["store"].eq(number)]
        tech_monthly = monthly[monthly["scheduled_technician"].map(metrics.person_key).eq(metrics.person_key(selected))]
        detail = {"totals": totals, "monthly": json_records(tech_monthly), "total": len(individual),
                  "rows": json_records(individual[ORDER_FIELDS].sort_values("wo").iloc[_report_slice(page)])}
    return {
        "sources": sources, "source": source, "populations": populations, "views": views, "ranks": list(ranks),
        "identity_review": json_records(review), "technicians": names, "classification": json_records(classified), "workload": json_records(workload),
        "scheduled": json_records(counts), "detail": detail, "total": len(table),
        "leaderboard": json_records(table.loc[table["completion"].notna(), ["technician_key", "technician", "completion", "open"]]),
        "ranked": json_records(table.iloc[_report_slice(ranking_page if page is not None else None)]),
    }


def equipment_performance(session, snapshot, profile, filters, params, page):
    from src.equipment_report_tables import DEFAULT_VENDORS, dispatch_analysis, vendor_analysis

    regional, config = equipment_reporting_data(session, snapshot)
    group = params.get("group", "ASM")
    sort = params.get("sort", "Highest completion")
    dimension = params.get("dimension", "asm")
    if (group not in EQUIPMENT_COMPARISON_GROUPS or sort not in EQUIPMENT_COMPARISON_SORTS
            or dimension not in {"technician", "asm", "rsm", "director"}):
        raise ValueError("Choose valid equipment comparison filters.")
    statuses = _options(regional, "status")
    baseline = regional
    for key in ("equipment", "status"):
        if key in filters:
            baseline = baseline[baseline[key].eq(filters[key])]
    own_groups = regional.loc[regional["asm_key"].eq(metrics.person_key(profile)), ["director", "rsm"]].drop_duplicates()
    populations = ["Entire uploaded reporting population", "Selected RSM", "Selected Director"]
    if group == "ASM":
        populations.insert(0, "All uploaded ASMs")
    if not own_groups.empty:
        populations.append("My RSM group")
    cohort = params.get("cohort") or populations[0]
    if cohort not in populations:
        raise ValueError("Choose a comparison population available to this snapshot.")
    benchmark_frame = baseline
    population = baseline
    if cohort == "All uploaded ASMs":
        population = baseline[~baseline["asm_key"].isin(metrics.UNNAMED_ASMS)]
    elif cohort == "My RSM group":
        population = baseline.merge(own_groups, on=["director", "rsm"], how="inner")
    elif cohort in {"Selected RSM", "Selected Director"}:
        keys = ("director", "rsm") if cohort == "Selected RSM" else ("director",)
        for key in keys:
            if key in filters:
                population = population[population[key].eq(filters[key])]
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    if group == "Technician":
        mode = params.get("roster") or roster.ACTIVE
        benchmark_frame = roster.ranking(baseline, mode)
        table = metrics.technician_comparison(roster.ranking(population, mode), benchmark_frame, thresholds)
        table["name"] = table["technician"]
    else:
        keys = EQUIPMENT_COMPARISON_GROUPS[group]
        table = metrics.comparison(population, baseline, keys, thresholds)
        if group == "ASM":
            names = baseline.drop_duplicates("asm_key").set_index("asm_key")["asm"]
            table["name"] = table["asm_key"].map(names)
            relationships = baseline[["asm_key", "director", "rsm"]].drop_duplicates().groupby("asm_key").size()
            table["management_group_count"] = table["asm_key"].map(relationships).fillna(0).astype(int)
            table["identity_review"] = table["management_group_count"].gt(1).map(
                {True: "Listed in multiple Director/RSM groups", False: ""},
            )
        elif len(keys) == 1:
            table["name"] = table[keys[0]]
        else:
            table["name"] = table["director"].str.cat(table["rsm"], sep=" · ")
    for name in ("accepted", "wip", "closed"):
        table[name + "_share"] = table[name].div(table["total"].where(table["total"].ne(0)))
    field, ascending = EQUIPMENT_COMPARISON_SORTS[sort]
    if group == "Technician" and sort in {"Highest workload", "Lowest workload"}:
        field = "eligible"
    table = table.sort_values([field, "name"], ascending=[ascending, True], na_position="last")
    scoped = baseline
    for key in ("director", "rsm", "asm"):
        if key in filters:
            scoped = scoped[scoped[key].eq(filters[key])]
    choices = {"vendor": _options(scoped, "vendor"), "dispatched": _options(scoped, "dispatched"), "status": statuses}
    for key in ("vendor", "dispatched"):
        if params.get(key):
            scoped = scoped[scoped[key].eq(params[key])]
    return {
        "rosters": roster.POPULATIONS, "groups": list(EQUIPMENT_COMPARISON_GROUPS), "populations": populations, "cohort": cohort,
        "sorts": list(EQUIPMENT_COMPARISON_SORTS), "choices": choices, "total": len(table),
        "benchmarks": json_records(pd.DataFrame([metrics.benchmarks(benchmark_frame)]))[0],
        "rows": json_records(table.iloc[_report_slice(page)]),
        "vendors": json_records(vendor_analysis(scoped, config.get("vendors", DEFAULT_VENDORS))),
        "dispatch": json_records(dispatch_analysis(scoped, dimension)),
    }


EQUIPMENT_POPULATIONS = (
    "Partially completed stores only", "All incomplete scheduled stores",
    "All outstanding work orders in reporting scope",
)
EQUIPMENT_MATRIX_MEASURES = (
    "Outstanding WO count", "Completed WO count", "Completion percentage", "Percentage remaining",
)
EQUIPMENT_TECH_SORTS = {
    "Most outstanding WOs": ("open", False),
    "Highest percentage outstanding": ("open_pct", False),
    "Lowest completion": ("completion", True),
    "Highest completion": ("completion", False),
}


def _overall_equipment(frame, plan, source):
    """All filtered WOs, including those outside the selected backlog subset."""
    overall = equipment_schedule.equipment_totals(frame)
    if source == "none":
        overall["scheduled_stores"] = "No schedule"
    else:
        scheduled = frame[frame.store.isin(plan.store)].groupby("equipment").store.nunique()
        overall["scheduled_stores"] = overall.equipment.map(scheduled).fillna(0).astype(int)
    return overall


def equipment_outstanding(session, snapshot, filters, params, page):
    from src.equipment_report_tables import columns, equipment_heatmap

    cycle = snapshot["cycle"].replace("-H", " H")
    sources, source, regional_plan = equipment_schedule_source(session, cycle, params.get("source"))
    regional, config = equipment_reporting_data(session, snapshot)
    team, _, plan = equipment_schedule_scope(session, cycle, regional, filters, regional_plan)
    plan = equipment_technician_plan(plan, config.get("aliases") or {}, params.get("overview_technician"))
    if params.get("overview_technician"):
        team = team[team["technician"].eq(params["overview_technician"])]
    baseline = regional
    for key in ("equipment", "status"):
        if key in filters:
            baseline = baseline[baseline[key].eq(filters[key])]
            team = team[team[key].eq(filters[key])]
    mode = params.get("population", EQUIPMENT_POPULATIONS[0])
    measure = params.get("measure", EQUIPMENT_MATRIX_MEASURES[0])
    sort = params.get("sort", next(iter(EQUIPMENT_TECH_SORTS)))
    if mode not in EQUIPMENT_POPULATIONS or measure not in EQUIPMENT_MATRIX_MEASURES or sort not in EQUIPMENT_TECH_SORTS:
        raise ValueError("Choose valid outstanding equipment filters.")
    progress = equipment_schedule.scheduled_progress(
        plan, baseline[baseline["store"].isin(plan["store"])], config.get("aliases"),
    )
    population = equipment_schedule.equipment_population(team, progress, mode)
    summary = equipment_schedule.equipment_totals(population)
    overall = _overall_equipment(team, plan, source)
    breakdown = equipment_schedule.equipment_breakdown(population)
    available = summary["equipment"].tolist()
    category = params.get("category") or (available[0] if available else None)
    if category is not None and category not in available:
        raise ValueError("Choose an equipment category in this reporting scope.")
    detail = breakdown[breakdown["equipment"].eq(category)].copy()
    open_count = int(detail["open"].sum())
    detail["team_backlog_share"] = detail["open"].div(open_count) if open_count else 0
    technician = params.get("technician")
    if technician and technician not in detail["technician"].tolist():
        raise ValueError("Choose a technician for the selected equipment category.")
    orders = population[population["open"] & population["equipment"].eq(category)]
    if technician:
        orders = orders[orders["technician"].eq(technician)]
    if params.get("q"):
        orders = orders[orders["wo"].str.contains(params["q"].strip(), case=False, regex=False)]
    stores = _options(orders, "store")
    order_table = columns(orders, ["store", "scheduled_month", "wo", "description", "equipment", "status",
                                  "priority", "technician", "reported_technician", "vendor"])
    matrix = equipment_heatmap(breakdown, summary, measure)
    field, ascending = EQUIPMENT_TECH_SORTS[sort]
    ranked = detail.sort_values(field, ascending=ascending, na_position="last", kind="stable")
    result = {
        "sources": sources, "source": source, "categories": available, "category": category,
        "populations": EQUIPMENT_POPULATIONS, "measures": EQUIPMENT_MATRIX_MEASURES, "sorts": list(EQUIPMENT_TECH_SORTS),
        "totals": json_records(pd.DataFrame([metrics.totals(population)]))[0], "equipment": json_records(summary), "overall_equipment": json_records(overall),
        "technicians": json_records(ranked),
        "matrix": {"columns": list(matrix.columns), "rows": json_records(matrix)},
        "orders": json_records(order_table.iloc[_report_slice(page)]), "total": len(order_table), "category_open": open_count,
        "stores": stores,
    }
    context = " · ".join((cycle, f"Data as of {snapshot['date']}", mode, category or "No category", *([technician] if technician else [])))
    tables = {"Team Equipment Totals": summary, "Outstanding Equipment by Technician": ranked,
              "Outstanding Work Orders": order_table}
    if len(population) < len(team):
        tables["Overall Equipment"] = overall
        context += " · Overall Equipment includes all reported stores in scope"
    return result, context, tables


def equipment_store_detail(session, snapshot, number, mode, source, filters=None):
    from src.equipment_report_tables import SCHEDULE_DETAIL, columns

    cycle = snapshot["cycle"].replace("-H", " H")
    number = metrics.store_number(number)
    if not number:
        raise ValueError("Enter a store number.")
    if mode not in {"all", "open", "closed"}:
        raise ValueError("Choose a supported work-order status.")
    sources, source, plan = equipment_schedule_source(session, cycle, source)
    frame, config = equipment_reporting_data(session, snapshot)
    records = frame[frame["store"].eq(number)]
    matches = plan[plan["store"].eq(number)]
    if records.empty and matches.empty:
        return None
    for key in ("equipment", "status"):
        if filters and filters.get(key):
            records = records[records[key].eq(filters[key])]
    locations = equipment_schedule.operational_stores(session, {number})
    if locations.empty:
        locations = matches
    location = json_records(locations[["address", "current_pmt"]].head(1))
    progress = equipment_schedule.scheduled_progress(matches, records, config.get("aliases"))
    totals = json_records(pd.DataFrame([metrics.totals(records)]))[0]
    if mode != "all":
        records = records[records["open" if mode == "open" else "completed"]]
    table = columns(records, [*ORDER_FIELDS, "rsm"]).sort_values("wo")
    return {
        "number": number, "location": location[0] if location else None, "totals": totals,
        "schedule": json_records(columns(progress, [*SCHEDULE_DETAIL, "other_assignee_wos"])),
        "sources": sources, "source": source,
    }, table


INCOMPLETE_EQUIPMENT_SORTS = {
    "Earliest month first": ("scheduled_month", True), "Most WOs remaining": ("open", False),
    "Fewest WOs remaining": ("open", True), "Highest completion": ("completion", False),
    "Lowest completion": ("completion", True),
}


def equipment_reference_review(session, snapshot, filters, page):
    cycle = snapshot["cycle"].replace("-H", " H")
    refs = equipment_storage.reference(session, cycle, "organization")
    if not refs:
        return {"has_reference": False, "rows": [], "total": 0}
    frame, _ = equipment_reporting_data(session, snapshot)
    for key, value in filters.items():
        frame = frame[frame[key].eq(value)]
    result = equipment_schedule.reference_discrepancies(frame, refs).sort_values(["store", "reference_pmt", "technician"])
    return {"has_reference": True, "total": len(result), "rows": json_records(result.iloc[_report_slice(page)])}


def equipment_incomplete(session, snapshot, filters, params, page):
    from src.equipment_report_tables import SCHEDULE_DETAIL, columns

    cycle = snapshot["cycle"].replace("-H", " H")
    sources, source, regional_plan = equipment_schedule_source(session, cycle, params.get("source"))
    regional, config = equipment_reporting_data(session, snapshot)
    scope, store_numbers, plan = equipment_schedule_scope(session, cycle, regional, filters, regional_plan)
    plan = equipment_technician_plan(plan, config.get("aliases") or {}, params.get("overview_technician"))
    baseline = regional
    for key in ("equipment", "status"):
        if key in filters:
            baseline = baseline[baseline[key].eq(filters[key])]
            scope = scope[scope[key].eq(filters[key])]
    mode = params.get("population", "Scheduled PMT stores")
    sort = params.get("sort", "Earliest month first")
    if mode not in {"Scheduled PMT stores", "All reported stores"} or sort not in INCOMPLETE_EQUIPMENT_SORTS:
        raise ValueError("Choose valid incomplete-store filters.")
    statuses = [equipment_schedule.COMPLETE, equipment_schedule.PARTIAL, equipment_schedule.STARTED,
                equipment_schedule.NOT_STARTED, equipment_schedule.MISSING, "Overdue incomplete"]
    month_choices = {}
    status = params.get("store_status") or ""
    month = params.get("month") or ""
    as_of_month = snapshot["date"].replace(day=1)
    if mode == "Scheduled PMT stores":
        selected = equipment_schedule.scheduled_progress(
            plan, baseline[baseline["store"].isin(plan["store"])], config.get("aliases"),
        )
        statuses += ["Work In Progress", "Only 1–3 WOs remaining", "Assignment discrepancies"]
        month_choices = {key: key for key in ("Prior months", "Current month", "Future months")}
        month_choices.update({value.isoformat(): value.strftime("%b %Y") for value in sorted(selected["scheduled_month"].unique())})
        fields = SCHEDULE_DETAIL
    else:
        operational = equipment_schedule.operational_stores(session, store_numbers)
        selected = equipment_schedule.reported_store_progress(scope, operational, regional_plan)
        selected["scheduled_technician"] = selected["current_pmt"].where(
            selected["current_pmt"].ne(""), selected["reported_technician"],
        )
        fields = ["scheduled_technician", "reported_technician", "scheduled_month", "store", "total", "eligible",
                  "closed", "open", "cancelled", "unknown", "completion", "completion_status", "assignment_mismatch"]
    if (status and status not in statuses) or (month and month not in month_choices):
        raise ValueError("Choose a valid store status or scheduled month.")
    technicians = _options(selected, "scheduled_technician")
    if params.get("technician"):
        selected = selected[selected["scheduled_technician"].eq(params["technician"])]
    if month == "Prior months":
        selected = selected[selected["scheduled_month"].lt(as_of_month)]
    elif month == "Current month":
        selected = selected[selected["scheduled_month"].eq(as_of_month)]
    elif month == "Future months":
        selected = selected[selected["scheduled_month"].gt(as_of_month)]
    elif month:
        selected = selected[selected["scheduled_month"].astype(str).eq(month)]
    if status == "Work In Progress":
        selected = selected[selected["wip"].gt(0)]
    elif status == "Only 1–3 WOs remaining":
        selected = selected[selected["open"].between(1, 3)]
    elif status == "Assignment discrepancies":
        selected = selected[selected["assignment_mismatch"]]
    elif status == "Overdue incomplete":
        prior = pd.to_datetime(selected["scheduled_month"]).lt(pd.Timestamp(as_of_month))
        selected = selected[selected["open"].gt(0) & prior]
    elif status:
        selected = selected[selected["completion_status"].eq(status)]
    if not status or mode == "All reported stores":
        selected = selected[~selected["completion_status"].eq(equipment_schedule.COMPLETE)]
    overdue = selected["open"].gt(0) & pd.to_datetime(selected["scheduled_month"]).lt(pd.Timestamp(as_of_month))
    field, ascending = INCOMPLETE_EQUIPMENT_SORTS[sort]
    selected = selected.sort_values([field, "store"], ascending=[ascending, True], na_position="last")
    by_tech = selected.groupby("scheduled_technician", as_index=False).agg(incomplete_stores=("store", "nunique"), open_wos=("open", "sum"))
    other_work = scope[scope["open"] & ~scope["store"].isin(plan["store"])]
    if params.get("overview_technician"):
        other_work = other_work[other_work["technician"].eq(params["overview_technician"])]
    unscheduled_stores = sorted(other_work["store"].unique().tolist())
    work_store = params.get("unscheduled_store")
    if work_store or params.get("all_unscheduled") == "1":
        work_rows = other_work[other_work["store"].eq(work_store)] if work_store else other_work
        work_rows = work_rows.sort_values(["store", "wo"])
        rows = json_records(columns(work_rows, ORDER_FIELDS).iloc[_report_slice(page)])
        total = len(work_rows)
    else:
        store_page = selected.iloc[_report_slice(page)]
        open_at_stores = baseline[baseline["open"] & baseline["store"].isin(store_page["store"])]
        summaries = open_at_stores.groupby("store")["equipment"].agg(lambda values: ", ".join(values.value_counts().head(4).index))
        rows = json_records(columns(store_page.assign(outstanding_equipment=store_page["store"].map(summaries)),
                                    [*fields, "outstanding_equipment"]))
        total = len(selected)
    return {
        "sources": sources, "source": source, "statuses": statuses, "sorts": list(INCOMPLETE_EQUIPMENT_SORTS),
        "store_choices": sorted(selected["store"].unique().tolist()),
        "scope_totals": json_records(pd.DataFrame([metrics.totals(scope)]))[0],
        "months": month_choices, "technicians": technicians, "unscheduled_stores": unscheduled_stores, "rows": rows,
        "total": total, "by_technician": json_records(by_tech.sort_values("open_wos", ascending=False)),
        "counts": {
            "Incomplete stores": len(selected),
            "Prior-month incomplete": int(overdue.sum()),
            "Partially complete": int(selected["completion_status"].eq(equipment_schedule.PARTIAL).sum()),
            "Not started": int(selected["completion_status"].eq(equipment_schedule.NOT_STARTED).sum()),
            "Only 1–3 WOs remaining": int(selected["open"].between(1, 3).sum()),
        },
    }


def equipment_report_revision(title, context, tables):
    digest = sha256(json.dumps([title, context]).encode())
    for name, table in tables.items():
        digest.update(json.dumps([name, list(table.columns), len(table)], default=str).encode())
        digest.update(pd.util.hash_pandas_object(table, index=False).values.tobytes())
    return digest.hexdigest()


def equipment_preview_page(name, table, page):
    from src.equipment_reporting_exports import label, present

    start = (page - 1) * 20
    if page < 1 or (page > 1 and start >= len(table)):
        raise ValueError("Choose a page in the selected section.")
    rows = json_records(table.iloc[start:start + 20])
    return {"title": name, "total": len(table), "columns": list(table.columns), "rows": rows,
            "labels": {key: label(key) for key in table.columns},
            "display": [{key: present(value, key) for key, value in row.items()} for row in rows]}


def equipment_report(session, snapshot, filters, params):
    from src.equipment_report_tables import TEMPLATES, report_tables

    # Retain the original team backlog and trend sheets alongside the newer
    # equipment totals and heatmap without changing the standalone templates.
    templates = dict(TEMPLATES)
    for title in ("Team Performance Report", "Individual Technician Action Report", "Monthly Schedule Progress Report"):
        templates[title] = [*templates[title], "Release Month Completion"]
    templates["Team Performance Report"].extend(["Outstanding Work Orders", "Equipment Trends"])

    cycle = snapshot["cycle"].replace("-H", " H")
    months = metrics.cycle_months(cycle)
    sources, source, regional_plan = equipment_schedule_source(session, cycle, params.get("source"))
    regional, config = equipment_reporting_data(session, snapshot)
    scoped, _, plan = equipment_schedule_scope(session, cycle, regional, filters, regional_plan)
    if params.get("overview_technician"):
        scoped = scoped[scoped["technician"].eq(params["overview_technician"])]
        plan = equipment_technician_plan(plan, config.get("aliases") or {}, params["overview_technician"])
    baseline = regional
    for key in ("equipment", "status"):
        if key in filters:
            baseline = baseline[baseline[key].eq(filters[key])]
            scoped = scoped[scoped[key].eq(filters[key])]
    choices = {key: _options(scoped, key) for key in ("asm", "rsm", "director")}
    # Include scheduled people without observations. Prefer the canonical report
    # label when a schedule alias and a reported name identify the same person.
    aliases = config.get("aliases") or {}
    people = {metrics.person_key(name): name for name in _options(scoped[scoped["is_person"]], "technician")}
    for name in _options(plan, "scheduled_technician"):
        key = metrics.person_key(name)
        if key:
            people.setdefault(aliases.get(key, key), name)
    choices["technicians"] = sorted(people.values(), key=str.casefold)
    sections = list(dict.fromkeys(section for group in templates.values() for section in group))
    options = {"templates": list(templates), "sections": [*sections, "All Work Orders", "Overall Equipment"], "rosters": roster.POPULATIONS,
               "sources": sources, "source": source, "choices": choices,
               "months": [month.isoformat() for month in months]}
    template = params.get("template")
    if template is None:
        return options, None
    if template not in templates:
        raise ValueError("Choose a supported equipment report template.")
    scope = params.get("scope", "Current filters")
    if template == "Regional Management Overview":
        scope = "Authorized comparison"
    elif template == "Individual Technician Action Report":
        scope = "Individual technician"
    mode = params.get("population", "Partially completed stores only")
    context = [cycle, f"Data as of {snapshot['date']}", scope,
               next(item["label"] for item in sources if item["value"] == source), f"Equipment population: {mode}"]
    if scope in {"Authorized comparison", "Individual store"}:
        scoped, plan = baseline, regional_plan
    progress = equipment_schedule.scheduled_progress(plan, baseline[baseline["store"].isin(plan["store"])], aliases)
    if scope in {"Individual technician", "Multiple technicians"}:
        names = set(params.getlist("technician"))
        if not names or (scope == "Individual technician" and len(names) != 1) or not names.issubset(choices["technicians"]):
            raise ValueError("Choose technicians in the current reporting scope.")
        scoped = scoped[scoped["technician"].isin(names)]
        keys = {aliases.get(metrics.person_key(name), metrics.person_key(name)) for name in names}
        progress = progress[progress["scheduled_key"].isin(keys)]
        context.append(", ".join(sorted(names)))
    elif scope in {"ASM", "RSM", "Director"}:
        key = scope.casefold()
        selected = params.get("dimension")
        if selected not in choices[key]:
            raise ValueError("Choose an organizational group in the current reporting scope.")
        scoped = scoped[scoped[key].eq(selected)]
        # Use the same schedule membership as Store Progress. A report-only
        # store list silently erased reference assignments with missing evidence.
        _, _, dimension_plan = equipment_schedule_scope(session, cycle, regional, {**filters, key: selected}, plan)
        progress = progress[progress["store"].isin(dimension_plan["store"])]
        context.append(selected)
    elif scope == "Individual store":
        selected = metrics.store_number(params.get("store"))
        if not selected:
            raise ValueError("Enter a store number.")
        scoped = baseline[baseline["store"].eq(selected)]
        progress = progress[progress["store"].eq(selected)]
        context.append(selected)
    elif scope == "Scheduled month":
        selected = params.get("month")
        if selected not in options["months"]:
            raise ValueError("Choose a month in this reporting cycle.")
        progress = progress[progress["scheduled_month"].astype(str).eq(selected)]
        scoped = baseline[baseline["store"].isin(progress["store"])]
        context.append(selected)
    elif scope not in {"Current filters", "Authorized comparison"}:
        raise ValueError("Choose a supported report scope.")
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    population = params.get("roster") or roster.ACTIVE
    ranking_frames = roster.ranking(scoped, population), roster.ranking(baseline, population)
    tables = report_tables(scoped, baseline, progress, cycle, thresholds, config, mode,
                           ranking_frames=ranking_frames, trends_follow_population=True)
    tables["Overall Equipment"] = _overall_equipment(scoped, progress, source)
    for name in ("WO Completion Matrix", "Store Completion Matrix"):
        tables[name] = tables[name].replace({"—":"Not Assigned", "Missing data":"No Reporting Data"})
    # The individual action template includes Monthly Progress without the
    # matrices. Carry the same missing-evidence label into those percentage cells.
    monthly = tables["Monthly Progress"]
    for column in ("Whole-store WO completion %", "Fully completed stores %"):
        if column in monthly:
            values = monthly[column]
            monthly[column] = values.astype(object).where(values.notna(), "No Reporting Data")
    stores = tables["Store Progress"]
    if "completion_status" in stores:
        stores["completion_status"] = stores["completion_status"].replace({equipment_schedule.MISSING: "No Reporting Data"})
    sections = list(dict.fromkeys(params.getlist("section"))) if template == "Custom Report" else templates[template]
    if "Release Month Completion" in sections:
        evidence = _release_evidence(progress, regional, aliases)
        _, _, _, matrix = _release_results(scoped, cycle, evidence)
        tables["Release Month Completion"] = pd.DataFrame([
            [name or "Unassigned", *(values[month.isoformat()] for month in months)]
            for name, values in matrix.items()
        ], columns=["technician", *(month.strftime("%b %Y") for month in months)])
        context.append("Release Month Completion uses Month Dispatched. WO Completion Matrix uses scheduled months.")
    if template in {"ASM Comparison Report", "RSM and Director Comparison Report"}:
        table = tables["Management Comparison"]
        asm_rows = table["comparison_level"].eq("ASM")
        tables["Management Comparison"] = table[asm_rows if template == "ASM Comparison Report" else ~asm_rows]
    if not sections or any(section not in tables for section in sections):
        raise ValueError("Choose valid report sections.")
    if template != "Custom Report" and "Team Outstanding Equipment PMs" in sections and mode != EQUIPMENT_POPULATIONS[-1]:
        sections = [*sections, "Overall Equipment"]
    if "Overall Equipment" in sections:
        context.append("Overall Equipment includes all reported stores in scope.")
    if "Outstanding Work Orders" in sections:
        context.append("Outstanding Work Orders includes all open orders in scope, including unscheduled stores.")
    if "Team Performance" in sections:
        context.append(f"Team rankings · {population}. Overall totals include all assignees.")
    selected = {name: tables[name] for name in sections}
    return options, (template, " · ".join(context), selected, not (scoped.empty and progress.empty))


def equipment_planned_progress(session, snapshot, filters, source, month, technician, page,
                               store_status=None, detail_kind="stores", priority=None, earliest=False, overview_technician=None):
    from src.equipment_report_tables import SCHEDULE_DETAIL

    cycle = snapshot["cycle"].replace("-H", " H")
    months = [month.isoformat() for month in metrics.cycle_months(cycle)]
    relative_months = {"Prior months": "lt", "Current month": "eq", "Future months": "gt"}
    if month and month not in months and month not in relative_months:
        raise ValueError("Choose a scheduled month in this reporting cycle.")
    sources, source, plan = equipment_schedule_source(session, cycle, source)
    regional_plan = plan
    frame, config = equipment_reporting_data(session, snapshot)
    area_coverage = {}
    team, stores, plan = equipment_schedule_scope(session, cycle, frame, filters, plan, coverage=area_coverage)
    aliases = config.get("aliases") or {}
    plan = equipment_technician_plan(plan, aliases, overview_technician)
    if detail_kind in {"reported", "unscheduled"}:
        for key in ("status", "equipment"):
            if key in filters:
                team = team[team[key].eq(filters[key])]
        if detail_kind == "unscheduled":
            if overview_technician:
                team = team[team["technician"].eq(overview_technician)]
            rows = metrics.aggregate(team[~team["store"].isin(plan["store"])], ["technician", "store"])
            rows = rows.sort_values(["technician", "store"])
            return {"rows": json_records(rows.iloc[_report_slice(page)]), "total": len(rows)}
        rows = equipment_schedule.reported_store_progress(
            team, equipment_schedule.operational_stores(session, stores, labels=roster.directory(session)[1]), regional_plan, config.get("aliases"),
        ).sort_values("store")
        return {"rows": json_records(rows.iloc[_report_slice(page)]), "total": len(rows),
                "pairs": int(team[["technician", "store"]].drop_duplicates().shape[0]),
                "matched": int(rows["scheduled_month"].notna().sum()),
                "mismatches": int(rows["assignment_mismatch"].sum()),
                "states": rows["completion_status"].value_counts().to_dict()}
    reporting_stores = set(team["store"])
    scheduled_stores = set(plan["store"])
    scheduled_people = {aliases.get(key, key) for key in plan["scheduled_technician"].map(metrics.person_key)}
    reporting_people = {aliases.get(key, key) for key in team.loc[team["is_person"], "technician_key"]}
    operational = equipment_schedule.operational_stores(session, stores, labels=roster.directory(session)[1])
    people = (set(plan["scheduled_technician"].dropna()) | (set(operational["current_pmt"].dropna()) - {""})
              | set(team.loc[team["staffing_contributor"], "technician"].dropna()))
    if overview_technician:
        target = metrics.person_key(overview_technician)
        people = {name for name in people if aliases.get(metrics.person_key(name), metrics.person_key(name)) == target}
        if not people:
            people = {overview_technician}
    reconciliation = equipment_schedule.technician_reconciliation(plan, team, operational, stores, aliases)
    for key in ("equipment", "status"):
        if key in filters:
            frame = frame[frame[key].eq(filters[key])]
    progress = equipment_schedule.scheduled_progress(plan, frame[frame["store"].isin(scheduled_stores)], aliases)
    monthly = equipment_schedule.monthly_progress(progress)
    earlier = equipment_schedule.earlier_incomplete(monthly)
    priorities = equipment_schedule.operational_priorities(progress, snapshot["date"].replace(day=1))
    if priority is not None and priority not in priorities:
        raise ValueError("Choose a valid operational priority.")
    trends = equipment_schedule.equipment_trends(
        equipment_schedule.action_orders(frame[frame["store"].isin(scheduled_stores)], progress, True),
    )
    detail = progress
    if priority:
        detail = detail[priorities[priority]]
    as_of = snapshot["date"].replace(day=1)
    if month in relative_months:
        detail = detail[getattr(detail["scheduled_month"], relative_months[month])(as_of)]
    elif month:
        detail = detail[detail["scheduled_month"].astype(str).eq(month)]
    if technician is not None:
        detail = detail[detail["scheduled_technician"].eq(technician)]
    if earliest:
        if earlier.empty:
            detail = detail.iloc[:0]
        else:
            first = earlier.set_index("technician")["earliest_month"]
            detail = detail[detail["scheduled_month"].eq(detail["scheduled_technician"].map(first)) & detail["open"].gt(0)]
    states = {state: int(detail["completion_status"].eq(state).sum()) for state in (
        equipment_schedule.COMPLETE, equipment_schedule.PARTIAL, equipment_schedule.NOT_STARTED,
        equipment_schedule.STARTED, equipment_schedule.MISSING,
    )}
    status_options = [equipment_schedule.COMPLETE, equipment_schedule.PARTIAL, equipment_schedule.NOT_STARTED,
                      equipment_schedule.STARTED, equipment_schedule.MISSING, "Only 1–3 WOs remaining",
                      "Assignment discrepancies", "Work In Progress", "Overdue incomplete"]
    if store_status is not None and store_status not in status_options:
        raise ValueError("Choose a valid scheduled store status.")
    fields = [*SCHEDULE_DETAIL, "other_assignee_wos"]
    if detail_kind == "orders":
        # Match the legacy drill-down: include open work at selected stores even
        # when the work order is reported under a different assignee.
        open_stores = detail.loc[detail["open"].gt(0), "store"]
        detail = frame.loc[frame["store"].isin(open_stores) & frame["open"]].sort_values(["store", "wo"])
        fields = ORDER_FIELDS
    elif store_status == "Only 1–3 WOs remaining":
        detail = detail[detail["open"].between(1, 3)]
    elif store_status == "Assignment discrepancies":
        detail = detail[detail["assignment_mismatch"]]
    elif store_status == "Work In Progress":
        detail = detail[detail["wip"].gt(0)]
    elif store_status == "Overdue incomplete":
        detail = detail[detail["open"].gt(0) & detail["scheduled_month"].lt(as_of)]
    elif store_status:
        detail = detail[detail["completion_status"].eq(store_status)]
    return {
        "sources": sources, "source": source, "months": months, "monthly": json_records(monthly),
        "earlier": json_records(earlier), "states": states, "applicable_pmts": sorted(people, key=str.casefold),
        "priorities": {label: int(mask.sum()) for label, mask in priorities.items()},
        "frequently_unfinished": trends.groupby("equipment")["open"].sum().nlargest(3).index.tolist() if not trends.empty else [],
        detail_kind: json_records(detail[fields].iloc[_report_slice(page)]), "total": len(detail),
        "store_statuses": status_options,
        "coverage": {
            **area_coverage,
            "scheduled_technicians": len(scheduled_people), "reporting_technicians": len(reporting_people),
            "matched_technicians": len(scheduled_people & reporting_people),
            "scheduled_stores": len(scheduled_stores), "matched_stores": len(scheduled_stores & reporting_stores),
            "unmatched_scheduled_stores": len(scheduled_stores - reporting_stores),
            "unscheduled_reporting_stores": len(reporting_stores - scheduled_stores),
        },
        "reconciliation": json_records(reconciliation),
    }


ORDER_EXACT = {"stores": "store_number", "categories": "category", "services": "line_of_service"}
ORDER_OPTIONS = ("presence", "date_quality", "created_month")
WORK_ORDER_FACETS = ("normalized_status", "pm_technician", "work_type_group", "priority")
WORK_ORDER_EXPORT_SIZE = 125000


def work_order_export_version(session, slug):
    # Bind successive downloads to the same workspace and snapshot, including same-count updates.
    return session.scalar(text("""
        select md5(concat_ws(':', workspace_key, count(*), max(id), max(updated_at),
                             sum(cast(cast(xmin as text) as bigint))))
          from pm_work_order_snapshots where workspace_key = :slug group by workspace_key
    """), {"slug": slug})


WORK_ORDER_SEARCH = ("store_number", "work_order_id", "category", "short_description")


def _work_order_frame_types(session, slug, source):
    """Use real typed rows for pandas inference without loading the full snapshot.

    Each database field has a single native type. Include both null and non-null
    examples when present, plus a timestamp pair that supplies a derived duration.
    """
    from src.work_order_detail import prepare_snapshot

    selectors = [
        f"min(id) filter (where {_quote_identifier(field)} is {test} null)"
        for field in source.values() for test in ("", "not")
    ]
    selectors.append("""min(id) filter (where actual_work_end - actual_work_start
                       between interval '0 seconds' and interval '24 hours')""")
    keys = session.execute(text(f"""
        select {', '.join(selectors)} from pm_work_order_snapshots where workspace_key = :slug
    """), {"slug": slug}).one()
    ids = sorted(set(keys) - {None})
    if not ids:
        return {}
    fields = ", ".join(f"{_quote_identifier(field)} as {_quote_identifier(name)}" for name, field in source.items())
    rows = records(session.execute(text(f"""
        select {fields} from pm_work_order_snapshots where workspace_key = :slug and id = any(:ids)
    """), {"slug": slug, "ids": ids}))
    if not rows:
        return {}
    return prepare_snapshot(pd.DataFrame(rows)).dtypes.astype(str).to_dict()


def work_order_schema_diagnostic(session, slug):
    from src.models import PMWorkOrderSnapshot
    from src.pm_work_order_analytics import snapshot_to_dict
    from src.work_order_detail import DETAIL_COLUMNS

    table = PMWorkOrderSnapshot.__tablename__
    schema = session.scalar(text("select current_schema()"))
    inspector = inspect(session.connection())
    actual = ({column["name"]: str(column["type"]) for column in inspector.get_columns(table, schema=schema)}
              if inspector.has_table(table, schema=schema) else {})
    aliases = {"status": "original_status", "created_at": "created_at_source"}
    source = {name: aliases.get(name, name) for name in snapshot_to_dict(PMWorkOrderSnapshot())}
    columns = [(name, actual[field]) for name, field in source.items() if field in actual]
    if "work_type" in actual:
        columns.append(("work_type_group", "Derived text"))
    if {"actual_work_duration_minutes", "actual_work_start", "actual_work_end"} <= actual.keys():
        columns.extend([("duration_minutes_display", "Derived minutes"), ("duration_display", "Derived text")])
    required = {"work_order_id", "store_number", "status", "normalized_status"}
    count = session.scalar(text("select count(*) from pm_work_order_snapshots where workspace_key = :slug"),
                           {"slug": slug}) if "workspace_key" in actual else None
    names = pd.Index([name for name, _ in columns])
    frame_types = {}
    if count and {"id", *source.values()} <= actual.keys():
        frame_types = _work_order_frame_types(session, slug, source)
    return {"total": count, "columns": [{"column": name, "type": dtype, "report_type": frame_types.get(name)}
                                        for name, dtype in columns],
            "duplicate_columns": names[names.duplicated()].tolist(),
            "missing_required": sorted(required - set(names)),
            "missing_optional": [name for name in DETAIL_COLUMNS if name not in required and name not in names]}


def work_order_import(session, slug, actor, filename, payload, params):
    from src import pm_work_order_analytics as orders

    if PurePath(filename).suffix.lower() != ".xlsx":
        raise ValueError("Choose an XLSX work-order export.")
    try:
        book = metrics.workbook(payload)
        try:
            sheets = book.sheetnames
        finally:
            book.close()
        sheet = params.get("sheet") or sheets[0]
        if sheet not in sheets:
            raise ValueError("Choose a worksheet in this workbook.")
        incoming = orders.read_upload_dataframe(payload, sheet)
    except (OSError, KeyError, IndexError, SyntaxError, EOFError, TypeError, BadZipFile, InvalidFileException, ParseError) as error:
        raise ValueError("The work-order workbook could not be read.") from error
    columns = incoming.columns.astype(str).tolist()
    incoming.columns = columns
    mapping, ambiguous = orders.detect_column_mapping(columns)
    if params.get("mapping") is not None:
        mapping = json.loads(params["mapping"])
        if (not isinstance(mapping, dict) or not mapping.keys() <= set(orders.NORMALIZED_FIELDS)
                or any(not isinstance(value, str) or (value and value not in columns) for value in mapping.values())):
            raise ValueError("Choose valid worksheet columns for the import mapping.")
    if params.get("confirm") == "true" and session.get_bind().dialect.name == "postgresql":
        # Keep the reviewed duration bounds stable through the importer’s second read.
        session.execute(text("set local lock_timeout = '2s'"))
        orders.lock_work_order_import(session, slug)
        session.execute(text("lock table pm_work_order_duration_rules in share mode"))
    rules = orders.duration_rules(session, slug)
    normalized = orders.apply_duration_rules(order_metrics.normalize(incoming, mapping), rules)
    validation = orders.validate_normalized(normalized, mapping, ambiguous)
    validation["missing_stores"] = int(normalized.store_number.eq("").sum())
    previous = orders.latest_upload_run(session, slug)
    previous_id = previous.id if previous else None
    metadata = json.dumps([slug, filename, sheet, mapping, rules, previous_id], sort_keys=True).encode()
    digest = sha256(metadata + b"\0" + payload).hexdigest()
    ids = normalized["work_order_id"]
    duplicates = normalized[ids.ne("") & ids.duplicated(keep=False)]
    if params.get("format") == "duplicates":
        if digest != params.get("digest"):
            raise ValueError("Validate this workbook, worksheet, and mapping before exporting.")
        columns = ["source_row_number", "work_order_id", "record_number", "store_number", "status",
                   "short_description", "pm_technician"]
        rows = (dict(zip(columns, row)) for row in duplicates[columns].itertuples(index=False, name=None))
        return work_order_workbook(columns, rows)
    if params.get("confirm") == "true":
        if digest != params.get("digest") or not validation["can_import"]:
            raise ValueError("Validate this workbook again. The file, mapping, duration rules or latest upload may have changed.")
        return orders.import_work_order_snapshot(session, slug, actor, normalized, filename, payload, sheet,
                                                compare_uploads=order_metrics.compare_uploads)
    preview_fields = ["work_order_id", "record_number", "store_number", "created_at", "status", "normalized_status",
                      "category", "subcategory", "line_of_service", "work_type", "pm_technician", "closed_by",
                      "actual_work_duration_minutes", "duration_status"]
    return {"sheets": sheets, "sheet": sheet, "columns": columns, "mapping": mapping,
            "previous_upload": previous_id,
            "same_worksheet": bool(previous and previous.worksheet_name == sheet
                                   and previous.file_hash == sha256(payload).hexdigest()),
            "fields": [{"key": key, "label": orders.FIELD_LABELS.get(key, key)} for key in orders.NORMALIZED_FIELDS],
            "validation": validation, "digest": digest, "rows": json_records(normalized[preview_fields].head(50)),
            "duplicate_preview_count": len(duplicates),
            "duplicates": json_records(duplicates[["source_row_number", "short_description", *preview_fields]].head(100))}


def work_order_page(session, ordered, params):
    from src.work_order_detail import format_minutes

    rows = records(session.execute(text(ordered + " limit :size offset :offset"), params))
    for row in rows:
        row["duration_minutes_display"] = order_metrics.display_minutes(row)
        row["duration_display"] = format_minutes(row["duration_minutes_display"])
    return rows


def work_order_register(session, workspace_slug, query, page, filters=None, export=False):

    filters = filters or {}
    size = int(filters.get("size", 25))
    if size not in {25, 50, 100, 250}:
        raise ValueError("Invalid page size.")
    first, last = date_range(filters.get("created_start"), filters.get("created_end"))
    params = {"key": workspace_slug, "query": query, "offset": ((page or 1) - 1) * size, "size": size if page is not None else None}
    # Apply the same rules as the preview, without rewriting historical rows.
    # Some older imports have only the normalized value.
    cases = []
    for index, (label, pattern) in enumerate(order_metrics.STATUS_RULES):
        params[f"terms_{index}"] = f"(^|[^a-z])({pattern})([^a-z]|$)"
        params[f"label_{index}"] = label
        cases.append(f"when source_label ~ :terms_{index} then :label_{index}")
    scoped = f"""
        with scoped as (
            select id, trim(work_order_id) as work_order_id,
                   case when trim(store_number) ~ '^[0-9]+([.]0+)?$'
                        then coalesce(nullif(ltrim(split_part(trim(store_number), '.', 1), '0'), ''), '0')
                        else upper(trim(coalesce(store_number, ''))) end as store_number,
                   trim(record_number) as record_number, location, assigned_to,
                   case when original_status is null then coalesce(nullif(trim(normalized_status), ''), 'Other')
                        {' '.join(cases)} else 'Other' end as normalized_status,
                   coalesce(nullif(trim(pm_technician), ''), 'Unassigned') as pm_technician,
                   coalesce(nullif(trim(priority), ''), 'Blank') as priority,
                   case when lower(coalesce(work_type, '')) like '%corrective%' then 'Corrective'
                        when lower(coalesce(work_type, '')) like '%planned%'
                          or lower(coalesce(work_type, '')) like '%maintenance%'
                          or lower(trim(coalesce(work_type, ''))) = 'pm' then 'Planned Maintenance'
                        else 'Other' end as work_type_group,
                   trim(work_type) as work_type, trim(category) as category, trim(subcategory) as subcategory,
                   trim(line_of_service) as line_of_service, short_description, trim(original_status) as original_status,
                   created_at_source, duration_status, expected_min_minutes, expected_max_minutes,
                   actual_work_duration_minutes, actual_work_start, actual_work_end,
                   additional_comments, close_notes, work_notes, closed_by, present_in_latest_upload,
                   first_seen_at, last_seen_at
            from pm_work_order_snapshots
            cross join lateral (select regexp_replace(lower(original_status), '[[:space:]]+', ' ', 'g') as source_label) labels
            where workspace_key = :key
        )
    """
    conditions = []
    if query:
        conditions.append("strpos(lower(concat_ws(' ', work_order_id, store_number, assigned_to, short_description)), lower(:query)) > 0")
    for key in WORK_ORDER_FACETS:
        if filters.get(key):
            conditions.append(f"{key} = any(:{key})")
            params[key] = filters[key]
    for key in WORK_ORDER_SEARCH:
        if filters.get(key):
            value = filters[key]
            params[key] = value
            field = "concat_ws(' ', short_description, additional_comments, close_notes, work_notes)" if key == "short_description" else key
            conditions.append(f"strpos(lower(coalesce({field}, '')), lower(:{key})) > 0")
    for key, column in ORDER_EXACT.items():
        if filters.get(key):
            conditions.append(f"{column} = any(:{key})")
            params[key] = filters[key]
            if key == "stores":
                params[key] = [metrics.store_number(v) or v.strip().upper() for v in filters[key] if v.strip()]
    if filters.get("presence") in ("latest","retained"):
        conditions.append("present_in_latest_upload" if filters["presence"] == "latest" else "not present_in_latest_upload")
    if filters.get("date_quality") == "undated":
        conditions.append("created_at_source is null")
    if filters.get("created_month"):
        params["created_month"] = filters["created_month"]
        conditions.append("to_char(created_at_source,'YYYY-MM') = :created_month")
    if first:
        conditions.append("created_at_source >= :first")
        params["first"] = first
    if last:
        conditions.append("created_at_source < cast(:last as date) + interval '1 day'")
        params["last"] = last
    if filters.get("analysis_mode") in {"Planned Maintenance", "Corrective"}:
        conditions.append("work_type_group = :analysis_mode")
        params["analysis_mode"] = filters["analysis_mode"]
    if filters.get("analysis") == "cancellations":
        conditions.append("normalized_status = 'Canceled'")
        if filters.get("analysis_technician"):
            conditions.append("strpos(lower(pm_technician), lower(:analysis_technician)) > 0")
            params["analysis_technician"] = filters["analysis_technician"]
        for key in WORK_ORDER_SEARCH:
            if filters.get("cancel_" + key):
                value = filters["cancel_" + key]
                field = "concat_ws(' ', short_description, additional_comments, close_notes, work_notes)" if key == "short_description" else key
                conditions.append(f"strpos(lower(coalesce({field}, '')), lower(:cancel_{key})) > 0")
                params["cancel_" + key] = value
    base = "from scoped" + (" where " + " and ".join(conditions) if conditions else "")
    analysis = filters.get("analysis")
    summary_start = (filters.get("summary_page", 1) - 1) * 100
    category_key = "coalesce(nullif(trim(category), ''), 'Blank')"
    subcategory_key = "coalesce(nullif(trim(subcategory), ''), 'Blank')"
    service_key = "coalesce(nullif(trim(line_of_service), ''), 'Blank')"
    category = filters.get("analysis_category")
    subcategory = filters.get("analysis_subcategory")
    if analysis == "category":
        category_base = base
        breakdown = {}
        for name, expression, scope, bindings in [
            ("categories", category_key, base, params),
            ("subcategories", subcategory_key, base + (" and " if conditions else " where ") + f"{category_key} = :analysis_category",
             {**params, "analysis_category": category}),
        ]:
            if name == "subcategories" and not category:
                breakdown[name] = []
                continue
            breakdown[name] = records(session.execute(text(
                f"{scoped} select {expression} as name, normalized_status as status, count(*) as total {scope} group by 1, 2 order by 1, 2"
            ), bindings))
        if category:
            base += (" and " if conditions else " where ") + f"{category_key} = :analysis_category"
            params["analysis_category"] = category
            if subcategory:
                base += f" and {subcategory_key} = :analysis_subcategory"
                params["analysis_subcategory"] = subcategory
        if export is None:
            breakdown["services"] = records(session.execute(text(f"""
                {scoped} select {service_key} as name, normalized_status as status, count(*) as total
                {base} group by 1, 2 order by 1, 2
            """), params)) if category else []
            params["summary_start"] = summary_start
            params["summary_size"] = 100 if page is not None else None
            summary = records(session.execute(text(f"""
                {scoped} select {category_key} as category, {subcategory_key} as subcategory, {service_key} as service,
                    work_type_group, count(*) over () as group_total, count(*) as total, count(distinct pm_technician) as technicians,
                    count(*) filter (where normalized_status = 'Completed') as completed,
                    count(*) filter (where normalized_status = 'Canceled') as canceled,
                    count(*) filter (where normalized_status = 'Open') as open,
                    count(*) filter (where normalized_status = 'In Progress') as in_progress
                {category_base} group by 1, 2, 3, 4 order by total desc, 1, 2, 3, 4 limit :summary_size offset :summary_start
            """), params))
            breakdown["summary_total"] = summary[0]["group_total"] if summary else 0
            for row in summary:
                del row["group_total"]
            breakdown["summary"] = summary
            count = session.scalar(text(f"{scoped} select count(*) {base}"), params)
            ordered = f"{scoped} select * {base} order by created_at_source desc nulls last, id desc"
            rows = work_order_page(session, ordered, params)
            for row in rows:
                row.update(category_labels(row))
            return {**breakdown, "total": count, "rows": rows}
    ordered = f"{scoped} select * {base} order by created_at_source desc nulls last, id desc"
    if analysis == "technician":
        return work_order_technician_analysis(session, scoped, base, ordered, params, filters, export)
    if analysis == "duration":
        counts_sql = f"{scoped} select coalesce(duration_status, 'Unknown') as status, count(*) as total {base} group by 1 order by 1"
        if export is None:
            counts = records(session.execute(text(counts_sql), params))
        base += (" and " if conditions else " where ") + "duration_status in ('Below Expected Range', 'Above Expected Range')"
        ordered = f"{scoped} select * {base} order by created_at_source desc nulls last, id desc"
        if export is None:
            rows = work_order_page(session, ordered, params)
            total = sum(row["total"] for row in counts if row["status"] in {"Below Expected Range", "Above Expected Range"})
            return {"counts": counts, "rows": rows, "total": total}
    if analysis == "cancellations" and export != "xlsx":
        threshold = int(filters.get("repeat_threshold", 3))
        if not 1 <= threshold <= 20:
            raise ValueError("Choose a repeat cancellation threshold from 1 to 20.")
        summary_sql = f"""
            {scoped} select store_number, count(*) as canceled_count,
                array_to_string((array_agg(distinct pm_technician order by pm_technician))[1:5], ', ') as technicians_involved,
                min(created_at_source) as oldest_created, max(created_at_source) as newest_created,
                array_to_string((array_agg(work_order_id order by created_at_source desc nulls last, id desc))[1:10], ', ') as work_orders
                {base} group by store_number order by canceled_count desc, store_number
        """
        summary = records(session.execute(text(summary_sql), params))
        repeats = [row for row in summary if row["store_number"] and row["canceled_count"] >= threshold]
        if export == "repeats":
            return work_order_workbook(("store_number", "Canceled Count"),
                                       ({"store_number": row["store_number"], "Canceled Count": row["canceled_count"]} for row in repeats))
        rows = work_order_page(session, ordered, params)
        repeat_start = (filters.get("repeat_page", 1) - 1) * 30
        return {"summary": summary[summary_start:summary_start + 100] if page is not None else summary, "summary_total": len(summary),
                "repeats": repeats[repeat_start:repeat_start + 30] if page is not None else repeats, "repeat_total": len(repeats),
                "rows": rows, "total": sum(row["canceled_count"] for row in summary)}
    diagnostics_sql = scoped + """
        select original_status as status, normalized_status, count(*) as "Count"
        from scoped group by 1, 2 order by 3 desc, 1, 2
    """
    if export == "diagnostics":
        rows = session.execute(text(diagnostics_sql), params).mappings()
        return work_order_workbook(("status", "normalized_status", "Count"), rows)
    if export:
        count = session.scalar(text(f"{scoped} select count(*) {base}"), params)
        part = filters.get("export_part")
        if part is not None:
            if part < 1 or part > (count + WORK_ORDER_EXPORT_SIZE - 1) // WORK_ORDER_EXPORT_SIZE:
                raise ValueError("Choose an available workbook part.")
            if filters.get("export_version") != work_order_export_version(session, workspace_slug):
                raise ValueError("The work order snapshot changed. Refresh and download all parts again.")
            params.update(part_size=WORK_ORDER_EXPORT_SIZE, part_offset=(part - 1) * WORK_ORDER_EXPORT_SIZE)
            ordered += " limit :part_size offset :part_offset"
        elif count > WORK_ORDER_EXPORT_SIZE:
            raise ValueError("Download the numbered workbooks for this selection.")
        result = session.execute(text(ordered).execution_options(yield_per=1000), params)
        with result:
            return work_order_detail_workbook(result.mappings(), category=analysis == "category")
    facet_columns = ", ".join(f"array_agg(distinct {key} order by {key}) as {key}" for key in WORK_ORDER_FACETS)
    facet_row = session.execute(text(f"{scoped} select {facet_columns} from scoped"), params).mappings().one()
    facets = {key: facet_row[key] or [] for key in WORK_ORDER_FACETS}
    rows = work_order_page(session, ordered, params)
    work_types = records(session.execute(text(f"""
        {scoped} select pm_technician, work_type_group, count(*) as total {base}
        group by 1, 2 order by 1, 2
    """), params))
    snapshot_statuses = records(session.execute(text(scoped + """
        select normalized_status as status, count(*) as total
        from scoped group by 1 order by total desc, status
    """), params))
    counts = records(session.execute(text(scoped + f"""
        select normalized_status as status, count(*) as total {base}
        group by 1 order by total desc, status
    """), params)) if conditions else snapshot_statuses
    overview = records(session.execute(text(scoped + """
        select count(*) as total,
            count(*) filter (where duration_status in ('Below Expected Range','Above Expected Range')) as duration_flags
        from scoped
    """), params))[0]
    overview["closed_latest"] = session.scalar(text("""
        select count(*) from pm_work_order_change_events where workspace_key = :key and event_type = 'NEWLY_COMPLETED'
        and upload_run_id = (select id from pm_work_order_upload_runs where workspace_key = :key
                            order by uploaded_at desc, id desc limit 1)
    """), params)
    latest = records(session.execute(text("""
        select id,uploaded_at,original_filename,row_count,work_order_count,validation_status
        from pm_work_order_upload_runs where workspace_key=:key order by uploaded_at desc,id desc limit 1
    """),params))
    return {"rows": rows, "total": sum(row["total"] for row in counts), "statuses": counts,
            "selection": order_metrics.breakdown(session, scoped, base, params),
            "latest": latest[0] if latest else None,
            "snapshot_statuses": snapshot_statuses, "facets": facets, "page_size": size,
            "work_types": work_types, "overview": overview,
            "diagnostics": records(session.execute(text(diagnostics_sql + " limit 100"), params))}


def work_order_technician_analysis(session, scoped, base, ordered, params, filters, export):
    from src.work_order_detail import format_minutes, technician_summary

    choices = list(session.scalars(text(f"{scoped} select distinct pm_technician from scoped order by 1"), params))
    technician = filters.get("analysis_technician")
    if technician:
        base += (" and " if " where " in base else " where ") + "pm_technician = :analysis_technician"
        params = {**params, "analysis_technician": technician}
        ordered = f"{scoped} select * {base} order by created_at_source desc nulls last, id desc"
    fields = ("work_order_id", "pm_technician", "normalized_status", "work_type_group", "duration_status",
              "actual_work_duration_minutes", "actual_work_start", "actual_work_end")
    result = session.execute(text(f"{scoped} select {', '.join(fields)} {base}"), params)
    frame = pd.DataFrame(result.mappings().all(), columns=fields)
    frame["duration_minutes_display"] = (
        frame.apply(order_metrics.display_minutes, axis=1) if not frame.empty else pd.Series(dtype=float)
    )
    summary = technician_summary(frame, formatter=format_minutes).sort_values(["total", "pm_technician"], ascending=[False, True])
    if export:
        # Convert NaN to empty Excel cells while preserving numeric durations.
        rows = summary.astype(object).where(summary.notna(), None).to_dict("records")
        return work_order_workbook(summary.columns.tolist(), rows)
    page = work_order_page(session, ordered, params)
    outcomes = frame.groupby(["pm_technician", "normalized_status"]).size().reset_index(name="count")
    return {"choices": choices, "total": len(frame), "rows": page, "summary": json_records(summary),
            "outcomes": json_records(outcomes)}


def category_labels(row):
    return {key: (row[key] or "").strip() or "Blank" for key in ("category", "subcategory", "line_of_service")}


def work_order_detail_workbook(rows, *, category=False):
    from src.work_order_detail import DETAIL_COLUMNS, format_minutes

    def format_row(row):
        return dict(row, **(category_labels(row) if category else {}),
                    status=row["original_status"], created_at=row["created_at_source"],
                    duration_display=format_minutes(order_metrics.display_minutes(row)))

    return work_order_workbook(DETAIL_COLUMNS, (format_row(row) for row in rows))


def work_order_history(session, slug, page, export=False):
    columns = ("id", "uploaded_at", "uploaded_by", "original_filename", "worksheet_name", "row_count",
               "work_order_count", "new_count", "changed_count", "newly_closed_count", "newly_canceled_count",
               "validation_status", "notes")
    table = "from pm_work_order_upload_runs where workspace_key = :slug"
    sql = f"select {', '.join(columns)} {table} order by uploaded_at desc, id desc"
    if export:
        result = session.execute(text(sql).execution_options(yield_per=1000), {"slug": slug})
        with result:
            return work_order_workbook(columns, result.mappings())
    if page is None:
        return records(session.execute(text(sql), {"slug": slug}))
    params = {"slug": slug, "offset": (page - 1) * 25}
    rows = records(session.execute(text(sql + " limit 25 offset :offset"), params))
    total = session.scalar(text(f"select count(*) {table}"), {"slug": slug})
    return {"rows": rows, "total": total}


def work_order_changes(session, slug, page, event_types, run_id, export=False, default_completed=False):
    columns = ("detected_at", "upload_run_id", "work_order_id", "store_number", "pm_technician",
               "event_type", "field_name", "previous_value", "new_value")
    scoped = "from pm_work_order_change_events where workspace_key = :slug"
    params = {"slug": slug}
    if run_id is not None:
        params["run_id"] = run_id
        if not session.scalar(text("select id from pm_work_order_upload_runs where id = :run_id and workspace_key = :slug"), params):
            return None
        scoped += " and upload_run_id = :run_id"
    types = list(session.scalars(text(f"select distinct event_type {scoped} order by event_type"), params))
    if default_completed and not event_types and "NEWLY_COMPLETED" in types:
        event_types = ["NEWLY_COMPLETED"]
    if event_types:
        scoped += " and event_type = any(:types)"
        params["types"] = event_types
    ordered = f"select {', '.join(columns)} {scoped} order by detected_at desc, id desc"
    if export:
        result = session.execute(text(ordered).execution_options(yield_per=1000), params)
        with result:
            return work_order_workbook(columns, result.mappings())
    total = session.scalar(text(f"select count(*) {scoped}"), params)
    daily = records(session.execute(text(f"""
        select cast(detected_at as date) as day, event_type, count(*) as total
        {scoped} group by 1, 2 order by 1, 2
    """), params))
    technicians = records(session.execute(text(f"""
        select pm_technician, event_type, count(*) as total
        {scoped} group by 1, 2 order by total desc, pm_technician, event_type limit :technician_limit
    """), {**params, "technician_limit": 30 if page is not None else None}))
    rows = records(session.execute(text(ordered + " limit :size offset :offset"),
                                   {**params, "size": 25 if page is not None else None, "offset": ((page or 1) - 1) * 25}))
    return {"rows": rows, "total": total, "types": types, "selected_types": event_types,
            "daily": daily, "technicians": technicians}


def work_order_workbook(columns, rows):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Report")
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 24
    header = []
    wide = {"short_description", "notes", "close_notes", "work_notes", "additional_comments",
            "original_filename", "previous_value", "new_value", "location"}
    for index, name in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(index)].width = 48 if name in wide else max(22, len(name) + 6)
        cell = WriteOnlyCell(sheet, value=name)
        cell.fill = PatternFill("solid", fgColor="064E3B" if index <= 3 else "101828")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="center")
        header.append(cell)
    sheet.append(header)
    count = 1
    colors = {value: Font(color=color, bold=True) for value, color in (
        ("Completed", "007847"), ("Canceled", "C62B36"), ("In Progress", "245BD7"), ("Open", "BA5000"))}
    for row in rows:
        count += 1
        cells = []
        for column in columns:
            value = row[column]
            # Preserve the column index without allocating an empty cell for
            # each absent field in a large, sparse detail workbook.
            if value is None:
                cells.append(None)
                continue
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
                if column == "normalized_status" and value in colors:
                    cell.font = colors[value]
            cells.append(cell)
        sheet.append(cells)
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{count}"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def date_range(start, end):
    first = date.fromisoformat(start) if start else None
    last = date.fromisoformat(end) if end else None
    if first and last and first > last:
        raise ValueError("The end date must be on or after the start date.")
    return first, last


OPERATION_REGISTERS = {
    "followups": (
        "followups", ("id", "issue_title", "category", "priority", "status", "due_date"), ("issue_title", "category", "status"),
    ),
    "deferred": (
        "deferred_work_orders", ("id", "work_order_number", "title", "priority", "status", "due_date"),
        ("work_order_number", "title", "status"),
    ),
    "visits": (
        "site_visits", ("id", "store_id", "visit_type", "scheduled_date", "visit_date", "status"),
        ("store_id", "visit_type", "status"),
    ),
    "attendance": (
        "calloff_pto", ("id", "employee_id", "event_type", "event_date", "end_date", "status"),
        ("employee_id", "event_type", "status"),
    ),
}


def report_order(order, allowed, default):
    """Sort all matches before paging. Only accept known column names."""
    if not order:
        return default
    field = order.removeprefix("-")
    if field not in allowed:
        raise ValueError("Choose a displayed column to sort.")
    direction = "desc" if order.startswith("-") else "asc"
    return f'"{field}" {direction} nulls last, {default}'


def operations_register(session, register, query, page, order=""):
    table, fields, searchable = OPERATION_REGISTERS[register]
    ordering = report_order(order, fields[1:], "id desc")
    condition = "where strpos(lower(concat_ws(' ', " + ", ".join(searchable) + ")), lower(:query)) > 0" if query else ""
    args = {"query": query, "offset": ((page or 1) - 1) * 25, "size": 25 if page is not None else None}
    available = session.scalar(text(f"select count(*) from {table} {condition}"), args)
    rows = records(session.execute(text(f"""
        select {", ".join(fields)} from {table} {condition}
        order by {ordering} limit :size offset :offset
    """), args))
    return {"rows": rows, "total": available}


ATTACHMENT_TABLES = frozenset({"followups", "deferred_work_orders"})
ATTACHMENT_LIMIT = 10 * 1024 * 1024
ATTACHMENT_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK\x03\x04"),
    ".csv": ("text/csv", b""),
}


def attachment_parent(session, register, record_id, *, lock=False):
    table = OPERATION_REGISTERS[register][0]
    if table not in ATTACHMENT_TABLES:
        raise ValueError("This register does not support attachments.")
    suffix = " for key share" if lock else ""
    exists = session.scalar(text(f"select id from {table} where id = :id{suffix}"), {"id": record_id})
    if exists is None:
        raise LookupError("Record not found.")
    return table


def list_attachments(session, register, record_id):
    table = attachment_parent(session, register, record_id)
    installed = inspect(session.connection()).has_table("attachment_content")
    join = "left join attachment_content c on c.attachment_id = f.id" if installed else ""
    size = "octet_length(c.content)" if installed else "null"
    return records(session.execute(text(f"""
        select f.id, f.file_name, f.uploaded_at, {size} as byte_count, {size} is not null as available
        from uploaded_files f {join}
        where f.related_table = :table and f.related_id = :id order by f.uploaded_at desc, f.id desc
    """), {"table": table, "id": record_id}))


def add_attachment(session, register, record_id, filename, payload, actor_id):
    if not filename or len(filename) > 255 or any(ord(char) < 32 or char in "/\\" for char in filename):
        raise ValueError("Enter a valid attachment file name.")
    suffix = PurePath(filename).suffix.lower()
    file_type = ATTACHMENT_TYPES.get(suffix)
    if not 0 < len(payload) <= ATTACHMENT_LIMIT:
        raise ValueError("Attachments must be nonempty and at most 10 MB.")
    if (not file_type or not payload.startswith(file_type[1])
            or (register != "followups" and suffix in {".xlsx", ".csv"})
            or (suffix == ".csv" and b"\x00" in payload)):
        raise ValueError("Choose a supported attachment file.")
    if suffix == ".xlsx":
        try:
            with ZipFile(BytesIO(payload)) as archive:
                if "xl/workbook.xml" not in archive.namelist():
                    raise ValueError("Choose an Excel workbook.")
        except BadZipFile:
            raise ValueError("Choose a valid Excel workbook.") from None
    if not inspect(session.connection()).has_table("attachment_content"):
        raise RuntimeError("Attachment storage has not been initialized for this workspace.")
    table = attachment_parent(session, register, record_id, lock=True)
    attachment_id = session.scalar(text("""
        insert into uploaded_files (related_table, related_id, file_name, file_type, file_path_or_url, uploaded_by, uploaded_at)
        values (:table, :id, :name, :type, 'database:attachment_content', :actor, timezone('UTC', now())) returning id
    """), {"table": table, "id": record_id, "name": filename, "type": file_type[0], "actor": str(actor_id)})
    session.execute(text("insert into attachment_content values (:id, :content)"), {"id": attachment_id, "content": payload})
    return attachment_id


def get_attachment(session, register, record_id, attachment_id):
    table = attachment_parent(session, register, record_id)
    return attachment_content(session, table, record_id, attachment_id)


def attachment_content(session, table, record_id, attachment_id):
    if not inspect(session.connection()).has_table("attachment_content"):
        return None
    return session.execute(text("""
        select f.file_name, c.content from uploaded_files f
        join attachment_content c on c.attachment_id = f.id
        where f.id = :attachment and f.related_table = :table and f.related_id = :id
    """), {"attachment": attachment_id, "table": table, "id": record_id}).mappings().first()


EQUIPMENT_UPLOAD_LIMIT = 32 * 1024 * 1024


@dataclass
class EquipmentImport:
    details: dict
    preview: metrics.ImportPreview | None = None


def equipment_import_preview(filename, payload, sheet):
    if PurePath(filename).suffix.lower() not in {".xlsx", ".xlsm", ".csv"}:
        raise ValueError("Choose an XLSX, XLSM, or CSV reporting workbook.")
    try:
        sheets = metrics.detect_sheets(filename, payload)
        if not sheets:
            raise ValueError("Required worksheet headers were not found.")
        if not sheet and len(sheets) > 1:
            return EquipmentImport({"sheets": sheets})
        selected = sheet or sheets[0]
        if selected not in sheets:
            raise ValueError("Invalid worksheet.")
        preview = metrics.parse_upload(filename, payload, selected)
    except (ValueError, KeyError, OSError, SyntaxError, EOFError, TypeError, BadZipFile, InvalidFileException, ParseError) as error:
        raise ValueError("The workbook could not be read. Check the file format and raw DATA headers.") from error
    scope, label = equipment_storage.detected_scope(preview)
    digest = sha256(filename.encode() + b"\0" + selected.encode() + b"\0" + payload).hexdigest()
    return EquipmentImport({
        "sheet": selected, "sheets": sheets, "digest": digest, "valid": preview.valid,
        "counts": preview.counts, "issues": preview.issues,
        "cycle": preview.detected_cycles[0] if len(preview.detected_cycles) == 1 else "",
        "date": preview.report_date or date.today(), "date_source": preview.report_date_source or "Upload date",
        "scope": scope, "label": label, "detected_cycles": preview.detected_cycles,
    }, preview)


def equipment_reference_preview(filename, payload, kind, cycle, sheet):
    if PurePath(filename).suffix.lower() not in {".xlsx", ".xlsm", ".csv"}:
        raise ValueError("Choose an XLSX, XLSM, or CSV reference file.")
    if kind not in equipment_schedule.REFERENCE_FIELDS:
        raise ValueError("Choose an organization or schedule reference.")
    aliases, required = equipment_schedule.REFERENCE_FIELDS[kind]
    metrics.cycle_months(cycle)
    try:
        sheets = metrics.detect_sheets(filename, payload, aliases, required)
        if not sheets:
            raise ValueError("No worksheet has the selected reference headers.")
        if not sheet and len(sheets) > 1:
            return {"sheets": sheets}, None
        selected = sheet or sheets[0]
        if selected not in sheets:
            raise ValueError("Choose a worksheet with the selected reference headers.")
        rows = equipment_schedule.read_reference(payload, filename, selected, kind, cycle)
    except (KeyError, OSError, SyntaxError, EOFError, TypeError, BadZipFile, InvalidFileException, ParseError) as error:
        raise ValueError("The reference file could not be read.") from error
    if not rows:
        raise ValueError("The selected reference contains no valid rows.")
    metadata = "\0".join((filename, selected, kind, cycle)).encode()
    digest = sha256(metadata + b"\0" + payload).hexdigest()
    return {"sheets": sheets, "sheet": selected, "digest": digest, "count": len(rows), "sample": rows[:5]}, rows


def save_equipment_import(session, actor, filename, prepared, params):
    schema = session.scalar(text("select current_schema()"))
    equipment_storage.require_schema(session.connection(), schema)
    label = params.get("label", "").strip()
    scope = prepared.details["scope"]
    if scope == equipment_storage.SCOPES[2] or params.get("full_region") != "true":
        label = prepared.details["label"]
    else:
        if not label:
            raise ValueError("Enter the full regional series name.")
        scope = equipment_storage.SCOPES[0]
    try:
        as_of = date.fromisoformat(params.get("date", ""))
    except ValueError:
        raise ValueError("Enter a valid reporting date.") from None
    cycle = params.get("cycle", "").strip().upper()
    uploader = " ".join(filter(None, [actor["first_name"], actor["last_name"]])) or actor["username"]
    snapshot_id, created = equipment_storage.save_snapshot(
        session, uploader[:120], prepared.preview, filename, prepared.details["sheet"], cycle, as_of, scope, label,
    )
    result = {"id": snapshot_id, "created": created}
    if created:
        from src.pmt_evidence import import_progress
        result.update(import_progress(session, snapshot_id))
    return result


def dashboard_readiness(session, *, pmt=True, carryover=True, reports=True):
    from src.dashboard_schedule import LATEST_UNSCHEDULED_SQL, PMT_READINESS_SQL, PM_SUMMARY_SQL, PM_TECH_SQL

    result = {}
    if pmt:
        readiness = dict(session.execute(text(PMT_READINESS_SQL)).mappings().one())
        if carryover:
            latest = session.execute(text(LATEST_UNSCHEDULED_SQL)).scalar_one()
            backlog = session.execute(text("select count(*) from pmt_schedule_backlog where status='Not Scheduled'")).scalar_one()
            readiness.update(latest_gap=latest, backlog=backlog, not_scheduled=max(latest, backlog))
        result["readiness"] = readiness
    if not reports:
        return result
    week = session.execute(text("select max(report_week) from pm_completion_report_rows")).scalar_one()
    weekly = None
    if week:
        params = {"report_week": week}
        weekly = dict(session.execute(text(PM_SUMMARY_SQL), params).mappings().one())
        days = weekly["avg_days_open"]
        weekly.update(week=week.isoformat(), avg_days_open=None if days is None else round(float(days), 1),
                      completion=round(weekly["completed"] / weekly["assigned"] * 100, 1) if weekly["assigned"] else None,
                      technicians=records(session.execute(text(PM_TECH_SQL), params)))
    return {**result, "weekly": weekly}


def _published_goals(session, rows):
    from src.pmt_schedule_writes import published_targets

    runs = {row["run_id"] for row in rows if row["run_id"]}
    targets = {}
    if runs:
        targets = {run: published_targets(notes) for run, notes in session.execute(text(
            "select id, notes from pmt_schedule_runs where id = any(:runs) and lower(trim(status)) != 'snapshot'"
        ), {"runs": list(runs)})}
    for row in rows:
        row["published_target"] = targets.get(row["run_id"], {}).get(str(row["employee_id"]))


_PMT_ACTIVE = "coalesce(nullif(lower(trim(si.status)), ''), 'scheduled') = any(:active_statuses)"
_PMT_CANCELLED = "lower(trim(si.status)) in ('canceled','cancelled')"


def pmt_dashboard_stops(session, month, scope, employee, status, search, page):
    from src.pmt_schedule_reader import MONTH_ONLY_SQL, PMT_ACTIVE_STATUSES, PMT_OVERDUE_SQL
    from src.schedule_views import CURRENT_SCHEDULE

    filters = {
        "scheduled": "",
        "completed": "and si.status='Completed'",
        "remaining": "and si.status is distinct from 'Completed'",
        "active": "and " + _PMT_ACTIVE,
        "cancelled": "and " + _PMT_CANCELLED,
        "exceptions": "and si.status in ('Not Completed','Needs Rescheduled','Rescheduled','Rain Delay','Skipped')",
        "overdue": "and " + PMT_OVERDUE_SQL,
    }
    if status not in filters:
        raise ValueError("Choose a valid stop filter.")
    employee_clause = ""
    employee_id = None
    if employee == "null":
        employee_clause = "and si.employee_id is null"
    elif employee:
        if not employee.isdecimal() or len(employee) > 10 or not 0 < int(employee) <= 2147483647:
            raise ValueError("Choose a valid technician.")
        employee_id = int(employee)
        employee_clause = "and si.employee_id = :employee"
    source = f"""
        from schedule_items si
        left join employees e on si.employee_id=e.id
        left join stores s on si.store_id=s.id
        left join pmt_schedule_runs r on r.id=si.pmt_schedule_run_id
        where si.work_type='PMT' and si.schedule_date >= :start and si.schedule_date < :end
        {CURRENT_SCHEDULE if scope == "current" else ""}
        {filters[status]} {employee_clause}
        and (:q='' or strpos(lower(concat_ws(' ', s.store_number, s.store_name, s.city, s.state,
             e.full_name || ' · PMT #' || si.employee_id, r.run_name, si.status)), lower(:q)) > 0)
    """
    params = {"start": month, "end": date(month.year + (month.month == 12), month.month % 12 + 1, 1),
              "today": date.today(), "q": search, "offset": ((page or 1) - 1) * 25,
              "page_size": 25 if page is not None else None, "employee": employee_id, "active_statuses": sorted(PMT_ACTIVE_STATUSES)}
    totals = session.execute(text("select count(*) as total, count(distinct si.store_id) as stores " + source), params).mappings().one()
    stops = records(session.execute(text(f"""
        select si.id, si.employee_id,
               to_char(si.schedule_date, case when {MONTH_ONLY_SQL} then 'YYYY-MM' else 'YYYY-MM-DD' end) as schedule_date,
               si.sequence_number, si.status, si.completion_notes,
               coalesce(e.full_name,'Unassigned') as technician, s.store_number, s.store_name, s.city, s.state,
               r.id as run_id, r.run_name, r.status as run_status, r.default_monthly_target
    """ + source + " order by si.schedule_date, technician, si.sequence_number, si.id limit :page_size offset :offset"), params))
    _published_goals(session, stops)
    return {**totals, "rows": stops}


def recorded_travel(session, slug, month):
    """Keep uploaded technician labels separate from employee IDs and schedule totals."""
    rows = records(session.execute(text("""
        with orders as (
            select nullif(trim(pm_technician), '') as technician,
                   actual_travel_duration_minutes as travel, actual_work_duration_minutes as work
            from pm_work_order_snapshots
            where workspace_key=:slug and present_in_latest_upload is true
              and actual_work_start >= :month and actual_work_start < :month + interval '1 month'
        ), timed as (
            select *, travel between 0 and 1440 and work between 0 and 1440
                      and travel + work > 0 as usable
            from orders
        )
        select technician, grouping(technician) as team, count(*) as orders,
               count(*) filter (where usable) as paired,
               sum(travel) filter (where usable) as travel,
               sum(work) filter (where usable) as work
        from timed group by grouping sets ((technician), ())
        order by team desc, travel desc nulls last, technician
    """), {"slug": slug, "month": month}))
    for row in rows:
        row["share"] = round(100 * row["travel"] / (row["travel"] + row["work"]), 1) if row["paired"] else None
    return {"month": month.strftime("%Y-%m"), "total": rows[0], "technicians": rows[1:]}


def pmt_dashboard_summary(session, month, scope="original", *, carryover=True):
    from src.pmt_schedule_reader import PMT_ACTIVE_STATUSES, PMT_OVERDUE_SQL, distinguish_technicians
    from src.schedule_views import CURRENT_SCHEDULE
    from src.territory_assignments import employee_role_matches

    next_month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    start = next_month.replace(year=next_month.year - 1)
    schedule_filter = CURRENT_SCHEDULE if scope == "current" else ""
    trend = records(session.execute(text(f"""
        select si.employee_id, coalesce(e.full_name, 'Unassigned') as technician,
               to_char(si.schedule_date, 'YYYY-MM') as month,
               count(*) as scheduled, count(*) filter (where si.status = 'Completed') as completed,
               count(distinct si.store_id) as scheduled_stores,
               count(distinct si.store_id) filter (where si.status = 'Completed') as completed_stores,
               case when count(si.pmt_schedule_run_id) = count(*)
                    and min(si.pmt_schedule_run_id) = max(si.pmt_schedule_run_id)
                    then min(si.pmt_schedule_run_id) end as run_id,
               count(*) filter (where si.status in ('Not Completed','Needs Rescheduled','Rescheduled','Rain Delay','Skipped')) as exceptions,
               count(*) filter (where {_PMT_CANCELLED}) as cancelled,
               count(*) filter (where {_PMT_ACTIVE}) as active,
               count(*) filter (where {PMT_OVERDUE_SQL}) as overdue,
               case when e.active and e.monthly_pmt_store_target > 0 then e.monthly_pmt_store_target end as profile_target
        from schedule_items si left join employees e on si.employee_id = e.id
        left join pmt_schedule_runs r on r.id = si.pmt_schedule_run_id
        where si.work_type = 'PMT' and si.schedule_date >= :start and si.schedule_date < :end {schedule_filter}
        group by si.employee_id, e.full_name, e.active, e.monthly_pmt_store_target, to_char(si.schedule_date, 'YYYY-MM')
        order by month, scheduled desc, technician, si.employee_id
    """), {"start": start, "end": next_month, "today": date.today(), "active_statuses": sorted(PMT_ACTIVE_STATUSES)}))
    _published_goals(session, trend)
    # Match the planner's current assignment source and eligible receivers without
    # loading store details or adding empty rows to historical performance.
    profiles = records(session.execute(text("""
        select e.id as employee_id, e.full_name as technician, e.role,
               case when e.monthly_pmt_store_target > 0 then e.monthly_pmt_store_target end as profile_target,
               count(s.id) as assigned
        from employees e left join stores s on s.assigned_pmt_employee_id = e.id
          and s.active is true and coalesce(s.service_type, 'Standard') = 'Standard'
        where e.active is true
        group by e.id, e.full_name, e.role, e.monthly_pmt_store_target
        order by assigned desc, e.full_name, e.id
    """)))
    roster = [row for row in profiles if row["assigned"] or employee_role_matches(row["role"], "PMT")]
    combined = trend + roster
    if combined:
        labels = distinguish_technicians(pd.DataFrame(combined, columns=["employee_id", "technician"]))
        for row, label in zip(combined, labels["technician"]):
            row["technician"] = label
    month_key = month.strftime("%Y-%m")
    stats = [row for row in trend if row["month"] == month_key]
    counts = records(session.execute(text("""
        select count(*) filter (where status in ('Carryover','Not Completed','Skipped')) as carryover,
               count(*) filter (where status = 'Not Scheduled') as not_scheduled,
               count(*) filter (where status = 'Overdue' or coalesce(cycles_missed, 0) >= 2) as overdue
        from pmt_schedule_backlog
        where status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped')
    """)))[0] if carryover else None
    return {
        "month": month_key, "technicians": stats, "trend": trend, "scope": scope,
        **({"backlog": counts} if carryover else {}),
        "roster": roster,
        "scheduled": sum(row["scheduled"] for row in stats), "completed": sum(row["completed"] for row in stats),
        "exceptions": sum(row["exceptions"] for row in stats),
    }
