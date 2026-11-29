# Water model checks and fixes (Stage 3)

The climate guard rejected 37 of 42 pilot plans on every segment. Every rejected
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

## What remains

After the fixes, the observed rotation on A still loses maize in 2000, 2003,
2006, 2012 and 2022: 5 of 20 maize seasons fall below half the median yield.
In 2022 the model gives 10 bu/acre against a county yield of 172 bu/acre.

A daily trace of 2022 shows the mechanism. Water now reaches the deep profile.
The canopy closes (91% cover in mid-July, 12 t/ha biomass), then a hot, dry
second half of July (14-day reference ET 98 mm, rain 8 mm, Tmax up to 40 °C)
drives the root zone past AquaCrop's maize senescence threshold. The canopy
collapses to zero, AquaCrop declares the crop dead, and yield stays near zero.
Real maize under the same weather wilts and loses yield but does not die. The
reference ET is plausible (June–August mean 5.2 mm/day).

This is AquaCrop's default maize stress calibration. It is not a site input
error, and the project does not tune it to seven county years. Consequences:

- The climate guard overstates maize failure risk on these soils. It therefore
  rejects maize rotations more often than the field record supports.
- The county screen fails for maize (bias −13% to −16% on the pilot segments).
- Comparisons between plans are fairer than the absolute failure rate, because
  every maize rotation sees the same weather and stress response.

Options for the team (water/climate owners): calibrate maize senescence and
stress parameters against a longer county record (NASS 1996–2025); or score
failures relative to the reference rotation in the same year rather than
against a frozen yield. Either choice changes Bora's and Yarkın's modules and
needs their decision.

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

Sources: [NRCS TR-55](https://www.nrcs.usda.gov/sites/default/files/2022-10/TR55-Urban-Hydrology-for-Small-Watersheds.pdf) ·
Ritchie, J.T. (1998) Soil water balance and plant water stress, in *Understanding Options for Agricultural Production* ·
Reichle, R.H. & Koster, R.D. (2004) Bias reduction in short records of satellite soil moisture, *GRL* 31 ·
[County yields, ISU AgDM A1-12](https://www.extension.iastate.edu/agdm/crops/pdf/a1-12.pdf)
