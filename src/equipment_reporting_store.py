"""Workspace-scoped persistence for Equipment Reporting."""
from datetime import date
from hashlib import sha256
import json
import re
from pathlib import Path

import pandas as pd
from sqlalchemy import func, inspect, insert, select, text
from sqlalchemy.orm import Session

from src.equipment_reporting import CANCELLED, ELIGIBLE, OTHER, UNNAMED_ASMS, cycle_months, person_key
from src.equipment_reporting_models import (
    EquipmentConfiguration, EquipmentReference, EquipmentReportingBase, EquipmentSnapshot, EquipmentWorkOrder,
)

SCOPES = ("Full regional snapshot", "Partial regional snapshot", "ASM-only report")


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


def detected_scope(preview):
    asms = {row["asm_key"] for row in preview.rows} - UNNAMED_ASMS
    return (SCOPES[2], next(iter(asms))) if len(asms) == 1 else (SCOPES[1], "uploaded teams")


def save_snapshot(session: Session, actor, preview, filename, sheet, cycle, as_of, scope=None, label=None):
    if scope is None:
        scope, label = detected_scope(preview)
    cycle_months(cycle)
    if type(as_of) is not date or scope not in SCOPES or not preview.valid:
        raise ValueError("Confirm the date, scope, and a valid preview before importing.")
    if preview.detected_cycles and preview.detected_cycles != (cycle,):
        raise ValueError("The work-order descriptions identify a different or mixed reporting cycle.")
    if scope == SCOPES[2]:
        derived_scope, derived_label = detected_scope(preview)
        if derived_scope != SCOPES[2]:
            raise ValueError("An ASM-only snapshot must contain exactly one ASM.")
        label = derived_label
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
        imported_by=actor, filename=Path(filename).name[:255], worksheet=sheet[:140],
        fingerprint=preview.fingerprint, row_count=len(preview.rows), validation=preview.counts, status="Validated",
    )
    session.add(snapshot)
    session.flush()
    for start in range(0, len(preview.rows), 2500):
        rows = [dict(row, snapshot_id=snapshot.id) for row in preview.rows[start:start + 2500]]
        session.execute(insert(EquipmentWorkOrder), rows)
    saved_counts = snapshot_status_counts(session, snapshot.id)
    if any(saved_counts.get(status, 0) != preview.counts[status] for status in (*ELIGIBLE, CANCELLED, OTHER)):
        raise ValueError("Stored status totals differ from the validated snapshot.")
    return snapshot.id, True


def snapshots(session):
    query = select(EquipmentSnapshot).order_by(EquipmentSnapshot.as_of.desc(), EquipmentSnapshot.id.desc())
    return session.scalars(query).all()


def work_orders(session, snapshot_id, *, columns=None):
    fields = EquipmentWorkOrder.__table__.columns
    if columns is not None:
        fields = [fields[key] for key in columns]
    query = select(*fields).where(EquipmentWorkOrder.snapshot_id == snapshot_id)
    return pd.read_sql(query, session.connection())


def snapshot_history_counts(session, ids, filters, *, resolve=None):
    """Count only matched statuses, keeping imported work-order detail on the server."""
    orders = EquipmentWorkOrder
    names = [key for key in ("director", "rsm", "asm", "technician") if key in filters]
    fields = [orders.snapshot_id, orders.status, *(getattr(orders, key) for key in names)]
    if resolve is not None:
        fields.extend([orders.technician_key, orders.is_person])
    query = select(*fields, func.count()).where(orders.snapshot_id.in_(ids))
    for key in ("equipment", "status"):
        if key in filters:
            query = query.where(getattr(orders, key) == filters[key])
    result = {identifier: {} for identifier in ids}
    expected = [filters[key].casefold() for key in names]
    for identifier, status, *values, count in session.execute(query.group_by(*fields)).yield_per(500):
        if resolve is not None:
            is_person = values.pop()
            key = values.pop()
            if is_person:
                values[names.index("technician")] = resolve(key)[2] or values[names.index("technician")]
        if [value.casefold() for value in values] == expected:
            counts = result[identifier]
            counts[status] = counts.get(status, 0) + count
    return result


def snapshot_status_counts(session, snapshot_id):
    query = select(EquipmentWorkOrder.status, func.count()).where(EquipmentWorkOrder.snapshot_id == snapshot_id)
    return dict(session.execute(query.group_by(EquipmentWorkOrder.status)).all())


def configuration(session):
    record = session.get(EquipmentConfiguration, 1)
    return record.settings if record else {}


def configuration_revision(settings):
    return sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class EquipmentConfigurationConflict(ValueError):
    pass


def save_configuration(session, settings, expected_revision=None):
    session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('equipment_reporting_config'))"))
    existing = session.get(EquipmentConfiguration, 1)
    previous = existing.settings if existing else {}
    if expected_revision is not None and expected_revision != configuration_revision(previous):
        raise EquipmentConfigurationConflict("Reporting settings changed. Reload the current values before saving.")
    if existing:
        existing.settings = {**previous, **settings}
    else:
        session.add(EquipmentConfiguration(id=1, settings=settings))


def save_reference(session, actor, kind, cycle, filename, rows):
    cycle_months(cycle)
    if kind not in ("organization", "schedule"):
        raise ValueError("Unknown reporting reference type.")
    if not rows:
        raise ValueError("The selected reference contains no valid rows.")
    if kind == "organization":
        rows = [dict(row, asm_key=person_key(row["asm"])) for row in rows]
    session.add(EquipmentReference(kind=kind, cycle=cycle, filename=Path(filename).name[:255],
                                   imported_by=actor, rows=rows))


def reference(session, cycle, kind):
    latest = select(EquipmentReference.rows).where(
        EquipmentReference.cycle == cycle, EquipmentReference.kind == kind,
    ).order_by(EquipmentReference.id.desc()).limit(1)
    return session.scalar(latest) or []
