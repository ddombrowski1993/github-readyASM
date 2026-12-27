"""Read-only destination previews and exports of one saved personal route version."""
from io import BytesIO
import math
from pathlib import Path
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pandas as pd

from src.exports import excel_bytes


def workbook(filename, content, sheet=""):
    from src.smart_import import header_score, key, read_raw_sheet, sheet_names

    suffix = Path(filename).suffix.lower()
    if suffix not in (".csv", ".xlsx", ".xlsm", ".xls"):
        raise ValueError("Choose an Excel workbook or CSV file.")
    upload = BytesIO(content)
    upload.name = filename
    try:
        if suffix in (".xlsx", ".xlsm"):
            with ZipFile(upload) as archive:
                if sum(f.file_size for f in archive.infolist()) > 20 * 1024 * 1024:
                    raise ValueError("Use a smaller workbook.")
            upload.seek(0)
        names = sheet_names(upload)
        selected = sheet or names[0]
        if selected not in names:
            raise ValueError("Unknown sheet.")
        if suffix == ".csv":
            # Sniffer infers a letter as a delimiter on many one-column CSVs.
            header = content.decode("utf-8-sig").splitlines()[0]
            delimiter = next((ch for ch in [",", "\t", ";", "|"] if ch in header), ",")
            raw = pd.read_csv(upload, header=None, dtype=str, sep=delimiter, keep_default_na=False)
        else:
            raw = read_raw_sheet(upload, selected)
    except Exception:
        raise ValueError("Cannot read the sheet. Use a small, unprotected Excel or UTF-8 CSV file.") from None

    # The general inventory scanner requires multiple columns and a number.
    # Personal lists can have just one column. Only accept exact header aliases.
    fields = ("store_number", "address", "city", "state", "zip")
    aliases = {"fulladdress": "address", "storenumbers": "store_number", "addresses": "address"}
    candidates = []
    for i, values in enumerate(raw.head(20).values):
        mapping = {}
        for j, value in enumerate(values):
            normalized = re.sub("[^a-z0-9]", "", key(str(value)))
            field = aliases.get(normalized) or next((f for f in fields if header_score(str(value), f) == 100), None)
            if field:
                mapping.setdefault(field, []).append(j)
        if "address" in mapping or "store_number" in mapping:
            candidates.append((i, mapping))
    if candidates:
        header, columns = max(candidates, key=lambda item: len(item[1]))
        if any(len(col) != 1 for col in columns.values()):
            raise ValueError("Multiple columns match the same field. Keep one column per address field and store number.")
    elif raw.shape[1] == 1:
        header, columns = -1, {"input": [0]}
    else:
        raise ValueError("Use Store Number or Address headers. City, State and ZIP are optional.")
    rows = []
    for i, values in enumerate(raw.iloc[header + 1:].fillna("").values, header + 2):
        row = {name: str(values[idx[0]]).strip() for name, idx in columns.items()}
        if not any(row.values()):
            continue
        if any(len(v) > 400 for v in row.values()):
            raise ValueError(f"Check long values in row {i}.")
        for field in ("zip", "store_number"):
            if field in row:
                row[field] = re.sub(r"^(\d+)\.0$", r"\1", row[field])
        if row.get("zip", "").isdigit():
            row["zip"] = row["zip"].zfill(5)
        rows.append(dict(row, row=i))
        if len(rows) > 1000:
            raise ValueError("Preview at most 1,000 rows at a time.")
    return dict(sheets=names, sheet=selected, columns=list(columns), rows=rows)


def export_rows(route):
    def item(sequence, point, status, distance=0, minutes=0):
        city, state, zipcode = (point.get(field) or "" for field in ("city", "state", "zip"))
        full = ", ".join(filter(None, (point.get("address"), city, (state + " " + zipcode).strip())))
        return {"Stop": sequence, "Store number": point.get("store_number", ""),
                "Destination": point.get("label", "Store"), "Full address": full,
                "City": city, "State": state, "ZIP": zipcode,
                "Latitude": point["latitude"], "Longitude": point["longitude"],
                "Miles": distance, "Minutes": minutes, "Status": status}

    rows = [item("Start", route["start"], "Start")]
    skipped = []
    restarts = {r["after"]: r for r in route.get("restarts", [])}
    for i, stop in enumerate(route["stops"], 1):
        if stop.get("skipped"):
            skipped.append(item("", stop, "Skipped", None, None))
            continue
        status = "Visited" if stop.get("visit_id") else "Reached" if stop.get("arrived") else "Remaining"
        rows.append(item(i, stop, status, stop["miles"], stop["minutes"]))
        if i in restarts:
            r = restarts[i]
            rows.append(item("R", r, "Resume", r["miles"], r["minutes"]))
    if route["end"] == "last":
        rows[-1]["Status"] += " / Finish"
    else:
        end = route["start"] if route["end"] == "same" else route["end"]
        rows.append(item("End", end, "Finish", route["return_miles"], route["return_minutes"]))
    return rows + skipped


def diagram(rows):
    """Project real coordinates locally. Private endpoints never go to a tile server for PDF export."""
    from reportlab.graphics.shapes import Drawing, Circle, Line, Rect, String
    from reportlab.lib.colors import HexColor, white

    points = [r for r in rows if r["Status"] != "Skipped"]
    ratio = math.cos(math.radians(sum(r["Latitude"] for r in points) / len(points)))
    xs = [r["Longitude"] * ratio for r in points]
    ys = [r["Latitude"] for r in points]
    scale = min(490 / max(1e-8, max(xs)-min(xs)), 148 / max(1e-8, max(ys)-min(ys)))
    path = [(260 + (x - (min(xs)+max(xs))/2)*scale, 92 + (y - (min(ys)+max(ys))/2)*scale)
            for x, y in zip(xs, ys)]
    graphic = Drawing(520, 184)
    graphic.add(Rect(0, 0, 520, 184, fillColor=HexColor("#f1f5f9"), strokeColor=None))
    graphic.add(String(10, 168, "NORTH", fontSize=8, fillColor=HexColor("#64748b")))
    for a, b in zip(path, path[1:]):
        graphic.add(Line(*a, *b, strokeColor=HexColor("#64748b"), strokeWidth=2))
    for i, ((x, y), row) in enumerate(zip(path, points)):
        label = str(row["Stop"])
        if label == "End" and path[0] == path[-1]:
            label = "S/E"
        color = "#7046aa" if not label.isdigit() else "#08775c" if row["Status"].startswith(("Visited", "Reached")) else "#2461c2"
        graphic.add(Circle(x, y, 12, fillColor=HexColor(color), strokeColor=white))
        graphic.add(String(x, y - 3, label, textAnchor="middle", fontName="Helvetica-Bold", fontSize=8, fillColor=white))
    return graphic


def export_route(route, kind):
    rows = export_rows(route)
    estimate = "OSRM road estimates · no live traffic" if route.get("road") else f"Straight-line estimates at {route['speed']} mph"
    if kind == "xlsx":
        rows.append({"Stop": "Total", "Destination": route["name"], "Miles": route["miles"],
                     "Minutes": route["minutes"], "Status": estimate})
        frame = pd.DataFrame(rows).assign(Date=str(route["day"]))
        return excel_bytes(frame.map(lambda v: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v))
    if kind != "pdf":
        raise ValueError("Choose Excel or PDF.")
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

    output = BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(output, topMargin=38, leftMargin=30, rightMargin=30, bottomMargin=36)
    total = sum(not s.get("skipped") for s in route["stops"])
    story = [Paragraph(escape(route["name"]), styles["Title"]),
             Paragraph(f"{route['day']} &nbsp; | &nbsp; {total} destinations &nbsp; | &nbsp; "
                       f"{route['miles']} mi &nbsp; | &nbsp; ~{route['minutes']} min", styles["Heading3"]),
             Paragraph(estimate + ". Lines show sequence only. Use navigation for directions.", styles["Normal"]),
             Spacer(1, 10), diagram(rows), Spacer(1, 12)]
    table = [["Stop", "Destination", "Full address", "Miles", "Min", "Status"]]
    for r in rows:
        name = f"Store {r['Store number']}" if r["Store number"] else r["Destination"]
        address = r["Full address"] or f"{r['Latitude']}, {r['Longitude']}"
        table.append([Paragraph(escape(str(v)), styles["BodyText"]) if v is not None else ""
                      for v in (r["Stop"], name, address, r["Miles"], r["Minutes"], r["Status"])])
    story.append(Table(table, colWidths=[41, 90, 216, 46, 38, 89], repeatRows=1, style=[
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#134f46")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eff6f5")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    doc.build(story)
    return output.getvalue()
