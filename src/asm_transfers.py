"""Transactional store ownership handoffs. Work and GPS evidence stay in the original schema."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4, UUID

from sqlalchemy import text

from src.auth import _safe_identifier
from src.react_territories import TerritoryConflict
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
    if batch["sender"] == me:
        return {"available": ["return"], "pending": ["cancel"]}.get(state, [])
    if state == "available":
        return ["claim"]
    if batch["recipient"] == me:
        return {"pending": ["accept", "decline"], "claimed": ["reverse"], "accepted": ["reverse"]}.get(
            state, []
        )
    return []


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
                events=b["events"],
                actions=options(b, actor),
                stores=detail["items"],
                retain=detail["retain"],
            )
        )
    return dict(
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

    rows = fetch(
        f'select * from "{schema}".stores where store_number=any(:numbers) order by id', numbers=numbers
    )
    ids = [r["id"] for r in rows]
    jobs = fetch(
        f"""select id,store_id,status,schedule_date,work_type,employee_id,team_id,updated_at
                     from "{schema}".schedule_items where store_id=any(:ids) order by id""",
        ids=ids,
    )
    staff = fetch(f"""select id,employee_number,role,full_name,active from "{schema}".employees order by id""")
    teams = fetch(f"""select id,team_name,team_type,active from "{schema}".teams order by id""")
    roster = {"employee": {r["id"]: r for r in staff}, "team": {r["id"]: r for r in teams}}
    counts = {}
    for job in jobs:
        counts[job["store_id"]] = counts.get(job["store_id"], 0) + 1
    guard = fingerprint(
        [rows, jobs, [roster[kind].get(r[field]) for r in rows for field, (_, kind) in ASSIGN.items()]]
    )
    return dict(
        rows={r["store_number"]: r for r in rows},
        counts=counts,
        roster=roster,
        guard=guard,
        total=session.scalar(text(f'select count(*) from "{schema}".stores where active')),
    )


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


def has_open_handoff(session, group, numbers):
    return session.scalar(
        text("""select exists(select 1 from public.fp_store_transfers
            where group_key=:team and state in ('pending','available')
            and jsonb_exists_any(details->'numbers',cast(:numbers as text[])))"""),
        dict(team=group, numbers=numbers),
    )


def handoff(session, me, body):
    if any(key in body and type(body[key]) is not bool for key in ("confirm", "retain")):
        raise ValueError("Choose valid transfer options.")
    save = body.get("confirm") is True
    users = members(session, me, save)
    if not users:
        raise PermissionError("This account is not enrolled in an ASM sharing group.")
    group = users[me]["group_key"]
    if save:
        session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": "asm:" + group})
    op = body.get("operation")
    opening = op in ("transfer", "pool")
    if opening:
        sender, recipient = me, body.get("recipient") if op == "transfer" else None
        if op == "transfer" and (type(recipient) is not int or recipient not in users or recipient == me):
            raise PermissionError("Choose an authorized receiving ASM.")
        ids = body.get("ids")
        if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
            raise ValueError("Select active stores.")
        src = users[sender]["schema"]
        numbers = list(
            session.scalars(
                text(f'select store_number from "{src}".stores where active and id=any(:ids) order by id'),
                {"ids": ids},
            )
        )
        if len(numbers) != len(ids):
            raise TerritoryConflict("The selection changed. Refresh the map.")
        overlaps = has_open_handoff(session, group, numbers)
        if overlaps:
            raise TerritoryConflict("A selected store already has a pending transfer or is in the pool.")
        details = dict(numbers=numbers, retain=body.get("retain") is True, source_schema=src)
        events = []
        identifier = uuid4()
    else:
        identifier = UUID(str(body.get("batch")))
        found = transfers(session, me, users, identifier, save)
        if not found or op not in options(found[0], me):
            raise PermissionError("This transfer is no longer available to you.")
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
    if reverse and has_open_handoff(session, group, numbers):
        raise TerritoryConflict("Resolve newer handoffs before reversing this transfer.")
    if not opening and not cancelling and source["guard"] != details["source_guard"]:
        raise TerritoryConflict(
            "The original stores, assignments or schedule changed. Review with the sending ASM."
        )
    if reverse and destination["guard"] != details["target_guard"]:
        raise TerritoryConflict("The receiving stores, assignments or schedules changed. Reversal blocked.")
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
            rows.append(dict(store=number, assignments="No changes", scheduled=0))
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
                store=number,
                assignments=description,
                scheduled=source["counts"].get(r["id"], 0),
                receiving=destination["counts"].get(other["id"], 0) if other else 0,
            )
        )
    size = len(numbers)
    delta = -size if op in ("pool", "transfer", "accept") else size if op in ("return", "reverse") else 0
    target_delta = -size if reverse else size if destination else 0
    summary = dict(
        rows=rows,
        source=label(users[sender]),
        before=source["total"],
        after=source["total"] + delta,
        target=label(users[recipient]) if destination else None,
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
            changes,
            summary,
        ]
    )
    if not save:
        return dict(summary, review=signature)
    if signature != body.get("review"):
        raise TerritoryConflict("The transfer or assignments changed. Preview again.")
    state = dict(
        transfer="pending",
        pool="available",
        accept="accepted",
        claim="claimed",
        cancel="cancelled",
        decline="declined",
        reverse="reversed",
        **{"return": "returned"},
    )[op]
    if op in ("pool", "accept", "return", "reverse"):
        write_rows(session, src, [dict(id=r["id"], active=delta > 0) for r in source["rows"].values()])
    if op in ("accept", "claim", "reverse"):
        write_rows(session, dst, changes)
        if not reverse:
            details.update(
                prior=prior, target_guard=snapshot(session, users[recipient], numbers, False)["guard"]
            )
    details["source_guard"] = snapshot(session, users[sender], numbers, False)["guard"]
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
    return {"message": f"{size} {noun} · {state}", "batch": str(identifier)}


def guard_inventory(session):
    """Prevent replacing an open offer or reactivating a pooled source by import or edit."""
    if not session.scalar(text("select to_regclass('public.fp_store_transfers') is not null")):
        return
    session.flush()
    conflict = session.scalar(text("""
        with moves as (
            select t.state,t.updated_at,t.details->>'source_schema' as src,
                   t.details->>'target_schema' as dst,n.number
            from public.fp_store_transfers t
            cross join lateral jsonb_array_elements_text(t.details->'numbers') n(number)
            where t.state in ('pending','available','accepted','claimed','reversed','returned')
              and current_schema() in (t.details->>'source_schema',t.details->>'target_schema')
        ), latest as (
            select distinct on (number) * from moves order by number,updated_at desc
        )
        select exists (
            select 1 from latest t left join stores s on s.store_number=t.number
            where (t.state='pending' and t.src=current_schema() and not coalesce(s.active,false))
               or (s.active and (
                    (t.state in ('available','accepted','claimed') and t.src=current_schema())
                 or (t.state in ('pending','reversed') and t.dst=current_schema())
               ))
        )"""))
    if conflict:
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
