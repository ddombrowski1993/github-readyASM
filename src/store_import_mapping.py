"""Shared workbook assignment-header rules for store imports."""
import json
import os
import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import text

from src.smart_import import (
    FIELD_ALIASES, REQUIRED_FIELDS, TARGET_FIELDS, mapped_dataframe, mapping_summary,
    preview_summary, review_table, scan_workbook,
)

STORE_UPLOAD_LIMIT = 10 * 1024 * 1024
PATTERN_DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "workspace_import_mappings"


def local_store_patterns(schema, kind="stores"):
    patterns = {}
    directory = PATTERN_DIRECTORY / schema
    if kind == "employees":
        directory /= kind
    for entry in directory.glob("*.json"):
        try:
            value = json.loads(entry.read_text(encoding="utf-8"))
            patterns[value["name"]] = value["mapping"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return patterns


def valid_store_pattern(name, mapping, kind="stores"):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or not name.isprintable():
        raise ValueError("Enter a mapping name of up to 80 characters.")
    if not isinstance(mapping, dict) or not workbook_identity_mapped(mapping, kind) or any(
        key not in TARGET_FIELDS[kind] or not isinstance(value, str) or len(value) > 128
        for key, value in mapping.items()
    ):
        raise ValueError("Map the required identity column and choose valid column mappings.")
    return name.strip(), mapping


PATTERN_TABLES = {"stores": "react_store_import_patterns", "employees": "react_employee_import_patterns"}


def mapping_storage_status(connection, kind):
    """Inspect the existing deployment without opening a mapping or writing a test row."""
    return connection.scalar(text("""
        select case when c.relkind <> 'r' or
                    (select jsonb_object_agg(a.attname,format_type(a.atttypid,a.atttypmod))
                       from pg_attribute a where a.attrelid=c.oid and a.attnum>0 and not a.attisdropped
                       and a.attnotnull) is distinct from
                       jsonb_build_object('workspace_user_id','integer','name','text','mapping','jsonb')
                    or (select array_agg(a.attname::text order by k.ord)
                        from pg_constraint p, unnest(p.conkey) with ordinality k(num,ord), pg_attribute a
                        where p.conrelid=c.oid and p.contype='p' and not p.condeferrable
                        and a.attrelid=c.oid and a.attnum=k.num)
                        is distinct from array['workspace_user_id','name'] then 'definition'
                    when not has_table_privilege(c.oid, 'SELECT') or row_security_active(c.oid)
                    then 'permissions'
                    when has_table_privilege(c.oid, 'INSERT') and has_table_privilege(c.oid, 'UPDATE')
                    then 'database' else 'readonly' end
        from pg_class c where c.oid=to_regclass(:table)
    """), {"table": "public." + PATTERN_TABLES[kind]}) or "temporary"


def store_patterns(connection, workspace_id, schema, kind="stores", *, details=False):
    patterns = local_store_patterns(schema, kind)
    status = mapping_storage_status(connection, kind)
    if status in ("database", "readonly"):
        table = PATTERN_TABLES[kind]
        result = connection.execute(text(f"""
            select name, mapping from public.{table} where workspace_user_id = :workspace
        """), {"workspace": workspace_id})
        patterns.update(dict(result.tuples().all()))
    if details:
        return {"patterns":patterns, "storage":status if status in ("database","readonly","temporary") else "unavailable"}
    return patterns


def save_store_pattern(connection, workspace_id, schema, name, mapping, kind="stores"):
    name, mapping = valid_store_pattern(name, mapping, kind)
    status = mapping_storage_status(connection, kind)
    if status not in ("database","temporary"):
        raise PermissionError("Mapping storage is unavailable for writes.")
    if status == "database":
        table = PATTERN_TABLES[kind]
        statement = f"""
            insert into public.{table} (workspace_user_id, name, mapping)
            values (:workspace, :name, cast(:mapping as jsonb))
            on conflict (workspace_user_id, name)
        """
        for local_name, local_mapping in local_store_patterns(schema, kind).items():
            try:
                local_name, local_mapping = valid_store_pattern(local_name, local_mapping, kind)
            except ValueError:
                continue
            connection.execute(text(statement + " do nothing"), {
                "workspace": workspace_id, "name": local_name, "mapping": json.dumps(local_mapping),
            })
        connection.execute(text(statement + " do update set mapping = excluded.mapping"), {
            "workspace": workspace_id, "name": name, "mapping": json.dumps(mapping),
        })
        return "database"
    save_local_store_pattern(schema, name, mapping, kind)
    return "file"


def recover_patterns(connection, workspace, schema, kind, data):
    """Recover missing named formats only. Never apply a mapping to a workbook here."""
    backup = data.get("backup")
    if (not isinstance(backup, dict) or set(backup) != {"version","record","workspace","patterns"}
            or type(backup["version"]) is not int or backup["version"] != 1
            or backup["workspace"] != str(workspace) or backup["record"] != kind[:-1]
            or not isinstance(backup["patterns"], dict) or not backup["patterns"]):
        raise ValueError("Choose the matching backup for this directory and workspace.")
    checked = {}
    for key, fields in backup["patterns"].items():
        name, mapping = valid_store_pattern(key, fields, kind)
        if name != key or any("\0" in value for value in mapping.values()):
            raise ValueError("Check the mapping names and headers in this backup.")
        checked[name] = mapping
    library = store_patterns(connection, workspace, schema, kind, details=True)
    if library["storage"] != "database":
        raise PermissionError
    table = PATTERN_TABLES[kind]
    current = library["patterns"]
    durable = set(connection.scalars(text(f"""
        select name from public.{table} where workspace_user_id=:workspace
    """), {"workspace":workspace}))
    proposed = {key:value for key,value in checked.items() if key not in durable
                and (key not in current or current[key] == value)}
    review = [{"mapping":key, "columns":sum(bool(v) for v in checked[key].values()),
               "action":"Restore" if key in proposed else
                        "Already saved" if current.get(key) == checked[key] else "Keep existing"}
              for key in sorted(checked)]
    signature = sha256(json.dumps([backup,review],sort_keys=True).encode()).hexdigest()
    if data.get("confirm") is not True:
        return {"rows":review,"signature":signature,"missing":len(proposed)}
    if not proposed or data.get("signature") != signature:
        raise ValueError("Mappings changed. Review the backup again before restoring.")
    count = connection.scalar(text(f"""
        with inserted as (
            insert into public.{table} (workspace_user_id, name, mapping)
            select :workspace, key, value from jsonb_each(cast(:mappings as jsonb)) order by key
            on conflict (workspace_user_id,name) do nothing returning name
        ) select count(*) from inserted
    """), {"workspace":workspace,"mappings":json.dumps(proposed)})
    if count != len(proposed):
        raise ValueError("A mapping was saved during review. Refresh and try again.")
    return {"restored":count}


def save_local_store_pattern(schema, name, mapping, kind):
    directory = PATTERN_DIRECTORY / schema
    if kind == "employees":
        directory /= kind
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = directory / (sha256(name.encode()).hexdigest() + ".json")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({"name": name, "mapping": mapping}, handle)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


EXACT_ASSIGNMENT_HEADERS = {
    **{key: FIELD_ALIASES[key] for key in ("pmt_team", "brand_team", "calibration_team")},
    "assigned_pmt": ["pmt", "assigned pmt", "pmt technician", "assigned pmt technician"],
    "assigned_brand": ["assigned brand", "brand enhancement", "brand technician"],
    "assigned_calibration": ["calibration", "assigned calibration", "calibration technician"],
}


def normalized_upload_header(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def find_exact_upload_column(columns, candidates):
    lookup = {normalized_upload_header(column): column for column in columns}
    for candidate in candidates:
        column = lookup.get(normalized_upload_header(candidate))
        if column:
            return column
    return ""


def protect_team_headers(mapping):
    # Old saved patterns could bind a team header to an employee field.
    team_headers = {normalized_upload_header(alias) for field, aliases in EXACT_ASSIGNMENT_HEADERS.items()
                    if field.endswith("_team") for alias in aliases}
    for field in ("assigned_pmt", "assigned_brand", "assigned_calibration"):
        if normalized_upload_header(mapping.get(field)) in team_headers:
            mapping.pop(field)


def force_exact_assignment_columns(mapped, incoming):
    corrected = mapped.copy()
    forced = {}
    for field, headers in EXACT_ASSIGNMENT_HEADERS.items():
        exact_column = find_exact_upload_column(incoming.columns, headers)
        if not exact_column:
            continue
        raw_values = incoming[exact_column].fillna("").astype(str).str.strip()
        raw_unique = raw_values[raw_values.ne("")].nunique()
        mapped_unique = 0
        if field in corrected.columns:
            mapped_values = corrected[field].fillna("").astype(str).str.strip()
            mapped_unique = mapped_values[mapped_values.ne("")].nunique()
        if raw_unique or field not in corrected.columns or mapped_unique <= 1:
            corrected[field] = raw_values
            forced[field] = {"column": exact_column, "unique": int(raw_unique)}
    return corrected, forced


def workbook_identity_mapped(mapping, kind):
    if kind == "stores":
        return bool(mapping.get("store_number"))
    return bool(mapping.get("full_name") or (mapping.get("first_name") and mapping.get("last_name")))


def inspect_workbook(filename, content, selected_sheet, selected_mapping, kind):
    upload = BytesIO(content)
    upload.name = filename
    scans = scan_workbook(upload, kind, sample_once=True, private_diagnostics=True)
    usable = [scan for scan in scans if not scan["df"].empty]
    if not usable:
        raise ValueError("No usable sheet was found. Check the file type and include a header row.")
    selected = next((scan for scan in usable if scan["sheet"] == selected_sheet), None) if selected_sheet else usable[0]
    if selected is None:
        raise ValueError("Choose a usable sheet.")
    incoming = selected["df"]
    columns = incoming.columns.tolist()
    if set(selected_mapping) - set(TARGET_FIELDS[kind]) or any(
        column and column not in columns for column in selected_mapping.values()
    ):
        raise ValueError("Choose a valid workbook column for each field.")
    # Any short text (even a memo) can look like a team or a person's
    # identity. Never create an assignment from those values alone. A reviewed
    # custom header can still be selected below or loaded from a saved pattern.
    detected = dict(selected["mapping"])
    if kind == "employees":
        for field in ("team", "employee_number", "full_name"):
            if field in detected and detected[field].reason == "data pattern":
                del detected[field]
    mapping = {
        field: match.column for field, match in detected.items()
        if kind != "stores" or field not in EXACT_ASSIGNMENT_HEADERS or match.reason != "data pattern"
    }
    mapping.update(selected_mapping)
    if kind == "stores":
        protect_team_headers(mapping)
    mapped = mapped_dataframe(incoming, mapping)
    forced = {}
    if kind == "stores":
        mapped, forced = force_exact_assignment_columns(mapped, incoming)
    mapping.update({field: details["column"] for field, details in forced.items()})
    review = review_table(mapped, kind)
    assignments = {}
    if kind == "stores":
        for field in EXACT_ASSIGNMENT_HEADERS:
            if field in mapped:
                values = mapped[field].fillna("").astype(str).str.strip()
                names = sorted(values[values.ne("")].unique())
                assignments[field] = {"unique": len(names), "sample": names[:20],
                                      "blank": int(values.eq("").sum())}
    required = REQUIRED_FIELDS[kind]
    uncertain = [key for key in required if key in detected and detected[key].confidence < 75]
    preview = {
        "detection": mapping_summary(detected, required).to_dict("records"),
        "uncertain": list(dict.fromkeys([*uncertain, *selected["ambiguous"]])),
        "assignments": assignments,
        "sheets": [{"name": scan["sheet"], "usable": not scan["df"].empty,
                    "warning": scan["warning"] or scan["error"]} for scan in scans],
        "sheet": selected["sheet"], "header_row": selected["header_row"] + 1,
        "columns": columns, "fields": TARGET_FIELDS[kind], "mapping": mapping,
        "identity_mapped": workbook_identity_mapped(mapping, kind),
        "locked": list(forced), "summary": preview_summary(mapped, review),
        "rows": mapped.head(50).to_dict("records"),
    }
    return preview, review, mapped
