# Forms governance · implementation record

The isolated development branch forms/governance-20261228 extends the existing Forms Studio, form versions, collection service and reporting. The approved survey remains in its existing workspace. The new local checkpoint checkpoint/forms-before-governance-2900933 and checkpoint/forms-verified-20261228 both resolve to 2900933. Earlier experimental files were compared byte-for-byte and backed up at stash commit 1ccc168. No merge from the independent security branch is required or authorized.

## Work plan and acceptance criteria

1. **Preservation** · verify refs, preserve previous edits and exercise the existing isolated PostgreSQL tests. Completed, 45 passed in 60.31 seconds on 2900933.
2. **Personal and shared** · keep creation private, split live participation from sanitized template copies, independent copies and opt-in searchable library, distinct favorites and usage.
3. **Official versions** · separate decision queue, scoped approvals, pinned version, old releases, change requests, declines and retirement. Never infer response rights from a listing.
4. **Access** · least-privilege collaboration and administrative controls, server validation, revocation, transfers, immutable provenance and audit.
5. **Integration** · existing UI, mobile, dark mode, training, survey, reports and sharing. Keep the community folder inside Forms.
6. **Verification** · fictional lifecycle and denial tests, migration replay and restoration, real browsers, 15,000 stores and 100,000 responses, regression comparison and final evidence.

The deployment is the existing organization boundary. A regional release must stay within the chosen manager's reporting tree. The account-free collection channel remains separately controlled by administrators. No public catalog, changes to login, automatic promotion, organization-wide notification or production changes are planned.
