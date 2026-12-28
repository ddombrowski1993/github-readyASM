# Field Planner · Forms & Assessments governance

**Executive and implementation report · December 28, 2026 · local development**

[Illustrated brief](Governance-brief.pdf) · [Field guide](guide.md) · [Test ledger](governance-tests.tsv) · [Scale and timing](governance-scale.md) · [Original platform report](README.md)

The existing builder now starts every eligible creator in **My Forms**. A colleague can take a private copy from the **Shared Forms Library** or submit a response to a live version. A separate decision moves a published version into **Official Forms** within a regional or organization-wide scope. Publication, discovery, assignment and permission to read responses are separate actions.

**The original New Site Turnover Survey remains in place.** Its permanent shortcut and the official tile open the existing workflow. It has no second set of official records. The six sections, 47 identifiers, choices, 13 conditional triggers, editor, unfinished work, historical versions, management views and specialized exports remain in the existing service. The tests used fictional records. No production survey was read or moved.

The last application commit is **77a096f22d7ab3f10540c4c9c0ac1bac6c5974c9** on **forms/governance-20261228** in **/tmp/fp-governance**. The subsequent documentation commit and the verified delivery checkpoint identify the complete package. No push, main modification, deployment or production migration was performed.

## Walkthrough for a creator

1. Open **Additional Tools → Forms & Assessments → Create New → Survey**. Give it a title. Add a Yes / No prompt such as “Is the entrance clear?” Choose **Add Follow-Up** beside No. Ask “What blocks it?” and add choices. Attach a photo follow-up to one choice. Tree and List edit the same questions. Preview the No path, change to Yes, and check the hidden follow-ups.
2. Publish the first version. It remains personal until access is granted. For a private team check use **Assign & Share → Assign**, select the authorized team and preview the responsibilities. For optional participation use **Collect Responses**. Verify the link audience and expiry. Account-free collection still requires a separate administrator switch.
3. Open the three dots on the form. **Manage access** opens the collaborator controls. Choose a preset or **Customize permissions**. Check **Who can see results?** when contributing to the library. Keep individual review, summaries and export separate.
4. Choose **Assign & Share → Share to library**. Use a **template** to let others start independent private drafts. Use a **live form** for a central collection. Confirm the selected accounts or the all-eligible audience. Removing the listing does not revoke separately issued invitations or recover downloaded copies.
5. To request standardization select **Submit for Official Approval**. Describe purpose, audience, benefit, subject, collection model and proposed results access. Choose the appropriate scope. A private publication can go straight to review.
6. The reviewer opens **Official Forms → Approval queue → Review**. Check the version, scope, result grants, outline and test branches. Request changes or decline with an explanation, or approve that version. A new published version requires a new decision before it replaces the official version. Results permissions and compatible assignments remain in place.

## Implementation and verification matrix

“Verified” means the stated behavior was exercised against the local fixtures. “Limited” identifies a working capability with a material boundary. The [original implementation matrix](README.md) covers advanced questions, conditional branches, repeats, scoring, attachments, authenticated and guest participation, maps, reporting and exports.

| Requirement | Behavior, location and verification |
|---|---|
| 1 · Personal forms | Verified. Existing [identity checks](../../src/forms_access.py) permit enabled User, Manager and Admin accounts and separately provisioned creators. Restricted portal respondents and guests cannot create, reuse or browse. New and duplicated forms have separate private IDs. |
| 2 · Community | Verified. [Workspace](../../prototype/src/forms/Workspace.jsx) keeps the folder inside Forms. [Catalog](../../prototype/src/forms/Catalog.jsx) supports categories, search, dates, creator, favorites, updated, recent and most-used sorting. Server visibility precedes 24-item pagination. Selected recipients are a snapshot. |
| 3 · Definition and data | Verified. Template reuse strips grading keys, private review fields, directory choices, response evidence and grants. Live participation uses the existing [collection service](../../src/forms_collect.py) with an authenticated version-specific identity. Opening a preview creates no attempt. |
| 4 · Official collection | Verified. The existing turnover shortcut remains. Other official entries show approved versions and scope. No assignment is created by approval. |
| 5 · Approval | Verified. [Server workflow](../../src/forms_catalog.py) accepts a pinned proposal, cancellation, feedback, resubmission, approval, decline and retirement. Stale request IDs fail. Regional decisions check current ancestry. Administrators can delegate organization-wide approval to a manager for a single form. |
| 6 · Promotion | Verified. The original form ID, attribution, versions, grants and history stay in place. A matching community listing gives way to the official listing. A different separately shared edition or sharing mode can coexist. Private copies stay independent. A live listing collects centrally. An approved template creates reusable copies. |
| 7 · Locks | Verified. [Policy service](../../src/forms_policy.py) checks document differences, publishing, distribution and administrator exceptions. Existing assignments and responses survive locking. An explicit assignment list can narrow future authority. Activating a live lock alone does not enable copying. |
| 8 · Collaborators | Verified. [Permission presets](../../prototype/src/forms/Distribution.jsx), [limited editor](../../prototype/src/forms/Builder.jsx), questions, settings, rules, scoring and role-specific actions. Direct API tests cover stale sessions, draft keys, authority changes and locked writes. Partial editing limits are below. |
| 9 · Reporting | Verified. Explicit grants and current management scope govern results. Regional editors cannot see global counts in version or link summaries. Original turnover handoffs include earlier shares beyond the most recent 100 and can revoke inactive recipients. |
| 10 · Adoption | Verified. One distinct adopter per non-creator who reuses or submits through the catalog. Copies count each reuse. Repeated submission acknowledgements do not inflate adoption. Favorites are personal. Ordinary cards do not include response totals. |
| 11 · Transitions | Verified. Promotion, reporting-line change, deactivation, handover and former-creator attribution. Ownership changes are serialized with policy updates. The recipient’s redundant direct grant is removed. A private inactive-owner recovery requires a known form reference. |
| 12 · UI | Verified on emulated screens. Card actions, permissions, responsive lists, mobile favorites, dark theme, role-specific approval queue and handover. See captures below. |
| 13 · History | Verified. Draft, current publication, shared release and official release can differ. Earlier issued versions remain usable. Authorized live drafts can finish their own earlier edition while a compatible listing remains available. Events also write a short reference to the acting workspace audit log where installed. |
| 14 · Privacy | Verified for the cases in [catalog checks](../../tests/test_forms_catalog.py) and [policy checks](../../tests/test_forms_policy.py). Direct URL or ID knowledge does not confer response access. Old session grants, expired links, regional assignment changes and unauthorized file reads were exercised. No independent security certification. |
| 15 · Enterprise | Verified locally. The [19-step study](governance-scale.md) includes the mixed catalog, three releases, feedback, locks, historical scores, transfer and management hierarchy. See [measurements](governance-measurements.txt). |
| 16 · Regression | 150 distinct passing test cases on the enhancement branch, including 74 Forms cases and 76 related checks. Separate Node builder and WebKit replays are additional evidence. The older complete repository inventory was not repeated in its entirety. |
| 17 · Protection | Verified local worktrees and references. Additive PostgreSQL changes, an upgrade rehearsal with historical rows, idempotent migration replay and recovery in disposable databases. No hosted change. |
| 18 · Training | Six additional searchable [Help articles](../../prototype/src/helpContent.json), [field guide](guide.md#keep-a-personal-form-private) and [training notes](training.md). Videos 47 and 48 remain available. No unrelated training or promotional media changed. |
| 19 · Delivery | This report, visual brief, test ledger, scale record and implementation commits accompany the original examples and recovery guide. |

## Permission matrix

| Role or access path | What it permits | Important boundary |
|---|---|---|
| Standard registered creator | Private authoring in all six categories, reuse and discovery | Current module availability and account status apply. Manager status alone provides no private results. |
| Creator-enabled coordinator | Own forms and explicitly authorized collaboration, catalog and results | Forms-only portal has a self-only people directory. No global employee, route or scheduling access. |
| Restricted respondent | Assigned work and explicit participation, with separately authorized review or export if applicable | No automatic creation or catalog. Employee rows are never converted to credentials automatically. |
| Guest | A valid administrator-enabled account-free invitation | No catalog, operational directory, existing submissions, private files, editing or results. Identity can be unverified. |
| Owner | Controls the form and results, subject to locks | Transfers include historical and future results. Verify the successor before confirming. Former ownership conveys no continuing access. |
| Viewer | Draft and historical structure with grading information removed | No response or edit right. |
| Editor preset | Questions, settings and logic | No automatic key, publishing, response or export permission. |
| Scoring or full questionnaire editor | Grading configuration and keys, with other editing rights as granted | A full editing exception includes scoring. Publishing, distribution and results are separate. |
| Template recipient | Sanitized independent copy | The explicit trusted **Copy including keys** grant is a different operation. Implicit template reuse cannot delegate that grant. |
| Participant | Submit on demand, through a listing, assignment or invitation | No result access follows from participation. Separate access paths are revoked separately. |
| Assignment manager | Preview, issue, inspect responsibilities and transfer eligible tasks within the roster | Existing work survives a structure lock. No automatic response review. |
| Sharing manager | Library sharing, proposals, collection links, close and reopen | Result grants remain independent. Only an administrator can enable public issuance. |
| Publisher or archivist | Publish a validated revision or separately archive and restore | A publisher without distribution authority cannot reopen closed collection. Neither permission replaces an approved release. |
| Individual reviewer | Authorized submissions, evidence, manual grading | No automatic export, structural edit or collaborator permission. |
| Aggregate viewer | Permitted totals and distributions | Individual records and unrelated organizational data remain excluded. Small-group inference remains a policy consideration. |
| Exporter | Download within granted reporting access | An export flag alone is insufficient. Earlier downloaded documents cannot be recalled. |
| Collaborator or visibility manager | Delegate held capabilities to eligible recipients | Cannot edit their own grant, change the owner, widen a regional report, grant approval or override an administrative lock. |
| Regional reviewer | Decide a nominated release in their authorized reporting tree | No organization-wide approval by default. Access is rechecked at decision time. |
| Administrator | Configure named exceptions, transfers, copy limits and approval authority on governed forms | No automatic directory of personal drafts or private results. The queue excludes the creator, requester and owner. The pre-existing administrator-only template approval API remains available to an administrator for their own published, unlocked template with no pending request. |

Grant changes take effect on the next server request, including an existing signed-in session. They cannot erase information already displayed or downloaded. Named policy exceptions, assignments, invitation links, library audiences and direct grants are independent. Check all applicable paths when access must end.

## Browser and release evidence

| Before the enhancement | After the enhancement |
|---|---|
| [Original workspace](screens/workspace.png) | [My Forms, folder shortcut and contextual menu](governance-screens/workspace.png) |
| [Earlier permissions](screens/permissions.png) | [Presets](governance-screens/permissions.png) and [granular controls](governance-screens/collaboration.png) |
| Personal template navigation | [Approved collection with original turnover survey](governance-screens/official.png) |
| No community folder | [390 px favorites](governance-screens/folder.png), [320 px dark](governance-screens/folder-compact-dark.png), [WebKit at 320 px](governance-screens/webkit-320.png) |
| No proposal queue | [Regional request](governance-screens/regional-request.png), [pending queue](governance-screens/pending.png), [review and preview](governance-screens/approval.png) |
| Broad editing controls | [Question-only editor](governance-screens/limited-editor.png), [administrator lock](governance-screens/editing-access.png), [ownership transfer](governance-screens/transfer.png) |

The [catalog workflow](../../tests/browser/forms_catalog.cjs) used separate authenticated contexts for the owner, other ASM, delegated manager and administrator. A second [collaboration workflow](../../tests/browser/forms_collaboration.cjs) applied a question-only grant through the browser, changed a prompt and added a text field on a 375 px screen. The backend retained the protected key. The test also exercises a corrected cover image picker with a locally generated image. The original picker rejected a valid JPEG data URL.

Chromium passed all six Forms browser workflows, including guest and assignment recovery. WebKit passed the author-to-results workflow and both new workflows. The first WebKit collaboration harness used the wrong launch configuration. A separate run interrupted a dashboard setup request by forcing a page reload. The tests now use the established WebKit executable and actual sidebar navigation. Both new cases passed again with page-error assertions intact in Chromium (53.95 s) and WebKit (70.84 s). Phone layouts are browser emulation. The existing compact application header abbreviates long labels at narrow widths. The full module heading and catalog controls remain visible.

The [ledger](governance-tests.tsv) deduplicates by test ID. It includes 66 service, evaluator and recovery cases, six Forms browser cases, two national simulations and 76 related regression cases. The broader run of 70 covered session revocation, recovery, administrator controls, ASM ownership, schedules, transfers, territories, employees, attendance, weather, equipment, personal visits, work orders, hierarchy, security, turnover exports, Help and training. Six additional tests exercised GPS and schedule email drafts. Test warnings included existing timestamp and Pandas deprecations. The previous branch's [879 passes and seven skips](verification.md) are baseline evidence only. New scripts did not remove or weaken those tests.

The original [survey and assessment verification](verification.md), [quiz and mobile captures](README.md), [inspection PDF](examples/Inspection.pdf), [inspection Excel](examples/Inspection.xlsx), [management PDF](examples/Quarter.pdf) and [workbook](examples/Quarter.xlsx) remain available. They are baseline samples. The enhancement reran export behavior against synthetic data.

## Rollout and limits

- **Migration required.** Apply the matching [Forms migration](../../database_migrations/react_forms_v1.sql) in a transaction after the existing prerequisites, following [operations and recovery](operations.md). It adds metadata to fa_forms for attribution, shared and approved versions, proposal, locking and named permissions. It adds fa_catalog_events, fa_favorites and supporting indexes. Backfill uses the existing owner for creator attribution and pins already-approved published templates. Historic attribution before that snapshot cannot be reconstructed. Schedule index creation and backup verification with the database operator.
- **Restoration verified locally.** The upgrade test loaded a prior schema with approved and private forms, grants, assignments, draft and submitted responses. Two migration passes preserved the original columns. The [recovery test](../../tests/test_forms_recovery.py) restored a PostgreSQL dump to another temporary database, compared the Forms tables, replayed the migration, exercised photos, revoked and active links, and completed the original unfinished version. No production recovery was attempted.
- **Policy decisions.** The current installation is treated as one organization. Selected groups resolve to eligible accounts at sharing time. A regional official listing follows current membership in the designated manager’s reporting line. Approving a different scope or transferring results to a new owner is a deliberate action. A manager role alone never authorizes national designation. If a two-person rule must also cover the older privileged administrator template operation, that compatibility decision remains open.
- **Limited.** For an editor without scoring rights, an existing question’s type, option count and some destructive moves are restricted to protect concealed keys and dependencies. Standard owners retain the complete builder when unlocked. The proposal's intended audience and suggested result visibility are review information. Only the chosen scope, actual grants and assignments enforce access. The secondary library tracks distinct non-creator adoption and copy counts. There is no automatic popularity threshold, mandatory assignment, ranking by confidential submissions or public assignment tally.
- **Configuration and further evaluation.** No new paid service is required. Review who may issue guest links, attachment retention and scanning, database backup capacity, encryption, rate limits, proxy timeouts, export queues and small-group privacy before a hosted pilot. The [storage and link constraints](operations.md) still apply. Aggregate data can be sensitive in small groups. Public, self-reported identities cannot reliably enforce one response per person. This is connected operation with retry. Durable offline recovery, production concurrency, real employee sign-in, physical phones, external delivery and independent usability and security assessments remain unverified or deferred.

## Recovery and source record

The isolated development branch forms/governance-20261228 extends the existing Forms Studio, form versions, collection service and reporting. The approved survey remains in its existing workspace. The new local checkpoint checkpoint/forms-before-governance-2900933 and checkpoint/forms-verified-20261228 both resolve to 2900933. Earlier experimental files were compared byte-for-byte and backed up at stash commit 1ccc168. No merge from the independent security branch is required or authorized.

### Original work plan and completion record

1. **Preservation** · verify refs, preserve previous edits and exercise the existing isolated PostgreSQL tests. Completed, 45 passed in 60.31 seconds on 2900933.
2. **Personal and shared** · keep creation private, split live participation from sanitized template copies, independent copies and opt-in searchable library, distinct favorites and usage.
3. **Official versions** · separate decision queue, scoped approvals, pinned version, old releases, change requests, declines and retirement. Never infer response rights from a listing.
4. **Access** · least-privilege collaboration and administrative controls, server validation, revocation, transfers, immutable provenance and audit.
5. **Integration** · existing UI, mobile, dark mode, training, survey, reports and sharing. Keep the community folder inside Forms.
6. **Verification** · fictional lifecycle and denial tests, migration replay and restoration, real browsers, 15,000 stores and 100,000 responses, regression comparison and final evidence.

The deployment is the existing organization boundary. A regional release must stay within the chosen manager's reporting tree. The account-free collection channel remains separately controlled by administrators. No public catalog, changes to login, automatic promotion, organization-wide notification or production changes are planned.

All six phases have supporting evidence in the matrix. The baseline worktree **/tmp/fp-forms** is clean at 2900933. The original checkout at **eb998b9** retains its unpushed preflight commit. The independent security worktree remains clean at **08f15de**. The survey project **b6277ec**, enterprise baseline **65f5028** and security work already included in the Forms baseline remain in its ancestry. There was no separate security merge during this enhancement.

Read-only GitHub checks before and after implementation returned **b0ed16c13397ba4045b98281a62056dd260fde65** for main and **b6277ecf184abc4394473f809a4618fb55efba57** for field-planner-2.0. Neither implementation branch appeared remotely. No Render settings, credentials, hosted records, legacy site or production infrastructure were touched. The local worktree is temporary storage. Its commits and verified branch references are in the original repository's shared Git directory.

### Development commits

- **10e4099** · Record the verified Forms baseline and governance acceptance criteria
- **30eed05** · Pin library releases and approval scope with server-enforced grants locks and handover
- **6e82bf1** · Verify access boundaries, grant changes, historical migrations and live draft continuity
- **d786bb2** · Respect granular authoring and results permissions in the builder and sharing controls
- **5ab8676** · Add a secondary shared library, official collection, approvals and administrator controls
- **7015e93** · Exercise private creation collaboration and end-to-end governance at organizational scale
- **53f4c82** · Teach private creation, audience selection, review decisions, locks and transfers
- **77a096f** · Protect live copy defaults and closed submissions during authorized revisions

The final delivery checkpoint is **checkpoint/forms-governance-verified-20261228**. Run `git rev-parse checkpoint/forms-governance-verified-20261228` to identify the report-inclusive commit. Use a separate worktree from either checkpoint for comparison. Do not reset the original checkout.
