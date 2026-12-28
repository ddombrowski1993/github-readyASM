# National geography and calendar checks

The synthetic directory covers all 48 contiguous states and the District of Columbia. It provides a useful test of clustered urban markets, service volumes, boundary decisions and long distances between cities. It provides limited evidence for rural dispatch. The most distant store is only **5.68 km** from its own city anchor. Distances here are great-circle estimates. The checks do not establish road access, driving time or the deliverability of fictional addresses.

## Reproduce offline

Run from the repository root with the application's Python dependencies and a Linux system time zone database. The checker needs no database connection or external provider. Its optional `--zones` argument selects another local copy of `zone1970.tab`. The Snow Watch regression suite additionally requires the disposable test PostgreSQL harness and, for the browser case, the built React client and Playwright.

```sh
python3 -m scripts.enterprise.geography --seed 20270101
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q tests/test_enterprise_weather.py tests/test_snow_watch.py
```

The first command checks the generated directory inputs before closures and handoffs. The second exercises the actual application, including controlled weather responses. No live map tiles, weather models or geocoding results were used.

## Inventory and service coverage

| Check | January 2027 | With 900 new stores |
|---|---:|---:|
| Unique five-digit store numbers | 15,000 | 15,900 |
| Unique exact coordinate pairs | 15,000 | 15,900 |
| City and state combinations | 120 | 120 |
| Coordinates shared after rounding to four decimal places | 2 | 3 |
| Median distance to the stated city anchor | 1.94 km | 1.94 km |
| Points within 5 km of an anchor in a different state | 605 | 638 |
| Points closer to another state's anchor than their own city anchor | 170 | 178 |

The growth column precedes the permanent closure of one store. The operating ledger closed at 15,899 active stores. Rounding collisions count shared coordinate keys. Distinct stores must keep their own records even when a weather grid lookup can be shared.

Across 30 ASMs, the opening roster contained 780 distinct technician numbers and 120 BET teams. Each territory had 13 PMTs with seven loads of 38 and six of 39, four BET teams covering 104, 132, 132 and 132 stores, and five Calibration workers with 100 stores each. This accounts for 45,000 responsibilities, with BET measured once per team and store.

The Ohio study area contained Mentor 99, Cleveland 66, Akron 57, Canton 53, Wooster 49, Mansfield 47, Columbus 45, Dayton 43 and Cincinnati 41. Another 129 Ohio locations belonged to the Toledo market in a neighboring territory. These are synthetic clusters. The calculation used the supplied market names and a broad ZIP leading-digit check. It did not verify individual ZIP boundaries.

## Independent reference and boundary sampling

The checker re-reads the local city anchor file and looks up the full city and state pair. The same file supplies the generator, so this is an internal consistency check. For a separate reference it parses coordinates from the local IANA time zone database, version 2026f, using the zone representatives for nine markets. All 1,602 opening points in those markets fell within 8.66 km of the independent reference points. The expanded sample contains 1,700 points. The 12 km test tolerance is a fixture check, with no operational routing significance.

| Zone representative | Opening stores | Maximum distance |
|---|---:|---:|
| Detroit, MI | 180 | 5.32 km |
| Chicago, IL | 180 | 8.66 km |
| Indianapolis, IN | 222 | 5.21 km |
| New York, NY | 180 | 5.18 km |
| Louisville, KY | 180 | 5.25 km |
| Denver, CO | 180 | 5.32 km |
| Phoenix, AZ | 180 | 5.47 km |
| Boise, ID | 120 | 2.69 km |
| Los Angeles, CA | 180 | 5.62 km |

The boundary screen used nearby points from the offline anchor file. Among the 170 initial review flags, 76 were in New York, 28 in Philadelphia, 23 in Wheeling, 16 in Cincinnati, 14 in Omaha, six each in Kansas City and Louisville, and one in Fargo. For example, Cincinnati store 72841 fell about 0.20 km from the Covington, Kentucky anchor. These are review candidates. A closer out-of-state point does not determine which side of a boundary a store occupies. No state polygons, parcel maps, water masks or road network were available. Border, river and shoreline examples should be checked against an authorized address-point dataset before using them for dispatch comparisons.

## Coordinate and identifier controls

The checker independently rejected seven manipulated inputs covering absent and invalid coordinates, reversed axes, a distant marker, an empty street, a wrong ZIP area and a wrong state. Those are test-harness controls. They do not imply the website enforces every address check.

An application-level sweep applied the import validators to the normal and reversed coordinate pairs. The first state-aware version still accepted all 100 reversed District of Columbia points because the state set omitted DC. Store 22496 reproduced this gap. A reversed eastern pair can fall inside the global latitude and longitude limits while placing the store outside the US.

After the validator was extended to recognize DC and District of Columbia, the same sweep accepted all 15,900 original pairs and rejected all 15,900 reversals. Global limits caught 6,754. The state-aware check caught the remaining 9,146. Additional lowercase and padded full-name controls passed. For each store, the number, a padded string, a numeric spreadsheet value and a “Store #” label produced the same identifier in the application's normalizer, for 63,600 successful comparisons. These checks exercised the application functions locally without writing any database records.

## Calendar boundaries and Snow Watch defect

The test assigned nine IANA zone identifiers to the represented markets for calendar testing. It did not infer property-level time zones. Four territories spanned more than one zone identifier. Only ASM 26 had differing UTC offsets in the January and July samples, with Arizona and New Mexico on different summer clocks. The two-year interval included 731 days, 105 Sundays, 24 month ends, eight quarter ends, two year ends and February 29, 2028. The application workday helper agreed with explicit holiday dates and independent weekday filters through January 1, 2029. It returned 509 Monday–Friday workdays, 201 Monday and Thursday days and 304 Monday, Tuesday and Thursday days. Leap Tuesday was available. These controls apply to the shared scheduler calendar. Custom holidays and staffing can further reduce capacity.

**Moderate severity · Snow Watch selected-day coverage.** A full 24-hour synthetic forecast beginning March 13, 2027 at 11:30 pm in New York ended Monday, March 15 at 12:30 am after the spring clock change. The final alert correctly landed on Monday, but filtering to that date treated the forecast as incomplete. The implementation assumed that 24 hours could touch at most two dates. It now derives the last included local date from the actual forecast window and retains the existing gap checks. The regression failed before correction and passed afterward for both 2027 and 2028. A forecast ending exactly at midnight still excludes the following date.

The test exercised 6,579 combinations of zone and date, with a synthetic 24-hour outlook starting at 11:30 pm local time every day. Independent half-hour samples agreed with every date returned by the Snow Watch calculation. The calendar contained 6,547 ordinary local days, 16 shorter days and 16 longer days. Arizona's Phoenix zone stayed on the same offset. Sixteen outlooks touched three local dates. Spring transitions occurred March 14, 2027 and March 12, 2028. Fall transitions occurred November 7, 2027 and November 5, 2028.

All 37 weather tests passed, including the controlled PostgreSQL cases and automated Chromium walkthrough. The [Snow Watch guide](snow-plow-watch.md) explains the three-day display. No change to forecasting thresholds, historical schedules or data storage was needed.

## Rural and state boundary check

Run this separate control from the repository root with the application and test dependencies, PostgreSQL server tools on PATH and a non-root user. The first command starts a fresh socket-only PostgreSQL cluster in a private temporary directory, disables outbound connections in Python, signs in through the API and stops the cluster on exit. It leaves the disposable cluster at the path printed during startup. The second command runs five PostgreSQL checks, including service publication and exports.

```sh
python3 -m scripts.enterprise.remote
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q \
  tests/test_enterprise_calibration.py \
  tests/test_enterprise_schedules.py::test_bet_existing_placeholder_and_short_manual_window \
  tests/test_react_api_postgres.py::test_calibration_route_edit_export_and_publication_are_workspace_scoped \
  tests/test_react_api_postgres.py::test_bet_route_drafts_and_publication_use_original_algorithms
```

The lab used 12 additional fictional stores, four employees, one BET team and a February 29, 2028 dispatch date. The points came from local city anchors in Washington, Idaho and Montana. Newport and Oldtown were 1.71 miles apart across the state line. The sample included Yaak and Bonners Ferry. No roads, property boundaries, ZIP coverage or street addresses were independently verified.

| Control | Observed through the signed-in API |
|---|---|
| New store with no coordinates, latitude 91, reversed western coordinates or 0,0 | Each returned HTTP 400 on the corrected build. A cleared coordinate pair on an existing store counted as one missing location and was unavailable to personal and manual BET routes. |
| Store 78001 entered again as 78001.0 | HTTP 409. The register retained 12 records. |
| Same city name in two states and similar business names | Search returned three Troy stores. Two different store numbers with the same Montana ZIP and coordinates remained separate stops with a zero-mile leg. Entering the same store twice in the route returned HTTP 400. |
| COCM and CODO | Both were excluded from manual BET selection. Direct draft attempts returned HTTP 409. |
| Missing street, ZIP 10001 in Montana and Troy, Idaho using the Montana point | All three entered the personal route preview without blocking. The wrong marker was 125.88 miles away. Check street, ZIP and state against an approved directory before dispatch. Shared coordinates merit review, especially for similarly named towns. |

The incorrect eight-stop preview showed **234.0 miles**. After all three profile corrections, saving that stale preview returned HTTP 409 and left no saved route. A fresh preview, save and reopen preserved the eight corrected store numbers, addresses, cities, states, ZIPs and coordinates. The recommended circuit from Post Falls returned **355.6 miles**, matching the independently calculated minimum of **355.632 miles** across 40,320 possible orders. Both figures use straight-line legs. Mountain access, practical daily limits and driving times remain unverified.

### Defects and retest

- **High · Placeholder and out-of-range route points.** A store at 0,0 initially passed the create form's API and produced a 7,438.4-mile leg in manual BET planning. After new writes were protected, the lab directly recreated that old coordinate pair and two service assignments in the fixture. Calibration still showed a 7,470.1-mile route. Both planners previously checked for nonempty coordinates. The React adapters now use the shared mapping check. BET excluded the store from manual and drawn routes, counted it as missing during automatic planning and rejected a stale selection with HTTP 409. Calibration identified store 78012 in the draft warning and calculated 31.7 miles for the valid stop. Its full exclusion list participates in draft validation. The separate regression also covered null, out-of-range and inactive records, rejected stale publication after correction and published both eligible stops on retry. The original Calibration query still defaults to its old selection for legacy callers.
- **High · Truncated manual BET selection.** A one-day limit of one stop for two selected stores returned HTTP 200 with only the first stop. The draft builder stopped at capacity without checking the full manual selection. The React adapter now returns HTTP 400 with the selected count and recovery choices. Increasing capacity to two allowed both stops to publish in the requested order.

In the same test, Site Visits rejected the old 0,0 location. PMT daily and monthly drafts retained it in the unscheduled list with the missing-coordinate reason. After correction, all three services included both test stores. All five targeted regression tests passed. No saved operational schedules were rewritten. The [field guide](everyday-field-planner.md#check-locations-before-publishing) covers location review and retry steps.
