# Performance of normal Field Planner operations

**All checked outcomes matched.** Two sets of three database copies per version produced 444 successful requests. Each copy executed 705 timed SQL statements. Every operation had the same statement count on both versions. There was no repeatable increase in query count or sustained slowdown across both comparisons. Background activity varied enough that these numbers cannot establish a speed improvement or rule out a small regression.

The comparison uses baseline revision `65f5028` and candidate application revision `b8fa8a6` containing changes to `react_api.py`, `react_pmt_assignments.py`, `smart_import.py` and `store_import_mapping.py`. It covers routine successful workflows. Workbook timing is for normal equipment and work-order imports. The measurements say nothing about how long rejection of a malformed directory or assignment workbook takes. A clean start, authorization and privacy need separate verification.

## Shared-host variability

The reference ran first, followed by the candidate. To investigate differences, the second pair reversed that order. Each row below represents three independent database copies. Timings are medians in milliseconds. The host figures use the median utilization sample taken over individual request intervals.

| Run order | Version | Host busy | Login | PMT publication | Excel export | PDF export |
|---|---|---:|---:|---:|---:|---:|
| Preliminary | Reference | 82.0% | 194.7 | 2,617.3 | 1,293.3 | 1,396.4 |
| 1 | Reference | 38.3% | 103.1 | 1,600.2 | 371.6 | 507.3 |
| 2 | Candidate | 31.3% | 129.3 | 1,545.1 | 556.0 | 568.0 |
| 3 | Candidate | 27.3% | 83.8 | 1,145.3 | 379.3 | 423.6 |
| 4 | Reference | 65.7% | 162.7 | 2,534.6 | 882.6 | 1,257.9 |

The first comparison showed slower login and Excel export on the candidate. The direction reversed on repetition while the reference shared a busier machine. The preliminary 111-request run predates the paired sequence. It also passed and illustrates how much results can change with the same code. It is excluded from the equal-size comparison below. For a tighter estimate, rerun in a quiet environment with fixed CPU resources.

## Paired results

Cells read from reference to candidate, combining both orders. Wall time, process CPU, SQL calls and cumulative SQL time are medians per request. The range shows minimum and maximum wall time. Each fresh database measured 20 MiB before and 21 MiB after the trial, rounded down to whole MiB.

The reference completed 222 responses across six database copies. Median host busy sample 42.8%, peak sampled RSS 292 MiB, minimum available memory 4496 MiB.

The candidate completed 222 responses across six database copies. Median host busy sample 29.3%, peak sampled RSS 292 MiB, minimum available memory 5224 MiB.

| Workflow | Samples | Wall ms | Range ms | CPU ms | SQL calls | SQL ms |
|---|---:|---:|---:|---:|---:|---:|
| Login | 12 → 12 | 118.5 → 97.5 | 72.9–230.5 → 74.4–157.0 | 119.0 → 99.1 | 4 → 4 | 2.5 → 2.5 |
| Review PMT | 6 → 6 | 1389.5 → 1171.1 | 743.5–1729.2 → 783.0–1658.6 | 1348.5 → 1179.8 | 83 → 83 | 60.5 → 56.1 |
| Publish PMT | 6 → 6 | 1712.2 → 1345.2 | 956.7–2657.2 → 1046.3–1644.9 | 1647.1 → 1310.5 | 109 → 109 | 164.6 → 126.2 |
| Equipment XLSX review | 6 → 6 | 45.4 → 45.4 | 34.6–89.2 → 31.3–64.8 | 44.6 → 45.2 | 3 → 3 | 2.3 → 1.8 |
| Equipment XLSX save | 6 → 6 | 108.9 → 107.6 | 71.6–232.2 → 76.3–136.6 | 90.3 → 81.4 | 23 → 23 | 27.1 → 25.1 |
| Work order XLSX review | 6 → 6 | 148.3 → 113.5 | 79.9–279.8 → 74.1–137.7 | 143.8 → 112.6 | 10 → 10 | 6.4 → 5.4 |
| Work order XLSX save | 6 → 6 | 213.8 → 184.0 | 137.4–322.1 → 131.4–262.6 | 199.7 → 176.0 | 25 → 25 | 24.8 → 22.2 |
| GPS rules | 6 → 6 | 35.2 → 22.4 | 21.7–105.5 → 18.9–95.5 | 21.6 → 16.1 | 12 → 12 | 8.1 → 6.4 |
| GPS CSV review | 6 → 6 | 91.7 → 76.2 | 66.5–152.7 → 59.0–92.4 | 80.4 → 66.8 | 21 → 21 | 13.2 → 12.9 |
| GPS CSV save | 6 → 6 | 123.6 → 94.0 | 69.6–189.3 → 65.8–105.3 | 93.6 → 73.3 | 28 → 28 | 32.5 → 25.0 |
| Dashboard | 18 → 18 | 25.2 → 22.1 | 16.2–53.0 → 15.3–27.6 | 19.0 → 16.5 | 8 → 8 | 7.0 → 6.4 |
| Store search | 18 → 18 | 32.9 → 28.6 | 21.4–70.0 → 21.6–36.0 | 17.4 → 14.8 | 9 → 9 | 16.1 → 14.6 |
| RSM dashboard | 18 → 18 | 70.2 → 68.6 | 48.7–153.2 → 48.9–96.1 | 31.5 → 27.4 | 12 → 12 | 38.5 → 37.7 |
| RSM report | 18 → 18 | 176.5 → 157.8 | 109.3–424.8 → 107.7–231.6 | 119.2 → 108.1 | 25 → 25 | 57.8 → 52.0 |
| Load PMT | 18 → 18 | 269.5 → 200.1 | 138.1–701.4 → 134.9–353.5 | 258.9 → 199.2 | 6 → 6 | 10.1 → 8.7 |
| Equipment report | 18 → 18 | 19.6 → 17.5 | 14.2–50.7 → 12.2–21.3 | 16.4 → 14.9 | 7 → 7 | 4.1 → 3.5 |
| Work order analytics | 18 → 18 | 37.3 → 33.8 | 22.0–102.9 → 22.6–42.4 | 25.3 → 22.8 | 15 → 15 | 14.6 → 13.2 |
| GPS analytics | 18 → 18 | 369.3 → 258.9 | 171.4–827.5 → 172.3–467.1 | 356.7 → 248.6 | 37 → 37 | 23.8 → 21.2 |
| Export Excel | 6 → 6 | 535.0 → 468.9 | 288.2–1051.9 → 325.7–583.7 | 529.6 → 489.0 | 13 → 13 | 7.1 → 6.7 |
| Export PDF | 6 → 6 | 666.8 → 468.8 | 462.6–1513.3 → 415.9–634.9 | 669.1 → 489.6 | 13 → 13 | 6.9 → 6.2 |

## Test conditions

The benchmark uses two fictitious ASM workspaces in a private PostgreSQL 16 cluster, with 500 active stores and 26 technicians per ASM. It creates the management chain and directories using the existing enterprise fixture with seed 20270101. Each measured trial begins with a fresh database copy of the same empty-history organization. The test operates as an ASM and its RSM through signed-in, in-process API clients. All calls run sequentially. The host has eight logical CPUs and 7.6 GiB of memory. Other development work shared the host. Each process used one OpenBLAS thread and one OpenMP thread.

Every complete trial requires 37 successful responses and the same known results. The checks include all 500 PMT assignments for the first half of 2027, saved employee, store, date and visit order against the reviewed plan, store lookup, the ASM dashboard and both regional views covering 1,000 stores. The January workbook contained 96 equipment orders, of which 42 were closed and 27 still open among 69 eligible. The ticket register matched all 49 expected IDs and statuses. The GPS overview matched 60 trips and 45 qualifying arrivals at four recurring destinations. Excel and PDF exports contained the 96 equipment IDs. The runner compares the aggregate results before printing a comparison. It deliberately ignores generated timestamps, opaque application identifiers and file metadata.

Wall time covers the in-process API request through receiving the response. It excludes fixture setup, the database resource check before each call, workbook construction and subsequent verification of the downloaded file. SQL counts refer to successful SQLAlchemy cursor executions within those requests. The summed cursor time includes application-to-database round trips. It excludes result processing after the cursor returns. CPU time belongs to the Python process including its threads. PostgreSQL uses separate processes. Host utilization includes other jobs. Memory observations at request boundaries can miss transient peaks. A worker stops dispatching on resource pressure. These small samples support investigation of regressions. They cannot establish a production throughput limit, a browser response target, or a reliable tail percentile.

## How to repeat

Use a clean unprivileged Linux test checkout with Python 3.12, the API and enterprise test dependencies, PostgreSQL 16 tools on PATH, and no live environment settings. Use [the same runner](../../scripts/enterprise/security_perf.py) on each source revision. Copy it into the baseline test directory only, outside the preserved checkout. Create a new private short directory under `/tmp` as the working space. The runner creates and stops its own socket-only PostgreSQL instance, rejects external Python connections and removes the private database files on normal teardown. It saves aggregate checks, request durations and resource measurements only. The output path must be new.

```sh
umask 077
export TMPDIR="$(mktemp -d /tmp/fpbench.XXXXXXXX)"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 -B -m scripts.enterprise.security_perf "$TMPDIR/before.json"
# In an equivalent checkout of the updated revision, using the same shell
python3 -B -m scripts.enterprise.security_perf "$TMPDIR/after.json"
python3 -B -m scripts.enterprise.security_perf --summary "$TMPDIR/before.json" \
  --compare "$TMPDIR/after.json"
```

Three database copies are measured by default. To repeat, use another unused output file. The summary command accepts multiple files on each side. It checks all aggregate outcomes for equality and stops on an incomplete trial. Compare the same number of complete trials and similar host load. Reads run three times per database including the first request. Each publication, file save and export runs once per copy.
