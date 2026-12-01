# Integrated model and evidence

## Decisions and ownership

```mermaid
flowchart TD
    A[Site, observed weather and four projected climates] --> C[Daily crop and water simulation]
    B[Rotation, phase, sowing, tillage, cover and irrigation] --> C
    C --> D[One seasonal record of water, harvest, biomass and crop events]
    D --> W[Operating margin and incremental return per cubic metre]
    D --> S[Annual soil loss and 30-year soil carbon]
    D --> K[Relative yield and climate failure frequency]
    W --> F[Feasibility and Pareto comparison]
    S --> F
    K --> F
```

A plan is a repeating crop sequence, a starting phase, a sowing rule, a cover strategy, a tillage system and an irrigation trigger. The shared engine produces year-specific crop progress, moisture, canopy, biomass, dry harvest and actual irrigation. None of these outputs is set independently by the three scoring modules.

| Effect | Owner | Downstream use |
|---|---|---|
| Temperature, precipitation, snow, capillary rise, net water, drainage, runoff and evaporation | Daily crop–water core | Water ledger, growth, canopy and surface moisture |
| Crop development, water stress, flowering temperature response and physical yield | AquaCrop and shared event calendar | Soil residues, economics, climate and failed seasons |
| Crop predecessor | Economic and harvested-yield adjustment | One 0.86 maize-after-maize factor applied to realizable yield; no second predecessor or nitrogen bonus |
| Cover establishment, shared water withdrawal and termination | Shared calendar and soil water column | Rye biomass, ground cover, costs and water left for the next crop |
| Tillage and residue | Water and ground cover at field operations | Native evaporation, RUSLE-style protection and carbon inputs |
| Local weather exposure | Climate diagnostics | An optional cited slope can change realizable grain yield. Dormant wheat, flowering and grain fill use distinct events. Atmospheric humidity hours and pest scouting degree-days have no default monetary damage coefficient. |
| Soil carbon and erosion | Annual 0–30 cm carbon ledger and half-month erosion calculation | Soil objective and annual constraints; feedback from modeled carbon to hydraulic parameters requires local calibration |

For each calendar year the combined snow and soil budget is

```text
change in stored water = precipitation + delivered irrigation + upward inputs
                       - runoff - drainage - evaporation
                       - cash-crop transpiration - cover-crop transpiration.
```

A cross-year wheat crop occupies one physical soil profile through winter. A perennial alfalfa stand carries root carbon and depth across years. Native dry biomass, physical harvest, realized grain and retained residue are distinct fields. A grain-quality or empirical sale-yield adjustment does not destroy shoot carbon. No mechanistic nitrogen budget is active.

## Objectives

Define annual operating margin M as marketable production × the planning price minus base crop, harvest, cover and irrigation operating costs. Net depth I in mm corresponds to W = 10 I m³/ha. For each wet or dry initialization, compute

```text
Jwater = minimum over initializations of
         [sum_year (M_irrigated − M_same_plan_rainfed) / sum_year W_irrigated].
```

The rainfed counterpart uses the same crop order, phase, weather, sowing, tillage and cover. The denominator includes dry and wet years with their actual irrigation. When no water is delivered this ratio is undefined. A separate ideal-delivery run estimates yield loss and sensitive-stage stress for the optional water protections.

The soil objective measures the change in the two carbon pools over exactly thirty years. The loss limit applies independently each calendar year.

```text
A_y = K × LS × P × sum_half_month (R_period × soil_loss_ratio_period)
require A_y ≤ T for every year
Jsoil = SOC_after_30_years − SOC_at_start
```

Temperature, water availability, erosion enrichment and residue inputs enter the two-pool balance. The starting stock comes from the depth- and density-weighted survey horizons. Historical and future soil experiments share the same initial stock; they are controlled comparisons, with no implied measurement of the 2040 stock.

For each climate member and year, divide realized yield by the fixed native baseline median for the same crop. Let the lower-tail mean include exactly the worst 10% of the empirical distribution, with a fractional boundary year when needed.

```text
R = (1 − λ) × mean(relative yield) + λ × lower-tail mean(relative yield)
Jclimate = min(R_historical, 25th percentile of R_future across climate models)
```

A sowing failure, a failed thermal season or relative yield below one half counts as a failed crop year. The default guard tolerates failures in at most 10% of seasons in the baseline and allows at most 25% of the climate models to exceed that seasonal limit. Each model has equal standing within this selected ensemble. A member fraction is not a probability estimate. Since v1.0 the guard is relative by default: a plan may fail at most 5 percentage points more often than the reference rotation under the same weather member, and never less strictly than the 10% limit; the absolute verdict is kept as `guard_pass_absolute` ([water-checks.md](water-checks.md#relative-climate-guard)).

The decision layer maximizes annual margin, historical 30-year SOC change and climate resilience while minimizing annual irrigation. It preserves ties. For each plan the output includes separate initializations and phases, the benefits relative to the maize-first reference, and the reasons for failure. Annual prices and budgets remain constant so different revenue scenarios are not silently folded into a climate effect.

## Read one result

In the offline report, select **maize → soybean**, **postharvest rye**, **no till** and **irrigation α 0.5**. The four headline differences use the requested bare, rainfed, maize-first reference. The additional irrigation margin per m³ uses a different comparison: the same maize-first, rye-covered, no-till plan with its irrigation switched off. That pairing isolates the benefit of the delivered water. The rainfed structural climate score also uses the plan's own rainfed counterpart.

Each line of `season-ledger.jsonl.gz` refers to one plan, one weather series, one water initialization and one calendar year. Use the four fields `plan`, `forcing`, `initialization` and `year` to locate a record. A wheat harvest year in the ledger can include an autumn sowing date in the previous year. Each day's water flux belongs to its own calendar year.

| Question | Fields to inspect | Unit |
|---|---|---|
| How much irrigation reached the field? | `irrigation_mm`, `water_m3_ha`, `maximum_daily_irrigation_mm` | Net mm for year/day, and m³/ha for year |
| Was the cash crop planted and did it finish? | `planting_date`, `sow_failed`, `thermal_feasible`, `native_maturity_date`, `harvest_date` | Dates and flags |
| How much was harvested and valued? | `yield_dry_kg_ha`, `adjusted_yield_dry_kg_ha`, `market_units_ha` | Dry kg/ha, then local market unit/ha |
| How was the operating margin formed? | `revenue_usd_ha`, `field_cost_usd_ha`, `cover_cost_usd_ha`, `water_cost_usd_ha`, `margin_usd_ha` | USD/ha |
| Did storm-season protection change? | `half_months` includes cash, rye and residue cover fractions. `soil.erosion_mg_ha` and `soil.erosion_ratio` give annual soil loss and its ratio to tolerance. | Ground fraction (0–1), Mg soil/ha and dimensionless ratio |
| Did soil carbon increase? | `soil.soc_start_mg_c_ha`, `soil.soc_end_mg_c_ha`, `soil.retained_input_mg_c_ha`, `soil.mineralization_mg_c_ha`, `soil.eroded_c_mg_ha` | Mg C/ha for the top 30 cm |

The headline soil-carbon value is the end-of-year-30 stock minus the starting stock. Irrigation water, operating margin and carbon stocks answer different questions. In particular, a positive water return can accompany carbon loss or an annual erosion violation.

## Data and validation

- The NASA POWER weather grid, USDA soil component and USDA land-cover class represent different spatial supports. Their common point is fixed. Reproducibility of a mapped point does not identify a cropped land parcel. The nearby soil-pilot coordinates have separate records.
- The 30 distinct historical weather years give each carbon season one place in the accounting. Projected climate covers 31 crop years. Crop-specific early weather carries the physical warm-up. The partial 2026 archive stays separate.
- NASA NEX-GDDP-CMIP6 has already been statistically downscaled and bias-adjusted. The climate guide documents comparison with historical gridded weather, model availability, units, calendar gaps and the actual four-member screen. No new quantile mapping is applied by default.
- The water checks include predecessor-model regression, causal irrigation, wet/dry starts, equipment capacity, cover water competition, daily balance and calendar continuity. The soil tests include the annual tolerance even when mean loss is acceptable, missing tolerances, depth consistency, carbon conservation and distinct canopy roles.
- District crop progress and county/state yields give independent scale checks. The land-cover history at this point cannot label observed maize or soybean harvest dates. Calibration and validation errors, including a failed maturity fit, belong with the results.
- Planting-green rye carries literature yield penalties for the following maize (ISU 2017; Practical Farmers of Iowa). Experimental cases include winter wheat cultivar transfer, oats, alfalfa cutting, proxy settings for soil carbon turnover, and specialty-crop enterprise budgets from Nebraska. The released scenario can be run with these mechanisms. Site-specific advice requires local ground observations.

## Integration plan coverage

| Step | Implementation and evidence |
|---|---|
| 0. Source inventory | Bundled model versions, dated planning budgets, government data responses and checksums accompany the implementation. The original water model has saved regression fixtures. The team's soil and climate descriptions supplied their equations and pilot benchmarks. |
| 1. Field and constraints | [Experiment settings](../settings.json) fix the Iowa coordinate, maize-first reference, historical and future windows, equipment assumptions and protection profiles. |
| 2. Shared inputs | [Weather and crop specification](crop-water.md) documents depth, units, calendar and uptake. [Rainfall comparison](precipitation-check.md) shows monthly agreement and missing periods. |
| 3. Water, crops and events | One daily core computes crop state, snow, irrigation and water conservation. Cross-year wheat and continuous forage stands transfer physical state through calendar boundaries. |
| 4. Cover and residue | Native evaporation, living rye withdrawal, stover, seeding and termination share one season history. The [management experiment](management-sensitivity.md) varies rye growth, termination and delivery capacity. |
| 5. Soil | The [soil equations](soil.md) consume 24 half-month records per calendar year, test annual erosion and account for carbon in the top 30 cm. |
| 6. Economics | [Crop budgets](../data/economics/budgets.json) price the actual simulated harvest and operations. Each irrigated plan has its own rainfed control. |
| 7. Candidates | The generator checks cyclic crop transitions and return intervals, evaluates starting phases and applies equipment selections. |
| 8. Weather and phenology | The [climate specification](climate.md) names all four projections and the held-out data. Regional crop progress supplies planting checks. [Satellite checks](satellite-checks.md) distinguish pixel greenness and root-zone moisture from farm observations. |
| 9. Climate extensions | Winter wheat uses vernalization and photoperiod. Weather exposures and pest scouting indicators are available. Disease and pest yield adjustments require calibrated coefficients and are inactive in the published case. |
| 10. Decision and uncertainty | The report exposes all three strategy objectives, eligible trade-offs, initialization and phase effects, alternative price and soil assumptions, and model-omission diagnostics. |
| 11. Release | The offline dashboard, CSV, model scores and full season ledger use the same run. The release verifier checks their consistency. A separate score checker reconstructs the objectives from the annual records. |

[FAO AquaCrop](https://www.fao.org/aquacrop/en/) · [NASA NEX-GDDP-CMIP6](https://nccs.smce.nasa.gov/data-collections/nex-gddp-cmip6/) · [USDA RUSLE2](https://www.nrcs.usda.gov/resources/tech-tools/water-erosion-rusle2) · [USDA Cropland Data Layer](https://www.nass.usda.gov/Research_and_Science/Cropland/SARS1a.php) · [Iowa crop budgets](https://www.extension.iastate.edu/agdm/crops/pdf/a1-20_2026.pdf) · [Nebraska crop budgets](https://cap.unl.edu/crop-budget-reports/)
