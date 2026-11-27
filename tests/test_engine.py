"""Physical, boundary, and legacy regressions for the shared simulator."""
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd
from fieldshift.engine import DailyEngine, load_observed_weather, SUPPORTED_CROPS, WATER_PRODUCTIVITY_RYE

class DailyEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.weather=load_observed_weather()
        cls.engine=DailyEngine(cls.weather)

    def test_three_independent_native_water_results(self):
        fixture=json.loads(Path(__file__).with_name("legacy-water-reference.json").read_text())
        for case in fixture["cases"]:
            with self.subTest(case=case["year"]):
                state={"water":"FC","snow":case["initial_snow_mm"],"residue_index":0.,"rye_live":False,
                       "rye_biomass":0.,"source":"regression fixture"}
                actual,_=self.engine.run_year(case["year"],case["crop"],state,sowing=case["sowing"],
                    irrigation_alpha=case["alpha"],legacy=True)
                for key,value in case["expected"].items():
                    self.assertAlmostEqual(actual[key],value,places=6,msg=key)

    def test_unique_calendar_and_conservative_two_year_carry(self):
        record,state=self.engine.run_year(2019,"maize","FC",cover="postharvest_rye",trace=True)
        following,end=self.engine.run_year(2020,"soybean",state,cover="postharvest_rye",trace=True)
        self.assertAlmostEqual(record["end_water_storage_mm"],following["initial_water_storage_mm"])
        self.assertEqual(record["cover_seed_events"],1)
        self.assertEqual(record["cover_termination_events"],0)
        self.assertEqual(following["cover_termination_events"],1)
        self.assertGreater(following["cover_biomass_kg_ha"],0)
        self.assertEqual(len(following["daily"]),366)
        self.assertAlmostEqual(following["precip_mm"],sum(x["precip_mm"] for x in following["half_months"]))
        self.assertEqual(sum(x["days"] for x in following["half_months"]),366)
        self.assertLess(abs(following["water_balance_error_mm"]),1e-7)
        self.assertLess(following["max_daily_balance_error_mm"],1e-8)
        self.assertAlmostEqual(
            state["rye_biomass"]+following["cover_transpiration_mm"]*WATER_PRODUCTIVITY_RYE,
            following["cover_biomass_kg_ha"]+end["rye_biomass"],places=7)
        with self.assertRaises(ValueError):
            self.engine.run_year(2021,"soybean",state)

    def test_sensitive_early_cover_and_tillage_change_shared_soil(self):
        a,sa=self.engine.run_year(2019,"maize","FC",cover="early_rye")
        b,sb=self.engine.run_year(2019,"maize","FC",cover="postharvest_rye",tillage="conventional")
        self.assertLess(a["cover_seeding_date"],a["harvest_date"])
        self.assertGreater(a["cover_transpiration_mm"],0)
        self.assertNotEqual(sa["water"]["th"],sb["water"]["th"])
        self.assertGreater(sa["residue_index"],sb["residue_index"])
        self.assertGreater(a["biomass_dry_kg_ha"],a["yield_dry_kg_ha"])

    def test_no_perfect_foresight_when_rain_or_heat_changes(self):
        frame=self.weather[self.weather.date.dt.year.eq(2019)].copy()
        changed=frame.copy()
        changed.loc[changed.date.ge("2019-07-15"),"tmax_c"]+=4
        changed.loc[changed.date.eq("2019-07-15"),"precip_mm"]+=60
        options={"irrigation_alpha":.5,"trace":True}
        a,_=self.engine.run_year(2019,"maize","FC",**options)
        b,_=DailyEngine(changed).run_year(2019,"maize","FC",**options)
        prior=[r for r in a["daily"] if r["date"]<"2019-07-15"]
        self.assertEqual(prior,b["daily"][:len(prior)])
        self.assertEqual(a["daily"][len(prior)]["irrigation_mm"],b["daily"][len(prior)]["irrigation_mm"])

    def test_failed_sowing_still_balances_offseason(self):
        frame=self.weather[self.weather.date.dt.year.eq(2019)].copy()
        frame["tmin_c"]=-4.;frame["tmax_c"]=1.
        row,_=DailyEngine(frame).run_year(2019,"maize","FC",irrigation_alpha=0.)
        self.assertTrue(row["sow_failed"])
        self.assertIsNone(row["planting_date"])
        self.assertEqual(row["irrigation_mm"],0)
        self.assertEqual(row["yield_dry_kg_ha"],0)
        self.assertFalse(row["thermal_feasible"])
        self.assertLess(abs(row["water_balance_error_mm"]),1e-6)

    def test_all_supported_profiles_and_hard_frost(self):
        for crop in SUPPORTED_CROPS:
            a,_=self.engine.run_year(2019,crop,"FC",irrigation_alpha=.3)
            self.assertTrue(0<=a["yield_dry_kg_ha"]<=a["biomass_dry_kg_ha"])
            self.assertLessEqual(a["maximum_daily_irrigation_mm"],8.)
        data=self.weather[self.weather.date.dt.year.eq(2019)].copy()
        data.loc[data.date.eq("2019-07-15"),"tmin_c"]=-3.
        row,_=DailyEngine(data).run_year(2019,"maize","FC",trace=True,irrigation_alpha=.3)
        self.assertEqual(row["first_killing_frost"],"2019-07-15")
        self.assertFalse(row["thermal_feasible"])
        self.assertEqual(sum(r["irrigation_mm"] for r in row["daily"] if r["date"]>"2019-07-15"),0)

    def test_future_co2_required_and_incomplete_weather_rejected(self):
        frame=self.weather[self.weather.date.dt.year.eq(2019)].copy()
        frame=frame.drop(columns="co2_ppm")
        frame.date=frame.date+pd.DateOffset(years=22)
        with self.assertRaisesRegex(ValueError,"CO2"):
            DailyEngine(frame).run_year(2041,"maize","FC")
        with self.assertRaisesRegex(ValueError,"unique dates"):
            DailyEngine(pd.concat([frame,frame.iloc[:1]]))
        with self.assertRaisesRegex(ValueError,"Complete year"):
            DailyEngine(frame.iloc[1:]).run_year(2041,"maize","FC")

if __name__=="__main__":
    unittest.main()
