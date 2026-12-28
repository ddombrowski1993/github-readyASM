# Field Planner permission matrix and account transitions

**Decision for leadership.** Choose a Manager account only for people authorized to maintain subordinate areas. A Manager can switch to a descendant's workspace and update operational records. The employee register and exports include personal contact and location fields. A title change alone grants no access. Before a pilot, approve reporting lines, location-data access, download handling and the separate ASM sharing groups.

This review covers the clean development copy at `65f5028`. It describes existing React application policy and ordinary workflow behavior. P1–P3 ran separately against the base revision. See the [project assessment](README.md) for the wider regression run. No live accounts, provider data, production configuration or hosted systems were inspected. Account permissions and schema remain unchanged.

## Role and workspace matrix

The account role, reporting chain, enabled modules and selected workspace all matter. A technician record, team assignment, supervisor name in an import or position title does not create an authenticated identity. The three account roles are **User**, **Manager** and **Admin**. An ASM can use User. Regional managers and directors use Manager at different positions in the reporting tree. A VP can use Manager above the directors if authorized for the whole tree. There is no dedicated executive or read-only leadership account role.

| Capability | User | Manager | Admin | Conditions and evidence |
|---|---|---|---|---|
| Choose a workspace | Own | Own and direct or indirect reports | All accounts | Account listings can include retained areas of inactive employees or accounts without a ready schema. A disabled identity cannot sign in. Check availability separately. P1, A |
| Create or import operational records | Own | Selected authorized workspace | Selected authorized workspace | Requires the relevant enabled module and action. GPS source management is a separate duty. A, E, F |
| Delete records | Supported local actions | Supported actions in selected area | Also authorized Settings cleanup | Record-specific confirmations, dependencies and historical protections apply. The Settings delete and wipe routes are administrative. B |
| Maintain stores, employees, teams and territories | Own workspace | Selected authorized workspace | Selected authorized workspace | Use the relevant enabled module. Separate permissions apply to ownership handoffs. P1, A, H |
| Plan, revise, publish and export schedules | Own workspace | Selected authorized workspace | Selected authorized workspace | Schedule state, conflicts, supported roles in the employee roster and workflow confirmations still apply. These operations act on an area. B, C |
| Record attendance, service, follow-ups and deferred work | Own workspace | Selected authorized workspace | Selected authorized workspace | Optional modules must be enabled. BET corrections are limited to the user's active entries for User. Manager and Admin have additional correction and credit choices. B, C |
| View and edit the selected account profile | Own | Within accessible accounts | Within accessible accounts | Profile edits leave sign-in identity and administrative access decisions separate. A |
| Claim and release reporting relationships | No | Claim eligible accounts and release own direct reports | Same, plus administrative reassignment | Active manager identity and Manager tools for the claims flow. A pre-existing relationship with someone else requires a release or administrative reassignment. Cycles are prohibited. A, D |
| Change roles, account status or another account's login settings | No | No | Yes | Administrative controls and confirmations apply. Owner and last active administrator protections remain in force. A, P1, P2 |
| Change personal modules | Own permitted choices | Own permitted choices | Own permitted choices | Personal choices follow the signed-in account across workspaces. P2, P3, B |
| Change organization modules, workspace maintenance, backup and restore | No | No | Yes | Module management remains available to administrators when Admin controls is disabled. Maintenance uses the applicable Settings controls. B |
| Undo a supported workspace change | Own, where supported | Selected authorized workspace | Selected authorized workspace | Admin-only reversals include settings sample data, admin deletions and workbook restores. Review the displayed snapshot before confirmation. B |
| Offer, request, accept or reverse store handoffs | Enrolled owner | Enrolled owner in own workspace | Enrolled owner in own workspace | No blanket approval authority by title or role. The participant and current batch state determine available actions. H |

## Reports, private work and exports

| Information | User | Manager and Admin | Operator guidance |
|---|---|---|---|
| Dashboard and local reports | Authorized area | Selected authorized area | The workspace selector changes the area for ordinary operational work. Check the area name before editing or downloading. A, P1 |
| Managed dashboard, comparisons and leadership reports | No managed scope | Authorized tree or selected reporting branch | The comparison excludes the viewer. A selected manager's own workspace is also excluded. An unfiltered director view can include intermediate manager workspaces. Managed Accounts and Map all stores can include the viewer. D |
| Managed registers, attendance, schedules and exports | Workspace versions | Scoped consolidated registers where available | Filters and module requirements continue to apply. Check unavailable areas before interpreting totals. Counts of rows and distinct business numbers can differ. D |
| Employees and contact details | Authorized workspace directory | Workspace and managed register, including downloads | Managed employee columns include phone, email, vehicle identifier, home city, state and coordinates. Restrict distribution. Employee role describes staffing, separate from website access. E |
| Account claims directory | No | Active account directory for selecting relationships | Discovery of an account in the directory conveys no permission to its operational workspace. Street address in this directory is limited to administrators, self and direct reports. Other authorized profile views have their own field sets. A |
| Equipment snapshots, work orders and reporting periods | Authorized workspace | Workspace analytics and managed equipment comparisons within scope | Workbook area labels categorize data. Reporting relationships govern source selection. The detailed work-order explorer is workspace-based. Check the snapshot and period. D, E |
| GPS activity | Available workspace reports, personal preferences and permitted downloads | Also import, source review, vehicle mapping, retention, shared choices, management notes, review and comparison functions | Management access remains limited to authorized sources. GPS views vary by audience. Personal preference ownership is separate from operational evidence. Missing coverage does not establish inactivity. F |
| Annual visits, personal routes and saved places | Workspace visits and own private planning | Managed annual visit records and own private planning in the selected area | Personal itineraries and start locations use the signed-in actor. Do not put private itinerary details in shared operational notes. G |
| Store inventory across areas | Own and, where enrolled, group inventory | Authorized accounts plus eligible sharing-group inventory | The cross-area list provides store identity, business location and owner for review. It grants no general editing authority over a peer's workspace. H |

## Transitions to verify during an organizational change

1. **Onboarding.** Registration provisions a User workspace. Match the employee record and website account independently. Assign the approved reporting parent and confirm the area appears under the expected manager. Review ASM enrollment separately.
2. **Promotion and temporary coverage.** An administrator sets the role and appropriate reporting parent. Confirm the workspace list and reporting totals in existing sessions after refresh. Record who can edit each area and whether a managed export is appropriate. A title or hierarchy move does not transfer ownership of inventory.
3. **Change of manager.** Use a release and new claim or the administrator's relationship controls. Confirm the former manager's refreshed workspace list and the receiving manager's scope. Recreate previously prepared managed reports. Previously downloaded files require separate organizational handling.
4. **End temporary coverage.** Move or release reporting lines deliberately before demoting an acting manager. Check the original and receiving managers' lists. A reporting-line change is distinct from deleting or archiving an area.
5. **Departure and return.** Reassign responsibilities and review historical records. Deactivate the employee record and website account separately when appropriate. Disabling the website account revokes its React sessions. Reactivation requires a fresh sign-in. Verify the retained preferences, current parent and existing inventory.
6. **Handoffs.** In the owner's workspace, inspect the batch, active assignments and open work. The recipient accepts or declines a direct offer. An owner approves or rejects an incoming request. The initiating party may cancel a pending request. An enrolled peer can claim a pool release. The source can return an available batch and the receiver can reverse an eligible unchanged handoff. Preserve source history and check the receiving assignments.

## Module rules and workspace isolation

- Global module choices come from application metadata. Follow-Ups and Deferred Work Orders default to off. The repository's shared PostgreSQL fixture explicitly enables both for compatibility with existing cases.
- An account may hide permitted modules. Restoring a personal choice respects the administrator's settings. Disabling Areas & Maps also disables Territory scenarios. Disabling PMT Monthly Scheduler also affects draft route editing and both PMT imports. Some cross-module tasks require multiple controls, including Weather and Stores for Snow Watch.
- Manager tools covers the managed dashboard and claims. Individual managed registers also have their own role checks and source-module requirements. A visible navigation item alone is insufficient evidence of access. A module choice alone conveys no new reporting relationships.
- PostgreSQL holds account and application metadata separately from operational workspace schemas. The API resolves the selected account against the live authorized list. Workspace sessions use transaction-local schema selection. Protected writes recheck the actor, module choices and applicable account chain. This review sampled ordinary transitions. No assertion is made about exhaustive path coverage, database-level tenancy enforcement or independent security assurance.

## New executable evidence

**Baseline on 28 December 2026** — 3 passed in 21.23 seconds, 5 warnings, no failures or skips. The earlier run covered the same three cases before extra count checks. It is excluded from the total. The first restricted launch could not start the private server. The completed runs used local socket permission with TCP listening disabled. The temporary databases and cluster were removed on normal completion.

In P1 the senior manager saw two area rows and two active inventory records with one distinct store number. Both the intermediate manager and the senior manager selecting that branch saw only the one subordinate area in the comparison. Releasing the branch left the acting manager with zero managed rows. In P2 the two original sessions reported signed-out status before and after reactivation. P3 kept both area directories available to the assigned manager while a separate planning feature was disabled.

The security branch rerun added P4. All four cases passed. The temporary administrator changed another account's role twice. Its own audit history retained two actions for the affected account. The recipient's operational audit history received no copy. The temporary administrator lost the administrative controls in the same session when the temporary role ended. The fixture has an audit table for the acting account. The implementation records these events conditionally in the actor's workspace, so an account without that table needs separate review.

Use a clean checkout and the existing socket-only PostgreSQL test fixture. Leave external database settings unset. Run `FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q tests/test_role_lifecycle.py`. Each test uses its own fictional accounts and a fresh database. The clients exercise the application in process.

| ID | Test function | Independent expectation |
|---|---|---|
| P1 | `test_promotion_temporary_coverage_return_and_edit` | A manager gains temporary coverage of a second workspace. An authorized name edit affects only the intended store, even though two areas share the same store number. Returning the reporting line and demoting the acting manager updates open sessions. |
| P2 | `test_account_disable_return_and_preferences` | Both previously signed-in sessions remain signed out after restoration. Fresh sign-in restores the prior area, inventory and personal preference. |
| P3 | `test_module_inheritance_across_workspaces` | A manager's hidden child module survives disabling and restoring its parent globally. The owner retains a distinct choice. Unrelated store access continues within scope. |
| P4 | `test_acting_administrator_handover_and_audit` | An administrator delegates and later withdraws a temporary role. Confirm effective access and event ownership in both workspaces. |

## Existing implementation and test references

Entries without a test filename refer to `tests/test_react_api_postgres.py`. These are source and coverage references. They are separate from the four transition checks.

| ID | Implementation | Existing test IDs |
|---|---|---|
| A | `src/auth.py` accessible_accounts and change_manager_claim, `src/shared_web_session.py`, `src/react_api.py` workspace_context, confirm_connection_access, commit_admin_account and employee_claims, `src/react_workflows.py` workspace_session | `test_registration_provisions_isolated_workspace_and_regular_role`, `test_real_login_dashboard_and_workspace_isolation`, `test_admin_account_access_status_and_password_are_protected`, `test_manager_claims_guard_scope_addresses_and_hierarchy`, `test_workspace_profile_reuses_validation_and_preserves_login`, `test_operational_write_authorization_in_transaction` |
| B | `src/hybrid_modules.py` CATALOG, required, effective, personal_controls and filter_rollup, `src/react_undo.py`, `src/react_api.py` settings handlers | `test_module_route_inventory`, `test_personal_modules`, `test_module_controls_persistence_and_access`, `test_disabled_module_http_routes`, `test_workspace_backup_exports_only_selected_schema`, `test_workspace_undo_review_and_protection` |
| C | `src/react_bet_services.py` tracker, `src/react_api.py` attendance, scheduling and reconciliation handlers | `test_bet_tracker_uses_existing_assignments_and_preserves_completion_history`, `test_attendance_create_edit_reports_and_workspace_permissions`, `test_calibration_route_edit_export_and_publication_are_workspace_scoped`, `test_managed_schedule_scope_breakdown_and_exports` |
| D | `src/react_management.py` managed_scope, `src/react_api.py` managed_register_scope and managed_reports_query, `docs/MANAGEMENT_ROLLUP_AUDIT.md` | `tests/test_management_hierarchy.py` test_organization, test_claim_changes_in_live_sessions and test_private_route_and_partial_reporting. Also `test_managed_dashboard_subtrees_and_deduplicated_numbers`, `test_managed_account_summary_counts_and_workspace_scope` |
| E | `src/react_employees.py` EMPLOYEE_EXPORT_COLUMNS and managed_employee_queue, `src/react_management.py` managed_equipment | `test_employee_register_and_managed_exports_match_filters`, `test_managed_equipment_distinct_periods_and_scope`, `test_work_order_explorer_filters_and_workspace_isolation` |
| F | `src/gps_api.py` process, `src/gps_reports.py` management, options and visible_rows | `tests/test_gps_api.py` test_periods_access_and_files, test_selected_schedule_and_audience and test_scoped_comparisons_and_variants. `tests/test_gps_storage.py` test_home_redaction_is_independent_of_commuting |
| G | `src/react_api.py` site_visit_options, `src/react_personal_visits.py` and `src/react_site_visits.py` | `tests/test_personal_visits.py` test_daily_brief_is_private and test_personal_route. `tests/test_management_hierarchy.py` test_private_route_and_partial_reporting |
| H | `src/asm_transfers.py` members, inventory, options and handoff, `docs/ASM_OWNERSHIP_REVIEW.md` | `tests/test_asm_ownership.py` test_asm_overlap_and_review, test_asm_xlsx_permissions_pool_and_reactivation and test_asm_return_transfer_preserves_local_number |
