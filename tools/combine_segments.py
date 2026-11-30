"""Combine per-segment results into one field-level comparison.

Each slope segment of a field is simulated separately (its own soil, water
profile and hillslope). This tool reads one results.json per segment and
writes field-results.json and field-plans.csv next to them.

Rules
- Area-weighted means: operating margin, net irrigation, 30-year SOC change,
  climate score.
- Nitrogen: area-weighted fertilizer N, harvested N and nitrate-loss proxy,
  with the field nitrate index relative to the reference plan.
- Support options (extra grass strips, terraces) from the site file are
  reported per segment with the least intrusive one that keeps the historical
  record within T; they do not change the strict constraint_pass.
- Hard limits apply to every hillslope: a plan passes the field only if it
  passes on every segment. Annual soil loss is never averaged across segments,
  because tolerance T protects each slope, not the field mean.

Usage:
    python tools/combine_segments.py sites/harrison-pilot.json \
        A=results-pilot/A B=results-pilot/B --output results-pilot
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.site import load_site_file  # noqa: E402

WEIGHTED = ("margin_usd_ha_year", "water_m3_ha_year", "delta_soc_30_mg_c_ha", "j_clim")


def _weighted(values, weights):
    if any(v is None for v in values):
        return None
    return sum(v * w for v, w in zip(values, weights)) / sum(weights)


def combine(site_file, segment_dirs):
    field = load_site_file(site_file)
    shares = {s["id"]: float(s["area_share"]) for s in field["segments"]}
    if set(segment_dirs) != set(shares):
        raise ValueError(f"Need results for segments {sorted(shares)}, got {sorted(segment_dirs)}")
    results = {k: json.loads((Path(d) / "results.json").read_text()) for k, d in segment_dirs.items()}
    refs = {r["reference_id"] for r in results.values()}
    if len(refs) != 1:
        raise ValueError(f"Segments disagree on the reference plan: {refs}")
    reference_id = refs.pop()
    by_seg = {k: {p["id"]: p for p in r["plans"]} for k, r in results.items()}
    ids = sorted(set.intersection(*(set(v) for v in by_seg.values())))
    order = [s["id"] for s in field["segments"]]
    weights = [shares[k] for k in order]
    # Strategy and filter verdicts from the candidate list, when the runs used --answers.
    lookup = {}
    cand_file = Path(next(iter(segment_dirs.values()))) / "candidates.json"
    if cand_file.exists():
        for c in json.loads(cand_file.read_text())["candidates"]:
            key = (tuple(c["cycle"]), c["cover"], c["tillage"], float(c["irrigation_alpha"]))
            lookup.setdefault(key, c)
    plans = []
    for pid in ids:
        rows = [by_seg[k][pid] for k in order]
        row = {"id": pid, "plan": rows[0]["plan"]}
        p0 = rows[0]["plan"]
        cand = lookup.get((tuple(p0.get("cycle", ())), p0.get("cover"), p0.get("tillage"), float(p0.get("alpha", 1))))
        if cand:
            row["strategy"] = {k: cand[k] for k in ("strategy", "strategy_label", "change", "goals", "why", "role")}
            row["flags"] = {k: v["reasons"] for k, v in cand["filters"].items() if v["outcome"] == "flag"}
        for metric in WEIGHTED:
            row[metric] = _weighted([r[metric] for r in rows], weights)
        row["j_clim_min_segment"] = min((r["j_clim"] for r in rows if r["j_clim"] is not None), default=None)
        failed = []
        for k, r in zip(order, rows):
            failed += [f"{k}: {reason}" for reason in r["failed_constraints"]]
        row["constraint_pass"] = all(r["constraint_pass"] for r in rows)
        row["failed_constraints"] = failed
        row["segments"] = {k: {"historical_erosion_violations": r["historical_erosion_violations"],
                               "historical_max_a_over_t": r["historical_max_a_over_t"],
                               "delta_soc_30_mg_c_ha": r["delta_soc_30_mg_c_ha"],
                               "margin_usd_ha_year": r["margin_usd_ha_year"],
                               "j_clim": r["j_clim"], "constraint_pass": r["constraint_pass"]}
                           for k, r in zip(order, rows)}
        row["historical_erosion_pass_all_segments"] = all(r["historical_erosion_violations"] == 0 for r in rows)
        # Least intrusive hillslope option that keeps each segment within T in the
        # historical record (options are listed from least to most intrusive).
        needed, feasible = {}, True
        for k, r in zip(order, rows):
            if r["historical_erosion_violations"] == 0:
                needed[k] = None
                continue
            ok = [oid for oid, o in (r.get("support_options") or {}).items() if o["violations"] == 0]
            needed[k] = ok[0] if ok else "none sufficient"
            feasible &= bool(ok)
        row["historical_erosion_pass_with_support"] = feasible
        row["support_needed"] = needed
        for k, r in zip(order, rows):
            row["segments"][k]["support_options"] = r.get("support_options") or {}
        if all(r.get("nitrogen") for r in rows):
            row["nitrogen"] = {m: _weighted([r["nitrogen"][m] for r in rows], weights)
                               for m in ("fertilizer_kg_n_ha_year", "harvested_kg_n_ha_year", "nitrate_loss_proxy")}
            row["nitrogen"]["evidence"] = rows[0]["nitrogen"]["evidence"]
        plans.append(row)
    index = {p["id"]: p for p in plans}
    reference = index[reference_id]
    for p in plans:
        p["against_reference"] = {m: (p[m] - reference[m]) if p[m] is not None and reference[m] is not None else None
                                  for m in WEIGHTED}
        if p.get("nitrogen") and reference.get("nitrogen") and reference["nitrogen"]["nitrate_loss_proxy"] > 0:
            p["nitrogen"]["nitrate_index_vs_reference"] = p["nitrogen"]["nitrate_loss_proxy"] / reference["nitrogen"]["nitrate_loss_proxy"]
    return {"site": field["id"], "site_name": field["name"], "reference_id": reference_id,
            "segments": [{"id": s["id"], "name": s["name"], "area_share": s["area_share"]} for s in field["segments"]],
            "segment_results": {k: str(d) for k, d in segment_dirs.items()},
            "rules": __doc__.split("Rules", 1)[1].split("Usage", 1)[0].strip(),
            "plans": plans, "feasible_ids": [p["id"] for p in plans if p["constraint_pass"]]}


def write_csv(field, path):
    segs = [s["id"] for s in field["segments"]]
    cols = ["id", *WEIGHTED, "j_clim_min_segment", "constraint_pass"]
    for k in segs:
        cols += [f"{k}_erosion_violations", f"{k}_max_a_over_t", f"{k}_delta_soc_30"]
    with open(path, "w", newline="") as out:
        w = csv.writer(out)
        w.writerow(cols)
        for p in field["plans"]:
            row = [p["id"], *(p[m] for m in WEIGHTED), p["j_clim_min_segment"], p["constraint_pass"]]
            for k in segs:
                s = p["segments"][k]
                row += [s["historical_erosion_violations"], s["historical_max_a_over_t"], s["delta_soc_30_mg_c_ha"]]
            w.writerow(row)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("site")
    ap.add_argument("segments", nargs="+", help="SEGMENT=RESULTS_DIR")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    dirs = dict(item.split("=", 1) for item in args.segments)
    field = combine(args.site, dirs)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "field-results.json").write_text(json.dumps(field, indent=1, allow_nan=False))
    write_csv(field, args.output / "field-plans.csv")
    print(f"{len(field['plans'])} plans, {len(field['feasible_ids'])} pass on every segment -> {args.output}")


if __name__ == "__main__":
    main()
