# Field Planner 2.0 usability and workflow

14 Dec 2026 Phase 3. Extends the [workflow matrix](react-feature-parity.md) and [case index](react-checks/postgres-checks.csv). The earlier 287 PostgreSQL/Chromium and 17 original checks at 1ba3bbe are prior evidence for unchanged behavior only.

## A · Baseline and recovery

Clean checkout /mnt/c/Users/Daniz/Desktop/NEWFOLDERSSASM/github-readyASM, origin ddombrowski1993/github-readyASM. GitHub refs/heads/field-planner-2.0 matched HEAD 9830e2910430e6c1e47e58dd9bf034a16ee67b3b via git ls-remote. Local checkpoint/ux-phase-3-9830e29 points to that commit. No work to stash. Ignore the historical README checkout path.

The [gateway configuration](../deploy/RENDER.md) specifies field-planner-2.0 on Render with PostgreSQL field-planner-db, React and /legacy sharing authorized fp_<slug> schemas, public accounts, sessions and metadata. The independent Streamlit main / Neon deployment stays separate. The checked-in workflow runs on main. No Render integration, authenticated CLI or service configuration is available here to confirm live Auto-Deploy, revision or provider settings. The runbook specifies Off. Owner confirmed live Auto-Deploy Off during phase 3, authorizing development branch pushes. No production tests or infrastructure changes. Use the [disposable PostgreSQL fixture](../prototype/README.md#reproducing-the-postgresql-and-browser-checks).

## Single change and acceptance register

| Plan / checks | Existing location and capability → intended change | Dependency and evidence | Status |
|---|---|---|---|
| 1–3, 23 A | Existing branch, workspace authorization, parity inventory → bounded checkpoints | Baseline above, src/react_api.py workspace_context and src/hybrid_modules.py | Verified and unchanged |
| 4, 7–8, 20–22 B / UX-07,08,22–25 | main.jsx, sidebar and drawer → chronological groups, aliases, history and role boundaries | preferences, draftGuard, old hybrid links, navigation/keyboard and module fixtures | Working but needs UX adjustment |
| 5–6 C / UX-01–06,26,27 | live.jsx dashboard and individual operations → optional Getting Started, next tasks and actual readiness | Scoped records, per-account preferences, planner validations | New UX requirement |
| 9–10 D / UX-06,08–10,26 | LiveDirectory, StoreImport and EmployeeProfile → scope, imports, assignment links and owner identification | Directory and mapping tests. Owner confirmed read-only lookup pending ownership rules | Working but needs UX adjustment |
| 11 D / UX-09–12 | WorkspaceMap, ManagedMap, TerritoryScenarios → service selection and live/planning distinction | Existing roster, drawing, assignment, scale and scenario fixtures | Working but needs UX adjustment |
| 12–16 E / UX-13–19,26 | PmtPlanning, BetPlanning, CalibrationPlanning, ViewSchedule and existing export center → local planning, review and management | Preserve saved routes, revisions, release logic, custom order and workbook contracts. Recheck changed paths | Working but needs UX adjustment |
| 17–18 F / UX-20,21,27 | Attendance, Weather, BetServices, equipment and order sections, Reports → focused tasks and scoped secondary views | Reuse prior calculation and scale evidence where unchanged, check new links | Working but needs UX adjustment |
| 19–21 G / UX-22–24 | Existing registers, manager claims, protected controls, Help → contextual tasks and bounded search | Role and module fixtures including default-off tools | Working but needs UX adjustment |
| 22–27 H / UX-01–27 | Production build, targeted checks, integrated gate and human script | Record results and evidence boundaries here | New UX requirement |
| 1.3, 18, 27 | Historical reporting and unsafe incomplete undo | Original H2 XLSM, schedule, filters, organization and historical roster unavailable. Incomplete snapshots remain protected | Explicitly deferred |
| 3, 27 | Development push | Owner confirmed Render Auto-Deploy Off. Verify remote SHA after each checkpoint. Deployment, migration and human acceptance separate | Implemented but unverified |

## Destination map and decisions

Existing page values, module IDs and legacy targets remain valid. Display names also resolve in React. The guide has its own global switch and no legacy counterpart. Disabled operational modules stay disabled in a guide or search.

| Group | Prior page key → visible destination, unchanged where omitted |
|---|---|
| Workspace | dashboard → Dashboard, new Getting Started |
| Set Up & Maintain | Stores (includes ASM Ownership lookup), Employees → Employees & Teams, Areas & Maps → Areas & Assignments (including Planning Scenario) |
| Schedule Planning | PMT Monthly Scheduler → PMT Scheduler, BET Scheduler, Calibration → Calibration Scheduler, View Schedule → All Schedules |
| Local to PMT | Published schedules → Published Schedules with history and Schedule reconciliation → Review Assignment Changes, Carryover & Backlog. The three independent switches retain direct entries if the planner is disabled |
| Daily Operations | Call-Off & PTO, Weather → Weather Outlook, Brand Enhancement → BET Service Tracker |
| Reports & Analytics | equipment → Equipment Reporting, Work Order Analytics, Report generation → Generate Reports |
| Additional Tools | Site Visits, Landscaping, Follow-Ups, Deferred Work Orders |
| Administration | Manager tools → Manager Tools (including former Employees claims), Admin controls → Admin Controls, Settings, My profile → My Profile |
| Support | Help and former Manager Playbook → Help & How To. Undo retains its own review |

The original sidebar keys Planning, Field operations, Analytics and Administration remain stable. Daily and Tools get separate choices on the split. The active split inherits its old setting on migration. Only a different destination reveals its parent, once. Local guide choices use the same browser preference store with user, workspace and service scoping. Readiness is requested on entry and recheck. No automatic publication, route optimization, geocoding or uploading runs on the Dashboard. Settings remain provisional until the relevant engine accepts the selection. PMT can save route drafts. BET and Calibration working previews remain in memory with discard protection.

The schema stores inventory separately in each workspace. Neither the Store model nor the React or legacy workflow inventory supplied an ASM store release operation. The owner explicitly chose read-only area lookup pending ownership rules. Local editing and service assignments retain their existing permissions. No account claim, deactivation or schedule change substitutes for an ownership transfer.

## Evidence · development checkpoint after 9830e29

Tests use tests/test_react_api_postgres.py (same names without test_ below), private PostgreSQL 16, synthetic schemas and the Vite production build in Chromium. Source tests contain expected records and observed assertions. First sandbox startup failed at pg_ctl. Local socket/loopback permission resolved it. No SQLite.

* UX-05,07,11,22,23,25,27 · setup_summary_scope_and_readiness, module_route_inventory, navigation_keyboard_browser, all_modules_disabled_browser, module_controls_browser, hybrid_module_controls_browser and assignment_appearance_browser passed. User, Manager and Admin restrictions, disabled legacy entry, focus trap/return, collapse on reload, marker size and data scope matched. The setup endpoint returned 5,001 active stores with one inactive owner flagged, one exclusion, 4,999 unassigned and the historical publication preserved in 26 ms for one local API request. This is a new query with no prior latency baseline.
* UX-01–07,13–19,25 · setup_journey_browser, react_navigation_browser, pmt_sequences_browser, reconciliation_browser, bet_browser_lifecycle, calibration_browser_lifecycle and team_export_center_browser passed. An early guide test expected the PMT step when switching to BET. Corrected it to expect BET's own settings step. Narrow phone overflow from long controls was fixed by wrapping. Empty, established, loading failure/retry, save failure, skip, logout/resume, independent service, assignment handoff, denied area, filtered browser history, all three roles and local PMT tools passed. [320 px](react-checks/setup-320.png) and [1440 px](react-checks/setup-1440.png) show the guide. Also checked 820 CSS px with 200% root font size. These checks precede the directory and import adjustments below.
* UX-26 · the original import path accepted a reviewed file again after an ambiguous response. Added an opaque per-attempt token and a counts-only receipt in the same workspace audit transaction, gated by the directory module. A dropped response can be checked after reload without resending the workbook. Existing import rules and schema stay unchanged.

* UX-06,08–12,22,26 · store_workbook_preview_preserves_detection_and_remapping, store_browser_lifecycle, employee_browser_lifecycle, employee_import_browser, map_browser_lifecycle, scenario_browser, module_route_inventory and setup_journey_browser passed on the directory build. The store test deliberately dropped a committed response and recovered counts after reload. Duplicate POST rejected and a single undo snapshot verified. Managed area filters, downloaded directory files, lifecycle, 520-store map and scenario isolation passed. Final scope group accessible name disambiguated from its combobox after the build. SQL safety passed.

## Continuation

Current checkpoint is the commit containing this record on field-planner-2.0 in the directory above. Use git log -1 -- docs/ux-phase-3.md and git status -sb. Next finish schedule handoffs, daily/reporting groups, Help and integrated verification. See register for external limits.
