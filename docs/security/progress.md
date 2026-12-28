# Local security review tracker

On 28 December 2026 the clean development checkout, GitHub development branch and local checkpoint `checkpoint/security-65f5028` matched `65f5028632861883d91f241a118246ff0f650a07`. Main was `b0ed16c`. Only the separate worktree on `security/local-hardening-65f5028` is in scope for edits.

| Project sections | Status | Evidence |
|---|---|---|
|1–2 · Preservation and isolation|Passed|Separate local worktree. Synthetic socket-only PostgreSQL. Build matched the original frontend. 21 functional controls passed before application edits.|
|3 · Guidance|In progress|ASVS, OWASP cheat sheets and NIST SSDF reviewed for applicable controls.|
|4–9 · Identity, access, privacy and API|In progress|Four transition checks passed, including temporary administration and actor audit. Wider suite in progress.|
|10–14 · Files, output, configuration, audit and recovery|In progress|Seven privacy assertions retested. All four temporary file tests passed. Matched 190 tables after restoration.|
|15 · Dependencies|In progress|Inventory collected from the isolated offline environment and frontend lock.|
|16 · Browser|In progress|Public and authenticated playback and role-filtered training checked on both builds.|
|17 · Performance|In progress|444 paired responses plus 111 preliminary calls. No SQL count change.|
|18–19 · Corrections and approvals|In progress|Reversible diagnostic changes b8fa8a6. No policy changes.|
|20–21 · Regression and recovery|In progress|Full post-change suite started. Synthetic recovery and interruption controls passed.|
|22–24 · Assessment and acceptance|Not started|Report after regression and timing review.|
