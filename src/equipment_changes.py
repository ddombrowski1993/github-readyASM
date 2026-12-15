"""Compare immutable reported assignments independently of today's employee directory."""
from collections import Counter, defaultdict
from functools import lru_cache

from src.equipment_reporting import CLOSED, ELIGIBLE, OPEN, CANCELLED, person_key, store_number
from src.equipment_reporting_schedule import release_month


ORDER_CHANGES = {
    "added": "Added", "missing": "Missing", "incoming": "Transferred in", "outgoing": "Transferred out",
    "reopened": "Reopened", "cancelled": "Cancelled", "unknown": "Unknown status",
    "uncertain": "Check identity", "closed0": "Earlier completed", "closed1": "Later completed",
    "open": "Currently open", "unlocated": "Missing store number",
}


def compare_work(before, after, cycle, *, detail=None, selected=None, visits=None):
    """Return order and store cohorts. Scope changes cannot contribute to a matched gain."""
    @lru_cache(maxsize=512)
    def period(value):
        month = release_month(value, cycle.replace("-H", " H"))
        return month.isoformat()[:7] if month else None

    names = {}
    counts = defaultdict(Counter)
    requested = detail.get("change") if detail else None
    affected = set()

    def track(key, field, wo):
        counts[key][field] += 1
        if field == requested and key == detail["key"]:
            affected.add(wo)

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
            orders[wo] = (key, number, release, status, equipment, name)
            if status != CANCELLED:
                stores[number][side].add(wo)
            if selected is not None and wo not in selected[side]:
                continue
            names[key] = name if key else "Unverified assignment"
            if status in ELIGIBLE:
                if number:
                    portfolios[key][side].add(number)
                else:
                    track(key, "unlocated" if side else "unlocated0", wo)
                counts[key]["eligible" + str(side)] += 1
                if status == CLOSED:
                    track(key, "closed" + str(side), wo)
                elif side:
                    track(key, "open", wo)
            elif side:
                track(key, "cancelled" if status == CANCELLED else "unknown", wo)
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
            track(new[0], "added", wo)
        elif new is None:
            track(old[0], "missing", wo)
        elif old[1:3] != new[1:3] or not all(new[:3]) or not old[0]:
            key = new[0] if selected is None or wo in selected[1] else old[0]
            track(key, "uncertain", wo)
        elif old[0] != new[0]:
            if selected is None or wo in selected[0]:
                track(old[0], "outgoing", wo)
            if selected is None or wo in selected[1]:
                track(new[0], "incoming", wo)
        elif wo in matched:
            if selected is not None and (wo not in selected[0] or wo not in selected[1]):
                continue
            visible.add(wo)
            stats = counts[new[0]]
            stats["matched"] += 1
            stats["before"] += old[3] == CLOSED
            stats["after"] += new[3] == CLOSED
            stats["newly"] += old[3] in OPEN and new[3] == CLOSED
            if old[3] == CLOSED and new[3] in OPEN:
                track(new[0], "reopened", wo)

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
        excluded = requested in ("excluded0", "excluded1")
        if excluded:
            side = int(requested[-1])
            if detail["stores"]:
                stable = portfolios[key][0] & portfolios[key][1] & consistent
                candidates = {wo for number in portfolios[key][side] - stable for wo in stores[number][side]}
            else:
                candidates = {wo for wo, item in versions[side].items()
                              if item[0] == key and item[3] in ELIGIBLE and wo not in visible
                              and (selected is None or wo in selected[side])}
        elif requested == "portfolio":
            # Store completion uses all contributing orders at the selected stores,
            # including work reported for other people.
            membership = []
            for side, orders in enumerate(versions):
                if detail["stores"]:
                    members = {wo for number in portfolios[key][side] for wo in stores[number][side]}
                else:
                    members = {wo for wo, item in orders.items() if item[0] == key and item[3] in ELIGIBLE
                               and (selected is None or wo in selected[side])}
                membership.append(members)
            candidates = membership[0] | membership[1]
        elif requested in ORDER_CHANGES:
            candidates = affected
        elif requested in ("done0", "done1"):
            side = int(requested[-1])
            candidates = {wo for number in portfolios[key][side] & full[side] for wo in stores[number][side]}
        else:
            candidates = matched if detail["stores"] else visible
        for wo in sorted(candidates):
            old, new = prior.get(wo), current.get(wo)
            if requested in (None, "all", "new"):
                if detail["stores"]:
                    if old[1] not in consistent or not all(old[1] in side for side in portfolios[key]):
                        continue
                    if detail["newly"] and (old[1] in full[0] or old[1] not in full[1]):
                        continue
                elif old[0] != key or (detail["newly"] and (old[3] == CLOSED or new[3] != CLOSED)):
                    continue
            earlier = requested in ("done0", "closed0", "outgoing", "excluded0") or (
                requested == "portfolio" and wo not in membership[1])
            reference = old if earlier else new or old
            records.append(dict(store=reference[1], release=reference[2], wo=wo, equipment=reference[4],
                                prior=old[3] if old else "Absent", current=new[3] if new else "Absent",
                                prior_assignment=old[5] if old else None, current_assignment=new[5] if new else None,
                                prior_store=old[1] if old else None, current_store=new[1] if new else None,
                                prior_release=old[2] if old else None, current_release=new[2] if new else None,
                                assignment=reference[0], completed_by="Unknown"))
            if excluded:
                if detail["stores"]:
                    number = reference[1]
                    if stores[number][0] != stores[number][1]:
                        reason = "Store order membership changed"
                    elif number not in consistent:
                        reason = "Store has unmatched assignments, releases or statuses"
                    else:
                        reason = "Store outside selected portfolio at other cutoff"
                elif not old or not new:
                    reason = "Absent from earlier report" if not old else "Absent from later report"
                elif not all(old[:3]) or not all(new[:3]):
                    reason = "Missing assignment, store or release"
                elif old[1] != new[1]:
                    reason = "Store changed"
                elif old[2] != new[2]:
                    reason = "Release changed"
                elif old[0] != new[0]:
                    reason = "Assignment transferred"
                elif wo not in matched:
                    reason = "Ineligible status at other cutoff"
                else:
                    reason = "Outside selected filters at other cutoff"
                records[-1]["exclusion_reason"] = reason
            if requested == "portfolio":
                records[-1].update(earlier_portfolio=wo in membership[0], later_portfolio=wo in membership[1])
        return records
    result = []
    for key in sorted(names):
        stats = counts[key]
        left, right = portfolios[key]
        stable = left & right & consistent
        row = dict(key=key, technician=names[key], open=stats["open"], unlocated=stats["unlocated"],
                   stores0=len(left), stores1=len(right), done0=len(left & full[0]), done1=len(right & full[1]),
                   comparable_stores=len(stable), stores_before=len(stable & full[0]), stores_after=len(stable & full[1]),
                   new_stores=len((stable & full[1])-full[0]), orders_per_store=stats["eligible1"]/len(right) if right and not stats["unlocated"] else None)
        if visits is not None:
            row["scheduled_visits"] = sum(visits[number] for number in right) if right and not stats["unlocated"] else None
        for field in ("eligible0 eligible1 closed0 closed1 matched before after newly reopened incoming outgoing "
                      "added missing uncertain cancelled unknown").split():
            row[field] = stats[field]
        for prefix, denominator in (("", stats["matched"]), ("stores_", len(stable))):
            row[prefix + "gain"] = (100 * (row[prefix+"after"]-row[prefix+"before"]) / denominator
                                     if denominator else None)
        for prefix, total, done in (("", "eligible", "closed"), ("stores_", "stores", "done")):
            first, last = row[total+"0"], row[total+"1"]
            row[prefix+"portfolio_change"] = (
                100 * (row[done+"1"] * first - row[done+"0"] * last) / (first * last)
                if first and last else None)
        result.append(row)
    return result
