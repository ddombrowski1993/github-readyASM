# Field Planner usability review

## Resume here

- [x] Record the starting state. On December 22, 2026, the clean local `field-planner-2.0` and GitHub's branch both pointed to `72d32c2d2400965e7d0784c81aa5676a703dc817`.
- [x] Build that revision in isolation and check navigation in Chromium.
- [x] Created [the authorized GitHub checkpoint](https://github.com/ddombrowski1993/github-readyASM/tree/checkpoint/field-planner-ux-20261222-72d32c2) before implementation. Git ls-remote verified both references at the starting SHA.
- [x] Improve task discovery, guided setup and transitions between store import, staffing, assignments and schedules. Retain the detailed guide, service choices and explicit confirmation steps.
- [x] Review daily and specialist work, reporting, maps, manager and administration paths. Test with multiple roles, disabled modules and unsaved changes.
- [ ] Repeat phone, tablet and desktop checks, compare workflow effort and verify saved records and exports.
- [ ] Update help, list affected lessons, record limitations and verify incremental commits on the remote feature branch.

Use the [disposable test environment](../prototype/README.md) and [Lake District journeys](../scripts/training/README.md). Keep the checked-out application separate from the disposable build, fixture databases, recordings and credentials. No deployment is part of this review.

## Baseline observations

The Vite build passed with a 603.25 kB entry script (175.25 kB gzip) and the existing chunk warning. The navigation test with `FIELD_PLANNER_LAYOUT_CHECK=1` passed for the admin fixture in the member workspace. It visited 24 navigation entries and three additional PMT destinations. It captured 81 views at 390, 820 and 1440 pixels wide by 850 high. This checks layout, controls and links. It does not establish that a task is easy to complete.

| Task | What a new user encounters | What to compare on the revised build |
| --- | --- | --- |
| Resume work | At 390 px the setup card for an existing workspace extends to about y=785. The operational dashboard starts below it. | First visible daily action and continued access to setup, gaps and published work |
| Start from a task | The sidebar and header use separate search logic. The sidebar offers Add employee, while the header searches pages and records. The sidebar's call-off action opens the calendar. | Try the same tasks in both searches, including keyboard use and restricted access |
| Build the first schedule | The standard journey returns to setup after each of import, employee save and assignment save. Each handoff takes two clicks. | Count handoffs separately from preview, save and publication confirmations. Check the resulting Excel rows and saved targets |
| Plan on a phone | PMT configuration begins around y=693. Help, legacy access, workspace modes and five destination buttons come first. | First usable fields, advanced tools, route review and access to history |
| Investigate work orders | The first phone screen ends at upload history. Schema diagnostics, imports and multiple analysis panels precede the overview. | Position of the first result, visibility of applied filters and direct access to imports |
| Generate a report | Weekly workbook upload and links to other reports precede report choices. Even default reports show employee, team, city, status and priority filters. | Effort to preview a default report, active scope visibility and access to detailed filters and downloads |

These are observations from a synthetic workspace and source review. No production records or user studies were used.

## Baseline measurements

I signed in as the fixture administrator, opened the member workspace and measured document offsets in Chromium. Values are CSS pixels from the top of the document, rounded to the nearest pixel. Each viewport was 850 pixels high. The measurements use the default data in `test_react_api_postgres.py` without a prior setup preference.

| Element | 390 px wide | 1440 px wide |
| --- | ---: | ---: |
| Bottom of dashboard setup card | 784 | 502 |
| Employee search input | 697 | 457 |
| Store search input | 849 | 469 |
| First PMT month field | 907 | 592 |
| Generate report button | 1326 | 719 |
| Work order overview panel | 1235 | 1100 |
| First equipment statistics | 2282 | 1486 |

I tried nine queries in both searches. Neither offered a direct task for “import stores”, “time off”, “assign stores” or “work order explorer”. “Add employee” and “upload employees” only offered the task in the sidebar. “Published schedules” offered the destination in the header. “Teams” offered the directory in both places and a Teams shortcut in the sidebar. “Call-off” found the page in both places. Clicking the sidebar's explicit recording shortcut selected Calendar & List.

## Browser evidence before changes

- GPS Activity & Store Visits passed `test_gps_browser` with synthetic travel records, mocked address suggestions, period changes, map review, import and vehicle lookup.
- Generate Reports passed `test_report_generation_browser` for member, manager and administrator. Each workbook had 26 scheduled items and 26 owner rows. The checks also read the Executive Summary PDF and found store 101 in the CSV.
- The established Lake District journey passed. Import updated a store address in the 426-store directory. I edited Maya Reed's target to three, moved store 4104 to Avery Bell, generated the two-month draft, inspected its map, reviewed and confirmed publication. The full-team workbook check found the five expected stores and verified their owners and months.
- The original empty-workspace test reached the download step but timed out at 30 seconds. The follow-up browser runs in the isolated copy use a 90-second wait, log API responses and block external map tiles. These changes affect the test harness only.
- The empty-workspace rerun passed. The browser imported six records, created Maya Reed with home coordinates and a monthly target of three, assigned mapped stores, generated the January–February 2027 draft, inspected the route and published with confirmation. Both PMT downloads returned HTTP 200. The empty fixture's workbook contained exactly stores 4101 through 4105, all assigned to Maya. The run verifies content, not a 30-second response guarantee.
- BET and Calibration lifecycle tests passed for member, manager and administrator. They check draft and published workbooks, route order for Calibration, completion notes, BET adjustments, history and exports. The operations edit test passed for Follow-Ups and Deferred Work Orders, including draft preservation, managed-area navigation, attachment handling and checks of saved values.

### Additional baseline checks

The following checks passed on the same isolated build. Test names below omit the `test_` prefix in `tests/test_react_api_postgres.py`.

| Checks | Evidence to preserve when changing the interface |
| --- | --- |
| `navigation_keyboard_browser`, `personal_module_browser`, `module_controls_browser`, `all_modules_disabled_browser` | Keyboard drawer focus and escape, personal choices across workspaces, administrator overrides, disabled pages and access when modules are off |
| `admin_browser_lifecycle`, `settings_browser_lifecycle`, `reporting_drafts_browser` | Confirmation requirements, account and workspace boundaries, audit and undo records, retention of a reference file while saving settings and recovery from invalid settings |
| `weather_browser_lifecycle`, `attendance_historical_browser`, `site_visit_undo_browser` | Fixture forecast severity and rain timeframes matched CSV and Excel. Attendance corrections retained historical statuses. Site visit undo restored the empty list and recorded 12 undo actions. Pytest reported three passes and stopped its server before the wrapper exited with status 143. |
| `profile_security_browser`, `landscaping_edits_browser`, `scenario_browser` | Registration, personal edits and recovery at 390 and 1280 px. A 101-store vendor import preserved PMT ownership. Territory publication and rollback restored the original recipient. |
| `context_help_browser` | Touch and keyboard tips, permissions, full-screen map help and unchanged scheduler inputs when opening a hint |

Phone review also found that Settings puts Hard delete and Workspace wipe among routine navigation actions. Weather presents location, date, condition and sort controls before showing the risk summary. Follow-Ups puts the entire filter form before its rows. Preserve the context of active filters and all confirmation requirements while reducing the space needed for everyday tasks.

### Confirmed draft loss before implementation

1. Sign in as the disposable administrator. Open My Profile in the member workspace. The heading says “My profile” and the username is the member's.
2. Change City without saving. Switch to the administrator workspace using the Workspace selector and dismiss the warning. The entered city remains.
3. From the same form choose Account menu → My own profile. At both 390 and 1440 px the account changed to the administrator without any prompt and the edit disappeared. No edits were submitted. The initial test expecting retention failed. A second diagnostic measured one warning for the selector and zero for the account menu at both widths.

In `prototype/src/main.jsx`, the same-page return in `navigate` skips the draft check before the account menu changes the workspace. Prioritize this after checkpoint verification. Test cancel and accept, browser Back, profile owner labels, access restrictions and the ordinary personal route shown in lesson 29.

On the 390 px touch run, Help showed 42 video entries before the first written article at y=5109. Preserve every lesson and add a direct way to reach written instructions. The first Weather statistic was at y=1017 and the Follow-Ups table at y=978. Work Order Analytics made one initial workspace request. Equipment made four for the snapshot list, sources, selected data and published schedules. Keep requests tied to the active workspace and verify any change against these counts.

## Verified changes

- Profile switching now goes through the existing workspace draft check. A managed account shows “Workspace profile” with the owner's name. At 390 and 1280 px, `test_profile_security_browser` exercised cancellation, acceptance, Back, personal registration, editing, recovery and restricted access. Cancel retained the member's draft, Accept switched to the administrator and Back restored the correct saved record. Lesson 29's own-account route is unchanged.

- Sidebar and header now share task names, aliases and feature requirements. “Time off” opens the entry form directly. “Import stores” opens the workbook control. Header search rechecks availability before navigating. Written guides and video categories are reachable from the top of Help. The search, written guide and setup journey browser tests passed, including revocation during search, team and record navigation, guide selection and role restrictions. Existing lessons remain available.

- Guided setup now remembers the service during handoffs and reloads. After saving, go straight from Stores to Employees & Teams, the correct assignment layer and its scheduler. The full guide and Return to Setup remain available. The three transitions took six clicks before and three after. No assignment preview, save, draft review or publication confirmation was skipped.
- The setup journey browser test passed, including failed loads, reload, Calibration, dashboard shortcuts, browser history, draft cancellation and a stale workspace response. Both revised Lake District runs passed the same persisted counts, address, technician target, map selection, ownership, schedule months and full-team Excel checks described above. A slow external tile request interrupted the first revised export run. The repeatable test supplies a local neutral background tile to the server-side map renderer. It still generates the workbook with real calculations and map overlays. This does not test the external tile service.
- Returning users can expand workspace counts on demand. Operations overview links to today's schedule and absence entry when available. View Schedule offers Today, This week and This year while preserving custom dates and existing service selection. The schedule view browser test passed.

- Directory search now appears before store map and workbook controls. Enter or Show results moves focus to the directory, including filtered and empty results. Two-column planning controls fit more of the form on phones. Settings separates Hard delete and Workspace wipe from routine navigation. The original destructive actions, permission checks, confirmation text and blockers remain.
- Work Order Analytics places the overview before specialist panels and displays the applied criteria on matching records. Its section buttons still open the individual panels, including the schema diagnostic. Equipment Reporting puts totals and scope information ahead of detailed controls, with a direct jump from the snapshot. Updating the scope hides stale totals. The source delay test still observed one overview request and verified the unavailable-source fallback.
- Reports now separates optional filters and shows applied values when collapsed. Clearing additional filters preserves the report and period settings. Generating a report moves focus to its preview. Weather keeps place, dates and severity in view with a separate disclosure for forecast filters and sorting. Follow-Ups keeps the queue visible and summarizes any extra filters.
- Chromium passed the equipment request and lifecycle checks, work order lifecycle, reporting drafts, operations edits, report generation and weather lifecycle. These tested synthetic imports, file retention, settings, filter resets, current and historical scopes, report detail and exports. The equipment lifecycle covered member, manager and administrator. Pytest recorded seven passes and stopped its database before the enclosing command returned 143.
- On the combined layout build, store and employee lifecycle, contextual help, guided setup and all 81 responsive checks passed. The first Settings assertion ran before the asynchronous component mounted. After waiting for the same control, the Settings lifecycle passed, including workspace access, backup, deletion safeguards, audit and undo. Dashboard card records and today's work undo also passed against the guided setup revision.

## Tutorial review queue

Update lesson 01 to show the three direct Next buttons. Its existing return path still works. Demonstrate date presets in 09. The recording scripts for lessons 23 and 33 now open More filters before selecting an employee. Refresh their footage and narration before the next training release. Compare the scope and overview locations in 20, 21, 30 and 31 and the scheduling controls in 06–09 with the eventual interface. Keep the existing files and detailed workflows available.
