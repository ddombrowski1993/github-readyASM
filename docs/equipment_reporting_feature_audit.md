# Equipment Reporting workbook-to-website audit

This audit compares the 19 worksheets in `Drill_Down_Live_Workload_Comparison.xlsm` with the current Field Planner workflow. The workbook was inspected as an XLSM package without executing macros. `DATA` was parsed as 107,170 unique work orders; the calculated/cached summary worksheets contain stale or broken results, so the application must calculate from imported DATA rows.

| Workbook worksheet | Original purpose | Website destination | Status and remaining gap |
|---|---|---|---|
| START HERE | Upload and workbook instructions | Import & Reports / upload help | Consolidated; no standalone page. |
| DATA | Raw work orders and organizational fields | Snapshot-backed shared analytics source | Implemented; active imports are the source of truth. |
| 2026 - 2nd Half - 7.13.26 | Equipment reporting summary by work status and organization | Overview / hierarchical Director-RSM-ASM table | Implemented from raw rows; audit totals still need comparison to each newly imported snapshot. |
| RSM-ASM Data | Store, PMT, ASM and RSM reference | Import & Reports / organizational reference | Supported as a supplemental reference; never overwrites operational ownership. |
| ASM OVERVIEW | Team workload and completion summary | Team & Technician Analysis | Implemented; visual leaderboard and workload charts are present. |
| LISTS | Dropdown source lists | Shared hierarchy and dependent filters | Generated from active snapshot; no maintained LISTS sheet needed. |
| ASM LOOKUP | ASM-specific search and rollups | Overview filters / Team & Technician Analysis | Consolidated; filter behavior is available. |
| TECH DETAIL | Individual technician work orders and metrics | Technician drill-down | Implemented; status/store filters and detail table are present. |
| STORE DETAIL | Store-level work orders | Find Store / shared store detail | Implemented; full work-order listing and store progress are available. |
| ASM Store Progress | Technician/store progress across an ASM | Schedule & Store Progress / All Reported Store Progress | Added independently of schedule coverage; this is the recovery path when a schedule is incomplete. |
| DASHBOARD | Summary KPIs and comparisons | Overview | Implemented; now defaults to all imported teams and includes charts and hierarchy drill-down. |
| MY TEAM | User's own ASM view | My Team shortcut | Implemented as an explicit shortcut; it does not constrain initial Overview. |
| ASM COMPARISON | ASM ranking | Performance Comparison / ASM | Consolidates by normalized ASM identity (`asm_key`), while surfacing multiple management relationships. |
| TECH COMPARISON | Technician ranking and workload | Performance Comparison / Technician | Shared comparison engine; cross-ASM workload is retained. Name collisions still require verified identity mapping to distinguish actual people. |
| GROUP COMPARISON | Director/RSM/ASM group rollups | Overview hierarchy and Performance Comparison | Weighted group aggregation is available; an ASM may appear in more than one actual Director/RSM group. |
| METHODOLOGY | Benchmarks, thresholds and definitions | Import & Reports / collapsed methodology | Implemented from current snapshot; configurable thresholds and definitions are available. |
| CURRENT SCHEDULE | Historical scheduled store/technician/month reference | Schedule & Store Progress / selected PMT schedule or read-only reference | Reader is read-only. Operational sources may have incomplete coverage; the selector now resets stale historical session selection, but production source coverage must be confirmed against the deployed database. |
| INCOMPLETE STORES | Stores and specific open work orders | Incomplete Stores & Work Orders | Implemented with schedule-backed and all-reported populations, plus individual open WO detail. |
| __WO_HELPER (very hidden) | Internal dropdown/lookup helper formulas | Shared normalized hierarchy and classification helpers | Internal implementation; no separate user-facing worksheet. |

## Known source workbook findings

- The XLSM contains a VBA project; macros were not executed.
- `DATA` has 107,170 unique WOs and an `ASM ` header with trailing whitespace; importer header normalization handles whitespace.
- The saved summary sheet has stale/broken cached formula results and an external link. Those values are not imported as work orders or used for live totals.
- The historical `CURRENT SCHEDULE` reference contains 381 stores across nine technicians. It is a validation reference, not authority to overwrite the current Field Planner schedule.
- Previous production inspection found a historical “before reconciliation” run with only 2 technicians / 71 stores and a published run with broader coverage. Streamlit's prior schedule selectbox retained that historical selection across code updates; the current UI uses a versioned key and recommends a published run.

## Current audit limitations

This mapping is not a claim that every workbook calculation is already represented in every export. The remaining review items are production verification of the active schedule source, identity reconciliation for same-name technicians, and validation of the deployed Streamlit revision. Excel/PDF exports currently include charts for team completion and equipment backlog; broader report-specific chart coverage remains an improvement item.
