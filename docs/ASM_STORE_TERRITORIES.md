# Store territories and ASM handoffs

## Transfer stores

Choose **Stores → Transfer Stores** in your own workspace. Select one or more stores on the map or in the searchable list. Choose an eligible ASM and optionally enter a reason. Preview the full list and confirm. The recipient can accept or decline. Ownership changes only on acceptance.

The dashboard and Stores page show counts for your own workspace. **Pending Transfers** counts requests. A request may contain many stores. Incoming means you need to decide. Outgoing means you initiated the request and can cancel it. Open a handoff for the store numbers, addresses, sender, destination, requester, date, reason, status and timeline. Select requests with the same action to review up to 100 batches together. Each complete batch moves as a unit. A stale decision rolls back the whole selection. Review an offer individually if you want to retain matching assignments.

**Transfer history** shows the participants and actions for each handoff. Pending requests and pooled stores are separate from completed transfers. A shared group grants access to locations and handoffs. Editing another workspace still requires existing workspace access.

## Request stores from a workbook

1. Open **Import Stores**, choose the workbook and check the detected store number column. An enrolled area sees the unclaimed, existing, conflicting, invalid and duplicate totals.
2. Confirm the number, address and current ASM. Select individual stores or all listed for one ASM. Enter an optional reason, preview and confirm the request. Repeat for other owners. Each owner gets a separate decision. Scanning and importing alone never send a request.
3. Use ordinary import to save the eligible rows. Existing stores follow the selected update policy. Repeated numbers in the workbook are merged. Conflicts are excluded, including assignments and team creation for those rows. Full replacement is blocked until conflicts are resolved. Rescan after ownership changes.
4. Track the request under **Pending Transfers**. The current owner may approve or reject. No technician assignment is imported with a requested store. Use **Unassigned Stores** for a pooled store. An unavailable owner or existing overlap requires administrator review.

Number comparison uses the existing workbook number extraction and ignores left padding on numeric identifiers. For example, 04101 and 4101.0 refer to the same store. The original display number remains on an existing local record. Inactive historical copies do not count as active owners.

## Review service responsibilities

Before confirmation, check the source and receiving review columns. Coordinate with the other ASM on upcoming stops, planned site visits, open deferred orders, PMT backlog, current PM work orders and the latest equipment snapshot where present. The display gives counts by category. The same work may appear in more than one category. Each ASM should verify the records in their own workspace. Use Areas & Maps for technician assignments and the appropriate scheduling tools for future changes. The transfer does not republish work, mark anything complete or move private histories. Approve only after agreeing who will handle open work.

If the affected records change, refresh the preview. Reject or cancel an outdated offer and create a fresh one if the original details have changed. Keep the reason limited to information the other ASM may see. A pool release is visible to the approved group.

See [lesson 41](../prototype/public/training/41.mp4) or [the captions](../prototype/public/training/41.vtt) for both sides of a transfer. The [baseline review](ASM_OWNERSHIP_REVIEW.md) describes the previous workflow.

## Plan a territory

Open **Stores → My stores map** in your own workspace. The regular store directory remains available when the planner is closed. Select **Select stores to keep**, then click Cleveland, Akron/Canton and Columbus. **Selected** counts each store once. **Would keep** also includes any stores without usable coordinates so they cannot accidentally leave the territory. Search for *Unmapped* to review them. Search filters the list and map together. Changing the search keeps the plan, including selected stores hidden by the search.

Switch to **Individual stores** to fine-tune your choices, or choose **Draw selection**, click around the boundary and choose **Select stores**. Drawing adds stores to the current selection. With **Select stores to release**, those are the stores that would leave. With **Select stores to keep**, all other mapped stores would leave. Check the complete outgoing list before confirming. Switching views or reloading clears the unsaved plan.

Bubbles represent approximate planning groups. The app compares straight-line distances to local city anchors. Akron and Canton form one group. Beyond 75 miles from a hub the planner can create another group from a store city. These are planning estimates, not official boundaries. Coordinates are unchanged.

## Choose an ownership action

- **Transfer to Another ASM** keeps stores active in the sending workspace until acceptance. On the receiving account, open **Stores → Pending Transfers → Open handoff**. Accept or decline after reviewing the whole batch. The sender can cancel before acceptance.
- **Release to Unassigned Stores** immediately removes the confirmed batch from your active inventory. It remains available under **Unassigned Stores** to other approved group members. The sender can return an unclaimed batch. For different recipients, create separate batches.
- **Remove From My Territory** offers an Excel handoff before confirming local removal. This deactivates the local records and clears their service assignments. The other ASM can import the workbook. Use the existing workspace undo review while this is the latest undo point.

The shared pool links to inactive source records. Accepted stores are created or reactivated in the receiving workspace. Historical records, GPS, completed work and schedules stay in the original workspace. Schedule counts include historical entries. Check future work separately. No work is republished by a handoff.

Retention is opt-in on both sides. It requires a unique active match by employee number and role or team name and type. IDs never carry across workspaces. Review unassigned results before accepting. No new staff are created. Conflicting active stores or inactive destination records with existing assignments block a handoff.

Open **Transfer history** to inspect events. The receiving ASM can preview a reversal after acceptance or claim. Reversal restores the original area and retires the receiving copy. A changed store, relevant assignment or schedule can block reversal. Resolve discrepancies before arranging a new handoff. Do not delete transfer history to clear a conflict.

## Replace an active store list

Open **Stores → Upload new store list**. Leave replacement off for ordinary updates. For a complete new list, check **Replace active store list**, scan the workbook, verify the store-number mapping, projected active count and records to deactivate, then confirm. The preview shows the first 25 removals and offers a download for the full set. Omitted stores become inactive locally. Replacement does not publish stores into the pool. Finish pending handoffs first.

## Release preparation for administrators

Production migration, membership changes and deployment require separate authorization. No sharing membership is granted by the migration. Local planning and local removals work without the transfer tables.

1. After approval and backup verification, apply [asm_store_transfers.sql](../database_migrations/asm_store_transfers.sql) to the Field Planner PostgreSQL database in a transaction. Check that both public tables are present. The app role needs SELECT on fp_asm_members and SELECT, INSERT and UPDATE on fp_store_transfers, plus its existing workspace access.
2. Verify the active account IDs, unique workspace schemas and approved sharing group. Enroll only accounts approved to see each other's active store locations and claim each other's pool releases. Use the parameterized insertion shown in the migration with approved values. Each account belongs to at most one group. A job title alone grants no access. Resolve open transfers before changing membership or disabling accounts.
3. Review [the ownership migration plan](ASM_OWNERSHIP_REVIEW.md) and apply the separately approved [database safeguard](../database_migrations/asm_store_ownership.sql) in the same maintenance window. Verify the index, group memberships, triggers and conflict report before reopening writes.
4. Deploy the approved development commit. Verify a sender and recipient can see the intended group. Check a separate group cannot see their offers. **All Authorized ASM Stores** includes the account’s existing workspace access and its approved group. Only a workspace owner may initiate or confirm ownership changes in that workspace.
5. To roll back the application, resolve open handoffs first and preserve both tables and their event history. Reverting code does not reverse completed transfers.
