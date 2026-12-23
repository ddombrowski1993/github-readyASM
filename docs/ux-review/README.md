# Field Planner experience review

[Compare 13 pairs of actual browser screenshots](screenshots.md) · [Browser evidence](#browser-evidence) · [Training follow-up](#training-follow-up)

The most consequential changes are visible after a save. A six-store import shows its outcome and a missing location. The PMT guide suggests a PMT employee. A four-day absence stays visible across four days. The draft review gives the user a path to proposed stops, exceptions and publication. These outcomes were checked with isolated records.

The implementation is on `field-planner-2.0` through [d065253](https://github.com/ddombrowski1993/github-readyASM/commit/d065253522af5fbd29033dc3ea599d2ea37f1dee). The following commit adds review evidence only. No production deployment was requested or initiated.

## Progress · December 23, 2026

- [x] Inspect the clean development checkout and previous [usability review](../field-planner-ux-review.md).
- [x] Verify GitHub checkpoint and compare the local React build with Render.
- [x] Run the existing app in Chromium on isolated data. Capture the starting views and task outcomes.
- [x] Improve and verify the most confusing points in setup, daily work and specialist workflows. Record each development push.
- [x] Repeat the new and established workspace journeys. Check responsive navigation, permissions, reporting and saved results.
- [x] Review paired captures, update guidance and record the remaining limits and video follow-up.

## Starting point

The local checkout and GitHub branch `field-planner-2.0` matched at `e260cf0258fcc1c830b15a5444d9f22397c02424`. GitHub also returned this SHA for [the new checkpoint](https://github.com/ddombrowski1993/github-readyASM/tree/checkpoint/field-planner-ux-20261223-e260cf0) before implementation. The ignored local `prototype/dist` contained an older, different entry file (`index-4OX3-7ez.js`). No local Field Planner server was identified. The review uses a clean Vite build from the verified commit in a temporary directory.

The public [Render service](https://github-readyasm.onrender.com/) returned `ok` at /healthz. The served entry script `index-CfkwsJtq.js` and stylesheet `index-CYrmaSOK.css` matched the fresh build byte for byte. This identifies the frontend assets. The public responses do not establish the running Python commit, deploy ID or provider settings. The [deployment runbook](../../deploy/RENDER.md) specifies manual deployment. No deployment or production account access is part of this review.

## Reproduction

Use the [disposable database instructions](../../prototype/README.md#reproducing-the-postgresql-and-browser-checks) and [training journeys](../../scripts/training/README.md#verification). Keep the baseline and revised builds separate. Set FIELD_PLANNER_LAYOUT_CHECK=1 and FIELD_PLANNER_SCREENSHOTS to an empty temporary directory for test_react_navigation_browser. Never use a production connection or real employee data.

The reviewed Vite build produced `index-C7WYs5XK.js` and `index-DkaDYyVv.css`. It ran from a separate temporary build directory. The existing ignored local dist was left intact. For a repeat, build the development branch from the lockfile and use the resulting dist. The latest journey test waits for the map pan and assignment marker state and can save screenshots with FIELD_PLANNER_JOURNEY_SHOTS.

## Operational safeguards

Before editing React, 37 selected PostgreSQL API checks passed on fresh databases, including permissions, workspace isolation, team membership, setup readiness and preservation of overlapping PMT schedule history. The separate PMT carryover, BET, GPS metrics, equipment changes, React PDF and Help checks produced 141 passes and one skip with both SQLite and disposable PostgreSQL available. These establish a baseline for unchanged business logic. Browser verification is tracked separately.

### Baseline browser review

Chromium visited the navigation destinations plus Published Schedules, Review Schedule Changes and Carryover & Backlog at 390, 820 and 1440 px (81 views). Separate visits covered My Settings, GPS, the dark theme and page help. Thirteen additional browser workflows passed on the starting build, covering manager comparisons, administrative access, Settings, work orders, equipment, carryover, Help, reconciliation, BET and Calibration scheduling, Weather, operations edits and GPS.

On fresh and established Lake District data the browser followed setup through publication and a Leadership Weekly Summary. The first established run clicked while the map was settling and timed out waiting for New assignment. The repeat allowed 650 ms for the popup to settle before clicking. Both completed journeys verified the five exported stores, their assigned owners and the two months. They also opened Schedule Detail in a generated report, found store 4101 and downloaded a PDF. Additional tasks included pairing employees, correcting an invalid PTO entry, switching services on a custom schedule range, generating a filtered report and searching for everyday phrases.

### Setup and records

The starting guide highlighted Next even with an empty directory. The store import opened under directory tools and confirmation left its receipt above the viewport. A new PMT employee defaulted to Brand Enhancement. Saving assignments returned to a map showing zero selected with the confirmation above the map.

The four-step guide now identifies the current task, keeps Next secondary and opens the selected form or workbook in view. The preview distinguishes checking from saving. Completed imports show counts, location gaps and row details. New profiles in the guide suggest the selected service and keep the role editable. Existing profiles retain their role. The form identifies the name requirement and keeps the other fields when it is missed. Teams show when another active member is needed. The map shows saved changes beside the selection controls. No service assignments are applied without the existing preview and confirmation.

### Daily work

[687cae7](https://github.com/ddombrowski1993/github-readyASM/commit/687cae71bd5987a65e4ed9d6a6967f6bb40dde50) completed the setup increment. Seven browser cases passed, including both workspace journeys and assignment of 520 stores followed by reversal.

Call-Off & PTO previously reopened a multi-day absence on day one, making a correct save look incomplete. Missing selections now receive inline guidance and focus. The end date follows a new start until explicitly edited. Saving shows the employee, status and period, opens the matching register and offers schedule review. Very long periods outside the register limit show the first day with an explanation. Recorded leave does not automatically move published stops.

All Schedules previously dropped custom dates on a service change. Choosing dates now carries them forward unless the user opts out. Date controls sit together and a count links to the filtered results. Unapplied searches still block downloads. Generated reports show their work group and applied criteria with direct access back to the settings. Changing a selection still invalidates the preview.

Browser checks passed for managed dashboards, attendance history and same-name employees, schedule service changes and exports, report generation, reporting drafts and setup. In the added attendance scenario, the calendar was still open after save. The test now checks all four calendar days before switching to the table and verifies the additional saved row and date span in PostgreSQL.

### Scheduling, navigation and access

[cc02f06](https://github.com/ddombrowski1993/github-readyASM/commit/cc02f069b7cfba707af9a09a3c5deea4e8ebcff5) completed the daily work increment.

The starting search returned no results for eight of fourteen phrases in a demonstration administrator account. On the revised build, thirteen open a task or page. For “change password”, search explains how to use **Recover an account** at sign-in. This is intentionally guidance only. “Historical schedules” now opens the read-only PMT history directly, including on refresh. Both search surfaces keep the existing module and role checks. Store numbers and employee names still use the original record search.

PMT drafts used to repeat totals without a clear route to stops or publication. The review now shows the dates, status and counts once, prioritizes unscheduled stores and links directly to the proposed route and publication options. A review still precedes confirmation. Empty PMT, BET and Calibration schedules now offer the matching employee, team or assignment step. Schedule reconciliation shows the number of conflicts and gaps at the scan and links to the appropriate review.

Admin Controls now leads from global availability to individual accounts. Account names, emails and Manage account stay together on a phone. Storage and diagnostics are linked from the account list. The selected account opens in view and closing it returns to the account list. Deferred work now shows the selected count and explains that assigning publishes work even without a named person or team. A review caught a map-only notice handler inadvertently added to deferred work during setup changes. It was removed and a browser check now selects a deferred order and verifies that both selection and notes survive a tab change.

Member, manager and administrator checks completed the PMT lifecycle, including a revised published stop, reassignment, repair preview and history. The selected-store assertion in the older lifecycle test expected “1 stores selected”. The baseline map already used the singular. The test now checks the actual label. The correction test checks both draft counts in the new summary and the jump to unscheduled stores.

A screenshot taken immediately after assignment showed a saved count while old markers were still on screen. A pending message now covers this interval. If the refresh fails after a confirmed write, the receipt offers **Refresh map** to repeat only the read. In the 520-store phone test a simulated 503 after saving exposed this action. The retry, reload, exported map and confirmed undo all succeeded. The setup journey also checks that the newly assigned marker has changed before taking the screenshot.

## Browser evidence

Playwright drove Chromium against loopback servers with disposable PostgreSQL and synthetic records. Across the implementation increments, 44 distinct repository browser cases passed, counting the three staged PMT role cases separately and excluding repeats. The two longitudinal workspace journeys, special screenshot walkthrough and training visibility check were additional runs. Checks were targeted to each increment. The final build repeated both journeys, the complete responsive inspection, large assignment recovery, team drawing and map appearance.

| Page or workflow | What was exercised and what the result established |
| --- | --- |
| Dashboard and Getting Started | Retained the existing operations summary, shortcuts and detailed guide. Checked skip, resume, failed setup load and retry. Used the ordinary path with advanced tools closed. |
| Stores, Employees & Teams | Started with an empty store directory and separately with 426 stores. Imported the six-row workbook, corrected a missing employee name without losing latitude, checked editable service roles and saved a target of three. Checked employee import and team pairing. Verified six and 426 stored rows respectively and the updated address for store 4101. |
| Areas & Assignments | Assigned five mapped stores in the new workspace. In the established workspace the browser selected store 4104 from the marker popup and reassigned it. Separate checks covered team drawing, assignment appearance, 520-store recovery, offline map export and undo. |
| PMT Scheduler and Published Schedules | Generated January–February 2027, opened the route map, reviewed and confirmed the new cycle. Excel contained stores 4101–4105. All five belonged to Maya Reed in the new workspace. Only 4104 belonged to Avery Bell in the established workspace. Also checked advanced choices, correction of missing coordinates, stale-preview protection, published edits, repair and history. |
| BET, Service Tracker and Calibration | Exercised schedule generation, draft and published workflows, team and technician entry points, and draft preservation across views. Retained the existing service-specific scheduling and review controls. |
| Review Schedule Changes and Carryover & Backlog | Scanned, filtered conflicts, checked protection, previewed and confirmed a repair, downloaded comparisons and checked historical results. Preserved carryover evidence, technician review and priority tools. Five-card summaries now fit one row on wide screens. |
| All Schedules and Call-Off & PTO | Compared all services and then individual services using the same dates, including explicit opt-out. Tested search, sort, map, exports and return from the scheduler. Checked approved and historical cancelled entries, same-name employees, calendar, list, edit recovery, managed view and schedule handoff. |
| Generate Reports | Used Leadership Weekly Summary and a custom period. Verified store 4101 in Schedule Detail and the PDF file signature. A separate High priority case displayed its filter, returned to settings and exercised preview invalidation. Checked report drafts and download requests. |
| Weather, Equipment Reporting, Work Order Analytics and GPS | Retained existing filters, charts and drill-downs. Checked weather with a seeded provider, equipment import and schedule switching, work order lifecycle, GPS coverage and filters with the required schema, and the setup message without it. |
| Site Visits, Landscaping, Follow-Ups and Deferred Work Orders | Checked visit undo, landscape edits, follow-up changes, order paging and CSV, unsaved form recovery and workbook preview. The assignment form now exposes selection count and scheduling impact. |
| Manager Tools, managed comparisons and maps | Verified member denial, reporting manager selection, managed summaries, area opening and links into operational work. Kept the existing area search. The scope controls now group workspace and managed views and mark the selection. |
| Admin Controls, Settings, My Settings and My Profile | Exercised account edits, cancellation, status confirmation, assignment, settings, module switches, disabled modules and profile security. Checked that Manage account is visible at 390 px. Existing role checks and separate global and personal availability controls remain in force. |
| Search, Help and navigation | Tried 14 phrases, verified history after reload, tested keyboard navigation, stale permissions, contextual help, dark mode, guide links, video visibility and return to unsaved work. Page help and the information icon now sit together. Legacy links and transfer warnings remain accessible. |

The responsive run checked 27 destinations at 390, 820 and 1440 px for overflow, clipped buttons, missing control labels and summary layout. GPS, personal settings, forms, dialogs and result views received separate checks. The comparisons show actual viewport positions after the same action. They do not establish a measured time saving or a usability score.

## Training follow-up

The [subsequent training accuracy review](../training-accuracy.md) records the disposition of each item below. The following priorities describe the state at the end of the usability project.

All 42 MP4s, 42 caption files and 42 posters in the final test build matched the baseline byte for byte. The catalog, narration and chapter metadata were unchanged. Written Help and contextual topics were updated. The browser checked the contextual player, role visibility and module restrictions. The review did not play all 42 videos end to end.

| Priority | Lessons | What to revisit at the next recording session |
| --- | --- | --- |
| First | 01–04 | Show the current setup step, import receipt, default employee role, team requirement and assignment confirmation. |
| First | 06, 09, 10 | Show the draft summary and jumps, publication review, historical schedules search, service date retention and the scan results. |
| First | 18, 23, 26 | Demonstrate a multi-day save and schedule link, filter verification in the preview and the revised account controls. |
| Check existing footage | 07, 08, 11, 12–17, 25, 27, 33, 36, 40–42 | Review shots of empty schedulers, map receipts, scope controls, summary cards, exports, account navigation and deferred assignment. Replace only scenes where instructions or positions would mislead. |
| Keep | Remaining lessons | No workflow change identified that warrants a new recording. Retain current footage for unchanged actions. |

## Limits and handoff

- This is a task-based Chromium review using simulated role accounts and viewport sizes. No independent novice study or physical-device Safari or Firefox evaluation was conducted. A useful next validation is to watch a first-time manager complete setup and explain which actions change a published schedule without coaching.
- Dense operational tables still scroll horizontally on phones. The most important account action is visible before scrolling. Very long absences beyond the register query limit show the first day and an explanation. Some detailed or infrequent tasks still use the established legacy links.
- Browser fixtures used synthetic accounts, weather and uploads. External basemap tiles were blocked or simulated during map checks. Marker updates, route inspection, offline export and tile retry were tested. Live providers and production data were outside the review. The GPS fixture logged a client disconnect during browser navigation on both builds and passed its assertions.
- No changes were made to Python business logic, migrations, scheduling and reporting calculations, deployment configuration or the independent Streamlit site. The tests cover the listed paths. They cannot establish equivalence for every saved configuration or data combination.
