# Integrated operations checklist

Work is local to `field-planner-2.0` in ddombrowski1993/github-readyASM. Recovery branch `checkpoint/operations-76e5ddf` preserves the clean starting revision. See [React parity](react-feature-parity.md) and [GPS release notes](gps-and-report-exports.md).

## Implemented and verified

- [x] **Evidence and map** · `92a486d`, `8ccc0d4`, `a8bbfcf`, `d10edab`. The saved route still shows ten stops. Remaining work showed six, including five with open work and one evidence gap. Five mapped plus one unlocated. Overlapping markers were selectable. Verified distinct January and April outcomes at one store, prior and current assignments, next visits, overdue filters and rejection of stale downloads. Checked Excel, PDF and HTML for the single open order at original stop 9, remaining stop 1.
- [x] **Repair** · `9595628` through `c494a40`, `2044f1f`, `5a0c995`, `23abc02`, `253f224`. Four complete, three covered, two moves and one unknown accounted for all ten obligations. Stale previews failed. Concurrent confirmations produced one success and one conflict. A separate phone test withdrew three redundant visits and exported exactly five changes. The second ten-stop case produced three move candidates after deferral and other coverage. In `322173a`, earlier review groups repeated backlog records by store and cycle, preserves their months and rejects stale confirmations. Mobile and disabled-module checks passed. In `7b2d369`, departure preview also verified 8 → 6 and 0 → 2 stops, straight-line mileage, missing coordinates and a one-stop workday limit.
- [x] **Final evidence** · `205fc99`, `b92d425`, `669026c`. All five January outcomes matched. Deferral survived login. Combined, monthly and dated returns dispatched one order. Corrections invalidated stale downloads. Saturday and Calibration conflicts blocked dated returns. In `dcdbbf3` a January order was also linked to an existing April visit or added as a separate return in another published run in the release cycle. Only the receiving schedule changed. Archiving the original blocked dispatch.
- [x] **Scenarios** · `7f022f4`, `7a52890`. Five uncovered stores, four slots and one unresolved. Selected two moves, reopened and undid them. Tested alternative scenarios, team totals, publication conflicts and rollback. In `fe0f99a`, comparison matched 13 known open orders and five affected visits. Newly approved full-period leave blocked stale publication.
- [x] **Reporting** · `c750701`, `de9a400`, `4f402fa`, `f2b2752`. Matched gains were +6 and +20 percentage points with 12 and 10 newly shown complete. A transfer alone gave zero gain. GPS measured 90/300 minutes, or 30%. Tested filters, targets, exports, pagination and Back.
- [x] **Contacts, search and controls** · `598cda2`, `abab822`, `0a98d6e`, `74cfbdb`. Verified shared store and warehouse number 101, reverse links, GPS remapping, keyboard shortcuts, touch, workspace isolation and disabled modules. Shared search returned zero records with every module off.

## Regression evidence

Disposable PostgreSQL 16 and synthetic fixtures only. Targeted cases in `tests/test_react_api_postgres.py`, `tests/test_gps_api.py` and 22 passing GPS metric and equipment comparison unit tests. Chromium exercised three roles and 390, 820 and 1440 px layouts. Local screenshots are in `/tmp/fp-ops/before` and `/tmp/fp-ops/after`. External map tiles were blocked. Vite production build passed with a large chunk warning.

At 501 stores and 200,402 order rows, local API times were 1.66 s for map data, 4.24 s for checklist filtering, 2.19 s for Excel and 8.03 s for comparison. Two searches over 100,001 synthetic orders took 0.34 s together. These are local measurements.

## Limits and next actions

- [ ] Continue manual review for cross-cycle returns, ambiguous split visits, missing release dates and legacy drafts without complete store lists. Earlier runs remain read-only in departure review. Split ownership is selected in redistribution before repairing the published schedule. Partial staffing capacity requires an override.
- [ ] Source snapshots lack verified completion actors, event times, worked days and complete historical assignments. Daily closure rates and individual credit stay unavailable. GPS travel remains in GPS. No live geocoder, private source files or first-time human usability sessions were tested.
- [ ] Before any release, review the optional [decision migration](../database_migrations/pmt_equipment_review.sql) and [rollback](../database_migrations/pmt_equipment_review_rollback.sql). Repeated install, rollback retaining history and reinstall passed in isolation. Verify live deployment settings and authorization before pushing. No production actions were taken.
