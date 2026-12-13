"""Workspace-scoped HTTP adapter for the original cancelled work-order importer."""
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PurePath
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from xlrd import XLRDError

from src import pmt_carryover
from src.database import write_undo_snapshot
from src.models import PMTCarryoverImport, PMTScheduleRun
from src.react_territories import TerritoryConflict


def choices(session, today):
    cycles = session.scalars(select(PMTScheduleRun).where(PMTScheduleRun.cycle_end < today)
                             .order_by(PMTScheduleRun.cycle_end.desc(), PMTScheduleRun.id.desc())).all()
    history = session.scalars(select(PMTCarryoverImport).order_by(PMTCarryoverImport.id.desc())).all()
    previous = today.replace(day=1) - timedelta(days=1)
    return {
        "latest": today - timedelta(days=1), "previous": {"start": previous.replace(day=1), "end": previous},
        "cycles": [{"id": row.id, "name": row.run_name, "start": row.cycle_start, "end": row.cycle_end} for row in cycles],
        "history": [{
            "id": row.id, "file": row.filename, "imported": row.created_at, "actor": row.imported_by,
            "cycle": pmt_carryover.source_cycle(row.source_start, row.source_end), "uploaded": row.raw_row_count,
            "cancelled": row.cancelled_pm_row_count, "stores": row.unique_store_count,
            "matched": row.matched_count, "unmatched": row.unmatched_count,
        } for row in history],
    }


def parse(filename, payload):
    extension = PurePath(filename).suffix.lower()
    if extension not in {".xlsx", ".xls", ".csv"}:
        raise ValueError("Upload an XLSX, XLS, or CSV file.")
    try:
        if extension == ".xlsx":
            with ZipFile(BytesIO(payload)) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 300 * 1024**2:
                    raise ValueError("The workbook exceeds the uncompressed size limit.")
        return pmt_carryover.parse_cancelled_import(filename, payload)
    except (BadZipFile, InvalidFileException, XLRDError, ParseError, OSError, EOFError, KeyError):
        raise ValueError("The workbook could not be read. Check the file format.") from None


def review_or_save(session, preview, params, actor, today):
    try:
        start, end = (date.fromisoformat(params.get(key, "")) for key in ("start", "end"))
    except ValueError:
        raise ValueError("Enter a valid prior-cycle start and end date.") from None
    if end < start or end >= today:
        raise ValueError("Choose a source cycle that ended before today.")
    save = params.get("confirm") == "true"
    page = params.get("page", "1")
    scope = params.get("scope", "all")
    if (not page.isascii() or not page.isdecimal() or len(page) > 7 or int(page) < 1
            or scope not in ("all", "review") or (save and ("page" in params or "scope" in params))):
        raise ValueError("Select a valid import preview page. Saving always uses the full workbook.")
    if save:
        pmt_carryover.lock_import_writes(session)
    rows = pmt_carryover.import_review(session, preview)
    review = sha256(json.dumps([preview.fingerprint, start.isoformat(), end.isoformat(), rows],
                               sort_keys=True).encode()).hexdigest()
    if (save or "review" in params or int(page) > 1) and params.get("review") != review:
        raise TerritoryConflict("The workbook, cycle, or store matching changed. Preview it again.")
    if save:
        if not preview.cancelled_count:
            raise ValueError("The file contains no cancelled PM rows.")
        duplicate = session.scalar(select(PMTCarryoverImport.id).where(
            PMTCarryoverImport.source_start == start, PMTCarryoverImport.source_end == end,
            PMTCarryoverImport.fingerprint == preview.fingerprint,
        ))
        if duplicate is not None:
            return {"id": duplicate, "created": False}
        write_undo_snapshot(session.connection(), ["pmt_carryover_imports", "pmt_carryover_stores"],
                            "Import prior-cycle cancelled PM work orders")
        identifier, created = pmt_carryover.save_cancelled_import(session, preview, start, end, actor[:160], today)
        session.commit()
        return {"id": identifier, "created": created}
    matched = sum(row["store_id"] is not None for row in rows)
    exceptions = [row for row in rows if row["Reason"]]
    visible = exceptions if scope == "review" else rows
    offset = (int(page) - 1) * 250
    if offset and offset >= len(visible):
        raise ValueError("This preview page does not exist.")
    return {
        "review": review, "rows": visible[offset:offset + 250], "row_count": len(rows), "filters": preview.filters,
        "scope": scope, "page": int(page), "total": len(visible), "needs_review": len(exceptions),
        "counts": {
            "Uploaded rows": preview.raw_count, "Cancelled PM rows": preview.cancelled_count,
            "Unique cancelled stores": sum(bool(row["Store"]) for row in rows),
            "Matched stores": matched, "Unmatched identifiers": len(rows) - matched,
            "Duplicate work orders": preview.duplicates,
            "Current PMTs represented": len({row["owner_id"] for row in rows if row["owner_id"] is not None}),
            "Currently unassigned stores": sum(row["Reason"] == pmt_carryover.REVIEW_UNASSIGNED for row in rows),
        },
    }
