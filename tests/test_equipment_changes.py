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
    assert rows["C"]["portfolio_change"] == rows["C"]["stores_portfolio_change"] == 12.5
    assert rows["D"]["portfolio_change"] is None and rows["D"]["stores_portfolio_change"] is None
    for stores in (True,False):
        detail = dict(key="c",change="portfolio",stores=stores,newly=False)
        orders = compare_work(pd.DataFrame(old),pd.DataFrame(new),"2027 H1",detail=detail)
        assert len(orders) == 100
        assert sum(o["earlier_portfolio"] for o in orders)==100
        assert sum(o["later_portfolio"] for o in orders)==80
        assert all(o["current_assignment"]=="D" for o in orders if not o["later_portfolio"])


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
    for stores, expected in ((True,2),(False,1)):
        detail = dict(key="a",change="portfolio",stores=stores,newly=False)
        orders = compare_work(pd.DataFrame(old),pd.DataFrame(new),"2027 H1",detail=detail,
                              selected=({"A-0"},{"A-0"}))
        assert len(orders)==expected and all(r["earlier_portfolio"] and r["later_portfolio"] for r in orders)


def test_scope_change_details_track_reported_people_and_exclude_invalid_store_counts():
    from src.equipment_reporting import CANCELLED, OTHER
    earlier = portfolio("A", 8, 2)
    later = [dict(order) for order in earlier[:-1]] + portfolio("B", 1, 0)
    later[0].update(reported_technician="B")
    later[1].update(status=ACCEPTED)
    later[2].update(dispatched="April")
    later[3].update(status=CANCELLED)
    later[4].update(status=OTHER)
    later[5].update(store="Unknown")
    later[6].update(status=CLOSED)
    a = compare(earlier, later)["A"]
    assert a["eligible1"] == 4 and a["stores1"] == 3 and a["orders_per_store"] is None
    assert a["matched"] == 2 and a["gain"] == 0 and a["reopened"] == a["newly"] == 1
    cases = {"outgoing":[0], "reopened":[1], "uncertain":[2,5], "cancelled":[3], "unknown":[4],
             "unlocated":[5], "closed0":[0,1], "closed1":[6], "missing":[7], "open":[1,2,5]}
    for field, ids in cases.items():
        detail = dict(key="a", change=field, stores=False, newly=False)
        records = compare_work(pd.DataFrame(earlier), pd.DataFrame(later), "2027 H1", detail=detail)
        assert [r["wo"] for r in records] == [f"A-{i}" for i in ids]
        assert a[field] == len(records)
        if field == "missing":
            assert records[0]["current"] == "Absent"
        if field == "outgoing":
            assert records[0]["prior_assignment"] == "A" and records[0]["current_assignment"] == "B"
            assert records[0]["completed_by"] == "Unknown"


def test_store_completion_drill_includes_shared_orders_at_the_selected_cutoff():
    earlier = portfolio("A",1,1) + portfolio("B",1,1)
    earlier[1]["store"] = earlier[0]["store"]
    later = [earlier[0], dict(earlier[1], status=ACCEPTED)]
    for change, count in (("done0",2), ("done1",0)):
        detail = dict(key="a", change=change, stores=True, newly=False)
        records = compare_work(pd.DataFrame(earlier), pd.DataFrame(later), "2027 H1", detail=detail,
                               selected=({"A-0"}, {"A-0"}))
        assert len(records) == count
