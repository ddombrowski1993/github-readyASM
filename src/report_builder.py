"""Shared report definitions, calculations, and file generation."""
from datetime import date, datetime, timedelta
import io
import re
from xml.sax.saxutils import escape

import pandas as pd
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from src.geo_coverage import geographic_coverage_summary
from src.manager_rollup import manager_rollup_totals, unmappable_stores
from src.pdf_reports import ReportDetails, fit_pdf_table


REPORT_ORDER = [
    "Executive Summary",
    "Exception / Problem Report",
    "Individual Performance",
    "Team Performance",
    "Schedule Completion",
    "PM Completion",
    "Follow-Up Report",
    "Deferred Work Order Report",
    "Workload / Store Assignment",
    "Geographic Coverage Report",
    "Weather Impact",
    "Data Quality",
    "Manager Roll-Up",
]


REPORT_PURPOSES = {
    "Executive Summary": "Use this report to prepare a high-level leadership update.",
    "Exception / Problem Report": "Use this report to find what needs attention now.",
    "Individual Performance": "Use this report to review one employee's workload, completion, open work, and issues.",
    "Team Performance": "Use this report to compare workload and completion across teams or employees.",
    "Schedule Completion": "Use this report to analyze scheduled work performance instead of just viewing a schedule.",
    "PM Completion": "Use this report to analyze uploaded PM completion data, aging, categories, and technician pace.",
    "Follow-Up Report": "Use this report to identify overdue follow-ups and high-priority tasks.",
    "Deferred Work Order Report": "Use this report to analyze deferred WOs by status, priority, owner, due date, and aging.",
    "Workload / Store Assignment": "Use this report to find workload balance gaps and missing assignment layers.",
    "Geographic Coverage Report": "Use this report to compare how many square miles each team or technician covers and who likely has more drive time.",
    "Weather Impact": "Use this report to review Brand Enhancement schedule risk from weather flags and rain delays.",
    "Data Quality": "Use this report to find missing or bad data before it breaks scheduling.",
    "Manager Roll-Up": "Use this report to compare managed user workspaces and identify areas that need support.",
}


REPORT_GUIDE = {
    "Executive Summary": {
        "answers": "What is the overall health of my operation right now?",
        "use": "Best for a quick leadership update or weekly check-in.",
        "includes": "Totals, open issues, completed work, overdue items, and recommended follow-ups.",
    },
    "Exception / Problem Report": {
        "answers": "What needs attention first?",
        "use": "Use when you want a punch list of blockers, overdue work, missing data, and problem records.",
        "includes": "Missing coordinates, unassigned stores, overdue follow-ups, deferred WOs, and schedule exceptions.",
    },
    "Individual Performance": {
        "answers": "How is one person doing?",
        "use": "Use for a one-on-one review or to understand an employee's workload and completion.",
        "includes": "Assigned work, completed work, open follow-ups, schedule items, and exceptions for one employee.",
    },
    "Team Performance": {
        "answers": "Which teams are overloaded or falling behind?",
        "use": "Use when comparing areas, crews, or technicians against each other.",
        "includes": "Workload by team, schedule status, completion counts, deferred work, and team-level detail.",
    },
    "Schedule Completion": {
        "answers": "Did scheduled work actually get done?",
        "use": "Use after a week or cycle to review completed, missed, delayed, or rescheduled stops.",
        "includes": "Completion rate, not completed work, schedule detail, and status breakdowns.",
    },
    "PM Completion": {
        "answers": "What does the uploaded PM completion report say?",
        "use": "Use after uploading the weekly PM report from the company file.",
        "includes": "PM rows matched to your team, aging, categories, technician counts, and open/completed status.",
    },
    "Follow-Up Report": {
        "answers": "Which follow-ups are open, overdue, or high priority?",
        "use": "Use to manage calls, vendor issues, store problems, and internal tasks.",
        "includes": "Follow-up aging, priority, status, assigned person, due dates, and detail rows.",
    },
    "Deferred Work Order Report": {
        "answers": "What deferred work is still open and who owns it?",
        "use": "Use to review deferred WOs by type, priority, due date, team, and completion status.",
        "includes": "Open/completed deferred WOs, overdue items, priority groups, team ownership, and detail rows.",
    },
    "Workload / Store Assignment": {
        "answers": "Are stores assigned correctly and evenly?",
        "use": "Use after importing stores or assignments to find gaps and workload imbalance.",
        "includes": "Assigned/unassigned stores, workload by Brand/PMT/Calibration, and missing assignment layers.",
    },
    "Geographic Coverage Report": {
        "answers": "Who has the largest territory or drive-time risk?",
        "use": "Use when balancing areas or reviewing whether assignments are geographically reasonable.",
        "includes": "Approximate coverage square miles, assigned stores, and geographic spread by team or technician.",
    },
    "Weather Impact": {
        "answers": "Which scheduled work is at risk because of weather?",
        "use": "Use before or during a Brand Enhancement schedule week.",
        "includes": "Weather risk, rain delays, impacted schedule items, and area/team weather context.",
    },
    "Data Quality": {
        "answers": "What bad or missing data could break scheduling and maps?",
        "use": "Use before scheduling, after imports, or when maps/assignments look wrong.",
        "includes": "Missing coordinates, missing assignments, invalid records, inactive/mismatched data, and cleanup items.",
    },
    "Manager Roll-Up": {
        "answers": "How are all managed workspaces doing?",
        "use": "Use as a manager/admin to compare claimed users and spot which workspace needs help.",
        "includes": "Counts by managed user, stores, schedules, follow-ups, deferred WOs, and problem summaries.",
    },
}


TEMPLATES = {
    "Leadership Weekly Summary": ("Executive Summary", "This Week"),
    "My Open Issues": ("Exception / Problem Report", "This Week"),
    "Team Performance Review": ("Team Performance", "This Month"),
    "PM Weekly Completion": ("PM Completion", "This Week"),
    "Follow-Up Aging Report": ("Follow-Up Report", "This Month"),
    "Deferred WO Aging Report": ("Deferred Work Order Report", "This Month"),
    "Data Cleanup Report": ("Data Quality", "Year to Date"),
    "Manager Roll-Up Summary": ("Manager Roll-Up", "This Month"),
    "Schedule Health Report": ("Schedule Completion", "This Week"),
    "Geographic Coverage": ("Geographic Coverage Report", "This Month"),
    "Weather Risk Report": ("Weather Impact", "This Week"),
}


WORK_GROUPS = ["All Work Groups", "Brand Enhancement", "PMT", "Calibration", "Follow-Ups", "Deferred Work Orders"]


def date_before_today(series, today=None):
    if series is None:
        return pd.Series(dtype=bool)
    today_ts = pd.Timestamp(today or date.today()).normalize()
    values = pd.to_datetime(series, errors="coerce").dt.normalize()
    return values.notna() & (values < today_ts)


def date_range_for(label):
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    if label == "Today":
        return today, today
    if label == "This Week":
        return week_start, week_start + timedelta(days=6)
    if label == "Last Week":
        start = week_start - timedelta(days=7)
        return start, start + timedelta(days=6)
    if label == "This Month":
        start = date(today.year, today.month, 1)
        next_month = date(today.year + (today.month == 12), 1 if today.month == 12 else today.month + 1, 1)
        return start, next_month - timedelta(days=1)
    if label == "Last Month":
        first_this = date(today.year, today.month, 1)
        last_prev = first_this - timedelta(days=1)
        return date(last_prev.year, last_prev.month, 1), last_prev
    if label == "This Quarter":
        quarter_month = ((today.month - 1) // 3) * 3 + 1
        start = date(today.year, quarter_month, 1)
        end_month = quarter_month + 2
        next_month = date(today.year + (end_month == 12), 1 if end_month == 12 else end_month + 1, 1)
        return start, next_month - timedelta(days=1)
    if label == "Year to Date":
        return date(today.year, 1, 1), today
    return today, today


def safe_sheet_name(name):
    clean = re.sub(r"[\[\]\:\*\?\/\\]", " ", str(name))[:31].strip()
    return clean or "Report"


def formatted_excel_bytes(report):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        summary_rows = [{"Metric": key, "Value": value} for key, value in report["summary"].items()]
        summary_df = pd.DataFrame(summary_rows)
        summary_df.to_excel(writer, index=False, sheet_name="Summary")
        pd.DataFrame({"Key Findings": report["insights"] or ["No key findings."]}).to_excel(writer, index=False, sheet_name="Key Findings")
        pd.DataFrame({"Action Items": report["actions"] or ["No action items."]}).to_excel(writer, index=False, sheet_name="Actions")
        for name, df in report["tables"].items():
            table_df = df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()
            table_df.to_excel(writer, index=False, sheet_name=safe_sheet_name(name))
        workbook = writer.book
        from openpyxl.styles import Font, PatternFill
        header_font = Font(bold=True)
        header_fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
        for sheet in workbook.worksheets:
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                cell.font = header_font
                cell.fill = header_fill
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
            for column_cells in sheet.columns:
                values = [str(cell.value or "") for cell in column_cells]
                width = min(max(max(len(value) for value in values) + 2, 12), 42)
                sheet.column_dimensions[column_cells[0].column_letter].width = width
    return buffer.getvalue()


def pdf_report_bytes(report):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(letter), rightMargin=32, leftMargin=32, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    h2 = ParagraphStyle("ReportH2", parent=styles["Heading2"], spaceBefore=10, spaceAfter=6, keepWithNext=True)
    normal = styles["Normal"]
    story = [
        Paragraph("Field Planner", title_style),
        Paragraph(escape(report["title"]), h2),
        Paragraph(escape(f"Scope: {report['scope']} | Date Range: {report['date_range']} | Generated: {report['generated_at']} | By: {report['generated_by']}"), normal),
        Spacer(1, 10),
        Paragraph(escape(report["purpose"]), normal),
        Spacer(1, 10),
        Paragraph("Summary", h2),
    ]
    summary_rows = [["Metric", "Value"]] + [[key, str(value)] for key, value in report["summary"].items()]
    summary_table = fit_pdf_table(summary_rows, doc.width, font_size=8)
    story.extend([summary_table, Spacer(1, 10), Paragraph("Key Findings", h2)])
    for item in report["insights"] or ["No key findings."]:
        story.append(Paragraph(escape(f"- {item}"), normal))
    story.extend([Spacer(1, 8), Paragraph("Recommended Follow-Up Actions", h2)])
    for item in report["actions"] or ["No action items."]:
        story.append(Paragraph(escape(f"- {item}"), normal))
    for name, df in report["tables"].items():
        if not isinstance(df, pd.DataFrame) or df.empty:
            continue
        if report["title"] == "Manager Roll-Up" and "Roll-Up Manager" in df.columns:
            for manager_name, manager_df in df.groupby("Roll-Up Manager", dropna=False):
                story.extend([Spacer(1, 10), Paragraph(escape(f"{name} - {manager_name}"), h2)])
                story.append(ReportDetails(manager_df, doc.width))
        else:
            story.extend([Spacer(1, 10), Paragraph(escape(name), h2)])
            story.append(ReportDetails(df, doc.width))
    doc.build(story)
    return buffer.getvalue()


def pm_rows(rollup=False, *, query, report_week=None):
    clause = "where report_week = :report_week" if report_week else ""
    return query(
        f"""
        select report_week, technician_name, employee_id, work_order_number, store_number,
               category, status, raw_status, date_opened, completed_date, days_open, notes
        from pm_completion_report_rows
        {clause}
        order by report_week desc, technician_name, work_order_number
        """,
        params={"report_week": report_week} if report_week else None,
        rollup=rollup,
    )


def pmt_backlog_df(rollup=False, *, query, current_only=False):
    from src.schedule_views import current_schedule_condition

    return query(
        f"""
        select e.full_name as technician, s.store_number, s.city, b.status, b.reason,
               b.cycles_missed, b.priority_score, b.last_scheduled_month, b.last_completed_date,
               b.cycle_start, b.cycle_end, b.notes
        from pmt_schedule_backlog b
        left join employees e on e.id = b.employee_id
        left join stores s on s.id = b.store_id
        where b.status in ('Not Scheduled','Not Completed','Carryover','Overdue','Skipped')
        {current_schedule_condition("b") if current_only else ""}
        order by e.full_name, b.priority_score desc, b.cycles_missed desc, s.store_number
        """,
        rollup=rollup,
    )


def schedule_df(start, end, rollup=False, *, query, current_only=False):
    from src.schedule_views import CURRENT_SCHEDULE

    return query(
        f"""
        select si.schedule_date, si.sequence_number, coalesce(t.team_name,'') as team_name,
               coalesce(e.full_name,'') as employee, s.store_number, s.city, s.address,
               si.work_type, si.status, si.weather_notes, si.completion_notes
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        left join teams t on t.id = si.team_id
        where si.schedule_date between :start and :end
        {CURRENT_SCHEDULE if current_only else ""}
        order by si.schedule_date, si.work_type, t.team_name, e.full_name, si.sequence_number
        """,
        {"start": start, "end": end},
        rollup=rollup,
    )


def stores_df(rollup=False, *, query):
    return query(
        """
        select s.id, s.store_number, s.store_name, s.address, s.city, s.state, s.zip, s.latitude, s.longitude,
               bt.team_name as brand_team, pt.team_name as pmt_team, ct.team_name as calibration_team,
               p.full_name as pmt_technician, b.full_name as brand_technician, c.full_name as calibration_technician,
               s.store_status, s.priority, s.active
        from stores s
        left join teams bt on bt.id = s.assigned_brand_team_id
        left join teams pt on pt.id = s.assigned_pmt_team_id
        left join teams ct on ct.id = s.assigned_calibration_team_id
        left join employees p on p.id = s.assigned_pmt_employee_id
        left join employees b on b.id = s.assigned_brand_employee_id
        left join employees c on c.id = s.assigned_calibration_employee_id
        where s.active = true
        order by s.store_number
        """,
        rollup=rollup,
    )


def employees_df(rollup=False, *, query):
    return query(
        """
        select e.id, e.full_name, e.employee_number, e.role, t.team_name, e.phone, e.email,
               e.home_address, e.home_city, e.home_state, e.home_zip, e.home_latitude, e.home_longitude,
               e.monthly_pmt_store_target, e.active
        from employees e
        left join teams t on t.id = e.team_id
        order by e.active desc, e.full_name
        """,
        rollup=rollup,
    )


def followups_df(start=None, end=None, rollup=False, *, query, individual_id=None):
    date_filter = "and coalesce(f.due_date, f.next_followup_date, f.date_opened) between :start and :end" if start and end else ""
    params = {"start": start, "end": end}
    if individual_id is not None:
        date_filter += " and f.assigned_employee_id = :individual_id"
        params["individual_id"] = individual_id
    return query(
        f"""
        select f.id, f.priority, f.category, f.vendor, f.status, f.issue_title, f.date_opened,
               f.next_followup_date, f.due_date, f.completed_date, coalesce(e.full_name, f.related_person, '') as assigned_to,
               s.store_number, s.city
        from followups f
        left join stores s on s.id = f.store_id
        left join employees e on e.id = f.assigned_employee_id
        where 1=1 {date_filter}
        order by (f.due_date is null), f.due_date, f.priority
        """,
        params,
        rollup=rollup,
    )


def deferred_df(start=None, end=None, rollup=False, *, query, individual_id=None, current_only=False):
    date_filter = "and coalesce(d.completed_date, d.due_date, d.date_created) between :start and :end" if start and end else ""
    type_select = "'Other' as work_order_type" if rollup else "coalesce(d.work_order_type, 'Other') as work_order_type"
    if rollup and current_only:
        # Some older PostgreSQL workspaces predate the type column.
        type_select = "coalesce(nullif(trim(to_jsonb(d)->>'work_order_type'), ''), 'Other') as work_order_type"
    completed_team_select = "'' as completed_team" if rollup else "ct.team_name as completed_team"
    completed_team_join = "" if rollup else "left join teams ct on ct.id = d.completed_team_id"
    params = {"start": start, "end": end}
    if individual_id is not None:
        date_filter += " and d.assigned_employee_id = :individual_id"
        params["individual_id"] = individual_id
    return query(
        f"""
        select d.id, d.work_order_number, d.title, {type_select},
               d.priority, d.status, d.date_created, d.due_date,
               d.completed_date, coalesce(e.full_name, at.team_name, '') as assigned_to,
               at.team_name as assigned_team, {completed_team_select},
               s.store_number, s.city
        from deferred_work_orders d
        left join stores s on s.id = d.store_id
        left join employees e on e.id = d.assigned_employee_id
        left join teams at on at.id = d.assigned_team_id
        {completed_team_join}
        where 1=1 {date_filter}
        order by d.status, (d.due_date is null), d.due_date
        """,
        params,
        rollup=rollup,
    )


def pto_df(start, end, rollup=False, *, query):
    return query(
        """
        select e.full_name, c.event_type, c.event_date, c.end_date, c.status, c.notes
        from calloff_pto c
        join employees e on e.id = c.employee_id
        where c.event_date <= :end and coalesce(c.end_date, c.event_date) >= :start
        order by c.event_date, e.full_name
        """,
        {"start": start, "end": end},
        rollup=rollup,
    )


def metric_value(df, condition=None):
    if df.empty:
        return 0
    if condition is None:
        return len(df)
    try:
        return int(condition(df).sum())
    except Exception:
        return 0


def build_report(report_type, start, end, rollup=False, filters=None, *, query, generated_by="", scope="My Workspace", manager_data=None,
                 availability=None, current_only=False):
    from src import hybrid_modules as modules

    def enabled(key):
        return (availability or {}).get(key, True)

    def visible(values):
        return {name:value for name,value in values.items() if enabled(modules.metric_module(name))}

    filters = filters or {}
    scope = "All Managed Users" if rollup and scope in ("My Workspace", "Managed workspaces") else scope
    sched = schedule_df(start, end, rollup=rollup, query=query, current_only=current_only)
    if availability and not sched.empty:
        hidden = {key for key, module in modules.WORK_MODULES.items() if not enabled(module)}
        sched = sched[~sched.work_type.isin(hidden)].copy()
        if not enabled("Weather"):
            sched = sched.drop(columns="weather_notes", errors="ignore")
    stores = stores_df(rollup=rollup, query=query)
    emps = employees_df(rollup=rollup, query=query)
    individual_id = filters.get("individual_id")
    fups = followups_df(start, end, rollup=rollup, query=query, individual_id=individual_id) if enabled(modules.FOLLOW) else pd.DataFrame()
    dwos = deferred_df(start, end, rollup=rollup, query=query, individual_id=individual_id,
                       current_only=current_only) if enabled(modules.DEFERRED) else pd.DataFrame()
    # React manager reports replace the default detail tables with area aggregates.
    # The manager_data callback supplies the current attendance and backlog counts.
    managed_summary = current_only and rollup and report_type == "Manager Roll-Up" and individual_id is None
    if not managed_summary and enabled(modules.ATTENDANCE):
        pto_df(start, end, rollup=rollup, query=query)
    pm = pd.DataFrame() if managed_summary else pm_rows(rollup=rollup, query=query, report_week=filters.get("report_week"))
    pmt_backlog = pmt_backlog_df(rollup=rollup, query=query, current_only=current_only) if not managed_summary and enabled(modules.CARRYOVER) else pd.DataFrame()
    today = date.today()

    work_group = filters.get("work_group", "All Work Groups")
    if work_group not in ("All Work Groups", "Follow-Ups", "Deferred Work Orders") and not sched.empty:
        sched = sched[sched["work_type"].fillna("").astype(str) == work_group]
    employee_filter = filters.get("employee", "All")
    team_filter = filters.get("team", "All")
    city_filter = filters.get("city", "All")
    status_filter = filters.get("status", "All")
    priority_filter = filters.get("priority", "All")
    if individual_id is not None:
        emps = emps[emps["id"] == individual_id]
        stores = stores[stores[["pmt_technician", "brand_technician", "calibration_technician"]].eq(employee_filter).any(axis=1)]
        # Preserve historical PM credit by ID even when a technician was renamed.
        pm = pm[pm["employee_id"].eq(individual_id)].copy()
        if not pmt_backlog.empty:
            pmt_backlog = pmt_backlog[pmt_backlog["technician"].eq(employee_filter)]
    if employee_filter != "All" and not sched.empty:
        sched = sched[sched["employee"].fillna("").astype(str) == employee_filter]
    if team_filter != "All" and not sched.empty:
        sched = sched[sched["team_name"].fillna("").astype(str) == team_filter]
    if city_filter != "All":
        if not sched.empty and "city" in sched.columns:
            sched = sched[sched["city"].fillna("").astype(str) == city_filter]
        if not stores.empty and "city" in stores.columns:
            stores = stores[stores["city"].fillna("").astype(str) == city_filter]
        if not dwos.empty and "city" in dwos.columns:
            dwos = dwos[dwos["city"].fillna("").astype(str) == city_filter]
    if status_filter != "All":
        if not sched.empty:
            sched = sched[sched["status"].fillna("").astype(str) == status_filter]
        if not dwos.empty:
            if status_filter == "Open":
                dwos = dwos[~dwos["status"].isin(["Completed", "Cancelled"])]
            else:
                dwos = dwos[dwos["status"].fillna("").astype(str) == status_filter]
    if priority_filter != "All" and not dwos.empty and "priority" in dwos.columns:
        dwos = dwos[dwos["priority"].fillna("").astype(str) == priority_filter]

    completed = metric_value(sched, lambda df: df["status"].eq("Completed"))
    scheduled = len(sched)
    completion_rate = round((completed / scheduled) * 100, 1) if scheduled else 0
    open_followups = metric_value(fups, lambda df: ~df["status"].isin(["Completed", "Cancelled"]))
    overdue_followups = metric_value(fups, lambda df: (~df["status"].isin(["Completed", "Cancelled"])) & date_before_today(df["due_date"], today))
    open_dwos = metric_value(dwos, lambda df: df["status"].isin(["Available", "Assigned", "In Progress"]))
    total_dwos = len(dwos)
    completed_dwos = metric_value(dwos, lambda df: df["status"].eq("Completed"))
    dwo_completion_rate = round((completed_dwos / total_dwos) * 100, 1) if total_dwos else 0
    missing = stores
    if not stores.empty:
        invalid = unmappable_stores(stores) if current_only else stores[["latitude", "longitude"]].isna().any(axis=1)
        missing = stores[invalid]
    missing_coords = len(missing)
    if managed_summary and not stores.empty:
        fields = ["brand_team", "pmt_team", "calibration_team", "pmt_technician", "brand_technician", "calibration_technician"]
        unassigned_rows = stores[fields].fillna("").astype(str).apply(lambda col: col.str.strip().eq("")).all(axis=1)
        unassigned = int(unassigned_rows.sum())
    else:
        unassigned = metric_value(stores, lambda df: df[["brand_team", "pmt_team", "calibration_team", "pmt_technician", "brand_technician", "calibration_technician"]].fillna("").astype(str).apply(lambda row: not any(v.strip() for v in row), axis=1))

    # Names are local to a workspace. A matching team or technician name
    # elsewhere is not proof that the records belong to the same owner.
    owner_scope = ["Roll-Up Manager", "Managed Area"] if current_only and rollup else []
    schedule_by_work_group = sched.groupby(["work_type", "status"], dropna=False).size().reset_index(name="Count") if not sched.empty else pd.DataFrame()
    schedule_by_owner = sched.groupby(owner_scope + ["team_name", "employee", "status"], dropna=False).size().reset_index(name="Count") if not sched.empty else pd.DataFrame()
    followup_priority = fups.groupby(["priority", "status"], dropna=False).size().reset_index(name="Count") if not fups.empty else pd.DataFrame()
    dwo_priority = dwos.groupby(["priority", "status"], dropna=False).size().reset_index(name="Count") if not dwos.empty else pd.DataFrame()
    dwo_type = dwos.groupby(["work_order_type", "status"], dropna=False).size().reset_index(name="Count") if not dwos.empty and "work_order_type" in dwos.columns else pd.DataFrame()
    dwo_team_type = (
        dwos.assign(
            assigned_team=dwos["assigned_team"].fillna("Unassigned"),
            completed_team=dwos["completed_team"].fillna("Not completed"),
        )
        .groupby(owner_scope + ["assigned_team", "completed_team", "work_order_type", "status"], dropna=False)
        .size()
        .reset_index(name="Count")
        if not dwos.empty and {"assigned_team", "completed_team", "work_order_type"}.issubset(dwos.columns)
        else pd.DataFrame()
    )
    workload_team = stores.groupby(owner_scope + ["brand_team", "pmt_team", "calibration_team"], dropna=False).size().reset_index(name="Store Count") if not stores.empty else pd.DataFrame()
    coverage_group = work_group if work_group in ("Brand Enhancement", "PMT", "Calibration") else "All Work Groups"
    geographic_coverage = pd.DataFrame() if managed_summary else geographic_coverage_summary(stores, coverage_group)
    pm_summary = pd.DataFrame()
    if not pm.empty:
        pm["days_open"] = pd.to_numeric(pm["days_open"], errors="coerce")
        pm_summary = pm.groupby(owner_scope + ["technician_name", "status"], dropna=False).agg(WOs=("work_order_number", "count"), Avg_Days_Open=("days_open", "mean")).reset_index()
        pm_summary["Avg Days Open"] = pm_summary["Avg_Days_Open"].fillna(0).round(1)
        pm_summary = pm_summary.drop(columns=["Avg_Days_Open"])
    pmt_backlog_summary = (
        pmt_backlog.groupby(owner_scope + ["technician", "status"], dropna=False)
        .agg(Stores=("store_number", "count"), Max_Cycles_Missed=("cycles_missed", "max"), Avg_Priority=("priority_score", "mean"))
        .reset_index()
        if not pmt_backlog.empty
        else pd.DataFrame()
    )
    if not pmt_backlog_summary.empty:
        pmt_backlog_summary["Avg_Priority"] = pmt_backlog_summary["Avg_Priority"].fillna(0).round(1)

    exceptions = {
        "Missing Coordinates": missing,
        "Unassigned Stores": stores[unassigned_rows] if managed_summary and not stores.empty else stores[stores[["brand_team", "pmt_team", "calibration_team", "pmt_technician", "brand_technician", "calibration_technician"]].fillna("").astype(str).apply(lambda row: not any(v.strip() for v in row), axis=1)] if not stores.empty else pd.DataFrame(),
        "Overdue Follow-Ups": fups[(~fups["status"].isin(["Completed", "Cancelled"])) & date_before_today(fups["due_date"], today)] if not fups.empty and "due_date" in fups.columns else pd.DataFrame(),
        "Deferred WOs Past Due": dwos[(~dwos["status"].isin(["Completed", "Cancelled"])) & date_before_today(dwos["due_date"], today)] if not dwos.empty and "due_date" in dwos.columns else pd.DataFrame(),
        "Needs Rescheduled": sched[sched["status"].isin(["Needs Rescheduled", "Rain Delay", "Not Completed"])] if not sched.empty else pd.DataFrame(),
        "Employees Missing Home Coordinates": emps[(emps["home_latitude"].isna() | emps["home_longitude"].isna()) & emps["active"].astype(str).isin(["1", "True", "true"])] if not emps.empty else pd.DataFrame(),
    }
    exception_count = sum(len(df) for df in visible(exceptions).values())

    summary = {
        "Active Stores": len(stores),
        "Active Employees": metric_value(emps, lambda df: df["active"].astype(str).isin(["1", "True", "true"])),
        "Scheduled Items": scheduled,
        "Completed Items": completed,
        "Completion Rate": f"{completion_rate}%" if scheduled else "No scheduled items",
        "Open Follow-Ups": open_followups,
        "Overdue Follow-Ups": overdue_followups,
        "Open Deferred WOs": open_dwos,
        "Deferred WOs Total": total_dwos,
        "Deferred WOs Completed": completed_dwos,
        "Deferred WO Completion Rate": f"{dwo_completion_rate}%" if total_dwos else "No deferred work orders",
        "Missing Coordinates": missing_coords,
        "Unassigned Stores": unassigned,
        "Exception Items": exception_count,
    }
    insights = []
    if completion_rate < 80 and scheduled:
        insights.append(f"Schedule completion is {completion_rate}%, below the 80% review threshold.")
    if overdue_followups:
        insights.append(f"{overdue_followups} follow-up(s) are overdue.")
    if missing_coords and enabled(modules.MAPS):
        insights.append(f"{missing_coords} store(s) are missing coordinates and may not map or schedule correctly.")
    if unassigned and enabled(modules.MAPS):
        insights.append(f"{unassigned} active store(s) have no assignment layer.")
    if open_dwos:
        insights.append(f"{open_dwos} deferred work order(s) are still open.")
    if not insights:
        insights.append("No major issues found for the selected report filters.")
    actions = []
    if missing_coords and enabled(modules.MAPS):
        actions.append("Fix missing store coordinates from Stores or Areas and Maps." if enabled("Stores")
                       else "Fix missing store coordinates in Areas and Maps.")
    if unassigned and enabled(modules.MAPS):
        actions.append("Assign stores to Brand Enhancement, PMT, and Calibration layers in Areas and Maps.")
    if overdue_followups:
        actions.append("Review overdue follow-ups and assign next action owners.")
    if open_dwos:
        actions.append("Use deferred WOs on weather days or assign them to technicians.")
    if not actions:
        actions.append("Continue monitoring completion and open issue trends.")

    tables = {
        "Schedule Detail": sched,
        "Schedule By Work Group": schedule_by_work_group,
        "Schedule By Owner": schedule_by_owner,
        "Follow-Up Priority": followup_priority,
        "Deferred WO Priority": dwo_priority,
        "Deferred WO By Type": dwo_type,
        "Deferred WO By Team And Type": dwo_team_type,
        "Workload By Team": workload_team,
        "Geographic Coverage Ranking": geographic_coverage,
        "PM Technician Summary": pm_summary,
        "PMT Carryover / Not Scheduled": pmt_backlog,
        "PMT Backlog Summary": pmt_backlog_summary,
    }
    if report_type in ("Exception / Problem Report", "Data Quality"):
        tables = {**exceptions, **tables}
    elif report_type == "Individual Performance":
        tables = {"Schedule Detail": sched, "Follow-Ups": fups, "Deferred WOs": dwos, "PM Rows": pm}
    elif report_type == "Team Performance":
        tables = {"Schedule By Owner": schedule_by_owner, "Workload By Team": workload_team, "Schedule Detail": sched}
    elif report_type == "Schedule Completion":
        tables = {"Schedule By Work Group": schedule_by_work_group, "Schedule By Owner": schedule_by_owner, "Schedule Detail": sched, "Exceptions": exceptions["Needs Rescheduled"]}
    elif report_type == "PM Completion":
        if filters.get("report_week"):
            summary["PM upload week"] = filters["report_week"].isoformat()
        tables = {"PM Technician Summary": pm_summary, "PM Detail": pm, "PMT Backlog Summary": pmt_backlog_summary, "PMT Carryover / Not Scheduled": pmt_backlog}
        if not pm.empty:
            summary.update({"PM Rows": len(pm), "PM Open": int((pm["status"] != "Completed").sum()), "PM Completed": int((pm["status"] == "Completed").sum())})
        if not pmt_backlog.empty:
            summary.update({
                "PMT Carryover / Not Scheduled": len(pmt_backlog),
                "PMT Stores Not Scheduled": int((pmt_backlog["status"] == "Not Scheduled").sum()),
                "PMT Overdue Stores": int((pmt_backlog["status"] == "Overdue").sum()),
            })
    elif report_type == "Follow-Up Report":
        tables = {"Follow-Up Priority": followup_priority, "Follow-Up Detail": fups, "Overdue Follow-Ups": exceptions["Overdue Follow-Ups"]}
    elif report_type == "Deferred Work Order Report":
        tables = {"Deferred WO By Team And Type": dwo_team_type, "Deferred WO By Type": dwo_type, "Deferred WO Priority": dwo_priority, "Deferred WO Detail": dwos, "Past Due Deferred WOs": exceptions["Deferred WOs Past Due"]}
        summary["Completion Rate"] = f"{dwo_completion_rate}%" if total_dwos else "No deferred work orders"
        summary["Completed Items"] = completed_dwos
        summary["Scheduled Items"] = total_dwos
    elif report_type == "Workload / Store Assignment":
        tables = {"Workload By Team": workload_team, "Geographic Coverage Ranking": geographic_coverage, "Stores": stores, "Unassigned Stores": exceptions["Unassigned Stores"]}
    elif report_type == "Geographic Coverage Report":
        high_risk = geographic_coverage[geographic_coverage["Drive Time Risk"] == "High"] if not geographic_coverage.empty else pd.DataFrame()
        tables = {"Geographic Coverage Ranking": geographic_coverage, "High Drive Time Risk": high_risk}
        largest_coverage = geographic_coverage["Coverage Sq Miles"].max() if not geographic_coverage.empty else 0
        widest_spread = geographic_coverage["Max Spread Miles"].max() if not geographic_coverage.empty else 0
        summary = {
            "Coverage Groups": len(geographic_coverage),
            "High Drive Time Risk": len(high_risk),
            "Largest Coverage Sq Miles": largest_coverage,
            "Widest Spread Miles": widest_spread,
        }
        insights = []
        if geographic_coverage.empty:
            insights.append("No assigned stores with coordinates were found for the selected scope and work group.")
        elif not high_risk.empty:
            insights.append(f"{len(high_risk)} assignment group(s) have high geographic coverage or spread and likely higher drive time.")
        else:
            insights.append("No high geographic coverage risk was found for the selected scope and work group.")
        actions = [
            "Review the highest square-mile and widest-spread assignments for possible workload balancing.",
            "Use Areas and Maps to adjust assignments if one team or technician covers too much geography.",
        ]
    elif report_type == "Weather Impact":
        weather_rows = sched[sched["status"].isin(["Rain Delay", "Needs Rescheduled"]) | sched["weather_notes"].fillna("").astype(str).str.strip().ne("")] if not sched.empty else pd.DataFrame()
        tables = {"Weather Impact Schedule Items": weather_rows, "Schedule Detail": sched}
        summary["Weather Impact Items"] = len(weather_rows)
    elif report_type == "Manager Roll-Up":
        rollup_df = manager_data() if manager_data is not None else pd.DataFrame()
        totals = manager_rollup_totals(rollup_df) if not rollup_df.empty else {}
        if current_only:
            insights.insert(0, "Manager Summary shows current counts for each workspace. Shared records count once per area. Schedules By Manager uses the selected dates and excludes draft and archived runs.")
        summary.update(totals)
        deferred_by_manager = (
            dwos.groupby(["Roll-Up Manager", "Managed Area", "status"], dropna=False)
            .size()
            .reset_index(name="Count")
            if not dwos.empty and {"Roll-Up Manager", "Managed Area", "status"}.issubset(dwos.columns)
            else pd.DataFrame()
        )
        deferred_type_by_manager = (
            dwos.groupby(["Roll-Up Manager", "Managed Area", "work_order_type", "status"], dropna=False)
            .size()
            .reset_index(name="Count")
            if not dwos.empty and {"Roll-Up Manager", "Managed Area", "work_order_type", "status"}.issubset(dwos.columns)
            else pd.DataFrame()
        )
        followups_by_manager = (
            fups.groupby(["Roll-Up Manager", "Managed Area", "status", "priority"], dropna=False)
            .size()
            .reset_index(name="Count")
            if not fups.empty and {"Roll-Up Manager", "Managed Area", "status", "priority"}.issubset(fups.columns)
            else pd.DataFrame()
        )
        schedules_by_manager = (
            sched.groupby(["Roll-Up Manager", "Managed Area", "work_type", "status"], dropna=False)
            .size()
            .reset_index(name="Count")
            if not sched.empty and {"Roll-Up Manager", "Managed Area", "work_type", "status"}.issubset(sched.columns)
            else pd.DataFrame()
        )
        stores_by_manager = (
            stores.groupby(["Roll-Up Manager", "Managed Area"], dropna=False)
            .size()
            .reset_index(name="Store Count")
            if not stores.empty and {"Roll-Up Manager", "Managed Area"}.issubset(stores.columns)
            else pd.DataFrame()
        )
        summary.update(
            {
                "Deferred WOs Total": len(dwos),
                "Deferred WOs Completed": int((dwos["status"] == "Completed").sum()) if not dwos.empty and "status" in dwos.columns else 0,
                "Deferred WOs Open": int((~dwos["status"].isin(["Completed", "Cancelled"])).sum()) if not dwos.empty and "status" in dwos.columns else 0,
                "Follow-Ups Open": int((~fups["status"].isin(["Completed", "Cancelled"])).sum()) if not fups.empty and "status" in fups.columns else 0,
                "Schedule Items Completed": int((sched["status"] == "Completed").sum()) if not sched.empty and "status" in sched.columns else 0,
            }
        )
        tables = {
            "Manager Summary": rollup_df[[col for col in rollup_df if enabled(modules.metric_module(col))]],
            "Stores By Manager": stores_by_manager,
            "Schedules By Manager": schedules_by_manager,
            "Deferred WOs By Manager": deferred_by_manager,
            "Deferred WOs By Manager And Type": deferred_type_by_manager,
            "Follow-Ups By Manager": followups_by_manager,
            "Deferred WO Detail": dwos,
            "Follow-Up Detail": fups,
        }

    return {
        "title": report_type,
        "purpose": REPORT_PURPOSES.get(report_type, ""),
        "scope": scope,
        "date_range": f"{start} to {end}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "generated_by": generated_by,
        "summary": visible(summary),
        "insights": insights,
        "actions": actions,
        "tables": visible(tables),
    }


def report_filename(report, ext):
    base = re.sub(r"[^A-Za-z0-9]+", "_", f"Field_Planner_{report['title']}_{date.today().isoformat()}").strip("_")
    return f"{base}.{ext}"
