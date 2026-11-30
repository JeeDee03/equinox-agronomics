"""Validate farm settings before starting a long scenario run."""
from datetime import date
import math
from .plans import canonical, rotation_issue


def check(settings):
    for key in ("historical","future"):
        span=settings[key]
        if len(span)!=2 or any(type(v) is not int for v in span) or span[0]>=span[1]:
            raise ValueError(f"{key} must contain increasing integer years")
        if span[1]-span[0]+1<30:
            raise ValueError(f"The integrated carbon objective needs 30 complete years in {key}")
    if not settings["historical"][0]<=settings["climate_baseline_start"]<settings["historical"][1]:
        raise ValueError("Climate baseline must be within the complete historical years")
    for k in ("tail_weight","failure_limit","calendar_skip_limit","failed_model_share_limit"):
        if not 0<=settings[k]<=1:
            raise ValueError(f"{k} must be in [0, 1]")
    if settings.get("climate_guard_basis","relative") not in {"relative","absolute"}:
        raise ValueError("climate_guard_basis must be relative or absolute")
    if not 0<=settings.get("failure_margin_vs_reference",0.05)<=1:
        raise ValueError("failure_margin_vs_reference must be in [0, 1]")
    alpha=settings["irrigation_alpha"]
    if not alpha or 1 not in alpha or any(not 0<=a<=1 for a in alpha):
        raise ValueError("Irrigation alpha must lie in [0, 1] and include rainfed (1)")
    if not math.isfinite(settings["capacity_mm_day"]) or settings["capacity_mm_day"]<=0:
        raise ValueError("Capacity must be a positive number of net mm/day")
    if settings.get("unsown_cost_treatment","committed") not in {"committed","avoid_seed"}:
        raise ValueError("Unsown crop costs must use committed or avoid_seed")
    if not 0 < settings.get("maize_after_maize_factor", .86) <= 1:
        raise ValueError("The maize-after-maize yield factor must be greater than zero and at most one")
    scale=settings.get("irrigation_cost_scale",1.)
    if not math.isfinite(scale) or scale<0:
        raise ValueError("The irrigation cost multiplier must be finite and nonnegative")
    if not settings["initializations"] or len(set(settings["initializations"]))!=len(settings["initializations"]) or set(settings["initializations"])-{"wet","dry"}:
        raise ValueError("Choose unique wet and/or dry start bounds")
    from .site import load_site_file
    field = load_site_file(settings["site"]["file"])
    ref = field["reference_management"]
    if settings["site"].get("segment") and settings["site"]["segment"] not in {s["id"] for s in field["segments"]}:
        raise ValueError(f"Segment {settings['site']['segment']!r} is not defined in {settings['site']['file']}")
    from .site import reference_plan_fields
    fields = reference_plan_fields(field, settings["historical"][0])
    if fields["cycle"] != ("maize",) and rotation_issue(fields["cycle"]):
        raise ValueError(f"Reference rotation {fields['cycle']}: {rotation_issue(fields['cycle'])}")
    if fields["cover"] not in {"none","postharvest_rye","early_rye","early_rye_green"} or fields["tillage"] not in {"no_till","conventional"}:
        raise ValueError("Reference management uses an unknown cover or tillage mode")
    if not 0 <= fields["alpha"] <= 1:
        raise ValueError("Reference irrigation alpha must lie in [0, 1]")
    for k,v in settings["equipment"].items():
        if v is not None and type(v) is not bool:
            raise ValueError(f"Equipment availability for {k} must be true, false or null")
    if set(settings["covers"])-{"none","postharvest_rye","early_rye","early_rye_green"} or set(settings["tillage"])-{"no_till","conventional"}:
        raise ValueError("Unknown cover or tillage mode")
    if not settings["sowing"] or not settings["covers"] or not settings["tillage"]:
        raise ValueError("Choose at least one sowing, cover and tillage option")
    for v in settings["sowing"]:
        if v!="temperature":
            d=date.fromisoformat("2000-"+v)
            if not date(2000,2,1)<=d<=date(2000,6,10) or (d.month,d.day)==(2,29):
                raise ValueError("Use a fixed annual spring sowing date from February 1 through June 10")
    if any(not c or not isinstance(c,(list,tuple)) for c in settings["cycles"]):
        raise ValueError("Each configured rotation needs at least one crop")
    profiles={p["name"] for p in settings["management_profiles"]}
    if len(profiles)!=len(settings["management_profiles"]) or any(
            not p["name"] or not 0 <= p["min_ks"] <= 1 or not 0 <= p["max_yield_loss"] <= 1
            for p in settings["management_profiles"]):
        raise ValueError("Water profiles need distinct names and both protection limits in [0, 1]")
    if settings["required_water_profile"] and settings["required_water_profile"] not in profiles:
        raise ValueError("Water constraint profile not present in management_profiles")
    return settings
