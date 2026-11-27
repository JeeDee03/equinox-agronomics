"""Release audit on the actual integrated results and independent observations."""
from collections import Counter
from calendar import monthrange
import gzip
import json
from pathlib import Path


def audit(results, directory):
    plans=results["plans"]
    ids={s["id"] for s in plans}
    if len(ids)!=len(plans) or any(not s["constraint_pass"] for s in plans if s["id"] in results["eligible_pareto_ids"]):
        raise ValueError("Candidate identity or Pareto gate failed")
    if any(len(p["by_initialization"])!=len(results["settings"]["initializations"]) for p in plans):
        raise ValueError("Missing water initialization")
    scenario_count=len(results["models"])+1
    maximum_water=maximum_carbon=maximum_roi_balance=0.0
    for p in plans:
        for m in p["by_initialization"].values():
            maximum_water=max(maximum_water,m["max_daily_water_residual_mm"])
            maximum_carbon=max(maximum_carbon,*(s["max_carbon_residual_mg_ha"] for s in m["soil"].values()))
            maximum_roi_balance=max(maximum_roi_balance,abs(m["historical_water_fate"]["residual_mm"]),
                                  *(abs(f["water_fate"]["residual_mm"]) for f in m["future_water"].values()))
            if len(m["soil"])!=scenario_count or len(m["climate"]["models"])!=scenario_count-1:
                raise ValueError("Missing scenario in strategy assessment")
    expected=(1+results["settings"]["historical"][1]-results["settings"]["historical"][0]
              + (scenario_count-1)*(1+results["settings"]["future"][1]-results["settings"]["future"][0]))
    expected*=len(ids)*len(results["settings"]["initializations"])
    counts=Counter()
    rows=0
    settings=results["settings"]
    periods={"historical":settings["historical"],**{name:settings["future"] for name in results["models"]}}
    plan_defs={p["id"]:p["plan"] for p in plans}
    last_state={}
    observed_maxima={k:0.0 for k in ("annual_water_mm","water_carryover_mm","annual_carbon_mg_ha",
                                      "carbon_carryover_mg_ha","economic_margin_usd_ha")}
    # Reading the full released archive also checks its gzip checksum.
    with gzip.open(Path(directory)/"season-ledger.jsonl.gz","rt") as f:
        for line in f:
            r=json.loads(line)
            group=(r["plan"],r["forcing"],r["initialization"])
            start,end=periods[r["forcing"]]
            year=r["year"]
            if r["initialization"] not in settings["initializations"] or year!=start+counts[group] or year>end:
                raise ValueError(f"Season sequence or half-month coverage failed for {group}: {r['year']}")
            expected_bins=[(m,h,(15 if h==1 else monthrange(year,m)[1]-15)) for m in range(1,13) for h in (1,2)]
            if [(b["month"],b["half"],b["days"]) for b in r["half_months"]]!=expected_bins:
                raise ValueError(f"Half-month calendar mismatch: {group}, {year}")
            plan=plan_defs[r["plan"]]
            cycle=plan["cycle"]
            i=year-start+plan["phase"]
            if (r["crop"],r["previous_crop"])!=(cycle[i%len(cycle)],cycle[(i-1)%len(cycle)]):
                raise ValueError(f"Crop order or predecessor mismatch: {group}, {year}")
            if r["maximum_daily_irrigation_mm"]>settings["capacity_mm_day"]+1e-6 or (plan["alpha"]==1 and r["irrigation_mm"]!=0):
                raise ValueError(f"Irrigation policy mismatch: {group}, {year}")
            if abs(10*r["irrigation_mm"]-r["water_m3_ha"])>1e-7:
                raise ValueError(f"Irrigation volume conversion mismatch: {group}, {year}")
            s=r["soil"]
            water_end=r["end_water_storage_mm"]
            carbon_end=s["soc_end_mg_c_ha"]
            previous=last_state.get(group,(r["initial_water_storage_mm"],s["soc_start_mg_c_ha"]))
            errors={
                "annual_water_mm":(water_end-r["initial_water_storage_mm"]-r["precip_mm"]-r["irrigation_mm"]
                      -r["capillary_and_groundwater_mm"]+r["runoff_mm"]+r["drainage_mm"]+r["evaporation_mm"]
                      +r["cash_transpiration_mm"]+r["cover_transpiration_mm"]),
                "water_carryover_mm":r["initial_water_storage_mm"]-previous[0],
                "annual_carbon_mg_ha":carbon_end-s["soc_start_mg_c_ha"]-s["retained_input_mg_c_ha"]
                      +s["mineralization_mg_c_ha"]+s["eroded_c_mg_ha"],
                "carbon_carryover_mg_ha":s["soc_start_mg_c_ha"]-previous[1],
                "economic_margin_usd_ha":r["margin_usd_ha"]-r["revenue_usd_ha"]+r["field_cost_usd_ha"]
                      +r["water_cost_usd_ha"]+r["cover_cost_usd_ha"],
            }
            for field,value in errors.items():
                if abs(value)>(1e-5 if field.endswith("_mm") else 1e-8):
                    raise ValueError(f"{field} failed: {group}, {year}, {value}")
                observed_maxima[field]=max(observed_maxima[field],abs(value))
            last_state[group]=water_end,carbon_end
            counts[group]+=1
            rows+=1
    if rows!=expected or len(counts)!=len(ids)*scenario_count*len(results["settings"]["initializations"]):
        raise ValueError("Archive missing annual records")
    if maximum_water>1e-6 or maximum_carbon>1e-8 or maximum_roi_balance>1e-5:
        raise ValueError("Physical closure outside declared tolerance")
    return {"status":"passed","checked_candidate_phases_and_managements":len(ids),
            "checked_season_records":rows,"unique_series":len(counts),
            "maximum_residuals_recomputed_from_season_records":observed_maxima,
            "max_daily_water_residual_mm":maximum_water,"max_annual_carbon_residual_mg_ha":maximum_carbon,
            "max_irrigation_counterfactual_residual_mm":maximum_roi_balance}
