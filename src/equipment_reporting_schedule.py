"""Read-only schedule reconciliation shared by views and exports."""
from io import BytesIO, TextIOWrapper
import calendar
import csv
import re
from pathlib import Path

import pandas as pd
from sqlalchemy import Integer, String, any_, bindparam, case, func, select
from sqlalchemy.dialects.postgresql import ARRAY

from src.equipment_reporting import aggregate, clean, cycle_months, find_header, person_key, store_number, workbook
from src.models import Employee, PMTScheduleRun, ScheduleItem, Store
from src.pmt_schedule_reader import canonicalize_current_pmt_rows, get_current_active_pmt_schedule_rows

ORG_FIELDS = {"store": "store", "store number": "store", "area": "area", "pmt": "technician", "asm": "asm", "rsm": "rsm"}
SCHEDULE_FIELDS = {"store": "store", "store number": "store", "technician": "technician", "assigned month": "month", "scheduled month": "month"}
REFERENCE_FIELDS = {
    "organization": (ORG_FIELDS, {"store", "technician", "asm", "rsm"}),
    "schedule": (SCHEDULE_FIELDS, {"store", "technician", "month"}),
}
SCHEDULE_COLUMNS = ["store", "scheduled_technician", "scheduled_month", "address", "current_pmt", "ambiguous_schedule"]
STORE_METRICS = ["total", "eligible", "closed", "open", "wip", "cancelled", "unknown", "other"]
HISTORICAL = ("snapshot", "historical", "archived")
CURRENT_SCHEDULES = ("published", "active", "current", "imported")
SCHEDULE_STATUSES = (*CURRENT_SCHEDULES, *HISTORICAL)
MISSING = "No Matching Data"
COMPLETE = "Fully Complete"
PARTIAL = "Partially Complete"
STARTED = "In Progress — No Closed WOs"
NOT_STARTED = "Not Started"


def read_reference(contents, filename, sheet, kind, cycle):
    aliases, required = REFERENCE_FIELDS[kind]
    source = (TextIOWrapper(BytesIO(contents), encoding="utf-8-sig", newline="") if Path(filename).suffix.lower() == ".csv"
              else workbook(contents))
    try:
        rows = iter(source[sheet].values) if sheet != "CSV" else csv.reader(source)
        header = find_header(rows, aliases, required)
        if header is None:
            raise ValueError("This worksheet is missing the reference headers.")
        months = cycle_months(cycle)
        result = []
        for line, row in enumerate(rows, header[0] + 1):
            record = {key: clean(row[index]) for index, key in header[1].items() if index < len(row)}
            if not any(record.values()):
                continue
            record["store"] = store_number(record.get("store"))
            if not all(record.get(key) for key in required):
                raise ValueError(f"Reference row {line} is missing a required value.")
            if kind == "schedule":
                month_text = record["month"]
                try:
                    month = pd.to_datetime(month_text).date().replace(day=1)
                except ValueError as exc:
                    raise ValueError(f"Reference row {line} uses an invalid month.") from exc
                if month not in months:
                    raise ValueError(f"Reference row {line} is outside {cycle}.")
                record["month"] = month.isoformat()
            result.append(record)
        return result
    finally:
        source.close()


def schedule_runs(session, cycle, store_ids=None):
    months = cycle_months(cycle)
    last = months[-1]
    end = last.replace(day=calendar.monthrange(last.year, last.month)[1])
    query = select(PMTScheduleRun).where(
        func.lower(func.trim(PMTScheduleRun.status)).in_(SCHEDULE_STATUSES),
        PMTScheduleRun.cycle_start <= end, PMTScheduleRun.cycle_end >= months[0],
    )
    if store_ids is not None:
        allowed = any_(bindparam("permitted_store_ids", list(store_ids), type_=ARRAY(Integer)))
        has_store = select(ScheduleItem.id).where(
            ScheduleItem.pmt_schedule_run_id == PMTScheduleRun.id,
            ScheduleItem.work_type == "PMT", ScheduleItem.store_id == allowed,
        )
        query = query.where(has_store.exists())
    status_rank = case(
        (func.lower(func.trim(PMTScheduleRun.status)) == "published", 0),
        (func.lower(func.trim(PMTScheduleRun.status)).in_(("active", "current", "imported")), 1),
        (func.lower(func.trim(PMTScheduleRun.status)).in_(HISTORICAL), 2),
        else_=3,
    )
    return session.scalars(query.order_by(status_rank, PMTScheduleRun.created_at.desc(), PMTScheduleRun.id.desc())).all()


def read_schedule(session, run, cycle, store_ids=None):
    return read_schedules(session, [run] if run is not None else [], cycle, store_ids)


def read_schedules(session, runs, cycle, store_ids=None, *, labels=None, employee_ids=None):
    """Filter each run to the reporting cycle before breaking ties across stores."""
    if not runs:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    historical = runs[0].status.strip().casefold() in HISTORICAL
    if len(runs) > 1 and any(run.status.strip().casefold() not in CURRENT_SCHEDULES for run in runs):
        raise ValueError("Compare historical versions separately from current schedules.")
    months = cycle_months(cycle)
    last = months[-1]
    end = last.replace(day=calendar.monthrange(last.year, last.month)[1])
    parts = []
    for run in runs:
        rows = get_current_active_pmt_schedule_rows(
            run.id, start_date=months[0], end_date=end, include_completed=True, session=session,
            deduplicate=False, include_snapshot=historical, allowed_store_ids=store_ids,
        )
        if not rows.empty:
            parts.append(rows)
    if not parts:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    all_rows = pd.concat(parts, ignore_index=True)
    selected = canonicalize_current_pmt_rows(
        all_rows, include_completed=True, include_snapshot=historical,
    )
    if selected.empty:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    selected = selected[selected["month_start"].isin(cycle_months(cycle))].copy()
    duplicate_numbers = all_rows["store_number"].map(store_number).value_counts()
    output = selected.rename(columns={"technician": "scheduled_technician", "month_start": "scheduled_month",
                                       "assigned_technician": "current_pmt"})
    if labels:
        for column, source in (("scheduled_technician", "employee_id"), ("current_pmt", "assigned_pmt_employee_id")):
            output[column] = output[source].map(labels).fillna(output[column])
    output["store"] = output["store_number"].map(store_number)
    output["ambiguous_schedule"] = output["store"].map(duplicate_numbers).gt(1)
    output = output[output["store"].ne("")].drop_duplicates("store")
    # Keep the canonical stop, then apply the package's authorized subjects by ID.
    if employee_ids is not None:
        output = output[output.employee_id.isin(employee_ids)]
    return output[SCHEDULE_COLUMNS]


def reference_schedule(rows):
    if not rows:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    result = pd.DataFrame(rows).rename(columns={"technician": "scheduled_technician", "month": "scheduled_month"})
    result["scheduled_month"] = pd.to_datetime(result["scheduled_month"]).dt.date
    result = result.drop_duplicates()
    result["ambiguous_schedule"] = result.duplicated("store", keep=False)
    result["address"], result["current_pmt"] = "", ""
    return result.sort_values(["scheduled_month", "scheduled_technician"]).drop_duplicates("store")[SCHEDULE_COLUMNS]


def operational_stores(session, permitted_numbers, *, labels=None):
    columns = ["store_id", "store", "address", "current_pmt"]
    if not permitted_numbers:
        return pd.DataFrame(columns=columns)
    normalized = func.regexp_replace(func.btrim(Store.store_number), r"^0+(?=[0-9])", "")
    normalized = func.regexp_replace(normalized, r"[.]0+$", "")
    permitted = any_(bindparam("permitted_numbers", list(permitted_numbers), type_=ARRAY(String)))
    query = select(Store.id, Store.store_number, Store.address, Store.city, Store.state, Employee.full_name, Employee.id).outerjoin(
        Employee, Employee.id == Store.assigned_pmt_employee_id,
    ).where(Store.active.is_(True), normalized == permitted)
    records = []
    for store_id, number, address, city, state, owner, owner_id in session.execute(query):
        key = store_number(number)
        if key in permitted_numbers:
            records.append({"store_id": store_id, "store": key, "address": ", ".join(part for part in (address, city, state) if part),
                            "current_pmt": (labels or {}).get(owner_id, owner or "")})
    return pd.DataFrame(records, columns=columns).drop_duplicates("store", keep=False)


def employee_roles(session):
    """Return workspace-local employee roles for matching reported assignee names."""
    candidates = {}
    for name, role in session.execute(select(Employee.full_name, Employee.role)):
        if name and role:
            candidates.setdefault(person_key(name), set()).add(clean(role))
    return {name: next(iter(roles)) for name, roles in candidates.items() if len(roles) == 1}


def scheduled_progress(schedule, frame, aliases=None):
    aliases = aliases or {}
    output = schedule.copy()
    output["scheduled_key"] = output["scheduled_technician"].map(person_key).map(lambda value: aliases.get(value, value))
    overall = aggregate(frame, ["store"])[["store", *STORE_METRICS]]
    person = aggregate(frame, ["store", "technician_key"])[["store", "technician_key", *STORE_METRICS]]
    output = output.merge(overall, on="store", how="left")
    output = output.merge(person, left_on=["store", "scheduled_key"], right_on=["store", "technician_key"],
                          how="left", suffixes=("", "_assigned")).drop(columns="technician_key")
    count_fields = [column for field in STORE_METRICS for column in (field, f"{field}_assigned")]
    output[count_fields] = output[count_fields].fillna(0).astype(int)
    output["completion"] = output["closed"] / output["eligible"].where(output["eligible"].ne(0))
    output["assigned_completion"] = output["closed_assigned"] / output["eligible_assigned"].where(output["eligible_assigned"].ne(0))
    output["other_assignee_wos"] = output["total"] - output["total_assigned"]
    output["assignment_mismatch"] = output["other_assignee_wos"].gt(0)
    output["completion_status"] = NOT_STARTED
    output.loc[output["wip"].gt(0), "completion_status"] = STARTED
    output.loc[output["closed"].gt(0), "completion_status"] = PARTIAL
    output.loc[output["eligible"].gt(0) & output["closed"].eq(output["eligible"]), "completion_status"] = COMPLETE
    output.loc[output["eligible"].eq(0), "completion_status"] = MISSING
    return output.sort_values(["scheduled_month", "scheduled_technician", "store"], ignore_index=True)


def monthly_progress(progress):
    values = progress.assign(
        fully_complete=progress["completion_status"].eq(COMPLETE),
        partial=progress["completion_status"].eq(PARTIAL), not_started=progress["completion_status"].eq(NOT_STARTED),
        no_data=progress["completion_status"].eq(MISSING),
        # Store states in a stacked chart must be mutually exclusive. WIP at a
        # store with closed WOs is already represented by the Partial category.
        in_progress=progress["completion_status"].eq(STARTED),
    )
    result = values.groupby(["scheduled_technician", "scheduled_month"], as_index=False).agg(
        scheduled_stores=("store", "nunique"), total=("total", "sum"), eligible=("eligible", "sum"),
        closed=("closed", "sum"), open=("open", "sum"), assigned_wos=("total_assigned", "sum"),
        completed_assigned=("closed_assigned", "sum"), eligible_assigned=("eligible_assigned", "sum"),
        open_assigned=("open_assigned", "sum"), cancelled=("cancelled", "sum"), unknown=("unknown", "sum"),
        cancelled_assigned=("cancelled_assigned", "sum"), unknown_assigned=("unknown_assigned", "sum"),
        fully_complete=("fully_complete", "sum"), partial=("partial", "sum"), not_started=("not_started", "sum"),
        in_progress=("in_progress", "sum"), no_data=("no_data", "sum"), mismatches=("assignment_mismatch", "sum"),
    )
    result["completion"] = result["closed"] / result["eligible"].where(result["eligible"].ne(0))
    matching = result["scheduled_stores"] - result["no_data"]
    result["store_completion"] = result["fully_complete"] / matching.where(matching.ne(0))
    return result


def release_month(value, cycle):
    """Normalize Month Dispatched to a cycle month without treating it as schedule month."""
    text = clean(value)
    if not text:
        return None
    months = cycle_months(cycle)
    names = {}
    for month in months:
        names[month.strftime("%B").casefold()] = month
        names[month.strftime("%b").casefold()] = month
    normalized = re.sub(r"^sept\b", "sep", text.casefold()).rstrip(".")
    if normalized in names:
        return names[normalized]
    numeric = re.fullmatch(r"(0?[1-9]|1[0-2])(?:\.0+)?", normalized)
    if numeric:
        return next((month for month in months if month.month == int(numeric.group(1))), None)
    match = re.fullmatch(r"(20\d{2})[-/](\d{1,2})", text)
    if match:
        candidate = pd.to_datetime(f"{match.group(1)}-{int(match.group(2)):02d}-01", errors="coerce")
    else:
        candidate = pd.to_datetime(text, errors="coerce")
    if pd.isna(candidate):
        return None
    candidate = candidate.date().replace(day=1)
    return candidate if candidate in months else None


def released_monthly_progress(frame, cycle):
    """Reported work-order progress grouped by assignee and Month Dispatched."""
    columns = ["technician", "technician_key", "release_month", "total", "eligible", "closed", "open", "stores", "completion"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    rows = frame.copy()
    labels = {value: release_month(value, cycle) for value in rows["dispatched"].unique()}
    rows["release_month"] = rows["dispatched"].map(labels)
    rows = rows[rows["release_month"].notna()]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    result = rows.groupby(["technician", "technician_key", "release_month"], as_index=False).agg(
        total=("wo", "nunique"), eligible=("eligible", "sum"), closed=("completed", "sum"),
        open=("open", "sum"), stores=("store", "nunique"),
    )
    result["completion"] = result["closed"] / result["eligible"].where(result["eligible"].ne(0))
    return result[columns].sort_values(["release_month", "technician"], ignore_index=True)


def reported_store_progress(frame, operational=None, plan=None, aliases=None):
    """One reconciled row per reported store, independent of schedule coverage."""
    columns = ["store", "reported_technician", "current_pmt", "scheduled_technician", "scheduled_month",
               "total", "eligible", "closed", "open", "wip", "cancelled", "unknown", "completion",
               "completion_status", "assignment_mismatch"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    whole_store = aggregate(frame, ["store"])[["store", *STORE_METRICS]]
    reported = (frame.groupby("store", as_index=False)["technician"]
                .agg(lambda names: ", ".join(sorted({clean(name) for name in names if clean(name)}, key=str.casefold))))
    result = whole_store.merge(reported, on="store", how="left").rename(columns={"technician": "reported_technician"})
    result["completion"] = result["closed"] / result["eligible"].where(result["eligible"].ne(0))
    result["completion_status"] = NOT_STARTED
    result.loc[result["wip"].gt(0), "completion_status"] = STARTED
    result.loc[result["closed"].gt(0), "completion_status"] = PARTIAL
    result.loc[result["eligible"].gt(0) & result["closed"].eq(result["eligible"]), "completion_status"] = COMPLETE
    result.loc[result["eligible"].eq(0), "completion_status"] = MISSING
    result["current_pmt"] = ""
    if operational is not None and not operational.empty:
        result = result.merge(operational[["store", "current_pmt"]].drop_duplicates("store"),
                              on="store", how="left", suffixes=("", "_current"))
        result["current_pmt"] = result["current_pmt_current"].fillna(result["current_pmt"])
        result = result.drop(columns="current_pmt_current")
    result["scheduled_technician"], result["scheduled_month"] = "", pd.NaT
    if plan is not None and not plan.empty:
        scheduled = plan[["store", "scheduled_technician", "scheduled_month"]].drop_duplicates("store")
        result = result.drop(columns=["scheduled_technician", "scheduled_month"]).merge(
            scheduled, on="store", how="left")
        result["scheduled_technician"] = result["scheduled_technician"].fillna("")
    aliases = aliases or {}
    scheduled_key = result["scheduled_technician"].map(person_key).map(lambda key: aliases.get(key, key))
    reported_keys = frame.groupby("store")["technician"].agg(
        lambda names: {aliases.get(person_key(name), person_key(name)) for name in names if clean(name)}
    )
    result["assignment_mismatch"] = [
        bool(scheduled and any(key != scheduled for key in reported_keys.get(store, set())))
        for store, scheduled in zip(result["store"], scheduled_key)
    ]
    return result.sort_values(["store", "reported_technician"], ignore_index=True)[columns]


def technician_reconciliation(plan, reporting, operational=None, team_stores=(), aliases=None):
    """Compare the selected schedule population with reporting and current PMT ownership."""
    aliases = aliases or {}
    plan_rows = plan.copy()
    report_rows = reporting[reporting["is_person"]].copy()
    report_rows["person_key"] = report_rows["technician_key"].map(lambda key: aliases.get(key, key))
    schedule_rows = plan_rows.copy()
    schedule_rows["person_key"] = schedule_rows["scheduled_technician"].map(person_key).map(
        lambda key: aliases.get(key, key)
    )
    schedule_counts = schedule_rows.groupby("person_key", dropna=False).agg(
        scheduled_technician=("scheduled_technician", "first"), scheduled_stores=("store", "nunique"),
    ) if not schedule_rows.empty else pd.DataFrame(columns=["scheduled_technician", "scheduled_stores"])
    report_counts = report_rows.groupby("person_key", dropna=False).agg(
        reporting_technician=("technician", "first"), reporting_wos=("wo", "nunique"),
        reporting_stores=("store", "nunique"),
    ) if not report_rows.empty else pd.DataFrame(columns=["reporting_technician", "reporting_wos", "reporting_stores"])
    roster_counts = pd.DataFrame(columns=["current_pmt", "current_roster_stores"])
    if operational is not None and not operational.empty:
        roster = operational[operational["store"].isin(set(team_stores)) & operational["current_pmt"].ne("")].copy()
        roster["person_key"] = roster["current_pmt"].map(person_key).map(lambda key: aliases.get(key, key))
        if not roster.empty:
            roster_counts = roster.groupby("person_key", dropna=False).agg(
                current_pmt=("current_pmt", "first"), current_roster_stores=("store", "nunique"),
            )
    keys = schedule_counts.index.union(report_counts.index).union(roster_counts.index)
    output = pd.DataFrame(index=keys)
    for source in (schedule_counts, report_counts, roster_counts):
        output = output.join(source, how="left")
    output["technician"] = output["scheduled_technician"].fillna(output["reporting_technician"])
    output["technician"] = output["technician"].fillna(output["current_pmt"])
    for field in ("scheduled_stores", "reporting_wos", "reporting_stores", "current_roster_stores"):
        output[field] = pd.to_numeric(output[field], errors="coerce").fillna(0).astype(int)
    output["reconciliation"] = "Matched"
    output.loc[output["scheduled_stores"].eq(0), "reconciliation"] = "No schedule found for selected period"
    output.loc[output["scheduled_stores"].gt(0) & output["reporting_wos"].eq(0), "reconciliation"] = "No matching reporting data"
    output = output.reset_index(names="technician_key")
    return output.sort_values(["reconciliation", "technician"], ignore_index=True)


def equipment_population(frame, progress, mode):
    """Return one explained equipment analysis population for every related view/export."""
    if mode == "Partially completed stores only":
        stores = set(progress.loc[progress["completion_status"].eq(PARTIAL), "store"])
        selected = frame[frame["store"].isin(stores)].copy()
    elif mode == "All incomplete scheduled stores":
        stores = set(progress.loc[~progress["completion_status"].eq(COMPLETE), "store"])
        selected = frame[frame["store"].isin(stores)].copy()
    elif mode == "All outstanding work orders in reporting scope":
        selected = frame.copy()
    else:
        raise ValueError("Select a supported equipment backlog population.")
    schedule_month = progress.drop_duplicates("store").set_index("store")["scheduled_month"] if not progress.empty else pd.Series(dtype=object)
    selected["scheduled_month"] = selected["store"].map(schedule_month)
    return selected.sort_values(["technician", "store", "wo"], ignore_index=True)


def equipment_breakdown(population):
    if population.empty:
        return pd.DataFrame(columns=["technician", "technician_key", "equipment", "assigned", "completed", "open", "eligible", "completion", "open_pct", "stores"])
    result = population.groupby(["technician", "technician_key", "equipment"], as_index=False).agg(
        assigned=("wo", "nunique"), completed=("completed", "sum"), open=("open", "sum"),
        eligible=("eligible", "sum"), stores=("store", "nunique"),
    )
    result["completion"] = result["completed"] / result["eligible"].where(result["eligible"].ne(0))
    result["open_pct"] = result["open"] / result["eligible"].where(result["eligible"].ne(0))
    return result.sort_values(["open", "open_pct", "technician"], ascending=[False, False, True], ignore_index=True)


def equipment_totals(population):
    if population.empty:
        return pd.DataFrame(columns=["equipment", "assigned", "completed", "open", "eligible", "stores", "technicians", "completion", "open_pct"])
    result = population.groupby("equipment", as_index=False).agg(
        assigned=("wo", "nunique"), completed=("completed", "sum"), open=("open", "sum"),
        eligible=("eligible", "sum"), stores=("store", "nunique"),
        technicians=("contributing", "nunique"),
    )
    result["completion"] = result["completed"] / result["eligible"].where(result["eligible"].ne(0))
    result["open_pct"] = result["open"] / result["eligible"].where(result["eligible"].ne(0))
    return result.sort_values(["open", "equipment"], ascending=[False, True], ignore_index=True)


def operational_priorities(progress, as_of_month):
    return {
        "Prior-month incomplete": progress["scheduled_month"].lt(as_of_month) & progress["open"].gt(0),
        "Partially complete": progress["completion_status"].eq(PARTIAL),
        "One to three remaining": progress["open"].between(1, 3),
        "Missing reporting data": progress["completion_status"].eq(MISSING),
        "Assignment discrepancies": progress["assignment_mismatch"],
    }


def earlier_incomplete(monthly):
    output = []
    for technician, rows in monthly.groupby("scheduled_technician"):
        rows = rows.sort_values("scheduled_month")
        for row in rows.itertuples():
            if row.open and rows.loc[rows["scheduled_month"].gt(row.scheduled_month), "closed"].gt(0).any():
                later = rows.loc[rows["scheduled_month"].gt(row.scheduled_month)]
                output.append({
                    "technician": technician, "earliest_month": row.scheduled_month,
                    "remaining_stores": row.scheduled_stores - row.no_data - row.fully_complete,
                    "open": row.open, "later_completed_wos": later["closed"].sum(),
                })
                break
    return pd.DataFrame(output)


def action_orders(frame, progress, started_only):
    if started_only:
        stores = progress.loc[progress["completion_status"].eq(PARTIAL), ["store", "scheduled_month"]]
    else:
        stores = progress[["store", "scheduled_month"]]
    # A store can appear more than once in a reference schedule. Keep one
    # schedule attribution so a single work order never appears/counts twice.
    stores = stores.sort_values(["scheduled_month", "store"], na_position="last").drop_duplicates("store")
    result = frame[frame["open"]].merge(stores, on="store", how="left" if not started_only else "inner")
    return result.drop_duplicates("wo", keep="first").sort_values(["technician", "store", "wo"], ignore_index=True)


def equipment_trends(orders):
    return (orders.groupby(["technician", "equipment"], as_index=False)
            .agg(open=("wo", "nunique"), stores=("store", "nunique"))
            .sort_values("open", ascending=False))


def reference_discrepancies(frame, rows):
    if not rows:
        return pd.DataFrame()
    refs = pd.DataFrame(rows).rename(columns={"technician": "reference_pmt", "asm": "reference_asm", "rsm": "reference_rsm"})
    scope = frame[["store", "technician", "asm", "rsm"]].drop_duplicates()
    result = refs.merge(scope, on="store", how="left").fillna("")
    return result[(result["reference_pmt"].map(person_key) != result["technician"].map(person_key)) |
                  (result["reference_asm"].map(person_key) != result["asm"].map(person_key)) |
                  (result["reference_rsm"].map(person_key) != result["rsm"].map(person_key))]
