"""Scenario-only staffing assumptions and deterministic, selectable assignment proposals."""
from collections import Counter, defaultdict
from fractions import Fraction
from datetime import date

from sqlalchemy import text

from src.react_scenarios import Conflict, base_distance, digest, label, optional_date, proposed_owner, state


def settings(plan):
    return plan.get("staffing", {"limits":{}, "removed":[], "date":""})


def remember(plan):
    plan["undo"] = dict(owners=plan["owners"].copy(), base=plan["base"].copy(), staffing=settings(plan))


def simulate(plan, roster, data):
    person = data.get("person")
    if type(person) not in (str,int) or person not in roster:
        raise ValueError("Choose an eligible scenario recipient.")
    start = optional_date(data)
    if not start:
        raise ValueError("Enter a planning date.")
    limit = data.get("limit")
    if type(limit) is not int or not 0 <= limit <= 10000:
        raise ValueError("Enter available capacity from 0 to 10,000 stores.")
    remember(plan)
    prior = settings(plan)
    removed = [p for p in prior["removed"] if p != person]
    if not limit:
        removed.append(person)
        for key, owner in plan["owners"].items():
            if owner == person:
                plan["owners"][key] = None
    plan["staffing"] = dict(date=start, limits={**prior["limits"],str(person):limit}, removed=removed)


def workload(session, day):
    from src.pmt_evidence import sources, group_sources, release_evidence, summarize
    groups = group_sources(sources(session,dict(cycle_start=day,cycle_end=day)))
    if len(groups) != 1:
        return {}, None
    history, = groups
    rows, incomplete = release_evidence(session, history)
    if incomplete:
        return {}, None
    counts = {}
    for number, items in rows.items():
        result = summarize(list(items.values()))
        if not result["reason"]:
            counts[number] = result["open"]
    return counts, history[0]


def capacity_limits(session, layer, plan, roster, start, end):
    config = settings(plan)
    if layer == "pmt":
        return pmt_capacity(session, config, roster, start, end)
    limits = {}
    for person, info in roster.items():
        limit = config["limits"].get(str(person))
        if info.get("date") and info["date"] > start.isoformat():
            limit = 0
        limits[person] = limit
    if layer != "bet":
        absent = session.scalars(text("""
            select employee_id from calloff_pto where event_date <= :first and coalesce(end_date,event_date) >= :last
              and lower(trim(status))='approved'
        """),dict(first=start,last=end))
        for identifier in absent:
            if identifier in limits:
                limits[identifier] = 0
    return limits, {}


def pmt_capacity(session, config, roster, start, end):
    """Estimate store slots over the remaining workdays without scheduling visits."""
    from src.pmt_planning import workdays
    from src.react_pmt_guards import other_service_days

    if end.year == 9999 and end.month == 12:
        raise ValueError("Choose a planning period before December 9999.")
    months = [list(workdays(date(start.year, month, 1), True, True, None, False, query=None))
              for month in range(start.month, end.month + 1)]
    period_days = {day for month in months for day in month if start <= day <= end}
    # Fetch dates once for the roster. Do not return leave details or hire dates.
    hires = dict(session.execute(text("select id, hire_date from employees where active and hire_date is not null")).all())
    absent = defaultdict(set)
    for person, day in other_service_days(session, start, end):
        absent[person].add(day)
    for person, first, last in session.execute(text("""
        select employee_id, event_date, coalesce(end_date,event_date) from calloff_pto
        where event_date <= :last and coalesce(end_date,event_date) >= :first
          and lower(trim(status))='approved'
    """), dict(first=start, last=end)):
        if person in roster:
            absent[person].update(day for day in period_days if first <= day <= last)
    limits, days = {}, {}
    for person, info in roster.items():
        hire = hires.get(person) or (date.fromisoformat(info["date"]) if info.get("date") else start)
        available = {d for d in period_days if d >= hire} - absent[person]
        override = config["limits"].get(str(person))
        if not available:
            limit = 0
        elif override is not None:
            # A scenario limit covers the selected period, including a partial first month.
            limit = override * len(available) // len(period_days)
        elif info.get("target"):
            fraction = sum(Fraction(len(available.intersection(month)), len(month)) for month in months if month)
            limit = int(info["target"] * fraction)
        else:
            limit = None
        limits[person] = limit
        days[person] = dict(workdays=len(available), period_days=len(period_days))
    return limits, days


def future_visits(session, layer, published, start, end):
    scheduled = None
    if layer == "pmt" and published:
        from src.pmt_schedule_reader import published_pmt_impacts
        scheduled = Counter(r["store_id"] for r in published_pmt_impacts(session, period=(start,end)))
    return scheduled


def compare_workload(session, stores, plan, other, data, equipment, published):
    from src.react_scenarios import people, compare, team_lookup, repair_options
    from src.pmt_schedule_reader import published_pmt_impacts
    from src import hybrid_modules as modules
    from src.equipment_reporting import store_number

    start = date.fromisoformat(optional_date(data) or settings(plan)["date"] or date.today().isoformat())
    end = date(start.year,6,30) if start.month <= 6 else date(start.year,12,31)
    orders,source = workload(session,start) if equipment else ({},None)
    numbers = Counter(store_number(s.store_number) for s in stores.values())
    assignments = compare(session,stores,"pmt",plan,other)
    visits = None
    options = []
    if published and assignments["changes"]:
        changed = [row["id"] for row in assignments["changes"]]
        impacts = published_pmt_impacts(session, stores=changed, period=(start, end))
        visits = Counter(row["store_id"] for row in impacts)
        choices = modules.read(session.connection())
        if choices["equipment"] and choices["Employees"]:
            options = [option for option in repair_options(session, assignments["changes"], choices, visits=impacts)
                       if option["employee"] is not None]
    team = team_lookup(session)
    result = []
    for title,side,proposal in (("Before","source",other),("Proposed","target",plan)):
        proposal = proposal or {"people":{}}
        roster = people(session,"pmt",proposal)
        limits, calendar = capacity_limits(session,"pmt",proposal,roster,start,end)
        totals = {}
        def row(kind,name):
            return totals.setdefault((kind,name),dict(scope=title,kind=kind,name=name,stores=0,known=0,
                orders=0 if source else None,affected=0 if published else None,capacity=0,shortfall=0,
                miles=0,located=0,gained=0 if side=="target" else None,lost=0 if side=="source" else None))
        def groups(person):
            name = label(roster,person)
            if type(person) is int:
                name += f" · #{person}"
            return row("Technician",name),row("Team",team(person, proposal))
        for item in assignments["stores"]:
            number = store_number(item["store"])
            weight = orders.get(number) if numbers[number]==1 else None
            distance = base_distance(roster.get(item[side], {}), stores[str(item["id"])])
            changed_owner = item["source"] != item["target"]
            changed_team = team(item["source"], other) != team(item["target"], plan)
            for entry in groups(item[side]):
                entry["stores"] += 1
                if distance is not None:
                    entry["miles"] += distance
                    entry["located"] += 1
                if (changed_owner if entry["kind"] == "Technician" else changed_team):
                    entry["gained" if side == "target" else "lost"] += 1
                if weight is not None:
                    entry["orders"] += weight
                    entry["known"] += 1
                if visits is not None and changed_owner:
                    entry["affected"] += visits[item["id"]]
        for person in set(limits) | {r[side] for r in assignments["stores"]}:
            person_row,team_row = groups(person)
            limit = limits.get(person)
            person_row["capacity"] = limit
            person_row.update(calendar.get(person, {}))
            if limit is None:
                person_row["shortfall"] = None
                team_row.update(capacity=None,shortfall=None)
            else:
                person_row["shortfall"] = max(0,person_row["stores"]-limit)
                if team_row["capacity"] is not None:
                    team_row["capacity"] += limit
                    team_row["shortfall"] += person_row["shortfall"]
        for entry in totals.values():
            entry["miles"] = round(entry["miles"], 1) if entry["located"] else None
            result.append(entry)
    report = dict(start=start,end=end,source=source,repair_options=options,
                  rows=sorted(result,key=lambda r:(r["kind"],r["name"],r["scope"])))
    report["signature"] = digest(report)
    if "signature" in data and data["signature"] != report["signature"]:
        raise Conflict("Workload changed. Compare again before downloading.")
    return report


def balance(session, stores, layer, plan, roster, data, equipment, published):
    from src.equipment_reporting import store_number

    objective = data.get("objective")
    if objective not in ("coverage","capacity","distance","orders"):
        raise ValueError("Choose a balancing objective.")
    config = settings(plan)
    start = date.fromisoformat(optional_date(data) or config["date"] or date.today().isoformat())
    end = date(start.year,6,30) if start.month <= 6 else date(start.year,12,31)
    orders, source = workload(session, start) if layer == "pmt" and equipment else ({},None)
    if objective == "orders" and not orders:
        raise ValueError("Balancing by orders requires one reliable equipment series for the planning cycle.")
    locked = data.get("people",[])
    fixed = data.get("stores",[])
    regions = data.get("regions",[])
    if (not isinstance(locked,list) or any(type(p) not in (int,str) or p not in roster for p in locked)
            or not isinstance(fixed,list) or any(type(i) is not int or str(i) not in stores for i in fixed)
            or not isinstance(regions,list) or any(not isinstance(s,str) for s in regions)):
        raise ValueError("Review locked recipients, stores and states.")
    blocked = set(locked) | set(config["removed"])
    limits, calendar = capacity_limits(session,layer,plan,roster,start,end)
    owners = {k:proposed_owner(plan, k, state(s, layer)[0]) for k,s in stores.items()}
    numbers = Counter(store_number(s.store_number) for s in stores.values())
    weights = {k:orders.get(store_number(s.store_number)) if numbers[store_number(s.store_number)] == 1 else None
               for k,s in stores.items()}
    loads = Counter(owners.values())
    initial = loads.copy()
    totals = Counter()
    for key, person in owners.items():
        totals[person] += weights[key] or 0
    prior_totals = totals.copy()
    scheduled = future_visits(session,layer,published,start,end)
    remaining = {p:(limit or 0)-loads[p] for p,limit in limits.items() if p not in blocked}
    suggestions, exceptions = [], []
    capacity_candidates = defaultdict(list)
    for key in sorted(stores,key=lambda k:(owners[k] is not None,-(weights[k] or 0),int(k))):
        store = stores[key]
        old = owners[key]
        excess = old not in roster or (limits.get(old) is not None and loads[old] > limits[old])
        reason = None
        if old in blocked or store.id in fixed or store.state in regions:
            reason = "Locked assignment"
        elif objective == "orders" and weights[key] is None:
            reason = "Missing order coverage"
        elif not excess and objective == "coverage":
            continue
        elif old is not None and old in roster and limits.get(old) is None:
            reason = "Capacity unavailable"
        if reason:
            if reason != "Locked assignment":
                exceptions.append(dict(store=store.store_number,reason=reason))
            elif excess:
                capacity_candidates[old].append((store.store_number,reason))
            continue
        prior = base_distance(roster.get(old,{}),store)
        candidates = []
        for person, room in remaining.items():
            if room <= 0 or person == old:
                continue
            miles = base_distance(roster[person],store)
            ratio = (loads[person]+1)/limits[person]
            if objective == "distance":
                if miles is None or (not excess and (prior is None or miles >= prior)):
                    continue
                score = miles
            elif objective == "orders":
                score = totals[person] + weights[key]
                if not excess and score >= totals[old]:
                    continue
            else:
                score = ratio
                if not excess and ratio >= loads[old]/limits[old]:
                    continue
            candidates.append((score,miles if miles is not None else float("inf"),str(person),person))
        if not candidates:
            if excess:
                capacity_candidates[old].append((store.store_number,"No eligible capacity or location"))
            continue
        target = min(candidates)[-1]
        miles = base_distance(roster[target],store)
        suggestions.append(dict(id=store.id,store=store.store_number,source=old,target=target,
            before=label(roster,old),after=label(roster,target),orders=weights[key],
            visits=scheduled[store.id] if scheduled is not None else None,
            prior=round(prior,1) if prior is not None else None, miles=round(miles,1) if miles is not None else None,
            reason="Uncovered store" if old is None else "Capacity shortfall" if excess else
                {"distance":"Closer base","orders":"Spread open orders","capacity":"Balance available capacity"}[objective]))
        remaining[target] -= 1
        loads[old] -= 1
        loads[target] += 1
        totals[old] -= weights[key] or 0
        totals[target] += weights[key] or 0
    # A different move may have covered an earlier locked store's shortfall.
    # Count only the slots still missing after all proposed moves.
    for person, candidates in capacity_candidates.items():
        shortage = max(0, loads[person] - (limits.get(person) or 0))
        if 0 < shortage < len(candidates):
            reasons = ", ".join(dict.fromkeys(reason for _, reason in candidates))
            exceptions.append(dict(store=", ".join(str(number) for number, _ in candidates),
                needed=shortage, reason=f"{label(roster,person)} needs {shortage} moved from this group · {reasons}"))
        else:
            for number, reason in candidates[:shortage]:
                exceptions.append(dict(store=number,reason=reason))
    distribution = [dict(id=p,name=label(roster,p),before=initial[p],after=loads[p],capacity=limit, **calendar.get(p, {}),
                         prior_orders=prior_totals[p] if source else None, orders=totals[p] if source else None,
                         shortfall=max(0,loads[p]-limit) if limit is not None else None)
                    for p,limit in limits.items()]
    preview = dict(start=start.isoformat(),end=end.isoformat(),moves=suggestions,unresolved=exceptions,
                   distribution=distribution,unassigned=initial[None],source=source,missing=sum(w is None for w in weights.values()))
    preview["signature"] = digest([preview,owners,{k:state(s,layer) for k,s in stores.items()},data["version"]])
    if data["action"] == "balance":
        return preview
    selected = data.get("selected")
    if preview["signature"] != data.get("signature"):
        raise Conflict("Assignments or inputs changed. Recalculate suggestions.")
    eligible = {r["id"]:r for r in suggestions}
    if (not isinstance(selected,list) or not selected or any(type(i) is not int or i not in eligible for i in selected)
            or len(selected) != len(set(selected))):
        raise ValueError("Select only reviewed suggestions.")
    remember(plan)
    plan["staffing"] = {**config, "date":start.isoformat()}
    for identifier in selected:
        key = str(identifier)
        plan["base"].setdefault(key,state(stores[key],layer))
        plan["owners"][key] = eligible[identifier]["target"]
