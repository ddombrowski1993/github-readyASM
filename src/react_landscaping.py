"""Workspace-scoped landscaping assignment map and filtered downloads."""
import json
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from sqlalchemy import inspect, text
import pandas as pd

from src import landscaping
from src.exports import csv_bytes, excel_bytes
from src.models import AuditLog
from src.react_workflows import json_records
from src.react_territories import TerritoryConflict

EXPORT_FIELDS = {
    "store_number": "Store Number", "address": "Address", "city": "City", "state": "State", "zip": "ZIP",
    "landscaping_vendor": "Landscaping Vendor", "latitude": "Latitude", "longitude": "Longitude",
    "landscaping_schedule": "Landscaping Schedule",
}


ASSIGNMENT_JOINS = """
    left join store_landscaping_assignments a on a.store_id = s.id
    left join landscaping_vendors v on v.id = a.landscaping_vendor_id
"""
# Compare exactly the assignment that was reviewed, including inactive records
# that would be reactivated by the original write routines.
ASSIGNMENT_VERSION = """md5(jsonb_build_array(current_schema(), s.id, s.store_number,
    a.id, a.active, a.landscaping_vendor_id, a.landscaping_schedule, a.updated_at,
    v.vendor_name, v.active)::text)"""


def scan_upload(filename, content):
    extension = PurePath(filename).suffix.lower()
    if extension not in {".xlsx", ".xls", ".xlsm", ".csv"}:
        raise ValueError("Choose an Excel workbook or CSV file.")
    source = BytesIO(content)
    source.name = filename
    try:
        if extension in {".xlsx", ".xlsm"}:
            with ZipFile(source) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 100 * 1024**2:
                    raise ValueError("The workbook exceeds the uncompressed size limit.")
        scans = landscaping.scan_landscaping_workbook(source)
    except (BadZipFile, ValueError, ImportError, OSError) as error:
        raise ValueError("The landscaping workbook could not be read.") from error
    return {item["sheet"]: item for item in scans if not item["df"].empty}


def sheet_details(item):
    columns = item["df"].columns.tolist()
    mapping = {"store_number": item["store_column"], "landscaping_vendor": item["landscaping_column"],
               "landscaping_schedule": item["schedule_column"]}
    mapping.update({field: landscaping.find_column(columns, aliases) for field, aliases in landscaping.LOCATION_ALIASES.items()})
    return {"columns": columns, "mapping": mapping, "header": item["header_row"] + 1, "rows": item["rows"]}


def import_upload(session, scans, filename, content, params, actor):
    if not scans:
        raise ValueError("No usable rows were found in this file.")
    stage = params.get("stage", "scan")
    if stage == "scan":
        return {"sheets": {name: sheet_details(item) for name, item in scans.items()}}
    sheet = params.get("sheet")
    if stage not in {"preview", "apply"} or sheet not in scans:
        raise ValueError("Choose a detected workbook sheet.")
    item = scans[sheet]
    details = sheet_details(item)
    try:
        mapping = json.loads(params.get("mapping", "{}"))
    except ValueError:
        raise ValueError("Choose a valid column mapping.") from None
    if (not isinstance(mapping, dict) or not mapping.get("store_number") or not mapping.get("landscaping_vendor")
            or any(key not in details["mapping"] or value not in ["", *details["columns"]] for key, value in mapping.items())):
        raise ValueError("Choose valid Store Number and Landscaping Vendor columns.")
    if stage == "apply":
        landscaping.lock_assignments(session.connection())
    stores = pd.read_sql_query(f"""
        select s.id, s.store_number, s.latitude, s.longitude, {ASSIGNMENT_VERSION} as version,
               case when a.active and v.active then v.vendor_name end as current_vendor,
               case when a.active then a.landscaping_schedule end as current_schedule
        from stores s {ASSIGNMENT_JOINS} where s.active is true order by s.id
    """, session.connection())
    preview, summary = landscaping.build_landscaping_preview(item["df"], mapping, stores=stores)
    digest = sha256(content)
    digest.update(json.dumps([filename, sheet, mapping], sort_keys=True).encode())
    digest.update(preview.to_json(orient="records").encode())
    if not preview.empty:
        current = stores.set_index("id")
        digest.update(preview["store_id"].map(current["version"]).to_json(orient="values").encode())
    token = digest.hexdigest()
    if stage == "preview":
        visible = preview.drop(columns=["store_id"], errors="ignore")
        if not preview.empty:
            visible["Current vendor"] = preview["store_id"].map(current["current_vendor"])
            visible["Current schedule"] = preview["store_id"].map(current["current_schedule"])
        unmatched = visible.loc[visible["Match Status"] == "Unmatched"] if not visible.empty else visible
        return {"token": token, "summary": summary, "rows": json_records(visible),
                "unmatched": json_records(unmatched)}
    if params.get("token") != token:
        raise TerritoryConflict("The workbook, store matches or assignments changed. Preview the import again.")
    result = landscaping.write_landscaping_import(session.connection(), preview, filename, actor)
    session.add(AuditLog(action_type="landscaping import", table_name="store_landscaping_assignments",
                         description=f"{filename}: {result['updated_assignments']} updated, {result['unmatched_stores']} unmatched."))
    return result


def save_assignment(session, store, data):
    values = [data.get(key, "") for key in ("vendor", "schedule")]
    if any(not isinstance(value, str) or len(value) > 180 for value in values):
        raise ValueError("Vendor and schedule must be text up to 180 characters.")
    landscaping.lock_assignments(session.connection())
    reviewed = session.execute(text(f"""
        select s.store_number, {ASSIGNMENT_VERSION} as version from stores s {ASSIGNMENT_JOINS}
        where s.id = :store and s.active is true for update of s
    """), {"store": store}).first()
    if reviewed is None:
        return False
    number, version = reviewed
    if data.get("version") != version:
        raise TerritoryConflict("This store or its landscaping assignment changed. Reload the assignment before saving.")
    landscaping.apply_manual_assignment(session.connection(), store, *values, "Manual correction")
    session.add(AuditLog(action_type="landscaping assignment manually updated",
                         table_name="store_landscaping_assignments", record_id=store,
                         description=f"Store {number} set to {values[0].strip() or 'Unassigned'}."))
    return True


def map_view(session, query, params, kind):
    tables = set(inspect(session.connection()).get_table_names(schema=session.scalar(text("select current_schema()"))))
    ready = {"store_landscaping_assignments", "landscaping_vendors"}.issubset(tables)
    assignment = (f"""case when a.active and v.active then v.vendor_name end as landscaping_vendor,
                    case when a.active and v.active then v.display_color end as display_color,
                    case when a.active then a.landscaping_schedule end as landscaping_schedule,
                    {ASSIGNMENT_VERSION} as version""" if ready else
                  "null as landscaping_vendor, null as display_color, null as landscaping_schedule, null as version")
    joins = ASSIGNMENT_JOINS if ready else ""
    result = session.execute(text(f"""
        select s.id, s.store_number, s.address, s.city, s.state, s.zip, s.market, s.latitude, s.longitude, {assignment}
        from stores s {joins} where s.active is true order by s.store_number, s.id
    """))
    frame = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
    frame["landscaping_vendor"] = frame["landscaping_vendor"].fillna("")
    frame["vendor_label"] = frame["landscaping_vendor"].replace("", "Unassigned")
    frame["color"] = [color or landscaping.stable_color(vendor) for color, vendor in
                      zip(frame["display_color"], frame["landscaping_vendor"])]
    chosen = frame
    assigned = frame["landscaping_vendor"].str.strip().ne("")
    if query:
        chosen = chosen[chosen["store_number"].str.contains(query, regex=False, case=False, na=False)]
    else:
        for key, column in (("vendor", "vendor_label"), ("state", "state"), ("market", "market")):
            if value := params.get(key):
                chosen = chosen[chosen[column].eq(value)]
        status = params.get("status")
        if status == "assigned" or params.get("unassigned") == "false":
            chosen = chosen[assigned.reindex(chosen.index)]
        if status == "unassigned":
            chosen = chosen[~assigned.reindex(chosen.index)]
    if kind:
        safe = chosen[list(EXPORT_FIELDS)].rename(columns=EXPORT_FIELDS).map(
            lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
        return excel_bytes(safe) if kind == "xlsx" else csv_bytes(safe)
    areas = []
    if params.get("territories") != "false":
        located = chosen[chosen["latitude"].between(-90, 90) & chosen["longitude"].between(-180, 180)]
        for shape in landscaping.territory_shapes(located):
            ring = [[lon, lat] for lat, lon in shape["hull"]]
            geometry = {"type": "Polygon", "coordinates": [ring + ring[:1]]} if len(ring) >= 3 else None
            areas.append({"area_name": shape["vendor"], "color": shape["color"], "geometry": geometry,
                          "center": shape["center"], "radius": (18 if len(shape["points"]) == 1 else 28) * 1609.344,
                          "show_label": len(shape["points"]) >= 2 and params.get("labels") != "false"})
    colors = frame.groupby("vendor_label")["color"].first().to_dict()
    summary = landscaping.vendor_summary(frame)
    legend = landscaping.vendor_summary(chosen)
    legend["color"] = legend["Landscaping Vendor"].map(colors)
    return {"stores": json_records(chosen.drop(columns=["display_color"])), "areas": areas,
            "summary": json_records(summary), "legend": json_records(legend),
            "total": len(frame), "assigned": int(assigned.sum()), "vendors": int(frame.loc[assigned, "landscaping_vendor"].nunique()),
            "choices": {key: sorted(set(frame[column].dropna()) - {""}) for key, column in
                        (("vendor", "vendor_label"), ("state", "state"), ("market", "market"))}}
