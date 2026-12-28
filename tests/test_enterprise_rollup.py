"""A manager preview and download must retain all totals without building unused reports."""
from test_management_hierarchy import (
    api_environment, private_postgres, react_test_url, client_for_test, login, report, organization,
)
from src import report_builder


def test_manager_report_preserves_full_revision(organization,monkeypatch):
    with organization.begin() as db:
        db.exec_driver_sql("""update fp_lake101.stores set assigned_pmt_employee_id=null,
            assigned_brand_team_id=null,assigned_calibration_employee_id=null where id=1""")
    with client_for_test() as client:
        login(client,10)
        def unused(*args,**kwargs):
            raise AssertionError("Do not build unrelated report tables")
        for fn in ("geographic_coverage_summary","pm_rows","pmt_backlog_df","pto_df"):
            monkeypatch.setattr(report_builder,fn,unused)
        data=report(client,10)
        assert data["summary"]["Active Stores"]==240
        assert data["summary"]["Unassigned Stores"]==1
        assert data["summary"]["Scheduled Items"]==70
        assert report(client,10,"xlsx",revision=data["revision"]).startswith(b"PK")
