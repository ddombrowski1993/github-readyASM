"""Deterministic GPS analysis checks independent of source parsing."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from src.gps_metrics import analyze, DEFINITIONS, validate_rules

BASE = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
DATE = BASE.date().isoformat()


def event(n, minute, duration, store=1, kind="stop", **kwargs):
    start = BASE + timedelta(minutes=minute)
    end = start + timedelta(minutes=duration) if duration is not None else None
    row = dict(
        id=n,
        start=start,
        end=end,
        category="store",
        store_id=store,
        store_number=f"{store:03}",
        kind=kind,
        vehicle="Truck",
        employee_id=1,
        employee="Taylor",
        source=f"batch 1 row {n}",
    )
    row.update(kwargs)
    if row["category"] != "store":
        row.update(store_id=None, store_number=None)
    return row


def calc(events, start=DATE, end=DATE, zone="UTC", **kwargs):
    output = analyze(events, start, end, zone, **kwargs)
    assert set(k for k in output if k.startswith("gps.")) == set(DEFINITIONS)
    json.dumps(output, allow_nan=False)
    return output


def test_repeat_and_overlap():
    events = [event(n, 90 * n, 60) for n in range(8)]
    result = calc(events + events)
    report = result["gps.overview"][0]
    assert (report["visits"], report["repeat_visits"], report["unique_stores"]) == (8, 7, 1)
    assert result["gps.repeat_visits"][0]["minutes"] == 480
    # Overlap is unioned, a small same-property gap is not measured.
    result = calc([event(1, 0, 30), event(2, 20, 20), event(3, 43, 17)])
    assert result["gps.visit_details"][0]["minutes"] == 57
    assert result["gps.daily_activity"][0]["store_minutes"] == 57
    # Documented departure breaks the session.
    events = [event(1, 0, 10), event(2, 10, 2, 2, "travel", origin_store_id=1), event(3, 12, 10)]
    assert calc(events)["gps.overview"][0]["visits"] == 2


def test_unknown_overlapping_thresholds():
    result = calc([event(1, 0, 30), event(2, 60, 60), event(3, 140, None)], rules={"qualifying": 10, "short": 40})
    row = result["gps.store_summary"][0]
    assert row["minutes"] == 90
    assert row["median_minutes"] == row["average_minutes"] == 45
    assert row["qualifying_visits"] == 2
    assert row["short_visits"] == 1
    assert row["measured_visits"] == 2
    assert row["unknown_duration"] == 1
    assert calc([event(1, 0, None)])["gps.overview"][0]["concentration_percent"] is None


def test_concentration():
    assert calc([event(1, 0, 420)])["gps.daily_activity"][0]["concentration_percent"] == 100
    result = calc([event(n, 120 * n, 120, n + 1) for n in range(3)])
    row = result["gps.concentration"][0]
    assert row["main_store_tie"]
    assert row["main_store"] == "001 · 002 · 003"
    assert row["concentration_percent"] == pytest.approx(100 / 3)
    assert row["store_changes"] == 2


def test_weighted_travel_and_idle():
    events = [
        event(1, 0, 60, kind="travel", miles=60),
        event(2, 60, 60),
        event(3, 75, 15, kind="idle"),
        event(4, 1440, 30, kind="travel", miles=25),
        event(5, 1470, 450),
    ]
    report = calc(events, end="2026-11-03")
    assert report["gps.overview"][0]["travel_percent"] == 15
    assert report["gps.overview"][0]["miles"] == 85
    day = report["gps.daily_activity"][0]
    assert day["idle_minutes"] == 15
    assert report["timeline"][2]["driving_basis"] == "Idle excluded"
    assert report["timeline"][2]["included_measured_minutes"] is None
    assert day["store_minutes"] == 60
    assert day["measured_minutes"] == 120
    assert day["travel_percent"] == 50
    assert calc([event(1, 10, 60), event(2, 15, 10, kind="travel")])["gps.overview"][0]["travel_percent"] is None


def test_overnight_schedule():
    events = [event(1, 1410, 60)]
    tomorrow = "2026-11-03"
    schedules = [dict(store_id=1, start=tomorrow, end=tomorrow, employee_id=1, service="BET")]
    report = calc(events, end=tomorrow, schedules=schedules, service="BET", rules={"qualifying": 30})
    first, second = report["gps.daily_activity"]
    assert first["store_minutes"] == second["store_minutes"] == 30
    assert (first["visits"], second["visits"], second["carried_in"]) == (1, 0, 1)
    assert report["gps.schedule_comparison"][0]["qualifying_sessions"] == 1
    after = calc(events, start=tomorrow, end=tomorrow)
    assert after["gps.visit_details"][0]["session_id"] == report["gps.visit_details"][0]["session_id"]
    assert after["gps.store_summary"][0]["visits"] == 0
    assert after["gps.store_summary"][0]["minutes"] == 30


def test_schedule_projections():
    schedules = [
        dict(
            store_id=i,
            employee_id=1,
            start="2026-11-01",
            end="2026-11-30",
            completion="Open",
            version="PMT #1",
            lat=39,
            lon=-78,
            order=i,
        )
        for i in range(10)
    ]
    report = calc(
        [event(n, n * 30, 20, n) for n in range(8)], schedules=schedules, rules={"qualifying": 10}, today=DATE
    )
    assert report["gps.overview"][0]["schedule_percent"] == 80
    assert [r["evidence"] for r in report["gps.schedule_comparison"]].count("Pending scheduled work") == 2
    assert all(r["completion"] == "Open" for r in report["gps.schedule_comparison"])
    assert calc([], schedules=schedules)["gps.overview"][0]["schedule_percent"] is None


def test_schedule_coverage_by_assignee_and_window():
    days = [dict(date=DATE, employee_id=i, team_id=8, covered=i == 1) for i in (1, 2)]
    schedules = [dict(store_id=i, start=DATE, end=DATE, **scope) for i, scope in enumerate(
        [dict(employee_id=1), dict(employee_id=2), dict(team_id=8), {}, dict(employee_id=1)], 1)]
    schedules[-1]["start"] = "2026-11-01"
    def compare(events=(), roster=days):
        return calc(events, days=roster, schedules=schedules, today="2026-11-03",
                    rules={"qualifying":30})["gps.schedule_comparison"]

    rows = compare()
    assert rows[0]["evidence"] == "No qualifying evidence"
    assert [r["covered_days"] for r in rows] == [1, 0, 0, 0, 1]
    assert all(r["evidence"] == "Evidence coverage insufficient" for r in rows[1:])
    assert rows[-1]["coverage"] == "1 of 2 days"
    hidden = compare(roster=[dict(days[0], limited_team_vehicle=True)])
    assert [r["limited_days"] for r in hidden] == [0, 0, 1, 1, 0]
    assert hidden[0]["evidence"] == "No qualifying evidence"
    assert hidden[2]["evidence"] == "Evidence coverage insufficient"
    assert compare(roster=days[:1])[1]["evidence"] == "Evidence coverage insufficient"
    assert compare([event(1, 10, 30, 2, employee_id=2)])[1]["evidence"] == "Qualifying evidence"
    unknown = compare([event(1, 10, None)])[0]
    assert unknown["evidence"] == "Evidence coverage insufficient"
    assert "Unknown visit duration" in unknown["coverage"]


def test_shared_vehicle_and_coverage():
    event1 = event(1, 10, 50, kind="travel", miles=100, employee_id=None, employee=None, team_id=2)
    event2 = event(2, 30 * 1440, 45)
    days = [
        dict(date="2026-11-08", employee_id=1, expected=True, driving=True, vehicle="Truck", covered=None),
        dict(date=DATE, employee_id=1, expected=False, driving=False, vehicle="Truck", attendance="PTO"),
    ]
    report = calc([event1, event1, event2], end="2026-12-02", days=days)
    assert report["gps.overview"][0]["miles"] == 100
    assert report["gps.overview"][0]["observed_days"] == 2
    assert report["gps.overview"][0]["covered_days"] == 0
    assert not any(r["rule"] == "no_activity" for r in report["gps.review_flags"])
    assert report["gps.daily_activity"][0]["attendance"] == "PTO"


def test_review_history_and_hours():
    days = [dict(date=DATE, employee_id=1, expected=True, driving=True, vehicle="Truck", covered=True)]
    report = calc([], days=days)
    assert report["gps.review_flags"][0]["rule"] == "no_activity"
    args = dict(
        days=days,
        reported_hours=[dict(date=DATE, employee_id=1, hours=3, source="Manual")],
        rules={"max_span": 30},
    )
    report = calc([event(1, 5, 60)], **args)
    assert report["by_subject"][0]["difference_hours"] == -2
    current = report["gps.review_flags"][0]
    notes = [
        dict(
            finding_id=current["finding_id"],
            evidence_id=current["evidence_id"],
            status="Resolved",
            note="Emergency",
        )
    ]
    assert calc([event(1, 5, 60)], notes=notes, **args)["gps.review_flags"][0]["status"] == "Resolved"
    renewed = calc([event(1, 5, 61)], notes=notes, **args)["gps.review_flags"][0]
    assert renewed["status"] == "Open" and renewed["renewed_review"]
    assert renewed["note"] == "Emergency"


def test_midday_change_and_commute():
    assignments = [
        dict(store_id=1, employee_id=1, end_at=BASE + timedelta(hours=12)),
        dict(store_id=1, employee_id=2, start_at=BASE + timedelta(hours=12)),
    ]
    events = [
        event(1, 0, 10, kind="travel", origin_category="home", origin_own_home=True, miles=13),
        event(2, 10, 50),
        event(3, 720, 5, kind="travel", origin_category="store", miles=4),
        event(4, 725, 60),
        event(5, 800, 20, category="home"),
        event(6, 830, 5, category="warehouse", base=True),
    ]
    report = calc(events, assignments=assignments, exclude_commute=True)
    assert [r["assignment"] for r in report["gps.visit_details"]] == ["Own", "Other technician"]
    assert report["gps.overview"][0]["miles"] == 4
    assert report["gps.overview"][0]["travel_minutes"] == 5
    assert report["timeline"][0]["driving_basis"] == "Commute excluded"
    assert report["timeline"][0]["included_travel_minutes"] is None
    assert report["timeline"][0]["included_measured_minutes"] is None
    assert report["gps.overview"][0]["other_minutes"] == 5
    assert report["gps.overview"][0]["mixed_stores"] == 1
    assert len(report["gps.other_stops"]) == 1
    assert len(report["gps.supply_stops"]) == 1


def test_dst_rounded_and_validation():
    report = calc([event(1, -1170, 120)], start="2026-11-01", end="2026-11-01", zone="America/New_York")
    assert report["gps.daily_activity"][0]["span_minutes"] == 120
    assert report["gps.daily_activity"][0]["store_minutes"] == 120
    report = calc([event(1, 0, 0, kind="travel", duration_minutes=0.45), event(2, 1, 30, duration_minutes=29.55)])
    assert report["gps.daily_activity"][0]["measured_minutes"] == 30
    with pytest.raises(ValueError):
        calc([event(1, 0, 60, start=BASE.replace(tzinfo=None))])
    with pytest.raises(ValueError):
        calc([event(1, 0, 60, profile_id="a"), event(2, 60, 30, profile_id="b")])
    for rule in ({"max_travel": 101}, {"max_stores": 1.5}, {"max_idle": -1}, {"min_span": 100, "max_span": 50}):
        with pytest.raises(ValueError):
            validate_rules(rule)


def test_measured_denominator_and_partial_data():
    events = [
        event(1, 0, 30, kind="travel", idle_minutes=5, warnings=["Idle overlap unknown"]),
        event(2, 30, 60),
        event(3, 90, 30, kind="travel", store=2),
        event(4, 120, None, store=2),
    ]
    report = calc(events)
    row = report["gps.overview"][0]
    assert row["travel_percent"] == 50
    assert row["denominator_minutes"] == 120
    assert "incomplete" in row["denominator_basis"]
    assert row["unknown_duration"] == 1
    assert report["timeline"][0]["idle_minutes"] == 5
    assert report["timeline"][0]["source_quality"] == "Idle overlap unknown"
    # A final unknown stop cannot generate 100% travel with no measured stop evidence.
    assert calc(events[2:])["gps.overview"][0]["travel_percent"] is None


def test_attribution_overlap_and_segment_basis():
    overlapping = [event(1, 0, 60), event(2, 30, 60, vehicle="Another truck")]
    overall = calc(overlapping)["gps.overview"][0]
    assert overall["store_minutes"] == 90
    assert overall["overlap_conflict"]
    events = [
        event(1, 0, 30, kind="travel", miles=12, origin_category="home", origin_own_home=True),
        event(2, 100, 10, kind="travel", miles=3, origin_category="home", origin_own_home=True),
        event(3, 120, 5, kind="travel", miles=2, origin_category="store", category="warehouse"),
        event(4, 180, 60, kind="travel", miles=15, origin_category="warehouse", category="home", own_home=True),
    ]
    result = calc(events, exclude_commute=True)
    overall = result["gps.overview"][0]
    assert overall["miles"] == 5 and overall["supply_miles"] == 2
    assert [r["excluded"] for r in result["timeline"]] == [True, False, False, True]


def test_coverage_states_and_no_false_review():
    calendar = [
        dict(date=DATE, employee_id=1, expected=True, driving=True, vehicle="V1", covered=None),
        dict(date="2026-11-03", employee_id=1, expected=True, driving=True, vehicle=None, covered=None),
        dict(
            date="2026-11-04",
            employee_id=1,
            expected=False,
            driving=False,
            vehicle="V1",
            covered=True,
            attendance="PTO",
        ),
        dict(
            date="2026-11-05",
            employee_id=1,
            expected=True,
            driving=False,
            vehicle="V1",
            covered=True,
            attendance="Training",
        ),
        dict(date="2026-11-06", employee_id=1, expected=True, driving=True, vehicle="V1", covered=True),
    ]
    result = calc([], end="2026-11-06", days=calendar)
    assert [f["date"] for f in result["gps.review_flags"]] == ["2026-11-06"]
    assert [d["state"] for d in result["by_subject"]] == [
        "Report coverage unavailable",
        "Vehicle assignment unresolved",
        "PTO",
        "Training",
        "No GPS activity — review",
    ]
    assert result["gps.overview"][0]["review_days"] == 1


def test_provenance_only_does_not_reopen_notes():
    rules = {"max_miles": 1}
    events = [event(1, 0, 30, kind="travel", miles=10)]
    current = calc(events, rules=rules)["gps.review_flags"][0]
    notes = [dict(finding_id=current["finding_id"], evidence_id=current["evidence_id"], status="Resolved")]
    revised = calc([dict(events[0], source="another upload")], rules=rules, notes=notes)
    assert revised["gps.review_flags"][0]["status"] == "Resolved"


def test_calendar_drilldown_reconciliation():
    events = [
        event(1, 0, 20, kind="travel", miles=7),
        event(2, 20, 30),
        event(3, 29 * 1440, 10, kind="travel", miles=9),
        event(4, 29 * 1440 + 10, 50),
    ]
    result = calc(events, start="2026-11-01", end="2026-12-31")
    assert len(result["weekly"]) == 10
    assert [r["miles"] for r in result["gps.history"]] == [7, 9]
    for table in ("weekly", "gps.history"):
        for row in result[table]:
            daily = [d for d in result["gps.daily_activity"] if row["start"] <= d["date"] <= row["end"]]
            assert sum(d["miles"] or 0 for d in daily) == (row["miles"] or 0)
            assert sum(d["visits"] for d in daily) == row["visits"]


def test_combined_store_time_and_visit_evidence():
    result = calc([
        event(1, 0, 10, kind="travel", miles=6),
        event(2, 10, 60),
        event(3, 40, 60, employee_id=2, vehicle="Truck 2"),
    ])
    store = result["gps.store_summary"][0]
    assert store["minutes"] == 120 and store["elapsed_presence_minutes"] == 90
    trip, stop, other = result["timeline"]
    assert trip["session_id"] == stop["session_id"] != other["session_id"]
    assert stop["inbound_miles"] == 6 and stop["miles"] is None



def test_unlinked_home_is_private_without_establishing_commuting():
    trip = event(1, 0, 15, kind="travel", origin_category="home", miles=9)
    report = calc([trip], exclude_commute=True)
    assert report["gps.overview"][0]["miles"] == 9
    assert report["gps.start_finish"][0]["home_base_departure"] is None
    assert report["timeline"][0]["segment"] == "Unclassified"


def test_driving_midnight_contributions():
    events = [event(1,1420,60,kind="travel"),event(2,1480,20)]
    data = calc(events,end="2026-11-03")
    start, continuation, stop = data["timeline"]
    assert start["continues"] and start["included_travel_minutes"] == 20
    assert continuation["carried_in"] and continuation["included_travel_minutes"] == 40
    assert stop["included_measured_minutes"] == 20
    assert data["gps.overview"][0]["travel_percent"] == 75
    assert calc(events,start="2026-11-03",end="2026-11-03")["timeline"] == [continuation,stop]


def test_driving_contributions():
    data = calc([
        event(1,0,60,kind="travel"),event(2,60,120),event(3,120,120),
        event(4,240,None),event(5,1440,30,kind="travel"),event(6,1470,30),
        event(7,2880,60,kind="travel"),event(8,2910,60),
        event(9,4320,30,kind="travel"),event(10,4350,None),
    ],end="2026-11-05")
    intervals = data["timeline"]
    overview, = data["gps.overview"]
    assert overview["travel_percent"] == 30
    assert sum(r["included_travel_minutes"] or 0 for r in intervals) == overview["travel_ratio_minutes"] == 90
    assert sum(r["included_measured_minutes"] or 0 for r in intervals) == overview["denominator_minutes"] == 300
    assert intervals[2]["included_measured_minutes"] == 60
    assert intervals[2]["driving_basis"] == "Overlap counted once"
    assert intervals[3]["driving_basis"] == "Duration unavailable"
    assert intervals[6]["driving_basis"] == "Day omitted · conflicting intervals"
    assert intervals[8]["driving_basis"] == "Day omitted · missing stop duration"
    assert data["gps.travel_store_time"][2]["driving_basis"] == intervals[6]["driving_basis"]
    assert data["gps.daily_activity"][3]["driving_basis"] == intervals[8]["driving_basis"]


def test_driving_share_keeps_independent_driver_days():
    other = dict(employee_id=2, employee="Robin", vehicle="Van")
    good = [event(1,0,60,kind="travel"), event(2,60,180)]
    incomplete = [event(3,0,30,kind="travel",**other), event(4,30,None,**other)]
    tomorrow = [event(5,1440,30,kind="travel",**other), event(6,1470,30,**other)]
    data = calc(good + incomplete + tomorrow, end="2026-11-03")
    for key in ("gps.overview", "weekly", "gps.history"):
        summary, = data[key]
        assert summary["travel_minutes"] == 120
        assert (summary["travel_ratio_minutes"],summary["denominator_minutes"],summary["travel_percent"]) == (90,300,30)
        assert summary["partly_included_days"] == 1
    rows = data["timeline"]
    assert sum(r["included_travel_minutes"] or 0 for r in rows) == 90
    assert sum(r["included_measured_minutes"] or 0 for r in rows) == 300
    assert {r["driving_basis"] for r in rows if r["date"] == DATE and r["employee_id"] == 2} == {
        "Day omitted · missing stop duration"}
    assert sum(r["travel_ratio_minutes"] for r in data["comparison"]) == 90
    # An overlap for a second driver cannot erase the first driver's evidence.
    conflict = calc(good + [incomplete[0],event(7,15,60,**other)])
    assert conflict["gps.overview"][0]["travel_percent"] == 25
    assert conflict["gps.daily_activity"][0]["overlap_conflict"]
    # Neither a measured stop alone nor a trip with no measured stop is eligible here.
    assert calc([good[1]] + incomplete)["gps.overview"][0]["travel_percent"] is None
    shared = calc(good + [dict(r, vehicle="Truck") for r in incomplete])
    assert shared["gps.overview"][0]["travel_percent"] is None
    assert all(r["included_measured_minutes"] is None for r in shared["timeline"])
    assert all("conflicting vehicle attribution" in r["driving_basis"] for r in shared["timeline"])
    handoff = calc(good + [event(10,240,30,kind="travel",employee_id=2),event(11,270,30,employee_id=2)])
    assert handoff["gps.overview"][0]["travel_percent"] == 30


def test_period_driving_share_and_optional_pmt_target():
    from src.gps_metrics import driving_share
    report = calc([event(1,0,60,kind="travel"),event(2,60,180),
                   event(3,1440,30,kind="travel"),event(4,1470,30)],end="2026-11-03")
    row = report["gps.overview"][0]
    assert (row["travel_ratio_minutes"],row["denominator_minutes"],row["travel_percent"]) == (90,300,30)
    rules = validate_rules(dict(pmt_travel_low=20,pmt_travel_high=25))
    row["coverage"] = "Declared coverage"
    driving_share(row,rules,True)
    assert row["driving_target"] == "Above"
    driving_share(row,rules,False)
    assert row["driving_target"] == "No target"
    for value, expected in [(10,"Below"),(20,"Within"),(25,"Within"),(None,"Insufficient coverage")]:
        row["travel_percent"] = value
        driving_share(row,rules,True)
        assert row["driving_target"] == expected
    with pytest.raises(ValueError):
        validate_rules({"pmt_travel_low":30,"pmt_travel_high":25})
    row["travel_percent"] = 10
    driving_share(row,validate_rules({"pmt_travel_high":25}),True)
    assert row["driving_target"] == "Within"
