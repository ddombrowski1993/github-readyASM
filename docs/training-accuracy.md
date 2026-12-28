# Field Planner training accuracy review

28 December 2026 · Development branch `field-planner-2.0` · No production deployment

[Lesson and chapter index](training-library.md) · [Exact durations and file checksums](training-review/media.csv) · [Desktop player](training-review/bet-desktop.png) · [Touch player](training-review/setup-touch.png)

**47 videos** · 27 standard · 20 advanced · 2 h 9 min 43 s total · 364.62 MB of MP4 files · 197 chapters · 2,439 captions.

## New Site Turnover Survey

[Lesson 47](../prototype/public/training/47.mp4) shows a corporate New to Industry inspection at a fictional Lake District store. The phone view and magnified controls come from the same 390 × 780 Chromium session on the original questionnaire. The ASM pauses and resumes, returns to an unanswered exit sign count and downloads both reports. The isolated PostgreSQL fixture checked the single completed record, all 37 applicable answers counted, the explicit zero and the exterior extinguisher note.

The new lesson has 894 decoded frames, 6 chapters and 54 captions. Checks covered the decoded audio against the original narration mix, chapter positions, caption text, the opening poster, desktop playback, emulated phone playback and lesson visibility. The [walkthrough](turnover-walkthrough.md) also covers responsibilities for management review and administrator updates to later versions.

## Analytics update on 28 December

The revised Equipment Reporting, Work Order Analytics and GPS lessons are 20–22 and 30–32. They use the existing Lake District exercises, narration voice and timing workflow. The [analytics review](analytics/README.md) explains the completion denominators, filtering, retained orders and coverage limits. Use the [chapter index](training-library.md) for the current player times. The dated review below describes the previous editions.

## ASM ownership update on 27 December

[Lesson 41](../prototype/public/training/41.mp4) follows two practice ASMs through a direct offer, impact review, acceptance, transfer history and a separate request for five stores from a workbook. The final recording has 1,652 decoded frames, five chapters and 76 captions. Checks covered each demonstration, narration alignment, chapter navigation, desktop playback and an emulated touch phone. The [ASM guide](ASM_STORE_TERRITORIES.md) covers bulk decisions and the separate approval required for rollout.

## Snow plow watch and library review on 26 December

[Lesson 19](../prototype/public/training/19.mp4) shows five fictional stores reaching the plow threshold in four cities. It demonstrates changing the snow outlook from 48 hours to 14 days and reading forecast coverage. It also covers the trigger day, city totals, the forecast heat map and store details, followed by the team forecast. Read [Checking stores for snow](snow-plow-watch.md) for the limits of these estimates. The revised lesson has 1,250 decoded frames, five chapters and 66 captions. Verification included audio alignment, visual review of each demonstration, accelerated desktop playback and emulated phone playback.

Before that update, all 46 scripted walkthroughs ran against development commit `d12fadcb12c1` with isolated workspace data. Desktop and emulated touch checks covered playback, captions, chapters and role visibility. All training files matched the reviewed checksums. This checks the recorded actions and does not guarantee that every screen looks identical. Lesson 39 shows the earlier dashboard layout. For the current layout and Field Mode, see lesson 46.

In lesson 23 the CSV button exports the first populated table, which contains a grouped count in this example. To get one row per visit, select **Schedule Detail** under **Report details** and choose **Excel** beside that table. The January practice run returned three visit rows in that file and the full workbook.

## Daily routine update on 26 December

[Lesson 46](../prototype/public/training/46.mp4) follows a manager through dashboard setup, task search, a store follow-up, the employee absence form, weekly report settings, route planning and a Field Mode check-in. The demonstration uses the disposable Lake District training workspace with optional tools enabled. See the [daily guide](everyday-field-planner.md) for the full workflow and browser storage limits.

The 163.083-second lesson has four chapters, 1,678 decoded frames and 54 English caption intervals. Verification covered the narration and captions, audio alignment, the review sheet, desktop and phone-sized playback, seeking, byte ranges and the Dashboard help link. The original Dashboard and Site Visits lessons remain available.

## Site Visits update on 26 December

[Lesson 24](../prototype/public/training/24.mp4) opens Plan My Route in the Lake District demo. It shows store selection, workbook checks, a temporary hotel and the new preview. Rethink Route compares a Furthest First trip with a shorter order. The recording switches maps, accepts the improvement and shows where to restore the original. The Excel, PDF and HTML downloads agreed on stores 4103, 4102 and 4101 followed by the hotel, 3.4 straight-line miles and six estimated minutes. The lesson continues with check-ins, locks, a changed starting point option, skipped stops, history and annual documentation. See the [written guide](personal-site-visits.md).

The 329.625-second recording has eight chapters, 3,282 decoded frames and 102 caption intervals. Review covered each demonstration, speech samples, matching narration and captions, and audio alignment with a minimum correlation above 0.9968. The Help player passed desktop and emulated touch playback, chapter seeking and the Plan My Route tutorial link. Desktop playback also ran the full lesson at accelerated speed.

## Review on 23 December

All 42 original scenarios were exercised. One introduction needed a new walkthrough. Eight other videos needed targeted corrections. For those eight the studio recorded the full browser sequence to keep scrolling, focus, current labels and confirmation screens continuous. Unchanged spoken sentences were reused where they matched. Changed lines use the existing offline Kokoro `af_heart` voice at 0.93 speed. Lesson 28 retains its original MP4 and captions with a poster taken from its opening title. The other 32 complete sets are unchanged. In total **33 original MP4s are byte-for-byte identical**.

Three new advanced courses cover dated PMT imports and two distinct ways of rescheduling work. Standard scheduling remains self-contained. The PMT import lesson follows the import feature switch. Page help and information icons use the existing permission checks. Written instructions distinguish publishing from previewing, including the effect of assigning a deferred order without a named owner.

No lesson was classified as **Outdated or Redundant**. No identified revision or new tutorial was deferred. The library covers operational paths, with written guidance for infrequent exceptions. No claim is made that every possible option has its own on-screen example.

Times below use the player’s minutes and seconds. The CSV contains measured durations in seconds, decoded frame counts and hashes. Classifications refer to the original training need. The action column records the delivered outcome.

## Major Revision Required (2)

| Lesson | Before | Now | Action | Browser evidence and decision |
| --- | ---: | ---: | --- | --- |
| [01 · Getting Started with Field Planner](../prototype/public/training/setup.mp4) | 3:32 | 3:36 | Recreated | The recording kept returning to setup and showed a different role in the PMT guide. Followed Next from import to employee, verified the suggested PMT role, saved five eligible assignments and reopened the published cycle. |
| [24 · Site Visits](../prototype/public/training/24.mp4) | 1:55 | 5:29 | Recreated | Demonstrated personal route previews, Rethink Route, downloads, visit tracking, annual planning and audits. Verified the new walkthrough on 26 December. |

## Minor Update Required (9)

| Lesson | Before | Now | Action | Browser evidence and decision |
| --- | ---: | ---: | --- | --- |
| [06 · Creating Your First PMT Schedule](../prototype/public/training/06.mp4) | 2:31 | 2:32 | Updated | The prior walkthrough scrolled past the draft shortcuts. Used Review stops and map and Publication options, inspected both months, confirmed overlaps and opened the saved run. |
| [09 · Viewing and Downloading Published Schedules](../prototype/public/training/09.mp4) | 1:45 | 2:03 | Updated | Earlier versions were hard to find from the download walkthrough. Added direct historical schedules search and verified the named run alongside team Excel, individual Excel and PDF and the built team PDF. |
| [10 · Schedule Reconciliation](../prototype/public/training/10.mp4) | 3:07 | 3:13 | Updated | The old scan went straight to tables. Opened Review schedule gaps and Review conflicts, compared both routes, applied the separate summer repair and exported the reconciliation package. |
| [18 · Call-Off & PTO Management](../prototype/public/training/18.mp4) | 2:14 | 2:19 | Updated | The recording recommended entering the end first and claimed saving focused one day. Saved January 14–15 in order, verified both days and showed the schedule link and unchanged published visits. |
| [23 · Report Generation and Downloads](../prototype/public/training/23.mp4) | 2:13 | 2:15 | Updated | The original went directly to Employee. Opened More filters, verified PMT and Maya under Report ready, checked three visits and downloaded Excel, PDF and CSV before returning to settings. |
| [26 · Administration and User Account Management](../prototype/public/training/26.mp4) | 2:55 | 3:01 | Updated | Diagnostics moved below the account list. Used its shortcut and Manage account beside the name, verified role and sign-in changes and registered a separate fictional user. |
| [28 · Landscaping Management](../prototype/public/training/28.mp4) | 1:52 | 1:52 | Poster only | The original poster showed a dashboard before the title. Extracted a clean title from the existing video. The vendor import, map, edit and export workflow still matches. |
| [33 · Custom Reports and Export Configuration](../prototype/public/training/33.mp4) | 3:16 | 3:17 | Updated | The advanced report omitted More filters. Verified the upload week, exported a custom package, changed settings, selected Maya and checked the separate saved workbook layout. |
| [36 · Deferred Work Orders](../prototype/public/training/36.mp4) | 1:48 | 1:59 | Updated | The old instructions omitted the immediate publication effect. Checked the count and date, explained unassigned publication, assigned one repair to Maya and verified scheduled and completed records. |

## New Tutorial Required (3)

| Lesson | Before | Now | Action | Browser evidence and decision |
| --- | ---: | ---: | --- | --- |
| [43 · Importing an Existing PMT Schedule](../prototype/public/training/43.mp4) | — | 1:37 | Produced | The assignment lesson stops at ownership preview. Imported three already planned PMT visits as a separate run, checked dates and opened the saved plan. |
| [44 · Rescheduling Published BET Visits](../prototype/public/training/44.mp4) | — | 1:31 | Produced | The standard BET lesson stops at publication. Previewed a rain delay, moved two selected stops, checked three later changes and verified revision history and export. |
| [45 · Rescheduling Published Calibration Visits](../prototype/public/training/45.mp4) | — | 1:31 | Produced | The standard Calibration lesson stops at distribution. Previewed a freeze delay, checked the selected and overall finish, confirmed two stops and verified the new date and workbook. |

## Current (31)

| Lesson | Before | Now | Action | Browser evidence and decision |
| --- | ---: | ---: | --- | --- |
| [02 · Importing and Managing Stores](../prototype/public/training/02.mp4) | 2:45 | 2:45 | Retained | Imported six rows, resolved a missing location and address, edited a store and applied type filters. The receipt and Import details still give the stated results. |
| [03 · Adding and Managing Employees](../prototype/public/training/03.mp4) | 2:07 | 2:07 | Retained | The standalone employee form still needs a role check. Added and edited Maya, then paired Jordan and Robin in Teams. The two-member requirement is already explained. |
| [04 · Assigning Stores to Technicians](../prototype/public/training/04.mp4) | 3:12 | 3:12 | Retained | Selected stores, previewed and confirmed assignments, filtered by Maya and drew a team area. The saved count and ownership checks remain correct. |
| [05 · Territory Scenario Planning](../prototype/public/training/05.mp4) | 3:12 | 3:12 | Retained | Created a planning scenario, compared staffing options and published the reviewed layer. The planning date still does not publish automatically. |
| [07 · Brand Enhancement and BET Scheduling](../prototype/public/training/07.mp4) | 2:05 | 2:05 | Retained | Verified Lakeside, checked team coverage and published a five-stop week. The rehearsal needed an explicitly paired team with two active members. The viewer’s steps did not change. |
| [08 · Calibration Scheduling](../prototype/public/training/08.mp4) | 1:48 | 1:48 | Retained | Filtered Eli’s area, checked capacity and distance, published the run and found it in history. Published delays are separate in 45. |
| [11 · Managing Carryover and Backlog](../prototype/public/training/11.mp4) | 2:37 | 2:37 | Retained | Verified evidence and cancellation history, saved a priority decision and applied a reviewed route. Missing evidence alone still does not establish a missed visit. |
| [12 · Advanced Store Management](../prototype/public/training/12.mp4) | 2:57 | 2:57 | Retained | Inspected workbook mappings, preserved current values, corrected a location and verified filtered exports. Import controls remain in the demonstrated sequence. |
| [13 · Advanced Employee and Team Management](../prototype/public/training/13.mp4) | 2:39 | 2:39 | Retained | Saved a target, imported a worker, checked team membership and reviewed the departure options. The original distinguishes review from saving a departure. |
| [14 · Advanced Maps and Territory Management](../prototype/public/training/14.mp4) | 2:42 | 2:42 | Retained | Exercised selection, layers, boundary review and a PMT assignment workbook preview. Assignment import still differs from publishing dated visits in 43. |
| [15 · Advanced PMT Scheduling](../prototype/public/training/15.mp4) | 2:52 | 2:52 | Retained | Changed draft targets, workdays and routing. Verified release capacity and a proposed transfer. The advanced controls still work with the new draft summary. |
| [16 · Custom PMT Routes and Route Reversal](../prototype/public/training/16.mp4) | 2:22 | 2:22 | Retained | Reversed and restored a recommendation, built a custom sequence and checked the published order. The editor and confirmation remain available. |
| [17 · Advanced Published Schedules and Exports](../prototype/public/training/17.mp4) | 2:16 | 2:16 | Retained | Reviewed a saved visit, revised the route, compared history and configured workbook columns. The original export sequence still applies. |
| [19 · Weather Dashboard](../prototype/public/training/19.mp4) | 1:56 | 3:24 | Updated | Added snow outlook selection, forecast coverage, thresholds, city counts and the map. Retained the team forecast and BET scheduling link. |
| [20 · Equipment Reporting](../prototype/public/training/20.mp4) | 4:05 | 4:05 | Retained | Validated and imported an equipment snapshot, inspected technician totals, checked tickets against scheduled work and reviewed the export controls. |
| [21 · Work Order Analytics](../prototype/public/training/21.mp4) | 2:27 | 2:27 | Retained | Validated a workbook, checked the workload totals, opened a ticket and exported filtered detail. Explorer and status controls still match. |
| [22 · GPS Reporting and Technician Activity](../prototype/public/training/22.mp4) | 3:51 | 3:51 | Retained | Imported sample vehicle activity, checked location matches and repeat stops, reviewed a day and exported an individual report. |
| [25 · Manager Tools and Managed Workspaces](../prototype/public/training/25.mp4) | 2:35 | 2:35 | Retained | Checked a reporting relationship, switched managed workspaces, reviewed schedules and opened the roll-up preview. The scope grouping preserves the choices shown. |
| [27 · Module and Feature Management](../prototype/public/training/27.mp4) | 2:29 | 2:29 | Retained | Tested personal availability, a global toggle and restoration. The original still distinguishes visibility from access rights. |
| [29 · My Profile and Personal Preferences](../prototype/public/training/29.mp4) | 2:28 | 2:28 | Retained | Edited a profile and checked personal modules, theme, map preferences and export layout. Controls and the distinction from administrator settings remain correct. |
| [30 · Advanced Equipment Reporting and Performance Analysis](../prototype/public/training/30.mp4) | 4:07 | 4:07 | Retained | Compared reporting periods and hierarchy scope, investigated a missing technician and checked schedule and ticket evidence. |
| [31 · Advanced Work Order Analytics](../prototype/public/training/31.mp4) | 3:15 | 3:15 | Retained | Loaded duration rules, compared uploads and reviewed cancellation patterns against source orders. The advanced controls and filters remain consistent. |
| [32 · Advanced GPS Analysis and Schedule Comparisons](../prototype/public/training/32.mp4) | 3:59 | 3:59 | Retained | Reviewed visit rules, repeated stops, schedule comparisons and travel exceptions. The original preserves the warning about interpreting GPS evidence. |
| [34 · Organizational Performance and Manager Reporting](../prototype/public/training/34.mp4) | 3:23 | 3:23 | Retained | Checked area comparisons, service counts, scope and manager hierarchy before downloading the roll-up report. Selection and totals remain identifiable. |
| [35 · Follow-Ups](../prototype/public/training/35.mp4) | 1:45 | 1:45 | Retained | Created a follow-up, checked Open and Needs attention, edited the note and verified Completed and export. The current queues match. |
| [37 · BET Service Tracker](../prototype/public/training/37.mp4) | 2:15 | 2:15 | Retained | Recorded one service, reviewed the completion history and map, and checked the correction controls. Schedule publication and completion remain distinct. |
| [38 · Workspace Settings and Backup Review](../prototype/public/training/38.mp4) | 2:22 | 2:22 | Retained | Exported backups, previewed a restore, checked a city anchor and reviewed restricted actions. The lesson stops before irreversible cleanup. |
| [39 · Daily Dashboard, Search and Undo](../prototype/public/training/39.mp4) | 2:24 | 2:24 | Retained | Checked dashboard totals, searched for a record and reversed a reviewed change. Help on this page still opens the relevant instructions. |
| [40 · Support Contacts and Warehouse Coverage](../prototype/public/training/40.mp4) | 2:58 | 2:58 | Retained | Added a warehouse and contacts, checked coverage and located the warehouse on the map. The same employee and support controls remain available. |
| [41 · Transferring Stores Between Workspaces](../prototype/public/training/41.mp4) | 2:56 | 3:48 | Updated | Demonstrated sending, accepting, reviewing history and requesting a group of stores from a workbook. |
| [42 · Move One Store on a Published PMT Schedule](../prototype/public/training/42.mp4) | 2:14 | 2:14 | Retained | Moved a single visit and checked all five saved dates and stop numbers directly in the disposable database. The other rows retained their values. |

## How the review was verified

- Used an isolated build of the React client, Playwright and short-lived local PostgreSQL workspaces with fictional Lake District accounts, names, workbooks, visits and reports. No production accounts or databases were used. Lesson 02 completed the configured address and coordinate lookups. The BET fixture was repaired to represent an intentional two-person directory team.
- Decoded the entire audio and video streams of each original and each new master. Examined sampled frames through the lessons, checked changed demonstrations against the browser and listened to audio excerpts. Offline speech recognition covered the full recordings. Suspected omissions such as “current assignment” and “worst case” were audible in the originals. The visual and listening review used samples. Full-stream validation was automated.
- Checked current captions against narration text, ordered bounds against media length, and embedded chapter names and times against the player. Compared the delivered audio with the narration mix over every revised caption interval. Checked the opening title against each poster. Lesson 28 retains a brief dashboard frame before the title and before speech begins.
- In the staged Help player, opened every lesson at 1440 px and in a 390 px touch-emulated Chrome viewport. Verified byte ranges, playback, captions, cue counts, speed, volume, mute, pause, fullscreen, every chapter and playback to the end from the final seconds. Checked searches, page help, direct links to 42–45, role visibility and optional module restrictions. Compared staged file hashes with the delivered files.
- Tested the task outcomes in the table. All 18 supplemental browser checks passed. They cover dashboard travel, historical attendance, assignment-to-schedule handoff, PMT conflict choice and rotation, carryover, administrator and settings tasks, written guides, contextual help, service scheduling, schedule views, report drafts, area drafts, comparison maps, dispatch and employee departure.
- Scope limits include emulated mobile Chrome, no physical iPhone or Safari check, no independent learner study and no live-site test. Dense tables are easier to read in landscape fullscreen. Weather, GPS and uploaded reports are demonstration evidence. No publishing to a live service was performed.

## Checkpoint and resumption

The verified GitHub checkpoint is `checkpoint/field-planner-training-20261223-ca102b9` at `ca102b98596897a4e233f82447707b6d7a6d7519`. It retains the original masters, captions and posters. Keep lesson 01 under the existing `setup` filename and identifier.

| Commit | Milestone |
| --- | --- |
| `8a35f72` | Initial inventory and browser tracking |
| `527b324` | Scenario checks and corrected studio team |
| `585615f` | Verified PMT, attendance and report lessons |
| `f799657` | Complete media set, poster fixes, Help links and three new advanced lessons |

The [studio instructions](../scripts/training/README.md) cover isolated rehearsal, voice, encoding and playback. Rerun the catalog check and the affected task if a control moves or its behavior changes. Keep the previous delivery until the new recording passes. The [earlier verification record](training-verification.md) describes prior editions.
