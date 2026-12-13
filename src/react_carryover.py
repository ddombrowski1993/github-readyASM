"""React adapter for the existing PMT prior-cycle evidence and review workflow."""
from collections import Counter
from datetime import date
from io import BytesIO

import pandas as pd
from sqlalchemy import select, text

from src import pmt_carryover as carryover
from src.database import write_undo_snapshot
from src.models import AuditLog, PMTCarryoverStore
from src.pdf_reports import build_pdf_document
from src.react_territories import TerritoryConflict

DETAIL_COLUMNS = [
    "Store", "Address", "City", "Current PMT", "Cancelled WOs", "Source Cycle", "Current Schedule Status",
    "Last Completed", "Coordinates", "Previous PM Tech", "WO Numbers", "Priority", "Status",
]


def _owner_labels(summary, details):
    """Keep unique names and distinguish duplicate labels before searching or exporting."""
    def key(row):
        return (row["Current PMT"] or "").strip().casefold()

    counts = Counter(map(key, summary))
    labels = {}
    for row in summary:
        name = row["Current PMT"]
        employee = row["employee_id"]
        if counts[key(row)] > 1 or key(row) in {"", "unassigned"}:
            name = f"{name or 'Technician'} · PMT #{employee}"
        row["Current PMT"] = labels[employee] = name
    for row in details:
        row["Current PMT"] = labels.get(row["employee_id"], row["Current PMT"])
    return labels


def dashboard(session):
    """Keep workbook evidence, store locations and detailed routes out of the dashboard response."""
    if not session.scalar(text("select to_regclass('pmt_carryover_stores')")):
        return {"available": False}
    if not session.scalar(select(PMTCarryoverStore.id).where(PMTCarryoverStore.status == carryover.OPEN).limit(1)):
        return {"available": True, "totals": carryover.backlog_totals([], []), "summary": []}
    summary, details, *_ = carryover.load_backlog(session, date.today())
    _owner_labels(summary, details)
    rows = [row for row in summary if row["Carryover Stores"]]
    rows.sort(key=lambda row: (-row["Carryover Stores"], row["employee_id"]))
    return {"available": True, "totals": carryover.backlog_totals(summary, details), "summary": rows}


def overview(session, technician=None, scope="all", search="", *, include_map=False):
    summary, details, unresolved, assignments, _ = carryover.load_backlog(session, date.today(), include_completion=True)
    labels = _owner_labels(summary, details)
    query = search.strip().casefold()
    searchable = ("Store", "Address", "City", "Current PMT", "Previous PM Tech")
    visible = [
        row for row in details if (technician is None or row["employee_id"] == technician)
        and (scope == "all" or (scope == "unassigned") == (row["employee_id"] is None))
        and (not query or any(query in str(row[key] or "").casefold() for key in searchable))
    ]
    result = {
        "summary": summary, "details": visible, "unresolved": unresolved,
        "totals": carryover.backlog_totals(summary, details),
    }
    if include_map:
        from src.maps import PALETTE, stable_color

        points = []
        colors = {}
        used = set()
        for name in sorted(labels.values()):
            color = stable_color(name)
            if color in used:
                color = next((candidate for candidate in PALETTE if candidate not in used), color)
            colors[name] = color
            used.add(color)
        if scope != "unassigned":
            for row in assignments.itertuples(index=False):
                if technician is not None and row.employee_id != technician:
                    continue
                owner = labels[row.employee_id]
                if query and not any(query in str(value or "").casefold() for value in
                                     (row.store_number, row.store_address, row.store_city, owner)):
                    continue
                if carryover.coordinates_available(row):
                    points.append({"id": int(row.store_id), "store_number": row.store_number,
                                   "latitude": row.latitude, "longitude": row.longitude,
                                   "Address": row.store_address, "City": row.store_city, "Current PMT": owner})
        result["territory"] = points
        result["colors"] = colors
    return result


def review_options(session):
    return [
        {
            "id": record.id, "version": record.updated_at,
            "store": record.store_number or next(iter((record.source_detail or {}).get("raw_values") or []), ""),
            "cycle": carryover.source_cycle(record.source_start, record.source_end), "status": record.status,
            "priority": record.routing_priority, "reason": record.review_reason, "reviewer": record.reviewed_by,
        }
        for record in carryover.carryover_records(session)
    ]


def save_review(session, identifier, data, actor):
    status, priority, reason = (data.get(key) for key in ("status", "priority", "reason"))
    if (data.get("confirm") is not True or not isinstance(status, str) or type(priority) is not bool
            or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000):
        raise ValueError("Select a status, enter a review reason, and confirm the change.")
    carryover.lock_import_writes(session)
    record = session.scalar(select(PMTCarryoverStore).where(PMTCarryoverStore.id == identifier).with_for_update())
    if record is None or not record.updated_at or record.updated_at.isoformat() != data.get("version"):
        raise TerritoryConflict("The carryover record changed. Reload it before saving.")
    write_undo_snapshot(session.connection(), ["pmt_carryover_stores"], "Review imported PMT carryover")
    carryover.review_carryover(session, identifier, status, priority, reason, actor[:160])
    session.add(AuditLog(action_type="PMT carryover reviewed", table_name="pmt_carryover_stores", record_id=identifier,
                         description=f"{status}: {reason.strip()} (reviewed by {actor})"))


def export(data, format_name):
    details = pd.DataFrame(data["details"]).reindex(columns=DETAIL_COLUMNS)
    def literal_cells(frame):
        return frame.map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    output = BytesIO()
    if format_name == "xlsx":
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            literal_cells(pd.DataFrame(data["summary"]).drop(columns="employee_id", errors="ignore")).to_excel(
                writer, index=False, sheet_name="Technician backlog"
            )
            literal_cells(details).to_excel(writer, index=False, sheet_name="Carryover stores")
            literal_cells(pd.DataFrame(data["unresolved"])).to_excel(writer, index=False, sheet_name="Needs review")
    else:
        fields = ["Store", "City", "Current PMT", "Cancelled WOs", "Source Cycle", "Current Schedule Status", "Last Completed"]
        build_pdf_document(output, "PMT carryover stores", details[fields], max_rows=None)
    return output.getvalue()
