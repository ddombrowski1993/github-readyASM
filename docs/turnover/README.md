# New Site Turnover Survey

**Local development assessment · December 28, 2026**

An ASM can walk a property, pause, resume and submit a survey from a phone. Managers can find completed inspections and download reports within their existing reporting scope. Administrators can preview and publish changes to the questions without rewriting earlier inspections. The module is ready for local review. A physical phone trial, organizational acceptance of the sample documents and a separately approved PostgreSQL migration remain release steps.

| To do this | Open |
|---|---|
| Inspect a property | **Additional Tools → New Site Turnover Survey → New Survey** |
| Continue a draft | Search for the store and tap **Continue** |
| Review a store | Use **Turnover surveys** in the store summary, or search the survey list |
| Review multiple areas | **Manager Tools → New Site Turnover Surveys** |
| Configure future surveys | **Additional Tools → New Site Turnover Survey → Edit questions** as an Admin |
| Learn the workflow | **Help & How To → Video 47** or the [written guide](../turnover-walkthrough.md) |

[Illustrated walkthrough PDF](survey-walkthrough.pdf) · [Training film](../../prototype/public/training/47.mp4) · [Captions](../../prototype/public/training/47.vtt) · [47-question map](../turnover-questions.md) · [Local performance study](scale.md)

## Sample reports

The files below use fictional information. Individual reports are available for completed surveys. The filtered Excel register can include an ASM's own unfinished drafts with an explicit draft status. Managed downloads only include completed surveys.

- [Completed Excel form for store 20405](examples/Store_20405_NTI_Survey_2027-01-12.xlsx)
- [Two-page PDF for store 20405](examples/Store_20405_NTI_Survey_2027-01-12.pdf)
- [Consolidated management workbook](examples/New_Site_Turnover_Surveys.xlsx)

## Inspecting a site

The walkthrough uses store information and participation, grounds, exterior equipment, water systems, interior equipment, life safety and a final review. Tapping the section name jumps between sections. A checkmark and a border reinforce selected answers. Quantity fields accept typed digits or plus and minus controls. A blank is distinct from zero. Add notes beside any question.

The supplied corrected workbook was available locally. Version 1 preserves its 46 source IDs and adds only **50, “Does this site have backflows?”**. The original sequence skips 40, 42 and 44. Date and type stay outside the question count. The two original potable well questions, **31 and 48**, appear together with independent answers and notes. Please review whether both are needed long term. The workbook had no dropdown for question 46. The survey uses Yes or No as requested.

The original workbook sequence and question labels remain in the individual Excel submission. All 46 source ID and text pairs and four table headings were compared with the source. The phone uses shorter wording and a separate walking order. Thirteen conditional questions make the original applicable count vary from 34 to 47. The [mapping](../turnover-questions.md) gives every prompt, input, condition and Excel row. Selecting Corporate skips franchise participation. A negative equipment answer hides only its direct follow-ups. A change that makes an answer inapplicable removes that answer and its note from the current inspection. The previous completed inspection remains intact when making a correction.

### Screens from the local application

| Workflow | Full-resolution examples |
|---|---|
| Find or start a survey | [First use](screens/empty.png) · [Basic information](screens/store.png) · [Unlisted store](screens/new-location.png) · [Previous visits](screens/history.png) |
| Walk the property | [Grounds](screens/grounds.png) · [Notes](screens/notes.png) · [CO2 and HVAC](screens/step-10.png) · [Water](screens/step-7.png) · [Restaurant](screens/step-22.png) · [Safety](screens/safety.png) |
| Pause or finish | [Sections](screens/sections.png) · [Connection lost](screens/offline.png) · [Resume](screens/draft.png) · [Missing answers](screens/review.png) · [Completed](screens/completed.png) · [Details](screens/details.png) |
| Change screen size | [WebKit at 320 px in dark mode](screens/webkit-320.png) · [Landscape](screens/webkit-landscape.png) · [Tablet](screens/list-768.png) · [Laptop](screens/list-1366.png) |
| Lead an area | [Filters](screens/managed-filters.png) · [Desktop reporting](screens/managed-desktop.png) |
| Revise the questionnaire | [Choice options](screens/admin-edit.png) · [Optional text](screens/admin-optional.png) · [Ordering](screens/admin-mobile.png) · [Desktop changes](screens/admin-changes.png) · [Phone preview](screens/preview.png) |
| Learn on a phone | [Lesson 47](screens/lesson.png) |

### Changing questions

The published template is shared across workspaces. Only administrators with the survey and Admin Controls enabled can publish. **Apply question** updates the local editor. **Preview survey** validates the proposal on the server and opens the same inspection controls using disposable answers. It creates no surveys or template versions. **Publish version** asks for confirmation and checks that the base version is still current. Another Admin publishing first prevents a stale overwrite. Unpublished administrator edits live in the current tab. The editor warns before navigation with changes.

- Add, reword, reorder or move a question to another of the six sections. **Remove** retires the question for future forms. IDs are never recycled across published versions.
- Choose whole numbers, short text up to 500 characters, or 2–8 choice buttons. Choice lists also drive Excel dropdowns. Choices must fit Excel's inline validation list. Notes allow 2,000 characters per question.
- Mark a response required or optional. Progress measures applicable required answers. Optional answers and their notes are included when supplied. Reports distinguish optional omissions, inapplicable questions and IDs absent from a version.
- Select an earlier unconditional choice and one matching option for a follow-up. The editor and server reject broken dependencies. Edit or detach dependent questions before retiring their parent.
- Store number and address keep their required formats and first two positions. Their labels can change. The six sections and a 100-question ceiling keep the form bounded. Moving a question changes the walkthrough sequence. Excel preserves the submission order and appends new IDs.
- New surveys obtain the current form on opening. Existing drafts, completed surveys and corrections retain their questionnaire version. **Revise** starts a separate linked draft. The original remains accessible. A completed correction adds another historical record. Counts describe inspections, including completed revisions, rather than unique stores. No permanent delete operation was added.
- In mixed-version Excel registers, check the **Templates** worksheet for earlier labels, especially after changing an answer type. Notes join by survey ID. For a different business meaning, add a fresh ID.

### Saving and permissions

The editor coalesces responses over 550 ms and keeps one save in flight. A pending request retains its ID and body until acknowledged. The API checks the current row version in a transaction and serializes competing writes for the same inspection. The client reports **Saved** only after the server confirms. A stale version offers a reload with confirmation. A changed store association offers to keep the entered address without linking. A repeated completion cannot insert another record.

Store numbers are five digits at submission. The ASM can start a draft without all five digits. Date or type alone is held while the ASM checks the number and prior history. Use **Save and exit** to keep an early draft. Leaving the page with unconfirmed changes triggers the draft guard. The browser attempts to flush edits on visibility change and retries on reconnection. An open tab can retain disconnected edits. Closing or losing that tab before acknowledgement can lose them. There is no persistent offline cache, service worker or background upload after browser termination.

| Account and scope | View | Create or edit | Export | Publish questions |
|---|---|---|---|---|
| Responsible account in its operational workspace | Own drafts, completions and history | Create, resume, link and revise | Own filtered list and completed reports | Only with Admin permissions |
| Manager, including regional, director and national reporting scopes | Authorized completions and aggregate draft count | Own workspace only, if provisioned | Authorized completed records only | No |
| Admin viewing another workspace | Authorized completed surveys and aggregate draft count | No inspection edits for another owner | Completed records in scope | Yes, subject to enabled modules |
| Unrelated or disabled access | No protected survey access | No | No | No |

The national perspective uses the existing nested Manager relationships. No new VP role was added. Region labels reflect the current hierarchy. Reassignment changes access for subsequent requests. A store transfer does not move the inspection into the receiving account. The original workspace keeps the record and the recorded address. An ASM can link a matching store later without changing this address. Survey creation never creates a store, schedule or transfer.

Management filters apply to completed surveys. In-progress counts reflect the authorized area and ignore store, type and date filters so they do not disclose private draft attributes. An owner hiding a module does not remove authorized management history. Downloaded files are outside the app's subsequent access checks. Use the organization's normal controls when sharing them.

## Verification by scenario

Tests used disposable PostgreSQL, fictional users and stores, private loopback browsers and controlled network failures. The [API suite](../../tests/test_turnover_api.py), [export suite](../../tests/test_turnover_exports.py), [browser walkthrough](../../tests/browser/turnover.cjs) and [national fixture](../../tests/test_turnover_scale.py) preserve the checks.

| # | Scenario | Observed result |
|---:|---|---|
| 1 | Unlisted corporate New to Industry | Created, completed, reopened and exported. Operational directory count unchanged. Later linking kept the original address. |
| 2 | Franchise Changeover | An existing store populated the address. Landscaping and pest participation appeared and were saved. |
| 3 | Absent equipment | The fully reduced example required 34 answers. Hood, fryer and suppression remained independent of restaurant type. |
| 4 | All systems | All 47 answers and all 47 question notes matched PostgreSQL. |
| 5 | Leave and resume | A page reload restored the saved section, explicit zero and note. |
| 6 | Connection loss | Offline status, reconnect and retry worked. The test discarded a real server acknowledgement after commit and verified an identical retry. |
| 7 | Repeated completion | Two clicks produced one completion. Concurrent duplicate API requests returned one stored result. |
| 8 | Repeat inspection | History appeared before another survey started. Separate records survived, including a linked correction. |
| 9 | Transfer | An actual transfer and acceptance moved directory access while preserving the original survey and workspace. |
| 10 | Promotion or reassignment | Admin account changes updated manager access in the signed-in sessions. Previous managers lost detail and download access. |
| 11 | Reports | Tests compared saved records with Excel cells, PDF text, metadata, notes and consolidated columns. Long responses and continuation pages were exercised. |
| 12 | Zero quantities | Zero survived completion and export. Blank values stayed unanswered. |
| 13 | Parent changes | Clearing an applicable condition removed its response and note from active data and exports. |
| 14 | Concurrent ASMs | Separate workspace writes, repeated IDs and stale updates were checked. Stale writes did not replace accepted changes. |
| 15 | Source compatibility | All 46 original IDs including both potable well entries and the single new ID were present. |
| Admin extension | Three questionnaire versions | Preview wrote no records. Reordering, changed response types, edited options and triggers, optional fields and retirement were exercised. Earlier workbook values and extracted PDF text were identical after publication. |

These comparisons establish historical content fidelity. Download files can carry different creation timestamps. The reports were checked by independent readers and visual inspection, without a physical printer or desktop Excel sign-off.

## Regression and performance record

**704 distinct pytest cases passed, seven skipped and no failures remained in the selected scope.** The count combines staged runs and targeted repeats. It is not a single execution of the full repository. Results include the following groups.

| Group | Passed | Skipped | Evidence |
|---|---:|---:|---|
| Existing tests without “browser” in the test ID | 654 | 7 | All 661 selected. The first run had 649 passes, nine skips and three failures. Three passed on repeat after fixes. The two opt-in synthetic scales then passed separately. |
| Existing browser-named cases | 32 | 0 | 25 main regression workflows, two Help workflows and five more distinct integration cases. Repeated cases counted once. 105 other browser-named tests were outside this selection. |
| Survey API and database | 9 | 0 | Private PostgreSQL, including concurrent edits, access, backup, restore and immutable questionnaire versions |
| Survey exports | 7 | 0 | Files compared with saved data, interrupted exports, literal text handling, historical versions and long notes |
| National history and load | 1 | 0 | Two years of fictional survey snapshots across 30 workspaces, with 500 surveys per ASM |
| Survey browser | 1 | 0 | One scenario suite run on both Chromium and WebKit including the revised Admin controls |

The broad pass used an earlier feature snapshot while the Admin editor was being extended. The final version reran the focused survey, layout and Help checks. The production-style Vite build, SQL bind safety check, eight store location assertions and five assignment color tests passed. The existing guide parity check passed. The mobile lesson played, all six chapter links and 54 caption cues were checked, and the desktop player ran end to end at accelerated speed. The promotional video was unchanged.

Existing coverage included PMT, BET, Calibration, scheduling email, report generation, store management and transfer, employee import, equipment, work orders, GPS, mocked weather, attendance, territory mapping, nested management, account administration, personal module visibility, settings, setup, keyboard navigation and Site Visits undo. Additional opt-in checks exercised 90 days of GPS and the 200,402-row operations case. The seven skips comprise three original equipment workbook cases, two private GPS source cases, one live provider case and a PostgreSQL-only locking check in its SQLite parameterization. The corresponding PostgreSQL case passed. New survey persistence and recovery used PostgreSQL exclusively.

### Issues found during verification

- Early temporary test copies omitted existing catalog or page files. Restoring the fixture inputs resolved the affected checks. No changes were made to legacy pages.
- The hybrid restart harness initially omitted the new JSON template. The fixture now copies the template and workspace creation scripts. Workbook restart passed.
- An existing BET test depended on import order. It also failed on the unchanged baseline when its UI was loaded first. The fixture now supplies the same test actor at both import sites. It passed with the UI preloaded. All original assertions remain.
- A survey Help heading extended the page to 420 px on a 390 px screen. Shorter wording passed the 390, 820 and 1440 px layout check. A Stores tooltip dismissal timed out during one contextual Help run and passed in isolation without changing its assertions.
- Early WebKit test navigation interrupted sign-in setup requests. The test now waits for sign-in to finish before changing pages. The final runs checked browser errors and passed. A touch target that could move on input blur now stays in place. The narrow management selector has its own row.
- A changed directory match before first save could strand a new draft. Retrying unlinked preserves the entered data. A connection change after a conflicting save now retains the reload option. Changing managed scope remounts its view to clear prior filters and open records.

Browser tests used emulated widths of 320, 375, 390, 430, 768, 844, 1366, 1440 and 1536 CSS pixels across the workflows, including landscape, light and dark layouts. The walkthrough checked overflow, selected states, notes, targeted touch heights of at least 44 px, section changes, exports and role restrictions. The screenshots were reviewed visually. Actual keyboard appearance, one-handed comfort, sunlight contrast, phone calls, OS suspension and device-specific downloads need hands-on checks. No physical iPhone, Android device or independent human usability study was involved.

### National workload

The final [scale repeat](scale.md) matched all expected regional, director, national and annual counts. Of 15,000 synthetic 2027–28 records, 14,250 were completed and 750 were private drafts. All 283 measured requests succeeded. The national list p95 was 85.59 ms alone and 160.17 ms in a group of five simultaneous clients. National search p95 was 80.49 ms and detail p95 was 30.12 ms. The page query projects summaries without answer and note fields. The UI requests 12 cards per page and the benchmark requested 20. The full-size data was loaded as a fixture. Real editing and publication were exercised separately.

Paired dashboard payloads and SQL counts stayed identical. The small alternating application comparison found an area median of 24.25 ms before and 24.12 ms after, and a managed median of 33.54 ms before and 33.76 ms after. No consistent material dashboard slowdown emerged. A separate 15,000-row Excel rendering run took 16.764 s and produced 45,000 note rows. These are local measurements, without a mobile network or hosted capacity guarantee.

## Run the checks again

Use a clean Linux project environment with the existing API, Python test and React dependencies. Provide the PostgreSQL server and client utilities on PATH as an unprivileged account, plus Playwright for Node and its local Chromium and WebKit binaries. Keep production settings and external credentials out of this environment. Use a fresh checkout and a loopback-only test host. The disposable PostgreSQL fixture makes a private Unix socket directory, disables TCP and stops the cluster at teardown.

```sh
umask 077
unset FIELD_PLANNER_REACT_TEST_URL FIELD_PLANNER_API_DATABASE_URL DATABASE_URL
export FIELD_PLANNER_DISPOSABLE_POSTGRES=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
npm --prefix prototype run build
export FIELD_PLANNER_BROWSER_DIST="$PWD/prototype/dist"
python3 scripts/check_sql_safety.py
python3 -m pytest -q tests/test_turnover_api.py tests/test_turnover_exports.py
python3 -m pytest -q tests/test_turnover_browser.py
TURNOVER_WEBKIT=1 python3 -m pytest -q tests/test_turnover_browser.py
FIELD_PLANNER_TURNOVER_SCALE=1 python3 -m pytest -qs tests/test_turnover_scale.py
```

Set `TURNOVER_SHOTS` to an existing private directory to keep new screenshots. The scale test includes memory, disk and connection guards. For the broader existing checks, use the repository's separate synthetic test setup. Do not point fixtures at operational data or live services.

## Release and recovery

The verified local checkpoint is `checkpoint/turnover-65f5028` at `65f5028632861883d91f241a118246ff0f650a07`. All development commits are local on `field-planner-2.0`. No push, merge, deployment, credential change, production configuration change or production migration took place. Main stayed at `b0ed16c`. The separate security worktree remained on `security/local-hardening-65f5028` at `08f15de`.

| Local commit | Scope |
|---|---|
| `69ea2c9` | Baseline questionnaire, rendering, examples and comparison tests |
| `3e6098e` | Workspace API, database provisioning, template publishing and authorization |
| `81ef8ba` | National scale fixture and measurements |
| `8beff0a` | Training lesson and contextual guidance |
| `e6206d8` | React inspection, management, Admin and browser workflows |
| `b42c199` | Template validation, preview, response formats, optional questions and historical exports |
| `f32d0e0` | Hybrid and BET test fixture corrections |
| `6d5d8bb` | Full Admin editor, draft recovery, reporting scope, instructions and browser checks |
| `0f4e5f0` | Narrow Help heading correction, last application change |

The subsequent documentation commit contains this report and the visual evidence. Run `git log --oneline checkpoint/turnover-65f5028..HEAD` for the complete local history.

1. Before any release, review the [versioned migration](../../database_migrations/react_turnover_v1.sql) and authorize a separate migration and deployment plan. It adds the append-only application template history in public and a survey table plus three lookup indexes in each applicable operational workspace. React workspace provisioning also runs the scoped migration. Missing storage returns an error to prevent partial reports.
2. Preserve the full database, including public and every operational schema, and the matching application revision. Version 1 lives in [the original template](../../src/turnover_template.json). Keep it immutable. Versions 2 and above live in PostgreSQL. An operational Excel backup is insufficient for templates and private drafts.
3. The recovery test dumped a private synthetic database, restored to a different database, reran the migration, and compared all columns of the test workspace survey and shared template tables. Rehearse this in authorized staging with the proposed release before considering production.
4. To examine or build the original code without disturbing the new commits, use `git worktree add --detach ../turnover-baseline checkpoint/turnover-65f5028` in an authorized local workspace. Keep any survey tables and backups intact. A code rollback makes this module unavailable. Removing tables would destroy survey history.
5. Before wider use, verify the store lookup, an interrupted save, Admin preview and publication, an old export, a private draft and a manager filter on real target devices in an authorized staging environment. Confirm that downstream recipients accept the sample documents. Recheck both well prompts with the form owner.
