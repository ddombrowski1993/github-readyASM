# Local security review tracker

On 28 December 2026 the clean development checkout, GitHub development branch and local checkpoint `checkpoint/security-65f5028` matched `65f5028632861883d91f241a118246ff0f650a07`. Main was `b0ed16c`. Only the separate worktree on `security/local-hardening-65f5028` is in scope for edits.

| Project sections | Status | Evidence |
|---|---|---|
|1–2 · Preservation and isolation|Passed|Separate local worktree. Synthetic socket-only PostgreSQL. Build matched the original frontend. 21 functional controls passed before application edits.|
|3 · Guidance|Reviewed|ASVS, OWASP cheat sheets and NIST SSDF reviewed for applicable controls.|
|4–9 · Identity, access, privacy and API|Partially verified|Four transition checks and 307 national session comparisons passed. Account recovery and sensitive management access require decisions.|
|10–14 · Files, output, configuration, audit and recovery|Partially verified|Seven privacy assertions retested. All four temporary file tests passed. Matched 190 tables after restoration.|
|15 · Dependencies|Partially verified|87 Python requirements checks and 110 lock entries reviewed. Current service inventory and advisory status unknown.|
|16 · Browser|Partially verified|Public and authenticated playback and role-filtered training checked on both builds.|
|17 · Performance|Partially verified|444 paired responses plus 111 preliminary calls. No SQL count change.|
|18–19 · Corrections and approvals|Retested|Reversible diagnostic changes b8fa8a6. No policy changes.|
|20–21 · Regression and recovery|Retested|808 passes, seven skips. All three initial failures passed in isolation on both versions. Recovery and interruption controls passed.|
|22–24 · Assessment and acceptance|Requires business decision|[Assessment](README.md) completed with conditional readiness. Organizational pilot, production and release decisions remain with the owner.|

## Verification notes

- Both versions preserved all 780 employee identifiers and 15,000 store and PMT assignment rows in the in-memory workbook comparison. Repeated the workbook timing with the browser suites stopped.
- The first national hierarchy run stopped at its resource guard while browser suites shared the workstation. The complete isolated rerun verified all eight checkpoints with the guard enabled. No scope, ownership or assignment discrepancy was observed in that replay.
- Four groups of tests ran against independent synthetic installations. The BET tracker, managed sections and PMT sequence cases passed on separate repeats. The original failures and seven outstanding skips remain in the [test record](verification.md).
- GitHub read-only verification agreed with the initial development and main branch revisions. No publication, deployment, infrastructure or production work took place.
- For the local review, start with [the executive decision](README.md) and [the approval priorities](README.md#decisions-and-priorities). The next step for the service owner is private confirmation that previously reported credentials were retired. No secret value is required in this tracker.
