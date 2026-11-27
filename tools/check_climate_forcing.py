"""Compare NASA projected distributions against a separately retrieved UTC POWER overlap.

Future weather cannot be checked day-by-day against an observation. Reference periods and
the held-out period compare multi-year distributions only. Also compare hourly atmospheric
humidity with reconstruction from daily temperatures; neither is canopy leaf wetness.
"""

from pathlib import Path
import argparse
import hashlib
import json
import sys
from urllib.parse import urlencode

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.climate import CLIMATE_DIR, MODELS, hourly_humidity_proxy, load_future
from fetch_climate import get


def url(freq, params, start):
    args = {
        "parameters": params,
        "community": "AG",
        "longitude": -95.8,
        "latitude": 41.7,
        "start": start,
        "end": 20251231,
        "format": "JSON",
        "time-standard": "UTC",
    }
    return (
        "https://power.larc.nasa.gov/api/temporal/" + freq + "/point?" + urlencode(args)
    )


def daily_reference(cache):
    params = "T2M_MAX,T2M_MIN,T2MDEW,RH2M,PRECTOTCORR,ALLSKY_SFC_SW_DWN,WS2M,PS"
    link = url("daily", params, 20150101)
    raw = get(link, cache / "fieldshift-power-utc-baseline.json")
    obs = pd.DataFrame(json.loads(raw)["properties"]["parameter"])
    obs.index = pd.to_datetime(obs.index)
    obs = obs.rename(
        columns={
            "T2M_MAX": "tmax_c",
            "T2M_MIN": "tmin_c",
            "RH2M": "rh_percent",
            "PRECTOTCORR": "precip_mm",
            "ALLSKY_SFC_SW_DWN": "solar_mj_m2",
            "WS2M": "wind2_m_s",
        }
    )
    if (obs == -999).any().any() or not obs.index.equals(
        pd.date_range("2015-01-01", "2025-12-31")
    ):
        raise ValueError("Incomplete observed UTC reference")
    return obs, {"url": link, "sha256": hashlib.sha256(raw).hexdigest()}


def annual_climate_stats(frame):
    byyear = frame.groupby(frame.index.year)
    return {
        "mean_tmax_c": float(frame.tmax_c.mean()),
        "mean_tmin_c": float(frame.tmin_c.mean()),
        "p95_tmax_c": float(frame.tmax_c.quantile(0.95)),
        "p05_tmin_c": float(frame.tmin_c.quantile(0.05)),
        "mean_annual_precip_mm": float(byyear.precip_mm.sum().mean()),
        "wet_days_percent": float(100 * (frame.precip_mm >= 1).mean()),
        "mean_solar_mj_m2": float(frame.solar_mj_m2.mean()),
        "mean_rh_percent": float(frame.rh_percent.mean()),
        "mean_wind2_m_s": float(frame.wind2_m_s.mean()),
    }


def seasonal_climate_stats(frame):
    metrics = {}
    for season, months in {
        "winter": (12, 1, 2),
        "spring": (3, 4, 5),
        "summer": (6, 7, 8),
        "autumn": (9, 10, 11),
    }.items():
        days = frame[frame.index.month.isin(months)]
        metrics[season] = {
            "mean_tmax_c": float(days.tmax_c.mean()),
            "p95_tmax_c": float(days.tmax_c.quantile(0.95)),
            "mean_precip_mm_day": float(days.precip_mm.mean()),
            "wet_days_percent": float(100 * (days.precip_mm >= 1).mean()),
        }
    return metrics


def humidity_stats(obs, cache):
    link = url("hourly", "RH2M", 20210101)
    raw = get(link, cache / "fieldshift-power-hourly-rh.json")
    hours = pd.Series(json.loads(raw)["properties"]["parameter"]["RH2M"], dtype=float)
    hours.index = pd.to_datetime(hours.index, format="%Y%m%d%H")
    measured = (hours >= 90).resample("D").sum()
    valid = hours.where(hours != -999).resample("D").count().eq(24)
    hours_obs = obs.loc[obs.index.intersection(measured.index)]
    estimate = (
        hourly_humidity_proxy(hours_obs.tmin_c, hours_obs.tmax_c, hours_obs.rh_percent)
        >= 90
    ).sum(axis=1)
    frame = pd.DataFrame(
        {"reference_hours_rh90": measured, "reconstructed_hours_rh90": estimate},
        index=hours_obs.index,
    )[valid]
    result = {}
    for label, first, last in [("development", 2021, 2023), ("held_out", 2024, 2025)]:
        sub = frame.loc[(frame.index.year >= first) & (frame.index.year <= last)]
        diff = sub.reconstructed_hours_rh90 - sub.reference_hours_rh90
        result[label] = {
            "years": [first, last],
            "valid_days": len(sub),
            "bias_h_day": float(diff.mean()),
            "mae_h_day": float(diff.abs().mean()),
            "rmse_h_day": float(np.sqrt(np.mean(diff**2))),
            "pearson_r": float(sub.corr().iloc[0, 1]),
        }
    return {
        "source": {"url": link, "sha256": hashlib.sha256(raw).hexdigest()},
        "metric": "hours with 2 m air RH >= 90%; no canopy wetness measurements",
        "hourly_diagnostics": result,
    }


def main(cache):
    obs, source = daily_reference(cache)
    compact = obs[
        ["tmin_c", "tmax_c", "rh_percent", "precip_mm", "solar_mj_m2", "wind2_m_s"]
    ]
    compact.to_csv(
        CLIMATE_DIR / "power-utc-2015-2025.csv.gz",
        index_label="date",
        float_format="%.5f",
        compression={"method": "gzip", "mtime": 0},
    )
    result = {
        "observed_source": source,
        "humidity_proxy": humidity_stats(obs, cache),
        "scope": "Free-running GCM climatologies compared with POWER gridded weather on UTC dates. No year-to-year alignment, no second bias adjustment.",
        "periods": {},
    }
    forecasts = load_future(models=MODELS, start=2015, end=2025)
    for label, first, last in [("development", 2015, 2020), ("held_out", 2021, 2025)]:
        o = obs.loc[f"{first}-01-01" : f"{last}-12-31"]
        comparison = {
            "years": [first, last],
            "power": annual_climate_stats(o),
            "power_by_season": seasonal_climate_stats(o),
            "models": {},
        }
        for model, df in forecasts.items():
            subset = df.set_index("date").loc[f"{first}-01-01" : f"{last}-12-31"].copy()
            subset["wind2_m_s"] = subset.wind10_m_s * 4.87 / np.log(67.8 * 10 - 5.42)
            metrics = annual_climate_stats(subset)
            comparison["models"][model] = {
                "distribution": metrics,
                "by_season": seasonal_climate_stats(subset),
                "difference_from_power": {
                    k: metrics[k] - v for k, v in comparison["power"].items()
                },
            }
        result["periods"][label] = comparison
    (CLIMATE_DIR / "forcing-validation.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result["humidity_proxy"]["hourly_diagnostics"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", type=Path, default=ROOT / ".download-cache" / "climate"
    )
    main(parser.parse_args().cache)
