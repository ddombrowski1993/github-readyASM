"""Read-only operational comparisons for authorized manager subtrees."""
from collections import defaultdict
from datetime import date

import pandas as pd
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from src.auth import accessible_accounts
from src.database import _quote_identifier
from src.equipment_reporting import CLOSED, ELIGIBLE, OPEN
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
                tables = set(inspect(session.connection()).get_table_names(schema=schema))
                if not REQUIRED.issubset(tables):
                    unavailable.append(label)
                    continue
                counts = workspace_operational_counts(account, session, schema, tables=tables)
                # IDs are local to each schema. Compare business numbers only, never names or local IDs.
                numbers = session.execute(text("""
                    select 'stores', store_number from stores where active is true
                    union all select 'employees', employee_number from employees where active is true
                    union all select 'off', e.employee_number from employees e
                        where e.active is true and exists (
                            select 1 from calloff_pto c where c.employee_id=e.id
                            and :today between c.event_date and coalesce(c.end_date,c.event_date)
                            and lower(trim(coalesce(c.status,''))) not in ('denied','cancelled','canceled')
                        )
                    union all select 'deferred', work_order_number from deferred_work_orders where status='Available'
                    union all select 'missing', store_number from stores where active is true
                        and (latitude is null or longitude is null)
                    union all select 'unassigned', store_number from stores where active is true
                        and assigned_brand_team_id is null and assigned_pmt_team_id is null
                        and assigned_calibration_team_id is null and assigned_pmt_employee_id is null
                        and assigned_calibration_employee_id is null
                """), {"today": date.today()}, execution_options={"yield_per": 500})
                area_numbers = defaultdict(set)
                blanks = defaultdict(int)
                for group, value in numbers:
                    key = (value or "").strip().casefold()
                    if key:
                        area_numbers[group].add(key)
                    else:
                        blanks[group] += 1
        except SQLAlchemyError:
            unavailable.append(label)
            continue
        seen.add(slug)
        for group, keys in area_numbers.items():
            identifiers[group].update(keys)
        for group, count in blanks.items():
            unnumbered[group] += count
        # Keep account metadata, schema names and individual business numbers off the wire.
        metrics = {key: value for key, value in counts.items() if isinstance(value, (int, float))}
        metrics["Active employees off"] = len(area_numbers["off"]) + blanks["off"]
        rows.append({**metrics, "id": str(identifier), "Managed Area": label, "Database Status": counts["Database Status"],
                     "Roll-Up Manager": _rollup_manager_label(account, root, areas)})
    totals = manager_rollup_totals(pd.DataFrame(rows)) if rows else None
    distinct = {key: len(identifiers[key]) for key in ("stores", "employees", "off", "deferred", "missing", "unassigned")}
    return {"rows": rows, "totals": totals, "distinct": distinct, "unnumbered": dict(unnumbered),
            "unavailable": unavailable, "managers": managers}


def managed_equipment(engine, accounts, actor_id, params):
    """Compare only the same cycle and as-of date. Never send order rows to the dashboard."""
    _, _, areas = managed_scope(accounts, actor_id, params.get("manager"))
    fields = ("director", "rsm", "asm", "technician", "equipment")
    filters = {key: params[key] for key in fields if key in params}
    if any(len(value) > 250 for value in filters.values()):
        raise ValueError("Choose a valid equipment scope.")
    with engine.connect() as connection:
        catalog = defaultdict(list)
        schemas = {}
        inspector = inspect(connection)
        for identifier, account in areas.items():
            if not account["account_slug"]:
                continue
            schema = "fp_" + account["account_slug"]
            quoted = _quote_identifier(schema)
            required = {"equipment_reporting_snapshots", "equipment_reporting_work_orders"}
            if quoted in schemas.values() or not required.issubset(inspector.get_table_names(schema=schema)):
                continue
            schemas[identifier] = quoted
            snapshots = connection.execute(text(f"""
                select distinct on (as_of, cycle, scope_kind, scope_label) id, cycle, as_of, scope_kind, scope_label
                from {quoted}.equipment_reporting_snapshots
                order by as_of desc, cycle desc, scope_kind, scope_label, id desc
            """)).mappings()
            for row in snapshots:
                period = f"{row['as_of'].isoformat()} · {row['cycle']}"
                catalog[period].append({"workspace": str(identifier), "name": _account_label(account),
                                        "snapshot": str(row["id"]), "scope": row["scope_kind"], "label": row["scope_label"]})
        periods = sorted(catalog, reverse=True)
        period = params.get("period") or (periods[0] if periods else None)
        if period and period not in catalog:
            raise ValueError("This reporting period is unavailable.")
        sources = catalog[period]
        selected = defaultdict(list)
        for source in sources:
            selected[int(source["workspace"])].append(int(source["snapshot"]))
        result = {
            "period": period, "periods": periods, "sources": sources,
            "missing": [_account_label(row) for key, row in areas.items() if key not in selected],
        }
        if not sources:
            return result
        queries = []
        values = {"eligible": list(ELIGIBLE), "closed": CLOSED, "open": list(OPEN), **filters}
        for index, (owner, identifiers) in enumerate(selected.items()):
            values[f"snapshots{index}"] = identifiers
            queries.append(f"""
                select upper(trim(wo)) as wo, store, director, rsm, asm, technician, equipment, status
                from {schemas[owner]}.equipment_reporting_work_orders
                where snapshot_id = any(:snapshots{index})
            """)
        # Resolve copies before applying organizational filters. Otherwise an order
        # assigned to different teams in two sources could count once under each.
        conditions = " AND ".join(f"{key} = :{key}" for key in filters) or "true"
        query = text(f"""
            with imported as ({" UNION ALL ".join(queries)}),
            per_order as (
                select wo, min(director) director, min(rsm) rsm, min(asm) asm,
                       min(technician) technician, min(equipment) equipment, min(status) status,
                       count(*) copies,
                       min(store) <> max(store) or min(status) <> max(status) or
                       min(director) <> max(director) or min(rsm) <> max(rsm) or min(asm) <> max(asm) or
                       min(technician) <> max(technician) or min(equipment) <> max(equipment) as conflict
                from imported group by wo
            ),
            summarized as (
                select director, rsm, asm, technician, equipment, count(*) total,
                       count(*) filter (where status = any(:eligible)) eligible,
                       count(*) filter (where status = :closed) closed,
                       count(*) filter (where status = any(:open)) as outstanding
                from per_order where not conflict and {conditions}
                group by grouping sets ((), (director), (rsm), (asm), (technician), (equipment))
            )
            select *, (select count(*) from per_order where conflict) conflicts,
                   (select coalesce(sum(copies - 1), 0)::bigint from per_order where not conflict) duplicates
            from summarized
        """)
        rankings = {key: [] for key in fields}
        for row in connection.execute(query, values).mappings():
            field = next((key for key in fields if row[key] is not None), None)
            counts = {key: row[key] for key in ("total", "eligible", "closed", "outstanding")}
            counts["completion"] = row["closed"] / row["eligible"] if row["eligible"] else None
            if field:
                rankings[field].append({"label": row[field], **counts})
            else:
                result.update(totals=counts, conflicts=row["conflicts"], duplicates=row["duplicates"])
        result["rankings"] = rankings
        return result
