"""Evaluate the three strategies against the same continuous rotation histories."""
from dataclasses import asdict
from datetime import date
from . import nitrogen as nitrogen_model
import gzip
import io
import json
from pathlib import Path
from statistics import fmean
import numpy as np

from .climate import reference_yields, score_climate, score_run
from .economics import budget_season, paired_water, BUDGET, ACRES_PER_HA, KG_PER_LB, DATA
from .plans import generate_cycles, Plan
from .exposure import SeasonExposure
from .engine import load_observed_weather
from .climate import load_future
from .simulation import completed_chain, save_json
from .soil import evaluate_soil, load_site

OBJECTIVES = {"margin_usd_ha_year":1,"water_m3_ha_year":-1,"delta_soc_30_mg_c_ha":1,"j_clim":1}


def pareto(items):
    eligible=[r for r in items if all(r.get(k) is not None and np.isfinite(r[k]) for k in OBJECTIVES)]
    points=np.array([[r[k]*s for k,s in OBJECTIVES.items()] for r in eligible])
    return [r["id"] for i,r in enumerate(eligible)
            if not ((points>=points[i]).all(axis=1)&(points>points[i]).any(axis=1)).any()]


def evaluated(rows, p, exposure, scenario, frozen, cost_options):
    enriched = [exposure.attach(r, scenario) for r in rows]
    return [{**row, **budget_season(row,row["previous_crop"],p,frozen=frozen,**cost_options)} for row in enriched]


def water_fate(rows, control):
    # Each scored chain starts from precisely the same management history; verify
    # both the boundary and the integrated differential conservation equation.
    start=rows[0]["initial_water_storage_mm"]-control[0]["initial_water_storage_mm"]
    if abs(start)>1e-7:
        raise ArithmeticError(f"Rainfed comparison has a different starting water store: {start} mm")
    fields=("evaporation_mm","cash_transpiration_mm","cover_transpiration_mm","drainage_mm","runoff_mm",
            "capillary_and_groundwater_mm","irrigation_mm","precip_mm")
    delta={f:sum(a[f]-b[f] for a,b in zip(rows,control)) for f in fields}
    end=rows[-1]["end_water_storage_mm"]-control[-1]["end_water_storage_mm"]
    residual=(delta["irrigation_mm"]+delta["precip_mm"]+delta["capillary_and_groundwater_mm"]+start-end
              -sum(delta[f] for f in fields[:5]))
    if abs(residual)>1e-5:
        raise ArithmeticError(f"Matched rainfed water balance does not close: {residual} mm")
    return {**delta,"start_storage_difference_mm":start,"end_storage_difference_mm":end,"residual_mm":residual}


def soil_summary(soil):
    return {k:v for k,v in soil.items() if k!="annual"}


def risk_gate(rows, bench, profiles):
    if [(r['year'],r['crop']) for r in rows] != [(r['year'],r['crop']) for r in bench]:
        raise ValueError("Water benchmark must match cash crop and year")
    def comparable(row):
        return row["thermal_feasible"] if row["crop"]=="winter_wheat" else row["thermal_feasible_before_median_freeze"]
    completeness=all(comparable(r) and comparable(b)
                     and b['yield_dry_kg_ha']>0 for r,b in zip(rows,bench))
    loss=[1-r['yield_dry_kg_ha']/b['yield_dry_kg_ha'] for r,b in zip(rows,bench) if b['yield_dry_kg_ha']>0]
    ks=min(r["min_sensitive_Ks"] for r in rows)
    worst=max(loss) if loss else None
    return {"all_benchmarks_thermally_comparable":completeness,
            "worst_yield_loss":worst,"min_sensitive_ks":ks,
            "profiles":{p['name']:completeness and worst is not None and worst<=p['max_yield_loss']+1e-9 and ks>=p['min_ks']-1e-9
                        for p in profiles}}


def validation(references):
    obs=json.loads((DATA/"validation/county-yields.json").read_text())
    result={}
    for crop in ("maize","soybean"):
        matches=[]
        price=BUDGET["prices"][crop]
        for r in references:
            y=str(r["year"])
            if r["crop"]!=crop or y not in obs[crop]:
                continue
            local=r["yield_dry_kg_ha"]/((1-price["moisture"])*price["lb_per_unit"]*KG_PER_LB*ACRES_PER_HA)
            matches.append({"year":r["year"],"simulated_bu_acre":local,"county_bu_acre":obs[crop][y]})
        if matches:
            pred=np.array([v["simulated_bu_acre"] for v in matches])
            target=np.array([v["county_bu_acre"] for v in matches])
            err=pred-target
            corr=float(np.corrcoef(pred,target)[0,1]) if len(matches)>1 and pred.std()>0 and target.std()>0 else None
            bias=float(err.mean()/target.mean())
            result[crop]={"n":len(matches),"rmse_bu_acre":float(np.sqrt(np.mean(err**2))),
                          "relative_bias":bias,"correlation":corr,"matches":matches,
                          "passes_regional_screen":bool(abs(bias)<.1 and corr is not None and corr>0)}
    return result


def nonnull_min(values):
    return None if any(x is None for x in values) else min(values)


def nonnull_max(values):
    return None if any(x is None for x in values) else max(values)


def economic_sensitivity(history, control, plan, frozen, cost_options):
    """Reprice the same chronological harvests without rerunning crop or water physics."""
    alternatives={
        "neutral_maize_predecessor":{"corn_factor":1.0},
        "irrigation_cost_down_25_percent":{"water_cost_scale":cost_options["water_cost_scale"]*.75},
        "irrigation_cost_up_25_percent":{"water_cost_scale":cost_options["water_cost_scale"]*1.25},
        "only_committed_costs_less_unsown_seed":{"unsown":"avoid_seed"},
    }
    def price(records, policy, options):
        priced=[]
        for r in records:
            # Restart from the native harvest and original exposure on every trial.
            raw={k:v for k,v in r.items() if k not in {"adjusted_yield_dry_kg_ha","climate_grain_factor"}}
            priced.append(dict(year=r["year"],crop=r["crop"],**budget_season(
                raw,r["previous_crop"],policy,frozen=frozen,**options)))
        return priced
    scenarios={}
    for name, override in alternatives.items():
        options={**cost_options,**override}
        irrigated=price(history,plan,options)
        rainfed=irrigated if plan.alpha==1 else price(control,plan.rainfed(),options)
        scenarios[name]=paired_water(irrigated,rainfed)
    return scenarios


def soil_sensitivity(rows, till):
    scenarios={"neighbouring_pilot_equilibrium_decay":{"k_ref":.0125},
               "plot_trial_decay":{"k_ref":.04},
               "lower_decay":{"k_ref":.019},"upper_decay":{"k_ref":.044},"root_retention_low":{"root_retention":.16},
               "root_retention_high":{"root_retention":.30},"enrichment_low":{"cer":1.2},"enrichment_high":{"cer":3},
               "lower_initial_carbon":{"om_to_c":.50},"monthly_rain_density":{"erosivity_mode":"density_times_precipitation"},
               "slope_length_steepness_down_10_percent":{"ls_scale":.9},
               "slope_length_steepness_up_10_percent":{"ls_scale":1.1},
               "hypothetical_support_practice_0_8":{"p_factor":.8},
               "erosivity_down_20_percent":{"r_scale":.8},"erosivity_up_20_percent":{"r_scale":1.2},
               "root_input_down_30_percent":{"root_scale":.7},"root_input_up_30_percent":{"root_scale":1.3},
               # Alfalfa roots: deepest temperate crop profile (Fan et al. 2016, dmax 177 cm), so a
               # smaller 0-30 cm share than the 0.70 transfer; but established stands can hold
               # more root C than the 1.5 Mg C/ha cap. Bracket both directions.
               "alfalfa_root_topsoil_share_0_55":{"alfalfa_root_scale":.55/.70},
               "alfalfa_root_carbon_doubled":{"alfalfa_root_scale":2.0}}
    result={}
    for key,opts in scenarios.items():
        s=evaluate_soil(rows,tillage=till,**opts)
        result[key]={"soc":s["delta_soc_30_mg_c_ha"],"violations":s["violation_count"]}
    return result


def support_option_effects(rows, till):
    """Soil outcome of the active segment's hillslope practice options (historical weather).

    Options come from the site file (segments[].support_options): a shorter slope
    length (another contour grass strip, terraces) and/or a different P factor.
    Applied after simulation, like every other erosion input.
    """
    from .site import active_segment
    from .soil import load_site, ls_factor
    options=active_segment().get("support_options") or []
    if not options:
        return {}
    site=load_site()
    base_ls=ls_factor(site["slope_pct"],site["slope_length_m"])
    out={}
    for opt in options:
        length=opt.get("slope_length_m",site["slope_length_m"])
        s=evaluate_soil(rows,tillage=till,ls_scale=ls_factor(site["slope_pct"],length)/base_ls,
                        p_factor=opt.get("p_factor",site["p_factor"]))
        out[opt["id"]]={"label":opt["label"],"violations":s["violation_count"],
                        "max_a_over_t":s["max_erosion_ratio"],"soc":s["delta_soc_30_mg_c_ha"]}
    return out


def assess(cfg,plans,exclusions,calibration,hist_root,future_root,models,output):
    output=Path(output)
    input_modes=cfg["initializations"]
    period=cfg["climate_baseline_start"]
    cost_options={"unsown":cfg.get("unsown_cost_treatment","committed"),
                  "corn_factor":cfg.get("maize_after_maize_factor",.86),
                  "water_cost_scale":cfg.get("irrigation_cost_scale",1.)}
    reference_rows=[]
    for p in calibration:
        raw=completed_chain(hist_root,"historical",p)[input_modes[0]]
        reference_rows.extend(r for r in raw if r["year"]>=period and (len(p.cycle)==1 or r["crop"]=="winter_wheat"))
    ref_y=reference_yields(reference_rows)
    regional_rows=[]
    for phase in (0,1):
        rp=Plan(("maize","soybean"),phase,"none","no_till",1.)
        regional_rows.extend(completed_chain(hist_root,"historical",rp)[input_modes[0]])
    county=validation(regional_rows)
    site=load_site()
    exposure=SeasonExposure({"historical":load_observed_weather(),**load_future(models=models)})
    frozen=exposure.fit(plans,hist_root,cfg)
    status=[]
    archive_path=output/"season-ledger.jsonl.gz"
    output.mkdir(parents=True,exist_ok=True)
    archive_temp=output/".season-ledger.tmp.gz"
    # Identical inputs produce identical archive bytes across run times and directories.
    with (
        archive_temp.open("wb") as raw_archive,
        gzip.GzipFile(filename="", fileobj=raw_archive, mode="wb", mtime=0) as compressed,
        io.TextIOWrapper(compressed, encoding="utf-8", newline="\n") as archive,
    ):
        # Reference failure rates per initialization and forcing: the climate guard
        # compares every plan with today's rotation under the same weather.
        ref_plan=next((p for p in plans if p.id==cfg.get("reference_plan_id")),None)
        ref_fail={}
        if ref_plan is not None and cfg.get("climate_guard_basis","relative")=="relative":
            rh=completed_chain(hist_root,"historical",ref_plan)
            rfut={m:completed_chain(future_root[m],m,ref_plan) for m in models}
            for mode in input_modes:
                hist=[r for r in evaluated(rh[mode],ref_plan,exposure,"historical",frozen,cost_options) if r["year"]>=period]
                ref_fail[mode]={"historical":score_run(hist,ref_y)["failure_rate"],
                                **{m:score_run(evaluated(rfut[m][mode],ref_plan,exposure,m,frozen,cost_options),ref_y)["failure_rate"] for m in models}}
        for plan in plans:
            by_mode={}; support={}; n_seasons=[]
            h=completed_chain(hist_root,"historical",plan)
            rf=completed_chain(hist_root,"historical",plan.rainfed()) if plan.alpha!=1 else h
            benchmarks=completed_chain(hist_root,"historical",plan.rainfed(),"adequate")
            f={m:completed_chain(future_root[m],m,plan) for m in models}
            future_controls=({m:completed_chain(future_root[m],m,plan.rainfed()) for m in models} if plan.alpha!=1 else f)
            for mode in input_modes:
                history=evaluated(h[mode],plan,exposure,"historical",frozen,cost_options)
                counter=evaluated(rf[mode],plan.rainfed(),exposure,"historical",frozen,cost_options) if plan.alpha!=1 else history
                projected={m:evaluated(f[m][mode],plan,exposure,m,frozen,cost_options) for m in models}
                climate=score_climate([r for r in history if r["year"]>=period],projected,ref_y,
                                    failure_limit=cfg["failure_limit"],model_failure_limit=cfg["failed_model_share_limit"],
                                    bad_year_weight=cfg["tail_weight"],reference_failure=ref_fail.get(mode),
                                    failure_margin=cfg.get("failure_margin_vs_reference",0.05))
                water=paired_water(history,counter)
                fate=water_fate(history,counter)
                future_water={}
                for m,records in projected.items():
                    control=evaluated(future_controls[m][mode],plan.rainfed(),exposure,m,frozen,cost_options) if plan.alpha!=1 else records
                    future_water[m]={**paired_water(records,control),"water_fate":water_fate(records,control)}
                water_gate=risk_gate(history,benchmarks[mode],cfg["management_profiles"])
                soils={}
                for scenario,seasons in (("historical",history),*projected.items()):
                    soil=evaluate_soil(seasons,tillage=plan.tillage)
                    soils[scenario]=soil_summary(soil)
                    for r,s in zip(seasons,soil["annual"]):
                        record={k:v for k,v in r.items() if k!="initial_state_source"}
                        record.update(plan=plan.id,forcing=scenario,initialization=mode,soil=s)
                        archive.write(json.dumps(record,allow_nan=False,separators=(",",":"))+"\n")
                max_water_error=max(r["max_daily_balance_error_mm"] for rows in (history,*projected.values()) for r in rows)
                skip_rate=fmean(r["sow_failed"] for r in history)
                by_mode[mode]={"water":water,"historical_water_fate":fate,"future_water":future_water,"water_constraints":water_gate,"soil":soils,"climate":climate,
                               "economic_sensitivity":economic_sensitivity(history,counter,plan,frozen,cost_options),
                               "max_daily_water_residual_mm":max_water_error,"calendar_skip_rate":skip_rate}
                if mode==input_modes[0]:
                    sensitivity=soil_sensitivity(history,plan.tillage)
                n_seasons+=history
                for key,val in support_option_effects(history,plan.tillage).items():
                    worst=support.setdefault(key,val)
                    if worst is not val:
                        worst.update(violations=max(worst["violations"],val["violations"]),
                                     max_a_over_t=max(worst["max_a_over_t"],val["max_a_over_t"]),
                                     soc=None if None in (worst["soc"],val["soc"]) else min(worst["soc"],val["soc"]))
            water_rows=[v["water"] for v in by_mode.values()]
            soil_hist=[v["soil"]["historical"] for v in by_mode.values()]
            issues=[]
            if plan.id in cfg.get("comparison_only_ids",[]):
                issues.append("Reference comparator outside the selected action set")
            if any(s["erosion_constraint"]!="pass" for v in by_mode.values() for s in v["soil"].values()):
                issues.append("Annual soil loss exceeds tolerance or is unknown")
            if any(not s["within_fixed_profile_domain"] for v in by_mode.values() for s in v["soil"].values()):
                issues.append("Cumulative soil loss exceeds fixed-profile domain")
            if not all(v["climate"]["guard_pass"] for v in by_mode.values()):
                issues.append("Crop failure frequency exceeds the climate guard")
            if max(v["calendar_skip_rate"] for v in by_mode.values())>cfg["calendar_skip_limit"]:
                issues.append("Baseline sowing window fails too often")
            if cfg["required_water_profile"] and not all(v["water_constraints"]["profiles"][cfg["required_water_profile"]] for v in by_mode.values()):
                issues.append("Selected water protection profile fails")
            status.append({"id":plan.id,"plan":asdict(plan),"first_crop":plan.crop(0),
                "margin_usd_ha_year":min(r["margin_usd_ha_year"] for r in water_rows),
                "water_m3_ha_year":max(r["water_m3_ha_year"] for r in water_rows),
                "water_roi_usd_m3":nonnull_min([r["water_roi_usd_m3"] for r in water_rows]),
                "delta_soc_30_mg_c_ha":nonnull_min([s["delta_soc_30_mg_c_ha"] for s in soil_hist]),
                "historical_erosion_violations":nonnull_max([s["violation_count"] for s in soil_hist]),
                "historical_max_a_over_t":nonnull_max([s["max_erosion_ratio"] for s in soil_hist]),
                "j_clim":min(v["climate"]["j_clim"] for v in by_mode.values()),
                "constraint_pass":not issues,"failed_constraints":issues,"required_unconfirmed_operations":
                sorted(op for op in plan.operations() if cfg["equipment"].get(op) is None),
                "evidence_limits":(["Interseeded rye establishment and its maize yield effect are transferred from Iowa trials, not observed on this field"] if plan.cover in ("early_rye","early_rye_green") else [])+
                                  (["Planting green before maize carries seedling-disease risk; Iowa State recommends terminating rye at least 10 days before planting maize"] if plan.cover=="early_rye_green" else [])+
                                  (["Regional crop/market parameters transferred"] if set(plan.cycle)-{"maize","soybean"} else []),
                "soil_sensitivity":sensitivity,"support_options":support,
                "nitrogen":nitrogen_model.summarize(n_seasons,plan.cycle,plan.cover),"by_initialization":by_mode})
    archive_temp.replace(archive_path)
    index={s["id"]:s for s in status}
    for p in plans:
        index[p.id]["rainfed_j_clim"]=index[p.rainfed().id]["j_clim"] if p.rainfed().id in index else None
    feasible=[s for s in status if s["constraint_pass"]]
    failures={}
    for s in status:
        for reason in s["failed_constraints"]:
            block=failures.setdefault(reason,{"failed_plans":0,"only_failed_constraint":0})
            block["failed_plans"]+=1
            if len(s["failed_constraints"])==1:
                block["only_failed_constraint"]+=1
    reference_id=cfg.get("reference_plan_id") or Plan(("maize","soybean"),0,"none","no_till",1.).id
    reference=index[reference_id]
    for s in status:
        s["against_reference"]={k:s[k]-reference[k] if s[k] is not None and reference[k] is not None else None for k in OBJECTIVES}
        if s.get("nitrogen"):
            s["nitrogen"]["nitrate_index_vs_reference"]=nitrogen_model.relative_index(s["nitrogen"],reference.get("nitrogen"))
    def best(items,metric):
        valid=[r for r in items if r[metric] is not None and (metric!="water_roi_usd_m3" or r[metric]>0)]
        return max(valid,key=lambda x:x[metric])["id"] if valid else None
    objective_metrics={"water":"water_roi_usd_m3","soil":"delta_soc_30_mg_c_ha","climate":"j_clim"}
    water_choices={}
    for profile in cfg["management_profiles"]:
        name=profile["name"]
        protected=[r for r in feasible if all(v["water_constraints"]["profiles"][name] for v in r["by_initialization"].values())]
        water_choices[name]={"eligible_count":len(protected),"positive_roi_winner":best(protected,"water_roi_usd_m3")}
    strategy_choices={k:best(feasible,m) for k,m in objective_metrics.items()}
    if cfg["required_water_profile"] is None:
        strategy_choices["water"]=None
    diag_j={s["id"]:{} for s in status}
    for s in status:
        for omit in models:
            if len(models)<2:continue
            diag_j[s["id"]][omit]=min(min(v["climate"]["baseline"]["score"],float(np.quantile(
                [run["score"] for name,run in v["climate"]["models"].items() if name!=omit],.25))) for v in s["by_initialization"].values())
    sensitivity={"leave_one_model_out_unconstrained_winners":{m:max(status,key=lambda s:diag_j[s["id"]][m])["id"] for m in models} if len(models)>1 else {},
                 "soil_parameter_unconstrained_winners":{k:max([s for s in status if s["soil_sensitivity"][k]["soc"] is not None],
                    key=lambda s:s["soil_sensitivity"][k]["soc"])["id"] if any(s["soil_sensitivity"][k]["soc"] is not None for s in status) else None for k in status[0]["soil_sensitivity"]}}
    sensitivity["historical_economic_scenarios"]={}
    for scenario in next(iter(status[0]["by_initialization"].values()))["economic_sensitivity"]:
        reduced=[]
        for s in status:
            pairs=[v["economic_sensitivity"][scenario] for v in s["by_initialization"].values()]
            reduced.append({"id":s["id"],"margin_usd_ha_year":min(p["margin_usd_ha_year"] for p in pairs),
                            "water_roi_usd_m3":nonnull_min([p["water_roi_usd_m3"] for p in pairs])})
        sensitivity["historical_economic_scenarios"][scenario]={
            "diagnostic_highest_margin":best(reduced,"margin_usd_ha_year"),
            "diagnostic_highest_positive_irrigation_return":best(reduced,"water_roi_usd_m3")}
    families={}
    for p in plans:
        key=p.id.replace(f".p{p.phase}.",".all-phases.",1)
        families.setdefault(key,[]).append(index[p.id])
    phase_ranges=[]
    for key,group in families.items():
        bounds={}
        for metric in OBJECTIVES:
            values=[s[metric] for s in group]
            bounds[metric]=[min(values),max(values)] if None not in values else [None,None]
        phase_ranges.append({"management":key,"phase_count":len(group),"phases_passing":sum(s["constraint_pass"] for s in group),
                             "metric_ranges":bounds})
    land=json.loads((DATA/"validation/landcover.json").read_text())
    return {"version":"1.0","settings":cfg,"models":models,"reference_id":reference_id,"soil_site":site,"landcover":land,
            "historical_cache_signature":Path(hist_root).name,"future_cache_signature":{m:Path(r).name for m,r in future_root.items()},
            "frozen_climate_coefficients":frozen,"frozen_yield_references_kg_ha":ref_y,"county_validation":county,"plans":status,"excluded":exclusions,
            "phase_ranges":phase_ranges,"distinct_evaluated_cycles":len({p.cycle for p in plans}),"catalog_cycle_count":len(generate_cycles()),"feasible_count":len(feasible),
            "eligible_pareto_ids":pareto(feasible),"diagnostic_pareto_ids":pareto(status),
            "strategy_choices":strategy_choices,"water_choices_by_protection_profile":water_choices,
            "constraint_summary":failures,
            "diagnostic_extremes":{k:best(status,m) for k,m in objective_metrics.items()},
            "sensitivity":sensitivity}
