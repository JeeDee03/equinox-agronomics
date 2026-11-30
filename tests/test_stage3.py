import unittest

import numpy as np

from fieldshift import nitrogen
from fieldshift import site as site_module


class NitrogenTests(unittest.TestCase):
    def test_fertilizer_follows_predecessor(self):
        self.assertAlmostEqual(nitrogen.fertilizer_n("maize", "soybean"), 153.6)
        self.assertAlmostEqual(nitrogen.fertilizer_n("maize", "maize"), 201.8)
        self.assertEqual(nitrogen.fertilizer_n("maize", "alfalfa"), 0.0)
        self.assertEqual(nitrogen.fertilizer_n("soybean", "maize"), 0.0)

    def test_harvested_n_scales_with_yield(self):
        # 200 bu/acre maize at 0.67 lb N/bu is about 150 kg N/ha.
        dry = 200 * 56 * 0.845 * 0.45359237 * 2.4710538
        self.assertAlmostEqual(nitrogen.harvested_n("maize", dry), 200 * 0.67 * 0.45359237 * 2.4710538, delta=1.0)

    def test_inrs_practices_combine_multiplicatively(self):
        self.assertAlmostEqual(nitrogen.concentration_factor(("maize", "soybean"), "none"), 1.0)
        self.assertAlmostEqual(nitrogen.concentration_factor(("maize", "soybean"), "early_rye"), 0.69)
        cycle = ("alfalfa", "alfalfa", "maize", "oats")
        self.assertTrue(nitrogen.is_extended_rotation(cycle))
        self.assertAlmostEqual(nitrogen.concentration_factor(cycle, "postharvest_rye"), 0.69 * 0.58)

    def test_summary_and_index(self):
        seasons = [{"crop": "maize", "previous_crop": "soybean", "adjusted_yield_dry_kg_ha": 11000, "drainage_mm": 80},
                   {"crop": "soybean", "previous_crop": "maize", "adjusted_yield_dry_kg_ha": 3500, "drainage_mm": 40}]
        ref = nitrogen.summarize(seasons, ("maize", "soybean"), "none")
        rye = nitrogen.summarize(seasons, ("maize", "soybean"), "early_rye")
        self.assertAlmostEqual(ref["fertilizer_kg_n_ha_year"], 153.6 / 2)
        self.assertAlmostEqual(nitrogen.relative_index(rye, ref), 0.69)
        wheat = nitrogen.summarize([{"crop": "winter_wheat", "adjusted_yield_dry_kg_ha": 3000, "drainage_mm": 60}],
                                   ("soybean", "winter_wheat"), "none")
        self.assertTrue(wheat["evidence"].startswith("approximate"))


class WaterPhysicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        site_module.select("sites/harrison-pilot.json", "A")
        from fieldshift import engine
        cls.engine = engine

    def test_curve_number_uses_residue_condition(self):
        cn = self.engine.curve_number
        self.assertEqual(cn(False, "maize", 0.0), 86)
        self.assertEqual(cn(False, "maize", 0.10), 85)
        self.assertEqual(cn(False, "maize", 0.60), 83)
        self.assertEqual(cn(True, "maize", 0.10), 78)
        self.assertEqual(cn(True, "maize", 0.60), 75)
        self.assertEqual(cn(True, "winter_wheat", 0.60), 73)
        self.assertEqual(cn(True, "alfalfa", 0.0), 72)

    def test_field_capacity_start_fills_every_horizon(self):
        # The engine binds its profile at import; check against a four-horizon
        # profile (pilot A) whatever site was imported first.
        from unittest import mock
        four = {**self.engine.PROFILE, "horizons": [{}] * 4}
        with mock.patch.object(self.engine, "PROFILE", four):
            init = self.engine._full_profile_fc()
        self.assertEqual(list(init.depth_layer), [1, 2, 3, 4])  # a fixed [1,2,3] left the fourth empty
        self.assertEqual(list(init.value), ["FC"] * 4)

    def test_redistribution_conserves_water_and_respects_limits(self):
        dz = np.array([.1, .1, .1, .1])
        wp = np.full(4, .12)
        fc = np.full(4, .30)
        th = np.array([.30, .12, .12, .29])
        out, moved = self.engine.redistribute(th, wp, fc, dz)
        self.assertAlmostEqual(float(np.dot(out, dz)), float(np.dot(th, dz)), places=12)
        self.assertTrue(moved > 0)
        self.assertTrue(np.all(out >= wp - 1e-12) and np.all(out <= fc + 1e-12))
        # Never reverses a gradient between a pair.
        self.assertLessEqual(out[2], out[3] + 1e-12)


class RelativeGuardTests(unittest.TestCase):
    def _rows(self, yields):
        return [{"year": 2000 + i, "crop": "maize", "adjusted_yield_dry_kg_ha": y, "yield_dry_kg_ha": y,
                 "sow_failed": False, "thermal_feasible": True} for i, y in enumerate(yields)]

    def test_guard_relative_to_reference(self):
        from fieldshift.climate import score_climate
        ref = {"maize": 10000}
        hist = self._rows([10000] * 17 + [2000] * 3)          # 15% failures
        fut = {"m1": self._rows([10000] * 4)}
        absolute = score_climate(hist, fut, ref)
        self.assertFalse(absolute["guard_pass"])
        relative = score_climate(hist, fut, ref, reference_failure={"historical": 0.15, "m1": 0.0})
        self.assertTrue(relative["guard_pass"])
        self.assertFalse(relative["guard_pass_absolute"])
        self.assertAlmostEqual(relative["failure_limits"]["historical"], 0.20)
        riskier = score_climate(self._rows([10000] * 14 + [2000] * 6), fut, ref,
                                reference_failure={"historical": 0.15, "m1": 0.0})
        self.assertFalse(riskier["guard_pass"])            # 30% > 15% + 5%


if __name__ == "__main__":
    unittest.main()
