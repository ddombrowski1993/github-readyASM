"""Runner controls and independent opening ledger. No database or network access."""
import argparse
import json
from collections import Counter
from datetime import date

import pytest

from scripts.enterprise import directory, events, lab, lifecycle
from scripts.enterprise.__main__ import scenario


def test_initial_national_inventory():
    hierarchy = lab.hierarchy()
    assert len(hierarchy) == 38
    assert Counter(m for n, m in hierarchy.items() if n.startswith("asm")) == {
        "rsm01": 8, "rsm02": 8, "rsm03": 7, "rsm04": 7,
    }
    inventory = events.inventory(lifecycle.CONFIG, date(2027, 1, 1), [])
    assert len(inventory) == 15000
    assert Counter(Counter(record[1] for record in inventory.values()).values()) == {38: 210, 39: 180}
    assert Counter(Counter(record[2] for record in inventory.values()).values()) == {132: 90, 104: 30}
    assert Counter(Counter(record[3] for record in inventory.values()).values()) == {100: 150}


def test_configurable_closures_and_turnover():
    cfg = dict(lifecycle.CONFIG, areas=5, temporary_closure=False, permanent_closure=False, turnover=False)
    inventory = events.inventory(cfg, date(2027, 6, 1), [])
    assert len(inventory) == 2500
    assert len(events.inventory(dict(cfg, temporary_closure=True), date(2027, 6, 1), [])) == 2499
    end = date(2028, 6, 1)
    records = events.inventory(cfg, end, [])
    assert len(records) == 2650
    assert len(events.inventory(dict(cfg, permanent_closure=True), end, [])) == 2649
    original = {r["full_name"] for i in range(5) for r in directory.roster(i)[0]}
    assert all(row[1] in original and row[3] in original for row in records.values())
    replaced = events.inventory(dict(cfg, turnover=True), end, [])
    assert {"Riley North", "Alex Lake"} <= {x for row in replaced.values() for x in row}


def test_year_end_window_requires_inherited_history(tmp_path):
    path = tmp_path / "window.json"
    path.write_text(json.dumps(dict(start="2028-12-01", months=2)))
    args = argparse.Namespace(action="init", preset="national", overrides=path)
    cfg = scenario(args, argparse.ArgumentParser())
    assert (cfg["start"], cfg["months"]) == ("2027-01-01", 25)
    assert (cfg["window_start"], cfg["window_months"]) == ("2028-12-01", 2)
    path.write_text(json.dumps(dict(start="2028-12-01", months=3)))
    with pytest.raises(SystemExit):
        scenario(args, argparse.ArgumentParser())


def test_lab_rejects_unrelated_paths_and_databases(tmp_path):
    with pytest.raises(ValueError):
        lab.configure(tmp_path)
    with pytest.raises(ValueError):
        lab.configure(tmp_path, "outside")
