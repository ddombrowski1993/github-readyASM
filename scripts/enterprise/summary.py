"""Read closed months, independent of the running PostgreSQL cluster."""
import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import median

from .load import percentile

SERVICES = ("PMT", "Brand Enhancement", "Calibration")


def describe(values):
    return [len(values), round(median(values), 2), percentile(values, .95)] if values else []


def results(folder):
    cfg = json.loads((folder / "configuration.json").read_text())
    months = [json.loads(f.read_text()) for f in sorted(folder.glob("*-result.json"))]
    start = date.fromisoformat(cfg["start"])
    for index, r in enumerate(months):
        years, offset = divmod(index + start.month - 1, 12)
        expected = date(start.year + years, offset + 1, 1)
        if r["day"] != str(expected):
            raise ValueError(f"Missing or out-of-order month at {expected}")
    return cfg, months


def summarize(folder, months):
    output = {}
    for name in ("schedules", "planned", "done", "reports"):
        total = Counter()
        for month in months:
            total.update(month[name])
        output[name] = {k: v for k, v in total.items()
                        if k not in ("pmt_from", "pmt_to") and not k.endswith(("_ms", "_seconds"))}
    output["ms"] = {key: describe([m["reports"][key] for m in months if m["reports"].get(key)])
                    for key in ("equipment_ms", "orders_ms", "gps_ms", "exports_ms", "reports_ms")}
    output["ms"].update({key: describe([m[key] for m in months if key in m])
                         for key in ("dashboard_ms", "search_ms", "vp_ms", "trend_ms")})
    output["open"] = {s: output["planned"][s] - output["done"][s] for s in SERVICES}
    dates = {m["day"] for m in months}
    areas = [json.loads(f.read_text()) for f in folder.glob("*-asm*.json") if f.name[:10] in dates]
    output["area_publication_seconds"] = {
        key: describe([r[key] for r in areas if r.get(key)])
        for key in ("pmt_seconds", "bet_seconds", "calibration_seconds")
    }
    return output


def table(months):
    print("| Month | Stores | Staff | PMT | BET | Calibration | Absences |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for m in months:
        pairs = [f"{m['done'].get(s,0)}/{m['planned'].get(s,0)}" for s in SERVICES]
        print("", m["day"][:7], m["stores"], m["people"], *pairs, m["attendance"], "", sep="|")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args()
    cfg, months = results(args.ledger)
    if "window_start" in cfg:
        months = [m for m in months if m["day"] >= cfg["window_start"]]
    if args.table:
        table(months)
    else:
        print(json.dumps(summarize(args.ledger, months), indent=2))
        requested = cfg.get("window_months", cfg["months"])
        if len(months) < requested:
            print(f"Partial run. {len(months)} of {requested} months closed.")
