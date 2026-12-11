"""Workspace-scoped landscaping assignment map and filtered downloads."""
from sqlalchemy import inspect, text
import pandas as pd

from src import landscaping
from src.exports import csv_bytes, excel_bytes
from src.models import AuditLog
from src.react_workflows import json_records

EXPORT_FIELDS = {
    "store_number": "Store Number", "address": "Address", "city": "City", "state": "State", "zip": "ZIP",
    "landscaping_vendor": "Landscaping Vendor", "latitude": "Latitude", "longitude": "Longitude",
    "landscaping_schedule": "Landscaping Schedule",
}


def save_assignment(session, store, data):
    values = [data.get(key, "") for key in ("vendor", "schedule")]
    if any(not isinstance(value, str) or len(value) > 180 for value in values):
        raise ValueError("Vendor and schedule must be text up to 180 characters.")
    session.execute(text("select pg_advisory_xact_lock(hashtextextended(current_schema() || :suffix, 0))"),
                    {"suffix": ":landscaping"})
    number = session.scalar(text("""
        select store_number from stores where id = :store and active is true for update
    """), {"store": store})
    if number is None:
        return False
    landscaping.apply_manual_assignment(session.connection(), store, *values, "Manual correction")
    session.add(AuditLog(action_type="landscaping assignment manually updated",
                         table_name="store_landscaping_assignments", record_id=store,
                         description=f"Store {number} set to {values[0].strip() or 'Unassigned'}."))
    return True


def map_view(session, query, params, kind):
    tables = set(inspect(session.connection()).get_table_names(schema=session.scalar(text("select current_schema()"))))
    ready = {"store_landscaping_assignments", "landscaping_vendors"}.issubset(tables)
    assignment = ("v.vendor_name as landscaping_vendor, v.display_color, a.landscaping_schedule"
                  if ready else "null as landscaping_vendor, null as display_color, null as landscaping_schedule")
    joins = """left join store_landscaping_assignments a on a.store_id = s.id and a.active is true
               left join landscaping_vendors v on v.id = a.landscaping_vendor_id and v.active is true""" if ready else ""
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
