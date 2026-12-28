# How managers can interpret a shortfall

**These examples use the first national replay** (`nationalyear2`). Case I was added on a separate disposable copy of that replay. Its results are excluded from national totals. The original simulation recorded some completions before applying approved absences. The [closing assessment](enterprise-assessment.md) reports the separate replay with revised timing. All personnel, stores and activity are fictional. These are checks of the information available to a manager, with no independent human study.

The main risk is judging a technician from a single percentage. The dashboard can identify unfinished scheduled stops. A manager still needs the release, applicable target, dates and source coverage before deciding whether to reschedule, provide help or investigate a discrepancy.

## A decision at the start of March

In ASM01, T0101 had 38 stores at the March 2027 release. The manager selected ten, the plan accommodated eight and the ASM recorded six completions by March 3. The other 28 assignments were outside this release.

| Question | First replay evidence | Decision |
|---|---|---|
| How much of the release was done? | 6/10 = **60%**. Four still needed attention. | Keep all four visible when planning capacity. |
| How much of the schedule was done? | 6/8 = **75%**. Stores 30101 and 38020 were booked for March 4. | At the close of March 4 the two stops had no completion. The dashboard reader counted zero past due on March 4 and two on March 5. |
| Was the target met? | Six distinct completed stores were two short of the published target of eight. The profile target of ten also yields 60%, by coincidence. | Use the published goal for this plan. Check the profile before the next cycle. |
| Was there still time? | After March 4, 27 calendar days remained. The two excess stores had no booked date. | Review the employee's actual workdays and remaining capacity. The regional pace calculation uses elapsed calendar days. |

These are recorded schedule outcomes. Equipment proof was unavailable in this area. A late scheduled stop does not establish missed maintenance. A month-only stop first becomes past due after its month ends.

Opening the historical month after growth returned **41 assigned now**. The workspace backlog then showed **zero not scheduled** because the two March backlog records had since reached Scheduled status. Use the saved release and its original exceptions to reconstruct the March decision. Changing the dashboard month does not restore the past roster or backlog.

## Eleven management decisions from the first replay

| Case | What the records establish | What to check or do |
|---|---|---|
| A · On target | In October 2028 T1610 completed 8/8 scheduled stores, meeting the published target. The profile showed ten. | Confirm the next release. Treating the profile as the past commitment would suggest a false two-store deficit. |
| B · Below target | In the same plan T1611 completed 6/8. Stores 34076 and 62986 remained scheduled. | Use **PMT monthly progress → Stops without completion → Manage plan**. Confirm evidence and arrange another date if necessary. The cause is unknown. |
| C · Approved absence | T0704 had 4/8 completed in September 2028. Approved PTO on September 4–5 overlapped four bookings. Two remained open (23847, 31766). Two were marked complete (15928, 98009). Two other open stops fell outside PTO. | The simulation's order of operations produced conflicting evidence. Check actual service dates and coverage. The scheduled date alone cannot identify who did the work. |
| D · Excessive travel | July 2028, ASM25. T2511 had 5/8 completed with eight Cheyenne stops averaging 197.3 straight-line miles from the Pueblo home base. T2501 had 7/8 with Denver stops averaging 1.6 miles. | Verify base and territory placement before rebalancing. These are geographic distances to stops, with no measured driving time or causal link to completion. |
| E · Unequal workload | In December 2028 T3010 and T3001 each held 41 stores. ASM30's sampled equipment file showed 10 versus 2 eligible jobs, including 5 versus 0 outstanding. The latest ticket file showed 3 versus 1 open or in progress. | Compare source coverage, categories and time required. The two files cover samples and may describe related work. Keep the counts separate. |
| F · Short staffing | ASM04 BET crew 1 operated with one active member from March through May 2028 after T0419 left. It completed 19/25 visits. Crew 2 completed 23/25. NEW-B joined crew 1 in June. | Inspect six open visits and arrange coverage. A team record cannot establish historical participation by each member. |
| G · Incomplete sources | The first replay had 24 equipment snapshots, 24 ticket uploads and 24 GPS batches, all in ASM30. The other 29 ASMs had no corresponding imports. | Check the reporting date, period and covered stores before comparing areas. Missing evidence leaves performance unknown. GPS alone cannot confirm service or inactivity. |
| H · Weather delay | ASM01 explicitly recorded snow delays at BET stores 50967 in February 2027 and 73216 in February 2028. Both were moved and marked complete. | Verify the revised dates before reopening work. These records explain two moves. They cannot establish a broader weather-related shortfall. |
| I · Store access | **Separate signed-in API rehearsal.** A locked equipment room at 55745 prevented the December 1, 2028 visit. Closing the access task on December 4 left the PMT stop unfinished. The ASM rescheduled it and recorded service on December 5. | Keep the access issue and service outcome separate. Confirm access, then change the appointment. A missing completion alone provides no access evidence. |
| J · Scheduling gap | March 2027 stores 85534 and 93453 exceeded the selected capacity by two. Both later had completed July visits. | Review the unscheduled list before publication. Check the originating release before resolving prior work. A later visit does not establish March completion. |
| K · Repeated unfinished work | Store 38020 stayed Scheduled in four releases with stops in March and November 2027 and May and November 2028. | Compare all four obligations, any replacement work and source evidence. The simulation reused a deterministic completion rule. No operational cause was established. |

## Who can answer which question?

The first replay used the User role for ASMs and the Manager role at each leadership level. The example below selects March 2027 **after the reporting tree changed**. The [management readers](../src/react_management.py) returned the same numerators and denominators as independent counts, with no unavailable workspaces.

| Perspective | Demonstrated ability | Decision boundary |
|---|---|---|
| ASM01 | The area showed 69/104 PMT stops completed. The separate BET and Calibration counts were 35/50 and 57/79. | Inspect individual stops, team commitments and evidence within the authorized workspace. Do not combine the services into one employee score. |
| RSM01 | The current four areas had 308/403 PMT completions (76.4%). The original eight-area grouping had 640/806 (79.4%). | Confirm the comparison group before reporting a historical change. |
| Promoted ASM06 | The Manager comparison returned ASM05's 93/104. | The comparison excludes the manager's own workspace. Review ASM06's 86/91 separately. |
| Director 01 | The current branch had 487/598 (81.4%), including both ASM05 and ASM06. | Compare branches by summing the underlying counts. Avoid adding a child group to a total already containing it. |
| VP01 | The national total was 2,500/3,016 (82.9%). Averaging the 30 area percentages would produce 83.0%. | Confirm scope and source gaps before interpreting trends. Access follows the reporting tree. |
| Administrator | Admin Controls changed the reporting relationships. | Account changes govern visibility. Store ownership and service evidence require their own operational actions. |

## Practical changes to prioritize

1. **Keep reporting scope visible beside historical results.** The PMT trend now identifies its current hierarchy. High value, low effort and low risk. State that current descendants, current assignments and current backlog can differ from the original period.
2. **Add release context to the existing stop detail.** High value, moderate effort and moderate risk. Where an original release is identifiable, show scheduled and unscheduled store lists, including later dispositions. Leave ambiguous matches unresolved.
3. **Flag evidence conflicts for review.** High value, moderate effort and higher privacy risk. Show authorized managers the affected stop IDs and data dates. Keep attendance reasons and private GPS details restricted. Require confirmation before changing a schedule.

### Repeating the separate access rehearsal

No published completion or weather note mentioned access in the original run. On the first clone the ASM could record a delay but the optional **Follow-Ups** form returned HTTP 403. On a fresh copy the fixture administrator enabled that module through Admin Controls and restored its prior setting after the exercise. This is a setup dependency for the shared follow-up queue.

ASM01 entered the reason and marked the stop **Needs Rescheduled**. RSM01 saw the high-priority task open and later completed. A peer ASM could open neither the plan nor the queue. Each of the three PMT previews left the plan untouched. Each confirmed edit preserved a snapshot, and replaying each save returned HTTP 409. The final stop kept its original access note and new completion date. The other 529 stop records retained their store, employee, date, sequence, status and notes. A new ASM session confirmed the completion. This exercised a recorded operational decision with fictional evidence. No one contacted a store.

Use the socket-only enterprise lab with an idle `nationalmature` copy of the first replay and a fresh target name. The [runner](../scripts/enterprise/access.py) accepts `nationalaccess` followed by optional digits. It changes records only in that clone.

```bash
createdb -h "$ROOT" -p 5432 -T nationalmature nationalaccess
python3 -m scripts.enterprise.access "$ROOT" --database nationalaccess
```

### Evidence and limits

Outside the access rehearsal, the review used read-only PostgreSQL transactions in the isolated first replay. Counts used published schedule headers, month of scheduled service and recorded Completed status. Separate SQL checks joined employees and teams inside their own schemas, matched approved absences by date and measured geographic separation with the spherical law of cosines. The manager and [PMT dashboard readers](../src/react_workflows.py) were then checked against the direct counts. Varying the reader date tested the overdue rule while keeping the final saved rows fixed. The original hierarchy comes from the [initial configuration](../scripts/enterprise/lab.py) and [dated changes](../scripts/enterprise/events.py). The [browser evidence](enterprise-ux.md) covers representative navigation and downloads. Individual decisions above were reconstructed from records and supported controls.
