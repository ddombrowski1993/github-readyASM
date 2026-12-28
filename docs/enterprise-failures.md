# Interruptions, recovery and repeat submissions

The separate recovery control uses a newly initialized, socket-only PostgreSQL database with one fictional area. Its five technicians cover 60 stores. The [runner](../scripts/enterprise/failures.py) registers the hierarchy, imports January 2027 analytics, publishes the first half of 2028 for both PMTs and attempts a February 2027 report upload. The reporting calendar is deliberately separate from the PMT release window. These are additional failure controls outside the national lifecycle.

## Outcomes

| Failure introduced | Observed behavior and check |
|---|---|
| Exception after PostgreSQL executed a PMT stop insert, before commit | HTTP 503. The earlier state in 12 tables matched exactly. Resubmitting the reviewed plan saved 60 distinct expected technician and store pairs in one run. An additional click returned 409. |
| Excel file cut to the first 200 bytes | HTTP 400 with an error message. A complete workbook still validated. |
| Exception after the new equipment detail insert, before commit | HTTP 503. No partial receipt or detail rows remained. The previously saved schedule and January data were unchanged. |
| Database-backed ASM session expiry between workbook review and resubmission | Dashboard read and upload confirmation both returned 401 with “Sign in to continue.” A new login worked. The old cookie still failed after the application restarted. |
| Private PostgreSQL server stopped with the application still running | Health, dashboard and equipment confirmation each returned 503. After restarting PostgreSQL, the same valid session loaded the 60-store dashboard and earlier data matched. The corrected run took 0.195 seconds from issuing the start command through health and dashboard readback. This is one local observation. |
| Successful equipment confirmation with its response discarded at the ASGI boundary | The server finished with HTTP 200. The test client received a connection error. Exactly one February snapshot joined January's retained snapshot. After application restart, retrying the same confirmation returned the retained ID and `created=false`. |
| Interrupted equipment report query | The initial response was HTTP 500 without a file. After correction the response was HTTP 503 with “Workspace data is temporarily unavailable.” An immediate retry produced Excel and PDF reports containing all 24 expected work order IDs. |

**Correction of a reporting error, medium impact.** A database exception during the equipment detail read was wrapped by pandas. The existing handler recognized only the original SQLAlchemy exception type. The React API now routes both database error types through the same safe response. Managers get a temporary unavailability message. No query text, internal exception details or partial download is sent. The [regression](../tests/test_enterprise_recovery.py) triggers the read failure in a separate PostgreSQL fixture and checks the response and the contents of the subsequent two-row workbook.

The final comparison covered exact row values for stores, employees, teams, schedules, schedule items, PMT runs, equipment snapshots and orders, ticket snapshots and uploads, GPS batches and events. It retained 60 PMT stops, two equipment snapshots and 48 detail rows, 13 ticket snapshots and 16 GPS events. February had 12 closed and six open eligible jobs, plus six excluded records. The regional dashboard still reported 60 stores with no missing area. Sequence gaps after rollback are permitted.

## Scope and reproduction

Use Linux, the project test requirements, PostgreSQL 16 tools on PATH, an unprivileged user and normal Python assertions. Run from the repository root with no application credentials, remote database settings or test database URL.

```sh
python3 -m scripts.enterprise.failures
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q \
  tests/test_enterprise_recovery.py tests/test_enterprise_analytics.py::test_monthly_source_replay
```

The runner accepts no cluster path. It allocates a new private lab, checks the database directory before the outage and stops that lab on exit. It leaves the stopped synthetic files in the printed private temporary directory. The independent pytest fixture cleans up its own cluster.

The insert and read exceptions are controlled SQLAlchemy injections. The lost reply uses an in-process test transport. Session expiry is simulated by moving the test user's expiry into the past. The database interruption is a real controlled fast shutdown and restart with no in-flight transaction at shutdown. The application restart creates a new ASGI application and connection pool in the same Python process. This exercise does not measure abrupt host loss, an actual browser network outage, a production recovery time objective, or every possible commit boundary. Treat uncertain submissions individually. Check the saved result before resubmitting any operation whose duplicate handling has not been verified.
