# Verification, recovery and local change record

## Baseline and isolation

The baseline was the clean local and GitHub development commit `65f5028632861883d91f241a118246ff0f650a07`. The recovery branch `checkpoint/security-65f5028` was created and verified before the isolated worktree was checked out. A new Vite build produced `index-Gnn8JcNZ.js` and the public media check compared the build directory with the previous signed-off assets. No frontend application files changed.

Before application edits, **21 selected functional tests passed** against the clean code. They included live reporting changes, workspace and module controls, backup scope, administrator changes, recovery and registration, session revalidation, undo permissions, directory forms, attendance, navigation, BET and Calibration publication, and saved email and clipboard workflows. The preliminary timing run completed 111 calls. The previous project's 791 passes were historical context. This project did not run every old test twice.

All new operational database tests used PostgreSQL 16.16 with TCP listening disabled. The tests created synthetic records inside private temporary directories. The API fixture creates a fresh database for each case. Separate local test databases covered the older BET, PMT and equipment PostgreSQL variants. Existing SQLite unit variants were retained as originally written. Their results provide no evidence of PostgreSQL locking. The same-origin browser server was bound to loopback for testing. Provider traffic was blocked or replaced by local responses. Secret stores, the production instance and real operational files were outside the test scope.

## What changed

| Revision and files | Original behavior and reason | Change and evidence |
|---|---|---|
| `b8fa8a6` · [smart_import.py](../../src/smart_import.py), [store_import_mapping.py](../../src/store_import_mapping.py), [react_pmt_assignments.py](../../src/react_pmt_assignments.py) | A parser failure put user-supplied workbook or sheet labels and exception details into technical logs. A traceback was also assembled for the internal scan result. These can include source information irrelevant to support. | Only the React store, employee and PMT assignment adapters request private diagnostics. Existing messages for the importing user remain. The error record retains the operation phase and exception class. Six synthetic open and sheet failures checked the formatted record, arguments, exception attachment and user message. The default legacy scanner path is unchanged. |
| `b8fa8a6` · [react_api.py](../../src/react_api.py) | Exceptions constructing the database engine could carry a driver-supplied configuration value in startup diagnostics. An injected library error reproduced this without opening any database. | Known initialization exceptions stop startup with the same generic database setup explanation used for other database setup failures. The driver message is suppressed in the rendered traceback. There is no fallback or change to normal connection handling. This is a targeted fix, not a universal sanitizer. |
| `b8fa8a6` · [diagnostic tests](../../tests/test_security_diagnostics.py) | No direct marker assertions for these paths. | The same seven checks failed on the original source and passed after the correction. An additional ten related import cases passed in the PostgreSQL-enabled run. A preliminary restricted launch had six fixture setup errors before PostgreSQL was available. The socket-enabled rerun used the same assertions. |
| `20c2af7`, `3c8f5ec`, `0d621cf` | Additional evidence needed on account changes, file cleanup and training. | [Four account tests](../../tests/test_role_lifecycle.py), [four file controls](../../tests/test_security_files.py), [two media tests](../../tests/test_public_training.py) and [browser walkthrough](../../tests/browser/public_training.cjs). No production controls or configuration files in these commits. |
| `3517b60`, `c95fb9f`, `dbd3c47` | Needed repeatable timings, package checks and large workbook comparisons. | [Timing runner](../../scripts/enterprise/security_perf.py), [inventory](../../scripts/enterprise/security_inventory.py) and [workbook checks](../../scripts/enterprise/security_workbooks.py), with sanitized documentation. |

The first tracker commit is `06a0cab`. Use `git log --oneline checkpoint/security-65f5028..HEAD` in the security worktree for the complete change record, including subsequent evidence-only commits. Use `git diff --name-status checkpoint/security-65f5028..HEAD` for the full path list.

## Operational file checks

The workbook replay builds Excel files in memory with an instructions tab and an operational worksheet. It compares every expected employee identifier and full name, each five-digit store number and its PMT assignment, the selected worksheet and input order. There is no database write in this comparison. The original and adjusted versions each returned **780 employees, 15,000 stores and 15,000 assignments** with every compared value matching. Timing includes the reader and mapping review. It excludes creating the workbook. This is independent of the API measurement of equipment and work-order uploads.

The browser and API tests also cover roster and location changes, PMT releases and reconciliation, BET and Calibration plans, attendance, private visits, equipment and work-order reporting, GPS, map interactions, exports, schedule drafts, portal entry and settings. See the [browser findings](browser.md), [role matrix](permissions.md) and [measured workload](performance.md). This review retained the published operational definitions, territory ownership and carryover rules. It did not repeat the national two-year scheduling simulation.

## Recovery rehearsals

**A fresh three-month simulation and restore.** From January to March 2027 the quick fixture retained 500 stores, 26 technicians, 500 assignments per service and three attendance entries. It exercised PMT changes and carried both recorded and unfinished work. The quiescent archive opened successfully. The restore used a separate database. All 190 application tables, 2,416 total rows by table counts and two order-independent value checks, and 161 sequence last values agreed. The comparison included 70 audit entries, 1,690 schedule item rows including history and 13 schedule rows. The application then returned matching leadership results. Dump and archive listing took 0.55 seconds together and restore took 6.37 seconds. Validation time was separate.

**A fresh 60-store interruption replay.** The [failure runner](../../scripts/enterprise/failures.py) verified that an exception before committing a PMT publication left prior values unchanged. A retry saved 60 distinct intended stops and an extra submission returned a conflict. A truncated workbook failed validation. An interruption inside the import transaction rolled back. Discarding the successful response and confirming again returned the original receipt. Expired sessions remained invalid after restart. The selected dashboard and uploads returned temporary unavailability during the local database stop. Restart to health and dashboard readback took 0.404 seconds in this observation. A reporting interruption returned 503 with no partial file. Excel and PDF retry contents matched the expected 24 records.

The final comparison preserved earlier operational rows and retained two equipment snapshots, 48 equipment rows, 13 ticket observations and 16 GPS events. The later evidence had 12 closed and six open eligible orders. The test checked the regional dashboard and the underlying values in 12 tables. These are local logical restoration and application recovery results. They do not verify hosted backup encryption, restore privileges, point-in-time recovery, recovery objectives, independent authenticity or availability of external assets.

## Reproduction

Use clean, unprivileged Linux copies with no live databases, credentials, application settings or reference data. Use a private temporary location for generated artifacts. Disable external traffic at the environment level while permitting loopback and local PostgreSQL sockets. Install the existing dependency set and local testing tools ahead of time. The project used Python 3.12, PostgreSQL 16 tools on PATH, pytest, httpx2, pypdf, a locally built React distribution, Playwright and an H.264-capable local Chromium binary. Use the paths specific to the local environment. Keep Python assertions enabled. Never direct a test URL at an existing deployment.

```sh
umask 077
export FIELD_PLANNER_DISPOSABLE_POSTGRES=1
export FIELD_PLANNER_BROWSER_DIST="$PWD/prototype/dist"
python3 -m pytest -q tests/test_security_diagnostics.py tests/test_security_files.py \
  tests/test_role_lifecycle.py tests/test_public_training.py tests/test_import_regression.py
python3 -m scripts.enterprise.security_workbooks
python3 -m scripts.enterprise.failures
python3 scripts/check_sql_safety.py
node tests/store_point.mjs
node tests/assignment_colors.mjs
```

Use the [browser instructions](browser.md) for the additional local browser binary. Use the [enterprise quick run and restore](../../scripts/enterprise/README.md) for database recovery. Stop the matching private server after inspection. Keep raw logs, session data, backup files and downloaded reports private. Use the [benchmark instructions](performance.md) for before-and-after comparisons with the same runner in both temporary source copies.

For broader coverage run `python3 -m pytest -q tests` with the disposable fixture, local build and isolated environment. The older PostgreSQL variants separately opt in with `BET_TEST_POSTGRES_URL`, `PMT_TEST_POSTGRES_URL` and `EQUIPMENT_TEST_POSTGRES_URL`. Only generate those settings at runtime using a newly created local, private, TCP-disabled test database. Never substitute a hosted URL or persist the settings. Leave public-provider and private-file tests disabled without separate approval. Run browser-heavy work sequentially on a constrained workstation. Review any skipped cases and investigate failures before accepting the result.

## Local recovery procedure

1. In the security worktree check `git status -sb`, `git rev-parse HEAD` and `git rev-parse checkpoint/security-65f5028`. Preserve any subsequent uncommitted edits separately. The checkpoint must resolve to the full starting SHA above.
2. The untouched development checkout is already at the baseline. For a new comparison without changing either checkout, use `git worktree add --detach ../field-planner-security-baseline checkpoint/security-65f5028` with an unused destination.
3. If the owner decides to reverse only the application changes, create a new **local** branch from the reviewed security tip in a clean worktree and use `git revert b8fa8a6` there. This reverses the diagnostic fixes and their dedicated test file together. Do not reset an existing checkout. Re-run unchanged functional, import and recovery checks. Keep the security branch intact for review.
4. No database or configuration rollback is required. No push, merge, credential operation or deployment forms part of these steps.
