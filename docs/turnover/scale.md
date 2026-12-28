# How survey history affected everyday operations

**The paired national run passed all 283 measured requests**, including 100 requests in the simultaneous group. All expected totals matched. Every dashboard pair returned exactly equal data. The initial national dashboard slowdown did not recur in the matched comparison. The ASM median was 5.69 ms higher with surveys. The p95 was lower. This is insufficient evidence for a material regression or a speed improvement. The run took 185.56 seconds including setup and teardown.

## Scope and independent checks

The [national test](../../tests/test_turnover_scale.py) uses the existing isolated PostgreSQL fixture. Thirty fictional ASM workspaces each hold 500 stores and 26 technician records. Four regional managers report through three directors to a single Manager with national scope. The application calculates those relationships with its normal access rules. The independent expected regional sizes are 8, 8, 7 and 7 ASM workspaces. The first director sees 15.

The workload inserts 500 survey snapshots per area for a read benchmark. All are based on version 1 of the inspection. Each area has 475 completed records and 25 drafts. Two notes are recorded per survey. The national checks require the following outcomes.

| Measure | Expected |
|---|---:|
| All stored surveys, 2027 and 2028 | 15,000 |
| Completed records visible in national reporting | 14,250 |
| In-progress records counted without releasing detail to leadership | 750 |
| New to Industry and Changeover completions | 6,750 and 7,500 |
| Completions dated 2027 and 2028 | 7,140 and 7,110 |
| Completed records for the first director | 7,125 |
| Completed records for an eight-area region and a seven-area region | 3,800 and 3,325 |

The test opens the normal application endpoints with authenticated clients. It compares counts, filter scopes, page sizes, detail responses and store lookups. It requests national offsets as high as 13,300. Register rows exclude the answer and note objects. Only completed records can appear in management drill-downs. The bulk fixture skips hand entry to measure reads at scale. [Separate API checks](../../tests/test_turnover_api.py) exercise real saves, conflict handling, template history, manager changes, transfers and database recovery.

## Dashboard comparison

The first sequential run measured ten requests per dashboard before loading the surveys and ten afterward. ASM medians were 20.15 and 21.81 ms. The national dashboard moved from 716.05 to 838.09 ms. That difference warranted a controlled repeat.

The repeat starts with two copies of the same organization, one without the migration and the other with the migration and 15,000 survey snapshots. Both run the same current application code. Twenty paired rounds alternate which database runs first. Each pair must return identical JSON for the ASM dashboard and the national managed dashboard. SQL counts include the API client's database work. No survey request is added to an existing dashboard endpoint.

| Request | Median ms | p95 ms | SQL calls | Bytes | Host busy |
|---|---:|---:|---:|---:|---:|
| ASM, before | 39.01 | 80.37 | 8 | 1,120 | 90.8% |
| ASM, with surveys | 44.70 | 61.07 | 8 | 1,120 | 93.3% |
| National, before | 1,598.51 | 2,236.98 | 152 | 46,946 | 92.5% |
| National, with surveys | 1,597.42 | 1,807.01 | 152 | 46,946 | 90.7% |

The host was busy with other development work. Each row reports the median host utilization observed during its requests. The workload consumed eight SQL calls for each ASM dashboard and 152 for the national comparison in either database. The database with the survey fixtures measured 106 MiB and the reference measured 81 MiB, rounded down. These values include the other application tables and test identities. They provide no estimate of hosted storage or backup requirements.

## Register performance

The tables report elapsed milliseconds from starting an in-process API call to receiving its response. The 95th percentile is the nearest-rank observation from 20 requests. Payload is the largest response body, in bytes, with no compression. The register calls here return 20 summaries per page without a template. Opening a form or fetching a template adds its own payload.

| Request | Median ms | p95 ms | SQL calls | Bytes | Host busy |
|---|---:|---:|---:|---:|---:|
| ASM register | 33.16 | 46.43 | 7 | 10,223 | 84.0% |
| Store number lookup | 24.10 | 45.53 | 6 | 78 | 90.6% |
| National register | 160.71 | 252.63 | 7 | 11,768 | 91.0% |
| National keyword search | 159.52 | 247.64 | 7 | 1,922 | 90.2% |
| National detail and template | 47.15 | 90.90 | 6 | 7,671 | 89.6% |

The overlap group starts five requests together in each of 20 rounds. It uses separate authorized sessions for one ASM, two regional managers, one director and the national manager.

| Request | Median ms | p95 ms | SQL calls | Bytes | Host busy |
|---|---:|---:|---:|---:|---:|
| ASM | 116.99 | 140.91 | 7 | 10,223 | 87.3% |
| Region of eight areas | 131.90 | 208.24 | 7 | 10,669 | 88.2% |
| Region of seven areas | 136.20 | 189.05 | 7 | 10,645 | 87.9% |
| Director | 161.34 | 201.04 | 7 | 11,006 | 87.6% |
| National manager | 214.96 | 252.40 | 7 | 11,768 | 87.3% |

All five clients were in flight together at peak. Each had its own in-process application instance and authenticated test session. The clients shared the same database across the simultaneous requests. This measures end-to-end API calls within the process. Five independently signed-in identities are the only simultaneous users demonstrated by this test.

## Reproduction and boundaries

Use a clean Linux test copy with the existing API and test packages, Python, PostgreSQL 16 command-line tools, access to local Unix sockets and no live credentials or application settings. Keep outbound network traffic disabled. Leave external database overrides unset. Use the disposable fixture exclusively.

```sh
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 FIELD_PLANNER_TURNOVER_SCALE=1 \
  python3 -B -m pytest -s -q tests/test_turnover_scale.py
```

The fixture creates the copy within its private socket-only PostgreSQL cluster and removes both test databases afterward. Resource checks stop new rounds if available memory falls below 1,400 MiB, test process memory exceeds 2,900 MiB, free temporary disk space falls below 5 GiB or a test database reaches 70 connections. No public site, hosted database, real operating data, third-party provider or external communications are used.

Measurements cover this shared development host with eight logical CPUs and about 7.6 GiB RAM. They exclude mobile network transfer, production proxying, physical device rendering, a sustained write workload and hosted capacity. The dashboard control compares the effect of the new tables and history. It does not measure the previous frontend build or isolate every source of workstation variability.

## Repeat after adding the Admin editor

The [national fixture](../../tests/test_turnover_scale.py) ran again with the revised template service and store-link handling. All 283 measured requests met the data checks in 77.77 seconds including fixture work. Five requests were in flight together at peak. Total database sizes were 81 and 105 MiB, rounded down. The host was less busy during this repeat. Interpret the pairs within a run.

| API operation | Samples | Median ms | p95 ms | SQL calls |
|---|---:|---:|---:|---:|
| ASM dashboard, before | 20 | 19.62 | 24.36 | 8 |
| ASM dashboard, with history | 20 | 18.80 | 22.36 | 8 |
| National dashboard, before | 20 | 600.87 | 934.41 | 152 |
| National dashboard, with history | 20 | 631.52 | 894.44 | 152 |
| ASM list | 20 | 17.16 | 21.80 | 7 |
| Store lookup | 20 | 15.12 | 19.35 | 6 |
| National list | 20 | 68.70 | 85.59 | 7 |
| National search | 20 | 62.93 | 80.49 | 7 |
| National detail | 20 | 26.07 | 30.12 | 6 |
| ASM list during overlap | 20 | 84.55 | 124.33 | 7 |
| Regional list A during overlap | 20 | 100.80 | 139.40 | 7 |
| Regional list B during overlap | 20 | 105.24 | 128.90 | 7 |
| Director list during overlap | 20 | 114.47 | 151.93 | 7 |
| National list during overlap | 20 | 138.85 | 160.17 | 7 |

The national dashboard median increased by 30.65 ms in this repeat while its p95 decreased. The other paired run showed a 1.09 ms decrease in median. All matched dashboard responses were equal again. Median host utilization for the dashboard requests ranged from 29.4% to 32.3%. These trials do not establish a consistent slowdown. History volume and hosting are still appropriate subjects for a staging trial.

## Separate application comparison

We also compared the original application at `65f5028` to the survey code using the existing small `api_environment` PostgreSQL fixture, a signed-in manager, the area dashboard for workspace 3 and the managed dashboard. The first isolated baseline was 13.69 and 20.65 ms respectively. In four later sequential trials, medians varied from 16.03 to 28.68 ms and 22.89 to 41.39 ms as other development tasks ran. To reduce that timing bias, two independent processes kept their API clients and private PostgreSQL fixtures open. After five warm-ups per endpoint, a local test harness alternated which build ran first in each of 100 pairs. There were 400 timed responses.

| Dashboard | Original median / p95 ms | Survey application median / p95 ms |
|---|---:|---:|
| Area | 24.25 / 33.84 | 24.12 / 31.35 |
| Managed | 33.54 / 42.49 | 33.76 / 42.58 |

This last comparison isolates application code on a small fixture. The national comparison above isolates the migration and history on the same code. The national test is checked in. The timing harness for the small comparison was local to this run.
