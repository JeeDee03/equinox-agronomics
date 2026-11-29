"""Planning-level nitrogen accounting for a simulated rotation.

Three numbers per plan, all from parameters in data/soil/nitrogen.json:

* fertilizer N (kg/ha/yr): published rate guidance by crop and predecessor,
* harvested N (kg/ha/yr): removal coefficients times the simulated harvest,
* nitrate-loss index: INRS concentration reductions for the plan's practices,
  times the plan's modeled drainage. Divided by the reference plan's value it
  says how much nitrate leaves the root zone relative to today's management.

Crops outside the INRS evidence (wheat, oats for grain, sunflower, sorghum) get
no practice credit; for them the concentration is scaled by fertilizer N
relative to a maize-soybean rotation and the plan is flagged as approximate.
"""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
INRS_CROPS = {"maize", "soybean", "alfalfa"}


@lru_cache(maxsize=None)
def parameters():
    return json.loads((DATA / "soil/nitrogen.json").read_text())


def fertilizer_n(crop, previous_crop):
    table = parameters()["fertilizer_kg_n_ha"][crop]
    if crop != "maize":
        return table["value"]
    key = {"soybean": "after_soybean", "maize": "after_maize", "alfalfa": "after_alfalfa"}.get(previous_crop, "after_other")
    return table[key]["value"]


def harvested_n(crop, dry_kg_ha):
    return parameters()["grain_n_fraction_dry"][crop]["value"] * max(0.0, dry_kg_ha or 0.0)


def is_extended_rotation(cycle):
    return 4 <= len(cycle) <= 5 and sum(c == "alfalfa" for c in cycle) >= 2


def concentration_factor(cycle, cover):
    """Fraction of the maize-soybean nitrate-N concentration left after the plan's practices."""
    p = parameters()["nitrate_concentration_reduction"]
    factor = 1.0
    if cover in ("postharvest_rye", "early_rye", "early_rye_green"):
        factor *= 1 - p["rye_cover"]
    if is_extended_rotation(cycle):
        factor *= 1 - p["extended_rotation"]
    return factor


def maize_soybean_fertilizer():
    """Mean annual fertilizer N of a maize-soybean rotation (the INRS baseline system)."""
    return fertilizer_n("maize", "soybean") / 2


def summarize(seasons, cycle, cover):
    """Mean annual N terms over simulated seasons (any forcing or initialization mix)."""
    seasons = [s for s in seasons if s.get("crop")]
    if not seasons:
        return None
    n = len(seasons)
    fert = sum(fertilizer_n(s["crop"], s.get("previous_crop")) for s in seasons) / n
    removed = sum(harvested_n(s["crop"], s.get("adjusted_yield_dry_kg_ha", s.get("yield_dry_kg_ha"))) for s in seasons) / n
    drainage = sum(float(s.get("drainage_mm") or 0.0) for s in seasons) / n
    covered = set(cycle) <= INRS_CROPS | {"oats"} and (("oats" not in cycle) or is_extended_rotation(cycle))
    conc = concentration_factor(cycle, cover)
    if not covered:
        conc *= fert / maize_soybean_fertilizer()
    return {
        "fertilizer_kg_n_ha_year": fert,
        "harvested_kg_n_ha_year": removed,
        "drainage_mm_year": drainage,
        "concentration_factor": conc,
        "nitrate_loss_proxy": conc * drainage,
        "evidence": "INRS practice efficiencies" if covered else "approximate: crops outside INRS evidence; concentration scaled by fertilizer N",
    }


def relative_index(plan_summary, reference_summary):
    """Nitrate leaving the root zone relative to the reference plan (1.0 = same)."""
    if not plan_summary or not reference_summary or reference_summary["nitrate_loss_proxy"] <= 0:
        return None
    return plan_summary["nitrate_loss_proxy"] / reference_summary["nitrate_loss_proxy"]
