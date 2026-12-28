"""Compare editable copies with the official turnover questionnaire without a database."""
from copy import deepcopy
import json

import pytest

from src import react_forms
from src.forms_engine import evaluate, public_doc, validate
from src.react_turnover import _questionnaire
from src.turnover_templates import ORIGINAL, _next_form
from test_turnover_api import COUNTS, HIDDEN, ORDER, complete, corporate
from test_turnover_exports import CONDITIONS, complete as completed_workbook


WALKTHROUGH = ("1 2 3 4 5 6 12 13 14 15 16 17 18 19 20 21 10 46 11 45 29 30 38 41 50 "
               "7 8 9 31 48 32 33 34 35 36 37 49 22 23 24 25 26 28 47 27 39 43").split()


def questions(doc):
    return {q["id"]: q for section in doc["sections"] for q in section["questions"]}


def copy_form(monkeypatch, original):
    monkeypatch.setattr(react_forms, "get_template", lambda db: original)
    doc = react_forms.turnover(None, {"id": 3}, {}, "turnover-copy", {})
    validate(doc)
    return doc


def test_copy_preserves_walkthrough_choices_and_all_thirteen_triggers(monkeypatch):
    original = deepcopy(ORIGINAL)
    doc = copy_form(monkeypatch, original)
    source, copied = questions(original), questions(doc)
    assert len(copied) == 47 and set(copied) == set(map(str, ORDER))
    assert list(copied) == WALKTHROUGH
    assert len(doc["sections"]) == 6
    for new, old in zip(doc["sections"], original["sections"]):
        assert new["title"] == old["title"]
        assert [q["id"] for q in new["questions"]] == [q["id"] for q in old["questions"]]
    assert {i for i, q in copied.items() if "when" in q} == set(CONDITIONS)
    for i, q in copied.items():
        assert q["text"] == source[i]["text"] and q["required"] is True
        expected = "quantity" if int(i) in COUNTS else "choice"
        assert q["type"] == {"1": "storeNumber", "2": "address"}.get(i, expected)
        assert [o["label"] for o in q["options"]] == source[i].get("options", [])
        if i in CONDITIONS:
            parent, trigger = CONDITIONS[i]
            option = next(o for o in copied[parent]["options"] if o["label"] == trigger)
            assert q["when"] == {"id": parent, "op": "eq", "value": option["id"]}
    copied["3"]["options"][0]["label"] = "Personal change"
    copied["50"]["text"] = "Personal change"
    assert original == ORIGINAL


def compare_answers(doc, original, payload):
    # Respondents see option IDs and labels. The specialized survey stores labels.
    visible = questions(public_doc(doc))
    translated = {}
    for i, value in payload["answers"].items():
        if visible[i]["type"] == "choice":
            value = next(o["id"] for o in visible[i]["options"] if o["label"] == value)
        translated[i] = value
    result = evaluate(doc, {"answers": translated, "notes": payload["notes"]}, complete=True)
    labels = {}
    for i, value in result["answers"].items():
        if visible[i]["type"] == "choice":
            value = next(o["label"] for o in visible[i]["options"] if o["id"] == value)
        labels[i] = value
    native = _questionnaire(payload, True, original)
    assert labels == json.loads(native["answers"])
    assert result["notes"] == json.loads(native["notes"])
    required = [i for i in result["applicable"] if visible[i]["required"]]
    assert len(required) == native["answered"] == native["applicable"]
    return result


@pytest.mark.parametrize("fixture", [complete, completed_workbook, corporate])
def test_official_responses_and_notes_round_trip(monkeypatch, fixture):
    doc = copy_form(monkeypatch, ORIGINAL)
    payload = fixture()
    result = compare_answers(doc, ORIGINAL, payload)
    hidden = set(map(str, HIDDEN)) if fixture is corporate else set()
    assert result["applicable"] == [i for i in WALKTHROUGH if i not in hidden]
    assert set(result["answers"]) == set(WALKTHROUGH) - hidden
    assert result["answers"]["1"] == payload["answers"]["1"]
    assert result["answers"]["13"] == 0
    assert set(result["notes"]) == set(payload["notes"]) - hidden


def test_copy_tracks_published_admin_changes_without_rewriting_old_copy(monkeypatch):
    v1 = copy_form(monkeypatch, ORIGINAL)
    proposal = deepcopy(ORIGINAL)
    q = questions(proposal)
    q["3"]["options"].reverse()
    q["12"].update(text="Revised tree count", required=False)
    last = proposal["sections"][-1]["questions"]
    last.insert(1, dict(id="51", type="text", text="Describe the service", when=["3", "Corporate"]))
    proposal["order"].append("51")
    published = _next_form(ORIGINAL, proposal)
    v2 = copy_form(monkeypatch, published)
    assert list(questions(v2)) == list(questions(published))
    assert questions(v2)["12"]["text"] == "Revised tree count"
    assert "51" not in questions(v1) and questions(v1)["12"]["required"]
    payload = corporate()
    del payload["answers"]["12"]
    with pytest.raises(ValueError, match="Describe the service"):
        compare_answers(v2, published, payload)
    payload["answers"]["51"] = "Fictional visit"
    assert compare_answers(v2, published, payload)["answers"]["51"] == "Fictional visit"
    assert "51" not in compare_answers(v2, published, complete())["applicable"]
    assert compare_answers(v1, ORIGINAL, complete())["applicable"] == WALKTHROUGH
