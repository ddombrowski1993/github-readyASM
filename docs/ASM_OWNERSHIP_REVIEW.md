# ASM ownership review

## Findings at checkpoint `be919016b048`

The repository’s [transfer migration](../database_migrations/asm_store_transfers.sql) associates approved workspace owners with an explicit sharing group. That group is the organization boundary for transfers. A reporting relationship or role alone does not enroll anyone. This review covers the code and isolated PostgreSQL fixtures. Production membership and conflicts have not been inspected.

- **Initiation.** The sender had to open Stores → My stores map, select one or more stores, change Ownership action from local removal to Transfer to Another ASM, select a recipient, preview and confirm. Only this confirmed direct offer created a pending transfer. Releasing to the group pool produced an available batch. Local removal and downloading a workbook produced no offer.
- **Review.** A participant could open Pending Transfers → Open handoff. The recipient could accept or decline the whole batch. The sender could cancel. Pool releases could be returned or claimed. The recipient could reverse an unchanged accepted or claimed batch. There was no administrative bypass.
- **Imports.** The workbook importer looked up store numbers within the selected schema. A normal overlapping workbook could insert a second active store without creating a request. Duplicate rows in one workbook were merged. The inventory guard checked certain past or open transfers involving that workspace. It did not check all other inventories.
- **Enforcement.** A unique constraint protected exact numbers in each local stores table. Direct offers checked their destination and serialized confirmations by sharing group. There was no shared uniqueness constraint across the participating schemas. Neither the local constraint nor the handoff lock alone serialized two independent claims.
- **Recovery.** The existing transfer log contains batch details and dated actor events. Confirmation writes an audit entry in the affected workspaces and preserves historical source rows. The prior preview counted schedule rows without separating future stops and open work. Service matching defaulted on in the UI.

This update extends the existing store tables, ASM membership, transfer batches, audit events and review flow. It introduces no automatic ownership override or new organization membership.

## Verification with practice workspaces

[PostgreSQL tests](../tests/test_asm_ownership.py) exercise the original transfer tables alone and the new migration applied twice. The fixtures include separate organizations, a disabled member, an existing overlap, an inactive receiving record and differing zero padding. A new group membership is covered automatically. Moving an owner into a group with a conflicting store rolls back.

The race tests use separate connections and synchronized attempts. Only one concurrent SQL insert succeeds, only one overlapping workbook claims the number and only one ASM claims a pooled batch. A changed store or new open order blocks a stale approval. The tests check that the receiving area gets no private notes, the source retains scheduled work, equipment and visit records, and rejection leaves ownership unchanged. The [browser test](../tests/browser/asm_ownership.cjs) follows an import request from a phone-sized browser to the owner's desktop dashboard and reviews multiple offers together.

Run these tests with the repository's disposable PostgreSQL fixture and a fresh React build. The fixture results do not establish which ASMs are enrolled in production. No production data is needed for this verification.

## Deployment and conflict review

The protection applies per approved `public.fp_asm_members.group_key`. Membership is a trusted administrator decision. No sharing across organizations is inferred from geography or store number. Unenrolled workspaces continue to operate independently. Include every applicable ASM in the correct group before relying on organization-wide protection. Disabled members retain their reservations until reviewed. The application exposes no new override.

The application checks canonical numbers at import preview and commit, manual save, reactivation, restore, undo and handoff. Approval takes a transaction lock for the group, locks the affected inventories and checks the reviewed store, assignment, schedule and work state. The PostgreSQL guard is required for cross-schema protection outside these paths. It keeps a derived count with a unique primary key for each group and number. No parallel owner directory is maintained. A transaction releases the original key before acquiring the destination key, including on reversal. Failed operations roll back both sides and the audit event.

### Approved maintenance only

1. Confirm the database identity, application role and expected build. Inventory all relevant memberships using approved internal account IDs. Verify each points to a distinct operational workspace with a stores table. Review unresolved handoffs before changing any group. Verify that any other client writing to these same schemas is compatible. Keep legacy databases separate.
2. Pause writes and take a recoverable full backup including public tables and every participating schema. Verify a restore in an isolated database. Record per-workspace row counts and the existing transfer states and history counts.
3. In a single transaction under the designated migration owner, apply `asm_store_transfers.sql` if absent, then `asm_store_ownership.sql`. The latter installs per-inventory triggers, guards enrollment and rebuilds only derived keys. It creates no accounts or automatic memberships. A missing schema or conflicting new enrollment fails the transaction. Plan for brief table locks. Never suppress trigger failures.
4. Review the migration result and the queries below before committing. Each member needs a guard. Check that store and transfer totals match the baseline. Test role permissions on the restored copy. The application role needs its existing workspace and handoff access, row locking rights for membership reads, and select, insert, update and delete on the derived key table. Reserve binding, enrollment and schema DDL for trusted administrators. Keep the index inaccessible to end users.
5. Roll back the transaction if checks fail. For an existing overlap the migration preserves every copy, reports its count and prohibits another claim. Compare the affected store numbers under **All Authorized ASM Stores**. Verify the correct owner with the ASMs and document the decision. Review schedules and work before an authorized owner retires an incorrect active copy with existing reviewed controls. Recheck the count and history. Never delete historical records or choose a winner by import order.
6. Deploy the verified API and React build only with authorization. Check the live build, both participants’ counts and an unrelated account’s visibility. If application rollback is necessary, keep the key guard and the event log. Older clients cannot process recipient-initiated requests safely. Pause handoffs before reverting. Database recovery requires a separate reviewed restore or forward fix.

```sql
SELECT group_key,store_key,copies FROM public.fp_asm_active_keys WHERE copies>1 ORDER BY 1,2;
SELECT m.group_key,m.user_id,u.account_slug,t.tgenabled
FROM public.fp_asm_members m JOIN public.app_users u ON u.id=m.user_id
LEFT JOIN pg_trigger t ON t.tgrelid=to_regclass(quote_ident('fp_'||u.account_slug)||'.stores')
    AND t.tgname='fp_asm_active_guard'
ORDER BY 1,2;
```

This script requires ordinary trigger-enabled writes. A privileged restore, table replacement or trigger bypass requires a fresh verification and transactional rebuild of the derived keys before resuming use.
