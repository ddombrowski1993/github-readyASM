"""Read-only deployment preflight, with an explicit additive migration action."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ("react_api_sessions.sql", "react_attachment_content.sql")
PRODUCTION_ID = "field-planner-production"
APPLICATION_SCHEMAS = "(n.nspname = 'public' or n.nspname ~ '^fp_[a-z0-9_]+$')"


def check_identity(connection, expected):
    identity = connection.scalar(text("""
        select metadata_value from public.app_metadata where metadata_key = 'database_instance_id'
    """))
    if identity != expected:
        raise ValueError("Database identity mismatch. No migration was run.")
    if expected == PRODUCTION_ID and connection.scalar(text("select current_database()")) != "fieldplanner":
        raise ValueError("Production database name mismatch. No migration was run.")


def counts(connection, statement):
    return tuple(connection.execute(text(statement)).one())


def permissions(connection):
    schemas, usable, creatable = counts(connection, f"""
        select count(*), count(*) filter (where has_schema_privilege(n.oid, 'USAGE')),
               count(*) filter (where has_schema_privilege(n.oid, 'CREATE'))
        from pg_namespace n where {APPLICATION_SCHEMAS}
    """)
    tables, writable, owned = counts(connection, f"""
        select count(*), count(*) filter (where
            has_table_privilege(c.oid, 'SELECT') and has_table_privilege(c.oid, 'INSERT')
            and has_table_privilege(c.oid, 'UPDATE') and has_table_privilege(c.oid, 'DELETE')),
            count(*) filter (where pg_has_role(c.relowner, 'USAGE'))
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where {APPLICATION_SCHEMAS} and c.relkind in ('r', 'p')
    """)
    sequences, usable_sequences = counts(connection, f"""
        select count(*), count(*) filter (where has_sequence_privilege(c.oid, 'SELECT')
            and has_sequence_privilege(c.oid, 'USAGE') and has_sequence_privilege(c.oid, 'UPDATE'))
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where {APPLICATION_SCHEMAS} and c.relkind = 'S'
    """)
    accounts = connection.scalar(text("select count(*) from public.app_users"))
    can_create_workspace = connection.scalar(text("select has_database_privilege(current_user, current_database(), 'CREATE')"))
    print(f"Application schemas {schemas}; usable {usable}; creatable {creatable}.")
    print(f"Application tables {tables}; read/write {writable}; ownership privileges {owned}.")
    print(f"Application sequences {sequences}; usable {usable_sequences}. Accounts {accounts}.")
    print(f"Can create a workspace: {can_create_workspace}.")
    return (schemas > 1 and usable == creatable == schemas and tables > 0 and tables == writable == owned
            and sequences == usable_sequences and accounts > 0 and can_create_workspace)


def report_credential_dependencies(connection):
    for role in ("fieldplanner_user", "fieldplanner_user_v2"):
        row = connection.execute(text(f"""
            select r.rolcanlogin, pg_has_role(r.oid, 'USAGE'),
                   (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
                    where {APPLICATION_SCHEMAS} and c.relowner = r.oid and c.relkind in ('r', 'p', 'S')),
                   (select count(*) from pg_namespace n where {APPLICATION_SCHEMAS} and n.nspowner = r.oid)
            from pg_roles r where r.rolname = :role
        """), {"role": role}).one_or_none()
        if row is None:
            print(f"{role}: role absent.")
        else:
            login, inherits, objects, schemas = row
            print(f"{role}: login={login}; inherited={inherits}; owned tables/sequences={objects}; owned schemas={schemas}.")


def readiness(connection):
    session_ready = connection.scalar(text("select to_regclass('public.fp_react_sessions') is not null"))
    legacy, unavailable = counts(connection, """
        with workspaces as (
            select n.nspname from pg_namespace n join pg_class c on c.relnamespace = n.oid
            where n.nspname ~ '^fp_[a-z0-9_]+$' and c.relname = 'uploaded_files' and c.relkind = 'r'
        )
        select count(*), count(*) filter (where to_regclass(format('%I.attachment_content', nspname)) is null)
        from workspaces
    """)
    print(f"Session table present: {session_ready}. Attachment storage: {legacy - unavailable}/{legacy} workspaces.")
    return session_ready and legacy > 0 and unavailable == 0


def gps_readiness(connection):
    """Inspect the same workspace set as gps.sql without reading private GPS records."""
    expected = {
        "gps_batches": "id actor at filename fingerprint parser profile_id profile layout receipt content removed_at removed_by",
        "gps_rows": "batch_id row_num raw outcome reason",
        "gps_events": "id identity_key start_at end_at evidence",
        "gps_support": "batch_id row_num event_id",
        "gps_analysis": "id actor at kind data",
    }
    indexes = {
        "gps_current_fingerprint": ("gps_batches", True),
        "gps_events_period": ("gps_events", False),
        "gps_event_lineage": ("gps_support", False),
        "gps_history": ("gps_analysis", False),
    }
    workspaces = {}
    for row in connection.execute(text("""
        select n.nspname, c.relname, a.attname
        from pg_namespace n
        join pg_class s on s.relnamespace = n.oid and s.relname = 'stores' and s.relkind = 'r'
        left join pg_class c on c.relnamespace = n.oid and c.relkind = 'r' and c.relname like 'gps_%'
        left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
        where n.nspname ~ '^fp_[a-z0-9_]+$'
    """)):
        columns, _ = workspaces.setdefault(row.nspname, ({}, {}))
        columns.setdefault(row.relname, set()).add(row.attname)
    for schema, index, table, unique in connection.execute(text("""
        select n.nspname, i.relname, t.relname, x.indisunique
        from pg_index x join pg_class i on i.oid=x.indexrelid
        join pg_class t on t.oid=x.indrelid join pg_namespace n on n.oid=t.relnamespace
        where x.indisvalid and x.indisready and i.relname like 'gps_%'
    """)):
        if schema in workspaces:
            workspaces[schema][1][index] = (table, unique)
    ready = sum(
        all(set(names.split()) <= columns.get(table, set()) for table, names in expected.items())
        and all(actual.get(name) == spec for name, spec in indexes.items())
        for columns, actual in workspaces.values()
    )
    print(f"GPS tables and indexes ready in {ready}/{len(workspaces)} workspaces.")
    return bool(workspaces) and ready == len(workspaces)


def visit_readiness(connection):
    from src.personal_schema import ready

    schemas = list(connection.scalars(text("""
        select distinct n.nspname from pg_namespace n join pg_class c on c.relnamespace=n.oid
        where n.nspname ~ '^fp_[a-z0-9_]+$' and c.relkind='r' and c.relname in ('stores','site_visits')
    """)))
    count = sum(ready(connection, schema) for schema in schemas)
    print(f"Personal Site Visits ready in {count}/{len(schemas)} workspaces.")
    return bool(schemas) and count == len(schemas)


def turnover_readiness(connection):
    """Check the shared template and each store workspace without reading survey content."""
    expected = {
        "react_turnover_templates": {
            "int4": "version published_by", "timestamptz": "published_at", "jsonb": "form",
        },
        "turnover_surveys": {
            "uuid": "id source_id request_id",
            "int4": "workspace_id surveyed_by store_id template_version version section answered applicable",
            "text": "asm store_number address city state survey_type status request_digest",
            "date": "survey_date", "timestamptz": "created_at updated_at completed_at",
            "jsonb": "answers notes",
        },
    }
    tables = {}
    for schema, column, kind in connection.execute(text("""
        with targets as (
            select 'public' as schema_name, 'react_turnover_templates' as table_name
            union all
            select n.nspname, 'turnover_surveys'
            from pg_namespace n join pg_class s on s.relnamespace = n.oid
            where n.nspname ~ '^fp_[a-z0-9_]+$' and s.relname = 'stores' and s.relkind = 'r'
        )
        select t.schema_name, a.attname, p.typname
        from targets t join pg_namespace n on n.nspname = t.schema_name
        left join pg_class c on c.relnamespace = n.oid and c.relname = t.table_name and c.relkind = 'r'
        left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
        left join pg_type p on p.oid = a.atttypid
    """)):
        tables.setdefault(schema, {})[column] = kind

    def complete(schema, table):
        return all(tables[schema].get(name) == kind
                   for kind, names in expected[table].items() for name in names.split())

    indexes = {}
    for schema, index, primary, unique, key in connection.execute(text("""
        select n.nspname, i.relname, x.indisprimary, x.indisunique, a.attname
        from pg_index x join pg_class i on i.oid = x.indexrelid
        join pg_class t on t.oid = x.indrelid join pg_namespace n on n.oid = t.relnamespace
        left join pg_attribute a on a.attrelid = t.oid and a.attnum = x.indkey[0]
        where x.indisvalid and x.indisready and
            ((t.relname = 'turnover_surveys' and n.nspname ~ '^fp_[a-z0-9_]+$') or
             (t.relname = 'react_turnover_templates' and n.nspname = 'public'))
          and (not x.indisunique or (x.indnkeyatts = 1 and x.indpred is null))
    """)):
        keys = indexes.setdefault(schema, set())
        keys.add(index)
        if primary or unique:
            keys.add(("primary" if primary else "unique", key))
    shared = (complete("public", "react_turnover_templates")
              and ("primary", "version") in indexes.get("public", set()))
    areas = tables.keys() - {"public"}
    required = {"turnover_store_history", "turnover_recent", "turnover_completed",
                ("primary", "id"), ("unique", "request_id")}
    ready = sum(complete(schema, "turnover_surveys") and required <= indexes.get(schema, set())
                for schema in areas)
    print(f"Survey templates ready: {shared}. Survey storage ready in {ready}/{len(areas)} workspaces.")
    return shared and bool(areas) and ready == len(areas)


def forms_readiness(connection):
    required = set("""
        fa_settings fa_members fa_sessions fa_forms fa_versions fa_grants fa_links
        fa_assignments fa_responses fa_edits fa_files fa_turnover fa_followups
        fa_membership fa_membership_history fa_catalog_events fa_favorites
        fa_employee fa_own fa_granted fa_link_form fa_inbox fa_area fa_counts
        fa_participant fa_job fa_person fa_invitation fa_evidence fa_membership_issuer
        fa_membership_jobs fa_folder fa_official fa_editors fa_catalog_activity
        fa_queue fa_delegated fa_live_adoption fa_needs_review
    """.split())
    found = set(connection.scalars(text("""
        select c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace
        left join pg_index i on i.indexrelid=c.oid
        where n.nspname='public' and c.relname like 'fa%'
          and (c.relkind='r' or i.indisvalid)
    """)))
    columns = set(connection.scalars(text("""
        select column_name from information_schema.columns
        where table_schema='public' and table_name='fa_forms'
    """)))
    expected = set("""last_save shared_version approved_version nominated locked admin_editors
        policy_revision creator_id creator_name proposal sharing official rules allow_copy""".split())
    ready = (required <= found and expected <= columns and connection.scalar(text("""
        select exists(select from public.fa_settings where id) and exists(
            select from information_schema.columns where table_schema='public'
            and table_name='fa_responses' and column_name='superseded')
    """)))
    print("Forms schema ready." if ready else "Forms schema pending.")
    return ready


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--forms", action="store_true", help="Select only Forms and Assessments storage.")
    scope.add_argument("--turnover", action="store_true", help="Select only New Site Turnover Survey storage.")
    scope.add_argument("--personal-visits", action="store_true", help="Select only personal Site Visits storage.")
    scope.add_argument("--gps", action="store_true", help="Select only GPS storage. Default scope is sessions and attachments.")
    parser.add_argument("--apply", action="store_true", help="Apply the selected additive migration scope to the verified database.")
    args = parser.parse_args()
    expected = os.environ.get("FIELD_PLANNER_DATABASE_INSTANCE_ID", "")
    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if not url or not expected:
        raise ValueError("Set DATABASE_URL and FIELD_PLANNER_DATABASE_INSTANCE_ID in the process environment.")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or "options" in parsed.query:
        raise ValueError("Use the direct PostgreSQL URL without custom startup options.")
    if expected == PRODUCTION_ID and not (parsed.host or "").startswith("dpg-"):
        raise ValueError("Production preflight requires the Render PostgreSQL endpoint.")
    engine = create_engine(parsed, hide_parameters=True)
    try:
        with engine.begin() as connection:
            if not args.apply:
                connection.execute(text("set transaction read only"))
            check_identity(connection, expected)
            if args.forms and args.apply:
                connection.execute(text("set local lock_timeout = '5s'"))
                connection.execute(text("select pg_advisory_xact_lock(347722, 1)"))
                if forms_readiness(connection):
                    return 0
            if not permissions(connection):
                raise ValueError("The connected role did not pass the permission preflight.")
            if expected == PRODUCTION_ID:
                report_credential_dependencies(connection)
            check, files, label = readiness, MIGRATIONS, "Both migrations"
            if args.forms:
                check, files, label = forms_readiness, ("react_forms_v1.sql",), "Forms migration"
            elif args.gps:
                check, files, label = gps_readiness, ("gps.sql",), "GPS migration"
            elif args.turnover:
                check, files, label = turnover_readiness, ("react_turnover_v1.sql",), "Turnover survey migration"
            elif args.personal_visits:
                if connection.dialect.server_version_info < (15,):
                    raise ValueError("Personal visits require PostgreSQL 15 or later.")
                check, files, label = visit_readiness, ("react_personal_visits.sql",), "Personal visits migration"
            if args.apply:
                connection.execute(text("set local lock_timeout = '5s'"))
                connection.execute(text("set local statement_timeout = '45s'"))
                for filename in files:
                    sql = (ROOT / "database_migrations" / filename).read_text()
                    # Startup approval covers only this reviewed migration.
                    if args.forms and sha256(sql.encode()).hexdigest() != (
                        "f7e39f7c9a2b285a27b0a67b1be3de53cde9ea248c8449a4704e559083874e0d"
                    ):
                        raise ValueError("Forms migration differs from the approved release.")
                    connection.execute(text(sql))
            ready = check(connection)
            if args.apply and not ready:
                raise ValueError("Schema verification failed. The transaction was rolled back.")
        if args.apply:
            print(f"{label} committed. Repeat without --apply to confirm readiness.")
        elif not ready:
            print("The additive migrations are pending. No data was modified.")
            return 2
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    try:
        sys.exit(main())
    except ValueError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Database preparation failed ({type(error).__name__}); review database permissions and availability.", file=sys.stderr)
        sys.exit(1)
