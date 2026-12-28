# Forms at national scale

The local reproduction uses the original turnover simulation’s organization, new Forms services and the enterprise resource guard. It runs on a socket-only PostgreSQL test cluster with fictional records. Set both `FIELD_PLANNER_DISPOSABLE_POSTGRES=1` and `FIELD_PLANNER_FORMS_SCALE=1` for `python3 -m pytest -sq tests/test_forms_scale.py` on Linux with the application and test dependencies, PostgreSQL utilities on PATH and hosted database variables unset. The fixture refuses a simultaneous external test URL. The ordinary focused reporting checks are in `tests/test_forms_reports.py`.

## Independent checks

* A top-level Manager, three director-level Managers and four regional Managers oversee 30 workspaces. The simulation creates 500 active stores and 26 technicians in each area, totaling 15,000 and 780 respectively. Two restricted coordinator identities and a separate technician association exercise directory scoping. Employee rows do not automatically create sign-ins.
* The top manager's published form generated 15,000 responsibilities for 30 ASMs. The test derives each expected owner independently from the store number. There were no conflicts or missing stores. A second preview identified all 15,000 duplicates. The issue step verifies the dated preview and issues batches of up to 1,000 rows in one transaction. An earlier row-by-row database driver execution took 7,676 ms. Set-based batches completed in 1,822 ms under parallel load and 814 ms in the final run. Machine activity differed between runs.
* Store numbers divisible by three remained open. The ledger therefore expected 10,000 completed responsibilities and 5,000 open. An additional 90,000 unassigned submissions on version 2 raised the count to 100,000 attempts. Completion stayed at 10,000 / 15,000, displayed as **66.7%**. Totals were also checked against subsets of 4,000, 7,500 and 15,000 stores derived from the hierarchy. Regional scopes excluded unassigned responses. These response records were seeded directly for read testing. The writes below were measured separately.
* A monthly series for 30 accounts produced 720 individual obligations over January 2027–December 2028, including February 29, 2028. Completing all January 2027 obligations left all 30 February obligations outstanding. This is a fixed membership snapshot. The study simulated a new owner for store 10002, a disabled technician association, a replacement and an ASM reporting-line change. A fresh assignment for that store went to the new owner. The existing obligation, original reporting labels and old technician assignment remained in the ledger. An operator must explicitly reassign eligible open responsibilities.
* The smaller report fixture independently checked 2 of 5 obligations complete despite four attempts, a draft and a repeat attempt. It covered aggregate-only restrictions, scope boundaries, a selection filter, hidden-question denominators, literal Excel strings, repeated photo references, long prompt wrapping and authorized map points.

## Measured service times

These are individual local observations on a virtualized Intel i7-1065G7 with eight logical processors and about 7.6 GiB of guest memory. SQL calls count SQLAlchemy execution events, including each batch as one call. Concurrent tests and other machine activity influenced measurements. The results exclude HTTP, authentication, external networking and real device rendering. They do not estimate hosted capacity.

### Final run

The final national fixture at 52c409c **passed in 62.38 seconds** including setup and teardown. The application regression shards had finished. The table records one observation per operation, with milliseconds rounded to one decimal.

| Service operation | Milliseconds | SQL calls |
|---|---:|---:|
| Preview all stores | 226.8 | 32 |
| Issue responsibilities | 813.7 | 47 |
| Seed 100,000 synthetic responses | 2,462.4 | 1 |
| ASM Forms library | 11.5 | 4 |
| Owner Forms library | 168.3 | 4 |
| Regional summary, 4,000 assigned | 97.5 | 6 |
| Director summary, 7,500 assigned | 129.4 | 6 |
| Entire assigned hierarchy | 152.8 | 6 |
| Owner summary, groups and first 25 records | 695.0 | 8 |
| Owner summary panel without records | 490.8 | 6 |
| Page 100, 25 records | 139.9 | 3 |
| Consolidated workbook | 27,251.8 | 8 |

The owner report covered 100,000 submitted attempts and 5,000 outstanding assignments across two versions. The workbook passed a ZIP integrity check and measured 6,070,026 bytes. The study did not inspect every exported cell. Smaller independently checked workbooks cover specific row contents. Machine CPU was 20.8% busy during export. The final resource sample showed 448 MiB of resident test process memory, 5,591 MiB of available system memory, five database connections, zero lock waits and a 153 MiB database. These are point samples and do not establish peak usage.

Each row below used eight concurrent contexts at the collection service, independent respondents and a separate form. Each question after the first depended on Yes to the preceding one. Every answer followed that path. The timings include the transaction and exclude uploads. Only one wave per operation and question count was measured.

| Questions | Open median / max ms | Save median / max ms | Submit median / max ms |
|---:|---:|---:|---:|
| 5 | 24.76 / 27.11 | 23.10 / 24.52 | 20.22 / 25.79 |
| 25 | 21.85 / 25.29 | 21.61 / 23.95 | 22.92 / 25.66 |
| 100 | 24.06 / 27.96 | 27.59 / 31.29 | 29.44 / 33.34 |
| 200 | 28.04 / 35.54 | 37.71 / 40.17 | 40.17 / 43.36 |

Eight opens or saves used 48 database executions. Eight submissions used 56. The 100,000-row population contains small five-question responses. The 200-question test was a separate concurrent wave.

### Earlier runs and limits

The first run before batching and panel-specific reads passed in 111.94 seconds. It measured 2,152 ms for the combined national report and 54,495 ms for Excel at 44.6% machine CPU busy. A follow-up run while other suites were active measured 1,859 ms for the combined report and 102,226 ms for the workbook at 84.7% CPU busy. Its enterprise guard stopped the run after the workbook and before concurrent writes, at about 187 seconds. The guard checks memory, resident process size, disk space and connections. Its message did not specify which threshold was crossed. No safeguard was relaxed. The complete final replay above passed after other workloads ended.

The three runs do not isolate the performance effect of code changes from other activity. A large workbook can occupy a request for more than a minute. Test proxy timeouts and consider queued delivery for large installations. These observations cannot establish production capacity, percentile bounds or behavior under sustained traffic. The [recorded service output](national-metrics.txt) includes SQL calls and concurrent observations. [Browser timings](builder-checks.md) cover authoring separately.

## Reading the reports

* A completed responsibility is credited once even if the person made several attempts. Drafts do not add submitted attempts. Completion is for matching records. Filtering by submission date, score or answer narrows the set to submitted attempts, so use the period and group filters for assignment compliance.
* A choice bar divides selections by applicable submissions on that version. A multiple-choice response may contribute to multiple bars. An explicit Not Applicable remains a visible choice. Numeric means include zero and omit blanks. Pending manual grades are excluded from average scores and failed counts. A score average counts each graded attempt.
* A regional grant follows the current reporting tree but matches frozen assignment areas. Aggregate-only grants omit person/area breakdowns, free-text answers, map points, individual records and their filters. Very small samples can still be recognizable. No statistical disclosure threshold or anonymity guarantee is applied. A separate export grant is required.
* Record pages hold 25 rows. Trends show up to 24 months with submissions. Group lists and summary exports show the first 500 groups and maps cap results at 20,000 assigned records with coordinates. Geographic points reflect the snapshot when assigned. Grouping by a shared display name can combine individuals with the same name. Use distinct responsibility counts for compliance. Answer text and repeated items are available in each authorized submission. Evidence is referenced by file ID and accessible through the authenticated application. Attachments are not embedded in workbooks or PDFs.
* [Example inspection PDF](examples/Inspection.pdf) and [workbook](examples/Inspection.xlsx) show four fictional HVAC units. [Quarterly PDF](examples/Quarter.pdf) and [workbook](examples/Quarter.xlsx) show six completed inspections out of eight assignments. The reports were generated against a smaller disposable fixture. [Inspection PDF](screens/Inspection-pdf-1.png) and [summary PDF](screens/Quarter-pdf-1.png) previews were rendered with PDFium and visually checked. [Inspection workbook](screens/Inspection-workbook.png) and [summary workbook](screens/Quarter-workbook.png) previews use cell values and styles from openpyxl. They are approximate worksheet renders. Native desktop Excel print layout and rendering remain unverified.
