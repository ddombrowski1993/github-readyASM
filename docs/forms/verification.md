# Verification record

**Field Planner · Forms & Assessments · local development**

These are functional checks against fabricated fixtures. Playwright operated real headless engines with emulated windows and touch. No human usability study, physical handset, production data, mail delivery, live map feed or independent security assessment was involved.

## Acceptance scenarios

| Scenario | Exercise and observed outcome |
|---|---|
| A · Private team | [Membership tests](../../tests/test_forms_membership.py) assigned a five-question survey to two separately provisioned technicians. Both completed it. A peer, the management account and the website administrator initially lacked result access. The owner granted review to one manager, who still could not export. |
| B · National | [Service workload](../../tests/test_forms_scale.py) used an authorized top manager, director and regional levels, 30 workspaces, 780 technicians, multiple restricted accounts and exactly 15,000 stores. Independent expected owners matched. A second preview found 15,000 duplicates. [Report](scale.md) gives underlying counts and timings. |
| C · Coordinator | [API](../../tests/test_forms_api.py) and [browser](../../tests/test_forms_invite_browser.py) workflows covered explicit handoff of a completed inspection. Original notes, workbook and PDF were available when granted. Ordinary website session and dashboard access were denied. Revocation ended access. |
| D · Question family | [Rule tests](../../tests/test_forms_engine.py) exercised six linked levels and each early exit, multiple choice, invalid destinations, notes and photo branches. The [external test](../../tests/test_forms_links.py) exercised a full chain and a parent change. The second attempt had one applicable scored question. Descendants did not affect its score, chart denominator, detail or equipment rows. |
| E · Test | [Lifecycle](../../tests/test_forms_lifecycle.py) used 19 automatic questions plus one manual answer at 80%. Before grading there was no percentage or failure. Scores of 15/20 and 16/20 failed and passed respectively. A third attempt, invalid grade and stale grade were rejected. The reviewer could reach the original attempts after revision. |
| F · Equipment | Four separate unit IDs, serials, JPEGs and media notes survived draft resume. A mismatch between the entered quantity and submitted rows was rejected. Distinct files, repeated fields, worksheet values and PDF entries were checked. See [PDF](examples/Inspection.pdf) and [Excel](examples/Inspection.xlsx). |
| G · Transition | [Scheduled membership](../../tests/test_forms_membership.py) and national fixtures changed a technician, reporting line, store and ASM role. Owners could apply a preview of future work only. Original submitted and started tasks, fixed schedules, individual transfers and original labels survived. Regional access followed the current scope. Unstarted duplicate transfers failed. |
| H · Revision | The lifecycle test published a revised title, changed scoring, added an item and removed an item. Prior answers, notes, attempt results and workbook headers were stable. The old draft resumed on version 1. The [restore test](../../tests/test_forms_recovery.py) repeated the draft check in a restored database. |
| I · Mobile interruption | [Browser script](../../tests/browser/forms.cjs) answered at 390 px, disconnected, observed Waiting for connection, reconnected, awaited Saved and resumed after exit. It deliberately dropped the first successful submission acknowledgement. Repeating Submit yielded one submission. Unconfirmed edits after browser closure remain unprotected by any permanent offline cache. |
| J · Conditional evidence | A failing answer required a photograph. Upload used the real API. Before completion neither an anonymous reader nor the owner could retrieve the draft file. A change to Pass removed the obsolete image from both the final result and the file endpoint. |
| K · First visit | [Browser workflow](../../tests/test_forms_browser.py) created five questions, added a follow-up inline, previewed it, published, previewed assignments, opened an assignment link, responded and opened results. An additional inspection drill-down kept its status constraint and reversed it on Back. Opening and dismissing a linked Follow-Up created nothing. Confirmation produced one task, excluding a private inspection note. This is a scripted usability walkthrough. |

## Browser, link and analytical evidence

- Chromium and WebKit completed the expanded author-to-respondent workflow in 72.05 and 104.53 seconds respectively, including test setup and teardown. Width checks compared the document scroll width with the viewport on each captured step. Guest screens covered 320, 375, 390, 430, 768, 844 landscape and 1366 px. Authoring and reporting included 1280 and 1440 px, the tree and nested editor included 320 px. Dark and light samples and keyboard operation were exercised. The checks do not constitute a full device, orientation, theme and assistive-technology matrix.
- Screens reviewed during development included card spacing, first-template access, nested mobile controls, selected states, progress, offline status, captions, map markers, assignment previews, invitation drafts and drill-downs. Changes included compact single-card layout, restoring scroll after preview, a clearer mobile insert action and distinguishing the selected branch. [Image index](README.md) includes the final examples. PDF pages were rendered and inspected. Workbook samples use approximate cell previews.
- The isolated guest page requested only Forms start, save and submit in the no-upload quiz. The single-recipient case showed one completion. Guest tests cover omitted answer keys and directory options, explicit identity validation, closed, expired and revoked links, disabled public issuance, the automated-entry trap, the per-minute submission threshold, independent QR decoding and prevention of readback with only the shared URL. Browser identity is pseudonymous and resettable.
- [Reconciliation tests](../../tests/test_forms_reports.py) checked summary, group, map, filtered records, summary-only export contents, pending grades, repeat fields, literal text safety and a zero score filter. [Membership tests](../../tests/test_forms_membership.py) cover export permission and [engine tests](../../tests/test_forms_engine.py) cover distinct blank and numeric answers. The [scale report](scale.md) describes the denominator for completion, multi-select bars and graded averages. No national percentage was calculated by averaging regional percentages.
- The [builder benchmark](builder-checks.md) measured the actual component in an isolated Chromium page. A 200-level Tree switch took a median 394.5 ms initially and 144.2 ms with offscreen layout deferral. Not all interactions improved. The machine was concurrently running tests.
- Backups were verified by PostgreSQL custom-format dump and single-transaction restore into a separate disposable database. All Forms rows, including image data, matched before and after migration replay. The restored service denied unauthorized photo reads and revoked links and deduplicated a repeated receipt. See [recovery controls](operations.md).

## Existing application regressions

The [test inventory](test-results.tsv) gives the latest outcome for each distinct Python test. It contains test identifiers, durations and skip reasons, without fixture output or response bodies. Times generally come from pytest's test cases and are not comparable to an individual service call. A rerun replaces the earlier outcome. Alternate browser runs and separate Node checks are not counted twice.

| Existing application group | Result |
|---|---|
| Original tests collected | 836 |
| Dedicated browser shards | 39 + 29 + 33 + 38 = 139 passed |
| Other original cases, including opt-in studies and targeted reruns | 690 passed, 7 skipped |
| Combined regression result | **829 passed, 7 skipped, 0 outstanding failures** |

Coverage included login, recovery, access controls, Admin and Manager interfaces, stores and territories, employee changes and transfers, PMT, BET and calibration schedules, visits and attendance, weather logic, equipment, GPS and work order analytics, email drafts, exports, help, training and the turnover editor, reports and mobile workflow. The original turnover scale fixture also covered 15,000 historical records. Its 20-read measurements after migration had a 14.92 ms median for an ASM survey page, 57.33 ms for a national page and 25.08 ms for the national detail view. These are local observations from the original turnover benchmark. Its socket-only database was separate from the new Forms exercise.

- The initial API shards identified a file route missing a fixture identifier, a training count predating lessons 47 and 48, and a browser check started before compiled assets were ready. The route fixture now exercises a fictional identifier. The training check still counts the original 41 or 43 entries and separately requires both new lessons, yielding 43 for a member and 45 for a manager. A transient mobile navigation timeout passed on the built replay. GPS and disabled-module checks passed on rerun. The final training replay passed both checks. Existing cases were retained. The original browser shards used an integrated build preceding the final Forms refinements. Targeted Forms suites used later builds.
- Seven tests were excluded by their existing guards. Three require a private equipment workbook. Two require the owner's GPS CSV or Daily Report. One calls live weather and Census providers. The SQLite variant of one row-lock test requires PostgreSQL and is intentionally skipped by that test. The PostgreSQL variant ran. No credentials, private files or live responses were substituted.
- **Database qualification.** All new database-backed Forms work and scale simulations used disposable PostgreSQL with local sockets and fictional rows. In running the original application regression suite, pre-existing SQLite unit variants also ran. That portion of the regression run departed from the requested PostgreSQL-only constraint. No existing operational databases were used. A PostgreSQL result should not be inferred from a SQLite-only test.
- The optional original multi-month GPS exercise, 200,402-row operations study and national turnover exercise all passed in the isolated environment. No real employee notifications were sent. Browser sessions blocked off-origin traffic. No independently verified production performance or vulnerability assessment is claimed.

## New Forms checks

All 50 distinct new Python test cases passed. Together with the original regression tests this gives **879 passed and 7 skipped out of 886**, with no unresolved failure in that inventory. The four browser cases, national scale test and 45 service and evaluator checks are counted once each. The separate Node checks and WebKit replays are additional verification.

- The final [national workload](scale.md) passed in 62.38 seconds (51.110 seconds attributed to its pytest case in the inventory), including a 27.25-second consolidated workbook, 100,000 synthetic responses, hierarchy checks and eight simultaneous collection operations at each question count.
- 45 service, authorization, evaluator, template, report, lifecycle and backup tests passed together, including QR decoding. The missing session, key filtering and assignment-transfer checks were rerun in that set. One earlier combined process ended before producing a report. The completed rerun took 138.21 seconds.
- Four separate Chromium workflows covered creation to review, turnover handoff and external invitation, private guest tab and revocation, and recurring membership. The final Chromium replay of the three focused workflows passed in 70.13 seconds. The extended creation-to-review workflow passed separately. Guest revocation was additionally replayed using the normal sidebar with the original page-error assertion in Chromium and WebKit. Early attempts had navigated away from the signed-in owner's page before dashboard requests finished. That browser harness issue was corrected. The expanded end-to-end creation workflow also passed in WebKit.
- Three Node builder tests passed. The production-mode Vite build succeeded locally. Ruff reported no errors for the new runtime Python modules. Prettier checked the new Forms frontend and browser scripts. Git whitespace checks treat the generated PDFs and workbooks as binary artifacts.
- Video 48 and its captions passed the existing catalog and playback checks described in [training evidence](training.md). The six executive brief pages were rendered and visually inspected. Both sample workbook archives passed integrity checks. The field guide, reports, sample downloads and images are local files.

The final export adjustment was checked by replaying all three reporting tests in 11.29 seconds. A dedicated 501-store fixture verified the overview limit notice and all 501 detail rows. The earlier national measurement used fewer than 500 groups and preceded this notice.

## Source, integration and recovery

| Reference | Verified Git object or location |
|---|---|
| Repository and untouched starting worktree | `/mnt/c/Users/Daniz/Desktop/NEWFOLDERSSASM/github-readyASM` |
| Enterprise common ancestor | `65f5028632861883d91f241a118246ff0f650a07` |
| Remote field-planner-2.0 | `b6277ecf184abc4394473f809a4618fb55efba57` |
| Local field-planner-2.0 including preflight | `eb998b9bea3491c76d172fe93b284d1dee471612` |
| Security worktree | `/home/aniz/field-planner-security` on `security/local-hardening-65f5028` |
| Local security head | `08f15de33730201364427c68b6b0d13ac7f89c39` |
| Recovery branches | `checkpoint/forms-20261228-eb998b9` and `checkpoint/forms-security-08f15de` |
| Local integration merge | `933ccf888182199a60bf1e08629a68397ce5ba56` |
| Development worktree and branch | `/tmp/fp-forms` on `forms/assessments-20261228` |
| Remote main | `b0ed16c13397ba4045b98281a62056dd260fde65` |

GitHub advertised the same two remote heads before and after development. The clean starting survey branch is one local commit beyond the remote survey reference. Both local starting tips are ancestors of the isolated work. The security project merged without a conflict in that worktree. The original worktrees were rechecked clean. No merge into main, push, deployment, hosted database access, change to credentials, Render configuration or independent Streamlit website was performed. Repository history alone does not establish external business sign-off. The branch in the common local repository retains the work if the temporary checkout is removed.

The following commands are read-only and include the delivery documentation commit itself.

```sh
git rev-parse forms/assessments-20261228
git log --first-parent --reverse --format='%H %s' eb998b9..forms/assessments-20261228
git worktree list
```

### Implementation commits

```
933ccf888182199a60bf1e08629a68397ce5ba56 Integrate local security hardening with turnover migration in isolation
f075e861af11778d9914a00dccfb3a2a6a928b26 Record project gates and verified survey and security baselines
bcb9b839e6560d2a25bda597338360e75505248e Build editable section and branch views, operational templates and assignment preview
a17bb2315916e4f1efe57b265b12a4c92ed6ea7f Evaluate branches, repeating records and grades against one versioned questionnaire schema
c2b7f5abcb4828a4a4eccee63d1fed4c5d076797 Teach the new workflows with contextual Help and narrated lesson 48
d74032838095714769205c4b49233cf7dfc3a313 Persist versions, scoped responsibilities, form-only credentials and protected response collection
68a051e63ddb86e8bef9fde028e71acb5955b630 Integrate authenticated workspace, external form and portal, reporting and mobile recovery
bd6a5527c2e070ffe611a481762a29beb65e83e4 Validate branch paths and dependencies and support triggered evidence and notes
7e6d16303e970dc680e8f22a1dbbff3cd0488866 Preview and confirm membership changes for future recurring responsibilities
389c029652de5c1dbf09ce2a8d54e13b3a7a126a Connect lessons, optional review follow-ups and rehearsal to response workflows
065d4184f6e218219cba4195d91817254f238343 Cover new file routes, isolated collection and the expanded training library in regression checks
0805e9c08bb9e52dd25da9a1ab3f2ac1226632e2 Prove full Forms backup recovery and migration replay on a separate disposable database
5e8da9f845294829e7d95f10f41fb13be6661b07 Reduce offscreen layout work in deep trees and measure real Chromium interaction times
e446a27028828f39501c330716f78d3c75c2963b Preserve replaced drafts privately and reconcile version filters, retakes and report totals
4d8b6d2993c2feb82c6a9dde8f9084b798d8ae83 Open signed-in assignments by period and store from a personal invitation
a02e5096093ae5a6e33202e0c30f53e3d8191370 Keep keys out of public template copies and enforce current roster, upload and collection boundaries
f9560a79a718bfc7b7d40f62df81a5e907db54c1 Exercise the national responsibility ledger and include fictional report samples
ee3dfeb377dc60a69671e6a41f691416e1d25ec1 Offer operational handoff only on inspections and exercise filtered drill-down and task confirmation
e7a54e9fd985a7ee52cd54eb43c6f75cdee70536 Format Forms code and tests consistently for ongoing maintenance
08110e59b5bdd25a72a479ab1a5816a34217eb93 Order membership changes by period and verify guest privacy, invitation drafts and replacements in Chromium
52c409cc3dfe3401975867bf33040c402be86294 Record responsive and browser evidence and exercise revocation through normal owner navigation
2dcacb776ba17e3dad15ccf6fa88117185968011 Explain the 500 group summary limit and retain every matching workbook detail row
```
