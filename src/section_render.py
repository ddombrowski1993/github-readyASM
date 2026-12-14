"""Shared streaming layouts for Field Planner section downloads."""
from datetime import date, datetime, time, timezone
from io import BytesIO
from math import isfinite
import re

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from src.equipment_reporting_exports import GREEN, GREEN_BAND, PALE

NAVY = "14334D"
SHEET_ROWS = 1048575
NUM_FORMAT = {"percent": "0.0%", "minutes": "[h]:mm:ss", "date": "yyyy-mm-dd",
              "datetime": "yyyy-mm-dd hh:mm:ss", "clock": "hh:mm:ss", "id": "@"}


def clean(value):
    return re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]", " ", str(value))


def typed(value, kind):
    if value is None or isinstance(value, float) and not isfinite(value):
        return "Unavailable"
    if kind == "id":
        return str(value)
    if isinstance(value, str):
        try:
            if kind == "date":
                if len(value) == 10:
                    return date.fromisoformat(value)
                if re.fullmatch(r"\d{4}-\d\d-\d\d[T ]00:00:00(?:\.0+)?", value):
                    return date.fromisoformat(value[:10])
            if kind == "clock":
                return time.fromisoformat(value).replace(tzinfo=None)
            if kind == "datetime":
                value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime) and value.tzinfo:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def display(value, kind):
    value = typed(value, kind)
    if kind == "percent" and isinstance(value, (int, float)):
        return f"{value:.1%}"
    if kind == "minutes" and isinstance(value, (int, float)):
        seconds = round(abs(value) * 60)
        return f"{'-' if value < 0 else ''}{seconds//3600}:{seconds//60%60:02}:{seconds%60:02}"
    return f"{value:,.2f}" if isinstance(value, float) else clean(value)


def columns(table):
    return table.get("columns") or list(dict.fromkeys(key for row in table["rows"] for key in row))


def workbook(tables, metadata):
    book = Workbook(write_only=True)
    summary = book.create_sheet("Summary")
    summary.column_dimensions["A"].width = 38
    summary.column_dimensions["B"].width = 82
    summary.freeze_panes = "B2"
    shade = PatternFill("solid", fgColor=PALE)
    navy = PatternFill("solid", fgColor=NAVY)
    bold = Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")

    def cell(ws, value, kind=None, header=False, even=False):
        value = typed(value, kind)
        if kind == "minutes" and isinstance(value, (int, float)):
            value /= 1440
        if isinstance(value, str):
            value = clean(value)
            if len(value) > 32767:
                raise ValueError("A value exceeds the Excel cell limit. Choose PDF or narrow the report.")
        item = WriteOnlyCell(ws, value=value)
        if isinstance(value, str):
            item.data_type = "s"
        if kind in NUM_FORMAT:
            item.number_format = NUM_FORMAT[kind]
        if header:
            item.fill, item.font = navy, bold
        elif even:
            item.fill = shade
        if isinstance(value, str):
            item.alignment = wrap
        return item

    def note(label, value, header=False):
        summary.append([cell(summary, label, header=header), cell(summary, value, header=header)])

    note("Field Planner", "Report summary", True)
    for key, value in metadata.items():
        note(key, value)
    names = {"summary"}
    for table in tables:
        title, rows = table["title"], table["rows"]
        note(title, f"{len(rows):,} records" if rows else "No matching records", True)
        for key in ("definition", "warning", "version"):
            if table.get(key):
                note(key.title(), table[key])
        keys = columns(table)
        formats = table.get("formats", {})
        if len(keys) > 16384:
            raise ValueError("Too many columns for Excel. Choose PDF or a narrower report.")
        for start in range(0, max(1, len(rows)), SHEET_ROWS):
            end = min(start + SHEET_ROWS, len(rows))
            base = re.sub(r"[\[\]:*?/\\]", "-", title).strip(" '") or "Report"
            name = base[:31].rstrip("'")
            number = 2
            while name.casefold() in names:
                suffix = f" ({number})"
                name = base[:31-len(suffix)] + suffix
                number += 1
            names.add(name.casefold())
            note(name, f"Rows {start+1:,} to {end:,}" if rows else "No matching records")
            ws = book.create_sheet(name)
            ws.freeze_panes = "B2"
            ws.auto_filter.ref = f"A1:{get_column_letter(max(len(keys),1))}{end-start+1}"
            ws.print_title_rows = "1:1"
            for j, key in enumerate(keys, 1):
                letter = get_column_letter(j)
                ws.column_dimensions[letter].width = min(56, max(17, len(key)+3, *(
                    len(str(row.get(key, "")))+2 for row in rows[start:start+60])))
                if formats.get(key) == "percent" and rows:
                    ws.conditional_formatting.add(f"{letter}2:{letter}{end-start+1}",
                        DataBarRule(start_type="num", start_value=0, end_type="num", end_value=1, color=GREEN_BAND))
            ws.append([cell(ws, key, header=True) for key in (keys or ["Result"])])
            if not rows:
                ws.append([cell(ws, "No matching records")])
            for index in range(start, end):
                row = rows[index]
                ws.append([cell(ws, row.get(key), formats.get(key), even=index % 2 == 0) for key in keys])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def wrap_lines(value, width, font="Helvetica", size=9):
    """Wrap including long unbroken identifiers without dropping characters."""
    for line in clean(value).split("\n"):
        while len(line) > 1000 or stringWidth(line, font, size) > width:
            lo, hi = 1, min(len(line), 1000)
            while lo + 1 < hi:
                mid = (lo + hi) // 2
                if stringWidth(line[:mid], font, size) <= width:
                    lo = mid
                else:
                    hi = mid
            cut = line.rfind(" ", 0, lo+1)
            if cut < 1:
                cut = lo
            yield line[:cut]
            line = line[cut:].lstrip()
        yield line


def pdf(tables, metadata):
    """Write rows as they arrive, repeating identifiers on each column band."""
    output = BytesIO()
    width, height = landscape(letter)
    page = Canvas(output, pagesize=(width, height), pageCompression=1)
    page.setTitle("Field Planner reports")
    page.setAuthor("Field Planner")
    left = 30
    usable = width - 2 * left
    y = 0
    heading = ""

    def rectangle(x, top, w, h, color):
        page.setFillColor("#" + color)
        page.rect(x, top-h, w, h, fill=1, stroke=0)

    def write(text, x, top, size=9, color=NAVY, bold=False):
        page.setFillColor("#" + color)
        page.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        page.drawString(x, top-size, text)

    def new_page():
        nonlocal y
        if y:
            page.showPage()
        rectangle(0, height, width, 35, NAVY)
        write("FIELD PLANNER    /    REPORTS", left, height-10, 12, "FFFFFF", True)
        write(metadata["Generated"], width-185, height-12, 9, "FFFFFF")
        write(f'Page {page.getPageNumber()}', width-85, 27, 9)
        write("Field Planner    /    " + metadata["Audience"], left, 27, 9)
        y = height-48
        for line in wrap_lines(heading, usable, "Helvetica-Bold", 15):
            write(line, left, y, 15, GREEN, True)
            y -= 21
            if y < 450:
                raise ValueError("A title is too long for PDF. Choose Excel for this report.")

    def paragraph(text):
        nonlocal y
        for line in wrap_lines(text, usable):
            if y < 53:
                new_page()
            write(line, left, y)
            y -= 12
        y -= 4

    def chart(rows, keys, formats):
        """Small chart of the first results in report order, always paired with the full table."""
        nonlocal y
        category = next((field for field in ("name", "technician", "pm_technician", "scheduled_technician", "equipment",
                                             "owner_label", "vendor", "store", "status", "category", "event_type",
                                             "director", "rsm", "asm") if field in keys), None)
        measure = next((field for field in ("completion", "completion_rate", "closed", "total", "open", "open_wos",
                                            "assigned_stores", "count") if field in keys), None)
        if not category or not measure or len(rows)<2:
            return
        points = [(str(r[category]), r[measure]) for r in rows[:8] if r.get(category)
                  and isinstance(r.get(measure), (float,int)) and r[measure] >= 0]
        if len(points)<2 or len({name for name,_ in points}) < len(points):
            return
        scale = 1 if formats.get(measure) == "percent" else max(1,max(v for _,v in points))
        if y < 100 + len(points)*16:
            new_page()
        write(f"{measure.replace('_',' ').title()} by {category.replace('_',' ')}   /   First {len(points)} measured results shown",
              left, y, 10, GREEN, True)
        y -= 18
        for name, value in points:
            label = next(wrap_lines(name, 174))
            write(label if name == label else label+"...", left, y)
            rectangle(left+196, y, usable-270, 10, PALE)
            rectangle(left+196, y, (usable-270)*min(1, value/scale), 10, GREEN_BAND)
            write(display(value, formats.get(measure)), width-left-67, y)
            y -= 16
        y -= 8

    heading = tables[0]["title"] if len(tables) == 1 else "Report contents"
    new_page()
    for key, value in metadata.items():
        if key != "Generated":
            paragraph(f"{key}   {value}")
    if len(tables) > 1:
        for n, table in enumerate(tables):
            paragraph(f'{n+1}.  {table["title"]}    /    {len(table["rows"]):,} records')
    for n, table in enumerate(tables):
        heading = table["title"]
        if len(tables) > 1:
            if y < 192 or table.get("visual"):
                new_page()
            else:
                y -= 13
                for line in wrap_lines(heading, usable, "Helvetica-Bold", 15):
                    write(line, left, y, 15, GREEN, True)
                    y -= 21
        page.bookmarkPage(str(n))
        page.addOutlineEntry(heading, str(n))
        rows, formats = table["rows"], table.get("formats", {})
        keys = columns(table)
        paragraph(f'{len(rows):,} records    /    {table.get("version", "")}' if rows else "No matching records")
        for field in ("definition", "warning"):
            if table.get(field):
                paragraph(table[field])
        if not rows:
            continue
        if table.get("visual"):
            from src.gps_visual import draw_visual
            if y < 250:
                new_page()
            page.saveState()
            y = draw_visual(page, table, y, left, usable)
            page.restoreState()
        else:
            chart(rows, keys, formats)
        if not keys:
            continue
        wide = len(keys)>7
        row_width = 44 if wide else 0
        if wide:
            paragraph("Match row numbers across column groups.")
        if sum(formats.get(key)=="percent" for key in keys) > 1:
            paragraph("Green bars show the share of 100%. Text identifies values with no measurement.")
        for offset in range(1, max(2, len(keys)), 6):
            group = keys[:1] + keys[offset:offset+6]
            labels = [str(key).replace("_", " ").capitalize() if "_" in str(key) else str(key) for key in group]
            if offset > 1:
                y -= 12
            cell_width = (usable-row_width) / len(group)

            def draw(cells, header=False, even=False, number=None):
                nonlocal y
                lines = [list(wrap_lines(value, cell_width-10, "Helvetica-Bold" if header else "Helvetica")) for value in cells]
                count = max(map(len, lines))
                start = 0
                while start < count:
                    available = int((y-45)//11)
                    if available < 1 or (available < count-start and count < 38):
                        new_page()
                        if not header:
                            draw(labels, True)
                        available = int((y-45)//11)
                    end = min(count, start+available)
                    h = (end-start)*11+7
                    if header or even:
                        rectangle(left, y, usable, h, GREEN if header else PALE)
                    if wide:
                        write("Row" if header else str(number), left+4, y-3, 9,
                              "FFFFFF" if header else NAVY, True)
                    for j, values in enumerate(lines):
                        x = left + row_width + j*cell_width
                        if not header and formats.get(group[j]) == "percent" and cells[j].endswith("%"):
                            try:
                                ratio = float(cells[j][:-1])/100
                            except ValueError:
                                ratio = 0
                            rectangle(x, y, cell_width*min(1, max(0, ratio)), h, "C7EBD8")
                        for i, line in enumerate(values[start:end]):
                            write(line, x+5, y-3-i*11, 9, "FFFFFF" if header else NAVY, header)
                    y -= h
                    start = end
            header_lines = max(len(list(wrap_lines(label,cell_width-10,"Helvetica-Bold"))) for label in labels)
            if header_lines > 30:
                raise ValueError("A column header is too long for PDF. Choose Excel for this report.")
            if y < 95+11*header_lines:
                new_page()
            draw(labels, True)
            for index, row in enumerate(rows):
                draw([display(row.get(key), formats.get(key)) for key in group], even=index%2 == 0, number=index+1)
    page.save()
    return output.getvalue()
