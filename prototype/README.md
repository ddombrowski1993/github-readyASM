# Field Planner 2.0 integration

The React build now requires the same-origin Python API. It uses real application account hashes and workspace authorization and reads dashboard counts and employee/store directories from PostgreSQL. The directory endpoints support limited, audited employee contact and store-name edits. React also shows published and historical PMT runs, downloadable schedule tables, route and territory overlays, uploaded Equipment Reporting summaries, the current Work Order Analytics register, and searchable Follow-Ups, Deferred Work Orders, Site Visits, and Call-Off/PTO registers. Equipment Reporting supports workbook validation and transactional snapshot import. The original Streamlit entry point remains independent.

[Personal Site Visits](../docs/personal-site-visits.md) covers route planning, check-ins, corrections, privacy and the training video. For an existing workspace, run the [personal visits preflight](../deploy/RENDER.md#personal-site-visits-on-existing-workspaces) before release. New React workspaces receive the same tables during provisioning.

## Local integration setup

Use a disposable PostgreSQL fixture or an approved isolated copy with a distinct database instance ID. Apply `database_migrations/react_api_sessions.sql` only after confirming the target. It adds the server-side session table and leaves existing account rows intact. Apply `database_migrations/react_attachment_content.sql` to the isolated database to enable PDF, PNG, and JPEG uploads on Follow-Ups and Deferred Work Orders. It adds workspace-local binary storage beside the existing metadata. Provision that storage for newly created workspaces before enabling their uploads. An old attachment entry can only be made downloadable when its original file bytes are recovered and imported into that workspace. The local integration explicitly rejects the production database instance ID.

From the repository root, using an activated Python environment:

```sh
python -m pip install -r requirements-api.txt
fp_frontend="$(mktemp -d)"
cp -r prototype/index.html prototype/package*.json prototype/src "$fp_frontend/"
npm --prefix "$fp_frontend" ci && npm --prefix "$fp_frontend" run build
mkdir -p prototype/dist
cp -r "$fp_frontend/dist/." prototype/dist/
```

Set `FIELD_PLANNER_API_DATABASE_URL` securely to the isolated PostgreSQL connection. Set `FIELD_PLANNER_DATABASE_INSTANCE_ID` to the isolated database's actual instance ID and `FIELD_PLANNER_API_ORIGIN=http://127.0.0.1:8000`. Start the same-origin server with:

```sh
python -m uvicorn src.react_api:production_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` and sign in with an account in the isolated database.

## Reproducing the PostgreSQL and browser checks

Run from a clean checkout as a non-root user on a Unix host with PostgreSQL 16 server and client binaries on PATH. The application server need not be running. Use the production build from the steps above. The tests generate fixture accounts and use local test servers. Install the test dependencies in an isolated environment.

```sh
python -m pip install -r requirements.txt -r requirements-api.txt pytest httpx2 pypdf xlwt
fp_browser="$(mktemp -d)"
npm --prefix "$fp_browser" install playwright@1.51.1
"$fp_browser/node_modules/.bin/playwright" install chromium --only-shell
export NODE_PATH="$fp_browser/node_modules"
unset FIELD_PLANNER_REACT_TEST_URL
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 FIELD_PLANNER_BROWSER_DIST="$PWD/prototype/dist" \
  python -m pytest -q tests/test_react_api_postgres.py
node tests/assignment_colors.mjs
node tests/store_point.mjs
```

The opt-in fixture starts a PostgreSQL cluster inside a private temporary directory under /tmp with TCP disabled. It creates a separate database per case, drops that database during teardown and stops the cluster at session end. No existing database or connection string is needed. To run just one test against a manually prepared fresh database, omit the disposable flag and set FIELD_PLANNER_REACT_TEST_URL to that database on a local field-planner-react-test.* Unix socket. The two modes are mutually exclusive.

Chromium needs its system libraries and local loopback access. Omit FIELD_PLANNER_BROWSER_DIST for backend-only testing. The public-city weather and Census check is skipped unless FIELD_PLANNER_PUBLIC_CITY_CHECK=1 is explicitly set. The separate source XLSM reconciliation checks in tests/test_equipment_reporting.py require the original workbook and its matching ASM.

## National validation

Read the [national pilot assessment](../docs/enterprise-assessment.md), [monthly tracker](../docs/enterprise-progress.md) and [socket-only replay instructions](../scripts/enterprise/README.md) before repeating the simulated lifecycle, load or recovery exercises. Keep generated data and reports outside the checkout.

## Release architecture

The Render configuration uses the same-origin gateway described in [the deployment runbook](../deploy/RENDER.md). React provides the integrated workflows and links to the complete original Streamlit pages for tasks still served there. Both use the same PostgreSQL database and the gateway checks both internal applications. The production URL remains the existing Render URL.

## Phase 1 application inventory

| Current entry point | Workflows to preserve | Existing Python to reuse or extract |
| --- | --- | --- |
| `app.py` and `src/utils.py` | Sign-in, registration, password reset, app role and workspace selection, dashboard, manager roll-up | `src/auth.py`, `src/auth_diagnostics.py`, `src/database.py`, `src/manager_rollup.py`; extract dashboard composition from Streamlit |
| Employees and Call-Off/PTO | Employee records, role and team filters, deactivation/assignment handling, attendance and leave calendar, summaries and import/export | `src/employee_deactivation.py`, models, employee and attendance page handlers |
| Stores and Areas & Maps | Store records and search, upload/import/export, coordinates and geocoding, independent PMT/BET/Calibration territory and assignment layers, polygon selection, rebalancing, assignment history and maps | `src/maps.py`, `src/geocoding.py`, `src/geo_coverage.py`, `src/smart_import.py`, `src/city_anchors.py`; extract UI-bound map mutation logic |
| PMT Monthly Scheduler and View Schedule | Assignment import or selection, draft generation and route ordering, map review, overlap and publish rules, cycles, reconciliation, carryover/backlog, edits, history, team exports; published views for all supported work types | `src/pmt_schedule_reader.py`, `src/pmt_redistribution.py`, `src/pmt_carryover.py`, `src/pmt_carryover_map.py`; extract PMT algorithms living in the scheduler page and preserve their outputs. Keep manual drag ordering from `pmt_route_order.py`. |
| Scheduler, BET Service Tracker, Calibration Scheduler, Landscaping Map | BET schedule generation and management, BET overview/service completion/map/history, calibration planning/management/export, landscaping maps and scope | `src/scheduler.py`, BET service/store/reporting/map modules, `src/landscaping.py`; extract embedded Calibration logic |
| Analytics page | Work Order Analytics upload, overview, daily, technician, category, duration, cancellation, explorer, history and settings; Equipment Reporting snapshots, organization and team scoped rollups, technician/store/equipment/work-order breakdown, planned-store heatmaps, comparison and exports | `src/pm_work_order_analytics.py`, `src/equipment_reporting.py`, `src/equipment_reporting_store.py`, `src/equipment_reporting_schedule.py`, `src/equipment_reporting_exports.py`; keep weighted rollups, scope and thresholds |
| Follow-Ups, Deferred Work Orders, Site Visits | Follow-up status and priorities, attachments; work order upload, assignment, completion and reports; visit year plans and records | Existing page operations, `src/imports.py`, models and upload handling in `src/utils.py` |
| Reports and Weather | Report templates, filters and manager rollup reports, Excel/PDF downloads, weather and alert workflows | `src/exports.py`, `src/pdf_reports.py`, `src/weather.py`; extract report page orchestration |
| Settings, Admin Controls, My Profile, Help | Account controls, managed access, backup, city anchors, diagnostics, audit activity, profile and help. Preserve permission guards for destructive controls. Review Manager Playbook content alongside help and manager flows before migration. | `src/auth.py`, `src/auth_diagnostics.py`, `src/database.py`, `src/anchor_store.py`, page-level permission entry points |

## After visual approval

Introduce server-side endpoints incrementally. Authorize each request, resolve the workspace on the server, and scope database access and cache keys to that workspace and applicable permissions. Reuse the existing Python data access, calculations and write paths. Compare API outputs, maps, schedule ordering, reports and exports against the current application with isolated fixtures. Confirm credential rotation preserves the required database permissions and establish durable attachment storage before any production release. The existing deployments continue serving the current application.
