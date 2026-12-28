"""Browser regression for a limited editor and a private form with a local cover."""

from test_forms_api import api_environment, call, clients, create, private_postgres, react_test_url
from test_forms_policy import scored
from test_react_api_postgres import run_browser_workflow


def test_restricted_builder_and_cover(clients, monkeypatch):
    member = clients("member")
    original = create(member, scored())
    with monkeypatch.context() as browser:
        run_browser_workflow(browser, "forms_collaboration.cjs")
    current = call(member, "open", form=original)
    assert current["doc"]["cover"].startswith("data:image/jpeg;base64,")
    question = current["doc"]["sections"][0]["questions"][0]
    assert question["text"] == "Is the entry secured?" and question["correct"] == ["yes"]
    assert current["doc"]["sections"][0]["questions"][-1]["text"] == "Additional detail"
    assert current["version"] == 1 and current["dirty"]
    assert call(member, "history", form=original, version=1) == scored()
    assert call(clients("manager"), "open", form=original)["rights"] == ["questions"]
    call(clients("manager"), "results", 403, form=original)
