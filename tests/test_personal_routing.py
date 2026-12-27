"""Independent great-circle reference and a synthetic Ohio round trip. No account data."""
from itertools import permutations
from math import acos, cos, radians, sin
from random import Random

import pytest

from src.personal_routing import Travel, order_stops, road_table


def point(label, lat, lon):
    return dict(store_id=label, latitude=lat, longitude=lon)


MENTOR = point("Mentor", 41.667, -81.34)
OHIO = [
    point("Hebron", 39.96, -82.49), point("East", 39.94, -82.88),
    point("South", 39.88, -82.98), point("West", 39.96, -83.10),
    point("Northwest", 40.04, -83.08), point("North", 40.09, -82.94),
    point("Wooster", 40.805, -81.935), point("Central", 39.98, -83.01),
]


def reference(a, b):
    x, y = radians(a["latitude"]), radians(b["latitude"])
    z = radians(a["longitude"] - b["longitude"])
    return 3958.8 * acos(min(1, sin(x)*sin(y) + cos(x)*cos(y)*cos(z)))


def length(order, end):
    path = [MENTOR, *order] + ([end] if end else [])
    return sum(reference(a, b) for a, b in zip(path, path[1:]))


@pytest.mark.parametrize("end", [MENTOR, point("Hotel", 39.85, -83.14), None])
def test_ohio_against_all_40320_orders(end):
    optimum = min(length(order, end) for order in permutations(OHIO))
    for entry in [OHIO, OHIO[::-1], OHIO[3:] + OHIO[:3]]:
        plan = order_stops(entry, MENTOR, end, "recommended")
        assert length(plan, end) == pytest.approx(optimum)
        assert sorted(p["store_id"] for p in plan) == sorted(p["store_id"] for p in entry)
    if end == MENTOR:
        assert round(optimum, 1) == 323.0
        assert plan[0] == OHIO[6] or plan[-1] == OHIO[6]
        assert round(length(OHIO, end), 1) == 480.3
        assert order_stops(OHIO, MENTOR, end, "custom") == OHIO


def test_preferences_and_pins():
    outward = sorted(OHIO, key=lambda s: reference(MENTOR, s))
    for mode, first in (("closest", outward[0]), ("furthest", outward[-1])):
        actual = order_stops(OHIO, MENTOR, MENTOR, mode)
        assert actual[0] == first
        assert length(actual, MENTOR) == pytest.approx(min(
            length(order, MENTOR) for order in permutations(OHIO) if order[0] == first))
    assert order_stops(OHIO, MENTOR, None, "outward") == outward
    pinned = [dict(p, locked=i in (1, 5)) for i, p in enumerate(OHIO)]
    optimum = min(length(order, MENTOR) for order in permutations(pinned)
                  if order[1] == pinned[1] and order[5] == pinned[5])
    actual = order_stops(pinned, MENTOR, MENTOR, "recommended", thorough=True)
    assert actual[1] == pinned[1] and actual[5] == pinned[5]
    assert length(actual, MENTOR) == pytest.approx(optimum)


@pytest.mark.parametrize("size", [13, 15, 45, 100])
def test_large_routes_keep_stops_and_never_increase_cost(size):
    rng = Random(size)
    stops = [dict(point(i, 39 + rng.random()*3, -83 + rng.random()*2), locked=i % 13 == 8)
             for i in range(size)]
    end = point("hotel", 40.23, -82.46)
    regular = order_stops(stops, MENTOR, end, "recommended")
    improved = order_stops(regular, MENTOR, end, "recommended", thorough=True)
    assert length(improved, end) <= length(regular, end) + 1e-7
    assert length(regular, end) < length(stops, end)
    assert {p["store_id"] for p in improved} == set(range(size))
    for i, s in enumerate(stops):
        if s["locked"]:
            assert regular[i] == improved[i] == s


def test_private_table_and_one_way_costs(monkeypatch):
    from io import BytesIO
    import json

    stops = OHIO[:2]
    # A one-way detour makes visiting the second destination first much faster.
    matrix = dict(code="Ok", distances=[[0, 8000, 600], [800, 0, 110], [100, 120, 0]],
                  durations=[[0, 900, 90], [120, 0, 12], [10, 11, 0]])

    class Provider:
        def open(self, url, timeout):
            assert url.startswith("https://routing.example.test/table/v1/driving/-82.490000,39.960000")
            assert "Mentor" not in url and timeout <= 5
            return BytesIO(json.dumps(matrix).encode())

    monkeypatch.delenv("FIELD_PLANNER_PERSONAL_OSRM_URL", raising=False)
    with pytest.raises(ValueError, match="unavailable"):
        road_table(stops)
    monkeypatch.setenv("FIELD_PLANNER_PERSONAL_OSRM_URL", "https://routing.example.test")
    monkeypatch.setattr("src.personal_routing.build_opener", lambda _: Provider())
    table = road_table([*stops, MENTOR, MENTOR])
    travel = Travel({"roads": table, "speed": 35})
    assert order_stops(stops, MENTOR, MENTOR, "recommended", travel) == stops[::-1]
    assert travel.leg(stops[1], stops[0]) == (800/1609.344, 2)
    matrix["distances"][0][1] = None
    with pytest.raises(ValueError, match="incomplete"):
        road_table([*stops, MENTOR])


def test_columbus_cluster_where_the_previous_reversal_search_stalled():
    stops = [point(i, lat, lon) for i, (lat, lon) in enumerate([
        (39.96, -82.49), (39.977, -82.889), (39.871, -82.931), (39.957, -83.168),
        (40.006, -83.038), (40.08, -83), (40.805, -81.935), (39.954, -82.985),
    ])]
    prior = [stops[i] for i in (6, 0, 2, 3, 4, 5, 7, 1)]
    assert round(length(prior, MENTOR), 1) == 339.8
    regular = order_stops(stops, MENTOR, MENTOR, "recommended")
    rethink = order_stops(prior, MENTOR, MENTOR, "recommended", thorough=True)
    reference_miles = min(length(seq, MENTOR) for seq in permutations(stops))
    assert round(reference_miles, 1) == 330.3
    assert length(regular, MENTOR) == pytest.approx(reference_miles)
    assert length(rethink, MENTOR) == pytest.approx(reference_miles)
