# Field Planner analytics review

28 December 2026 · Development branch `field-planner-2.0` · [Before and after screenshots](screenshots.md) · [Training index](../training-library.md)

The three reporting pages now open with their scope, results and exceptions. Choose a number or bar to inspect the records behind it. The two completion percentages deliberately answer different questions. Equipment measures eligible maintenance orders. Work Order Analytics measures the share of all selected tickets reported complete. A GPS arrival describes a recorded location and cannot establish service, attendance or productivity.

When preparing ticket files, supply a full creation date. A month alone such as “Feb 2028” or “02/2028” stays undated on import. Check **Other** for explicitly negated outcomes such as “Has not been completed.” For overnight Daily Reports, include the source time zone and measured durations so the importer can verify midnight rollover on clock-change dates. Review rejected rows even when the rest of the file is usable.

On Equipment Reporting, open **Organization and schedule references** above the report upload form. Select the reference type and file, then choose **Validate reference**. Saving reporting settings leaves the validated file in place. Choose **Save reporting reference** to attach it to the cycle and check the saved row count. Save or clear the draft before switching snapshots or leaving the page.

## How to investigate a result

| Starting point | Action | Result in the test district |
| --- | --- | --- |
| Equipment Reporting | Choose **Completion** or **Excluded from rate**. | The register contains the 34 eligible orders or the two exclusions. One was cancelled and one had an unknown status. |
| Equipment Reporting | Choose **Store 101** under open orders, then add **104**. | Two outstanding orders become four. Download that register or use **Back to results**. |
| Work Order Analytics | Choose **See outstanding**, add Maya Reed, then choose Store 101. | The 14 tickets narrow to 10, then four. Open a ticket, export the selection or choose **Undo drill-down**. |
| Work Order Analytics | Choose a creation month, or choose **Categories** under Workload and select Cooling. | October has 14 tickets. Cooling has 20 across all months. Months describe creation dates in imported files. |
| GPS Activity & Store Visits | Choose **Repeat visits**. | Five arrivals after the first at each store. Choose **View** to check a visit's underlying events. |
| GPS Activity & Store Visits | Choose a technician and store, or use **Store visits** and select a marker. | Store 101 shows three arrivals. Store 102 shows two. The map's store list also works when markers overlap. |

A card or bar opens the corresponding list in one selection. Opening a specific work order or visit takes one additional selection. Record counts include all matching pages. Review the active filters before downloading. Register-only filters narrow the register and its downloads. They leave equipment benchmarks and schedule comparisons intact. History, status diagnostics and file-to-file changes describe the workspace and are labeled separately.

Equipment imports still create reporting snapshots. **Change snapshot** selects a period and dataset. Review the registered orders against the reporting schedule. Resolve missing, ambiguous and partially completed evidence in the existing reconciliation and unfinished-store workflow. Confirm any future responsibility through the established carryover review. These summaries do not modify a schedule, propose automatic personnel judgments or infer overdue dates from ticket age.

## Independently calculated examples

The synthetic fixture in [test_analytics_suite.py](../../tests/test_analytics_suite.py) builds a district with two technician labels and nine assigned stores. It inserts equipment rows, imports an XLSX workbook and a Daily Report, then checks the database, API and delivered files. The [Chromium walkthrough](../../tests/browser/analytics_suite.cjs) checks the rendered totals, filtered record counts, return navigation and downloaded IDs. The figures below describe this fixture only.

| Check | Expected calculation | Observed |
| --- | --- | --- |
| Equipment | 21 Closed Complete + 13 Accepted or Work In Progress + 2 excluded | 36 orders, 34 eligible, 61.8% complete, 9 stores with outstanding orders |
| Equipment register | Outstanding orders at 101 and 104 | WO-open, EQ-21, EQ-27, EQ-30 in scope. Excel and PDF detail checked. |
| Current work orders | 10 Open + 4 In Progress + 22 Completed + 4 Canceled | 40 orders, 14 outstanding, 55% complete. One additional order is retained outside the latest file. |
| Dates and stores | 13 + 14 + 13 creations in September, October and November | 40 tickets across 9 distinct stores. Multiple numeric representations of 101 count once. |
| Exact order filters | Store 101, Cooling, Repair, Open or In Progress | WO-1, WO-3, WO-5. Three records and zero completion in the selected export. |
| Mobile Excel detail | Store 101, Maya Reed, outstanding | WO-1, WO-2, WO-4, WO-5, verified by reading the downloaded workbook. |
| GPS observations | 9 one-hour stops, 9 one-hour trips of 10 miles, 4 stores | 9 arrivals, 9 qualifying at a 45-minute threshold, 5 returns, 540 store minutes, 540 travel minutes, 90 miles and 50% driving share |
| Current assignment comparison | 9 active assigned stores less 4 with qualifying evidence | Stores 105 through 109 have no recorded qualifying session. Coverage in this example is uncertain. |
| GPS selection | 3 arrivals at 101 + 2 at 103 | 5 visits, 2 stores, 3 returns and 300 store minutes. Excel summary and Excel/PDF detail checked. The period still has 540 travel minutes. |
| Concurrent GPS sessions | One person, two vehicles, two 60-minute observations overlapping by 30 minutes | 120 summed session minutes, 90 elapsed minutes and 90 minutes after removing overlapping evidence |
| Calendar boundaries | A 23:59:59 creation, a midnight creation, invalid dates and a clock change | Inclusive last day, next day excluded. 01:15 at UTC−04 to 01:45 at UTC−05 is 90 minutes. |
| Mixed area sizes | 21 of 34 eligible in one source plus 1 of 1 additional eligible in the other | 22 of 35, or 62.9%. The shared order counted once. A genuinely conflicting store assignment was excluded. |

## Findings and corrections

| Finding and cause | Operational effect and correction |
| --- | --- |
| Source status was classified by a substring match. The original build marked “Incomplete” and “Not completed” complete. | These labels inflated closure counts. The same bounded rules now run in the React import preview and PostgreSQL reports. Negated outcomes remain Other, cancelled orders stay cancelled and explicit reopenings are recognized. Existing stored history was left in place. |
| File comparison used every retained ticket as the previous export. | Absent orders could generate repeated removal events. The React importer compares adjacent files, distinguishes a returning order from a new one and checks explicit reopenings. An unknown status alone cannot prove reopening. |
| The prior work-order overview summarized all tracked orders while the explorer could show a narrower set. | The selected source, charts, percentage, rows and section downloads share a scope. Ordinary entry defaults to the latest file. Global search and **All tracked orders** include retained history. Absent rows carry last-known status only. |
| Numeric store padding and decimal suffixes survived some grouping and matching paths. Blank stores were grouped as a repeat cancellation location. | Equivalent explicit identifiers now match without merging arbitrary alphanumeric names. Blank store numbers remain visible for review and cannot create a repeat location. Equipment management resolves equivalent copies before detecting conflicts. Uncertain GPS matches stay unresolved. |
| The import and duration display inferred seconds from large values, and permissive parsing could accept negative or malformed durations. Mixed timestamp formats could drop valid dates. | Numeric minutes stay minutes. 13:00 remains 780 minutes. Explicit units are supported. Incomplete clocks and invalid values are flagged or unavailable. Compatible times can supply elapsed minutes. Historical raw inputs that were already discarded cannot be recovered from saved minutes. |
| A cached GPS session could omit a final stop exactly at midnight from a subsequent calculation. | The cache now checks the last event against the exclusive period end. A carried-in session adds no new arrival. An unknown duration cannot count toward qualification. |
| Store visit filters could leave summaries based on additional sessions. Recounting an already filtered list of returns could subtract the first visit twice. | Resolve sessions first, apply the requested filters, then aggregate and paginate. The matching overview and exports use the same evidence. Travel, coverage, schedule evidence and historical calendar totals retain their documented date and subject scope. A mileage-per-visit ratio is unavailable when the populations differ. |

A raw numeric work duration has no reliable unit indicator beyond the workbook convention. Supply explicit units when the file uses seconds or hours. Creation dates follow the source calendar. Age compares that date with the upload's UTC calendar date. It does not indicate elapsed service time. Upload changes are detection events. Multiple fields on one ticket can change in one upload.

## Authorization and management

The [management audit](../MANAGEMENT_ROLLUP_AUDIT.md) remains the reference for scope. The disposable hierarchy has two directors, four RSMs, eight ASMs and 480 stores. The hierarchy checks exercised account claims, same-name staff, reused local identifiers, inactive employees, archived history, transfers, area reports and denied access. A transfer moved regional inventories from 120 each to 119 and 121 while the director retained 240. The regional Excel check covered 120 stores.

| Account | Equipment closed / eligible | Rate |
| --- | --- | --- |
| RSM 11 | 3 / 20 | 15% |
| RSM 12 | 7 / 20 | 35% |
| Director 10 | 10 / 40 | 25% |
| RSM 21 | 11 / 20 | 55% |
| RSM 22 | 15 / 20 | 75% |
| Director 20 | 26 / 40 | 65% |

Only authorized, comparable equipment snapshots participate. Workbook organization and technician labels are reporting groups. Names do not grant access or establish unique employee identity. Work Order Analytics remains workspace-specific. Its source contains technician labels, so names alone cannot separate two people with the same label. The GPS comparison uses existing authorized area profiles and marks missing profiles. Employee and team downloads retain their existing redactions. No cross-workspace individual tracking was added.

## Experience and limitations

In the 390 × 900 baseline, equipment opened on setup and snapshot controls, work orders reached the first two figures near the bottom, and GPS opened on navigation and filters. The revised views show the key figures and exception text before scrolling. The [gallery](screenshots.md) includes desktop, laptop, tablet and touch layouts at 1440, 1180, 820 and 390 pixels, in both themes. Browser checks included page width, keyboard marker selection, removing a technician, changing dates, empty results, opening detail, restoring the previous selection and exporting from a phone viewport.

These were automated Chromium interactions and visual inspections. No independent human comprehension timing, physical-device test, production load measurement or live account audit was performed. The walkthrough blocked external tile requests. It tested marker interaction independently of the street tile provider. A missing observation never proves inactivity. The inventory comparison uses current assignments, which may have changed since a historical period. No operational claims are made from these fictional records.

Use calendar presets or custom dates for tickets and GPS. Equipment uses its source cycle and snapshot dates. Use exact comma-separated store numbers in Work Order Explorer and GPS, and add stores in the equipment register. Work orders support multiple technician labels. Equipment supports its existing technician and organizational scopes, and GPS supports individual, team and vehicle scopes. The modules do not invent missing city, asset, due-date or service fields. Unverified missing dates, conflicting assignments and unsupported comparisons remain explicit limitations.

## Reproduction

Start from the local recovery tag `checkpoint/analytics-20261228-01cd018` at `01cd0186821c291c57b62ec22534a85655322986` for the previous application. The local and remote development refs matched before work began. Tests used independently built Vite clients, disposable PostgreSQL 16 clusters on private sockets, temporary loopback servers, synthetic accounts and no live database URL. The test fixtures apply their normal schema setup inside those disposable databases. The application requires no new migration or dependency.

Build the React client with the locked dependencies. Use the repository's disposable PostgreSQL and Playwright environment with `FIELD_PLANNER_DISPOSABLE_POSTGRES=1` and `FIELD_PLANNER_BROWSER_DIST` pointing to the resulting `prototype/dist`. Run `python3 -m pytest -q tests/test_analytics_suite.py`. Set `ANALYTICS_SHOTS` to a temporary directory to collect the revised viewports. Use `FIELD_PLANNER_GPS_SCALE=1` for the optional synthetic multimonth GPS fixture.

## Regression results

The original application passed 71 targeted tests with one private file skipped. A new independent status check then reproduced the false completions on the original build. The corrected build passed that case. The following counts group the development checks by purpose and count repeat runs once. They cover selected workflows across incremental builds.

| Test group | Passed |
| --- | ---: |
| New analytics calculations, GPS API, management hierarchy and work order API, including managed equipment | 54 |
| GPS calculations and storage, including the scale fixture, and section downloads | 39 |
| Additional equipment API cases | 25 |
| Equipment reporting and help parity | 20 |
| Hybrid navigation and access boundaries | 10 |
| Existing GPS, equipment, work order and section browser workflows | 16 |
| New analytics walkthrough, nested management browser, large export and lesson playback | 4 |
| Carryover review, reconciliation, contextual help and written guides in Chromium | 4 |
| **Total** | **172** |

Five checks require private inputs that were unavailable in this isolated run. Three use the reference equipment XLSM and two use an owner GPS Daily Report. The test workbooks and GPS files were synthetic. No private files were retrieved. A long run stopped after the storage and section checks. All 25 equipment API cases subsequently passed in two groups. The React production build and SQL safety check passed. This was a targeted regression run and did not cover every workflow in the application.

The large work order check read the identifiers in both Excel parts for 125,001 records. A separate equipment section test read 100,002 rows. The GPS scale case covered 90 days, 12 vehicles, 450 stores, 4,320 trips and 43,200 reported miles. These checks establish handling of the test volumes. They do not measure production throughput.

## Training and delivery

Lessons 20–22 and 30–32 were recorded again against the development application with practice data. They retain the library's voice, captions, chapter controls and posters. Review included decoded frames, narration alignment and desktop and emulated phone playback. The six lessons contain 407 caption intervals. The [catalog](../training-accuracy.md) check covered all 46 recordings, 191 chapters and 2,385 captions. The written guides and contextual explanations now describe the scope of the metrics. The promotional film still shows the earlier layout. Its sampled demonstrations remain accurate for the features shown, so it was retained.

The delivery target is the development branch only. The source changes include an optional comparison hook in the shared work order importer. Its legacy default is unchanged. No live database, production deployment, main branch update, scheduling rule change or new permission is part of this release.
