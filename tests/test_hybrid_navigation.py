"""Keep the React and Streamlit page names in sync for comparison links."""
from html import unescape
from pathlib import Path
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from src import utils


def test_legacy_comparison_links_return_to_source(monkeypatch):
    main = (Path(__file__).parents[1] / "prototype/src/main.jsx").read_text()
    routes = main.split("const legacyPaths = {", 1)[1].split("}", 1)[0]
    entries = re.findall(r"(?:'([^']+)'|(\w+)):\s*'(/[^']*)'", routes)
    assert len(entries) >= 24
    links = []

    def render(message, **kwargs):
        links.append(urlsplit(unescape(re.search(r'href="([^"]+)"', message)[1])))

    st = SimpleNamespace(session_state={"effective_user_id": 3, "user_id": 2},
                         sidebar=SimpleNamespace(markdown=render), markdown=render)
    monkeypatch.setattr(utils, "st", st)
    for quoted, bare, path in entries:
        page = quoted or bare
        st.context = SimpleNamespace(url="https://example.test/legacy" + path)
        st.query_params = {"fp_page": page, "fp_workspace": "4"}
        utils.hybrid_return_link()
        if path == "/PM_Work_Order_Analytics":
            utils.hybrid_return_link(analytics_page=page)
        assert len(links) == 1, page
        result = links.pop()
        assert not result.netloc and result.path == "/"
        assert parse_qs(result.query) == {"page": [page], "workspace": ["3"]}, page

    st.context = SimpleNamespace(url="https://example.test/legacy/View_Schedule")
    st.query_params = {"fp_page": "Admin controls"}
    utils.hybrid_return_link()
    assert parse_qs(links.pop().query)["page"] == ["View Schedule"]
