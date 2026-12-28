# Field Planner reliability audit

Started 27 December 2026 on `field-planner-2.0`. GitHub checkpoint `checkpoint/field-planner-audit-20261227-8aa6359` and branch both resolved to `8aa6359a3a1dd445ddbb3e3567fe3d01febb0d0a`. The separate main branch was at `b0ed16c13397`.

## Progress tracker

| Area | Evidence planned | Status |
| --- | --- | --- |
| Reproducible build | Tracked files in clean directories, lockfile install, production Vite compilation | Baseline passed, identical entry asset from both builds |
| Accounts and access | Registration, recovery, session expiry, roles, settings, managed workspaces, module visibility and navigation | Baseline running |
| Inventory and staffing | Repeated workbooks, employees, assignments, ASM handoffs, maps, scenarios, concurrency | Baseline running |
| Scheduling and operations | PMT, BET, Calibration, route order, drafts, publishing, absences, history, calendar boundaries | Baseline running |
| Field workflows | Site Visits, saved routes, Field Mode, tasks, deferred work, landscaping, weather, snow and GPS | Baseline running |
| Reporting | Dashboard, leadership, equipment, orders, carryover, calculations, exported bytes | Baseline running |
| Compatibility | Existing and fresh schemas, repeated migrations, backup, release checks, API, legacy navigation | Under review |
| Help and training | Contextual links, video controls, captions, desktop and touch | Baseline running |

The baseline contains 737 collected cases. Each browser test uses a local React build. PostgreSQL tests use disposable socket-only instances with isolated fixture databases. Unit fixtures also use temporary SQLite and in-memory data. No production credentials or operational databases are needed. A passing build alone is insufficient evidence of working workflows.
