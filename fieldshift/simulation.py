"""Generate restartable continuous native histories. Cache only exact physical inputs."""
import copy
import gzip
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .engine import DailyEngine, load_observed_weather
from .economics import DATA
from .site import input_files as site_input_files, physics_fingerprint as site_physics_fingerprint

PACKAGE = Path(__file__).resolve().parent
_worker = {}


def save_json(path, value, compressed=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with (gzip.open if compressed else open)(temp, "wt", encoding="utf-8") as out:
        json.dump(value, out, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    temp.replace(path)


def signature(settings, scenario_files):
    h = hashlib.sha256()
    h.update(json.dumps({k:settings[k] for k in ("historical","future","capacity_mm_day","initializations")},sort_keys=True).encode())
    h.update(site_physics_fingerprint().encode())
    for f in [PACKAGE / "engine.py", PACKAGE / "simulation.py", PACKAGE / "plans.py",
              *site_input_files(), DATA/"climate/noaa_mauna_loa.txt", PACKAGE/"forages.py", PACKAGE/"winter.py", PACKAGE/"residue.py", DATA/"soil/soil-crop-traits.json", DATA/"validation/frozen-sowing-trial.json", *sorted(scenario_files)]:
        h.update(f.name.encode())
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()[:24]


def chain_path(root, scenario, plan, kind):
    return Path(root) / scenario / (plan.id + "." + kind + ".json.gz")


def initialize(frames, settings, root):
    _worker.clear()
    _worker.update(frames=frames,settings=settings,root=root,engines={})


def state_physics(state):
    return {k:v for k,v in state.items() if k!="source"}


def simulate(task):
    plan, scenario, kind = task
    cfg = _worker["settings"]
    root = _worker["root"]
    path = chain_path(root,scenario,plan,kind)
    if path.exists():
        return
    engines = _worker["engines"]
    if scenario not in engines:
        engines[scenario] = DailyEngine(_worker["frames"][scenario])
    engine = engines[scenario]
    first,last = cfg["historical" if scenario=="historical" else "future"]
    warm = first-len(plan.cycle)
    if "winter_wheat" in plan.cycle:
        from .winter import run_wheat_chain
        rows = {}
        for mode in cfg["initializations"]:
            rows[mode],warm_span = run_wheat_chain(engine,plan,first,last,mode,
                        capacity_mm=cfg["capacity_mm_day"],benchmark=kind=="adequate")
        save_json(path,{"rows":rows,"identical_to_wet":[],"warmup":warm_span},True)
        return
    initial = {m:engine.initial_state(warm,m) for m in cfg["initializations"]}
    by_mode = {}
    identical = []
    for mode,state in initial.items():
        if mode=="dry" and "wet" in by_mode and state_physics(state)==state_physics(initial["wet"]):
            identical.append(mode)
            continue
        rows = []
        for year in range(warm,last+1):
            i = year-first
            row,state = engine.run_year(year,plan.crop(i),state,irrigation_alpha=plan.alpha if year>=first else 1.,
                        cover=plan.cover,tillage=plan.tillage,sowing=plan.sowing,previous_crop=plan.crop(i-1),
                        capacity_mm=cfg["capacity_mm_day"],benchmark=(kind=="adequate" and year>=first))
            if year>=first:
                rows.append(row)
        by_mode[mode] = rows
    save_json(path,{"rows":by_mode,"identical_to_wet":identical,"warmup":[warm,first-1]},True)


def completed_chain(root, scenario, plan, kind="plan"):
    with gzip.open(chain_path(root,scenario,plan,kind),"rt") as f:
        result=json.load(f)
    for m in result["identical_to_wet"]:
        result["rows"][m] = result["rows"]["wet"]
    return result["rows"]


def compute(settings,plans,frames,cache,workers):
    tasks = {}
    for scenario in frames:
        for p in plans:
            for plan,kind in ((p,"plan"),(p.rainfed(),"plan")):
                tasks[(scenario,plan,kind)] = (plan,scenario,kind)
            # The ideal delivery benchmark is separate from equipment-limited plans.
            if scenario=="historical":
                b=p.rainfed()
                tasks[(scenario,b,"adequate")]=(b,scenario,"adequate")
    pending=[t for t in tasks.values() if not chain_path(cache,t[1],t[0],t[2]).exists()]
    if not pending:
        return
    print(f"Simulating {len(pending)} continuous rotation and weather combinations.",flush=True)
    with ProcessPoolExecutor(max_workers=workers,initializer=initialize,initargs=(frames,settings,cache)) as pool:
        for i,_ in enumerate(pool.map(simulate,pending,chunksize=1),1):
            if i%20==0 or i==len(pending):
                print(f"Completed {i} of {len(pending)} combinations.",flush=True)
