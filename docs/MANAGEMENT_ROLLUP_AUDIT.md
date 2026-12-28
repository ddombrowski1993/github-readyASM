# Management roll-up verification

28 December 2026 · `field-planner-2.0` · checkpoint `checkpoint/field-planner-management-20261228-8263fd1` at `8263fd190e559af7aecc13e9e9f40cafe7269ac9`

## Scope and progress

| Step | Outcome |
| --- | --- |
| Checkpoint and source review | Verified the GitHub tag before implementation. Traced account claims, workspace selection, dashboard SQL, registers, section exports and leadership report generation. |
| Baseline | 18 management and hierarchy cases passed before the new scenarios. The new data exposed errors that baseline coverage missed. |
| Organization | Built a temporary PostgreSQL organization with two independent director trees. Each has two RSMs, four ASMs, 24 technicians, four Brand Enhancement teams and 240 stores. Local record IDs, technician names and role names repeat. All records are fictional. |
| Operational changes | Signed into individual ASM accounts. Recorded attendance, completed PMT, BET and Calibration work, changed staffing, imported reports and transferred a store. Used authorized manager accounts for GPS imports and role changes. |
| Independent checks | Compared fixture arithmetic, SQL reads, APIs, dashboard text, actual Leaflet markers and decoded CSV, Excel and PDF downloads. Tested with real React and Chromium against a local server. |
| Regression results | 130 distinct pytest cases passed across the audit rounds, including 19 browser cases. After the last dashboard adjustment, the 40 focused regression cases and all eight new hierarchy cases passed. The Vite production build succeeded. |
| Release | Development verification only. No production reads, migrations or deployment. |

## What managers can see

RSM and director are positions in a reporting tree. Both use the Manager account role. The server follows authorized account relationships. A title in an uploaded spreadsheet cannot grant access to a workspace. The principal comparison excludes the signed-in manager's own workspace. The director's unfiltered view includes intermediate managers' workspaces. Selecting an RSM excludes that RSM's own workspace. Managed Accounts and Map all stores explicitly include the viewer's workspace.

| Operational area | RSM | Director | Evidence and limits |
| --- | --- | --- | --- |
| Reporting relationships and operational totals | Descendants | Both regional branches or a selected RSM | Verified ownership changes with open sessions and all six management logins. A user account cannot open managed endpoints. A peer manager cannot claim an already claimed ASM. |
| PMT current work and monthly coverage | Combined | Combined and scoped | Verified scheduled, completed, remaining, month percentage, active coverage, mixed repeat visits, run history and an actual completion. Current work excludes retired history and unpublished drafts. |
| BET and Calibration | Daily and weekly | Daily and weekly by branch | Verified service counts and register detail. Confirmed past stops through the ASM review and save workflow. Weekly workspace cards apply configured workdays. Management registers count recorded current stops in their date range. |
| Equipment Reporting | Comparable snapshots | Combined and scoped snapshots | Verified imports and drill-down through director, RSM, ASM, assignee and category. The account tree restricts sources. Group names inside snapshots come from the uploaded records. Matching work orders are counted once and conflicting copies are identified separately. |
| Backlog and carryover | Schedule totals and PM report | Same, across branches | Verified open backlog rows, carryover, overdue and unscheduled totals. A PMT dashboard's unscheduled estimate includes uncovered assigned stores in the latest current cycle. The PM Completion detail counts explicit backlog records. Imports, reconciliation decisions and routing priorities are handled within their workspace. |
| Weekly PM data | Managed PM Completion | Managed PM Completion | Verified workbook uploads, reporting week, completed versus open work orders and separate area identities. Counts represent imported rows. |
| Work Order Analytics | Authorized workspace | Authorized workspace | Imported four workbooks and verified workspace histories and access denials. The detailed analytics explorer has no consolidated management view. This is a coverage gap for a regional analytics request. |
| GPS activity | Area comparison | Area comparison across authorized workspaces | Verified management-only import, comparable source profiles and mileage. This comparison includes the viewer's active workspace. Missing profiles carry a coverage message. It does not supply a single regional performance rating. |
| Employees and teams | Managed register and assignment layers | Same across regions | Verified repeated technician names, local ID collisions, active counts, role counts and deactivation. Team assignments are visible through operational views. Team maintenance stays in the area. |
| Attendance and PTO | Combined events and active absences | Combined and scoped | Verified two independent browser writes and all eight ASMs via API. Active employees count by employee number. Unnumbered staff stay separate. Attendance event totals and the legacy distinct-name comparison use different units. |
| Weather and snowfall | Managed teams and stores | Combined or scoped | Verified the forecast scope and snow stream with deterministic provider data, including a bad coordinate. No live forecast accuracy assessment. |
| Store inventory, ownership and transfers | Managed directory and maps | Combined or scoped directory and maps | Verified PMT, BET and Calibration layers, transfer acceptance, ownership movement and schedule retention. Transfer approval and history belong to authorized ASM sharing groups. No organization-wide transfer approval queue was added. |
| Follow-ups and deferred work | Managed when enabled | Managed when enabled | Verified available, open and overdue counts, report category and scoped registers. Module settings remain in force. |
| Annual Site Visits | Managed register | Managed register | Verified active stores and planned and completed visits. Personal routes and saved places remain individual. The existing workspace visit history is separate from a private route. |
| Leadership reports | Managed scope | Whole tree and scoped RSM | Verified Manager Roll-Up, PM Completion, area and service groupings, CSV, Excel, PDF and stale report rejection. A duplicate employee name requires a more specific scope for Individual Performance. |

## Reproduced defects and corrections

| Impact | Observed error | Correction |
| --- | --- | --- |
| High | Three stops on each of five noncurrent schedule headers made an RSM's 33 current stops appear as 48. The ASM dashboard reported eight today and seven completed this week instead of three and two. | Check the parent schedule as well as the stop and PMT run in current views. History remains available. The backlog query keeps its own run check because it has no schedule header reference. |
| High | Managed Accounts reported 15 open stops when two belonged to draft and archived runs. | Apply the same current-work filter, include in-progress work and mark a missing schedule source unavailable. |
| High | A transferred store with spreadsheet formatting produced 51 apparently distinct monthly stores. Two differently formatted active records also inflated the unique inventory card. | Apply the ASM ownership number key to the distinct store counts and monthly coverage. Retain both historical visits. |
| High | Two ASMs with the same display name merged four areas into three in map filters, breakdowns and reports. | Disambiguate colliding authorized labels with the existing account ID before grouping. Original account names and permissions are unchanged. |
| Medium | A latitude of 95 produced neither a map point nor a coordinate review row. | Use map coordinate limits in the managed map, store register, dashboard and leadership exceptions. Leave the imported coordinate intact. |
| Medium | The leadership export labeled a deferred Lighting job as Other. | Use the recorded type in managed PostgreSQL reports with a fallback for missing values and older schemas. |

## Independent reference checks

Each ASM owns 60 stores. ASM number *n* within the eight-area fixture has 10 + *n* current PMT stops and *n* completed. Each area also has three BET and two Calibration stops with one completed in each service. Each has ten eligible equipment orders and *n* closed. The reference percentages use the sum of completed records divided by the sum of eligible records.

| Manager | Active stores | PMT completed / scheduled | Equipment closed / eligible | Completed / all scheduled services |
| --- | ---: | ---: | ---: | ---: |
| RSM 11 | 120 | 3 / 23 | 3 / 20 | 7 / 33 |
| RSM 12 | 120 | 7 / 27 | 7 / 20 | 11 / 37 |
| Director 10 | 240 | 10 / 50 | 10 / 40 | 18 / 70 |
| RSM 21 | 120 | 11 / 31 | 11 / 20 | 15 / 41 |
| RSM 22 | 120 | 15 / 35 | 15 / 20 | 19 / 45 |
| Director 20 | 240 | 26 / 66 | 26 / 40 | 34 / 86 |

- Director 10 saw 20% PMT completion, 25% eligible equipment completion and 25.7% completion across all scheduled services. These are separate measures. The scoped regional workbook included the two selected areas and their 120 stores.
- The accepted handoff moved the two RSM inventories from 120 each to 119 and 121. The director retained 240. A second visit to the transferred store produced 51 visits, 50 distinct numbers and one mixed-status store. The original completed visit and schedule remained in the sending workspace.
- Releasing and reclaiming an ASM under a different director changed the old and new director totals to 180 and 300. The prior RSM lost dashboard, export and register access on subsequent requests. An old report revision returned HTTP 409.
- The first RSM saw 11 and 12 GPS miles for the two areas. The first director also saw the third area's 13 miles. The provider profile was absent for the fourth area. The other director's source was excluded.
- React verification used separate sessions at 1440 × 850 and 390 × 850 with touch emulation. It checked two ASM PTO submissions, one regional absence versus two director absences, refresh, equipment ranking clicks, 120 Leaflet markers, a scoped Excel download, page width, browser exceptions and reload. External tiles were suppressed.

## Boundaries and reproduction

This verifies a disposable organization against the development code. It does not establish the actual reporting relationships, module settings, data quality or deploy version of any live account. It is a functional exercise with hundreds of records. Production concurrency remains unmeasured. Browser coverage used Chromium with mobile emulation. External forecast providers and physical phones were outside the test.

Interpret the numbers with care. Equipment groups use labels from the source reports. If two assignees have the same reported name, narrow to the intended area before drawing conclusions about an individual. The aggregate views depend on the latest saved workspace records and validated uploads. They do not independently verify that field work occurred.

Role policy was preserved. Authorized workspace views can already contain contact information, employee home coordinates, notes and original uploaded records. The managed employee export includes contact fields and home coordinates. Review those existing grants with the organization before broader adoption. This audit added no personal fields or new grants. The application reads the saved data on refresh. No push notification or live background synchronization was assumed.

Use the standard React test environment with PostgreSQL development tools, Playwright Chromium, the built React distribution and the project's Python test dependencies including pypdf. Set `FIELD_PLANNER_BROWSER_DIST` to the absolute path of the built distribution. Leave external database URLs unset. Run from the repository root.

```sh
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q tests/test_management_hierarchy.py
```

The fixtures initialize socket-only PostgreSQL, create a fresh database per test, and remove those temporary databases at teardown. The browser case requires the distribution variable and a Node installation that can resolve Playwright. The source tests and browser workflow are in `tests/test_management_hierarchy.py` and `tests/browser/management_hierarchy.cjs`.
