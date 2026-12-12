"""Read-only operational comparisons for authorized manager subtrees."""
from collections import defaultdict

import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from src.auth import accessible_accounts
from src.manager_rollup import _account_label, _rollup_manager_label, manager_rollup_totals, workspace_operational_counts
from src.react_workflows import workspace_session

REQUIRED = {
    "stores", "employees", "schedule_items", "schedules", "pmt_schedule_backlog", "pmt_schedule_runs",
    "deferred_work_orders", "calloff_pto", "followups",
}


def managed_scope(accounts, actor_id, selected):
    """Use only the caller's server-authorized accounts even for nested views."""
    managers = {str(row["id"]): _account_label(row) for row in accounts
                if row["id"] != actor_id and row["role"] == "Manager"}
    if selected and selected not in managers:
        raise PermissionError
    root = int(selected) if selected else actor_id
    scoped = accessible_accounts(accounts, root, "Manager") if selected else accounts
    return managers, root, {row["id"]: row for row in scoped if row["id"] not in {root, actor_id}}


def managed_dashboard(engine, accounts, actor_id, selected):
    managers, root, areas = managed_scope(accounts, actor_id, selected)
    rows, unavailable, seen = [], [], set()
    identifiers = defaultdict(set)
    unnumbered = defaultdict(int)
    for identifier, account in areas.items():
        label = _account_label(account)
        slug = account["account_slug"]
        if not slug or slug in seen:
            unavailable.append(label)
            continue
        schema = "fp_" + slug
        try:
            with workspace_session(engine, schema) as session:
                if not REQUIRED.issubset(inspect(session.connection()).get_table_names(schema=schema)):
                    unavailable.append(label)
                    continue
                counts = workspace_operational_counts(account, session, schema)
                # IDs are local to each schema. Compare business numbers only, never names or local IDs.
                numbers = session.execute(text("""
                    select 'stores', store_number from stores where active is true
                    union all select 'employees', employee_number from employees where active is true
                    union all select 'deferred', work_order_number from deferred_work_orders where status='Available'
                    union all select 'missing', store_number from stores where active is true
                        and (latitude is null or longitude is null)
                    union all select 'unassigned', store_number from stores where active is true
                        and assigned_brand_team_id is null and assigned_pmt_team_id is null
                        and assigned_calibration_team_id is null and assigned_pmt_employee_id is null
                        and assigned_calibration_employee_id is null
                """)).all()
        except SQLAlchemyError:
            unavailable.append(label)
            continue
        seen.add(slug)
        for group, value in numbers:
            key = (value or "").strip().casefold()
            if key:
                identifiers[group].add(key)
            else:
                unnumbered[group] += 1
        # Keep account metadata, schema names and individual business numbers off the wire.
        metrics = {key: value for key, value in counts.items() if isinstance(value, (int, float))}
        rows.append({**metrics, "id": str(identifier), "Managed Area": label, "Database Status": counts["Database Status"],
                     "Roll-Up Manager": _rollup_manager_label(account, root, areas)})
    totals = manager_rollup_totals(pd.DataFrame(rows)) if rows else None
    distinct = {key: len(identifiers[key]) for key in ("stores", "employees", "deferred", "missing", "unassigned")}
    return {"rows": rows, "totals": totals, "distinct": distinct, "unnumbered": dict(unnumbered),
            "unavailable": unavailable, "managers": managers}
