# Field Planner national operating assessment

**Authorize a limited, supervised pilot only after rehearsing assignment handoffs and agreeing how to close carryover. Defer a nationwide launch.** Field Planner kept one active owner per store through two simulated years, preserved earlier work during the tested revisions and reconciled management totals to the underlying schedules. The largest remaining operational risk is that a manager can see an organized schedule while older work still needs decisions.

The final exercise grew from **15,000 to 15,899 active stores**. It published **108,556 stops**, recorded **89,897 completions** and retained **18,659 open visits**. Eight transferred stores still needed new local assignments. Five had open Calibration visits under their former owners. Four approved cancellation records were still open. One referred to a store with three later completions. A manager needs to determine which obligation each completion satisfies.

Fifty signed-in sessions worked well when users paused between actions. When many managers worked at once, search slowed to **4.11 seconds at p95** and management summaries to **5.80 seconds** in one mature-data burst. Concurrent uploads also required retries. The evidence supports testing a smaller group with staggered reporting, an assigned reviewer for outstanding work and a way to fall back to the existing process. It cannot establish the capacity of the hosted service.

[Month-by-month tracker](enterprise-progress.md) · [Reproduction](../scripts/enterprise/README.md) · [Performance](enterprise-performance.md) · [Browser evidence](enterprise-ux.md) · [Manager decision examples](enterprise-decisions.md)

## 1. Overall assessment

The strongest findings are the agreement between the independent store ledger and the database, exact release checks at publication, retained historical totals, the functioning management tree and successful restoration. The gaps are concentrated in the transition from one owner, worker or cycle to another, what a historical view means, evidence of completion, concurrent imports and interpreting performance on a phone.

Two full national passes were made. The [first closing reconciliation](enterprise-history.md) exposed a test-design flaw. The simulator recorded monthly completions before posting attendance and allowed work on a short crew. It produced 166 completed dated visits overlapping individual absences and 27 completed visits in a known vacancy. The corrected **second replay** posted attendance first, varied absences across all three services and withheld affected completions. It used a fresh initial seed, then preserved that same database through both years. Use the second replay for the lifecycle counts below. Separate experiments and the first pass are never added to those totals.

The first pass also required recovery during development. The Ohio roster was reimported after a memo incorrectly became a team. A December 2027 checkpoint preserved the other work when a Calibration replacement triggered a January preparation error. Later the simulator stopped on a stale transfer selection, an understaffed crew missing from the editor and an absence for a retired technician. The app correctly rejected the stale or inactive choices. The driver was corrected and the crew editor repaired. The second run used a planned pause for a backup after December 2027, with no clean start at the year boundary.

## 2. Simulated organization

| Measure | Adoption | January 2029 |
|---|---:|---:|
|Active stores|15,000|15,899|
|Active PMT / BET / Calibration personnel|390 / 240 / 150|390 / 240 / 150|
|Employee records including inactive technicians|780|783|
|BET service crews|120|120|
|PMT / BET / Calibration assigned stores|15,000 each|15,891 each|
|Combined service assignments|45,000|47,673|
|Leadership and ASM accounts|38|39|
|Additional fixture administrator|1|1|
|Active fictional personnel excluding fixture administrator|818|819|

Seed **20270101** generated 30 workspaces of 500 stores. Per area, seven PMTs received 38 stores and six received 39. Four two-person BET crews covered 132, 132, 132 and 104 unique stores. Five Calibration technicians received 100 each. These were test loads. One store in three service layers remains one location. The [geographic study](enterprise-geography.md) covered 120 city/state combinations, all contiguous states and DC. Synthetic addresses use local city anchors and central ZIPs. They are not independently geocoded. The distribution underrepresents rural road barriers, remote dispatch and sparse markets. Time zones were modeled separately from the store record.

The initial hierarchy was one top Manager, three director-level Managers, four regional Managers and 30 User accounts for ASMs. Region sizes were 8, 8, 7 and 7 ASMs. Director groups covered 7,500, 4,000 and 3,500 stores. The VP label denotes the top authorized reporting relationship. No executive was given Admin privileges. Technicians had employee identifiers and no web sign-ins. A fifth regional login joined in 2028. An existing ASM also became a Manager and retained the original workspace.

The lab initialized the public account tables, session, transfer and mapping structures and one test administrator. React registration provisioned the workspaces. Admin Controls applied reporting links. Test setup inserted the common ownership-group memberships. The first area imported Excel through preview and confirmation. The others used the application's mapped import services with ownership checks. This verifies those services at scale, with narrower evidence for end-user setup and file selection.

## 3. Operational simulation results

[The ledger](enterprise-progress.md) contains 24 consecutive months and a January 2029 opening. Schedules used real service dates, month-only PMT placeholders and explicit simulated reporting dates. The application audit clock and transaction times remained real. This was a monthly operational replay with dated events and separate daily calendar tests. It did not simulate every action of every employee every day.

| Service | Published plans | Scheduled stops | Recorded complete | Open | Distinct stores with open work | Held by simulation for staffing review |
|---|---:|---:|---:|---:|---:|---:|
|PMT|121|61,760|51,208|10,552|5,092|103|
|Brand Enhancement|240|15,898|13,139|2,759|2,759|111|
|Calibration|300|30,898|25,550|5,348|3,641|147|
|Total|661|108,556|89,897|18,659|Overlapping layers|361|

Each publication included a regenerated preview, capacity and release checks and comparison with stored visit keys. The PMT pattern was four half-year releases, usually seven or eight per technician per month, plus a controlled March release. The generator used separate targets and explicit selections. Of 61,760 scheduled PMT visits, 41,195 were month-only. Calibration ran annually. BET planning excluded stores with earlier scheduled or completed work across years, so one two-year BET wave was split over the two years. Annual repeat BET coverage is unproven. BET and Calibration finished placing visits before the last quarter. Zero new dates then says nothing about earlier open work.

| Activity | Observed outcome |
|---|---|
|Scheduling changes|Five revisions. One March PMT reassignment, two BET weather delays and two Calibration call-off adjustments. 470 snapshot stops remained separate, including 192 completed.|
|Personnel|Three hires under new identifiers and three permanent deactivations. One BET employee also went inactive temporarily and returned. A Calibration retiree retained 81 completions and 19 open visits. The BET vacancy lasted March through May 2028.|
|Attendance|480 call-offs and 240 PTO entries. The test held 48 dated PMT and 147 Calibration visits, 55 PMT placeholders, 77 BET visits intersecting crew absences and 34 short-crew visits. No tested conflict remained marked complete.|
|Responsibility transfers|Eight request batches across 16 store decisions. Four batches moved eight stores. Two rejected and two cancelled batches covered four stores each. Originals retained historical data.|
|Inventory|900 openings, one temporary closure followed by reactivation and one permanent closure. Net growth 5.99%.|
|Leadership|Temporary ASM reassignment and return, one region moved between directors, a new region, ASM promotion, a regional Manager taking a director-level span and a director disabled then restored.|
|Close and carryover|Two originally unscheduled March PMT stores were both completed on July 6. Four half-year cancellation imports, each with a duplicate source row, produced four routing-priority approvals and four exclusions.|
|Evidence and analytics|17 explicit BET tracker records. In the sampled area, 24 equipment snapshots, 2,304 retained equipment rows, 1,170 ticket observations, 1,440 GPS trips and 2,880 events.|
|Reporting and communication|96 analytical reads in four-read groups, 48 decoded analytical downloads, 14 schedule workbooks, 14 schedule PDFs, 22 unsent email files and 42 attached PNG maps. In addition, 25 national dashboards and nine trend checks were reconciled.|
|Separate controls|[Field visits](enterprise-field.md) include 48 check-ins, 24 routes and two annual plans. [Weather and revisions](enterprise-schedules.md) cover overlapping call-offs, a 42-stop restart, pull-forward, snow, missing forecasts and leap day. [Access recovery](enterprise-decisions.md) kept closing a follow-up separate from completing PMT.|

The simulation deliberately left work open. Of the 18,659 open visits, 8,990 belong to 2027 and 9,669 to 2028. Historical evidence, current owner, deadlines and source coverage must be reviewed before classifying any of these visits as overdue. The results do not establish employee inactivity.

In an [additional regional run](../scripts/enterprise/README.md#alternate-regional-replay), eight areas grew from 4,000 to 4,279 active stores with 208 technicians and 384 absences. A different seed, 65% base completion threshold and fixed staffing produced 10,867 recorded completions out of 16,520 PMT visits, 2,785 of 4,278 BET visits and 5,331 of 8,278 Calibration visits. All 25 checkpoints were retained. This is a sensitivity check, separate from the national totals.

## 4. Defect and correction register

All corrections below were reproduced and retested in development. The linked investigations include the controls and limits. Corrections to future imports do not reclassify older production files. No historical production data was read or changed.

| Impact and module | Reproduction, cause and consequence | Correction and regression evidence |
|---|---|---|
|High · PMT revision|Replacement after 16 completions selected already-finished work and blocked a necessary rebuild.|[Protect completed rows](enterprise-schedules.md) and preview only affected future work. 22 repaired, others preserved.|
|High · Service projection|A store both completed and scheduled was subtracted twice. Other assignments could also distort coverage.|[Count the union](enterprise-schedules.md) of eligible store IDs. Three-store known answer and exports retested.|
|High · BET resume|200 paused stops at one per Monday exceeded the generated horizon. The result claimed a complete resume.|[Preflight capacity](enterprise-schedules.md). Rejected attempt preserves the pause and a feasible retry succeeds.|
|High · BET staffing|When one partner left, the two-active-member list filter hid a crew that still owned stores.|Keep assigned crews editable. [API regression](../tests/test_enterprise_staffing.py) rejects an incomplete save and repairs the original crew with the hire. June 2028 repeated.|
|High · Calibration|An employee with valid home coordinates and a blank city triggered an exception while deriving the starting label.|Handle missing labels, keep the point. [Preview and publication](../tests/test_enterprise_calibration.py) and 2028 restart passed.|
|High · Forecast location|A lookup could take the first US match in another state.|[React checks state](enterprise-schedules.md) and treats an unmatched forecast as unavailable.|
|Medium · Snow Watch|A spring transition let one 24-hour outlook reach a third local date that was absent from the coverage list.|[Use the actual last local date](enterprise-geography.md). Both transitions and exact midnight retested.|
|High · Store coordinates|Ohio −81.3, 41.7 passed numeric bounds on import. A first state-aware check missed DC.|Reject the recognizable US reversal without silently swapping. [All 15,900 reversed pairs](enterprise-geography.md) rejected and correct pairs accepted. Rejected writes preserve location.|
|High · Missing locations|A stored 0,0 placeholder generated 7,438.4 miles for BET and 7,470.1 for Calibration. Both used nonempty coordinates without checking the point.|[Reject new placeholders, flag existing ones and exclude them from routes](enterprise-geography.md#defects-and-retest). Calibration gave 31.7 miles for the valid stop and identified the excluded one. Retested all three services, maps and stale previews.|
|High · Manual BET route|Two selections at one stop per day over one day returned a successful one-stop preview. The adapter did not check for truncation.|[Report how many fit](enterprise-geography.md#defects-and-retest) and require an adjustment. Raising capacity to two published both in saved order.|
|High · Employee import|A Region memo with alphabetic text became an unintended team. Guessing identity columns could reassign staff.|[Require header evidence or an explicit mapping](enterprise-analytics.md). Duplicate-name and repeated-import controls passed.|
|High · Work orders|Negated completions and cancellations counted as actual outcomes.|[Treat those strings as Other](enterprise-analytics.md). Verify through import and register.|
|Medium · Work orders|A month without a day acquired a fabricated first-of-month date.|[Keep incomplete dates undated](enterprise-analytics.md). Leap-day and last-second examples passed.|
|High · GPS|A valid overnight event spanning a DST change failed a duration check.|[Validate the following date against elapsed time](enterprise-analytics.md). Three transition cases and an inconsistent negative control passed.|
|High · Annual visits|A transferred store's old visit reduced the remaining active inventory incorrectly.|[Intersect covered IDs with active inventory](enterprise-field.md). Verify annual counts before and after handoff and reversal.|
|High · Annual planning|A lost response could lead to another batch of appointments on retry.|[Scope an attempt to the owner](enterprise-field.md) and reuse its saved result. Retry and scoping tests passed.|
|Medium · Equipment Reporting|Saving settings recreated the snapshot view and removed a separately validated reference file before confirmation. The pending indicator could outlive the input.|[Keep the file input scoped to the workspace and snapshot](../tests/browser/reporting_drafts.cjs). A mobile browser retained the selected reference through settings changes, saved one row and cleared the file after confirmation.|
|Medium · Reports|An interrupted pandas query wrapped the driver exception. The request escaped the database error handler as HTTP 500.|[Return a safe 503](enterprise-failures.md). A retry produced complete Excel and PDF files.|
|Medium · Manager Tools|Opening the map discarded search, sort and selected columns. A zero backlog also looked like no cancelled orders needed review.|[Retain filters in the comparison, explain the denominator and source](enterprise-ux.md) and reset on scope change. Keyboard, phone and nested manager checks passed.|
|Medium · Performance|Per-stop checks, repeated worksheet scans and unnecessary manager-report calculations added delay.|[Batch under the existing publication lock, reuse samples and remove unused summary work](enterprise-performance.md). Key, mapping and report comparisons passed.|

Two issues remain decisions for operations. First, a later PMT completion need not settle an earlier cancellation. Second, an earlier BET visit can exclude a store from a new release. Changing either rule could erase open responsibilities or duplicate work. No automatic cancellation, reactivation or rollover was added.

## 5. Management hierarchy and permissions

The table combines the current trial and the [prior management verification](MANAGEMENT_ROLLUP_AUDIT.md). Access follows the account tree and enabled modules. Scope grants no automatic exception to action-specific checks.

| Perspective | Can see and navigate | Edits and approvals | Exports and boundaries |
|---|---|---|---|
|ASM · User|Own workspace, schedules, assigned staff, reporting and permitted ownership lookup|Manage local records, publish, confirm changes and act on authorized handoffs|Local files and unsent drafts. Peer private routes, other ASM edits and management-only GPS sources denied.|
|RSM · Manager|Authorized descendants, comparisons and accessible workspaces|Workspace operations where enabled. No substitute for the party required to accept a handoff.|Scoped leadership and workspace reports. No automatic access to personal origins.|
|Director · Manager|Regional branches under the account and scoped area detail|Same role and action checks as RSM|Combined summaries and scoped files. A detailed work-order explorer is workspace-specific.|
|VP perspective · Manager|All linked descendants in this fixture|Same Manager rights. No VP-specific controls.|Verified national map, summary and Excel. No inherent right to orphaned workspaces.|
|Administrator|Admin Controls, roles, account status, module configuration, authorized accounts|Manage access and links. This fixture used Admin for setup and account changes.|Separate administrative role. National totals were checked through the top Manager. Exhaustive administrator access to private content was outside scope.|

A previously authorized RSM lost access in an existing session to ASM08 immediately and the new RSM gained it. The disabled director's session returned 401. A promoted ASM acquired authorized access to a child workspace through an existing session. Reorganizing a reporting line left inventory unchanged. The promoted ASM's own territory remains separate from the comparison of subordinates. A historical month uses the **current** tree. [The examples](enterprise-decisions.md) show how an original eight-area view later covers four areas. A full successor transition without a named replacement and every existing report link under every promotion were not proven.

The [simultaneous handoff exercise](enterprise-handoffs.md) used a separate mature clone. Two competing requests and two duplicate approvals each produced exactly one successful change. Eleven inventory checks and direct comparisons of 10,860 schedule rows plus equipment, work orders and GPS confirmed retention. After a second transfer, only the latest eligible move could be reversed. A return to the original ASM was blocked because the old row retained assignments. This needs an explicit procedure before complex restructuring.

## 6. Analytics and calculation verification

* The [independent directory](../scripts/enterprise/directory.py) and event ledger generated expected ownership, active status and service identities. The initial 45,000 coverage relationships matched. Monthly checks compared active lists, unique personnel numbers, service assignments, absence totals and management summaries. The [read-only closing scan](../scripts/enterprise/history.py) matched 75 service-month pairs and 2,250 area/service/month completion counts. It found zero duplicate releases under the defined cycles and zero repeated service/store/date groups. This is aggregate retention plus exact checks at publication and selected transitions. It cannot exclude all offsetting historical substitutions.
* In March, the 38-store control released ten distinct stores, scheduled eight and recorded six completions. **60% of released** and **75% of scheduled** were complete. Four remained, including two without dates. Both later appeared as scheduled and completed. A dated stop became past due after its date. A month-only placeholder does not establish a missed day. The final national March 2027 schedule numerator was 2,485 of 3,016. The month-end check used summed counts for the percentage.
* BET counts a team stop once. The 17 tracker records are explicit service samples. A published BET stop alone does not establish both services, the individual participants or their productivity. Calibration checks retained the original worker on completed history. The database retained 19 open Calibration visits under a retired employee, requiring review before redistributing obligations.
* [Equipment, tickets and GPS](enterprise-analytics.md) were exercised via preview and confirm, including duplicate, invalid, reopened and disappearing records. Equipment had 990 Closed Complete rows among 1,648 eligible category rows across the files. This is a sum of observations, not a unique-store or current-snapshot percentage. Work orders retained 1,154 unique records. The GPS input included 24 invalid examples and produced 1,080 qualifying visits. No completion was inferred from travel or lack of travel.
* In the separate larger-file trial two reporting ASMs contributed 429/714 and 108/120 eligible equipment results. The RSM returned **537/834 = 64.39%** and five missing areas. An unweighted mean would give 75.04%. Checks included 2,215 tracked tickets, 520 GPS trips and six decoded files. This still falls short of continuous fleet-volume analytics in all 30 workspaces.
* The January 2029 opening had no visits scheduled for that month. Older visits and outstanding work remained queryable. The simulator approved four cancelled-order entries across two stores, in separate source periods. Store 39403 had three later PMT completions and still needed explicit carryover review. Three periods for 37266 remained open. Store 16420 closed with four open visits including one older PMT entry. Five other open visits were attached to transferred stores. No automated repair rewrote those records.

## 7. Performance and scalability

[Full measured tables](enterprise-performance.md) include hardware, SQL time, peak connections and memory, p50, p95, p99, throughput, errors, milestones, imports, scheduling, maps and before-and-after timings. The primary database grew from 110 MiB after staging to 164 MiB in January 2029.

| Workload | ASM dashboard p95 | Search p95 | Managed p95 | Assessment |
|---|---:|---:|---:|---|
|15,000 stores · 38 rapid sessions|2.07 s|1.61 s|3.98 s|Dashboard and search missed targets|
|15,899 stores · 50 rapid sessions|2.63 s|4.11 s|5.80 s|48 overlapping reads, several targets missed|
|15,899 stores · 38 paced sessions|0.18 s|0.21 s|1.17 s|494 responses successful, eight overlapping reads|
|15,899 stores · 50 paced sessions|0.21 s|0.22 s|1.83 s|650 responses successful, nine overlapping reads|

The [mixed peak](enterprise-peak.md) returned seven busy responses in 76 attempts. Those responses came from the application's shared workbook guard. No measured lock wait explains them. The first shorter retry budget failed one submission with no partial receipt. A longer bounded retry worked. Preserve this protection until a tested queue or isolation mechanism can replace it.

## 8. Usability

[Before and after screens](enterprise-ux.md) show the area comparison and backlog explanation. Returning from the map to the same comparison now takes six actions instead of nine. The [replacement screenshots](enterprise-schedules.md) show why the protected work matters. A manager can inspect changed stops and confirm a future repair without rebuilding the earlier completions. The [field exercise](enterprise-field.md) also found that straight-line routing could improve a Mentor round trip from 461.36 to 297.42 miles. Even after hypothetical territory exchanges, the most distant store remained over 316 straight-line miles from home.

The mature browser journeys reconciled all mapped counts, the director and national Excel summaries and the laptop and phone email sample. The phone needed scrolling to reach the first totals. The most consequential usability gap is the number of screens needed to explain a shortfall. [Cases A–K](enterprise-decisions.md) distinguish target, release, completion, weather, absence, travel, evidence freshness, inherited work and unknown causes. The case of a locked equipment room required an optional follow-up and a separate service correction. These were automated interactions. There was no independent human, assistive-technology, native phone or Outlook study.

In the [rural border exercise](enterprise-geography.md), an incorrect but numerically valid Idaho marker in Montana reduced a route estimate from 355.6 to 234.0 miles without warning. The corrected eight-stop circuit matched the best of 40,320 straight-line orders. Verify the address, state, ZIP and marker together before dispatch. The current safeguards cannot validate the physical destination or estimate road accessibility.

## 9. Operational recommendations

| Priority | Action | Operational value | Effort | Risk |
|---|---|---|---|---|
|1|Require a sending and receiving manager to review open visits, service assignments and the effective date at handoff. Show unresolved items together before releasing the next plan.|High|Medium|Medium. Automatic moves could misattribute history.|
|2|Decide whether later completions settle cancelled orders, who can settle them and how BET service repeats by year. Keep a source period and evidence link for each decision.|High|Medium|High. Incorrect automation can hide or duplicate work.|
|3|Stagger workbook submissions immediately. Evaluate a bounded queue with progress, idempotent receipts and a safe retry path.|High|Medium to high|High. Loading files concurrently can exceed memory and complicate locking.|
|4|Run a small pilot with one regional Manager and a few volunteer ASMs. Compare the same released, scheduled, completed and unresolved lists each week. Include a new hire, an absence and a transfer.|High|Medium|Low if the current process stays available.|
|5|Add a drill-down for the selected release, source age and authorized supporting factors. Show incomplete reporting areas explicitly. Preserve privacy for leave, GPS and home locations.|High|Medium|Medium. A possible contributor is not a cause.|
|6|Review unusually distant stores during territory setup. Compare travel to a road-based reference on an approved offline sample before making policy changes.|Medium|Medium|Low for review, higher for automatic moves.|
|7|Test a shorter phone overview and observe first-time and experienced managers completing real tasks. Measure successful completion, backtracking and time to a defensible decision.|Medium|Low to medium|Low.|

Suggested pilot exit conditions include no lost or duplicate work after every change, an explicit owner and decision for each open transfer, reconciliation against the period's source files, a recovery rehearsal, and repeated measurements inside the stated targets on representative infrastructure. A blocked import must leave an understandable retry path. Require privacy checks on old sessions and exported links after each role change. These are recommendations for the pilot owner.

## 10. Infrastructure and capacity

The demonstrated workload is an isolated eight-logical-processor Linux workstation, one application process per measured wave, PostgreSQL 16, 30 populated ASM workspaces and up to 50 simulated sessions. It includes a separate mixed-write trial with nine overlapping requests. There was no demonstrated host exhaustion. Counts and latency do not establish a safe maximum. The optional 20,000–25,000 store, 100–250 session stage was deferred because smaller bursts already missed the targets.

The [failure controls](enterprise-failures.md) covered a truncated file, exceptions during inserts, lost response, expired session, database stop and restart, application restart, retry and failed report generation. Separately, the quiescent closing database was dumped to a 12,018,396-byte archive, restored into a new database and compared. All **1,800 tables, 144,362 rows by table counts and paired order-independent checks, and 1,561 sequence last values** agreed before new logins. The app's leadership totals agreed afterward. Dump and archive-list check took 4.09 seconds. Restore took 49.43 seconds. These timings exclude validation and do not establish recovery objectives, point-in-time recovery, malicious tampering resistance or recovery of external assets.

Use a separately authorized, production-equivalent staging service with synthetic data before planning national capacity. Measure browser and network times, pool waits, query plans, worker memory and sustained bursts under shared uploads. Include fleet-level history, asynchronous report contention, cold starts and failure of an individual worker. No production credentials, hosting settings, infrastructure, migrations or paid services were involved.

## 11. Enterprise readiness matrix

Green means verified for the stated test boundary. Yellow means functional with limitations or incomplete evidence. Red marks a significant observed shortfall. Gray means the required environment or evidence is missing. No numerical readiness score was used.

| Capability | Rating | Decision evidence |
|---|---|---|
|Functional reliability|Yellow|Two end-to-end passes, targeted repairs and successful retries. Simultaneous uploads can block one another.|
|Scheduling accuracy|Yellow|Release sets, target limits and 661 publications reconciled. Recurring BET behavior and broader capacity cases remain.|
|Data integrity|Yellow|No duplicate release or service day, matching backup and protected completions. Some old responsibilities require human disposition.|
|Management reporting|Yellow|Monthly denominators, equipment weighting and Excel samples match. Historical tree interpretation and incomplete reporting remain important.|
|Organizational hierarchy|Yellow|Multiple levels and promotions work through Manager links. No separate title privileges or fully tested successor transition.|
|Employee lifecycle|Yellow|Three replacements and a returning worker. Nineteen older open visits after retirement and limited staffing variety.|
|Store ownership|Green|Exactly one current owner for each active store at all measured closes and all eleven controlled handoff checks. Service assignment remains separate.|
|Territory planning|Yellow|Map and transfer controls work. Extreme travel survives simple exchanges and rural representation is weak.|
|Route quality|Yellow|Ohio reference routes and independent swaps support straight-line comparisons only.|
|Analytical accuracy|Yellow|Sampled equipment, order, GPS, weighted totals and dates reconcile. Full national data completeness and all team histories unproven.|
|Import reliability|Yellow|Corrected mapping, date and location defects. Concurrent workbook processing still produces busy responses.|
|Export reliability|Yellow|Decoded Excel, PDF, CSV and draft samples plus recovery after failed report. Some PDF and image checks cover structure only.|
|Historical preservation|Green|Current and snapshot counts separated. Every monthly service total and all 2,250 area counts retained. Handoff and restore checks matched.|
|Multi-year operation|Yellow|Continuous 2027–28 state, opening and leap/DST controls. Annual recurrence and full-scale evidence aging need more work.|
|Performance and scalability|Red|Dashboard, search and summary bursts missed goals. Mixed writes returned seven busy responses. Paced reads were substantially better.|
|Data recovery|Green|Two isolated national logical restores and targeted outage/retry tests passed within the local scope.|
|Usability|Yellow|Fewer repeat actions and clearer denominators. Human task completion and source interpretation need observation.|
|Mobile usability|Yellow|Phone and tablet controls exercised. Scrolling, touch-only operation and native devices need further review.|
|Training accuracy|Yellow|Changed guidance and targeted caption review. No full independent lesson audit.|
|Authorization and privacy|Yellow|Current tree, disabled sessions, peer denials, personal routes and GPS restrictions sampled. Exhaustive permission combinations unverified.|
|Production readiness|Gray|No production-equivalent platform, live provider verification or sustained hosted trial. National rollout remains on hold.|
|Organizational pilot readiness|Yellow|Conditional on controlled scope, reconciliations, upload coordination and a reviewed handoff process.|

## 12. Development and release status

The base was [8ba3d62](https://github.com/ddombrowski1993/github-readyASM/commit/8ba3d626ad7bc49dd8ec49f8551cd2fcdd12bf9e) on `field-planner-2.0`. The verified [GitHub recovery checkpoint](https://github.com/ddombrowski1993/github-readyASM/tree/checkpoint/national-8ba3d62) preserves it. Reviewed the [reliability](RELIABILITY_AUDIT.md), [hierarchy](MANAGEMENT_ROLLUP_AUDIT.md), [analytics](analytics/README.md) and [schedule email](schedule-email.md) guidance. The branch history records each development checkpoint. Main was left at `b0ed16c`.

Written instructions changed for [everyday operations](everyday-field-planner.md), [visits](personal-site-visits.md), [mapping](workbook-mapping-storage.md), [analytics](analytics/README.md) and [snow](snow-plow-watch.md). The corrected paths keep the existing standard actions. Targeted lesson and caption review found no materially wrong standard sequence requiring a new recording. Videos, narration, chapters, captions and the promotion remained untouched. A future visual refresh could show the new PMT detail and restored comparison filters.

There is no deployment or proposed migration in this work. The legacy Streamlit pages and entry point are unchanged. Shared code retains the existing legacy paths. GitHub deployment workflows and the [Render guide](../deploy/RENDER.md) were checked. The owner confirmed automatic deployment is off. No live Render performance, production queries, external messages, provider calls for the simulation or real user creation were authorized or attempted.

### Final verification

The application changes end at [0c8253e](https://github.com/ddombrowski1993/github-readyASM/commit/0c8253e5e7e6258b96d65012ac0ed0c7f7c8b018). The following report commit contains only documentation. The [history since the checkpoint](https://github.com/ddombrowski1993/github-readyASM/compare/8ba3d626ad7bc49dd8ec49f8551cd2fcdd12bf9e...0c8253e5e7e6258b96d65012ac0ed0c7f7c8b018) includes the [corrected national replay](https://github.com/ddombrowski1993/github-readyASM/commit/1bc655812e2b71529da44bdf407ad7ee1a8b0950), management and source checks, location safeguards and equipment reference correction.

| Check | Result and limits |
|---|---|
|Python tests|798 collected. 791 passed, seven skipped, zero unresolved failures. These are distinct test IDs across the regression suite and targeted reruns, using the latest executed result for each case. The full suite was not rerun in one invocation on the final commit.|
|Skipped cases|Three require a reference XLSM, two require owner-supplied GPS files and one uses opt-in public weather and Census requests. One SQLite fixture lacks PostgreSQL row locks. PostgreSQL concurrency was exercised separately. Legacy unit fixtures do not supply simulation results.|
|Browser evidence|137 tests named with “browser” passed, plus separate responsive, mapping and analytics journeys. One phone legend placement assertion failed once under concurrent suites and passed on repeated runs without changing the assertion. Timing sensitivity remains possible. The reporting draft loss reproduced on its own and passed after correction. See [the phone captures](enterprise-ux.md#keeping-a-validated-file-through-a-settings-change).|
|Build and static checks|React production build passed with entry `index-Gnn8JcNZ.js`. SQL bind safety, five assignment-color tests and eight store coordinate assertions passed.|
|Final replay checks|No missing, invalid, 0,0 or recognizable US-reversed pair was found in the 15,908 stored rows including inactive copies. Later routing changes were exercised in the affected rural controls and a fresh two-year Ohio run. Its 1,970 PMT, 500 BET and 1,000 Calibration stops retained 1,630, 387 and 808 recorded completions respectively. The final national history scan matched the second replay exactly. No third full national run was made.|
|Final browser sample|With December 2028 selected the top Manager saw 15,899 markers, retained the comparison filters and exported 780 technicians and 688 of 816 PMT visits complete. The ASM view showed 530 stores and 26 technicians. A downloaded one-stop mail draft matched the saved order. Both desktop sessions reported no page errors.|

The early broad suite had ten missing browser-build environment failures, a legacy fixture failure and a schedule projection discrepancy. They were checked individually with the required local setup and corrected projection. No production data or external integration was used to clear a skip. The private clusters were stopped after verification. Raw dumps, temporary ledgers and generated source files remain outside Git. Reproduction depends on the recorded seed, inputs and scripts.

### Separately authorized release path

1. Select the reviewed development commit and keep the verified checkpoint. Complete the pilot conditions above and approve a staging trial with the intended capacities and role matrix.
2. Follow the [existing deployment procedure](../deploy/RENDER.md) on the separately approved staging target. Validate the database instance identifier and schema state before any change. This patch requires no new database migration. Rehearse rollback of the application and restoration in isolation.
3. Only after explicit production approval and a verified backup, manually deploy the approved revision using the established build and start commands. Never run this simulation against the hosted service.
4. Check health, sign-in and sign-out, ownership and denied peer access, current totals against a known authorized sample, schedule preview, supported exports, unsent drafts and the legacy entry. Verify existing sessions after a role change in staging. Monitor errors, memory, pool pressure, busy responses and request latency. Stop rollout on a mismatch or loss of availability, retain the evidence and use the approved prior application revision. Database restoration requires its own decision.
