# Reporting and directory checks for the national pilot

## What the simulation tests

[Monthly reporting replay](../scripts/enterprise/analytics.py) runs in the existing in-process API and checks the database identity and private socket. It samples assigned stores and technicians from the supplied synthetic area, prioritizing stores with scheduled PMT visits that month. That directory is an input to the reporting exercise. The national ownership ledger separately checks its correctness. Source labels follow the simulated management tree. The ASM imports the two Excel files. An authorized Manager handles GPS. No private files or third-party providers are needed.

The generator creates expected results **before** sending a file. Each store contributes two equipment jobs. Closed Complete, Accepted and Work In Progress form the denominator. Cancelled and Unverified stay outside it. The source deliberately varies which stores have some open work. An exact duplicate tests deduplication. The checks compare the database rows, selected dashboard snapshot, register size, open stores and technician subtotals. This is a sample of equipment evidence. A closed order alone cannot establish completed store maintenance.

Each monthly ticket cohort contains completed, open, in-progress, cancelled and explicitly negative outcomes. A recurring annual ticket changes status and technician, disappears and returns. A separate test tracks those events across files. The work-order checks compare the latest upload with expected ticket IDs and statuses. Creation date determines the reporting window. Retained tickets reflect their last observation. Today’s status for orders created in an earlier month does not reconstruct a historical month-end backlog.

The Daily Report CSV uses Eastern source clocks and measured intervals. Vehicles make up to three trips per observed day. A 45-minute visit qualifies under the configured ten-minute threshold. A seven-minute visit does not. Overnight stops, returns, duplicate records and a bad latitude are deliberate. Only partial coverage is declared. Recorded visits, time and miles have no bearing on completion or employee productivity. Repeated uploads test three different protections. Equipment returns the original snapshot, a stale ticket confirmation is rejected, and the GPS preview identifies the retained file.

## Reproduction

Use the repository's PostgreSQL and Python test dependencies including openpyxl, httpx2 and pypdf. Run from the repository root with PostgreSQL tools on PATH and no external database URL. Do not run Python with assertions disabled. The tests start a separate temporary socket-only cluster and remove it on teardown.

```sh
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 FIELD_PLANNER_ANALYTICS_LIFECYCLE=1 \
  python3 -m pytest -q -s tests/test_enterprise_analytics.py tests/test_enterprise_roster.py
FIELD_PLANNER_MAPPING_SCALE=1 python3 -m pytest -q -s \
  tests/test_enterprise_roster.py::test_repeated_column_scoring_matches_original
```

Without the lifecycle switch the first command checks a single month. The independent test fixture supplies a 500-store directory and 13 PMTs, plus the PostgreSQL suite's existing historical controls. The monthly XLSX and CSV imports use the same preview and confirmation endpoints as React. Reporting periods use the simulated calendar. Audit timestamps and elapsed timings use the host clock. A failed test is replayed from the beginning in a fresh fixture. These counts describe an additional single-area exercise and must be kept separate from the national run.

## Findings

| Impact | Reproduction and cause | Correction and regression |
|---|---|---|
| High · employee directory | A 26-person roster with **Region memo** set to “Trial” matched Team at 55% because letters alone qualified. Applying the import created an unwanted Other team. An overwrite could change existing assignments. | React requires header evidence or manual selection for team, full name and employee number. The test imports two people with the same name and distinct numbers, explicitly maps the custom team, then reimports without it. The original memberships survive. Saved formats still need review. |
| High · work orders | “Has not been completed” and “Has not yet been closed” produced false completions. “Not been cancelled” produced a false cancellation. The negation pattern missed the auxiliary verb. | Preview and PostgreSQL register logic now classify those labels as Other. The four-ticket control includes one genuine closure. |
| Medium · work orders | The date parser filled “Feb 2028” and “02/2028” with day one, creating false dates. | Those incomplete dates stay undated on import. Both complete February 29 records remain in scope, including the last second of the day. Previously inferred dates cannot be recovered without the original files. |
| High · GPS | The 60-trip November 2027 file lost a valid 23:30–00:15 visit because the parser checked the departure against midnight on the previous UTC offset. The same failure occurred on March 12 and November 5 of 2028. | The importer retries the next date when measured duration supports rollover. Tests cover overnight travel and dwell, and reject an inconsistent duration. Existing rejected rows require review of the original source. |
| Medium · workbook speed | Repeated header detection cleaned the same cells for every possible destination field. | React reuses the first 100 nonblank strings per column within each scoring pass. Tests compare sheet scores, candidates, warnings, detected headers and mappings. No sample is shared across files or users. |

[Mapping guidance](workbook-mapping-storage.md) and [reporting guidance](analytics/README.md) cover custom headers, source dates and clocks. No new controls, roles or migration are required. The corrections leave the ordinary training workflows intact. No video was rerecorded for these changes.

## Results from the separate 500-store control

All 24 consecutive reporting months passed in one PostgreSQL database after replay from January 2027. The smaller 8-trip control had missed the November rollover. Increasing to 60 trips exposed it. The final run used the larger sample throughout. A January 2029 opening query found zero tickets created from January 1 onward. No 2029 upload was synthesized in this control.

| Check | Observed and reconciled |
|---|---|
| Equipment | 24 snapshots, 4,608 distinct orders across 96 sampled stores per month. Summed over the independent monthly cohorts, 1,978 closed of 3,290 eligible, 1,312 open and 1,318 excluded. The manager's period ratio matched each month. |
| Ticket source | 1,170 ticket observations across 1,154 new IDs. Six explicit reopenings, six returns to the file and seven removals for the two yearly recurring IDs. The seventh removal occurred at the year change. There was one unrelated older fixture order. |
| GPS | 1,440 distinct trips, 2,880 travel and stop events. 1,080 qualifying arrivals. The parser identified 24 duplicate rows and 24 invalid latitudes. All three problematic local dates contributed valid overnight observations after correction. |
| Periods | Monthly totals plus February 2028, Q4 2027, both annual windows and the combined two-year range. Each full year had 577 created tickets and 720 recorded visits. |
| Files | At months 1, 7, 13, 19 and 24, decoded 15 Excel and 15 PDF exports across the three modules. Verified response counts, Excel row counts, equipment and ticket keys, and a representative GPS store number in both formats. |
| Limits | Synthetic inputs cover one Eastern time zone and sample four repeat GPS destinations. A manager handled GPS uploads. The ASM source download was denied. The exercise does not establish complete fleet coverage, provider behavior, BET team attribution, or a national productivity metric. |

### Timing under concurrent local development load

The desktop was also running unrelated checks. Times include workbook preparation, review, confirmation and the intentional retry. They are grouped elapsed times, independent of simulated dates. An outlier cannot be attributed to historical volume alone.

| Group of operations | Samples | Median seconds | Nearest-rank p95 seconds |
|---|---:|---:|---:|
| Equipment upload and duplicate confirmation | 24 | 0.97 | 2.27 |
| Work-order upload and stale confirmation | 24 | 2.22 | 3.08 |
| GPS preferences, upload and duplicate preview | 24 | 0.72 | 1.26 |
| Equipment summary and drill-down, latest tickets, GPS overview together | 24 | 2.19 | 4.10 |
| Six file generations plus decoding and checks | 5 | 13.47 | Too few samples |

The work-order importer still reads prior tracked rows, archives undo state and updates absent records. A focused history benchmark is needed to separate the time spent on each before changing retention or update semantics. Each desktop run reported existing Python UTC deprecation warnings. None of the timing results predicts hosting capacity.

### Column detection timing

The comparison scans the same generated Excel data in one process, alternating the original and optimized sampling paths in the order original, optimized, optimized, original. Both use the same header scoring rules. Times are for detection only, excluding database writes and service assignment. The sample is small. Reported pairs are separate observed durations in seconds.

| Sheet | Original wall | Reuse wall | Original process CPU | Reuse process CPU |
|---|---|---|---|---|
| 26 employees, 8 columns | 8.801, 8.530 | 1.338, 1.259 | 8.018, 7.955 | 1.149, 1.148 |
| 500 stores, 12 columns | 31.089, 33.890 | 8.353, 9.027 | 23.163, 18.661 | 5.431, 5.466 |

The underlying match scores and recommendations were identical on both sheets before applying the separate React identity and team guard. Working with a 500-store workbook still warrants an explicit in-progress state. A saved and reviewed format can reduce the manager's manual selections.

## Regression coverage

Across these incremental checks, **110 distinct tests passed** and two private GPS cases were skipped. The analytics, GPS and work-order selection passed 91 cases including the synthetic scale run and the two-part Excel check of 125,001 IDs. The other 19 distinct cases were six new controls, five import safety regressions and eight directory checks. Repeated cases are counted once. These totals may overlap other project suites.

Nine browser checks initially timed out against an old distribution. All nine passed against the newly built React client. Chromium checks included 390, 820, 1180 and 1440 pixel analytics views, workbook mapping and downloaded IDs. The isolated source copy intentionally omitted the original store directory. One bundled-download test first returned HTTP 404, then passed using a fictional one-row CSV in the temporary test folder. This verifies delivery, update modes and replacement safeguards. It makes no claim about the original directory contents.
