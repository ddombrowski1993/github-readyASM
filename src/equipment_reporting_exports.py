"""Read-only, formatted exports of the reporting engine's selected tables."""
from datetime import datetime
from io import BytesIO
from textwrap import wrap
import re
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule, DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

GREEN = "174C39"
PALE = "F1F5F3"
GREEN_BAND = "198754"
YELLOW_BAND = "E6A700"
ORANGE_BAND = "E67E22"
RED_BAND = "C83E4D"
PERCENT_FIELDS = {"completion", "assigned_completion", "store_completion", "share_under_selection",
                  "workload_vs_region", "workload_vs_team", "open_pct", "team_backlog_share",
                  "accepted_pct", "wip_pct", "closed_pct"}
HEADINGS = {
    "wo": "WO Number", "wip": "Work In Progress", "asm": "ASM", "rsm": "RSM", "director": "Director",
    "technician": "Technician", "total": "Total WOs (all statuses)", "eligible": "Eligible WOs",
    "closed": "Done · Closed Complete WOs", "open": "Still to do · Accepted + Work In Progress WOs",
    "accepted": "Accepted WOs", "cancelled": "Cancelled WOs", "unknown": "Other / unrecognized status WOs",
    "completion": "Completion %", "raw_portfolio_change": "Raw Portfolio Change (pp)",
    "earlier_portfolio": "In Earlier Portfolio", "later_portfolio": "In Later Portfolio",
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
            summary = ws.cell(2, 1, context)
            summary.data_type = "s"
            ws.cell(3, 1, f"Generated {datetime.now():%Y-%m-%d %H:%M}  |  {name}")
            ws.freeze_panes = "A6"
            ws.auto_filter.ref = f"A5:{get_column_letter(columns)}{max(5, ws.max_row)}"
            for position, column in enumerate(frame.columns, 1):
                letter = get_column_letter(position)
                ws.column_dimensions[letter].width = 66 if column in {"description", "exclusion_reason"} else min(32, max(15, len(label(column)) + 3))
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
                if column in {"completion", "assigned_completion", "store_completion"} and ws.max_row > 5:
                    area = f"{letter}6:{letter}{ws.max_row}"
                    ws.conditional_formatting.add(area, CellIsRule(operator="lessThan", formula=["0.7"],
                                                                   fill=PatternFill("solid", fgColor=RED_BAND)))
                    ws.conditional_formatting.add(area, CellIsRule(operator="between", formula=["0.7", "0.8"],
                                                                   fill=PatternFill("solid", fgColor=ORANGE_BAND)))
                    ws.conditional_formatting.add(area, CellIsRule(operator="between", formula=["0.8", "0.9"],
                                                                   fill=PatternFill("solid", fgColor=YELLOW_BAND)))
                    ws.conditional_formatting.add(area, CellIsRule(operator="greaterThanOrEqual", formula=["0.9"],
                                                                   fill=PatternFill("solid", fgColor="A9DFC0")))
                    ws.conditional_formatting.add(area, DataBarRule(start_type="num", start_value=0,
                                                                    end_type="num", end_value=1,
                                                                    color=GREEN_BAND, showValue=True))
            if "\n" in context and columns > 1:
                end = min(8, columns)
                ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=end)
                width = sum(ws.column_dimensions[get_column_letter(i)].width for i in range(1, end + 1))
                lines = sum(max(1, len(wrap(line, int(width * .85)))) for line in context.splitlines())
                summary.alignment = Alignment(vertical="top", wrap_text=True)
                ws.row_dimensions[2].height = min(405, 16 * lines + 4)
            ws.row_dimensions[5].height = 28
            ws.print_title_rows = "1:5"
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.orientation = "landscape"
            ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
            if name == "Team Performance" and "completion" in frame and "technician" in frame and 1 <= len(frame) <= 60:
                chart = BarChart()
                chart.type = "bar"
                chart.title = "Technician completion"
                chart.x_axis.title = "Completion %"
                chart.x_axis.scaling.min = 0
                chart.x_axis.scaling.max = 1
                chart.x_axis.numFmt = "0%"
                chart.add_data(Reference(ws, min_col=frame.columns.get_loc("completion") + 1, min_row=5, max_row=ws.max_row), titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=frame.columns.get_loc("technician") + 1, min_row=6, max_row=ws.max_row))
                chart.height = min(18, max(7, len(frame) * .35))
                chart.width = 16
                ws.add_chart(chart, f"{get_column_letter(columns + 2)}5")
            if name == "Executive Summary" and {"closed", "accepted", "wip"}.issubset(frame.columns):
                chart = BarChart()
                chart.type = "bar"
                chart.title = "Work order status · one work order per status"
                chart.x_axis.title = "Work orders"
                ws.cell(5, columns + 1, "Status")
                ws.cell(5, columns + 2, "Work Orders")
                for row_index, field in enumerate(("closed", "accepted", "wip"), 6):
                    ws.cell(row_index, columns + 1, HEADINGS[field])
                    ws.cell(row_index, columns + 2, int(frame.iloc[0][field]))
                chart.add_data(Reference(ws, min_col=columns + 2, min_row=5, max_row=8), titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=columns + 1, min_row=6, max_row=8))
                chart.height, chart.width = 7, 14
                ws.add_chart(chart, f"{get_column_letter(columns + 2)}8")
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
    page = SimpleDocTemplate(buffer, pagesize=landscape(letter), leftMargin=34, rightMargin=34, topMargin=38, bottomMargin=36)
    styles = getSampleStyleSheet()
    heading = ParagraphStyle("EquipmentHeading", parent=styles["Heading2"], textColor=colors.HexColor("#" + GREEN),
                             spaceBefore=12, spaceAfter=7)
    cell = ParagraphStyle("EquipmentCell", parent=styles["Normal"], fontSize=8.5, leading=11, splitLongWords=True)
    header = ParagraphStyle("EquipmentHeader", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
    title_style = ParagraphStyle("EquipmentReportTitle", parent=styles["Title"], textColor=colors.white,
                                 fontSize=20, leading=24, alignment=0)
    story = [Table([[Paragraph(escape(title), title_style)]], colWidths=[page.width], rowHeights=[42],
                   style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + GREEN)),
                                     ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 14)])),
             Spacer(1, 8), Paragraph(escape(context).replace("\n", "<br/>"), styles["Heading4"]),
             Paragraph(f"Generated {datetime.now():%B %d, %Y at %I:%M %p}", styles["Normal"]), Spacer(1, 10)]

    def paragraph(value, style):
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    def horizontal_bars(frame, category, value, chart_title, percent=False):
        if frame.empty or category not in frame or value not in frame:
            return None
        top = frame[[category, value]].dropna().sort_values(value, ascending=False, kind="stable").head(15)
        if top.empty:
            return None
        width, row_height = page.width, 24
        drawing = Drawing(width, 38 + len(top) * row_height)
        drawing.add(String(0, drawing.height - 14, escape(chart_title), fontName="Helvetica-Bold", fontSize=11,
                           fillColor=colors.HexColor("#" + GREEN)))
        maximum = 1.0 if percent else max(float(top[value].max()), 1e-9)
        label_width = min(210, max(145, width * .27))
        bar_x, bar_width, first_y = label_width + 8, width - label_width - 60, drawing.height - 39
        for index, row in enumerate(top.itertuples(index=False, name=None)):
            label_text, amount = str(row[0]), float(row[1])
            y = first_y - index * row_height
            drawing.add(String(0, y + 2, escape(label_text[:36]), fontName="Helvetica", fontSize=8, fillColor=colors.black))
            used = max(1, bar_width * max(0, amount) / maximum)
            if percent:
                band = GREEN_BAND if amount >= .9 else YELLOW_BAND if amount >= .8 else ORANGE_BAND if amount >= .7 else RED_BAND
            elif "completion" in chart_title.casefold():
                band = GREEN_BAND if amount >= .9 else YELLOW_BAND if amount >= .8 else ORANGE_BAND if amount >= .7 else RED_BAND
            elif "outstanding" in chart_title.casefold() or "remaining" in chart_title.casefold():
                band = ORANGE_BAND
            else:
                band = GREEN_BAND
            drawing.add(Rect(bar_x, y, used, 13, fillColor=colors.HexColor("#" + band), strokeColor=None))
            text = f"{amount:.1%}" if percent else f"{amount:,.0f}"
            drawing.add(String(min(width - 42, bar_x + used + 5), y + 2, text, fontName="Helvetica-Bold", fontSize=8,
                               fillColor=colors.HexColor("#" + band)))
        return drawing

    def executive_cards(frame):
        if frame.empty:
            return None
        row = frame.iloc[0]
        choices = [("Total work orders", "total"), ("Done · Closed Complete", "closed"),
                   ("Still to do · Accepted + WIP", "open"), ("Completion", "completion"),
                   ("Stores", "stores"), ("Technicians", "technicians")]
        cards = []
        for title_text, field in choices:
            if field not in row:
                continue
            value = row[field]
            shown = f"{value:.1%}" if field == "completion" and pd.notna(value) else f"{int(value):,}" if pd.notna(value) else "N/A"
            cards.append([Paragraph(f"<font color='#{GREEN}'><b>{escape(title_text)}</b></font><br/><font size='15'><b>{shown}</b></font>", cell)])
        if not cards:
            return None
        widths = [page.width / len(cards)] * len(cards)
        table = Table([cards], colWidths=widths)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + PALE)),
                                   ("BOX", (0, 0), (-1, -1), .6, colors.HexColor("#D7E0DB")),
                                   ("INNERGRID", (0, 0), (-1, -1), .6, colors.white),
                                   ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 9),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                                   ("TOPPADDING", (0, 0), (-1, -1), 10),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        return table

    for name, frame in tables.items():
        story.append(Paragraph(escape(name), heading))
        if frame.empty:
            story.append(Paragraph("No matching records.", styles["Normal"]))
            continue
        if name == "Executive Summary":
            cards = executive_cards(frame)
            if cards is not None:
                story.extend([cards, Spacer(1, 10), Paragraph(
                    "Done means Closed Complete. Still to do means Accepted plus Work In Progress. "
                    "Cancelled and unrecognized statuses are excluded from eligible completion totals.", cell), Spacer(1, 7)])
        chart = None
        if name == "Executive Summary" and {"closed", "open"}.issubset(frame.columns):
            status_fields = [("Closed Complete · done", "closed"), ("Accepted · still to do", "accepted"),
                             ("Work In Progress · still to do", "wip")]
            status = pd.DataFrame({"Status": [title for title, field in status_fields if field in frame],
                                   "WOs": [frame.iloc[0][field] for _, field in status_fields if field in frame]})
            chart = horizontal_bars(status, "Status", "WOs", "Work order status by distinct WO")
        elif name == "Team Performance" and {"technician", "completion"}.issubset(frame.columns):
            chart = horizontal_bars(frame, "technician", "completion", "Technician completion", percent=True)
        elif name == "Team Outstanding Equipment PMs" and {"equipment", "open"}.issubset(frame.columns):
            chart = horizontal_bars(frame, "equipment", "open", "Outstanding equipment PMs · still to do")
        if chart is not None:
            story.extend([chart, Spacer(1, 8)])
        identifiers = [column for column in ("wo", "store", "technician", "scheduled_technician", "scheduled_month", "asm", "rsm", "director") if column in frame]
        repeated = identifiers[:2] or list(frame.columns[:1])
        remaining = [column for column in frame.columns if column not in repeated]
        capacity = max(2, 6 - len(repeated))
        blocks = [repeated + remaining[start:start + capacity] for start in range(0, len(remaining), capacity)] or [repeated]
        for block in blocks:
            subset = frame[block]
            data = [[paragraph(label(column), header) for column in subset.columns]]
            data.extend([
                [paragraph(present(value, column), cell) for value, column in zip(row, subset.columns)]
                for row in subset.itertuples(index=False, name=None)
            ])
            weights = [3.4 if column == "description" else 1.5 if column in {"wo", "technician", "scheduled_technician", "insight"} else 1 for column in subset.columns]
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
