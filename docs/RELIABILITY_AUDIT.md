# Field Planner reliability audit

Started 27 December 2026 on `field-planner-2.0`. GitHub checkpoint `checkpoint/field-planner-audit-20261227-8aa6359` and branch both resolved to `8aa6359a3a1dd445ddbb3e3567fe3d01febb0d0a`. The separate main branch was at `b0ed16c13397`.

## Results

Completed the development audit on 27 December 2026. The ten application findings comprised one critical, eight high and one medium severity issue. Two low severity findings concerned the test suite. The changes are confined to the development branch. No production deployment, database change or independent legacy site update was performed.

**745 passed, six skipped and no outstanding reproducible failures across 751 distinct pytest cases.** This aggregate reconciles the initial run, the enabled opt-in checks, the 14 new cases and targeted reruns by test identifier. All six initial failures passed together in a final run against the clean production build. A second complete run of all 751 tests on the final commit was not performed. The training player checks, Node scripts and independent calculations are separate from these counts.

## Progress tracker

| Area | Coverage | Status |
| --- | --- | --- |
| Reproducible build | Tracked files in clean directories, lockfile install, production Vite compilation | Clean baseline builds matched |
| Accounts and access | Registration, recovery, session expiry, roles, settings, managed workspaces, module visibility and navigation | Verified with member, manager and admin demonstrations |
| Inventory and staffing | Repeated workbooks, employees, assignments, ASM handoffs, maps, scenarios, concurrency | 13 ASM cases and 12 focused import cases passed |
| Scheduling and operations | PMT, BET, Calibration, route order, drafts, publishing, absences, history, calendar boundaries | Verified in PostgreSQL, the browser and reference calculations |
| Field workflows | Site Visits, saved routes, Field Mode, tasks, deferred work, landscaping, weather, snow and GPS | Verified with demonstration data and the public city check |
| Reporting | Dashboard, leadership, equipment, orders, carryover, calculations, exported bytes | Verified on synthetic files and saved records |
| Compatibility | Existing and fresh schemas, repeated migrations, backup, release checks, API, legacy navigation | Restore, storage readiness, database guards and connection recovery passed |
| Help and training | Contextual links, video controls, captions, desktop and touch | All 46 lessons passed both player layouts and catalog verification |

Browser tests used local builds of React and the local compatibility gateway where applicable. PostgreSQL tests use disposable socket-only instances with isolated fixture databases. Unit fixtures also use temporary SQLite and in-memory data. No production credentials or operational databases are needed. A passing build alone is insufficient evidence of working workflows.

## Findings and verification

### R1 · High · Personal route storage passed a broken release check

In a disposable migrated workspace, removing the default for the route version made an ordinary insert fail. Both the web API and deployment preflight still reported the schema ready. The shared catalog check had verified column types and keys but missed fields omitted from inserts. It now checks for generation of route and place IDs, route version and update time. A broken workspace is flagged independently. The additive installer does not change an existing malformed column. Review any such failure before authorizing a repair.

The test removed each of four defaults in a separate rollback, confirmed an actual insert failed, and verified rejection while a second workspace stayed ready. The original missing-table, repeated migration and rollback cases passed. A separate custom-format dump restored into a fresh socket-only database preserved visit values, a private place and the sequence needed by the next insert. These checks used PostgreSQL 16 and demonstration records.

### R2 · High · False confirmation after interrupted saves

The React JSON client returned an empty object for an unreadable successful response. A phone-sized Quick Record Visit test received HTML instead of a receipt, displayed success and closed the editor without a write. It now reports an unconfirmed result, preserves the input, and advises checking records before retrying. Non-success responses retain their HTTP status so expired sessions still trigger sign-in. The test also cuts the reply after the server commits, retries with the original request ID, reloads and verifies one saved check-in in PostgreSQL.

### R3 · High · Wrong day and month at calendar boundaries

With the browser in Ohio at 9:15 pm on leap day 2028, PMT opened March because the month default was taken from a UTC timestamp. PMT planning, map route limits and the rotation fallback now use the browser's local month. The browser test checks February 29 and December 31. This does not change scheduling algorithms or the server clock.

When loading March 1 failed, Today's Visits displayed February 29's check-in under March 1. The retained response for a different date is no longer presented as current. The activity picker remains available to return to the previous day. Reopening the prior date shows the saved visit.

### R4 · Low · Stale API coverage test

The registry check flagged account-specific module preferences and cross-module workspace search. These endpoints have distinct authorization checks. The former must remain reachable to restore hidden tools, and search filters each result type. The registry test now explicitly identifies these two routes and points to the functional checks. No application permissions changed. Signed-out access, hidden modules, a different workspace, the all-disabled screen, large search and search navigation passed.

### R5 · High · Archived and draft stops inflated dashboard counts

A published PMT stop and a Calibration stop appeared as seven items needing rescheduling once five non-current copies were added. The card, its records and the details section all counted those copies. In a second fixture, one live stop became three today, with a false duplicate and three contributions to team activity. The live dashboard queries now apply the shared current schedule condition. The fixtures returned two reschedule items and one current stop, with zero duplicates and all source records preserved. Historical views, draft management and the separate latest-run gap analysis retain their existing scope.

### R6 · High · Rescheduled work missing from absence review

Call-Off & PTO and staff and store summaries omitted live stops marked Rescheduled from their shared list of upcoming work. A mixed fixture returned zero for all three views. They now each show the one affected stop, excluding a draft, cancelled work, finished work and an unrelated technician on the following day. The other workspace remained inaccessible. The dashboard, detail, directory, section tools and affected schedule regression run passed 17 cases.

### R7 · Critical · Employee records merged by shared names

Two CSV rows for Sam Miller with numbers S1 and S2 left only S2 in the directory. After a number lookup missed, the importer fell back to the first matching name, even when it already had a different number. A name alone could also select the first of two existing employees. The workspace importer now respects distinct numbers, rejects ambiguous names and blocks conflicting number and email matches. Email-only files also merged distinct contacts under a shared name. The same fallback rule preserves both contacts on repeated imports. Reimporting by number updates the correct person. No attempt was made to infer or rewrite previous records.

### R8 · High · Store workbook selected an ineligible technician

The store importer indexed each name to a single employee and did not check role or active status. Two PMTs with the same name, an inactive technician and a Calibration technician could all be selected for a PMT store. A workspace assignment now requires one eligible match using existing role aliases. Database assertions verified rollback of an earlier valid row in each rejected file, retention of the prior assignment and successful assignment to a unique active PMT.

### R9 · High · Invalid coordinates saved over valid locations

The workbook preview flagged invalid coordinates, but the apply path accepted latitude 92 and longitude 193. Both the store and employee workspace imports now check supplied numeric ranges before saving. The original store and employee coordinates survived both rejected imports. Blank fields still follow the existing missing-value workflow.

### R10 · Medium · ASM handoff overstated upcoming work

The ownership preview tracked four scheduled records and labeled three upcoming even though one was draft, one archived and one completed. It now consults the source or destination workspace's current schedule condition for upcoming work only. All four records still contribute to the historical total and existing request fingerprint. Publishing the draft raised the count to two and invalidated the stale confirmation.

### R11 · High · Abbreviated management titles inflated technician capacity

A fixture with five orders and titles including ASM - East, Acting RSM (West) and HVAC Tech counted three technicians. Python interpreted the intended word boundaries in two regular expressions as backspace characters. Exact ASM and RSM titles were already handled by roster normalization. The reporting expressions now recognize standalone abbreviations inside longer titles while respecting explicit classifications.

The default calculation now reports one technician with two eligible orders and one open order. One of the four eligible orders is closed, giving 25% completion, with the cancelled order excluded. Opting into management-held work includes three people. The 12 related reporting checks passed, including hierarchy, aliases, current and historical rosters, trends, workbook downloads and the equipment browser workflow for all three roles.

### R12 · Low · Browser tests lost track of the controls and the data they verify

The PMT import test counted contextual help as a third size control. It now verifies the geometry of each named control. PMT and territory tests open the existing Advanced tools disclosures, then address the actual button separately from its help icon. PMT's three-role round trip between React and the local compatibility gateway needed more than the original three minutes during the parallel run. Its outer limit is now nine minutes, consistent with the managed sections suite. Individual Playwright interaction deadlines stayed the same.

The preference test treated BET's read-only capacity check as a save because it uses POST. It now distinguishes that exact check from a write, rejects other workspace mutations and compares the actual schedules, items, PMT runs, teams, employees, stores, undo snapshots and audit log before and after the workflow. All eight tables matched.

## Additional release checks

The API refused startup with an omitted API database URL even when a generic database URL was available. SQLite, another database identity and a non-local HTTP origin were also rejected. The health response exposed the expected 12-character build identifier with a test deployment variable. A second health check succeeded after deliberately terminating the idle test connection, and the pool had no checked out connections at shutdown.

All 13 ASM regression cases passed. The live public geocoding and weather smoke test used only the public Seattle test address and public city names. The 100,002-row XLSX round trip passed, including the final work order identifier.

## Detailed coverage

| Workflow | What was exercised |
| --- | --- |
| Getting Started and accounts | New registration into an isolated schema, blank workspace, sample actions, first sign-in, recovery, password changes, signed-out access, account status and revoked sessions. The new account had personal visit and GPS storage and could not open the other account's dashboard. |
| Manager and Admin tools | Individual and managed scopes, shared and hidden modules, direct requests, permission changes during a write, support coverage, impersonation boundaries, navigation and user preferences. |
| Stores, employees and teams | CSV and Excel detection, remapping, duplicates, overwrites, replacement previews, rollback, inactive and reactivated staff, reassignment, retained records, employee profiles, home coordinates and team editing. |
| ASM ownership | Normalized store numbers, overlap and conflict handling, pool and owner requests, concurrent claims, reversal, stale review rejection, retained work, independent recipient permissions and transfer history. |
| Areas, Maps and scenarios | Service layers, markers and selection, boundary drafts, map history search, pagination, saved comparisons, transfer previews and schedule handoffs. External tiles were blocked in several deterministic tests. |
| PMT, BET and Calibration | Monthly limits, assignment changes, drafts, order changes, route direction, publishing, corrections, completed and unfinished stops, deferred orders, carryover, reconciliation, technician departure and receiving capacity. |
| All Schedules and Call-Off & PTO | Published versus historical work, filters, technician and shared-team assignments, conflict and absence impacts, workday limits, reports and undo. |
| Dashboard and Manager summaries | Card totals and drill-down records, service coverage, daily progress, managed totals, work priorities, recorded travel and readiness. |
| Equipment, work orders and reports | Snapshot comparisons, technician classifications, roster aliases, outstanding work, eligibility denominators, history, work order groups, leadership and managed report scope, download authorization and saved results. |
| GPS and field visits | Duplicate and overlapping activity, vehicle and driver attribution, measured time, missing information, DST, map and timeline pagination, linked schedules and privacy. |
| Site Visits and Mobile Field Mode | Annual plans, check-ins and corrections, uploads, quick records and history, route preferences, locked stops, save and reload, Rethink preview, accept and restore, remaining stops, stale edits, export order and a lost confirmation after commit. |
| Follow-Ups, deferred work, Landscaping | Managed and local filters, create and edit, attachments, completion, reports, schedule links and return navigation. |
| Weather and snow | Public city smoke test, provider failures, partial coverage, 286-store fixture, zone and DST windows, model extension, alert bands and totals. Storm and provider failure scenarios use controlled inputs. |
| Search, Help and legacy links | Global search including a 100,001-entry fixture, keyboard navigation, contextual help, training visibility, mobile navigation and local gateway transitions in both directions with workspace, month, technician and selected schedule retained. |
| Downloads | Reopened spreadsheets, verified CSV data, extracted PDF text and inspected HTML map contents against fixtures. Tested representative downloads, including large files, role restrictions and freshness checks. |

## Numerical cross-checks

* The eight-stop Ohio fixture evaluated all 40,320 orders. The straight-line reference round trip was 323.0 miles compared with 480.3 in input order. Further tests included 100 stops, locked slots, changed endpoints, custom order and one-way road tables. A separate deterministic exercise used seed 141, three to eight stops, three locking patterns, three endpoint choices and three route preferences. All 162 results matched exhaustive comparison by distance then time.
* For 2026–2032, both the scheduler and the PMT monthly generator agreed with independently enumerated Monday–Friday dates excluding the configured company holidays. Annual counts were 254, 255, 254, 253, 253, 253 and 256. This validates the configured calendar and makes no assumption about observed holidays.
* For 150 four-day snow series in inches, centimetres and millimetres, the peak qualifying totals matched direct sums of four consecutive six-hour periods. In 50 GPS examples, the exact union of occupied minutes agreed with the reported store minutes after adding duplicate and overlapping stops.
* The 90-day GPS exercise used 12 trucks, 450 generated store rows and 43,200 miles. The 200,402-row two-snapshot equipment exercise checked 501 matched changes, the final detail page and two workbook exports. The separate 100,002-order workbook measured 4,155,961 bytes. These were concurrent correctness checks on a shared test machine. Their timings are unsuitable for production capacity estimates.

## Build and release boundary

* Used the clean tracked baseline, a second working copy, an offline lockfile install, Vite 6.4.6 and a local production bundle. A fresh output directory matched the tested revised distribution byte for byte, including the training assets. The updated entry was `index-kzy-jbyQ.js`.
* Local runtime used Python 3.12.3, Node 18.19.1 and PostgreSQL 16.16. Exact hosting versions, live schemas, proxy behavior, external tile availability, actual road-provider availability and live backup retention were outside this run. The local gateway checked both React and the compatibility interface. The independent legacy site was untouched.
* No DDL, migration script, deployment configuration or infrastructure changes are included. R1 strengthens detection of an already malformed workspace. Before any separately authorized release, run the existing read-only schema preflight against the intended instance. If it flags a workspace, identify the missing defaults, verify a restorable backup and obtain approval for the specific repair. A passing health endpoint alone does not establish workspace readiness.
* No historical employee corrections were attempted. If previous uploads contained shared employee names, compare the directory and assignments with the original numbered employee list. The application cannot safely infer the previous contact or owner from a name alone.

## Evidence and limits

The seven independent initial test groups used the GitHub checkpoint. They collected 737 unique pytest cases, with 722 passes, six failures and nine skips. The six failures were the module registry assertion, PMT import controls, PMT compatibility navigation, managed area compatibility navigation, territory history and remembered scheduling preferences. Follow-up testing used updated source files and the rebuilt web bundle. The large operations, GPS and public city provider checks were enabled separately.

The 14 new automated cases live in `tests/test_release_regression.py`, `tests/test_operational_regression.py`, `tests/test_import_regression.py` and `tests/test_equipment_reporting.py`. The joint run of all 14, ten personal routing cases and the API registry check passed. Other focused runs included the dashboard, employee lifecycle, registration and recovery, new and existing workspaces, store ownership, import, reporting and field workflows. The SQL safety check, five assignment color checks and the visit lookup script also passed.

Desktop and phone coverage used Chromium automation, including 390-pixel touch emulation and desktop sizes of 1280 and 1440 pixels. Selected tests used tablet dimensions. Both player layouts exercised all 46 recordings with play, pause, rate, volume, captions, fullscreen and chapter seeking. The catalog verifier checked 191 chapters and 2,385 caption cues against the scripts. No changes to the recorded workflows were necessary. This was sample playback and metadata verification, without a full narration review of each recording.

One managed compatibility run reported a browser event without a useful stack trace. The event did not recur in the diagnostic run, the unchanged rerun or the final combined run. A loaded employee lifecycle rerun timed out while opening the employee status panel. Both the baseline and a later focused rerun passed without changing that test. These intermittent observations remain worth monitoring. Streamlit emitted compatibility warnings, including deprecated container width settings, and the Python suite emitted deprecation warnings. Legacy modernization is outside this audit.

Six cases were left unexecuted. Three require the original equipment XLSM workbook, two require private GPS input files, and the SQLite variant of a PostgreSQL row-lock test is inapplicable. Its PostgreSQL counterpart passed. No owner records were used as substitutes. The results cover exercised interactions, without a guarantee for every combination, real mobile hardware, Safari, Firefox, all external integrations or live traffic.

## Development checkpoints

| Commit | Change |
| --- | --- |
| `ce88e91` | Opened the audit tracker after verifying the GitHub checkpoint |
| `bace8bd` | Checked personal route storage and backup recovery |
| `009a8f9` | Corrected save confirmation and local calendar behavior, updated access coverage |
| `503d7ed` | Reconciled current work across the dashboard and absence review |
| `56c0e0d` | Corrected ASM previews and tested database startup and connection recovery |
| `3d7482b` | Protected employee identities, assignment matches and coordinates |
| `946804e` | Corrected abbreviated role classification |
| `85ebd96` | Updated browser interactions and verified preference changes leave operational data untouched |
