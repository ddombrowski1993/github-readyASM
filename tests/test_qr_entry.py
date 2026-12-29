"""Read real on-screen and downloaded QR codes from fictional links and open them signed out."""
import sys
import pytest
from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create
from test_react_api_postgres import run_browser_workflow


def test_signed_out_qr_entry(clients, monkeypatch):
    pytest.importorskip("zxingcpp")
    owner, admin = clients("member"), clients("admin")
    call(admin, "external", enabled=True)
    form = create(owner)
    monkeypatch.setenv("QR_TEST_PYTHON", sys.executable)
    run_browser_workflow(monkeypatch, "qr_entry.cjs")
    links = call(owner, "open", form=form)["links"]
    assert {link["audience"]: link["completed"] for link in links} == {"anyone": 1, "authenticated": 0}
