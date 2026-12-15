"""Month-end equipment observations. Do not interpolate missing dates or reconstruct assignments."""
from calendar import monthrange
from datetime import date
import pandas as pd

from src import react_workflows as workflows
from src import equipment_reporting as metrics
from src import react_equipment_roster as roster
from src.pmt_evidence import release_evidence, summarize


def month_index(day):
    return day.year * 12 + day.month - 1


def month_label(index):
    year, month = divmod(index,12)
    return f"{year:04d}-{month+1:02d}"


def observation(session, snapshots, source, filters, population, name):
    """Keep the order population separate from whole-store completion."""
    cycle = source["cycle"].replace("-H", " H")
    frame, _ = workflows.equipment_reporting_data(session, source)
    for key, value in filters.items():
        frame = frame[frame[key].eq(value)]
    ranked = roster.ranking(frame, population)
    individual = ranked[ranked.technician.eq(name)]
    if individual.empty:
        return None
    series = [dict(s, count=s["work_orders"], cycle=cycle) for s in snapshots
              if s["cycle"].replace("-H", " H") == cycle and s["scope"] == source["scope"]
              and s["label"] == source["label"] and s["date"] <= source["date"] and s["id"] <= source["id"]]
    series.sort(key=lambda s: (s["date"], s["id"]), reverse=True)
    evidence, incomplete = release_evidence(session, series)
    states, identities, records = {}, {}, []
    fields = ["wo", "store", "reported_technician", "equipment", "status", "eligible"]
    for wo, raw, reported, equipment, status, eligible in individual[fields].itertuples(index=False, name=None):
        number = metrics.store_number(raw)
        orders = evidence.get(number, {})
        item = orders.get(wo, {})
        if number not in states:
            reason = "Incomplete evidence" if incomplete or not number else None
            states[number] = summarize(list(orders.values()), reason)["progress"]
        release = item.get("release")
        if eligible:
            identities[wo] = (number, release, metrics.person_key(reported), equipment)
        records.append(dict(wo=wo, store=raw, release=release, equipment=equipment, status=status,
                            reported_technician=reported, store_progress=states[number]))
    records.sort(key=lambda row: row["wo"])
    return individual, states, identities, records, incomplete


def history(session, snapshots, selected, params):
    name = params.get("technician","").strip()
    if not name:
        raise ValueError("Choose a technician.")
    filters = {k:params[k] for k in (*workflows.ORG_FILTERS,"status") if params.get(k)}
    population = params.get("population") or roster.POPULATIONS[0]
    end = selected["date"]
    length = params.get("months","6")
    if length == "custom":
        start = month_index(date.fromisoformat(params.get("from","")+"-01"))
        finish = month_index(date.fromisoformat(params.get("to","")+"-01"))
        if finish < start or finish > month_index(end):
            raise ValueError("Choose an ordered period through the selected report.")
    elif length in ("3","6","12"):
        finish = month_index(end)
        start = finish - int(length) + 1
    else:
        raise ValueError("Choose 3, 6 or 12 months or a custom range.")
    targets = {}
    for key, value in params.items():
        if key.startswith("goal_"):
            period = key[5:]
            if not value.isascii() or not value.isdecimal() or len(value) > 6:
                raise ValueError("Use a whole store target from 0 to 999999.")
            first = date.fromisoformat(period + "-01")
            if first.strftime("%Y-%m") != period:
                raise ValueError("Choose a valid target month.")
            if start <= month_index(first) <= finish:
                targets[period] = int(value)
    monthly = {}
    for source in snapshots:
        day = source["date"]
        if (source["id"] > selected["id"] or day > end or source["scope"] != selected["scope"]
                or source["label"] != selected["label"]):
            continue
        if source["cycle"].replace("-H"," H") != f"{day.year} H{1 if day.month<=6 else 2}":
            continue
        index = month_index(day)
        if index not in monthly or (day,source["id"]) > (monthly[index]["date"],monthly[index]["id"]):
            monthly[index] = source
    context = " · ".join([name, population, selected["scope"], selected["label"],
                          f"{month_label(start)} to {month_label(finish)}",
                          *(f"{k} {v}" for k,v in filters.items())])
    detail = params.get("detail_month")
    if detail is not None and not any(month_label(i) == detail for i in monthly if start <= i <= finish):
        raise ValueError("Select a month with a report in the trend period.")
    rows = []
    employees = set()
    previous = None
    for index in range(start,finish+1):
        if detail is not None and month_label(index) != detail:
            continue
        source = monthly.get(index)
        row = dict(month=month_label(index),coverage="Gap",snapshot=None,file=None,as_of=None,orders=None,
                   eligible=None,closed=None,open=None,unknown=None,stores=None,complete_stores=None,check_stores=None,
                   completion=None,change_pp=None,added=None,removed=None,note="No matching report")
        if targets:
            row.update(entered_store_target=targets.get(row["month"]), stores_vs_target=None)
        rows.append(row)
        if not source:
            previous = None
            continue
        day = source["date"]
        row.update(snapshot=source["id"],file=source["file"],as_of=day.isoformat(),note="No matching technician records")
        if detail and params.get("detail_snapshot") != str(source["id"]):
            raise ValueError("Refresh the trend and choose the month again.")
        observed = observation(session, snapshots, source, filters, population, name)
        if observed is None:
            if detail is not None:
                raise ValueError("No matching technician records for this month.")
            previous = None
            continue
        individual, states, identities, records, incomplete = observed
        if detail is not None:
            context += f" · {detail} · {source['file']} #{source['id']} · As of {day.isoformat()}"
            return context, records, {"Monthly orders":pd.DataFrame(records)}, None
        employees.update(int(v) if pd.notna(v) else None for v in individual.directory_id.unique())
        total = metrics.totals(individual)
        eligible = set(identities)
        uncertain = "Check evidence" in states.values() or any(not all(value) for value in identities.values())
        coverage = ("Partial evidence" if incomplete or total.unknown or individual.technician_key.nunique()!=1 else
                    "Partial month" if day.day != monthrange(day.year,day.month)[1] else "Month end")
        rate = float(total.completion)*100 if total.eligible and coverage != "Partial evidence" else None
        row.update(coverage=coverage,orders=int(total.total),eligible=int(total.eligible),closed=int(total.closed),
                   open=int(total.open),unknown=int(total.unknown),stores=len(states),complete_stores=sum(state=="Complete" for state in states.values()),
                   check_stores=sum(state=="Check evidence" for state in states.values()),
                   completion=round(rate,2) if rate is not None else None,note="No comparable prior month")
        cycle = source["cycle"].replace("-H"," H")
        if row.get("entered_store_target") is not None and coverage == "Month end" and not uncertain:
            row["stores_vs_target"] = row["complete_stores"] - row["entered_store_target"]
        if previous and cycle == previous[0]:
            prior = previous[1]
            row.update(added=len(eligible-prior.keys()),removed=len(prior.keys()-eligible))
            if eligible != prior.keys():
                row["note"] = "Order population changed"
            elif identities != prior:
                row["note"] = "Store, release, equipment or reported assignment changed"
            elif uncertain or previous[3]:
                row["note"] = "Check store and release evidence"
            elif coverage == "Month end" and previous[2] is not None and rate is not None:
                row.update(change_pp=round(rate-previous[2],2),note="Same eligible orders")
        previous = cycle, identities, rate if coverage == "Month end" else None, uncertain
    context += " · Order % = closed / eligible. Complete stores require all eligible orders across assignees."
    if targets:
        context += " · Stores vs target = confirmed complete at month end minus user-entered target. Gaps and partial evidence excluded."
    employee = next(iter(employees)) if len(employees) == 1 else None
    observations = pd.DataFrame(rows)
    # The equipment Excel and PDF renderers format completion as a fraction.
    observations["completion"] = pd.to_numeric(observations["completion"]) / 100
    return context, rows, {"Monthly observations":observations}, employee
