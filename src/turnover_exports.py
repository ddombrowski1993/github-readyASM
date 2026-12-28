"""Render authorized turnover snapshots. Never query today's store or employee directory."""
from contextlib import suppress
from datetime import date
from io import BytesIO
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.textsplit import wordSplit
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

TEMPLATE = json.loads(Path(__file__).with_name("turnover_template.json").read_text(encoding="utf-8"))
TITLE = "New Site Turnover Survey"
NAVY, GREEN, MUTED, LIGHT, LINE = "132E45", "00634B", "425C70", "EBF6F2", "D8E2E9"


def _questions(template):
    return {q["id"]: q for section in template["sections"] for q in section["questions"]}


ORIGINAL = _questions(TEMPLATE)


def _template(record):
    version = record.get("template_version", 1)
    template = record.get("template", TEMPLATE)
    if version != template["version"]:
        raise ValueError("The original questionnaire is unavailable for this survey.")
    return template


def _fields(record, question):
    """Replicate the applicability rule even when rendering an older revision."""
    if question is None:
        return "Not in template", ""
    answers = record["answers"]
    key, when = question["id"], question.get("when")
    if when and answers.get(when[0]) != when[1]:
        return "Not applicable", ""
    empty = "Unanswered" if question.get("required", True) else "Optional — unanswered"
    return answers.get(key, empty), record["notes"].get(key, "")


def _excel_cell(sheet, value, *, heading=False, emphasis=False):
    cell = WriteOnlyCell(sheet, value=value)
    # Excel must treat free text as literal, including strings beginning with '='.
    if isinstance(value, str):
        cell.data_type = "s"
    if heading:
        cell.font = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
        cell.fill = PatternFill("solid", fgColor=NAVY)
    elif emphasis:
        cell.font = Font(name="Calibri", bold=True, color=GREEN, size=11)
        cell.fill = PatternFill("solid", fgColor=LIGHT)
    else:
        cell.font = Font(name="Calibri", size=11, color=NAVY)
    cell.alignment = Alignment(wrap_text=True, vertical="center")
    cell.border = Border(bottom=Side(style="thin", color=LINE))
    return cell


def _sheet(book, name, widths, freeze):
    sheet = book.create_sheet(name)
    sheet.freeze_panes = freeze
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = "1"  # US Letter
    sheet.page_setup.fitToWidth = 1 if name == "Survey" or name == "Notes" else 6
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = sheet.page_margins.right = 0.35
    sheet.page_margins.top = sheet.page_margins.bottom = 0.55
    sheet.oddHeader.left.text = "Field Planner   /   " + TITLE
    sheet.oddFooter.right.text = "Page &P of &N"
    for number, width in enumerate(widths, 1):
        col = sheet.column_dimensions[get_column_letter(number)]
        col.width = width
        col.alignment = Alignment(vertical="center", wrap_text=True)
    return sheet


def _xlsx(record):
    template = _template(record)
    questions = _questions(template)
    book = Workbook()
    book.remove(book.active)
    sheet = _sheet(book, "Survey", [16, 49, 27, 46], "C4")
    sheet.print_title_rows = "1:3"
    sheet.oddHeader.right.text = "Store " + record["store_number"]
    sheet.oddFooter.left.text = f"Completed   /   Template {template['version']}"
    for values in (("Date", date.fromisoformat(record["survey_date"]), "Completed by", record["asm"]),
                   ("Survey Type", record["survey_type"], "City and state",
                    ", ".join(x for x in (record["city"], record["state"]) if x))):
        sheet.append([_excel_cell(sheet, v, emphasis=i % 2 == 0) for i, v in enumerate(values)])
    sheet["B1"].number_format = "mm/dd/yyyy"
    sheet.append([_excel_cell(sheet, text, heading=True)
                  for text in ("Question ID", "Question Text", "Response", "Notes")])
    sheet.row_dimensions[3].height = 24
    validations = {}

    def validate(cell, options):
        formula = '"' + ",".join(options) + '"'
        # Long or punctuated custom choices cannot be represented literally as
        # an Excel inline list. The recorded response remains a literal value.
        if len(formula) > 255 or any(',' in v or '"' in v or '\n' in v for v in options):
            return
        if formula not in validations:
            rule = DataValidation(type="list", formula1=formula, allow_blank=True)
            validations[formula] = rule
            sheet.add_data_validation(rule)
        validations[formula].add(cell)

    validate("B2", ["New to Industry", "Changeover"])
    for row, key in enumerate(template["order"], 4):
        question = questions[key]
        answer, note = _fields(record, question)
        label = question["text"]
        if key in ORIGINAL and ORIGINAL[key]["text"] == label:
            label = ORIGINAL[key].get("source", label)
        sheet.append([_excel_cell(sheet, int(key)), _excel_cell(sheet, label),
                      _excel_cell(sheet, answer, emphasis=key in ("1", "2")), _excel_cell(sheet, note)])
        if question.get("options") and answer != "Not applicable":
            validate(f"C{row}", question["options"])
    sheet["C4"].number_format = "@"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def _register(book, name, headings, widths):
    sheet = _sheet(book, name, widths, "C2")
    sheet.print_title_rows = "1:1"
    sheet.print_title_cols = "A:B"
    sheet.row_dimensions[1].height = 64
    sheet.append([_excel_cell(sheet, v, heading=True) for v in headings])
    return sheet


def _literal(sheet, value):
    # Keep the common case fast when streaming hundreds of thousands of cells.
    if isinstance(value, str) and value.startswith(("=", "#")):
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"
        return cell
    return value


def consolidated(records, templates=None):
    """Stream snapshots once, retaining retired questions in historical exports."""
    supplied = sorted(templates or [TEMPLATE], key=lambda t: t["version"])
    revisions = {t["version"]: _questions(t) for t in supplied}
    # Most recent wording, followed by any older keys in their source order.
    order = list(dict.fromkeys(key for t in reversed(supplied) for key in t["order"]))
    latest = {key: question for revision in revisions.values() for key, question in revision.items()}
    book = Workbook(write_only=True)
    out = BytesIO()
    try:
        headings = ["Store Number", "Store Address", "City", "State", "Survey Date", "Survey Type",
                    "ASM", "Region", "Status", "Survey ID"] + [f'Q{k} · {latest[k]["text"]}' for k in order]
        headings.append("Template version")
        widths = [18, 40, 25, 14, 18, 22, 26, 26, 20, 42]
        for key in order:
            long_answer = any(t.get(key, {}).get("type") == "text" for t in revisions.values())
            widths.append(54 if long_answer or len(latest[key]["text"]) > 80 else 40 if key == "2" else 25)
        sheet = _register(book, "Surveys", headings, widths + [18])
        notes = _register(book, "Notes", ["Store Number", "Survey Date", "Survey ID", "Question ID",
                                         "Question Text", "Notes"], [18, 16, 42, 14, 42, 65])
        if len(revisions) > 1:
            history = _register(book, "Templates", ["Version", "Question ID", "Question Text"], [14, 16, 84])
            for template in supplied:
                version = template["version"]
                for key in template["order"]:
                    history.append([version, int(key), _literal(history, revisions[version][key]["text"])])
        count = note_count = 0
        for record in records:
            count += 1
            day = date.fromisoformat(record["survey_date"]) if record["survey_date"] else None
            summary = [record["store_number"], record["address"], record["city"], record["state"], day,
                       record["survey_type"], record["asm"], record["region"],
                       "Completed" if record["status"] == "completed" else "Draft (incomplete)", record["id"]]
            version = record.get("template_version", 1)
            questions = revisions[version]
            for key in order:
                answer, note = _fields(record, questions.get(key))
                summary.append(answer)
                if note:
                    note_count += 1
                    note_row = [record["store_number"], day, record["id"], int(key), questions[key]["text"], note]
                    notes.append([_literal(notes, val) for val in note_row])
            summary.append(version)
            sheet.append([_literal(sheet, val) for val in summary])
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(headings))}{count+1}"
        notes.auto_filter.ref = f"A1:F{note_count+1}"
        book.save(out)
    finally:
        # openpyxl removes its spools after saving. On an interrupted iteration
        # close the XML streams and remove only the files owned by this workbook.
        for page in book:
            writer = getattr(page, "_writer", None)
            if writer is not None and Path(writer.out).exists():
                if not page.closed:
                    with suppress(ValueError, OSError):
                        page.close()
                with suppress(FileNotFoundError):
                    writer.cleanup()
        book.close()
    return out.getvalue()


def individual(record, fmt):
    if record["status"] != "completed":
        raise ValueError("Complete the survey before downloading its report.")
    if fmt == "xlsx":
        return _xlsx(record)
    if fmt == "pdf":
        return _pdf(record)
    raise ValueError("Choose Excel or PDF.")


def _wrap(value, width, font, size):
    lines = []
    for line in simpleSplit(str(value), font, size, width):
        if stringWidth(line, font, size) > width:
            lines.extend(part for _, part in wordSplit(line, width, font, size))
        else:
            lines.append(line)
    return lines


class _SurveyPDF:
    """Letter pages with measured question and answer rows and full-width notes."""
    left, right, bottom = 36, 576, 742
    regular, bold = "Helvetica", "Helvetica-Bold"

    def __init__(self, stream, record):
        self.page = Canvas(stream, pagesize=letter, pageCompression=True)
        self.page.setTitle(TITLE)
        self.page.setAuthor("Field Planner")
        self.record = record
        self.template = _template(record)

    def text(self, x, y, text, size=10, *, color=NAVY, bold=False, right=False):
        self.page.setFont(self.bold if bold else self.regular, size)
        self.page.setFillColor(HexColor("#" + color))
        draw = self.page.drawRightString if right else self.page.drawString
        draw(x, letter[1] - y, str(text))

    def line(self, y):
        self.page.setStrokeColor(HexColor("#" + LINE))
        self.page.setLineWidth(0.55)
        self.page.line(self.left, letter[1] - y, self.right, letter[1] - y)

    def begin(self):
        self.text(self.left, 37, "Field", 15, bold=True)
        self.text(72, 37, "Planner", 15, bold=True, color=GREEN)
        self.text(self.right, 37, "Store " + self.record["store_number"], 15, bold=True, right=True)
        self.line(48)
        self.line(754)
        self.text(self.left, 770, f"{TITLE}   /   Template {self.template['version']}", 9, color=MUTED)
        self.text(self.right, 770, f"Page {self.page.getPageNumber()}", 9, color=MUTED, right=True)
        self.y = 51

    def overview(self):
        row = self.record
        self.text(self.left, 76, TITLE, 20, bold=True)
        self.y = 94
        address = ", ".join(row[k] for k in ("address", "city", "state") if row.get(k))
        for line in _wrap(address, self.right - self.left, self.regular, 11):
            self.text(self.left, self.y, line, 11, color=MUTED)
            self.y += 14
        self.y += 6
        extent = self.y
        for x, width, label, value in (
            (36, 127, "SURVEY TYPE", row["survey_type"]),
            (171, 101, "SURVEY DATE", row["survey_date"]),
            (280, 181, "COMPLETED BY", row["asm"]),
            (470, 106, "STATUS", "Completed"),
        ):
            self.text(x, self.y, label, 8.5, bold=True, color=MUTED)
            for n, line in enumerate(_wrap(value, width, self.bold, 10.5), 1):
                extent = max(extent, self.y + n * 14)
                self.text(x, self.y + n * 14, line, 10.5, bold=True)
        self.y = extent + 7

    def section(self, title, continued=False):
        self.page.setFillColor(HexColor("#" + LIGHT))
        self.page.rect(self.left, letter[1] - self.y - 30, self.right - self.left, 22, fill=1, stroke=0)
        heading = title + (" (continued)" if continued else "")
        self.text(44, self.y + 23, heading, 11.5, bold=True, color=GREEN)
        self.text(568, self.y + 22, "RESPONSE", 8.5, bold=True, right=True, color=GREEN)
        self.y += 31

    def row(self, question):
        key = question["id"]
        answer, note = _fields(self.record, question)
        prompt = _wrap(question["text"], 352, self.regular, 10.5)
        # Keep long answers out of the narrow numeric / choice column.
        free_text = question["type"] == "text" and key in self.record["answers"]
        value = [] if free_text else _wrap(answer, 138, self.bold, 10.5)
        blocks = []
        if free_text:
            blocks.append(("Response", _wrap(answer, 443, self.regular, 10)))
        if note:
            blocks.append(("Note", _wrap(note, 464, self.regular, 10)))
        height = 19 + 12 * (max(len(prompt), len(value)) - 1)
        return key, prompt, value, blocks, height + 13 * sum(len(lines) for _, lines in blocks)

    def block(self, title, key, label, lines):
        for n, line in enumerate(lines):
            if self.y + 13 > self.bottom:
                self.page.showPage()
                self.begin()
                self.section(title, continued=True)
                item = "Notes" if label == "Note" else label
                self.text(44, self.y + 13, f"Question {key}  /  {item} continued", 10, bold=True)
                self.y += 20
            if n == 0:
                self.text(70, self.y + 7, label, 9, bold=True, color=GREEN)
            self.text(104 if label == "Note" else 125, self.y + 7, line, 10,
                      color=MUTED if label == "Note" else NAVY)
            self.y += 13

    def render(self):
        self.begin()
        self.overview()
        for section in self.template["sections"]:
            rows = [self.row(q) for q in section["questions"]]
            if not rows:
                continue
            title = section["title"]
            # Keep the section label with its first responses, and each answer with
            # its prompt. Long notes and text answers can continue onto a new page.
            if self.y + 31 + sum(r[4] for r in rows[:2]) > self.bottom:
                self.page.showPage()
                self.begin()
            self.section(title)
            for i, (key, prompt, value, blocks, height) in enumerate(rows):
                if i and self.y + height > self.bottom:
                    self.page.showPage()
                    self.begin()
                    self.section(title, continued=True)
                self.text(44, self.y + 13, key, 9, color=MUTED, bold=True)
                for n, line in enumerate(prompt):
                    self.text(70, self.y + 13 + n * 12, line, 10.5)
                for n, line in enumerate(value):
                    self.text(568, self.y + 13 + n * 12, line, 10.5, bold=True, right=True)
                self.y += height - 13 * sum(len(lines) for _, lines in blocks)
                for label, lines in blocks:
                    self.block(title, key, label, lines)
                self.line(self.y)
        self.page.save()


def _pdf(record):
    out = BytesIO()
    _SurveyPDF(out, record).render()
    return out.getvalue()
