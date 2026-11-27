import unittest
import warnings

from fieldshift.engine import DailyEngine, load_observed_weather
from fieldshift.soil import evaluate_soil


class ForageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = DailyEngine(load_observed_weather())
        state = "wet"
        cls.rows = []
        cls.states = []
        # 2020 exercises same-day emergence, which formerly produced an
        # invalid logarithm when the native fallow CC0 seed was zero.
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            for year, crop in [(2020, "alfalfa"), (2021, "alfalfa"), (2022, "oats"), (2023, "maize")]:
                row, state = cls.engine.run_year(year, crop, state, trace=True, cover="postharvest_rye")
                cls.rows.append(row)
                cls.states.append(state)

    def test_multiple_hay_cuts_and_post_cut_canopy_regrowth(self):
        for row in self.rows[:2]:
            cuts = row["harvest_events"]
            self.assertGreaterEqual(len(cuts), 2)
            self.assertAlmostEqual(sum(c["hay_dry_kg_ha"] for c in cuts), row["yield_dry_kg_ha"])
            self.assertAlmostEqual(row["cash_residue_returned_kg_ha"] + row["yield_dry_kg_ha"],
                                   row["biomass_dry_kg_ha"])
            day_index = {d["date"]: i for i, d in enumerate(row["daily"])}
            for cut in cuts:
                i = day_index[cut["date"]]
                daily = row["daily"]
                self.assertLess(daily[i]["cash_cover_fraction"], daily[i - 1]["cash_cover_fraction"])
                self.assertGreater(max(v["cash_cover_fraction"] for v in daily[i + 1:i + 20]),
                                   daily[i]["cash_cover_fraction"])
            self.assertEqual(row["cover_seed_events"], 0)
        self.assertTrue(self.rows[0]["establishment_this_year"])
        self.assertFalse(self.rows[1]["establishment_this_year"])

    def test_stand_roots_carried_and_terminated_once(self):
        first, second, oats, maize = self.rows
        self.assertEqual(first["end_live_root_c_0_30_mg_ha"], second["initial_live_root_c_0_30_mg_ha"])
        for row in (first, second):
            self.assertAlmostEqual(row["initial_live_root_c_0_30_mg_ha"] + row["perennial_root_growth_c_0_30_mg_ha"]
                                   - row["perennial_root_turnover_c_0_30_mg_ha"], row["end_live_root_c_0_30_mg_ha"])
            soil = evaluate_soil([row])
            self.assertEqual(soil["annual"][0]["root_c_input_mg_ha"], row["perennial_root_turnover_c_0_30_mg_ha"])
        self.assertEqual(oats["terminated_perennial_root_c_0_30_mg_ha"], second["end_live_root_c_0_30_mg_ha"])
        self.assertNotIn("alfalfa_stand", self.states[2])
        self.assertNotIn("terminated_perennial_root_c_0_30_mg_ha", maize)
        independent = dict(oats, terminated_perennial_root_c_0_30_mg_ha=0)
        c_input = lambda r: evaluate_soil([r])["annual"][0]["root_c_input_mg_ha"]
        self.assertAlmostEqual(c_input(oats) - c_input(independent), oats["terminated_perennial_root_c_0_30_mg_ha"])

    def test_oats_maturity_and_water_transitions(self):
        oats = self.rows[2]
        self.assertTrue(oats["thermal_feasible"])
        self.assertGreater(oats["yield_dry_kg_ha"], 0)
        self.assertLess(oats["yield_dry_kg_ha"], oats["biomass_dry_kg_ha"])
        self.assertEqual(oats["cover_seed_events"], 1)
        for a, b in zip(self.rows, self.rows[1:]):
            self.assertAlmostEqual(a["end_water_storage_mm"], b["initial_water_storage_mm"])
        for row in self.rows:
            self.assertLess(row["max_daily_balance_error_mm"], 1e-6)
            self.assertLess(abs(row["water_balance_error_mm"]), 1e-5)
            self.assertEqual(len(row["half_months"]), 24)
        self.assertLess(evaluate_soil(self.rows)["max_carbon_residual_mg_ha"], 1e-8)
