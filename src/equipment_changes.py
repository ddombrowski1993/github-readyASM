"""Compare immutable reported assignments independently of today's employee directory."""
from collections import Counter, defaultdict
from functools import lru_cache

from src.equipment_reporting import CLOSED, ELIGIBLE, OPEN, CANCELLED, person_key, store_number
from src.equipment_reporting_schedule import release_month


def compare_work(before, after, cycle, *, detail=None, selected=None, visits=None):
    """Return order and store cohorts. Scope changes cannot contribute to a matched gain."""
    @lru_cache(maxsize=512)
    def period(value):
        month = release_month(value, cycle.replace("-H", " H"))
        return month.isoformat()[:7] if month else None

    names = {}
    counts = defaultdict(Counter)
    stores = defaultdict(lambda: [set(), set()])
    portfolios = defaultdict(lambda: [set(), set()])
    versions = []
    for side, frame in enumerate((before, after)):
        orders = {}
        fields = ["wo", "store", "dispatched", "reported_technician", "status", "is_person", "equipment"]
        for wo, raw, dispatched, name, status, person, equipment in frame[fields].itertuples(index=False, name=None):
            key = person_key(name) if person else ""
            number = store_number(raw)
            release = period(dispatched)
            orders[wo] = (key, number, release, status, equipment)
            if status != CANCELLED:
                stores[number][side].add(wo)
            if selected is not None and wo not in selected[side]:
                continue
            names[key] = name if key else "Unverified assignment"
            if status in ELIGIBLE:
                portfolios[key][side].add(number)
                counts[key]["eligible" + str(side)] += 1
                counts[key]["closed" + str(side)] += status == CLOSED
            elif side:
                counts[key]["cancelled" if status == CANCELLED else "unknown"] += 1
        versions.append(orders)
    prior, current = versions
    matched = set()
    visible = set()
    for wo in prior.keys() | current.keys():
        old, new = prior.get(wo), current.get(wo)
        if (old and new and old[:3] == new[:3] and all(new[:3])
                and old[3] in ELIGIBLE and new[3] in ELIGIBLE):
            matched.add(wo)
        if selected is not None and wo not in selected[0] and wo not in selected[1]:
            continue
        if old is None:
            counts[new[0]]["added"] += 1
        elif new is None:
            counts[old[0]]["missing"] += 1
        elif old[1:3] != new[1:3] or not new[1] or not new[2]:
            counts[new[0]]["uncertain"] += 1
        elif old[0] != new[0]:
            if selected is None or wo in selected[0]:
                counts[old[0]]["outgoing"] += 1
            if selected is None or wo in selected[1]:
                counts[new[0]]["incoming"] += 1
        elif wo in matched:
            if selected is not None and (wo not in selected[0] or wo not in selected[1]):
                continue
            visible.add(wo)
            stats = counts[new[0]]
            stats["matched"] += 1
            stats["before"] += old[3] == CLOSED
            stats["after"] += new[3] == CLOSED
            stats["newly"] += old[3] in OPEN and new[3] == CLOSED
            stats["reopened"] += old[3] == CLOSED and new[3] in OPEN

    full = [set(), set()]
    consistent = set()
    for number, (left, right) in stores.items():
        for side, members in enumerate((left, right)):
            if number and members and all(versions[side][wo][2] and versions[side][wo][3] == CLOSED for wo in members):
                full[side].add(number)
        if left and left == right and left <= matched:
            consistent.add(number)
    if detail is not None:
        key = detail["key"]
        records = []
        for wo in sorted(matched if detail["stores"] else visible):
            old, new = prior[wo], current[wo]
            if detail["stores"]:
                if old[1] not in consistent or not all(old[1] in side for side in portfolios[key]):
                    continue
            elif old[0] != key:
                continue
            if detail["newly"]:
                if detail["stores"]:
                    if old[1] in full[0] or old[1] not in full[1]:
                        continue
                elif old[3] == CLOSED or new[3] != CLOSED:
                    continue
            records.append(dict(store=old[1], release=old[2], wo=wo, equipment=new[4],
                                prior=old[3], current=new[3], assignment=old[0], completed_by="Unknown"))
        return records
    result = []
    for key in sorted(names):
        stats = counts[key]
        left, right = portfolios[key]
        stable = left & right & consistent
        row = dict(key=key, technician=names[key], open=stats["eligible1"]-stats["closed1"],
                   stores0=len(left), stores1=len(right), done0=len(left & full[0]), done1=len(right & full[1]),
                   comparable_stores=len(stable), stores_before=len(stable & full[0]), stores_after=len(stable & full[1]),
                   new_stores=len((stable & full[1])-full[0]), orders_per_store=stats["eligible1"]/len(right) if right else None)
        if visits is not None:
            row["scheduled_visits"] = sum(visits[number] for number in right) if right and "" not in right else None
        for field in ("eligible0 eligible1 closed0 closed1 matched before after newly reopened incoming outgoing "
                      "added missing uncertain cancelled unknown").split():
            row[field] = stats[field]
        for prefix, denominator in (("", stats["matched"]), ("stores_", len(stable))):
            row[prefix + "gain"] = (100 * (row[prefix+"after"]-row[prefix+"before"]) / denominator
                                     if denominator else None)
        result.append(row)
    return result
