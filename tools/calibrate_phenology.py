"""Match regional median planting progress with a predeclared, chronological train/test split."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aquacrop import Crop
from aquacrop.solution.growing_degree_day import growing_degree_day

# Original uncalibrated spring windows and air-temperature thresholds, frozen before fitting.
BASE_RULES = {
    "maize": ("04-20", "05-31", 10.0),
    "soybean": ("04-20", "05-31", 10.0),
    "oats": ("03-20", "04-25", 4.4),
}
REPORT = "https://mesonet.agron.iastate.edu/cgi-bin/request/nass_iowa.py"
STAGES = {
    "maize": {
        "planting": "corn planted",
        "emergence": "corn emerged",
        "silking": "corn silking",
        "maturity": "corn mature",
        "harvest": "corn harvested for grain",
    },
    "soybean": {
        "planting": "soybeans planted",
        "emergence": "soybeans emerged",
        "flowering": "soybeans blooming",
        "pod_set": "soybeans setting pods",
        "leaf_drop": "soybeans dropping leaves",
        "harvest": "soybeans harvested",
    },
    "oats": {
        "planting": "oats planted",
        "emergence": "oats emerged",
        "heading": "oats headed",
        "harvest": "oats harvested for grain",
    },
}


def extract(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    rows = iter(workbook.active.values)
    header = next(rows)
    west_central = header.index("wc")
    metric = {
        label: (crop, stage)
        for crop, records in STAGES.items()
        for stage, label in records.items()
    }
    entries = []
    for r in rows:
        day, label = r[0], r[1]
        value = r[west_central]
        if (
            not isinstance(day, datetime)
            or not 1998 <= day.year <= 2026
            or label not in metric
        ):
            continue
        if not isinstance(value, (float, int)) or not 0 <= value <= 100:
            continue
        crop, stage = metric[label]
        entries.append((crop, stage, day.date().isoformat(), float(value)))
    df = pd.DataFrame(
        entries, columns=["crop", "stage", "date", "percent_acres"]
    ).drop_duplicates()
    df.sort_values(["crop", "stage", "date"], inplace=True)
    return df


def brackets(weekly):
    df = weekly.copy()
    df["date"] = pd.to_datetime(df.date)
    cross = []
    for (crop, stage, year), group in df.groupby(["crop", "stage", df.date.dt.year]):
        # Reject disagreement on the same reported date and inversions across the median.
        if group.date.duplicated().any():
            continue
        exact = group[group.percent_acres == 50]
        if len(exact):
            row = exact.iloc[0]
            before = after = row
        else:
            low = group[group.percent_acres < 50]
            high = group[group.percent_acres > 50]
            if low.empty or high.empty:
                continue
            before, after = low.iloc[-1], high.iloc[0]
        n = (after.date - before.date).days
        if not 0 <= n <= 14:
            continue
        offset = (
            n
            * (50 - before.percent_acres)
            / (after.percent_acres - before.percent_acres)
            if n
            else 0.0
        )
        cross.append(
            {
                "crop": crop,
                "stage": stage,
                "year": int(year),
                "below_date": before.date.date().isoformat(),
                "below_percent": before.percent_acres,
                "above_date": after.date.date().isoformat(),
                "above_percent": after.percent_acres,
                "estimated_50pct_date": (before.date + pd.Timedelta(days=round(offset)))
                .date()
                .isoformat(),
            }
        )
    return cross


def scores(matches, threshold=5):
    d = np.array(
        [v["error_days"] for v in matches if v["error_days"] is not None], float
    )
    if not len(d):
        return {"available": False, "n_reference": len(matches)}
    good = [x for x in matches if x["predicted"] is not None]
    # Compare median calendar dates in the same non-leap reference year. Crop stages occur after February.
    day_number = lambda field: np.array(
        [pd.Timestamp("2001-" + x[field][5:]).dayofyear for x in good]
    )
    median_date_bias = float(
        np.median(day_number("predicted"))
        - np.median(day_number("estimated_district_median"))
    )
    return {
        "n_reference": len(matches),
        "n_matched": len(d),
        "unreached_events": len(matches) - len(d),
        "difference_of_median_calendar_dates_days": median_date_bias,
        "median_signed_error_days": float(np.median(d)),
        "median_absolute_error_days": float(np.median(abs(d))),
        "mae_days": float(np.mean(abs(d))),
        "mean_bias_days": float(d.mean()),
        "within_weekly_bracket_fraction": sum(x["in_bracket"] for x in matches)
        / len(matches),
        "screen_pass": bool(
            len(matches) == len(d) and abs(median_date_bias) <= threshold
        ),
    }


def compare(days, targets):
    matches = []
    for row in targets:
        predicted = days.get(row["year"])
        actual = pd.Timestamp(row["estimated_50pct_date"])
        diff = None if predicted is None else (predicted - actual).days
        matches.append(
            {
                "year": row["year"],
                "predicted": None
                if predicted is None
                else predicted.date().isoformat(),
                "estimated_district_median": row["estimated_50pct_date"],
                "error_days": diff,
                "in_bracket": bool(
                    predicted is not None
                    and pd.Timestamp(row["below_date"])
                    <= predicted
                    <= pd.Timestamp(row["above_date"])
                ),
            }
        )
    return matches


def predict_plantings(weather, crop, threshold):
    low, high = BASE_RULES[crop][:2]
    selected = weather[
        weather.month_day.between(low, high) & (weather.trailing >= threshold)
    ]
    return {int(y): g.index[0] for y, g in selected.groupby(selected.index.year)}


def fit_temperature(frame, stages):
    split = 2015
    lead = frame.set_index("date").sort_index().copy()
    lead["trailing"] = ((lead.tmin_c + lead.tmax_c) / 2).rolling(5).mean().shift(1)
    lead["month_day"] = lead.index.strftime("%m-%d")
    result = {}
    for crop in STAGES:
        if crop not in BASE_RULES:
            continue
        targets = [
            r
            for r in stages
            if r["crop"] == crop and r["stage"] == "planting" and r["year"] <= 2025
        ]
        train = [r for r in targets if r["year"] <= split]
        held = [r for r in targets if r["year"] > split]
        default = BASE_RULES[crop][2]
        # Tie-break toward published/trial threshold. Bounds form a numerical search grid, not a farming prescription.
        best = None
        for threshold in np.arange(2, 22.01, 0.25):
            predictions = predict_plantings(lead, crop, threshold)
            matches = compare(predictions, train)
            error = np.mean(
                [
                    abs(r["error_days"]) if r["error_days"] is not None else 90
                    for r in matches
                ]
            )
            criterion = (error, abs(threshold - default), threshold)
            if best is None or criterion < best[0]:
                best = (criterion, threshold, predictions, matches)
        _, threshold, predictions, matches = best
        held_result = compare(predictions, held)
        result[crop] = {
            "frozen_threshold_c": float(threshold),
            "original_threshold_c": default,
            "window": list(BASE_RULES[crop][:2]),
            "development": scores(matches),
            "held_out": scores(held_result),
            "original_held_out": scores(
                compare(predict_plantings(lead, crop, default), held)
            ),
            "held_out_matches": held_result,
        }
    return result


def fit_maize_maturity(frame, stages, sowing):
    crop = Crop("MaizeGDD", planting_date="05/01")
    weather = frame.set_index("date").sort_index().copy()
    weather["trailing"] = (
        ((weather.tmin_c + weather.tmax_c) / 2).rolling(5).mean().shift(1)
    )
    weather["month_day"] = weather.index.strftime("%m-%d")
    sow = predict_plantings(weather, "maize", sowing)
    observations = [
        r
        for r in stages
        if r["crop"] == "maize" and r["stage"] == "maturity" and r["year"] <= 2025
    ]
    train = [r for r in observations if r["year"] <= 2015]
    held = [r for r in observations if r["year"] >= 2016]
    histories = {}
    heat_at_district_median = []
    for row in observations:
        year = row["year"]
        if year not in sow:
            continue
        sub = weather.loc[sow[year] : f"{year}-12-31"]
        native = np.cumsum(
            [
                growing_degree_day(crop.GDDmethod, crop.Tupp, crop.Tbase, hi, lo)
                for hi, lo in zip(sub.tmax_c, sub.tmin_c)
            ]
        )
        histories[year] = (sub.index, native)
        if year <= 2015:
            median = pd.Timestamp(row["estimated_50pct_date"])
            heat_at_district_median.append(
                float(native[sub.index.get_indexer([median])[0]])
            )
    required = float(np.median(heat_at_district_median))

    def simulate(target):
        return {
            year: dates[np.flatnonzero(heat >= target)[0]]
            for year, (dates, heat) in histories.items()
            if (heat >= target).any()
        }

    fitted = simulate(required)
    return {
        "crop": "maize",
        "native_profile": "MaizeGDD",
        "thermal_method": crop.GDDmethod,
        "tbase_c": crop.Tbase,
        "tupper_c": crop.Tupp,
        "native_maturity_gdd": crop.Maturity,
        "fitted_maturity_gdd": required,
        "kappa": required / crop.Maturity,
        "sowing_threshold_c": sowing,
        "fit": "Median thermal sum from predicted planting to estimated district 50% mature date, trained through 2015; this tests potential thermal timing only.",
        "development": scores(compare(fitted, train), threshold=7),
        "held_out": scores(compare(fitted, held), threshold=7),
        "native_held_out": scores(compare(simulate(crop.Maturity), held), threshold=7),
        "held_out_matches": compare(fitted, held),
    }


def main(path, destination):
    raw = extract(path)
    dataset = brackets(raw)
    destination.mkdir(parents=True, exist_ok=True)
    raw.to_csv(
        destination / "west-central-weekly-progress.csv.gz",
        index=False,
        compression={"method": "gzip", "mtime": 0},
    )
    meta = {
        "annual_brackets": dataset,
        "geography": "West Central crop reporting district (Harrison is one of 12 counties).",
        "original_report_url": REPORT,
        "district_lookup": "https://data.nass.usda.gov/Statistics_by_State/Iowa/Publications/Crop_Report/IA_Ag_Districts_Map.pdf",
        "raw_workbook_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "method": "Weekly district crop-area percentages. Linear interpolation of 50% only for bracketing reports at most 14 days apart. This interpolated district date is not an observed field event.",
        "test_split": "1998–2015 development; 2016–2025 held out. 2026 regional rows archived, not used in model testing.",
    }
    (destination / "phenology-reference.json").write_text(
        json.dumps(meta, indent=2) + "\n"
    )
    weather = pd.read_csv(ROOT / "data/power-daily.csv.gz", parse_dates=["date"])
    result = fit_temperature(weather, dataset)
    maturity = fit_maize_maturity(
        weather, dataset, result["maize"]["frozen_threshold_c"]
    )
    print(
        "Maturity", maturity["kappa"], maturity["held_out"], maturity["native_held_out"]
    )
    (destination / "frozen-maize-maturity-trial.json").write_text(
        json.dumps(maturity, indent=2) + "\n"
    )
    (destination / "frozen-sowing-trial.json").write_text(
        json.dumps(
            {
                "split": meta["test_split"],
                "fit": "Minimize mean absolute day error on development years; missed sowings incur a 90-day loss. Choose nearest existing threshold on ties. Windows held fixed.",
                "threshold_bounds_c": [2, 22],
                "threshold_step_c": 0.25,
                "crops": result,
            },
            indent=2,
        )
        + "\n"
    )
    for crop, record in result.items():
        print(
            crop,
            record["frozen_threshold_c"],
            record["development"],
            record["held_out"],
            record["original_held_out"],
        )


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--workbook", type=Path, required=True)
    main(arg.parse_args().workbook, ROOT / "data" / "validation")
