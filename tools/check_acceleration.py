"""Compare separate native/NumPy runs, including complete traces and next states."""
import hashlib
import json
from pathlib import Path
import sys
from time import process_time
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from aquacrop.entities.soilProfile import SoilProfile
from fieldshift import acceleration
from fieldshift.engine import DailyEngine,load_observed_weather
from fieldshift.winter import run_wheat_pair


def fixture(n,rng):
    prof=SoilProfile(n)
    prof.dz=np.round(rng.uniform(.05,.2,n),2)
    prof.dzsum=np.cumsum(prof.dz)
    prof.th_fc=rng.uniform(.23,.4,n);prof.th_wp=rng.uniform(.08,.18,n)
    prof.th_s=rng.uniform(.42,.55,n);prof.th_dry=prof.th_wp/2
    return prof


def kernels():
    rng=np.random.default_rng(118604)
    cases=[]
    for n in (4,12,23,41):
        prof=fixture(n,rng)
        for i in range(751):
            zroot=rng.uniform(.04,float(prof.dzsum[-1])-.02)
            if i%12==0: zroot=float(rng.choice(prof.dzsum))-.01
            wp,fc,sat=prof.th_wp.copy(),prof.th_fc.copy(),prof.th_s.copy()
            th=[wp,fc,sat,rng.uniform(.01,.55,n)][i%4]
            top=float(prof.dzsum[rng.integers(0,n)])
            args=(prof,zroot,th,top,.12,float(i%17))
            a=acceleration.REFERENCE(*args);b=acceleration.root_zone_water(*args)
            if np.asarray(a).tobytes()!=np.asarray(b).tobytes():
                raise AssertionError(f"Kernel mismatch on n={n}, sample {i}: {a} vs {b}")
            cases.append(args)
    def bench(f):
        begin=process_time()
        for args in cases:f(*args)
        return process_time()-begin
    return {"soil_profiles":4,"cases":len(cases),"native_seconds":bench(acceleration.REFERENCE),
            "numpy_seconds":bench(acceleration.root_zone_water)}


def seasonal(engine):
    outputs=[]
    # Include cold/hot and wet/dry periods, opposite starting bounds,
    # unconventional crops, field operations, benchmark and counterfactual.
    crops=["maize","soybean","sorghum","sunflower","oats","alfalfa","alfalfa","maize"]
    for mode in ("FC","WP"):
        state=mode
        for index,crop in enumerate(crops):
            opts={"cover":"early_rye" if crop=="maize" else "postharvest_rye","tillage":"no_till",
                  "irrigation_alpha":1. if index%2 else .3,"benchmark":index==3,"trace":True}
            row,state=engine.run_year(2014+index,crop,state,**opts)
            outputs.append((row,state))
    pair,st=run_wheat_pair(engine,2019,"soybean","FC",irrigation_alpha=.5,trace=True)
    outputs.append((pair,st))
    return hashlib.sha256(json.dumps(outputs,sort_keys=True,allow_nan=False).encode()).hexdigest()


def main():
    measured={"kernel":kernels()}
    frame=load_observed_weather()
    # Use independent engines and prepopulate identical input model templates to
    # ensure initialization cache order cannot produce a spurious speedup.
    baseline,optimized=DailyEngine(frame),DailyEngine(frame)
    for mode in ("native","numpy"):
        if mode=="native":acceleration.disable()
        else:acceleration.enable()
        eng=baseline if mode=="native" else optimized
        start=process_time();h=seasonal(eng);seconds=process_time()-start
        measured[mode]={"seasonal_cpu_s":seconds,"all_output_sha256":h}
    acceleration.disable()
    if measured["native"]["all_output_sha256"]!=measured["numpy"]["all_output_sha256"]:
        raise AssertionError("Complete native/NumPy seasonal records differ.")
    measured["native_over_numpy_speedup"]=measured["native"]["seasonal_cpu_s"]/measured["numpy"]["seasonal_cpu_s"]
    measured["coverage"]="18 unique season simulations per backend; all daily fields, annual metrics and full soil states compared. Both modes start cold on independent engines."
    print(json.dumps(measured,indent=2),flush=True)
    if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(measured,indent=2)+"\n")
if __name__=="__main__":main()
