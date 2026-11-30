"""Workspace-scoped persistence and grants for Equipment Reporting."""
from dataclasses import dataclass
from datetime import date
import json
import re
from pathlib import Path

import pandas as pd
from sqlalchemy import JSON, column, func, inspect, insert, select, text, true
from sqlalchemy.orm import Session

from src.auth import _secret_or_env, authenticated_user_id, current_account_schema, effective_account_slug
from src.equipment_reporting import CANCELLED, ELIGIBLE, OTHER, cycle_months, person_key
from src.equipment_reporting_models import (
    EquipmentConfiguration, EquipmentReference, EquipmentReportingBase, EquipmentSnapshot, EquipmentWorkOrder,
)

SCOPES = ("Full regional snapshot", "Partial regional snapshot", "ASM-only report")


@dataclass(frozen=True)
class ReportingGrant:
    user_id: str
    workspace: str
    asms: tuple
    can_import: bool = False
    default_asm: str = ""

    @property
    def regional(self):
        return self.asms == ("*",)


def configured_grant():
    user = authenticated_user_id()
    workspace = effective_account_slug()
    if user is None or not workspace or not current_account_schema():
        return None
    try:
        entry = json.loads(_secret_or_env("FIELD_PLANNER_EQUIPMENT_GRANTS", "{}")).get(workspace, {}).get(str(user), {})
        asms = entry.get("asms")
        if not isinstance(asms, list) or not asms or not all(isinstance(value, str) and value.strip() for value in asms):
            return None
        teams = tuple(sorted({person_key(value) for value in asms}))
        default_asm = person_key(entry.get("default_asm")) or (teams[0] if len(teams) == 1 and teams != ("*",) else "")
        return ReportingGrant(str(user), workspace, teams, entry.get("import") is True, default_asm)
    except (AttributeError, TypeError, ValueError):
        return None


def schema_name(schema):
    if not isinstance(schema, str) or not re.fullmatch(r"fp_[a-z0-9_]+", schema):
        raise ValueError("An existing Field Planner workspace schema is required.")
    return schema


def require_schema(connection, schema):
    inspector = inspect(connection)
    existing = set(inspector.get_table_names(schema=schema_name(schema)))
    for table in EquipmentReportingBase.metadata.sorted_tables:
        if table.name not in existing:
            raise ValueError("Equipment Reporting migration is required for this workspace.")
        actual = {column["name"]: column for column in inspector.get_columns(table.name, schema=schema)}
        for column in table.columns:
            installed = actual.get(column.name)
            if installed is None or installed["nullable"] != column.nullable:
                raise ValueError("Equipment Reporting schema is out of date.")
            expected_length = getattr(column.type, "length", None)
            if expected_length is not None and (getattr(installed["type"], "length", None) or 0) < expected_length:
                raise ValueError("Equipment Reporting schema is out of date.")


def migrate_schema(engine, schema):
    schema = schema_name(schema)
    if engine.dialect.name != "postgresql":
        raise ValueError("Equipment Reporting requires PostgreSQL.")
    with engine.begin() as connection:
        if "stores" not in inspect(connection).get_table_names(schema=schema):
            raise ValueError("Initialize the existing Field Planner workspace before migrating Equipment Reporting.")
        connection.execute(text("select pg_advisory_xact_lock(hashtext(:scope), hashtext(:schema))"),
                           {"scope": "equipment_reporting_migration", "schema": schema})
        connection = connection.execution_options(schema_translate_map={None: schema})
        EquipmentReportingBase.metadata.create_all(connection)
        require_schema(connection, schema)


def check_write(grant, rows=None):
    if not grant.can_import:
        raise PermissionError("This account has read-only Equipment Reporting access.")
    if rows is not None and not grant.regional and any(row["asm_key"] not in grant.asms for row in rows):
        raise PermissionError("This upload contains work orders outside your authorized reporting teams.")


def save_snapshot(session: Session, grant, preview, filename, sheet, cycle, as_of, scope, label):
    check_write(grant, preview.rows)
    cycle_months(cycle)
    if type(as_of) is not date or scope not in SCOPES or not preview.valid:
        raise ValueError("Confirm the date, scope, and a valid preview before importing.")
    if preview.detected_cycles and preview.detected_cycles != (cycle,):
        raise ValueError("The work-order descriptions identify a different or mixed reporting cycle.")
    if scope == SCOPES[0] and not grant.regional:
        raise PermissionError("Full regional activation requires explicit regional import access.")
    if scope == SCOPES[2]:
        asms = {row["asm_key"] for row in preview.rows}
        if len(asms) != 1 or not next(iter(asms)):
            raise ValueError("An ASM-only snapshot must contain exactly one ASM.")
        label = next(iter(asms))
    else:
        label = person_key(label)
    if not label or len(label) > 120:
        raise ValueError("Enter a reporting scope label of up to 120 characters.")
    session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('equipment_reporting_import'))"))
    scope_query = select(EquipmentSnapshot).where(
        EquipmentSnapshot.cycle == cycle, EquipmentSnapshot.scope_kind == scope, EquipmentSnapshot.scope_label == label,
    )
    existing = session.scalar(scope_query.where(EquipmentSnapshot.fingerprint == preview.fingerprint))
    if existing is not None:
        return existing.id, False
    snapshot = EquipmentSnapshot(
        cycle=cycle, scope_kind=scope, scope_label=label, as_of=as_of,
        imported_by=grant.user_id, filename=Path(filename).name[:255], worksheet=sheet[:140],
        fingerprint=preview.fingerprint, row_count=len(preview.rows), validation=preview.counts, status="Validated",
    )
    session.add(snapshot)
    session.flush()
    for start in range(0, len(preview.rows), 2500):
        rows = [dict(row, snapshot_id=snapshot.id) for row in preview.rows[start:start + 2500]]
        session.execute(insert(EquipmentWorkOrder), rows)
    saved_counts = snapshot_status_counts(session, grant, snapshot.id)
    if any(saved_counts.get(status, 0) != preview.counts[status] for status in (*ELIGIBLE, CANCELLED, OTHER)):
        raise ValueError("Stored status totals differ from the validated snapshot.")
    return snapshot.id, True


def permissions(query, grant):
    if not grant.regional:
        return query.where(EquipmentWorkOrder.asm_key.in_(grant.asms))
    return query


def snapshots(session, grant):
    query = select(EquipmentSnapshot).order_by(EquipmentSnapshot.as_of.desc(), EquipmentSnapshot.id.desc())
    if not grant.regional:
        authorized = permissions(select(EquipmentWorkOrder.snapshot_id).where(
            EquipmentWorkOrder.snapshot_id == EquipmentSnapshot.id,
        ), grant)
        query = query.where(authorized.exists())
    return session.scalars(query).all()


def work_orders(session, grant, snapshot_id):
    fields = EquipmentWorkOrder.__table__.columns
    query = permissions(select(*fields).where(EquipmentWorkOrder.snapshot_id == snapshot_id), grant)
    return pd.read_sql(query, session.connection())


def snapshot_status_counts(session, grant, snapshot_id):
    query = select(EquipmentWorkOrder.status, func.count()).where(EquipmentWorkOrder.snapshot_id == snapshot_id)
    return dict(session.execute(permissions(query, grant).group_by(EquipmentWorkOrder.status)).all())


def configuration(session):
    record = session.get(EquipmentConfiguration, 1)
    return record.settings if record else {}


def save_configuration(session, grant, settings):
    check_write(grant)
    if not grant.regional:
        raise PermissionError("Workspace-wide methodology requires regional import access.")
    session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('equipment_reporting_config'))"))
    existing = session.get(EquipmentConfiguration, 1)
    if existing:
        existing.settings = settings
    else:
        session.add(EquipmentConfiguration(id=1, settings=settings))


def save_reference(session, grant, kind, cycle, filename, rows):
    check_write(grant)
    cycle_months(cycle)
    if not grant.regional or kind not in ("organization", "schedule"):
        raise PermissionError("Reference uploads require regional import access.")
    if not rows:
        raise ValueError("The selected reference contains no valid rows.")
    if kind == "organization":
        rows = [dict(row, asm_key=person_key(row["asm"])) for row in rows]
    session.add(EquipmentReference(kind=kind, cycle=cycle, filename=Path(filename).name[:255],
                                   imported_by=grant.user_id, rows=rows))


def reference(session, grant, cycle, kind):
    if kind == "schedule" and not grant.regional:
        return []
    latest = select(EquipmentReference.rows).where(
        EquipmentReference.cycle == cycle, EquipmentReference.kind == kind,
    ).order_by(EquipmentReference.id.desc()).limit(1)
    if kind == "organization" and not grant.regional:
        source = latest.subquery()
        entries = func.json_array_elements(source.c.rows).table_valued(column("value", JSON)).lateral()
        query = select(entries.c.value).select_from(source.join(entries, true())).where(
            entries.c.value["asm_key"].as_string().in_(grant.asms),
        )
        return session.scalars(query).all()
    return session.scalar(latest) or []
