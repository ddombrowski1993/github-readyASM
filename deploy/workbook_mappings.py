"""Run manually in the existing Render service. The default is read-only."""
import argparse
import json
import os
import re
import sys
from hashlib import sha256

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from deploy.database import check_identity, PRODUCTION_ID, ROOT
from src import store_import_mapping as mappings
from src.auth import _safe_identifier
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


def local_libraries(connection):
    """Resolve each private file to exactly one existing workspace. Never guess an owner."""
    root = mappings.PATTERN_DIRECTORY
    if root.is_symlink():
        raise ValueError("Unexpected mapping directory.")
    if not root.exists():
        return {}
    if not root.is_dir():
        raise ValueError("Invalid mapping directory.")
    schemas = set(connection.scalars(text("select nspname from pg_namespace")))
    owners = {}
    for identifier, slug in connection.execute(text("select id, account_slug from public.app_users")):
        if slug:
            owners.setdefault(_safe_identifier(f"fp_{slug}"), []).append(identifier)
    libraries = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Unexpected link in mapping directory.")
        if path.suffix != ".json":
            continue
        schema, *folders, filename = path.relative_to(root).parts
        if schema not in schemas or len(owners.get(schema, [])) != 1 or folders not in ([], ["employees"]):
            raise ValueError("Mapping workspace could not be verified.")
        kind = "employees" if folders else "stores"
        item = json.loads(path.read_text(encoding="utf-8"))
        name, mapping = mappings.valid_store_pattern(item["name"], item["mapping"], kind)
        if name != item["name"] or filename != sha256(name.encode()).hexdigest() + ".json":
            raise ValueError("Unexpected mapping filename.")
        libraries.setdefault((owners[schema][0], schema, kind), {})[name] = mapping
    return libraries


def copy_libraries(connection, libraries):
    """Use the existing restore safeguards, then verify database rows without file fallback."""
    for (workspace, schema, kind), patterns in libraries.items():
        data = {"backup": {"version": 1, "record": kind[:-1], "workspace": str(workspace), "patterns": patterns}}
        review = mappings.recover_patterns(connection, workspace, schema, kind, data)
        if review["missing"]:
            mappings.recover_patterns(connection, workspace, schema, kind,
                                      dict(data, confirm=True, signature=review["signature"]))
        table = mappings.PATTERN_TABLES[kind]
        stored = dict(connection.execute(text(f"""
            select name, mapping from public.{table} where workspace_user_id = :workspace
        """), {"workspace": workspace}).tuples().all())
        if any(stored.get(name) != mapping for name, mapping in patterns.items()):
            raise ValueError("A database mapping differs from its local copy. No changes committed.")
    if local_libraries(connection) != libraries:
        raise ValueError("Mapping files changed during installation.")


def prepare(connection, *, apply=False, expected=PRODUCTION_ID):
    if not apply:
        connection.execute(text("set transaction read only"))
    connection.execute(text("set local lock_timeout = '5s'"))
    connection.execute(text("set local statement_timeout = '30s'"))
    check_identity(connection, expected)
    if apply:
        connection.execute(text("select pg_advisory_xact_lock(hashtext('field_planner_workbook_mappings'))"))
    libraries = local_libraries(connection)
    for kind in FILES:
        print(kind.title(), "local mappings:", sum(len(rows) for (_, _, key), rows in libraries.items() if key == kind))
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
    copy_libraries(connection, libraries)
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
