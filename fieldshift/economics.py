"""Constant-price scenario margins and matched incremental water returns."""
import json
from pathlib import Path
import math
from statistics import fmean
from .climate import apply_yield_modifiers

DATA = Path(__file__).resolve().parents[1] / "data"
BUDGET = json.loads((DATA / "economics/budgets.json").read_text())
ACRES_PER_HA = 10000 / 4046.8564224
KG_PER_LB = 0.45359237


RYE_BEFORE_MAIZE = 0.95
PLANTING_GREEN_MAIZE = 0.95

def budget_season(row, previous, plan, *, corn_factor=0.86, frozen=None, unsown="committed", water_cost_scale=1.0):
    crop = row["crop"]
    if crop not in BUDGET["prices"]:
        raise ValueError(f"No market price or unit for {crop}")
    grain = row["yield_dry_kg_ha"]
    if not math.isfinite(grain) or grain < 0 or grain > row["biomass_dry_kg_ha"] + 1e-5:
        raise ValueError("Dry marketable yield must fit within aboveground dry biomass")
    factor = corn_factor if crop == previous == "maize" else 1.0
    if crop == "maize" and row.get("cover_termination_events"):
        # Cereal rye before maize: about 5% lower yield when terminated >= 2 weeks
        # before planting (ISU 2017 ICM), and a further ~5% when planted green
        # (Practical Farmers of Iowa trials: planting green 95% of the recommended practice).
        factor *= RYE_BEFORE_MAIZE
        if row.get("cover_termination_date") and row.get("planting_date") and \
                row["cover_termination_date"] >= row["planting_date"]:
            factor *= PLANTING_GREEN_MAIZE
    quality = apply_yield_modifiers({**row, "adjusted_yield_dry_kg_ha":grain * factor}, frozen or {})
    adjusted = quality["adjusted_yield_dry_kg_ha"]
    price = BUDGET["prices"][crop]
    market = adjusted / ((1-price["moisture"]) * price["lb_per_unit"] * KG_PER_LB)
    if crop in ("maize", "soybean"):
        key = "soybean_break" if crop == "soybean" else ("maize_maize" if previous == "maize" else "maize_break")
        b = BUDGET["iowa"][key]
        base = b["base"]
        if plan.tillage == "no_till":
            base = b.get("no_till_base", base + b.get("no_till_delta", 0))
        field_cost = base * ACRES_PER_HA + b["harvest"] / b["units"] * market
    elif crop == "alfalfa":
        b = BUDGET["alfalfa"]
        establishment_attempt = row["stand_year"] == 1 and row["planting_date"] is not None
        establishment = (b["establishment_variable"] + b["establishment_labor"] +
                         (b["no_till_delta"] if plan.tillage=="no_till" else 0)) if establishment_attempt else 0
        fertility = b["fertilizer_first"] if row["stand_year"]==1 else b["fertilizer_established"]
        field_cost = (establishment + fertility + len(row["harvest_events"])*b["cut_cost"]) * ACRES_PER_HA
    else:
        b = BUDGET["nebraska"][crop]
        base = b["total"] - b["units"] * b["hauling_per_unit"]
        if plan.tillage == "conventional":
            base += sum(BUDGET["iowa"]["operations_usd_acre"][k] for k in ("disk","field_cultivator"))
        field_cost = base * ACRES_PER_HA + b["hauling_per_unit"] * market
    if unsown not in ("committed","avoid_seed"):
        raise ValueError("Unknown unsown cost scenario")
    # A no-sowing outcome has no yield-dependent harvest cost. Some inputs
    # may already have been purchased; give the itemized seed alternative.
    seed_alternative=0.0
    if row.get("sow_failed") and crop!="alfalfa":
        key=crop+"_"+plan.tillage if crop=="soybean" else crop
        seed_alternative=BUDGET["seed_usd_acre"][key]*ACRES_PER_HA
        if unsown=="avoid_seed":
            field_cost-=seed_alternative
    cb = BUDGET["cover"]
    # Early interseeding is into standing maize. Other cash crops use a drill.
    sow = cb["aerial_usd_acre"] if plan.cover in ("early_rye","early_rye_green") and crop=="maize" else cb["drilling_usd_acre"]
    cover_cost = ACRES_PER_HA * (row["cover_seed_events"] * (cb["seed_lb_acre"] * cb["seed_usd_lb"] + sow) +
                                  row["cover_termination_events"] * (cb["termination_pass_usd_acre"] + cb["termination_material_usd_acre"]))
    w = BUDGET["water"]
    volume = row["irrigation_mm"] * 10
    water_cost = 0.0
    if volume > 0:
        dollars = sum(w[k] for k in ("energy_usd_acre","repair_usd_acre","operator_usd_acre"))
        water_cost = dollars / w["reference_acre_inches"] / (254 / ACRES_PER_HA) * volume + w["connection_usd_acre"] * ACRES_PER_HA
        water_cost *= water_cost_scale
    revenue = market * price["price"]
    return {"adjusted_yield_dry_kg_ha": adjusted, "rotation_factor": factor, "climate_grain_factor":quality["climate_grain_factor"], "water_m3_ha": volume,
            "unsown_seed_cost_alternative_usd_ha":seed_alternative,"market_units_ha": market, "revenue_usd_ha": revenue, "field_cost_usd_ha": field_cost,
            "cover_cost_usd_ha": cover_cost, "water_cost_usd_ha": water_cost,
            "margin_usd_ha": revenue - field_cost - cover_cost - water_cost}


def paired_water(rows, rainfed):
    if [(r["year"],r["crop"]) for r in rows] != [(r["year"],r["crop"]) for r in rainfed]:
        raise ValueError("Irrigated and rainfed seasons must match")
    if any(r["water_m3_ha"] != 0 for r in rainfed):
        raise ValueError("Irrigation in the rainfed comparison")
    margin = fmean(x["margin_usd_ha"] for x in rows)
    delta = fmean(x["margin_usd_ha"] - rf["margin_usd_ha"] for x, rf in zip(rows, rainfed))
    water = fmean(x["water_m3_ha"] for x in rows)
    return {"margin_usd_ha_year":margin, "water_m3_ha_year":water,
            "extra_margin_usd_ha_year":delta,"water_roi_usd_m3":delta / water if water else None}
