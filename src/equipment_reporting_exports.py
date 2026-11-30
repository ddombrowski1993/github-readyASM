"""Read-only, formatted exports of the reporting engine's selected tables."""
from datetime import datetime
from io import BytesIO
import re
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

GREEN = "174C39"
PALE = "F1F5F3"
PERCENT_FIELDS = {"completion", "assigned_completion", "store_completion", "share_under_selection",
                  "workload_vs_region", "workload_vs_team", "open_pct", "team_backlog_share",
                  "accepted_pct", "wip_pct", "closed_pct"}
HEADINGS = {
    "wo": "WO Number", "wip": "Work In Progress", "asm": "ASM", "rsm": "RSM", "director": "Director",
    "technician": "Technician", "total": "Total WOs (all statuses)", "eligible": "Eligible WOs",
    "closed": "Done · Closed Complete WOs", "open": "Still to do · Accepted + Work In Progress WOs",
    "cancelled": "Cancelled WOs", "unknown": "Other / unrecognized status WOs", "completion": "Completion %",
    "technicians": "Technicians With Work Orders", "workload": "Avg WOs per Technician",
    "open_per_tech": "Open WOs per Technician", "workload_vs_region": "Workload vs. Region",
    "workload_vs_team": "Workload vs. Team", "benchmark_closed": "Completed at Regional Average",
    "closed_gap": "Above/Below Regional Benchmark", "completion_difference_pp": "Completion Difference (pp)",
    "insight": "Performance Insight", "description": "PM Description", "dispatched": "Month Dispatched",
    "store_completion": "Fully Completed Store %", "current_pmt": "Current PMT",
    "assigned_completion": "Scheduled Technician Completion %",
    "total_assigned": "Scheduled Technician WOs (all statuses)",
    "eligible_assigned": "Scheduled Technician Eligible WOs",
    "closed_assigned": "Scheduled Technician Done · Closed Complete WOs",
    "open_assigned": "Scheduled Technician Still to do · Accepted + Work In Progress WOs",
    "cancelled_assigned": "Scheduled Technician Cancelled WOs",
    "unknown_assigned": "Scheduled Technician Other / Unrecognized Status WOs",
    "open_pct": "Open %", "team_backlog_share": "Share of Team Backlog", "assigned": "Assigned WOs",
    "equipment": "Equipment PM", "stores": "Stores Affected", "technicians": "Technicians Affected",
    "accepted_pct": "Accepted %", "wip_pct": "Work In Progress %",
    "closed_pct": "Closed Complete %", "display_total": "Total WOs Dispatched",
}


def percentage(column):
    return column in PERCENT_FIELDS or bool(re.fullmatch(r"[A-Z][a-z]{2} 20\d\d", str(column)))


def label(column):
    return HEADINGS.get(column, str(column).replace("_", " ").title())


def present(value, column):
    if pd.isna(value):
        return "N/A"
    if percentage(column) and isinstance(value, (int, float)):
        return f"{value:.1%}"
    if isinstance(value, float):
        return f"{value:,.1f}"
    return str(value)


def excel_report(title, context, tables):
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in tables.items():
            sheet_name = re.sub(r"[\[\]:*?/\\]", "-", name)[:31]
            frame.rename(columns=label).to_excel(writer, sheet_name=sheet_name, index=False, startrow=4)
            ws = writer.sheets[sheet_name]
            columns = max(1, len(frame.columns))
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
            ws.cell(1, 1, title)
            ws.cell(1, 1).font = Font(color="FFFFFF", bold=True, size=16)
            ws.cell(1, 1).fill = PatternFill("solid", fgColor=GREEN)
            ws.row_dimensions[1].height = 25
            ws.cell(2, 1, context)
            ws.cell(3, 1, f"Generated {datetime.now():%Y-%m-%d %H:%M}  |  {name}")
            ws.freeze_panes = "A6"
            ws.auto_filter.ref = f"A5:{get_column_letter(columns)}{max(5, ws.max_row)}"
            for position, column in enumerate(frame.columns, 1):
                letter = get_column_letter(position)
                ws.column_dimensions[letter].width = 66 if column == "description" else min(32, max(15, len(label(column)) + 3))
                header = ws.cell(5, position)
                header.font = Font(color="FFFFFF", bold=True)
                header.fill = PatternFill("solid", fgColor=GREEN)
                header.alignment = Alignment(wrap_text=True)
                for row in range(6, ws.max_row + 1):
                    cell = ws.cell(row, position)
                    if cell.data_type == "f":
                        cell.data_type = "s"
                    if row % 2 == 0:
                        cell.fill = PatternFill("solid", fgColor=PALE)
                    cell.alignment = Alignment(vertical="top", wrap_text=column == "description")
                    if percentage(column) and isinstance(cell.value, (int, float)):
                        cell.number_format = "0.0%"
                    if column == "description":
                        ws.row_dimensions[row].height = min(240, max(16, 15 * ((len(str(cell.value or "")) + 60) // 61)))
                if percentage(column) and column not in {"workload_vs_region", "workload_vs_team"} and ws.max_row > 5:
                    ws.conditional_formatting.add(f"{letter}6:{letter}{ws.max_row}", ColorScaleRule(
                        start_type="num", start_value=0, start_color="F5B6AC",
                        mid_type="num", mid_value=.5, mid_color="FFF0A0",
                        end_type="num", end_value=1, end_color="83C7A5",
                    ))
            ws.row_dimensions[5].height = 28
            ws.print_title_rows = "1:5"
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.orientation = "landscape"
            ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
            if name == "Team Performance" and "completion" in frame and "technician" in frame and 1 <= len(frame) <= 30:
                chart = BarChart()
                chart.title = "Technician completion"
                chart.y_axis.numFmt = "0%"
                chart.add_data(Reference(ws, min_col=frame.columns.get_loc("completion") + 1, min_row=5, max_row=ws.max_row), titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=frame.columns.get_loc("technician") + 1, min_row=6, max_row=ws.max_row))
                ws.add_chart(chart, f"{get_column_letter(columns + 2)}5")
            if name == "Team Outstanding Equipment PMs" and {"equipment", "open"}.issubset(frame.columns) and not frame.empty:
                chart = BarChart()
                chart.type = "bar"
                chart.style = 10
                chart.title = "Outstanding Equipment PMs"
                chart.x_axis.title = "Open WOs"
                chart.add_data(Reference(ws, min_col=frame.columns.get_loc("open") + 1, min_row=5, max_row=ws.max_row), titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=frame.columns.get_loc("equipment") + 1, min_row=6, max_row=ws.max_row))
                chart.height = min(14, max(6, len(frame) * .35))
                chart.width = 13
                ws.add_chart(chart, f"{get_column_letter(columns + 2)}5")
    return buffer.getvalue()


def pdf_report(title, context, tables):
    buffer = BytesIO()
    page = SimpleDocTemplate(buffer, pagesize=landscape(letter), leftMargin=30, rightMargin=30, topMargin=33, bottomMargin=32)
    styles = getSampleStyleSheet()
    heading = ParagraphStyle("EquipmentHeading", parent=styles["Heading2"], textColor=colors.HexColor("#" + GREEN))
    cell = ParagraphStyle("EquipmentCell", parent=styles["Normal"], fontSize=8, leading=10, splitLongWords=True)
    header = ParagraphStyle("EquipmentHeader", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
    story = [Paragraph(escape(title), styles["Title"]), Paragraph(escape(context), styles["Normal"]),
             Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M}", styles["Normal"]), Spacer(1, 10)]

    def paragraph(value, style):
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    def horizontal_bars(frame, category, value, chart_title, percent=False):
        if frame.empty or category not in frame or value not in frame:
            return None
        top = frame[[category, value]].dropna().sort_values(value, ascending=False).head(12)
        if top.empty:
            return None
        width, row_height = page.width, 17
        drawing = Drawing(width, 30 + len(top) * row_height)
        drawing.add(String(0, drawing.height - 12, escape(chart_title), fontName="Helvetica-Bold", fontSize=10,
                           fillColor=colors.HexColor("#" + GREEN)))
        maximum = max(float(top[value].max()), 1e-9)
        bar_x, bar_width, first_y = 205, width - 260, drawing.height - 34
        for index, row in enumerate(top.itertuples(index=False, name=None)):
            label_text, amount = str(row[0]), float(row[1])
            y = first_y - index * row_height
            drawing.add(String(0, y + 2, escape(label_text[:32]), fontName="Helvetica", fontSize=7, fillColor=colors.black))
            used = max(1, bar_width * amount / maximum)
            drawing.add(Rect(bar_x, y, used, 10, fillColor=colors.HexColor("#" + GREEN), strokeColor=None))
            text = f"{amount:.1%}" if percent else f"{amount:,.0f}"
            drawing.add(String(min(width - 34, bar_x + used + 4), y + 2, text, fontName="Helvetica-Bold", fontSize=7,
                               fillColor=colors.HexColor("#" + GREEN)))
        return drawing

    for name, frame in tables.items():
        story.append(Paragraph(escape(name), heading))
        if frame.empty:
            story.append(Paragraph("No matching records.", styles["Normal"]))
            continue
        chart = None
        if name == "Executive Summary" and {"closed", "open"}.issubset(frame.columns):
            status = pd.DataFrame({"Status": ["Closed Complete", "Open"], "WOs": [frame.iloc[0]["closed"], frame.iloc[0]["open"]]})
            chart = horizontal_bars(status, "Status", "WOs", "Work order status")
        elif name == "Team Performance" and {"technician", "completion"}.issubset(frame.columns):
            chart = horizontal_bars(frame, "technician", "completion", "Technician completion", percent=True)
        elif name == "Team Outstanding Equipment PMs" and {"equipment", "open"}.issubset(frame.columns):
            chart = horizontal_bars(frame, "equipment", "open", "Team outstanding equipment PMs")
        if chart is not None:
            story.extend([chart, Spacer(1, 8)])
        identifiers = [column for column in ("wo", "store", "technician", "scheduled_technician", "scheduled_month", "asm", "rsm", "director") if column in frame]
        first = list(frame.columns[:9])
        remaining = [column for column in frame.columns[9:] if column not in identifiers[:2]]
        repeated = identifiers[:2] or [first[0]]
        blocks = [first, *[repeated + remaining[start:start + 9 - len(repeated)] for start in range(0, len(remaining), 9 - len(repeated))]]
        for block in blocks:
            subset = frame[block]
            data = [[paragraph(label(column), header) for column in subset.columns]]
            data.extend([
                [paragraph(present(value, column), cell) for value, column in zip(row, subset.columns)]
                for row in subset.itertuples(index=False, name=None)
            ])
            weights = [3 if column == "description" else 1.2 if column in {"wo", "technician", "insight"} else 1 for column in subset.columns]
            table = LongTable(data, colWidths=[page.width * weight / sum(weights) for weight in weights],
                              repeatRows=1, splitInRow=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + GREEN)),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#" + PALE)]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), .5, colors.HexColor("#" + GREEN)),
            ]))
            story.extend([table, Spacer(1, 10)])

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#" + GREEN))
        canvas.drawString(30, 17, "Field Planner  |  Equipment Reporting")
        canvas.drawRightString(doc.pagesize[0] - 30, 17, f"Page {doc.page}")

    page.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
