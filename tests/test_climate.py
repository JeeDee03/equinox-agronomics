"""Regressions for shared climate scores, daily forcings and diagnostic grain modifiers."""

import unittest
import numpy as np
import pandas as pd

from fieldshift.climate import (
    apply_yield_modifiers,
    decorate_weather,
    freeze_yield_modifiers,
    load_future,
    lower_cvar,
    observed_co2,
    reference_yields,
    score_climate,
    score_run,
    season_risks,
)


def season(year, yield_kg=100, previous="soybean", crop="maize"):
    return {
        "year": year,
        "crop": crop,
        "previous_crop": previous,
        "yield_dry_kg_ha": yield_kg,
        "biomass_dry_kg_ha": 300.0,
        "thermal_feasible": True,
        "sow_failed": False,
    }


class ClimateTests(unittest.TestCase):
    def test_fractional_tail(self):
        self.assertAlmostEqual(lower_cvar(range(1, 32)), (1 + 2 + 3 + 0.1 * 4) / 3.1)
        self.assertEqual(lower_cvar([12, 7], 0.1), 7)

    def test_single_baseline_denominator_and_fixed_model_guard(self):
        history = [season(2001), season(2002)]
        self.assertEqual(reference_yields(history), {"maize": 100})
        altered = [dict(season(2040, 90), adjusted_yield_dry_kg_ha=80)]
        failed = [dict(season(2040), thermal_feasible=False)]
        futures = {m: altered for m in ("a", "b", "c")}
        futures["d"] = failed
        score = score_climate(history, futures, {"maize": 100})
        self.assertAlmostEqual(score["future_q25"], 0.8)
        self.assertAlmostEqual(score["j_clim"], 0.8)
        self.assertEqual(score["model_failure_fraction"], 0.25)
        self.assertTrue(score["guard_pass"])
        futures["c"] = failed
        self.assertFalse(score_climate(history, futures, {"maize": 100})["guard_pass"])
        with self.assertRaises(ValueError):
            score_run(history + history, {"maize": 100})
        with self.assertRaises(ValueError):
            score_climate(history, {"a": altered, "b": [season(2041)]}, {"maize": 100})

    def test_exposure_counts_and_missing_are_distinct(self):
        weather = pd.DataFrame(
            {
                "date": pd.date_range("2040-04-01", "2040-04-07"),
                "tmin_c": 18.0,
                "tmax_c": [35, 36, 37, 36, 35, 34, 33],
                "precip_mm": [0, 0, 2, 0, 0, 0, 4],
                "rh_percent": 65.0,
            }
        )
        row = {
            **season(2040),
            "planting_date": "2040-04-01",
            "harvest_date": "2040-04-07",
            "flowering_date": "2040-04-02",
            "grain_fill_start_date": "2040-04-04",
            "native_termination_date": "2040-04-06",
        }
        result = season_risks(row, decorate_weather(weather))
        self.assertEqual(result["growing_season_dry_spell_days"], 3)
        self.assertEqual(result["flowering_heat_days_above_35c"], 2)
        self.assertEqual(result["grain_fill_heat_degree_days_above_34c"], 3)
        missing = season_risks(dict(row, grain_fill_start_date=None), weather)
        self.assertIsNone(missing["grain_fill_heat_degree_days_above_34c"])

    def test_winter_crop_spans_both_calendar_years(self):
        dates = pd.date_range("2039-12-29", "2040-01-04")
        weather = pd.DataFrame(
            {
                "date": dates,
                "tmin_c": 0.0,
                "tmax_c": 5.0,
                "precip_mm": [0, 0, 0, 0, 2, 0, 0],
                "rh_percent": 85.0,
            }
        )
        row = {
            **season(2040, crop="winter_wheat"),
            "planting_date": "2039-12-29",
            "native_termination_date": "2040-01-04",
        }
        self.assertEqual(season_risks(row, weather)["growing_season_dry_spell_days"], 4)
        with self.assertRaises(ValueError):
            season_risks(row, weather[weather.date.dt.year == 2040])
        with self.assertRaises(ValueError):
            season_risks(dict(row, crop="maize"), weather)

    def test_frozen_biological_modifiers_normalize_by_predecessor(self):
        rows = [
            dict(season(2000 + i, previous=p), humid_hours_proxy=h)
            for i, (p, h) in enumerate(
                [("maize", 4), ("maize", 8), ("soybean", 1), ("soybean", 2)]
            )
        ]
        for row in rows:
            self.assertEqual(
                apply_yield_modifiers(row, {})["adjusted_yield_dry_kg_ha"], 100.0
            )
        frozen = freeze_yield_modifiers(
            rows, {"maize": {"humidity": {"slope": 0.02, "evidence": "Test fixture"}}}
        )
        for previous in ("maize", "soybean"):
            matched = [
                apply_yield_modifiers(r, frozen)
                for r in rows
                if r["previous_crop"] == previous
            ]
            self.assertAlmostEqual(
                np.mean([r["climate_grain_factor"] for r in matched]), 1.0
            )
            self.assertEqual(matched[0]["biomass_dry_kg_ha"], 300.0)
        with self.assertRaises(ValueError):
            apply_yield_modifiers(matched[0], frozen)
        with self.assertRaises(ValueError):
            apply_yield_modifiers(dict(rows[0], previous_crop="unknown"), frozen)

    def test_archive_calendar_solar_co2_and_radiation(self):
        frame = load_future(models=["gfdl_esm4"])["gfdl_esm4"].set_index("date")
        # Independently retrieved NCCS original is 73.79185 W/m² on this day.
        self.assertAlmostEqual(
            frame.loc["2040-01-01", "solar_mj_m2"], 73.79185 * 0.0864, places=3
        )
        self.assertEqual(len(frame.loc["2040"]), 366)
        self.assertTrue((frame.et0_mm >= 0).all())
        sample = frame.loc["2040-02-28":"2040-02-29"]
        self.assertAlmostEqual(sample.iloc[0].precip_mm, sample.iloc[1].precip_mm)
        self.assertEqual(frame.loc["2070-12-31", "co2_ppm"], 563.92)
        self.assertAlmostEqual(observed_co2()[2025], 427.35)
