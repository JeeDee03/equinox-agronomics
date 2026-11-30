# Water model checks and fixes (Stage 3)

Before Stage 3 the climate guard rejected 37 of 42 pilot plans on every segment. Every rejected
plan contains maize. The guard itself works as designed: a season fails when its
yield is below half the frozen reference yield, and a plan fails when more than
10% of historical seasons fail or more than a quarter of the future members do.
The cause sits upstream. The crop-water model loses maize in years when Harrison
County harvested a normal crop.

`python tools/validate_water.py SITE SEGMENT` reproduces the checks below. It runs
the site's observed rotation continuously from the usual spin-up and reports the
county yield match, the seasons below half the median yield, SMAP agreement and
the long-run water partition.

## What was wrong, and what changed

**1. The field-capacity start left deep horizons empty (bug, fixed).**
`InitialWaterContent` was built with `depth_layer=[1, 2, 3]`. A profile with more
than three horizons kept water content 0 in the rest. Pilot segment A has four
horizons, so 76–200 cm started bone dry in 1984 and refilled only through rare
drainage. Roots stop at a compartment at wilting point (standard AquaCrop
behaviour), so maize never reached the deep water. The start now fills every
horizon. The reference point (three horizons) and segment B (two) were not affected.

**2. Off-season runoff used a bare-fallow curve number (fixed).**
Outside the crop season the engine used CN 86, the value for bare fallow on
hydrologic group B. The curve number now follows NRCS TR-55 Table 2-2b and the
simulated surface cover (residue plus live rye):

| Land use | Cover < 5% | 5–20% | ≥ 20% (good) |
|---|---:|---:|---:|
| Fallow (off-season) | 86 | 85 | 83 |
| Row crop in season | 78 | 78 | 75 |
| Small grain in season | 75 | 75 | 73 |
| Alfalfa (close-seeded legume) | 72 | 72 | 72 |

The existing slope adjustment still applies. Mean runoff on A fell to 128 mm/yr.

**3. Cache signature missed `residue.py` (fixed).** Changing residue physics could
have reused stale simulations.

**4. Unsaturated redistribution (tested, off by default).** AquaCrop moves water
only above field capacity. A layer dried by roots stays dry until everything
above it fills. `engine.redistribute` adds the DSSAT-CSM diffusivity flux below
field capacity (Ritchie 1998), conserving water. On the pilot it removed one maize
failure year on A (2000) and one soybean failure, and moved the absolute SMAP
bias from −0.100 to −0.091 m³/m³. However, the anomaly correlation fell from 0.81
to 0.78. The gain is too small and mixed to change the validated AquaCrop
behaviour, so `UNSATURATED_FLOW = False`.

## Maize stress calibration

After the fixes above, the observed rotation on A still lost maize in 2000, 2003,
2006, 2012 and 2022. In 2022 the model gave 10 bu/acre where Harrison County
harvested 172. A daily trace showed the cause. The canopy closed normally; then a
hot, dry late July depleted the root zone, AquaCrop's maize canopy senesced to
zero and the crop was declared dead. The failures fall in years with high summer
reference ET (above 530 mm June–August) after a dry winter. In those years the
county lost at most 23% of trend yield (2012); in 30 years it never fell below 77%.

`tools/calibrate_maize_stress.py` runs continuous maize on a site segment from
1996 to 2025 and compares relative yields (simulated / median) with NASS county
yields divided by their linear trend. AquaCrop keeps the cultivar fixed, so only
year-to-year variation is compared. Calibration years are 1996–2015; 2016–2025
is held out. NASS data: `data/validation/county-yields-nass-harrison.json`;
all candidates: `data/validation/maize-stress-calibration.json`.

| Candidate (segment A) | RMSE cal. | RMSE val. | r val. | Seasons < half median |
|---|---:|---:|---:|---:|
| AquaCrop default (Zmax 1.7, p_up2 0.69, p_up3 0.69) | 0.34 | 0.44 | 0.57 | 6 |
| p_up3 0.95 only | 0.33 | 0.40 | 0.54 | 6 |
| Zmax 1.85 only | 0.34 | 0.45 | 0.57 | 6 |
| p_up2 0.5 only | 0.29 | 0.34 | 0.66 | 4 |
| **Zmax 1.85, p_up2 0.5, p_up3 0.9 (adopted)** | **0.23** | **0.21** | **0.70** | **1** |
| Zmax 1.85, p_up2 0.4, p_up3 0.9 | 0.22 | 0.20 | 0.72 | 1 |

The senescence threshold alone changes little. Earlier stomatal closure (water
saved in June for July) together with a slightly deeper root zone does most of
the work. The two best candidates are within noise of each other, so the one
closest to AquaCrop's defaults was adopted. Both values lie inside AquaCrop's
documented tolerance classes (stomatal closure "sensitive", senescence
"tolerant"). Rooting depth stays inside the 2 m profile. Legacy runs, the
native-parity regression, keep the defaults.

Result for the observed rotation (`tools/validate_water.py`): county maize RMSE
88 → 40 bu/acre and bias −17% → −1% on A (B: −5%). Seasons below half the median
fell to 3 of 20 (2006, 2012, 2022). 2012 really was the worst county year, but
the model still drops further than the county did.

## Relative climate guard

The guard previously failed a plan when more than 10% of its seasons fell below
half the frozen reference yield. On these soils that also fails today's rotation,
so it said little about the choice between plans. The guard is now relative by
default (`climate_guard_basis: "relative"`). A plan may fail at most
`failure_margin_vs_reference` (5 percentage points, about one season in twenty)
more often than the reference rotation under the same weather member. It is
never held to less than the 10% limit. The absolute verdict stays in the results
as `guard_pass_absolute`, and the per-member limits are reported. Systematic
model error then affects both sides of the comparison, and the guard answers
the farmer's question: is this plan riskier than what I do now?

## SMAP: the bias is an offset, not a dynamics error

Reference point, maize–soybean, 2015–2025, after the fixes
(`python tools/check_smap.py`):

| Window | Bias (m³/m³) | Pearson r | Anomaly r (seasonal cycle removed) | Standardized RMSE |
|---|---:|---:|---:|---:|
| Daily | −0.104 | 0.89 | 0.86 | 0.46 |
| Apr–Oct months | −0.109 | 0.91 | 0.87 | 0.42 |
| Held-out 2021–2025 months | −0.103 | 0.90 | 0.87 | 0.44 |

The 5–95% range is 0.13–0.27 m³/m³ in the model and 0.23–0.39 m³/m³ in SMAP L4.
The spreads are almost equal, and SMAP's wet end lies above the model's field
capacity. SMAP L4 runs its own soil parameters, so absolute water contents of
the two systems are not comparable. Soil-moisture validation therefore uses
anomalies or rescaled series (Reichle & Koster 2004). On that basis the model
tracks the satellite analysis well. SMAP cannot confirm or reject the
model's depletion depth, which is what drives the maize failures above.

Sources: [USDA NASS Quick Stats](https://quickstats.nass.usda.gov/) ·
[AquaCrop reference manual, crop parameters](https://www.fao.org/aquacrop/resources/referencemanuals/en/) ·
[NRCS TR-55](https://www.nrcs.usda.gov/sites/default/files/2022-10/TR55-Urban-Hydrology-for-Small-Watersheds.pdf) ·
Ritchie, J.T. (1998) Soil water balance and plant water stress, in *Understanding Options for Agricultural Production* ·
Reichle, R.H. & Koster, R.D. (2004) Bias reduction in short records of satellite soil moisture, *GRL* 31 ·
[County yields, ISU AgDM A1-12](https://www.extension.iastate.edu/agdm/crops/pdf/a1-12.pdf)
