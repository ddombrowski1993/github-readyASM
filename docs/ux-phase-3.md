# Field Planner 2.0 usability and workflow

14 Dec 2026 · Engineering complete and ready for user acceptance on the development branch. Human trials and release decisions remain separate. Extends the [workflow matrix](react-feature-parity.md) and [case index](react-checks/postgres-checks.csv). The earlier 287 PostgreSQL/Chromium and 17 original checks at 1ba3bbe are prior evidence for unchanged behavior only.

## A · Baseline and recovery

Clean checkout /mnt/c/Users/Daniz/Desktop/NEWFOLDERSSASM/github-readyASM, origin ddombrowski1993/github-readyASM. GitHub refs/heads/field-planner-2.0 matched HEAD 9830e2910430e6c1e47e58dd9bf034a16ee67b3b via git ls-remote. Local checkpoint/ux-phase-3-9830e29 points to that commit. No work to stash. Ignore the historical README checkout path.

The [gateway configuration](../deploy/RENDER.md) specifies field-planner-2.0 on Render with PostgreSQL field-planner-db, React and /legacy sharing authorized fp_<slug> schemas, public accounts, sessions and metadata. The independent Streamlit main / Neon deployment stays separate. The checked-in workflow runs on main. No Render integration, authenticated CLI or service configuration is available here to confirm live Auto-Deploy, revision or provider settings. The runbook specifies Off. Owner confirmed live Auto-Deploy Off during phase 3, authorizing development branch pushes. No production tests or infrastructure changes. Use the [disposable PostgreSQL fixture](../prototype/README.md#reproducing-the-postgresql-and-browser-checks).

## Single change and acceptance register

Verified in Phase 3 indicates completed UX work with the applicability and evidence boundaries below. Unchanged engine and historical checks retain their original dates.

| Plan / checks | Existing location and capability → intended change | Dependency and evidence | Status |
|---|---|---|---|
| 1–3, 23 A | Existing branch, workspace authorization, parity inventory → bounded checkpoints | Baseline above, src/react_api.py workspace_context and src/hybrid_modules.py | Verified and unchanged |
| 4, 7–8, 20–22 B / UX-07,08,22–25 | main.jsx, sidebar and drawer → chronological groups, aliases, history and role boundaries | preferences, draftGuard, old hybrid links, navigation/keyboard and module fixtures | Verified in Phase 3 |
| 5–6 C / UX-01–06,26,27 | live.jsx dashboard and individual operations → optional Getting Started, next tasks and actual readiness | Scoped records, per-account preferences, planner validations | Verified in Phase 3 |
| 9–10 D / UX-06,08–10,26 | LiveDirectory, StoreImport and EmployeeProfile → scope, imports, assignment links and owner identification | Directory and mapping tests. Owner confirmed read-only lookup pending ownership rules | Verified in Phase 3 |
| 11 D / UX-09–12 | WorkspaceMap, ManagedMap, TerritoryScenarios → service selection and live/planning distinction | Existing roster, drawing, assignment, scale and scenario fixtures | Verified in Phase 3 |
| 12–16 E / UX-13–19,26 | PmtPlanning, BetPlanning, CalibrationPlanning, ViewSchedule and existing export center → local planning, review and management | Preserve saved routes, revisions, release logic, custom order and workbook contracts. Recheck changed paths | Verified in Phase 3 |
| 17–18 F / UX-20,21,27 | Attendance, Weather, BetServices, equipment and order sections, Reports → focused tasks and scoped secondary views | Reuse prior calculation and scale evidence where unchanged, check new links | Verified in Phase 3 |
| 19–21 G / UX-22–24 | Existing registers, manager claims, protected controls, Help → contextual tasks and bounded search | Role and module fixtures including default-off tools | Verified in Phase 3 |
| 22–27 H / UX-01–27 | Production build, targeted checks, integrated gate and human script | Record results and evidence boundaries here | Verified in Phase 3 |
| 1.3, 18, 27 | Historical reporting and unsafe incomplete undo | Original H2 XLSM, schedule, filters, organization and historical roster unavailable. Incomplete snapshots remain protected | Explicitly deferred |
| 3, 27 | Development push | Owner confirmed Render Auto-Deploy Off. Verify remote SHA after each checkpoint. Deployment, migration and human acceptance separate | Verified for 833db30 |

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

The original sidebar keys Planning, Field operations, Analytics and Administration remain stable. Daily and Tools get separate choices on the split. The active split inherits its old setting on migration. Only a different destination reveals its parent, once. Local guide choices use the same browser preference store with user, workspace and service scoping. Readiness is requested on entry and recheck. The setup card performs no automatic publication, route optimization, geocoding or uploading. Settings remain provisional until the relevant engine accepts the selection. PMT can save route drafts. BET and Calibration working previews remain in memory with discard protection.

The schema stores inventory separately in each workspace. Neither the Store model nor the React or legacy workflow inventory supplied an ASM store release operation. The owner explicitly chose read-only area lookup pending ownership rules. Local editing and service assignments retain their existing permissions. No account claim, deactivation or schedule change substitutes for an ownership transfer.

## Evidence · setup and navigation checkpoint 833db30

Tests use tests/test_react_api_postgres.py (same names without test_ below), private PostgreSQL 16, synthetic schemas and the Vite production build in Chromium. Source tests contain expected records and observed assertions. First sandbox startup failed at pg_ctl. Local socket/loopback permission resolved it. No SQLite.

* UX-05,07,11,22,23,25,27 · setup_summary_scope_and_readiness, module_route_inventory, navigation_keyboard_browser, all_modules_disabled_browser, module_controls_browser, hybrid_module_controls_browser and assignment_appearance_browser passed. User, Manager and Admin restrictions, disabled legacy entry, focus trap/return, collapse on reload, marker size and data scope matched. The setup endpoint returned 5,001 active stores with one inactive owner flagged, one exclusion, 4,999 unassigned and the historical publication preserved in 26 ms for one local API request. This is a new query with no prior latency baseline.
* UX-01–07,13–19,25 · setup_journey_browser, react_navigation_browser, pmt_sequences_browser, reconciliation_browser, bet_browser_lifecycle, calibration_browser_lifecycle and team_export_center_browser passed. An early guide test expected the PMT step when switching to BET. Corrected it to expect BET's own settings step. Narrow phone overflow from long controls was fixed by wrapping. Empty, established, loading failure/retry, save failure, skip, logout/resume, independent service, assignment handoff, denied area, filtered browser history, all three roles and local PMT tools passed. [320 px](react-checks/setup-320.png) and [1440 px](react-checks/setup-1440.png) show the guide. Also checked 820 CSS px with 200% root font size. These checks precede the directory and import adjustments below.
* UX-26 · the original import path accepted a reviewed file again after an ambiguous response. Added an opaque per-attempt token and a counts-only receipt in the same workspace audit transaction, gated by the directory module. A dropped response can be checked after reload without resending the workbook. Existing import rules and schema stay unchanged.

* UX-06,08–12,22,26 · store_workbook_preview_preserves_detection_and_remapping, store_browser_lifecycle, employee_browser_lifecycle, employee_import_browser, map_browser_lifecycle, scenario_browser, module_route_inventory and setup_journey_browser passed on the directory build. The store test deliberately dropped a committed response and recovered counts after reload. Duplicate POST rejected and a single undo snapshot verified. Managed area filters, downloaded directory files, lifecycle, 520-store map and scenario isolation passed. Final scope group accessible name disambiguated from its combobox after the build. SQL safety passed.

## Evidence · workflow and Help checkpoint after 833db30

Verified development push 833db30b9103cd9496f3404de507b2416d56be20 on field-planner-2.0. The second checkpoint contains the changes below. The exact application revision can be found with `git log -1 -- prototype/src/Setup.jsx`. Use the same disposable PostgreSQL 16 and Chromium configuration as above. The [API and persisted-record tests](../tests/test_react_api_postgres.py) call the [browser scripts](../tests/browser/). Names below omit the test_ prefix. Results are local observations with synthetic data.

| Checks | Expected and observed behavior | Evidence |
|---|---|---|
| UX-01–06 | Empty area offered skip, configured area recognized run 1. Waiting and failed requests showed no empty welcome. A rejected preference save stayed on the guide. Resume survived logout and kept service-specific steps. Returning to assignments retained the PMT layer. A delayed response from workspace 3 could not replace workspace 4. Removing the module blocked the existing session, API, search and Help entry. | [Setup journey](../tests/browser/setup_journey.cjs), setup_summary_scope_and_readiness, [live controls](../tests/browser/modules.cjs) |
| UX-07–10 | Bookmarks, Back/Forward, collapse, mobile drawer and focus return worked. Hidden employee fields retained data. Member access to workspace 4 was denied. The manager could filter read-only inventory by source. Existing edits and assignment changes stayed scoped. Account claims kept hierarchy and private field protections. | react_navigation_browser, navigation_keyboard_browser, managed_store_rollup_filters_exports_and_scope, manager_claims_guard_scope_addresses_and_hierarchy and the directory checks at 833db30 |
| UX-11–12 | Assignment layers retained equivalent list selection and marker sizing. Scenario changes stayed isolated until reviewed publication. Conflict and rollback checks preserved live data. | assignment_appearance_browser, map_browser_lifecycle, scenario_browser, scenario_publication_and_rollback. Reused the original polygon, location and export checks at 1ba3bbe |
| UX-13–16 | Saved and resumed the same PMT stops from Dashboard and direct planning. Reverse and restore retained other technicians. Custom work in progress survived sign-out and could not be published unfinished. Month, visibility, order and workbook checks matched the draft. The original transfer and publication protections remain active. | [Sequence workflow](../tests/browser/pmt_sequences.cjs), draft_route_sequences, pmt_assignment_schedule_handoff_browser, pmt_browser_lifecycle, pmt_draft_ownership |
| UX-08,13,26 | Correcting unscheduled store 202 on a phone kept the technician and month. Latitude 40.2 persisted, publication review stayed disabled on the stale preview and no automatic draft request occurred. Explicit generation returned five proposed stops with zero unscheduled and one pre-existing published run. | [Store correction](../tests/browser/pmt_store_correction.cjs), pmt_store_correction_browser |
| UX-17–18 | Assignment review opened the existing reconciliation workflow. Central PMT handoff returned to the filtered agenda. BET and Calibration maintained separate planning and publication behavior. A stale link required a deliberate browse action. Editor links identified the correct source run and disappeared when that scheduler was disabled. CSV kept its original columns. | reconciliation_browser, schedule_view_browser, schedule_editor_links_follow_service_switches, bet_browser_lifecycle, calibration_browser_lifecycle. Reused the carryover, snapshot and historical comparison checks at 1ba3bbe |
| UX-19,26 | Parsed full, basic and custom workbooks. The basic team sheet contained Technician, Month and Store/Site Number with 101 in January and 303 in February. The full team sheet retained ten columns. Parsed package entries, revision rejection, failed PDF build, retained download and late response handling passed. | team_export_columns_and_revision, team_export_center_browser, pmt_month_range_and_draft_downloads. PDF layout and calculation logic reused, with additional PDF detail tests |
| UX-20–21 | Recorded absences stayed distinct for same-name staff. Unavailable forecasts showed no matching forecast or missing hours. The combined weather view required switching to a workspace before editing. BET completion history, report selection, source filters, download content, unavailable evidence and historical roles remained intact. | attendance_shared_names_browser, attendance_historical_browser, weather_browser_lifecycle, bet_tracker_uses_existing_assignments_and_preserves_completion_history, report_generation_browser, workspace_report_types_preview_details_and_export, equipment_browser_lifecycle, work_order_browser_lifecycle, release_schedule_evidence_browser |
| UX-22–24 | Authorized management summaries opened individual areas. Global settings, disabled direct requests, account revocation, default-off tools and protected recovery held. Search and Help matched role availability. The old Playbook URL reached Help. Escape returned focus and kept a partially entered employee name. | managed_dashboard_browser, module_route_inventory, disabled_module_http_routes, module_controls_persistence_and_access, all_modules_disabled_browser, account_and_mapping_session_revocation_at_commit, [Help](../tests/browser/guide.cjs) |
| UX-25 | Chromium covered all main pages at 390, 820 and 1440 CSS pixels, the guide at 320 and 200% root text at 820, mobile map/list selection, draft ordering, an export dialog and account/drawer keyboard behavior. Reviewed focus, names, visible text warnings and existing theme colors. No full WCAG or other browser certification. | [Responsive checks](../tests/browser/react_navigation.cjs), navigation_keyboard_browser, pmt_sequences_browser, team_export_center_browser. [Store scope on a phone](react-checks/stores-390.png) and [Dashboard on desktop](react-checks/dashboard-1440.png) |
| UX-26–27 | A lost import response surfaced on Dashboard. Checking the receipt recovered one creation without another upload. Duplicate submission was rejected. Unchanged analytics loaders and export queries retain the prior 100,002-order and 501-store evidence. Setup's new count query was exercised separately. | [Store lifecycle](../tests/browser/store_lifecycle.cjs), store_workbook_preview_preserves_detection_and_remapping, equipment_overview_requests_browser, setup_summary_scope_and_readiness. Reused work_order_large_browser_export and equipment_large_population_coverage from the [prior run](react-checks/postgres-checks.csv) |

### Diagnosis and verification boundaries

* The prior Help text implied automatic month-end PMT completion. The current guide uses recorded evidence. The [original inventory check](../tests/test_help_parity.py) retains a legacy fixture and checks the mapping to current topics.
* After grouping report options, the selector needed an explicit accessible name. The combined weather test previously assumed immediate access to a workspace scheduler. Both focused checks passed after fixing the label and exercising the scope switch.
* A deleted Calibration run could remain in the URL if the user refreshed immediately. Clear its ID on successful deletion. The test now also checks a nonexistent bookmark while another run exists. The resumed PMT link restored the saved route on reload, so the test now checks that response and tests manual resume separately on the ordinary scheduler URL.
* The first layout pass found 419 pixels of content on the 390-pixel Stores page. Removing the nested filter toolbar and stacking the scope label fixed it. The complete responsive check passed on the final Vite build. This was the only presentation change after starting the integrated run.

### Integrated verification

One risk-based integration run on the second checkpoint's application sources passed all 35 selected PostgreSQL and browser cases in 312.60 seconds, with 317 warnings, using the production build. The just-described Stores layout fix was verified separately on the final build (Vite, 6.54 seconds on the planning build and 12.70 seconds for the final build while integration was running). The additional three-service editor check passed independently. The 405 disabled-module requests covered 194 distinct routes and 31 gates with no unexpected results. The 5,001-store readiness request took 28 ms on this run. These figures describe only the local fixture.

For reproduction, follow the [fixture instructions](../prototype/README.md#reproducing-the-postgresql-and-browser-checks). Use the selected pytest names below with the PostgreSQL test file. Additional focused cases appear in the table.

<details><summary>Integrated pytest selection</summary>

```sh
python3 -m pytest -q tests/test_react_api_postgres.py -k 'test_store_workbook_preview_preserves_detection_and_remapping or test_manager_claims_guard_scope_addresses_and_hierarchy or test_account_and_mapping_session_revocation_at_commit or test_managed_store_rollup_filters_exports_and_scope or test_managed_dashboard_browser or test_dashboard_card_records_browser or test_attendance_shared_names_browser or test_pmt_draft_ownership or test_pmt_month_range_and_draft_downloads or test_react_navigation_browser or test_schedule_view_browser or test_combined_schedule_lists_services_and_filters_owner or test_bet_mixed_team_revision_scope or test_calibration_route_edit_export_and_publication_are_workspace_scoped or test_workspace_report_types_preview_details_and_export or test_bet_tracker_uses_existing_assignments_and_preserves_completion_history or test_landscaping_edits_browser or test_site_visit_undo_browser or test_module_controls_persistence_and_access or test_team_export_columns_and_revision or test_team_export_center_browser or test_draft_route_sequences or test_pmt_sequences_browser or test_scenario_publication_and_rollback or test_disabled_mixed_reports_and_planning_tools or test_all_modules_disabled_browser or test_module_route_inventory or test_navigation_keyboard_browser or test_reporting_drafts_browser or test_disabled_module_http_routes or test_brand_area_drafts_browser or test_release_schedule_evidence_browser or test_setup_summary_scope_and_readiness or test_setup_journey_browser or test_pmt_store_correction_browser'
```

</details>

The Help, legacy navigation and PDF details suites passed 13 cases. All four assignment color checks, SQL safety and git diff whitespace checks passed. Sampled light and dark text/background contrast for the sidebar, primary buttons, body, muted text and mint, blue and amber callouts. The lowest sampled ratio was 5.10 to 1. External map tiles and live weather were outside this run. Prior provider checks retain their original scope.

## First-time user trial · pending

Use a disposable test database and an isolated browser profile. Prepare an empty editable area and a populated area with clearly labeled fictitious stores, PMT technicians, a BET team, a Calibration technician, a published plan, a coverage gap and example forecast and reporting records. Include a store without coordinates and a period without reporting evidence. Use separate ordinary and manager test logins. Keep production data, credentials, private locations and notes out of the trial. Reset test data between participants.

Invite a first-time colleague, ideally an ASM, only with the owner's authorization. Explain that all changes in this exercise are to test data. Read the tasks without demonstrating the controls. Let the participant explain what they expect before each save. Give assistance only when stuck and record what helped.

1. Identify the active area. Start setting it up, postpone an optional activity, leave and return to where you stopped.
2. In the populated area, find a sample store and identify its ASM and assigned service technician.
3. Add a field employee. Explain whether they can sign in to the website.
4. Make a normal PMT draft. Explain how many stores fit and which work remains unresolved.
5. Inspect one technician's cycle and a single month. Identify the first and last stops in each.
6. Save and reopen the draft. Explain whether the field schedule changed.
7. Find the editor for a published run and see which assignments would change. Stop before applying changes.
8. Download a basic team workbook. Check for technician name, store number and month only.
9. Record a test absence, identify a forecast concern and find the appropriate schedule action.
10. Find instructions for an unfamiliar operation and return to the unfinished task.

For the advanced pass, reverse and restore one route, build a custom order and save an unfinished sequence. Explain what a scenario changes before publication, inspect carryover and compare a period with no reports to a reported zero. Use manager access to identify the source of a combined total.

| Task / anonymous trial | Completed independently | Navigation time | Processing time | Wrong turns or unclear wording | Assistance | Unexpected effects |
|---|---|---|---|---|---|---|
| | | | | | | |

Use one row per task. One or two purposeful navigation actions for common destinations and unassisted completion are targets. Keep necessary reviews. Record findings before assigning human acceptance.

## Executive walkthrough · illustrative data only

* Start with Dashboard. Name the editable area and period, recognize its saved records and show how an empty area could begin setup.
* Follow an assignment gap into Areas & Assignments. Compare a Planning Scenario with the live layer and leave without publishing.
* Generate a PMT draft. Compare released and scheduled stores, unresolved locations and one technician's monthly stop order. Save it and point out the separate publication review.
* Open an existing published run through All Schedules. Show its revision and the basic Excel download. Check a store and month against the run.
* Record a sample absence. Review the weather outlook and preview a BET schedule change without applying it.
* Preview a report for the same period. Explain the population, missing evidence and actual completions. Finish in Manager Tools by tracing a combined total to its source area.

## Continuation

Engineering work is complete on field-planner-2.0 in the checkout above. The workflow checkpoint is the commit that adds this entry. Resolve its full ID with `git log -1 -- prototype/src/Setup.jsx` and check worktree state with `git status -sb`. The previous verified remote checkpoint is 833db30. The pre-phase recovery point is 9830e29, retained in branch history and by the local checkpoint reference. No production migrations, deployments or production acceptance checks were performed. Human validation is pending using the trial above. Ownership transfers await separate business rules. The original historical reporting inputs and incomplete undo snapshots remain outside this phase.
