"""Retrieve NASA POWER SMAP L4 gridded moisture and compare matching 0–100 cm modeled moisture.

Raw daily archive source is a public Zarr v2 store. Only its small coordinate arrays
and the time chunks of one grid cell are read. Optional extraction dependency: numcodecs.
The ordinary comparison consumes the bundled source series and needs no network.
"""

from pathlib import Path
import argparse
import hashlib
import json
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.engine import DailyEngine, load_observed_weather, DZ, TOP
from fetch_climate import get

BASE = "https://nasa-power-smap.s3.amazonaws.com/smap/temporal/power_smap_daily_temporal_utc.zarr"
DEST = ROOT / "data/validation"
PRODUCT = "smap-rootzone-daily.csv.gz"


def extract(cache):
    from numcodecs import get_codec

    meta = json.loads(get(BASE + "/.zmetadata", cache / "metadata.json"))["metadata"]
    used = {}

    def read(field, chunk):
        blob = get(f"{BASE}/{field}/{chunk}", cache / field / chunk)
        used[field + "/" + chunk] = hashlib.sha256(blob).hexdigest()
        spec = meta[field + "/.zarray"]
        raw = get_codec(spec["compressor"]).decode(blob)
        arr = np.frombuffer(raw, dtype=spec["dtype"])
        for filt in (spec.get("filters") or [])[::-1]:
            arr = get_codec(filt).decode(arr)
        return np.asarray(arr, dtype=spec["dtype"])

    lat, lon, time = (read(var, "0") for var in ("lat", "lon", "time"))
    iy = int(np.argmin(np.abs(lat - 41.7)))
    ix = int(np.argmin(np.abs(lon + 95.8)))
    size = meta["RZMC/.zarray"]["chunks"]
    dates = pd.to_datetime(time, unit="D", origin="2015-03-31")
    values = []
    dates = dates[dates <= pd.Timestamp("2026-11-15")]
    for t in range(0, len(dates), size[0]):
        idx = f"{t // size[0]}.{iy // size[1]}.{ix // size[2]}"
        block = read("RZMC", idx).reshape(size)
        values.extend(
            block[: min(size[0], len(dates) - t), iy % size[1], ix % size[2]].tolist()
        )
    df = pd.DataFrame({"date": dates, "rzmc_m3_m3": values})
    df = df[(df.date <= pd.Timestamp("2026-11-15")) & df.rzmc_m3_m3.between(0, 0.9)]
    if df.empty or df.date.duplicated().any():
        raise ValueError("No unique valid satellite series")
    df["rzmc_m3_m3"] = df["rzmc_m3_m3"].round(2)  # Source resolution is one hundredth.
    df.to_csv(
        DEST / PRODUCT,
        index=False,
        float_format="%.2f",
        compression={"method": "gzip", "mtime": 0},
    )
    info = {
        "source": BASE,
        "documentation": "https://power.larc.nasa.gov/docs/methodology/data/sources_hydrology/",
        "source_version": meta[".zattrs"]["version"],
        "product": meta["RZMC/.zattrs"],
        "source_type": "Satellite-assimilated level-4 analysis",
        "grid_center_lat_lon": [float(lat[iy]), float(lon[ix])],
        "site_lat_lon": [41.7, -95.8],
        "time_standard": "UTC daily mean",
        "start": str(df.date.min().date()),
        "last_valid": str(df.date.max().date()),
        "days": len(df),
        "as_of": "2026-11-15",
        "source_chunk_sha256": used,
        "file_sha256": hashlib.sha256((DEST / PRODUCT).read_bytes()).hexdigest(),
    }
    (DEST / "smap-source.json").write_text(json.dumps(info, indent=2) + "\n")
    print(
        "SMAP reference",
        info["start"],
        info["last_valid"],
        info["days"],
        info["grid_center_lat_lon"],
    )


def metrics(frame):
    if len(frame) < 2:
        return {"n": len(frame)}
    model, grid = frame.model_m3_m3, frame.rzmc_m3_m3
    diff = model - grid
    return {
        "n": len(frame),
        "mean_bias_m3_m3": float(diff.mean()),
        "mae_m3_m3": float(abs(diff).mean()),
        "rmse_m3_m3": float(np.sqrt((diff**2).mean())),
        "centered_rmse_m3_m3": float(np.sqrt(((diff - diff.mean()) ** 2).mean())),
        "pearson_r": float(model.corr(grid))
        if model.std() > 0 and grid.std() > 0
        else None,
        **anomaly_metrics(frame),
    }


def anomaly_metrics(frame):
    """Scale-free agreement. SMAP L4 runs its own soil parameters (porosity, field
    capacity), so absolute water contents of two models are not directly
    comparable; soil-moisture validation therefore uses anomalies and
    standardized series (e.g. Reichle & Koster 2004, CDF matching)."""
    model, grid = frame.model_m3_m3, frame.rzmc_m3_m3
    month = frame.index.month
    ma = model - model.groupby(month).transform("mean")
    ga = grid - grid.groupby(month).transform("mean")
    z = lambda x: (x - x.mean()) / x.std()
    ok = ma.std() > 0 and ga.std() > 0
    return {
        "anomaly_r_seasonal_cycle_removed": float(ma.corr(ga)) if ok else None,
        "standardized_rmse": float(np.sqrt(((z(model) - z(grid)) ** 2).mean())) if ok else None,
        "model_p05_p95_m3_m3": [float(model.quantile(.05)), float(model.quantile(.95))],
        "grid_p05_p95_m3_m3": [float(grid.quantile(.05)), float(grid.quantile(.95))],
    }


def compare():
    obs = pd.read_csv(DEST / PRODUCT, parse_dates=["date"]).set_index("date")
    engine = DailyEngine(load_observed_weather())
    first, last = 1994, 2025
    state = engine.initial_state(first, "wet")
    weight = np.clip(1.0 - TOP, 0, DZ)
    if not np.isclose(weight.sum(), 1.0):
        raise ValueError("Model compartments do not cover 1 m")
    forecasts = {}
    for year in range(first, last + 1):
        crop = ("maize", "soybean")[(year - 1996) % 2]
        prev = ("soybean", "maize")[(year - 1996) % 2]
        daily = engine.frames[year]
        checkpoints = daily.date.tolist() if year >= 2015 else ()
        record, state = engine.run_year(
            year,
            crop,
            state,
            irrigation_alpha=1.0,
            sowing="temperature",
            previous_crop=prev,
            cover="none",
            tillage="no_till",
            checkpoint_dates=checkpoints,
        )
        for d, cp in record.get("checkpoints", {}).items():
            forecasts[pd.Timestamp(d)] = float(
                np.dot(cp["water"]["th"], weight) / weight.sum()
            )
    series = pd.Series(forecasts, name="model_end_m3_m3").sort_index()
    # Approximate local-solar daily mean using 2 adjacent end-of-day storage states.
    # Monthly aggregation reduces UTC vs LST offsets; daily timing remains approximate.
    frame = obs.join(
        ((series + series.shift(1)) / 2).rename("model_m3_m3"), how="inner"
    ).dropna()
    frame["count"] = 1
    monthly = frame.resample("MS").agg(
        {"rzmc_m3_m3": "mean", "model_m3_m3": "mean", "count": "sum"}
    )
    monthly = monthly[monthly["count"] >= 25]
    result = {
        "scenario": "Fixed point; hypothetical maize in even years / soybean in odd years, temperature sowing; rainfed, no till, no rye. Wet initialization; 1994–95 one rotation warm-up.",
        "depth_m": [0, 1],
        "comparison": "9 km satellite-assimilated, nominal UTC daily mean vs hypothetical site mean of adjacent end-of-day LST model storage. Monthly windows require at least 25 paired days. Land cover differs.",
        "paired_dates": [str(frame.index.min().date()), str(frame.index.max().date())],
        "all_paired_days": metrics(frame),
        "all_paired_months": metrics(monthly),
        "unfrozen_season_months_Apr_to_Oct": metrics(
            monthly[(monthly.index.month >= 4) & (monthly.index.month <= 10)]
        ),
        "held_out_2021_2025_months": metrics(monthly[monthly.index.year >= 2021]),
        "validation_scope": "Regional consistency check only. No SMAP measurements were used to fit the crop or moisture model.",
    }
    (DEST / "smap-comparison.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    print("SMAP validation", result["all_paired_months"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--cache", type=Path, default=ROOT / ".download-cache/smap")
    opts = parser.parse_args()
    if opts.fetch:
        extract(opts.cache)
    compare()
