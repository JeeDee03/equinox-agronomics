"""Fit residue decomposition rates to field-measured 10-month mass loss.

Each year 1996-2024 a unit of residue is placed on the surface on 15 October
and decomposed with fieldshift.residue (temperature and 15-day wetness response)
using the bundled daily weather until 15 August. The rate k is chosen so the
mean remaining fraction equals 1 minus the measured loss.

Measured 10-month surface residue mass losses (long-term dryland study,
Decomposition of Surface Crop Residues in Long-Term Studies of Dryland
Agroecosystems): soybean 74%, maize (corn) 71%, sunflower 61%, wheat 36%.
"""
from __future__ import annotations

from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift import residue  # noqa: E402

TARGET_LOSS = {"soybean": .74, "maize": .71, "sunflower": .61, "winter_wheat": .36}


def weather():
    df = pd.read_csv(ROOT / "data/power-daily.csv.gz", parse_dates=["date"])
    cols = {c.lower(): c for c in df.columns}
    tmin = df[[c for c in df.columns if "min" in c.lower()][0]]
    tmax = df[[c for c in df.columns if "max" in c.lower()][0]]
    precip = df[[c for c in df.columns if "prec" in c.lower()][0]]
    return pd.DataFrame({"date": df["date"], "temp": (tmin + tmax) / 2, "precip": precip})


def remaining(k, w):
    fractions = []
    for year in range(1996, 2025):
        span = w[(w.date >= f"{year}-10-15") & (w.date < f"{year + 1}-08-15")]
        index, wet = 1.0, residue.DEFAULT_WETNESS_MM
        for t, p in zip(span.temp, span.precip):
            wet = residue.update_wetness(wet, p)
            index = residue.decay(index, k, t, wet)
        fractions.append(index)
    return sum(fractions) / len(fractions)


def fit(target_remaining, w, lo=1e-5, hi=0.5):
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if remaining(mid, w) > target_remaining else (lo, mid)
    return round((lo + hi) / 2, 5)


if __name__ == "__main__":
    w = weather()
    for crop, loss in TARGET_LOSS.items():
        k = fit(1 - loss, w)
        print(f"{crop}: k = {k}  (10-month loss {1 - remaining(k, w):.3f}, target {loss})")
