"""Native oat parameter transfer and harvest management for a perennial alfalfa stand.

The shared daily engine owns water, photosynthetic biomass, and the dated soil
moisture record. This module owns field cutting, regrowth and stand bookkeeping.
"""
from dataclasses import dataclass, field

# Reference-date conversions use April 5 and the pre-evaluation 1984–2000 POWER
# normal. See docs/forages.md for calibration provenance and calendar transfers.
OAT_NATIVE = {
    "CCx": .87, "WP": 16.5, "Tbase": 3., "Tupp": 45.,
    "Kcb": 1.10, "HI0": .43, "PlantPop": 2778723., "SeedSize": .0068 / (2778723e-8),
    "p_up1": .12, "p_lo1": .54, "p_up2": .55, "p_up3": .90, "Zmin": .10,
    "Emergence": 20.2215, "MaxRooting": 648.8503, "HIstart": 648.8503,
    "Flowering": 211.1753, "Senescence": 937.6479, "Maturity": 1322.1553,
    "YldForm": 673.3050, "CGC": .105 * 60 / 648.8503, "CDC": .079 * 19 / (1322.1553 - 937.6479)
}

SPRING_CROPS = {
    "oats": ("BarleyGDD", 1.15, .55, "03-20", "04-25", 4.4, "07-01"),
    "alfalfa": ("AlfalfaGDD", 1.77, .55, "04-01", "04-30", 5., "08-31"),
}


def damaging_frost(crop, day, minimum_c, cumulative_gdd):
    if crop == "alfalfa":
        # Fall aboveground dormancy threshold. Winter crown mortality is uncalibrated.
        return day.month >= 8 and minimum_c <= -4.44
    if crop == "oats":
        threshold = -8.0 if cumulative_gdd < OAT_NATIVE["HIstart"] * .55 else -2.0
        return minimum_c <= threshold
    return minimum_c <= -2.0


@dataclass
class AlfalfaStand:
    """Manage harvests without replacing or reinitializing the field's water."""
    planting: object
    previous: dict
    cuts: list = field(default_factory=list)
    gross_removed: float = 0.0
    gross_potential_removed: float = 0.0
    standing: float = 0.0
    peak_root_depth: float = .30
    last_live_day: object = None
    first_cut_gdd: float = 0.0

    @property
    def age(self):
        return int(self.previous.get("years", 0)) + 1

    def seed_roots(self, native):
        # Restore surviving roots at stand green-up. No irrigation or field-capacity reset.
        self.peak_root_depth = max(native.Zmin, self.previous.get("root_depth_m", 0.0))
        native.Zmin = min(native.Zmax, self.peak_root_depth)

    def process_day(self, day, condition, native):
        self.standing = max(0.0, float(condition.biomass) * 10)
        self.last_live_day = day
        self.first_cut_gdd += max(0., (condition.temp_max + condition.temp_min)/2 - 5.)
        self.peak_root_depth = max(self.peak_root_depth, float(condition.z_root))
        if self.planting is None or not condition.germination or condition.canopy_cover <= .1:
            return
        if (day.month, day.day) > (8, 31):
            return
        previous_cut = self.cuts[-1]["date"] if self.cuts else self.planting.date()
        if not self.cuts and self.first_cut_gdd < 400:
            return
        interval = 35 if self.cuts else (60 if self.age == 1 else 0)
        if (day.date() - previous_cut).days < interval or self.standing <= 0:
            return
        # 90% shoot recovery per cut is a harvest scenario. The remaining
        # 10% are physical stubble; they remain in the stand until dormancy.
        removed = .90 * self.standing
        self.gross_removed += removed
        self.gross_potential_removed += .90 * max(0., float(condition.biomass_ns) * 10)
        self.cuts.append({"date": day.date(), "hay_dry_kg_ha": removed})
        self.standing -= removed
        condition.biomass *= .10
        condition.biomass_ns *= .10
        initial_cover = max(.01, min(.10, float(condition.canopy_cover) * .10))
        condition.canopy_cover = condition.canopy_cover_ns = initial_cover
        condition.ccx_act = condition.ccx_act_ns = initial_cover
        condition.ccx_w = condition.cc_prev = initial_cover
        condition.cc0_adj = initial_cover
        condition.t_early_sen = 0
        condition.gdd_cum = native.Emergence
        condition.delayed_gdds = 0
        condition.delayed_cds = 0
        native.Zmin = min(native.Zmax, self.peak_root_depth)

    def report(self, record, state):
        annual_production = self.gross_removed + self.standing
        # FAO GSOC MRV: living perennial roots stay out of SOC until termination.
        # Annual turnover (0.5 of live root C) is replaced within the growing stand.
        # The live-stock cap and 0–30 cm allocation are shared with the soil library.
        from .soil import _crop_traits
        trait = _crop_traits()["alfalfa"]
        initial = self.previous.get("live_root_c_0_30_mg_ha", 0.0)
        growth_target = min(trait["root_c_cap_mg_ha"], annual_production / 1000
                            * trait["root_shoot_ratio"] * trait["root_carbon_fraction"]) * trait["root_fraction_0_30"]
        final = max(initial, growth_target)
        established = self.last_live_day is not None and annual_production > 0
        turnover = .5 * (initial + final) / 2 if established else 0.
        first = self.cuts[0]["date"].isoformat() if self.cuts else None
        last = self.cuts[-1]["date"].isoformat() if self.cuts else None
        record.update(harvest_product="alfalfa hay, oven-dry matter", stand_year=self.age,
                      establishment_this_year=self.age == 1 and established,
                      harvest_events=[{"date": c["date"].isoformat(),
                                       "hay_dry_kg_ha": c["hay_dry_kg_ha"]} for c in self.cuts],
                      harvest_date=last, flowering_date=None, grain_fill_start_date=None,
                      harvest_index=(self.gross_removed / annual_production if annual_production else None),
                      yield_dry_kg_ha=self.gross_removed, biomass_dry_kg_ha=annual_production,
                      native_potential_yield_kg_ha=self.gross_potential_removed,
                      thermal_target_date=first, thermal_feasible=bool(self.cuts),
                      thermal_feasible_before_median_freeze=bool(self.cuts), native_maturity_date=None,
                      harvest_feasibility_basis="at least one actual managed forage cut",
                      initial_live_root_c_0_30_mg_ha=initial, end_live_root_c_0_30_mg_ha=final,
                      perennial_root_turnover_c_0_30_mg_ha=turnover,
                      perennial_root_growth_c_0_30_mg_ha=final-initial+turnover,
                      cash_residue_returned_kg_ha=self.standing * record["residue_retention_fraction"])
        if established or self.previous:
            state["alfalfa_stand"] = {"years": self.age, "root_depth_m": self.peak_root_depth,
                                      "live_root_c_0_30_mg_ha": final}
