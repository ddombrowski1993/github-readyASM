"""Workspace-scoped Deferred Work Order forms and transactional writes."""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.models import AuditLog, DeferredWorkOrder, ScheduleItem, Store
from src.react_territories import TerritoryConflict

TYPES = ("Maintenance", "Landscaping", "Pest", "Cleaning", "Repair", "Inspection", "Vendor", "Other")
PRIORITIES = ("Low", "Medium", "High", "Critical")
TEXT_FIELDS = {"work_order_number": 120, "title": 255, "description": 8000, "notes": 8000}


def form(session, identifier=None):
    record = session.get(DeferredWorkOrder, identifier) if identifier is not None else None
    if identifier is not None and record is None:
        return None
    values = {"due_date": date.today() + timedelta(days=14)}
    if record is not None:
        fields = (*TEXT_FIELDS, "store_id", "due_date", "work_order_type", "priority")
        values = {field: getattr(record, field) for field in fields}
        values["version"] = record.updated_at.isoformat() if record.updated_at else None
    stores = session.execute(select(Store.id, Store.store_number, Store.city)
                             .where(Store.active.is_(True) | (Store.id == values.get("store_id")))
                             .order_by(Store.store_number))
    return {"values": values, "priorities": PRIORITIES, "types": TYPES,
            "stores": [{"id": id_, "label": " · ".join(filter(None, (number, city)))}
                       for id_, number, city in stores]}


def save(session, data, actor, identifier=None):
    record = (session.scalar(select(DeferredWorkOrder).where(DeferredWorkOrder.id == identifier).with_for_update())
              if identifier is not None else None)
    if identifier is not None and record is None:
        return None
    if record and (record.updated_at.isoformat() if record.updated_at else None) != data.get("version"):
        raise TerritoryConflict("This work order changed. Reload it before editing.")

    values = {}
    for field, maximum in TEXT_FIELDS.items():
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"Enter valid {field.replace('_', ' ')} text.")
        values[field] = value.strip()
    if not values["title"]:
        raise ValueError("Enter a work order title.")
    values["work_order_number"] = values["work_order_number"] or None
    for field, choices in (("work_order_type", TYPES), ("priority", PRIORITIES)):
        value = data.get(field)
        if value not in choices and not (record and value == getattr(record, field)):
            raise ValueError(f"Select a valid {field.replace('_', ' ')}.")
        values[field] = value
    due = data.get("due_date")
    if due and not isinstance(due, str):
        raise ValueError("Enter a valid due date.")
    values["due_date"] = date.fromisoformat(due) if due else None
    store_id = data.get("store_id")
    store = session.get(Store, store_id) if type(store_id) is int else None
    if (store is None or not store.active) and (record is None or record.store_id != store_id):
        raise ValueError("Select an active store from this workspace.")
    if record and record.store_id != store_id and session.scalar(
        select(ScheduleItem.id).where(ScheduleItem.deferred_work_order_id == record.id).limit(1)
    ):
        raise TerritoryConflict("This work order has a linked schedule. Keep its existing store.")
    values["store_id"] = store_id
    created = record is None
    if created:
        record = DeferredWorkOrder(status="Available", date_created=date.today())
        session.add(record)
    for field, value in values.items():
        setattr(record, field, value)
    try:
        session.flush()
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == "23505":
            raise TerritoryConflict("This work order number already exists in the workspace.") from None
        raise
    session.add(AuditLog(action_type="deferred WO added" if created else "deferred WO updated",
                         table_name="deferred_work_orders", record_id=record.id,
                         description=f"{record.title}. Saved by {actor}."))
    return record.id
