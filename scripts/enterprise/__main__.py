"""Isolated operational simulation. No arbitrary URL or server parameters."""
import argparse
import json
from datetime import date
from pathlib import Path

from . import directory, lab, lifecycle, load, recovery


def options(preset):
    config = dict(lifecycle.CONFIG)
    if preset in ("quick", "area"):
        config.update(areas=1, regions=1, directors=1, workers=1, transfers=[],
                      months=3 if preset == "quick" else 25)
    elif preset == "region":
        config.update(areas=8, regions=1, directors=1)
    return config


def scenario(args, parser):
    cfg = options("national" if args.action == "stages" else args.preset)
    if args.overrides:
        delta = json.loads(args.overrides.read_text())
        changes = delta.pop("directory", {})
        if set(delta) - set(cfg) or set(changes) - set(cfg["directory"]):
            parser.error("Unknown scenario setting")
        cfg["directory"] = {**cfg["directory"], **changes}
        cfg.update(delta)
    d = cfg["directory"]
    start = date.fromisoformat(cfg["start"])
    inherited = (start.year - 2027) * 12 + start.month - 1
    if start.day != 1 or cfg["months"] < 1 or inherited < 0 or inherited + cfg["months"] > 25:
        parser.error("Choose a monthly window between January 2027 and the January 2029 opening")
    if inherited:
        # Later windows require actual prior releases, membership and handoffs.
        cfg.update(window_start=cfg["start"], window_months=cfg["months"],
                   start="2027-01-01", months=inherited + cfg["months"])
    if args.action == "stages" and cfg["areas"] != 30:
        parser.error("Staged load requires 30 workspaces")
    if not (1 <= cfg["directors"] <= cfg["regions"] <= cfg["areas"] <= 30
            and 1 <= cfg["workers"] <= 6 and 1 <= cfg["months"] <= 25
            and 0 <= cfg["completion"] <= 1 and 0 <= cfg["absences"] <= 5
            and all(1 <= m <= 12 for m in cfg["transfers"])
            and 1 <= min(cfg["equipment_stores"], cfg["work_orders"], cfg["gps_trips"])
            and max(cfg["gps_trips"], cfg["work_orders"]) <= 5000
            and 0 <= cfg["openings"] <= d["size"] and d["size"] + cfg["openings"] <= 900
            and d["pmt"] >= 2 and d["calibration"] >= 1 and d["bet"] >= d["teams"]*2 > 0
            and max(d["pmt"], d["calibration"], d["bet"]) <= min(100, d["size"])):
        parser.error("Scenario outside the supported limits. See scripts/enterprise/README.md")
    if any(d[key] != lifecycle.CONFIG["directory"][key] for key in ("size", "calibration", "pmt", "teams", "bet")):
        # The March control and vacancy calendar use specific technician IDs.
        if cfg["months"] > 2 or cfg["turnover"] or cfg["absences"]:
            parser.error("Use a one or two month setup profile without turnover or absences for custom staffing")
    return cfg


def initialize(args, parser):
    if args.root or args.database != "national":
        parser.error("Initialization always creates a fresh lab")
    cfg = scenario(args, parser)
    root = lab.start()
    print("Private lab", root, flush=True)
    (root / "config.json").write_text(json.dumps(cfg, indent=2))
    lab.bootstrap(root)
    with lab.api(root) as app:
        admin = lab.login(app, "steward")
        for who, parent in lab.hierarchy(cfg["areas"], cfg["regions"], cfg["directors"]).items():
            print(who, lab.onboard(admin, who, parent), flush=True)
    prior = 0
    stages = [(1, 1), (6, 10), (15, 20), (30, 38), (30, 50)] if args.action == "stages" else [(cfg["areas"], 0)]
    for size, count in stages:
        with lab.api(root) as app:
            for i in range(prior, size):
                load.guard(app.state.engine)
                print(i + 1, directory.seed_area(app, i, files=(i == 0), **cfg["directory"]), flush=True)
        prior = size
        if count:
            with lab.api(root) as app:
                data = load.wave(app, size, count, args.rounds)
                print(json.dumps(data), flush=True)
                (root / f"stage-{count}.json").write_text(json.dumps(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "cycle", "load", "restore", "stages"])
    parser.add_argument("--root", type=Path)
    parser.add_argument("--preset", choices=["quick", "area", "region", "national"], default="quick")
    parser.add_argument("--overrides", type=Path, help="JSON configuration for init or stages")
    parser.add_argument("--sessions", type=int, default=10)
    parser.add_argument("--paced", action="store_true", help="Use 1 to 6.4 seconds between reads in load mode")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--database", default="national")
    parser.add_argument("--destination", default="nationalrestore")
    parser.add_argument("--through", type=int, help="Stop after this many months, including prior months")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    if args.through is not None and not 1 <= args.through <= 25:
        parser.error("Use --through 1 to 25")
    lab.isolate()
    if args.action in ("init", "stages"):
        return initialize(args, parser)
    if not args.root or args.overrides:
        parser.error("Supply --root from init or stages. Overrides are fixed at creation.")
    root = args.root.resolve()
    lab.configure(root, args.database)
    if args.action == "restore":
        print(json.dumps(recovery.rehearse(root, args.database, args.destination)))
        return
    cfg = json.loads((root / "config.json").read_text())
    with lab.api(root, args.database) as app:
        if args.action == "load":
            print(json.dumps(load.wave(app, cfg["areas"], args.sessions, args.rounds, paced=args.paced)))
        else:
            folder = root / ("ledger" if args.database == "national" else args.database + "-ledger")
            folder.mkdir(exist_ok=True)
            lifecycle.replay(app, root, args.database, folder, cfg, through=args.through)


if __name__ == "__main__":
    main()
