# Field Planner · Forms & Assessments

**Current governance release** · Start with the [illustrated brief](Governance-brief.pdf) and [implementation report](governance.md) for private creation, shared and official libraries, review authority, locks, transfers, updated regression results and current branch information. The sections below record the underlying Forms baseline. The governance report supersedes earlier access and discovery guidance.

**Executive and technical review · December 28, 2026 · local development**

Field Planner now has a Forms & Assessments workspace, a shared questionnaire editor and respondent experience, separately controlled participation and reporting, and an opt-in public collection path. The owner can take a new form from draft to a versioned publication, assign work, collect answers and open the underlying results. The national simulation reconciled **10,000 completed responsibilities out of 15,000**, or **66.7%**, even after 90,000 more optional attempts were added. This is a local test result.

**The original New Site Turnover Survey stays in place.** Open it from its existing Additional Tools shortcut or from Forms. Its editor, six sections, 47 questions, original IDs, versioned records, store workflow, notes, drafts, autosave, history, management reports and specialized Excel and PDF output stay with the existing survey. The new adapter reads the current approved template for an independent editable copy. Editing, publishing or sharing that copy does not change the official survey. Official inspections remain authenticated. No automatic migration of operational records was performed.

The implementation is suitable for further isolated evaluation. Before any hosted pilot, resolve the account, storage, external collection, retention and scaling decisions in [Operations and recovery](operations.md). There has been no deployment or remote write.

[Six-page executive brief](Executive-brief.pdf) · [Field guide](guide.md) · [Lesson 48](../../prototype/public/training/48.mp4) · [Training evidence](training.md) · [Project ledger](PROJECT.md) · [Browser measurements](builder-checks.md) · [Scale and reconciliation](scale.md) · [Test evidence and change record](verification.md)

## A first visit

1. Open **Additional Tools → Forms & Assessments → Create New → Blank Form**. Enter a title and the first prompt. Use **Add Question** four times. Change types inline. The save indicator follows the server acknowledgement.
2. For a branch, set “Was the visit on schedule?” to Yes / No. Next to No, choose **Add Follow-Up**. Enter “What delayed the visit?” and choose text. Answer No in **Preview → Mobile**, then change to Yes. The explanation should disappear. Return to the same editor. Sample responses never enter Results.
3. In **Assign & Share → Permissions**, choose any collaborators and the rights they need. Select **Publish** and review the recipients. To require a response, select people or a group, examine **Preview assignments** and issue the assignments. Each person uses **Assigned to Me** or their **Responsibilities → Assignment link**.
4. For optional responses choose **Collect Responses**. The default requires authentication. Restrict it to named people by choosing **People with response permission** and granting Respond. With administrator approval, **Anyone with the link** opens an isolated form. Save the address or QR code while it is displayed. Share manually through a message, the device share sheet or an email draft. No message is sent automatically.
5. Open **Results**. Select a choice bar, inspect the matching records and use **Back** to clear that drill-down. Reviewers can grade submissions. Authorized exporters can obtain the filtered Excel or PDF. For a store inspection with existing operational access, deliberately confirm a linked Follow-Up. No automatic work order, employment decision or schedule change follows a response.

### Nested inspection example

Start from **Templates → Landscaping Property Assessment**. Answer Yes to irrigation, No to operational, then select an underground leak. Follow the work order question to its number or explanation. Choose another issue as well to test simultaneous branches. Use **Tree** to focus on a parent, then return to **List**. Both views edit the same IDs. The [guide](guide.md) covers grouped rules, multiple destinations, quantity-driven sections, manual grades and sharing.

![Field Planner Forms workspace](screens/workspace.png)

| Build and test | Assign and review | Field and guest experience |
|---|---|---|
| [Templates](screens/templates.png) | [Assignments](screens/assignment.png) | [Authenticated phone](screens/respond.png) |
| [Questionnaire](screens/builder.png) | [Permissions](screens/permissions.png) | [Interrupted connection](screens/offline.png) |
| [Question editor](screens/editor.png) | [Collect Responses](screens/share.png) | [Guest at 320 px](screens/guest-320.png) |
| [Nested follow-up](screens/nested.png) | [Invitation](screens/invitation.png) | [Guest at 375 px](screens/guest-375.png) |
| [Tree](screens/tree.png) | [Results](screens/analytics.png) | [Guest at 430 px](screens/guest-430.png) |
| [Tree on phone](screens/tree-320.png) | [Selected records](screens/drilldown.png) | [Tablet](screens/guest-768.png) |
| [Phone preview](screens/preview.png) | [Individual response](screens/record.png) | [Landscape](screens/guest-844.png) |
| [Turnover handoff](screens/handoff.png) | [Map](screens/map.png) | [Coordinator](screens/portal-review.png) |
| [Quiz result](screens/quiz.png) | [Follow-Up confirmation](screens/followup.png) | [WebKit at 390 px](screens/webkit-guest-390.png) |

<img src="screens/guest-390.png" width="290" alt="Standalone phone questionnaire"> <img src="screens/quiz.png" width="290" alt="Quiz receipt"> <img src="screens/nested.png" width="250" alt="Mobile follow-up editor">

### Fictional completed examples

| Example | Files | Visual checks |
|---|---|---|
| Individual inspection with four separate HVAC units and their evidence references | [PDF](examples/Inspection.pdf) · [Excel](examples/Inspection.xlsx) | [PDF first page](screens/Inspection-pdf-1.png) · [Workbook](screens/Inspection-workbook.png) |
| Quarterly roll-up with six of eight tasks complete | [PDF](examples/Quarter.pdf) · [Excel](examples/Quarter.xlsx) | [PDF first page](screens/Quarter-pdf-1.png) · [Workbook](screens/Quarter-workbook.png) |

The individual PDF can also be printed. Workbook previews approximate the cells and styling. No native Excel installation or physical printer was used. The sample attachments are fictional. Export references preserve access controls and require permission to retrieve the underlying bytes in the app.

## Access and sharing matrix

| Identity or grant | Permitted action | Boundary |
|---|---|---|
| Website User, Manager, Admin | Create personal forms and use their authorized directory | No automatic access to others' personal results. Account role alone does not authorize review. |
| Owner | Edit, publish, revise, archive, grant access, assign, issue or revoke links, review and export | Approval of organization templates and external availability require Admin controls. |
| Co-editor | Edit the draft, rehearse and view historical questionnaire versions | Can see scoring configuration. No publishing, grants, results or exports from Edit alone. |
| Assignment manager | Preview, issue and move unstarted responsibilities within the authorized roster | Existing assignments outside a delegate's roster remain with the owner. No automatic access to submitted answers. |
| Named respondent | Open their assigned version or an explicitly shared on-demand form | No other submissions or grade keys. An invitation URL alone cannot open an assigned task. |
| Individual reviewer | Inspect submitted answers and attached evidence, see summaries and grade manual questions | No draft contents. Export permission is separate. Linked tasks additionally require existing operational workspace access. |
| Aggregate viewer | See combined counts, distributions and means | No individual records, names, open answers, map points or person-level drill-down. Small cohorts may still be recognizable. |
| Exporter | Download what the separate results grant allows | Aggregate-only exports contain summary data. Export alone confers no read rights. |
| Regional reporting grant | Constrain review, aggregate and export to the manager's current reporting areas | Matches frozen assignment areas. Excludes unassigned attempts. A manager who loses scope loses that view. |
| Explicit template-copy grant | Reuse the published definition, including scoring keys | Only use for trusted authors. General organization discovery omits keys. Copies have independent ownership and version histories. |
| Restricted portal account | Complete assignments, receive explicit result rights and receive specific completed turnover handoffs. Creation is opt-in. | Separate credentials. No employee directory, attendance, routes, GPS, scheduling, website administration or general reporting. No automatic account creation from employees. |
| Guest | See the exposed version, submit and, when permitted, update the same private response | No navigation, directory feed, dashboard, grading keys, prior public records, media downloads or analytics. Identity fields are self-reported. |

A link can be authenticated, limited to people with Respond permission, or account-free. A named invitation accepts a single submission and records the label's completion. A forwarded invitation cannot identify the recipient. Anonymous collection omits requested contact fields but uses a pseudonymous browser identifier. Uploaded or free-text content can identify people. Use assigned work for verified completion against a signed-in account. Invitation receipts and guest continuation require a separate session secret. Link expiry, revocation, the form state and the administrator switch are checked at the service.

## Implementation matrix

**Verified** indicates a working path exercised locally. **Limited** indicates implemented behavior with material constraints. **Approval**, **configuration**, **unverified** and **deferred** are called out explicitly. A passing example does not certify every combination.

| Request | Where to find it | Status and extent |
|---|---|---|
| 1 · Protection | [Ledger](PROJECT.md), [change record](verification.md) | Verified local survey and security checkpoints, integrated only in the new worktree. Remote approval beyond the named Git refs is unverified. |
| 2 · Turnover | Additional Tools shortcut, Forms → Templates, Access | Verified initial and revised definitions, frozen reports and coordinator handoff. Copies use standard Forms validation and exports. |
| 3 · Navigation | [Workspace](../../prototype/src/forms/Workspace.jsx), dashboard, Manager tools | Verified six internal views, create, attention, search, status, recent ordering and account-local list/card preferences. Assignment pages are bounded. The form catalog loads accessible metadata together. |
| 4 · Presentation | [Workspace styles](../../prototype/src/forms/workspace.css), [editor](../../prototype/src/forms/builder.css), [runner](../../prototype/src/forms/runner.css) | Verified desktop and emulated mobile examples in both themes. Independent human assessment and physical-device testing are unverified. |
| 5 · Creation | Create New, Manage and Versions | Implemented six categories plus template and duplicate paths, autosaved drafts, cover and instructions, archive, restore, close, reopen and revision. Restored published forms reopen in the closed state for deliberate reactivation. |
| 6 · Authoring | [Builder](../../prototype/src/forms/Builder.jsx), [field editor](../../prototype/src/forms/BuilderFields.jsx) | Inline cards, insert, duplicate, drag, keyboard moves, sections, validation, notes, images, collapse, undo and redo. Undo history is in memory. |
| 7 · Types | [Type catalog](../../prototype/src/forms/builderModel.js), [Runner](../../prototype/src/forms/Runner.jsx) | Basic choices, dates and text, ratings, grids, ranking, quantity, measurements, files, calculations, directory fields and information. Directory suggestions depend on existing modules and signed-in context. Vendor and equipment lists are author supplied. No procurement integration. |
| 8 · Branches | Answer → Add Follow-Up | Verified six successive levels, repeating children, shared choices, moving and duplicating families, changing or removing dependencies, main-question conversion and forward destinations. Branches use ordered questions and stable IDs. |
| 9 · Tree | Build → Tree | Verified selection, parent navigation, search, branch focus, collapse and keyboard access on a 200-level chain. Tree is a connected outline with rule labels. No arbitrary graph canvas. |
| 10 · Rules | [Rule editor](../../prototype/src/forms/BuilderRules.jsx), [server evaluator](../../src/forms_engine.py) | Comparison, text, range, answered, multi-choice and nested AND/OR, required notes, flags, conditional evidence, section controls, skip, end and jumps. Forward references are constrained. Common contradictions are checked. Exhaustive reachability for all mixed expressions is deferred. |
| 11 · Repeated units | Repeating group | Verified count-driven and manual entries, distinct IDs and export detail. Up to 50 entries per group. Nested repeats and individually scored subfields are deferred. |
| 12 · Sections | Build and Design & settings | Section order, instructions, visibility, grouping, question or section steps, continuous and inspection presentation, applicable progress. Walkthrough groups share the scrolling renderer. |
| 13 · Appearance | Design & settings | Six coordinated palettes, image, density, layout and progress style. Independent organization branding administration and unrestricted personalization are deferred. |
| 14 · Preview | [Preview and confirmation](../../prototype/src/forms/Participate.jsx) | Shared respondent renderer with widths, sample reset, visibility explanations, server scoring, reviewer summary, PDF and Excel. No account impersonation or persistent preview uploads. |
| 15 · Sharing | [Distribution](../../prototype/src/forms/Distribution.jsx) → Permissions | Verified owner-controlled grants, authorized hierarchy selections, separate result and export controls and publication summary. The owner retains full review. No forced leadership policy was assumed. |
| 16 · Restricted access | [Access](../../prototype/src/forms/PortalAdmin.jsx), [identity service](../../src/forms_access.py) | Verified separate restricted accounts with explicit team associations and per-survey handoff. Production identity lifecycle requires approval. |
| 17 · Assignment | Assign → Preview assignments | Verified person, store, person/store and on-demand modes, selectors, ownership, missing associations, duplicate prevention and confirmation. On-demand access creates no required row. Resolve ambiguous assignments in the selection before issue. |
| 18 · Recurrence | Assign, Responsibilities, [membership](../../src/forms_membership.py) | Verified recurring calendar arithmetic, local dates, due and closing windows, reminders and separate periods. Up to 732 periods and 50,000 responsibilities per batch. Refresh of future unopened work is issuer-confirmed. Unattended resynchronization is deferred. |
| 19 · Attention | [Dashboard notice](../../prototype/src/forms/Notice.jsx), My Forms, reminder draft | Open work, due soon, late work, drafts and forms requiring review. Review notices cover owners and unrestricted reviewers. Regional reviewers open Results directly. In-app counts and manual drafts only. No email scheduler, background push or external notification. |
| 20 · Quizzes | Quiz or Test, scoring, Results → Pending grade | Verified 20 questions, threshold, partial and manual grading, retakes, pending state and timing. Supports training reference, shuffling within dependency constraints and optional release. Limits apply per assignment or link participation context. No certification, proctoring or global learner limit. |
| 21 · Inspections | Review flags, weights, [Follow-Up handoff](../../src/forms_followup.py) | Exclusions, weighted sections, recommendations and manual confirmation. Existing workspace and module checks apply. No automatic maintenance or personnel action. |
| 22 · Phone | [Runner](../../prototype/src/forms/Runner.jsx) → Review answers | Verified touch-sized choices, notes, incomplete-review navigation, step controls, save and exit and responsive widths. No physical handset test. |
| 23 · Recovery | [Acknowledged writer](../../prototype/src/forms/client.js), [collection](../../src/forms_collect.py) | Verified offline wait, retry, version conflict handling, resume, repeated request idempotency and private restart. Unconfirmed changes remain in memory. Permanent offline storage is deferred. |
| 24 · Evidence | Photo and file questions | Protected PostgreSQL storage, camera picker, previews, notes, removal, normalization, server validation and cleanup. See [hosting requirements](operations.md). No resumable chunk upload or malware service. |
| 25 · Analytics | [Results](../../prototype/src/forms/Results.jsx) | Assignment, draft, submission, score, review, trend, categorical and numeric summaries, filters and reversible drill-down. Free text appears in records. General text mining, arbitrary cross-tabs and active completion timing are deferred. |
| 26 · Accuracy | [Reporting service](../../src/forms_reports.py), [reconciliation](scale.md) | Verified responsibility counts independent of attempts, submitted attempts, pending and failed counts and the mean of graded attempts, hidden answers excluded, scope and version filters. Calendar, score and answer filters can narrow a population. |
| 27 · Management | Manager tools → Forms & Assessments → Results → Groups | Current authorized area scopes and frozen hierarchy labels, area, team, respondent and store drill-down. Screen and summary exports display up to 500 groups. Shared display names can combine in grouped summaries. No inferred access to private forms. |
| 28 · Geography | Results → Map | Stored coordinates and answer/status filters with existing map markers. Limit 20,000 mapped records. No tracking. Off-origin tiles blocked in the test environment. |
| 29 · Reports | Individual, filtered and consolidated downloads | PDF, printable inspection and structured version, repeat and note worksheets. Media referenced by ID. Large exports are synchronous. Native desktop Excel rendering remains unverified. |
| 30 · Library | [Starter definitions](../../prototype/src/forms/templates.js), Templates and Organization Forms | Nine starter definitions plus the official turnover entry. Private, shared and approved copies, versioning and archive. Built-in quizzes are examples, unsuitable as confidential exams without rewriting. |
| 31 · History | Versions, [schema](../../database_migrations/react_forms_v1.sql) | Published documents are append-only through the API. Links, drafts and existing work retain the published version. New assignments use the current version. Versioned content is preserved. Historical generic exports use the current report renderer. |
| 32 · Scenarios | [Acceptance table](verification.md) | A–K exercised through service tests and selected end-to-end browser flows. Human usability and real organizational transitions remain unverified. |
| 33 · Scale | [National run](scale.md), [browser timings](builder-checks.md) | Local synthetic reads, writes, historical attempts, recurrence, query counts, memory and export checks. No production capacity claim. |
| 34 · Controls | [API dispatch](../../src/react_forms.py), [operations](operations.md) | Module, role, session, scope, form and record checks. Functional permission tests only. Hosted abuse controls and independent security review remain outstanding. |
| 35 · Visual QA | [Screens](screens/), [verification](verification.md) | Chromium and WebKit with loopback data, keyboard, touch emulation, dark/light examples and orientation changes. No exhaustive device or accessibility certification. |
| 36 · Instruction | [Guide](guide.md), Help and Video 48 | Ten searchable articles and one narrated lesson with captions and chapters. Earlier recordings preserved. Additional topic-specific recordings are deferred. |
| 37 · Regression | [Verification](verification.md) | Recorded by suite and fixture. Private data and external providers excluded. |
| 38 · Execution | [Project tracker](PROJECT.md) | Isolated branch, small commits, concurrent implementation and review, status by phase. |
| 39 · Delivery | This report, [recovery](operations.md) and [evidence](verification.md) | Local artifacts only. Release, main integration, remote writes and hosted changes require separate approval. |
| Additional sharing | [Collect Responses](../../prototype/src/forms/Links.jsx), [standalone entry](../../prototype/src/main.jsx) | Three audiences, single-recipient tracking, per-link limits, expiry, revocation, edits, optional identity fields, local QR, device share and email draft. Outlook, Teams and SMS depend on device apps. No messages sent. |
