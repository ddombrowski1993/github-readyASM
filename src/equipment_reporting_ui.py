"""Equipment Reporting workspace inside PM Work Order Analytics."""
from datetime import date
from hashlib import sha256
import logging

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy.orm import Session

from src import database as db
from src import equipment_reporting as metrics
from src import equipment_reporting_schedule as schedule
from src import equipment_reporting_store as storage
from src.auth import authenticated_user_id, can_access_account_slug, current_account_schema, effective_account_slug
from src.equipment_reporting_exports import PERCENT_FIELDS, excel_report, label, pdf_report, present
from src.utils import can_edit_current_scope, switch_workspace

LOG = logging.getLogger(__name__)
PREVIEW_CONTRACT_VERSION = 2
PREVIEW_REQUIRED_ATTRIBUTES = (
    "rows", "counts", "issues", "fingerprint", "detected_cycles", "report_date",
    "report_date_source", "valid",
)
SECTIONS = ["Overview", "Team & Technician Analysis", "Performance Comparison", "Schedule & Store Progress",
            "Incomplete Stores & Work Orders", "Import & Reports"]
TEAM_COLUMNS = ["technician", "total", "closed", "accepted", "wip", "open", "completion", "stores", "insight"]
SCHEDULE_DETAIL = ["scheduled_technician", "scheduled_month", "store", "total_assigned", "total", "closed", "open",
                   "completion", "assigned_completion", "completion_status", "assignment_mismatch", "ambiguous_schedule"]
MONTH_COLUMNS = ["scheduled_technician", "scheduled_month", "scheduled_stores", "assigned_wos", "closed", "open",
                 "completed_assigned", "open_assigned", "fully_complete", "partial", "not_started", "in_progress",
                 "no_data", "mismatches", "completion", "store_completion"]
SUMMARY_COLUMNS = ["total", "closed", "open", "accepted", "wip", "cancelled", "unknown", "completion", "technicians", "workload", "open_per_tech", "stores"]
COMPARISON_COLUMNS = ["total", "closed", "accepted", "wip", "open", "completion", "technicians", "workload",
                      "open_per_tech", "stores", "workload_vs_region", "completion_difference_pp", "completion_rank", "workload_rank", "insight"]
AUTHORIZED = "Authorized population"
ALL = "All"
DEFAULT_VENDORS = ["Vixxo", "Smart Care Equipment Solutions", "Mako Industries"]


@st.cache_data(ttl=240, max_entries=6, show_spinner=False)
def cached_orders(url_digest, schema, snapshot_id):
    engine = db.get_engine(schema=schema)
    with Session(engine) as session:
        return metrics.prepared(storage.work_orders(session, snapshot_id))


def heading(title):
    st.markdown(f"<h3 style='color:#174c39'>{title}</h3>", unsafe_allow_html=True)


def columns(frame, names):
    return frame[list(dict.fromkeys(name for name in names if name in frame))]


def dataframe(frame, key, page_size=50, highlight_asm=None):
    if frame.empty:
        st.info("No matching records.")
        return
    pages = (len(frame) + page_size - 1) // page_size
    page = 1
    if pages > 1:
        widget = f"{key}_page"
        if st.session_state.get(widget, 1) > pages:
            st.session_state[widget] = 1
        page = int(st.number_input(f"Page of {pages:,}", min_value=1, max_value=pages, key=widget))
        st.caption(f"{len(frame):,} matching rows")
    view = frame.iloc[(page - 1) * page_size:page * page_size].copy()
    formats = {}
    for column in PERCENT_FIELDS.intersection(view.columns):
        if column.startswith("workload_vs"):
            view[column] = view[column].map(
                lambda value: "N/A" if pd.isna(value) else "At average" if abs(value) < .0005
                else f"{abs(value):.1%} {'above' if value > 0 else 'below'} average"
            )
        else:
            formats[label(column)] = st.column_config.NumberColumn(format="percent")
    display = view.rename(columns=label)
    if highlight_asm and "ASM" in display:
        display = display.style.apply(
            lambda row: ["background-color: #d8f0e4" if row["ASM"] == highlight_asm else ""] * len(row),
            axis=1,
        )
    st.dataframe(display, column_config=formats, hide_index=True)


def choice(container, name, options, key, default=None):
    if key in st.session_state and st.session_state[key] not in options:
        del st.session_state[key]
    index = options.index(default) if default in options else 0
    return container.selectbox(name, options, index=index, key=key)


def options(frame, column):
    return [ALL, *sorted({str(value) for value in frame[column] if pd.notna(value) and value != ""}, key=str.casefold)]


def filter_eq(frame, column, selected):
    return frame if selected == ALL else frame[frame[column].eq(selected)]


def kpis(row):
    for keys in (("total", "closed", "open", "wip", "completion"), ("technicians", "workload", "stores", "other")):
        for slot, name in zip(st.columns(len(keys)), keys):
            value = present(row[name], name) if name in {"completion", "workload"} else f"{int(row[name]):,}"
            slot.metric(label(name), value)


def progress_filters(progress, context_date, prefix, incomplete=False):
    cols = st.columns(3)
    month = choice(cols[0], "Scheduled month", ["All months", "Prior months", "Current month", "Future months", *sorted(progress["scheduled_month"].unique())], prefix + "month")
    state = choice(cols[1], "Store progress", [ALL, schedule.COMPLETE, schedule.PARTIAL, schedule.STARTED,
                   "Work In Progress", schedule.NOT_STARTED, schedule.MISSING, "Only 1–3 WOs remaining",
                   "Assignment discrepancies", "Overdue incomplete"], prefix + "state")
    tech = choice(cols[2], "Scheduled technician", options(progress, "scheduled_technician"), prefix + "tech")
    as_of_month = context_date.replace(day=1)
    result = filter_eq(progress, "scheduled_technician", tech)
    if month == "Prior months":
        result = result[result["scheduled_month"].lt(as_of_month)]
    elif month == "Current month":
        result = result[result["scheduled_month"].eq(as_of_month)]
    elif month == "Future months":
        result = result[result["scheduled_month"].gt(as_of_month)]
    elif month != "All months":
        result = result[result["scheduled_month"].eq(month)]
    if state == "Only 1–3 WOs remaining":
        return result[result["open"].between(1, 3)]
    if state == "Assignment discrepancies":
        return result[result["assignment_mismatch"]]
    if state == "Work In Progress":
        return result[result["wip"].gt(0)]
    if state == "Overdue incomplete":
        return result[result["open"].gt(0) & result["scheduled_month"].lt(as_of_month)]
    if state != ALL:
        return result[result["completion_status"].eq(state)]
    return result[~result["completion_status"].eq(schedule.COMPLETE)] if incomplete else result


def heatmap_matrix(monthly, cycle, field, technicians=None):
    months = metrics.cycle_months(cycle)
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
    matrix = matrix.mask(matrix.isna() & (technicians is not None), "No schedule found")
    matrix = matrix.fillna("—")
    matrix.columns = [month.strftime("%b %Y") for month in months]
    return matrix.reset_index()


def heat_color(value, green_threshold=.9, yellow_threshold=.7):
    if isinstance(value, str):
        return "background-color: #e9d5ff" if value == "Missing data" else "background-color: #e5e7eb"
    if value == 1:
        return "background-color: #19674b; color: white"
    if value >= green_threshold:
        return "background-color: #a9dfb9"
    if value >= yellow_threshold:
        return "background-color: #fff0a3"
    if value > 0:
        return "background-color: #fed7a4"
    return "background-color: #f7b0aa"


def count_heat_color(value, maximum):
    if pd.isna(value):
        return "background-color: #e5e7eb"
    if value <= 0:
        return "background-color: #f4f6f8"
    strength = min(float(value) / max(float(maximum), 1), 1)
    red = int(255 - 47 * strength)
    green = int(244 - 119 * strength)
    blue = int(163 - 129 * strength)
    return f"background-color: #{red:02x}{green:02x}{blue:02x}"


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


def completion_stack(monthly, month=None):
    if monthly.empty:
        return pd.DataFrame()
    view = monthly if month is None else monthly[monthly["scheduled_month"].eq(month)]
    if view.empty:
        return pd.DataFrame()
    fields = ["fully_complete", "partial", "not_started", "in_progress", "no_data"]
    result = view.groupby("scheduled_technician", as_index=False)[fields].sum()
    return result.melt(id_vars="scheduled_technician", var_name="store_state", value_name="stores")


def charts(frame, group, baseline, key):
    if frame.empty:
        return
    view = frame.copy()
    view["population"] = view[group].fillna("").replace("", "Not listed").astype(str).agg(" · ".join, axis=1)
    view["chart_workload"] = view["eligible"] if "technician_key" in group else view["workload"]
    chart = st.selectbox("Comparison chart", ["Completion ranking", "Workload ranking", "Open workload ranking", "Workload vs. completion"], key=key)
    if chart == "Workload vs. completion":
        fig = px.scatter(view, x="chart_workload", y="completion", hover_name="population",
                         labels={"chart_workload": "Workload", "completion": "Completion"})
        if pd.notna(baseline["workload"]):
            fig.add_vline(x=baseline["workload"], line_dash="dash")
        if pd.notna(baseline["completion"]):
            fig.add_hline(y=baseline["completion"], line_dash="dash")
        fig.update_yaxes(tickformat=".0%")
    else:
        open_field = "open" if "technician_key" in group else "open_per_tech"
        field = {"Completion ranking": "completion", "Workload ranking": "chart_workload", "Open workload ranking": open_field}[chart]
        view = view.sort_values(field, ascending=False).head(30).sort_values(field)
        fig = px.bar(view, x=field, y="population", orientation="h", color_discrete_sequence=["#28765a"],
                     labels={field: "Workload" if field == "chart_workload" else label(field), "population": ""})
        if field == "completion":
            fig.update_xaxes(tickformat=".0%")
    st.plotly_chart(fig, width="stretch")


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


def preview_cache(filename, payload, workspace_session, sheet=None):
    # Streamlit can preserve session_state across a deployment. Do not return an
    # ImportPreview instance serialized by an older code contract.
    key = (PREVIEW_CONTRACT_VERSION, workspace_session, sha256(payload).hexdigest(), filename, sheet)
    value = st.session_state.get("equipment_import_preview")
    cached_preview = value[1] if isinstance(value, tuple) and len(value) == 2 and value[0] == key else None
    contract_matches = cached_preview is not None and all(
        hasattr(cached_preview, attribute) for attribute in PREVIEW_REQUIRED_ATTRIBUTES
    )
    if not contract_matches:
        result = metrics.detect_sheets(filename, payload) if sheet is None else metrics.parse_upload(filename, payload, sheet)
        st.session_state["equipment_import_preview"] = key, result
        return result
    return cached_preview


def import_panel(engine, actor, prefix):
    st.subheader("Upload Equipment Reporting Workbook")
    revision_key = prefix + "upload_revision"
    revision = st.session_state.get(revision_key, 0)
    upload = st.file_uploader("Equipment Reporting workbook", type=["xlsx", "xlsm", "csv"],
                              label_visibility="collapsed", key=f"{prefix}source_{revision}")
    if upload is None:
        return
    payload = upload.getvalue()
    try:
        sheet_cache = st.session_state.get("equipment_sheet_detection")
        digest = (prefix, sha256(payload).hexdigest(), upload.name)
        if not sheet_cache or sheet_cache[0] != digest:
            sheet_cache = (digest, metrics.detect_sheets(upload.name, payload))
            st.session_state["equipment_sheet_detection"] = sheet_cache
        if not sheet_cache[1]:
            st.error("No worksheet contains the required raw DATA headers.")
            return
        sheets = sheet_cache[1]
        sheet = sheets[0] if len(sheets) == 1 else choice(st, "Raw data worksheet", sheets, prefix + "import_sheet")
        with st.spinner("Validating work orders and duplicates…"):
            preview = preview_cache(upload.name, payload, prefix, sheet)
    except Exception as exc:
        LOG.info("Equipment workbook preview failed (%s)", type(exc).__name__)
        st.error("The workbook could not be read. Confirm the file format and raw worksheet headers.")
        return
    st.caption(f"{upload.name} · {sheet} · Detected cycle {', '.join(preview.detected_cycles) or 'Not found'}")
    summary = ["total_rows", "unique_work_orders", "unique_stores", "assignees", "named_asms", "rsms", "directors",
               metrics.CLOSED, metrics.ACCEPTED, metrics.WIP, metrics.OTHER, metrics.CANCELLED]
    st.dataframe(pd.DataFrame({"Metric": [label(name) for name in summary], "Count": [preview.counts[name] for name in summary]}), hide_index=True)
    with st.expander("Data quality and duplicates"):
        st.write({label(name): preview.counts[name] for name in ("invalid_rows", "identical_duplicates", "conflicting_duplicates")})
        if preview.issues:
            st.dataframe(pd.DataFrame(preview.issues, columns=["Source row", "WO number", "Issue"]), hide_index=True)
            st.caption("Up to 100 source rows shown. Identical duplicates count once. Invalid or conflicting rows require a corrected upload.")
    inferred = preview.detected_cycles[0] if len(preview.detected_cycles) == 1 else ""
    widget_key = f"{prefix}{digest[1][:10]}_{revision}_"
    cycle_text = inferred or st.text_input("Reporting cycle", key=widget_key + "cycle", placeholder="2026 H2").strip().upper()
    report_date = preview.report_date or date.today()
    source = preview.report_date_source or "Assumed from upload date"
    scope, scope_label = storage.detected_scope(preview)
    coverage = "Single-ASM snapshot" if scope == storage.SCOPES[2] else "Multi-team snapshot · regional coverage unconfirmed"
    st.caption(f"As of {report_date:%b %d, %Y} · {source} · {coverage}")
    with st.expander("Advanced import settings"):
        report_date = st.date_input("Report as-of date", value=report_date, key=widget_key + "date")
        if scope != storage.SCOPES[2] and st.checkbox(
            "I confirm this workbook covers the full named reporting region",
            key=widget_key + "full_region",
        ):
            scope = storage.SCOPES[0]
            scope_label = st.text_input("Regional series", value="Region", key=widget_key + "region")
    if st.button("Import and Update Analytics", type="primary", disabled=not preview.valid or engine is None,
                 key=prefix + "import"):
        try:
            with st.spinner("Saving the validated snapshot in one transaction…"):
                with Session(engine) as session, session.begin():
                    snapshot_id, created = storage.save_snapshot(session, actor, preview, upload.name, sheet, cycle_text, report_date, scope, scope_label)
            st.session_state[prefix + "notice"] = f"Snapshot #{snapshot_id} {'saved' if created else 'was already imported'}."
            st.session_state[prefix + "activate_snapshot"] = snapshot_id
            st.session_state.pop("equipment_import_preview", None)
            st.session_state[revision_key] = revision + 1
            st.rerun()
        except (ValueError, PermissionError) as exc:
            st.error(str(exc))
        except Exception:
            LOG.exception("Equipment snapshot import failed")
            st.error("The import rolled back. The previous snapshot is still available.")


def reference_panel(engine, actor, cycle, prefix):
    with st.expander("Organizational and read-only schedule references"):
        st.caption("Organization references supplement reported assignments. Schedule reference files are used only when selected here.")
        kind = choice(st, "Reference type", ["organization", "schedule"], prefix + "ref_kind")
        upload = st.file_uploader("Reference workbook or CSV", type=["xlsx", "xlsm", "csv"], key=prefix + "ref")
        if not upload:
            return
        try:
            contents = upload.getvalue()
            aliases, required = schedule.REFERENCE_FIELDS[kind]
            candidates = metrics.detect_sheets(upload.name, contents, aliases, required)
            if not candidates:
                st.warning("No worksheet has the selected reference headers.")
                return
            sheet = choice(st, "Reference worksheet", candidates, prefix + "ref_sheet")
            records = schedule.read_reference(contents, upload.name, sheet, kind, cycle)
            st.caption(f"{len(records):,} reference rows detected.")
            if st.button("Save Reporting Reference", key=prefix + "ref_save"):
                with Session(engine) as session, session.begin():
                    storage.save_reference(session, actor, kind, cycle, upload.name, records)
                st.session_state[prefix + "notice"] = "Reporting reference saved."
                st.rerun()
        except (ValueError, PermissionError) as exc:
            st.warning(str(exc))
        except Exception:
            LOG.exception("Equipment reference failed")
            st.error("The reference could not be saved.")


def methodology(engine, baseline, config, thresholds, prefix):
    with st.expander("Benchmarks and calculation definitions"):
        row = pd.DataFrame([metrics.benchmarks(baseline)])
        dataframe(columns(row, SUMMARY_COLUMNS + ["named_asms", "median_workload"]), prefix + "benchmark")
        st.markdown(
            "- Completion is Closed Complete divided by Accepted, Work In Progress, and Closed Complete WOs. "
            "Cancelled and unmapped statuses are reported separately.\n"
            "- Workload uses eligible WOs assigned to identifiable people and counts each contributing technician once. "
            "Open workload counts Accepted and Work In Progress.\n"
            "- Completion differences are percentage-point differences. Benchmark completed WOs estimate the selected "
            "eligible workload at the authorized population’s completion rate.\n"
            "- Tied ranks share the same rank. Schedule completion uses weighted, distinct WOs and reports unmatched stores separately."
        )
        st.caption(f"Heavy workload {thresholds.heavy:.0%} · low workload {thresholds.low:.0%} · material completion difference {thresholds.gap:.0%}")
    with st.expander("Reporting configuration"):
        with st.form(prefix + "settings"):
            cols = st.columns(3)
            heavy = cols[0].number_input("Heavy workload %", min_value=100.0, max_value=500.0, value=round(thresholds.heavy * 100, 3))
            low = cols[1].number_input("Low workload %", min_value=1.0, max_value=100.0, value=round(thresholds.low * 100, 3))
            gap = cols[2].number_input("Material difference (points)", min_value=.1, max_value=100.0, value=round(thresholds.gap * 100, 3))
            completion = st.columns(2)
            green = completion[0].number_input("Green completion threshold %", min_value=1.0, max_value=100.0,
                                               value=float(config.get("completion_green", .9) * 100), step=1.0)
            yellow = completion[1].number_input("Yellow completion threshold %", min_value=0.0, max_value=99.0,
                                                value=float(config.get("completion_yellow", .7) * 100), step=1.0)
            vendors = st.text_area("Configured approved vendor patterns, one per line", "\n".join(config.get("vendors", DEFAULT_VENDORS)))
            aliases = st.text_area("Verified schedule-name aliases, one Scheduled Name = Reported Name per line",
                                   "\n".join(f"{key} = {value}" for key, value in config.get("aliases", {}).items()))
            submitted = st.form_submit_button("Save reporting settings")
        if submitted:
            try:
                mapping = {}
                for line in aliases.splitlines():
                    if not line.strip():
                        continue
                    first, sep, second = line.partition("=")
                    if not sep or not first.strip() or not second.strip():
                        raise ValueError("Enter aliases as Scheduled Name = Reported Name.")
                    mapping[metrics.person_key(first)] = metrics.person_key(second)
                with Session(engine) as session, session.begin():
                    if yellow >= green:
                        raise ValueError("The yellow completion threshold must be lower than the green threshold.")
                    storage.save_configuration(session, {"heavy": heavy / 100, "low": low / 100, "gap": gap / 100,
                                                "completion_green": green / 100, "completion_yellow": yellow / 100,
                                                "vendors": [name.strip() for name in vendors.splitlines() if name.strip()], "aliases": mapping})
                st.session_state[prefix + "notice"] = "Reporting settings saved."
                st.rerun()
            except (ValueError, PermissionError) as exc:
                st.warning(str(exc))


def report_tables(frame, baseline, progress, cycle, thresholds, config, equipment_mode="Partially completed stores only"):
    monthly = schedule.monthly_progress(progress)
    people = metrics.technician_comparison(frame, baseline, thresholds)
    orders = schedule.action_orders(frame, progress, False)
    baseline_summary = pd.DataFrame([metrics.benchmarks(baseline)])
    insights = metrics.comparison(frame.assign(scope="Selected scope"), baseline, ["scope"], thresholds)
    names = ["workload_vs_region", "completion_difference_pp", "benchmark_closed", "closed_gap", "insight"]
    summary = metrics.totals(frame)[SUMMARY_COLUMNS].to_dict()
    if not insights.empty:
        summary.update(insights.iloc[0][names].to_dict())
    comparison_parts = []
    for group_names in [["director", "rsm", "asm"], ["rsm"], ["director", "rsm"], ["director"]]:
        table = metrics.comparison(frame, baseline, group_names, thresholds)
        table["comparison_level"] = " / ".join(label(name) for name in group_names)
        comparison_parts.append(table)
    equipment_population = schedule.equipment_population(frame, progress, equipment_mode)
    equipment_summary = schedule.equipment_totals(equipment_population)
    technician_equipment = schedule.equipment_breakdown(equipment_population)
    equipment_orders = equipment_population[equipment_population["open"]]
    return {
        "Executive Summary": pd.DataFrame([summary]),
        "Team Performance": columns(people, TEAM_COLUMNS + ["completion_rank", "workload_rank"]),
        "Monthly Progress": columns(monthly, MONTH_COLUMNS),
        "WO Completion Matrix": heatmap_matrix(monthly, cycle, "completion"),
        "Store Completion Matrix": heatmap_matrix(monthly, cycle, "store_completion"),
        "Store Progress": columns(progress, SCHEDULE_DETAIL),
        "Earlier-Month Work": schedule.earlier_incomplete(monthly),
        "Incomplete Stores": columns(progress[progress["open"].gt(0)], SCHEDULE_DETAIL),
        "Outstanding Work Orders": columns(orders, ["scheduled_month", *metrics.DETAIL_COLUMNS]),
        "Equipment Trends": schedule.equipment_trends(schedule.action_orders(frame, progress, True)),
        "Team Outstanding Equipment PMs": equipment_summary,
        "Outstanding Equipment by Technician": technician_equipment,
        "Equipment Performance Heatmap": equipment_heatmap(technician_equipment, equipment_summary, "Outstanding WO count"),
        "Equipment Outstanding Work Orders": columns(equipment_orders, ["scheduled_month", *metrics.DETAIL_COLUMNS]),
        "Benchmarks": columns(baseline_summary, SUMMARY_COLUMNS + ["named_asms", "median_workload"]),
        "Management Comparison": pd.concat(comparison_parts, ignore_index=True),
        "Vendor Analysis": vendor_analysis(frame, config.get("vendors", DEFAULT_VENDORS)),
        "Dispatch Month": dispatch_analysis(frame, "asm"),
        "All Work Orders": columns(frame, metrics.DETAIL_COLUMNS),
    }


TEMPLATES = {
    "Team Performance Report": ["Executive Summary", "Team Performance", "Monthly Progress", "WO Completion Matrix", "Earlier-Month Work", "Incomplete Stores", "Team Outstanding Equipment PMs", "Equipment Performance Heatmap", "Benchmarks"],
    "Individual Technician Action Report": ["Executive Summary", "Monthly Progress", "Earlier-Month Work", "Incomplete Stores", "Outstanding Work Orders", "Equipment Trends", "Outstanding Equipment by Technician", "Equipment Outstanding Work Orders"],
    "Monthly Schedule Progress Report": ["Monthly Progress", "WO Completion Matrix", "Store Completion Matrix", "Earlier-Month Work", "Store Progress"],
    "Incomplete Stores Report": ["Incomplete Stores", "Outstanding Work Orders", "Equipment Trends", "Team Outstanding Equipment PMs", "Outstanding Equipment by Technician", "Equipment Outstanding Work Orders"],
    "Management Comparison Report": ["Executive Summary", "Management Comparison", "Benchmarks", "Vendor Analysis", "Dispatch Month"],
    "ASM Comparison Report": ["Management Comparison", "Benchmarks"],
    "RSM and Director Comparison Report": ["Management Comparison", "Benchmarks"],
    "Custom Report": [],
}


def render_exports(frame, baseline, progress, region_progress, snapshot, thresholds, config, prefix, schedule_source):
    heading("Generate Report")
    controls = st.columns(3)
    template = choice(controls[0], "Report template", list(TEMPLATES), prefix + "template")
    file_type = choice(controls[1], "Format", ["Excel", "PDF", "Both"], prefix + "format")
    level = choice(controls[2], "Report scope", ["Current filters", "Multiple technicians", "ASM", "RSM", "Director", "Authorized comparison", "Individual store", "Scheduled month"], prefix + "report_scope")
    if template == "Individual Technician Action Report":
        level = "Individual technician"
    report_frame = baseline if level == "Authorized comparison" else frame
    report_progress = region_progress if level == "Authorized comparison" else progress
    equipment_mode = st.session_state.get(prefix + "equipment_mode", "Partially completed stores only")
    context = [snapshot.cycle, f"Data as of {snapshot.as_of}", level, schedule_source, f"Equipment population: {equipment_mode}"]
    if level in {"Multiple technicians", "Individual technician"}:
        names = options(report_frame[report_frame["is_person"]], "technician")[1:]
        names = (st.multiselect("Technicians", names, key=prefix + "report_technicians") if level == "Multiple technicians"
                 else [choice(st, "Technician", names, prefix + "report_technician")] if names else [])
        report_frame = report_frame[report_frame["technician"].isin(names)]
        keys = {metrics.person_key(name) for name in names}
        report_progress = report_progress[report_progress["scheduled_key"].isin(keys)]
        context.append(", ".join(names))
    if level in {"ASM", "RSM", "Director"}:
        dimension = level.casefold()
        selected = choice(st, level, options(report_frame, dimension), prefix + "report_dimension")
        report_frame = filter_eq(report_frame, dimension, selected)
        report_progress = report_progress[report_progress["store"].isin(report_frame["store"])]
        context.append(selected)
    if level == "Individual store":
        store = metrics.store_number(st.text_input("Store number", key=prefix + "report_store"))
        report_frame = baseline[baseline["store"].eq(store)]
        report_progress = region_progress[region_progress["store"].eq(store)]
        context.append(store)
    if level == "Scheduled month":
        month = choice(st, "Scheduled month", metrics.cycle_months(snapshot.cycle), prefix + "report_month")
        report_progress = report_progress[report_progress["scheduled_month"].eq(month)]
        report_frame = baseline[baseline["store"].isin(report_progress["store"])]
        context.append(str(month))
    all_tables = report_tables(report_frame, baseline, report_progress, snapshot.cycle, thresholds, config, equipment_mode)
    if template in {"ASM Comparison Report", "RSM and Director Comparison Report"}:
        table = all_tables["Management Comparison"]
        asm_rows = table["comparison_level"].eq("Director / RSM / ASM")
        all_tables["Management Comparison"] = table[asm_rows if template == "ASM Comparison Report" else ~asm_rows]
    sections = (st.multiselect("Report sections", list(all_tables), default=["Executive Summary"], key=prefix + "report_custom")
                if template == "Custom Report" else TEMPLATES[template])
    selected_tables = {name: all_tables[name] for name in sections}
    context_text = " · ".join(part for part in context if part)
    if not selected_tables:
        return
    with st.expander("Preview Report"):
        st.caption(context_text)
        for name, table in selected_tables.items():
            st.markdown(f"**{name}**")
            dataframe(table, prefix + "report_preview_" + name, page_size=20)
    report_key = (prefix, snapshot.id, template, file_type, context_text, tuple(sections),
                  tuple((name, len(table), int(pd.util.hash_pandas_object(table).sum())) for name, table in selected_tables.items()))
    too_large = ((file_type in {"PDF", "Both"} and sum(len(table) for table in selected_tables.values()) > 5_000)
                 or (file_type in {"Excel", "Both"} and sum(len(table) for table in selected_tables.values()) > 125_000))
    if too_large:
        st.info("Narrow the report scope or remove detail sections. PDF supports up to 5,000 rows and Excel up to 125,000 rows across report sections.")
    if st.button("Generate Report", type="primary", disabled=too_large or (report_frame.empty and report_progress.empty), key=prefix + "generate"):
        try:
            with st.spinner("Formatting report…"):
                excel = excel_report(template, context_text, selected_tables) if file_type in {"Excel", "Both"} else None
                pdf = pdf_report(template, context_text, selected_tables) if file_type in {"PDF", "Both"} else None
                st.session_state["equipment_generated"] = (report_key, excel, pdf)
        except Exception:
            LOG.exception("Equipment report generation failed")
            st.error("The report could not be generated. Try a narrower scope.")
    output = st.session_state.get("equipment_generated")
    if output is not None and output[0] == report_key and not too_large:
        if output[1]:
            st.download_button("Download Excel", output[1], "equipment-report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if output[2]:
            st.download_button("Download PDF", output[2], "equipment-report.pdf", "application/pdf")


def store_lookup(frame, operational, plans, snapshot, prefix, default_store=""):
    heading("Store Detail")
    number = metrics.store_number(st.text_input("Store number", value=default_store, key=prefix + "lookup_store"))
    if not number:
        return
    records = frame[frame["store"].eq(number)]
    if records.empty and not plans["store"].eq(number).any():
        st.info("No authorized work orders or schedule rows match this store.")
        return
    operational_row = operational[operational["store"].eq(number)]
    matches = plans[plans["store"].eq(number)]
    locations = operational_row if not operational_row.empty else matches
    if not locations.empty:
        current = locations.iloc[0]
        st.write(current["address"], f"Current PMT {current['current_pmt'] or 'Unassigned'}")
    if not matches.empty:
        dataframe(columns(matches, SCHEDULE_DETAIL), prefix + "lookup_scheduled")
    kpis(metrics.totals(records))
    mode = choice(st, "Work orders", [ALL, "Open only", metrics.CLOSED], prefix + "lookup_mode")
    if mode == "Open only":
        records = records[records["open"]]
    elif mode == metrics.CLOSED:
        records = records[records["completed"]]
    table = columns(records, [*metrics.DETAIL_COLUMNS, "rsm"])
    dataframe(table, prefix + "lookup_rows")
    if not table.empty:
        selected_wo = choice(st, "WO number to copy", records["wo"].tolist(), prefix + "copy_wo")
        st.code(selected_wo)
        with st.expander("Export Store Report"):
            context = f"{number} · {snapshot.cycle} · Data as of {snapshot.as_of}"
            st.download_button("Download Store Excel", excel_report("Equipment Store Report", context, {"Work Orders": table}),
                               f"equipment-store-{number}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               key=prefix + "store_export")
            st.download_button("Download Store PDF", pdf_report("Equipment Store Report", context, {"Work Orders": table}),
                               f"equipment-store-{number}.pdf", "application/pdf", key=prefix + "store_pdf")


def render_equipment_reporting():
    heading("Equipment Reporting")
    if not can_edit_current_scope():
        st.info("Choose a workspace for this upload.")
        own_workspace = st.session_state.get("account_slug")
        if st.session_state.get("authenticated") and own_workspace and st.button("Open My Workspace"):
            switch_workspace(own_workspace, own_workspace)
        return
    actor = authenticated_user_id()
    workspace = effective_account_slug()
    if not st.session_state.get("authenticated") or not actor or not workspace:
        st.info("Sign in and select a workspace to open Equipment Reporting.")
        return
    try:
        if not can_access_account_slug(workspace):
            st.info("You do not have access to the selected workspace.")
            return
        schema = current_account_schema()
        if not schema:
            st.info("Equipment Reporting requires a PostgreSQL workspace.")
            return
    except Exception:
        LOG.exception("Could not verify Equipment Reporting workspace access")
        st.error("Field Planner could not verify access to this workspace.")
        return
    actor = str(actor)
    prefix = f"equipment_{sha256(repr((actor, workspace, schema)).encode()).hexdigest()[:16]}_"
    engine = None
    try:
        url = db.get_database_url()
        workspace_engine = db.get_engine(url, schema=schema)
        with workspace_engine.connect() as connection:
            storage.require_schema(connection, schema)
        engine = workspace_engine
    except ValueError as exc:
        st.info(str(exc))
    except Exception:
        LOG.exception("Equipment reporting database unavailable")
        st.error("The reporting database is temporarily unavailable. You can preview a workbook while saving is unavailable.")
    st.caption("Upload a workbook to analyze PM completion, team workloads, scheduled stores, and outstanding work orders.")
    if notice := st.session_state.pop(prefix + "notice", None):
        st.success(notice)
    with st.container(border=True):
        import_panel(engine, actor, prefix)
    if engine is None:
        return
    with Session(engine) as session:
        available = storage.snapshots(session)
    nav_key = prefix + "section"
    pending = st.session_state.pop(prefix + "activate_snapshot", None)
    activated = next((item for item in available if item.id == pending), None)
    if activated:
        for field in ("director", "rsm", "asm", "technician", "status", "type"):
            st.session_state.pop(prefix + field, None)
        st.session_state[nav_key] = SECTIONS[0]
        st.session_state[prefix + "cycle"] = activated.cycle
        st.session_state[prefix + "dataset_scope"] = f"{activated.scope_kind} · {activated.scope_label}"
    section = st.radio("Equipment Reporting section", SECTIONS, horizontal=True, key=nav_key)
    if not available:
        st.info("Upload an Equipment Reporting workbook to begin.")
        return
    header_cols = st.columns(3)
    recent = max(available, key=lambda item: item.id)
    cycle = choice(header_cols[0], "Reporting cycle", sorted({item.cycle for item in available}, reverse=True), prefix + "cycle", recent.cycle)
    candidates = [item for item in available if item.cycle == cycle]
    scopes = list(dict.fromkeys(f"{item.scope_kind} · {item.scope_label}" for item in sorted(candidates, key=lambda item: item.id, reverse=True)))
    scope_name = choice(header_cols[1], "Dataset scope", scopes, prefix + "dataset_scope")
    compatible = [item for item in candidates if f"{item.scope_kind} · {item.scope_label}" == scope_name]
    snapshots_by_choice = {f"{item.as_of} · #{item.id}" + (" · Active" if i == 0 else ""): item for i, item in enumerate(compatible)}
    if activated:
        st.session_state[prefix + "snapshot"] = next(key for key, item in snapshots_by_choice.items() if item.id == activated.id)
    snapshot = snapshots_by_choice[choice(header_cols[2], "Data as-of snapshot", list(snapshots_by_choice), prefix + "snapshot")]
    st.caption(f"Data as of **{snapshot.as_of}** · {snapshot.cycle} · {snapshot.scope_kind} · {snapshot.scope_label}")
    digest = sha256(url.encode()).hexdigest()
    regional = cached_orders(digest, schema, snapshot.id)
    with Session(engine) as session:
        config = storage.configuration(session)
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    heat_green = float(config.get("completion_green", .9))
    heat_yellow = float(config.get("completion_yellow", .7))
    keys = [prefix + field for field in ("director", "rsm", "asm", "technician", "status", "type")]

    profile = " ".join(str(st.session_state.get(field) or "") for field in ("first_name", "last_name"))
    profile_key = metrics.person_key(profile)

    def reset_filters(view):
        for key in keys:
            st.session_state.pop(key, None)
        if view == "mine" and profile_key:
            match = regional.loc[regional["asm_key"].eq(profile_key), "asm"]
            if not match.empty:
                st.session_state[keys[2]] = match.iloc[0]
        elif view in {"all", "clear"}:
            st.session_state[keys[2]] = ALL

    controls = st.columns(3)
    controls[0].button("Clear Filters", on_click=reset_filters, args=("clear",), key=prefix + "clear")
    controls[1].button("My Team", on_click=reset_filters, args=("mine",), disabled=not regional["asm_key"].eq(profile_key).any(), key=prefix + "mine")
    controls[2].button("All Authorized Teams", on_click=reset_filters, args=("all",), key=prefix + "all")
    cols = st.columns(6)
    director = choice(cols[0], "Director", options(regional, "director"), keys[0])
    director_frame = filter_eq(regional, "director", director)
    rsm = choice(cols[1], "RSM", options(director_frame, "rsm"), keys[1])
    rsm_frame = filter_eq(director_frame, "rsm", rsm)
    asm = choice(cols[2], "ASM", options(rsm_frame, "asm"), keys[2])
    team = filter_eq(rsm_frame, "asm", asm)
    technician = choice(cols[3], "Technician", options(team, "technician"), keys[3])
    status = choice(cols[4], "Functional status", options(regional, "status"), keys[4])
    equipment = choice(cols[5], "Equipment / PM type", options(regional, "equipment"), keys[5])

    def common(frame):
        return filter_eq(filter_eq(frame, "status", status), "equipment", equipment)

    baseline = common(regional)
    frame = common(filter_eq(team, "technician", technician))
    team = common(team)
    team_members = set(team.loc[team["is_person"], "technician_key"])
    schedule_plans = {}
    with Session(engine) as session:
        refs = storage.reference(session, cycle, "organization")
        schedule_refs = storage.reference(session, cycle, "schedule")
        permitted_stores = set(regional["store"]) | {row["store"] for row in refs}
        permitted_stores.update(row["store"] for row in schedule_refs)
        operational = schedule.operational_stores(session, permitted_stores)
        try:
            runs = schedule.schedule_runs(session, cycle)
            schedule_plans = {run.id: schedule.read_schedule(session, run, cycle) for run in runs}
        except Exception:
            LOG.exception("Could not list PMT schedules for Equipment Reporting")
            st.warning("PMT schedules are temporarily unavailable. Workbook totals and reports are still available.")
            runs = []

    def source_label(run):
        rows = schedule_plans.get(run.id, pd.DataFrame(columns=schedule.SCHEDULE_COLUMNS))
        technicians = rows["scheduled_technician"].nunique() if not rows.empty else 0
        stores = rows["store"].nunique() if not rows.empty else 0
        period = f"{run.cycle_start:%b}–{run.cycle_end:%b %Y}"
        revision = run.updated_at or run.created_at
        revision_text = revision.strftime("%b %d, %Y") if revision else "revision date unknown"
        return f"{run.run_name} · {period} · {run.status} · {technicians} PMTs · {stores:,} stores · revised {revision_text} · #{run.id}"

    schedule_options = {source_label(run): run for run in runs}
    if schedule_refs:
        schedule_options["Imported schedule reference (read-only)"] = None
    schedule_options["No schedule selected"] = None
    source_name = choice(st, "Schedule source", list(schedule_options), prefix + "schedule_" + cycle)
    try:
        if source_name == "Imported schedule reference (read-only)":
            plan = schedule.reference_schedule(schedule_refs)
        else:
            selected_run = schedule_options[source_name]
            plan = schedule_plans.get(selected_run.id, schedule.reference_schedule([])) if selected_run else schedule.reference_schedule([])
    except Exception:
        LOG.exception("Could not read the selected Equipment Reporting schedule")
        st.warning("The selected schedule could not be read. Workbook totals and reports are still available.")
        source_name = "Schedule unavailable"
        plan = schedule.reference_schedule([])

    selected_org = director != ALL or rsm != ALL or asm != ALL
    regional_plan = plan
    organization_team = filter_eq(rsm_frame, "asm", asm)
    organization_team_stores = set(organization_team["store"])
    organization_team_members = set(organization_team.loc[organization_team["is_person"], "technician_key"])
    if selected_org:
        team_keys = set(organization_team_stores)
        team_keys.update(row["store"] for row in refs if (asm == ALL or metrics.person_key(row["asm"]) == metrics.person_key(asm))
                         and (rsm == ALL or metrics.person_key(row["rsm"]) == metrics.person_key(rsm)) and director == ALL)
        plan = plan[plan["store"].isin(team_keys) | plan["scheduled_technician"].map(metrics.person_key).isin(organization_team_members)]
    else:
        team_keys = set(organization_team_stores)
    with st.expander("Find Store", expanded=False):
        st.caption("Search the full authorized reporting dataset. Current ASM, RSM, Director, and schedule filters do not hide a matching store here.")
        store_lookup(regional, operational, regional_plan, snapshot, prefix + "global_")
    if technician != ALL:
        alias = config.get("aliases", {})
        plan = plan[plan["scheduled_technician"].map(metrics.person_key).map(lambda value: alias.get(value, value)).eq(metrics.person_key(technician))]
    plan_store_ids = set(plan["store"])
    # A store can carry work orders for multiple people. Reconcile all authorized WOs at in-scope stores.
    progress = schedule.scheduled_progress(plan, baseline[baseline["store"].isin(plan_store_ids)], config.get("aliases"))
    monthly = schedule.monthly_progress(progress)
    operational_team = operational[operational["store"].isin(team_keys)] if not operational.empty else operational
    scheduled_pmts = set(plan["scheduled_technician"].dropna().astype(str)) if not plan.empty else set()
    operational_pmts = set(operational_team["current_pmt"].dropna().astype(str)) - {""} if not operational_team.empty else set()
    applicable_pmts = scheduled_pmts | operational_pmts
    if technician != ALL:
        applicable_pmts = {name for name in applicable_pmts if metrics.person_key(config.get("aliases", {}).get(metrics.person_key(name), metrics.person_key(name)))
                           == metrics.person_key(technician)}
        if not applicable_pmts:
            applicable_pmts = {technician}
    reconciliation = schedule.technician_reconciliation(
        plan, organization_team, operational, team_keys, config.get("aliases"),
    )
    as_of_month = snapshot.as_of.replace(day=1)

    if section == "Overview":
        heading("Overview")
        result = metrics.totals(frame)
        kpis(result)
        for slot, title, value in zip(st.columns(4), ("Accepted", "Named ASMs", "RSMs", "Directors"), (
            result["accepted"], result["named_asms"], frame["rsm"].replace("", pd.NA).nunique(),
            frame["director"].replace("", pd.NA).nunique(),
        )):
            slot.metric(title, f"{int(value):,}")
        statuses = pd.DataFrame({"status": [metrics.CLOSED, metrics.ACCEPTED, metrics.WIP, "Other / unknown", metrics.CANCELLED],
                                 "count": result[["closed", "accepted", "wip", "unknown", "cancelled"]].tolist()})
        left, right = st.columns(2)
        with left:
            st.plotly_chart(px.bar(statuses, x="status", y="count", color="status", color_discrete_sequence=["#28765a", "#e7a52c", "#4b81c6", "#738197", "#a95745"]), width="stretch")
        with right:
            selected_hierarchy = frame[["director", "rsm"]].drop_duplicates()
            selected_director = director if director != ALL else selected_hierarchy.iloc[0]["director"] if len(selected_hierarchy) == 1 else ALL
            selected_rsm = rsm if rsm != ALL else selected_hierarchy.iloc[0]["rsm"] if len(selected_hierarchy) == 1 else ALL
            comparisons = [("Selected scope", frame)]
            if selected_rsm != ALL:
                comparisons.append(("Director / RSM group", filter_eq(filter_eq(baseline, "director", selected_director), "rsm", selected_rsm)))
            if selected_director != ALL:
                comparisons.append(("Director", filter_eq(baseline, "director", selected_director)))
            comparisons.append((AUTHORIZED, baseline))
            dataframe(pd.DataFrame([{"population": name, **metrics.totals(rows)[["completion", "workload", "open_per_tech"]].to_dict()} for name, rows in comparisons]), prefix + "summary")
            if asm != ALL:
                ranks = metrics.comparison(baseline, baseline, ["director", "rsm", "asm"], thresholds)
                dataframe(columns(ranks[ranks["asm"].eq(asm)], ["asm", "completion_rank", "workload_rank", "insight"]), prefix + "ranks")
            benchmarks = metrics.totals(baseline)
            if pd.notna(result["workload"]) and pd.notna(benchmarks["workload"]) and pd.notna(result["completion"]) and pd.notna(benchmarks["completion"]):
                workload = result["workload"] / benchmarks["workload"]
                gap = result["completion"] - benchmarks["completion"]
                st.write(f"{metrics.insight(workload, gap, thresholds)}. Workload is {abs(workload - 1):.1%} {'above' if workload >= 1 else 'below'} "
                         f"the authorized benchmark and completion differs by {gap * 100:+.1f} points.")
        team_leaderboard = metrics.technician_comparison(team, baseline, thresholds)
        team_leaderboard = team_leaderboard[team_leaderboard["completion"].notna()].sort_values("completion", ascending=False).head(20)
        if not team_leaderboard.empty:
            left, right = st.columns(2)
            ranked = team_leaderboard.sort_values("completion")
            ranked["completion_band"] = ranked["completion"].map(
                lambda value: "Green" if value >= heat_green else "Yellow" if value >= heat_yellow else "Red")
            left.plotly_chart(px.bar(ranked, x="completion", y="technician", orientation="h", text=ranked["completion"].map(lambda value: f"{value:.1%}"),
                                     color="completion_band", color_discrete_map={"Green": "#198754", "Yellow": "#e6a700", "Red": "#c83e4d"},
                                     labels={"completion": "WO completion", "technician": "Technician", "completion_band": "Completion band"}),
                               width="stretch")
            workload = team[team["is_person"]].groupby("technician", as_index=False).agg(
                completed=("completed", "sum"), accepted=("accepted", "sum"), in_progress=("in_progress", "sum"))
            right.plotly_chart(px.bar(workload.melt(id_vars="technician", var_name="status", value_name="work_orders"),
                                      x="work_orders", y="technician", color="status", orientation="h", barmode="stack",
                                      color_discrete_map={"completed": "#198754", "accepted": "#e6a700", "in_progress": "#3977c5"},
                                      labels={"technician": "Technician", "work_orders": "Work orders", "status": "Status"}),
                                width="stretch")
        heading("Operational priorities")
        priority = [("Prior-month incomplete", progress["scheduled_month"].lt(as_of_month) & progress["open"].gt(0)),
                    ("Partially complete", progress["completion_status"].eq(schedule.PARTIAL)),
                    ("One to three remaining", progress["open"].between(1, 3)),
                    ("Missing reporting data", progress["completion_status"].eq(schedule.MISSING)),
                    ("Assignment discrepancies", progress["assignment_mismatch"])]
        for col, (name, mask) in zip(st.columns(len(priority)), priority):
            col.metric(name, int(mask.sum()))
        trends = schedule.equipment_trends(schedule.action_orders(baseline[baseline["store"].isin(plan_store_ids)], progress, True))
        if not trends.empty:
            st.write("Frequently unfinished equipment", ", ".join(trends.groupby("equipment")["open"].sum().nlargest(3).index))
        st.button("View incomplete work", key=prefix + "goto_incomplete", on_click=lambda: st.session_state.update({nav_key: SECTIONS[4]}))
        st.button("View schedule progress", key=prefix + "goto_schedule", on_click=lambda: st.session_state.update({nav_key: SECTIONS[3]}))

    elif section == "Team & Technician Analysis":
        heading("Team & Technician Analysis")
        table = metrics.technician_comparison(team, baseline, thresholds)
        filter_name = choice(st, "Technician view", [ALL, "Highest workload", "Lowest completion", "Heavy workload", "Multiple ASM relationships", "No open work orders"], prefix + "team_filter")
        if filter_name == "Highest workload":
            table = table.sort_values("total", ascending=False)
        elif filter_name == "Lowest completion":
            table = table.sort_values("completion")
        elif filter_name == "Heavy workload":
            table = table[table["workload_vs_region"].ge(thresholds.heavy - 1)]
        elif filter_name == "Multiple ASM relationships":
            table = table[table["asm_relationships"].gt(1)]
        elif filter_name == "No open work orders":
            table = table[table["open"].eq(0)]
        ranking = choice(st, "Team leaderboard order", ["Highest completion", "Lowest completion", "Most completed WOs",
                                                          "Most open WOs", "Highest workload"], prefix + "team_rank")
        rank_field, ascending = {"Highest completion": ("completion", False), "Lowest completion": ("completion", True),
                                 "Most completed WOs": ("closed", False), "Most open WOs": ("open", False),
                                 "Highest workload": ("total", False)}[ranking]
        dataframe(columns(table.sort_values(rank_field, ascending=ascending, na_position="last"), TEAM_COLUMNS), prefix + "team")
        ranked = table[table["completion"].notna()].sort_values("completion", ascending=False).head(30).copy()
        if not ranked.empty:
            ranked["completion_band"] = ranked["completion"].map(
                lambda value: "Green" if value >= heat_green else "Yellow" if value >= heat_yellow else "Red")
            fig = px.bar(ranked.sort_values("completion"), x="completion", y="technician", orientation="h",
                         color="completion_band", text=ranked.sort_values("completion")["completion"].map(lambda value: f"{value:.1%}"),
                         color_discrete_map={"Green": "#198754", "Yellow": "#e6a700", "Red": "#c83e4d"},
                         labels={"completion": "WO completion", "technician": "Technician", "completion_band": "Completion band"})
            fig.update_xaxes(tickformat=".0%", range=[0, 1])
            st.plotly_chart(fig, width="stretch")
        if not team.empty:
            workload = team[team["is_person"]].groupby("technician", as_index=False).agg(
                closed=("completed", "sum"), accepted=("accepted", "sum"), wip=("in_progress", "sum"))
            stacked_work = workload.melt(id_vars="technician", var_name="work_status", value_name="work_orders")
            st.plotly_chart(px.bar(stacked_work, x="work_orders", y="technician", color="work_status", orientation="h",
                                   barmode="stack", color_discrete_map={"closed": "#198754", "accepted": "#e6a700", "wip": "#3977c5"},
                                   labels={"technician": "Technician", "work_orders": "Work orders", "work_status": "Status"}),
                               width="stretch")
        if not monthly.empty:
            store_counts = monthly.groupby("scheduled_technician", as_index=False)[
                ["fully_complete", "partial", "not_started", "in_progress", "no_data"]].sum()
            st.plotly_chart(px.bar(store_counts.melt(id_vars="scheduled_technician", var_name="store_state", value_name="stores"),
                                   x="stores", y="scheduled_technician", color="store_state", orientation="h", barmode="stack",
                                   labels={"scheduled_technician": "Technician", "store_state": "Store status", "stores": "Stores"}),
                               width="stretch")
        with st.expander("Advanced workload and benchmark details"):
            dataframe(table.drop(columns="technician_key"), prefix + "advanced")
        heading("Technician drill-down")
        names = options(team[team["is_person"]], "technician")
        selected = choice(st, "Drill-down technician", names, prefix + "detail_tech", technician)
        if selected != ALL:
            selected_frame = filter_eq(team, "technician", selected)
            kpis(metrics.totals(selected_frame))
            dataframe(columns(monthly[monthly["scheduled_technician"].map(metrics.person_key).eq(metrics.person_key(selected))], MONTH_COLUMNS), prefix + "tech_month")
            mode = choice(st, "Technician WO status", [ALL, "Open only", metrics.CLOSED, metrics.WIP], prefix + "tech_mode")
            detail = selected_frame[selected_frame["open"]] if mode == "Open only" else filter_eq(selected_frame, "status", mode)
            store = metrics.store_number(st.text_input("Filter by store", key=prefix + "tech_store"))
            if store:
                detail = detail[detail["store"].eq(store)]
            dataframe(columns(detail, metrics.DETAIL_COLUMNS), prefix + "tech_wo")
            store_options = sorted(detail["store"].unique())
            if store_options:
                target_store = choice(st, "Store to open", store_options, prefix + "tech_store_jump", store)
                st.button("View Store", key=prefix + "tech_store_button", on_click=lambda: st.session_state.update({prefix + "team_lookup_store": target_store}))
            st.button("Open technician report options", key=prefix + "go_tech_export", on_click=lambda: st.session_state.update({nav_key: SECTIONS[5], prefix + "template": "Individual Technician Action Report", prefix + "report_technician": selected}))
        store_lookup(baseline, operational, progress, snapshot, prefix + "team_")

    elif section == "Performance Comparison":
        heading("Performance Comparison")
        grouping = {"ASM": ["director", "rsm", "asm"], "RSM": ["rsm"],
                    "Director / RSM Group": ["director", "rsm"], "Director": ["director"], "Technician": ["technician_key"]}
        compare_by = choice(st, "Compare by", list(grouping), prefix + "compare_by")
        own_groups = regional.loc[regional["asm_key"].eq(profile_key), ["director", "rsm"]].drop_duplicates() if profile_key else pd.DataFrame()
        populations = ["All uploaded ASMs", "Entire uploaded reporting population", "Selected RSM", "Selected Director"] if compare_by == "ASM" else [
            "Entire uploaded reporting population", "Selected RSM", "Selected Director",
        ]
        if not own_groups.empty:
            populations.append("My RSM group")
        cohort = choice(st, "Comparison population", populations, prefix + "cohort")
        population = baseline
        if cohort == "All uploaded ASMs":
            population = baseline[~baseline["asm_key"].isin(metrics.UNNAMED_ASMS)]
        elif cohort == "Selected RSM":
            population = common(rsm_frame)
        elif cohort == "Selected Director":
            population = common(director_frame)
        elif cohort == "My RSM group":
            population = baseline.merge(own_groups, on=["director", "rsm"], how="inner")
        group = grouping[compare_by]
        if compare_by == "Technician":
            table = metrics.technician_comparison(population, baseline, thresholds)
            visible_columns = ["technician", "primary_asm", "director", "rsm", *COMPARISON_COLUMNS, "asm_relationships", "share_under_selection", "primary_tie"]
            chart_group = ["technician_key", "technician"]
        else:
            table = metrics.comparison(population, baseline, group, thresholds)
            visible_columns = [*group, "named_asms", *COMPARISON_COLUMNS]
            chart_group = group
        order = {"Highest completion": ("completion", False), "Lowest completion": ("completion", True),
                 "Highest workload": ("eligible" if compare_by == "Technician" else "workload", False),
                 "Lowest workload": ("eligible" if compare_by == "Technician" else "workload", True),
                 "Most open work orders": ("open", False), "Average WOs per technician": ("workload", False)}
        sort_by = choice(st, "Sort comparisons", list(order), prefix + "comparison_sort")
        field, ascending = order[sort_by]
        own_asm = regional.loc[regional["asm_key"].eq(profile_key), "asm"] if profile_key else pd.Series(dtype=str)
        highlight = asm if asm != ALL else own_asm.iat[0] if not own_asm.empty else None
        dataframe(columns(table.sort_values(field, ascending=ascending), visible_columns), prefix + "comparison",
                  highlight_asm=highlight)
        charts(table, chart_group, metrics.totals(baseline), prefix + "chart")
        with st.expander("Advanced benchmark figures and status percentages"):
            advanced = table.assign(**{name + "_share": table[name] / table["total"].where(table["total"].ne(0)) for name in ("accepted", "wip", "closed")})
            dataframe(advanced, prefix + "compare_advanced")
        with st.expander("Vendor analysis and open work by dispatch month"):
            inputs = st.columns(3)
            vendor = choice(inputs[0], "Vendor", options(frame[frame["vendor"].ne("")], "vendor"), prefix + "vendor_name")
            dispatched = choice(inputs[1], "Month dispatched", options(frame, "dispatched"), prefix + "dispatch_month")
            dimension = choice(inputs[2], "Dispatch-month grouping", ["technician", "asm", "rsm", "director"], prefix + "dispatch_group")
            filtered = filter_eq(filter_eq(frame, "vendor", vendor), "dispatched", dispatched)
            dataframe(vendor_analysis(filtered, config.get("vendors", DEFAULT_VENDORS)), prefix + "vendor")
            dataframe(dispatch_analysis(filtered, dimension), prefix + "dispatch")

    elif section == "Schedule & Store Progress":
        heading("Schedule & Store Progress")
        st.caption("Scheduled month is the PMT store assignment month. Month Dispatched is the work order release month.")
        mode = choice(st, "Heatmap mode", ["Work Order Completion %", "Fully Completed Store %"], prefix + "heatmap")
        st.caption("The schedule source is read-only. Heatmap rows include current PMT owners and scheduled technicians; technicians without schedule rows are labeled.")
        matrix = heatmap_matrix(monthly, cycle, "completion" if mode.startswith("Work") else "store_completion",
                                technicians=applicable_pmts)
        if matrix.empty:
            st.info("No scheduled stores match the chosen scope.")
        else:
            subset = list(matrix.columns[1:])
            display_matrix = matrix.rename(columns={"scheduled_technician": "Technician"})
            colors = display_matrix[subset].map(lambda value: heat_color(value, heat_green, heat_yellow))
            display_matrix[subset] = display_matrix[subset].map(lambda value: value if isinstance(value, str) else f"{value:.0%}")
            styled = display_matrix.style.apply(lambda _: colors, subset=subset, axis=None)
            st.dataframe(styled, hide_index=True)
        heading("Monthly store totals")
        dataframe(columns(monthly, MONTH_COLUMNS), prefix + "monthly")
        if not monthly.empty:
            month_labels = {month.strftime("%b %Y"): month for month in sorted(monthly["scheduled_month"].unique())}
            month_label = choice(st, "Store completion chart month", ["All selected months", *month_labels], prefix + "month_chart")
            chart_month = None if month_label == "All selected months" else month_labels[month_label]
            stacked = completion_stack(monthly, chart_month)
            if not stacked.empty:
                st.plotly_chart(px.bar(stacked, x="stores", y="scheduled_technician", color="store_state",
                                       orientation="h", barmode="stack", text="stores",
                                       color_discrete_map={"fully_complete": "#19674b", "partial": "#82bd8e",
                                                           "not_started": "#d95d5d", "in_progress": "#e6a52c",
                                                           "no_data": "#8893a3"},
                                       labels={"scheduled_technician": "Technician", "store_state": "Store status",
                                               "stores": "Scheduled stores"}), width="stretch")
        with st.expander("Schedule and reporting reconciliation"):
            selected_run = schedule_options.get(source_name)
            if selected_run:
                st.caption(f"Selected run #{selected_run.id} · {selected_run.status} · {selected_run.run_name} · "
                           f"{selected_run.cycle_start:%b %d, %Y}–{selected_run.cycle_end:%b %d, %Y} · "
                           f"revised {(selected_run.updated_at or selected_run.created_at):%b %d, %Y}. "
                           f"Stored run metadata lists {selected_run.technician_count} PMTs and {selected_run.store_count} stores; "
                           f"the canonical reader returns {plan['scheduled_technician'].nunique() if not plan.empty else 0} PMTs "
                           f"and {plan['store'].nunique() if not plan.empty else 0} stores for the selected filter.")
            report_people = set(organization_team.loc[organization_team["is_person"], "technician_key"])
            schedule_people = set(plan["scheduled_technician"].map(metrics.person_key)) if not plan.empty else set()
            alias = config.get("aliases", {})
            report_people = {alias.get(person, person) for person in report_people}
            schedule_people = {alias.get(person, person) for person in schedule_people}
            matched_people = report_people & schedule_people
            scheduled_stores = set(plan["store"]) if not plan.empty else set()
            reporting_stores = set(organization_team["store"])
            for col, (name, value) in zip(st.columns(6), [
                ("Scheduled technicians", len(schedule_people)), ("Reporting technicians", len(report_people)),
                ("Matched technicians", len(matched_people)), ("Scheduled stores", len(scheduled_stores)),
                ("Matched stores", len(scheduled_stores & reporting_stores)),
                ("Unmatched scheduled stores", len(scheduled_stores - reporting_stores)),
            ]):
                col.metric(name, f"{value:,}")
            st.caption(f"Reporting stores without a schedule: {len(reporting_stores - scheduled_stores):,}. "
                       "A store can match even when its reported WO assignee differs from the scheduled technician.")
            dataframe(reconciliation, prefix + "schedule_reconciliation")
        if applicable_pmts:
            inspect_tech = choice(st, "Inspect technician and month", sorted(applicable_pmts, key=str.casefold), prefix + "heatmap_tech")
            inspect_months = sorted(progress.loc[progress["scheduled_technician"].map(metrics.person_key).eq(metrics.person_key(inspect_tech)),
                                               "scheduled_month"].unique())
            if inspect_months:
                inspect_month = choice(st, "Inspect month", inspect_months, prefix + "heatmap_month")
                detail = progress[progress["scheduled_technician"].map(metrics.person_key).eq(metrics.person_key(inspect_tech))
                                  & progress["scheduled_month"].eq(inspect_month)]
                dataframe(columns(detail, SCHEDULE_DETAIL), prefix + "heatmap_stores")
                remaining = baseline[baseline["store"].isin(detail.loc[detail["open"].gt(0), "store"]) & baseline["open"]]
                if not remaining.empty:
                    heading("Outstanding work for selected technician and month")
                    dataframe(columns(remaining, ["store", *metrics.DETAIL_COLUMNS]), prefix + "heatmap_open")
            else:
                st.info("No schedule found for this technician in the selected period.")
        earlier = schedule.earlier_incomplete(monthly)
        if not earlier.empty:
            heading("Earlier months still incomplete")
            st.caption("Later-month progress can coexist with earlier unfinished stores. Schedule chronology is preserved.")
            dataframe(earlier, prefix + "earlier")
            review = choice(st, "Open an earlier-month review", sorted(earlier["technician"].unique(), key=str.casefold),
                            prefix + "earlier_tech")
            review_row = earlier[earlier["technician"].eq(review)].iloc[0]
            earlier_stores = progress[progress["scheduled_technician"].eq(review)
                                      & progress["scheduled_month"].eq(review_row["earliest_month"])
                                      & progress["open"].gt(0)]
            dataframe(columns(earlier_stores, SCHEDULE_DETAIL), prefix + "earlier_stores")
            remaining = baseline[baseline["store"].isin(earlier_stores["store"]) & baseline["open"]]
            dataframe(columns(remaining, ["store", *metrics.DETAIL_COLUMNS]), prefix + "earlier_open")
        selected = progress_filters(progress, snapshot.as_of, prefix + "sch_")
        if not selected.empty:
            inspect_month = choice(st, "Inspect a scheduled month", ["All matching months", *sorted(selected["scheduled_month"].unique())], prefix + "inspect_month")
            if inspect_month != "All matching months":
                selected = selected[selected["scheduled_month"].eq(inspect_month)]
        if not earlier.empty and st.checkbox("Show the earliest unfinished months only", key=prefix + "earliest"):
            selected = selected.merge(earlier[["technician", "earliest_month"]], left_on=["scheduled_technician", "scheduled_month"],
                                      right_on=["technician", "earliest_month"]).loc[lambda rows: rows["open"].gt(0)]
        dataframe(columns(selected, SCHEDULE_DETAIL), prefix + "store_progress")
        with st.expander("Unscheduled stores with work orders"):
            dataframe(metrics.aggregate(frame[~frame["store"].isin(plan_store_ids)], ["technician", "store"]), prefix + "unscheduled")
        store_lookup(baseline, operational, selected, snapshot, prefix + "schedule_")

    elif section == "Incomplete Stores & Work Orders":
        heading("Incomplete Stores & Work Orders")
        selected = progress_filters(progress, snapshot.as_of, prefix + "incomplete_", incomplete=True)
        prior_incomplete = selected[selected["scheduled_month"].lt(as_of_month) & selected["open"].gt(0)]
        partial_stores = selected[selected["completion_status"].eq(schedule.PARTIAL)]
        not_started_stores = selected[selected["completion_status"].eq(schedule.NOT_STARTED)]
        almost_complete = selected[selected["open"].between(1, 3)]
        for col, (name, value) in zip(st.columns(5), [
            ("Incomplete stores", len(selected)), ("Prior-month incomplete", len(prior_incomplete)),
            ("Partially complete", len(partial_stores)), ("Not started", len(not_started_stores)),
            ("Only 1–3 WOs remaining", len(almost_complete)),
        ]):
            col.metric(name, f"{value:,}")
        if not selected.empty:
            by_tech = selected.groupby("scheduled_technician", as_index=False).agg(
                incomplete_stores=("store", "nunique"), open_wos=("open", "sum"))
            st.plotly_chart(px.bar(by_tech.sort_values("open_wos"), x="open_wos", y="scheduled_technician",
                                   orientation="h", text="open_wos", color_discrete_sequence=["#b64b4b"],
                                   labels={"scheduled_technician": "Technician", "open_wos": "Remaining WOs"}),
                               width="stretch")
            sort_by = choice(st, "Incomplete store order", ["Earliest month first", "Most WOs remaining",
                                                               "Fewest WOs remaining", "Highest completion", "Lowest completion"],
                             prefix + "incomplete_sort")
            sort_field, ascending = {"Earliest month first": ("scheduled_month", True), "Most WOs remaining": ("open", False),
                                     "Fewest WOs remaining": ("open", True), "Highest completion": ("completion", False),
                                     "Lowest completion": ("completion", True)}[sort_by]
            selected = selected.sort_values(sort_field, ascending=ascending, na_position="last")
        store_work = baseline[baseline["store"].isin(selected["store"])]
        summaries = store_work[store_work["open"]].groupby("store")["equipment"].agg(lambda values: ", ".join(values.value_counts().head(4).index))
        selected = selected.assign(outstanding_equipment=selected["store"].map(summaries))
        dataframe(columns(selected, [*SCHEDULE_DETAIL, "outstanding_equipment"]), prefix + "incomplete_table")
        if not selected.empty:
            store_to_open = choice(st, "Store to open", sorted(selected["store"].unique()), prefix + "incomplete_store_jump")
            st.button("View Store", key=prefix + "incomplete_store_button",
                      on_click=lambda: st.session_state.update({prefix + "incomplete_lookup_store": store_to_open}))
        store_lookup(baseline, operational, selected, snapshot, prefix + "incomplete_")
        with st.expander("Outstanding work at stores outside the selected schedule"):
            unscheduled_open = frame[frame["open"] & ~frame["store"].isin(plan_store_ids)]
            if not unscheduled_open.empty:
                remaining_store = choice(st, "Store with outstanding work", options(unscheduled_open, "store"), prefix + "unscheduled_open_store")
                dataframe(columns(filter_eq(unscheduled_open, "store", remaining_store), metrics.DETAIL_COLUMNS),
                          prefix + "unscheduled_open")
            else:
                st.info("No outstanding work orders match.")
        heading("Outstanding Equipment PMs")
        mode = choice(st, "Analysis population", ["Partially completed stores only", "All incomplete scheduled stores",
                                                     "All outstanding work orders in reporting scope"],
                      prefix + "equipment_mode_select", default="Partially completed stores only")
        st.session_state[prefix + "equipment_mode"] = mode
        st.caption(f"This analysis uses: **{mode}**. Team totals, technician comparisons, heatmaps, drill-downs, and exports share this population.")
        population = schedule.equipment_population(team, progress, mode)
        open_orders = population[population["open"]].copy()
        equipment_summary = schedule.equipment_totals(population)
        technician_equipment = schedule.equipment_breakdown(population)
        if equipment_summary.empty or not equipment_summary["open"].gt(0).any():
            st.info("No outstanding equipment work orders match this population.")
        else:
            open_total = int(equipment_summary["open"].sum())
            highest = equipment_summary.iloc[0]
            high_share = highest["open"] / open_total if open_total else 0
            st.metric("Team outstanding equipment WOs", f"{open_total:,}")
            st.plotly_chart(px.bar(equipment_summary[equipment_summary["open"].gt(0)].head(20).sort_values("open"),
                                   x="open", y="equipment", orientation="h", text="open",
                                   color_discrete_sequence=["#28765a"],
                                   labels={"open": "Outstanding work orders", "equipment": "Equipment PM"}), width="stretch")
            dataframe(equipment_summary.rename(columns={"open": "total_open_wos", "stores": "stores_affected",
                                                        "technicians": "technicians_affected"}), prefix + "equipment_team_totals")
            if high_share >= .2:
                st.info(f"{highest['equipment']} has the largest equipment backlog: {int(highest['open']):,} WOs, "
                        f"{int(highest['stores']):,} stores, and {int(highest['technicians']):,} technicians. "
                        f"It represents {high_share:.1%} of this population's outstanding equipment WOs.")

            equip = choice(st, "Equipment breakdown", equipment_summary["equipment"].tolist(), prefix + "trend_equipment")
            tech_detail = technician_equipment[technician_equipment["equipment"].eq(equip)].copy()
            equipment_open = int(equipment_summary.loc[equipment_summary["equipment"].eq(equip), "open"].sum())
            st.caption(f"{equip} · {equipment_open:,} open WOs across this population")
            if not tech_detail.empty:
                tech_detail["team_backlog_share"] = tech_detail["open"] / equipment_open if equipment_open else 0
                st.plotly_chart(px.bar(tech_detail[tech_detail["open"].gt(0)].sort_values("open"),
                                       x="open", y="technician", orientation="h", text="open",
                                       color_discrete_sequence=["#c77926"],
                                       labels={"open": "Outstanding WOs", "technician": "Technician"}), width="stretch")
                columns_to_show = ["technician", "assigned", "completed", "open", "completion", "open_pct",
                                   "team_backlog_share", "stores"]
                dataframe(columns(tech_detail.sort_values("open", ascending=False), columns_to_show), prefix + "equipment_tech_totals")
                sort_mode = choice(st, "Technician equipment sort", ["Most outstanding WOs", "Highest percentage outstanding",
                                                                        "Lowest completion", "Highest completion"],
                                   prefix + "equipment_sort")
                sort_field, ascending = {"Most outstanding WOs": ("open", False), "Highest percentage outstanding": ("open_pct", False),
                                         "Lowest completion": ("completion", True), "Highest completion": ("completion", False)}[sort_mode]
                dataframe(columns(tech_detail.sort_values(sort_field, ascending=ascending, na_position="last"), columns_to_show),
                          prefix + "equipment_tech_sorted")

            heat_mode = choice(st, "Equipment matrix measure", ["Outstanding WO count", "Completed WO count",
                                                                 "Completion percentage", "Percentage remaining"],
                               prefix + "equipment_matrix_mode")
            matrix = equipment_heatmap(technician_equipment, equipment_summary, heat_mode)
            if not matrix.empty:
                numeric_cols = list(matrix.columns[1:])
                styled = matrix.style
                shown = matrix.copy()
                if heat_mode in {"Completion percentage", "Percentage remaining"}:
                    shown[numeric_cols] = shown[numeric_cols].map(lambda value: "—" if pd.isna(value) else f"{value:.1%}")
                    styles = shown[numeric_cols].map(lambda value: heat_color(value, heat_green, heat_yellow))
                    styled = shown.style.apply(lambda _: styles, subset=numeric_cols, axis=None)
                else:
                    maximum = matrix[numeric_cols].max().max() if numeric_cols else 0
                    styles = matrix[numeric_cols].map(lambda value: count_heat_color(value, maximum))
                    styled = matrix.style.apply(lambda _: styles, subset=numeric_cols, axis=None)
                st.dataframe(styled, hide_index=True)

            selected_tech = choice(st, "Technician drill-down", options(tech_detail, "technician"), prefix + "equipment_drill_tech")
            drill = open_orders[open_orders["equipment"].eq(equip)]
            if selected_tech != ALL:
                drill = drill[drill["technician"].eq(selected_tech)]
            detail = columns(drill, ["store", "scheduled_month", "wo", "description", "equipment", "status", "priority", "technician", "vendor"])
            dataframe(detail, prefix + "open_detail")
            if not detail.empty:
                selected_wo = choice(st, "WO number to copy", detail["wo"].tolist(), prefix + "equipment_copy_wo")
                st.code(selected_wo)
                selected_store = choice(st, "Store to view", sorted(detail["store"].unique()), prefix + "equipment_view_store")
                st.button("View Store", key=prefix + "equipment_store_button",
                          on_click=lambda: st.session_state.update({prefix + "global_lookup_store": selected_store}))
                context = f"{snapshot.cycle} · Data as of {snapshot.as_of} · {mode} · {equip}" + (f" · {selected_tech}" if selected_tech != ALL else "")
                tables = {"Team Equipment Totals": equipment_summary,
                          "Outstanding Equipment by Technician": tech_detail.sort_values("open", ascending=False),
                          "Outstanding Work Orders": detail}
                with st.expander("Export Selected Equipment Report"):
                    st.download_button("Download Selected Equipment Excel", excel_report("Outstanding Equipment PM Report", context, tables),
                                       f"equipment-{metrics.person_key(equip).replace(' ', '-')}.xlsx",
                                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=prefix + "equipment_excel")
                    st.download_button("Download Selected Equipment PDF", pdf_report("Outstanding Equipment PM Report", context, tables),
                                       f"equipment-{metrics.person_key(equip).replace(' ', '-')}.pdf", "application/pdf",
                                       key=prefix + "equipment_pdf")

    else:
        with st.expander("Active dataset and comparable snapshot history"):
            history = [{"as_of": item.as_of, "status": "Active" if i == 0 else "Historical", "imported": item.imported_at,
                        "snapshot": item.id, "file": item.filename, "rows": item.row_count, "imported_by": item.imported_by}
                       for i, item in enumerate(compatible)]
            dataframe(pd.DataFrame(history), prefix + "history")
            peers = [item for item in compatible if item.id != snapshot.id and item.as_of <= snapshot.as_of]
            if peers and st.checkbox("Compare with another snapshot", key=prefix + "compare_snapshots"):
                peer_lookup = {f"{item.as_of} · #{item.id}": item for item in peers}
                peer = peer_lookup[choice(st, "Comparison snapshot", list(peer_lookup), prefix + "peer")]
                previous = common(cached_orders(digest, schema, peer.id))
                for column, value in [("director", director), ("rsm", rsm), ("asm", asm), ("technician", technician)]:
                    previous = filter_eq(previous, column, value)
                before, after = metrics.totals(previous), metrics.totals(frame)
                dataframe(pd.DataFrame([{"snapshot": str(peer.as_of), **before[SUMMARY_COLUMNS].to_dict()},
                                        {"snapshot": str(snapshot.as_of), **after[SUMMARY_COLUMNS].to_dict()}]), prefix + "snapshot_diff")
                tracked = frame[["wo", "technician_key"]].merge(previous[["wo", "technician_key"]], on="wo", suffixes=("_new", "_old"))
                previous_asms = set(zip(previous["technician_key"], previous["asm_key"]))
                current_asms = set(zip(frame["technician_key"], frame["asm_key"]))
                new_people = set(frame.loc[frame["is_person"], "technician_key"]) - set(previous.loc[previous["is_person"], "technician_key"])
                missing_people = set(previous.loc[previous["is_person"], "technician_key"]) - set(frame.loc[frame["is_person"], "technician_key"])
                st.caption(f"{tracked['technician_key_new'].ne(tracked['technician_key_old']).sum():,} common WOs changed assignee. "
                           f"{len(current_asms - previous_asms):,} technician/ASM relationships added and {len(previous_asms - current_asms):,} absent in the newer snapshot. "
                           "Absence does not establish completion or employment status.")
                if new_people or missing_people:
                    st.write({"Newly listed": sorted(new_people), "No longer listed": sorted(missing_people)})
                ranks = ["director", "rsm", "asm"]
                older_ranks = metrics.comparison(previous, previous, ranks, thresholds)
                current_ranks = metrics.comparison(frame, frame, ranks, thresholds)
                rank_columns = ranks + ["completion_rank", "workload_rank"]
                dataframe(older_ranks[rank_columns].merge(current_ranks[rank_columns], on=ranks, suffixes=("_previous", "_current")), prefix + "rank_change")
        reference_panel(engine, actor, cycle, prefix)
        with st.expander("Assignment reconciliation"):
            dataframe(schedule.reference_discrepancies(frame, refs), prefix + "reconcile")
        methodology(engine, baseline, config, thresholds, prefix)
        regional_progress = schedule.scheduled_progress(regional_plan, baseline[baseline["store"].isin(regional_plan["store"])], config.get("aliases"))
        render_exports(frame, baseline, progress, regional_progress, snapshot, thresholds, config, prefix, source_name)
