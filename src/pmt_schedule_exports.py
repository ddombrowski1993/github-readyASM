"""Shared PMT export formatting, route maps, and report generation."""
from datetime import datetime
import io
import math
import re
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Image as ReportLabImage
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.pmt_schedule_reader import clean, distinguish_technicians, normalize_schedule_status, pmt_active_item_mask, to_float, visit_scope
from src.pmt_schedule_writes import scalar_date

SAVED_ROUTE = "Saved Schedule Order"


def route_source_columns(draft):
    df = draft.copy()
    defaults = {
        "zip": "",
        "distance_from_home": None,
        "miles_from_previous_stop": None,
        "estimated_drive_time": "",
        "latitude": None,
        "longitude": None,
        "home_latitude": None,
        "home_longitude": None,
        "notes": "",
    }
    for column, default in defaults.items():
        if column not in df.columns:
            df[column] = default
    return df


def build_route_rows_for_group(group, *, preserve_stop_numbers=False):
    rows = []
    ordered_rows = group.sort_values(["sequence_number", "store_number"]).iterrows()
    for route_order, (_, row) in enumerate(ordered_rows, start=1):
        distance_from_home = to_float(row.get("distance_from_home"))
        distance_previous = to_float(row.get("miles_from_previous_stop"))
        rows.append(
            {
                "route_order": row["sequence_number"] if preserve_stop_numbers else route_order,
                "technician": row.get("technician", ""),
                "employee_id": row.get("employee_id"),
                "month": row.get("month", ""),
                "month_start": row.get("month_start"),
                "schedule_date": row.get("schedule_date"),
                "store_id": row.get("store_id"),
                "store_number": row.get("store_number", ""),
                "address": row.get("address", ""),
                "city": row.get("city", ""),
                "state": row.get("state", ""),
                "zip": row.get("zip", ""),
                "latitude": row.get("latitude"),
                "longitude": row.get("longitude"),
                "distance_from_home": round(distance_from_home, 1) if distance_from_home is not None else "",
                "miles_from_previous_stop": round(distance_previous, 1) if distance_previous is not None else "",
                "estimated_drive_time": row.get("estimated_drive_time", ""),
                "route_type": SAVED_ROUTE,
                "notes": row.get("notes", ""),
                "status": row.get("status", "Scheduled"),
            }
        )
    return rows


def saved_route_rows(draft, *, preserve_stop_numbers=False):
    if draft.empty:
        return pd.DataFrame()
    df = route_source_columns(draft)
    df["_month_sort"] = pd.to_datetime(df["month_start"], errors="coerce")
    rows = []
    for _, group in df.sort_values(["_month_sort", "technician", "sequence_number", "store_number"]).groupby(["employee_id", "month"], sort=False):
        rows.extend(build_route_rows_for_group(group, preserve_stop_numbers=preserve_stop_numbers))
    return pd.DataFrame(rows)


def draft_route_for_month_range(draft, employee_id, start_month, end_month):
    months = pd.to_datetime(draft["month_start"], errors="coerce")
    selected = draft[
        draft["employee_id"].eq(employee_id)
        & months.between(pd.Timestamp(start_month), pd.Timestamp(end_month))
    ]
    route = saved_route_rows(selected)
    if not route.empty:
        route = route.rename(columns={"route_order": "monthly_stop"})
        route["route_order"] = range(1, len(route) + 1)
    return route


def route_table_view(routes):
    if routes.empty:
        return pd.DataFrame()
    return routes[
        [
            "route_order",
            "technician",
            "month",
            "store_number",
            "address",
            "city",
            "state",
            "distance_from_home",
            "miles_from_previous_stop",
            "estimated_drive_time",
            "route_type",
            "notes",
        ]
    ].rename(
        columns={
            "route_order": "Route Order",
            "technician": "Technician",
            "month": "Month",
            "store_number": "Store Number",
            "address": "Store Address",
            "city": "City",
            "state": "State",
            "distance_from_home": "Distance From Home",
            "miles_from_previous_stop": "Distance From Previous Stop",
            "estimated_drive_time": "Estimated Drive Time",
            "route_type": "Route Type",
            "notes": "Notes",
        }
    )


def _portable_route(image, draw, points, title, font):
    """Offline north-up inset with a stop key, including co-located stops."""
    from PIL import ImageFont

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 17)
    except OSError:
        try:
            font = ImageFont.load_default(size=17)
        except TypeError:
            pass
    width, height = image.size
    draw.rectangle((0, 0, width, 44), fill="#10283f")
    draw.text((16, 11), title[:58], font=font, fill="white")
    draw.text((14, height-28), "Saved sequence  /  North up  /  Straight lines only  /  Use road navigation", font=font, fill="#334155")
    coords = [(lon * math.cos(math.radians(points[0][0])), -lat) for lat, lon, _, _ in points]
    xs, ys = zip(*coords)
    scale = min((width-315)/max(max(xs)-min(xs), 1e-8), (height-165)/max(max(ys)-min(ys), 1e-8))
    path = [(round(248+(x-(min(xs)+max(xs))/2)*scale),
             round(211+(y-(min(ys)+max(ys))/2)*scale)) for x,y in coords]
    draw.rectangle((8, 52, 494, height-38), fill="#eff5f9")
    for (x,y), (u,v) in zip(path, path[1:]):
        draw.line([(x,y),(u,v)], fill="#2061ba", width=4)
        length = math.hypot(u-x, v-y)
        if length > 48:
            dx, dy = (u-x)/length, (v-y)/length
            a,b = (u+x)/2, (v+y)/2
            draw.polygon([(a+9*dx,b+9*dy),(a-6*dx+7*dy,b-6*dy-7*dx),
                          (a-6*dx-7*dy,b-6*dy+7*dx)], fill="#143978")
    centers = []
    for i, ((x,y), (_,_,stop,store)) in enumerate(zip(path,points)):
        color = "#007154" if not i else "#ae4814" if i==len(path)-1 else "#153c75"
        # Displace labels only, retaining a leader to each actual location.
        candidates = ((x+dx,y+dy) for dx in range(-440,441,40) for dy in range(-300,301,30)
                      if 32<=x+dx<=469 and 72<=y+dy<=350)
        a,b = min(((a,b) for a,b in candidates if all(abs(a-u)>=40 or abs(b-v)>=30 for u,v in centers)),
                  key=lambda pair: math.dist(pair,(x,y)))
        centers.append((a,b))
        draw.line((x,y,a,b),fill=color,width=2)
        draw.ellipse((x-3,y-3,x+3,y+3),fill=color)
        draw.rounded_rectangle((a-19,b-14,a+19,b+14),radius=12,fill=color)
        draw.text((a,b),str(stop),anchor="mm",font=font,fill="white")
        flag = "Only" if len(path)==1 else "First" if not i else "Last" if i==len(path)-1 else ""
        draw.text((505,57+26*i),f"{stop}   {store}   {flag}",font=font,fill=color)
    buffer = io.BytesIO()
    image.save(buffer,format="PNG")
    buffer.seek(0)
    return buffer


def pmt_route_map_png(group, title, width=900, height=520, *, portable=False):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.load_default()
    label_font = ImageFont.load_default()
    draw.rectangle([(0, 0), (width - 1, height - 1)], outline="#cbd5e1")
    draw.rectangle([(0, 0), (width, 44)], fill="#1f2937")
    draw.text((18, 15), title, fill="white", font=title_font)
    if group.empty:
        draw.text((30, 80), "No route rows available.", fill="#334155", font=label_font)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer

    route = group.copy()
    if "sequence_number" not in route.columns:
        route["sequence_number"] = range(1, len(route) + 1)
    if "store_number" not in route.columns:
        route["store_number"] = ""
    route["sequence_number"] = pd.to_numeric(route["sequence_number"], errors="coerce").fillna(0)
    route = route.sort_values(["sequence_number", "store_number"])
    points = []
    for _, row in route.iterrows():
        lat = to_float(row.get("latitude"))
        lon = to_float(row.get("longitude"))
        if lat is not None and lon is not None:
            points.append((lat, lon, int(row.get("sequence_number") or 0), clean(row.get("store_number"))))
    all_coords = [(lat, lon) for lat, lon, _, _ in points]
    if not all_coords:
        draw.text((30, 80), "No latitude/longitude available for this route.", fill="#334155", font=label_font)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer

    if portable:
        return _portable_route(image, draw, points, title, label_font)

    try:
        from staticmap import IconMarker, Line, StaticMap

        header_height = 44
        osm_map = StaticMap(width, height - header_height, padding_x=10, padding_y=10, tile_request_timeout=3)
        route_coords = [(lon, lat) for lat, lon, _, _ in points]
        if len(route_coords) > 1:
            osm_map.add_line(Line(route_coords, "#2563eb", 4, simplify=False))
        for lat, lon, stop, store_number in points:
            # Pass each numbered icon to the map renderer so it uses the line's projection and zoom.
            label_width = math.ceil(draw.textlength(store_number, font=label_font)) if store_number else 0
            icon = Image.new("RGBA", (26 + label_width + 4, 24))
            icon_draw = ImageDraw.Draw(icon)
            icon_draw.ellipse((2, 2, 22, 22), fill="#ef4444", outline="white", width=2)
            icon_draw.text((12, 12), str(stop or ""), fill="white", font=label_font, anchor="mm")
            icon_draw.text((26, 12), store_number, fill="#0f172a", font=label_font, anchor="lm", stroke_width=1, stroke_fill="white")
            icon_file = io.BytesIO()
            icon.save(icon_file, format="PNG")
            icon_file.seek(0)
            osm_map.add_marker(IconMarker((lon, lat), icon_file, 12, 12))
        image.paste(osm_map.render(), (0, header_height))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer
    except Exception:
        pass

    min_lat = min(lat for lat, _ in all_coords)
    max_lat = max(lat for lat, _ in all_coords)
    min_lon = min(lon for _, lon in all_coords)
    max_lon = max(lon for _, lon in all_coords)
    lat_pad = max((max_lat - min_lat) * 0.15, 0.03)
    lon_pad = max((max_lon - min_lon) * 0.15, 0.03)
    min_lat -= lat_pad
    max_lat += lat_pad
    min_lon -= lon_pad
    max_lon += lon_pad
    left, top, right, bottom = 44, 68, width - 44, height - 42
    draw.rectangle([(left, top), (right, bottom)], fill="#f8fafc", outline="#94a3b8")
    for fraction in [0.25, 0.5, 0.75]:
        x = left + int((right - left) * fraction)
        y = top + int((bottom - top) * fraction)
        draw.line([(x, top), (x, bottom)], fill="#e2e8f0")
        draw.line([(left, y), (right, y)], fill="#e2e8f0")

    def project(lat, lon):
        x = left + (lon - min_lon) / (max_lon - min_lon) * (right - left)
        y = bottom - (lat - min_lat) / (max_lat - min_lat) * (bottom - top)
        return int(x), int(y)

    route_xy = [project(lat, lon) for lat, lon, _, _ in points]
    if len(route_xy) > 1:
        draw.line(route_xy, fill="#2563eb", width=4)
    for lat, lon, stop, store_number in points:
        x, y = project(lat, lon)
        draw.ellipse([(x - 10, y - 10), (x + 10, y + 10)], fill="#ef4444", outline="white", width=2)
        label = str(stop or "")
        draw.text((x - 4, y - 5), label, fill="white", font=label_font)
        draw.text((x + 12, y - 6), store_number, fill="#0f172a", font=label_font)
    draw.text((18, height - 24), "Generated route image: numbered stops are zoomed to this technician/month.", fill="#475569", font=label_font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def canonicalize_pmt_export_draft(draft):
    if draft.empty:
        return draft
    export_df = draft.copy()
    if "status" in export_df.columns:
        export_df = export_df[pmt_active_item_mask(export_df)].copy()
    if export_df.empty:
        return export_df
    for column in ["employee_id", "store_id", "sequence_number", "schedule_item_id"]:
        if column in export_df.columns:
            export_df[column] = pd.to_numeric(export_df[column], errors="coerce")
    if {"employee_id", "assigned_pmt_employee_id"}.issubset(export_df.columns):
        export_df["assigned_pmt_employee_id"] = pd.to_numeric(export_df["assigned_pmt_employee_id"], errors="coerce")
        export_df = export_df[
            export_df["assigned_pmt_employee_id"].isna()
            | export_df["employee_id"].astype("Int64").eq(export_df["assigned_pmt_employee_id"].astype("Int64"))
        ].copy()
    if export_df.empty:
        return export_df
    export_df["_month_sort"] = pd.to_datetime(export_df["month_start"], errors="coerce") if "month_start" in export_df.columns else pd.NaT
    export_df["_date_sort"] = pd.to_datetime(export_df["schedule_date"], errors="coerce") if "schedule_date" in export_df.columns else pd.NaT
    export_df["_sequence_sort"] = pd.to_numeric(export_df["sequence_number"], errors="coerce").fillna(0) if "sequence_number" in export_df.columns else 0
    export_df["_item_sort"] = pd.to_numeric(export_df["schedule_item_id"], errors="coerce").fillna(0) if "schedule_item_id" in export_df.columns else 0
    sort_cols = ["_month_sort", "_date_sort", "_sequence_sort", "_item_sort"]
    if "technician" in export_df.columns:
        sort_cols.insert(0, "technician")
    export_df = export_df.sort_values(sort_cols, na_position="last")
    export_df["_scope"] = visit_scope(export_df)
    if {"employee_id", "store_id"}.issubset(export_df.columns):
        export_df = export_df.dropna(subset=["employee_id", "store_id"]).drop_duplicates(["employee_id", "store_id", "_scope"], keep="first")
    elif {"technician", "store_id"}.issubset(export_df.columns):
        export_df = export_df.dropna(subset=["store_id"]).drop_duplicates(["technician", "store_id", "_scope"], keep="first")
    elif {"technician", "store_number"}.issubset(export_df.columns):
        export_df = export_df.drop_duplicates(["technician", "store_number", "_scope"], keep="first")
    return export_df.drop(columns=["_scope", "_month_sort", "_date_sort", "_sequence_sort", "_item_sort"], errors="ignore").reset_index(drop=True)


def pmt_export_views(draft, *, saved_run=False):
    if draft.empty:
        return pd.DataFrame(), pd.DataFrame()
    export_df = draft.copy() if saved_run else canonicalize_pmt_export_draft(draft)
    if export_df.empty:
        return pd.DataFrame(), pd.DataFrame()
    for column in ["zip", "distance_from_home", "miles_from_previous_stop", "estimated_drive_time"]:
        if column not in export_df.columns:
            export_df[column] = ""
    export_df["_month_sort"] = pd.to_datetime(export_df["month_start"], errors="coerce")
    export_df = export_df.sort_values(["_month_sort", "technician", "sequence_number", "store_number"])
    if not saved_run:
        export_df["sequence_number"] = export_df.groupby(["employee_id", "month"], dropna=False).cumcount() + 1
    schedule_view = export_df[
        ["technician", "month", "sequence_number", "store_number", "address", "city", "state", "zip"]
    ].rename(
        columns={
            "technician": "Technician",
            "month": "Month",
            "sequence_number": "Stop Number",
            "store_number": "Store/Site Number",
            "address": "Address",
            "city": "City",
            "state": "State",
            "zip": "ZIP",
        }
    )
    if saved_run:
        displayed_status = export_df["status"].mask(export_df["status"].map(normalize_schedule_status).eq("scheduled"), "")
        schedule_view = schedule_view.assign(
            **{"Schedule Date": export_df["schedule_date"], "Status": displayed_status}
        )
    route_view = route_table_view(saved_route_rows(export_df, preserve_stop_numbers=saved_run))
    return schedule_view, route_view


def safe_sheet_name(value, used):
    base = re.sub(r"[\[\]:*?/\\]", "", str(value))[:31] or "Sheet"
    sheet = base
    suffix = 1
    while sheet in used:
        marker = f" {suffix}"
        sheet = f"{base[:31 - len(marker)]}{marker}"
        suffix += 1
    used.add(sheet)
    return sheet


def pmt_excel_output_rows(rows):
    def normalized_column(column):
        return str(column).strip().casefold().replace("_", " ")

    def remove_priority_note(value):
        if not isinstance(value, str) or "priority score:" not in value.casefold():
            return value
        parts = value.split("|")
        kept = [
            part for part in parts
            if not re.fullmatch(r"priority score:\s*[-+]?\d+(?:\.\d+)?", part.strip(), flags=re.I)
        ]
        return "|".join(kept).strip() if len(kept) != len(parts) else value

    output = rows.drop(columns=[
        column for column in rows.columns
        if normalized_column(column) in {"priority score", "rotation priority score"}
    ])
    for column in output.columns:
        if normalized_column(column) in {"notes", "completion notes"}:
            output[column] = output[column].map(remove_priority_note)
    return output


# The saved schedule and Recommended Routes sheets use different labels for the same fields.
SCHEDULE_COLUMNS = ("Technician", "Month", "Stop Number", "Store/Site Number", "Address", "City",
                    "State", "ZIP", "Schedule Date", "Status")
ROUTE_EXTRAS = ("Distance From Home", "Distance From Previous Stop", "Estimated Drive Time", "Route Type", "Notes")
ROUTE_ALIASES = {"Route Order": "Stop Number", "Store Number": "Store/Site Number", "Store Address": "Address"}
WORKBOOK_COLUMNS = SCHEDULE_COLUMNS + ROUTE_EXTRAS


def selected_workbook_columns(columns):
    if not columns or len(columns) != len(set(columns)) or not set(columns).issubset(WORKBOOK_COLUMNS):
        raise ValueError("Select at least one valid column without duplicates.")
    return [name for name in WORKBOOK_COLUMNS if name in columns]


def pmt_schedule_workbook_bytes(draft, *, saved_run=None, columns=None):
    from openpyxl.utils import get_column_letter

    if saved_run is None:
        draft = canonicalize_pmt_export_draft(draft)
    draft = pmt_excel_output_rows(distinguish_technicians(draft))
    schedule_view, route_view = pmt_export_views(draft, saved_run=saved_run is not None)
    restrict = columns is not None and len(selected_workbook_columns(columns)) != len(WORKBOOK_COLUMNS)
    if restrict:
        if saved_run is None or len(schedule_view) != len(draft) or len(route_view) != len(draft):
            raise ValueError("The workbook row count changed. Review this published schedule before exporting.")
        route_columns = [key for key in route_view if ROUTE_ALIASES.get(key, key) in columns]
        schedule_columns = [key for key in schedule_view if key in columns]
        # An export of just route metrics still needs one row per stop and the original month tabs.
        if not schedule_columns:
            schedule_view = route_view
            schedule_columns = route_columns
        route_view = route_view[route_columns]
    else:
        schedule_columns = list(schedule_view)
    map_draft = draft
    buffer = io.BytesIO()
    used_sheets = set()
    image_streams = []
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        try:
            from openpyxl.drawing.image import Image as OpenpyxlImage
        except ImportError:
            OpenpyxlImage = None
        if schedule_view.empty:
            schedule_view.to_excel(writer, index=False, sheet_name="Schedule")
        else:
            full_team_sheet = safe_sheet_name("Full Team", used_sheets)
            schedule_view[schedule_columns].to_excel(writer, index=False, sheet_name=full_team_sheet)
            if saved_run is not None:
                pd.DataFrame([
                    ("Run ID", saved_run["id"]),
                    ("Saved Schedule", saved_run["run_name"]),
                    ("Cycle Start", str(scalar_date(saved_run["cycle_start"]))),
                    ("Cycle End", str(scalar_date(saved_run["cycle_end"]))),
                    ("Stops in Workbook", len(schedule_view)),
                ], columns=["Field", "Value"]).to_excel(
                    writer, index=False, sheet_name=safe_sheet_name("Schedule Details", used_sheets),
                )
                writer.sheets["Schedule Details"].column_dimensions["A"].width = 22
                writer.sheets["Schedule Details"].column_dimensions["B"].width = 64
            month_sort = draft[["month", "month_start"]].drop_duplicates().copy()
            month_sort["_month_sort"] = pd.to_datetime(month_sort["month_start"], errors="coerce")
            for month in month_sort.sort_values("_month_sort")["month"].tolist():
                month_df = schedule_view[schedule_view["Month"] == month]
                sheet_name = safe_sheet_name(str(month).split()[0], used_sheets)
                month_df[schedule_columns].to_excel(writer, index=False, sheet_name=sheet_name)
                if restrict:
                    # Map labels can expose unselected technician names, stop numbers and locations.
                    continue
                sheet = writer.sheets[sheet_name]
                for column_letter, width in {
                    "A": 22, "B": 16, "C": 12, "D": 18, "E": 32, "F": 18, "G": 10, "H": 12,
                    "J": 16, "K": 16, "L": 16, "M": 16, "N": 16, "O": 16, "P": 16, "Q": 16,
                    "R": 16, "S": 16, "T": 16, "U": 16, "V": 16, "W": 16, "X": 16, "Y": 16, "Z": 16,
                }.items():
                    sheet.column_dimensions[column_letter].width = width
                map_column = get_column_letter(len(month_df.columns) + 2)
                sheet[f"{map_column}1"] = "Route Map Screenshots"
                if OpenpyxlImage is None:
                    sheet[f"{map_column}2"] = "Install Pillow to include route map images in Excel exports."
                    continue
                map_month_df = map_draft[map_draft["month"] == month].copy() if not map_draft.empty else pd.DataFrame()
                image_row = 2
                for tech in sorted(map_month_df["technician"].dropna().unique().tolist()) if not map_month_df.empty else []:
                    tech_route = map_month_df[map_month_df["technician"] == tech].copy()
                    image_stream = pmt_route_map_png(tech_route, f"{tech} - {month}")
                    if image_stream is None:
                        sheet[f"{map_column}{image_row}"] = "Route map image unavailable."
                        image_row += 3
                        continue
                    image_streams.append(image_stream)
                    image = OpenpyxlImage(image_stream)
                    image.width = 620
                    image.height = 360
                    sheet.add_image(image, f"{map_column}{image_row}")
                    image_row += 22
        if not restrict or len(route_view.columns):
            route_view.to_excel(writer, index=False, sheet_name=safe_sheet_name("Recommended Routes", used_sheets))
        for sheet in writer.sheets.values():
            if columns is not None and sheet.title != "Schedule Details":
                names = list(route_view) if sheet.title == "Recommended Routes" else schedule_columns
                sheet.freeze_panes = "A2"
                sheet.auto_filter.ref = f"A1:{get_column_letter(len(names))}{sheet.max_row}"
                for position, name in enumerate(names, start=1):
                    width = {"Address": 34, "Store Address": 34, "Notes": 46, "Technician": 26}.get(name, 17)
                    sheet.column_dimensions[get_column_letter(position)].width = max(width, len(name) + 5)
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    return buffer.getvalue()


def render_pmt_schedule_pdf(draft, destination, title, technician=None, *, saved_run=False):
    draft = distinguish_technicians(draft)
    if not saved_run:
        draft = canonicalize_pmt_export_draft(draft)
    schedule_view, route_view = pmt_export_views(draft, saved_run=saved_run)
    map_draft = draft
    doc = SimpleDocTemplate(destination, pagesize=landscape(letter), rightMargin=24, leftMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("Small", parent=styles["Normal"], fontSize=7, leading=8)
    section_style = ParagraphStyle("PMTSection", parent=styles["Heading2"], fontSize=11, leading=13, spaceAfter=6)
    story = [
        Paragraph(escape(title), styles["Title"]),
        Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles["Normal"]),
    ]
    if technician:
        story.append(Paragraph(escape(f"Technician: {technician}"), styles["Normal"]))
    story.append(Spacer(1, 10))
    if schedule_view.empty:
        story.append(Paragraph("No PMT schedule records are available.", styles["Normal"]))
    else:
        for tech_index, tech in enumerate(sorted(schedule_view["Technician"].dropna().unique())):
            if tech_index and not technician:
                story.append(PageBreak())
            tech_schedule = schedule_view[schedule_view["Technician"] == tech]
            for month in tech_schedule["Month"].drop_duplicates().tolist():
                group = tech_schedule[tech_schedule["Month"] == month]
                story.append(Paragraph(escape(f"{tech} - {month}"), section_style))
                rows = [["Stop", "Store/Site", "Address", "City", "State"]]
                for _, row in group.iterrows():
                    rows.append([row["Stop Number"], row["Store/Site Number"], Paragraph(escape(str(row["Address"] or "")), small), row["City"], row["State"]])
                table = Table(rows, repeatRows=1, colWidths=[36, 62, 310, 110, 42])
                table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]))
                story.append(table)
                map_group = map_draft[(map_draft["technician"] == tech) & (map_draft["month"] == month)].copy() if not map_draft.empty else pd.DataFrame()
                route_image = pmt_route_map_png(map_group, f"{tech} - {month}", width=900, height=430)
                if route_image is not None:
                    story.append(Spacer(1, 6))
                    story.append(ReportLabImage(route_image, width=520, height=248))
                story.append(Spacer(1, 8))
        story.append(PageBreak())
        story.append(Paragraph("Saved Route Order", styles["Heading1"]))
        for route_type in route_view["Route Type"].drop_duplicates().tolist():
            story.append(Paragraph(route_type, styles["Heading2"]))
            story.append(Spacer(1, 6))
            route_type_view = route_view[route_view["Route Type"] == route_type]
            for tech in sorted(route_type_view["Technician"].dropna().unique()):
                tech_routes = route_type_view[route_type_view["Technician"] == tech]
                for month in tech_routes["Month"].drop_duplicates().tolist():
                    group = tech_routes[tech_routes["Month"] == month]
                    story.append(Paragraph(escape(f"{tech} - {month}"), section_style))
                    rows = [["Order", "Store", "Address", "From Home", "From Previous", "Drive Time"]]
                    for _, row in group.iterrows():
                        rows.append([row["Route Order"], row["Store Number"], Paragraph(escape(str(row["Store Address"] or "")), small), row["Distance From Home"], row["Distance From Previous Stop"], row["Estimated Drive Time"] or "Unavailable"])
                    table = Table(rows, repeatRows=1, colWidths=[36, 62, 250, 82, 92, 110])
                    table.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 7),
                        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]))
                    story.append(table)
                    story.append(Spacer(1, 8))
    doc.build(story)
