from datetime import date
from html import escape

import streamlit as st


st.set_page_config(
    page_title="Dashboard",
    page_icon="calendar",
    layout="wide",
)

import plotly.express as px

from src.pmt_carryover_ui import render_dashboard_carryover
from src.dashboard_schedule import (
    LATEST_UNSCHEDULED_SQL, PMT_READINESS_SQL, PM_SUMMARY_SQL, PM_TECH_SQL,
)
from src.database import apply_automatic_schedule_completion, dashboard_counts, get_database_status, init_db, log_action, safe_query, session_scope, show_database_setup, teams
from src.exports import download_table
from src.maps import render_plain_table
from src.manager_rollup import manager_rollup_dataframe, manager_rollup_totals
from src.models import ScheduleItem
from src.dashboard_details import dashboard_health, dashboard_today, dashboard_followups, dashboard_progress
from src.utils import apply_theme, effective_rollup_user_id, is_all_managed_view, metric_help_card, page_header, require_login, sidebar_nav
from src.weather import weather_alerts
apply_theme()

if not require_login():
    st.stop()

sidebar_nav(__file__)
from src.utils import available_tabs, legacy_page_available, module_available
from src.hybrid_modules import metric_module

status = get_database_status()
if not status["configured"]:
    show_database_setup()
    st.stop()

if not status["connected"]:
    st.error("The database URL is configured, but the app could not connect.")
    st.code(status["error"] or "Unknown connection error")
    st.info("Check that PostgreSQL is running and that DATABASE_URL is correct.")
    st.stop()

init_db()
apply_automatic_schedule_completion()

if is_all_managed_view():
    page_header(
        "Dashboard",
        "Manager roll-up view across the people and areas assigned under this account.",
        actions=[("How This App Works", "pages/15_Help_How_It_Works.py")],
    )
    st.info("Viewing Data For: All Managed Users. Use the sidebar Viewing Workspace dropdown to switch to My Workspace or one managed user's workspace.")
    rollup_df = manager_rollup_dataframe(effective_rollup_user_id())
    if rollup_df.empty:
        st.warning("No managed areas are assigned to this manager account yet. Ask an admin to assign employees or managers under this account, or claim users from Employees > User Accounts.")
        if legacy_page_available("pages/2_Employees.py"):
            st.page_link("pages/2_Employees.py", label="Open Employees")
        st.stop()

    totals = manager_rollup_totals(rollup_df)
    metric_rows = [
        [
            ("Active Stores", totals["Active Stores"], "pages/3_Stores.py", "Open Stores"),
            ("Deferred WOs Available", totals["Deferred WOs Available"], "pages/8_Deferred_Work_Orders.py", "Open WOs"),
            ("Active Employees", totals["Active Employees"], "pages/2_Employees.py", "Open Employees"),
            ("Employees Off Today", totals["Employees Off Today"], "pages/6_Call_Off_PTO.py", "Open PTO"),
            ("Open Follow-Ups", totals["Open Follow-Ups"], "pages/7_Follow_Ups.py", "Open Follow-Ups"),
            ("Overdue Follow-Ups", totals["Overdue Follow-Ups"], "pages/7_Follow_Ups.py", "Open Follow-Ups"),
            ("Schedule Health Issues", totals["Schedule Problems"], "pages/12_View_Schedule.py", "Review Issues"),
        ],
    ]
    for row in metric_rows:
        row = [card for card in row if legacy_page_available(card[2])]
        if not row:
            continue
        cols = st.columns(len(row))
        for col, (label, value, target, action) in zip(cols, row):
            if label in {"Open Follow-Ups", "Overdue Follow-Ups", "Schedule Health Issues", "Employees Off Today"}:
                explanations = {
                    "Open Follow-Ups": "Follow-up records that are not Completed or Cancelled. These still need action or monitoring.",
                    "Overdue Follow-Ups": "Open follow-ups with a due date before today. These are the highest-priority follow-up cleanup items.",
                    "Schedule Health Issues": "Combined count of schedule/store setup problems such as duplicates, inactive scheduled stores, missing coordinates, or unassigned stores.",
                    "Employees Off Today": "Attendance records showing employees unavailable today. This can explain schedule delays or call-offs.",
                }
                with col:
                    metric_help_card(label, value, explanations[label])
            else:
                col.metric(label, value)
            col.page_link(target, label=action)

    if module_available("BET Scheduler"):
        st.subheader("Brand Enhancement")
        be1, be2, be3 = st.columns(3)
        be1.metric("Scheduled Today", totals.get("Brand Scheduled Today", 0))
        if legacy_page_available("pages/12_View_Schedule.py"):
            be1.page_link("pages/12_View_Schedule.py", label="View Brand Today")
        be2.metric("Completed This Week", totals.get("Brand Completed This Week", 0))
        if legacy_page_available("pages/12_View_Schedule.py"):
            be2.page_link("pages/12_View_Schedule.py", label="View Brand Completed")
        with be3:
            metric_help_card("Delayed / Needs Rescheduled", totals.get("Brand Delayed", 0), "Brand Enhancement items with exception statuses such as Needs Rescheduled, Rescheduled, Rain Delay, Not Completed, Skipped, or Cancelled.")

    if module_available("Calibration"):
        st.subheader("Calibration")
        cal1, cal2, cal3 = st.columns(3)
        cal1.metric("Scheduled Today", totals.get("Calibration Scheduled Today", 0))
        if legacy_page_available("pages/12_View_Schedule.py"):
            cal1.page_link("pages/12_View_Schedule.py", label="View Calibration Today")
        cal2.metric("Completed This Week", totals.get("Calibration Completed This Week", 0))
        if legacy_page_available("pages/12_View_Schedule.py"):
            cal2.page_link("pages/12_View_Schedule.py", label="View Calibration Completed")
        with cal3:
            metric_help_card("Delayed / Needs Rescheduled", totals.get("Calibration Delayed", 0), "Calibration items with exception statuses such as Needs Rescheduled, Rescheduled, Rain Delay, Not Completed, Skipped, or Cancelled.")

    if module_available("PMT Monthly Scheduler"):
        st.subheader("PMT Monthly Progress")
        pm1, pm2, pm3, pm4 = st.columns(4)
        pm1.metric("Scheduled This Month", totals.get("PMT Scheduled This Month", 0))
        if legacy_page_available("pages/12_View_Schedule.py"):
            pm1.page_link("pages/12_View_Schedule.py", label="View PMT Schedule")
        with pm2:
            metric_help_card("Carryover Stores", totals.get("PMT Carryover Stores", 0), "PMT schedule items in the current month marked Not Completed, Needs Rescheduled, Rescheduled, Rain Delay, or Skipped. These are the items that carried over into the next cycle.")
        with pm3:
            metric_help_card("Stores Not Scheduled", totals.get("PMT Stores Not Scheduled", 0), "Assigned PMT stores that did not fit into the selected/latest PMT schedule period because capacity was too low.")
        with pm4:
            metric_help_card("Overdue Stores", totals.get("PMT Overdue Stores", 0), "PMT backlog stores marked Overdue or missed for multiple cycles. These need review before the next rotation.")

    st.subheader("Work Group Readiness")
    wg1, wg2, wg3, wg4 = st.columns(4)
    wg1.metric("Brand Open Scheduled", totals["Brand Scheduled"])
    wg2.metric("PMT Open Scheduled", totals["PMT Scheduled"])
    wg3.metric("Calibration Open Scheduled", totals["Calibration Scheduled"])
    with wg4:
        metric_help_card("Missing Coordinates", totals["Missing Coordinates"], "Active stores without latitude/longitude. These cannot map or route correctly until fixed.")
    st.caption(f"Store setup issues not counted as schedule problems: {totals.get('Unassigned Stores', 0)} unassigned active stores.")

    st.subheader("Assignment And Schedule Readiness")
    ar1, ar2, ar3, ar4, ar5 = st.columns(5)
    with ar1:
        metric_help_card("Duplicate Open Schedule Items", totals.get("Duplicate Open Schedule Items", 0), "Open schedule records where the same person/team has the same store and date more than once.")
    with ar2:
        metric_help_card("Paused Schedules", totals.get("Paused Schedules", 0), "Published schedules currently paused. Paused work may explain remaining or delayed counts.")
    with ar3:
        metric_help_card("PMTs Missing Home", totals.get("PMTs Missing Home", 0), "Active PMTs with assigned stores but no usable home/base coordinates for routing.")
    with ar4:
        metric_help_card("PMTs With Zero Stores", totals.get("PMTs With Zero Stores", 0), "Active PMTs who have no PMT stores assigned. This usually means a new or unbalanced technician needs review.")
    with ar5:
        metric_help_card("Calibration Zero Stores", totals.get("Calibration Techs With Zero Stores", 0), "Active Calibration technicians who have no Calibration stores assigned.")

    st.subheader("Managed Area Breakdown")
    breakdown_cols = [
        "Managed Area",
        "Active Stores",
        "Brand Scheduled Today",
        "Brand Completed This Week",
        "Calibration Scheduled Today",
        "Calibration Completed This Week",
        "Brand Delayed",
        "Calibration Delayed",
        "PMT Scheduled This Month",
        "PMT Carryover Stores",
        "PMT Stores Not Scheduled",
        "PMT Overdue Stores",
        "Open Follow-Ups",
        "Overdue Follow-Ups",
        "Employees Off Today",
        "Needs Rescheduled",
        "Unassigned Stores",
        "Schedule Problems",
        "Duplicate Open Schedule Items",
        "Paused Schedules",
        "PMTs Missing Home",
        "PMTs With Zero Stores",
        "Calibration Techs With Zero Stores",
        "Database Status",
    ]
    breakdown_cols = [key for key in breakdown_cols if not metric_module(key) or module_available(metric_module(key))]
    st.dataframe(
        rollup_df.sort_values("Active Stores", ascending=False)[breakdown_cols],
        use_container_width=True,
        hide_index=True,
    )
    st.caption("All Managed Users totals come from each managed user's workspace. Select My Workspace or a specific user in the sidebar to work in that workspace directly.")
    st.stop()

page_header(
    "Dashboard",
    "Daily operating picture for schedules, attendance, follow-ups, and deferred work.",
    actions=[("How This App Works", "pages/15_Help_How_It_Works.py")],
)
st.markdown(
    """
    <style>
    .dashboard-action-strip {
        background: linear-gradient(90deg, #dbeafe, #dcfce7 35%, #ffedd5 70%, #fee2e2);
        border: 1px solid #c7d7ea;
        border-radius: 8px;
        padding: 0.8rem 1rem;
        margin: 0.25rem 0 1rem 0;
        color: #102a43;
        font-weight: 700;
    }
    div[data-testid="stPageLink"] {
        margin-top: 0.55rem;
        margin-bottom: 0.75rem;
    }
    div[data-testid="stPageLink"] a {
        min-height: 40px;
        height: auto;
        white-space: normal;
        line-height: 1.2;
        align-items: center;
    }
    .asm-metric-card {
        margin-bottom: 0.55rem;
    }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] {
        margin-top: 0;
        margin-bottom: 0;
    }
    </style>
    <div class="dashboard-action-strip">Use the buttons under each number to jump directly to the records behind it.</div>
    """,
    unsafe_allow_html=True,
)

from src.bet_service_dashboard import render_bet_service_dashboard
if module_available("Brand Enhancement"):
    render_bet_service_dashboard()

today = date.today()


def dashboard_metric_card(label, value, explanation, border_color="#1d4ed8"):
    st.markdown(
        f"""
        <div class="asm-metric-card" title="{escape(str(explanation))}" style="border-top-color:{escape(str(border_color))};">
            <div class="asm-metric-label">{escape(str(label))}</div>
            <div class="asm-metric-value">{escape(str(value))}</div>
            <div class="asm-metric-caption">Hover for how this is calculated.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_count_text(status_counts):
    parts = [f"{status}: {count}" for status, count in status_counts.items() if int(count or 0) > 0]
    return "; ".join(parts) if parts else "No exceptions recorded in this schedule week."


counts = dashboard_counts()
current_month_start = date(today.year, today.month, 1)
next_month_start = date(today.year + (1 if today.month == 12 else 0), 1 if today.month == 12 else today.month + 1, 1)

daily_row = counts["activity"]["counts"]
services = counts["activity"]["services"]
brand_week_status = services["bet"]["statuses"]
calibration_week_status = services["calibration"]["statuses"]
deferred_week_status = services["deferred"]["statuses"]
brand_week_label = services["bet"]["dates"]
calibration_week_label = services["calibration"]["dates"]
deferred_week_label = services["deferred"]["dates"]

st.subheader("Today's Scheduled Work")
today_cols = iter(st.columns(max(1, sum(module_available(key) for key in ['BET Scheduler', 'Calibration', 'BET Scheduler', 'Calibration']))))
if module_available("BET Scheduler"):
    card = next(today_cols)
    card.metric("Brand Enhancement Scheduled Today", int(daily_row.get("brand_today", 0) or 0))
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="View Brand Today")
if module_available("Calibration"):
    card = next(today_cols)
    card.metric("Calibration Scheduled Today", int(daily_row.get("calibration_today", 0) or 0))
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="View Calibration Today")
if module_available("BET Scheduler"):
    card = next(today_cols)
    with card:
        metric_help_card(
            "Brand Delayed / Needs Rescheduled",
            int(daily_row.get("brand_delayed", 0) or 0),
            "All Brand Enhancement schedule items with exception statuses, rain-delay flags, or active rows pushed from their original date.",
        )
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="Review Brand Issues")
if module_available("Calibration"):
    card = next(today_cols)
    with card:
        metric_help_card(
            "Calibration Delayed / Needs Rescheduled",
            int(daily_row.get("calibration_delayed", 0) or 0),
            "All Calibration schedule items with exception statuses, rain-delay flags, or active rows pushed from their original date.",
        )
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="Review Calibration Issues")

st.subheader("Weekly Completion")
brand_completed_week = int(daily_row.get("brand_completed_week", 0) or 0)
calibration_completed_week = int(daily_row.get("calibration_completed_week", 0) or 0)
deferred_wo_week = int(daily_row.get("deferred_wo_week", 0) or 0)
week_cols = iter(st.columns(max(1, sum(module_available(key) for key in ['BET Scheduler', 'Calibration', 'Deferred Work Orders']))))
if module_available("BET Scheduler"):
    card = next(week_cols)
    with card:
        dashboard_metric_card(
            "Brand Enhancement Completed This Week",
            brand_completed_week,
            f"Counts Brand Enhancement schedule items on these included schedule work dates: {brand_week_label}. Only saved work days are counted. Older schedules without saved work days default to Monday-Friday. Weekly Brand status breakdown: {status_count_text(brand_week_status)}",
            "#1d4ed8",
        )
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="View Brand Completed")
if module_available("Calibration"):
    card = next(week_cols)
    with card:
        dashboard_metric_card(
            "Calibration Completed This Week",
            calibration_completed_week,
            f"Counts Calibration schedule items on these included schedule work dates: {calibration_week_label}. Only saved work days are counted. Older schedules without saved work days default to Monday-Friday. Weekly Calibration status breakdown: {status_count_text(calibration_week_status)}",
            "#ea580c",
        )
    if legacy_page_available("pages/12_View_Schedule.py"):
        card.page_link("pages/12_View_Schedule.py", label="View Calibration Completed")
if module_available("Deferred Work Orders"):
    card = next(week_cols)
    with card:
        dashboard_metric_card(
            "Deferred WOs Scheduled This Week",
            deferred_wo_week,
            f"Counts Deferred Work Order schedule items that are not Cancelled or Skipped on these included schedule work dates: {deferred_week_label}. Only saved work days are counted. Older schedules without saved work days default to Monday-Friday. Weekly Deferred WO status breakdown: {status_count_text(deferred_week_status)}",
            "#7c3aed",
        )
    if legacy_page_available("pages/8_Deferred_Work_Orders.py"):
        card.page_link("pages/8_Deferred_Work_Orders.py", label="View Scheduled Deferred WOs")
st.caption("Hover over a weekly card to see the date range, statuses counted, and whether saved schedule work days, rain delays, call-offs, pushed work, or other exceptions are affecting the number.")

if module_available("PMT Monthly Scheduler"):
    pmt_month = safe_query(
        """
            select
                count(*) as scheduled_this_month,
                sum(case when status = 'Completed' then 1 else 0 end) as completed_this_month,
                sum(case when status in ('Not Completed','Needs Rescheduled','Rescheduled','Rain Delay','Skipped') then 1 else 0 end) as not_completed_this_month,
                sum(case when status in ('Needs Rescheduled','Rescheduled','Rain Delay','Not Completed','Skipped','Cancelled') then 1 else 0 end) as exceptions_this_month,
                count(distinct employee_id) as technicians_this_month
        from schedule_items
        where work_type = 'PMT'
          and schedule_date >= :month_start
          and schedule_date < :next_month
        """,
        {"month_start": current_month_start, "next_month": next_month_start},
    )
    pmt_row = pmt_month.iloc[0] if not pmt_month.empty else {}
    pmt_scheduled = int(pmt_row.get("scheduled_this_month", 0) or 0)
    pmt_not_completed = int(pmt_row.get("not_completed_this_month", 0) or 0)

    pmt_backlog = safe_query(
        """
        select
            sum(case when status in ('Carryover','Not Completed','Skipped') then 1 else 0 end) as carryover_stores,
            sum(case when status = 'Not Scheduled' then 1 else 0 end) as not_scheduled_stores,
            sum(case when status = 'Overdue' or coalesce(cycles_missed, 0) >= 2 then 1 else 0 end) as overdue_stores
        from pmt_schedule_backlog
        where status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped')
        """
    )
    pmt_backlog_row = pmt_backlog.iloc[0] if not pmt_backlog.empty else {}
    pmt_not_scheduled = int(pmt_backlog_row.get("not_scheduled_stores", 0) or 0)
    pmt_overdue = int(pmt_backlog_row.get("overdue_stores", 0) or 0)
    pmt_latest_not_scheduled = safe_query(
        LATEST_UNSCHEDULED_SQL
    )
    if not pmt_latest_not_scheduled.empty:
        pmt_not_scheduled = max(pmt_not_scheduled, int(pmt_latest_not_scheduled.iloc[0].get("not_scheduled_stores", 0) or 0))

    st.subheader("PMT Monthly Progress")
    pmt_cols = st.columns(4)
    pmt_cols[0].metric("PMT Scheduled This Month", pmt_scheduled)
    pmt_cols[0].page_link("pages/13_PMT_Monthly_Scheduler.py", label="Open PMT Scheduler")
    with pmt_cols[1]:
        metric_help_card(
            "Carryover Stores",
            pmt_not_completed,
            "PMT schedule items in the current month marked Not Completed, Needs Rescheduled, Rescheduled, Rain Delay, or Skipped. These are the items that carried over into the next cycle.",
        )
    with pmt_cols[2]:
        metric_help_card(
            "Stores Not Scheduled",
            pmt_not_scheduled,
            "Assigned PMT stores that did not fit into the latest selected PMT schedule period. This usually means monthly target/capacity was lower than the assigned workload.",
        )
    with pmt_cols[3]:
        metric_help_card(
            "Overdue Stores",
            pmt_overdue,
            "PMT backlog stores marked Overdue or missed for multiple cycles. These need review before the next rotation.",
        )

ops_labels = [
    ("Active Stores", counts["active_stores"], "pages/3_Stores.py", "Manage Stores"),
    ("Deferred WOs Available", counts["deferred_available"], "pages/8_Deferred_Work_Orders.py", "Manage WOs"),
    ("Active Employees", counts["active_employees"], "pages/2_Employees.py", "Manage Employees"),
    ("Employees Off Today", counts["off_today"], "pages/6_Call_Off_PTO.py", "Manage PTO"),
    ("Open Follow-Ups", counts["open_followups"], "pages/7_Follow_Ups.py", "Manage Follow-Ups"),
    ("Overdue Follow-Ups", counts["overdue_followups"], "pages/7_Follow_Ups.py", "Manage Follow-Ups"),
]
ops_labels = [card for card in ops_labels if legacy_page_available(card[2])]
if ops_labels:
    st.subheader("Operations Snapshot")
for pos in range(0, len(ops_labels), 3):
    row = ops_labels[pos:pos+3]
    cols = st.columns(len(row))
    for col, (label, value, target, action) in zip(cols, row):
        col.metric(label, value)
        col.page_link(target, label=action)

(weekend_or_holiday, duplicate_scheduled, inactive_scheduled, missing_coordinates,
 unassigned_stores, brand_balance, brand_gap, largest_team, smallest_team) = dashboard_health(safe_query, today)

health_items = [
    ("Holiday / Weekend Work", len(weekend_or_holiday), "Move these dates or confirm they are intentional.", "pages/5_Scheduler.py", weekend_or_holiday),
    ("Duplicate Open Schedule Items", len(duplicate_scheduled), "A store appears more than once on open schedules.", "pages/5_Scheduler.py", duplicate_scheduled),
    ("Inactive Stores Still Scheduled", len(inactive_scheduled), "These stores are inactive but still on a schedule.", "pages/5_Scheduler.py", inactive_scheduled),
    ("Stores Missing Map Coordinates", len(missing_coordinates), "These stores cannot route correctly until lat/long is fixed.", "pages/3_Stores.py", missing_coordinates),
    ("Stores With No Assignment", len(unassigned_stores), "These stores are not assigned to any work group.", "pages/4_Map_Center.py", unassigned_stores),
]
health_problem_count = sum(count for _, count, _, _, _ in health_items)
st.subheader("Schedule Health Check")
hc1, hc2, hc3, hc4 = st.columns(4)
with hc1:
    metric_help_card("Things to Review", health_problem_count, "Combined count of schedule/store setup issues found below. Use the simple fix list to see each issue.")
with hc2:
    metric_help_card("Holiday / Weekend", len(weekend_or_holiday), "Schedule items falling on a weekend or company holiday. These may need review if they were not intentional.", "#ea580c")
with hc3:
    metric_help_card("Duplicates", len(duplicate_scheduled), "Open schedule rows where the same store/person/team/date appears more than once. Deferred WOs at the same store are not counted here.")
with hc4:
    metric_help_card("Missing Coordinates", len(missing_coordinates), "Active scheduled stores missing latitude/longitude. These cannot route or map correctly until fixed.")
if health_problem_count == 0 and brand_gap <= 40:
    st.success("No obvious schedule or store setup problems found.")
else:
    st.warning("The app found a few things worth checking before you build or publish schedules.")
    with st.expander("Show simple fix list", expanded=True):
        for label, count, help_text, target, detail_df in health_items:
            if count:
                c1, c2, c3 = st.columns([0.35, 0.45, 0.20])
                with c1:
                    metric_help_card(label, count, help_text)
                c2.write(help_text)
                if legacy_page_available(target):
                    c3.page_link(target, label="Fix")
                st.dataframe(detail_df.head(50), use_container_width=True, hide_index=True)
        if brand_gap > 40 and largest_team is not None and smallest_team is not None:
            c1, c2, c3 = st.columns([0.35, 0.45, 0.20])
            with c1:
                metric_help_card("Brand Team Gap", brand_gap, "Difference between the Brand Enhancement team with the most stores and the team with the fewest stores.")
            c2.write(f"{largest_team['team']} has {int(largest_team['stores'])}; {smallest_team['team']} has {int(smallest_team['stores'])}.")
            if legacy_page_available("pages/4_Map_Center.py"):
                c3.page_link("pages/4_Map_Center.py", label="Balance")
            st.dataframe(brand_balance, use_container_width=True, hide_index=True)

if module_available("Weather"):
    brand_teams = teams()
    brand_teams = brand_teams[brand_teams["team_type"].isin(["Brand Enhancement", "Other"])] if not brand_teams.empty else brand_teams
    weather_risk, weather_errors = weather_alerts(brand_teams, today)
    st.subheader("Brand Enhancement Weather Alerts")
    if weather_errors:
        st.caption("Weather service was unavailable for at least one area.")
    if weather_risk.empty:
        st.success("No major Brand Enhancement weather concerns found for the next 7 days.")
    else:
        severe_count = int((weather_risk["Weather Alert"] == "Severe Weather Watch").sum())
        high_count = int((weather_risk["Weather Alert"] == "High Rain Chance").sum())
        medium_count = int((weather_risk["Weather Alert"] == "Medium Rain Chance").sum())
        w1, w2, w3, w4 = st.columns([0.20, 0.20, 0.20, 0.40])
        with w1:
            metric_help_card("Severe Watch", severe_count, "Weather forecast rows flagged as severe weather watch for Brand Enhancement areas.")
        with w2:
            metric_help_card("High Rain Chance", high_count, "Weather forecast rows with high rain probability that may affect Brand Enhancement work.", "#ea580c")
        with w3:
            metric_help_card("Medium Rain Chance", medium_count, "Weather forecast rows with medium rain probability to monitor.", "#ea580c")
        if legacy_page_available("pages/16_Weather.py"):
            w4.page_link("pages/16_Weather.py", label="Open Weather")
        st.warning("Weather may affect Brand Enhancement work this week. Rain timeframes show the forecasted windows to monitor.")
        st.dataframe(weather_risk.head(20), use_container_width=True, hide_index=True)

pmt_status = safe_query(
    PMT_READINESS_SQL,
    {"month_start": current_month_start, "next_month": next_month_start},
)
if module_available("PMT Monthly Scheduler") and not pmt_status.empty:
    row = pmt_status.iloc[0]
    st.subheader("PMT Readiness")
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Active PMT Runs", int(row["active_runs"] or 0))
    with p2:
        metric_help_card("PMTs Missing Home", int(row["pmts_missing_home"] or 0), "Active PMTs with assigned stores but no home/base coordinates. Routing cannot calculate correctly until fixed.")
    with p3:
        metric_help_card("Stores Missing Coordinates", int(row["pmt_stores_missing_coordinates"] or 0), "Assigned PMT stores without latitude/longitude. These cannot be routed correctly.")
    with p4:
        metric_help_card("Unscheduled PMT Stores", int(row["unscheduled_pmt_stores"] or 0), "Assigned PMT stores that do not appear on any PMT schedule item yet.")
    if legacy_page_available("pages/13_PMT_Monthly_Scheduler.py"):
        st.page_link("pages/13_PMT_Monthly_Scheduler.py", label="Open PMT Monthly Scheduler")
    if module_available("Carryover & Backlog"):
        render_dashboard_carryover()

latest_pm_week = safe_query("select max(report_week) as report_week from pm_completion_report_rows")
if module_available("Report generation") and not latest_pm_week.empty and latest_pm_week.iloc[0]["report_week"]:
    pm_week = latest_pm_week.iloc[0]["report_week"]
    pm_summary = safe_query(
        PM_SUMMARY_SQL,
        {"report_week": pm_week},
    )
    pm_tech = safe_query(
        PM_TECH_SQL,
        {"report_week": pm_week},
    )
    if not pm_summary.empty:
        row = pm_summary.iloc[0]
        assigned = int(row["assigned"] or 0)
        completed = int(row["completed"] or 0)
        open_wos = int(row["open_wos"] or 0)
        completion_rate = round((completed / assigned) * 100, 1) if assigned else 0
        st.subheader("PM Completion Snapshot")
        p1, p2, p3, p4, p5 = st.columns(5)
        p1.metric("Week", pm_week)
        p2.metric("Completed", completed)
        p3.metric("Open WOs", open_wos)
        p4.metric("Completion %", f"{completion_rate}%")
        p5.metric("Avg Days Open", round(float(row["avg_days_open"] or 0), 1))
        if not pm_tech.empty:
            most_behind = pm_tech.iloc[0]
            st.caption(f"Most open right now: {most_behind['technician_name']} with {int(most_behind['open_wos'] or 0)} open WOs.")
        if legacy_page_available("pages/9_Reports.py"):
            st.page_link("pages/9_Reports.py", label="Open PM Completion Dashboard")

today_schedule, week_schedule, deferred_week_schedule, off_today = dashboard_today(safe_query, today)

open_followups, overdue, needs_rescheduled = dashboard_followups(safe_query, today)

deferred, progress = dashboard_progress(safe_query, today)

tab1, tab2, tab3 = available_tabs(["Today", "Follow-Ups", "Progress"], [None, "Follow-Ups", None])
with tab1:
    if module_available("View Schedule"):
        st.subheader("Today's Schedule")
        render_plain_table(today_schedule)
        if not today_schedule.empty:
            delete_today_id = st.selectbox(
                "Delete scheduled item",
                today_schedule["id"].tolist(),
                format_func=lambda x: f"#{x} - Store {today_schedule.set_index('id').loc[x, 'store_number']} on {today}",
            )
            if st.button("Delete Selected Scheduled Item", type="secondary"):
                with session_scope() as session:
                    item = session.get(ScheduleItem, int(delete_today_id))
                    if item:
                        session.delete(item)
                log_action("schedule item deleted from dashboard", "schedule_items", int(delete_today_id), f"Deleted item scheduled for {today}")
                st.success("Scheduled item deleted.")
                st.rerun()
        st.subheader("This Week's Schedule")
        render_plain_table(week_schedule)
    if module_available("Deferred Work Orders"):
        st.subheader("Deferred WOs Scheduled This Week")
        if deferred_week_schedule.empty:
            st.caption("No deferred work orders are scheduled this week.")
        else:
            st.caption("Use this to see when normal Brand Enhancement work was pushed because deferred work was added to the schedule.")
            render_plain_table(deferred_week_schedule)
    if module_available("Call-Off & PTO"):
        st.subheader("Employees Off Today")
        render_plain_table(off_today)

if tab2 is not None:
    with tab2:
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Open Follow-Ups")
            render_plain_table(open_followups)
        with c2:
            st.subheader("Overdue Follow-Ups")
            render_plain_table(overdue)
        st.subheader("Needs Rescheduled Stores")
        render_plain_table(needs_rescheduled)

with tab3:
    if not progress.empty:
        st.plotly_chart(px.bar(progress, x="team", y="count", color="status", barmode="stack"), use_container_width=True)
    if module_available("Deferred Work Orders"):
        st.subheader("Available Deferred Work Orders")
        render_plain_table(deferred)
        download_table(deferred, "available_deferred_work_orders")
