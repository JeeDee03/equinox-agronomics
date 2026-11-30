"""Climate-window and soil suitability of crops at a location (global).

EcoCrop limiting-factor model (Hijmans et al. 2001, DIVA-GIS; dismo/Recocrop)
on monthly climate normals, with FAO ECOCROP parameters (data/rotations/crops.json):

* season length = GMIN + 30 days (Recocrop: the shorter season is the more
  relevant one for suitability), rounded up to whole months;
* each month in the season scores mean temperature on the TMIN-TOPMN-TOPMX-TMAX
  trapezoid, and 0 when the month's mean minimum minus 5 C reaches the killing
  temperature KTMP (dismo);
* annual rainfall scores on the RMIN-ROPMN-ROPMX-RMAX trapezoid, the units of
  the FAO database; with irrigation only the excess side applies;
* the season score is the minimum over its months and rainfall; the crop score
  is the best season start;
* soil pH outside the absolute ECOCROP range flags the crop as marginal
  (the species-level ranges are too coarse to exclude on).

Winter wheat has its overwintering checked separately (see crops.json).
Normals come from any daily weather table with tmin_c, tmax_c, precip_mm, so the
same code serves NASA POWER anywhere.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

CATALOGUE = Path(__file__).resolve().parents[1] / "data/rotations/crops.json"
PASS, MARGINAL = 0.5, 0.0  # score >= 0.5 suitable; (0, 0.5) marginal; 0 unsuitable


@lru_cache(maxsize=None)
def catalogue():
    return json.loads(CATALOGUE.read_text())


def trapezoid(x, low, opt_low, opt_high, high):
    if x <= low or x >= high:
        return 0.0
    if x < opt_low:
        return (x - low) / (opt_low - low)
    if x > opt_high:
        return (high - x) / (high - opt_high)
    return 1.0


def climate_normals(weather, years=30):
    """Monthly means over the last complete `years` years of a daily weather table."""
    w = weather.copy()
    w["date"] = pd.to_datetime(w["date"])
    complete = w.groupby(w.date.dt.year).size()
    complete = complete[complete >= 365].index
    keep = sorted(complete)[-years:]
    w = w[w.date.dt.year.isin(keep)]
    w["tavg"] = (w.tmin_c + w.tmax_c) / 2
    month = w.date.dt.month
    tavg = w.groupby(month).tavg.mean()
    tmin = w.groupby(month).tmin_c.mean()
    precip = w.groupby([w.date.dt.year, month]).precip_mm.sum().groupby(level=1).mean()
    return {"years": [int(keep[0]), int(keep[-1])], "tavg_c": [float(tavg[m]) for m in range(1, 13)],
            "tmin_c": [float(tmin[m]) for m in range(1, 13)], "precip_mm": [float(precip[m]) for m in range(1, 13)],
            "annual_precip_mm": float(precip.sum())}


def evaluate(crop, normals, *, irrigation=False, soil_ph=None):
    """Suitability of one crop: score, best season start month, status and reasons."""
    spec = catalogue()["crops"][crop]
    e = spec["ecocrop"]
    months = max(1, math.ceil((e["gmin"] + 30) / 30)) if e["gmin"] != e["gmax"] else max(1, round(e["gmin"] / 30))
    months = min(months, 12)
    temp = [trapezoid(t, e["tmin"], e["topmn"], e["topmx"], e["tmax"]) for t in normals["tavg_c"]]
    frost = [0.0 if tmin - 5 <= e["ktmp"] else 1.0 for tmin in normals["tmin_c"]]
    rain_total = normals["annual_precip_mm"]
    if irrigation:
        rain = 1.0 if rain_total <= e["ropmx"] else trapezoid(rain_total, -1, 0, e["ropmx"], e["rmax"])
    else:
        rain = trapezoid(rain_total, e["rmin"], e["ropmn"], e["ropmx"], e["rmax"])
    best, start, limit = -1.0, None, None
    for m in range(12):
        window = [(m + k) % 12 for k in range(months)]
        t = min(temp[i] for i in window)
        f = min(frost[i] for i in window)
        score = min(t, f, rain)
        if score > best:
            best, start = score, m + 1
            limit = "rainfall" if rain == score and rain < 1 else "frost" if f == 0 else "temperature" if t < 1 else None
    reasons = []
    status = "suitable" if best >= PASS else "marginal" if best > MARGINAL else "unsuitable"
    if limit == "rainfall":
        reasons.append(f"Annual rainfall {rain_total:.0f} mm against ECOCROP {e['rmin']:.0f}-{e['rmax']:.0f} mm"
                       + (" (optimum from %.0f)" % e["ropmn"] if rain_total < e["ropmn"] else ""))
    elif limit == "frost":
        reasons.append(f"Killing temperature {e['ktmp']:.0f} C reached in every {months}-month season")
    elif limit == "temperature":
        reasons.append(f"Mean temperature outside the {e['topmn']:.0f}-{e['topmx']:.0f} C optimum in the best {months}-month season")
    winter = spec.get("winter_survival")
    if winter:
        coldest = int(np.argmin(normals["tavg_c"]))
        if normals["tavg_c"][coldest] > winter["vernalization_max_coldest_month_mean_c"]:
            best, status = 0.0, "unsuitable"
            reasons.append("No cold month for vernalization")
        elif normals["tmin_c"][coldest] < winter["risk_below_coldest_month_mean_min_c"]:
            reasons.append(f"Winterkill risk: coldest-month mean minimum {normals['tmin_c'][coldest]:.0f} C; "
                           "needs a hardy variety and snow-trapping residue")
            if status == "suitable":
                status = "marginal"
    if soil_ph is not None and not e["ph_min"] <= soil_ph <= e["ph_max"]:
        # ECOCROP pH limits are coarse species-level ranges (oats max 7.5, yet oats
        # are grown on calcareous Iowa loess), so pH flags rather than excludes.
        if status == "suitable":
            status = "marginal"
        reasons.append(f"Soil pH {soil_ph:.1f} outside the ECOCROP range {e['ph_min']}-{e['ph_max']}; check variety and liming")
    return {"crop": crop, "score": round(max(best, 0.0), 3), "status": status, "season_months": months,
            "best_start_month": start if best > 0 else None, "reasons": reasons}


def local_pool(normals, *, irrigation=False, soil_ph=None, crops=None):
    """Every catalogue crop with its suitability, best first."""
    crops = crops or list(catalogue()["crops"])
    out = [evaluate(c, normals, irrigation=irrigation, soil_ph=soil_ph) for c in crops]
    return sorted(out, key=lambda r: -r["score"])
