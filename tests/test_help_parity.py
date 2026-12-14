"""Preserve the original Help inventory while allowing accurate React instructions."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_guide_preserves_original_sections_and_entries(monkeypatch):
    from src import utils
    for helper in ("apply_theme", "sidebar_nav", "ensure_database_or_stop", "page_header"):
        monkeypatch.setattr(utils, helper, lambda *args, **kwargs: None)
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(str(root / "pages/15_Help_How_It_Works.py")).run()
    assert not app.exception
    guide = json.loads((root / "tests/fixtures/legacy_help.json").read_text())
    assert guide["notice"] == app.info[0].value
    titles = [element.value for element in app.subheader]
    assert titles[2:4] == ["Most Used Tasks", "Details When Needed"]
    titles[2:4] = [tab.label for tab in app.tabs] + [panel.label for panel in app.expander]
    assert [section["title"] for section in guide["sections"]] == titles
    expected = []
    for section in guide["sections"]:
        for item in section["items"]:
            if "heading" in item:
                expected.append(f"**{item['heading']}**")
            elif section["title"] == "Fix Problems":
                expected.append(f"- **{item['title']}:** {item['text']}")
            elif "title" in item:
                expected.extend([f"**{item['title']}**", item["text"]])
            else:
                expected.append("- " + item["text"])
    assert expected == [entry.value for entry in app.markdown]

    # The original Help text includes obsolete controls and an unsupported
    # automatic completion claim. Each original topic has a current successor.
    current = json.loads((root / "prototype/src/helpContent.json").read_text())
    assert sorted(titles) == sorted(row["legacy"] for row in current["sections"] if "legacy" in row)
    from src.hybrid_modules import MODULES
    for article in current["sections"]:
        if article["module"]:
            assert article["module"] in MODULES
        if "requires" in article:
            assert article["requires"] in MODULES
    assert "count as completed automatically" not in str(current)
