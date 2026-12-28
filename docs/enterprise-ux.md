# Manager and field browser assessment

On the 15,000-store fixture, the ASM could find an exact store, reach the absence and hiring forms, and open schedule reconciliation. Managers could compare areas, inspect the map and download a report. The strongest limitation was the time to obtain management reports. The second was the need to combine separate screens to understand why work remains open. These are automated Chromium observations on a shared computer. No independent human test, native phone or Outlook study took place.

## Keeping a validated file through a settings change

On the 390-pixel phone layout an ASM validated a one-row schedule reference, then saved reporting settings. Previously the refreshed results replaced the entire reference form. The file selection disappeared before confirmation. Reopening the panel, selecting the reference type, choosing the file and validating again were avoidable steps.

| Immediately after saving settings, before the correction | After the correction |
|---|---|
| ![Only the collapsed references heading remains](enterprise-ux/reference-before.png) | ![Schedule reference plan.csv still shows the row for store 101 and the confirmation button](enterprise-ux/reference-after.png) |

The [Chromium regression](../tests/browser/reporting_drafts.cjs) now checks the open panel, selected type, file name, validation text, explicit confirmation and clearing of the saved file. The form lives just above the report upload form and remains specific to the selected workspace and snapshot. Reloading the entire browser page can still discard an unsaved draft.

## Returning to a comparison

**Corrected, medium impact.** In Manager Tools, choose **Find an area**, enter Field ASM01, select **Most unfinished** and **PMT progress**, open **Map all stores**, then choose **Back to comparison**. The three choices used to disappear. A manager seeing all eight areas again could reasonably mistake the broader list for the prior selection.

| Before | After |
| --- | --- |
| [![Comparison reset after the map](enterprise-ux/before.png)](enterprise-ux/before.png) | [![The selected area and PMT columns remain after returning](enterprise-ux/after.png)](enterprise-ux/after.png) |

The comparison component owned the filters, so opening the map discarded them. Its parent now keeps the selection and page for the current comparison only. After a scope change the new manager opens with default controls. Nothing is saved to shared storage. The map continues to include all authorized areas as its label promises. A search on the comparison filters its rankings and table only.

The RSM used the same 4,000 stores and 1440 × 900 viewport in both captures. Returning with the selection intact took six actions including the search shortcut, one text entry, two selections, opening the map and returning. Recovering the same view previously required three further entries, even if the user could find the controls without a shortcut. Counts exclude scrolling, typing individual letters and signing in. The regression in `tests/browser/managed_dashboard.cjs` first failed on the blank area search. It then passed with checks for all three choices and a reset on manager change. The separate nested-manager exercise also passed. Lessons 25 and 34 cover the same area comparison and report paths. No controls or access rules changed.

## Reading a zero carryover count

**Corrected, medium impact.** On the mature first replay, RSM01's four areas showed “0 carryover” while ASM01 had four prior-cycle records marked Open Carryover and four excluded. A manager could reasonably assume there were no cancelled orders to review. The original label omitted the source. The count covers schedule backlog entries marked Carryover, Not Completed or Skipped across cycles. Prior-cycle cancellation reviews have their own records.

| Before | After expanding the explanation |
| --- | --- |
| [![Unqualified carryover and completion labels](enterprise-ux/backlog-before.png)](enterprise-ux/backlog-before.png) | [![Schedule backlog identified and cancellation reviews explained](enterprise-ux/backlog-after.png)](enterprise-ux/backlog-after.png) |

Both captures use the same 390 × 844 viewport, December 27, 2028 reporting date and 2,119-store scope. We also checked 1440 × 900. In each case the PMT panel showed 78 of 104 scheduled stops completed (75%) and zero carryover in the schedule backlog. The percentage and backlog now identify their sources directly. **How to read PMT counts** opens in one action and points to the separate cancellation review. The comparison table also names the backlog. The historical coverage panel explains that earlier months use the current reporting structure. No new metrics, data requests or permissions were added.

The regression in `tests/browser/managed_dashboard.cjs` first failed on the old completion label. It passed after the change, including keyboard expansion and collapse, the comparison heading and the historical scope explanation. The existing coverage calculation test also passed.

The [daily guide](everyday-field-planner.md#read-pmt-totals-in-manager-tools) connects the clarified labels with the existing Excel report heading. Lessons 11, 25 and 34 still describe the same review and comparison controls. The original browser timings below predate this wording change.

## Measured workflows

The initial directory snapshot had 500 stores and 26 technicians per area. Every route in the table used the local React bundle, Starlette API and real PostgreSQL. Manager accounts follow the reporting tree. The row labeled VP is a Manager at the top. Initial manager PMT totals were zero before publication. The harness reconciled active store and employee totals and current PMT counts to independent queries. It summed the values of rendered clusters and individual Leaflet markers. External tiles were blocked, and the interface reported the unavailable basemap.

The following samples use the optimized report builder. Values are wall-clock milliseconds rounded after two animation frames. Each row is one fresh browser context, including an initial unauthenticated session check. The first row pays additional startup costs. The machine also ran other local jobs. These observations cannot establish percentiles or hosted performance.

| View and viewport | Stores | Staff | Initial sign-in page | Submit to totals | Refresh | Map ready | Report navigation and preview | Excel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ASM laptop, 1366 × 768 | 500 | 26 | 1,259 | 1,766 | — | — | — | — |
| ASM phone, dark, 390 × 844 | 500 | 26 | 563 | 1,743 | — | — | — | — |
| RSM tablet, dark, 820 × 1180 | 4,000 | 208 | 550 | 1,751 | 662 | 1,092 | — | — |
| Director, 1440 × 900 | 7,500 | 390 | 457 | 2,204 | 753 | 1,239 | 2,998 | 1,963 |
| VP, 1440 × 900 | 15,000 | 780 | 244 | 2,058 | 2,238 | 3,045 | 6,446 | 3,961 |

On the same initial inventory before the report correction, the director's preview and Excel download took 20,574 and 12,098 ms. The VP's took 18,632 and 11,195 ms. Both rounds produced matching four-field Excel summaries. Other operations also varied substantially between rounds. For example, the director's map took 4,938 ms on the first run. Use controlled backend measurements to evaluate the correction in isolation. Even the later VP preview exceeded five seconds.

| ASM task | Inputs and transitions measured | Laptop ms | Phone ms |
| --- | --- | ---: | ---: |
| Open directory | One **Browse stores** click to first populated row | 843 | 320 |
| Find a store | One five-digit number to the matching result. Enter then focused the results heading. | 631 | 354 |
| Begin absence | Ctrl+K, type time off, choose task, one page transition | 1,899 | 805 |
| Begin hire | Ctrl+K, type add employee, choose task, one page transition | 1,954 | 1,341 |
| Review changes | Ctrl+K, type reconciliation, choose page, one transition | 1,336 | 1,625 |

The search measurements end when the named form or control is visible. They do not time a complete hire, repair or absence submission. The phone simulation included a keyboard shortcut, so these timings exclude typing on a touch keyboard. The dashboard's **Record absence** also opens the form directly. A separate departure test edited an employee, opened PMT redistribution, selected a receiver mode and effective date, confirmed store changes, applied reassignment, followed **Review Schedule Changes** and scanned remaining work. The technician, plan and date reached the next screen without re-entry.

For a January 2027 published plan, a separate ASM account session opened the PMT export center, selected the plan, opened the draft, selected one technician and one month, generated the preview and downloaded the message. This took nine scripted actions from the scheduler, counting the two disclosure toggles. The preview took 959 ms. Both the rendered draft and decoded plain-text body matched all eight saved stops in order. The subject included the selected month. The email had the unsent flag and no recipients. The displayed run and period were distinct, with each completed stop labeled. Nothing was sent.

## After two years

The five journeys ran again against a copy of the accumulated national history with December 27, 2028 selected. Management relationships had changed, so the RSM and director now had smaller branches. There were no unexpected API errors or horizontal page overflows at capture. All three managers recovered their filters after the map. The marker counts covered all active stores in each scope. Times are single observations in milliseconds.

| View | Stores | Staff | December PMT completed / scheduled | Sign-in page | Submit to totals | Refresh | Map ready | Report navigation and preview | Excel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ASM laptop | 530 | 26 | — | 312 | 1,014 | — | — | — | — |
| ASM phone | 530 | 26 | — | 221 | 967 | — | — | — | — |
| RSM tablet | 2,119 | 104 | 78 / 104 | 329 | 1,523 | 504 | 573 | — | — |
| Director | 3,175 | 156 | 161 / 187 | 216 | 1,573 | 1,039 | 1,017 | 2,416 | 980 |
| VP | 15,899 | 780 | 689 / 816 | 252 | 4,096 | 4,584 | 2,662 | 10,305 | 7,855 |

The four director and VP summary counts matched the Excel downloads and direct database counts. The national comparison included 38 descendant workspaces. Its 689 completed stops represent 84.4% of 816 scheduled stops. The remaining 127 need review. These figures alone cannot establish overdue work, the release denominator or the cause of any shortfall.

The national totals refreshed within the preliminary five-second upper target in this trial. The preview took over ten seconds, up from 6.4 seconds on the initial data. The local machine also served a separate browser session during the report trial. The difference warrants a controlled repeat before attributing it to history alone.

On the laptop and phone respectively, opening the directory took 283 and 245 ms. Exact search took 439 and 386 ms. Opening the absence form took 663 and 532 ms, hiring 660 and 541 ms, and reconciliation 682 and 646 ms. The phone's active-store card began at 919 px, below the first screen. The extra desktop ASM session generated a December preview in 985 ms and downloaded a recipient-free unsent message matching its single saved stop.

## Dashboard clarity and remaining work

- **ASM.** The three immediate actions in [the phone capture](enterprise-ux/phone.png) remain usable in dark mode. The active-store card started around 880 px down a screen 844 px tall. An established manager must scroll past personal and setup actions to reach totals. Use **Customize dashboard** to bring attention and workload higher. Preserve the easy first-time path into setup.
- **RSM.** The comparison labels explicitly identify scheduled PMT stops as the denominator. A user can rank by unfinished work and jump to a workspace. A dash for zero scheduled stops is appropriate. Further review is needed to distinguish a lack of releases from unscheduled work or missing uploads. The managed tablet map showed the coverage message and clusters when tiles failed. Closely spaced clusters can overlap visually. Zoom in before relying on a point.
- **Director and VP.** The national heading counted 37 descendant workspaces across 30 operating areas and seven intermediate management accounts. The territory comparison paginates beyond 25 rows. Employee totals are operational records, excluding leadership logins. Reporting scope and source coverage should be checked before ranking a branch.
- **What to improve next.** From a flagged area, preserve the reporting period and show release, scheduling and evidence coverage beside the latest source date in a drill-down. Keep unknown evidence visible. Link directly to absences and route review for that period. Missing GPS, travel, weather and open work alone do not establish why performance changed.

## Test evidence and rerun

Across focused runs, 48 distinct pytest cases passed, including 25 browser cases. They include 26 personal routing and visit cases, three management cases, setup, keyboard, employee-departure and email cases, and 15 workflows covering ownership, maps, carryover, reconciliation, dashboard records, hiring, attendance, weather, equipment, orders, GPS, reports, search and interrupted visits. Several overlap other investigations. Do not add these totals to the suite count without deduplication. The corrected annual coverage, [repeat plan handling](enterprise-field.md) and manager filters were rerun. A territory timeout passed with the geographic fixture restored. A missing release helper and blocked offline HTML export were test environment problems. The isolated reruns passed after including the deployment helper and allowing the test browser to reopen its local export. External requests remained blocked.

Use a clean copy with the lab dependencies, built React assets and Playwright Chromium. Node must resolve the local Playwright package. The default journey assumes the 30-area hierarchy and standard synthetic identifiers. Use a quiescent simulation database. The Python launcher checks the lab socket and identity, limits the server to loopback, and blocks outbound connections in the API process. The browser blocks other origins. Only selected calendar functions and the emulated New York browser day are fixed. Real request durations, authentication expiry and database audit timestamps are unchanged.

```bash
python3 -m scripts.enterprise.browser "$ROOT" /tmp/fp-ui \
  --database nationalfield --dist prototype/dist --day 2027-01-04
python3 -m scripts.enterprise.browser "$ROOT" /tmp/fp-ui-mail \
  --database national --dist prototype/dist --day 2027-01-28 --users asm01 --email
python3 -m scripts.enterprise.browser "$ROOT" /tmp/fp-ui-mature \
  --database nationalmature --dist prototype/dist --day 2028-12-27
python3 -m scripts.enterprise.browser "$ROOT" /tmp/fp-ui-mature-mail \
  --database nationalmature --dist prototype/dist --day 2028-12-27 --users asm01 --email
```

Use `--baseline` only to record filter loss on the starting bundle. The corrected bundle fails the run if any selected control resets. The optional email sample requires a published PMT plan with saved visits for the chosen month and assumes the generated staff roster with unique names. The launcher writes captures, a per-case JSON log and requested local downloads under the output directory. Keep these generated files outside the repository.
