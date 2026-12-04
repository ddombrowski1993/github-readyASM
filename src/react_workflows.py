"""Workspace-scoped readers for the React application."""
from contextlib import contextmanager
from datetime import date
from io import BytesIO
import json

import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from src import equipment_reporting as metrics
from src import equipment_reporting_schedule as equipment_schedule
from src import equipment_reporting_store as equipment_storage
from src.database import _quote_identifier
from src.exports import excel_bytes
from src.pdf_reports import build_pdf_document
from src.pmt_schedule_reader import get_current_active_pmt_schedule_rows


@contextmanager
def workspace_session(engine, schema):
    with Session(engine) as session:
        session.execute(text(f"SET LOCAL search_path TO {_quote_identifier(schema)}"))
        yield session


def json_records(frame):
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def records(result):
    return [dict(row) for row in result.mappings()]


def published_runs(session):
    return records(session.execute(text("""
        select id, run_name, cycle_start, cycle_end, status, store_count, technician_count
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
    result = get_current_active_pmt_schedule_rows(
        run["id"], start_date=start, end_date=end, include_completed=True, session=session,
        include_snapshot=run["status"].strip().lower() in {"snapshot", "archived", "historical"},
    )
    return result.reindex(columns=[*SCHEDULE_FIELDS, "schedule_item_id", "employee_id", "latitude", "longitude"])


def schedule_download(frame, run, format_name):
    displayed = frame.reindex(columns=list(SCHEDULE_FIELDS)).rename(columns=SCHEDULE_FIELDS)
    # Source strings are literal cells, including names and store identifiers that begin with '='.
    displayed = displayed.map(lambda value: "'" + value if isinstance(value, str) and value.startswith("=") else value)
    if format_name == "xlsx":
        return excel_bytes(displayed)
    output = BytesIO()
    build_pdf_document(output, "Published PMT schedule · " + run["run_name"], displayed, max_rows=None)
    return output.getvalue()


def map_overlays(session):
    areas = records(session.execute(text("""
        select id, area_name, area_type, assignment_type, color, geometry_json
        from map_areas where active = true order by area_type, area_name, id
    """)))
    for area in areas:
        try:
            area["geometry"] = json.loads(area.pop("geometry_json"))
        except (ValueError, TypeError):
            area["geometry"] = None
    stores = records(session.execute(text("""
        select s.id, s.store_number, s.store_name, s.city, s.state, s.latitude, s.longitude,
               p.full_name as pmt, b.full_name as bet, c.full_name as calibration
        from stores s
        left join employees p on p.id = s.assigned_pmt_employee_id
        left join employees b on b.id = s.assigned_brand_employee_id
        left join employees c on c.id = s.assigned_calibration_employee_id
        where s.active = true and s.latitude between -90 and 90 and s.longitude between -180 and 180
        order by s.store_number, s.id
    """)))
    return {"areas": areas, "stores": stores}


def reporting_snapshots(session):
    if not inspect(session.connection()).has_table("equipment_reporting_snapshots"):
        return []
    return [
        {"id": snapshot.id, "cycle": snapshot.cycle, "date": snapshot.as_of,
         "scope": snapshot.scope_kind, "label": snapshot.scope_label, "work_orders": snapshot.row_count}
        for snapshot in equipment_storage.snapshots(session)
    ]


ORG_FILTERS = ("director", "rsm", "asm", "equipment")


def _options(frame, column):
    return sorted(frame[column].dropna().unique().tolist(), key=str.casefold)


def equipment_overview(session, snapshot_id, filters, query, page):
    raw = equipment_storage.work_orders(session, snapshot_id)
    configuration = equipment_storage.configuration(session)
    roles = equipment_schedule.employee_roles(session)
    frame = metrics.prepared(raw, roles, configuration.get("assignee_classifications", {}))
    choices = {}
    for key in ORG_FILTERS:
        choices[key] = _options(frame, key)
        if key in filters:
            frame = frame[frame[key].eq(filters[key])]
    summaries = {key: json_records(metrics.aggregate(frame, [key]).sort_values("completion", ascending=False))
                 for key in (*ORG_FILTERS, "technician")}
    by_equipment = metrics.aggregate(frame, ["technician", "equipment"])
    summaries["workload"] = json_records(by_equipment[["technician", "equipment", "open"]])
    filtered = frame
    if query:
        keys = ["wo", "store", "technician", "equipment"]
        matches = frame[keys].fillna("").apply(lambda column: column.str.contains(query, case=False, regex=False))
        frame = frame[matches.any(axis=1)]
    start = (page - 1) * 25
    lookup = frame.sort_values(["store", "wo"]).iloc[start:start + 25]
    return {
        "thresholds": metrics.configured_completion_thresholds(configuration), "totals": json_records(pd.DataFrame([metrics.totals(filtered)]))[0], "filters": choices, "summary": summaries, "orders_total": len(frame),
        "orders": json_records(lookup[["wo", "store", "technician", "asm", "equipment", "status"]]),
    }


def work_order_register(session, workspace_slug, query, page):
    params = {"key": workspace_slug, "query": query, "offset": (page - 1) * 25}
    base = """
        from pm_work_order_snapshots
        where workspace_key = :key and strpos(
            lower(concat_ws(' ', work_order_id, store_number, assigned_to, short_description)), lower(:query)
        ) > 0
    """ if query else "from pm_work_order_snapshots where workspace_key = :key"
    counts = records(session.execute(text("""
        select coalesce(normalized_status, 'Other') as status, count(*) as total
        from pm_work_order_snapshots where workspace_key = :key
        group by 1 order by total desc, status
    """), {"key": workspace_slug}))
    rows = records(session.execute(text(f"""
        select work_order_id, store_number, normalized_status, work_type, category, assigned_to, created_at_source
        {base}
        order by created_at_source desc nulls last, id desc limit 25 offset :offset
    """), params))
    count = session.scalar(text(f"select count(*) {base}"), params)
    return {"rows": rows, "total": count, "statuses": counts}


def date_range(start, end):
    first = date.fromisoformat(start) if start else None
    last = date.fromisoformat(end) if end else None
    if first and last and first > last:
        raise ValueError("The end date must be on or after the start date.")
    return first, last
