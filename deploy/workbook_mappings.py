"""Run manually in the existing Render service. The default is read-only."""
import argparse
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from deploy.database import check_identity, PRODUCTION_ID, ROOT
from src.store_import_mapping import mapping_storage_status

FILES = {
    "stores": "react_store_import_patterns.sql",
    "employees": "react_employee_import_patterns.sql",
}


def verified_endpoint(environment):
    if (environment.get("FIELD_PLANNER_ENV") != "production"
            or environment.get("FIELD_PLANNER_DATABASE_INSTANCE_ID") != PRODUCTION_ID):
        raise RuntimeError("Production identity is not configured.")
    url = make_url(environment.get("DATABASE_URL", ""))
    if (url.drivername not in {"postgres", "postgresql", "postgresql+psycopg", "postgresql+psycopg2"}
            or url.database != "fieldplanner" or not re.fullmatch(r"dpg-[a-z0-9]+-[a-z]", url.host or "")
            or url.port not in (None,5432) or not url.username or not url.password
            or set(url.query) - {"sslmode"} or url.query.get("sslmode","require") not in ("require","verify-ca","verify-full")):
        raise RuntimeError("Expected the internal PostgreSQL connection.")
    return url.set(drivername="postgresql+psycopg")


def prepare(connection, *, apply=False, expected=PRODUCTION_ID):
    if not apply:
        connection.execute(text("set transaction read only"))
    connection.execute(text("set local lock_timeout = '5s'"))
    connection.execute(text("set local statement_timeout = '30s'"))
    check_identity(connection, expected)
    if apply:
        connection.execute(text("select pg_advisory_xact_lock(hashtext('field_planner_workbook_mappings'))"))
    statuses = {kind:mapping_storage_status(connection, kind) for kind in FILES}
    if not apply:
        return statuses
    if any(value not in ("database", "temporary") for value in statuses.values()):
        raise RuntimeError("Existing mapping storage is incompatible or access is restricted.")
    for kind, state in statuses.items():
        if state == "temporary":
            connection.execute(text((ROOT / "database_migrations" / FILES[kind]).read_text()))
    result = {kind:mapping_storage_status(connection, kind) for kind in FILES}
    if set(result.values()) != {"database"}:
        raise RuntimeError("Storage verification failed.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-after-verified-backups", action="store_true")
    args = parser.parse_args()
    engine = create_engine(verified_endpoint(os.environ), hide_parameters=True, connect_args={"connect_timeout":10})
    try:
        with engine.begin() as connection:
            result = prepare(connection, apply=args.install_after_verified_backups)
    finally:
        engine.dispose()
    print("Employee mappings:", result["employees"])
    print("Store mappings:", result["stores"])
    print("Installation verified." if args.install_after_verified_backups else "Read-only check finished.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Mapping setup did not finish. Check the internal service identity and permissions, then recheck Settings → Status.", file=sys.stderr)
        sys.exit(1)
