"""Shared workbook assignment-header rules for store imports."""
import re
from io import BytesIO

from src.smart_import import TARGET_FIELDS, mapped_dataframe, preview_summary, review_table, scan_workbook

STORE_UPLOAD_LIMIT = 10 * 1024 * 1024


EXACT_ASSIGNMENT_HEADERS = {
    "assigned_pmt": ["pmt", "assigned pmt", "pmt technician", "assigned pmt technician"],
    "assigned_brand": ["assigned brand", "brand enhancement", "brand team", "brand technician"],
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


def inspect_store_workbook(filename, content, selected_sheet, selected_mapping):
    upload = BytesIO(content)
    upload.name = filename
    scans = scan_workbook(upload, "stores")
    usable = [scan for scan in scans if not scan["df"].empty]
    if not usable:
        raise ValueError("No usable store sheet was found. Check the file type and include a header row with store data.")
    selected = next((scan for scan in usable if scan["sheet"] == selected_sheet), None) if selected_sheet else usable[0]
    if selected is None:
        raise ValueError("Choose a usable store sheet.")
    incoming = selected["df"]
    columns = incoming.columns.tolist()
    if set(selected_mapping) - set(TARGET_FIELDS["stores"]) or any(
        column and column not in columns for column in selected_mapping.values()
    ):
        raise ValueError("Choose a valid workbook column for each field.")
    mapping = {
        field: match.column for field, match in selected["mapping"].items()
        if field not in EXACT_ASSIGNMENT_HEADERS or match.reason != "data pattern"
    }
    mapping.update(selected_mapping)
    mapped, forced = force_exact_assignment_columns(mapped_dataframe(incoming, mapping), incoming)
    mapping.update({field: details["column"] for field, details in forced.items()})
    review = review_table(mapped, "stores")
    preview = {
        "sheets": [{"name": scan["sheet"], "usable": not scan["df"].empty,
                    "warning": scan["warning"] or scan["error"]} for scan in scans],
        "sheet": selected["sheet"], "header_row": selected["header_row"] + 1,
        "columns": columns, "fields": TARGET_FIELDS["stores"], "mapping": mapping,
        "locked": list(forced), "summary": preview_summary(mapped, review),
        "rows": mapped.head(50).to_dict("records"), "review": review.head(100).to_dict("records"),
    }
    return preview, review, mapped
