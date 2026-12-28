"""Read ownership from approved ASM workspaces. The shared key index only enforces uniqueness."""
from collections import defaultdict
from dataclasses import dataclass, field
import re

from sqlalchemy import text

from src.auth import _safe_identifier
from src.imports import clean_store_number
from src.react_territories import TerritoryConflict


def key(value):
    raw = str(value).strip()
    digits = raw.split(".")[0] if re.fullmatch(r"[0-9]+(?:[.]0+)?", raw) else clean_store_number(raw)
    return (digits.lstrip("0") or "0") if digits else raw.upper()


def address(row):
    return ", ".join(str(row[k]) for k in ("address", "city", "state", "zip") if row.get(k))


def lock_group(session, group):
    if not session.scalar(text("select pg_try_advisory_xact_lock(hashtext(:key))"), {"key":"asm:" + group}):
        raise TerritoryConflict("Another ASM is updating ownership. Refresh and try again.")


@dataclass
class Inventory:
    team: str
    workspace: int
    owners: dict = field(default_factory=lambda: defaultdict(list))
    local: dict = field(default_factory=lambda: defaultdict(list))
    open: dict = field(default_factory=dict)

    def require_owner(self, numbers, expected):
        for number in numbers:
            actual = [r["owner_id"] for r in self.owners.get(key(number), [])]
            if actual != ([] if expected is None else [expected]):
                raise TerritoryConflict(f"Check current ownership of store {number} before transferring.")

    def overlaps(self):
        return {k: {(r["owner_id"], r["id"]) for r in rows}
                for k, rows in self.owners.items() if len(rows)>1}


def inspect_group(session, lock=False):
    # Bind checks to the workspace being written, even for delegated imports.
    if not session.scalar(text("select to_regclass('public.fp_asm_members') is not null")):
        return None
    member = session.execute(text("""
        select m.group_key, u.id from public.fp_asm_members m join public.app_users u on u.id=m.user_id
        where 'fp_' || u.account_slug=current_schema()
    """ + (" for share of m,u" if lock else ""))).first()
    if not member:
        return None
    team, workspace = member
    if lock:
        lock_group(session, team)
    result = Inventory(team, workspace)
    people = session.execute(text("""
        select u.id,u.account_slug,u.active,concat_ws(' ',u.first_name,u.last_name) as name
        from public.fp_asm_members m join public.app_users u on u.id=m.user_id
        where m.group_key=:team order by u.id
    """ + (" for share of m,u" if lock else "")), {"team":team}).all()
    schemas = set()
    for person in people:
        schema = _safe_identifier("fp_" + (person.account_slug or ""))
        if (not person.account_slug or schema in schemas or schema != "fp_" + person.account_slug or
                not session.scalar(text("select to_regclass(:t)"), {"t":schema+".stores"})):
            raise TerritoryConflict("An ASM inventory is unavailable. Ask an administrator to verify group membership.")
        schemas.add(schema)
        own = person.id == workspace
        sql = f'select id,store_number,active,address,city,state,zip from "{schema}".stores'
        for row in session.execute(text(sql if own else sql + " where active")).mappings():
            number = key(row["store_number"])
            if own:
                result.local[number].append(row)
            if row["active"]:
                result.owners[number].append(dict(row, owner_id=person.id, eligible=bool(person.active),
                    owner=f"{person.name} (#{person.id})" if person.active else "Unavailable ASM"))
    for batch in session.execute(text("""
        select state,details->'numbers' as numbers from public.fp_store_transfers
        where group_key=:team and state in ('pending','available')
    """), {"team":team}):
        for number in batch.numbers:
            result.open[key(number)] = batch.state
    return result


def ensure_inventory(session, previous):
    if not previous:
        return
    current = inspect_group(session)
    before = previous.overlaps()
    if not current or current.team != previous.team:
        raise TerritoryConflict("ASM membership changed. Review ownership again.")
    for k, rows in current.overlaps().items():
        if not rows.issubset(before.get(k, set())):
            raise TerritoryConflict("Store already owned. Review ASM Ownership to request a transfer.")
    if any(state == 'available' and current.owners.get(k) for k, state in current.open.items()):
        raise TerritoryConflict("A selected store is in Unassigned Stores. Use the claim workflow.")


def workbook(session, mapped, disclose, lock=False):
    inv = inspect_group(session, lock)
    if not inv or "store_number" not in mapped:
        return mapped, None
    valid, blocked, existing, new, aliases = set(), {}, set(), set(), {}
    invalid = duplicates = 0
    numbers = mapped["store_number"].map(clean_store_number)
    for number in numbers:
        if not number:
            invalid += 1
            continue
        canonical = key(number)
        if canonical in valid:
            duplicates += 1
            continue
        valid.add(canonical)
        rows = inv.owners.get(canonical, [])
        local = inv.local.get(canonical, [])
        status = inv.open.get(canonical)
        conflict = len(rows)>1 or len(local)>1
        other = len(rows)==1 and rows[0]["owner_id"] != inv.workspace
        if conflict or other or status == "available":
            owner = rows[0] if other and not conflict and disclose and rows[0]["eligible"] else None
            reason = ("Multiple records · review ownership" if conflict else
                      "Unassigned Stores" if status=="available" else "Transfer pending" if status else "Owned by another ASM")
            blocked[canonical] = dict(store_number=number, reason=reason,
                owner=owner["owner"] if owner else None, address=address(owner) if owner else None,
                request_from=owner["owner_id"] if owner and not status else None)
            continue
        if local and clean_store_number(local[0]["store_number"]) != local[0]["store_number"]:
            blocked[canonical] = dict(store_number=number,reason="Review the local store number")
            continue
        aliases[canonical] = local[0]["store_number"] if local else number
        (existing if rows else new).add(canonical)
    keep = [not n or key(n) not in blocked for n in numbers]
    eligible = mapped.loc[keep].copy()
    eligible["store_number"] = [aliases[key(n)] if n else "" for n in numbers if not n or key(n) not in blocked]
    return eligible, dict(existing=len(existing), unclaimed=len(new), invalid=invalid, duplicates=duplicates,
                          blocked_rows=len(numbers)-len(eligible), conflicts=list(blocked.values()))
