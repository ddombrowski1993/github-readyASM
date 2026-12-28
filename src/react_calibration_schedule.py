"""Workspace adapter for Calibration draft generation and publication."""
from datetime import date
from functools import partial
from hashlib import sha256
import json
from math import isfinite

import pandas as pd
from sqlalchemy import select, text

from src import calibration_schedule, scheduler
from src.manager_rollup import unmappable_stores
from src.models import AuditLog, Schedule, ScheduleItem, Store
from src.pmt_schedule_reader import read_query
from src.react_brand_schedule import DAYS, DIRECTIONS as EDGE_DIRECTIONS
from src.react_territories import TerritoryConflict, workspace_geocoder
from src.react_workflows import json_records
from src.schedule_views import draft_map

GROUP = "Calibration"
DIRECTIONS = ("closest to start", *[direction for direction in EDGE_DIRECTIONS if direction != "start center"])
BASES = ("Technician Home Address", "Assigned Base City", "Manual Start Location")
STATUSES = ("Scheduled", "Completed", "Not Completed", "Skipped", "Cancelled", "Needs Rescheduled", "Rescheduled", "Rain Delay")
PUSH_STATUSES = ("Scheduled", "Needs Rescheduled", "Rescheduled", "Not Completed")
PUSH_REASONS = ("Weather / Freezing", "Call Off", "Could Not Complete", "Truck Issue", "Other")


def options(session):
    technicians = calibration_schedule.calibration_technicians(partial(read_query, session=session))
    return {"technicians": json_records(technicians), "directions": DIRECTIONS, "bases": BASES,
            "days": DAYS, "statuses": STATUSES}


def published_runs(session):
    return read_query("""
        select s.id, s.schedule_name, s.start_date, s.end_date, s.status, e.full_name as technician
        from schedules s left join employees e on e.id = s.employee_id
        where s.schedule_type = 'Calibration Scheduler'
        order by s.created_at desc, s.id desc
    """, session=session)


def published_items(session, run):
    return read_query("""
        select si.id, si.schedule_date, si.sequence_number, e.full_name as technician,
               s.store_number, s.address, s.city, s.state, si.status, si.completion_notes
        from schedule_items si
        join schedules r on r.id = si.schedule_id
        left join stores s on s.id = si.store_id
        left join employees e on e.id = si.employee_id
        where si.schedule_id = :run and r.schedule_type = 'Calibration Scheduler'
          and si.work_type = 'Calibration'
        order by si.schedule_date, si.sequence_number, si.id
    """, {"run": run}, session=session)


def update_published_item(session, run, item_id, data, actor):
    scheduled = date.fromisoformat(str(data.get("date", "")))
    status = data.get("status")
    sequence = data.get("sequence")
    notes = data.get("notes", "")
    if status not in STATUSES or type(sequence) is not int or not 1 <= sequence <= 2147483647:
        raise ValueError("Choose a valid stop status and positive sequence number.")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter notes of at most 8,000 characters.")
    item = session.scalar(select(ScheduleItem).join(Schedule, Schedule.id == ScheduleItem.schedule_id).where(
        Schedule.id == run, Schedule.schedule_type == "Calibration Scheduler",
        ScheduleItem.id == item_id, ScheduleItem.work_type == GROUP,
    ).with_for_update(of=ScheduleItem))
    if item is None:
        return False
    item.schedule_date = scheduled
    item.status = status
    item.sequence_number = sequence
    item.completion_notes = notes
    session.add(AuditLog(action_type="Calibration stop updated", table_name="schedule_items",
                         record_id=item.id, description=f"{actor} edited Calibration schedule #{run}."))
    return True


def delete_published(session, run, item_id, actor):
    schedule = session.scalar(select(Schedule).where(
        Schedule.id == run, Schedule.schedule_type == "Calibration Scheduler",
    ).with_for_update())
    if schedule is None:
        return None
    if item_id is None:
        mixed = session.scalar(select(ScheduleItem.id).where(
            ScheduleItem.schedule_id == run, ScheduleItem.work_type.is_distinct_from(GROUP),
        ).limit(1))
        if mixed is not None:
            raise ValueError("This schedule contains stops outside Calibration.")
        result = scheduler.delete_schedule_in_session(session, run)
    else:
        item = session.scalar(select(ScheduleItem).where(
            ScheduleItem.id == item_id, ScheduleItem.schedule_id == run, ScheduleItem.work_type == GROUP,
        ).with_for_update())
        if item is None:
            return None
        session.delete(item)
        result = {"deleted": True, "items": 1}
    session.add(AuditLog(action_type="Calibration schedule deleted" if item_id is None else "Calibration stop deleted",
                         table_name="schedules" if item_id is None else "schedule_items",
                         record_id=run if item_id is None else item_id,
                         description=f"{actor} deleted {result['items']} Calibration stop(s) from schedule #{run}."))
    return result


def push_published(session, run, data, actor, *, preview=False):
    affected = date.fromisoformat(str(data.get("affected", "")))
    resume = date.fromisoformat(str(data.get("resume", "")))
    ids, days = data.get("ids"), data.get("weekdays")
    capacity, reason = data.get("capacity"), data.get("reason")
    notes = data.get("notes", "")
    if resume <= affected or resume.year >= 9999:
        raise ValueError("Choose a resume date after the affected date.")
    if not isinstance(ids, list) or not ids or len(ids) > 1000 or any(type(value) is not int or value < 1 for value in ids):
        raise ValueError("Choose at least one eligible stop.")
    if not isinstance(days, list) or not days or any(day not in DAYS for day in days):
        raise ValueError("Choose at least one valid work day.")
    if type(capacity) is not int or not 1 <= capacity <= 10 or reason not in PUSH_REASONS:
        raise ValueError("Choose a pushback reason and a capacity from 1 to 10.")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter notes of at most 8,000 characters.")
    schedule = session.scalar(select(Schedule).where(
        Schedule.id == run, Schedule.schedule_type == "Calibration Scheduler",
    ).with_for_update())
    if schedule is None:
        return None
    rows = session.execute(select(ScheduleItem, Store.store_number).outerjoin(
        Store, Store.id == ScheduleItem.store_id
    ).where(ScheduleItem.schedule_id == run, ScheduleItem.work_type == GROUP)
        .order_by(ScheduleItem.id).with_for_update(of=ScheduleItem)).all()
    requested = set(ids)
    eligible = {item.id for item, _ in rows if item.schedule_date == affected
                and item.status in PUSH_STATUSES and item.id in requested}
    if eligible != requested or len(ids) != len(eligible):
        raise TerritoryConflict("The selected stops changed. Refresh the run and review them again.")
    before = {item.id: (item.schedule_date, item.sequence_number, item.status) for item, _ in rows}
    state = [(item.id, item.store_id, number, item.team_id, item.employee_id, item.updated_at,
              item.completion_notes, before[item.id]) for item, number in rows]
    count = scheduler.cascade_schedule_items_in_session(
        session, ids, resume, capacity, days, status="Needs Rescheduled" if reason in PUSH_REASONS[:3] else "Scheduled",
        notes=notes or f"{reason} pushback from {affected}.", reason=reason, work_type=GROUP, schedule_id=run,
    )
    changes = []
    selected_days = set()
    for item, number in rows:
        old_date, old_order, old_status = before[item.id]
        if item.id in eligible:
            selected_days.add(item.schedule_date)
        elif before[item.id] == (item.schedule_date, item.sequence_number, item.status):
            continue
        changes.append(dict(id=item.id, store=number, source="Selected" if item.id in eligible else "Downstream",
                            previous=old_date.isoformat(), previous_order=old_order, previous_status=old_status,
                            date=item.schedule_date.isoformat(), sequence=item.sequence_number, status=item.status))
    changes.sort(key=lambda row: (row["date"], row["sequence"] or 0, row["id"]))
    review = sha256(json.dumps([run, state, sorted(ids), affected, resume, capacity, days, reason, notes,
                                changes, schedule.end_date], default=str).encode()).hexdigest()
    if preview:
        return {"stops": count, "workdays": len(selected_days), "selected_finish": max(selected_days).isoformat(),
                "finish": schedule.end_date.isoformat(), "changes": changes, "review": review}
    if data.get("review") != review:
        raise TerritoryConflict("The pushback changed. Preview the updated schedule again.")
    session.add(AuditLog(action_type="Calibration schedule pushed", table_name="schedule_items", record_id=run,
                         description=f"{actor} pushed {count} Calibration stop(s) from {affected} to {resume}: {reason}."))
    return {"moved": count}


def apply_edits(draft, edits, start, end):
    if not isinstance(edits, list) or len(edits) > len(draft):
        raise ValueError("Provide one edit per drafted store.")
    if not edits:
        return draft
    positions = dict(zip(draft["store_id"], draft.index))
    adjusted = draft.copy()
    seen = set()
    for edit in edits:
        identifier = edit.get("store_id") if isinstance(edit, dict) else None
        if type(identifier) is not int or identifier not in positions or identifier in seen:
            raise TerritoryConflict("One or more draft stops changed. Regenerate the draft.")
        seen.add(identifier)
        index = positions[identifier]
        try:
            day = date.fromisoformat(edit.get("schedule_date"))
        except (TypeError, ValueError):
            raise ValueError("Enter valid Calibration stop dates.") from None
        sequence, status = edit.get("sequence_number"), edit.get("status")
        if not start <= day <= end or type(sequence) is not int or sequence < 1 or sequence > 1000 or status not in STATUSES:
            raise ValueError("Choose a date within the schedule, a positive sequence and a valid status.")
        adjusted.loc[index, ["schedule_date", "sequence_number", "status"]] = [day, sequence, status]
    if adjusted.duplicated(["schedule_date", "sequence_number"]).any():
        raise ValueError("Set unique stop positions on each work day.")
    return adjusted.sort_values(["schedule_date", "sequence_number"])


def prepare(session, data, *, actor=None):
    employee, capacity = data.get("employee"), data.get("capacity")
    weekdays, direction, basis = (data.get(key) for key in ("weekdays", "direction", "basis"))
    if type(employee) is not int or type(capacity) is not int or not 1 <= capacity <= 10:
        raise ValueError("Choose a Calibration technician and a daily capacity from 1 to 10.")
    try:
        start, end = date.fromisoformat(data.get("start")), date.fromisoformat(data.get("end"))
    except (ValueError, TypeError):
        raise ValueError("Choose a valid first and last work day.") from None
    if not 0 <= (end - start).days <= 370:
        raise ValueError("Choose a schedule range up to one year.")
    if (not isinstance(weekdays, list) or not weekdays or any(day not in DAYS for day in weekdays)
            or direction not in DIRECTIONS or basis not in BASES):
        raise ValueError("Choose working days, a route direction, and a start location.")
    city, state, location = (data.get(key, "") for key in ("base_city", "base_state", "location"))
    coordinates = (data.get("latitude"), data.get("longitude"))
    if (any(not isinstance(value, str) or len(value) > limit for value, limit in [(city, 120), (state, 2), (location, 200)])
            or any(value is not None and (type(value) not in (float, int) or not isfinite(value) or abs(value) > limit)
                   for value, limit in zip(coordinates, (90, 180)))):
        raise ValueError("Check the start address and coordinates.")
    if actor is not None:
        session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('calibration_schedule'))"))
    query = partial(read_query, session=session)
    technicians = calibration_schedule.calibration_technicians(query)
    selected = technicians[technicians["id"].eq(employee)]
    if selected.empty:
        raise ValueError("Choose an active Calibration technician.")
    # Pandas represents a missing city in a mixed roster as NaN. Treat
    # absent fields as missing, while keeping the technician's saved point.
    tech = selected.iloc[0].dropna()
    _, geocode = workspace_geocoder(session, query)
    lat, lon, label, warning = calibration_schedule.resolve_start_location(
        basis, tech, city or tech.get("base_city") or tech.get("home_city"),
        state or tech.get("base_state") or tech.get("home_state"), location, *coordinates, geocode=geocode,
    )
    stores = calibration_schedule.assigned_calibration_stores(employee, query=query, include_missing=True)
    invalid = unmappable_stores(stores)
    missing = stores.loc[invalid, "store_number"].astype(str).tolist()
    if missing:
        examples = ", ".join(missing[:10]) + ("…" if len(missing) > 10 else "")
        warning = (f"{warning} Excluded from routing due to missing or invalid coordinates "
                   f"({len(missing)}) — {examples}. Check the store register.").strip()
        stores = stores.loc[~invalid]
    draft = scheduler.build_schedule_preview(stores, start, end, weekdays, capacity, direction, lat, lon)
    draft = apply_edits(draft, data.get("edits", []), start, end)
    conflicts = scheduler.schedule_publish_conflicts(draft, GROUP, employee_id=employee, session=session)
    rows = json_records(draft)
    first = draft.iloc[0] if not draft.empty else {}
    first_miles = scheduler.haversine_miles(lat, lon, first.get("latitude"), first.get("longitude")) if first is not None else 0
    route_miles = float(pd.to_numeric(draft.get("distance_from_previous", pd.Series(dtype="float64")), errors="coerce").sum())
    needed = (len(stores) + capacity - 1) // capacity
    workdays = len(scheduler.work_dates(start, end, weekdays))
    estimated = None
    if needed:
        estimated = scheduler.next_or_same_work_date(start, weekdays)
        for _ in range(needed - 1):
            estimated = scheduler.next_work_date(estimated, weekdays)
    payload = {"rows": rows, "conflicts": json_records(conflicts), "eligible": len(stores), "start_label": label,
               "warning": warning, "total_miles": round(float(first_miles) + route_miles, 1),
               "first_leg_miles": round(float(first_miles), 1), "route_miles": round(route_miles, 1),
               "capacity": {"stores_per_week": len(weekdays) * capacity, "workdays": workdays,
                            "days_needed": needed, "estimated_finish": estimated.isoformat() if estimated else None,
                            "exceeds_range": bool(estimated and estimated > end)}}
    if missing:
        payload["missing_coordinates"] = missing
    signature = sha256(json.dumps([employee, str(start), str(end), weekdays, payload], sort_keys=True).encode()).hexdigest()
    if actor is None:
        return {**payload, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("The draft changed. Review it again before publishing.")
    if draft.empty or not conflicts.empty:
        raise ValueError("Review overlapping stops and generate at least one eligible store.")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Enter a schedule name up to 200 characters.")
    identifier = scheduler.save_schedule_in_session(
        session, draft, name.strip(), None, employee, "Calibration Scheduler", start, end, "Published", GROUP, actor,
        f"Routing basis: {basis} | Start: {label}", weekdays,
    )
    session.add(AuditLog(action_type="Calibration schedule published", table_name="schedules", record_id=identifier,
                         description=name.strip()))
    session.commit()
    return {"id": identifier, "created": len(draft)}
