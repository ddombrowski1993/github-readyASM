# Local capacity investigation

**Finding.** The isolated process handled simultaneous reading by 50 sessions. Bursts exceeded the dashboard, directory, search and management latency goals. During mixed uploads the shared workbook gate returned busy responses even though the database showed no sampled lock waits. A manager planning a reporting deadline should stagger uploads until queued processing has been evaluated.

## Measurement boundaries

The host was Linux on WSL2 with an i7-1065G7, four cores, eight logical processors, 7,817 MiB RAM and 2 GiB swap. Software included Python 3.12.3, PostgreSQL 16.16, SQLAlchemy 2.1.10, psycopg2 2.9.13, pandas 3.1.2, Starlette 1.10.0 and Node 18.19.1. The private cluster used a Unix socket, 100 maximum connections, 128 MiB shared buffers, 4 MiB work memory, synchronous commits, fsync on and JIT off. The first cluster had 64 locks per transaction configured, the second 256. All authorized accounts were provisioned before loading the staged directory. Empty schemas and catalog overhead are included in the database sizes.

[Load code](../scripts/enterprise/load.py) uses a single ASGI app and engine, a thread per session, signed-in test clients, a fresh app per wave and real password checks. The test clock never alters timing. It measures in-process sign-in and read latency, excluding user pauses. It does not include network transit, TLS, hosted worker queues or browser rendering. It counts a partial managed response as a failure. Peak reads exclude login. Each rapid session performs six reads, with 100–640 ms between activities. ASMs rotate through dashboards, a broad store search, employees, directory browsing and a CSV request. Managers repeatedly load consolidated summaries. Search uses a common word in every store name. The [browser sample](enterprise-ux.md) separately checks exact search.

Percentiles for the waves use nearest ranks across the wave or named operation. Short waves are exploratory. The aggregate includes logins. There were zero failed or timed-out responses in the nine tabulated waves. No client deadline was enforced, so slow operations can appear successful. The preliminary 0.5% error target requires longer sampling under representative conditions, including writes. A prior exploratory wave after extensive setup incurred login throttling and an automatic 61-second wait, taking 86.72 seconds overall. That measurement is excluded from the clean wave comparisons. The revised load client counts the first login status without retrying.

CPU describes aggregate host utilization, including other development jobs. Memory shows peak resident size of the load process only. The database and browsers consume additional memory. The observer samples at roughly 250 ms and issues its own database query. Short waits can be missed. SQL times include calls through that engine, including monitoring, and exclude pool acquisition. Peak connections reached 15. Pool pressure and the cost of traversing workspace schemas are candidates for further profiling. No saturation limit or hosting capacity was established.

### Session waves

| Stores | Techs | DB MiB | Sessions / logins¹ | Peak reads | Requests | Success/s | Errors | Median ms | p95 | p99 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 500 | 26 | 99 | 1 / 1 | 1 | 7 | 2.87 | 0 | 53.16 | 179.04 | — |
| 3000 | 156 | 101 | 10 / 10 | 9 | 70 | 6.4 | 0 | 369.89 | 1350.01 | — |
| 7500 | 390 | 104 | 20 / 20 | 20 | 140 | 12.73 | 0 | 669.69 | 1845.04 | 2913.04 |
| 15000 | 780 | 110 | 38 / 38 | 36 | 266 | 15.12 | 0 | 1062.1 | 2782.8 | 3983.2 |
| 15000 | 780 | 110 | 50 / 38 | 47 | 350 | 14.23 | 0 | 1392.46 | 3942.98 | 5713.07 |
| 15899 | 780 | 154 | 10 / 10 | 5 | 70 | 19.11 | 0 | 91.87 | 524.77 | — |
| 15899 | 780 | 154 | 20 / 20 | 14 | 140 | 24.24 | 0 | 347.8 | 851.6 | 990.78 |
| 15899 | 780 | 154 | 38 / 38 | 36 | 266 | 15.97 | 0 | 1127.05 | 2881.81 | 4042.65 |
| 15899 | 780 | 154 | 50 / 39 | 48 | 350 | 14.65 | 0 | 1331.06 | 3523.74 | 6385.87 |

¹ Distinct accounts signed in. Each wave creates one login per session. Two sessions may use the same account. The first five rows are the fresh staged directory from the second run. The last four use a separate restored copy of the first closing database. The account mix changes with scale. The smaller mature waves use ASM accounts only.


### p95 response times by operation in milliseconds

| Stores | Sessions | Login | ASM dashboard | Directory | Search | Managed | SQL median / p95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 500 | 1 | 179.04 | 54.79 | 44.17 | 53.16 | — | 1.36 / 38.53 |
| 3000 | 10 | 922.56 | 422.7 | 316.7 | 293.33 | 2282.52 | 4.84 / 26.58 |
| 7500 | 20 | 1372.96 | 945.68 | 905.85 | 1181.83 | 2913.04 | 10.48 / 52.52 |
| 15000 | 38 | 1704.21 | 2067.84 | 2034.6 | 1614.43 | 3983.2 | 8.45 / 47.85 |
| 15000 | 50 | 2156.44 | 3089.48 | 4072.05 | 3532.21 | 5876.27 | 12.47 / 55.84 |
| 15899 | 10 | 545.97 | 116.41 | 137.74 | 142.73 | — | 1.74 / 23.55 |
| 15899 | 20 | 946.44 | 479.55 | 479.53 | 447.55 | — | 7.44 / 29.24 |
| 15899 | 38 | 1390.43 | 1733.08 | 1884.47 | 1634.22 | 4042.65 | 15.8 / 66.18 |
| 15899 | 50 | 2255.28 | 2633.84 | 2730.08 | 4111.51 | 5802.52 | 13.76 / 58.27 |

### Resource samples

| Stores | Sessions | Wall s | Mean CPU % | Max process MiB | Min available MiB | Peak DB connections | Peak lock waits |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 500 | 1 | 2.44 | 63.8 | 264 | 3926 | 2 | 0 |
| 3000 | 10 | 10.94 | 72.9 | 274 | 3737 | 11 | 0 |
| 7500 | 20 | 11.0 | 85.4 | 287 | 3562 | 15 | 0 |
| 15000 | 38 | 17.59 | 55.0 | 302 | 4100 | 15 | 0 |
| 15000 | 50 | 24.59 | 60.9 | 314 | 4332 | 15 | 0 |
| 15899 | 10 | 3.66 | 63.2 | 243 | 4802 | 11 | 0 |
| 15899 | 20 | 5.77 | 64.4 | 254 | 4992 | 15 | 0 |
| 15899 | 38 | 16.66 | 66.6 | 270 | 4427 | 15 | 0 |
| 15899 | 50 | 23.89 | 61.7 | 277 | 4620 | 15 | 0 |

### Monthly checkpoints on the second replay

| Month | Active stores | Active techs | DB MiB | Driver MiB | ASM ms | Search ms | National ms | Trend ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-01 | 15000 | 780 | 127 | 285 | 156.6 | 48.9 | 1545.0 | 174.3 |
| 2027-03 | 15000 | 780 | 130 | 292 | 46.3 | 52.3 | 1328.4 | 292.9 |
| 2027-06 | 14999 | 780 | 131 | 297 | 33.0 | 59.4 | 1593.2 | 383.5 |
| 2027-12 | 15000 | 780 | 139 | 298 | 49.1 | 56.6 | 937.6 | 705.7 |
| 2028-01 | 15900 | 780 | 151 | 289 | 183.5 | 55.6 | 1721.9 | 571.6 |
| 2028-03 | 15900 | 779 | 153 | 295 | 36.7 | 51.6 | 1861.7 | 486.6 |
| 2028-06 | 15899 | 780 | 156 | 298 | 46.1 | 64.1 | 1902.3 | 833.7 |
| 2028-12 | 15899 | 780 | 164 | 297 | 37.2 | 43.7 | 1292.4 | 507.0 |
| 2029-01 | 15899 | 780 | 164 | 297 | 33.5 | 39.7 | 1531.7 | 866.4 |

### Operation durations on the second replay

| Operation | Unit | Samples | Median | p95 |
| --- | --- | --- | --- | --- |
| Equipment file and duplicate | ms | 24 | 379.55 | 500.4 |
| Work orders and stale attempt | ms | 24 | 1252.55 | 1605.7 |
| GPS with repeat preview | ms | 24 | 433.55 | 671.6 |
| Four reporting reads together | ms | 24 | 1232.1 | 1928.5 |
| Six exports, decoding and verification | ms | 8 | 5868.3 | — |
| PMT publication | s | 121 | 7.0 | 9.97 |
| BET group of four | s | 60 | 0.87 | 1.31 |
| Calibration group of five | s | 60 | 1.52 | 2.19 |

Monthly times are individual observations taken after the month's work, including login on first use of a client. A December checkpoint separated two driver processes using the same database. In month 1 the national summary took 1.55 s, in month 24 it took 1.29 s and at opening it took 1.53 s. Across all 25 reads the median was 1.53 s and p95 was 1.86 s. The trend query rose from 174 ms to 866 ms with fluctuations. Driver RSS stayed below 310 MiB at month checkpoints. The first replay under different host load reached 5.33 s on one monthly national read. These samples cannot isolate a history-related slowdown. The smaller size after restore is consistent with rebuilding a logical dump. It was independently checked against the original data.

Publication times include service preview and confirmed save per area, with several areas operating concurrently. PMT combines full releases with the small March control. Analytics includes preview, apply and duplicate checks. Operation medians use the middle of the sorted sample, averaging the two middle observations for even sample sizes.

## Measured changes

| Operation | Earlier | Corrected | Control |
|---|---:|---:|---|
| 500-stop PMT confirmation | 1,599 database calls, 10.71 s | 102 calls, 2.67 s in one run | [Two repeats and preserved keys](enterprise-schedules.md) |
| 500-store column detection | 31.09 and 33.89 s | 8.35 and 9.03 s | [Same worksheet and recommendations](enterprise-analytics.md) |
| 15,000-store Manager Roll-Up preview | First 13.904 s, next 9.349 s | First 5.276 s, next 5.159 s | Same published January database and same revision |
| Map return | Nine actions to recover comparison | Six actions | [Same RSM, search and sort](enterprise-ux.md) |

The report path fetched unrelated PM, backlog and absence detail and calculated geographic coverage that the current manager summary discarded. It also scanned unassigned fields row by row. The React summary skips the unused work and calculates the same mask by column. The fixture regression compares all report sections and revision. Other report kinds retain their full paths. First and subsequent requests above used an already running database. Browser contexts were fresh. Cold Render boot and cold operating-system caches were never measured.

The earliest 500-store probe recorded dashboard reads of 51, 33 and 35 ms, a narrower Mentor search at 104, 57 and 57 ms and management reads of 228, 202 and 270 ms. It predates the correction for an incidental team created from the workbook memo. Use the five-stage table for comparisons on the corrected directory. The 26-person and 500-store Excel imports plus crew construction in area one took 12.90 s together on that build. The other workspaces exercised the mapped services and cannot establish raw workbook throughput.

## Mixed activity

[The January peak exercise](enterprise-peak.md) measured 9 simultaneous requests from 11 sessions on 10 accounts. Two schedule publications, two parallel analytics writers, several downloads and reporting reads shared the app. Successful responses had a median of 603 ms and p95 of 17.13 s. Seven of 76 requests returned a busy response and nine were intentional denials or stale submissions. Bounded retry worked on the second attempt at the scenario. Confirmed writes reconciled. Queueing and progress feedback should be tested before coordinated month-end imports.

The 100–250 session future-growth stage was deferred after the 50-session burst missed targets, the mixed workload returned busy responses and the guarded harness reached its configured 50-session ceiling. No memory exhaustion was needed to find these limits. A separate staging campaign should vary worker counts while keeping the database connection budget fixed, capture pool wait and individual query plans, replay with full analytical history and evaluate bounded import queues and report jobs. Change one factor at a time and rerun the same data checks. There is no proposed production index, instance sizing or cost estimate.

## Paced activity on the second restored database

Each user signed in once, then performed twelve reads separated by deterministic pauses of 1–6.4 seconds. The database occupied 154 MiB after restore. The 38-session sample ran alongside separate browser checks. The paired burst comparisons use the first restored database, with similar volume and slightly different completion history.

| Sessions | Accounts | Peak reads | Successful / total | Success/s | Median ms | p95 ms | p99 ms | CPU | Process MiB | Connections | Lock waits |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|38|38|8|494/494|8.23|104|1,076|1,432|70.0%|257|15|0|
|50|39|9|650/650|9.11|86|1,151|1,830|58.4%|264|15|0|

| Sessions | Dashboard p95 ms | Directory | Search | Managed | SQL p95 |
|---:|---:|---:|---:|---:|---:|
|38|182|189|206|1,172|49|
|50|209|237|219|1,834|40|

All four operation targets were met under this pacing. The 50-session run lasted 71.34 seconds and had **nine** simultaneous reads at its busiest instant. It does not demonstrate 50 simultaneous database operations, sustained capacity, mixed writes or a guarantee for hosted users. No slowdown from the extra sessions can be inferred by comparing the two medians on a shared computer.

## Rendered application on the second replay

Chromium with the December 27 operational date repeated the five journeys on the final history. External map tiles were blocked. Leaflet cluster and marker counts equaled SQL. The RSM covered 2,119 stores, the director 3,175 and the highest manager 15,899. The manager comparison retained all selected settings. The director workbook returned 161 of 187 PMT visits completed and the national workbook returned 688 of 816. The separate first replay in the [browser guide](enterprise-ux.md) had 689 national completions. The attendance rules explain why the two fixture totals differ.

| View | First page ms | Sign-in to totals | Refresh | Exact search | Map | Report preview | Excel | Email preview |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|ASM laptop|514|1,291|—|518|—|—|—|929|
|ASM phone|238|1,076|—|429|—|—|—|949|
|RSM tablet|202|1,094|564|—|1,090|—|—|—|
|Director desktop|194|1,547|610|—|1,100|2,178|889|—|
|Highest manager desktop|290|3,064|2,300|—|2,025|5,035|3,543|—|

These are single observations. Both ASM layouts generated the same unsent one-stop technician sample and preserved the selected store. The phone page was 9,038 pixels tall and the first totals began around 919 pixels down in an 844-pixel viewport. Important information requires scrolling on a phone, even when search responds quickly.

After the final denominator and carryover wording change, an additional 1440-pixel run repeated the RSM and highest Manager journeys against the second closing database. Both dashboards, marker counts and workbooks still matched. The RSM preview and Excel took 1.38 and 0.75 seconds. The national preview and Excel took 6.93 and 5.24 seconds, with 4.28 seconds to sign in and reach totals and 2.81 seconds for the map. This variation reinforces the need for repeated measurements under controlled load.
