"""Calibrate AquaCrop's maize early-senescence threshold against county yields.

Continuous maize on one site segment, 1996-2025, from the usual spin-up, for each
candidate override. AquaCrop holds the cultivar fixed, so the comparison is on
relative yields: simulated yield / its median against NASS county yield / its
1996-2025 linear trend. Calibration years 1996-2015, validation 2016-2025.

Usage: python tools/calibrate_maize_stress.py sites/harrison-pilot.json A p_up3=0.69 p_up3=0.8 ...
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIRST, LAST, SPLIT = 1996, 2025, 2015


def simulate(args):
    site_file, segment, overrides = args
    from fieldshift import site as site_module
    site_module.select(site_file, segment)
    from fieldshift import engine
    engine.MAIZE_OVERRIDES = overrides
    eng = engine.DailyEngine(engine.load_observed_weather())
    state = eng.initial_state(FIRST, "wet")
    out = {}
    for year in range(FIRST, LAST + 1):
        record, state = eng.run_year(year, "maize", state, tillage="no_till")
        out[year] = record["yield_dry_kg_ha"]
    return overrides, out


def score(sim, county):
    years = np.array(sorted(int(y) for y in county if FIRST <= int(y) <= LAST))
    obs = np.array([county[str(y)] for y in years])
    obs_rel = obs / np.polyval(np.polyfit(years, obs, 1), years)
    vals = np.array([sim[y] for y in years])
    sim_rel = vals / np.median([sim[y] for y in range(FIRST, LAST + 1)])
    res = {}
    for name, mask in (("calibration", years <= SPLIT), ("validation", years > SPLIT)):
        d = sim_rel[mask] - obs_rel[mask]
        res[name] = {"n": int(mask.sum()), "rmse_relative": float(np.sqrt(np.mean(d ** 2))),
                     "r": float(np.corrcoef(sim_rel[mask], obs_rel[mask])[0, 1])}
    all_rel = np.array([sim[y] for y in range(FIRST, LAST + 1)]) / np.median(list(sim.values()))
    res["seasons_below_half_median"] = [y for y, r in zip(range(FIRST, LAST + 1), all_rel) if r < .5]
    res["county_min_relative"] = float(obs_rel.min())
    res["yearly"] = {int(y): [round(float(s), 2), round(float(o), 2)] for y, s, o in zip(years, sim_rel, obs_rel)}
    return res


if __name__ == "__main__":
    site_file, segment, *specs = sys.argv[1:]
    candidates = []
    for spec in specs:
        overrides = {}
        for part in spec.split(","):
            k, v = part.split("=")
            overrides[k] = float(v)
        candidates.append(overrides)
    county = json.loads((ROOT / "data/validation/county-yields-nass-harrison.json").read_text())["maize"]
    with ProcessPoolExecutor(2) as pool:
        results = list(pool.map(simulate, [(site_file, segment, c) for c in candidates]))
    report = []
    for overrides, sim in results:
        s = score(sim, county)
        report.append({"overrides": overrides, **s})
        print(json.dumps(overrides), "cal rmse %.3f r %.2f | val rmse %.3f r %.2f | <0.5: %s" % (
            s["calibration"]["rmse_relative"], s["calibration"]["r"], s["validation"]["rmse_relative"],
            s["validation"]["r"], s["seasons_below_half_median"]), flush=True)
    Path(ROOT / "data/validation/maize-stress-calibration.json").write_text(json.dumps(report, indent=1) + "\n")
