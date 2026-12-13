from datetime import date, datetime, timedelta
import io
import re

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Reports", layout="wide")

from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import select

from src.database import active_employees, log_action, safe_query, session_scope, teams
from src.geo_coverage import geographic_coverage_summary
from src.imports import normalize_columns
from src import pm_weekly_import, report_builder
from src.pm_weekly_import import normalize_pm_columns, pm_default_column, read_pm_upload
from src.report_builder import REPORT_GUIDE, REPORT_ORDER, REPORT_PURPOSES, TEMPLATES, WORK_GROUPS, date_range_for, formatted_excel_bytes, report_filename
from src.manager_rollup import manager_rollup_dataframe, manager_rollup_query, manager_rollup_totals
from src.models import PMCompletionReportRow
from src.pdf_reports import fit_pdf_dataframe, fit_pdf_table
from src.utils import apply_theme, effective_rollup_user_id, ensure_database_or_stop, is_all_managed_view, page_header, sidebar_nav


apply_theme()
from src.utils import legacy_page_available
sidebar_nav(__file__)
from src.utils import module_available
from src.hybrid_modules import MODULES, REPORT_MODULES, WORK_MODULES

availability = {key: module_available(key) for key in MODULES}
ensure_database_or_stop()

def step_header(number, title, text):
    st.markdown(
        f"""
        <div style="border-left:7px solid #2563eb;background:#f8fbff;border-radius:8px;
        padding:0.55rem 0.75rem;margin-bottom:0.65rem;">
        <div style="font-weight:850;color:#0f172a;">STEP {number} - {title}</div>
        <div style="color:#475569;font-size:0.95rem;">{text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def run_query(sql, params=None, rollup=False):
    if rollup:
        return manager_rollup_query(effective_rollup_user_id(), sql, params=params)
    return safe_query(sql, params=params)


def csv_bytes(df):
    return df.to_csv(index=False).encode("utf-8")


def pdf_report_bytes(report):
    result = report_builder.pdf_report_bytes(report)
    log_action("analysis report exported", "reports", description=report["title"])
    return result


def import_pm_report(df, report_week):
    employees = active_employees()
    with session_scope() as session:
        summary = pm_weekly_import.import_pm_report(session, df, report_week, employees)
    log_action("pm completion report imported", "pm_completion_report_rows", description=str(summary))
    return summary


def build_report(report_type, start, end, rollup=False, filters=None):
    return report_builder.build_report(
        report_type, start, end, rollup=rollup, filters=filters, query=run_query, availability=availability,
        generated_by=st.session_state.get("user_email") or st.session_state.get("username", ""),
        scope=st.session_state.get("active_account_label", "My Workspace"),
        manager_data=lambda: manager_rollup_dataframe(effective_rollup_user_id(), include_self=False),
    )


page_header("Reports", "Analysis reports for performance, workload, problems, follow-ups, schedules, and manager updates.")
st.info("Other pages export records. The Reports page explains what the records mean and creates shareable PDF/Excel reports.")

with st.container(border=True):
    st.subheader("PM Work Order Analytics")
    st.caption("Upload daily work-order exports, compare changes between uploads, and review PM technician activity, cancellations, categories, and duration flags.")
    if legacy_page_available("pages/19_PM_Work_Order_Analytics.py"):
        st.page_link("pages/19_PM_Work_Order_Analytics.py", label="Open PM Work Order Analytics")

with st.expander("Upload Weekly PM Report", expanded=False):
    st.caption("This keeps the existing PM completion import flow. Imported rows feed the PM Completion report.")
    week_end = st.date_input("Week ending", value=date.today(), key="pm_report_week")
    upload = st.file_uploader("Upload weekly PM report", type=["xlsx", "csv"], key="pm_report_upload")
    if upload:
        incoming = read_pm_upload(upload)
        normalized = normalize_pm_columns(incoming)
        useful = [col for col in ["technician", "employee_number", "work_order_number", "store_number", "category", "status", "date_opened", "completed_date", "days_open", "notes"] if col in normalized.columns]
        c1, c2, c3 = st.columns(3)
        c1.metric("Rows in File", len(normalized))
        c2.metric("Useful Columns Found", len(useful))
        c3.metric("Active Employees", len(active_employees()))
        st.dataframe(normalized[useful].head(50) if useful else normalized.head(50), use_container_width=True, hide_index=True)
        original_columns = incoming.columns.tolist()
        mapping_options = [""] + original_columns
        cols = st.columns(3)
        mapping_targets = [
            ("technician", "Technician"), ("work_order_number", "Work Order #"), ("store_number", "Store #"),
            ("category", "Category / Description"), ("status", "Status"), ("days_open", "Days Open"),
            ("date_opened", "Date Opened"), ("completed_date", "Completed Date"), ("notes", "Notes"),
        ]
        selected_mapping = {}
        for index, (target, label) in enumerate(mapping_targets):
            default = pm_default_column(original_columns, target)
            selected_mapping[target] = cols[index % 3].selectbox(label, mapping_options, index=mapping_options.index(default) if default in mapping_options else 0, key=f"pm_map_{target}")
        if st.button("Import PM Report", type="primary"):
            mapped = normalized.copy()
            for target, source in selected_mapping.items():
                if source:
                    mapped[target] = incoming[source]
            st.session_state["pm_report_import_summary"] = import_pm_report(mapped, week_end)
            st.rerun()
    if st.session_state.get("pm_report_import_summary"):
        summary = st.session_state["pm_report_import_summary"]
        st.subheader("Last PM Import")
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Rows in Company File", int(summary.get("rows_in_upload", 0)))
        s2.metric("Rows Kept for Your Team", int(summary.get("matched", 0)))
        s3.metric("Created", int(summary.get("created", 0)))
        s4.metric("Updated", int(summary.get("updated", 0)))
        if summary.get("errors"):
            st.error("Import needs attention.")
            st.write(summary["errors"])
        else:
            st.success("PM import completed.")

with st.container(border=True):
    report_types = [name for name in REPORT_ORDER if name not in REPORT_MODULES or module_available(REPORT_MODULES[name])]
    step_header(1, "Choose Report Type", "Pick the decision-focused report you want to generate.")
    t1, t2 = st.columns([0.35, 0.65])
    with t1:
        with st.container(height=260, border=True):
            template = st.radio(
                "Report template",
                ["Custom"] + [key for key, option in TEMPLATES.items() if option[0] in report_types],
                key="report_template_choice",
            )
    default_report, default_range = TEMPLATES.get(template, ("Executive Summary", "This Week"))
    report_type = t2.selectbox("Report type", report_types, index=report_types.index(default_report))
    guide = REPORT_GUIDE.get(report_type, {})
    with t2.container(border=True):
        st.markdown(f"**What it answers:** {guide.get('answers', REPORT_PURPOSES[report_type])}")
        st.markdown(f"**When to use it:** {guide.get('use', REPORT_PURPOSES[report_type])}")
        st.markdown(f"**What you get:** {guide.get('includes', 'Summary, findings, action items, and detail tables.')}")
        if template != "Custom":
            st.caption(f"Template selected: {template}. Suggested date range: {default_range}.")
    generated = st.session_state.get("generated_analysis_report")
    if generated and (generated.get("title") != report_type or st.session_state.get("report_modules") != availability):
        st.session_state.pop("generated_analysis_report", None)

with st.container(border=True):
    step_header(2, "Choose Scope", "Choose which workspace, team, employee, work group, or city this report covers.")
    rollup_available = st.session_state.get("account_role") in ("Manager", "Admin")
    scope_options = ["My Workspace"] + (["All Managed Users"] if rollup_available else [])
    scope = st.selectbox("Scope", scope_options, index=1 if is_all_managed_view() and "All Managed Users" in scope_options else 0)
    rollup = scope == "All Managed Users"
    if report_type == "Manager Roll-Up" and rollup_available:
        scope = "All Managed Users"
        rollup = True
        st.info("Manager Roll-Up reports always use All Managed Users so claimed users and nested claimed users are included.")
    employees = report_builder.employees_df(rollup=rollup, query=run_query)
    team_data = teams(active_only=False)
    stores = report_builder.stores_df(rollup=rollup, query=run_query)
    c1, c2, c3, c4 = st.columns(4)
    work_group = c1.selectbox("Work group", [group for group in WORK_GROUPS if availability.get(WORK_MODULES.get(group), True)])
    employee_options = ["All"] + sorted([value for value in employees.get("full_name", pd.Series(dtype=str)).dropna().astype(str).unique().tolist() if value])
    team_options = ["All"] + sorted([value for value in team_data.get("team_name", pd.Series(dtype=str)).dropna().astype(str).unique().tolist() if value])
    city_options = ["All"] + sorted([value for value in stores.get("city", pd.Series(dtype=str)).fillna("").astype(str).unique().tolist() if value.strip()])
    employee_filter = c2.selectbox("Employee", employee_options)
    team_filter = c3.selectbox("Team", team_options)
    city_filter = c4.selectbox("City / Area", city_options)

with st.container(border=True):
    step_header(3, "Choose Date Range", "Pick the report period. Data Quality uses current records but still accepts a generated date range.")
    range_options = ["Today", "This Week", "Last Week", "This Month", "Last Month", "This Quarter", "Year to Date", "Custom Date Range"]
    range_label = st.selectbox("Date range", range_options, index=range_options.index(default_range) if default_range in range_options else 1)
    if range_label == "Custom Date Range":
        d1, d2 = st.columns(2)
        start = d1.date_input("Start", value=date.today() - timedelta(days=30))
        end = d2.date_input("End", value=date.today())
    else:
        start, end = date_range_for(range_label)
        st.caption(f"Selected range: {start} to {end}")

with st.container(border=True):
    step_header(4, "Choose Filters", "Only relevant filters are applied to the generated report.")
    f1, f2, f3 = st.columns(3)
    status_filter = f1.selectbox("Status", ["All", "Open", "Scheduled", "Completed", "Needs Rescheduled", "Rain Delay", "Not Completed", "Cancelled", "Skipped"])
    priority_filter = f2.selectbox("Priority", ["All", "Critical", "High", "Medium", "Low"])
    exceptions_only = f3.checkbox("Exceptions only", value=report_type in ("Exception / Problem Report", "Data Quality"))

with st.container(border=True):
    step_header(5, "Generate Report", "Validate inputs and generate the selected analysis report.")
    missing = []
    if report_type == "Individual Performance" and employee_filter == "All":
        missing.append("Select an employee for the Individual Performance report.")
    if start > end:
        missing.append("Start date must be before or equal to end date.")
    for item in missing:
        st.warning(item)
    if st.button("Generate Report", type="primary", disabled=bool(missing)):
        st.session_state["report_modules"] = availability
        st.session_state["generated_analysis_report"] = build_report(
            report_type,
            start,
            end,
            rollup=rollup,
            filters={
                "work_group": work_group,
                "employee": employee_filter,
                "team": team_filter,
                "city": city_filter,
                "status": status_filter,
                "priority": priority_filter,
                "exceptions_only": exceptions_only,
            },
        )
        st.rerun()

report = st.session_state.get("generated_analysis_report")
if report:
    with st.container(border=True):
        step_header(6, "Review Report", "Review summary cards, key findings, action items, charts, and report tables.")
        st.subheader(report["title"])
        st.caption(f"{report['purpose']} Scope: {report['scope']} | Date range: {report['date_range']} | Generated {report['generated_at']}")
        summary_items = list(report["summary"].items())
        for start_index in range(0, len(summary_items), 4):
            cols = st.columns(4)
            for col, (label, value) in zip(cols, summary_items[start_index:start_index + 4]):
                col.metric(label, value)
        k1, k2 = st.columns(2)
        with k1:
            st.subheader("Key Insights")
            for insight in report["insights"]:
                st.info(insight)
        with k2:
            st.subheader("Recommended Follow-Up")
            for action in report["actions"]:
                st.warning(action)
        chart_candidates = {name: df for name, df in report["tables"].items() if isinstance(df, pd.DataFrame) and not df.empty and "Count" in df.columns}
        if chart_candidates:
            chart_name = next(iter(chart_candidates))
            chart_df = chart_candidates[chart_name]
            x_col = chart_df.columns[0]
            color_col = chart_df.columns[1] if len(chart_df.columns) > 2 else None
            fig = px.bar(chart_df, x=x_col, y="Count", color=color_col, title=chart_name, barmode="group")
            fig.update_layout(barmode="group")
            st.plotly_chart(fig, use_container_width=True)
        for name, df in report["tables"].items():
            if isinstance(df, pd.DataFrame):
                with st.expander(name, expanded=name in ("Missing Coordinates", "Unassigned Stores", "Overdue Follow-Ups", "Schedule Detail")):
                    if df.empty:
                        st.info("No records matched this section.")
                    else:
                        st.dataframe(df.head(500), use_container_width=True, hide_index=True)

    with st.container(border=True):
        step_header(7, "Export PDF / Excel", "Download a polished PDF for sharing or a structured Excel workbook for deeper review.")
        e1, e2, e3 = st.columns(3)
        e1.download_button(
            "Export to PDF",
            data=pdf_report_bytes(report),
            file_name=report_filename(report, "pdf"),
            mime="application/pdf",
        )
        e2.download_button(
            "Export to Excel",
            data=formatted_excel_bytes(report),
            file_name=report_filename(report, "xlsx"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        first_table = next((df for df in report["tables"].values() if isinstance(df, pd.DataFrame) and not df.empty), pd.DataFrame())
        e3.download_button("Export Detail CSV", data=csv_bytes(first_table), file_name=report_filename(report, "csv"), mime="text/csv", disabled=first_table.empty)
