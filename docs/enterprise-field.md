# Field visits and territory quality

An Ohio ASM completed 48 field visits over 24 simulated months. The only confirmed calculation defect in this exercise concerned an inactive store. Before correction, a visit to that store could make another, still active, store appear covered. After correction, the annual coverage and planning counts agreed through both transfer cycles, both year closes and the January 2029 opening.

## Scope and replay

This is a separate continuous branch of the initial 15,000-store simulation. It uses the actual relational hierarchy, teams, employee home bases and active assignments as imported, before technician scheduling. The Ohio ASM and a neighboring ASM use their own sign-ins. The regional account retains its existing Manager permissions. These visits, two transfers and two reversals are separate from the primary simulation totals. The maintenance check here verified that a zero baseline stayed zero. A separate PostgreSQL personal-route test retained its scheduled maintenance row across multiple field check-ins.

Use a clean project copy, the shared lab dependencies, PostgreSQL client tools and the socket-only national cluster after seeding all 30 ASMs. With the source idle and its simulator processes closed, choose a fresh target for each replay. The source must be the lab fixture with identifier `national-test`. No production database is suitable.

```bash
# ROOT is the private socket directory returned by the enterprise lab.
createdb -h "$ROOT" -p 5432 -T national nationalfield
python3 -m scripts.enterprise.field "$ROOT" /tmp/field.json --database nationalfield
```

The runner accepts only a lab database named with the `nationalfield` prefix. The final two-year replay used `nationalfield5`, after two driver setup issues, a rehearsal of a rejected inbound handoff and both visit corrections. Each retry began with a fresh copy. The trial uses the default seed 20270101. It passes dates to the real Site Visits API and adjusts its calendar date for annual calculations. PostgreSQL audit timestamps and elapsed durations run on real time. No geocoder, public map, directions or road service was contacted.

### Retrying annual plans

**High operational impact, corrected and retested.** A second, independent branch tested the annual **Plan Visits** action with one workday and two visits per day. On January 4, 2027, two consecutive identical API submissions both returned HTTP 200 and a receipt for two. The visit list then contained four appointments for the same two store-day pairs. For January 11, two separate sessions under the same ASM account submitted the second plan concurrently and both received the same success receipt. The list ended with eight rows across four distinct store-day pairs.

The planner had no way to tell an interrupted save from an intentional new visit. React now supplies an attempt identifier. The API serializes that attempt for the authenticated user and workspace and commits a receipt in the existing audit table with the appointments. Retrying the same settings returns the saved count. It rejects changed settings with the same identifier. There is no schema change.

The repeated January 4 request now returned the original count with two rows retained. On January 11 the second session received HTTP 409 while the first saved. Its retry received the saved count. Four appointments remained for four distinct store-day pairs. Both January plans in the 24-month replay also returned the original count on retry. A Chromium regression interrupted a successful reply, reloaded the tab, retried the original settings and dismissed the prompt to make another plan. The PostgreSQL regression checks that separate attempts are still allowed.

A separate tab can initiate a different request. An older client omitting the optional identifier still creates a new plan on each submission. The guard does not impose a one-visit-per-day rule. Check **Visit list** before starting a new plan after an interruption. The separate personal check-in path rejected duplicate request IDs on every monthly trial.

```bash
createdb -h "$ROOT" -p 5432 -T national nationalfieldretry
python3 -m scripts.enterprise.field "$ROOT" /tmp/visit-retry.json \
  --database nationalfieldretry --retry-check
```

The retry probe asserts receipt contents and persisted appointment counts. The template must still be a pristine seeded copy with no local visits.

## Results

| Exercise | Evidence |
| --- | --- |
| Two annual plans | Three appointments per year. The ASM linked one appointment per month over the first three months, including deliberately late visits. |
| Monthly field days | 24 saved routes with a custom stop order, one skipped stop, a route check-in and a separate walk-in per month. The day was the fourth of each month except February 29, 2028. These are sampling dates, including weekends. |
| Route adjustments | Reviewed all 24 remaining routes and accepted 16 improvements. Preview left each saved plan untouched. Completed and skipped stops survived the revision. Each replayed save using the stale route version and each duplicate check-in was rejected. |
| Coverage | In each December the recorded 24 visits covered 24 different stores, leaving 476 active stores unvisited. January reset annual progress. January 2029 still returned all 24 routes and 48 historical visits. The exercise sampled a small share of annual work. |
| Ownership | In each June, a visit preceded an approved ASM handoff. 499 active stores and 11 covered left 488. A new return offer was blocked because the original inactive row still had assignments. The recipient used the supported reversal for the unchanged handoff. The original 500 IDs returned, with 12 covered and 488 remaining. |
| Privacy | The peer ASM was denied access. At six checkpoints the RSM saw no personal routes, shortcuts or private check-ins under the ASM's personal view and could not open the saved route. Workspace visit history remained available without the private origin or hotel. Shared visit notes can still contain whatever text an ASM enters. |
| Files | Reopened six Excel route downloads and compared stop order. Extracted text from six PDFs and located the scheduled store numbers. Separate personal visit tests exercised mixed address and number spreadsheets, paste, conflicts, location rejection, plan edits and lost-response recovery. |

### Correction and operator guidance

**High operational impact.** The annual active inventory excluded a closed or transferred store while the completed-store count still included it. The five-store control showed four remaining against five candidates in Plan Visits. The annual counts now join the active inventory for completed and upcoming visits. Historical rows are untouched. The leap-day regression in `tests/test_personal_visits.py` checks the inactive and reactivated states and retained history. Both June runs passed against that correction. The [annual planning guide](personal-site-visits.md) now states the scope. Lesson 24 describes the same Year plan and Visit list controls and does not promise that departed stores count toward active coverage.

## Route quality

Every distance here is a straight-line geographic estimate in miles. The independent reference uses the spherical law of cosines and compares every eligible permutation of eight stops. The fixture starts in Mentor, with seven Columbus stores and one in Wooster. The origin and hotel are fictional coordinate inputs. The real route preview agreed with each optimum to the displayed tenth of a mile.

| Route constraint | Reference miles |
| --- | ---: |
| Preserve original order and return to Mentor | 461.36 |
| Recommended round trip | 297.42 |
| Closest first, return to Mentor | 297.42 |
| Farthest first, return to Mentor | 298.38 |
| Finish at the hotel near Columbus | 151.79 |
| Finish at the last stop, positions 2 and 6 locked | 152.14 |

The recommended route removed about 164 estimated miles of unnecessary backtracking. For a separate 45-stop Ohio sample, random input order yielded 4,159.2 miles, an independent nearest-next sequence 582.7 and the application 547.9. The app estimated 939 minutes at the default 35 mph. This oversized example is a stress case and would need splitting across days. No claim of global optimality, road access or actual driving time follows from this comparison.

## Territory balance

The starting distribution had 210 PMTs with 38 stores and 180 with 39. Across 15,000 assignments, count balance still left some difficult trips. The alternative is an offline sensitivity check. Within each ASM, it orders possible exchanges by combined home-to-store distance saved and selects up to 12 disjoint pairs without increasing the worse distance of each pair. This preserves every technician's count and changes 720 assignments on paper. No changes were applied.

| Straight-line base distance | Imported | Alternative |
| --- | ---: | ---: |
| Mean miles | 7.16 | 6.67 |
| 95th percentile miles | 39.67 | 31.77 |
| Maximum miles | 317.03 | 316.93 |
| Stores beyond 50 miles | 709 | 646 |

The extreme travel problem survives local exchanges. Review the remote markets first, including home placement, roads, weather and overnight travel. A count-balanced assignment should trigger human review when its longest trip is impractical. The 50-mile cutoff is descriptive and carries no policy meaning. These results cannot establish viable road territories or justify automatically adopting the alternative.
