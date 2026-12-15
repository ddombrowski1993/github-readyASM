# Integrated operations checklist

Starting point and recovery branch `checkpoint/operations-76e5ddf` on field-planner-2.0. Clean checkout, one worktree, origin ddombrowski1993/github-readyASM. Render's documented auto-deploy is off and the push workflow targets main. Live settings unverified. No rollout. See [GPS release notes](gps-and-report-exports.md) and [parity](react-feature-parity.md).

- [ ] Shared schedule and equipment evidence, section panels and help. Start with release identity and missing orders.
- [ ] §2A remaining map, manager report, filtered routes and §5 snapshot comparison.
- [ ] §1 duplicate detection, repair, write guards and revision history.
- [ ] §2 final sources and decisions, §2B replacement and handoff.
- [ ] §3 scenarios, §4 GPS, §5 trends, §6 contacts and §7 search.
- [ ] §8 shared controls and help throughout, §9 acceptance fixtures, scale, exports, responsive browsers, regression, build and handoff. Record human testing separately.

Baseline in /tmp/fp-ops on disposable PostgreSQL 16. Vite built in 12.05 s with a chunk size warning. Saved history and workbook plus PMT import browser passed. Screens in before/.

**Progress** · `92a486d` added shared read-only PMT evidence. PostgreSQL verified scope, missing outcomes, late reports, pinned cutoffs and rejected drafts. Current map and import changes use the existing saved route, module controls and snapshots. Chromium at 390/820/1440 px verified ten visits → four complete, six remaining, five open orders, one evidence gap and one unmapped. Tested overlapping selections, keyboard help, pinned reload and original list. Synthetic screenshots in /tmp/fp-ops/after with street tiles deliberately blocked. Vite 6.99 s with the prior chunk warning. Multiple visits without order links stay in review. Human testing pending.


**Manager report** · `8ccc0d4` map and import regression passed, including the original equipment and PMT import browsers. Checklist groups open orders, exceptions and unmatched records. PostgreSQL parsed Excel and PDF for WO-open and rejected a stale download. Three-width Chromium verified five open rows and one exception. Deferred and planned coverage groups depend on the upcoming decision and conflict work.

**Comparison** · `a8bbfcf` checklist. Since last report tested +6/+20 pp, 12/10 closures, transfer-only zero, reopening, unknown releases, changed membership, same-day order, filtered technician and both exports. Four unit cases and PostgreSQL comparison plus three-role equipment browser passed. The source has reported assignees, no verified completer or event timestamps. Daily rates unavailable. No reconstructed historical schedule counts. Vite 7.62 s.

**Scale** · FIELD_PLANNER_OPERATIONS_SCALE=1 test_operations_scale passed with 501 stores, 100,200 orders in the newer snapshot and 100,202 in the earlier one. Local HTTP elapsed seconds 1.432 map, 1.367 checklist filter, 1.695 Excel and 5.581 comparison. Parsed all 500 open group records and verified 501 matched closures. These timings exclude interactive map rendering and search. Repeat during final regression.

**Route preview** · After comparison commit `c750701`, added current-evidence preview and filtered Excel, PDF and HTML. PostgreSQL checked the single outstanding order, preserved date and stop 9 → remaining 1, omitted missing evidence, held a past visit, blocked competing draft and stale review. Three-width Chromium and Vite (7.68 s) passed. Outstanding dependencies include deferral and approved return decisions, full eligibility checks, cross-cycle matching and effective history. Next work is reconciliation.

**Selected repair** · `d10edab` filtered routes. Review Schedule Changes keeps the existing route and the old display alias. Temp projection now checks changed placements across the half year and fingerprints accepted source IDs. PostgreSQL verified another month, separate cycles, Calibration isolation, stale snapshots and 120 transfers. Reassign remaining work keeps original dates and moves selected visits to active current owners only. Ten-obligation test observed four completed, three with existing visits, two eligible moves and one unknown. Stale assignment rejected. Concurrent confirmations produced one 200 and one 409, one recovery snapshot and two audited moves. Mobile touch verified preview, confirmation and replacement route. Reconciliation and PMT lifecycle browsers passed. Fixed duplicated React keys after navigation timeout. Three-role navigation rerun passed. Build 6.52 s with existing chunk warning.


**Duplicate withdrawal** · Following `9595628`, the departure panel now presents a separate, opt-in withdrawal for an ordinary future PMT visit with one eligible survivor and a single verified release. The preview lists the retained stop and orders. PostgreSQL confirmed stale survivor rejection, return protection, one survivor and two original snapshot rows. Mobile Chromium selected three withdrawals with two moves and opened the updated route. Build passed in 7.35 s.

**Ownership handoff** · After `d98f2c5`, React employee redistribution updates ownership and backlog while leaving all saved visits untouched. Links before and after confirmation retain the selected run and departing employee. PostgreSQL checked preview, confirmation, workbook, unchanged schedule and undo. Mobile Chromium followed the handoff, then the three-role employee lifecycle passed. Legacy callers retain the original default. Vite 7.72 s.

**Final evidence** · Following `c494a40`, both screens use one review. PostgreSQL verified the five January cases, workspace and module denial, stale selection, sign-out, closure, reopening, pinned history, holds and Excel and PDF contents. Optional migration `database_migrations/pmt_equipment_review.sql` tested twice, rollback archived history and reinstall restored it. No production changes. Chromium saved a deferral on mobile and reopened on desktop. History table rendering fixed and retested. Vite 6.64 s with existing chunk warning. Coverage start, actual completer and repair notes unavailable in source.

**Next** · Protect existing rebuilds and connect approved orders to explicit schedule revisions. Decisions alone never modify a route. Continue §§1–2B before the remaining checklist. Use /tmp/fp-ops/ui and /tmp/fp-ops/test with isolated databases.

**Rebuild checks** · After `205fc99`, all changed PMT stops in reconciliation are checked for applicable completion, evidence conflicts, pending decisions and release dates. PostgreSQL rejected completed and deferred work and included the hold in Excel. The 120-transfer fixture exposed an incidental change to store 101. Missing release blocked it, then verified January evidence allowed all 120. Transfer projection, other cycles and three-role reconciliation browser passed. Build 7.60 s. Other schedule writers remain to check.

**Earlier cycles** · Following `2044f1f`, optional departure history covers prior PMT visits in the year and preceding half-year cycle. Separate December and January work at store 108 remained distinct. PostgreSQL blocked selecting the prior visit and verified its technician after moving the current visit. Ten-obligation and mobile departure checks passed. Vite 7.42 s. Earlier runs are review-only in this panel. Backlog history, alternate staffing and order-specific returns remain open.

**Order-specific revisions** · After `5a0c995`, monthly PMT reviewers can preview and confirm one separate return or link eligible orders to a later visit in the same run. Both paths produced one dispatch row for PM-2-12 and a recovery snapshot. Changed owner, draft competition and repeat confirmation rejected. Corrected closure held the visit and invalidated the previous export. Chromium exercised deferral → approval → revision, plus remaining map regression. Release evidence, filtered dispatch and five-case review passed. Vite 6.66 s. Dated runs and cross-run returns remain unsupported. Review corrected visits manually. Next focus is scenario-only staffing and balancing.

**Scenarios** · After `b92d425`, staffing and balancing share existing planning records. API and browser checked five uncovered stores, four slots, one unresolved, two accepted, reopen and undo. Live staff, assignments and schedules stayed unchanged. Existing publication, rollback, duplicates, scale, scenario and reconciliation browsers passed. Vite 7.57 s. Capacity uses remaining calendar months, full-period approved leave and scenario overrides. Partial availability needs an override. Locations are straight-line, orders need one reliable series. Region locks use states. Additional team aggregation, scoped comparison and publication handoff testing remain.

**GPS** · After `7f022f4`, five task choices retain access to detailed reports. Latest month, clear scope, travel components and PMT-only optional targets use the existing measurement rules. Eighteen metric tests included 90/300 = 30%. PostgreSQL verified scope, comparison coverage, audience, target and Excel/PDF contents. Chromium caught a visit panel error. Fixed and reran GPS and 60-stop pagination at desktop and mobile widths. Vite 6.75 s. Owner-file test skipped per synthetic-only brief. Back scroll and detailed filter synchronization need further checks.

**Technician trend** · After `4f402fa`, equipment history supports 3/6/12 months or custom dates through the pinned report. PostgreSQL verified 50% → 100%, +50 pp, a missing month, partial month, scope, stale Excel and ranked drill-down. Mobile Chromium opened underlying orders and checked width. Vite 7.61 s. Historical snapshots retain reported names, with current identity resolution. No verified historical targets or portfolio history outside snapshots. GPS mileage and driving share remain in GPS.

**Support contacts** · After `de9a400`, business contacts, RMTs and warehouses use workspace-specific metadata, guarded by Employees access and revision checks. PostgreSQL verified reverse lookup, primary overlap, archive history, disabled module and separate facility/store numbers. Phone Chromium added a warehouse and RMT, selected a facility and store at the same coordinates and verified the personal map preference. Existing remaining map passed. Build 6.78 s. Coordinates entered manually. GPS work-base confirmation and address lookup remain open.

**Search** · After `598cda2`, bounded workspace queries return at most six hits per type. PostgreSQL checked cross-workspace denial, private address and notes exclusion, disabled features and separated 101 matches. Exact plus broad test over 100,001 synthetic orders measured 0.307 s locally. Phone and desktop Chromium checked warehouse, Ctrl+K, older terms, Escape, equipment order and three-role navigation. Build 8.06 s. Added a cancellation guard afterward for closing during access checks. Rerun with final build.

**Cycle checks** · After 0a98d6e, verified stale draft exclusion, cross-month conflicts, imports, manual review, legacy drafts, preserved publication history and reconciliation. Older saved drafts can only identify stores listed in their saved choices.

**Facilities** · Following 23abc02, directory browser and GPS mapping tests checked manager confirmation, member denial and remapping to home. No live address sent.

**Handoff** · After abab822, verified six remaining of ten, five open and three eligible after deferral and separate published coverage. Mobile test inspected two moves and three withdrawals in the confirmed CSV. Filter and protect current owners after single or split redistribution.

**Controls** · Following 253f224, browser checks passed for imports, repairs, scenario planning and phone handoff. Local scale rerun with 501 stores and 200,402 orders measured 1.410 s map, 1.362 s checklist, 1.570 s Excel, 5.967 s comparison and 0.341 s for two 100k searches.

**GPS Back** · After 74cfbdb, tested day → Back with technician, scroll and keyboard focus restored. Sixty-stop pagination, weighted PMT driving target and 22 metric and comparison unit tests passed.

**Teams** · After f2b2752, roster aggregates reconciled five removed assignments. Five PostgreSQL scenario cases and two Chromium workflows passed, including publication, rollback, duplicate names and layer isolation.

**Dated revisions** · After 7a52890, dated PMT return rejected a Saturday and a Calibration day. One eligible day produced one order. Monthly and combined returns, removal of voided coverage, manual edits, 120-store review, scoped route exports and three-width map passed.
