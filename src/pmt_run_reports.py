"""Run history and saved-route formats shared by both PMT interfaces."""
from datetime import date

import pandas as pd

from src.pmt_planning import month_start
from src.pmt_schedule_reader import (
    PMT_NON_EDITABLE_RUN_STATUSES, clean, canonicalize_current_pmt_rows, get_current_active_pmt_schedule_rows,
    pmt_active_item_mask, read_query,
)
from src.pmt_schedule_writes import normalize_run_status, is_editable_pmt_run_status, scalar_date
from src.pmt_schedule_exports import canonicalize_pmt_export_draft
from src.pmt_reconciliation import pmt_schedule_conflicts


def schedule_history(query):
    history_runs = query(
        """
        select r.id, r.run_name, r.status, r.cycle_start, r.cycle_end, r.months,
               r.technician_count, r.store_count, r.unscheduled_count, r.created_by, r.created_at
        from pmt_schedule_runs r
        order by r.created_at desc, r.id desc
        """,
        use_cache=False,
    )
    if history_runs.empty:
        return history_runs
    cycle_end = pd.to_datetime(history_runs["cycle_end"], errors="coerce")
    past_run = cycle_end.lt(pd.Timestamp(month_start(date.today())))
    status = history_runs["status"].map(normalize_run_status)
    history_runs["Schedule Type"] = "Current or upcoming"
    history_runs.loc[past_run, "Schedule Type"] = "Past cycle"
    history_runs.loc[status.isin(PMT_NON_EDITABLE_RUN_STATUSES), "Schedule Type"] = "Historical / snapshot"
    history_runs.loc[status.eq("deleted"), "Schedule Type"] = "Deleted"
    return history_runs


def historical_route(history_items):
    return history_items.sort_values(["technician", "month_start", "sequence_number", "schedule_date"])[
        ["technician", "month", "schedule_date", "sequence_number", "store_number", "address", "city", "state", "status"]
    ].rename(columns={"sequence_number": "stop_number"})


def pmt_export_integrity(export_draft, canonical_draft=None):
    canonical = canonical_draft.copy() if canonical_draft is not None else export_draft.copy()
    export = export_draft.copy()
    result = {
        "canonical_rows": len(canonical),
        "export_rows": len(export),
        "canonical_unique_stores": 0,
        "export_unique_stores": 0,
        "duplicate_store_count": 0,
        "missing_store_count": 0,
        "extra_store_count": 0,
        "valid": True,
        "duplicates": pd.DataFrame(),
        "missing_store_ids": [],
        "extra_store_ids": [],
    }
    if export.empty:
        return result
    if "store_id" not in export.columns:
        result["valid"] = False
        return result
    export_ids = pd.to_numeric(export["store_id"], errors="coerce").dropna().astype(int)
    canonical_ids = pd.to_numeric(canonical.get("store_id", pd.Series(dtype=int)), errors="coerce").dropna().astype(int)
    export_set = set(export_ids.tolist())
    canonical_set = set(canonical_ids.tolist())
    duplicate_ids = (
        export_ids.value_counts()
        .loc[lambda series: series > 1]
        .index.astype(int)
        .tolist()
    )
    missing_ids = sorted(canonical_set - export_set)
    extra_ids = sorted(export_set - canonical_set)
    result.update(
        {
            "canonical_unique_stores": len(canonical_set),
            "export_unique_stores": len(export_set),
            "duplicate_store_count": len(duplicate_ids),
            "missing_store_count": len(missing_ids),
            "extra_store_count": len(extra_ids),
            "missing_store_ids": missing_ids,
            "extra_store_ids": extra_ids,
            "valid": len(export) == len(canonical) and not duplicate_ids and not missing_ids and not extra_ids,
        }
    )
    if duplicate_ids:
        duplicate_mask = pd.to_numeric(export["store_id"], errors="coerce").astype("Int64").isin(duplicate_ids)
        result["duplicates"] = export[duplicate_mask].copy()
    return result


def selected_full_team_rows(run, session, reader=get_current_active_pmt_schedule_rows):
    start, end = scalar_date(run["cycle_start"]), scalar_date(run["cycle_end"])
    if not start or not end or end < start:
        raise ValueError("The selected saved run has an invalid cycle date range.")
    run_id = int(run["id"])
    rows = reader(
        run_id, start_date=start, end_date=end, include_completed=True, deduplicate=False, session=session
    )
    if rows.empty:
        return rows
    dates = pd.to_datetime(rows["schedule_date"], errors="coerce")
    if not pd.to_numeric(rows["pmt_schedule_run_id"], errors="coerce").eq(run_id).all() or not dates.between(
        pd.Timestamp(start), pd.Timestamp(end),
    ).all():
        raise ValueError("The export rows do not belong to the selected run and cycle. Reopen Export and select the run again.")
    return rows.assign(
        month_start=dates.dt.to_period("M").dt.to_timestamp().dt.date,
        month=dates.dt.strftime("%B %Y"),
    )


def published_export_options(runs, published_pmt_run_export_draft):
    """Keep the newest copy of an identical active route for the same named cycle."""
    listed_runs = []
    active_routes = {}
    seen_routes = set()
    route_columns = ["employee_id", "store_id", "schedule_date", "sequence_number"]
    if runs.empty:
        return runs, active_routes
    for run in runs.sort_values(["created_at", "id"], ascending=False, na_position="last").to_dict("records"):
        if not is_editable_pmt_run_status(run["status"]):
            continue
        active = published_pmt_run_export_draft(run["id"])
        if active.empty:
            continue
        stops = frozenset(
            active[route_columns].astype("string").fillna("").itertuples(index=False, name=None)
        )
        signature = (clean(run["run_name"]).casefold(), run["cycle_start"], run["cycle_end"], stops)
        if signature in seen_routes:
            continue
        seen_routes.add(signature)
        run["technician_count"] = active["employee_id"].nunique()
        run["store_count"] = active["store_id"].nunique()
        listed_runs.append(run)
        active_routes[run["id"]] = active
    return pd.DataFrame(listed_runs, columns=runs.columns), active_routes


def pmt_full_team_run_index(runs_df):
    if runs_df.empty or "id" not in runs_df.columns:
        return 0
    ranked = runs_df.copy().reset_index(drop=True)
    ranked["_technician_count"] = pd.to_numeric(ranked.get("technician_count"), errors="coerce").fillna(0)
    ranked["_store_count"] = pd.to_numeric(ranked.get("store_count"), errors="coerce").fillna(0)
    ranked["_created_sort"] = pd.to_datetime(ranked.get("created_at"), errors="coerce")
    ranked["_id_sort"] = pd.to_numeric(ranked.get("id"), errors="coerce").fillna(0)
    ranked = ranked.sort_values(
        ["_technician_count", "_store_count", "_created_sort", "_id_sort"],
        ascending=[False, False, False, False],
        na_position="last",
    )
    selected_id = int(ranked.iloc[0]["id"])
    run_ids = [int(value) for value in runs_df["id"].tolist()]
    return run_ids.index(selected_id) if selected_id in run_ids else 0


def export_catalog(session, runs, selected=None):
    """Build the original active route signatures in bulk, without loading addresses or calculating miles."""
    if not runs:
        return []
    stops = read_query("""
        select si.id schedule_item_id, si.pmt_schedule_run_id, si.employee_id, si.store_id, si.schedule_date,
               si.sequence_number, si.status, si.schedule_source, si.created_at, si.updated_at, s.assigned_pmt_employee_id
        from schedule_items si join pmt_schedule_runs r on r.id=si.pmt_schedule_run_id
        left join stores s on s.id=si.store_id
        where lower(trim(r.status))='published' and si.work_type='PMT'
          and si.schedule_date between r.cycle_start and r.cycle_end
    """, session=session)
    groups = {int(key): group for key, group in stops.groupby("pmt_schedule_run_id")}

    def active(run_id):
        return canonicalize_current_pmt_rows(groups.get(run_id, pd.DataFrame()))

    options, _ = published_export_options(pd.DataFrame(runs), active)
    preferred = int(options.iloc[pmt_full_team_run_index(options)]["id"]) if not options.empty else None
    counts = {row.id: (row.technician_count, row.store_count) for row in options.itertuples()}
    catalog = []
    for run in runs:
        key = run["id"]
        if key in counts:
            people, stores = counts[key]
            catalog.append({**run, "active_people": people, "active_stores": stores})
        elif key == selected or normalize_run_status(run["status"]) != "published" or key not in groups or active(key).empty:
            # A direct link must never silently substitute a different run.
            catalog.append(run)
    return sorted(catalog, key=lambda row: (row["id"] != preferred, "active_people" not in row))


def review_active_export(draft):
    """Compare original eligible rows before the workbook formatter can drop a conflict."""
    from src.pmt_schedule_reader import distinguish_technicians
    from src.react_workflows import json_records

    draft = distinguish_technicians(draft)
    active = draft[pmt_active_item_mask(draft)].copy() if not draft.empty else draft
    canonical = canonicalize_pmt_export_draft(active)
    integrity = pmt_export_integrity(canonical, active)
    if not active.empty:
        integrity["duplicate_store_count"] = int(active["store_id"].value_counts().gt(1).sum())
    conflicts = pmt_schedule_conflicts(active) if "schedule_item_id" in active else pd.DataFrame()
    columns = ["schedule_item_id", "store_number", "assigned_technician", "technician", "month",
               "schedule_date", "sequence_number", "status", "conflict_type"]
    if canonical.empty:
        counts = []
    else:
        grouped = canonical.groupby(["employee_id", "technician", "month", "month_start"], dropna=False)
        counts = json_records(grouped["store_id"].nunique().reset_index(name="stores")
                              .sort_values(["technician", "month_start"]).drop(columns="month_start"))
    return canonical, {
        **{key: value for key, value in integrity.items() if key != "duplicates"},
        "valid": integrity["valid"] and conflicts.empty and len(active) == len(canonical),
        "conflicts": json_records(conflicts.reindex(columns=columns)),
        "monthly": counts, "saved": len(draft),
    }


def active_download(frame, kind, employee=None):
    from io import BytesIO
    from src.pmt_schedule_exports import pmt_excel_output_rows, pmt_schedule_workbook_bytes, render_pmt_schedule_pdf
    from src.schedule_views import report_bytes

    if employee is not None:
        if type(employee) is not int or frame.empty or not frame["employee_id"].eq(employee).any():
            raise ValueError("Choose a technician with active stops on the selected schedule.")
        frame = frame[frame["employee_id"] == employee]
    if frame.empty:
        raise ValueError("No active stops are available for this export.")
    if kind == "raw":
        return report_bytes(pmt_excel_output_rows(frame), "xlsx", "PMT raw export")
    if kind == "xlsx":
        return pmt_schedule_workbook_bytes(frame)
    person = frame.iloc[0]["technician"] if employee is not None else None
    output = BytesIO()
    render_pmt_schedule_pdf(frame, output, "PMT Individual Schedule" if person else "PMT Full Team Schedule", person)
    return output.getvalue()
