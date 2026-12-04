# Field Planner 2.0 local preview

In Ubuntu/WSL, open the repository root and run the commands below. The temporary copy keeps npm installs on the Linux filesystem.

```sh
fp_preview="$(mktemp -d)"
cp -r prototype/index.html prototype/package*.json prototype/src "$fp_preview/"
npm --prefix "$fp_preview" ci && npm --prefix "$fp_preview" run dev
```

Open [http://localhost:5173](http://localhost:5173), or use the address printed by Vite if the port is occupied. Select **Open demo** or use the sample credentials shown on the form. Stop the server with Ctrl+C. Run `npm --prefix "$fp_preview" run build` to check the production bundle locally.

The preview binds to loopback and uses synthetic fixtures. The login is a demonstration UI. It has no authentication backend, API, database connection, or real accounts. Only the dashboard and Equipment Reporting are implemented in React. Other destinations are included for navigation review. Weather is identified as unavailable in the preview. Completion colors and monthly data are examples for design review.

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
