# Schedule, weather and staffing evidence

A replacement PMT can now take over a partly finished territory in the tested March scenario. Managers still need to review the current release before judging the amount of unfinished work. In January 2029 the Ohio projection showed 12 active assigned PMT stores without any completion on a current schedule. Those same schedules still contained **340 unfinished visits** across several releases, plus a record of **two previously unscheduled responsibilities**. An earlier completion can cover a store in the projection while later work at that store remains open.

## Reproduce the separate Ohio controls

Run from the repository root as an ordinary user with the application and API Python dependencies, pytest, PostgreSQL and its command-line tools on PATH. Use the same Linux test environment as the national replay. Both commands create a new private Unix-socket cluster under `/tmp`, block external socket connections in the process and stop the server on exit. They leave the private directory printed at startup available for inspection. Never point these tests at an existing application database. Keep Python assertions enabled.

```sh
python3 -m scripts.enterprise.disruptions
python3 -m scripts.enterprise.disruptions --lifecycle
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -qs \
    tests/test_enterprise_schedules.py tests/test_enterprise_weather.py \
    tests/test_react_api_postgres.py::test_pmt_rebuild_balance \
    tests/test_react_api_postgres.py::test_rebuild_evidence_guards \
    tests/test_react_api_postgres.py::test_publish_new_pmt_cycle_preserves_overlapping_schedule_history \
    tests/test_react_api_postgres.py::test_combined_schedule_lists_services_and_filters_owner \
    tests/test_section_schedules.py::test_agenda_scope_and_complete_register
```

The first command exercises a crew disruption after two months of service. The second replays January 2027 through December 2028 on one continuous database, then opens January 2029. These are independent Ohio controls. **Do not add their totals to the national run.** Both use seed 20270101, one area, 500 stores, 13 PMTs, four two-person BET teams and five Calibration technicians. The controlled area has no store growth. The national driver uses the same schedule workflows with varying completion rates, personnel changes, cross-area transfers and growth.

## What happened over two years

| Ohio service | Published plans | Stops scheduled | Completion records | Still scheduled at close | Distinct stores with a completion |
|---|---:|---:|---:|---:|---:|
| PMT | 5 | 1,970 | 1,630 | 340 | 488 |
| BET | 8 | 500 | 387 | 113 | 387 |
| Calibration | 10 | 1,000 | 808 | 192 | 414 |

The checked service workflows previewed and confirmed each plan. The replay established expected employee or team and store pairs before each draft. It checked that the preview plus unscheduled records matched the release exactly, that capacity was respected and that a new transaction returned the same owners, stores, dates and sequence numbers after publication. The national driver additionally compares ownership and assignments to the generated directory and change ledger. This does not independently prove that every permissible route is efficient.

PMT used half-year releases, monthly limits of seven or eight depending on area, and either monthly lists or dated visits with a daily limit of two. The Ohio control reserved one PMT for March and used a separate release of ten of that person's 38 assigned stores. Eight fit the schedule. Six were marked complete through the reviewed change workflow, two stayed scheduled and two were verified on the unscheduled list. That yields **60% of released work** and **75% of scheduled work** completed. Four released responsibilities remained. The other 28 assigned stores were outside that release. These are independently calculated percentages from distinct responsibilities. No separate equipment proof was supplied for those six visits. The product does not present every one of these measures together.

For most visits the simulation selected a deterministic subset of current assigned work at month end and applied the existing service status function. The Ohio completion setting was 0.8, with full PMT completion in January and February 2027 to establish a controlled replacement case. Actual completion counts vary. The replay excluded inactive stores, inactive individual assignees, inactive teams, teams without active staff, superseded assignments and unpublished plans. It checked the committed identifiers in a new transaction. Recorded completion is a separate measure from physical maintenance evidence, GPS activity or personal site visits. An open item alone does not establish missed work. It takes an applicable deadline and current evidence to establish overdue status.

BET manual and automatic planners exclude stores with earlier BET Scheduled or Completed records regardless of year. The Ohio test scheduled alternate stores manually in 2027 and the rest automatically in 2028. This demonstrates a single two-year wave. Annual repeat coverage requires a business decision about eligible service intervals and protective history checks. Sixteen sampled power washing completions went through BET Service Tracker with duplicate submissions rejected. Calibration covered each technician's 100 assigned stores annually with weekday preferences and home-based routing. Those workloads are scenario inputs.

Five confirmed schedule revisions included the March PMT replacement, two February BET snow delays and two February Calibration call-offs. At each of four half-year boundaries through January 2029, a controlled cancelled-work-order file had two distinct PM responsibilities and one duplicate row. The importer identified the duplicate and the repeated upload. Managers reviewed two decisions per batch, retaining one open item for routing priority and excluding one incorrect source status. The replay verified four opens and four exclusions with their originating periods. It did not certify automatic closure of carryover after a later service, or treat every uncompleted stop as approved carryover.

## Confirmed defects and corrections

| Issue and impact | Reproduction and cause | Correction and evidence |
|---|---|---|
| High · PMT replacement blocked | After 16 completions, deactivate the original employee and transfer all 38 stores. Rebuild starting in March. The prior preview tried to schedule completed work again and then blocked confirmation on the overlap. | React excludes earlier completions in the selected run when no active stop remains for that store. It identifies predecessor completions separately. The preview and applied result agreed on 22 transfers, no creations and no overflow. The old 16 and the other workers' rows retained their identities, statuses, dates and sequence. The application preserved a snapshot. The automated PostgreSQL replacement case, overlap and evidence guards and the Ohio replay exercise this path. |
| High · Service projection understated uncovered stores | With three active assigned stores, one both completed and scheduled, one scheduled only and one uncovered, the calculation subtracted two sets independently. It reported zero uncovered. Unassigned and inactive stores could also affect coverage. | The React service projection and section workbook now count coverage per active assigned store using current schedules. Planned visits use the same status rules as the current finish date. The leap-day API and workbook fixture reports one uncovered store with cancelled, draft, inactive and unassigned records present. The Ohio replay independently compared Python sets to all 75 monthly service API results, including 19 with overlapping completed and upcoming sets. |
| High · Wrong-state forecast | Request Columbus, Ohio with only Columbus, Georgia in the lookup response. The fallback selected the first US match and attempted a forecast for the wrong state. | React checks the selected state before using team coordinates for forecasts or the BET nearby area. The offline regression observed no forecast call and a visible lookup issue. No live provider was tested. |
| High · BET resume reported a partial save as complete | A 200-stop paused schedule was resumed on December 30, 2027 with Mondays only and one visit per day. The response reported 200 visits moved. The scheduler exhausted its date list after 148 visits and left 52 before the resume date. | React now checks all remaining work against the available dates before changing any stops. The capacity test verifies a clear rejection, every row unchanged, the plan still paused and a successful retry at two visits per day. |
| Moderate · PMT publication cost | Monthly-only release, 500 stops, 13 technicians, January through June 2028. Duplicate checks, backlog lookups and flushes repeated per stop. | Under the existing React workspace publication lock, the service now reads occupied keys and pending backlog in batches and checks additions as it writes. It retains existing checks outside that lock. A PostgreSQL test requires 500 unique stores after commit and fewer than 250 SQL executions. |

The publication benchmark counted SQLAlchemy cursor executions during confirmation, excluding the first preview. The baseline recorded 1,599 calls and 10.71 seconds. Two corrected runs recorded 102 calls each and 2.67 and 2.29 seconds. These are individual local observations under variable host contention. They do not establish percentile latency or production capacity. No schema changes were needed. Shared helpers keep their previous defaults for Streamlit. React explicitly selects the corrected paths.

## Browser evidence for the replacement

The automated desktop walkthrough used 1440 × 900 Chromium with external requests blocked and the browser date fixed at March 1, 2027. It used the same prepared territory in both builds, beginning on the PMT scheduler after sign-in. Five interactions opened **Advanced tools**, **Manage published routes**, **Rebuild / Balance**, selected Riley North and requested **Preview rebuild**. The effective month was already March. Three additional interactions opened the route, confirmed the changes and applied the rebuild. A route marker and the successful response were verified. This removed a blocker without reducing the clicks to preview.

| Earlier preview | Corrected preview |
|---|---|
| [![Earlier preview proposes 32 stops and six backlog entries](enterprise/pmt-before.png)](enterprise/pmt-before.png) | [![Corrected preview proposes 22 stops and identifies 16 earlier completions](enterprise/pmt-after.png)](enterprise/pmt-after.png) |

The original preview took 6.00 seconds and the corrected preview took 5.02 seconds in single observations. Both warrant further latency testing. This was an automated walkthrough. No independent human usability study or native Outlook rendering was performed.

The [daily guide](everyday-field-planner.md) covers the two separate actions, territory reassignment and schedule repair, and explains the projection's historical scope. Existing instruction to preserve completed visits remains valid. The [weather guide](snow-plow-watch.md) explains team location issues. These corrections did not require a new recording.

## Crew disruption and offline weather

The separate outage case posted overlapping call-offs for both members of a BET crew. The March 1–4 impact list agreed with all four shared stops identified independently in the saved schedule. An early return reduced the first absence to two days. Retrying the stale edit returned 409. Approved PTO crossing December 31 and February 29 was split correctly across months and years. Denied PTO did not inflate approved time. The attendance actions left all 1,212 schedule rows unchanged.

If a BET plan cannot fit the selected workdays and daily limit through December of the third year after the resume year, it remains paused. Review achievable capacity with the crew, then change workdays, the daily limit or the resume date before retrying.

The manager then paused the BET schedule, resumed 42 visits at two per day, and pulled a stop forward from March 8 to March 3 after the early return. A second pause and an obsolete adjustment confirmation were rejected. Preview and rejected confirmation left the planned stops unchanged. All 1,170 rows outside the affected set survived the confirmed revision unchanged.

Synthetic city and daily forecast responses produced three severe-weather watches for Mentor, Akron and Columbus. Canton was unavailable. The leap-day filter and workbook agreed on three heavy-snow rows. The ASM's managed-scope request was denied. A separate streamed 24-hour forecast used fabricated grid periods for all 500 stores. The first threshold crossing and peak accumulation were checked on February 29, 2028 in Ohio. Mentor had 99 red rows at five inches, Cleveland 66 orange at three inches and Akron 57 yellow at two inches. The other 278 had no alert. Live geocoding, weather availability and forecast accuracy remain unverified.

## Communications and remaining checks

The Ohio replay decoded 22 unsent MIME drafts, counted 42 PNG attachments and checked 14 Excel and 14 PDF files, including revised plans. Checks covered the alphabetical selector, person and store identities, saved order, address and release dates in the source data, full or filtered plain-text order, the presence of an HTML alternative, blank recipients and the unsent flag. It checked PNG signatures and PDF structure. Workbook store numbers were read back and reconciled. The PMT Manage Plan workbook lists the active route, while a saved-run email can include completed stops. The two outputs therefore have different scopes.

Outstanding checks include full PDF text and map geometry across the large sample, annual BET recurrence, percentage presentation for mixed releases, attendance-aware rescheduling across territories, preservation of individual BET participation after roster changes, interrupted confirmations and complete evidence-based resolution of every outstanding responsibility. No road-network route estimates or productivity conclusions follow from the schedule counts.
