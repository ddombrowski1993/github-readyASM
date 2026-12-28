import json
import logging
import os
import re
import hashlib
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from src.models import (
    AuditLog,
    Base,
    Followup,
    ScheduleItem,
    Store,
)
from src.auth import (
    DatabaseUnavailable,
    allow_local_sqlite,
    configured_database_url,
    current_account_schema,
    get_effective_account_context,
    is_sqlite_url,
    is_postgresql_url,
    using_hosted_database,
)


APP_DIR = Path(__file__).resolve().parents[1]
load_dotenv(APP_DIR / ".env")
load_dotenv()
LOGGER = logging.getLogger(__name__)


def get_database_url():
    database_url = configured_database_url()
    if not database_url:
        raise DatabaseUnavailable(
            "PostgreSQL DATABASE_URL is missing. Add DATABASE_URL as an environment variable or as a top-level Streamlit secret."
        )
    if is_postgresql_url(database_url):
        return database_url
    if is_sqlite_url(database_url) and allow_local_sqlite():
        return database_url
    if is_sqlite_url(database_url):
        raise DatabaseUnavailable(
            "SQLite DATABASE_URL is only allowed for intentional local development with FIELD_PLANNER_ALLOW_LOCAL_SQLITE=true. Hosted deployments require PostgreSQL."
        )
    raise DatabaseUnavailable(
        "DATABASE_URL must be PostgreSQL, such as postgresql+psycopg2://user:password@host:5432/database."
    )


def using_sqlite():
    return is_sqlite_url(configured_database_url()) and allow_local_sqlite()


def get_engine(url=None, schema=None):
    url = url or get_database_url()
    schema = schema if schema is not None else current_account_schema()
    return _get_engine(url, schema or "")


@st.cache_resource(show_spinner=False)
def _get_engine(url, schema):
    engine = create_engine(url, pool_pre_ping=True, future=True, connect_args={})
    if schema and url.startswith("postgresql"):
        quoted_schema = _quote_identifier(schema)

        def apply_search_path(dbapi_connection):
            previous_autocommit = getattr(dbapi_connection, "autocommit", None)
            if previous_autocommit is not None:
                dbapi_connection.autocommit = True
            try:
                with dbapi_connection.cursor() as cursor:
                    cursor.execute(f"set search_path to {quoted_schema}")
            finally:
                if previous_autocommit is not None:
                    dbapi_connection.autocommit = previous_autocommit

        @event.listens_for(engine, "connect")
        def set_search_path_on_connect(dbapi_connection, connection_record):
            apply_search_path(dbapi_connection)

        @event.listens_for(engine, "checkout")
        def set_search_path_on_checkout(dbapi_connection, connection_record, connection_proxy):
            apply_search_path(dbapi_connection)

    return engine


def _quote_identifier(identifier):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", identifier or ""):
        raise DatabaseUnavailable("Invalid database schema identifier.")
    return f'"{identifier}"'


def _apply_workspace_search_path(conn, schema=None):
    schema = schema if schema is not None else current_account_schema()
    if not schema or conn.engine.dialect.name != "postgresql":
        return schema
    conn.execute(text(f"set search_path to {_quote_identifier(schema)}"))
    return schema


def ensure_workspace_schema():
    schema = current_account_schema()
    if not schema or not using_hosted_database():
        return None
    return _ensure_workspace_schema(get_database_url(), schema)


@st.cache_resource(show_spinner=False)
def _ensure_workspace_schema(url, schema):
    engine = get_engine(url, schema="")
    with engine.begin() as conn:
        conn.execute(text(f"create schema if not exists {_quote_identifier(schema)}"))
    return schema


def get_database_status():
    try:
        url = get_database_url()
        schema = ensure_workspace_schema()
        engine = get_engine(url, schema=schema)
        with engine.connect() as conn:
            _apply_workspace_search_path(conn, schema)
            conn.execute(text("SELECT 1"))
            database_name = conn.execute(text("select current_database()")).scalar()
            active_schema = conn.execute(text("select current_schema()")).scalar()
            users_found = None
            stores_found = None
            schedules_found = None
            try:
                users_found = conn.execute(text("select count(*) from public.app_users")).scalar() if using_hosted_database() else None
            except Exception:
                users_found = None
            for table_name, key in [("stores", "stores_found"), ("schedules", "schedules_found")]:
                try:
                    value = conn.execute(text(f"select count(*) from {table_name}")).scalar()
                    if key == "stores_found":
                        stores_found = value
                    else:
                        schedules_found = value
                except Exception:
                    pass
        context = get_effective_account_context()
        return {
            "configured": True,
            "connected": True,
            "error": None,
            "database_type": "PostgreSQL",
            "database_name": database_name,
            "schema": schema or "local",
            "active_schema": active_schema,
            "authenticated_user_id": context.get("authenticated_user_id"),
            "impersonated_user_id": context.get("impersonated_user_id"),
            "effective_user_id": context.get("effective_user_id"),
            "effective_account_slug": context.get("effective_account_slug"),
            "users_found": users_found,
            "stores_found": stores_found,
            "schedules_found": schedules_found,
            "hosted_database": using_hosted_database(),
        }
    except Exception as exc:
        return {"configured": bool(configured_database_url()), "connected": False, "error": str(exc)}


def workspace_context_diagnostics():
    context = get_effective_account_context()
    expected_schema = current_account_schema()
    diagnostics = {
        "authenticated_user_id": context.get("authenticated_user_id"),
        "impersonated_user_id": context.get("impersonated_user_id"),
        "effective_user_id": context.get("effective_user_id"),
        "effective_account_slug": context.get("effective_account_slug"),
        "expected_schema": expected_schema,
        "active_schema": None,
        "search_path": None,
        "stores": None,
        "employees": None,
        "schedules": None,
        "error": None,
    }
    try:
        url = get_database_url()
        engine = get_engine(url, schema=expected_schema)
        with engine.connect() as conn:
            _apply_workspace_search_path(conn, expected_schema)
            diagnostics["active_schema"] = conn.execute(text("select current_schema()")).scalar()
            diagnostics["search_path"] = conn.execute(text("show search_path")).scalar()
            diagnostics["stores"] = conn.execute(text("select count(*) from stores")).scalar()
            diagnostics["employees"] = conn.execute(text("select count(*) from employees")).scalar()
            diagnostics["schedules"] = conn.execute(text("select count(*) from schedules")).scalar()
    except Exception as exc:
        diagnostics["error"] = str(exc)
    return diagnostics


def show_database_setup():
    st.error("The persistent database is currently unavailable.")
    st.markdown(
        """
No new data will be saved until the connection is restored. Existing information has not been intentionally deleted.

Configure a PostgreSQL database through Streamlit Secrets or environment variables. The app will not create or use local SQLite storage for account or workspace data.

Local `.env` example:

```bash
DATABASE_URL=postgresql+psycopg2://postgres:your_password@localhost:5432/asm_command_center
```

Streamlit Community Cloud secrets example:

```toml
FIELD_PLANNER_ENV = "production"
DATABASE_URL = "postgresql+psycopg2://user:password@host:5432/database"
FIELD_PLANNER_DATABASE_INSTANCE_ID = "your-stable-production-id"
```
"""
    )


def init_db():
    schema = ensure_workspace_schema()
    _init_db_for_schema(get_database_url(), schema or "")
    return True


def ensure_runtime_schema_compatibility():
    schema = ensure_workspace_schema()
    engine = get_engine(get_database_url(), schema=schema or None)
    Base.metadata.create_all(engine, tables=[
        table for table in Base.metadata.sorted_tables
        if table.name not in {"bet_service_completions", "bet_service_expectations"}
    ])
    ensure_schema_updates(engine)
    return True


@st.cache_resource(show_spinner=False)
def _init_db_for_schema(url, schema):
    engine = get_engine(url, schema=schema or None)
    Base.metadata.create_all(engine, tables=[
        table for table in Base.metadata.sorted_tables
        if table.name not in {"bet_service_completions", "bet_service_expectations"}
    ])
    ensure_undo_table(engine)
    ensure_pmt_assignment_changes_table(engine)
    ensure_pm_work_order_analytics_tables(engine)
    ensure_performance_indexes(engine)
    ensure_schema_updates(engine)
    if schema and os.getenv("FIELD_PLANNER_HYBRID") == "true" and engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(text("""
                create table if not exists attachment_content (
                    attachment_id integer primary key references uploaded_files (id) on delete cascade,
                    content bytea not null check (octet_length(content) between 1 and 10485760)
                )
            """))
    seed_core_data()
    return True


def ensure_pmt_assignment_changes_table(engine=None):
    if engine is not None:
        _ensure_pmt_assignment_changes_table_for_engine(engine)
        return True
    schema = current_account_schema() or ""
    _ensure_pmt_assignment_changes_table_for_schema(get_database_url(), schema)
    return True


@st.cache_resource(show_spinner=False)
def _ensure_pmt_assignment_changes_table_for_schema(url, schema):
    engine = get_engine(url, schema=schema or None)
    _ensure_pmt_assignment_changes_table_for_engine(engine)
    return True


def _ensure_pmt_assignment_changes_table_for_engine(engine, *, connection=None):
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        if connection is None:
            _apply_workspace_search_path(conn)
        if engine.dialect.name == "sqlite":
            conn.execute(
                text(
                    """
                    create table if not exists pmt_assignment_changes (
                        id integer primary key autoincrement,
                        store_id integer not null,
                        store_number varchar(80),
                        city varchar(120),
                        state varchar(20),
                        previous_employee_id integer,
                        previous_technician varchar(220) default 'Unassigned',
                        new_employee_id integer,
                        new_technician varchar(220) default 'Unassigned',
                        changed_at timestamp not null,
                        changed_by varchar(220),
                        change_source varchar(120) not null,
                        change_action varchar(120) not null,
                        batch_id varchar(80)
                    )
                    """
                )
            )
        else:
            conn.execute(
                text(
                    """
                    create table if not exists pmt_assignment_changes (
                        id serial primary key,
                        store_id integer not null,
                        store_number varchar(80),
                        city varchar(120),
                        state varchar(20),
                        previous_employee_id integer,
                        previous_technician varchar(220) default 'Unassigned',
                        new_employee_id integer,
                        new_technician varchar(220) default 'Unassigned',
                        changed_at timestamp not null,
                        changed_by varchar(220),
                        change_source varchar(120) not null,
                        change_action varchar(120) not null,
                        batch_id varchar(80)
                    )
                    """
                )
            )
        conn.execute(text("create index if not exists ix_pmt_assignment_changes_changed_at on pmt_assignment_changes (changed_at)"))
        conn.execute(text("create index if not exists ix_pmt_assignment_changes_store on pmt_assignment_changes (store_id, changed_at)"))
        conn.execute(text("create index if not exists ix_pmt_assignment_changes_store_number on pmt_assignment_changes (store_number)"))
        conn.execute(text("create index if not exists ix_pmt_assignment_changes_batch_id on pmt_assignment_changes (batch_id)"))


def ensure_pm_work_order_analytics_tables(engine=None):
    if engine is not None:
        _ensure_pm_work_order_analytics_tables_for_engine(engine)
        return True
    schema = current_account_schema() or ""
    _ensure_pm_work_order_analytics_tables_for_schema(get_database_url(), schema)
    return True


@st.cache_resource(show_spinner=False)
def _ensure_pm_work_order_analytics_tables_for_schema(url, schema):
    engine = get_engine(url, schema=schema or None)
    _ensure_pm_work_order_analytics_tables_for_engine(engine)
    return True


def _ensure_pm_work_order_analytics_tables_for_engine(engine, *, connection=None):
    Base.metadata.create_all(engine if connection is None else connection, tables=[
        table for table in Base.metadata.sorted_tables
        if table.name not in {"bet_service_completions", "bet_service_expectations"}
    ])
    index_statements = [
        "create index if not exists ix_pm_wo_runs_workspace_uploaded on pm_work_order_upload_runs (workspace_key, uploaded_at)",
        "create index if not exists ix_pm_wo_snapshot_workspace_status on pm_work_order_snapshots (workspace_key, normalized_status)",
        "create index if not exists ix_pm_wo_snapshot_workspace_store on pm_work_order_snapshots (workspace_key, store_number)",
        "create index if not exists ix_pm_wo_snapshot_workspace_tech on pm_work_order_snapshots (workspace_key, pm_technician)",
        "create index if not exists ix_pm_wo_snapshot_workspace_category on pm_work_order_snapshots (workspace_key, category)",
        "create index if not exists ix_pm_wo_snapshot_workspace_work_type on pm_work_order_snapshots (workspace_key, work_type)",
        "create index if not exists ix_pm_wo_events_workspace_detected on pm_work_order_change_events (workspace_key, detected_at)",
        "create index if not exists ix_pm_wo_events_workspace_type on pm_work_order_change_events (workspace_key, event_type)",
        "create index if not exists ix_pm_wo_events_workspace_wo on pm_work_order_change_events (workspace_key, work_order_id)",
        "create index if not exists ix_pm_wo_rules_workspace_active on pm_work_order_duration_rules (workspace_key, active)",
    ]
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        if connection is None:
            _apply_workspace_search_path(conn)
        for statement in index_statements:
            conn.execute(text(statement))


def ensure_performance_indexes(engine, *, connection=None):
    if engine.dialect.name != "postgresql":
        return
    index_statements = [
        "create index if not exists ix_stores_active_store_number on stores (active, store_number)",
        "create index if not exists ix_stores_active_city on stores (active, city)",
        "create index if not exists ix_stores_active_brand_team on stores (active, assigned_brand_team_id)",
        "create index if not exists ix_stores_active_pmt_employee on stores (active, assigned_pmt_employee_id)",
        "create index if not exists ix_stores_active_calibration_employee on stores (active, assigned_calibration_employee_id)",
        "create index if not exists ix_stores_active_calibration_team on stores (active, assigned_calibration_team_id)",
        "create index if not exists ix_schedule_items_store_date on schedule_items (store_id, schedule_date desc)",
        "create index if not exists ix_schedule_items_status_date on schedule_items (status, schedule_date)",
        "create index if not exists ix_schedule_items_work_date_status on schedule_items (work_type, schedule_date, status)",
        "create index if not exists ix_schedule_items_employee_work_status on schedule_items (employee_id, work_type, status)",
        "create index if not exists ix_schedule_items_team_work_date on schedule_items (team_id, work_type, schedule_date)",
        "create index if not exists ix_deferred_work_orders_store_status on deferred_work_orders (store_id, status)",
        "create index if not exists ix_followups_store_status on followups (store_id, status)",
        "create index if not exists ix_uploaded_files_related on uploaded_files (related_table, related_id)",
        "create index if not exists ix_map_areas_active_type_team on map_areas (active, area_type, team_id)",
        "create index if not exists ix_employees_active_role_name on employees (active, role, full_name)",
        "create index if not exists ix_pmt_assignment_changes_changed_at on pmt_assignment_changes (changed_at)",
        "create index if not exists ix_pmt_assignment_changes_store on pmt_assignment_changes (store_id, changed_at)",
        "create index if not exists ix_landscaping_vendors_normalized on landscaping_vendors (normalized_name)",
        "create index if not exists ix_store_landscaping_store on store_landscaping_assignments (store_id)",
        "create index if not exists ix_store_landscaping_vendor on store_landscaping_assignments (landscaping_vendor_id)",
        "create index if not exists ix_landscaping_import_runs_uploaded on landscaping_import_runs (imported_at)",
    ]
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        for statement in index_statements:
            conn.execute(text(statement))


def ensure_undo_table(engine=None, *, connection=None):
    engine = connection.engine if connection is not None else engine or get_engine(get_database_url())
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        conn.execute(
            text(
                """
                create table if not exists undo_snapshots (
                    id integer primary key autoincrement,
                    action_label varchar(255) not null,
                    table_names text not null,
                    snapshot_json text not null,
                    created_at timestamp not null
                )
                """
                if engine.dialect.name == "sqlite"
                else """
                create table if not exists undo_snapshots (
                    id serial primary key,
                    action_label varchar(255) not null,
                    table_names text not null,
                    snapshot_json text not null,
                    created_at timestamp not null
                )
                """
            )
        )


def provision_react_workspace(connection, account_slug):
    schema = _quote_identifier("fp_" + account_slug)
    connection.execute(text(f"create schema {schema}"))
    connection.execute(text(f"set local search_path to {schema}"))
    ensure_react_workspace_tables(connection)


def ensure_react_workspace_tables(connection):
    from src.equipment_reporting_models import EquipmentReportingBase

    engine = connection.engine
    Base.metadata.create_all(connection)
    EquipmentReportingBase.metadata.create_all(connection)
    # Use the release migration inside this workspace's provisioning transaction.
    target = connection.scalar(text("select current_schema()"))
    if not target or not re.fullmatch(r"fp_[a-z0-9_]+", target):
        raise ValueError("GPS provisioning requires an active workspace schema.")
    migration = Path(__file__).resolve().parents[1] / "database_migrations" / "gps.sql"
    connection.execute(text("select set_config('field_planner.gps_target', :schema, true)"), {"schema": target})
    connection.execute(text(migration.read_text(encoding="utf8")))
    connection.execute(text("reset field_planner.gps_target"))
    connection.execute(text("select set_config('field_planner.visit_target', :schema, true)"), {"schema": target})
    connection.execute(text(migration.with_name("react_personal_visits.sql").read_text(encoding="utf8")))
    connection.execute(text("reset field_planner.visit_target"))
    connection.execute(text("select set_config('field_planner.turnover_target', :schema, true)"), {"schema": target})
    connection.execute(text(migration.with_name("react_turnover_v1.sql").read_text(encoding="utf8")))
    connection.execute(text("reset field_planner.turnover_target"))
    ensure_undo_table(connection=connection)
    ensure_schema_updates(engine, connection=connection)
    _ensure_pmt_assignment_changes_table_for_engine(engine, connection=connection)
    _ensure_pm_work_order_analytics_tables_for_engine(engine, connection=connection)
    ensure_performance_indexes(engine, connection=connection)
    connection.execute(text("""
        create table if not exists attachment_content (
            attachment_id integer primary key references uploaded_files (id) on delete cascade,
            content bytea not null check (octet_length(content) between 1 and 10485760)
        )
    """))


def ensure_schema_updates(engine, *, connection=None):
    store_columns = {
        "store_name": "VARCHAR(200)",
        "assigned_calibration_employee_id": "INTEGER",
        "assigned_calibration_team_id": "INTEGER",
        "service_type": "VARCHAR(80) DEFAULT 'Standard'",
        "store_status": "VARCHAR(80) DEFAULT 'Not Started'",
        "priority": "VARCHAR(40) DEFAULT 'Medium'",
    }
    employee_columns = {
        "monthly_pmt_store_target": "INTEGER DEFAULT 10",
        "truck_number": "VARCHAR(80)",
        "drop_ship_store_id": "INTEGER REFERENCES stores(id) ON DELETE SET NULL",
        "base_city": "VARCHAR(120)",
        "base_state": "VARCHAR(20)",
        "base_latitude": "FLOAT",
        "base_longitude": "FLOAT",
    }
    schedule_item_columns = {
        "schedule_source": "VARCHAR(160)",
        "pmt_schedule_run_id": "INTEGER",
        "cycle_label": "VARCHAR(160)",
    }
    dwo_columns = {
        "work_order_type": "VARCHAR(120)",
        "completed_team_id": "INTEGER",
    }
    followup_columns = {
        "followup_type": "VARCHAR(80)",
        "related_person": "VARCHAR(180)",
        "external_contact": "VARCHAR(180)",
        "organization": "VARCHAR(180)",
        "vendor": "VARCHAR(180)",
        "date_opened": "DATE",
        "last_followup_date": "DATE",
        "next_followup_date": "DATE",
        "due_date": "DATE",
        "completed_date": "DATE",
        "resolution_notes": "TEXT",
        "internal_notes": "TEXT",
    }
    map_area_columns = {
        "team_members": "TEXT",
        "home_base": "VARCHAR(255)",
        "assigned_store_ids": "TEXT",
    }
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        if connection is None:
            _apply_workspace_search_path(conn)
        inspector = inspect(conn)
        existing = {column["name"] for column in inspector.get_columns("stores")}
        employee_existing = {column["name"] for column in inspector.get_columns("employees")}
        schedule_item_existing = {column["name"] for column in inspector.get_columns("schedule_items")}
        dwo_existing = {column["name"] for column in inspector.get_columns("deferred_work_orders")}
        followup_existing = {column["name"] for column in inspector.get_columns("followups")}
        map_area_existing = {column["name"] for column in inspector.get_columns("map_areas")}
        for column_name, column_type in store_columns.items():
            if column_name not in existing:
                conn.execute(text(f"ALTER TABLE stores ADD COLUMN {column_name} {column_type}"))
        for column_name, column_type in employee_columns.items():
            if column_name not in employee_existing:
                conn.execute(text(f"ALTER TABLE employees ADD COLUMN {column_name} {column_type}"))
        for column_name, column_type in schedule_item_columns.items():
            if column_name not in schedule_item_existing:
                conn.execute(text(f"ALTER TABLE schedule_items ADD COLUMN {column_name} {column_type}"))
        for column_name, column_type in dwo_columns.items():
            if column_name not in dwo_existing:
                conn.execute(text(f"ALTER TABLE deferred_work_orders ADD COLUMN {column_name} {column_type}"))
        for column_name, column_type in followup_columns.items():
            if column_name not in followup_existing:
                conn.execute(text(f"ALTER TABLE followups ADD COLUMN {column_name} {column_type}"))
        for column_name, column_type in map_area_columns.items():
            if column_name not in map_area_existing:
                conn.execute(text(f"ALTER TABLE map_areas ADD COLUMN {column_name} {column_type}"))


def make_session():
    return sessionmaker(bind=get_engine(get_database_url()), autoflush=False, autocommit=False, future=True)


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _tracked_table_names(session):
    names = set()
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        table_name = getattr(getattr(obj, "__table__", None), "name", None)
        if table_name and table_name not in {"audit_log", "undo_snapshots"}:
            names.add(table_name)
    return sorted(names)


def _snapshot_tables(conn, table_names, action_label="Database change"):
    if not table_names or st.session_state.get("_undo_restore_active") or st.session_state.get("_undo_snapshot_suppressed"):
        return
    ensure_undo_table(conn.engine)
    write_undo_snapshot(conn, table_names, action_label)


def write_undo_snapshot(conn, table_names, action_label):
    snapshot = {}
    valid_tables = set(Base.metadata.tables)
    for table_name in table_names:
        if table_name not in valid_tables:
            continue
        rows = conn.execute(text(f"select * from {table_name}")).mappings().all()
        snapshot[table_name] = [dict(row) for row in rows]
    if not snapshot:
        return
    conn.execute(
        text(
            """
            insert into undo_snapshots (action_label, table_names, snapshot_json, created_at)
            values (:action_label, :table_names, :snapshot_json, :created_at)
            """
        ),
        {
            "action_label": action_label[:255],
            "table_names": ", ".join(snapshot.keys()),
            "snapshot_json": json.dumps(snapshot, default=_json_default),
            "created_at": datetime.utcnow(),
        },
    )


@contextmanager
def session_scope(action_label="Database change"):
    Session = make_session()
    session = Session()
    try:
        _apply_workspace_search_path(session.connection())
        yield session
        changed_tables = _tracked_table_names(session)
        if changed_tables and not session.info.get("work_order_undo"):
            _snapshot_tables(session.connection(), changed_tables, action_label=action_label)
        session.commit()
        if changed_tables or session.info.get("work_order_undo"):
            st.cache_data.clear()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def latest_undo_snapshot():
    try:
        schema = ensure_workspace_schema()
        engine = get_engine(get_database_url(), schema=schema)
        ensure_undo_table(engine)
        with engine.connect() as conn:
            _apply_workspace_search_path(conn, schema)
            row = conn.execute(
                text(
                    """
                    select id, action_label, table_names, created_at
                    from undo_snapshots
                    where coalesce(action_label,'') not in ('Archived work order reversal','Work order data part v1')
                    order by id desc
                    limit 1
                    """
                )
            ).mappings().first()
        return dict(row) if row else None
    except Exception:
        return None


def restore_latest_undo_snapshot(expected_id=None):
    schema = ensure_workspace_schema()
    engine = get_engine(get_database_url(), schema=schema)
    ensure_undo_table(engine)
    sorted_names = [table.name for table in Base.metadata.sorted_tables if table.name != "audit_log"]
    with engine.begin() as conn:
        _apply_workspace_search_path(conn, schema)
        row = conn.execute(
            text(
                """
                select id, action_label, case when action_label='Work order import v1' then null else snapshot_json end snapshot_json
                from undo_snapshots
                where coalesce(action_label,'') not in ('Archived work order reversal','Work order data part v1')
                order by id desc
                limit 1
                """
            )
        ).mappings().first()
        if not row:
            return False, "There is no saved change to undo."
        if expected_id is not None and row["id"] != expected_id:
            return False, "The latest change has changed. Review it again."
        if row["action_label"] == "Work order import v1":
            return False, "Review this upload in React Undo last change to archive and reverse it safely."
        try:
            snapshot = json.loads(row["snapshot_json"])
        except (TypeError, ValueError):
            return False, "The saved change is unreadable. Nothing was changed."
        if not isinstance(snapshot, dict):
            return False, "The saved change is unreadable. Nothing was changed."
        if row["action_label"] == "PMT cycle assignment changes":
            return False, "This older undo point omits the published route. Review the schedule and assignments together."
        if (row["action_label"] == "PM work order upload" and "pm_work_order_snapshots" in snapshot
                and "pm_work_order_upload_runs" not in snapshot):
            return False, "This older undo point lacks upload history. Nothing was changed."
        if conn.dialect.name == "postgresql" or "schedule_changes_v1" in snapshot:
            from sqlalchemy.orm import Session
            from src.auth import accessible_accounts
            from src.react_undo import latest

            context = get_effective_account_context()
            slug = context.get("effective_account_slug")
            username = context.get("authenticated_account_slug")
            if not username or not slug or schema != "fp_" + slug or conn.dialect.name != "postgresql":
                return False, "Select the original workspace to review this change."
            try:
                with Session(bind=conn, join_transaction_mode="create_savepoint") as active:
                    active.execute(text("set local lock_timeout = '2s'"))
                    users = active.execute(text("""
                        select id, username, account_slug, account_role, manager_user_id, active
                        from public.app_users order by id for share
                    """)).mappings().all()
                    actor = next((user for user in users if user["account_slug"] == username
                                  and str(user["id"]) == str(context.get("authenticated_user_id"))
                                  and user["active"]), None)
                    if not actor or not any(
                        user["account_slug"] == slug and str(user["id"]) == str(context.get("effective_user_id"))
                        for user in accessible_accounts(users, actor["id"], actor["account_role"])
                    ):
                        return False, "You no longer have access to this workspace."
                    active.execute(text("lock table undo_snapshots in share row exclusive mode"))
                    if active.scalar(text("""select max(id) from undo_snapshots where coalesce(action_label,'')
                            not in ('Archived work order reversal','Work order data part v1')""")) != row["id"]:
                        return False, "The latest change has changed. Review it again."
                    review = latest(active, schema, actor, slug=slug)
                    if not review.get("tables"):
                        return False, "This change cannot be restored."
                    latest(active, schema, actor, {"version": review["version"], "confirmation": "UNDO"}, slug=slug)
                    active.commit()
            except PermissionError:
                return False, "Only an administrator can undo this workspace action."
            except (ValueError, SQLAlchemyError):
                return False, "A later edit or linked record prevents this undo. No changes were made."
            return True, f"Undid last change: {row['action_label']}"
        table_names = [name for name in sorted_names if name in snapshot]
        st.session_state["_undo_restore_active"] = True
        try:
            for table_name in reversed(table_names):
                conn.execute(text(f"delete from {table_name}"))
            for table_name in table_names:
                rows = snapshot.get(table_name, [])
                if not rows:
                    continue
                columns = list(rows[0].keys())
                col_sql = ", ".join(columns)
                value_sql = ", ".join([f":{column}" for column in columns])
                for row_data in rows:
                    conn.execute(text(f"insert into {table_name} ({col_sql}) values ({value_sql})"), row_data)
            conn.execute(text("delete from undo_snapshots where id = :id"), {"id": row["id"]})
        finally:
            st.session_state.pop("_undo_restore_active", None)
    return True, f"Undid last change: {row['action_label']}"


def _params_cache_key(params):
    return json.dumps(params or {}, default=_json_default, sort_keys=True)


def _database_cache_key(url):
    return hashlib.sha256(str(url or "").encode("utf-8")).hexdigest()


@st.cache_data(show_spinner=False, ttl=180)
def _cached_read_sql(url_key, schema, sql, params_json):
    engine = get_engine(get_database_url(), schema=schema)
    params = json.loads(params_json or "{}")
    with engine.connect() as conn:
        _apply_workspace_search_path(conn, schema)
        return pd.read_sql(text(sql), conn, params=params)


def safe_query(sql, params=None, use_cache=True):
    try:
        url = get_database_url()
        schema = current_account_schema() or ""
        if use_cache:
            return _cached_read_sql(_database_cache_key(url), schema, sql, _params_cache_key(params))
        engine = get_engine(url, schema=schema)
        with engine.connect() as conn:
            _apply_workspace_search_path(conn, schema)
            return pd.read_sql(text(sql), conn, params=params or {})
    except Exception as exc:
        LOGGER.exception("Database query failed. SQL=%s params=%s", sql, params or {})
        st.error(f"Database query failed: {exc}")
        return pd.DataFrame()


def log_action(action_type, table_name=None, record_id=None, description=""):
    try:
        with session_scope() as session:
            session.add(
                AuditLog(
                    action_type=action_type,
                    table_name=table_name,
                    record_id=record_id,
                    description=description,
                )
            )
    except Exception:
        pass


def past_scheduled_items(today):
    return select(ScheduleItem).where(
        ScheduleItem.work_type.in_(("Brand Enhancement", "Calibration")),
        ScheduleItem.status.in_(("Scheduled", "In Progress")),
        ScheduleItem.rain_delay.is_(False), ScheduleItem.schedule_date < today,
    )


def auto_complete_schedule_items(session, today, *, reviewed_ids=None):
    statement = past_scheduled_items(today)
    if reviewed_ids is not None:
        statement = statement.where(ScheduleItem.id.in_(reviewed_ids))
    items = session.scalars(statement).all()
    for item in items:
        item.status = "Completed"
    return len(items)


def apply_automatic_schedule_completion():
    """Mark normal past scheduled work completed without showing a separate user-facing status."""
    today = date.today()
    run_key = f"_auto_schedule_completion_{current_account_schema() or 'local'}_{today.isoformat()}"
    if st.session_state.get(run_key):
        return 0
    updated = 0
    try:
        with session_scope() as session:
            updated = auto_complete_schedule_items(session, today)
        if updated:
            log_action(
                "schedule items auto completed",
                "schedule_items",
                description=f"{updated} scheduled item(s) marked Completed after scheduled period passed with no recorded exception.",
            )
    except Exception:
        pass
    st.session_state[run_key] = True
    return updated


def seed_core_data():
    return


def table_exists(table_name):
    engine = get_engine(get_database_url())
    if engine is None:
        return False
    return inspect(engine).has_table(table_name)


def active_employees():
    return safe_query(
        """
        select e.id, e.full_name, e.employee_number, e.role, e.team_id, t.team_name
        from employees e
        left join teams t on t.id = e.team_id
        where e.active = true
        order by e.full_name
        """
    )


def teams(active_only=True):
    where = "where active = true" if active_only else ""
    return safe_query(f"select id, team_name, team_type, city, state, active from teams {where} order by team_name")


def teams_for_work_group(group, active_only=True):
    assignment_fields = {
        "Brand Enhancement": "assigned_brand_team_id",
        "PMT": "assigned_pmt_team_id",
        "Calibration": "assigned_calibration_team_id",
    }
    assignment_field = assignment_fields.get(group)
    if not assignment_field:
        return teams(active_only=active_only)
    active_filter = "t.active = true and" if active_only else ""
    return safe_query(
        f"""
        select distinct t.id, t.team_name, t.team_type, t.city, t.state, t.active
        from teams t
        where {active_filter}
          (
            t.team_type = :group
            or (
              coalesce(t.team_type, '') in ('', 'Other')
              and exists (
                select 1
                from stores s
                where s.active = true
                  and s.{assignment_field} = t.id
              )
            )
          )
        order by t.team_name
        """,
        {"group": group},
    )


def stores_for_select():
    return safe_query("select id, store_number, address, city, state from stores where active = true order by store_number")


def dashboard_counts(*, engine=None, schema=None):
    from src.dashboard_schedule import schedule_activity
    from src.schedule_views import CURRENT_SCHEDULE
    from src.territory_assignments import employee_role_matches

    today = date.today()
    engine = engine if engine is not None else get_engine(get_database_url())
    with engine.connect() as conn:
        _apply_workspace_search_path(conn, schema)
        row = conn.execute(
            text(
                f"""
                select
                    (select count(*) from employees where active = true) as active_employees,
                    count(*) as active_stores,
                    count(assigned_pmt_employee_id) as pmt_assigned,
                    count(assigned_calibration_employee_id) as calibration_assigned,
                    count(*) filter (where trim(coalesce(service_type,'Standard')) = 'Standard') as standard_stores,
                    count(assigned_brand_team_id) filter (where trim(coalesce(service_type,'Standard')) = 'Standard') as bet_assigned,
                    (select count(*) from followups where status not in ('Completed','Cancelled')) as open_followups,
                    (select count(*) from followups where status not in ('Completed','Cancelled') and coalesce(due_date,next_followup_date) < :today) as overdue_followups,
                    (select count(*) from calloff_pto where event_date <= :today and coalesce(end_date,event_date) >= :today and lower(trim(coalesce(status, ''))) not in ('denied','cancelled','canceled')) as off_today,
                    (select count(*) from deferred_work_orders where status = 'Available') as deferred_available,
                    (select count(*) from schedule_items si where si.status = 'Needs Rescheduled'
                        {CURRENT_SCHEDULE}) as needs_rescheduled
                from stores where active = true
                """
            ),
            {"today": today},
        ).mappings().one()
        staffing = conn.execute(text("""
            select e.role, count(*) as people, count(absent.employee_id) as off
            from employees e left join (
                select distinct employee_id from calloff_pto where event_date <= :today
                  and coalesce(end_date,event_date) >= :today
                  and lower(trim(coalesce(status,''))) not in ('denied','cancelled','canceled')
            ) absent on absent.employee_id=e.id
            where e.active=true group by e.role
        """), {"today": today}).mappings().all()
        activity = schedule_activity(
            lambda sql, params: pd.read_sql_query(text(sql), conn, params=params), today, current_only=schema is not None
        )
    counts = {key: int(row[key] or 0) for key in row.keys()}
    counts["active_off_today"] = sum(item["off"] for item in staffing)
    counts["coverage"] = []
    for key, group in (("pmt", "PMT"), ("bet", "Brand Enhancement"), ("calibration", "Calibration")):
        members = [item for item in staffing if employee_role_matches(item["role"], group)]
        counts["coverage"].append({
            "layer": key, "service": group, "technicians": sum(item["people"] for item in members),
            "off": sum(item["off"] for item in members),
            "stores": counts["standard_stores" if key == "bet" else "active_stores"],
            "assigned": counts[key + "_assigned"],
        })
    daily = activity["counts"]
    counts.update(activity=activity, scheduled_today=daily["brand_today"] + daily["calibration_today"],
                  completed_week=daily["brand_completed_week"] + daily["calibration_completed_week"])
    return counts


def scalar(sql, params=None):
    engine = get_engine(get_database_url())
    if engine is None:
        return 0
    with engine.connect() as conn:
        _apply_workspace_search_path(conn)
        return conn.execute(text(sql), params or {}).scalar() or 0
