"""Hillslope erosion and a two-pool, 0–30 cm soil carbon ledger.

All inputs come from the same annual crop/water records. Erosion is a
RUSLE-style screening estimate of sheet and rill loss. See docs/soil.md.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date
from functools import lru_cache
import json
from math import atan, exp, expm1, isfinite, sin
from pathlib import Path
import xml.etree.ElementTree as ET


DATA = Path(__file__).resolve().parents[1] / "data" / "soil"
US_R_TO_SI = 17.02
US_K_TO_SI = 0.1317
SHORT_TON_ACRE_TO_MG_HA = 0.90718474 / 0.40468564224
HALVES = tuple((m, h) for m in range(1, 13) for h in (1, 2))


def _bounded(value, name, low=0, high=float("inf")):
    value = float(value)
    if not isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be finite and between {low} and {high}")
    return value


def _survey_records(filename):
    path = Path(filename)
    table = json.loads((path if path.is_absolute() else DATA / path).read_text())["Table"]
    return [dict(zip(table[0], row, strict=True)) for row in table[1:]]


def ls_factor(slope_pct, slope_length_m):
    """RUSLE McCool LS for moderate rill/interrill susceptibility, planar slope."""
    s = sin(atan(_bounded(slope_pct, "slope percent") / 100))
    length = _bounded(slope_length_m, "slope length", 1e-9)
    beta = (s / 0.0896) / (3 * s ** 0.8 + 0.56)
    m = beta / (1 + beta)
    steepness = 10.8 * s + 0.03 if slope_pct < 9 else 16.8 * s - 0.50
    return (length / 22.13) ** m * steepness


def load_site(site=None, segment=None):
    """Resolve one field segment: its survey component and the field's erosivity climate.

    Defaults to the active field and segment (see fieldshift.site). Slope,
    slope length and P come from the site file when given, otherwise from the
    survey component's representative values (P defaults to 1).
    """
    from .site import active_segment, active_site, resolve
    site = active_site() if site is None else site
    segment = active_segment(site) if segment is None else segment
    rows = _survey_records(resolve(segment["ssurgo_horizons"]))
    frags = {r["chkey"]: float(r["fragments_pct"])
             for r in _survey_records(resolve(segment["ssurgo_fragments"]))}
    dry_mass, om_mass, fc, wp = 0.0, 0.0, 0.0, 0.0
    for row in rows:
        dz = max(0.0, min(30, float(row["hzdepb_r"])) - float(row["hzdept_r"]))
        mass = dz * float(row["dbthirdbar_r"]) * 100 * (1 - frags[row["chkey"]] / 100)
        dry_mass += mass
        om_mass += mass * float(row["om_r"]) / 100
        fc += dz / 30 * float(row["wthirdbar_r"]) / 100
        wp += dz / 30 * float(row["wfifteenbar_r"]) / 100
    top = rows[0]
    # NRCS uses &und; as a custom escape for underscores in its XML export.
    obj = ET.fromstring(resolve(site["erosivity"]["rusle2_climate_xml"]).read_text().replace("&und;", "_"))
    values = {node.findtext("Name"): node.findtext("Data").split() for node in obj.findall("Flt")}
    months = [float(p) / 25.4 * float(ed) * US_R_TO_SI
              for p, ed in zip(values["PRECIP"], values["EROS_DENSITY_MONTHLY"], strict=True)]
    def override(key, survey):
        value = segment.get(key)
        return float(survey if value is None else value)
    return {
        "name": segment["name"] if len(site["segments"]) > 1 else site["name"],
        "site_id": site["id"], "segment_id": segment["id"],
        "latitude": float(segment["latitude"]), "longitude": float(segment["longitude"]),
        "component_key": top["cokey"],
        "slope_pct": override("slope_pct", top["slope_r"]),
        "slope_length_m": override("slope_length_m", top["slopelenusle_r"]),
        "k_si": float(top["kwfact"]) * US_K_TO_SI,
        "t_mg_ha_yr": float(top["tfact"]) * SHORT_TON_ACRE_TO_MG_HA,
        "topsoil_mass_mg_ha": dry_mass, "topsoil_om_mg_ha": om_mass,
        "top_horizon_mass_mg_ha": float(top["hzdepb_r"]) * float(top["dbthirdbar_r"]) * 100
            * (1 - frags[top["chkey"]] / 100),
        "theta_fc_0_30": fc, "theta_wp_0_30": wp, "p_factor": override("p_factor", 1.0),
        # Active-pool decay rate: the field's own calibration when the site file
        # records one, otherwise the Iowa plot-trial value.
        "k_ref": float((site.get("soil_calibration") or {}).get("k_ref", PLOT_TRIAL_K_REF)),
        "k_ref_source": (site.get("soil_calibration") or {}).get("method", "Iowa plot trial (Al-Kaisi & Kwaw-Mensah 2020)"),
        "monthly_r_si": months, "annual_r_si": float(values["R_FACTOR"][0]) * US_R_TO_SI,
        "monthly_erosivity_density_si_per_mm":
            [float(v) * US_R_TO_SI / 25.4 for v in values["EROS_DENSITY_MONTHLY"]],
    }


@lru_cache(maxsize=1)
def _crop_traits():
    return json.loads((DATA / "soil-crop-traits.json").read_text())


def _crop_name(name):
    name = name.lower().replace(" ", "_").replace("-", "_")
    return {"corn": "maize", "soy": "soybean", "soybeans": "soybean", "oat": "oats",
            "grain_sorghum": "sorghum", "winterwheat": "winter_wheat"}.get(name, name)


def erosion_gate(losses, tolerance):
    """Return an annual hard gate; unavailable T must never pass."""
    losses = [_bounded(value, "annual soil loss") for value in losses]
    if not losses:
        raise ValueError("At least one annual soil-loss estimate is required")
    if tolerance is None:
        return {"erosion_constraint": "unknown", "violation_count": None, "max_erosion_ratio": None}
    tolerance = _bounded(tolerance, "soil loss tolerance", 1e-12)
    count = sum(v > tolerance for v in losses)
    return {"erosion_constraint": "fail" if count else "pass", "violation_count": count,
            "max_erosion_ratio": max(losses) / tolerance}


def _carbon_inputs(row, trait, root_scale, alfalfa_root_scale=1.0):
    biomass = _bounded(row["biomass_dry_kg_ha"], "dry shoot biomass") / 1000
    grain = _bounded(row["yield_dry_kg_ha"], "physical dry harvest") / 1000
    if grain > biomass + 1e-8:
        raise ValueError("Dry harvest cannot exceed dry aboveground biomass")
    rye = _bounded(row["cover_biomass_kg_ha"], "terminated rye biomass") / 1000
    # The engine transfers retained residue once at harvest. Grain-quality
    # deductions to sales do not automatically reroute that grain into stover.
    stover = (biomass - grain) * _bounded(row.get("residue_retention_fraction", 1), "retention", 0, 1)
    if "cash_residue_returned_kg_ha" in row:
        stover = _bounded(row["cash_residue_returned_kg_ha"], "returned cash residue", 0,
                          (biomass - grain) * 1000 + 1e-6) / 1000
    roots = biomass * trait["root_shoot_ratio"] * trait["root_carbon_fraction"]
    if "root_c_cap_mg_ha" in trait:
        roots = min(roots, trait["root_c_cap_mg_ha"])
    crop_below = roots * (1 + trait["exudate_ratio"]) * trait["root_fraction_0_30"]
    if row.get("perennial_root_turnover_c_0_30_mg_ha") is not None:
        crop_below = _bounded(row["perennial_root_turnover_c_0_30_mg_ha"], "perennial turnover")
    if row.get("crop") == "alfalfa":
        crop_below *= alfalfa_root_scale
    # Terminated perennial roots are alfalfa roots, whatever crop follows.
    crop_below += _bounded(row.get("terminated_perennial_root_c_0_30_mg_ha", 0), "terminated roots") * alfalfa_root_scale
    rye_below = rye / 3.667 * .45 * 1.31 * _crop_traits()["cover_rye"]["root_fraction_0_30"]
    return (crop_below + rye_below) * root_scale, (stover + rye) * .45


def _fall_height(trait, days_after_planting):
    # USDA AH-703 Table 5-2, class or proxy at 15-day knots. Last knot carried forward.
    knots = trait["fall_height_ft"]
    position = max(0.0, days_after_planting / 15)
    i = min(int(position), len(knots) - 1)
    j = min(i + 1, len(knots) - 1)
    return (knots[i] + (position - i) * (knots[j] - knots[i])) * 0.3048


PLOT_TRIAL_K_REF = 0.04  # Al-Kaisi & Kwaw-Mensah (2020) conventional maize-soybean trend, Iowa


def evaluate_soil(seasons, site=None, tillage="no_till", *, k_ref=None, r_scale=1.0,
                  p_factor=None, erosivity_mode="climatology", cer=2.0, root_scale=1.0,
                  stable_fraction=.65, root_retention=.20, shoot_retention=.06,
                  om_to_c=.58, ls_scale=1.0, moisture_mode="available_water", alfalfa_root_scale=1.0):
    """Evaluate consecutive, unique calendar years; delta_soc_30 is year 30 exactly.

    Override site inputs explicitly for another field. Supplying an undefined
    tolerance produces an unknown gate. The fixed-depth SOC result is withheld
    if cumulative erosion exposes the next survey horizon.
    """
    site = load_site() if site is None else site
    rows = list(seasons)
    if not rows:
        raise ValueError("Soil accounting needs annual crop-season records")
    years = [r["year"] for r in rows]
    if years != list(range(years[0], years[0] + len(years))):
        raise ValueError("Soil accounting requires consecutive, unique years in order")
    tillage = tillage.lower().replace("-", "_")
    till_factor = {"no_till": .8, "reduced": .9, "conventional": 1.0}[tillage]
    if erosivity_mode not in {"climatology", "density_times_precipitation"}:
        raise ValueError("Unknown erosivity mode")
    if moisture_mode not in {"available_water", "neutral"}:
        raise ValueError("Unknown decomposition moisture response")
    k_ref = _bounded(site["k_ref"] if k_ref is None else k_ref, "k_ref")
    cer = _bounded(cer, "carbon enrichment ratio")
    root_scale = _bounded(root_scale, "root input multiplier")
    hr = _bounded(root_retention, "root retention", 0, 1)
    hs = _bounded(shoot_retention, "shoot retention", 0, 1)
    soil_mass = _bounded(site["topsoil_mass_mg_ha"], "0–30 cm soil mass", 1e-12)
    start_soc = _bounded(site["topsoil_om_mg_ha"], "0–30 cm organic matter") * _bounded(om_to_c, "OM carbon fraction", 0, 1)
    stable = start_soc * _bounded(stable_fraction, "initial stable pool fraction", 0, 1)
    active = start_soc - stable
    k = _bounded(site["k_si"], "soil erodibility")
    ls = ls_factor(site["slope_pct"], site["slope_length_m"]) * _bounded(ls_scale, "LS factor scale")
    p = _bounded(site["p_factor"] if p_factor is None else p_factor, "P factor", 0, 1)
    r_scale = _bounded(r_scale, "erosivity scale")
    monthly_r = site["monthly_r_si"]
    if len(monthly_r) != 12:
        raise ValueError("Twelve monthly erosivities are required")
    annual, cumulative_loss = [], 0.0
    annual_soc_30 = None
    for row in rows:
        year = row["year"]
        crop = _crop_name(row["crop"])
        trait = _crop_traits()[crop]
        periods = row["half_months"]
        if [(v["month"], v["half"]) for v in periods] != list(HALVES):
            raise ValueError("Expected all 24 half-months in calendar order")
        planted = date.fromisoformat(row["planting_date"]) if row.get("planting_date") else None
        annual_r = weighted_c = climate_response = live_crop_days = 0.0
        for v in periods:
            month, half = v["month"], v["half"]
            month_days = monthrange(year, month)[1]
            n = 15 if half == 1 else month_days - 15
            middle = date(year, month, 8 if half == 1 else 16 + (n - 1) // 2)
            cash = _bounded(v["cash_cover_fraction"], "cash canopy", 0, 1)
            cover = _bounded(v["rye_cover_fraction"], "rye canopy", 0, 1)
            residue = _bounded(v["residue_cover_fraction"], "soil-contact residue", 0, 1)
            if "canopy_components" in v:
                # A calendar year can contain a harvested cash crop followed by
                # autumn wheat. Interception uses each crop's own age and height.
                interception = summed_cover = 0.
                for comp in v["canopy_components"]:
                    area = _bounded(comp["cover_fraction"], "component cover", 0, 1)
                    age = (middle - date.fromisoformat(comp["planting_date"])).days
                    height = _fall_height(_crop_traits()[_crop_name(comp["crop"])], age)
                    interception += area * exp(-.34 * height)
                    summed_cover += area
                if abs(summed_cover - cash) > 1e-6:
                    raise ValueError("Species-specific covers must sum to the cash canopy")
            else:
                if cash > 0 and planted is None:
                    raise ValueError("Crop cover requires a known planting date")
                cash_height = _fall_height(trait, (middle - planted).days) if planted else 0
                interception = cash * exp(-.34 * cash_height)
            # Surface mulch is distinct dead material and acts at ground level.
            cc = 1 - interception - (1 - cash) * cover * exp(-.34 * .061)
            sc = exp(-.035 * residue * 100)
            slr = cc * sc
            if erosivity_mode == "climatology":
                r = _bounded(monthly_r[month - 1], "monthly erosivity") * n / month_days
            else:
                r = _bounded(v["precip_mm"], "half-month precipitation") * site["monthly_erosivity_density_si_per_mm"][month-1]
            r *= r_scale
            annual_r += r
            weighted_c += r * slr
            theta = _bounded(v["theta_0_30"], "0–30 cm water content", 0, 1)
            relative = (theta - site["theta_wp_0_30"]) / (site["theta_fc_0_30"] - site["theta_wp_0_30"])
            moisture = min(1.0, max(0.0, relative)) if moisture_mode == "available_water" else 1.0
            temp = _bounded(v["temp_c"], "air temperature proxy", -100, 80)
            climate_response += n * (2 ** ((temp - 10) / 10)) * moisture
            if cash > 0 or cover > 0:
                live_crop_days += n
        loss = weighted_c * k * ls * p
        cumulative_loss += loss
        days = (date(year + 1, 1, 1) - date(year, 1, 1)).days
        hazard = k_ref * till_factor * climate_response / days
        root_c, stover_c = _carbon_inputs(row, trait, root_scale, alfalfa_root_scale)
        retained = hr * root_c + hs * stover_c
        before = stable + active
        mineralization = active * (-expm1(-hazard))
        # Carbon enrichment applies to pre-step topsoil, and both pools lose
        # a proportional share. New inputs are credited at year end.
        erosion_c = min(before - mineralization, loss * before / soil_mass * cer)
        stock_pre_erosion = before - mineralization
        remaining = 1 - erosion_c / stock_pre_erosion if stock_pre_erosion else 1
        stable *= remaining
        active = (active - mineralization) * remaining + retained
        end = stable + active
        residual = end - (before + retained - mineralization - erosion_c)
        if abs(residual) > 1e-8 or min(stable, active) < -1e-10:
            raise ArithmeticError("Soil carbon balance failed")
        modeled_domain = cumulative_loss < min(soil_mass, site["top_horizon_mass_mg_ha"])
        ratio = loss / site["t_mg_ha_yr"] if site.get("t_mg_ha_yr") else None
        annual.append({"year": year, "crop": crop, "r_si": annual_r,
                       "weighted_cover_factor": weighted_c / annual_r if annual_r else None,
                       "erosion_mg_ha": loss, "erosion_ratio": ratio, "cumulative_erosion_mg_ha": cumulative_loss,
                       "root_c_input_mg_ha": root_c, "aboveground_c_input_mg_ha": stover_c,
                       "retained_input_mg_c_ha": retained, "mineralization_mg_c_ha": mineralization,
                       "eroded_c_mg_ha": erosion_c, "soc_start_mg_c_ha": before, "active_mg_c_ha": active,
                       "stable_mg_c_ha": stable, "soc_end_mg_c_ha": end,
                       "carbon_residual_mg_ha": residual, "within_fixed_profile_domain": modeled_domain,
                       "days_in_half_months_with_green_cover": live_crop_days})
        if len(annual) == 30 and modeled_domain:
            annual_soc_30 = end - start_soc
    return {"site": site["name"], "first_year": years[0], "last_year": years[-1],
            "years": len(years), "t_mg_ha_yr": site.get("t_mg_ha_yr"), "initial_soc_mg_c_ha": start_soc,
            "delta_soc_30_mg_c_ha": annual_soc_30, "delta_soc_mg_c_ha": end - start_soc if modeled_domain else None,
            "within_fixed_profile_domain": modeled_domain, "cumulative_erosion_mg_ha": cumulative_loss,
            "mean_erosion_mg_ha_year": cumulative_loss / len(annual),
            "max_carbon_residual_mg_ha": max(abs(r["carbon_residual_mg_ha"]) for r in annual),
            "erosivity_mode": erosivity_mode, "k_ref_per_year": k_ref, "ls": ls, "p": p,
            **erosion_gate([r["erosion_mg_ha"] for r in annual], site.get("t_mg_ha_yr")), "annual": annual}
