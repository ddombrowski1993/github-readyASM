# Concurrent month opening on a mature national database

Two ASMs publishing schedules at the same time as two others uploaded January 2029 files exposed a cross-workspace bottleneck. **Seven of 76 requests returned HTTP 429** on the replay. The simulation client retried busy uploads and eventually reconciled all saved records. One manager in the first run exhausted a shorter retry budget. Treat this as a limitation for coordinated month-end uploads. The pilot should include clear retry guidance and a test of queued file processing with explicit progress and cancellation before increasing concurrency.

## Measured workload

This was a separate disposable copy of the [national closing state](enterprise-history.md) with 15,899 active stores and 780 active technicians. Keep these operations separate from national monthly counts. One in-process application used PostgreSQL 16 on a local Unix socket. Eleven authenticated sessions represented ten accounts. ASM 30 had a second session monitoring tickets. Two authorized managers handled GPS sequentially within their respective upload jobs. Nine worker threads started together. At most nine HTTP calls overlapped.

| Clean replay on `nationalpeak2` | Observed |
|---|---:|
| Elapsed time, successful requests per second | 59.06 s, 1.02 |
| HTTP 200 responses | 60 |
| Explicit busy responses on equipment import | 7 of 76 attempts, 9.2% |
| Expected challenge responses | 5 forbidden, 2 stale imports, 2 duplicate publications |
| Other failures or observed timeouts | 0 |
| HTTP 200 median, nearest-rank p95 across the mixed calls | 602.85 ms, 17,131.76 ms |
| Timed SQL executions including checks and monitor, p95 | 2,223, 50.96 ms |
| Peak sampled database sessions, lock waiters | 9, 0 |
| Database size before and at last sample | 162 MiB, 163 MiB |
| Mean host CPU utilization | 64.0% |
| Peak sampled process resident memory, minimum available host memory | 322 MiB, 3,625 MiB |

Login, setup and final database checks fall outside the timed group. Elapsed time includes file generation and decoding, checks and backoff. The response percentiles measure individual successful requests. The single run has too few successes for a useful p99, mixes short reads with expensive writes and does not estimate routine navigation performance. Host CPU includes unrelated work. The in-process clients bypass network transit, browser rendering and deployment timeouts. These results cannot establish a production error budget or provider capacity.

## Concurrent jobs and checks

| Job | Elapsed seconds | Verified outcome |
|---|---:|---|
| PMT review, publication and repeat confirmation in ASM 02 and 03 | 57.573 and 58.396 | Each saved all 530 expected technician and store pairs once for January through June. Both repeated confirmations returned 409. All 7,240 earlier schedule rows across those areas retained ID, date, employee, store and status. |
| [Analytics](enterprise-analytics.md) in ASM 28 and 30 | 47.885 and 59.038 | Each added exactly one equipment snapshot, one ticket upload and one GPS batch. For each area, 68 of 96 equipment jobs were eligible. The respective closed counts were 40 and 42. Each area retained 49 expected ticket IDs and statuses and 120 GPS events from 60 trips. Each had 45 qualifying visits. Twelve Excel and PDF files were decoded across both areas. |
| ASM 30 reading the latest ticket register | 6.166 | All eight polls showed the complete previous ID set. A fresh session after the jobs finished saw the full new set. The polls ended before the commit, so visibility at the precise transition remains unverified. |
| Director 02 December roll-up preview and Excel | 24.395 | Both matched the independently summed 7,424 active stores in areas 10–23. |
| RSM 01 reviewing three dashboards | 5.331 | All reconciled to 2,119 active stores in areas 01–04 while schedules were being prepared. |
| ASM 17 downloading a PMT draft and directory CSV | 15.783 | The unsent MIME draft had an empty recipient list and included store numbers for all 530 saved stops. The CSV matched the active inventory without duplicates. No email was sent. |
| ASM 18 opening its dashboard and trying restricted views | 1.816 | Its own count matched the directory. The application denied ASM 30's GPS source, dashboard, ticket register and equipment data, plus the managed dashboard. |

Equipment re-confirmation returned the existing snapshot. Both stale ticket confirmations returned 400. GPS rejected the bad coordinate and recognized duplicate data in each area. The SQL checks compared saved data to the generated workbooks and verified the exact changes in receipt counts. GPS observations provide no proof of maintenance completion.

## Busy imports and recovery

The application uses a nonblocking process-wide lock shared by equipment and work-order workbook endpoints. PostgreSQL lock samples cannot reveal contention on that lock. In the first trial on `nationalpeak`, seven busy responses exhausted one confirmation's five-attempt budget. Direct checks found zero snapshots in the unsuccessful area and exactly one new snapshot in the successful one. Both PMT publications succeeded. A separate 400 came from the simulation omitting the required month field in a multi-month draft request. The replay included that field.

For the clean replay the **test client** allowed eight attempts on explicit workbook 429 responses, waiting 0.3, 0.6, 1.2, 2.4, 4, 4 and 4 seconds at most. This changes no production retry or locking behavior. No uncertain write was automatically resubmitted. A longer wait worked in this sample and offers no guarantee at greater load. The busy share is material even though no intended operation was lost in the replay.

## Reproduction

Use the default full national lifecycle through January 2029. Start with a quiescent copy of that synthetic database named `nationalmature` on the private cluster from the enterprise runner. Use a clean shell with the repository test dependencies, PostgreSQL tools and Linux `/proc`. Set `ROOT` to the private lab directory printed by the runner. Use a fresh destination name on each trial. The example assumes the mature copy already exists.

```sh
python3 -c 'from scripts.enterprise import lab; import sys; lab.configure(sys.argv[1], "nationalmature")' "$ROOT" &&
createdb -h "$ROOT" -p 5432 -T nationalmature nationalpeak2 &&
python3 -m scripts.enterprise.peak "$ROOT" --database nationalpeak2
```

The [runner](../scripts/enterprise/peak.py) requires assertions enabled, a private lab socket, a `nationalpeak` name with optional numeric suffix, no TCP listener and the synthetic instance ID. It rejects unexpected starting snapshots or existing 2029 schedules in the two publishing areas. It blocks external Python connections. The monitor samples about every 200 ms. It stops further calls below 1,400 MiB available memory or 5 GiB free in the temporary filesystem, above 2,900 MiB resident process memory, or at 70 database sessions. In-flight requests are allowed to finish. A failed trial leaves the clone available for inspection.
