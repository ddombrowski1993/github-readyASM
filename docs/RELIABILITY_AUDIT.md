# Field Planner reliability audit

Started 27 December 2026 on `field-planner-2.0`. GitHub checkpoint `checkpoint/field-planner-audit-20261227-8aa6359` and branch both resolved to `8aa6359a3a1dd445ddbb3e3567fe3d01febb0d0a`. The separate main branch was at `b0ed16c13397`.

## Progress tracker

| Area | Evidence planned | Status |
| --- | --- | --- |
| Reproducible build | Tracked files in clean directories, lockfile install, production Vite compilation | Baseline passed, identical entry asset from both builds |
| Accounts and access | Registration, recovery, session expiry, roles, settings, managed workspaces, module visibility and navigation | In progress |
| Inventory and staffing | Repeated workbooks, employees, assignments, ASM handoffs, maps, scenarios, concurrency | All 13 ASM checks passed, remaining directory cases in progress |
| Scheduling and operations | PMT, BET, Calibration, route order, drafts, publishing, absences, history, calendar boundaries | In progress |
| Field workflows | Site Visits, saved routes, Field Mode, tasks, deferred work, landscaping, weather, snow and GPS | In progress |
| Reporting | Dashboard, leadership, equipment, orders, carryover, calculations, exported bytes | In progress |
| Compatibility | Existing and fresh schemas, repeated migrations, backup, release checks, API, legacy navigation | Restore, storage readiness, database guards and connection recovery passed |
| Help and training | Contextual links, video controls, captions, desktop and touch | All 46 lessons passed both player layouts and catalog verification |

The baseline contains 737 collected cases. Each browser test uses a local React build. PostgreSQL tests use disposable socket-only instances with isolated fixture databases. Unit fixtures also use temporary SQLite and in-memory data. No production credentials or operational databases are needed. A passing build alone is insufficient evidence of working workflows.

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

## Additional release checks

The API refused startup with an omitted API database URL even when a generic database URL was available. SQLite, another database identity and a non-local HTTP origin were also rejected. The health response exposed the expected 12-character build identifier with a test deployment variable. A second health check succeeded after deliberately terminating the idle test connection, and the pool had no checked out connections at shutdown.

All 13 ASM regression cases passed. The live public geocoding and weather smoke test used only the public Seattle test address and public city names. The 100,002-row XLSX round trip passed, including the final work order identifier.
