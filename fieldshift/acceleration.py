"""Optional numerically equivalent AquaCrop 3.1.0 root-zone storage implementation.

Enable once per worker before simulating. Sequential sums and per-cell rounding
reproduce the pinned reference implementation. All science inputs remain mutable.
"""
from importlib import import_module
from importlib.metadata import version
import hashlib
from pathlib import Path

import numpy as np

MODULES = ("aquacrop.solution.root_zone_water","aquacrop.solution.harvest_index",
           "aquacrop.solution.transpiration","aquacrop.solution.irrigation",
           "aquacrop.solution.canopy_cover","aquacrop.timestep.run_single_timestep")
source = import_module(MODULES[0])
REFERENCE = source.root_zone_water


def _sum(values):
    # np.sum uses a pairwise tree; AquaCrop adds each cell left to right.
    return float(np.add.accumulate(values)[-1]) + 0.0


def root_zone_water(prof, z_root, theta, z_top, minimum_root, aer):
    # Native preconditions deliberately retain original error and dtype behavior.
    arrays=(theta,prof.dz,prof.dzsum,prof.th_s,prof.th_fc,prof.th_wp,prof.th_dry)
    if any(not isinstance(a,np.ndarray) or a.ndim!=1 or a.dtype!=np.float64 for a in arrays):
        return REFERENCE(prof,z_root,theta,z_top,minimum_root,aer)
    depth = round(np.maximum(z_root,minimum_root),2)
    # Select the same first cell at or below the bottom of the effective root.
    matches = np.flatnonzero(prof.dzsum>=depth)
    if not len(matches) or depth<=0:
        return REFERENCE(prof,z_root,theta,z_top,minimum_root,aer)
    end=int(matches[0])+1
    dz=prof.dz[:end]
    weights=np.full(end,1000.)
    if prof.dzsum[end-1]>depth:
        weights[-1]=(1-((prof.dzsum[end-1]-depth)/dz[-1]))*1000
    def storage(arr):
        return _sum(np.round((weights*arr[:end])*dz,2))
    actual=max(storage(theta),0.)
    sat,fc,wp,dry=(storage(arr) for arr in (prof.th_s,prof.th_fc,prof.th_wp,prof.th_dry))
    aeration=storage(prof.th_s - aer/100)
    taw=max(fc-wp,0.)
    depletion=min(fc-actual,taw)
    top_taw,top_depletion=taw,depletion
    if depth>z_top:
        ztd=round(z_top,2)
        count=int(np.count_nonzero(prof.dzsum<=ztd))
        if count==0:
            return REFERENCE(prof,z_root,theta,z_top,minimum_root,aer)
        def top_storage(arr):
            return _sum((1000*arr[:count])*prof.dz[:count])
        top_fc,top_wp,top_act=top_storage(prof.th_fc),top_storage(prof.th_wp),max(top_storage(theta),0.)
        top_taw=max(top_fc-top_wp,0.)
        top_depletion=min(top_fc-top_act,top_taw)
    mm=depth*1000
    return actual,top_depletion,depletion,top_taw,taw,actual/mm,sat/mm,fc/mm,wp/mm,dry/mm,aeration/mm


def enable():
    digest=hashlib.sha256(Path(source.__file__).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    if version("aquacrop")!="3.1.0" or digest!="2e2284f027fad5bc4778d3cb2e858e70461760b5c98e24685b156142993efda3":
        raise RuntimeError("Exact numerical substitution requires the pinned AquaCrop 3.1.0.")
    for name in MODULES:
        module=import_module(name)
        if module.root_zone_water not in (REFERENCE,root_zone_water):
            raise RuntimeError(f"Unknown root-zone implementation already loaded in {name}.")
    for name in MODULES:
        import_module(name).root_zone_water=root_zone_water


def disable():
    for name in MODULES:
        module=import_module(name)
        if module.root_zone_water is root_zone_water:
            module.root_zone_water=REFERENCE
