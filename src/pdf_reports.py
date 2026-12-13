from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.platypus.doctemplate import FrameActionFlowable

from src.database import log_action


REPORT_DIR = Path("reports")
REPORT_DIR.mkdir(exist_ok=True)


def _cell_text(value, max_chars=220):
    text = str(value if value is not None else "")
    if max_chars and len(text) > max_chars:
        text = text[:max_chars] + "..."
    return escape(text).replace("\n", "<br/>")


def fit_pdf_table(rows, available_width, font_size=7, header_color="#1f2937", *, complete=False):
    if not rows:
        rows = [["No records"]]
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "PdfTableBody",
        parent=styles["BodyText"],
        fontSize=font_size,
        leading=font_size + 1,
        wordWrap="CJK",
        splitLongWords=True,
    )
    header = ParagraphStyle(
        "PdfTableHeader",
        parent=body,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )
    col_count = max(len(rows[0]), 1)
    col_widths = [available_width / col_count] * col_count
    if complete:
        col_widths = [40] + [(available_width - 40) / (col_count - 1)] * (col_count - 1)
    wrapped_rows = []
    for row_index, row in enumerate(rows):
        padded = list(row) + [""] * (col_count - len(row))
        style = header if row_index == 0 else body
        wrapped_rows.append([Paragraph(_cell_text(value, None if complete else 220), style) for value in padded[:col_count]])
    table = Table(wrapped_rows, repeatRows=1, colWidths=col_widths, hAlign="LEFT", splitByRow=True)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_color)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("LINEBELOW" if complete else "GRID", (0, 0), (-1, 0 if complete else -1), 0.25, colors.HexColor("#d1d5db")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), font_size),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ]
        )
    )
    return table


def _cell_parts(value):
    """Keep even a long multiline note shorter than a page per continuation row."""
    text = "" if value is None or (pd.api.types.is_scalar(value) and pd.isna(value)) else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    offset = 0
    while offset < len(text):
        chunk = text[offset:offset + 240]
        if chunk.count("\n") > 10:
            chunk = "\n".join(chunk.split("\n")[:10]) + "\n"
        yield chunk
        offset += len(chunk)


class ReportDetails(FrameActionFlowable):
    """Create bounded tables on demand instead of materializing a report's cells all at once."""
    def __init__(self, frame, width, columns=8, start=0):
        self.data = frame
        self.width = width - 12
        self.columns = min(8, max(1, columns))
        self.start = start

    def frameAction(self, frame):
        from itertools import zip_longest

        end = min(len(self.data), self.start + 32)
        fields = len(self.data.columns)
        caption = ParagraphStyle("DetailRange", fontName="Helvetica-Bold", fontSize=8,
                                 textColor=colors.HexColor("#047857"), spaceBefore=8, spaceAfter=4,
                                 keepWithNext=True)
        for left in range(0, fields, self.columns):
            right = min(left + self.columns, fields)
            batch = self.data.iloc[self.start:end, left:right]
            heading = f"Records {self.start + 1}–{end} of {len(self.data)}"
            if fields > self.columns:
                heading += f" · Fields {left + 1}–{right} of {fields}"
            labels = [str(name).replace("_", " ") for name in batch.columns]
            rows = [["Row", *labels]]
            for number, record in enumerate(batch.itertuples(index=False, name=None), self.start + 1):
                parts = zip_longest(*map(_cell_parts, record), fillvalue="")
                rows.append([number, *next(parts, ())])
                rows.extend([f"{number} cont.", *rest] for rest in parts)
            frame.add_generated_content(Paragraph(heading, caption),
                                        fit_pdf_table(rows, self.width, header_color="#101828", complete=True))
        if end < len(self.data):
            frame.add_generated_content(ReportDetails(self.data, self.width + 12, self.columns, end))


def fit_pdf_dataframe(df, available_width, max_columns=9, max_rows=80, font_size=7, header_color="#1f2937"):
    table_df = df.copy().fillna("")
    if len(table_df.columns) > max_columns:
        table_df = table_df.iloc[:, :max_columns]
    shown = table_df.head(max_rows) if max_rows is not None else table_df
    rows = [list(table_df.columns)] + shown.astype(str).values.tolist()
    return fit_pdf_table(rows, available_width, font_size=font_size, header_color=header_color)


def build_pdf_document(destination, title, df, notes="", max_rows=80, *, max_columns=9):
    doc = SimpleDocTemplate(destination, pagesize=landscape(letter), rightMargin=32, leftMargin=32, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(escape(title), styles["Title"]),
        Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles["Normal"]),
    ]
    if notes:
        story.append(Paragraph(notes, styles["Normal"]))
    story.append(Spacer(1, 12))
    if df.empty:
        story.append(Paragraph("No records matched the selected filters.", styles["Normal"]))
    elif max_rows is None:
        story.append(ReportDetails(df, doc.width, max_columns))
    else:
        story.append(fit_pdf_dataframe(df, doc.width, max_columns=max_columns, max_rows=max_rows, font_size=7))
    doc.build(story)


def build_pdf_report(title, df, filename, notes=""):
    path = REPORT_DIR / filename
    build_pdf_document(str(path), title, df, notes)
    log_action("PDF exported", "reports", description=title)
    return path


def pdf_bytes(path):
    return Path(path).read_bytes()
