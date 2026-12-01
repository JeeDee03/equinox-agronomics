"""Independently reconstruct decision scores from a published Equinox Agronomics results directory."""
import argparse
from dataclasses import dataclass
import gzip
from itertools import groupby
import json
import math
from pathlib import Path
import sys


class ScoreError(ValueError):
    pass


def expect(ok, where, message):
    if not ok:
        raise ScoreError(f"{where}: {message}")


class Checks:
    def __init__(self):
        self.count = 0
        self.nulls = 0
        self.max_abs_error = {}

    def compare(self, record, expected, where):
        for key, value in expected.items():
            expect(key in record, where, f"missing {key}")
            actual = record[key]
            self.count += 1
            if value is None:
                self.nulls += 1
                ok = actual is None
            elif isinstance(value, (bool, str, int)):
                ok = actual == value and type(actual) is type(value)
            else:
                ok = type(actual) in (int, float) and math.isfinite(actual) and math.isfinite(value)
                if ok:
                    self.max_abs_error[key] = max(self.max_abs_error.get(key, 0), abs(actual - value))
                    ok = math.isclose(actual, value, rel_tol=1e-11, abs_tol=1e-8)
            expect(ok, where, f"{key} published={actual!r}, ledger calculation={value!r}")


def quantile(values, fraction):
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    lower = math.floor(position)
    high = math.ceil(position)
    return ordered[lower] + (ordered[high] - ordered[lower]) * (position - lower)


def climate_stats(relatives, failures, weight):
    # Each sorted observation covers 1/n of the empirical distribution.
    n = len(relatives)
    expect(n > 0, "Climate", "no scored crop years")
    tail_mass = n / 10
    tail = math.fsum(x * min(1.0, max(0.0, tail_mass - i))
                     for i, x in enumerate(sorted(relatives))) / tail_mass
    mean = math.fsum(relatives) / n
    return {"n": n, "mean_relative_yield": mean, "lower_tail_yield": tail,
            "score": mean + weight * (tail - mean), "failed_seasons": failures, "failure_rate": failures / n}


def nullable_extreme(values, pick):
    return None if any(v is None for v in values) else pick(values)


@dataclass
class Summary:
    annual_margin: float
    annual_water: float
    soil: dict
    climate: dict


def read_series(records, key, plan, result, checks):
    plan_id, scenario, mode = key
    cfg = result["settings"]
    settings = plan["plan"]
    start, end = cfg["historical" if scenario == "historical" else "future"]
    soil_site = result["soil_site"]
    tolerance = soil_site["t_mg_ha_yr"]
    profile_mass = min(soil_site["topsoil_mass_mg_ha"], soil_site["top_horizon_mass_mg_ha"])
    expect(tolerance is None or tolerance > 0, key, "invalid soil loss tolerance")
    money, irrigation, losses, relatives = [], [], [], []
    failures = 0
    initial_soc = prior_stock = delta_30 = None
    cumulative_loss = 0.0
    where = "/".join(key)
    for i, row in enumerate(records):
        year = row["year"]
        context = f"{where}/{year}"
        expect(year == start + i and year <= end, context, "missing, duplicate or out-of-order year")
        cycle = settings["cycle"]
        index = settings["phase"] + i
        crop = cycle[index % len(cycle)]
        previous = cycle[(index - 1) % len(cycle)]
        expect((row["crop"], row["previous_crop"]) == (crop, previous), context, "rotation differs from the declared phase")
        annual_margin = math.fsum([row["revenue_usd_ha"], -row["field_cost_usd_ha"],
                                   -row["cover_cost_usd_ha"], -row["water_cost_usd_ha"]])
        volume = row["irrigation_mm"] * 10.0
        expect(volume >= 0 and (settings["alpha"] != 1 or volume == 0), context, "invalid irrigation for policy")
        predecessor_factor = cfg.get("maize_after_maize_factor", .86) if crop == previous == "maize" else 1.0
        grain = row["yield_dry_kg_ha"] * predecessor_factor * row["climate_grain_factor"]
        checks.compare(row, {"rotation_factor": predecessor_factor, "adjusted_yield_dry_kg_ha": grain,
                             "margin_usd_ha": annual_margin, "water_m3_ha": volume}, context)
        money.append(annual_margin)
        irrigation.append(volume)
        expect(type(row["sow_failed"]) is bool and type(row["thermal_feasible"]) is bool,
               context, "missing explicit sowing or thermal outcome")
        expect(grain >= 0 and (not row["sow_failed"] or grain == 0), context, "invalid marketable yield")
        if scenario != "historical" or year >= cfg["climate_baseline_start"]:
            reference = result["frozen_yield_references_kg_ha"].get(crop)
            expect(reference is not None and math.isfinite(reference) and reference > 0, context,
                   f"missing positive frozen reference for {crop}")
            ratio = grain / reference
            relatives.append(ratio)
            failures += int(row["sow_failed"] or not row["thermal_feasible"] or ratio < .5)

        soil = row["soil"]
        expect((soil["year"], soil["crop"]) == (year, crop), context, "soil season differs")
        loss = soil["erosion_mg_ha"]
        expect(math.isfinite(loss) and loss >= 0, context, "invalid erosion")
        if i == 0:
            initial_soc = prior_stock = soil["soc_start_mg_c_ha"]
        stock = math.fsum([prior_stock, soil["retained_input_mg_c_ha"], -soil["eroded_c_mg_ha"],
                           -soil["mineralization_mg_c_ha"]])
        cumulative_loss += loss
        within = cumulative_loss < profile_mass
        checks.compare(soil, {"soc_start_mg_c_ha": prior_stock, "soc_end_mg_c_ha": stock,
                              "cumulative_erosion_mg_ha": cumulative_loss, "within_fixed_profile_domain": within,
                              "erosion_ratio": loss / tolerance if tolerance is not None else None}, context)
        losses.append(loss)
        prior_stock = stock
        if i == 29 and within:
            delta_30 = stock - initial_soc
    n = len(money)
    expect(n == end - start + 1, where, f"incomplete annual series ({n})")
    count = None if tolerance is None else sum(x > tolerance for x in losses)
    within = cumulative_loss < profile_mass
    soil = {"years": n, "initial_soc_mg_c_ha": initial_soc, "delta_soc_30_mg_c_ha": delta_30,
            "delta_soc_mg_c_ha": prior_stock - initial_soc if within else None, "within_fixed_profile_domain": within,
            "violation_count": count, "max_erosion_ratio": max(losses) / tolerance if tolerance is not None else None,
            "erosion_constraint": "unknown" if count is None else ("fail" if count else "pass"),
            "cumulative_erosion_mg_ha": cumulative_loss, "mean_erosion_mg_ha_year": cumulative_loss / n}
    climate = climate_stats(relatives, failures, cfg["tail_weight"])
    published = plan["by_initialization"][mode]
    checks.compare(published["soil"][scenario], soil, where)
    climate_summary = published["climate"]["baseline"] if scenario == "historical" else published["climate"]["models"][scenario]
    checks.compare(climate_summary, climate, where)
    return Summary(math.fsum(money) / n, math.fsum(irrigation) / n, soil, climate)


def control_key(plan):
    p = plan["plan"]
    return (tuple(p["cycle"]), p["phase"], p["sowing"], p["cover"], p["tillage"])


def verify(directory):
    result = json.loads((directory / "results.json").read_bytes())
    cfg = result["settings"]
    plans = {p["id"]: p for p in result["plans"]}
    modes = cfg["initializations"]
    models = result["models"]
    expect(len(plans) == len(result["plans"]) and len(plans) > 0, directory, "empty or duplicated candidate IDs")
    expect(models and len(set(models)) == len(models), directory, "missing or repeated future members")
    expect(modes and len(set(modes)) == len(modes), directory, "missing or repeated initializations")
    scenarios = ["historical", *models]
    expected_groups = {(p, s, m) for p in plans for s in scenarios for m in modes}
    seen = {}
    checks = Checks()
    with gzip.open(directory / "season-ledger.jsonl.gz", "rb") as stream:
        for key, records in groupby(map(json.loads, stream), lambda r: (r["plan"], r["forcing"], r["initialization"])):
            expect(key in expected_groups and key not in seen, key, "unexpected or repeated annual series")
            seen[key] = read_series(records, key, plans[key[0]], result, checks)
    expect(seen.keys() == expected_groups, directory, f"missing series {sorted(expected_groups - seen.keys())[:3]}")

    controls = {}
    for plan in plans.values():
        if plan["plan"]["alpha"] == 1:
            k = control_key(plan)
            expect(k not in controls, plan["id"], "multiple rainfed controls for a phase and management")
            controls[k] = plan["id"]
    metric_values = {}
    for pid, plan in plans.items():
        reference = controls.get(control_key(plan))
        expect(reference is not None, pid, "missing rainfed plan with matching rotation phase and management")
        by_mode = []
        for mode in modes:
            water, future_scores = {}, []
            published = plan["by_initialization"][mode]
            future_guard_failures = 0
            for scenario in scenarios:
                s = seen[pid, scenario, mode]
                control = seen[reference, scenario, mode]
                delta = s.annual_margin - control.annual_margin
                roi = delta / s.annual_water if s.annual_water else None
                water[scenario] = {"margin_usd_ha_year": s.annual_margin, "water_m3_ha_year": s.annual_water,
                                   "extra_margin_usd_ha_year": delta, "water_roi_usd_m3": roi}
                reported = published["water"] if scenario == "historical" else published["future_water"][scenario]
                checks.compare(reported, water[scenario], f"{pid}/{scenario}/{mode}")
                if scenario != "historical":
                    future_scores.append(s.climate["score"])
                    future_guard_failures += s.climate["failure_rate"] > cfg["failure_limit"]
            hist = seen[pid, "historical", mode]
            q25 = quantile(future_scores, .25)
            median = quantile(future_scores, .5)
            bad_share = future_guard_failures / len(models)
            j = min(hist.climate["score"], q25)
            checks.compare(published["climate"], {"j_clim": j, "future_q25": q25, "future_median": median,
                           "climate_sensitivity": median - hist.climate["score"], "model_failure_fraction": bad_share,
                           "guard_pass": hist.climate["failure_rate"] <= cfg["failure_limit"] and bad_share <= cfg["failed_model_share_limit"]},
                           f"{pid}/{mode}")
            by_mode.append({**water["historical"], "j_clim": j, "delta_soc_30_mg_c_ha": hist.soil["delta_soc_30_mg_c_ha"],
                           "historical_erosion_violations": hist.soil["violation_count"],
                           "historical_max_a_over_t": hist.soil["max_erosion_ratio"]})
        lower = ("margin_usd_ha_year", "water_roi_usd_m3", "delta_soc_30_mg_c_ha", "j_clim")
        upper = ("water_m3_ha_year", "historical_erosion_violations", "historical_max_a_over_t")
        reconstructed = {name: nullable_extreme([m[name] for m in by_mode], pick)
                         for keys, pick in ((lower, min), (upper, max)) for name in keys}
        metric_values[pid] = reconstructed
        checks.compare(plan, reconstructed, pid)
    for pid, plan in plans.items():
        checks.compare(plan, {"rainfed_j_clim": metric_values[controls[control_key(plan)]]["j_clim"]}, pid)
    return {"status": "passed", "plans": len(plans), "models": models, "initializations": modes,
            "series_checked": len(seen), "annual_records": sum(s.soil["years"] for s in seen.values()),
            "comparisons": checks.count, "nulls_verified": checks.nulls, "max_absolute_difference_by_field": checks.max_abs_error}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", nargs="?", type=Path, default=Path(__file__).resolve().parents[1] / "results")
    args = p.parse_args()
    try:
        print(json.dumps(verify(args.directory), indent=2))
    except (OSError, KeyError, TypeError, ValueError, EOFError) as e:
        print(f"Score check failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
