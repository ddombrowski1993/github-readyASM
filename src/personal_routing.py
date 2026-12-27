"""Distance and ordering for private Site Visits only. All costs include both endpoints."""
from functools import lru_cache
import json
import math
import os
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

import numpy as np

from src.scheduler import haversine_miles


def coords(point):
    return point["latitude"], point["longitude"]


def distance(a, b):
    return haversine_miles(*coords(a), *coords(b))


def road_provider():
    # Operator supplied only. Never default to a public demo or accept a URL from a client.
    url = os.getenv("FIELD_PLANNER_PERSONAL_OSRM_URL", "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.hostname and parts.scheme == "https" and not (parts.username or parts.query or parts.fragment):
        return url
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def road_table(points):
    """One opt-in OSRM table, saved privately for stable comparisons and offline exports."""
    url = road_provider()
    if not url:
        raise ValueError("Road estimates are unavailable. Choose straight-line estimates to continue.")
    keys = list(dict.fromkeys(map(coords, points)))
    query = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in keys)
    try:
        with build_opener(NoRedirect).open(
                f"{url}/table/v1/driving/{query}?annotations=distance,duration", timeout=4) as response:
            result = json.loads(response.read(2_000_000))
        if result["code"] != "Ok" or result.get("fallback_speed_cells"):
            raise ValueError
        table = {"points": keys}
        for field in ("distances", "durations"):
            rows = result[field]
            if len(rows) != len(keys) or any(len(row) != len(keys) for row in rows):
                raise ValueError
            if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for row in rows for x in row):
                raise ValueError
            table[field] = rows
        return table
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("Road estimates are incomplete. Retry or choose straight-line estimates.") from None


class Travel:
    def __init__(self, plan):
        self.table = plan.get("roads")
        self.speed = plan["speed"]
        if self.table:
            self.index = {tuple(p): i for i, p in enumerate(self.table["points"])}

    def leg(self, a, b):
        if self.table:
            i, j = self.index[coords(a)], self.index[coords(b)]
            return self.table["distances"][i][j] / 1609.344, self.table["durations"][i][j] / 60
        miles = distance(a, b)
        return miles, miles * 60 / self.speed


def exact(cost, fixed):
    """Held–Karp over free stops. Fixed slots have only one possible transition."""
    n = len(cost) - 2
    free = sum(1 << i for i in range(n) if i not in fixed.values())
    choices = {}

    @lru_cache(None)
    def solve(slot, last, mask):
        if slot == n:
            return cost[last][n+1]
        if slot in fixed:
            i = fixed[slot]
            return cost[last][i] + solve(slot+1, i, mask)
        remaining = mask
        best = math.inf
        while remaining:
            bit = remaining & -remaining
            remaining ^= bit
            i = bit.bit_length() - 1
            score = cost[last][i] + solve(slot+1, i, mask ^ bit)
            if score < best:
                best = score
                choices[slot, last, mask] = i
        return best

    solve(0, n, free)
    order = []
    last = n
    for slot in range(n):
        last = fixed[slot] if slot in fixed else choices[slot, last, free]
        order.append(last)
        free &= ~(1 << last)
    solve.cache_clear()
    return order


def search(cost, fixed, points, origin, thorough):
    """Multi-start search. Test directed reversals and exchanges across fixed positions."""
    matrix = np.asarray(cost)
    n = len(points)
    free = [i for i in range(n) if i not in fixed.values()]
    slots = [i for i in range(n) if i not in fixed]

    def fill(sequence):
        it = iter(sequence)
        return [fixed[i] if i in fixed else next(it) for i in range(n)]

    def greedy(backwards):
        available = set(free)
        order = [None] * n
        last = n+1 if backwards else n
        for i in (reversed(range(n)) if backwards else range(n)):
            if i in fixed:
                last = fixed[i]
            else:
                last = min(available, key=lambda j: cost[j][last] if backwards else cost[last][j])
                available.remove(last)
            order[i] = last
        return order

    lat, lon = coords(origin)
    sweep = sorted(free, key=lambda i: math.atan2(points[i]["latitude"] - lat, points[i]["longitude"] - lon))
    seeds = [fill(free), greedy(False), greedy(True), fill(sweep), fill(reversed(sweep))]
    if thorough:
        seeds.append(fill(reversed(free)))
        for axis in ("latitude", "longitude"):
            by_axis = sorted(free, key=lambda i: points[i][axis])
            seeds.extend([fill(by_axis), fill(reversed(by_axis))])
        # Break out of local minima without making preview and acceptance disagree.
        rng = np.random.default_rng(42)
        seeds.extend(fill(rng.permutation(free)) for _ in range(4))

    left, right = np.triu_indices(n, 1)
    unlocked = np.isin(np.arange(n), slots)
    blocks = np.cumsum(~unlocked)
    a, b = (x[unlocked[left] & unlocked[right] & (blocks[left] == blocks[right])] + 1 for x in (left, right))
    i, j = (x[unlocked[left] & unlocked[right] & (right > left + 1)] + 1 for x in (left, right))

    def improve(seed):
        path = np.array([n, *seed, n+1])
        for _ in range(80 if thorough else 36):
            edges = matrix[path[:-1], path[1:]]
            # Reversing a segment also reverses its interior one-way costs.
            delta = np.r_[0, np.cumsum(matrix[path[1:], path[:-1]] - edges)]
            reverse = (matrix[path[a-1], path[b]] + matrix[path[a], path[b+1]]
                       - edges[a-1] - edges[b] + delta[b-1] - delta[a-1])
            swap = (matrix[path[i-1], path[j]] + matrix[path[j], path[i+1]]
                    + matrix[path[j-1], path[i]] + matrix[path[i], path[j+1]]
                    - edges[i-1] - edges[i] - edges[j-1] - edges[j])
            change = min(reverse.min(initial=0), swap.min(initial=0))
            if change >= -1e-9:
                break
            if change == reverse.min(initial=0):
                k = reverse.argmin()
                path[a[k]:b[k]+1] = path[a[k]:b[k]+1][::-1]
            else:
                k = swap.argmin()
                path[i[k]], path[j[k]] = path[j[k]], path[i[k]]
        return path[1:-1].tolist()

    def score(order):
        return sum(cost[x][y] for x, y in zip([n, *order], [*order, n+1]))

    return min([*seeds, *map(improve, seeds)], key=score)


def order_stops(stops, start, end, mode, travel=None, *, thorough=False):
    if mode == "custom" or len(stops) < 2:
        return stops
    travel = travel or Travel({"speed": 35})
    n = len(stops)
    fixed = {i: i for i, s in enumerate(stops) if s.get("locked")}
    free = [i for i in range(n) if i not in fixed]
    if len(free) < 2:
        return stops
    points = [*stops, start, end]
    # Miles are the objective. At equal mileage prefer a shorter driving time.
    def weight(a, b):
        if not a or not b:
            return 0.0
        miles, minutes = travel.leg(a, b)
        return miles + minutes * 1e-10

    cost = [[weight(a, b) for b in points] for a in points]
    if mode == "outward":
        outward = iter(sorted(free, key=cost[n].__getitem__))
        return [s if i in fixed else stops[next(outward)] for i, s in enumerate(stops)]
    if mode in ("closest", "furthest") and 0 not in fixed:
        fixed[0] = (min if mode == "closest" else max)(free, key=cost[n].__getitem__)
    if n - len(fixed) <= (14 if thorough else 12):
        order = exact(cost, fixed)
    else:
        order = search(cost, fixed, stops, start, thorough)
    return [stops[i] for i in order]
