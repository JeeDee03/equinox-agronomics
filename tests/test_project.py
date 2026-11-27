import json
import unittest
from dataclasses import replace
from fieldshift.plans import Plan, canonical, generate_cycles, rotation_issue, make_plans
from fieldshift.economics import paired_water, budget_season, ACRES_PER_HA, BUDGET
from fieldshift.assessment import pareto, economic_sensitivity, nonnull_max
from fieldshift.simulation import DATA


class ProjectTests(unittest.TestCase):
    def test_period_boundaries_and_phases(self):
        self.assertEqual(canonical(("maize","soybean","maize")),canonical(("maize","maize","soybean")))
        self.assertIsNotNone(rotation_issue(("soybean","maize","soybean")))
        self.assertIsNotNone(rotation_issue(("maize","soybean","maize","soybean")))
        self.assertEqual(len(generate_cycles()),40)

    def test_equipment_and_unobserved_equipment(self):
        cfg=json.loads((DATA.parent/"settings.json").read_text())
        cfg["equipment"]["irrigation"]=False
        plans,excluded=make_plans(cfg,("maize","soybean","sorghum","sunflower","winter_wheat","alfalfa","oats"))
        self.assertTrue(excluded)
        self.assertTrue(all(p.alpha==1.0 for p in plans))
        self.assertTrue(any(p.cover=="postharvest_rye" for p in plans))
        self.assertTrue(all(p.rainfed() in plans for p in plans))

    def test_sum_of_returns_over_sum_of_water(self):
        pairs=[{"year":2000+i,"crop":"maize","margin_usd_ha":m,"water_m3_ha":w} for i,(m,w) in enumerate(((24,3),(36,9),(10,0)))]
        rf=[dict(r,margin_usd_ha=10.,water_m3_ha=0.) for r in pairs]
        r=paired_water(pairs,rf)
        self.assertAlmostEqual(r["water_roi_usd_m3"],40/12)
        self.assertIsNone(paired_water(rf,rf)["water_roi_usd_m3"])
        with self.assertRaises(ValueError): paired_water(pairs,rf[::-1])

    def test_rotation_deduction_once_and_distinct_cover_operations(self):
        p=Plan(("maize","soybean"),0,"postharvest_rye","no_till",.5)
        raw={"crop":"maize","yield_dry_kg_ha":9000.,"biomass_dry_kg_ha":16000.,"irrigation_mm":20.,
             "cover_seed_events":1,"cover_termination_events":0}
        row=budget_season(raw,"maize",p)
        self.assertEqual(row["adjusted_yield_dry_kg_ha"],7740.)
        self.assertAlmostEqual(row["cover_cost_usd_ha"],(55*.25+19.05)*ACRES_PER_HA)
        bare=budget_season(dict(raw,cover_seed_events=0,irrigation_mm=0),"soybean",replace(p,alpha=1))
        self.assertEqual(bare["water_cost_usd_ha"],0.)
        self.assertEqual(bare["adjusted_yield_dry_kg_ha"],9000.)

    def test_pareto_respects_units_direction_and_missing(self):
        def item(id,m,w,s,c):
            return dict(id=id,margin_usd_ha_year=m,water_m3_ha_year=w,delta_soc_30_mg_c_ha=s,j_clim=c)
        rows=[item("zero",5,0,-2,.7),item("best",7,1,-1,.9),item("inferior",7,2,-1,.9),
              item("unknown",20,0,None,1.0),item("same",7,1,-1,.9)]
        self.assertEqual(set(pareto(rows)),{"zero","best","same"})
        self.assertEqual(pareto([]),[])

    def test_repricing_preserves_physics_and_does_not_repeat_grain_effects(self):
        plan=Plan(("maize",),0,"none","no_till",.5)
        raw=dict(year=2001,crop="maize",previous_crop="maize",yield_dry_kg_ha=8000.,
                 biomass_dry_kg_ha=14000.,irrigation_mm=25.,cover_seed_events=0,cover_termination_events=0)
        rf=dict(raw,irrigation_mm=0.,yield_dry_kg_ha=6500.)
        historical={**raw,**budget_season(raw,"maize",plan)}
        control={**rf,**budget_season(rf,"maize",plan.rainfed())}
        scenarios=economic_sensitivity([historical],[control],plan,{},
                {"corn_factor":.86,"water_cost_scale":1.,"unsown":"committed"})
        self.assertEqual(historical["adjusted_yield_dry_kg_ha"],6880.)
        self.assertEqual(scenarios["neutral_maize_predecessor"]["water_m3_ha_year"],250.)
        self.assertGreater(scenarios["neutral_maize_predecessor"]["margin_usd_ha_year"],historical["margin_usd_ha"])
        self.assertLess(scenarios["irrigation_cost_up_25_percent"]["water_roi_usd_m3"],
                        scenarios["irrigation_cost_down_25_percent"]["water_roi_usd_m3"])
        self.assertIsNone(nonnull_max([1.,None]))
