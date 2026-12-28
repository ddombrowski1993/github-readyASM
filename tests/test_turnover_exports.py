"""Known-answer file comparisons for the 46 original prompts plus backflows."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook
from pypdf import PdfReader
import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from src import turnover_exports as reports
from src.react_api import create_app
from test_asm_ownership import ORIGIN, login
from test_react_api_postgres import api_environment, private_postgres, react_test_url


# Spreadsheet order is intentionally different from the exterior-first walkthrough.
ORDER = ("1 2 3 4 5 6 7 8 9 10 46 11 45 12 13 14 15 16 17 18 19 20 21 22 23 "
         "24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 41 43 47 48 49 50").split()
CONDITIONS = {"4": ("3", "Franchise"), "5": ("3", "Franchise"), "6": ("3", "Franchise"),
              "8": ("7", "Yes"), "9": ("7", "Yes"), "46": ("10", "Outside"), "16": ("15", "Yes"),
              "18": ("17", "Yes"), "21": ("20", "Yes"), "23": ("22", "Yes"), "33": ("32", "Yes"),
              "35": ("34", "Yes"), "37": ("36", "Yes")}


def complete():
    values = ["20405", "3817 Example Market Way", "Franchise", "Yes", "Yes", "No",
              "Yes", "External", "Medium", "Outside", "Yes", "Airgas", "Yes", 12, 0,
              "No", "Yes", "Back", "Yes", "Left", "Mulch", "Yes", "Shutdown", "Yes",
              "Quick Serve", "Yes", "Yes", "Yes", "Yes", "No", 3, "Roof", "Yes", "Yes",
              "Inspection", "Yes", "Maintenance", "Yes", "Pumping", "Yes", 6, 4, 5,
              "Yes", "Yes", "Yes", "Yes"]
    assert len(values) == len(ORDER) == 47
    return dict(action="complete", template_version=1, id=str(uuid4()), request_id=str(uuid4()), version=0,
                answers=dict(zip(ORDER, values)), city="Mentor", state="OH",
                survey_type="New to Industry", survey_date="2027-01-12",
                notes={"11": "Provider information confirmed on the exterior label.",
                       "20": "Seasonal shutoff is in the rear utility room.",
                       "43": "Includes two exits in the stock area."})


def direct_record():
    row = complete()
    return dict(row, status="completed", store_number="20405", address=row["answers"]["2"],
                asm="Morgan Field", region="Great Lakes")


def test_template_matches_source_ids_and_condition_map():
    assert reports.TEMPLATE["order"] == ORDER
    sections = reports.TEMPLATE["sections"]
    mobile = [q["id"] for section in sections for q in section["questions"]]
    assert len(sections) == 6 and len(mobile) == len(set(mobile)) == 47
    assert set(mobile) == set(ORDER)
    assert mobile[mobile.index("31") + 1] == "48"
    assert reports.ORIGINAL["50"]["text"] == "Does this site have backflows?"
    assert {k: tuple(q["when"]) for k, q in reports.ORIGINAL.items() if "when" in q} == CONDITIONS
    assert {k for k, q in reports.ORIGINAL.items() if q["type"] == "quantity"} == {
        "12", "13", "29", "39", "41", "43"}
    for key, value in complete()["answers"].items():
        if reports.ORIGINAL[key]["type"] == "choice":
            assert value in reports.ORIGINAL[key]["options"]


def test_draft_missing_date_zero_hidden_answers_and_literal_notes():
    record = direct_record()
    record.update(status="draft", survey_date=None, answers={"1": "00005", "3": "Corporate",
                  "4": "Yes", "12": 0}, store_number="00005", notes={"4": "Discard", "12": "=test"})
    for kind in ("xlsx", "pdf"):
        with pytest.raises(ValueError, match="Complete"):
            reports.individual(record, kind)
    book = load_workbook(BytesIO(reports.consolidated(iter([record]))))
    row = list(book["Surveys"].values)[1]
    assert row[0] == "00005" and row[4] is None and row[8] == "Draft (incomplete)"
    assert row[10 + ORDER.index("4")] == "Not applicable"
    assert row[10 + ORDER.index("12")] == 0
    assert row[10 + ORDER.index("13")] == "Unanswered"
    assert book["Notes"].max_row == 2
    assert book["Notes"]["F2"].data_type == "s" and book["Notes"]["F2"].value == "=test"


def test_interrupted_stream_releases_excel_spools(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def stopped():
        yield direct_record()
        raise RuntimeError("Simulated interruption")

    with pytest.raises(RuntimeError, match="interruption"):
        reports.consolidated(stopped())
    assert not list(tmp_path.iterdir())


def test_wrapped_notes_escaped_text_and_continuation():
    record = direct_record()
    record["notes"] = {"12": "W" * 2000, "13": "A & B <C>\n" + "X\n"*984 + "End of note"}
    file = PdfReader(BytesIO(reports.individual(record, "pdf")))
    pages = [p.extract_text() for p in file.pages]
    assert all(f"Page {i}" in page for i, page in enumerate(pages, 1))
    joined = " ".join(pages)
    assert joined.count("X") == 984 and "End of note" in joined and "A & B <C>" in joined
    assert sum(len(word) for word in joined.split() if set(word) == {"W"}) == 2000
    assert "Notes continued" in joined


def test_optional_and_conditional_values_after_reorder_and_input_changes():
    record = direct_record()
    template = deepcopy(reports.TEMPLATE)
    record.update(template_version=2, template=template)
    template["version"] = 2
    # Move the former quantity beside the ownership prompt and turn it into text.
    store, grounds = template["sections"][:2]
    question = grounds["questions"].pop(0)
    assert question["id"] == "12"
    question.update(type="text", text="Grounds description")
    store["questions"].insert(3, question)
    template["order"].remove("12")
    template["order"].insert(3, "12")
    long_value = "=Site & roof\n" + "X\n" * 240 + "End tag"
    assert len(long_value) == 500
    record["answers"]["12"] = long_value
    record["notes"]["12"] = "Photo on file"
    pond = next(q for q in grounds["questions"] if q["id"] == "15")
    pond["required"] = False
    del record["answers"]["15"]
    record["notes"].update({"15": "Check on next visit", "16": "Stale location"})
    sheet = load_workbook(BytesIO(reports.individual(record, "xlsx"))).active
    cells = {str(r[0].value): r[2:] for r in list(sheet.rows)[3:]}
    assert sheet["A7"].value == 12 and sheet["B7"].value == "Grounds description"
    assert cells["12"][0].value == long_value and cells["12"][0].data_type == "s"
    assert [c.value for c in cells["15"]] == ["Optional — unanswered", "Check on next visit"]
    assert [c.value for c in cells["16"]] == ["Not applicable", None]
    workbook = load_workbook(BytesIO(reports.consolidated([record], templates=[template])))
    summary = workbook["Surveys"]
    assert summary["N1"].value == "Q12 · Grounds description"
    assert summary["N2"].data_type == "s" and summary["N2"].value == long_value
    assert summary.cell(2, 11 + template["order"].index("15")).value == "Optional — unanswered"
    assert summary.cell(2, 11 + template["order"].index("16")).value == "Not applicable"
    pages = PdfReader(BytesIO(reports.individual(record, "pdf"))).pages
    pdf = " ".join(" ".join(p.extract_text().split()) for p in pages)
    assert pdf.index("12 Grounds description") < pdf.index("4 Has the franchise")
    assert "Optional — unanswered" in pdf and "Not applicable" in pdf
    assert "Check on next visit" in pdf and "Stale location" not in pdf
    assert "Response continued" in pdf and pdf.count("X") == 240
    assert "=Site & roof" in pdf and "End tag Note Photo on file" in pdf


def compare_individual(db, workbook, pdf):
    sheet = load_workbook(BytesIO(workbook))["Survey"]
    assert (sheet.max_row, sheet.max_column) == (50, 4)
    assert [c.value for c in sheet[3]] == ["Question ID", "Question Text", "Response", "Notes"]
    assert sheet["B1"].value.date() == db["survey_date"] and sheet["B2"].value == db["survey_type"]
    assert sheet["D1"].value == db["asm"] and sheet["D2"].value == f'{db["city"]}, {db["state"]}'
    assert sheet["C4"].data_type == "s" and sheet["C4"].number_format == "@"
    assert db["status"] == "completed" and sheet.oddFooter.left.text == "Completed   /   Template 1"

    pages = PdfReader(BytesIO(pdf)).pages
    assert 2 <= len(pages) <= 4
    body = " ".join(" ".join(p.extract_text().split()) for p in pages)
    for text_value in ("New Site Turnover Survey", db["store_number"], db["survey_date"].isoformat(),
                       db["survey_type"], db["asm"], "Completed", f'{db["address"]}, {db["city"]}, {db["state"]}'):
        assert text_value in body
    for row, key in enumerate(ORDER, 4):
        q = reports.ORIGINAL[key]
        expected = db["answers"].get(key, "Not applicable")
        note = db["notes"].get(key)
        assert [c.value for c in sheet[row]] == [int(key), q.get("source", q["text"]), expected, note]
        assert sheet[f"D{row}"].data_type != "f"
        text_row = f'{key} {q["text"]} {expected}'
        if note:
            text_row += " Note " + note
        assert text_row in body


def test_saved_surveys_match_all_three_downloads(api_environment, tmp_path):
    with api_environment.begin() as db:
        db.execute(text(Path("database_migrations/react_turnover_v1.sql").read_text()))
        db.exec_driver_sql("update public.app_users set first_name='Morgan', last_name='Field' where id=3")
        db.exec_driver_sql("update public.app_users set first_name='Great', last_name='Lakes' where id=2")
    property_one = complete()
    property_two = complete()
    property_two.update(survey_type="Changeover", survey_date="2028-02-29", city="Wooster")
    property_two["answers"].update({"1": "00017", "2": "720 Fictional Drive", "3": "Corporate",
                                    "7": "No", "10": "Inside", "12": 0, "15": "No", "17": "No", "20": "No",
                                    "22": "No", "32": "No", "34": "No", "36": "No", "48": "No", "50": "No"})
    property_two["notes"] = {"6": "Previously entered, no longer applicable",
                             "10": "Tank in the rear utility room.",
                             "29": "Units inspected from the roof access point."}
    all_notes = complete()
    all_notes["survey_date"] = "2029-05-14"
    all_notes["answers"]["1"] = "54321"
    all_notes["notes"] = {key: f"Information for question {key}." for key in ORDER}
    all_notes["notes"]["29"] = "=six"
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        path = login(client, "member") + "/turnover"
        for payload in (property_one, property_two, all_notes):
            saved = client.post(path, json=payload)
            assert saved.is_success
        draft = dict(complete(), action="save", survey_date=None)
        assert client.post(path, json=draft).is_success
        with api_environment.connect() as db:
            snapshots = db.execute(text("""
                select id, store_number, address, city, state, asm, survey_date, survey_type, status, answers, notes
                from fp_member.turnover_surveys where status='completed'
            """)).mappings().all()
        assert len(snapshots) == 3
        for row in snapshots:
            corporate = row["store_number"] == "00017"
            assert len(row["answers"]) == (34 if corporate else 47)
            if corporate:
                assert not (CONDITIONS.keys() & (row["notes"].keys() | row["answers"].keys()))
            files = {}
            for kind in ("xlsx", "pdf"):
                response = client.get(path, params={"id": str(row["id"]), "export": kind})
                assert response.is_success
                label = "Changeover" if corporate else "NTI"
                name = f'Store_{row["store_number"]}_{label}_Survey_{row["survey_date"]}.{kind}'
                assert response.headers["content-disposition"] == f'attachment; filename="{name}"'
                files[kind] = response.content
                if row["store_number"] == "20405":
                    (tmp_path / name).write_bytes(response.content)
            compare_individual(row, files["xlsx"], files["pdf"])

        login(client, "manager")
        response = client.get("/api/managed-turnover", params={"export": "xlsx"})
        assert response.is_success
        book = load_workbook(BytesIO(response.content))
        assert book.sheetnames == ["Surveys", "Notes"]
        summaries = {r[9]: r for r in list(book["Surveys"].values)[1:]}
        assert book["Surveys"].max_row == 4 and len(summaries) == 3
        expected_notes = {}
        for row in snapshots:
            item = summaries[str(row["id"])]
            assert item[:4] == (row["store_number"], row["address"], row["city"], row["state"])
            assert item[4].date() == row["survey_date"]
            assert item[5:9] == (row["survey_type"], row["asm"], "Great Lakes", "Completed")
            assert item[10:-1] == tuple(row["answers"].get(key, "Not applicable") for key in ORDER)
            assert item[-1] == 1
            for key, note in row["notes"].items():
                expected_notes[str(row["id"]), int(key)] = note
        notes = list(book["Notes"].values)[1:]
        assert len(notes) == len(expected_notes)
        assert {(r[2], r[3]): r[5] for r in notes} == expected_notes
        filtered = client.get("/api/managed-turnover", params={"export": "xlsx", "type": "Changeover"})
        assert filtered.is_success
        assert load_workbook(BytesIO(filtered.content))["Surveys"].max_row == 2
        specimen = client.get("/api/managed-turnover", params={"export": "xlsx", "to": "2028-12-31"})
        assert specimen.is_success
        assert load_workbook(BytesIO(specimen.content))["Surveys"].max_row == 3
        (tmp_path / "New_Site_Turnover_Surveys.xlsx").write_bytes(specimen.content)


def test_mixed_questionnaire_versions_retain_original_wording_and_retired_ids(api_environment):
    with api_environment.begin() as db:
        db.execute(text(Path("database_migrations/react_turnover_v1.sql").read_text()))
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        path = login(client, "member") + "/turnover"
        first = client.post(path, json=complete())
        assert first.is_success
        login(client, "admin")
        changed = client.get("/api/turnover-template").json()
        exterior = changed["sections"][2]["questions"]
        exterior[:] = [q for q in exterior if q["id"] != "50"]
        label = "Are protective barriers present?"
        exterior.append(dict(id="51", type="choice", text=label, options=["Yes", "No"]))
        changed["order"][-1] = "51"
        changed["sections"][1]["questions"][1]["text"] = "Palm tree count"
        assert client.post("/api/turnover-template", json=changed).is_success
        login(client, "member")
        next_form = complete()
        next_form["template_version"] = 2
        del next_form["answers"]["50"]
        next_form["answers"]["51"] = "No"
        next_form["notes"]["51"] = "Ordered"
        second = client.post(path, json=next_form)
        assert second.is_success
        login(client, "manager")
        for result, palm, key, wording in (
            (first, "Number of palms", 50, "Does this site have backflows?"),
            (second, "Palm tree count", 51, label),
        ):
            params = dict(id=result.json()["id"], export="xlsx")
            sheet = load_workbook(BytesIO(client.get("/api/managed-turnover", params=params).content)).active
            assert sheet["B18"].value == palm
            assert sheet["A50"].value == key and sheet["B50"].value == wording
            params["export"] = "pdf"
            pages = PdfReader(BytesIO(client.get("/api/managed-turnover", params=params).content)).pages
            assert wording in " ".join(p.extract_text() for p in pages)

        response = client.get("/api/managed-turnover", params={"export": "xlsx"})
        book = load_workbook(BytesIO(response.content))
        headings, *entries = list(book["Surveys"].values)
        assert headings[-3:] == (f"Q51 · {label}", "Q50 · Does this site have backflows?", "Template version")
        assert {r[-3:] for r in entries} == {("Not in template", "Yes", 1), ("No", "Not in template", 2)}
        assert {r for r in book["Templates"].values if r[1] == 13} == {
            (1, 13, "Number of palm trees"), (2, 13, "Palm tree count")}
        assert [r[-2:] for r in book["Notes"].values if r[3] == 51] == [(label, "Ordered")]
