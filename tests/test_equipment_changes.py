import pandas as pd

from src.equipment_changes import compare_work
from src.equipment_reporting import CLOSED, ACCEPTED


def portfolio(name, total, done):
    return [dict(wo=f"{name}-{i}", store=str(i+1000+ord(name)*1000), dispatched="January",
                 reported_technician=name, is_person=True, equipment="Cappuccino",
                 status=CLOSED if i < done else ACCEPTED) for i in range(total)]


def compare(old, new):
    return {row["technician"]: row for row in compare_work(pd.DataFrame(old), pd.DataFrame(new), "2027 H1")}


def test_comparable_progress_and_transferred_portfolio():
    old = portfolio("A", 200, 120) + portfolio("B", 50, 20) + portfolio("C", 100, 50)
    new = portfolio("A", 200, 132) + portfolio("B", 50, 30) + portfolio("C", 100, 50)
    for row in new[-20:]:
        row["reported_technician"] = "D"
    rows = compare(old, new)
    assert [(rows[k]["gain"], rows[k]["newly"]) for k in "ABC"] == [(6,12), (20,10), (0,0)]
    assert rows["C"]["matched"] == 80 and rows["C"]["closed1"] == 50
    assert rows["C"]["outgoing"] == rows["D"]["incoming"] == 20
    assert rows["D"]["gain"] is None and rows["D"]["newly"] == 0


def test_missing_and_reopened_work_and_release_changes():
    old = portfolio("A", 5, 1)
    new = portfolio("A", 4, 0)
    new[1].update(dispatched="April", status=CLOSED)
    new[2].update(dispatched="", status=CLOSED)
    result = compare(old, new)["A"]
    assert result["matched"] == 2 and result["gain"] == -50 and result["reopened"] == 1
    assert result["missing"] == 1 and result["uncertain"] == 2 and result["newly"] == 0
    assert result["new_stores"] == 0 and result["stores_gain"] == -50


def test_changed_membership_prevents_store_gain():
    old = portfolio("A", 2, 0)
    old[1]["store"] = old[0]["store"]
    new = portfolio("A", 1, 1)
    row = compare(old, new)["A"]
    assert row["gain"] == 100 and row["stores_gain"] is None and row["new_stores"] == 0


def test_technician_selection_does_not_hide_another_assignees_open_order():
    old = portfolio("A", 1, 0) + portfolio("B", 1, 0)
    old[1]["store"] = old[0]["store"]
    new = [dict(old[0], status=CLOSED), old[1]]
    row, = compare_work(pd.DataFrame(old), pd.DataFrame(new), "2027 H1", selected=({"A-0"}, {"A-0"}))
    assert row["newly"] == 1 and row["done1"] == row["new_stores"] == 0
    assert row["stores_gain"] == 0
