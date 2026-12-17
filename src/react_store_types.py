"""Optional site attributes, independent of field-service eligibility."""
import csv
from datetime import datetime
from hashlib import sha256
from io import BytesIO, StringIO
import json
import re
from zipfile import ZipFile

from sqlalchemy import select, text

from src.models import AuditLog, Store
from src.react_territories import TerritoryConflict

TYPES = ("Restaurant", "Truck Stop", "Turnpike")


def template():
    from openpyxl import Workbook
    from openpyxl.worksheet.datavalidation import DataValidation

    book = Workbook()
    sheet = book.active
    sheet.title = "Store types"
    sheet.append(["Store Number", *TYPES])
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["A"].number_format = "@"
    for col in "ABCD":
        sheet.column_dimensions[col].width = 20
        sheet[col+"1"].style = "Headline 3"
    choices = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True,
                             showInputMessage=True, showErrorMessage=True)
    choices.prompt = "Yes adds this type. No removes it. Leave blank to keep the current value."
    choices.error = "Choose Yes, No or leave blank."
    sheet.add_data_validation(choices)
    choices.add("B2:D20001")
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def prefix(session):
    return "store-types." + session.scalar(text("select current_schema()")) + "."


def read(session, identities):
    key = prefix(session)
    rows = session.execute(text("""
        select metadata_key, metadata_value from public.app_metadata
        where metadata_key = any(:keys)
    """), {"keys": [key + item for item in identities]})
    return {name[len(key):]: json.loads(value) for name, value in rows}


def annotate(session, rows):
    keys = [f"{row['id']}.{row['store_number']}" for row in rows]
    labels = read(session, keys)
    for row, key in zip(rows, keys):
        row["store_types"] = labels.get(key, [])


def for_store(session, store):
    key = identity(store)
    return read(session, [key]).get(key, [])


def identity(store):
    return f"{store.id}.{store.store_number}"


def write(session, updates, previous):
    changes = {}
    for store, values in updates:
        if not isinstance(values, list) or any(value not in TYPES for value in values):
            raise ValueError("Choose valid store types.")
        store.updated_at = datetime.utcnow()
        changes[identity(store)] = [v for v in TYPES if v in values]
    session.info["store_type_changes"] = {"before": {k: previous.get(k, []) for k in changes}, "after": changes}
    save_labels(session, changes)


def save_labels(session, changes):
    key = prefix(session)
    params = []
    for name, values in changes.items():
        params.append({"key": key + name, "value": json.dumps(values)})
    session.execute(text("""
        insert into public.app_metadata(metadata_key, metadata_value, updated_at)
        values (:key, :value, now())
        on conflict (metadata_key) do update set metadata_value=excluded.metadata_value, updated_at=now()
    """), params)


def check_undo(session, snapshot, store_ids, apply):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("before"), dict):
        raise TerritoryConflict("Invalid store type snapshot.")
    before = snapshot["before"]
    identities = {identity(s) for s in session.scalars(select(Store).where(Store.id.in_(store_ids)))}
    if (not before or not set(before) <= identities or
            any(not isinstance(v, list) or any(t not in TYPES for t in v) for v in before.values()) or
            read(session, before) != snapshot.get("after")):
        raise TerritoryConflict("Store types changed. Review the affected stores.")
    if apply:
        save_labels(session, before)


class SheetError(ValueError):
    pass


def parse_rows(rows):
    aliases = {"storenumber": "number", "store": "number", "storeno": "number", "sitenumber": "number"}
    aliases.update({v.lower().replace(" ", ""): v for v in TYPES})
    headers = [aliases.get(re.sub(r"[^a-z0-9]", "", str(v).lower()).removesuffix("s"))
               for v in next(rows, ())]
    recognized = [v for v in headers if v]
    if "number" not in recognized or len(recognized) < 2 or len(set(recognized)) != len(recognized):
        raise SheetError("Use one Store Number column and at least one unique store type column.")
    flags = {v: True for v in ("yes", "y", "1", "true", "x")}
    flags.update({v: False for v in ("no", "n", "0", "false")})
    changes = {}
    for index, row in enumerate(rows, 2):
        if index > 20001:
            raise SheetError("Use up to 20,000 rows per file.")
        fields = {k: str(v).strip() for k, v in zip(headers, row) if k and v is not None and str(v).strip()}
        if not fields:
            continue
        number = fields.pop("number", "")
        if not re.fullmatch(r"[0-9]{1,80}", number) or number in changes:
            raise SheetError(f"Row {index}: enter a unique numeric store number.")
        if any(v.lower() not in flags for v in fields.values()):
            raise SheetError(f"Row {index}: use Yes, No or a blank for each store type.")
        changes[number] = {k: flags[v.lower()] for k, v in fields.items()}
    if not changes:
        raise SheetError("No store numbers found.")
    return changes


def parse(filename, content):
    if filename.lower().endswith(".csv"):
        try:
            return parse_rows(csv.reader(StringIO(content.decode("utf-8-sig")), strict=True))
        except (UnicodeError, csv.Error):
            raise ValueError("Upload a UTF-8 CSV file.") from None
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("Upload an Excel .xlsx or CSV file.")
    import openpyxl
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                raise SheetError("The expanded workbook exceeds 50 MB.")
        book = openpyxl.load_workbook(BytesIO(content), read_only=True, keep_links=False)
        try:
            sheet = book.worksheets[0]
            if (sheet.max_column or 0) > 256 or (sheet.max_row or 0) > 20001:
                raise SheetError("Use up to 20,000 rows and 256 columns.")
            rows = sheet.iter_rows(values_only=True)
            return parse_rows(rows)
        finally:
            book.close()
    except SheetError:
        raise
    except Exception:
        raise ValueError("Unable to read the first Excel worksheet.") from None


def review(session, changes, actor, apply, fingerprint):
    query = select(Store).where(Store.store_number.in_(changes)).order_by(Store.id)
    stores = {s.store_number: s for s in session.scalars(query.with_for_update() if apply else query)}
    existing = read(session, [identity(s) for s in stores.values()])
    rows, updates = [], []
    for number, flags in changes.items():
        store = stores.get(number)
        if not store:
            rows.append({"number": number, "status": "Unknown · skipped"})
            continue
        before = existing.get(identity(store), [])
        after = [v for v in TYPES if flags.get(v, v in before)]
        status = "Unchanged"
        if before != after:
            updates.append((store, after))
            status = "Update"
        rows.append({"number": number, "id": store.id, "before": before, "after": after, "status": status})
    version = sha256(json.dumps([prefix(session), changes, rows], sort_keys=True).encode()).hexdigest()
    if apply:
        if fingerprint != version or not updates:
            raise TerritoryConflict("Review the current store types before applying updates.")
        from src.react_undo import track_directory_changes
        track_directory_changes(session, "Store types imported")
        write(session, updates, existing)
        session.add(AuditLog(action_type="Store types imported", table_name="stores",
                             description=f"{actor} updated types for {len(updates)} stores."))
    return {"rows": rows, "count": len(updates), "missing": len(changes)-len(stores), "fingerprint": version}
