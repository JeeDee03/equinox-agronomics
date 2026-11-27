"""Repeat independent regional comparisons for the Loess Hills winter-wheat simulation."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldshift.engine import DailyEngine,load_observed_weather
from fieldshift.winter import run_wheat_pair

SOURCE={
    "nass_bulletin":"https://www.nass.usda.gov/Statistics_by_State/Iowa/Publications/Annual_Statistical_Bulletin/2019-Iowa-Ag-Statistics-Bulletin.pdf",
    "isu_trials":"https://crops.extension.iastate.edu/post/winter-wheat-variety-trials-2024-and-2025",
    "cultivar":"https://doi.org/10.1016/S0168-1923(02)00228-9",
}
# 2019 Iowa Agricultural Statistics, p. 11, Iowa all-wheat yield per harvested acre.
STATE_WHEAT={2014:49.,2015:52.,2016:63.,2017:68.,2018:58.}
# Actual operational harvest dates and min/max variety yields; ISU Table 1 and Table 3.
TRIALS={2024:[("Kanawha","2024-07-16",[94.8,121.9]),("Nashua","2024-07-18",[67.0,93.4])],
        2025:[("Nashua","2025-07-21",[31.4,55.3])]}
def main():
    weather=load_observed_weather()
    engine=DailyEngine(weather)
    rows=[]
    for year in sorted(set(STATE_WHEAT)|set(TRIALS)):
        initial=engine.initial_state(year-1,"wet")
        (previous,w),_=run_wheat_pair(engine,year-1,"soybean",initial)
        bu=w["yield_dry_kg_ha"]*.40468564224/(.865*60*.45359237)
        checks=[]
        for site,harvest,yields in TRIALS.get(year,[]):
            error=(pd.Timestamp(w["harvest_date"])-pd.Timestamp(harvest)).days if w["harvest_date"] else None
            checks.append({"site":site,"actual_harvest":harvest,"harvest_difference_days":error,
                           "observed_variety_range_bu_ac":yields,"inside_yield_range":yields[0]<=bu<=yields[1]})
        rows.append({"harvest_year":year,"modeled_sowing":w["planting_date"],"modeled_harvest":w["harvest_date"],
                     "modeled_anthesis":w["flowering_date"],"modeled_market_bu_ac":bu,
                     "state_wheat_yield_bu_ac":STATE_WHEAT.get(year),"regional_trials":checks})
    delta=[r["modeled_market_bu_ac"]-r["state_wheat_yield_bu_ac"] for r in rows if r["state_wheat_yield_bu_ac"] is not None]
    out={"sources":SOURCE,"status":"External regional plausibility comparisons; fixed point and no local wheat cultivar validation.",
         "plan":"Rainfed soybean followed by winter wheat, no-till, no cover. The same common prehistory conditions each predecessor.",
         "calibration":"No USDA state wheat yields or ISU trial outcomes used to fit parameters.",
         "regional_mean_bias_bu_ac":float(np.mean(delta)),"regional_rmse_bu_ac":float(np.sqrt(np.mean(np.square(delta)))),
         "n_state_years":len(delta),"state_scope":"USDA Iowa all-wheat per harvested acre, statewide footprint.",
         "unharvested_trial":"Kanawha 2025 had no harvest after lodging. This is an observed reported failure; modeled site is different and has no lodging model.",
         "observed_harvest_scope":"Comparison to actual harvest operations in northern Iowa; these are neither observed maturity dates nor the reference field.",
         "rows":rows}
    dest=ROOT/"data/validation/winter-wheat-regional-check.json"
    dest.write_text(json.dumps(out,indent=2,allow_nan=False)+"\n")
    print(f"State-level comparator RMSE {out['regional_rmse_bu_ac']:.2f} bu/ac across {len(delta)} years.")
if __name__=="__main__":main()
