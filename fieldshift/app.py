"""Command-line entry point."""
import argparse
import json
from pathlib import Path
from pathlib import Path as _Path
from .configuration import check
from . import site as site_module

DATA = _Path(__file__).resolve().parents[1] / "data"


def main():
    p = argparse.ArgumentParser(description="Run integrated Field Shift experiments.")
    p.add_argument("--settings",type=Path,default=DATA.parent/"settings.json")
    p.add_argument("--output",type=Path,default=DATA.parent/"results")
    p.add_argument("--cache",type=Path,default=DATA.parent/".fieldshift-cache")
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--pilot",action="store_true",help="Run the smaller management comparison and forage panel.")
    p.add_argument("--catalog",action="store_true",help="Enumerate every allowed five-crop cycle; report unsupported ones.")
    p.add_argument("--prepare-history",action="store_true",help="Cache historical chains for a later complete run.")
    p.add_argument("--prepare-future",action="store_true",help="Cache the projection chains for a later complete run.")
    p.add_argument("--prepare-model",help="Build the cache for one published climate member, then return.")
    args=p.parse_args()
    cfg=check(json.loads(args.settings.read_text()))
    if args.pilot:
        cfg["screen_all_cycles"]=False
    site_module.select(cfg["site"]["file"], cfg["site"].get("segment"))
    field = site_module.active_site()
    ref_mgmt = field["reference_management"]
    # The report and farmer view read these keys from settings.site.
    cfg["site"] = {"id": field["id"], "latitude": field["latitude"], "longitude": field["longitude"],
                   "reference_cycle": ref_mgmt["cycle"], "reference_phase": ref_mgmt["phase"],
                   "management_observed": ref_mgmt["observed"],
                   "file": cfg["site"]["file"], "segment": site_module.active_segment(field)["id"]}
    # Import after selecting the field: the engine reads its water profile at import.
    from .engine import SUPPORTED_CROPS, load_observed_weather
    from .plans import make_plans, Plan
    from .simulation import compute, signature
    if args.workers<1:
        raise ValueError("At least one worker required")
    plans,excluded=make_plans(cfg,(*SUPPORTED_CROPS,"winter_wheat"),full_catalog=args.catalog)
    ref=Plan(("maize","soybean"),0,"none","no_till",1.0)
    # Keep both baseline phases for the county and weather comparison even when
    # the user's available equipment precludes adopting the benchmark.
    cfg["comparison_only_ids"]=[]
    for phase in (0,1):
        ref=Plan(("maize","soybean"),phase,"none","no_till",1.0)
        if ref not in plans:
            plans.append(ref)
            cfg["comparison_only_ids"].append(ref.id)
    # Independent calibration chains provide a frozen per-crop denominator with equal years.
    calibration=[]
    for crop in sorted({c for p in plans for c in p.cycle}):
        # Winter wheat requires an actual autumn predecessor. Both phases supply
        # all historical harvest years for its independent crop reference.
        if crop=="winter_wheat":
            calibration.extend(Plan(("soybean","winter_wheat"),i,"none","no_till",1.) for i in (0,1))
        else:
            calibration.append(Plan((crop,),0,"none","no_till",1.))
    histories={"historical":load_observed_weather()}
    hist_root=args.cache/signature(cfg,[])
    if not args.prepare_future and not args.prepare_model:
        compute(cfg,plans+calibration,histories,hist_root,args.workers)
    if args.prepare_history:
        return
    from .climate import load_future, MODELS
    import hashlib
    models = (args.prepare_model,) if args.prepare_model else MODELS
    future_roots = {}
    for name,frame in load_future(models=models).items():
        forcing = hashlib.sha256(name.encode()+frame.to_csv(index=False).encode()).hexdigest()[:16]
        future_roots[name] = args.cache/(signature(cfg,[])+forcing)
        compute(cfg,plans,{name:frame},future_roots[name],args.workers)
    if args.prepare_future or args.prepare_model:
        return
    from .assessment import assess
    from .report import write_report
    results=assess(cfg,plans,excluded,calibration,hist_root,future_roots,list(models),args.output)
    write_report(results,args.output)
    print(f"Report: {(args.output/'index.html').resolve()}",flush=True)
