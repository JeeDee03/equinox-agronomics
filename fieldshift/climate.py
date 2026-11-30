"""Climate forcing and score for a single site and a fixed rotation starting phase."""

from __future__ import annotations

from pathlib import Path
import math
import hashlib
import json

import numpy as np
import pandas as pd

CLIMATE_DIR = Path(__file__).resolve().parents[1] / "data" / "climate"
MODELS = ("gfdl_esm4", "mpi_esm1_2_lr", "giss_e2_1_g", "mri_esm2_0")


def penman_monteith(weather, latitude, elevation):
    """FAO-56 Eqs. 6, 7, 19 and 47; rsds is in MJ/m²/day and 10 m wind in m/s."""
    low, high = weather.tmin_c.to_numpy(), weather.tmax_c.to_numpy()
    avg = (low + high) / 2

    def sat(temp):
        return 0.6108 * np.exp(17.27 * temp / (temp + 237.3))

    es = (sat(high) + sat(low)) / 2
    actual = np.minimum(es * weather.rh_percent.to_numpy() / 100, sat(low))
    slope = 4098 * sat(avg) / (avg + 237.3) ** 2
    pressure = 101.3 * ((293 - 0.0065 * elevation) / 293) ** 5.26
    gamma = 0.000665 * pressure
    days = np.asarray(weather.index.dayofyear)
    latitude = math.radians(latitude)
    distance = 1 + 0.033 * np.cos(2 * np.pi * days / 365)
    declination = 0.409 * np.sin(2 * np.pi * days / 365 - 1.39)
    sunset = np.arccos(np.clip(-np.tan(latitude) * np.tan(declination), -1, 1))
    sun = (
        24
        * 60
        / np.pi
        * 0.0820
        * distance
        * (
            sunset * np.sin(latitude) * np.sin(declination)
            + np.cos(latitude) * np.cos(declination) * np.sin(sunset)
        )
    )
    clearsky = (0.75 + 2e-5 * elevation) * sun
    shortwave = weather.solar_mj_m2.to_numpy()
    ratio = np.divide(
        shortwave, clearsky, out=np.zeros_like(shortwave), where=clearsky > 0
    )
    cloud = np.maximum(0, 1.35 * np.minimum(ratio, 1) - 0.35)
    longwave = (
        4.903e-9
        * ((high + 273.16) ** 4 + (low + 273.16) ** 4)
        / 2
        * (0.34 - 0.14 * np.sqrt(actual))
        * cloud
    )
    net = 0.77 * shortwave - longwave
    wind = weather.wind10_m_s.to_numpy() * 4.87 / math.log(67.8 * 10 - 5.42)
    return np.maximum(
        0,
        (0.408 * slope * net + gamma * 900 / (avg + 273) * wind * (es - actual))
        / (slope + gamma * (1 + 0.34 * wind)),
    )


def observed_co2(data_dir=CLIMATE_DIR):
    """Observed annual Mauna Loa concentration, ppm. A missing year is never extrapolated."""
    rows = pd.read_csv(
        Path(data_dir) / "noaa_mauna_loa.txt",
        sep=r"\s+",
        comment="#",
        names=["year", "ppm", "uncertainty_ppm"],
    )
    return dict(zip(rows.year.astype(int), rows.ppm.astype(float)))


def load_future(data_dir=CLIMATE_DIR, *, models=MODELS, start=2036, end=2070):
    out = {}
    for model in models:
        directory = Path(data_dir)
        metadata = json.loads((directory / f"{model}-source.json").read_text())
        file = directory / metadata["file"]
        if hashlib.sha256(file.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError(f"Projection content changed: {model}")
        frame = pd.read_csv(file, parse_dates=["date"])
        frame = frame[frame.date.dt.year.between(start, end)].reset_index(drop=True)
        expected = pd.date_range(f"{start}-01-01", f"{end}-12-31")
        if not pd.DatetimeIndex(frame.date).equals(expected):
            raise ValueError(f"Incomplete date coverage for {model} over {start}–{end}")
        if not np.isfinite(frame.drop(columns="date").to_numpy()).all():
            raise ValueError(f"Non-finite climate variable, {model}")
        out[model] = frame
    return out


def reference_yields(rows):
    """Freeze each crop's baseline median unpenalized dry grain yield on a common reference management."""
    groups = {}
    for row in rows:
        crop = row["crop"]
        value = float(row["yield_dry_kg_ha"])
        if not np.isfinite(value) or value < 0:
            raise ValueError(f"Invalid reference grain yield for {crop}")
        groups.setdefault(crop, []).append(value)
    medians = {crop: float(np.median(values)) for crop, values in groups.items()}
    if not medians or min(medians.values()) <= 0:
        raise ValueError(
            "Each crop needs a strictly positive baseline reference median"
        )
    return medians


def lower_cvar(values, tail=0.10):
    """Mean over exactly the lowest tail mass, including fractional boundary observations."""
    values = np.sort(np.asarray(values, dtype=float))
    if not 0 < tail <= 1 or len(values) == 0 or not np.isfinite(values).all():
        raise ValueError("Expected a non-empty finite sample and tail in (0,1]")
    mass = len(values) * tail
    full = math.floor(mass)
    total = values[:full].sum()
    if full < len(values):
        total += (mass - full) * values[full]
    return float(total / mass)


def score_run(
    rows, reference_by_crop, *, bad_year_weight=0.5, tail=0.1, failure_ratio=0.5
):
    """Score one continuous weather realization; each crop year appears exactly once."""
    if not 0 <= bad_year_weight <= 1 or not 0 <= failure_ratio <= 1:
        raise ValueError("Invalid climate score parameters")
    seen = set()
    relative = []
    failed = []
    for row in rows:
        year = int(row["year"])
        if year in seen:
            raise ValueError("Repeated crop year within one phase and climate member")
        seen.add(year)
        crop = row["crop"]
        denominator = reference_by_crop.get(crop)
        if denominator is None or not math.isfinite(denominator) or denominator <= 0:
            raise ValueError(f"Missing positive frozen baseline for {crop}")
        field = (
            "adjusted_yield_dry_kg_ha"
            if "adjusted_yield_dry_kg_ha" in row
            else "yield_dry_kg_ha"
        )
        relative_yield = float(row[field]) / denominator
        if not np.isfinite(relative_yield) or relative_yield < 0:
            raise ValueError(f"Invalid yield in {year}")
        # The engine reports thermal feasibility separately from the native termination flag.
        if not isinstance(row["thermal_feasible"], (bool, np.bool_)) or not isinstance(
            row["sow_failed"], (bool, np.bool_)
        ):
            raise ValueError("Crop feasibility and sowing outcome must be explicit")
        if row["sow_failed"] and relative_yield != 0:
            raise ValueError("A failed sowing must have zero harvested yield")
        relative.append(relative_yield)
        failed.append(
            bool(
                row["sow_failed"]
                or not row["thermal_feasible"]
                or relative_yield < failure_ratio
            )
        )
    if seen and max(seen) - min(seen) + 1 != len(seen):
        raise ValueError("Missing crop year inside a climate realization")
    mean = float(np.mean(relative)) if relative else 0.0
    worst = lower_cvar(relative, tail)
    return {
        "score": (1 - bad_year_weight) * mean + bad_year_weight * worst,
        "n": len(relative),
        "mean_relative_yield": mean,
        "lower_tail_yield": worst,
        "failure_rate": float(np.mean(failed)),
        "failed_seasons": sum(failed),
    }


def score_climate(
    baseline_rows,
    future_by_model,
    reference_by_crop,
    *,
    failure_limit=0.10,
    model_failure_limit=0.25,
    bad_year_weight=0.5,
    tail=0.10,
    failure_ratio=0.5,
    reference_failure=None,
    failure_margin=0.05,
):
    """Climate score and guard.

    With reference_failure ({"historical": rate, model: rate}) the guard is
    relative: a run may fail up to failure_margin more often than the farmer's
    current rotation under the same weather, never less strictly than
    failure_limit. The absolute verdict is still reported.
    """
    if not 0 <= failure_limit <= 1 or not 0 <= model_failure_limit <= 1:
        raise ValueError("Invalid climate guard")
    def limit(key):
        if reference_failure is None or key not in reference_failure:
            return failure_limit
        return max(failure_limit, reference_failure[key] + failure_margin)
    args = dict(bad_year_weight=bad_year_weight, tail=tail, failure_ratio=failure_ratio)
    baseline = score_run(baseline_rows, reference_by_crop, **args)
    if not future_by_model:
        raise ValueError("A climate score needs at least one future member")
    expected = None
    runs = {}
    for model, rows in future_by_model.items():
        rows = list(rows)
        signature = sorted((int(row["year"]), row["crop"]) for row in rows)
        if expected is not None and expected != signature:
            raise ValueError(
                "Different future crop-year designs across climate members"
            )
        expected = signature
        runs[model] = score_run(rows, reference_by_crop, **args)
    scores = [r["score"] for r in runs.values()]
    q25 = float(np.quantile(scores, 0.25))
    median = float(np.median(scores))
    bad_fraction = sum(r["failure_rate"] > limit(m) for m, r in runs.items()) / len(runs)
    absolute_bad = sum(r["failure_rate"] > failure_limit for r in runs.values()) / len(runs)
    return {
        "j_clim": min(baseline["score"], q25),
        "baseline": baseline,
        "models": runs,
        "future_q25": q25,
        "future_median": median,
        "climate_sensitivity": median - baseline["score"],
        "model_failure_fraction": bad_fraction,
        "guard_pass": bool(
            baseline["failure_rate"] <= limit("historical")
            and bad_fraction <= model_failure_limit
        ),
        "guard_pass_absolute": bool(
            baseline["failure_rate"] <= failure_limit
            and absolute_bad <= model_failure_limit
        ),
        "failure_limits": {"historical": limit("historical"), **{m: limit(m) for m in runs}},
        "guard_basis": "relative to reference" if reference_failure is not None else "absolute",
    }


def hourly_humidity_proxy(tmin_c, tmax_c, mean_rh_percent):
    """Reconstruct an hourly RH cycle from daily air temperature and RH; no canopy or rain duration assumption."""
    low = np.asarray(tmin_c, dtype=float).reshape(-1)
    high = np.asarray(tmax_c, dtype=float).reshape(-1)
    humidity = np.asarray(mean_rh_percent, dtype=float).reshape(-1)
    if (
        len(low) != len(high)
        or len(low) != len(humidity)
        or np.any(low > high)
        or np.any((humidity < 0) | (humidity > 100))
    ):
        raise ValueError("Invalid humidity reconstruction inputs")

    def sat(temp):
        return 0.6108 * np.exp(17.27 * temp / (temp + 237.3))

    # Dawn minimum, afternoon maximum. Only the summed humid hours are interpreted.
    thermal = (low + high)[:, None] / 2 + (high - low)[:, None] / 2 * np.cos(
        2 * np.pi * (np.arange(24) - 15) / 24
    )
    vapor = np.minimum((sat(high) + sat(low)) / 2 * humidity / 100, sat(low))
    return np.minimum(100, 100 * vapor[:, None] / sat(thermal))


def decorate_weather(frame):
    """Calculate once per forcing (daily humidity exposure and WBC scouting degree-days)."""
    weather = frame.copy()
    dates = pd.DatetimeIndex(pd.to_datetime(weather["date"]))
    rhs = "rh_percent" if "rh_percent" in weather else "rhmean_percent"
    if rhs in weather:
        hourly = hourly_humidity_proxy(
            weather["tmin_c"], weather["tmax_c"], weather[rhs]
        )
        weather["hours_rh90_proxy"] = (hourly >= 90).sum(axis=1)
    # Iowa State western bean cutworm thermal scouting guidance, base 38 °F, upper 75 °F.
    # Hanson et al. use the simple mean, with bounds applied to the mean.
    tmean_f = (weather["tmin_c"].to_numpy() + weather["tmax_c"].to_numpy()) * 0.9 + 32
    deg = np.where(dates.month >= 3, np.clip(tmean_f, 38, 75) - 38, 0)
    weather["wbc_gdd_f"] = (
        pd.Series(deg, index=dates).groupby(dates.year).cumsum().to_numpy()
    )
    return weather


def season_risks(row, weather_year):
    """Non-causal post-season reporting only. Yield/crop-progress decisions never read these diagnostics."""
    weather = weather_year
    if "wbc_gdd_f" not in weather:
        weather = decorate_weather(weather)
    dates = pd.DatetimeIndex(pd.to_datetime(weather.date))
    planting = row.get("planting_date")
    end = row.get("native_termination_date") or row.get("harvest_date")
    harvest_year = int(row["year"])
    first_year = harvest_year - 1 if row["crop"] == "winter_wheat" else harvest_year
    if (
        not dates.is_unique
        or not dates.is_monotonic_increasing
        or any((dates.year < first_year) | (dates.year > harvest_year))
    ):
        raise ValueError(
            "Weather must be ordered, unique and in the crop season calendar years"
        )
    flower = row.get("flowering_date")
    grain = row.get("grain_fill_start_date")
    risks = {
        "growing_season_dry_spell_days": None,
        "flowering_heat_days_above_35c": None,
        "grain_fill_heat_degree_days_above_34c": None,
        "humid_hours_proxy": None,
        "corn_wbc_scout_date": None,
        "corn_wbc_scout_overlap_days": None,
    }
    if not planting or not end:
        return risks
    start_day, end_day = pd.Timestamp(planting), pd.Timestamp(end)
    active = (dates >= start_day) & (dates <= end_day)
    if end_day < start_day or not dates[active].equals(
        pd.date_range(start_day, end_day)
    ):
        raise ValueError("Missing weather during the planting-to-termination interval")
    longest = current = 0
    for rain in weather.loc[active, "precip_mm"]:
        current = current + 1 if rain < 1.0 else 0
        longest = max(longest, current)
    risks["growing_season_dry_spell_days"] = longest
    if flower and grain and pd.Timestamp(grain) > pd.Timestamp(flower):
        flowering = (
            (dates >= pd.Timestamp(flower)) & (dates < pd.Timestamp(grain)) & active
        )
        risks["flowering_heat_days_above_35c"] = int(
            (weather.loc[flowering, "tmax_c"] > 35).sum()
        )
    if grain:
        grain_filling = (dates >= pd.Timestamp(grain)) & active
        risks["grain_fill_heat_degree_days_above_34c"] = float(
            (weather.loc[grain_filling, "tmax_c"] - 34).clip(lower=0).sum()
        )
    if flower and "hours_rh90_proxy" in weather:
        susceptible = (dates >= pd.Timestamp(flower)) & active
        risks["humid_hours_proxy"] = float(
            weather.loc[susceptible, "hours_rh90_proxy"].sum()
        )
    if row["crop"] == "maize":
        crossings = dates[weather.wbc_gdd_f.to_numpy() >= 2577]
        if len(crossings):
            first = crossings[0]
            risks["corn_wbc_scout_date"] = first.date().isoformat()
            if flower:
                # Days of overlap remaining in the growing crop once the flight threshold is crossed.
                risks["corn_wbc_scout_overlap_days"] = int(
                    (active & (dates >= first) & (dates <= pd.Timestamp(flower))).sum()
                )
    return risks


def freeze_yield_modifiers(baseline_rows, coefficients):
    """Freeze crop-specific externally calibrated exposure effects on historical crop/predecessor classes.

    coefficients[crop][channel] = {'slope': positive float, 'evidence': citation or calibration record}.
    The source project did not supply locally fitted coefficients. An empty mapping is the operational default.
    """
    channels = {
        "grain_fill": "grain_fill_heat_degree_days_above_34c",
        "humidity": "humid_hours_proxy",
        "pest": "corn_wbc_scout_overlap_days",
    }
    if not coefficients:
        return {}
    baseline = list(baseline_rows)
    output = {}
    for crop, items in coefficients.items():
        output[crop] = {}
        for name, params in items.items():
            if (
                name not in channels
                or name == "grain_fill"
                and crop != "winter_wheat"
                or name == "pest"
                and crop != "maize"
            ):
                raise ValueError(f"Unsupported climate effect for {crop}: {name}")
            if (
                not params.get("evidence")
                or not math.isfinite(params["slope"])
                or params["slope"] <= 0
            ):
                raise ValueError(
                    "Each enabled effect needs a positive calibrated slope and cited evidence"
                )
            field = channels[name]
            groups = {}
            for row in baseline:
                if (
                    row["crop"] != crop
                    or row.get(field) is None
                    or row.get("sow_failed")
                ):
                    continue
                key = row.get("previous_crop")
                value = float(row[field])
                if not math.isfinite(value) or value < 0:
                    raise ValueError(f"Invalid exposure {field}")
                groups.setdefault(key, []).append(math.exp(-params["slope"] * value))
            if not groups:
                raise ValueError(f"No reference exposures for {crop} / {field}")
            means = {key: float(np.mean(values)) for key, values in groups.items()}
            if any(value <= 0 for value in means.values()):
                raise ValueError("Degenerate reference exposure response")
            output[crop][name] = {
                "field": field,
                "slope": params["slope"],
                "means": means,
                "evidence": params["evidence"],
            }
    return output


def apply_yield_modifiers(row, frozen):
    """Apply weather exposure effects once to adjusted grain only, preserving available aboveground dry matter."""
    prior = row.get("adjusted_yield_dry_kg_ha", row["yield_dry_kg_ha"])
    if "climate_grain_factor" in row:
        raise ValueError("Climate modifiers already applied")
    factor = 1.0
    for name, params in frozen.get(row["crop"], {}).items():
        if row.get("sow_failed"):
            continue
        exposure = row.get(params["field"])
        if exposure is None or not math.isfinite(exposure) or exposure < 0:
            raise ValueError(f"Unobserved exposure for enabled effect {name}")
        response = math.exp(-params["slope"] * exposure)
        if name != "grain_fill":
            previous = row.get("previous_crop")
            if previous not in params["means"]:
                raise ValueError(
                    "Missing historical crop / predecessor calibration class"
                )
            response /= params["means"][previous]
        factor *= response
    raw = prior * factor
    if raw > float(row["biomass_dry_kg_ha"]) + 1e-6:
        raise ValueError("Grain modifier would exceed simulated aboveground biomass")
    return {**row, "adjusted_yield_dry_kg_ha": raw, "climate_grain_factor": factor}
