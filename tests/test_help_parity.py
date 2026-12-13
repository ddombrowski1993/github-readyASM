"""Compare every rendered legacy help entry with the React guide source."""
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
    guide = json.loads((root / "prototype/src/helpContent.json").read_text())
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
