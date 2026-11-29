"""Water-model check for one site segment under its observed rotation.

Runs the observed (reference) rotation continuously from the usual spin-up and
reports what the screen needs to trust its yield and soil-water numbers:

* county yield match (Harrison County, USDA NASS via ISU Ag Decision Maker),
* seasons that the climate guard would count as failures (< 50% of the
  frozen reference yield is approximated here by < 50% of the series median),
* top-metre soil water against SMAP L4 root-zone moisture (absolute bias and
  correlation of anomalies; SMAP has its own soil parameters, so the anomaly
  figures are the fairer comparison),
* the long-run annual water partition.

Usage:  python tools/validate_water.py sites/harrison-pilot.json A [--json out.json]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

KG_PER_LB = 0.45359237
ACRES_PER_HA = 2.4710538


def run(site_file, segment, first=1996, last=2025):
    from fieldshift import site as site_module
    site_module.select(site_file, segment)
    from fieldshift import engine
    from fieldshift.economics import BUDGET

    site = site_module.active_site()
    ref = site["reference_management"]
    cycle, phase = ref["cycle"], ref["phase"]
    weather = engine.load_observed_weather()
    eng = engine.DailyEngine(weather)
    state = eng.initial_state(first, "wet")
    seasons, daily = [], []
    for year in range(first, last + 1):
        crop = cycle[(year - first + phase) % len(cycle)]
        record, state = eng.run_year(year, crop, state, cover=ref["cover"], tillage=ref["tillage"], trace=True)
        price = BUDGET["prices"].get(crop)
        bu = (record["yield_dry_kg_ha"] / ((1 - price["moisture"]) * price["lb_per_unit"] * KG_PER_LB * ACRES_PER_HA)
              if price else None)
        seasons.append({k: record[k] for k in ("year", "crop", "yield_dry_kg_ha", "precip_mm", "runoff_mm",
                                                 "drainage_mm", "evaporation_mm", "cash_transpiration_mm",
                                                 "initial_water_storage_mm")} | {"bu_acre": bu})
        daily += [{"date": d["date"], "theta_1m": d["theta_0_100"]} for d in record["daily"]]
    return seasons, daily


def summarize(seasons, daily):
    county = json.loads((ROOT / "data/validation/county-yields.json").read_text())
    out = {"county": {}, "failures": {}, "partition_mm_year": {}}
    s = pd.DataFrame(seasons)
    for crop in ("maize", "soybean"):
        rows = s[s.crop == crop]
        match = rows[rows.year.astype(str).isin(county[crop])]
        if len(match):
            obs = np.array([county[crop][str(y)] for y in match.year])
            sim = match.bu_acre.to_numpy()
            out["county"][crop] = {"n": len(match), "rmse_bu_acre": float(np.sqrt(np.mean((sim - obs) ** 2))),
                                   "relative_bias": float((sim - obs).mean() / obs.mean()),
                                   "pairs": {int(y): [round(a, 1), b] for y, a, b in zip(match.year, sim, obs)}}
        med = rows.yield_dry_kg_ha.median()
        bad = rows[rows.yield_dry_kg_ha < 0.5 * med]
        out["failures"][crop] = {"seasons": len(rows), "below_half_median": [int(y) for y in bad.year]}
    for k in ("precip_mm", "runoff_mm", "drainage_mm", "evaporation_mm", "cash_transpiration_mm"):
        out["partition_mm_year"][k] = round(float(s[k].mean()), 1)
    d = pd.DataFrame(daily)
    if d.theta_1m.notna().any():
        smap = pd.read_csv(ROOT / "data/validation/smap-rootzone-daily.csv.gz")
        m = d.merge(smap, on="date").dropna()
        m = m[pd.to_datetime(m.date).dt.year <= 2025]
        months = pd.to_datetime(m.date).dt.month
        warm = m[(months >= 4) & (months <= 10)]
        anom = lambda x: x - x.groupby(pd.to_datetime(warm.date).dt.month).transform("mean")
        out["smap"] = {"days": len(m), "bias_m3_m3": float((m.theta_1m - m.rzmc_m3_m3).mean()),
                       "r_daily": float(np.corrcoef(m.theta_1m, m.rzmc_m3_m3)[0, 1]),
                       "r_anomaly_apr_oct": float(np.corrcoef(anom(warm.theta_1m), anom(warm.rzmc_m3_m3))[0, 1])}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("segment")
    ap.add_argument("--json")
    a = ap.parse_args()
    result = summarize(*run(a.site, a.segment))
    text = json.dumps(result, indent=1)
    print(text)
    if a.json:
        Path(a.json).write_text(text + "\n")
