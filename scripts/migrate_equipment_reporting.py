#!/usr/bin/env python3
"""Check or explicitly apply Equipment Reporting tables to an existing PostgreSQL workspace."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from src.auth import configured_database_url, is_postgresql_url
from src.equipment_reporting_store import migrate_schema, require_schema


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    url = configured_database_url()
    if not url or not is_postgresql_url(url):
        parser.error("Configure the workspace PostgreSQL DATABASE_URL.")
    url = make_url(url)
    for key, value in url.query.items():
        if isinstance(value, tuple):
            if len(set(value)) != 1:
                parser.error(f"Conflicting PostgreSQL options for {key}.")
            url = url.update_query_dict({key: value[0]})
    engine = create_engine(url)
    try:
        if args.apply:
            migrate_schema(engine, args.schema)
        else:
            with engine.connect() as connection:
                require_schema(connection, args.schema)
        print("Equipment Reporting schema verified.")
    except Exception as exc:
        print(str(exc) if isinstance(exc, ValueError) else f"Equipment Reporting migration failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
