"""Read-only schedule correspondence. No recipients, delivery service or planner."""
from base64 import b64encode
from collections import Counter, defaultdict
from datetime import date
from email.message import EmailMessage
from email.policy import SMTP
from functools import partial
from hashlib import sha256
from html import escape
from io import BytesIO
import json
from zipfile import ZIP_DEFLATED, ZipFile

import pandas as pd
from sqlalchemy import text

from src import react_brand_schedule as bet, react_calibration_schedule as cal, react_workflows as workflows
from src.pmt_carryover import REASON as IMPORTED_CARRYOVER
from src.pmt_run_reports import review_active_export, selected_full_team_rows
from src.pmt_schedule_reader import month_only_visit, read_query
from src.pmt_schedule_exports import pmt_route_map_png
from src.scheduler import haversine_miles


class Changed(ValueError):
    pass


def source(session, service, run, team):
    backlog = []
    if service == "PMT":
        plan = next((r for r in workflows.published_runs(session) if r["id"] == run), None)
        if not plan or plan["status"].strip().lower() != "published":
            raise Changed("Choose a published PMT schedule.")
        saved = selected_full_team_rows(plan, session)
        if not review_active_export(saved)[1]["valid"]:
            raise Changed("Resolve the schedule conflicts before drafting an email.")
        frame = saved.rename(columns={"schedule_item_id": "id"})
        backlog = workflows.records(session.execute(text("""
            select b.employee_id, e.full_name as technician, s.store_number, s.id as store_id
            from pmt_schedule_backlog b join stores s on s.id=b.store_id
            join employees e on e.id=b.employee_id
            where b.pmt_schedule_run_id=:run and b.status='Not Scheduled'
            order by b.employee_id, s.store_number, s.id
        """), {"run": run}))
        start, end = plan["cycle_start"], plan["cycle_end"]
    else:
        query = partial(read_query, session=session)
        plans = bet.published_runs(query) if service == "BET" else cal.published_runs(session)
        plan = next((r for r in workflows.json_records(plans) if r["id"] == run), None)
        if not plan or plan["status"] != "Published":
            raise Changed("Only published schedules can be shared.")
        if service == "BET":
            frame = bet.published_items(query, run)
            if team:
                if team not in (plan["areas"] or {}):
                    raise Changed("Choose a team in this run.")
                frame = frame[frame.team_id == int(team)]
            frame = frame.rename(columns={"team_id": "employee_id", "team_name": "technician", "stop": "sequence_number"})
        else:
            frame = cal.published_items(session, run).rename(columns={"completion_notes": "notes"})
        locations = query("""
            select si.id, si.store_id, si.employee_id as person, s.latitude, s.longitude, s.state as region
            from schedule_items si join stores s on s.id=si.store_id where si.schedule_id=:run
        """, {"run": run})
        if not frame.empty:
            frame = frame.merge(locations, on="id", how="left")
            if service == "Calibration":
                frame["employee_id"] = frame.person
            frame["state"] = frame.region
        start, end = plan["start_date"], plan["end_date"]

    rows = []
    for row in workflows.json_records(frame):
        status = (row.get("status") or "Scheduled").strip()
        if status.lower() in {"cancelled", "canceled", "void", "voided", "deleted", "skipped",
                              "archived", "superseded", "transferred"}:
            continue
        if any(not row.get(k) for k in ("store_id", "store_number", "employee_id", "technician",
                                        "schedule_date", "sequence_number")):
            raise Changed("Check missing stores, assignments, dates or stop numbers before sharing.")
        # Never serialize the PMT reader's home fields or distance from home.
        day = row["schedule_date"][:10]
        monthly = service == "PMT" and month_only_visit(plan.get("schedule_mode"), row.get("schedule_source"))
        rows.append(dict(person=str(int(row["employee_id"])), name=row["technician"], store=row["store_number"],
                         store_id=int(row["store_id"]), month=day[:7], day="" if monthly else day,
                         stop=int(row["sequence_number"]), status=status, address=row.get("address") or "",
                         city=", ".join(filter(None, (row.get("city"), row.get("state")))),
                         lat=row.get("latitude"), lon=row.get("longitude"), notes=row.get("notes") or "",
                         kind=row.get("work_type", "")))
    if not rows and not backlog:
        raise Changed("No saved assignments are available for this run.")
    people = {r["person"]: r["name"] for r in rows}
    if len({b["store_id"] for b in backlog}) != len(backlog):
        raise Changed("Check conflicting assignments in the unscheduled backlog.")
    for r in backlog:
        people[str(r["employee_id"])] = r["technician"]
    if not all(people.values()):
        raise Changed("Check missing assignment names.")
    frequency = Counter(n.casefold() for n in people.values())
    for key, name in people.items():
        if frequency[name.casefold()] > 1:
            people[key] = f"{name} (#{key})"
    people = dict(sorted(people.items(), key=lambda item: (item[1].casefold(), item[0])))
    # Delays may shift dated visits beyond the original planning window.
    days = [r["day"] for r in rows if r["day"]]
    period = [min([str(start)[:10], *days]), max([str(end)[:10], *days])]
    months = sorted({r["month"] for r in rows})
    digest = sha256(json.dumps([service, run, period, people, rows, backlog], default=str, sort_keys=True).encode())
    return dict(people=people, months=months, period=period, version=digest.hexdigest(),
                dated=any(r["day"] for r in rows)), rows, backlog


def label(month):
    return date.fromisoformat(month + "-01").strftime("%B %Y")


def selection(data, key, available):
    keys = data.get(key, [])
    if not isinstance(keys, list) or any(not isinstance(k, str) or k not in available for k in keys):
        raise ValueError("Review your selection and try again.")
    return set(keys)


def compose(service, run, catalog, rows, backlog, data):
    persons = selection(data, "people", catalog["people"]) or set(catalog["people"])
    months = selection(data, "months", catalog["months"])
    fields = selection(data, "fields", {"name","scheduled","released","remaining","stop","store","address",
                                       "city","month","date","carry","miles","time","notes","totals"})
    mode = data.get("maps", "none")
    if mode not in ("inline", "attached", "none") or not fields.intersection({"store","address"}):
        raise ValueError("Include a store number or address.")
    if len(persons) > 1 and "name" not in fields:
        raise ValueError("Include names to distinguish assignments.")
    if len(months or catalog["months"]) > 1 and "month" not in fields and (service == "PMT" or "date" not in fields):
        raise ValueError("Include month headings for multiple months.")
    def line(key):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > 3000:
            raise ValueError("Use up to 3,000 characters per message field.")
        return value.strip()

    period = ", ".join(map(label, sorted(months))) if months else " – ".join(catalog["period"])
    if len(period) > 110:
        period = f"{len(months)} selected months"
    subject = f"{period} | {service} Store Assignments & Routes"
    plain, html, images, warnings = [], [], {}, []
    compact = data.get("compact") is True
    pad = 4 if compact else 8

    def block(value, heading=False):
        if not value:
            return
        plain.append(value)
        style = "font-size:17px;font-weight:bold;color:#075e50" if heading else ""
        html.append(f'<p style="margin:10px 0;{style}">{escape(value).replace(chr(10), "<br>")}</p>')

    def table(lines):
        html.append('<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font:14px Arial;color:#182c40">')
        for left, right in lines:
            plain.append(" · ".join(filter(None, (left, right))))
            style = f'padding:{pad}px;border-bottom:1px solid #d5dfe7;vertical-align:top;text-align:left'
            html.append(f'<tr><th style="{style};width:30%;background:#f0f6f6">{escape(left)}</th>'
                        f'<td style="{style}">{escape(right)}</td></tr>')
        html.append('</table>')

    chosen = [r for r in rows if r["person"] in persons and (not months or r["month"] in months)]
    pending = [b for b in backlog if str(b["employee_id"]) in persons] if not months else []
    if not chosen and not pending:
        raise ValueError("No stops match this selection. Change the period or assignments.")
    if not months and {r["store_id"] for r in rows}.intersection(b["store_id"] for b in pending):
        raise Changed("A store is both scheduled and in the backlog. Check the run before sharing.")

    def totals(stops, waiting):
        saved = len({r["store_id"] for r in stops})
        left = len({b["store_id"] for b in waiting})
        parts = []
        if service == "PMT" and not months and "released" in fields:
            parts.append(f"{saved+left} released")
        if "scheduled" in fields:
            parts.append(f"{saved} scheduled store" + ("" if saved == 1 else "s"))
            if saved != len(stops):
                parts.append(f"{len(stops)} visits")
        if service == "PMT" and not months and "remaining" in fields:
            parts.append(f"{left} unscheduled")
        return "  ·  ".join(parts)

    greeting = "Hello team," if len(persons) > 1 or service == "BET" else "Hello,"
    if len(persons) == 1 and "name" in fields and service != "BET":
        greeting = "Hello " + catalog["people"][next(iter(persons))] + ","
    block(greeting)
    block(line("intro"))
    block(f"{service}  ·  {period}  ·  Published run #{run}", True)
    if "totals" in fields and len(persons)>1:
        block(totals(chosen, pending))
    if not months and service == "PMT" and "released" in fields:
        block("Released stores include saved assignments and the run’s unscheduled backlog.")
    if fields.intersection({"miles","time"}):
        block("Straight-line estimates between consecutive stores only." +
              (" Drive time assumes 35 mph." if "time" in fields else ""))
    if mode != "none":
        block("Maps show saved stop order only. Use navigation for road directions.")
    if data.get("people"):
        empty = persons - {r["person"] for r in chosen} - {str(b["employee_id"]) for b in pending}
        if empty:
            warnings.append("No assignments for " + ", ".join(catalog["people"][p] for p in sorted(empty))
                            + " in this selection. Omitted from the email.")
    for person, name in catalog["people"].items():
        if person not in persons:
            continue
        stops = [r for r in chosen if r["person"] == person]
        waiting = [b for b in pending if str(b["employee_id"]) == person]
        if not stops and not waiting:
            continue
        if len(persons) > 1 or service == "BET" or "name" not in fields:
            block(name if "name" in fields else "Assignments", True)
        block(totals(stops, waiting))
        groups = defaultdict(list)
        for r in stops:
            groups[r["month"] if service == "PMT" else r["day"]].append(r)
        for number, (key, group) in enumerate(sorted(groups.items()), 1):
            group.sort(key=lambda r:r["stop"])
            if len({r["stop"] for r in group}) != len(group):
                raise Changed("Duplicate stop numbers in a route. Check the saved order before sharing.")
            title = label(key[:7]) if "month" in fields else ""
            if service != "PMT" and "date" in fields:
                title = key
            if service != "PMT" and "date" not in fields and len(groups) > 1:
                title = (title + " · " if title else "") + f"Route {number}"
            if title != period:
                block(title)
            lines = []
            previous = None
            valid_map = True
            for r in group:
                left, right = [], []
                if "stop" in fields:
                    left.append(f'Stop {r["stop"]}')
                if "store" in fields:
                    left.append("Store "+r["store"])
                if "date" in fields and service == "PMT" and r["day"]:
                    right.append(r["day"])
                for field in ("address","city"):
                    if field in fields and r[field]:
                        right.append(r[field])
                if "store" not in fields and not r["address"]:
                    raise ValueError("An address is missing. Include store numbers.")
                if service == "BET":
                    right.append(r["kind"])
                if r["status"].lower() != "scheduled":
                    right.append(r["status"])
                if service == "PMT" and "carry" in fields and r["notes"].lower().startswith(("carryover from prior cycle", "imported carryover", IMPORTED_CARRYOVER.lower())):
                    right.append("Carryover")
                if "notes" in fields and r["notes"]:
                    right.append(r["notes"])
                point = (r["lat"],r["lon"])
                if None in point or not (-90 <= point[0] <= 90 and -180 <= point[1] <= 180) or point == (0,0):
                    point = None
                    valid_map = False
                if lines and fields.intersection({"miles","time"}):
                    if previous and point:
                        miles = haversine_miles(*previous,*point)
                        if "miles" in fields:
                            right.append(f"~{miles:.1f} mi")
                        if "time" in fields:
                            right.append(f"~{round(miles*60/35)} min")
                    else:
                        right.append("Estimate unavailable")
                previous = point
                lines.append((" · ".join(left), " · ".join(right)))
            table(lines)
            if mode != "none":
                identity = (name+" · " if "name" in fields else "") + (title or service)
                if not valid_map:
                    warning = identity + " — map unavailable due to missing or invalid store coordinates."
                    block(warning)
                    warnings.append(warning)
                    continue
                for offset in range(0,len(group),12):
                    chunk = group[offset:offset+12]
                    filename = f"{service}-{run}-route-{len(images)+1:03}.png"
                    points = pd.DataFrame([dict(latitude=r["lat"], longitude=r["lon"], sequence_number=r["stop"],
                                                store_number=r["store"] if "store" in fields else "") for r in chunk])
                    caption = identity
                    if len(group) > 12:
                        caption = f"Part {offset//12+1} · {identity}"
                    png = pmt_route_map_png(points, caption, width=720, height=410, portable=True)
                    if not png:
                        raise ValueError("Map images unavailable. Choose no maps to continue.")
                    images[filename] = png.getvalue()
                    if mode == "inline":
                        html.append(f'<img width="480" style="display:block;margin-top:12px;max-width:100%;height:auto" alt="{filename}" src="cid:{filename}@fieldplanner">')
                        plain.append("Route image · "+filename)
                    else:
                        block("Route attachment · "+filename)
        if waiting and "remaining" in fields:
            block("Unscheduled · No assigned dates" + (" · " + ", ".join(b["store_number"] for b in waiting)
                                                       if "store" in fields else ""))
    block(line("closing"))
    block(line("signature"))
    body = '<div style="font:15px/1.5 Arial,sans-serif;color:#182c40;background:#fff;max-width:680px;padding:14px">' + "".join(html) + "</div>"
    return subject, "\n".join(plain), body, images, warnings


def output(bundle, action, inline):
    subject, plain, html, images, warnings = bundle
    if action == "preview":
        for name, image in images.items():
            html = html.replace(f'src="cid:{name}@fieldplanner"', 'src="data:image/png;base64,' + b64encode(image).decode() + '"')
        return dict(subject=subject, text=plain, html=html, maps=len(images), warnings=warnings)
    if action == "maps":
        if not images:
            raise ValueError("No maps available for this selection.")
        stream = BytesIO()
        with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
            for name, image in images.items():
                archive.writestr(name, image)
        return stream.getvalue()
    message = EmailMessage(policy=SMTP)
    message["Subject"] = subject
    message["X-Unsent"] = "1"
    message.set_content(plain, cte="base64")
    message.add_alternative(html, subtype="html", cte="base64")
    for name, image in images.items():
        if inline:
            message.get_payload()[1].add_related(image, maintype="image", subtype="png", cid=f"<{name}@fieldplanner>",
                                                disposition="inline", filename=name)
        else:
            message.add_attachment(image, maintype="image", subtype="png", filename=name)
    return message.as_bytes()
