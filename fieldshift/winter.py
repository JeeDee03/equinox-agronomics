"""Cross-calendar winter wheat following a spring cash crop.

One physical field spans autumn planting and the following harvest. The pre-anthesis
clock implements the published Streck et al. (2003) Nebraska cultivar parameters.
Wheat is an experimental option pending an independent local phenology/yield check.
"""
from __future__ import annotations
import copy
import math
import numpy as np
import pandas as pd
from aquacrop import AquaCropModel, Crop, InitialWaterContent, IrrigationManagement
from aquacrop.entities.co2 import CO2
from aquacrop.solution.growing_degree_day import growing_degree_day
from aquacrop.solution.irrigation import irrigation
from aquacrop.timestep.run_single_timestep import solution_single_time_step
from aquacrop.timestep.update_time import update_time

from . import residue as residue_model
from . import engine as engine_module
from .engine import _full_profile_fc, redistribute, DECAY, DEPTH30, DZ, TOP, _adjusted_cn, curve_number, _carry, _date, _year_weather, _rye_uptake, WATER_PRODUCTIVITY_RYE

# Critical photoperiod, photoperiod sensitivity, maximum pre- and post-TS rates.
CULTIVARS = {"Arapahoe": (9.5,.34,.0198,.0412), "Karl 92": (7.,.16,.0241,.0489)}
FLUXES = ("irrigation_mm","precip_mm","liquid_mm","runoff_mm","drainage_mm",
          "capillary_and_groundwater_mm","evaporation_mm","cash_transpiration_mm","cover_transpiration_mm")
COVER_KEYS = ("cash_cover_fraction","rye_cover_fraction","residue_cover_fraction",
              "theta_0_30","temp_c","moisture_availability_fraction")


def thermal_response(temp, low, opt, high):
    if temp<=low or temp>=high:
        return 0.
    exponent=math.log(2.)/math.log((high-low)/(opt-low))
    x=((temp-low)/(opt-low))**exponent
    return 2*x-x*x


def civil_daylength(day,lat=None):
    if lat is None:
        from .site import active_site
        lat=active_site()["latitude"]
    latitude=math.radians(lat)
    solar_decl=.409*math.sin(2*math.pi*day.dayofyear/365-1.39)
    cos_hour=(math.sin(math.radians(-6))-math.sin(latitude)*math.sin(solar_decl))/(math.cos(latitude)*math.cos(solar_decl))
    return 24*math.acos(np.clip(cos_hour,-1.,1.))/math.pi


def advance_wheat(stage, chilling, temp, daylight, emerged, cultivar):
    """Streck modified Wang–Engel development index (0 emergence, 0.4 TS, 1 anthesis, 2 maturity)."""
    pc,omega,r1,r2=CULTIVARS[cultivar]
    chilling+=thermal_response(temp,-1.3,4.9,15.7)
    photoperiod=max(0.,1-math.exp(-omega*(daylight-pc)))
    if emerged:
        if stage<.4:
            f_v=chilling**5/(22.5**5+chilling**5)
            stage+=r1*thermal_response(temp,0,19,30)*photoperiod*f_v
        elif stage<1:
            stage+=r2*thermal_response(temp,4,24,35)*photoperiod
        else:
            stage+=.0381*thermal_response(temp,8,24,35)
    return stage,chilling


def _after_harvest_sowing(frame,harvest):
    """Start-of-day decision following harvest; wheat needs a clear field."""
    if harvest is None:
        return None
    y=frame.date.iloc[0].year
    lower=max(pd.Timestamp(harvest)+pd.Timedelta(days=1),_date(y,"09-25"))
    five=((frame.tmin_c+frame.tmax_c)/2).rolling(5).mean().shift(1)
    qualified=frame.loc[frame.date.between(lower,_date(y,"10-31")) & (five<=15),"date"]
    return qualified.iloc[0] if len(qualified) else None


def _aggregate(base,rows,start):
    if not rows:raise ValueError("An annual wheat accounting record needs actual daily rows.")
    f=pd.DataFrame(rows)
    dates=pd.to_datetime(f.date)
    year=dates.iloc[0].year
    if not dates.equals(pd.Series(pd.date_range(f"{year}-01-01",f"{year}-12-31"))):
        raise ValueError("Cross-year partition lost or duplicated a calendar day.")
    end=float(f.water_storage_mm.iloc[-1]+f.snow_mm.iloc[-1])
    flux=f[list(FLUXES)].sum().to_dict()
    error=(end-start-flux["precip_mm"]-flux["irrigation_mm"]-flux["capillary_and_groundwater_mm"]+
           sum(flux[k] for k in ("evaporation_mm","cash_transpiration_mm","cover_transpiration_mm","runoff_mm","drainage_mm")))
    if abs(error)>1e-5:
        raise ArithmeticError(f"Cross-year water budget failed in {year}: {error} mm.")
    half=[]
    for (month,part),group in f.groupby([dates.dt.month,1+(dates.dt.day>=16).astype(int)]):
        period={"month":int(month),"half":int(part),"days":len(group),"precip_mm":float(group.precip_mm.sum()),
                **group[list(COVER_KEYS)].mean().to_dict()}
        if period["cash_cover_fraction"]>0:
            period["canopy_components"]=[
                {"crop":crop,"planting_date":planting,"cover_fraction":float(samples.cash_cover_fraction.sum()/len(group))}
                for (crop,planting),samples in group.loc[group.cash_cover_fraction>0].groupby(["canopy_species","canopy_planting"])]
        half.append(period)
    return {**base,**flux,"half_months":half,"initial_water_storage_mm":start,
            "end_water_storage_mm":end,"maximum_daily_irrigation_mm":float(f.irrigation_mm.max()),
            "max_daily_balance_error_mm":float(f.water_balance_error_mm.abs().max()),"water_balance_error_mm":float(error)}


def run_wheat_pair(engine,year,predecessor,state,*,irrigation_alpha=1.,capacity_mm=8.,benchmark=False,
                   cultivar="Arapahoe",sowing="temperature",tillage="no_till",previous_crop=None,trace=False,
                   cover="none",first_year_only=False,policy_start_year=None):
    """Return [predecessor calendar year, wheat harvest calendar year], next Jan 1 state.

    Rainfed/irrigated and tillage options share the same crop clock. Rye is mutually
    exclusive with winter wheat in the same autumn. This paired research adapter
    can establish rye in the free autumn following a wheat harvest. Failed sowing has zero grain
    and the uncovered field follows the native fallow water equations.
    """
    if predecessor=="alfalfa":raise ValueError("Alfalfa termination must be accounted before autumn wheat sowing.")
    if cultivar not in CULTIVARS: raise ValueError("Unknown winter wheat cultivar.")
    if cover not in ("none","early_rye","early_rye_green","postharvest_rye"):raise ValueError("Unsupported wheat cover strategy.")
    if not first_year_only and year+1 not in engine.frames: raise ValueError("Winter wheat requires the following full calendar year.")
    apply_predecessor_policy=policy_start_year is None or year>=policy_start_year
    pre_args=dict(irrigation_alpha=irrigation_alpha if apply_predecessor_policy else 1.,capacity_mm=capacity_mm,
                  benchmark=benchmark and apply_predecessor_policy,
                  tillage=tillage,cover="none",sowing=sowing,previous_crop=previous_crop)
    pre,_=engine.run_year(year,predecessor,state,**pre_args)
    plant=_after_harvest_sowing(engine.frames[year],pre["harvest_date"])
    start=plant if plant is not None else max(_date(year,"11-01"),
        pd.Timestamp(pre["harvest_date"])+pd.Timedelta(days=1) if pre["harvest_date"] else _date(year,"11-01"))
    boundary=(start-pd.Timedelta(days=1)).date().isoformat()
    pre,_=engine.run_year(year,predecessor,state,**pre_args,trace=True,checkpoint_dates=[boundary])
    handoff=pre.pop("checkpoints")[boundary]
    if handoff["rye_live"]:
        raise ValueError("A wheat handoff requires exclusive use of the field.")
    prefix=[d for d in pre.pop("daily") if d["date"]<=boundary]
    if first_year_only and start.year>year:
        if trace:pre["daily"]=prefix
        return [pre],None
    for d in prefix:
        d.update(canopy_species=predecessor,canopy_planting=pre["planting_date"])
    rows,wheat,newstate=_wheat_days(engine,year,start,plant,handoff,irrigation_alpha,capacity_mm,
                                    benchmark,cultivar,tillage,cover,first_year_only,policy_start_year)
    wheat["previous_crop"]=predecessor
    days0=prefix+[d for d in rows if d["date"].startswith(str(year))]
    days1=[d for d in rows if d["date"].startswith(str(year+1))]
    first=_aggregate(pre,days0,pre["initial_water_storage_mm"])
    if first_year_only:
        if trace:first["daily"]=days0
        return [first],None  # Standing wheat is accounted through Dec 31; no restart is issued mid-season.
    second=_aggregate(wheat,days1,first["end_water_storage_mm"])
    if trace:
        first["daily"]=days0
        second["daily"]=days1
    return [first,second],newstate


def _wheat_days(engine,year,start,plant,seed,alpha,capacity,benchmark,cultivar,tillage,cover,first_only,policy_start_year):
    fmt=lambda d:d.date().isoformat() if d is not None else None
    following=year+1
    weather=engine.frames[year] if first_only else pd.concat([engine.frames[year],engine.frames[following]],ignore_index=True)
    weather=weather.loc[weather.date>=start].reset_index(drop=True)
    until=_date(following,"12-31")
    dates=weather.date.tolist()
    # Generic crop coefficients and preseason surrogate calendar use the same
    # observed historical temperature normal as the spring crop core.
    normal_dates=pd.date_range(start,until)
    normals=engine.normal.loc[normal_dates.strftime("%m-%d")].to_numpy()
    template=pd.DataFrame({"MinTemp":normals[:,0],"MaxTemp":normals[:,1],
                           "Precipitation":0.,"ReferenceET":1.,"Date":normal_dates})
    wheat=Crop("WheatGDD",planting_date=start.strftime("%m/%d"),harvest_date="08/31",Zmax=1.5)
    co2=CO2(constant_conc=True,current_concentration=float(weather.co2_ppm.iloc[0])) if "co2_ppm" in weather else None
    if co2 is None and year>2025: raise ValueError("Projected wheat requires a CO2 scenario.")
    model=AquaCropModel(start.strftime("%Y/%m/%d"),until.strftime("%Y/%m/%d"),template,copy.deepcopy(engine.soil),
        wheat,_full_profile_fc(),
        irrigation_management=IrrigationManagement(5,depth=0,AppEff=100),co2_concentration=co2,off_season=True)
    model._initialize()
    clock,p,cond=model._clock_struct,model._param_struct,model._init_cond
    clock.time_span=clock.time_span.append(pd.DatetimeIndex([until+pd.Timedelta(days=1)]))
    if plant is None:
        clock.season_counter=-1
        clock.planting_dates[0]=until+pd.Timedelta(days=2)
    for key,value in seed["water"].items():
        setattr(cond,key,np.array(value,dtype=float) if key in ("th","thini","th_fc_Adj") else value)
    native=p.Seasonal_Crop_List[0]
    base={k:getattr(native,k) for k in ("HIstart","HIstartCD","Senescence","Maturity","HIend","FloweringEnd","CanopyDevEnd")}
    forcing=_year_weather(weather,seed["snow"])
    rain=weather.precip_mm.to_numpy()
    residue=seed["residue_index"]*(.30 if tillage=="conventional" else 1.)
    residue_k=seed.get("residue_rate",residue_model.rate("maize"))
    wetness=seed.get("residue_wetness_mm",residue_model.DEFAULT_WETNESS_MM)
    stage=chilling=0.
    emerg=anthesis=grain=phys=mature=ended=harvest=frost=ts=None
    gdd=0.;anthesis_gdd=None;anthesis_dap=None;ks_min=1.
    y=bio=heat=0.;rows=[];stored=0.
    rye=0.; live=False; cover_seed=None
    cap=1000. if benchmark else capacity
    targets=np.full(4,100. if benchmark else 100*(1-alpha))
    for i,day in enumerate(dates):
        low,high,liquid,et,snow=forcing[i];temp=(low+high)/2
        before=float(np.dot(cond.th,DZ)*1000+cond.surface_storage)
        wetness=residue_model.update_wetness(wetness,rain[i])
        residue=residue_model.decay(residue,residue_k,temp,wetness)
        surface=-math.expm1(-residue)
        rye_cc=min(1.,rye/2000) if live else 0.
        shade=1-(1-.5*surface)*(1-rye_cc)
        for mgmt in (p.FieldMngt,p.FallowFieldMngt):
            mgmt.mulches=bool(shade);mgmt.mulch_pct=100*shade;mgmt.f_mulch=1.
        active=plant is not None and not cond.crop_dead and not cond.crop_mature and day<=_date(following,"08-31")
        # All control inputs exclude today's rain, temperature and crop state.
        depth=0.
        policy_active=policy_start_year is None or day.year>=policy_start_year
        if active and policy_active and (benchmark or alpha<1) and (day.month>=3 and day.year==following):
            depth=float(irrigation(1,targets,100,cap,0,np.empty((0,2)),0,100000,max(1,cond.growth_stage),
                cond.irr_cum,cond.e_pot,cond.t_pot,max(native.Zmin,cond.z_root),cond.th,max(1,cond.dap),
                cond.time_step_counter,native,p.Soil.Profile,p.Soil.z_top,True,0.,0.)[3])
        p.IrrMngt.depth=depth; p.IrrMngt.MaxIrr=cap
        p.Soil.cn=_adjusted_cn(curve_number(active,"winter_wheat",1-(1-surface)*(1-rye_cc)))
        if active:
            today_gdd=growing_degree_day(native.GDDmethod,native.Tupp,native.Tbase,high,low)
            gdd+=today_gdd
            stage,chilling=advance_wheat(stage,chilling,temp,civil_daylength(day),emerg is not None,cultivar)
            if stage>=.4 and ts is None:ts=day
            if stage>=1 and anthesis is None:
                anthesis=day
                anthesis_gdd=gdd-cond.delayed_gdds
                anthesis_dap=max(1,cond.dap-cond.delayed_cds)
            if stage>=2 and phys is None:phys=day
            # Grain production cannot begin before anthesis. Use only today's
            # cumulative development. Native canopy emergence/vegetative growth
            # keeps its thermal clock. Shift onset, senescence and maturity together.
            if anthesis is None:
                native.HIstart=max(base["HIstart"],gdd+1)
                native.HIstartCD=cond.dap+2
            else:
                native.HIstart=anthesis_gdd;native.HIstartCD=anthesis_dap
            offset=native.HIstart-base["HIstart"]
            for k in ("Senescence","Maturity","HIend","FloweringEnd","CanopyDevEnd"):
                setattr(native,k,base[k]+offset)
        cond,p,model._outputs=solution_single_time_step(cond,p,clock,np.array([low,high,liquid,et]),model._outputs)
        if engine_module.UNSATURATED_FLOW:
            cond.th,_=redistribute(cond.th,engine.wp,engine.fc,DZ)
        flux=model._outputs.water_flux[i]
        I,Q,D,tile,cr,gw,E,Tr=map(float,flux[[6,8,9,10,11,12,13,15]])
        if harvest is not None and cover!="none" and not live and day>=max(harvest,_date(following,"09-15")):
            live=True;cover_seed=day
        rye_tr=0.
        if live and temp>0 and et>0:
            demand=min(et*max(.05,rye_cc),2*temp/WATER_PRODUCTIVITY_RYE,max(0.,1.2*et-E-Tr))
            rye_tr=_rye_uptake(cond,engine.wp,demand)
            rye+=WATER_PRODUCTIVITY_RYE*rye_tr
        stored=float(np.dot(cond.th,DZ)*1000+cond.surface_storage)
        error=stored-before-liquid-I-cr-gw+Q+D+tile+E+Tr+rye_tr
        if abs(error)>1e-6 or I>cap+1e-8:raise ArithmeticError(f"Wheat water balance or capacity failed on {day.date()}.")
        cash=float(np.clip(cond.canopy_cover,0,1)) if cond.growing_season else 0.
        if cond.growing_season:
            y=float(cond.DryYield)*1000;bio=float(cond.biomass)*10
            if emerg is None and cond.germination and cash>0:emerg=day
            if anthesis is not None:
                rooted=np.clip(max(native.Zmin,cond.z_root)-TOP,0,DZ)
                taw=np.dot(engine.fc-engine.wp,rooted)*1000
                av=np.dot(np.clip(cond.th-engine.wp,0,engine.fc-engine.wp),rooted)*1000
                pfrac=np.clip(.55+.04*(5-E-Tr),.1,.8)
                ks_min=min(ks_min,float(np.clip(av/(taw*(1-pfrac)),0,1)))
                if grain is None and cond.gdd_cum>=native.FloweringEnd:grain=day
                if grain is not None:heat+=max(0.,high-34.)
                if low<=-2 and not cond.crop_mature:
                    frost=day;cond.crop_dead=True
            if cond.crop_mature and mature is None:mature=day
            if cond.crop_mature or cond.crop_dead or day==_date(following,"08-31"):
                ended=day if ended is None else ended
            if stage>=2 and not cond.crop_mature and not cond.crop_dead:
                # Named external phenology stop, never label as native maturity.
                ended=day;cond.crop_dead=True
        if ended is not None and harvest is None and (day-ended).days>=10:
            harvest=day
            residue,residue_k=residue_model.add(residue,residue_k,"winter_wheat",max(0.,bio-y)*.00065)
            if tillage=="conventional":residue*=.30
        rows.append({"date":fmt(day),"canopy_species":"winter_wheat","canopy_planting":fmt(plant),"irrigation_mm":I,"precip_mm":float(rain[i]),"liquid_mm":float(liquid),
            "runoff_mm":Q,"drainage_mm":D+tile,"capillary_and_groundwater_mm":cr+gw,"evaporation_mm":E,
            "cash_transpiration_mm":Tr,"cover_transpiration_mm":rye_tr,"water_balance_error_mm":error,
            "snow_mm":float(snow),"water_storage_mm":stored,"cash_cover_fraction":cash,"rye_cover_fraction":min(1.,rye/2000) if live else 0.,
            "residue_cover_fraction":-math.expm1(-residue),"theta_0_30":float(np.dot(cond.th,DEPTH30)/.3),
            "temp_c":temp,"moisture_availability_fraction":float(np.clip(np.dot(cond.th-engine.wp,DEPTH30)/np.dot(engine.fc-engine.wp,DEPTH30),0,1))})
        if i+1<len(dates):
            clock,cond,p=update_time(clock,cond,p,model._weather,model.crop)
    record={"year":following,"crop":"winter_wheat","previous_crop":None,"planting_date":fmt(plant),"harvest_date":fmt(harvest),
        "sow_failed":plant is None,"emergence_date":fmt(emerg),"flowering_date":fmt(anthesis),"grain_fill_start_date":fmt(grain),
        "terminal_spikelet_date":fmt(ts),"vernalization_days":chilling,"wheat_phenology_cultivar":cultivar,
        "native_maturity_date":fmt(mature),"wheat_clock_maturity_date":fmt(phys),"native_termination_date":fmt(ended),
        "thermal_target_date":fmt(phys or mature),"first_killing_frost":fmt(frost),"first_autumn_killing_frost":None,
        "thermal_feasible":bool((phys or mature) and not frost),"thermal_feasible_before_median_freeze":None,
        "yield_dry_kg_ha":y,"biomass_dry_kg_ha":bio,"harvest_index":y/bio if bio>0 else None,"min_sensitive_Ks":ks_min,
        "grain_fill_degrees_above_34":heat,"residue_retention_fraction":1.,"cover_biomass_kg_ha":0.,
        "cover_seed_events":int(cover_seed is not None),"cover_termination_events":0,"cover_seeding_date":fmt(cover_seed),"cover_termination_date":None,
        "initial_state_source":"previous calendar year, standing wheat carryover",
        "crop_evidence_status":"regional cultivar parameter transfer; local wheat assessment pending"}
    return rows,record,{"water":_carry(cond),"snow":float(snow),"rye_live":live,"rye_biomass":rye,
                        "residue_index":residue,"residue_rate":residue_k,"residue_wetness_mm":wetness,"next_year":following+1,"source":"previous simulation year"}


def run_wheat_chain(engine, plan, first, last, mode="wet", *, capacity_mm=8., benchmark=False, cultivar="Arapahoe"):
    """One complete rotation-phase history including autumn wheat at both endpoints."""
    if "winter_wheat" not in plan.cycle:
        raise ValueError("Expected a cycle containing winter wheat.")
    if any(c=="winter_wheat" and plan.cycle[i-1] in ("winter_wheat","alfalfa") for i,c in enumerate(plan.cycle)):
        raise ValueError("Winter wheat needs a compatible annual predecessor.")
    warm=first-len(plan.cycle)
    if plan.crop(warm-first)=="winter_wheat":
        # A standing wheat crop requires the actual predecessor's autumn. At
        # the data boundary condition on the longest available complete seasons.
        warm=warm-1 if warm-1 in engine.frames else warm+1
    if warm not in engine.frames:raise ValueError("Insufficient preceding weather for winter rotation.")
    state=engine.initial_state(warm,mode)
    rows=[];year=warm
    while year<=last:
        crop,nxt=plan.crop(year-first),plan.crop(year-first+1)
        args=dict(irrigation_alpha=plan.alpha,tillage=plan.tillage,capacity_mm=capacity_mm,
                  previous_crop=plan.crop(year-first-1),sowing=plan.sowing,benchmark=benchmark,cover=plan.cover)
        if crop=="winter_wheat":raise RuntimeError("Wheat lacks its preceding autumn handoff.")
        if nxt=="winter_wheat":
            pair,state=run_wheat_pair(engine,year,crop,state,**args,cultivar=cultivar,
                                      first_year_only=year==last,policy_start_year=first)
            rows.extend(r for r in pair if first<=r["year"]<=last)
            year+=len(pair)
        else:
            if year<first:
                args.update(irrigation_alpha=1.,benchmark=False)
            row,state=engine.run_year(year,crop,state,**args)
            if year>=first:rows.append(row)
            year+=1
    if [r["year"] for r in rows]!=list(range(first,last+1)):
        raise ArithmeticError("Incomplete winter rotation chronology.")
    return rows,[warm,first-1]
