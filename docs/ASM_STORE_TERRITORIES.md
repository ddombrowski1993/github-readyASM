# Store territories and ASM handoffs

## Plan a territory

Open **Stores → My stores map** in your own workspace. The regular store directory remains available when the planner is closed. Select **Select stores to keep**, then click Cleveland, Akron/Canton and Columbus. **Selected** counts each store once. **Would keep** also includes any stores without usable coordinates so they cannot accidentally leave the territory. Search for *Unmapped* to review them. Search filters the list and map together. Changing the search keeps the plan, including selected stores hidden by the search.

Switch to **Individual stores** to fine-tune your choices, or choose **Draw selection**, click around the boundary and choose **Select stores**. Drawing adds stores to the current selection. With **Select stores to release**, those are the stores that would leave. With **Select stores to keep**, all other mapped stores would leave. Check the complete outgoing list before confirming. Switching views or reloading clears the unsaved plan.

Bubbles represent approximate planning groups. The app compares straight-line distances to local city anchors. Akron and Canton form one group. Beyond 75 miles from a hub the planner can create another group from a store city. These are planning estimates, not official boundaries. Coordinates are unchanged.

## Choose an ownership action

- **Transfer to Another ASM** keeps stores active in the sending workspace until acceptance. On the receiving account, open **Stores → Pending Transfers → Open handoff**. Accept or decline after reviewing the whole batch. The sender can cancel before acceptance.
- **Release to Unassigned Stores** immediately removes the confirmed batch from your active inventory. It remains available under **Unassigned Stores** to other approved group members. The sender can return an unclaimed batch. For different recipients, create separate batches.
- **Remove From My Territory** offers an Excel handoff before confirming local removal. This deactivates the local records and clears their service assignments. The other ASM can import the workbook. Use the existing workspace undo review while this is the latest undo point.

The shared pool links to inactive source records. Accepted stores are created or reactivated in the receiving workspace. Historical records, GPS, completed work and schedules stay in the original workspace. Schedule counts include historical entries. Check future work separately. No work is republished by a handoff.

Retention requires a unique active match by employee number and role or team name and type. IDs never carry across workspaces. Review unassigned results before accepting. No new staff are created. Conflicting active stores or inactive destination records with existing assignments block a handoff.

Open **Transfer history** to inspect events. The receiving ASM can preview a reversal after acceptance or claim. Reversal restores the original area and retires the receiving copy. A changed store, relevant assignment or schedule can block reversal. Resolve discrepancies before arranging a new handoff. Do not delete transfer history to clear a conflict.

## Replace an active store list

Open **Stores → Upload new store list**. Leave replacement off for ordinary updates. For a complete new list, check **Replace active store list**, scan the workbook, verify the store-number mapping, projected active count and records to deactivate, then confirm. The preview shows the first 25 removals and offers a download for the full set. Omitted stores become inactive locally. Replacement does not publish stores into the pool. Finish pending handoffs first.

## Release preparation for administrators

Production migration, membership changes and deployment require separate authorization. No sharing membership is granted by the migration. Local planning and local removals work without the transfer tables.

1. After approval and backup verification, apply [asm_store_transfers.sql](../database_migrations/asm_store_transfers.sql) to the Field Planner PostgreSQL database in a transaction. Check that both public tables are present. The app role needs SELECT on fp_asm_members and SELECT, INSERT and UPDATE on fp_store_transfers, plus its existing workspace access.
2. Verify the active account IDs, unique workspace schemas and approved sharing group. Enroll only accounts approved to see each other's active store locations and claim each other's pool releases. Use the parameterized insertion shown in the migration with approved values. Each account belongs to at most one group. A job title alone grants no access. Resolve open transfers before changing membership or disabling accounts.
3. Deploy the approved development commit. Verify a sender and recipient can see the intended group. Check a separate group cannot see their offers. **All Authorized ASM Stores** includes the account’s existing workspace access and its approved group. Only a workspace owner may initiate or confirm ownership changes in that workspace.
4. To roll back the application, resolve open handoffs first and preserve both tables and their event history. Reverting code does not reverse completed transfers.
