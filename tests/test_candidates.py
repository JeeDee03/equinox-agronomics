import json
import unittest
from pathlib import Path

from fieldshift import candidates, suitability

ROOT = Path(__file__).resolve().parents[1]


def normals(tavg, tmin, annual):
    return {"tavg_c": tavg, "tmin_c": tmin, "precip_mm": [annual / 12] * 12, "annual_precip_mm": annual}


IOWA = normals([-5.3, -2.8, 3.9, 10.3, 16.6, 22.3, 24.9, 23.9, 19.7, 11.9, 4.1, -2.8],
               [-9.9, -8.2, -2.2, 3.7, 10.3, 16.5, 19.1, 17.8, 13.1, 5.7, -1.1, -7.1], 800)
TROPICAL = normals([26] * 12, [21] * 12, 1500)
DRY = normals([-5.3, -2.8, 3.9, 10.3, 16.6, 22.3, 24.9, 23.9, 19.7, 11.9, 4.1, -2.8],
              [-9.9, -8.2, -2.2, 3.7, 10.3, 16.5, 19.1, 17.8, 13.1, 5.7, -1.1, -7.1], 330)


class SuitabilityTests(unittest.TestCase):
    def test_trapezoid(self):
        self.assertEqual(suitability.trapezoid(5, 10, 18, 33, 47), 0)
        self.assertEqual(suitability.trapezoid(20, 10, 18, 33, 47), 1)
        self.assertAlmostEqual(suitability.trapezoid(14, 10, 18, 33, 47), .5)

    def test_corn_belt_grows_every_catalogue_crop(self):
        pool = {r["crop"]: r for r in suitability.local_pool(IOWA)}
        self.assertTrue(all(r["status"] != "unsuitable" for r in pool.values()))
        self.assertEqual(pool["maize"]["best_start_month"], 6)

    def test_winter_wheat_needs_a_cold_month(self):
        r = suitability.evaluate("winter_wheat", TROPICAL)
        self.assertEqual(r["status"], "unsuitable")
        self.assertIn("No cold month for vernalization", r["reasons"])

    def test_cold_winter_is_a_flag_not_an_exclusion(self):
        cold = normals(IOWA["tavg_c"], [t - 10 if i in (0, 1, 11) else t for i, t in enumerate(IOWA["tmin_c"])], 800)
        r = suitability.evaluate("winter_wheat", cold)
        self.assertNotEqual(r["status"], "unsuitable")
        self.assertTrue(any("Winterkill risk" in x for x in r["reasons"]))

    def test_rainfall_and_irrigation(self):
        self.assertEqual(suitability.evaluate("soybean", DRY)["status"], "unsuitable")
        self.assertNotEqual(suitability.evaluate("soybean", DRY, irrigation=True)["status"], "unsuitable")

    def test_ph_flags(self):
        r = suitability.evaluate("oats", IOWA, soil_ph=7.6)
        self.assertEqual(r["status"], "marginal")
        self.assertTrue(any("pH" in x for x in r["reasons"]))


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.answers = json.loads((ROOT / "sites/harrison-pilot-answers.json").read_text())
        cls.result = candidates.build(cls.answers, IOWA, {"A": 6.2, "B": 7.6})
        cls.by = {("-".join(c["cycle"]), c["cover"], c["strategy"]): c for c in cls.result["candidates"]}

    def test_pilot_strategies_cover_the_hand_panel(self):
        eligible = {("-".join(c["cycle"]), c["cover"]) for c in self.result["candidates"] if c["eligible"]}
        for key in [("maize-maize-soybean", "none"), ("maize-maize-soybean", "postharvest_rye"),
                    ("maize-maize-soybean", "early_rye"), ("maize-maize-soybean", "early_rye_green"),
                    ("soybean-winter_wheat", "none"), ("maize-sorghum-soybean", "none"),
                    ("alfalfa-alfalfa-maize-oats", "none"), ("maize-soybean", "none"), ("maize", "none")]:
            self.assertIn(key, eligible)

    def test_invalid_rotations_fail_the_agronomic_filter(self):
        bad = self.by[("maize-soybean-sunflower", "none", "drought_hedge")]
        self.assertFalse(bad["eligible"])
        self.assertEqual(bad["filters"]["agronomic"]["outcome"], "fail")

    def test_unknown_answers_flag_and_no_answers_fail(self):
        wheat = self.by[("soybean-winter_wheat", "none", "legume_small_grain")]
        self.assertEqual(wheat["filters"]["market"]["outcome"], "flag")
        answers = {**self.answers, "markets": {"winter_wheat": False}, "forage_outlet": False,
                   "equipment": {"interseeding": False}}
        result = candidates.build(answers, IOWA, {"A": 6.2})
        by = {("-".join(c["cycle"]), c["cover"]): c for c in result["candidates"]}
        self.assertFalse(by[("soybean-winter_wheat", "none")]["eligible"])
        self.assertFalse(by[("alfalfa-alfalfa-maize-oats", "none")]["eligible"])
        self.assertFalse(by[("maize-maize-soybean", "early_rye")]["eligible"])
        self.assertTrue(by[("maize-maize-soybean", "postharvest_rye")]["eligible"])

    def test_change_appetite_limits_strategies(self):
        small = candidates.build({**self.answers, "change_appetite": "small"}, IOWA, {"A": 6.2})
        self.assertFalse({c["change"] for c in small["candidates"]} & {"moderate", "large"})

    def test_irrigation_access_adds_an_irrigated_variant(self):
        wet = candidates.build({**self.answers, "irrigation_access": "yes"}, IOWA, {"A": 6.2})
        self.assertTrue(any(c["irrigation_alpha"] < 1 for c in wet["candidates"]))
        self.assertFalse(any(c["irrigation_alpha"] < 1 for c in self.result["candidates"]))

    def test_management_panel_feeds_the_engine(self):
        panel = candidates.management_panel(self.result)
        self.assertIn(["early_rye_green", "no_till", 1.0], panel["pilot_management"]["maize-maize-soybean"])
        self.assertIn(["soybean", "winter_wheat"], panel["cycles"])


class FixtureTests(unittest.TestCase):
    def test_browser_fixture_is_current(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools"))
        from rotation_library_fixture import FIXTURE, build
        self.assertEqual(json.loads(FIXTURE.read_text()), json.loads(json.dumps(build())),
                         "Run python tools/rotation_library_fixture.py and the JS test")


if __name__ == "__main__":
    unittest.main()
