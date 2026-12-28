"""Authenticated workspace adapter for the original BET route builder."""
from datetime import date
from functools import partial
from hashlib import sha256
import json

import pandas as pd
from sqlalchemy import select, text

from src import brand_schedule, scheduler
from src.manager_rollup import unmappable_stores
from src.models import AuditLog, DeferredWorkOrder, Schedule, ScheduleItem
from src.pmt_schedule_reader import read_query
from src.react_territories import TerritoryConflict
from src.react_workflows import json_records
from src.schedule_views import draft_map, report_bytes


GROUP = "Brand Enhancement"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DIRECTIONS = tuple("start " + direction for direction in (
    "center", "north", "northeast", "northwest", "south", "southeast", "southwest", "east", "west",
))


def published_runs(query):
    return query(
        """
        select sch.id, sch.schedule_name, sch.status, sch.schedule_type, sch.start_date, sch.end_date, sch.team_id,
               coalesce(t.team_name, e.full_name, 'Unassigned') as owner,
               jsonb_object_agg(si.team_id::text, coalesce(st.team_name, 'Inactive team'))
                   filter (where si.team_id is not null and si.work_type = 'Brand Enhancement') as areas,
               count(case when si.work_type = 'Brand Enhancement' then si.id end) as brand_stops,
               sum(case when si.work_type = 'Brand Enhancement' and si.status in ('Scheduled','Needs Rescheduled','Rain Delay','Rescheduled','Not Completed') then 1 else 0 end) as unfinished
        from schedules sch
        left join schedule_items si on si.schedule_id = sch.id
        left join teams t on t.id = sch.team_id
        left join teams st on st.id = si.team_id
        left join employees e on e.id = sch.employee_id
        where sch.status in ('Published','Draft','Paused')
          and exists (
              select 1 from schedule_items be
              where be.schedule_id = sch.id
                and be.work_type = 'Brand Enhancement'
          )
        group by sch.id, sch.schedule_name, sch.status, sch.schedule_type, sch.start_date, sch.end_date,
                 coalesce(t.team_name, e.full_name, 'Unassigned')
        order by sch.start_date desc, sch.id desc
        """
    )


def published_items(query, schedule_id):
    return query(
        """
        select si.id, si.team_id, si.schedule_date, si.sequence_number as stop, s.store_number, s.address, s.city,
               t.team_name, si.work_type, si.status, coalesce(si.completion_notes, si.weather_notes, '') as notes,
               si.original_schedule_date, si.updated_at::text as version
        from schedule_items si
        left join stores s on s.id = si.store_id
        left join teams t on t.id = si.team_id
        where si.schedule_id = :schedule_id
          and si.work_type in ('Brand Enhancement', 'Deferred Work Order')
        order by si.schedule_date, si.sequence_number, si.id
        """,
        {"schedule_id": int(schedule_id)},
    )


def change_run_state(session, run, data, actor):
    action, notes = data.get("action"), data.get("notes", "")
    if action not in ("pause", "resume") or not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Choose pause or resume and enter notes of at most 8,000 characters.")
    affected = date.fromisoformat(str(data.get("affected", "")))
    schedule = session.scalar(select(Schedule).where(Schedule.id == run).with_for_update())
    if schedule is None or not session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.schedule_id == run, ScheduleItem.work_type == GROUP,
    ).limit(1)):
        return None
    if schedule.status != ("Published" if action == "pause" else "Paused"):
        raise TerritoryConflict("The schedule status changed. Refresh it before continuing.")
    if action == "pause":
        schedule.status = "Paused"
        schedule.notes = notes or f"Paused starting {affected}"
        result = {"status": "Paused", "items": 0}
    else:
        resume = date.fromisoformat(str(data.get("resume", "")))
        capacity, weekdays = data.get("capacity"), data.get("weekdays")
        if resume < affected or resume.year > 9995:
            raise ValueError("Choose a resume date on or after the pause date.")
        if type(capacity) is not int or not 1 <= capacity <= 50 or not isinstance(weekdays, list) or not weekdays or any(day not in DAYS for day in weekdays):
            raise ValueError("Choose work days and a daily capacity from 1 to 50.")
        if session.scalar(select(ScheduleItem.id).where(
            ScheduleItem.schedule_id == run, ~ScheduleItem.work_type.in_((GROUP, "Deferred Work Order")),
        ).limit(1)):
            raise TerritoryConflict("This schedule contains stops from another service.")
        moved = scheduler.resume_schedule_in_session(
            session, run, affected, resume, capacity, weekdays, notes, require_full_capacity=True,
        )
        result = {"status": "Published", "items": moved["items"], "end_date": moved["end_date"].isoformat()}
    session.add(AuditLog(action_type="schedule paused" if action == "pause" else "schedule resumed",
                         table_name="schedules", record_id=run,
                         description=f"{actor}: {action} for {affected}. {result['items']} stops moved. {notes}".strip()))
    return result


MARK_UNFINISHED = "Mark selected stops Not Completed"
BET_DELAY_REASONS = ("Rain Delay", "Snow Delay", "Crew Call-Off", "Team Unavailable", "Manual Schedule Adjustment", "Other",
                     "Deferred Work Orders Completed Instead", "Pull Future Work Forward", MARK_UNFINISHED)


def deferred_choices(query):
    return query("""
        select d.id, d.work_order_number, d.title, d.priority, d.due_date, s.store_number,
               d.description, s.city, s.state, s.latitude, s.longitude, d.assigned_team_id, d.assigned_employee_id
        from deferred_work_orders d left join stores s on s.id = d.store_id
        where d.status in ('Available','Assigned')
          and not exists (select 1 from schedule_items si where si.deferred_work_order_id = d.id
                          and si.status in ('Scheduled','In Progress','Assigned'))
        order by case d.priority when 'Critical' then 1 when 'High' then 2 when 'Medium' then 3 else 4 end,
                 d.due_date nulls last, d.id
    """)


def _team_tag(teams):
    return "[BET teams " + ",".join(str(team) for team in sorted(set(teams) - {None})) + "] "


def _mark_unfinished(session, run, affected, ids, expected, notes, actor, area):
    selected = select(ScheduleItem).where(
        ScheduleItem.schedule_id == run, ScheduleItem.schedule_date == affected,
        ScheduleItem.work_type.in_((GROUP, "Deferred Work Order")), ScheduleItem.id.in_(ids),
    )
    # Match the order-before-stop lock sequence used by individual deferred edits.
    order_ids = selected.with_only_columns(ScheduleItem.deferred_work_order_id)
    orders = session.scalars(select(DeferredWorkOrder).where(
        DeferredWorkOrder.id.in_(order_ids),
    ).order_by(DeferredWorkOrder.id).with_for_update()).all()
    items = session.scalars(selected.order_by(ScheduleItem.id).with_for_update()).all()
    if (len(items) != len(ids) or expected != {str(item.id): item.status for item in items}
            or {item.deferred_work_order_id for item in items if item.deferred_work_order_id} != {o.id for o in orders}):
        raise TerritoryConflict("The selected stops changed. Refresh and review their statuses before saving.")
    if area is not None and (type(area) is not int or any(item.team_id != area for item in items)):
        raise TerritoryConflict("The selected team does not match these stops.")
    scheduler.apply_schedule_item_status(session, items, "Not Completed", notes)
    session.add(AuditLog(action_type="BET stops marked Not Completed", table_name="schedules", record_id=run,
                         description=_team_tag(item.team_id for item in items) +
                         f"{actor} marked {len(items)} stops on {affected} Not Completed. Stops {ids}. {notes}".strip()))
    return {"status": "Published", "items": len(items), "marked": "Not Completed"}


def adjust_published_run(session, run, data, actor):
    affected = date.fromisoformat(str(data.get("affected", "")))
    ids, weekdays = data.get("ids"), data.get("weekdays")
    deferred = data.get("deferred_ids", [])
    capacity, reason, notes = data.get("capacity"), data.get("reason"), data.get("notes", "")
    if any(not isinstance(values, list) or len(values) > 1000 or any(type(i) is not int or i < 1 for i in values)
           for values in (ids, deferred)) or not (ids or deferred):
        raise ValueError("Select unfinished BET stops or deferred work orders.")
    if reason == "Deferred Work Orders Completed Instead" and not deferred:
        raise ValueError("Select at least one deferred work order.")
    pulling = reason == "Pull Future Work Forward"
    marking = reason == MARK_UNFINISHED
    if marking and (not ids or deferred):
        raise ValueError("Select existing stops without assigning new deferred orders.")
    if pulling and (not ids or deferred):
        raise ValueError("Choose future BET stops to pull forward.")
    moving = ids and not marking
    target = date.fromisoformat(str(data.get("resume", ""))) if moving else affected
    if pulling and target >= affected:
        raise ValueError("Choose a working date before the future source date.")
    if moving and not pulling and (target <= affected or target.year >= 9999):
        raise ValueError("Choose a target date after the affected date.")
    if moving and (type(capacity) is not int or not 1 <= capacity <= 50 or not isinstance(weekdays, list)
            or not weekdays or any(day not in DAYS for day in weekdays)):
        raise ValueError("Choose workdays and a daily capacity from 1 to 50.")
    if reason not in BET_DELAY_REASONS or not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Choose a reason and enter notes of at most 8,000 characters.")
    schedule = session.scalar(select(Schedule).where(Schedule.id == run).with_for_update())
    if schedule is None:
        return None
    if schedule.status != "Published":
        raise TerritoryConflict("Only published schedules can be adjusted.")
    if not session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.schedule_id == run, ScheduleItem.work_type == GROUP,
    ).limit(1)):
        return None
    if marking:
        return _mark_unfinished(session, run, affected, ids, data.get("expected"), notes, actor, data.get("area"))
    items = session.scalars(select(ScheduleItem).where(
        ScheduleItem.schedule_id == run, ScheduleItem.id.in_(ids), ScheduleItem.work_type == GROUP,
        ScheduleItem.schedule_date == affected,
        ScheduleItem.status.in_(("Scheduled", "Needs Rescheduled", "Rain Delay", "Rescheduled", "Not Completed")),
    ).with_for_update()).all()
    if {item.id for item in items} != set(ids):
        raise TerritoryConflict("The selected BET stops changed. Refresh the schedule and try again.")
    if len({item.team_id for item in items}) > 1:
        raise ValueError("Select stops for one team at a time.")
    team = items[0].team_id if items else schedule.team_id
    if data.get("area") is not None:
        scope = data["area"]
        if type(scope) is not int or (items and team != scope) or not session.scalar(
            select(ScheduleItem.id).where(ScheduleItem.schedule_id == run, ScheduleItem.team_id == scope,
                                          ScheduleItem.work_type == GROUP).limit(1)
        ):
            raise TerritoryConflict("The selected team does not match this schedule.")
        team = scope
    reviewing = data.get("preview") is True or "review" in data
    if reviewing:
        query = partial(read_query, session=session)
        before = {row["id"]: row for row in json_records(published_items(query, run))}
    if deferred:
        orders = session.scalars(select(DeferredWorkOrder).where(
            DeferredWorkOrder.id.in_(deferred),
        ).order_by(DeferredWorkOrder.id).with_for_update()).all()
        eligible = set(deferred_choices(partial(read_query, session=session))["id"])
        if set(deferred) - eligible or any(order.assigned_employee_id is not None
                                           or order.assigned_team_id not in (None, team) for order in orders):
            raise TerritoryConflict("A selected work order is already assigned or scheduled elsewhere.")
    notes = notes or f"{reason} on {affected}."
    if reason in ("Rain Delay", "Snow Delay"):
        for item in items:
            item.rain_delay = True
            item.weather_notes = notes
    count = scheduler.cascade_schedule_items_in_session(
        session, ids, target, capacity, weekdays, team_id=team, notes=notes,
        reason=reason, work_type=GROUP, schedule_id=run,
    )
    added = scheduler.schedule_deferred_work_orders_in_session(
        session, list(dict.fromkeys(deferred)), affected, team_id=team, notes=notes, schedule_id=run,
    )
    session.add(AuditLog(action_type=reason, table_name="schedules", record_id=run,
                         description=_team_tag([team]) +
                         f"{actor} moved {count} BET stops from {affected} to {target} and assigned {added} deferred orders. {notes}"))
    result = {"status": "Published", "items": count, "deferred_added": added}
    if reviewing:
        session.flush()
        changes = []
        chosen = set(ids)
        for row in json_records(published_items(query, run)):
            prior = before.get(row["id"], {})
            if row["id"] not in chosen and prior and all(
                prior[key] == row[key] for key in ("schedule_date", "stop", "status")
            ):
                continue
            changes.append({
                "impact": "Selected" if row["id"] in chosen else "Downstream" if prior else "Deferred",
                "store": row["store_number"], "team": row["team_name"],
                "previous": (prior.get("schedule_date") or "")[:10], "old_stop": prior.get("stop"),
                "proposed": row["schedule_date"][:10], "stop": row["stop"],
            })
        digest = sha256(json.dumps([before, changes, schedule.end_date.isoformat()],
                                   sort_keys=True, default=str).encode()).hexdigest()
        if data.get("preview") is True:
            result.update(changes=changes, review=digest, end_date=schedule.end_date.isoformat())
        elif data["review"] != digest:
            raise TerritoryConflict("The schedule changed. Refresh and preview the adjustment again.")
    if pulling:
        result["end_date"] = schedule.end_date.isoformat()
    return result


BET_STOP_STATUSES = ("Scheduled", "Completed", "Not Completed", "Rain Delay", "Needs Rescheduled",
                     "Rescheduled", "Skipped", "Cancelled")


def edit_published_stop(session, run, stop, data, actor):
    scheduled = date.fromisoformat(str(data.get("date", "")))
    status, sequence, notes = data.get("status"), data.get("sequence"), data.get("notes", "")
    if status not in BET_STOP_STATUSES or type(sequence) is not int or not 1 <= sequence <= 2147483647:
        raise ValueError("Choose a supported status and positive sequence number.")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter notes of at most 8,000 characters.")
    schedule = session.scalar(select(Schedule).where(
        Schedule.id == run, Schedule.status.in_(("Published", "Draft", "Paused")),
        select(ScheduleItem.id).where(ScheduleItem.schedule_id == Schedule.id, ScheduleItem.work_type == GROUP).exists(),
    ).with_for_update())
    if schedule is None:
        return False
    item_query = select(ScheduleItem).where(
        ScheduleItem.id == stop, ScheduleItem.schedule_id == run,
        ScheduleItem.work_type.in_((GROUP, "Deferred Work Order")),
    )
    linked_order = session.scalar(item_query.with_only_columns(ScheduleItem.deferred_work_order_id)
                                  .where(ScheduleItem.work_type == "Deferred Work Order"))
    order = session.get(DeferredWorkOrder, linked_order, with_for_update=True) if linked_order else None
    item = session.scalar(item_query.with_for_update())
    if item is None:
        return False
    area = data.get("area")
    if area is not None and (type(area) is not int or item.team_id != area):
        raise TerritoryConflict("The selected team does not match this stop.")
    if "version" in data and data["version"] != session.scalar(
            text("select updated_at::text from schedule_items where id=:id"), {"id":stop}):
        raise TerritoryConflict("This stop changed. Refresh the schedule before editing.")
    if scheduled != item.schedule_date or status in ("Rain Delay", "Needs Rescheduled"):
        item.original_schedule_date = item.original_schedule_date or item.schedule_date
    if status in ("Rain Delay", "Needs Rescheduled"):
        item.rain_delay = status == "Rain Delay"
    item.schedule_date = scheduled
    item.sequence_number = sequence
    item.status = status
    item.completion_notes = notes
    if order is not None:
        scheduler.sync_deferred_stop_completion(order, item, status, notes)
    session.add(AuditLog(action_type="BET schedule stop edited", table_name="schedules", record_id=run,
                         description=_team_tag([item.team_id]) +
                         f"{actor} updated stop #{stop}: {scheduled}, sequence {sequence}, {status}."))
    return True


def delete_published_run(session, run, reset_completed_stores, actor):
    schedule = session.scalar(select(Schedule).where(
        Schedule.id == run, Schedule.status.in_(("Published", "Draft", "Paused")),
        select(ScheduleItem.id).where(ScheduleItem.schedule_id == Schedule.id, ScheduleItem.work_type == GROUP).exists(),
    ).with_for_update())
    if schedule is None:
        return None
    if session.scalar(select(ScheduleItem.id).where(
        ScheduleItem.schedule_id == run,
        ScheduleItem.work_type.not_in((GROUP, "Deferred Work Order")) | ScheduleItem.work_type.is_(None),
    ).limit(1)) is not None:
        raise TerritoryConflict("This schedule contains stops from another service.")
    result = scheduler.delete_schedule_in_session(session, run, reset_completed_stores)
    session.add(AuditLog(action_type="BET schedule deleted", table_name="schedules", record_id=run,
                         description=f"{actor} deleted {result['items']} stops, released {result['released_dwo']} deferred work orders, "
                                     f"and reset {result['reset_stores']} stores from {result['name']}."))
    return result


def published_log(query, run, team=None):
    return query(r"""
        select id as revision, created_at as change_date, action_type as adjustment_type, description as notes
        from audit_log
        where (table_name = 'schedules' and record_id = :run and
               (cast(:team as integer) is null or case
                    when description like '[BET teams %' then description ~ :area_pattern
                    else exists (select 1 from schedules where id = :run and team_id = :team)
                    end))
           or (table_name in ('schedule_items','deferred_work_orders') and description ~ :run_reference
               and (cast(:team as integer) is null or description ~ :team_reference))
        order by created_at desc, id desc
    """, {"run": run, "team": team, "team_reference": rf"\mteam_id={team}\M",
          "run_reference": rf"\mschedule_id={run}\M",
          "area_pattern": rf"^\[BET teams ([0-9]+,)*{team}(,|\])"})


def published_summary(stops, run, history):
    brand = stops[stops["work_type"].eq(GROUP)]
    unfinished = brand[brand["status"].isin(("Scheduled", "Needs Rescheduled", "Rain Delay", "Rescheduled", "Not Completed"))]
    finish_rows = unfinished if not unfinished.empty else brand
    completed = int(brand["status"].eq("Completed").sum())
    original = brand["original_schedule_date"].fillna(brand["schedule_date"]).max()
    last = history.iloc[0] if not history.empty else {}
    return {
        "total": len(brand), "completed": completed, "remaining": len(brand) - completed,
        "original_finish": original if not brand.empty else run["end_date"],
        "current_finish": finish_rows["schedule_date"].max() if not finish_rows.empty else run["end_date"],
        "revision": len(history), "last_adjustment_date": last.get("change_date"),
        "last_adjustment_reason": last.get("adjustment_type"),
    }


def published_daily(stops):
    return stops.groupby(["schedule_date", "team_name", "work_type", "status"], dropna=False).size().reset_index(name="Count")


def _manual_pool(session, exclude_completed, *, context=False):
    pool = brand_schedule.brand_manual_route_pool(
        exclude_completed, GROUP, query=partial(read_query, session=session), include_context=context,
    )
    if pool.empty:
        return pool
    usable = ~unmappable_stores(pool)
    if not context:
        return pool.loc[usable]
    pool.loc[~usable, "route_eligible"] = False
    pool.loc[~usable, ["latitude", "longitude"]] = None
    return pool


def _assigned_counts(team, include_unassigned, exclude, query):
    counts = brand_schedule.assigned_store_counts(team, include_unassigned, exclude, GROUP, query=query)
    pool = counts["pool"]
    if not pool.empty:
        usable = ~unmappable_stores(pool)
        if not usable.all():
            missing = counts["missing_coords"]
            counts["missing_coords"] = pd.concat([missing, pool.loc[~usable, missing.columns]], ignore_index=True)
            counts["pool"] = pool.loc[usable]
    return counts


def options(session, *, manual=False, exclude_completed=True):
    query = partial(read_query, session=session)
    teams = query("""
        select distinct t.id, t.team_name, t.city, t.state from teams t
        where t.active = true and (
            t.team_type = 'Brand Enhancement' or (coalesce(t.team_type, '') in ('', 'Other') and exists (
                select 1 from stores s where s.assigned_brand_team_id = t.id and s.active = true
            ))
        )
        order by t.team_name, t.id
    """)
    result = {"teams": json_records(teams), "days": DAYS, "directions": DIRECTIONS, "stores": [], "excluded": []}
    if manual:
        pool = _manual_pool(session, exclude_completed, context=True)
        for row in json_records(pool):
            result["stores" if row.pop("route_eligible") else "excluded"].append(row)
    return result


def _manual_stores(session, data, ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 1000 or any(type(item) is not int for item in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Select up to 1,000 distinct stores in route order.")
    pool = _manual_pool(session, data.get("exclude_completed") is not False).set_index("id", drop=False)
    if not set(ids).issubset(pool.index):
        raise TerritoryConflict("Selected stores changed eligibility. Review the manual route again.")
    return pool.loc[ids]


def manual_csv(session, data):
    rows = _manual_stores(session, data, data.get("manual"))[
        ["id", "store_number", "address", "city", "state", "zip", "latitude", "longitude", "service_type", "brand_area"]
    ].copy()
    rows["Route Stop"] = range(1, len(rows) + 1)
    return report_bytes(rows, "csv", "Brand Enhancement manual route")


def area_route(session, data):
    from src.maps import stores_within_drawings

    direction, target = data.get("direction"), data.get("target")
    points, stretch = data.get("points"), data.get("stretch", [0] * 4)
    if direction not in DIRECTIONS or type(target) is not int or not 1 <= target <= 1000:
        raise ValueError("Choose a route direction and 1 to 1,000 stops.")
    radius = data.get("radius")
    if radius is not None and (type(radius) not in (int, float) or not 0 < radius <= 20016000):
        raise ValueError("Draw a circle with a valid radius in meters.")
    if (not isinstance(points, list) or (len(points) != 1 if radius else not 3 <= len(points) <= 100)
            or any(not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) for v in p)
                   or not -180 <= p[0] <= 180 or not -90 <= p[1] <= 90 for p in points)):
        raise ValueError("Draw an area with 3 to 100 valid points.")
    if (not isinstance(stretch, list) or len(stretch) != 4
            or any(type(v) not in (int, float) or not 0 <= v <= 250 for v in stretch)):
        raise ValueError("Use 0 to 250 miles for each boundary extension.")
    drawings = ([{"geometry": {"type": "Point", "coordinates": points[0]}, "properties": {"radius": radius}}]
                if radius else [{"geometry": {"type": "Polygon", "coordinates": [points]}}])
    pool = _manual_pool(session, data.get("exclude_completed") is not False)
    inside = stores_within_drawings(pool, drawings)
    eligible = inside
    bounds = None
    if any(stretch):
        bounds = brand_schedule.adjusted_drawing_bounds(drawings, *stretch)
        eligible = brand_schedule.stores_within_adjusted_bounds(pool, drawings, *stretch)
    ordered = scheduler.order_stores(eligible, direction).head(target)
    return {"ids": ordered["id"].astype(int).tolist(), "eligible": len(eligible),
            "added": len(eligible) - len(inside), "bounds": bounds}


def prepare(session, data, *, actor=None, check=False):
    team, capacity = data.get("team"), data.get("capacity")
    weekdays, direction = data.get("weekdays"), data.get("direction")
    manual = data.get("manual")
    if type(team) is not int or type(capacity) is not int or not 1 <= capacity <= 40:
        raise ValueError("Choose a valid team and a capacity of 1 to 40 stores per day.")
    try:
        start, end = date.fromisoformat(data.get("start")), date.fromisoformat(data.get("end"))
    except (ValueError, TypeError):
        raise ValueError("Choose a valid first and last work day.") from None
    if not 0 <= (end - start).days <= 370 or end.year > 9995:
        raise ValueError("Choose a schedule range up to one year.")
    if (not isinstance(weekdays, list) or not weekdays or any(day not in DAYS for day in weekdays)
            or len(set(weekdays)) != len(weekdays)
            or direction not in DIRECTIONS):
        raise ValueError("Choose working days and a supported route direction.")
    if actor is not None:
        session.execute(text("select pg_advisory_xact_lock(hashtext(current_schema()), hashtext('bet_schedule'))"))
    if team not in {row["id"] for row in options(session)["teams"]}:
        raise ValueError("Choose an active Brand Enhancement team.")
    query = partial(read_query, session=session)
    exclude = data.get("exclude_completed") is not False
    if check:
        counts = _assigned_counts(team, data.get("include_unassigned") is True, exclude, query)
        needed = (counts["remaining"] + capacity - 1) // capacity
        finish = brand_schedule.projected_completion_date(start, weekdays, needed)
        return {
            "assigned": counts["assigned"], "remaining": counts["remaining"], "eligible": len(counts["pool"]),
            "missing": json_records(counts["missing_coords"]), "existing": json_records(counts["conflicts"]),
            "default_days": len(scheduler.work_dates(start, end, DAYS[:5])),
            "workdays": len(scheduler.work_dates(start, end, weekdays)), "weekly_capacity": capacity * len(weekdays),
            "days_needed": needed, "finish": finish.isoformat() if finish else None,
            "deferred": session.scalar(text("select count(*) from deferred_work_orders where status in ('Available','Assigned')")),
        }
    if manual is not None:
        pool = _manual_stores(session, data, manual)
        draft = brand_schedule.build_manual_brand_preview(pool.to_dict("records"), start, end, weekdays, capacity)
        if not draft.empty and len(draft) < len(manual):
            raise ValueError(f"Only {len(draft)} of {len(manual)} selected stores fit. Extend the date range, "
                             "increase capacity or choose fewer stores.")
        stats = {"eligible": len(manual)}
        unavailable = []
    else:
        counts = _assigned_counts(team, data.get("include_unassigned") is True, exclude, query)
        draft = scheduler.build_schedule_preview(counts["pool"], start, end, weekdays, capacity, direction)
        stats = {"assigned": counts["assigned"], "eligible": len(counts["pool"]), "remaining": counts["remaining"]}
        unavailable = json_records(counts["missing_coords"])
    if draft.empty:
        if not scheduler.work_dates(start, end, weekdays):
            raise ValueError("No workdays in this range. Company holidays and unselected weekdays are skipped.")
        raise ValueError("No eligible stores. Review team assignments, existing stops and coordinates.")
    conflicts = scheduler.schedule_publish_conflicts(draft, GROUP, team_id=team, session=session)
    rows = json_records(draft)
    payload = {"rows": rows, "stats": stats, "missing_coordinates": unavailable, "conflicts": json_records(conflicts)}
    signature = sha256(json.dumps([team, str(start), str(end), weekdays, payload], sort_keys=True).encode()).hexdigest()
    if actor is None:
        return {**payload, "signature": signature}
    if data.get("confirm") is not True or data.get("signature") != signature:
        raise TerritoryConflict("The draft changed. Generate and review it again before publishing.")
    if draft.empty or not conflicts.empty:
        raise ValueError("Review any conflicts and generate at least one eligible stop.")
    name, notes = data.get("name"), data.get("notes", "")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200 or not isinstance(notes, str) or len(notes) > 1000:
        raise ValueError("Enter a schedule name up to 200 characters and notes up to 1,000 characters.")
    identifier = scheduler.save_schedule_in_session(
        session, draft, name.strip(), team, None, "Weekly", start, end, "Published", GROUP, actor, notes, weekdays,
    )
    session.add(AuditLog(action_type="Brand Enhancement schedule published", table_name="schedules",
                         record_id=identifier, description=name.strip()))
    session.commit()
    return {"id": identifier, "created": len(draft)}
