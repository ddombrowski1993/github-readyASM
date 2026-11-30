"""Equipment Reporting workspace inside PM Work Order Analytics."""
from datetime import date
from hashlib import sha256
import logging
import json
import os
import subprocess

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
SCHEDULE_DETAIL = ["scheduled_technician", "scheduled_month", "store",
                   "total_assigned", "eligible_assigned", "closed_assigned", "open_assigned",
                   "total", "eligible", "closed", "open", "cancelled", "unknown",
                   "assigned_completion", "completion", "completion_status", "assignment_mismatch", "ambiguous_schedule"]
MONTH_COLUMNS = ["scheduled_technician", "scheduled_month", "scheduled_stores", "assigned_wos",
                 "eligible_assigned", "completed_assigned", "open_assigned", "cancelled_assigned", "unknown_assigned",
                 "total", "eligible", "closed", "open", "cancelled", "unknown", "fully_complete", "partial", "not_started", "in_progress",
                 "no_data", "mismatches", "completion", "store_completion"]
SUMMARY_COLUMNS = ["total", "closed", "open", "accepted", "wip", "cancelled", "unknown", "completion", "technicians", "workload", "open_per_tech", "stores"]
COMPARISON_COLUMNS = ["total", "closed", "accepted", "wip", "open", "completion", "technicians", "workload",
                      "open_per_tech", "stores", "workload_vs_region", "completion_difference_pp", "completion_rank", "workload_rank", "insight"]
AUTHORIZED = "Authorized population"
ALL = "All"
DEFAULT_VENDORS = ["Vixxo", "Smart Care Equipment Solutions", "Mako Industries"]
ASSIGNEE_CLASSES = ["Field Technician", "Management-held", "Unverified Assignee", "Help Desk", "Vendor", "Unassigned", "Other assignee"]
COMPLETION_COLORS = {"Green": "#198754", "Yellow": "#e6a700", "Orange": "#e67e22", "Red": "#c83e4d"}


@st.cache_data(ttl=240, max_entries=6, show_spinner=False)
def cached_orders(url_digest, schema, snapshot_id, classification_json="{}"):
    engine = db.get_engine(schema=schema)
    with Session(engine) as session:
        raw = storage.work_orders(session, snapshot_id)
        roles = schedule.employee_roles(session)
        configuration = storage.configuration(session)
    overrides = json.loads(classification_json or "{}")
    return metrics.prepared(raw, roles, overrides or configuration.get("assignee_classifications", {}))


def heading(title):
    st.markdown(f"<h3 style='color:#174c39'>{title}</h3>", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def build_identifier():
    for name in ("GITHUB_SHA", "COMMIT_SHA", "STREAMLIT_COMMIT_SHA"):
        if os.getenv(name):
            return os.environ[name][:12]
    try:
        return subprocess.check_output(["git", "rev-parse", "--short=12", "HEAD"],
                                       stderr=subprocess.DEVNULL, text=True, timeout=1).strip()
    except Exception:
        return "build id unavailable"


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
    asm_column = "ASM" if "ASM" in display else "Asm" if "Asm" in display else None
    if highlight_asm and asm_column:
        display = display.style.apply(
            lambda row: ["background-color: #d8f0e4" if row[asm_column] == highlight_asm else ""] * len(row),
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


def assignee_population(frame, mode):
    result = frame.copy()
    if mode == "Include management-held assignments":
        result["staffing_contributor"] = result["is_person"] & result["assignee_class"].isin(
            {"Field Technician", "Unverified Assignee", "Management-held"}
        )
    elif mode == "Verified field technicians only":
        result["staffing_contributor"] = result["assignee_class"].eq("Field Technician")
    result["staffing_wo"] = result["person_wo"] & result["staffing_contributor"]
    result["staffing_open"] = result["person_open"] & result["staffing_contributor"]
    result["contributing"] = result["technician_key"].where(result["staffing_wo"])
    return result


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


def released_heatmap_matrix(monthly, cycle, technicians):
    months = metrics.cycle_months(cycle)
    labels = [month.strftime("%b %Y") for month in months]
    index = pd.Index(sorted(set(technicians), key=str.casefold), name="Technician")
    if monthly.empty:
        matrix = pd.DataFrame(index=index, columns=labels, dtype=object)
        matrix.loc[:, :] = "No release-month data"
        return matrix.reset_index()
    completion = monthly.pivot(index="technician", columns="release_month", values="completion").reindex(columns=months)
    total = monthly.pivot(index="technician", columns="release_month", values="total").reindex(columns=months)
    eligible = monthly.pivot(index="technician", columns="release_month", values="eligible").reindex(columns=months)
    completion, total, eligible = (value.reindex(index=index) for value in (completion, total, eligible))
    matrix = completion.astype(object).where(completion.notna(), "—")
    matrix = matrix.mask(total.notna() & eligible.fillna(0).eq(0), "No eligible WOs")
    rows_without_release = total.notna().sum(axis=1).eq(0)
    if rows_without_release.any():
        matrix.loc[rows_without_release, :] = "No release-month data"
    matrix.columns = labels
    return matrix.reset_index()


def completion_band(value, green_threshold=.9, yellow_threshold=.8, orange_threshold=.7):
    if pd.isna(value):
        return "No data"
    if value >= green_threshold:
        return "Green"
    if value >= yellow_threshold:
        return "Yellow"
    if value >= orange_threshold:
        return "Orange"
    return "Red"


def configured_completion_thresholds(config):
    green = float(config.get("completion_green", .9))
    yellow = float(config.get("completion_yellow", .8))
    orange = float(config.get("completion_orange", .7))
    # Older settings stored .7 as the yellow boundary and had no orange band.
    if "completion_orange" not in config and yellow <= orange:
        yellow = min(.8, green - .01)
    if not 0 <= orange < yellow < green <= 1:
        return .9, .8, .7
    return green, yellow, orange


def completion_leaderboard(frame, green_threshold=.9, yellow_threshold=.8, orange_threshold=.7, limit=30):
    ranked = frame[frame["completion"].notna()].sort_values(
        ["completion", "technician"], ascending=[False, True]
    ).head(limit).copy()
    ranked["completion_band"] = ranked["completion"].map(
        lambda value: completion_band(value, green_threshold, yellow_threshold, orange_threshold)
    )
    return ranked


def heat_color(value, green_threshold=.9, yellow_threshold=.8, orange_threshold=.7):
    if isinstance(value, str):
        return "background-color: #e9d5ff" if value in {"Missing data", "No release-month data"} else "background-color: #e5e7eb"
    if value == 1:
        return "background-color: #19674b; color: white"
    if value >= green_threshold:
        return "background-color: #a9dfb9"
    if value >= yellow_threshold:
        return "background-color: #fff0a3"
    if value >= orange_threshold:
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


def charts(frame, group, baseline, key, green_threshold=.9, yellow_threshold=.8, orange_threshold=.7, highlight=None):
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
        color = None
        color_map = None
        if field == "completion":
            view["completion_band"] = view[field].map(lambda value: completion_band(
                value, green_threshold, yellow_threshold, orange_threshold))
            if highlight and "asm" in view:
                view.loc[view["asm"].eq(highlight), "completion_band"] = "Selected team"
            color = "completion_band"
            color_map = {**COMPLETION_COLORS, "Selected team": "#174c39"}
        fig = px.bar(view, x=field, y="population", orientation="h", color=color,
                     color_discrete_map=color_map, color_discrete_sequence=["#28765a"],
                     labels={field: "Workload" if field == "chart_workload" else label(field), "population": ""})
        if field == "completion":
            fig.update_xaxes(tickformat=".0%", range=[0, 1])
        fig.update_layout(height=max(360, min(900, 80 + 30 * len(view))))
    st.plotly_chart(fig, width="stretch")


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


def hierarchy_rows(frame, by):
    if frame.empty:
        return pd.DataFrame()
    grouped = metrics.aggregate(frame, by)
    grouped["accepted_pct"] = grouped["accepted"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["wip_pct"] = grouped["wip"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["closed_pct"] = grouped["closed"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["display_total"] = grouped["total"]
    return grouped


def hierarchy_table(frame, by, sort_field="completion"):
    grouped = hierarchy_rows(frame, by)
    if grouped.empty:
        return grouped
    fields = [*by, "accepted", "accepted_pct", "wip", "wip_pct", "closed", "closed_pct", "display_total", "completion"]
    return grouped.sort_values(sort_field, ascending=False, na_position="last")[fields]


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
            completion = st.columns(3)
            green_default, yellow_default, orange_default = configured_completion_thresholds(config)
            green = completion[0].number_input("Green completion threshold %", min_value=1.0, max_value=100.0,
                                               value=green_default * 100, step=1.0)
            yellow = completion[1].number_input("Yellow completion threshold %", min_value=0.0, max_value=99.0,
                                                value=yellow_default * 100, step=1.0)
            orange = completion[2].number_input("Orange completion threshold %", min_value=0.0, max_value=99.0,
                                                value=orange_default * 100, step=1.0)
            vendors = st.text_area("Configured approved vendor patterns, one per line", "\n".join(config.get("vendors", DEFAULT_VENDORS)))
            aliases = st.text_area("Verified schedule-name aliases, one Scheduled Name = Reported Name per line",
                                   "\n".join(f"{key} = {value}" for key, value in config.get("aliases", {}).items()))
            assignee_classes = st.text_area(
                "Assignee role overrides, one Reported Name = Classification per line",
                "\n".join(f"{name} = {kind}" for name, kind in config.get("assignee_classifications", {}).items()),
                help="Use Field Technician, Management-held, Unverified Assignee, Help Desk, Vendor, Unassigned, or Other assignee. Employee roles are matched automatically when available; names alone are not used to infer a role.",
            )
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
                class_mapping = {}
                for line in assignee_classes.splitlines():
                    if not line.strip():
                        continue
                    first, sep, second = line.partition("=")
                    if not sep or not first.strip() or second.strip() not in ASSIGNEE_CLASSES:
                        raise ValueError("Enter assignee overrides as Reported Name = one of the listed classifications.")
                    class_mapping[metrics.person_key(first)] = second.strip()
                with Session(engine) as session, session.begin():
                    if not 0 <= orange < yellow < green <= 100:
                        raise ValueError("Completion thresholds must be ordered: orange < yellow < green.")
                    storage.save_configuration(session, {"heavy": heavy / 100, "low": low / 100, "gap": gap / 100,
                                                "completion_green": green / 100, "completion_yellow": yellow / 100,
                                                "completion_orange": orange / 100,
                                                "vendors": [name.strip() for name in vendors.splitlines() if name.strip()],
                                                "aliases": mapping, "assignee_classifications": class_mapping})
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
    return {
        "Executive Summary": pd.DataFrame([summary]),
        "Team Performance": columns(people, TEAM_COLUMNS + ["completion_rank", "workload_rank"]),
        "Monthly Progress": monthly_display(monthly),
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


def render_exports(frame, baseline, progress, region_progress, snapshot, thresholds, config, prefix, schedule_source):
    heading("Generate Report")
    controls = st.columns(3)
    template = choice(controls[0], "Report template", list(TEMPLATES), prefix + "template")
    file_type = choice(controls[1], "Format", ["Excel", "PDF", "Both"], prefix + "format")
    level = choice(controls[2], "Report scope", ["Current filters", "Multiple technicians", "ASM", "RSM", "Director", "Authorized comparison", "Individual store", "Scheduled month"], prefix + "report_scope")
    if template == "Individual Technician Action Report":
        level = "Individual technician"
    elif template == "Regional Management Overview":
        level = "Authorized comparison"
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
        asm_rows = table["comparison_level"].eq("ASM")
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
    store_totals = metrics.totals(records)
    st.caption(
        f"Count check: {int(store_totals['eligible']):,} eligible WOs = "
        f"{int(store_totals['closed']):,} Closed Complete (done) + "
        f"{int(store_totals['open']):,} Accepted/Work In Progress (still to do). "
        f"{int(store_totals['cancelled']):,} cancelled and {int(store_totals['unknown']):,} "
        "unrecognized-status WOs are shown separately and excluded from completion."
    )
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
    if notice := st.session_state.pop(prefix + "notice", None):
        st.success(notice)
    if engine is not None:
        with Session(engine) as session:
            available = storage.snapshots(session)
    else:
        available = []
    with st.expander("Upload New Equipment Reporting Workbook", expanded=not available):
        st.caption("Upload a workbook to update the active PM completion, workload, schedule, and backlog analytics.")
        import_panel(engine, actor, prefix)
    if engine is None:
        return
    if available:
        recent = max(available, key=lambda item: item.id)
        st.caption(f"Active reporting dataset · {recent.cycle} · as of {recent.as_of} · "
                   f"{recent.row_count:,} work orders · {recent.scope_kind} · snapshot #{recent.id}")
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
    with Session(engine) as session:
        config = storage.configuration(session)
    classification_json = json.dumps(config.get("assignee_classifications", {}), sort_keys=True)
    regional = cached_orders(digest, schema, snapshot.id, classification_json)
    thresholds = metrics.Thresholds(**{key: config[key] for key in ("heavy", "low", "gap") if key in config})
    heat_green, heat_yellow, heat_orange = configured_completion_thresholds(config)
    keys = [prefix + field for field in ("director", "rsm", "asm", "technician", "status", "type")]
    defaults_key = prefix + "filter_defaults_v1"
    if defaults_key not in st.session_state:
        # One-time upgrade for sessions that kept a prior default ASM selection.
        # Subsequent tab switches preserve the user's choices.
        for key in keys:
            st.session_state.pop(key, None)
        st.session_state[defaults_key] = True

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
            for key in keys:
                st.session_state[key] = ALL
            if view == "all":
                st.session_state[nav_key] = SECTIONS[0]

    controls = st.columns(3)
    controls[0].button("Clear Filters", on_click=reset_filters, args=("clear",), key=prefix + "clear")
    controls[1].button("My Team", on_click=reset_filters, args=("mine",), disabled=not regional["asm_key"].eq(profile_key).any(), key=prefix + "mine")
    controls[2].button("Back to All Teams", on_click=reset_filters, args=("all",), key=prefix + "all")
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
    published_source = next((name for name, run in schedule_options.items()
                             if run is not None and run.status.strip().casefold() == "published"), None)
    if published_source is None:
        published_source = next((name for name, run in schedule_options.items() if run is not None),
                                "Imported schedule reference (read-only)" if schedule_refs else "No schedule selected")
    # Versioned widget key discards stale historical selections from earlier builds
    # while preserving an intentional source selection within this build.
    schedule_key = prefix + "schedule_source_v2_" + cycle
    with st.expander("Schedule source and coverage", expanded=section == "Schedule & Store Progress"):
        source_name = choice(st, "Schedule source", list(schedule_options), schedule_key, published_source)
        if published_source in schedule_options:
            st.caption(f"Recommended source: {published_source}. Historical runs remain available in the selector.")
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
    reporting_pmts = set(organization_team.loc[organization_team["staffing_contributor"], "technician"].dropna().astype(str))
    applicable_pmts = scheduled_pmts | operational_pmts | reporting_pmts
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
        breadcrumb = ["All Reporting Teams"]
        if director != ALL:
            breadcrumb.append(director)
        if rsm != ALL:
            breadcrumb.append(rsm)
        if asm != ALL:
            breadcrumb.append(asm)
        if technician != ALL:
            breadcrumb.append(technician)
        st.caption("  ›  ".join(breadcrumb) + f"  ·  {snapshot.cycle} · Data as of {snapshot.as_of}")
        metric_rows = [
            (("Total WOs", result["total"]), ("Closed Complete", result["closed"]),
             ("Outstanding WOs", result["open"]), ("Completion", result["completion"])),
            (("Accepted", result["accepted"]), ("Work In Progress", result["wip"]),
             ("Unique stores", result["stores"]), ("Reporting assignees", frame["technician_key"].nunique())),
            (("Directors", frame["director"].replace("", pd.NA).nunique()),
             ("RSMs", frame["rsm"].replace("", pd.NA).nunique()),
             ("ASMs", result["named_asms"]), ("Technicians with eligible WOs", result["technicians"])),
        ]
        for row in metric_rows:
            slots = st.columns(4)
            for slot, (title, value) in zip(slots, row):
                shown = present(value, "completion") if title == "Completion" else f"{int(value):,}"
                slot.metric(title, shown)
        if pd.notna(result["completion"]):
            st.progress(float(min(max(result["completion"], 0), 1)), text=f"Overall completion · {result['completion']:.1%}")
        statuses = pd.DataFrame({"status": [metrics.CLOSED, metrics.ACCEPTED, metrics.WIP, "Other / unknown", metrics.CANCELLED],
                                 "count": result[["closed", "accepted", "wip", "unknown", "cancelled"]].tolist()})
        left, right = st.columns(2)
        with left:
            st.plotly_chart(px.pie(statuses[statuses["count"].gt(0)], names="status", values="count", hole=.58,
                                   title="Work order status", color="status",
                                   color_discrete_map={metrics.CLOSED: "#198754", metrics.ACCEPTED: "#e6a700",
                                                       metrics.WIP: "#3977c5", "Other / unknown": "#738197",
                                                       metrics.CANCELLED: "#a95745"}),
                               width="stretch")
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
                ranks = metrics.comparison(baseline, baseline, ["asm_key"], thresholds)
                names = baseline.drop_duplicates("asm_key").set_index("asm_key")["asm"]
                ranks["asm"] = ranks["asm_key"].map(names)
                dataframe(columns(ranks[ranks["asm_key"].eq(metrics.person_key(asm))],
                                  ["asm", "completion", "completion_rank", "workload", "workload_rank", "insight"]),
                          prefix + "ranks")
            benchmarks = metrics.totals(baseline)
            if pd.notna(result["workload"]) and pd.notna(benchmarks["workload"]) and pd.notna(result["completion"]) and pd.notna(benchmarks["completion"]):
                workload = result["workload"] / benchmarks["workload"]
                gap = result["completion"] - benchmarks["completion"]
                st.write(f"{metrics.insight(workload, gap, thresholds)}. Workload is {abs(workload - 1):.1%} {'above' if workload >= 1 else 'below'} "
                         f"the authorized benchmark and completion differs by {gap * 100:+.1f} points.")
        hierarchy_frame = filter_eq(filter_eq(baseline, "director", director), "rsm", rsm)
        heading("Director, RSM, and ASM performance")
        st.caption("Group percentages use work-order totals, so every completion rate is weighted by its own eligible WO count.")
        hierarchy_sort = choice(st, "Organizational summary order", ["Highest completion", "Most work orders", "Most open work"],
                                prefix + "hierarchy_sort")
        hierarchy_field = {"Highest completion": "completion", "Most work orders": "total", "Most open work": "open"}[hierarchy_sort]
        grand = hierarchy_rows(hierarchy_frame, [])
        if not grand.empty:
            grand = grand.iloc[0]
            slots = st.columns(5)
            for slot, title, value in zip(slots, ("Grand total", "Accepted", "Work In Progress", "Closed Complete", "Completion"),
                                           (grand["total"], grand["accepted"], grand["wip"], grand["closed"], grand["completion"])):
                slot.metric(title, present(value, "completion") if title == "Completion" else f"{int(value):,}")
        director_groups = hierarchy_rows(hierarchy_frame, ["director"])
        if director_groups.empty:
            st.info("No management hierarchy rows are available for these filters.")
        else:
            director_groups = director_groups.sort_values(hierarchy_field, ascending=False, na_position="last")
            # Keep Director groups visible on the Overview. Hiding the entire
            # hierarchy inside collapsed expanders made the organization-level
            # breakdown appear to be missing.
            director_summary = director_groups.rename(columns={
                "director": "Director", "total": "Total WOs Dispatched", "accepted": "Accepted WOs",
                "accepted_pct": "Accepted %", "wip": "Work In Progress", "wip_pct": "Work In Progress %",
                "closed": "Closed Complete", "closed_pct": "Closed Complete %", "completion": "Completion %",
                "named_asms": "ASMs",
            })
            dataframe(columns(director_summary, ["Director", "Accepted WOs", "Accepted %", "Work In Progress",
                                                  "Work In Progress %", "Closed Complete", "Closed Complete %",
                                                  "Total WOs Dispatched", "Completion %", "ASMs"]),
                      prefix + "director_overview")
            for director_row in director_groups.itertuples(index=False):
                director_name = getattr(director_row, "director") or "Director not listed"
                director_frame = hierarchy_frame[hierarchy_frame["director"].eq(getattr(director_row, "director"))]
                with st.container(border=True):
                    st.markdown(f"#### {director_name}")
                    director_metrics = st.columns(4)
                    for slot, title, value in zip(
                        director_metrics,
                        ("Total WOs", "Closed Complete", "Outstanding WOs", "Completion"),
                        (getattr(director_row, "total"), getattr(director_row, "closed"),
                         getattr(director_row, "open"), getattr(director_row, "completion")),
                    ):
                        shown = present(value, "completion") if title == "Completion" else f"{int(value):,}"
                        slot.metric(title, shown)
                    with st.expander(f"RSM and ASM breakdown · {director_name}"):
                        rsm_groups = hierarchy_rows(director_frame, ["rsm"]).sort_values(hierarchy_field, ascending=False, na_position="last")
                        for rsm_row in rsm_groups.itertuples(index=False):
                            rsm_name = getattr(rsm_row, "rsm") or "RSM not listed"
                            group_frame = director_frame[director_frame["rsm"].eq(getattr(rsm_row, "rsm"))]
                            with st.expander(f"{rsm_name} · {int(getattr(rsm_row, 'total')):,} WOs · {getattr(rsm_row, 'completion'):.1%} complete"):
                                asm_rows = hierarchy_rows(group_frame, ["asm_key"])
                                if asm_rows.empty:
                                    continue
                                asm_names = group_frame.drop_duplicates("asm_key").set_index("asm_key")["asm"]
                                asm_rows["ASM"] = asm_rows["asm_key"].map(asm_names).fillna("ASM not listed")
                                asm_rows = asm_rows.sort_values(hierarchy_field, ascending=False, na_position="last")
                                asm_rows = asm_rows.rename(columns={"accepted": "Accepted WOs", "accepted_pct": "Accepted %",
                                                                    "wip": "Work In Progress", "wip_pct": "Work In Progress %",
                                                                    "closed": "Closed Complete", "closed_pct": "Closed Complete %",
                                                                    "total": "Total WOs Dispatched"})
                                displayed = asm_rows[["ASM", "Accepted WOs", "Accepted %", "Work In Progress",
                                                      "Work In Progress %", "Closed Complete", "Closed Complete %",
                                                      "Total WOs Dispatched", "completion"]].rename(
                                    columns={"completion": "Completion %"})
                                dataframe(displayed, prefix + "hierarchy_" + metrics.person_key(director_name + rsm_name).replace(" ", "_"),
                                          highlight_asm=asm)
        team_leaderboard = metrics.technician_comparison(team, baseline, thresholds)
        team_leaderboard = team_leaderboard[team_leaderboard["completion"].notna()].sort_values("completion", ascending=False).head(20)
        if not team_leaderboard.empty:
            left, right = st.columns(2)
            ranked = team_leaderboard.sort_values("completion")
            ranked["completion_band"] = ranked["completion"].map(
                lambda value: completion_band(value, heat_green, heat_yellow, heat_orange))
            left.plotly_chart(px.bar(ranked, x="completion", y="technician", orientation="h", text=ranked["completion"].map(lambda value: f"{value:.1%}"),
                                     color="completion_band", color_discrete_map=COMPLETION_COLORS,
                                     labels={"completion": "WO completion", "technician": "Technician", "completion_band": "Completion band"}),
                               width="stretch", config={"displayModeBar": True, "scrollZoom": True})
            workload = team[team["staffing_contributor"]].groupby("technician", as_index=False).agg(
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
        st.caption("The three charts below show completion rate, assigned work-order volume, and scheduled-store progress. Use the graph toolbar to zoom or pan; increase Graph height to see more rows at once.")
        chart_height = st.slider("Graph height", min_value=500, max_value=1300, value=850, step=100,
                                 help="Taller graphs make technician labels and values easier to read. Plotly toolbar controls also support zoom and pan.",
                                 key=prefix + "team_chart_height")
        classification_summary = team.groupby("assignee_class", as_index=False).agg(
            assignees=("technician_key", "nunique"), total_wos=("wo", "nunique"),
            open_wos=("open", "sum"), stores=("store", "nunique"))
        with st.expander("Reporting assignee classifications"):
            st.caption("Employee roles are used when available. Unmatched names remain unverified until configured; the overall WO totals always retain every assignment.")
            dataframe(classification_summary, prefix + "assignee_classification_summary")
            st.caption("Set explicit name-to-role overrides in Import & Reports → Reporting configuration.")
        population_mode = choice(st, "Technician ranking population",
                                 ["Field and unverified assignees (exclude management-held)",
                                  "Verified field technicians only", "Include management-held assignments"],
                                 prefix + "technician_population")
        team_population = assignee_population(team, population_mode)
        benchmark_population = assignee_population(baseline, population_mode)
        table = metrics.technician_comparison(team_population, benchmark_population, thresholds)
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
        ranked = completion_leaderboard(table, heat_green, heat_yellow, heat_orange)
        if not ranked.empty:
            technician_order = ranked["technician"].tolist()
            st.subheader("Completion leaderboard")
            st.caption("Closed Complete WOs ÷ eligible WOs. Highest completion is at the top; lower completion is farther down. Bar length and label use the same completion value.")
            fig = px.bar(ranked, x="completion", y="technician", orientation="h",
                         color="completion_band", text=ranked["completion"].map(lambda value: f"{value:.1%}"),
                         category_orders={"technician": technician_order},
                         color_discrete_map=COMPLETION_COLORS,
                         labels={"completion": "Closed Complete / eligible WOs", "technician": "Technician", "completion_band": "Completion band"},
                         title="Completion by technician")
            fig.update_xaxes(tickformat=".0%", range=[0, 1])
            fig.update_yaxes(categoryorder="array", categoryarray=technician_order, autorange="reversed")
            fig.update_layout(height=chart_height, margin=dict(l=150, r=45, t=70, b=50))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": True, "scrollZoom": True})
        if not team.empty:
            workload = team_population[team_population["staffing_contributor"]].groupby("technician", as_index=False).agg(
                closed=("completed", "sum"), accepted=("accepted", "sum"), wip=("in_progress", "sum"))
            workload = workload.rename(columns={"closed": "Closed Complete", "accepted": "Accepted (open)",
                                                "wip": "Work In Progress"})
            stacked_work = workload.melt(id_vars="technician", var_name="work_status", value_name="work_orders")
            st.subheader("Work-order volume by technician")
            st.caption("Assigned eligible work orders, split by status. Accepted and Work In Progress are still open; bar segments are counts, not percentages.")
            workload_fig = px.bar(stacked_work, x="work_orders", y="technician", color="work_status", orientation="h",
                                  barmode="stack", title="Assigned work orders by current status", text="work_orders",
                                  category_orders={"work_status": ["Closed Complete", "Accepted (open)", "Work In Progress"]},
                                  color_discrete_map={"Closed Complete": "#198754", "Accepted (open)": "#e6a700",
                                                      "Work In Progress": "#3977c5"},
                                  labels={"technician": "Technician", "work_orders": "Work orders", "work_status": "Work-order status"})
            workload_fig.update_layout(height=chart_height, margin=dict(l=150, r=45, t=70, b=50),
                                       legend_title_text="Work-order status")
            st.plotly_chart(workload_fig, width="stretch", config={"displayModeBar": True, "scrollZoom": True})
        if not monthly.empty:
            store_counts = monthly.groupby("scheduled_technician", as_index=False)[
                ["fully_complete", "partial", "not_started", "in_progress", "no_data"]].sum()
            store_counts = store_counts.rename(columns={"scheduled_technician": "Technician",
                "fully_complete": "Fully complete", "partial": "Partially complete", "not_started": "Not started",
                "in_progress": "In progress, no closed WOs", "no_data": "Missing reporting data"})
            st.subheader("Scheduled-store progress by technician")
            st.caption("Scheduled stores only, grouped into mutually exclusive progress states. Missing reporting data is separate from 0% completion; unscheduled stores are not included.")
            stacked_stores = store_counts.melt(id_vars="Technician", var_name="store_state", value_name="stores")
            store_fig = px.bar(stacked_stores, x="stores", y="Technician", color="store_state", orientation="h", barmode="stack",
                               title="Scheduled stores by completion state", text="stores",
                               category_orders={"store_state": ["Fully complete", "Partially complete", "Not started",
                                                                 "In progress, no closed WOs", "Missing reporting data"]},
                               color_discrete_map={"Fully complete": "#198754", "Partially complete": "#9bcf9d",
                                                   "Not started": "#c83e4d", "In progress, no closed WOs": "#e67e22",
                                                   "Missing reporting data": "#8893a3"},
                               labels={"Technician": "Scheduled technician", "store_state": "Store status", "stores": "Scheduled stores"})
            store_fig.update_layout(height=chart_height, margin=dict(l=190, r=45, t=70, b=50),
                                    legend_title_text="Store status")
            st.plotly_chart(store_fig, width="stretch", config={"displayModeBar": True, "scrollZoom": True})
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
        grouping = {"ASM": ["asm_key"], "RSM": ["rsm"],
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
            visible_columns = ["technician", "primary_asm", "director", "rsm", *COMPARISON_COLUMNS,
                               "asm_relationships", "identity_review", "share_under_selection", "primary_tie"]
            chart_group = ["technician_key", "technician"]
        else:
            table = metrics.comparison(population, baseline, group, thresholds)
            if compare_by == "ASM":
                names = baseline.drop_duplicates("asm_key").set_index("asm_key")["asm"]
                table["asm"] = table["asm_key"].map(names)
                relationships = (baseline[["asm_key", "director", "rsm"]].drop_duplicates()
                                 .groupby("asm_key").size())
                table["management_group_count"] = table["asm_key"].map(relationships).fillna(0).astype(int)
                table["identity_review"] = table["management_group_count"].gt(1).map(
                    {True: "Listed in multiple Director/RSM groups", False: ""}
                )
                visible_columns = ["asm", "management_group_count", "identity_review", *COMPARISON_COLUMNS]
                chart_group = ["asm"]
            else:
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
        charts(table, chart_group, metrics.totals(baseline), prefix + "chart", heat_green, heat_yellow, heat_orange,
               highlight if compare_by == "ASM" else None)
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
        mode = choice(st, "Heatmap mode", ["Scheduled Work Order Completion %", "Fully Completed Store %",
                                            "Reported Work Order Completion by Release Month"], prefix + "heatmap")
        if mode == "Reported Work Order Completion by Release Month":
            st.caption("Uses each reported technician, store, and Month Dispatched field. This view shows released work by month; it does not represent the PMT schedule month.")
            release_frame = filter_eq(team, "technician", technician)
            release_monthly = schedule.released_monthly_progress(release_frame, cycle)
            reported_people = sorted(set(release_frame.loc[release_frame["is_person"], "technician"].dropna()), key=str.casefold)
            matrix = released_heatmap_matrix(release_monthly, cycle, reported_people)
            if matrix.empty:
                st.info("No reported work orders match this scope.")
            else:
                subset = list(matrix.columns[1:])
                display_matrix = matrix.rename(columns={"Technician": "Technician"})
                colors = display_matrix[subset].map(lambda value: heat_color(value, heat_green, heat_yellow, heat_orange))
                display_matrix[subset] = display_matrix[subset].map(lambda value: value if isinstance(value, str) else f"{value:.0%}")
                st.dataframe(display_matrix.style.apply(lambda _: colors, subset=subset, axis=None), hide_index=True)
            st.subheader("Released work by technician, month, and store")
            st.caption("Choose a reported technician and release month to see the actual stores and work orders behind a heatmap cell.")
            release_tech = choice(st, "Reported technician", [ALL, *reported_people], prefix + "release_tech")
            release_month_options = sorted(release_monthly["release_month"].dropna().unique()) if not release_monthly.empty else []
            if release_tech != ALL and release_month_options:
                release_month = choice(st, "Release month", release_month_options, prefix + "release_month")
                details = release_frame[
                    release_frame["technician"].eq(release_tech)
                    & release_frame["dispatched"].map(lambda value: schedule.release_month(value, cycle)).eq(release_month)
                ]
                summary = release_monthly[(release_monthly["technician"].eq(release_tech))
                                          & release_monthly["release_month"].eq(release_month)]
                if not summary.empty:
                    metrics_row = summary.iloc[0]
                    for slot, title, value in zip(st.columns(5), ("Assigned WOs", "Completed WOs", "Open WOs", "Stores", "Completion"),
                                                  (metrics_row["total"], metrics_row["closed"], metrics_row["open"],
                                                   metrics_row["stores"], metrics_row["completion"])):
                        slot.metric(title, present(value, "completion") if title == "Completion" else f"{int(value):,}")
                dataframe(columns(details, ["store", *metrics.DETAIL_COLUMNS]), prefix + "released_month_orders")
            elif release_tech != ALL:
                st.info("No valid Month Dispatched value is available for this technician in the selected cycle.")
        else:
            st.caption("The schedule source is read-only. All reported technicians, operational PMT owners, and scheduled technicians are represented; technicians without schedule rows are labeled.")
            matrix = heatmap_matrix(monthly, cycle, "completion" if mode.startswith("Scheduled") else "store_completion",
                                    technicians=applicable_pmts)
            if matrix.empty:
                st.info("No scheduled stores match the chosen scope.")
            else:
                subset = list(matrix.columns[1:])
                display_matrix = matrix.rename(columns={"scheduled_technician": "Technician"})
                colors = display_matrix[subset].map(lambda value: heat_color(value, heat_green, heat_yellow, heat_orange))
                display_matrix[subset] = display_matrix[subset].map(lambda value: value if isinstance(value, str) else f"{value:.0%}")
                styled = display_matrix.style.apply(lambda _: colors, subset=subset, axis=None)
                st.dataframe(styled, hide_index=True)
        heading("Monthly store totals")
        dataframe(monthly_display(monthly), prefix + "monthly")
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
        heading("Stores by technician and scheduled month")
        st.caption("Pick a technician, month, and progress state to see the exact store numbers. A scheduled store is not counted complete until its eligible work orders are closed.")
        if not progress.empty:
            store_filter = st.columns(3)
            store_tech = choice(store_filter[0], "Scheduled technician", options(progress, "scheduled_technician"),
                                prefix + "month_store_tech")
            store_months = sorted(progress["scheduled_month"].dropna().unique())
            store_month = choice(store_filter[1], "Scheduled month", store_months, prefix + "month_store_month")
            state_labels = {"Fully complete": schedule.COMPLETE, "Partially complete": schedule.PARTIAL,
                            "Not started": schedule.NOT_STARTED, "In progress — no closed WOs": schedule.STARTED,
                            "Missing reporting data": schedule.MISSING}
            state_label = choice(store_filter[2], "Store status", ["All statuses", *state_labels], prefix + "month_store_state")
            month_stores = progress[progress["scheduled_month"].eq(store_month)]
            month_stores = filter_eq(month_stores, "scheduled_technician", store_tech)
            if state_label != "All statuses":
                month_stores = month_stores[month_stores["completion_status"].eq(state_labels[state_label])]
            counts = progress[progress["scheduled_month"].eq(store_month)]
            counts = filter_eq(counts, "scheduled_technician", store_tech)
            summary_states = [
                ("100% complete", counts["completion_status"].eq(schedule.COMPLETE).sum()),
                ("Partial", counts["completion_status"].eq(schedule.PARTIAL).sum()),
                ("Not started", counts["completion_status"].eq(schedule.NOT_STARTED).sum()),
                ("In progress", counts["completion_status"].eq(schedule.STARTED).sum()),
                ("Missing data", counts["completion_status"].eq(schedule.MISSING).sum()),
            ]
            for slot, (title, value) in zip(st.columns(5), summary_states):
                slot.metric(title, f"{int(value):,}")
            dataframe(columns(month_stores, SCHEDULE_DETAIL), prefix + "month_store_details")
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
        with st.expander("All Reported Store Progress · independent of schedule coverage"):
            st.caption("Includes each reported technician/store combination in the selected reporting population, including stores absent from the selected PMT schedule.")
            reported_progress = schedule.reported_store_progress(team, operational_team, regional_plan,
                                                                  config.get("aliases"))
            for slot, title, value in zip(st.columns(4), ("Reported stores", "Reported technician/store pairs",
                                                            "Stores matched to schedule", "Assignment discrepancies"),
                                           (reported_progress["store"].nunique(),
                                            len(reported_progress),
                                            reported_progress["scheduled_month"].notna().sum(),
                                            reported_progress["assignment_mismatch"].sum())):
                slot.metric(title, f"{int(value):,}")
            if not reported_progress.empty:
                reported_summary = reported_progress.drop_duplicates("store").groupby(
                    "completion_status", as_index=False
                ).agg(stores=("store", "nunique"))
                st.plotly_chart(px.bar(reported_summary, x="completion_status", y="stores", text="stores",
                                       color="completion_status", color_discrete_map={
                                           schedule.COMPLETE: "#19674b", schedule.PARTIAL: "#82bd8e",
                                           schedule.NOT_STARTED: "#d95d5d", schedule.STARTED: "#e6a52c",
                                           schedule.MISSING: "#8893a3"},
                                       labels={"completion_status": "Store status", "stores": "Stores"}),
                                   width="stretch")
                reported_display = reported_progress.rename(columns={
                    "reported_technician": "Reported technician", "current_pmt": "Current PMT",
                    "scheduled_technician": "Scheduled technician", "scheduled_month": "Scheduled month",
                    "total": "Whole-store WOs", "eligible": "Eligible WOs", "closed": "Completed WOs",
                    "open": "Remaining WOs", "completion": "Completion %", "completion_status": "Status",
                    "assignment_mismatch": "Assignment mismatch",
                })
                dataframe(reported_display, prefix + "all_reported_store_progress")
        with st.expander("Unscheduled stores with work orders"):
            dataframe(metrics.aggregate(frame[~frame["store"].isin(plan_store_ids)], ["technician", "store"]), prefix + "unscheduled")
        store_lookup(baseline, operational, selected, snapshot, prefix + "schedule_")

    elif section == "Incomplete Stores & Work Orders":
        heading("Incomplete Stores & Work Orders")
        scoped_totals = metrics.totals(team)
        st.caption(
            f"Outstanding WO count uses distinct work-order numbers. For this selected reporting scope, "
            f"{int(scoped_totals['eligible']):,} eligible WOs = {int(scoped_totals['closed']):,} done "
            f"(Closed Complete) + {int(scoped_totals['open']):,} still to do "
            f"(Accepted {int(scoped_totals['accepted']):,} + Work In Progress {int(scoped_totals['wip']):,}). "
            f"Cancelled ({int(scoped_totals['cancelled']):,}) and other/unrecognized statuses "
            f"({int(scoped_totals['unknown']):,}) are excluded from that equation."
        )
        incomplete_population = choice(st, "Incomplete work population", ["Scheduled PMT stores", "All reported stores"],
                                       prefix + "incomplete_population")
        if incomplete_population == "Scheduled PMT stores":
            selected = progress_filters(progress, snapshot.as_of, prefix + "incomplete_", incomplete=True)
        else:
            selected = schedule.reported_store_progress(team, operational_team, regional_plan)
            selected["scheduled_technician"] = selected["current_pmt"].where(
                selected["current_pmt"].ne(""), selected["reported_technician"]
            )
            selected["ambiguous_schedule"] = False
            status_filter = choice(st, "Reported store status",
                                   [ALL, schedule.COMPLETE, schedule.PARTIAL, schedule.STARTED,
                                    schedule.NOT_STARTED, schedule.MISSING, "Overdue incomplete"],
                                   prefix + "reported_status")
            technician_filter = choice(st, "Reported technician / PMT",
                                       options(selected, "scheduled_technician"), prefix + "reported_tech")
            selected = filter_eq(selected, "scheduled_technician", technician_filter)
            if status_filter == "Overdue incomplete":
                selected = selected[selected["open"].gt(0) & selected["scheduled_month"].lt(as_of_month)]
            elif status_filter != ALL:
                selected = selected[selected["completion_status"].eq(status_filter)]
            if incomplete_population == "All reported stores":
                selected = selected[~selected["completion_status"].eq(schedule.COMPLETE)]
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
        if incomplete_population == "All reported stores":
            display_columns = ["scheduled_technician", "reported_technician", "scheduled_month", "store",
                               "total", "eligible", "closed", "open", "cancelled", "unknown", "completion",
                               "completion_status", "assignment_mismatch", "outstanding_equipment"]
        else:
            display_columns = [*SCHEDULE_DETAIL, "outstanding_equipment"]
        dataframe(columns(selected, display_columns), prefix + "incomplete_table")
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
        population_totals = metrics.totals(population)
        st.caption(
            f"In this population: {int(population_totals['closed']):,} done + "
            f"{int(population_totals['open']):,} still to do = {int(population_totals['eligible']):,} eligible WOs. "
            f"Cancelled ({int(population_totals['cancelled']):,}) and unrecognized-status "
            f"({int(population_totals['unknown']):,}) WOs are excluded from the completion percentage."
        )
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
                    styles = shown[numeric_cols].map(lambda value: heat_color(value, heat_green, heat_yellow, heat_orange))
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
                ranks = ["asm_key"]
                older_ranks = metrics.comparison(previous, previous, ranks, thresholds)
                current_ranks = metrics.comparison(frame, frame, ranks, thresholds)
                rank_columns = ranks + ["completion_rank", "workload_rank", "completion", "total"]
                dataframe(older_ranks[rank_columns].merge(current_ranks[rank_columns], on=ranks, suffixes=("_previous", "_current")), prefix + "rank_change")
        reference_panel(engine, actor, cycle, prefix)
        with st.expander("Assignment reconciliation"):
            dataframe(schedule.reference_discrepancies(frame, refs), prefix + "reconcile")
        methodology(engine, baseline, config, thresholds, prefix)
        regional_progress = schedule.scheduled_progress(regional_plan, baseline[baseline["store"].isin(regional_plan["store"])], config.get("aliases"))
        render_exports(frame, baseline, progress, regional_progress, snapshot, thresholds, config, prefix, source_name)
        with st.expander("Help and application build"):
            st.caption("Equipment Reporting keeps uploaded snapshots in the authorized PostgreSQL workspace. Schedule references are read-only and do not alter operational PMT schedules.")
            st.code(f"Field Planner build: {build_identifier()}")
