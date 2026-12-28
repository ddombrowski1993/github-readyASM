"""Transactional store ownership handoffs. Work and GPS evidence stay in the original schema."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4, UUID

from sqlalchemy import text

from src import asm_ownership as ownership
from src.auth import _safe_identifier
from src.react_territories import TerritoryConflict
from src.schedule_views import current_schedule_condition
from src.store_metros import group_stores

LOCATION = (
    "store_number",
    "store_name",
    "address",
    "city",
    "state",
    "zip",
    "latitude",
    "longitude",
    "service_type",
)
ASSIGN = {
    f"assigned_{service}_{kind}_id": (label, kind)
    for service, label in [("pmt", "PMT"), ("brand", "BET"), ("calibration", "Calibration")]
    for kind in ("employee", "team")
}
FIELDS = (*LOCATION, *ASSIGN)


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def members(session, actor, lock=False):
    if not session.scalar(text("""select to_regclass('public.fp_asm_members') is not null
        and to_regclass('public.fp_store_transfers') is not null""")):
        return None
    sql = """select u.id, u.account_slug, m.group_key, concat_ws(' ',u.first_name,u.last_name) as name
             from public.fp_asm_members m join public.app_users u on u.id=m.user_id
             where m.group_key=(select group_key from public.fp_asm_members where user_id=:me)
             and u.active=1 and u.account_slug is not null order by u.id"""
    users = {}
    for row in session.execute(text(sql + (" for share of u,m" if lock else "")), {"me": actor}).mappings():
        if row["account_slug"]:
            users[row["id"]] = dict(row, schema=_safe_identifier("fp_" + row["account_slug"]))
    if actor not in users or len({u["schema"] for u in users.values()}) != len(users):
        return {}
    return users


def label(user):
    return f"{user['name']} (#{user['id']})"


def transfers(session, actor, users, identifier=None, lock=False):
    if not users:
        return []
    sql = """select * from public.fp_store_transfers where group_key=:team
             and (sender=:me or recipient=:me or state='available')"""
    if identifier:
        sql += " and id=:batch"
    sql += " order by updated_at desc"
    if lock:
        sql += " for update"
    return [
        r
        for r in session.execute(
            text(sql), dict(me=actor, team=users[actor]["group_key"], batch=identifier)
        ).mappings()
        if r["sender"] in users and (r["recipient"] is None or r["recipient"] in users)
    ]


def options(batch, me):
    state = batch["state"]
    if state == "pending" and batch["details"].get("requested"):
        return ["approve","reject"] if batch["sender"] == me else ["cancel"]
    if batch["sender"] == me:
        return {"available": ["return"], "pending": ["cancel"]}.get(state, [])
    if state == "available":
        return ["claim"]
    if batch["recipient"] == me:
        return {"pending": ["accept", "decline"], "claimed": ["reverse"], "accepted": ["reverse"]}.get(
            state, []
        )
    return []


def pending_counts(session, actor):
    users = members(session, actor)
    if not users:
        return dict(incoming=0, outgoing=0)
    incoming, outgoing = session.execute(text("""
        select count(*) filter(where requester<>:me),count(*) filter(where requester=:me)
        from (select coalesce((details->>'requester')::integer,sender) requester
              from public.fp_store_transfers where group_key=:team and state='pending'
              and (sender=:me or recipient=:me) and sender=any(:allowed) and recipient=any(:allowed)) requests
    """), dict(me=actor,team=users[actor]["group_key"],allowed=list(users))).one()
    return dict(incoming=incoming,outgoing=outgoing)


def directory(session, actor):
    users = members(session, actor)
    batches = []
    for b in transfers(session, actor, users):
        detail = b["details"]
        batches.append(
            dict(
                id=str(b["id"]),
                sender=label(users[b["sender"]]),
                recipient=label(users[b["recipient"]]) if b["recipient"] else None,
                state=b["state"],
                requester=label(users[detail.get("requester", b["sender"])]),
                outgoing=detail.get("requester", b["sender"])==actor,
                reason=detail.get("reason",""),
                requested=detail.get("requested",False),
                events=b["events"],
                actions=options(b, actor),
                stores=detail["items"],
                retain=detail["retain"],
            )
        )
    conflicts = []
    if users and session.scalar(text("select to_regclass('stores') is not null")):
        inv = ownership.inspect_group(session)
        if inv:
            for number in sorted(inv.overlaps()):
                conflicts.append(dict(store=number, owners=", ".join(r["owner"] for r in inv.owners[number])))
    return dict(
        conflicts=conflicts,
        installed=users is not None,
        enrolled=bool(users),
        batches=batches,
        recipients=[dict(value=str(k), label=label(u)) for k, u in (users or {}).items() if k != actor],
    )


def snapshot(session, user, numbers, lock):
    schema = user["schema"]

    def fetch(sql, **params):
        return [
            dict(r) for r in session.execute(text(sql + (" for update" if lock else "")), params).mappings()
        ]

    original = {ownership.key(n): n for n in numbers}
    matched = [row.id for row in session.execute(text(f'select id,store_number from "{schema}".stores'))
               if ownership.key(row.store_number) in original]
    rows = fetch(f'select * from "{schema}".stores where id=any(:ids) order by id', ids=matched)
    if len(original) != len(numbers) or len(set(ownership.key(r["store_number"]) for r in rows)) != len(rows):
        raise TerritoryConflict("Multiple local records match this number. Review ownership first.")
    ids = [r["id"] for r in rows]
    current = current_schedule_condition("si", f'"{schema}".pmt_schedule_runs')
    jobs = fetch(
        f"""select id,store_id,status,schedule_date,work_type,employee_id,team_id,updated_at,
                   (schedule_date >= current_date {current}
                    and lower(trim(coalesce(status,''))) not in ('completed','cancelled','canceled','closed')) as upcoming
              from "{schema}".schedule_items si where store_id=any(:ids) order by id""",
        ids=ids,
    )
    staff = fetch(f"""select id,employee_number,role,full_name,active from "{schema}".employees order by id""")
    teams = fetch(f"""select id,team_name,team_type,active from "{schema}".teams order by id""")
    roster = {"employee": {r["id"]: r for r in staff}, "team": {r["id"]: r for r in teams}}
    counts, impact = {}, {}
    for job in jobs:
        counts[job["store_id"]] = counts.get(job["store_id"], 0) + 1
        # Preserve the original fingerprint of all saved jobs for outstanding requests.
        if job.pop("upcoming"):
            counts_by_type = impact.setdefault(job["store_id"], {})
            counts_by_type["upcoming stops"] = counts_by_type.get("upcoming stops",0)+1
    tables = set(session.scalars(text("select tablename from pg_tables where schemaname=:s"), {"s":schema}))
    evidence = []
    for table, title, condition in (
        ("deferred_work_orders", "open deferred orders", "completed_date is null"),
        ("pmt_schedule_backlog", "PMT backlog", "true"),
        ("site_visits", "planned visits", "visit_date is null"),
    ):
        if table not in tables or not ids:
            continue
        records = fetch(f"""select id,store_id,status,updated_at from "{schema}".{table}
            where store_id=any(:ids) and {condition} and lower(coalesce(status,'')) not in
            ('complete','completed','cancelled','canceled','closed','closed complete','resolved','visited')
            order by id""",ids=ids)
        evidence.append([table, records])
        for record in records:
            by_type = impact.setdefault(record["store_id"], {})
            by_type[title] = by_type.get(title,0)+1
    # Use the latest reporting snapshots only. Keep identifiers, technicians,
    # comments and equipment records out of the cross-workspace response.
    by_number = {ownership.key(row["store_number"]):row["id"] for row in rows}
    def count_orders(title, orders):
        for record in orders:
            store_id = by_number.get(ownership.key(record["number"]))
            if store_id is not None:
                by_type = impact.setdefault(store_id, {})
                by_type[title] = by_type.get(title,0)+1
                evidence.append([title,record])
    if ids and "pm_work_order_snapshots" in tables:
        count_orders("open PM orders",fetch(f"""
            select id, store_number as number,normalized_status,updated_at from "{schema}".pm_work_order_snapshots
            where workspace_key=:slug and present_in_latest_upload
            and coalesce(nullif(ltrim(split_part(trim(store_number),'.',1),'0'),''),'0')=any(:numbers)
            and normalized_status not in ('Completed','Canceled') order by id
        """,slug=user["account_slug"],numbers=list(by_number)))
    if ids and {"equipment_reporting_snapshots","equipment_reporting_work_orders"} <= tables:
        count_orders("open equipment orders",fetch(f"""
            select snapshot_id,wo,store as number,status from "{schema}".equipment_reporting_work_orders
            where snapshot_id=(select id from "{schema}".equipment_reporting_snapshots
                order by as_of desc,id desc limit 1)
            and coalesce(nullif(ltrim(trim(store),'0'),''),'0')=any(:numbers)
            and status in ('Accepted','Work In Progress') order by wo
        """,numbers=list(by_number)))
    guard = fingerprint(
        [rows, jobs, [roster[kind].get(r[field]) for r in rows for field, (_, kind) in ASSIGN.items()]]
    )
    return dict(
        rows={original[ownership.key(r["store_number"])]: r for r in rows},
        impact=impact, work_guard=fingerprint(evidence),
        counts=counts,
        roster=roster,
        guard=guard,
        total=session.scalar(text(f'select count(*) from "{schema}".stores where active')),
    )


def describe_work(counts):
    return ", ".join(f"{count} {label.removesuffix('s') if count == 1 else label}"
                     for label, count in counts.items()) or "None flagged"


def plan_assignments(source, dest, row, retain, show_names):
    proposed, summary = {}, []
    for key, (title, kind) in ASSIGN.items():
        proposed[key] = None
        if row[key] is None:
            continue
        member = source["roster"][kind].get(row[key])
        fields = ("employee_number", "role") if kind == "employee" else ("team_name", "team_type")

        def identity(item):
            return tuple(str(item[field] or "").strip().casefold() for field in fields)

        matches = []
        if dest and retain and member and member["active"] and all(identity(member)):
            matches = [
                item
                for item in dest["roster"][kind].values()
                if item["active"] and identity(item) == identity(member)
            ]
        expected = "Brand Enhancement" if title == "BET" else title
        eligible = member and member[fields[1]] in ([expected, "Other"] if kind == "team" else [expected])
        if eligible and len(matches) == 1 and str(row["service_type"] or "Standard").strip() == "Standard":
            proposed[key] = matches[0]["id"]
        who = (member.get("full_name") or member.get("team_name")) if member and show_names else kind
        outcome = "unassigned" if dest else "review at claim"
        if proposed[key]:
            outcome = "retained"
            if not show_names:
                outcome += " · " + (matches[0].get("full_name") or matches[0].get("team_name") or kind)
        summary.append(f"{title} {who} → {outcome}")
    return proposed, ", ".join(summary) or "Unassigned"


def write_rows(session, schema, records):
    # All identifiers come from our local allowlist, never a workbook or client payload.
    for r in records:
        columns = [key for key in (*FIELDS, "active") if key in r]
        if "id" in r:
            changes = ",".join(f"{k}=:{k}" for k in columns)
            sql = f'update "{schema}".stores set {changes},updated_at=now() where id=:id'
        else:
            keys = ",".join(columns)
            params = ",".join(":" + k for k in columns)
            sql = f'insert into "{schema}".stores ({keys},created_at,updated_at) values ({params},now(),now())'
        session.execute(text(sql), r)


def handoff(session, me, body):
    """Bulk decisions use the same preview checks and commit once for the entire selection."""
    if any(key in body and type(body[key]) is not bool for key in ("confirm", "retain")):
        raise ValueError("Choose valid transfer options.")
    save = body.get("confirm") is True
    users = members(session, me, save)
    if not users:
        raise PermissionError("This account is not enrolled in an ASM sharing group.")
    group = users[me]["group_key"]
    if save:
        ownership.lock_group(session, group)
    op = body.get("operation")
    if not isinstance(op, str):
        raise ValueError("Choose a transfer action.")
    inv = ownership.inspect_group(session)
    if not inv or inv.workspace != me or inv.team != group:
        raise PermissionError("Open your own enrolled ASM workspace.")
    if "batches" not in body:
        return _handoff(session, me, body, users, inv)
    ids = body["batches"]
    if (body.get("operation") not in ("cancel","accept","decline","approve","reject")
            or not isinstance(ids,list) or not 1 <= len(ids) <= 100
            or any(not isinstance(i,str) for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Select up to 100 distinct pending transfers for one action.")
    reviews = body.get("review")
    if body.get("confirm") is True and (not isinstance(reviews,list) or len(reviews)!=len(ids)):
        raise TerritoryConflict("Preview all selected requests first.")
    results = [_handoff(session, me, dict(body, batch=identifier,review=reviews[i] if body.get("confirm") else None),
                        users, inv, bulk=True) for i,identifier in enumerate(ids)]
    if body.get("confirm"):
        return {"message": f"{len(ids)} transfers · {results[0]['state']}"}
    return dict(review=[r["review"] for r in results],rows=[dict(row,route=r["source"]+" → "+r["target"])
                for r in results for row in r["rows"]])


def _handoff(session, me, body, users, inv, bulk=False):
    group = inv.team
    save = body.get("confirm") is True
    op = body["operation"]
    opening = op in ("transfer", "pool", "request")
    if opening:
        requested = op == "request"
        sender = body.get("owner") if requested else me
        recipient = me if requested else body.get("recipient") if op == "transfer" else None
        if (type(sender) is not int or sender not in users or
                (op != "pool" and (type(recipient) is not int or recipient not in users or sender == recipient))):
            raise PermissionError("Choose an authorized ASM in your group.")
        reason = body.get("reason", "")
        if not isinstance(reason,str) or len(reason)>500:
            raise ValueError("Enter a transfer reason of up to 500 characters.")
        src = users[sender]["schema"]
        if requested:
            wanted = body.get("numbers")
            if not isinstance(wanted,list) or not wanted or any(not isinstance(n,str) or not n or len(n)>80 for n in wanted):
                raise ValueError("Select the stores to request.")
            inv.require_owner(wanted, sender)
            ids = [inv.owners[ownership.key(n)][0]["id"] for n in wanted]
        else:
            ids = body.get("ids")
        if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
            raise ValueError("Select active stores.")
        numbers = list(session.scalars(
            text(f'select store_number from "{src}".stores where active and id=any(:ids) order by id'),
            {"ids": ids}))
        if len(numbers) != len(ids):
            raise TerritoryConflict("The selection changed. Refresh the map.")
        if any(ownership.key(n) in inv.open for n in numbers):
            raise TerritoryConflict("A selected store already has a pending transfer or is in the pool.")
        details = dict(numbers=numbers, retain=not requested and body.get("retain") is True, source_schema=src,
                       requested=requested, reason=reason.strip(), requester=me)
        events = []
        identifier = uuid4()
    else:
        identifier = UUID(str(body.get("batch")))
        found = transfers(session, me, users, identifier, save)
        if not found or op not in options(found[0], me):
            raise PermissionError("This transfer is no longer available to you.")
        op = {"approve":"accept","reject":"decline"}.get(op,op)
        batch = found[0]
        sender, recipient = batch["sender"], batch["recipient"]
        if op == "claim":
            recipient = me
        details, events = batch["details"], batch["events"]
        numbers = details["numbers"]
    src = users[sender]["schema"]
    dst = users[recipient]["schema"] if recipient else None
    if details["source_schema"] != src or details.get("target_schema", dst) != dst:
        raise TerritoryConflict("The workspace identity changed.")
    if save:
        for schema in sorted(filter(None, [src, dst])):
            if not session.scalar(
                text("select pg_try_advisory_xact_lock(hashtext(:k))"), {"k": "store-import:" + schema}
            ):
                raise TerritoryConflict("A workbook is being imported. Try again shortly.")
    source = snapshot(session, users[sender], numbers, save)
    cancelling = op in ("cancel", "decline")
    reverse = op == "reverse"
    destination = snapshot(session, users[recipient], numbers, save) if recipient and not cancelling else None
    if not cancelling:
        inv.require_owner(numbers, recipient if reverse else None if op in ("return","claim") else sender)
    if reverse and any(ownership.key(n) in inv.open for n in numbers):
        raise TerritoryConflict("Resolve newer handoffs before reversing this transfer.")
    if not opening and not cancelling and source["guard"] != details["source_guard"]:
        raise TerritoryConflict(
            "The original stores, assignments or schedule changed. Review with the sending ASM."
        )
    if reverse and destination["guard"] != details["target_guard"]:
        raise TerritoryConflict("The receiving stores, assignments or schedules changed. Reversal blocked.")
    if not opening and not cancelling and details.get("source_work_guard",source["work_guard"]) != source["work_guard"]:
        raise TerritoryConflict("Open responsibilities changed. Review the original work before proceeding.")
    if reverse and details.get("target_work_guard",destination["work_guard"]) != destination["work_guard"]:
        raise TerritoryConflict("Receiving responsibilities changed. Review before reversing.")
    if opening and (
        len(source["rows"]) != len(ids) or {r["id"] for r in source["rows"].values() if r["active"]} != set(ids)
    ):
        raise TerritoryConflict("The active list changed.")
    if opening:
        details["items"] = group_stores([{k: r[k] for k in LOCATION} for r in source["rows"].values()])
    if dst:
        details["target_schema"] = dst
    changes, prior, rows = [], {}, []
    retain = details["retain"] and body.get("retain", True) is True
    for number in numbers:
        if cancelling:
            rows.append(dict(store=number, address=ownership.address(next(
                r for r in details["items"] if r["store_number"]==number)), assignments="No changes"))
            continue
        r = source["rows"][number]
        other = destination["rows"].get(number) if destination else None
        if other and other["active"] and not reverse:
            raise TerritoryConflict(f"Store {number} is already active in the receiving area.")
        values, description = plan_assignments(source, destination, r, retain, me == sender)
        if destination and not reverse:
            if other:
                prior[number] = {k: other[k] for k in FIELDS}
                if any(other[k] for k in ASSIGN):
                    raise TerritoryConflict(
                        f"Inactive store {number} has existing assignments. Review them before receiving it."
                    )
            update = {k: r[k] if r[k] is not None or not other else other[k] for k in LOCATION}
            if other:
                update["store_number"] = other["store_number"]
            changes.append(dict(update, **values, active=True, **({"id": other["id"]} if other else {})))
        if reverse:
            changes.append(
                dict(details["prior"].get(number, dict.fromkeys(ASSIGN)), id=other["id"], active=False)
            )
            description = "Restore original area. Clear transferred assignments on the receiving copy."
        if op == "return":
            description = "Restore existing assignments"
        rows.append(
            dict(
                store=number, address=ownership.address(r),
                work=describe_work(source["impact"].get(r["id"], {})),
                receiving_work=describe_work(destination["impact"].get(other["id"], {}) if other else {}),
                assignments=description,
                scheduled=source["counts"].get(r["id"], 0),
                receiving=destination["counts"].get(other["id"], 0) if other else 0,
            )
        )
    size = len(numbers)
    delta = -size if op in ("pool", "transfer", "request", "accept") else size if op in ("return", "reverse") else 0
    target_delta = -size if reverse else size if destination else 0
    summary = dict(
        rows=rows,
        source=label(users[sender]),
        before=source["total"],
        after=source["total"] + delta,
        target=label(users[recipient]) if recipient else None,
        target_before=destination["total"] if destination else None,
        target_after=destination["total"] + target_delta if destination else None,
    )
    signature = fingerprint(
        [
            group,
            me,
            op,
            None if opening else str(identifier),
            sender,
            recipient,
            retain,
            source["guard"],
            destination and destination["guard"],
            changes, details.get("reason",""), source["work_guard"], destination and destination["work_guard"],
            [summary["source"],summary["target"],rows] if bulk else summary,
        ]
    )
    if not save and (op == "request" or cancelling):
        return dict(source=summary["source"],target=summary["target"],review=signature,
                    rows=[dict(store=r["store"],address=r["address"]) for r in rows])
    if not save:
        return dict(summary, review=signature)
    if signature != body.get("review"):
        raise TerritoryConflict("The transfer or assignments changed. Preview again.")
    state = dict(
        transfer="pending", request="pending",
        pool="available",
        accept="accepted",
        claim="claimed",
        cancel="cancelled",
        decline="declined",
        reverse="reversed",
        **{"return": "returned"},
    )[op]
    # Release the old key before claiming the new one, including reversals.
    if reverse:
        write_rows(session, dst, changes)
    if op in ("pool", "accept", "return", "reverse"):
        write_rows(session, src, [dict(id=r["id"], active=delta > 0) for r in source["rows"].values()])
    if op in ("accept", "claim"):
        write_rows(session, dst, changes)
        target = snapshot(session, users[recipient], numbers, False)
        details.update(prior=prior, target_guard=target["guard"], target_work_guard=target["work_guard"])
    origin = snapshot(session, users[sender], numbers, False)
    details.update(source_guard=origin["guard"],source_work_guard=origin["work_guard"])
    events.append(
        dict(actor=label(users[me]), action=state, at=datetime.now(timezone.utc).isoformat(), retain=retain)
    )
    params = dict(
        id=identifier,
        team=group,
        sender=sender,
        recipient=recipient,
        state=state,
        details=json.dumps(details, allow_nan=False),
        events=json.dumps(events),
    )
    if opening:
        session.execute(
            text("""insert into public.fp_store_transfers(id,group_key,sender,recipient,state,details,events)
            values (:id,:team,:sender,:recipient,:state,cast(:details as jsonb),cast(:events as jsonb))"""),
            params,
        )
    else:
        session.execute(
            text("""update public.fp_store_transfers set state=:state, recipient=:recipient,
            details=cast(:details as jsonb),events=cast(:events as jsonb),updated_at=now() where id=:id"""),
            params,
        )
    for schema in filter(None, [src, dst]):
        session.execute(
            text(f"""insert into "{schema}".audit_log(action_type,table_name,description,created_at)
            values ('ASM store ownership','stores',:description,now())"""),
            {"description": f"{identifier} · {state} by account {me} · {size} stores"},
        )
    noun = "store" if size == 1 else "stores"
    return {"message": f"{size} {noun} · {state}", "batch": str(identifier), "state":state}


def guard_inventory(session):
    """Prevent replacing an open offer or reactivating a pooled source by import or edit."""
    if not session.scalar(text("select to_regclass('public.fp_store_transfers') is not null")):
        return
    session.flush()
    # Workspaces can retain different zero padding for the same store.
    # Compare the latest handoff per canonical number with the active list.
    moves = session.execute(text("""
        select state,details->>'source_schema'=current_schema() as source,
               details->'numbers' as numbers
        from public.fp_store_transfers
        where state in ('pending','available','accepted','claimed','reversed','returned')
          and current_schema() in (details->>'source_schema',details->>'target_schema')
        order by updated_at desc
    """))
    latest = {}
    for move in moves:
        for number in move.numbers:
            latest.setdefault(ownership.key(number), (move.state, move.source))
    if not latest:
        return
    active = {ownership.key(n) for n in session.scalars(text("select store_number from stores where active"))}
    for number, (state, source) in latest.items():
        if ((state == "pending" and source != (number in active))
                or (number in active and source and state in ("available", "accepted", "claimed"))
                or (number in active and not source and state == "reversed")):
            raise TerritoryConflict(
                "The list conflicts with a transfer. Review pending transfers, pooled stores and ownership history first."
            )


def inventory(session, actor, view):
    me = actor["id"]
    if view == "inactive":
        rows = session.execute(
            text("""select id,store_number,store_name,address,city,state,zip,latitude,longitude
                                     from stores where not active order by store_number""")
        ).mappings()
        inactive = [dict(r) for r in rows]
        # Historical source copies in the shared pool are still active unassigned stores.
        pooled = {
            n
            for b in transfers(session, me, members(session, me))
            if b["state"] == "available" and b["sender"] == me
            for n in b["details"]["numbers"]
        }
        return dict(stores=group_stores([r for r in inactive if r["store_number"] not in pooled]))
    if view == "all":
        from src.auth import accessible_accounts

        accounts = session.execute(text("""select id,first_name,last_name,username,account_slug,manager_user_id,
            account_role from public.app_users where active=1 and account_slug is not null""")).mappings().all()
        permitted = accessible_accounts(accounts, me, actor["account_role"])
        users = members(session, me)
        allowed = {u["id"] for u in permitted} | set(users or {})
        rows, unavailable = [], []
        for user in accounts:
            if user["id"] not in allowed or not user["account_slug"]:
                continue
            schema = _safe_identifier("fp_" + user["account_slug"])
            if not session.scalar(text("select to_regclass(:name)"), {"name": f'"{schema}".stores'}):
                unavailable.append(user["username"])
                continue
            items = session.execute(
                text(f"""select id,store_number,store_name,address,city,state,zip,latitude,longitude
                                from "{schema}".stores where active order by store_number""")
            ).mappings()
            rows.extend(dict(r, id=f"{user['id']}-{r['id']}", owner=user["username"]) for r in items)
        return dict(stores=group_stores(rows), unavailable=unavailable)
    raise ValueError("Choose a store list.")
