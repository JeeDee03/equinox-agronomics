"""A shared field, one native daily water balance and one crop harvest record.

Amounts are delivered net mm and dry kg/ha. A temperature-triggered policy only reads
earlier days. Native calendar-day conversions use a frozen historical thermal normal.
"""
import copy
import importlib
from . import residue as residue_model
from importlib.metadata import version
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from aquacrop import AquaCropModel, Crop, InitialWaterContent, IrrigationManagement, Soil
from aquacrop.entities.co2 import CO2
from aquacrop.solution.biomass_accumulation import biomass_accumulation
from aquacrop.solution.growing_degree_day import growing_degree_day
from aquacrop.solution.irrigation import irrigation
from aquacrop.timestep.run_single_timestep import solution_single_time_step
from aquacrop.timestep.update_time import update_time
from .forages import AlfalfaStand, OAT_NATIVE, SPRING_CROPS, damaging_frost

DATA = Path(__file__).resolve().parents[1] / "data"
from .site import active_segment, active_site, resolve as _resolve
PROFILE = json.loads(_resolve(active_segment()["water_profile"]).read_text())
# Frozen West Central Iowa district sowing-policy estimates (1998–2015 fit).
SOWING = json.loads((DATA / "validation/frozen-sowing-trial.json").read_text())["crops"]
# Native profiles, site rooting cap, FAO-56 depletion fraction, first/last sowing
# dates, preceding five-day air temperature trigger and an operational harvest floor.
CROPS = {
    "maize": ("MaizeGDD", 1.7, 0.55, "04-20", "05-31", SOWING["maize"]["frozen_threshold_c"], "09-20"),
    "soybean": ("SoybeanGDD", 1.3, 0.50, "04-20", "05-31", SOWING["soybean"]["frozen_threshold_c"], "09-10"),
    "sorghum": ("SorghumGDD", 1.8, 0.55, "05-10", "06-10", 15.6, "09-10"),
    "sunflower": ("SunflowerGDD", 1.9, 0.45, "05-01", "06-10", 10, "09-10"),
}
CROPS.update(SPRING_CROPS)
SUPPORTED_CROPS = tuple(CROPS)
HYDRO = ("th", "thini", "th_fc_Adj", "surface_storage", "stage2", "w_stage_2",
         "w_surf", "evap_z", "day_submerged", "wt_in_soil", "z_gw")
MASS_TO_COVER = {"maize": .00030, "soybean": .00032, "sorghum": .00030,
                 "sunflower": .00021, "rye": .00065, "oats": .00065, "alfalfa": .00065}
DECAY = .97 ** (24 / 365.25)  # superseded by fieldshift.residue; kept for legacy comparisons
WATER_PRODUCTIVITY_RYE = 47.0  # kg shoot DM/ha/mm of transpiration (Iowa experiment)
DZ = np.array(PROFILE["soil_compartment_depths_m"])
TOP = np.cumsum(DZ) - DZ
DEPTH30 = np.clip(.3 - TOP, 0, DZ)
DEPTH100 = np.clip(1. - TOP, 0, DZ)  # weights for the 0-100 cm mean (SMAP root zone)
# Water uptake is restricted to the same shared soil column in early interseeding.
RYE_ROOT = np.clip(.50 - TOP, 0, DZ)

def _safe_biomass(*args):
    if args[9] <= 0:
        return (args[5], args[6]) if args[10] else (0, 0)
    return biomass_accumulation(*args)

# AquaCrop 3.1.0 divides Tr by ET0 on cold snow-covered days with an active crop.
importlib.import_module("aquacrop.timestep.run_single_timestep").biomass_accumulation = _safe_biomass


def load_observed_weather():
    from .climate import observed_co2
    frame = pd.read_csv(_resolve(active_site()["weather"]["historical"]), parse_dates=["date"])
    frame["co2_ppm"] = frame.date.dt.year.map(observed_co2())
    return frame


def _soil():
    soils = Soil("custom", dz=DZ.tolist(), cn=78)
    hs = PROFILE["horizons"]
    for h in hs:
        soils.add_layer((h["hzdepb_r"]-h["hzdept_r"])/100, h["theta_1500kPa"],
                        h["theta_33kPa"], h["theta_saturation_source_estimate"], h["ksat_r"]*86.4, 100)
    for i, depth in enumerate(TOP + DZ/2):
        j = next(i for i,h in enumerate(hs) if h["hzdept_r"] <= depth*100 < h["hzdepb_r"])
        h = hs[j]
        vals = (j+1,h["theta_1500kPa"],h["theta_33kPa"],h["theta_33kPa"],
                h["theta_saturation_source_estimate"], h["theta_1500kPa"]/2,h["ksat_r"]*86.4,100)
        soils.profile.loc[i,["Layer","th_wp","th_fc","th_fc_Adj","th_s","th_dry","Ksat","penetrability"]] = vals
    return soils


# NRCS TR-55 (1986) Table 2-2b, hydrologic soil group B (Monona and Ida are B).
# "Good" crop-residue condition means at least 20% of the surface covered; residue
# credit applies from 5% cover. Live rye counts as surface cover off-season.
CURVE_NUMBERS = {
    "fallow": ((0.05, 86), (0.20, 85), (2.0, 83)),       # bare / CR poor / CR good
    "row": ((0.20, 78), (2.0, 75)),                       # SR good / SR+CR good
    "small_grain": ((0.20, 75), (2.0, 73)),               # SR good / SR+CR good
    "legume": ((2.0, 72),),                               # close-seeded legumes, good
}
CROP_CLASS = {"oats": "small_grain", "winter_wheat": "small_grain", "alfalfa": "legume"}


def curve_number(active, crop, cover):
    """Unadjusted TR-55 curve number from land use and surface cover fraction."""
    table = CURVE_NUMBERS[CROP_CLASS.get(crop, "row") if active else "fallow"]
    return next(cn for limit, cn in table if cover < limit)


# Optional, off by default: modest effect in tools/validate_water.py (see docs/water-checks.md).
UNSATURATED_FLOW = False


def redistribute(th, wp, fc, dz):
    """Daily unsaturated flow between adjacent compartments below field capacity.

    AquaCrop moves water only above field capacity (drainage) and from a water
    table (capillary rise). Without a flux below field capacity, a band that roots
    dried stays at wilting point until every layer above it fills, and roots stop
    there. This adds the soil-water diffusivity flux of the DSSAT-CSM soil water
    module (Ritchie 1998): D = 0.88 exp(35.4 * mean extractable water) cm2/day,
    capped at 100 cm2/day, driven by the gradient of extractable water. Water is
    conserved; a transfer never reverses the gradient or lifts a layer above FC.
    Returns the updated array and the total water moved (mm).
    """
    th = th.copy()
    moved = 0.
    for i in range(len(th) - 1):
        j = i + 1
        if th[i] > fc[i] or th[j] > fc[j]:
            continue
        e1, e2 = max(0., th[i] - wp[i]), max(0., th[j] - wp[j])
        d1, d2 = dz[i] * 100, dz[j] * 100                       # cm
        dbar = min(100., 0.88 * math.exp(35.4 * (e1 * d1 + e2 * d2) / (d1 + d2)))
        flow = dbar * (e2 - e1) / ((d1 + d2) / 2)                # cm/day, + is upward
        equal = (e2 - e1) * d1 * d2 / (d1 + d2)                  # cm that equalizes the pair
        flow = min(flow, equal) if flow > 0 else max(flow, equal)
        if flow > 0:
            flow = max(0., min(flow, (fc[i] - th[i]) * d1, (th[j] - wp[j]) * d2))
        else:
            flow = -max(0., min(-flow, (fc[j] - th[j]) * d2, (th[i] - wp[i]) * d1))
        if flow:
            th[i] += flow / d1
            th[j] -= flow / d2
            moved += abs(flow) * 10
    return th, moved


def _full_profile_fc():
    """Field-capacity start for every soil horizon (a fixed [1,2,3] left deeper horizons empty)."""
    n = len(PROFILE["horizons"])
    return InitialWaterContent(wc_type="Prop", method="Layer", depth_layer=list(range(1, n + 1)), value=["FC"] * n)


def _adjusted_cn(cn):
    wet = cn * math.exp(.00673*(100-cn))
    return cn+(wet-cn)/3*(1-2*math.exp(-13.86 * PROFILE["slope_percent"]/100))


# AquaCrop maize stress overrides, calibrated by tools/calibrate_maize_stress.py
# against detrended Harrison County yields (see docs/water-checks.md).
# Continuous maize, pilot segment A, 1996-2015 calibration / 2016-2025 validation:
# relative-yield RMSE 0.34/0.44 -> 0.23/0.21; seasons below half the median 6 -> 1.
# Values stay inside AquaCrop's documented tolerance classes (stomatal closure
# "sensitive" 0.5; senescence "tolerant" 0.9); 1.85 m keeps roots inside the 2 m profile.
MAIZE_OVERRIDES = {"Zmax": 1.85, "p_up2": 0.5, "p_up3": 0.9}


def _crop(name, planting, native=False):
    profile, root, *_ = CROPS[name]
    coefficients = PROFILE["soybean"]["overrides"] if name == "soybean" else {}
    if name == "maize" and not native:  # legacy runs keep native AquaCrop parity
        coefficients = dict(MAIZE_OVERRIDES)
        root = coefficients.pop("Zmax", root)
    if name == "oats":
        coefficients = OAT_NATIVE
    return Crop(profile, planting_date=planting.strftime("%m/%d"), harvest_date="12/31",
                Zmax=root, **coefficients)


def _initial(mode="wet"):
    if mode not in ("wet","dry","FC","WP"):
        raise ValueError("Initialization must be wet (FC) or dry (WP).")
    return {"water": "FC" if mode in ("wet","FC") else "WP", "snow":0.0,
            "residue_index":0.0, "residue_rate":residue_model.rate("maize"), "residue_wetness_mm":residue_model.DEFAULT_WETNESS_MM,
            "rye_live":False, "rye_biomass":0.0,
            "source":"field-capacity seed" if mode in ("wet","FC") else "wilting-point seed"}


def _carry(cond):
    out = {}
    for key in HYDRO:
        value = getattr(cond,key)
        if isinstance(value,np.ndarray):
            value = value.tolist()
        elif isinstance(value,np.generic):
            value = value.item()
        out[key] = value
    out["thini"] = out["th"].copy()
    return out


def _date(year, monthday):
    return pd.Timestamp(f"{year}-{monthday}")


def _schedule(df, crop, sowing):
    year = int(df.date.iloc[0].year)
    if sowing != "temperature":
        d = _date(year,sowing)
        if not 2 <= d.month <= 7:
            raise ValueError("A spring cash crop requires a February–July sowing date.")
        return d, d
    _,_,_,lo,hi,threshold,_ = CROPS[crop]
    first, last = _date(year,lo), _date(year,hi)
    # A decision at the start of day t uses the five preceding complete days.
    past = ((df.tmin_c+df.tmax_c)/2).rolling(5).mean().shift(1)
    ok = df.loc[df.date.between(first,last) & (past>=threshold),"date"]
    return (ok.iloc[0] if len(ok) else None), first


def _year_weather(df, initial_snow):
    raw = df[["tmin_c","tmax_c","precip_mm","et0_mm"]].to_numpy()
    out = np.zeros((len(raw),5))
    snow = initial_snow
    for i,(low,high,rain,et) in enumerate(raw):
        temp = (low+high)/2
        solid = rain if temp <= 0 else 0.
        melt = min(snow+solid,3*max(0.,temp))
        snow += solid-melt
        out[i] = (low, high, rain-solid+melt, et if snow<=0 and temp>0 else 0., snow)
    return out


def _rye_uptake(cond, wp, demand):
    # Remove actual water, never more than the locally extractable amount.
    supply = np.maximum(cond.th - wp, 0)*RYE_ROOT*1000
    total = supply.sum()
    tr = float(min(total,max(0.,demand)))
    if tr > 0:
        cond.th -= tr * supply / total / (DZ*1000)
    return tr


class DailyEngine:
    def __init__(self, weather):
        if version("aquacrop") != "3.1.0":
            raise RuntimeError("The validated native daily adapter requires aquacrop==3.1.0.")
        df = weather.copy()
        required = {"date","tmin_c","tmax_c","precip_mm","et0_mm"}
        if missing := required-set(df):
            raise ValueError(f"Missing daily weather fields: {sorted(missing)}")
        df["date"] = pd.to_datetime(df.date)
        df = df.sort_values("date").reset_index(drop=True)
        if df.empty or df.date.duplicated().any() or not df.date.diff().dropna().eq(pd.Timedelta(days=1)).all():
            raise ValueError("Weather must be a nonempty, continuous series of unique dates.")
        physical = df[["tmin_c","tmax_c","precip_mm","et0_mm"]]
        if not np.isfinite(physical).all().all() or (df.tmin_c>df.tmax_c).any() or (physical[["precip_mm","et0_mm"]]<0).any().any():
            raise ValueError("Daily temperatures or water forcing outside schema.")
        if "co2_ppm" in df and (not np.isfinite(df.co2_ppm).all() or (df.co2_ppm<=0).any()):
            raise ValueError("Annual CO2 concentrations must be finite and positive.")
        self.frames = {int(y):g.reset_index(drop=True) for y,g in df.groupby(df.date.dt.year)}
        self.soil = _soil()
        self.wp,self.fc,self.sat = (self.soil.profile[k].to_numpy().copy() for k in ["th_wp","th_fc","th_s"])
        normal = load_observed_weather()
        normal = normal.loc[normal.date.dt.year.between(1984,2000)].copy()
        self.normal = normal.groupby(normal.date.dt.strftime("%m-%d"))[["tmin_c","tmax_c"]].mean()
        self.models = {}
        self._seeds = {}
        self._weather = {}
        self._dates = {}

    def initial_state(self, year, mode="wet"):
        """Condition each starting bound on the same alternating rainfed history."""
        if mode not in ("wet","dry"):
            raise ValueError("mode must be wet or dry")
        first = min(self.frames)
        if year not in self.frames: raise ValueError(f"No weather for {year}")
        # Spin-up is reusable within a forcing. Never claim observed farm history.
        if (year,mode) in self._seeds:
            return copy.deepcopy(self._seeds[(year,mode)])
        state = _initial(mode)
        for y in range(first,year):
            if (y+1,mode) in self._seeds:
                state=self._seeds[(y+1,mode)]
                continue
            crop=("maize","soybean")[(y-first)%2]
            _,state=self.run_year(y,crop,state,sowing="05-05",irrigation_alpha=1.)
            self._seeds[(y+1,mode)]=state
        state=copy.deepcopy(state)
        state["source"]=f"{mode} seed, conditioned on rainfed maize/soybean, {first} through {year-1}" if year>first else state["source"]
        self._seeds[(year,mode)]=state
        return copy.deepcopy(state)

    def _prototype(self,year,name,sowing,legacy):
        key=(year,name,sowing,legacy)
        if key not in self.models:
            dates=self.frames[year].date
            normal=self.normal.loc[dates.dt.strftime("%m-%d")].to_numpy().copy()
            if legacy:
                normal=self.frames[year][["tmin_c","tmax_c"]].to_numpy().copy()
            # If a late planting cannot reach the native model's auxiliary CD
            # milestones in the frozen normal, anchor that conversion to May 5
            # of the *same observed normal*. Real daily weather and GDD stay intact.
            template_crop=_crop(name,sowing,legacy)
            start=int((sowing-dates.iloc[0]).days)
            required=template_crop.Maturity
            accumulated=sum(growing_degree_day(template_crop.GDDmethod,template_crop.Tupp,
                template_crop.Tbase,high,low) for low,high in normal[start:])
            if not legacy and accumulated<=required:
                reference_offset=int((_date(year,"05-05")-dates.iloc[0]).days)
                normal=np.roll(normal,start-reference_offset,axis=0)
            if not legacy and start>int((_date(year,"06-10")-dates.iloc[0]).days):
                raise ValueError("Sowing after June 10 is outside the supported thermal calendar.")
            frame=pd.DataFrame({"MinTemp":normal[:,0],"MaxTemp":normal[:,1],
                                "Precipitation":0.,"ReferenceET":1.,"Date":dates})
            co2=None
            if not legacy and "co2_ppm" in self.frames[year]:
                annual=self.frames[year].co2_ppm
                if annual.max()-annual.min()>1e-5:
                    raise ValueError("Expected one annual CO2 concentration per year.")
                co2=CO2(constant_conc=True,current_concentration=float(annual.iloc[0]))
            elif year>2025:
                raise ValueError("Future weather requires an explicit CO2 scenario.")
            irrigation_mgmt=IrrigationManagement(5,depth=0,MaxIrr=8,AppEff=100)
            model=AquaCropModel(f"{year}/01/01",f"{year}/12/31",frame,copy.deepcopy(self.soil),
                _crop(name,sowing,legacy),_full_profile_fc(),
                irrigation_management=irrigation_mgmt,co2_concentration=co2,off_season=True)
            model._initialize()
            model._clock_struct.time_span=model._clock_struct.time_span.append(pd.DatetimeIndex([_date(year+1,"01-01")]))
            if len(self.models)>=45:
                self.models.pop(next(iter(self.models)))
            self.models[key]=model
        return copy.deepcopy(self.models[key])

    def run_year(self,year,crop,state,*,irrigation_alpha=1.,cover="none",tillage="no_till",
                 sowing="temperature",previous_crop=None,capacity_mm=8.,benchmark=False,
                 trace=False,legacy=False,retention=1.0,checkpoint_dates=()):
        """Return one unique annual record and next Jan 1 physical state.

        previous_crop is accepted for the common contract. The economics/rotation
        layer applies the predecessor penalty once, after this native grain yield.
        """
        if crop not in CROPS: raise ValueError(f"Unsupported spring crop: {crop}")
        if cover not in ("none","postharvest_rye","early_rye","early_rye_green"): raise ValueError("Unknown cover strategy")
        if tillage not in ("no_till","conventional"): raise ValueError("Unknown tillage")
        if not 0<=irrigation_alpha<=1 or not 0<=retention<=1 or not np.isfinite(capacity_mm) or capacity_mm<=0:
            raise ValueError("Invalid irrigation, residue retention, or capacity.")
        if legacy and (cover!="none" or tillage!="no_till" or sowing=="temperature"):
            raise ValueError("Legacy neutral run requires fixed sowing and no cover.")
        if isinstance(state,str): state=_initial(state)
        state=copy.deepcopy(state)
        if state.get("next_year",year)!=year:
            raise ValueError("A carried field state must resume on the immediately following January 1.")
        df=self.frames[year]
        if len(df)!=(366 if _date(year,"01-01").is_leap_year else 365):
            raise ValueError(f"Complete year required: {year}")
        skey=(year,crop,sowing)
        if skey not in self._dates:self._dates[skey]=_schedule(df,crop,sowing)
        plant,earliest=self._dates[skey]
        old_stand = state.get("alfalfa_stand", {})
        if old_stand and crop == "alfalfa":
            # No reseeding of an established stand. Spring green-up uses past
            # air temperatures; this operational trigger is a scenario input.
            past = ((df.tmin_c + df.tmax_c) / 2).rolling(5).mean().shift(1)
            starts = df.loc[(df.date >= _date(year, "03-01")) & (past >= 5), "date"]
            plant = starts.iloc[0] if len(starts) else None
        forage = AlfalfaStand(plant, old_stand) if crop == "alfalfa" else None
        native_plant=plant if plant is not None else earliest
        model=self._prototype(year,crop,native_plant,legacy)
        p=model._param_struct
        n=p.Seasonal_Crop_List[0]
        if forage is not None:
            forage.seed_roots(n)
        if plant is None: model._clock_struct.planting_dates[0]=_date(year+1,"01-01")
        cond=model._init_cond
        water=state["water"]
        if isinstance(water,dict):
            for k,v in water.items():
                setattr(cond,k,np.array(v,dtype=float) if k in ("th","thini","th_fc_Adj") else v)
        elif water=="WP":
            cond.th=self.wp.copy()
            cond.thini=self.wp.copy()
        elif water!="FC": raise ValueError("Unknown water seed")
        snow=state["snow"]
        wkey=year,snow
        if wkey not in self._weather:self._weather[wkey]=_year_weather(df,snow)
        forcing=self._weather[wkey]
        dates=df.date.tolist()
        rain=df.precip_mm.to_numpy()
        storage=lambda x:float(np.dot(x.th,DZ)*1000+x.surface_storage)
        start_storage=storage(cond)+snow
        residue=state["residue_index"]
        residue_k=state.get("residue_rate",residue_model.rate("maize"))
        wetness=state.get("residue_wetness_mm",residue_model.DEFAULT_WETNESS_MM)
        live=state["rye_live"]
        rye=state["rye_biomass"]
        germ=flower=grain=target=maturity=frost=harvest=ended=seed_day=termination=None
        yield_kg=biomass=thermal=0.
        seed_count=term_count=0
        cover_mass=0.
        sums=np.zeros(9)
        bins=np.zeros((24,7))
        half_precip=np.zeros(24)
        residual_max=event_max=0.
        sensitive_ks=1.
        potential_yield=0.
        cutoff=_date(year,"10-06")
        harvest_floor=_date(year,CROPS[crop][6])
        if cover=="early_rye_green":
            # Planting green: rye stays alive about a week after the cash crop is sown.
            terminate=(plant if plant is not None else earliest)+pd.Timedelta(days=7)
        else:
            terminate=earliest-pd.Timedelta(days=10 if crop=="maize" else 0)
        targets=np.full(4,100. if benchmark else 100*(1-irrigation_alpha))
        cap=1000. if benchmark else capacity_mm
        daily=[]
        checkpoints={}
        checkpoint_dates=frozenset(pd.Timestamp(d) for d in checkpoint_dates)
        crop_ended=False
        forage_residue_transferred = False
        for i,day in enumerate(dates):
            low,high,liquid,et,snow=forcing[i]
            temp=(low+high)/2
            before=storage(cond)
            last_cash=float(cond.canopy_cover) if cond.growing_season and not crop_ended else 0.
            if live and day==terminate:
                termination=day; term_count+=1; cover_mass+=rye
                residue,residue_k=residue_model.add(residue,residue_k,"rye",rye*MASS_TO_COVER["rye"])
                rye=0.; live=False
            if tillage=="conventional" and plant is not None and day==plant and not (forage and old_stand):
                residue*=.30
            wetness=residue_model.update_wetness(wetness,rain[i])
            residue=residue_model.decay(residue,residue_k,temp,wetness)
            ground=0. if legacy else -math.expm1(-residue)
            rye_cc=min(1.,rye/2000) if live else 0.
            # Residue extinction is shared with erosion. Live rye also shades exposed soil.
            effective_shade=1-(1-.5*ground)*(1-rye_cc)
            for mgmt in (p.FieldMngt,p.FallowFieldMngt):
                mgmt.mulches=bool(effective_shade)
                mgmt.mulch_pct=100*effective_shade
                mgmt.f_mulch=1.
            active=plant is not None and day>=plant and not crop_ended and not cond.crop_mature and not cond.crop_dead
            prior_active=active
            if legacy and day>=cutoff: active=False
            depth=0.
            if active and (irrigation_alpha<1 or benchmark):
                depth=float(irrigation(1,targets,100,cap,0,np.empty((0,2)),0,100000,
                    max(1,cond.growth_stage),cond.irr_cum,cond.e_pot,cond.t_pot,
                    max(n.Zmin,cond.z_root),cond.th,max(1,cond.dap),cond.time_step_counter,
                    n,p.Soil.Profile,p.Soil.z_top,True,0,0)[3])
            p.IrrMngt.depth=depth
            p.IrrMngt.MaxIrr=cap
            p.Soil.cn=_adjusted_cn(curve_number(active,crop,1-(1-ground)*(1-rye_cc)))
            if legacy and day==cutoff:model._clock_struct.harvest_dates[0]=day
            if plant is not None and day>=plant and not target:
                thermal+=growing_degree_day(n.GDDmethod,n.Tupp,n.Tbase,high,low)
                if thermal>=n.Maturity:target=day
            # Emerged crop exposed to a killing frost. Freeze loss is represented by
            # stopping subsequent native yield accumulation, without multiplying yield.
            kill=(not legacy and germ is not None and day>germ and prior_active
                  and damaging_frost(crop, day, low, thermal))
            if crop in SPRING_CROPS and day == plant:
                # Can reach emergence on day one; initialize the native seed canopy
                # before evaluating its logarithmic expansion equations.
                cond.cc0_adj = n.CC0
            cond,p,model._outputs=solution_single_time_step(cond,p,model._clock_struct,
                np.array([low,high,liquid,et]),model._outputs)
            if UNSATURATED_FLOW and not legacy:
                cond.th,_=redistribute(cond.th,self.wp,self.fc,DZ)
            model._init_cond=cond
            flux=model._outputs.water_flux[i]
            I,Q,D,tile,cr,gw,E,Tr=(float(flux[j]) for j in (6,8,9,10,11,12,13,15))
            is_growing=bool(cond.growing_season)
            cash=float(np.clip(cond.canopy_cover,0,1)) if is_growing else 0.
            if is_growing:
                yield_kg=float(cond.DryYield)*1000
                biomass=float(cond.biomass)*10
                potential_yield=float(cond.YieldPot)*1000
                if germ is None and cond.germination and cash>0:germ=day
                if flower is None and cond.gdd_cum>=n.HIstart:flower=day
                if grain is None and cond.gdd_cum>=n.HIstart+n.Flowering:grain=day
                if maturity is None and cond.crop_mature:maturity=day
                if n.HIstart<=cond.gdd_cum<=min(n.Maturity,n.HIstart+n.YldForm):
                    root=np.clip(max(n.Zmin,cond.z_root)-TOP,0,DZ)
                    taw=float(np.dot(self.fc-self.wp,root)*1000)
                    available=float(np.dot(np.clip(cond.th-self.wp,0,self.fc-self.wp),root)*1000)
                    ks_p=min(.8,max(.1,CROPS[crop][2]+.04*(5-(E+Tr))))
                    ks=min(1.,max(0.,available/(taw*(1-ks_p)))) if taw>0 else 1.
                    sensitive_ks=min(sensitive_ks,ks)
                if forage is not None:
                    forage.process_day(day, cond, n)
                    cash = float(np.clip(cond.canopy_cover, 0, 1))
                    if germ is not None:
                        depth = np.clip(max(n.Zmin, cond.z_root) - TOP, 0, DZ)
                        available = float(np.dot(np.clip(cond.th - self.wp, 0, self.fc - self.wp), depth))
                        capacity = float(np.dot(self.fc - self.wp, depth))
                        if capacity > 0:
                            sensitive_ks = min(sensitive_ks, min(1., available / (.45 * capacity)))
                if kill:
                    frost=day; cond.crop_dead=True
                if cond.crop_dead or cond.crop_mature or kill or (legacy and day==cutoff):
                    if ended is None: ended=day
                    crop_ended=True
            # Sowing in standing maize gets only exposed light. If native growth ends
            # early, postharvest sowing still waits for the operational harvest.
            if forage is not None and not forage_residue_transferred and (ended is not None or day==dates[-1]):
                residue, residue_k = residue_model.add(residue, residue_k, crop, forage.standing * retention * MASS_TO_COVER[crop])
                forage_residue_transferred = True
            if forage is None and plant is not None and harvest is None:
                operation_ready=ended is not None and day>=harvest_floor and (day-ended).days>=14
                if operation_ready or day==dates[-1]:
                    harvest=day
                    if not legacy:
                        residue,residue_k=residue_model.add(residue,residue_k,crop,max(0.,biomass-yield_kg)*retention*MASS_TO_COVER[crop])
                        if tillage=="conventional":residue*=.30
            early=cover in ("early_rye","early_rye_green") and crop=="maize" and day==_date(year,"09-01")
            after_harvest=harvest==day and cover!="none"
            if not live and (early or after_harvest):
                live=True;rye=0.;seed_count+=1;seed_day=day
            cover_tr=0.
            if live and temp>0 and et>0:
                # One shared radiation/water budget. 0.05 is the establishment
                # demand fraction; 2 kg/ha/GDD is a transfer scenario, not a fit.
                open_sky=1-max(cash,last_cash)
                demand=min(et*open_sky*max(.05,rye_cc),2*max(0.,temp)*open_sky/WATER_PRODUCTIVITY_RYE,
                           max(0.,1.2*et-E-Tr))
                cover_tr=_rye_uptake(cond,self.wp,demand)
                rye+=WATER_PRODUCTIVITY_RYE*cover_tr
            rye_cc=min(1.,rye/2000) if live else 0.
            after=storage(cond)
            residual=after-before-liquid-I-cr-gw+Q+D+tile+E+Tr+cover_tr
            residual_max=max(residual_max,abs(residual));event_max=max(event_max,I)
            if abs(residual)>1e-6 or I>cap+1e-8 or np.any(cond.th>self.sat+1e-6) or np.any(cond.th<0):
                raise ArithmeticError(f"Daily water balance, storage or capacity failed on {day.date()}.")
            sums += (I,rain[i],liquid,Q,D+tile,cr+gw,E,Tr,cover_tr)
            theta=float(np.dot(cond.th,DEPTH30)/.3)
            frac=float(np.clip(np.dot((cond.th-self.wp),DEPTH30)/np.dot(self.fc-self.wp,DEPTH30),0,1))
            b=2*(day.month-1)+int(day.day>=16)
            half_precip[b]+=rain[i]
            bins[b]+=(1,cash,rye_cc,-math.expm1(-residue) if not legacy else 0.,theta,temp,frac)
            if trace:
                daily.append({"date":day.date().isoformat(),"irrigation_mm":I,"precip_mm":rain[i],"liquid_mm":liquid,
                    "snow_mm":snow,"water_storage_mm":after,"runoff_mm":Q,"drainage_mm":D+tile,
                    "capillary_and_groundwater_mm":cr+gw,"evaporation_mm":E,"cash_transpiration_mm":Tr,
                    "cover_transpiration_mm":cover_tr,"theta_0_30":theta,"water_balance_error_mm":residual,
                    "cash_cover_fraction":cash,"rye_cover_fraction":rye_cc,
                    "residue_cover_fraction":-math.expm1(-residue) if not legacy else 0.,
                    "temp_c":temp,"moisture_availability_fraction":frac,
                    "root_depth_m":float(cond.z_root),"theta_0_100":float(np.dot(cond.th,DEPTH100)),"canopy_cover":float(cond.canopy_cover)})
            if day in checkpoint_dates:
                checkpoints[day.date().isoformat()]={"water":_carry(cond),"snow":float(snow),
                    "residue_index":residue,"residue_rate":residue_k,"residue_wetness_mm":wetness,"rye_live":live,"rye_biomass":rye,"as_of":day.date().isoformat(),
                    "source":"end-of-day shared field checkpoint"}
            if i+1<len(dates):
                model._clock_struct,cond,p=update_time(model._clock_struct,cond,p,model._weather,model.crop)
        s=dict(zip(("irrigation_mm","precip_mm","liquid_mm","runoff_mm","drainage_mm","capillary_and_groundwater_mm",
                    "evaporation_mm","cash_transpiration_mm","cover_transpiration_mm"),map(float,sums)))
        annual=after+snow-start_storage-sums[1]-sums[0]-sums[5]+sums[3]+sums[4]+sums[6]+sums[7]+sums[8]
        if abs(annual)>1e-5:raise ArithmeticError("Annual combined snow/soil/cover water balance failed.")
        indices=("cash_cover_fraction","rye_cover_fraction","residue_cover_fraction","theta_0_30","temp_c","moisture_availability_fraction")
        half_months=[{"month":i//2+1,"half":i%2+1,"days":int(x[0]),"precip_mm":float(half_precip[i]),**dict(zip(indices,map(float,x[1:]/x[0])))} for i,x in enumerate(bins)]
        fmt=lambda d:d.date().isoformat() if d is not None else None
        freeze_days=df.loc[(df.date.dt.month>=8)&(df.tmin_c<=-2),"date"]
        autumn=freeze_days.iloc[0] if len(freeze_days) else None
        thermal_feasible=target is not None and (frost is None or target<=frost) and (autumn is None or target<=autumn)
        record={"year":year,"crop":crop,"previous_crop":previous_crop,"planting_date":fmt(plant),"harvest_date":fmt(harvest),
                "sow_failed":plant is None,"emergence_date":fmt(germ),"flowering_date":fmt(flower),"grain_fill_start_date":fmt(grain),
                "native_maturity_date":fmt(maturity),"native_termination_date":fmt(ended),"thermal_target_date":fmt(target),
                "first_killing_frost":fmt(frost),"first_autumn_killing_frost":fmt(autumn),"thermal_feasible":bool(thermal_feasible),
                "thermal_feasible_before_median_freeze":bool(target is not None and target<cutoff),"yield_dry_kg_ha":yield_kg,
                "biomass_dry_kg_ha":biomass,"native_potential_yield_kg_ha":potential_yield,
                "harvest_index":yield_kg/biomass if biomass>0 else None,"min_sensitive_Ks":sensitive_ks,
                "cover_biomass_kg_ha":cover_mass,"cover_seed_events":seed_count,"cover_termination_events":term_count,
                "cover_seeding_date":fmt(seed_day),"cover_termination_date":fmt(termination),"residue_retention_fraction":retention,
                "half_months":half_months,"water_balance_error_mm":float(annual),"max_daily_balance_error_mm":residual_max,
                "maximum_daily_irrigation_mm":event_max,"initial_water_storage_mm":start_storage,
                "end_water_storage_mm":after+snow,"initial_state_source":state["source"],**s}
        if trace:record["daily"]=daily
        if checkpoints:record["checkpoints"]=checkpoints
        next_state={"water":_carry(cond),"snow":float(snow),"residue_index":residue,"residue_rate":residue_k,"residue_wetness_mm":wetness,"rye_live":live,
                    "rye_biomass":rye,"source":"previous simulation year","next_year":year+1}
        if forage is not None:
            forage.report(record, next_state)
        elif old_stand:
            record["terminated_perennial_root_c_0_30_mg_ha"] = old_stand["live_root_c_0_30_mg_ha"]
        return record,next_state
