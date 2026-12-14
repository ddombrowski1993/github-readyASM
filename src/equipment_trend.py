"""Month-end equipment observations. Do not interpolate missing dates or reconstruct assignments."""
from calendar import monthrange
from datetime import date
import pandas as pd

from src import react_workflows as workflows
from src import equipment_reporting as metrics
from src import react_equipment_roster as roster


def month_index(day):
    return day.year * 12 + day.month - 1


def month_label(index):
    year, month = divmod(index,12)
    return f"{year:04d}-{month+1:02d}"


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
    rows = []
    previous = None
    for index in range(start,finish+1):
        source = monthly.get(index)
        row = dict(month=month_label(index),coverage="Gap",snapshot=None,file=None,as_of=None,orders=None,
                   eligible=None,closed=None,open=None,unknown=None,stores=None,complete_stores=None,
                   completion=None,change_pp=None,added=None,removed=None,note="No matching report")
        rows.append(row)
        if not source:
            previous = None
            continue
        day = source["date"]
        row.update(snapshot=source["id"],file=source["file"],as_of=day.isoformat(),note="No matching technician records")
        frame, _ = workflows.equipment_reporting_data(session, source)
        incomplete = len(frame) != source["work_orders"]
        for key,value in filters.items():
            frame = frame[frame[key].eq(value)]
        frame = roster.ranking(frame,population)
        individual = frame[frame.technician.eq(name)]
        if individual.empty:
            previous = None
            continue
        total = metrics.totals(individual)
        stores = metrics.aggregate(individual,["store"])
        done = stores.eligible.gt(0) & stores.closed.eq(stores.eligible) & stores.unknown.eq(0)
        eligible = set(individual.loc[individual.eligible,"wo"])
        coverage = ("Partial evidence" if incomplete or total.unknown or individual.technician_key.nunique()!=1 else
                    "Partial month" if day.day != monthrange(day.year,day.month)[1] else "Month end")
        rate = float(total.completion)*100 if total.eligible and coverage != "Partial evidence" else None
        row.update(coverage=coverage,orders=int(total.total),eligible=int(total.eligible),closed=int(total.closed),
                   open=int(total.open),unknown=int(total.unknown),stores=len(stores),complete_stores=int(done.sum()),
                   completion=round(rate,2) if rate is not None else None,note="No comparable prior month")
        cycle = source["cycle"].replace("-H"," H")
        if previous and cycle == previous[0]:
            row.update(added=len(eligible-previous[1]),removed=len(previous[1]-eligible))
            if eligible != previous[1]:
                row["note"] = "Order population changed"
            elif coverage == "Month end" and previous[2] is not None and rate is not None:
                row.update(change_pp=round(rate-previous[2],2),note="Same eligible orders")
        previous = cycle, eligible, rate if coverage == "Month end" else None
    context = (f"{name} · {population} · {selected['scope']} · {selected['label']} · "
               f"{month_label(start)} to {month_label(finish)} · "
               + " · ".join(f"{k} {v}" for k,v in filters.items()))
    return context, rows, {"Monthly observations":pd.DataFrame(rows)}
