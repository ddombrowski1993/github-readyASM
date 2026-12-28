"""Raw Equipment Reporting snapshot parsing and shared reporting calculations."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO, TextIOWrapper
import csv
import re
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
from openpyxl import load_workbook

from src.pm_work_order_analytics import normalize_header

HEADERS = {
    "7 11 id": "store", "work order": "wo", "priority": "priority",
    "wo description": "description", "assigned tech": "technician", "al name": "al",
    "ml name": "ml", "regional director": "regional_director", "zone vp": "zone_vp",
    "asm": "asm", "rsm": "rsm", "director": "director", "functional status": "raw_status",
    "vendor contracted": "vendor", "month dispatched": "dispatched",
}
REQUIRED = {"store", "wo", "description", "technician", "asm", "rsm", "director", "raw_status"}
CLOSED, ACCEPTED, WIP, CANCELLED, OTHER = "Closed Complete", "Accepted", "Work In Progress", "Cancelled", "Other"
STATUSES = {value.casefold(): value for value in (CLOSED, ACCEPTED, WIP, CANCELLED)}
STATUSES["canceled"] = CANCELLED
OPEN = (ACCEPTED, WIP)
ELIGIBLE = (*OPEN, CLOSED)
NON_PEOPLE = {"", "assigned to vendor", "unassigned", "no tech listed", "n/a", "help desk", "service desk"}
UNNAMED_ASMS = {"", "unassigned", "no asm listed", "n/a", "(blank)", "none"}
EQUIPMENT = {
    "Laredo Taco / Raise the Roost": r"laredo taco.*roost",
    "Laredo Taco": r"laredo taco", "Raise the Roost": r"raise the roost",
    "Ice Maker": r"ice maker", "Vent Cleaning": r"vent cleaning",
    "Roller Grill": r"roller grill", "Iced Coffee": r"iced coffee",
    "Schaerer / Bean-to-Cup": r"schaerer|bean[- ]to[- ]cup",
    "Franke": r"franke", "Bunn": r"\bbunn\b", "Cappuccino": r"cappuccino",
    "Electric Fryer": r"electric fryer", "Gas Fryer": r"gas fryer", "Fryer": r"fryer",
    "Oven": r"\boven\b", "Fountain": r"fountain|post[- ]mix",
    "Slurpee": r"slurpee|\bviper\b|\bfbd\b", "Iced Tea": r"iced tea",
    "Refrigeration": r"refrigeration", "Food Warmer": r"food warmer",
    "Speedy Cafe": r"speedy caf[eé]", "Coffee Brewer": r"coffee|nitron",
}
EQUIPMENT_RE = [(name, re.compile(pattern, re.I)) for name, pattern in EQUIPMENT.items()]
CYCLE_RE = re.compile(r"\b(20\d\d)[\s-]+(?:the )?([12])(?:st|nd)\s+half\b", re.I)
MAX_ROWS = 250_000
MAX_UNZIPPED_BYTES = 350 * 1024**2
DETAIL_COLUMNS = ["store", "wo", "description", "equipment", "technician", "status", "raw_status", "priority", "asm", "vendor", "dispatched"]


def clean(value):
    return "" if value is None else " ".join(str(value).split())


def store_number(value):
    key = clean(value)
    if re.fullmatch(r"\d+(?:\.0+)?", key):
        return key.split(".")[0].lstrip("0") or "0"
    return ""


def person_key(value):
    return clean(value).casefold()


def equipment_type(description):
    return next((name for name, rule in EQUIPMENT_RE if rule.search(description)), "Uncategorized")


def cycle_hint(value):
    match = CYCLE_RE.search(value)
    return f"{match[1]} H{match[2]}" if match else None


def report_date_in(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    patterns = (
        (r"(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", False),
        (r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2}|\d{2})(?!\d)", True),
    )
    for pattern, month_first in patterns:
        for match in re.finditer(pattern, clean(value)):
            a, b, c = map(int, match.groups())
            year, month, day = ((c + 2000 if c < 100 else c), a, b) if month_first else (a, b, c)
            try:
                return date(year, month, day)
            except ValueError:
                continue
    return None


def cycle_months(cycle):
    match = re.fullmatch(r"(20\d\d) H([12])", cycle)
    if not match:
        raise ValueError("Use a cycle such as 2026 H2.")
    start = 1 if match[2] == "1" else 7
    return [date(int(match[1]), month, 1) for month in range(start, start + 6)]


def dispatch_month(value):
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m")
    return clean(value)


def workbook(payload):
    with ZipFile(BytesIO(payload)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED_BYTES:
            raise ValueError("The workbook exceeds the uncompressed size limit.")
    return load_workbook(BytesIO(payload), read_only=True, data_only=True, keep_links=False)


def find_header(rows, aliases=HEADERS, required=REQUIRED):
    for line, row in enumerate(rows, 1):
        matches = [(index, aliases[key]) for index, value in enumerate(row) if (key := normalize_header(value)) in aliases]
        fields = [field for _, field in matches]
        if required <= set(fields) and len(fields) == len(set(fields)):
            return line, dict(matches)
        if line >= 20:
            break
    return None


def detect_sheets(filename, payload, aliases=HEADERS, required=REQUIRED):
    if Path(filename).suffix.lower() == ".csv":
        with TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="") as stream:
            return ["CSV"] if find_header(csv.reader(stream), aliases, required) else []
    book = workbook(payload)
    try:
        return [sheet.title for sheet in book if find_header(sheet.values, aliases, required)]
    finally:
        book.close()


@dataclass
class ImportPreview:
    rows: list
    counts: dict
    issues: list
    fingerprint: str
    detected_cycles: tuple
    report_date: date | None = None
    report_date_source: str = ""

    @property
    def valid(self):
        return bool(self.rows) and not (self.counts["invalid_rows"] or self.counts["conflicting_duplicates"])


def parse_rows(rows):
    header = find_header(rows)
    if header is None:
        raise ValueError("The selected sheet is missing required Equipment Reporting headers.")
    line, mapping = header
    seen, issues, cycles = {}, [], Counter()
    counts = Counter(total_rows=0, invalid_rows=0, identical_duplicates=0, conflicting_duplicates=0)
    for line, values in enumerate(rows, line + 1):
        raw = {field: values[index] if index < len(values) else None for index, field in mapping.items()}
        if not any(clean(value) for value in raw.values()):
            continue
        counts["total_rows"] += 1
        if counts["total_rows"] > MAX_ROWS:
            raise ValueError(f"An import can contain at most {MAX_ROWS:,} data rows.")
        record = {field: clean(raw.get(field)) for field in HEADERS.values()}
        record.update(store_raw=record["store"], store=store_number(raw["store"]), wo=record["wo"].upper())
        record["description"] = str(raw["description"] or "").strip()
        record["dispatched"] = dispatch_month(raw.get("dispatched"))
        missing = [field for field in ("store", "wo", "description", "raw_status") if not record[field]]
        if missing:
            counts["invalid_rows"] += 1
            if len(issues) < 100:
                issues.append((line, record["wo"], "Missing or invalid " + ", ".join(missing)))
            continue
        record["status"] = STATUSES.get(person_key(record["raw_status"]), OTHER)
        record["technician_key"] = person_key(record["technician"])
        record["asm_key"] = person_key(record["asm"])
        record["is_person"] = record["technician_key"] not in NON_PEOPLE and not re.search(r"\bhelp\s*desk\b", record["technician_key"])
        record["equipment"] = equipment_type(record["description"])
        if record["wo"] in seen:
            same = record == seen[record["wo"]]
            counts["identical_duplicates" if same else "conflicting_duplicates"] += 1
            if len(issues) < 100:
                issues.append((line, record["wo"], "Identical duplicate" if same else "Conflicting duplicate"))
            continue
        seen[record["wo"]] = record
        if cycle := cycle_hint(record["description"]):
            cycles[cycle] += 1
    records = list(seen.values())
    counts.update({status: sum(row["status"] == status for row in records) for status in (*ELIGIBLE, CANCELLED, OTHER)})
    counts.update(
        unique_work_orders=len(records), unique_stores=len({row["store"] for row in records}),
        assignees=len({row["technician_key"] for row in records if row["technician_key"]}),
        named_asms=len({row["asm_key"] for row in records if row["asm_key"] not in UNNAMED_ASMS}),
        rsms=len({row["rsm"].casefold() for row in records if row["rsm"]}),
        directors=len({row["director"].casefold() for row in records if row["director"]}),
        director_rsm_groups=len({(row["director"].casefold(), row["rsm"].casefold()) for row in records}),
    )
    checksum = sha256()
    for wo in sorted(seen):
        checksum.update(repr(tuple(seen[wo].items())).encode())
    return ImportPreview(
        rows=records,
        counts=dict(counts),
        issues=issues,
        fingerprint=checksum.hexdigest(),
        detected_cycles=tuple(sorted(cycles)),
    )


def parse_upload(filename, payload, sheet):
    date_sources = []
    if Path(filename).suffix.lower() == ".csv":
        with TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="") as stream:
            preview = parse_rows(csv.reader(stream))
    else:
        book = workbook(payload)
        try:
            preview = parse_rows(iter(book[sheet].values))
            date_sources.extend(
                (item.value, "Workbook report-date property")
                for item in book.custom_doc_props
                if normalize_header(item.name) in {"report date", "as of date", "report as of date", "data as of"}
            )
            for value in (book.properties.title, book.properties.subject):
                if re.search(r"\b(as.of|report date|generated)\b", clean(value), re.I):
                    date_sources.append((value, "Workbook report metadata"))
        finally:
            book.close()
    date_sources.extend([(Path(filename).stem, "Filename"), (sheet, "DATA worksheet title")])
    for value, source in date_sources:
        if detected := report_date_in(value):
            preview.report_date, preview.report_date_source = detected, source
            break
    if not preview.detected_cycles:
        if cycle := cycle_hint(Path(filename).stem) or cycle_hint(sheet):
            preview.detected_cycles = (cycle,)
    return preview


def normalize_reporting_names(result):
    """Apply the same snapshot-wide display names before any drill-down filtering."""
    for column in ("director", "rsm", "asm", "technician"):
        keys = result[column].str.casefold()
        display = dict(zip(keys, result[column]))
        result[column] = keys.map(display)


def prepared(frame, employee_roles=None, classification_overrides=None):
    result = frame.copy()
    employee_roles = employee_roles or {}
    classification_overrides = {person_key(name): value for name, value in (classification_overrides or {}).items()}
    normalize_reporting_names(result)
    role = result["technician_key"].map(employee_roles).fillna("").str.casefold()
    assigned = result["technician_key"]
    assignee_class = pd.Series("Unverified Assignee", index=result.index, dtype="object")
    non_person = ~result["is_person"]
    assignee_class.loc[non_person] = "Other assignee"
    assignee_class.loc[non_person & assigned.str.contains("help desk|service desk", regex=True)] = "Help Desk"
    assignee_class.loc[non_person & assigned.str.contains("vendor", regex=False)] = "Vendor"
    assignee_class.loc[non_person & assigned.isin({"", "unassigned", "no tech listed", "n/a"})] = "Unassigned"
    management_role = role.str.contains(r"manager|supervisor|director|regional|area service|\brsm\b|\basm\b|admin|executive", regex=True)
    field_role = role.str.contains(r"technician|mechanic|field|pmt tech|maintenance tech|\btech\b", regex=True)
    assignee_class.loc[result["is_person"] & management_role] = "Management-held"
    assignee_class.loc[result["is_person"] & ~management_role & field_role] = "Field Technician"
    override = assigned.map(classification_overrides)
    result["assignee_class"] = override.where(override.notna(), assignee_class)
    result["staffing_contributor"] = result["is_person"] & result["assignee_class"].isin(
        {"Field Technician", "Unverified Assignee"}
    )
    result["completed"] = result["status"].eq(CLOSED)
    result["accepted"] = result["status"].eq(ACCEPTED)
    result["in_progress"] = result["status"].eq(WIP)
    result["open"] = result["status"].isin(OPEN)
    result["cancelled"] = result["status"].eq(CANCELLED)
    result["unknown"] = result["status"].eq(OTHER)
    result["eligible"] = result["status"].isin(ELIGIBLE)
    result["person_wo"] = result["eligible"] & result["is_person"]
    result["person_open"] = result["open"] & result["is_person"]
    result["staffing_wo"] = result["person_wo"] & result["staffing_contributor"]
    result["staffing_open"] = result["person_open"] & result["staffing_contributor"]
    result["contributing"] = result["technician_key"].where(result["staffing_wo"])
    return result


def assignee_population(frame, mode):
    result = frame.copy()
    if mode == "Include management-held assignments":
        result["staffing_contributor"] = result["is_person"] & result["assignee_class"].isin(
            {"Field Technician", "Unverified Assignee", "Management-held"}
        )
    elif mode == "Verified field technicians only":
        result["staffing_contributor"] = result["assignee_class"].eq("Field Technician")
    result["staffing_wo"] = result["person_wo"] & result["staffing_contributor"]
    result["staffing_open"] = result["person_open"] & result["staffing_contributor"]
    result["contributing"] = result["technician_key"].where(result["staffing_wo"])
    return result


def aggregate(frame, by=()):
    # Each imported work order is a single reporting fact. Keep a defensive
    # deduplication here as well as the import/database uniqueness checks so
    # accidental joins cannot inflate status counts while total stays distinct.
    if "wo" in frame.columns:
        frame = frame.drop_duplicates("wo", keep="first")
    values = frame if by else frame.assign(_population="All")
    grouped = values.groupby(list(by) or ["_population"], dropna=False, sort=False)
    result = grouped.agg(
        total=("wo", "nunique"), eligible=("eligible", "sum"), closed=("completed", "sum"),
        accepted=("accepted", "sum"), wip=("in_progress", "sum"), open=("open", "sum"),
        cancelled=("cancelled", "sum"), unknown=("unknown", "sum"),
        stores=("store", "nunique"), technicians=("contributing", "nunique"),
        technician_wos=("staffing_wo", "sum"), technician_open=("staffing_open", "sum"),
        named_asms=("asm_key", lambda series: series[~series.isin(UNNAMED_ASMS)].nunique()),
    ).reset_index().drop(columns="_population", errors="ignore")
    result["other"] = result["total"] - result["eligible"]
    result["completion"] = result["closed"] / result["eligible"].where(result["eligible"].ne(0))
    result["workload"] = result["technician_wos"] / result["technicians"].where(result["technicians"].ne(0))
    result["open_per_tech"] = result["technician_open"] / result["technicians"].where(result["technicians"].ne(0))
    return result


def hierarchy_rows(frame, by):
    if frame.empty:
        return pd.DataFrame()
    grouped = aggregate(frame, by)
    grouped["accepted_pct"] = grouped["accepted"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["wip_pct"] = grouped["wip"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["closed_pct"] = grouped["closed"] / grouped["total"].where(grouped["total"].ne(0))
    grouped["display_total"] = grouped["total"]
    return grouped


def totals(frame):
    result = aggregate(frame)
    if result.empty:
        result = aggregate(frame).reindex([0])
        counts = result.columns.difference(["completion", "workload", "open_per_tech"])
        result[counts] = 0
    return result.iloc[0]


def benchmarks(frame):
    values = totals(frame).to_dict()
    workload = frame[frame["staffing_wo"]].groupby("technician_key")["wo"].nunique()
    values["median_workload"] = workload.median() if not workload.empty else None
    return values


@dataclass(frozen=True)
class Thresholds:
    heavy: float = 1.15
    low: float = 0.85
    gap: float = 0.03


def insight(workload, gap, thresholds):
    if pd.isna(workload) or pd.isna(gap):
        return "Insufficient data"
    if workload >= thresholds.heavy and gap <= -thresholds.gap:
        return "Heavy workload and lower completion"
    if workload >= thresholds.heavy and gap >= thresholds.gap:
        return "Heavy workload and strong completion"
    if workload <= thresholds.low and gap <= -thresholds.gap:
        return "Below-average workload and lower completion"
    if gap <= -thresholds.gap:
        return "Average workload and lower completion"
    if gap >= thresholds.gap:
        return "Completion ahead of region"
    return "Generally in line"


def comparison(frame, baseline, by, thresholds=Thresholds()):
    result = aggregate(frame, by)
    baseline_metrics = totals(baseline)
    individual = "technician_key" in by
    workload = result["eligible"] if individual else result["workload"]
    regional_workload = baseline_metrics["workload"]
    index = workload / regional_workload if pd.notna(regional_workload) and regional_workload > 0 else workload * float("nan")
    result["workload_vs_region"] = index - 1
    result["completion_difference_pp"] = (result["completion"] - baseline_metrics["completion"]) * 100
    result["benchmark_closed"] = result["eligible"] * baseline_metrics["completion"]
    result["closed_gap"] = result["closed"] - result["benchmark_closed"]
    asm_identity = result["asm"].str.casefold() if "asm" in result else result["asm_key"].str.casefold() if "asm_key" in result else None
    named_population = ~asm_identity.isin(UNNAMED_ASMS) if asm_identity is not None else pd.Series(True, index=result.index)
    result["completion_rank"] = result["completion"].where(named_population).rank(method="min", ascending=False).astype("Int64")
    result["workload_rank"] = workload.where(named_population).rank(method="min", ascending=False).astype("Int64")
    result["insight"] = [insight(ratio, gap / 100, thresholds) for ratio, gap in zip(index, result["completion_difference_pp"])]
    return result


def snapshot_comparison(previous, current, thresholds=Thresholds()):
    tracked = current[["wo", "technician_key"]].merge(
        previous[["wo", "technician_key"]], on="wo", suffixes=("_current", "_previous"),
    )
    previous_assignments = set(zip(previous["technician_key"], previous["asm_key"]))
    current_assignments = set(zip(current["technician_key"], current["asm_key"]))
    previous_people = set(previous.loc[previous["is_person"], "technician_key"])
    current_people = set(current.loc[current["is_person"], "technician_key"])
    rank_columns = ["asm_key", "completion_rank", "workload_rank", "completion", "total"]
    older_ranks = comparison(previous, previous, ["asm_key"], thresholds)
    current_ranks = comparison(current, current, ["asm_key"], thresholds)
    return {
        "changed_assignees": int(tracked["technician_key_current"].ne(tracked["technician_key_previous"]).sum()),
        "relationships_added": len(current_assignments - previous_assignments),
        "relationships_absent": len(previous_assignments - current_assignments),
        "new_people": sorted(current_people - previous_people),
        "missing_people": sorted(previous_people - current_people),
        "ranks": older_ranks[rank_columns].merge(current_ranks[rank_columns], on="asm_key",
                                                suffixes=("_previous", "_current")),
    }


def technician_comparison(scope, baseline, thresholds=Thresholds()):
    people = scope[scope["is_person"] & scope["staffing_contributor"]]
    regional = baseline[baseline["is_person"] & baseline["staffing_contributor"]]
    display_names = regional.drop_duplicates("technician_key").set_index("technician_key")["technician"]
    output = comparison(people, baseline, ["technician_key"], thresholds)
    assignments = regional.groupby(["technician_key", "asm_key", "rsm", "director"], as_index=False).agg(assigned=("wo", "size"))
    asm_workloads = assignments.groupby(["technician_key", "asm_key"], as_index=False)["assigned"].sum()
    primary = asm_workloads.sort_values(["technician_key", "assigned", "asm_key"], ascending=[True, False, True]).drop_duplicates("technician_key")
    primary_hierarchy = assignments.sort_values(["assigned", "director", "rsm"], ascending=[False, True, True]).drop_duplicates(["technician_key", "asm_key"])
    primary = primary.merge(primary_hierarchy[["technician_key", "asm_key", "director", "rsm"]], on=["technician_key", "asm_key"])
    asm_names = regional.drop_duplicates("asm_key").set_index("asm_key")["asm"]
    primary["primary_asm"] = primary["asm_key"].map(asm_names)
    tied = asm_workloads.merge(primary[["technician_key", "assigned"]], on=["technician_key", "assigned"])
    relationships = assignments.groupby("technician_key")["asm_key"].nunique()
    regional_counts = regional.groupby("technician_key")["wo"].nunique()
    output["technician"] = output["technician_key"].map(display_names)
    output = output.merge(primary[["technician_key", "primary_asm", "director", "rsm"]], on="technician_key", how="left")
    output["primary_tie"] = output["technician_key"].map(tied.groupby("technician_key").size()).gt(1)
    output["asm_relationships"] = output["technician_key"].map(relationships)
    output["identity_review"] = output["asm_relationships"].gt(1).map(
        {True: "Listed under multiple ASMs; verify identity", False: ""}
    )
    output["regional_total"] = pd.to_numeric(output["technician_key"].map(regional_counts))
    output["other_asm_workload"] = output["regional_total"] - output["total"]
    output["share_under_selection"] = output["total"] / output["regional_total"]
    team_average = totals(scope)["workload"]
    output["team_average"] = team_average
    output["workload_vs_team"] = output["eligible"] / team_average - 1 if pd.notna(team_average) and team_average else float("nan")
    output["regional_average"] = totals(baseline)["workload"]
    return output


def configured_completion_thresholds(config):
    green = float(config.get("completion_green", .9))
    yellow = float(config.get("completion_yellow", .8))
    orange = float(config.get("completion_orange", .7))
    # Older settings stored .7 as the yellow boundary and had no orange band.
    if "completion_orange" not in config and yellow <= orange:
        yellow = min(.8, green - .01)
    if not 0 <= orange < yellow < green <= 1:
        return .9, .8, .7
    return green, yellow, orange
