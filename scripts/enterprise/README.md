# Field Planner operational lab

Use a clean, unprivileged Linux checkout without application secrets, live URLs or real files. The lab starts a new PostgreSQL cluster with TCP disabled inside a private directory under `/tmp`. Run commands from the repository root, with Python assertions enabled. The runner clears PostgreSQL and Field Planner environment settings and blocks Python connections over IP. The separate browser launcher serves loopback pages and blocks remote browser traffic. Do not use a deployed application, shared database, external API keys or real addresses.

## Environment

Use Python 3.12, an installed PostgreSQL 16 distribution with its bin directory on PATH, system time zone data, and a free local temporary filesystem. Install the API dependencies and test-only packages in a virtual environment. The workstation used for the investigation had eight logical processors and 7.6 GiB RAM. Avoid running other large jobs during benchmarks. The lab checks Linux `/proc` and free space. Keep at least 5 GiB free in addition to working data, archives and any clones.

```sh
python3 -m pip install -r requirements-api.txt pytest httpx2 pypdf
python3 -m scripts.enterprise init --preset quick
```

Record the **Private lab** path printed on startup. Replace the example below with that path. The quick preset runs a 500-store area over January through March, including the replacement and the known-answer March release. `area` uses the entire calendar in one workspace. `region` uses eight workspaces. `national` uses 30 with four original regions and three director groups. Single-area mode omits regional transfers, the monthly multi-account analytics stream and the other areas' staffing changes.

```sh
ROOT=/tmp/field-planner-react-test.natEXAMPLE
python3 -m scripts.enterprise cycle --root "$ROOT" --through 1
python3 -m scripts.enterprise cycle --root "$ROOT"
python3 -m scripts.enterprise load --root "$ROOT" --sessions 3
python3 -m scripts.enterprise restore --root "$ROOT"
pg_ctl -D "$ROOT/data" -m fast -w stop
```

## National run and year boundaries

For the measured sequence, start a **new** lab with the stages command. It runs five bounded waves as the directory grows. It leaves the complete directory ready for the lifecycle. Use `init --preset national` to omit the preliminary waves. Set ROOT again using the new path. Run each command only after the preceding one succeeds.

```sh
python3 -u -m scripts.enterprise stages
ROOT=/tmp/field-planner-react-test.natEXAMPLE
python3 -u -m scripts.enterprise cycle --root "$ROOT" --through 12
pg_dump -h "$ROOT" -p 5432 -Fc -f "$ROOT/dec2027.dump" national
cp -r "$ROOT/ledger" "$ROOT/dec2027"
python3 -u -m scripts.enterprise cycle --root "$ROOT"
python3 -m scripts.enterprise.history "$ROOT" --check-absences
python3 -m scripts.enterprise restore --root "$ROOT"
python3 -m scripts.enterprise load --root "$ROOT" --database nationalrestore --sessions 38
python3 -m scripts.enterprise load --root "$ROOT" --database nationalrestore --sessions 50
```

For a separate December 2028 checkpoint stop at `--through 24` before the final cycle command. The history checker expects the default national scenario through opening, including the specific personnel changes. Restore checks require a quiescent source, a fresh destination name and enough disk for a complete second database. Restore compares all application table counts, two independent row multiset sums and sequence last values before reauthentication. It also compares the leadership summary through the API. A repeat requires another fresh `--destination nationalrestore2`. Archive files contain test sessions. Keep them private.

To recover from an interruption, use a matched database dump and ledger saved while idle. A month result skips that month on continuation. An area pending marker means an interrupted operation could already have saved work. Do not remove the marker and repeat blindly. Verify source and checkpoint, then use a **fresh** lab database name and its matching ledger. Never overwrite another database. An interruption during onboarding is simplest to repeat in a new private lab.

```sh
createdb -h "$ROOT" -p 5432 nationalresume
pg_restore -h "$ROOT" -p 5432 -e -j 3 -d nationalresume "$ROOT/dec2027.dump"
cp -r "$ROOT/dec2027" "$ROOT/nationalresume-ledger"
python3 -m scripts.enterprise cycle --root "$ROOT" --database nationalresume
python3 -m scripts.enterprise.history "$ROOT" --database nationalresume --folder nationalresume-ledger --check-absences
```

Stop each server using the matching path after inspection. A stopped lab can be reopened using `pg_ctl -D "$ROOT/data" -l "$ROOT/server.log" -o "-h '' -k $ROOT -c jit=off -c max_locks_per_transaction=256" -w start`. The temp directory may disappear on reboot. Preserve required checkpoint pairs on authorized private storage. Do not add ledgers, databases, login cookies, downloads or raw dumps to Git.

## Inputs and expectations

`--overrides path.json` on initialization merges into [the scenario](lifecycle.py) and records the inputs in config.json. The national defaults follow.

```json
{
  "areas": 30, "regions": 4, "directors": 3, "workers": 4,
  "start": "2027-01-01", "months": 25,
  "directory": {"size": 500, "seed": 20270101, "pmt": 13, "bet": 8, "teams": 4, "calibration": 5},
  "equipment_stores": 48, "work_orders": 48, "gps_trips": 60, "completion": 0.8,
  "openings": 30, "absences": 1, "transfers": [2,3,5,9], "turnover": true,
  "temporary_closure": true, "permanent_closure": true
}
```

* Counts in directory are per ASM. Geography and the first 30 territories use offline city anchors. Each area has up to 900 unique number slots including openings. For other staffing ratios use one or two months with turnover off, zero absences and compatible group sizes. Start in January 2027 for the continuous profile. A later month start selects an observation window. The runner first simulates the required prior months back to the original adoption date. Summary output filters the window and the ledger retains the preceding months. For example, set start to 2028-12-01 and months to 2 for the final close and opening. The through limit is always counted from January 2027.
* Work orders count the monthly cohort plus a recurring ticket where applicable. Each equipment store contributes two records. Set these volumes within the available assigned inventory. The GPS generator includes an intentional bad row and duplicate. Larger custom inputs can change feasibility. A failed assertion requires investigation.
* The calendar in [events.py](events.py) controls closure and return dates, moves, leave and promotions. Turnover toggles all three service replacement scenarios. Turning either closure flag off removes that scenario from both the event list and the independent inventory. The attendance setting is the number of entries per area per month. The simulation holds work during absence and short staffing without automatically editing a plan. PMT month-only placeholder overlaps are held conservatively.
* The completion input is a deterministic base threshold adjusted by territory, with specific known-answer examples. Operational dates are explicit. Audit timestamps, session expiry, SQL timing and elapsed times remain real. The ledgers are expected ownership and assignment sets, source-file expectations, release and capacity checks and monthly results. They do not predict a unique optimal route or imply that maintenance actually occurred.
* Workers range from one to six. Load accepts 1–50 sessions and 1–50 rounds. Each session signs in once. A worker pauses 0.10–0.64 seconds before each read. Never interpret a 429 as a success. Inspect errors, task count, peak active requests and resource samples before increasing the wave. Timing arrays give sample count, median, p95 and p99 where at least 100 samples exist. Values are milliseconds. Load stops dispatching on low available RAM, high worker RSS, excessive database sessions or disk pressure. An in-process blocked call may still run to completion.

### Alternate regional replay

The additional eight-area run used `python3 -m scripts.enterprise init --preset region --overrides region.json` with the following contents for `region.json`.

```json
{"start":"2028-12-01","months":2,"workers":2,"absences":2,"turnover":false,"completion":0.65,"openings":35,"directory":{"seed":20280229}}
```

Use the new private path for `ROOT`, then run `python3 -m scripts.enterprise cycle --root "$ROOT"`. The printed table focuses on the last two months. The ledger includes all 25 checkpoints. The independent follow-up used a lower completion rate, a different seed, two absence records per month per area and no technician replacements. It ended with 4,279 active stores and 208 technicians. Stop this cluster separately.

## Additional checks

See the [assessment](../../docs/enterprise-assessment.md) for test boundaries. Separate reproductions cover [analytics](../../docs/enterprise-analytics.md), [scheduler and weather](../../docs/enterprise-schedules.md), [personal routing](../../docs/enterprise-field.md), [Chromium including email](../../docs/enterprise-ux.md), [manager decisions](../../docs/enterprise-decisions.md), [concurrent writes](../../docs/enterprise-peak.md), [geographic checks](../../docs/enterprise-geography.md) and [failure recovery](../../docs/enterprise-failures.md). Field visits require a separate pre-scheduling clone. Mixed activity and store-access tests use separate mature clones.

```sh
FIELD_PLANNER_DISPOSABLE_POSTGRES=1 python3 -m pytest -q tests/test_enterprise_*.py tests/test_import_regression.py
python3 scripts/check_sql_safety.py
npm --prefix prototype ci
npm --prefix prototype run build
```

The application tests include some existing local unit fixtures. All national simulations, lifecycle controls, timing, backup and concurrency evidence use PostgreSQL.

For paced reading, use `python3 -m scripts.enterprise load --root "$ROOT" --database nationalrestore --sessions 38 --rounds 12 --paced` and repeat with 50 sessions after inspecting the results. The pause range becomes 1–6.4 seconds. To inspect lifecycle totals use `python3 -m scripts.enterprise.summary "$ROOT/ledger"` or append `--table` for the project tracker.
