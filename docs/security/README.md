# Field Planner security and privacy assessment

**Local review · 28 December 2026 · Conditional readiness**

## Executive decision

**Keep Field Planner in controlled development. Confirm credential retirement and approve the recovery and data-access procedures before an organizational pilot.** The existing application supports separate operating areas, management reporting and revocation of access. Two small local corrections reduce unnecessary information in error diagnostics. They require no new screen or action by a manager.

The key decision for leadership is who should be able to recover a login, edit another area or take employee information out of the system. The current Manager role includes operational editing and access to sensitive employee exports. A reporting title alone does not confer access. Existing grants were preserved.

The earlier deployment guidance records a past database credential exposure. This project did not inspect credentials or contact the hosted service. Retirement of those credentials remains unverified. That uncertainty matters even if all application checks pass.

| Measured in the isolated lab | Outcome |
|---|---|
| Functional baseline | Reproduced the React build. 21 selected checks passed before changes. |
| Local corrections | Seven diagnostic checks reproduced two issues and passed after correction. Four additional file-handling tests passed. |
| Lifecycle and workload | Four account transition cases, 780 employee identifiers, 15,000 store rows and 15,000 assignments reconciled in the respective controls. |
| National access replay | 307 signed-in workspace lists and eight leadership summaries matched the expected hierarchy. Store ownership and all 45,000 service assignments matched the ledger across 15,000 stores. |
| Recovery | Three months of synthetic operations restored in a second database. 190 tables, 2,416 rows, 161 sequence values and the management summary matched. |
| Performance | 444 paired API requests succeeded. Same SQL count per operation. No sustained degradation observed at this sample size. |
| Final regression | 808 of 815 unique Python tests passed, including 137 browser-named tests. Seven skipped. Three initial failures passed on isolated reruns of both versions. |

No new unresolved functional failure was identified in the exercised paths. The three intermittent failures warrant follow-up. This is a defensive engineering assessment. It does not certify security, compliance, protection against every threat, national capacity or the state of a production system.

[Controls and audit coverage](controls.md) · [Permissions](permissions.md) · [Files, tests and rollback](verification.md) · [Browser results](browser.md) · [Performance](performance.md) · [Dependency review](dependencies.md) · [Progress tracker](progress.md)

## Decisions and priorities

| When | Finding and operational risk | Owner action |
|---|---|---|
| **Immediate** | Previously reported database credential exposure. An active old credential would put confidential operational data at risk. | The service owner should privately verify retirement against administrative records. If retirement is incomplete, authorize a staged replacement and revocation with continuity checks. Do not paste credentials into messages or reports. |
| **Immediate** | The original React import diagnostics could include workbook names, sheet labels or parser details. An engine setup failure could also include a driver-supplied value. | Review the isolated fixes and restrict access to existing diagnostic logs. They do not remove historical entries. Review existing log handling under the organization's retention rules. |
| **Before a pilot** | Knowledge-based recovery remains the principal identity proof. A mistaken recovery decision can give account access to the wrong person. The password derivation work factor also trails current guidance. | Approve an independent recovery method and a staged password-storage review. Plan for existing accounts, shared login compatibility, rollback and measured login capacity. No account or authentication behavior was changed. |
| **Before a pilot** | Reporting relationships can authorize editing, employee contacts, home-location data, leave and operational exports. Leadership may expect view-only access. | The data owner should approve each role and reporting line against the [matrix](permissions.md). Confirm handling of personal locations, GPS audiences, notes, leave and downloads. Verify temporary access removal and offboarding with a second reviewer. |
| **Before a pilot** | Role-filtered navigation coexists with publicly packaged instructional media. Local preferences, copied text and reports may remain on a shared computer. | Review all public training imagery and captions, assign individual browser profiles and define how authorized downloads are stored and disposed of. Decide separately whether any lessons require restricted delivery. |
| **Before a pilot** | The lab's Node runtime is outside its support period. Python resolution is only partly pinned. Actual hosted versions and vendor patch levels are unknown. | Obtain a redacted inventory and current advisory review. Authorize a supported runtime comparison and reproducible dependency plan. Do not infer the server version from the workstation. |
| **Before nationwide use** | Administrative events are distributed, and recording some changes depends on the actor's workspace. A complete independent audit may be difficult. | Approve ownership of log review, retention, access and event coverage. Review legacy diagnostic paths separately. Propose any central audit store or new persistent events for approval. |
| **Before nationwide use** | Local tests cannot show managed database grants, encryption, backup retention, worker-wide login limits, proxy behavior or sustained upload capacity. | Commission authorized staging verification using fictional data and the target architecture. Test backups, continuity and privacy across workers. Keep the earlier [enterprise performance findings](../enterprise-performance.md) open. |
| **Optional** | Staff may benefit from stronger identity controls or a narrower reporting-only role. | Consider organizational single sign-on, MFA or a separate read-only leadership role through a distinct design and approval process. |

The credential verification, operational decisions and any higher-impact engineering work are separate from accepting the local diagnostic changes. No configuration, password, permission, deployment or data-retention decision was made on the owner's behalf.

## Readiness by control

**Green** means the specified behavior was demonstrated within the tested scope. **Yellow** means the control exists with a documented limitation or further work. **Red** means a confirmed protection concern needs attention. **Gray** means independent evidence was unavailable. No overall percentage is assigned.

| # | Control | Rating | Evidence and boundary |
|---|---|---|---|
| 1 | Authentication and login protection | Yellow | Success, normal rejection, activation and origin requirements checked. Process-local limits preserved. No credential attack or live multi-worker test. |
| 2 | Password handling | Yellow | Salted standard-library derivation and constant-time comparison inspected. Current work-factor guidance warrants a separate review. |
| 3 | Account recovery | Red | Reset and prior-session invalidation work. Recovery relies on a knowledge-based answer without independent proof. A stronger process needs approval. |
| 4 | Sessions | Green | Digest-backed sessions, expiration, password-version check, sign-out, disabled-user handling and HTTPS-configured cookie flags verified within the local API. |
| 5 | Account administration | Green | Ordinary role changes, delegated administration, status safeguards and removal of authority were tested with synthetic accounts. |
| 6 | User permissions | Yellow | Server-side role and module controls tested. Sign-off on broad existing management grants remains necessary. |
| 7 | Management hierarchy | Yellow | Existing Manager relationships support multiple levels. There is no separate VP or view-only role. Approval of the organizational mapping remains open. |
| 8 | Workspace isolation | Green | Selected normal reads, edits, downloads and reassignments followed workspace scope. Equivalent store numbers remained separate. This is application-level evidence. |
| 9 | Employee information | Yellow | Authorized contacts and home-location columns exist in exports. Device handling and need-to-know decisions remain. |
| 10 | GPS information | Yellow | Source and audience checks plus redaction coverage. Authorize source access and permitted export audiences explicitly. |
| 11 | Database protection | Yellow | PostgreSQL and instance guards, transaction controls and recovery exercised. Hosted privileges, connection and storage protection unknown. |
| 12 | Application and API controls | Yellow | Origin, type, size, module, action, transaction and error controls sampled. No claim of exhaustive coverage. |
| 13 | Uploads and imports | Yellow | Diagnostics corrected, cleanup verified and large workbooks reconciled. Resource checks vary by format. Private reference files were unavailable. |
| 14 | Exports and draft email | Green | Selected scoped workbooks, PDFs, order, draft-only email, attachments and clipboard content checked. Native mail rendering and recipient-device handling excluded. |
| 15 | Credential management | Gray | Local configuration safeguards reviewed. Historical exposure is documented. Production replacement and revocation evidence was unavailable. Treat confirmation as urgent. |
| 16 | Application logging | Yellow | React workbook and engine diagnostics corrected. Existing logs, legacy behavior and provider retention require separate review. |
| 17 | Administrative audit history | Yellow | Workspace events, module history, transfer records and import receipts exist. No comprehensive central event guarantee. |
| 18 | Dependency maintenance | Yellow | Local manifests match installed dependencies. Local Node support, reproducible Python resolution and current advisory review require attention. |
| 19 | Browser controls | Yellow | Desktop, touch layout, light and dark themes, public media, session metadata and policy headers checked. Physical devices, hosted transport and publication decisions remain. |
| 20 | Preservation and recovery | Green | Logical restore, known-answer checks, interrupted imports, duplicate confirmations and restart behavior verified locally. |
| 21 | Performance impact | Yellow | No repeatable material penalty in matched workflows. Variable CPU load limits precision. National scalability is a separate question. |
| 22 | Organizational readiness | Yellow | Continue local validation. Pilot conditional on resolving the credential, recovery, runtime and privacy decisions. Nationwide rollout unsupported by this evidence. |

## Preservation and change authority

Implementation is limited to the four Python files in `b8fa8a6`. The [technical change record](verification.md) identifies each affected path, its purpose and the regression coverage. The existing Streamlit entry point and pages are unchanged. Its shared workbook reader retains the original default behavior. No UI, navigation, deployment settings, dependencies, data structures, import formats, file limits, report layouts, session policy, privileges or scheduling rules changed. No production access, message delivery, external provider tests, credential operations, pushes, merges or deployments occurred.

Every proposal above affecting authentication, role scope, privacy policy, file handling, dependency versions, hosted settings, new audit structures or infrastructure requires explicit approval. This branch is for local review only. The previous transfer and carryover decisions remain outside this project.

## Local review and rollback

The separate WSL worktree is `/home/aniz/field-planner-security` on `security/local-hardening-65f5028`. The local checkpoint `checkpoint/security-65f5028` and untouched development branch are at `65f5028632861883d91f241a118246ff0f650a07`. Main is at `b0ed16c13397ba4045b98281a62056dd260fde65`. From the security worktree, `git rev-parse HEAD` returns the exact report revision. The original checkout is immediately available. See [the recovery instructions](verification.md#local-recovery-procedure) before reversing any local work.
