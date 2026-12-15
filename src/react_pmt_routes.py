"""Order a technician's draft stops using the calendar slots produced by PMT planning."""
from math import isfinite

import pandas as pd

from src import pmt_planning as planning
from src.react_territories import TerritoryConflict


def travel(stops):
    """One trip from base through the cycle and back. No road-speed model is assumed."""
    result = dict(stores=len(stops), between=None, outbound=None, returning=None, total=None)
    if stops.empty:
        return result
    legs = planning.pmt_stop_miles(stops)[1:]
    if not all(isfinite(leg) for leg in legs):
        return result
    result["between"] = round(sum(legs), 1)
    first, last = stops.iloc[0], stops.iloc[-1]
    lat, lon = first["home_latitude"], first["home_longitude"]
    if pd.notna(lat) and pd.notna(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
        outbound = planning.haversine_miles(lat, lon, first.latitude, first.longitude)
        returning = planning.haversine_miles(last.latitude, last.longitude, lat, lon)
        result.update(outbound=round(outbound, 1), returning=round(returning, 1),
                      total=round(outbound + sum(legs) + returning, 1))
    return result


def order_ids(stops):
    return stops.store_id.astype(int).tolist()


def require_subset(ids, pool):
    if (not isinstance(ids, list) or any(type(key) is not int for key in ids)
            or len(set(ids)) != len(ids) or not set(ids).issubset(pool)):
        raise ValueError("Select distinct stores assigned to this technician in the current draft.")


def sequence(stops, choice, *, preview=False, monthly=False):
    """Preview may contain a prefix. No downstream consumer can apply one."""
    mode = choice.get("mode")
    if mode not in ("recommended", "reverse", "custom"):
        raise ValueError("Choose a recommended, reversed or custom route.")
    stops = stops.sort_values(["month_start", "sequence_number"])
    ordered = order_ids(stops)
    if len(set(ordered)) != len(ordered):
        raise ValueError("Resolve duplicate stores before editing the route.")
    lookup = stops.set_index("store_id", drop=False)
    ids = choice.get("stores")
    locks = choice.get("locked", [])
    require_subset(locks, ordered)
    if ids is not None:
        require_subset(ids, ordered)
    if mode != "custom":
        expected = ordered[::-1] if mode == "reverse" else ordered
        if ids is not None and ids != expected:
            raise TerritoryConflict("The generated sequence has changed. Review this route again.")
        ids = expected
    elif ids is None:
        raise ValueError("Choose a custom stop sequence.")
    if preview and choice.get("complete") is True:
        # Follow the original order if no anchor has been selected. Otherwise
        # extend the exact manually fixed prefix with the shared next-stop optimizer.
        if not ids:
            ids = ordered
        else:
            tail = stops[~stops.store_id.isin(ids)]
            anchor = lookup.loc[ids[-1]]
            extra = planning.home_route_stops(tail, planning.NEXT_ROUTE, anchor.latitude, anchor.longitude)
            if not extra.empty:
                ids = ids + order_ids(extra)
    if not preview and len(ids) != len(ordered):
        raise ValueError("Sequence every released stop that fits the draft before applying this route.")
    route = lookup.loc[ids].copy().reset_index(drop=True)
    slots = stops.iloc[:len(ids)].reset_index(drop=True)
    conflicts = []
    if not monthly and not stops.schedule_date.is_monotonic_increasing:
        conflicts.append("Review out-of-order draft dates before changing the stop sequence.")
    for position, stop in enumerate(route.itertuples()):
        slot = slots.iloc[position]
        if (stop.store_id in locks or stop.status != "Scheduled" or getattr(stop, "locked", False)) and stop.store_id != slot.store_id:
            conflicts.append(f"Store {stop.store_number} has a locked stop.")
        fixed = getattr(stop, "fixed_date", None)
        if fixed and fixed != (slot.month_start if monthly else slot.schedule_date):
            unit = "month" if monthly else "date"
            conflicts.append(f"Store {stop.store_number} has a fixed {unit}.")
        if (stop.imported_carryover, stop.front_of_line_carryover) != (slot.imported_carryover, slot.front_of_line_carryover):
            conflicts.append(f"Store {stop.store_number} would change a protected carryover position.")
        if slot.schedule_date.replace(day=1) != slot.month_start:
            conflicts.append(f"Stop {position + 1} falls outside its planned month.")
    if conflicts and not preview:
        raise ValueError(" ".join(conflicts[:3]))
    for key in ("month_start", "month", "schedule_date", "sequence_number"):
        route[key] = slots[key]
    route = planning.refresh_pmt_draft_miles(route)
    before, after = travel(stops), travel(route)
    field = "total" if before["total"] is not None else "between"
    difference = percent = None
    if len(route) == len(stops) and after[field] is not None and before[field] is not None:
        difference = round(after[field] - before[field], 1)
        if before[field]:
            percent = round(100 * difference / before[field], 1)
    return route, dict(mode=mode, employee_id=int(stops.employee_id.iloc[0]), stores=ids,
                       recommended=ordered, locked=locks, remaining=len(ordered)-len(ids), conflicts=conflicts,
                       before=before, after=after, difference=difference, percent=percent, compared=field)


def apply_choices(draft, choices, proposal=None, *, monthly=False):
    if not isinstance(choices, list) or draft.empty:
        raise ValueError("Choose a generated draft route.")
    groups = {int(key): rows for key, rows in draft.reset_index(drop=True).groupby("employee_id", sort=False)}
    results = []
    selected = set()
    for choice in choices if proposal is None else [proposal]:
        key = choice.get("employee_id") if isinstance(choice, dict) else None
        if type(key) is not int or key not in groups or key in selected:
            raise ValueError("Choose each technician once from the generated draft.")
        selected.add(key)
        route, result = sequence(groups[key], choice, preview=proposal is not None, monthly=monthly)
        if proposal is not None:
            from src.react_workflows import json_records
            result["rows"] = json_records(route.assign(cycle_leg=planning.pmt_stop_miles(route)))
            return result
        route.index = groups[key].sort_values(["month_start", "sequence_number"]).index
        groups[key] = route
        results.append(result)
    return pd.concat(groups.values()).sort_index(), results


# One private draft per account/workspace. Save inputs, never cached addresses,
# calculated outputs, authentication data or a right to publish.
DRAFT_KEYS = ("start", "end", "default_target", "direction", "mode", "daily_limit", "use_saved",
              "avoid_weekends", "avoid_holidays", "avoid_pto", "technicians", "receivers", "edits",
              "source_version", "route_choices", "name")


def draft_key(actor, workspace):
    return f"hybrid.pmt.route.{int(actor['id'])}.{int(workspace)}"


def stored(session, key):
    import json
    from sqlalchemy import text

    value = session.scalar(text("select metadata_value from public.app_metadata where metadata_key=:key"), {"key": key})
    return json.loads(value) if value else None


def validate_pending(data, rows):
    """Check all unfinished orders against one freshly generated draft."""
    others = data.get("other_pending", [])
    if not isinstance(others, list) or (others and data.get("pending") is None):
        raise ValueError("Choose a current route for the saved sequences.")
    if data.get("pending") is None:
        return
    pools = {}
    for row in rows:
        pools.setdefault(row["employee_id"], set()).add(row["store_id"])
    for item in [data["pending"], *others]:
        if (not isinstance(item, dict) or item.get("mode") != "custom"
                or set(item) - {"employee_id", "mode", "stores", "locked"}):
            raise ValueError("Select a custom route to save in progress.")
        employee = item.get("employee_id")
        if type(employee) is not int or employee not in pools:
            raise ValueError("Choose each technician once from the generated draft.")
        pool = pools.pop(employee)
        require_subset(item.get("stores"), pool)
        require_subset(item.get("locked", []), pool)


def unfinished(record):
    if not record or not record.get("pending"):
        return set()
    return {item["employee_id"] for item in [record["pending"], *record.get("other_pending", [])]}


def check_transition(prior, data):
    # Older clients can send just the active order. Never infer that the
    # omitted technicians were finished from their last applied choices.
    if not unfinished(prior) or data.get("replace_saved") is True:
        return
    missing = unfinished(prior) - unfinished(data)
    if not missing:
        return
    applied = data.get("applied_employee")
    if (type(applied) is not int or missing != {applied} or not any(
            item["employee_id"] == applied and item["mode"] == "custom"
            for item in data.get("route_choices", []))):
        raise TerritoryConflict("Keep all unfinished technician orders, or apply the completed sequence first.")


def locked_draft(session, key, data):
    from sqlalchemy import text

    session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": key})
    prior = stored(session, key)
    if data.get("saved_version") != (prior or {}).get("version"):
        raise TerritoryConflict("Another session changed this route draft. Reload and review the saved version.")
    return prior


def check_publication(session, key, data, *, consume=False):
    from sqlalchemy import text

    prior = locked_draft(session, key, data)
    if not prior or unfinished(prior):
        raise TerritoryConflict("Finish every saved custom sequence before publishing this draft.")
    digest = prior.get("draft_version")
    if not digest:
        # Rebuild older records with their actual saved inputs. A manual-only
        # draft may have an output digest but no route choices or source field
        # in the publication request.
        from src.react_pmt_planning import draft_preview
        digest = draft_preview(session, prior["inputs"])["draft_version"]
    # Even identical stop orders can have different lock/overlap protections.
    if (data.get("draft_version") != digest or
            data.get("route_choices", []) != prior["inputs"].get("route_choices", [])):
        raise TerritoryConflict("Resume the saved route draft and review its exact stop order before publishing.")
    if consume:
        # Runs inside the publication transaction. A rejected publish rolls back this deletion.
        session.execute(text("delete from public.app_metadata where metadata_key=:key"), {"key": key})


def store(session, key, data, discard=False, *, draft_version=None, rows=()):
    import json
    from sqlalchemy import text
    from uuid import uuid4

    from src.pmt_carryover import lock_import_writes
    lock_import_writes(session)
    prior = locked_draft(session, key, data)
    if discard:
        if not prior:
            raise TerritoryConflict("This route draft is no longer available.")
        session.execute(text("delete from public.app_metadata where metadata_key=:key"), {"key": key})
        return None
    if not data.get("source_version"):
        raise ValueError("Generate a draft before saving route choices.")
    check_transition(prior, data)
    inputs = {field: data[field] for field in DRAFT_KEYS if field in data}
    for field in ("receivers", "edits", "route_choices"):
        inputs.setdefault(field, [])
    from datetime import date
    from src.pmt_evidence import cycle_for
    coverage = sorted({(r["store_id"],cycle_for(date.fromisoformat(r["schedule_date"][:10]))) for r in rows})
    result = {"version": uuid4().hex, "inputs": inputs, "draft_version": draft_version,"coverage":coverage}
    if data.get("pending") is not None:
        result["pending"] = data["pending"]
        if data.get("other_pending"):
            result["other_pending"] = data["other_pending"]
    session.execute(text("""
        insert into public.app_metadata(metadata_key, metadata_value, updated_at)
        values (:key, :value, now())
        on conflict (metadata_key) do update set metadata_value=excluded.metadata_value, updated_at=now()
    """), {"key": key, "value": json.dumps(result, allow_nan=False)})
    return result
