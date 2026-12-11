"""Workspace-scoped landscaping assignment map and filtered downloads."""
from sqlalchemy import inspect, text
import pandas as pd

from src import landscaping
from src.exports import csv_bytes, excel_bytes
from src.react_workflows import json_records

EXPORT_FIELDS = {
    "store_number": "Store Number", "address": "Address", "city": "City", "state": "State", "zip": "ZIP",
    "landscaping_vendor": "Landscaping Vendor", "latitude": "Latitude", "longitude": "Longitude",
    "landscaping_schedule": "Landscaping Schedule",
}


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
