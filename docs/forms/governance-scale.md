# Forms governance at national scale

## Scope and reproduction

The [governance study](../../tests/test_forms_governance_scale.py) uses the existing enterprise resource guard and [fictional organization](../../tests/test_turnover_scale.py). It runs the React API in-process with Starlette TestClient and a PostgreSQL cluster created specifically for this test. The fixture disables TCP, rejects a supplied test URL and destroys its temporary database after the run. The test requires both opt-ins below. Use an isolated Linux environment with the dependencies in [Operations](operations.md), PostgreSQL utilities on PATH, and no hosted credentials.

```sh
unset FIELD_PLANNER_REACT_TEST_URL FIELD_PLANNER_API_DATABASE_URL DATABASE_URL FIELD_PLANNER_DATABASE_INSTANCE_ID
export FIELD_PLANNER_DISPOSABLE_POSTGRES=1 FIELD_PLANNER_GOVERNANCE_SCALE=1
export PYTHONPATH="$PWD:$PWD/tests:${PYTHONPATH:-}"
python3 -m pytest -qs tests/test_forms_governance_scale.py
```

The test signs in 30 ASMs, four regional managers, three directors, an executive manager and an administrator. Two technicians and two coordinators have separate Forms credentials. The 30 workspaces have 500 fictional stores and 26 employees each, giving 15,000 stores and 780 technicians. The employee records alone have no portal access.

Each ASM creates ten forms through the API. The combined background population comprises 30 drafts, 30 private publications, 30 archived forms, 30 shared live forms, 120 shared templates, 30 shared templates awaiting organization review and 30 approved organization templates. Additional forms exercise private team collection, selected live participation, reuse and national assignments. The study checks for duplicate or missing cards across pages. Sensitive response data does not belong in catalog entries.

The executive issues the 15,000 store responsibilities using an authenticated preview and confirmation. A second preview must find 15,000 duplicates. The test derives the expected owner from each store number independently. For comparable reporting loads it inserts 100,000 synthetic submissions directly in SQL using the five-question fixture from the [earlier study](scale.md). Version 1 has 10,000 completed responsibilities. Version 2 has 90,000 optional submissions. The workload includes 5,000 outstanding locations. It exercises analytical reads at that size, without simulating 100,000 simultaneous API users or uploading media.

## Observed lifecycle

1. **Private team.** ASM 101 created the form and assigned the first release to two separately provisioned technicians. Their scores were 0% and 100%. The two submissions stayed private when a coordinator received Edit and a second coordinator received View. An unrelated ASM, the regional manager and the administrator were denied access to the private response. The restricted respondents could not browse the catalog.
2. **Community reuse.** The owner listed a template. Four ASMs adopted it, one twice, producing five independent drafts. Their copies excluded grading keys, private feedback, directory suggestions, notes, responses and collaborators. Editing a copy left the source unchanged. The form ranked first by adoption without receiving approval. An account's favorite was absent from another account's favorites.
3. **Decision and release.** The owner nominated version 1 for regional review. The authorized regional manager saw the sanitized questionnaire and permission counts, requested a change, then approved version 2. A stale version 1 decision failed. The official listing used the same form ID. All eight ASMs in the selected region could see the release. Sample accounts across each other region could neither find the listing nor copy it.
4. **Controlled revision.** The administrator locked editing and disabled copying. The owner and the former editor could no longer save or publish. ASM 102 received editing, publishing and sharing exceptions. They changed wording and the answer key, then requested review. The official listing stayed on version 2 until the manager approved version 3. The designated editor could not approve their submission or read historical results.
5. **Continuity.** A fixture update deactivated the creator. The previous browser session stopped working. The administrator transferred ownership to ASM 103. The regional manager, new owner and designated editor had each been denied that control. A repeated transfer using the stale policy revision failed. The original owner ID remained recorded as creator, the lock and designated editor persisted, and both version 1 records matched the original details, scores and notes. The new owner exported the original wording and response through Excel and submitted a version 3 response scored against the revised key. The administrator and reviewer still had no response access.
6. **Separate live channel.** A selected manager submitted a different shared live form. An unrelated ASM had no listing or participation access. The manager could neither reuse the form as a template nor view its results. Unsharing stopped new starts.

## Reconciliation

Each of the seven subordinate managers had an explicit aggregate grant scoped to their current reporting areas. For each manager, the test derives expected submissions from the assigned store numbers with a nonzero remainder after division by three. It compares each total against that manager's API result. The workload reconciles **10,000 completed of 15,000 assigned, or 66.7%**, despite the 90,000 unassigned submissions. The manager with 4,000 stores could access neither an optional individual record nor the consolidated workbook. The executive total uses distinct responsibilities. Larger regions contribute proportionally to the national result.

## Measurement method

The [earlier profile](national-metrics.txt) recorded direct Python service operations on the same synthetic geography. The service comparison below uses that workload with 300 additional forms and a new permission model. The API measurements additionally include local request handling, session checks, permission evaluation and response serialization. Each SQL call is one SQLAlchemy execution event. The test samples resident memory and CPU activity for the whole machine. Its requests are sequential. A signed-in account may retain an idle connection. Connection count therefore differs from concurrent user load. No external network, physical handset, browser rendering, proxy or production host was measured.

## Results on December 28, 2026

Both runs passed on a virtualized Intel i7-1065G7 exposing eight logical processors and about 7.6 GiB of system memory. The first run took 79.31 seconds including setup and teardown. Its ASM landing-page query took 328.9 ms when the account owned ten forms. The implementation subsequently grouped counts across authorized form IDs and added a partial index for submitted records needing review. The second run completed in **79.07 seconds** with additional checks for private flags, restricted totals and creator attribution.

### Direct service operations

Each cell gives a single observation in milliseconds. The earlier study had four forms and no personal ASM forms. The two governance runs use the larger mixed population. SQL calls are for the second governance run.

| Service | Earlier study | Governance, first | Governance, revised | SQL calls |
|---|---:|---:|---:|---:|
| ASM workspace | 11.5 | 328.9 | 12.4 | 7 |
| Executive workspace | 168.3 | 89.1 | 32.1 | 7 |
| Regional summary, 4,000 assignments | 97.5 | 143.8 | 120.7 | 6 |
| Director summary, 7,500 assignments | 129.4 | 158.1 | 155.9 | 6 |
| National assigned population | 152.8 | 227.4 | 241.6 | 6 |
| All submissions, summary panel | 490.8 | 784.8 | 864.6 | 6 |
| All submissions, summaries, groups and first page | 695.0 | 1,058.5 | 1,098.8 | 8 |
| Records page 100 | 139.9 | 194.8 | 167.4 | 3 |

The grouped-count queries added two SQL executions compared with the initial governance run while sharply reducing measured workspace latency. Some reporting reads took longer than in the earlier study. They use the same reporting service and query counts. Host activity, connection count, workload and database statistics differed. A quiet-host replay with repeated measurements would help separate those factors.

### Authenticated local API

All timings below come from the revised run. The catalog checks found **180 distinct Shared entries** and **30 distinct Main entries** across pages of 24. Each page count excluded private, archived and draft records. The approval queue contained 30 pending submissions. The earlier study predates the catalog and approval workflow, so it provides no matching approval or search timing.

| Operation | Requests | Median ms | Maximum ms | SQL calls per request |
|---|---:|---:|---:|---:|
| Shared, first page | 7 | 13.03 | 14.80 | 6 |
| Main, first page | 7 | 12.46 | 14.18 | 7 |
| Search for one shared live form | 7 | 11.55 | 12.44 | 6 |
| Approval queue | 7 | 15.22 | 16.90 | 6 |
| Popular sort after five copies | 7 | 29.14 | 35.59 | 6 |
| ASM workspace | 5 | 25.30 | 30.62 | 12 |
| Executive workspace | 5 | 53.13 | 56.58 | 12 |
| Denied individual response | 7 | 16.58 | 17.92 | 8 |
| Authorized editor open | 7 | 50.84 | 64.03 | 8 |
| Manager review preview | 7 | 21.61 | 28.00 | 10 |
| Executive summary | 3 | 797.22 | 850.73 | 13 |
| Director 11 summary | 3 | 239.41 | 249.05 | 16 |
| Regional manager 21 summary | 3 | 261.26 | 288.02 | 16 |

The other two directors returned summaries in 169.18 and 188.56 ms. The three other regional managers took 235.25, 287.68 and 242.24 ms. Each result represents one request. Each manager's payload excluded individual records and grouped identities. Their workspace tiles withheld unscoped counts.

| Single authenticated write or preview | Milliseconds | SQL calls |
|---|---:|---:|
| Preview 15,000 stores | 251.24 | 40 |
| Issue assignments | 793.58 | 55 |
| Request changes | 17.90 | 11 |
| Approve version 2 | 27.59 | 14 |
| Set editing policy | 21.93 | 10 |
| Approve version 3 | 22.43 | 14 |
| Transfer ownership | 24.47 | 11 |

The final sample reported a 166 MiB database, 468 MiB resident test process, 4,627 MiB available system memory, 45 database connections and zero lock waits. The second run also recorded 2,692.8 ms for the synthetic response load including the store ownership check and table statistics. Machine activity rose from about 15% busy during assignments to 76% during one approval. The samples do not establish peaks or production capacity. The first governance workflow run and the rerun both used temporary local sockets with separate databases. No full-volume export, external delivery, unattended approvals or concurrent catalog stress test was included in these runs.

## Release verification and replay

After the initial comparison, workspace audit receipts and the history and grant protections were added. A further release run on the same virtualized Intel i7-1065G7 host (eight logical CPUs, about 7.6 GiB guest RAM) exercised both simulation files in 172.73 s. Browser checks ran concurrently. These are measured local service timings. The browser runs did not simulate customers generating national reports over a network.

| Authenticated action | Observations | Median or single sample in ms | SQL calls |
|---|---:|---:|---:|
| Shared catalog | 7 | 20.96 | 6 |
| Official catalog | 7 | 17.34 | 7 |
| Search shared titles | 7 | 17.40 | 6 |
| Pending requests | 7 | 22.50 | 6 |
| Editor access | 7 | 48.44 | 8 |
| Denied response | 7 | 21.76 | 8 |
| Approve v2 and v3 | 1 each | 34.62 and 32.30 | 17 each |
| Transfer owner | 1 | 25.07 | 14 |
| National summary | 3 | 1,314.25 | 13 |
| Director 11 summary | 3 | 241.62 | 16 |

The 15,000-store issue took 1,336.76 ms in the governance fixture. Its final resource check reported 4,212 MiB available system memory, a 473 MiB resident process, 45 connections, no lock waits and a 167 MiB database. The [full national test](../../tests/test_forms_scale.py) also ran in the same batch and successfully checked the exported workbook archive. The slower export prompted a separate replay of that file without concurrent Forms browser tests. It passed in 58.41 s.

| Direct service measurement | Concurrent run, ms | Separate replay, ms |
|---|---:|---:|
| Preview assignments | 522.8 | 248.2 |
| Issue assignments | 1,703.6 | 971.9 |
| ASM workspace | 22.8 | 11.9 |
| Executive workspace | 56.1 | 24.9 |
| Full national report | 1,694.9 | 748.2 |
| Summary panel | 1,327.0 | 616.7 |
| Records page 100 | 314.1 | 174.8 |
| Consolidated Excel | 49,226.0 | 24,602.6 |

The replay workbook was 6,069,991 bytes. Export at this volume still needs a hosted timeout, memory and queue assessment before rollout. The final resource check reported 5,969 MiB available, 450 MiB process RSS, five connections, zero lock waits and a 154 MiB database.

| Questions | Open p50 ms | Save p50 ms | Submit p50 ms |
|---|---:|---:|---:|
| 5 | 25.45 | 20.78 | 20.62 |
| 25 | 18.37 | 19.86 | 22.09 |
| 100 | 24.54 | 44.60 | 31.39 |
| 200 | 32.10 | 37.43 | 38.42 |

Each replay batch ran eight simultaneous operations. The raw [governance and national output](governance-measurements.txt) includes the host activity, call counts and maximums. Comparing single runs cannot isolate all sources of timing differences.

### Final control replay

Following the last server changes at 77a096f, the 19-step governance study and both new Chromium workflows passed together in 87.83 s. The fixture again verified three releases, two approvals, access isolation, scores and reassignment. During this run, median shared discovery was 14.93 ms, official discovery 12.29 ms, shared search 11.40 ms and the approval queue 12.24 ms (seven requests each). Median national summary time was 510.54 ms (three requests). The two approval writes took 15.93 ms and 15.99 ms, and handover took 15.31 ms. The final database occupied 167 MiB and reported no lock waits. These observations reflect this machine and fixture only.
