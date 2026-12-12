"""Count workspace records that depend on an employee or store."""
import json

from sqlalchemy import func, inspect, or_, select, union_all

from src.models import Base, MapArea, UploadedFile

SNAPSHOT_COLUMNS = {
    "employees": {"bet_service_completions": "bet_employee_id"},
    "stores": {"bet_service_completions": "store_id", "bet_service_expectations": "store_id"},
}


def employee_dependency_counts(session, identifiers):
    """Count once per related row even if two fields reference the same employee."""
    if not identifiers:
        return {}
    schema = session.scalar(select(func.current_schema()))
    installed = set(inspect(session.connection()).get_table_names(schema=schema))
    employees = Base.metadata.tables["employees"]
    parts = []
    for table in Base.metadata.tables.values():
        if table.name not in installed:
            continue
        references = [column == employees.c.id for column in table.columns
                      if any(key.target_fullname == "employees.id" for key in column.foreign_keys)]
        snapshot = SNAPSHOT_COLUMNS["employees"].get(table.name)
        if snapshot:
            references.append(table.c[snapshot] == employees.c.id)
        if table is UploadedFile.__table__:
            references.append((table.c.related_table == "employees") & (table.c.related_id == employees.c.id))
        if references:
            parts.append(select(employees.c.id).select_from(employees.join(table, or_(*references)))
                         .where(employees.c.id.in_(identifiers)))
    if not parts:
        return {}
    matches = union_all(*parts).subquery()
    return dict(session.execute(select(matches.c.id, func.count()).group_by(matches.c.id)).all())


def related_record_count(session, parent, identifier):
    schema = session.scalar(select(func.current_schema()))
    installed = set(inspect(session.connection()).get_table_names(schema=schema))
    total = 0
    for table in Base.metadata.tables.values():
        if table.name not in installed:
            continue
        matching = [column == identifier for column in table.columns
                    if any(key.target_fullname == f"{parent}.id" for key in column.foreign_keys)]
        snapshot = SNAPSHOT_COLUMNS[parent].get(table.name)
        if snapshot:
            matching.append(table.c[snapshot] == identifier)
        if table is UploadedFile.__table__:
            matching.append((table.c.related_table == parent) & (table.c.related_id == identifier))
        if matching:
            total += session.scalar(select(func.count()).select_from(table).where(or_(*matching)))
    if parent == "stores" and "map_areas" in installed:
        for value in session.scalars(select(MapArea.assigned_store_ids).where(MapArea.assigned_store_ids.is_not(None))):
            try:
                members = json.loads(value)
            except (ValueError, TypeError):
                continue
            if isinstance(members, list) and (identifier in members or str(identifier) in members):
                total += 1
    return total
