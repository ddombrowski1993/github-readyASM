"""Verify the report error boundary and release of the duplicate-report guard."""
from io import BytesIO

from openpyxl import load_workbook
from starlette.testclient import TestClient

from scripts.enterprise.failures import interrupt_after, unavailable
from src.react_api import create_app
from test_gps_api import BASE, ORIGIN, login
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def test_interrupted_equipment_read_releases_report_and_hides_sql(api_environment):
    request = dict(sections=["equipment.orders"], format="xlsx", filters={"snapshot": 1})
    with TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN},
                    raise_server_exceptions=False) as client:
        login(client, "member")
        with interrupt_after(client.app.state.engine, r"from (?:fp_member\.)?equipment_reporting_work_orders\b"):
            unavailable(client.post(BASE+"section-export", json=request))
        saved = client.post(BASE+"section-export", json=request)
        assert saved.status_code == 200 and saved.headers["X-Report-Records"] == "2"
        book = load_workbook(BytesIO(saved.content), read_only=True)
        try:
            rows = list(book.worksheets[1].values)[1:]
            assert len(rows) == 2
            assert {"WO-complete", "WO-open"} <= {cell for row in rows for cell in row}
        finally:
            book.close()
