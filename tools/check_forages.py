"""Run the fixed-site forage/soil continuity check and a statewide yield comparison."""
import json
from math import sqrt
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.engine import DailyEngine, load_observed_weather
from fieldshift.soil import evaluate_soil


def main():
    engine = DailyEngine(load_observed_weather())
    rotation = ["alfalfa", "alfalfa", "oats", "maize"]
    rows = []
    state = engine.initial_state(1996)
    for i, year in enumerate(range(1996, 2026)):
        row, state = engine.run_year(year, rotation[i % 4], state, irrigation_alpha=.65)
        rows.append(row)
    soil = evaluate_soil(rows)
    # State averages held outside parameter selection. No assumption about the
    # unknown stand age, weather, or management on the sampled Iowa farms.
    survey = {2023: (80, 3.2), 2024: (82, 3.8), 2025: (92, 4.2)}
    hay_state = engine.initial_state(2022)
    _, hay_state = engine.run_year(2022, "alfalfa", hay_state)
    lb_per_kg = 1 / .45359237
    hectares_per_acre = .40468564224
    checks = []
    for year, (oat_survey, hay_survey) in survey.items():
        oat, _ = engine.run_year(year, "oats", engine.initial_state(year))
        hay, hay_state = engine.run_year(year, "alfalfa", hay_state)
        oat_bu = oat["yield_dry_kg_ha"] * lb_per_kg * hectares_per_acre / (32 * .865)
        hay_ton = hay["yield_dry_kg_ha"] * lb_per_kg * hectares_per_acre / (2000 * .87)
        checks.append({"year": year, "oats_bu_ac_model": oat_bu, "oats_bu_ac_state": oat_survey,
                       "alfalfa_short_ton_ac_model": hay_ton, "alfalfa_short_ton_ac_state": hay_survey,
                       "hay_cuts": len(hay["harvest_events"])})
    def rmse(prefix):
        return sqrt(sum((c[prefix + "_model"] - c[prefix + "_state"])**2 for c in checks) / len(checks))

    report = {
        "statewide_benchmark_source": "https://release.nass.usda.gov/reports/cropan26.pdf",
        "conversion_source": "https://www.usda.gov/sites/default/files/documents/USDA-Methods-Report-Chapter-3.pdf",
        "comparison_scope": "Rainfed reference point vs. Iowa state yields; out-of-scale plausibility check. "
        "Each oats crop follows common maize/soybean prehistory. Alfalfa stand established in 2022. "
        "State crop statistics cover many cultivars, stands, soils, and management systems.",
        "dry_mass_fractions": {"oats": .865, "alfalfa_hay": .87},
        "comparison": checks, "oats_rmse_bu_ac": rmse("oats_bu_ac"),
        "alfalfa_rmse_short_ton_ac": rmse("alfalfa_short_ton_ac"),
        "latest_observed_state_only_2026": {"oats_bu_ac": 100, "alfalfa_short_ton_ac": 4.3,
            "source": "https://www.nass.usda.gov/Quick_Stats/Ag_Overview/stateOverview.php?state=Iowa&year=2026",
            "coverage": "The 2026 weather forcing is incomplete. No 2026 model/survey pair is scored."},
        "continuous_rotation_check": {
            "period": [1996, 2025], "rotation": rotation, "irrigation_alpha": .65,
            "soil": {k: soil[k] for k in ["years", "delta_soc_30_mg_c_ha", "erosion_constraint",
                "violation_count", "max_erosion_ratio", "max_carbon_residual_mg_ha"]},
            "max_daily_water_balance_error_mm": max(r["max_daily_balance_error_mm"] for r in rows),
            "max_annual_water_balance_error_mm": max(abs(r["water_balance_error_mm"]) for r in rows),
            "max_interyear_water_gap_mm": max(abs(a["end_water_storage_mm"]-b["initial_water_storage_mm"])
                                              for a, b in zip(rows, rows[1:])),
            "alfalfa_cut_counts": [len(r["harvest_events"]) for r in rows if r["crop"] == "alfalfa"],
        }}
    path = ROOT / "data/validation/forage-pilot.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path.name}")


if __name__ == "__main__":
    main()
