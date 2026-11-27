"""One-family native management sensitivity; run in a separate process on one CPU."""
import os
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[name] = '1'
import copy
from dataclasses import dataclass
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
from statistics import fmean
import sys
from types import FunctionType, MethodType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldshift import engine as native
from fieldshift.economics import budget_season, paired_water
from fieldshift.plans import Plan
from fieldshift.soil import evaluate_soil


@dataclass(frozen=True)
class Assumptions:
    label: str
    capacity: float = 8.
    rye_wp: float = native.WATER_PRODUCTIVITY_RYE
    lead_days: int = 10


CASES = (Assumptions('production_baseline'),Assumptions('delivery_4_mm_day',capacity=4.),
         Assumptions('rye_water_productivity_minus_20_pct',rye_wp=.8*native.WATER_PRODUCTIVITY_RYE),
         Assumptions('rye_water_productivity_plus_20_pct',rye_wp=1.2*native.WATER_PRODUCTIVITY_RYE),
         Assumptions('earlier_maize_rye_termination_14_days',lead_days=14))


def trial_engine(base, case):
    # Use the native daily solver with private scenario constants. Production
    # function globals and production caches are never mutated by the trial.
    engine = copy.copy(base)
    engine._dates = {}
    engine.models = {}
    engine._weather = {}
    if case.rye_wp == native.WATER_PRODUCTIVITY_RYE:
        return engine
    original = native.DailyEngine.run_year
    namespace = {**original.__globals__, 'WATER_PRODUCTIVITY_RYE':case.rye_wp}
    localized = FunctionType(original.__code__,namespace,original.__name__,original.__defaults__,original.__closure__)
    localized.__kwdefaults__ = original.__kwdefaults__
    engine.run_year = MethodType(localized,engine)
    return engine


def seasons(engine, seed, case, alpha):
    plan = Plan(('maize','soybean'),0,'postharvest_rye','no_till',alpha)
    state = copy.deepcopy(seed)
    rows = []
    max_boundary = 0.
    prior_end = None
    for year in range(1994,2026):
        crop = plan.crop(year-1996)
        actual_sow, window_start = native._schedule(engine.frames[year],crop,'temperature')
        if crop=='maize' and case.lead_days!=10:
            # In the native adapter this second tuple entry controls the rye kill
            # date and also provides the native calendar fallback if no sowing is
            # possible. The actual sowing decision was made above on the original
            # window. Reject an unplanted maize case to avoid changing its fallback.
            if actual_sow is None:
                raise ValueError('An unsown maize case needs a separate rye-termination input')
            termination_anchor = window_start - timedelta(days=case.lead_days-10)
            engine._dates[(year,crop,'temperature')] = actual_sow,termination_anchor
        old_rye = state['rye_live']
        row,state = engine.run_year(year,crop,state,cover=plan.cover,tillage=plan.tillage,
                sowing=plan.sowing,irrigation_alpha=alpha if year>=1996 else 1.,
                previous_crop=plan.crop(year-1997),capacity_mm=case.capacity)
        expected = actual_sow.date().isoformat() if actual_sow is not None else None
        if row['planting_date'] != expected:
            raise ArithmeticError(f'Cash planting date changed for {crop} {year}')
        expected_kill = (window_start-timedelta(days=case.lead_days if crop=='maize' else 0)).date().isoformat()
        if old_rye and row['cover_termination_date']!=expected_kill:
            raise ArithmeticError(f'Wrong rye termination date for {crop} {year}')
        if row['maximum_daily_irrigation_mm']>case.capacity+1e-6:
            raise ArithmeticError('Declared delivery limit exceeded')
        if prior_end is not None:
            max_boundary = max(max_boundary,abs(row['initial_water_storage_mm']-prior_end))
        prior_end = row['end_water_storage_mm']
        if year>=1996:
            rows.append({**row,**budget_season(row,row['previous_crop'],plan)})
    if max_boundary>1e-5:
        raise ArithmeticError('Cross-year continuity failed')
    soil = evaluate_soil(rows,tillage=plan.tillage)
    annual = []
    for r,s in zip(rows,soil['annual'],strict=True):
        annual.append({k:r[k] for k in ('year','crop','planting_date','cover_termination_date','cover_seed_events',
                'cover_termination_events','irrigation_mm','cover_transpiration_mm','cover_biomass_kg_ha','yield_dry_kg_ha',
                'margin_usd_ha','initial_water_storage_mm','end_water_storage_mm')} |
                {k:s[k] for k in ('erosion_mg_ha','soc_end_mg_c_ha')})
    metrics = {'mean_margin_usd_ha_year':fmean(r['margin_usd_ha'] for r in rows),
               'mean_annual_irrigation_m3_ha':fmean(r['water_m3_ha'] for r in rows),
               'mean_annual_cover_termination_biomass_kg_ha':fmean(r['cover_biomass_kg_ha'] for r in rows),
               'mean_annual_rye_transpiration_mm':fmean(r['cover_transpiration_mm'] for r in rows),
               'highest_delivered_mm_day':max(r['maximum_daily_irrigation_mm'] for r in rows),
               'mean_dry_yield_by_crop_kg_ha':{crop:fmean(r['yield_dry_kg_ha'] for r in rows if r['crop']==crop) for crop in plan.cycle},
               'delta_soc_30_mg_c_ha':soil['delta_soc_30_mg_c_ha'],'years_above_erosion_tolerance':soil['violation_count'],
               'max_a_over_t':soil['max_erosion_ratio'],'max_daily_water_error_mm':max(r['max_daily_balance_error_mm'] for r in rows),
               'max_annual_water_error_mm':max(abs(r['water_balance_error_mm']) for r in rows),
               'max_cross_year_storage_difference_mm':max_boundary,'max_carbon_residual_mg_c_ha':soil['max_carbon_residual_mg_ha']}
    return rows, {'metrics':metrics,'annual':annual}


def main():
    base = native.DailyEngine(native.load_observed_weather())
    seed = base.initial_state(1994,'wet')
    results = []
    rainfed_cache = {}
    dates = None
    for case in CASES:
        engine = trial_engine(base,case)
        key = case.rye_wp,case.lead_days
        if key not in rainfed_cache:
            rainfed_cache[key] = seasons(engine,seed,case,1.)
        rain_rows,rain = rainfed_cache[key]
        irr_rows,irr = seasons(engine,seed,case,.5)
        for rows in (rain_rows,irr_rows):
            observed = [(r['year'],r['crop'],r['planting_date']) for r in rows]
            if dates is not None and dates!=observed:
                raise ArithmeticError('Unmatched crop schedules between scenarios')
            dates = observed
        water = paired_water(irr_rows,rain_rows)
        results.append({'trial':case.label,'capacity_mm_day':case.capacity,'rye_kg_dry_shoot_per_ha_mm':case.rye_wp,
                'maize_rye_termination_days_before_original_window':case.lead_days,'paired_water':water,
                'rainfed':rain,'irrigated':irr})
        print(case.label, 'complete',flush=True)
    files = ['fieldshift/engine.py','fieldshift/soil.py','fieldshift/economics.py','data/power-daily.csv.gz',
             'data/economics/budgets.json','data/water-profile.json','data/validation/frozen-sowing-trial.json']
    write = {'site_lat_lon':[41.7,-95.8], 'years':[1996,2025],'cash_rotation':['maize','soybean'],'first_crop':'maize',
             'management':'No-till, postharvest cereal rye; one fixed family. Rate assumptions and trial capacity are not observations.',
             'conditioning':'Common wet-start prehistory 1984–1993. Each sensitivity then runs its own rainfed rye warm-up in 1994–1995. Each irrigated trial is paired with its own rainfed branch.',
             'irrigation_alpha':.5, 'cash_schedule_preserved_for_all_cases':True, 'planted_cash_years':sum(d is not None for _,_,d in dates),
             'all_cases_pass_mass_balance_checks':True,'base_case_assumptions':'Production rye efficiency and timing. The extremes are one-at-a-time tests, not fitted values or probabilities.',
             'sources':{'weather':'data/power-provenance.json','crop_and_rye':'docs/crop-water.md','soil':'docs/soil.md','budget':'data/economics/budgets.json'},
             'source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in files}, 'cases':results}
    path=ROOT/'data/validation/management-sensitivity.json'
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(write,indent=2,allow_nan=False)+'\n')
    temp.replace(path)


if __name__=='__main__':
    main()
