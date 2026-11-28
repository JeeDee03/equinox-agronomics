import unittest

from fieldshift.site import load_site_file
from fieldshift.soil import load_site, ls_factor


class SiteFiles(unittest.TestCase):
    def test_reference_point_matches_submission(self):
        field = load_site_file("sites/loess-hills-reference.json")
        site = load_site(field, field["segments"][0])
        self.assertEqual((site["slope_pct"], site["slope_length_m"], site["p_factor"]), (25.0, 37.0, 1.0))
        self.assertAlmostEqual(site["topsoil_om_mg_ha"] * 0.58, 42.56, places=2)

    def test_pilot_segments_reproduce_soil_strategy_inputs(self):
        field = load_site_file("sites/harrison-pilot.json")
        self.assertAlmostEqual(sum(s["area_share"] for s in field["segments"]), 1.0)
        expected = {"A": (2.22, 0.5, 69.5, 0.0421), "B": (5.19, 0.8, 47.4, 0.0566)}
        for seg in field["segments"]:
            site = load_site(field, seg)
            ls, p, soc, k = expected[seg["id"]]
            self.assertAlmostEqual(ls_factor(site["slope_pct"], site["slope_length_m"]), ls, places=2)
            self.assertEqual(site["p_factor"], p)
            self.assertAlmostEqual(site["topsoil_om_mg_ha"] * 0.58, soc, places=1)
            self.assertAlmostEqual(site["k_si"], k, places=4)
            self.assertAlmostEqual(site["t_mg_ha_yr"], 11.2085, places=3)

    def test_decay_rate_comes_from_the_field(self):
        ref = load_site_file("sites/loess-hills-reference.json")
        self.assertEqual(load_site(ref, ref["segments"][0])["k_ref"], 0.04)
        pilot = load_site_file("sites/harrison-pilot.json")
        for seg in pilot["segments"]:
            self.assertEqual(load_site(pilot, seg)["k_ref"], pilot["soil_calibration"]["k_ref"])

    def test_pilot_reference_is_observed_rotation(self):
        ref = load_site_file("sites/harrison-pilot.json")["reference_management"]
        self.assertTrue(ref["observed"])
        self.assertEqual(ref["cycle"], ["maize", "maize", "soybean"])
        self.assertEqual(ref["tillage"], "no_till")


if __name__ == "__main__":
    unittest.main()
