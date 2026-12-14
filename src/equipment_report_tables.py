"""Equipment report tables shared by Streamlit and the React API."""
import pandas as pd

from src import equipment_reporting as metrics
from src import equipment_reporting_schedule as schedule
from src.equipment_reporting_settings import DEFAULT_VENDORS


TEAM_COLUMNS = ["technician", "total", "closed", "accepted", "wip", "open", "completion", "stores", "insight"]

SCHEDULE_DETAIL = ["scheduled_technician", "scheduled_month", "store",
                   "total_assigned", "eligible_assigned", "closed_assigned", "open_assigned",
                   "total", "eligible", "closed", "open", "cancelled", "unknown",
                   "assigned_completion", "completion", "completion_status", "assignment_mismatch", "ambiguous_schedule"]

MONTH_COLUMNS = ["scheduled_technician", "scheduled_month", "scheduled_stores", "assigned_wos",
                 "eligible_assigned", "completed_assigned", "open_assigned", "cancelled_assigned", "unknown_assigned",
                 "total", "eligible", "closed", "open", "cancelled", "unknown", "fully_complete", "partial", "not_started", "in_progress",
                 "no_data", "mismatches", "completion", "store_completion"]

SUMMARY_COLUMNS = ["total", "closed", "open", "accepted", "wip", "cancelled", "unknown", "completion", "technicians", "workload", "open_per_tech", "stores"]

def columns(frame, names):
    return frame[list(dict.fromkeys(name for name in names if name in frame))]

def heatmap_matrix(monthly, cycle, field, technicians=None):
    months = metrics.cycle_months(cycle)
    scheduled_people = set(monthly["scheduled_technician"]) if not monthly.empty else set()
    if monthly.empty:
        matrix = pd.DataFrame(index=pd.Index([], name="scheduled_technician"), columns=months)
        present_cells = pd.DataFrame(index=pd.Index([], name="scheduled_technician"), columns=months)
    else:
        matrix = monthly.pivot(index="scheduled_technician", columns="scheduled_month", values=field).reindex(columns=months)
        present_cells = monthly.pivot(index="scheduled_technician", columns="scheduled_month", values="scheduled_stores").reindex(columns=months)
    if technicians is not None:
        matrix = matrix.reindex(index=sorted(set(technicians), key=str.casefold))
        present_cells = present_cells.reindex(index=matrix.index)
    matrix = matrix.astype(object).mask(matrix.isna() & present_cells.notna(), "Missing data")
    matrix = matrix.astype(object).where(matrix.notna(), "—")
    if technicians is not None:
        # A technician who has some scheduled months gets a neutral dash for
        # months with no assignment. Reserve the explicit missing-schedule
        # message for a technician with no rows in the selected source at all.
        missing_people = matrix.index.difference(scheduled_people)
        if len(missing_people):
            matrix.loc[missing_people, :] = "No schedule found"
    matrix.columns = [month.strftime("%b %Y") for month in months]
    return matrix.reset_index()

def equipment_heatmap(breakdown, totals, measure, limit=12):
    value = {"Outstanding WO count": "open", "Completed WO count": "completed",
             "Completion percentage": "completion", "Percentage remaining": "open_pct"}[measure]
    categories = totals.nlargest(limit, "open")["equipment"].tolist() if not totals.empty else []
    subset = breakdown[breakdown["equipment"].isin(categories)]
    if subset.empty:
        return pd.DataFrame(columns=["Technician", *categories])
    matrix = subset.pivot(index="technician", columns="equipment", values=value).reindex(columns=categories)
    totals_row = totals.set_index("equipment").reindex(categories)[value]
    matrix.loc["Team Total"] = totals_row
    return matrix.reset_index(names="Technician")

def monthly_display(monthly):
    labels = {
        "total": "Whole-store WOs (all statuses)", "eligible": "Whole-store eligible WOs",
        "closed": "Whole-store completed WOs (Closed Complete)", "open": "Whole-store remaining WOs (Accepted + WIP)",
        "cancelled": "Whole-store cancelled WOs", "unknown": "Whole-store other status WOs",
        "completion": "Whole-store WO completion %", "store_completion": "Fully completed stores %",
        "assigned_wos": "Scheduled technician WOs (all statuses)",
        "eligible_assigned": "Scheduled technician eligible WOs",
        "completed_assigned": "Scheduled technician completed WOs (Closed Complete)",
        "open_assigned": "Scheduled technician remaining WOs (Accepted + WIP)",
        "cancelled_assigned": "Scheduled technician cancelled WOs",
        "unknown_assigned": "Scheduled technician other status WOs",
        "scheduled_stores": "Scheduled stores", "fully_complete": "Fully completed stores",
        "partial": "Partially completed stores", "not_started": "Not started stores",
        "in_progress": "In-progress stores (no closed WOs)", "no_data": "Stores with missing reporting data",
        "mismatches": "Stores with assignment discrepancy",
    }
    return columns(monthly, MONTH_COLUMNS).rename(columns=labels)

def vendor_analysis(frame, approved):
    contracted = frame[frame["vendor"].ne("")]
    output = columns(metrics.aggregate(contracted, ["vendor"]), ["vendor", "total", "closed", "open", "stores"])
    configured = [metrics.person_key(name) for name in approved if name.strip()]
    output["configured_list_status"] = output["vendor"].map(
        lambda name: "On configured list" if any(vendor in metrics.person_key(name) for vendor in configured)
        else "Not on configured list" if configured else "Vendor-contracted",
    )
    return output

def dispatch_analysis(frame, dimension):
    rows = frame[frame["open"]]
    return rows.groupby([dimension, "dispatched"], as_index=False).agg(open=("wo", "nunique")).sort_values("open", ascending=False)

def report_tables(frame, baseline, progress, cycle, thresholds, config, equipment_mode="Partially completed stores only",
                  *, ranking_frames=None, trends_follow_population=False):
    monthly = schedule.monthly_progress(progress)
    rank_scope, rank_baseline = ranking_frames if ranking_frames is not None else (frame, baseline)
    people = metrics.technician_comparison(rank_scope, rank_baseline, thresholds)
    details = [*metrics.DETAIL_COLUMNS, "reported_technician"]
    orders = schedule.action_orders(frame, progress, False)
    baseline_summary = pd.DataFrame([metrics.benchmarks(baseline)])
    insights = metrics.comparison(frame.assign(scope="Selected scope"), baseline, ["scope"], thresholds)
    names = ["workload_vs_region", "completion_difference_pp", "benchmark_closed", "closed_gap", "insight"]
    summary = metrics.totals(frame)[SUMMARY_COLUMNS].to_dict()
    if not insights.empty:
        summary.update(insights.iloc[0][names].to_dict())
    comparison_parts = []
    for level_name, group_names in [("ASM", ["asm_key"]), ("RSM", ["rsm"]),
                                    ("Director / RSM Group", ["director", "rsm"]), ("Director", ["director"])]:
        table = metrics.comparison(frame, baseline, group_names, thresholds)
        if level_name == "ASM" and not table.empty:
            names = frame.drop_duplicates("asm_key").set_index("asm_key")["asm"]
            table["asm"] = table["asm_key"].map(names)
        table["comparison_level"] = level_name
        comparison_parts.append(table)
    equipment_population = schedule.equipment_population(frame, progress, equipment_mode)
    equipment_summary = schedule.equipment_totals(equipment_population)
    technician_equipment = schedule.equipment_breakdown(equipment_population)
    equipment_orders = equipment_population[equipment_population["open"]]
    # The standalone Streamlit report historically shows partial-store trends.
    # The React population control applies to all equipment-specific sections.
    trend_orders = equipment_orders if trends_follow_population else schedule.action_orders(frame, progress, True)
    return {
        "Executive Summary": pd.DataFrame([summary]),
        "Team Performance": columns(people, TEAM_COLUMNS + ["completion_rank", "workload_rank"]),
        "Monthly Progress": monthly_display(monthly),
        "WO Completion Matrix": heatmap_matrix(monthly, cycle, "completion"),
        "Store Completion Matrix": heatmap_matrix(monthly, cycle, "store_completion"),
        "Store Progress": columns(progress, SCHEDULE_DETAIL),
        "Earlier-Month Work": schedule.earlier_incomplete(monthly),
        "Incomplete Stores": columns(progress[progress["open"].gt(0)], SCHEDULE_DETAIL),
        "Outstanding Work Orders": columns(orders, ["scheduled_month", *details]),
        "Equipment Trends": schedule.equipment_trends(trend_orders),
        "Team Outstanding Equipment PMs": equipment_summary,
        "Outstanding Equipment by Technician": technician_equipment,
        "Equipment Performance Heatmap": equipment_heatmap(technician_equipment, equipment_summary, "Outstanding WO count"),
        "Equipment Outstanding Work Orders": columns(equipment_orders, ["scheduled_month", *details]),
        "Benchmarks": columns(baseline_summary, SUMMARY_COLUMNS + ["named_asms", "median_workload"]),
        "Management Comparison": pd.concat(comparison_parts, ignore_index=True),
        "Vendor Analysis": vendor_analysis(frame, config.get("vendors", DEFAULT_VENDORS)),
        "Dispatch Month": dispatch_analysis(frame, "asm"),
        "All Work Orders": columns(frame, details),
    }

TEMPLATES = {
    "Regional Management Overview": ["Executive Summary", "Management Comparison", "Benchmarks", "Vendor Analysis", "Dispatch Month"],
    "Director/RSM/ASM Summary Report": ["Executive Summary", "Management Comparison", "Benchmarks"],
    "Team Performance Report": ["Executive Summary", "Team Performance", "Monthly Progress", "WO Completion Matrix", "Earlier-Month Work", "Incomplete Stores", "Team Outstanding Equipment PMs", "Equipment Performance Heatmap", "Benchmarks"],
    "Individual Technician Action Report": ["Executive Summary", "Monthly Progress", "Earlier-Month Work", "Incomplete Stores", "Outstanding Work Orders", "Equipment Trends", "Outstanding Equipment by Technician", "Equipment Outstanding Work Orders"],
    "Monthly Schedule Progress Report": ["Monthly Progress", "WO Completion Matrix", "Store Completion Matrix", "Earlier-Month Work", "Store Progress"],
    "Incomplete Stores Report": ["Incomplete Stores", "Outstanding Work Orders", "Equipment Trends", "Team Outstanding Equipment PMs", "Outstanding Equipment by Technician", "Equipment Outstanding Work Orders"],
    "Management Comparison Report": ["Executive Summary", "Management Comparison", "Benchmarks", "Vendor Analysis", "Dispatch Month"],
    "ASM Comparison Report": ["Management Comparison", "Benchmarks"],
    "RSM and Director Comparison Report": ["Management Comparison", "Benchmarks"],
    "Outstanding Equipment Report": ["Team Outstanding Equipment PMs", "Outstanding Equipment by Technician",
                                     "Equipment Performance Heatmap", "Equipment Outstanding Work Orders"],
    "Custom Report": [],
}
