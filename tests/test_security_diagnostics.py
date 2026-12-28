"""Offline checks for confidential diagnostics. All markers and failures are invented."""
import asyncio
import logging
import traceback

import pytest
from sqlalchemy.exc import ArgumentError

from src import react_api, react_pmt_assignments, smart_import, store_import_mapping

MARKER = "fictional-private-marker"


@pytest.mark.parametrize("kind", ["stores", "employees", "assignments"])
@pytest.mark.parametrize("phase", ["open", "sheet"])
def test_api_import_diagnostics_retain_context_only(kind, phase, caplog, monkeypatch):
    def fail(*args):
        raise ValueError(MARKER)

    if phase == "open":
        monkeypatch.setattr(smart_import, "sheet_names", fail)
    else:
        monkeypatch.setattr(smart_import, "sheet_names", lambda _: [MARKER])
        monkeypatch.setattr(smart_import, "read_raw_sheet", fail)
    filename = MARKER + ".csv"
    with caplog.at_level(logging.ERROR, logger=smart_import.LOGGER.name):
        with pytest.raises(ValueError, match="No usable") as error:
            if kind == "assignments":
                react_pmt_assignments.assignment_sheet(filename, b"", None)
            else:
                store_import_mapping.inspect_workbook(filename, b"", "", {}, kind)
    assert MARKER not in str(error.value)
    records = [r for r in caplog.records if r.name == smart_import.LOGGER.name]
    assert len(records) == 1
    record = records[0]
    assert MARKER not in caplog.text
    assert record.exc_info is None
    assert MARKER not in repr(record.args)
    assert phase in record.getMessage().lower()
    assert "ValueError" in record.getMessage()


def test_setup_error_excludes_driver_inputs(monkeypatch):
    # Simulate a configuration library reporting a value. No engine or network.
    monkeypatch.setenv("FIELD_PLANNER_API_ORIGIN", "http://localhost")
    monkeypatch.setenv("FIELD_PLANNER_DATABASE_INSTANCE_ID", "local-check")
    monkeypatch.setattr(react_api, "is_postgresql_url", lambda _: True)
    monkeypatch.setattr(react_api, "normalize_database_url", lambda _: "")
    def configuration_failure(*args, **kwargs):
        raise ArgumentError(MARKER)

    monkeypatch.setattr(react_api, "create_engine", configuration_failure)

    async def start():
        async with react_api.lifespan(react_api.create_app()):
            pytest.fail("Configuration error must prevent startup")

    with pytest.raises(RuntimeError, match="database setup") as error:
        asyncio.run(start())
    assert MARKER not in "".join(traceback.format_exception(error.value))
