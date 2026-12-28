# First national replay · closing reconciliation

All counts below describe the **first** national run. It identified an unrealistic sequence of attendance and completion events and prompted a separate replay with staffing constraints. Keep the runs separate when interpreting results.

The first January 2029 database retained the scheduled and completed totals logged in every month of 2027 and 2028. It contained **108,556 published stops**, including **90,197 marked completed** and **18,359 still scheduled**. No duplicate release or duplicate service date appeared under the definitions below. Historical counts reconcile. Operational closure and absence handling need additional work.

Three findings matter for a pilot.

1. Five transferred stores had open Calibration visits under their former ASMs after handoff. All eight receiving stores still needed local service assignments. The receiving manager needs an explicit review of coverage, prior open work and any future dates before dispatch.
2. The recording sequence let **166 completed stops** coincide with an approved absence on their scheduled date. The simulation posted attendance after recording monthly completions. Treat the figures as recorded statuses. The exercise cannot establish whether anyone carried out the work on that date or whether the plans were feasible under those absences.
3. The leadership carryover card counts certain schedule backlog statuses. The cancellation review retained four open carryover records across two stores even though that card showed zero. Managers need to check both sources before treating a period as closed.

## What the checks measured

The independent script read raw tables through a repeatable-read PostgreSQL transaction with writes disabled. It recomputed counts in Python and compared them with the saved monthly checkpoints. It used no Field Planner scheduling, reporting or roll-up calculations. It verified all **75 service-month pairs** of planned and completed counts including the January 2029 opening, all **2,250 area, service and month completion totals**, and the cumulative numbers published per service. Every comparison matched.

The original monthly logs include both application workflow results and database counts. This retrospective check establishes aggregate retention against those logs. The logs do not contain a full original copy of every stop, so a substitution preserving all counts could escape detection. The [schedule controls](enterprise-schedules.md) separately checked exact saved identities and changes on publication and specific revisions.

| Service | Scheduled | Recorded complete | Rate | Still scheduled | Stores with open visits | Stores open in multiple cycles |
|---|---:|---:|---:|---:|---:|---:|
| PMT | 61,760 | 51,302 | 83.07% | 10,458 | 5,035 | 3,872 |
| BET | 15,898 | 13,227 | 83.20% | 2,671 | 2,671 | 0 |
| Calibration | 30,898 | 25,668 | 83.07% | 5,230 | 3,536 | 1,694 |

Rates divide total recorded completions by scheduled stops within each service. The simulation supplied completion patterns. These percentages do not measure employee productivity, released-work attainment or verified equipment service. The open visits include 8,852 from 2027 and 9,507 from 2028. An open visit needs evidence and deadline review before it can be classified as missed, overdue or approved carryover.

Of 109,026 saved stop rows, 470 belonged to preserved snapshots, including 192 completed and 278 scheduled. Counting those again would inflate the operational totals. Every other row had a published schedule and, where applicable, a published PMT run. No store number appeared twice for the same service and scheduled date across any ASM. Across all dates, no store was scheduled twice in the same service release. PMT release identity used the saved start and end dates. Calibration used annual assignments and BET used the single two-year wave in this simulation. Different release intervals for a store remain separate obligations.

## Month-by-month retention

Each cell shows scheduled stops followed by recorded completions. A zero pair means no new stops were scheduled for that period. Older open work can remain. BET and Calibration visits were concentrated early in each year under the chosen capacity and workdays. This leaves late-year steady demand in both services insufficiently tested.

| Period | PMT | BET | Calibration |
|---|---:|---:|---:|
| 2027-01 | 3,008 / 2,516 | 840 / 699 | 1,650 / 1,386 |
| 2027-02 | 3,008 / 2,531 | 969 / 805 | 1,806 / 1,492 |
| 2027-03 | 3,016 / 2,500 | 1,094 / 906 | 2,109 / 1,760 |
| 2027-04 | 3,008 / 2,486 | 1,090 / 907 | 1,959 / 1,621 |
| 2027-05 | 2,570 / 2,134 | 952 / 789 | 1,808 / 1,497 |
| 2027-06 | 360 / 312 | 952 / 790 | 1,943 / 1,606 |
| 2027-07 | 3,016 / 2,507 | 891 / 738 | 1,937 / 1,610 |
| 2027-08 | 3,016 / 2,486 | 712 / 588 | 1,788 / 1,496 |
| 2027-09 | 3,016 / 2,507 | 0 / 0 | 0 / 0 |
| 2027-10 | 3,016 / 2,504 | 0 / 0 | 0 / 0 |
| 2027-11 | 2,574 / 2,132 | 0 / 0 | 0 / 0 |
| 2027-12 | 360 / 311 | 0 / 0 | 0 / 0 |
| 2028-01 | 3,016 / 2,494 | 960 / 785 | 1,800 / 1,509 |
| 2028-02 | 3,016 / 2,497 | 969 / 808 | 1,956 / 1,622 |
| 2028-03 | 3,016 / 2,498 | 1,094 / 908 | 1,960 / 1,624 |
| 2028-04 | 3,016 / 2,495 | 972 / 822 | 1,808 / 1,499 |
| 2028-05 | 3,016 / 2,501 | 958 / 791 | 1,959 / 1,632 |
| 2028-06 | 818 / 704 | 1,071 / 897 | 1,947 / 1,614 |
| 2028-07 | 3,016 / 2,503 | 1,039 / 873 | 1,788 / 1,475 |
| 2028-08 | 3,016 / 2,500 | 801 / 673 | 2,086 / 1,745 |
| 2028-09 | 3,016 / 2,499 | 534 / 448 | 594 / 480 |
| 2028-10 | 3,016 / 2,512 | 0 / 0 | 0 / 0 |
| 2028-11 | 3,014 / 2,484 | 0 / 0 | 0 / 0 |
| 2028-12 | 816 / 689 | 0 / 0 | 0 / 0 |
| 2029-01 | 0 / 0 | 0 / 0 | 0 / 0 |

## Transfer and retirement history

The transfer register matched all eight requests and all 16 individual store decisions. Four accepted requests covered eight stores. Four stores were declined and four were cancelled, each remaining with its prior owner. Every accepted store had its original inactive record and one current owner. No store had more than one active owner nationally. The active store count at close was 15,899.

All 39 completed visits at the accepted stores stayed in their original workspaces and preceded the transfers. No later visit was marked complete by a former owner. The receiving records had all three service assignments empty at close. There was no implicit grant of access to the sender's historical visits.

| Store numbers | Effective date | Prior ASM → receiving ASM | Earlier completions | Open visits remaining with sender |
|---|---|---|---:|---|
| 72982 | 2027-03-01 | 04 → 16 | 1 | Calibration on June 15, 2027 |
| 85582 | 2027-09-01 | 10 → 22 | 3 | None |
| 74244, 82163, 90082 | 2028-03-01 | 05 → 17 | 15 | Calibration on August 10, 3 and 7, 2028 respectively |
| 86844, 94763, 12682 | 2028-09-01 | 11 → 23 | 20 | Calibration for 12682 on September 5, 2028 |

The leadership warning **Inactive Stores Scheduled** counted **nine visits at six distinct stores**. Five were the outgoing Calibration visits above. The other four concerned store 16420 in ASM 05, closed April 1, 2028. It had a still-open May 2027 PMT responsibility, plus an April 17 BET stop, a May PMT responsibility and a July 6 Calibration stop in 2028. The two PMT entries had month precision. In total, eight of nine open entries fell after a store left active service in that workspace. All were in past periods at the January 2029 review. A manager should review unresolved work with the receiving ASM, reconcile closure dates and preserve legitimate historical results. The warning label could clarify that it counts visits.

The replaced ASM 01 PMT retained 16 completed visits ending February 4, 2027. The retired ASM 03 Calibration technician retained 81 completed and 19 open visits ending August 26, 2027, before the December change. An active replacement does not resolve the 19 earlier records. Historical individual BET participation cannot be reconstructed from a team identifier and current membership alone.

## Unscheduled work and carryover

Two March 2027 PMT backlog rows in ASM 01, stores 85534 and 93453, were still identifiable with their original period at close. Both had changed to Scheduled, and both had a July 6, 2027 completion on a later release. No backlog rows remained in Not Scheduled status. Later service by itself does not prove that the earlier March responsibility was satisfied.

The cancellation workflow retained four excluded decisions and four open routing priorities. Store 37266 had three open records for three consecutive half-year periods beginning July 2027. Its three PMT stops remained scheduled. Store 39403 had one open record for the first half of 2027, a March stop still scheduled and three later completed visits. A manager needs source work-order evidence to decide whether those later visits resolve the original cancellation. Treating the three periods as one obligation or automatically closing the older record would require a business rule.

The manager summary's zero carryover count is reproducible. It reads Carryover, Not Completed and Skipped from the schedule backlog. The cancellation workflow stores Open Carryover separately. A useful improvement is to label these two sources and make both available for review, preserving source periods and avoiding a sum that may count the same obligation twice.

## Absence conflicts

The independent check expanded all 720 approved absence records by calendar day and matched workspace, individual employee ID and scheduled day. It excluded 41,195 month-only PMT entries. The remaining dated individual work included 20,565 PMT stops and 30,898 Calibration stops. The 720 events concerned those two services. The analysis did not infer historical BET participants from the roster at close.

| Service | Absence type | Visits marked complete | Visits still scheduled |
|---|---|---:|---:|
| PMT | Call-off | 62 | 19 |
| PMT | PTO | 13 | 4 |
| Calibration | Call-off | 45 | 15 |
| Calibration | PTO | 46 | 7 |
| **Total** | | **166** | **45** |

A total of 116 absence events overlapped 211 distinct visits. The monthly simulation chose completions before recording attendance. Scheduling and attendance correctly remaining separate does not settle these conflicts. For a pilot rehearsal, post expected PTO first, introduce call-offs before the affected visits, review the impact list, record any reassignment or new date, then enter independently supported results. The [separate crew exercise](enterprise-schedules.md) verified manager-confirmed adjustments. The first national run did not resolve these individual overlaps.

There were another 129 matches between an absence and a placeholder date on a monthly PMT list. Of these, 114 were marked completed and 15 were open. Actual visit dates were unknown. Those matches were deliberately excluded from the 211 dated conflicts. Holding work on the placeholder day is a conservative scenario choice and can overstate the impact of absences.

The original roster and staffing events identify a separate crew shortage in ASM 04. Crew 1 operated below two members in April 2027 and March through May 2028. Its schedule retained 34 visits in those windows with 27 marked complete and seven still scheduled. Under a simulation rule requiring two available members, those 27 would also need review. The combined diagnostic therefore flagged 193 completion records in the first run. The two-person assumption is specific to this scenario. The schedule cannot establish who was physically present.

## Repeat the read-only check

Run from the repository root with the Python test dependencies, psycopg2, a running private national cluster and its matching complete 25-period ledger. For a fresh national run created by the packaged init and cycle commands, use the printed private root.

```sh
python3 -m scripts.enterprise.history "$ROOT" --check-absences
```

For the original diagnostic run, use `python3 -m scripts.enterprise.history "$ROOT" --database nationalyear2 --folder year2`. These parameters choose a database and ledger inside the private cluster. The optional `--check-absences` exits with a failure after reporting any completed dated individual overlaps, crew-member absences or completions in the known crew vacancy windows. The first run is expected to fail that additional test. The script verifies the local socket and test identity, disables TCP connections in the process, requires a read-only transaction, runs no migrations or application login and rolls back on completion. It prints JSON including the month pairs, duplicate counts, warnings, transfer checks and attendance intersections. Assertions must remain enabled.
