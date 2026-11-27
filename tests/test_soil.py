import json
import unittest

from fieldshift.soil import DATA, HALVES, erosion_gate, evaluate_soil, load_site, ls_factor


def crop_year(year, biomass=14000, grain=7000):
    return {"year": year, "crop": "maize", "yield_dry_kg_ha": grain, "biomass_dry_kg_ha": biomass,
            "cover_biomass_kg_ha": 0, "planting_date": f"{year}-05-05",
            "half_months": [{"month": m, "half": h, "cash_cover_fraction": .6 if 5 <= m <= 9 else 0,
                             "rye_cover_fraction": 0., "residue_cover_fraction": .80,
                             "theta_0_30": .25, "temp_c": 12., "precip_mm": 25.}
                            for m, h in HALVES]}


class SoilTests(unittest.TestCase):
    def test_survey_and_harrison_climate(self):
        site = load_site()
        self.assertEqual((site["component_key"], site["slope_pct"], site["slope_length_m"]),
                         ("28642384", 25, 37))
        self.assertAlmostEqual(sum(site["monthly_r_si"]), site["annual_r_si"], places=2)
        self.assertAlmostEqual(site["topsoil_mass_mg_ha"], 3900.0)
        self.assertAlmostEqual(site["topsoil_om_mg_ha"] * .58, (2304*.027 + 1596*.007) * .58)

    def test_pilot_geometry_without_blending_sites(self):
        pilots = json.loads((DATA / "neighbouring-pilots.json").read_text())
        for key in ("A", "B"):
            p = pilots[key]
            self.assertAlmostEqual(ls_factor(p["slope_pct"], p["slope_length_m"]), p["ls_reported"], delta=.03)
            self.assertAlmostEqual(p["om_pct"] * p["bd_g_cm3"] * .58 * 30,
                                   p["reported_soc_mg_c_ha"], delta=.2)
        early = pilots["scenarios"][0]
        self.assertLess(early["B_mean_erosion"] / pilots["B"]["t_mg_ha_yr"], 1)
        self.assertGreater(early["B_violations"], 0)

    def test_single_exceedance_fails_even_when_mean_below_t(self):
        result = erosion_gate([8.] * 29 + [20.], 10.)
        self.assertEqual(result["erosion_constraint"], "fail")
        self.assertEqual(result["violation_count"], 1)
        self.assertEqual(erosion_gate([0.], None)["erosion_constraint"], "unknown")
        self.assertEqual(erosion_gate([10.], 10.)["erosion_constraint"], "pass")

    def test_carbon_budget_and_exact_horizon(self):
        runs = [crop_year(y) for y in range(1994, 2026)]
        summary = evaluate_soil(runs)
        start = summary["initial_soc_mg_c_ha"]
        expected = start
        for a in summary["annual"]:
            expected += a["retained_input_mg_c_ha"] - a["eroded_c_mg_ha"] - a["mineralization_mg_c_ha"]
            self.assertAlmostEqual(a["soc_end_mg_c_ha"], expected, places=9)
        self.assertAlmostEqual(summary["delta_soc_30_mg_c_ha"], summary["annual"][29]["soc_end_mg_c_ha"] - start)
        self.assertIsNone(evaluate_soil(runs[:29])["delta_soc_30_mg_c_ha"])
        self.assertLess(summary["max_carbon_residual_mg_ha"], 1e-10)
        with self.assertRaisesRegex(ValueError, "unique years"):
            evaluate_soil([runs[0], runs[0]])

    def test_fallow_reference_and_dry_final_state(self):
        row = crop_year(2000, 0, 0)
        for h in row["half_months"]:
            h.update(cash_cover_fraction=0, residue_cover_fraction=0, theta_0_30=0)
        annual = evaluate_soil([row])["annual"][0]
        self.assertAlmostEqual(annual["weighted_cover_factor"], 1)
        self.assertEqual(annual["mineralization_mg_c_ha"], 0)
        self.assertEqual(annual["retained_input_mg_c_ha"], 0)
        summary = evaluate_soil([row], r_scale=0)
        self.assertEqual(summary["annual"][0]["erosion_mg_ha"], 0)
        self.assertEqual(summary["delta_soc_mg_c_ha"], 0)
        self.assertEqual(summary["erosion_constraint"], "pass")

    def test_rye_and_surface_mulch_are_distinct(self):
        row = crop_year(2008)
        row["cover_biomass_kg_ha"] = 1200.
        for v in row["half_months"]:
            v["rye_cover_fraction"] = .35
        base = evaluate_soil([crop_year(2008)])["annual"][0]
        rye = evaluate_soil([row])["annual"][0]
        self.assertLess(rye["erosion_mg_ha"], base["erosion_mg_ha"])
        self.assertAlmostEqual(rye["aboveground_c_input_mg_ha"] - base["aboveground_c_input_mg_ha"], 1.2*.45)
        self.assertAlmostEqual(rye["root_c_input_mg_ha"] - base["root_c_input_mg_ha"], 1.2/3.667*.45*1.31*.7)
        self.assertEqual(rye["soc_start_mg_c_ha"], base["soc_start_mg_c_ha"])

    def test_erosivity_density_scaled_to_shared_water_and_domain(self):
        row = crop_year(2020)
        first = evaluate_soil([row], erosivity_mode="density_times_precipitation")
        for v in row["half_months"]:
            v["precip_mm"] *= 2
        second = evaluate_soil([row], erosivity_mode="density_times_precipitation")
        self.assertAlmostEqual(second["mean_erosion_mg_ha_year"], 2*first["mean_erosion_mg_ha_year"])
        summary = evaluate_soil([crop_year(y) for y in range(1981, 2011)], r_scale=500)
        self.assertFalse(summary["within_fixed_profile_domain"])
        self.assertIsNone(summary["delta_soc_30_mg_c_ha"])

    def test_autumn_wheat_uses_its_own_canopy_height(self):
        row = crop_year(2024)
        autumn = row["half_months"][19]
        autumn["cash_cover_fraction"] = .5
        tall_crop_loss = evaluate_soil([row])["annual"][0]["erosion_mg_ha"]
        autumn["canopy_components"] = [{"crop":"winter_wheat", "planting_date":"2024-10-01",
                                        "cover_fraction":.5}]
        wheat_loss = evaluate_soil([row])["annual"][0]["erosion_mg_ha"]
        self.assertLess(wheat_loss, tall_crop_loss)
        autumn["canopy_components"][0]["cover_fraction"] = .6
        with self.assertRaisesRegex(ValueError, "sum"):
            evaluate_soil([row])

    def test_incomplete_bins_impossible_biomass_and_unknown_threshold(self):
        row = crop_year(2000)
        row["half_months"].pop(0)
        with self.assertRaisesRegex(ValueError, "24 half-months"):
            evaluate_soil([row])
        with self.assertRaisesRegex(ValueError, "exceed"):
            evaluate_soil([crop_year(2012, 1000, 2000)])
        site = {**load_site(), "t_mg_ha_yr": None}
        self.assertEqual(evaluate_soil([crop_year(2012)], site)["erosion_constraint"], "unknown")
