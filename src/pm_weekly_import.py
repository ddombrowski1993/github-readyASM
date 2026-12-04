"""Original weekly PM completion workbook import and employee matching."""
import re

import pandas as pd
from sqlalchemy import select

from src.imports import normalize_columns
from src.models import PMCompletionReportRow


def clean_text(value):
    return str(value or "").strip()


def parse_date(value):
    if value in ("", None):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def parse_int(value):
    try:
        if value in ("", None):
            return None
        return int(float(str(value).strip()))
    except ValueError:
        return None


def name_key(value):
    return re.sub(r"[^a-z0-9]", "", clean_text(value).lower())


def normalize_pm_columns(df):
    df = normalize_columns(df)
    aliases = {
        "technician": "technician", "tech": "technician", "tech_name": "technician", "technician_name": "technician",
        "assigned_to": "technician", "assigned_tech": "technician", "employee": "technician", "employee_name": "technician", "name": "technician",
        "first_name": "first_name", "last_name": "last_name", "employee_number": "employee_number", "employee_id": "employee_number",
        "wo": "work_order_number", "wo_#": "work_order_number", "wo_number": "work_order_number", "work_order": "work_order_number",
        "work_order_number": "work_order_number", "ticket_number": "work_order_number",
        "store": "store_number", "site_id": "store_number", "location_id": "store_number", "store_#": "store_number", "store_number": "store_number",
        "category": "category", "asset_category": "category", "trade": "category", "problem_type": "category", "equipment": "category",
        "wo_description": "category", "work_order_description": "category",
        "status": "status", "wo_status": "status", "work_order_status": "status",
        "date_opened": "date_opened", "opened_date": "date_opened", "created_date": "date_opened",
        "completed_date": "completed_date", "completion_date": "completed_date", "closed_date": "completed_date",
        "days_open": "days_open", "age": "days_open", "aging": "days_open",
        "notes": "notes", "description": "notes",
    }
    df = df.rename(columns={k: v for k, v in aliases.items() if k in df.columns})
    if df.columns.duplicated().any():
        collapsed = pd.DataFrame(index=df.index)
        for column in dict.fromkeys(df.columns):
            matches = df.loc[:, df.columns == column]
            collapsed[column] = matches.replace("", pd.NA).bfill(axis=1).iloc[:, 0].fillna("")
        df = collapsed
    if "technician" not in df.columns and {"first_name", "last_name"}.issubset(df.columns):
        df["technician"] = (df["first_name"].astype(str).str.strip() + " " + df["last_name"].astype(str).str.strip()).str.strip()
    return df.fillna("")


def read_pm_upload(uploaded_file):
    name = uploaded_file.name.lower()
    if name.endswith(".csv"):
        return pd.read_csv(uploaded_file, dtype=str).fillna("")
    workbook = pd.ExcelFile(uploaded_file)
    sheet_name = "DATA" if "DATA" in workbook.sheet_names else workbook.sheet_names[0]
    return pd.read_excel(workbook, sheet_name=sheet_name, dtype=str).fillna("")


def simplify_pm_category(value):
    text = clean_text(value)
    if not text:
        return "Uncategorized"
    lowered = text.lower()
    for match_text, label in [
        ("cappuccino", "Cappuccino Equipment"), ("cold beverage", "Cold Beverage"), ("refrigeration", "Refrigeration"),
        ("hot food", "Hot Food"), ("coffee", "Coffee"), ("ice machine", "Ice Machine"), ("roller grill", "Roller Grill"),
        ("freezer", "Freezer"), ("cooler", "Cooler"), ("fountain", "Fountain"), ("oven", "Oven"),
    ]:
        if match_text in lowered:
            return label
    parts = [part.strip() for part in text.split(" - ") if part.strip()]
    return (parts[-1].replace(" PM", "").strip() if len(parts) >= 2 else text) or "Uncategorized"


def pm_default_column(original_columns, target):
    for original in original_columns:
        test = normalize_pm_columns(pd.DataFrame(columns=[original]))
        if target in test.columns:
            return original
    return ""


def employee_lookup(employees):
    lookup = {}
    if employees.empty:
        return employees, lookup
    for row in employees.to_dict("records"):
        full_name = clean_text(row["full_name"])
        lookup[name_key(full_name)] = row
        parts = full_name.split()
        if len(parts) >= 2:
            lookup[name_key(f"{parts[-1]} {' '.join(parts[:-1])}")] = row
            lookup[name_key(f"{parts[-1]}, {' '.join(parts[:-1])}")] = row
        emp_number = clean_text(row.get("employee_number", ""))
        if emp_number:
            lookup[name_key(emp_number)] = row
    return employees, lookup


def match_employee(row, lookup):
    for value in (clean_text(row.get("employee_number", "")), clean_text(row.get("technician", ""))):
        if name_key(value) in lookup:
            return lookup[name_key(value)]
    tech_key = name_key(row.get("technician", ""))
    if tech_key:
        for key, employee in lookup.items():
            if tech_key in key or key in tech_key:
                return employee
    return None


def is_completed_status(status, completed_date):
    return bool(completed_date) or any(word in clean_text(status).lower() for word in ("complete", "completed", "closed", "done"))


def import_pm_report(session, df, report_week, employees):
    normalized = normalize_pm_columns(df)
    employees, lookup = employee_lookup(employees)
    summary = {"rows_in_upload": len(normalized), "matched": 0, "created": 0, "updated": 0, "skipped": 0, "errors": []}
    if employees.empty:
        summary["errors"].append("No active employees found in the app.")
        return summary
    required = {"technician", "work_order_number"}
    missing = required - set(normalized.columns)
    if missing:
        summary["skipped"] = len(normalized)
        summary["errors"].append("Missing required columns: " + ", ".join(sorted(missing)))
        return summary
    for index, row in normalized.iterrows():
        employee = match_employee(row, lookup)
        if employee is None:
            summary["skipped"] += 1
            continue
        work_order_number = clean_text(row.get("work_order_number", ""))
        if not work_order_number:
            summary["skipped"] += 1
            if len(summary["errors"]) < 20:
                summary["errors"].append(f"Row {index + 2}: missing work order number")
            continue
        completed_date = parse_date(row.get("completed_date", ""))
        date_opened = parse_date(row.get("date_opened", ""))
        raw_status = clean_text(row.get("status", ""))
        status = "Completed" if is_completed_status(raw_status, completed_date) else "Open"
        days_open = parse_int(row.get("days_open", ""))
        if days_open is None and date_opened:
            days_open = max(((completed_date or report_week) - date_opened).days, 0)
        existing = session.scalar(
            select(PMCompletionReportRow).where(
                PMCompletionReportRow.report_week == report_week,
                PMCompletionReportRow.work_order_number == work_order_number,
                PMCompletionReportRow.employee_id == int(employee["id"]),
            )
        )
        created = existing is None
        record = existing or PMCompletionReportRow(report_week=report_week, work_order_number=work_order_number, employee_id=int(employee["id"]))
        if created:
            session.add(record)
        record.technician_name = clean_text(employee["full_name"])
        record.employee_number = clean_text(row.get("employee_number", ""))
        record.store_number = clean_text(row.get("store_number", ""))
        record.category = simplify_pm_category(row.get("category", "") or row.get("notes", ""))
        record.status = status
        record.raw_status = raw_status
        record.date_opened = date_opened
        record.completed_date = completed_date
        record.days_open = days_open
        record.notes = clean_text(row.get("notes", ""))
        summary["matched"] += 1
        summary["created" if created else "updated"] += 1
    return summary
