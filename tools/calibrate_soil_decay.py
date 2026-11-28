"""Calibrate the active-pool decay rate k_ref for a field.

Assumption: the field's topsoil carbon is in equilibrium with its observed
management (the site file's reference plan) over the historical record. We find
k_ref so that the 30-year SOC change of that plan, averaged over the model's
initial-water states, is zero on the chosen segment. Pick the segment with the
least erosion so that decay is separated from erosion losses; the value is then
used for every segment of the field (k_ref describes biology and climate, not
the hillslope).

Usage:
    python tools/calibrate_soil_decay.py sites/harrison-pilot.json A \
        results-pilot/A/season-ledger.jsonl.gz [--write]
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.site import load_site_file, reference_plan_fields, resolve  # noqa: E402
from fieldshift.plans import Plan  # noqa: E402
from fieldshift.soil import evaluate_soil, load_site  # noqa: E402


def reference_seasons(ledger, plan_id):
    by_init = {}
    with gzip.open(ledger, "rt") as fh:
        for line in fh:
            if plan_id not in line:
                continue
            row = json.loads(line)
            if row["plan"] == plan_id and row["forcing"] == "historical":
                by_init.setdefault(row["initialization"], []).append(
                    {k: v for k, v in row.items() if k not in {"soil", "plan", "forcing", "initialization"}})
    if not by_init:
        raise ValueError(f"No historical seasons for {plan_id} in {ledger}")
    return {k: sorted(v, key=lambda r: r["year"]) for k, v in by_init.items()}


def mean_delta(seasons, site, tillage, k_ref):
    vals = [evaluate_soil(rows, site=site, tillage=tillage, k_ref=k_ref)["delta_soc_30_mg_c_ha"] for rows in seasons.values()]
    if any(v is None for v in vals):
        raise ValueError("SOC change undefined (erosion left the modelled profile)")
    return sum(vals) / len(vals)


def calibrate(site_file, segment_id, ledger, first_year=1996, lo=1e-4, hi=0.2, tol=1e-6):
    field = load_site_file(site_file)
    segment = next(s for s in field["segments"] if s["id"] == segment_id)
    site = load_site(field, segment)
    plan = Plan(**reference_plan_fields(field, first_year))
    seasons = reference_seasons(ledger, plan.id)
    f_lo, f_hi = mean_delta(seasons, site, plan.tillage, lo), mean_delta(seasons, site, plan.tillage, hi)
    if not f_lo > 0 > f_hi:
        raise ValueError(f"No equilibrium k_ref in [{lo}, {hi}]: SOC change {f_lo:+.2f} .. {f_hi:+.2f}. "
                         "Erosion alone may exceed inputs on this segment; calibrate on a gentler one.")
    while hi - lo > tol:
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if mean_delta(seasons, site, plan.tillage, mid) > 0 else (lo, mid)
    k = round((lo + hi) / 2, 5)
    return {"k_ref": k, "plan": plan.id, "segment": segment_id, "initializations": sorted(seasons),
            "years": [seasons[next(iter(seasons))][0]["year"], seasons[next(iter(seasons))][-1]["year"]]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("site"); ap.add_argument("segment"); ap.add_argument("ledger")
    ap.add_argument("--first-year", type=int, default=1996)
    ap.add_argument("--write", action="store_true", help="Store the result in the site file.")
    args = ap.parse_args()
    out = calibrate(args.site, args.segment, args.ledger, args.first_year)
    print(json.dumps(out, indent=1))
    if args.write:
        path = resolve(args.site)
        field = json.loads(path.read_text())
        field["soil_calibration"] = {
            "k_ref": out["k_ref"],
            "method": f"Equilibrium under the observed reference ({out['plan']}) on segment {out['segment']}, "
                      f"historical {out['years'][0]}-{out['years'][1]}, mean over initial water states",
            "tool": "tools/calibrate_soil_decay.py",
            "plot_trial_alternative": 0.04}
        path.write_text(json.dumps(field, indent=2, ensure_ascii=False) + "\n")
        print(f"Wrote soil_calibration to {path}")


if __name__ == "__main__":
    main()
