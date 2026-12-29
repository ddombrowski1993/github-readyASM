"""Check the shared navigation with fictional users on disposable PostgreSQL."""
from test_forms_api import clients, api_environment, private_postgres, react_test_url
from test_react_api_postgres import run_browser_workflow


def test_survey_navigation(clients, monkeypatch):
    run_browser_workflow(monkeypatch, "survey_navigation.cjs")
