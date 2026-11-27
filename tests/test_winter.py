"""The fall wheat transition must not duplicate weather or reset field water."""
import unittest
import numpy as np
import pandas as pd
from fieldshift.engine import DailyEngine,load_observed_weather
from fieldshift.plans import Plan
from fieldshift.winter import advance_wheat,run_wheat_pair,run_wheat_chain,thermal_response

class WinterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=load_observed_weather()
        cls.frame=cls.frame[cls.frame.date.dt.year.between(2015,2021)].copy()
        cls.engine=DailyEngine(cls.frame)

    def test_cross_december_and_local_calendar(self):
        first,state=run_wheat_pair(self.engine,2019,"soybean","FC",trace=True)
        prior,row=first
        self.assertEqual([r["year"] for r in first],[2019,2020])
        self.assertEqual(len(prior["daily"])+len(row["daily"]),731)
        self.assertEqual(prior["end_water_storage_mm"],row["initial_water_storage_mm"])
        self.assertLess(prior["harvest_date"],row["planting_date"])
        self.assertEqual(row["planting_date"][:4],"2019")
        self.assertTrue(row["emergence_date"]<row["terminal_spikelet_date"]<row["flowering_date"]<row["harvest_date"])
        self.assertGreater(row["yield_dry_kg_ha"],0)
        for result in first:
            self.assertLess(abs(result["water_balance_error_mm"]),1e-6)
            for half in result["half_months"]:
                self.assertAlmostEqual(sum(v["cover_fraction"] for v in half.get("canopy_components",[])),
                                       half["cash_cover_fraction"])
        self.assertEqual(state["next_year"],2021)

    def test_no_autumn_window_is_a_failed_season_not_missing_result(self):
        d=self.frame.copy()
        fall=d.date.between("2019-09-01","2019-10-31")
        d.loc[fall,"tmin_c"]=20.
        d.loc[fall,"tmax_c"]=26.
        (prior,row),_=run_wheat_pair(DailyEngine(d),2019,"soybean","FC")
        self.assertTrue(row["sow_failed"])
        self.assertEqual(row["yield_dry_kg_ha"],0)
        self.assertIsNone(row["flowering_date"])
        self.assertLess(abs(row["water_balance_error_mm"]),1e-6)
        self.assertAlmostEqual(prior["end_water_storage_mm"],row["initial_water_storage_mm"])
        [only],_=run_wheat_pair(DailyEngine(d),2019,"soybean","FC",first_year_only=True)
        self.assertEqual(prior["end_water_storage_mm"],only["end_water_storage_mm"])

    def test_two_wheat_phases_and_partial_terminal_autumn(self):
        p=Plan(("soybean","winter_wheat","sunflower","winter_wheat"),0,"none","no_till",1.)
        rows,warmup=run_wheat_chain(self.engine,p,2019,2021)
        self.assertEqual(warmup,[2015,2018])
        self.assertEqual([r["crop"] for r in rows],["soybean","winter_wheat","sunflower"])
        for a,b in zip(rows,rows[1:]):
            self.assertAlmostEqual(a["end_water_storage_mm"],b["initial_water_storage_mm"])
        self.assertTrue(any(any(c["crop"]=="winter_wheat" for c in h.get("canopy_components",[]))
                            for h in rows[-1]["half_months"]))

    def test_vernalization_cardinals_and_darkness(self):
        self.assertAlmostEqual(thermal_response(4.9,-1.3,4.9,15.7),1)
        self.assertEqual(thermal_response(-10,-1.3,4.9,15.7),0)
        stage,chill=advance_wheat(0,30,4.9,8,True,"Arapahoe")
        self.assertEqual(stage,0)
        self.assertAlmostEqual(chill,31)

    def test_no_unpriced_water_before_first_scored_january(self):
        initial=self.engine.initial_state(2018,"wet")
        shared=[]
        for alpha,ideal in ((1.,False),(.5,False),(0.,True)):
            pair,_=run_wheat_pair(self.engine,2018,"soybean",initial,irrigation_alpha=alpha,
                                  benchmark=ideal,policy_start_year=2019)
            self.assertEqual(pair[0]["irrigation_mm"],0)
            shared.append(pair[1]["initial_water_storage_mm"])
        self.assertEqual(shared,[shared[0]]*3)
