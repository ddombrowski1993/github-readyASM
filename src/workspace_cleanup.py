"""Workspace-scoped cleanup rules shared with Settings."""
from hashlib import sha256
import json

from sqlalchemy import inspect, text

WIPE_WORKSPACE_TABLES = [
    "schedule_items",
    "schedules",
    "pmt_schedule_runs",
    "pmt_assignment_changes",
    "followups",
    "deferred_work_orders",
    "calloff_pto",
    "site_visits",
    "construction_projects",
    "pm_completion_report_rows",
    "followup_options",
    "uploaded_files",
    "reports",
    "map_areas",
    "store_assignments",
    "stores",
    "employees",
    "teams",
    "custom_city_anchors",
    "audit_log",
]


# Personal routes are React-only. Keep the Streamlit table list unchanged.
REACT_WIPE_TABLES = ["personal_checkins", "personal_routes", "personal_places", *WIPE_WORKSPACE_TABLES]


def workspace_wipe_counts(connection, schema, tables):
    quote = connection.dialect.identifier_preparer.quote
    counts = [{"table": table, "count": connection.scalar(text(f"select count(*) from {quote(table)}"))}
              for table in REACT_WIPE_TABLES if table in tables]
    key = sha256(json.dumps([schema, counts]).encode()).hexdigest()
    return counts, key


def workspace_wipe_dependencies(connection, schema, tables):
    """Detect references in tables outside the original workspace wipe."""
    quote = connection.dialect.identifier_preparer.quote
    wipe_tables = set(REACT_WIPE_TABLES)
    for (_, name), foreign_keys in inspect(connection).get_multi_foreign_keys(schema=schema).items():
        if name not in tables or name in wipe_tables or name == "attachment_content":
            continue
        for key in foreign_keys:
            if key["referred_table"] not in wipe_tables or key["referred_schema"] not in (None, schema):
                continue
            required = " and ".join(f"{quote(column)} is not null" for column in key["constrained_columns"])
            if connection.scalar(text(f"select exists(select 1 from {quote(name)} where {required})")):
                return name
    return None
