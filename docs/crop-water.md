# The daily crop and water engine

The decision problem uses one soil profile at 41.7°N, 95.8°W. The reference rotation is maize followed by soybean. Every cash crop, both cover methods, the soil-carbon model and the climate score receive outputs from the same field and daily chronology. A simulation of cropping at this coordinate is a land-use scenario. The CDL check does not establish that a farmer planted that crop here.

## Weather and initial conditions

The delivered dataset contains 15,341 complete local-solar-time NASA POWER days from January 1, 1984 through December 31, 2025. The raw variables include maximum/minimum temperature, adjusted total precipitation, dew point, relative humidity, pressure, shortwave radiation and 2-m wind. Historical reference ET uses FAO-56 Penman–Monteith with elevation at the POWER grid point. Supplied CO₂ is NOAA's annual Mauna Loa concentration. The separate 2026 file contains 313 days with all required variables through November 10. A missing radiation observation on September 7 breaks the continuous series. The annual simulator requires a complete year. [NASA POWER](https://power.larc.nasa.gov/docs/services/api/temporal/daily/) · [FAO-56](https://www.fao.org/4/X0490E/x0490e00.htm)

The USDA dominant Monona component defines three source horizons, 0–18, 18–76 and 76–200 cm. The 23 numerical soil compartments preserve each horizon boundary. Wilting point, field capacity, saturation and conductivity are assigned at compartment midpoints. All profiles use the component's 25% slope. Survey values represent a dominant map component. Local soil measurements or farmer equipment records were unavailable. [USDA Soil Data Access](https://sdmdataaccess.nrcs.usda.gov/)

Each forcing starts from two bounds, with all horizons at field capacity or at wilting point. A common rainfed maize–soybean prehistory uses a fixed May 5 planting scenario. Snow water, soil moisture, surface storage, evaporation state, residues and surviving cover biomass carry forward. Each proposed cycle then conditions the field under the same rainfed policy over its pre-evaluation warm-up. The equipment-limited irrigation and water-adequate benchmark policies first activate on January 1 of the scored period. Each matched comparison starts with the same unpriced storage and standing crop. Stored results identify the actual available warm-up. Equal initial states are reused only when their physical contents match exactly.

## Snow and balances

The snow routine uses daily mean air temperature. On days at or below 0°C precipitation enters the snowpack. Daily melt is the smaller of the available snowpack and 3 times the positive temperature, in mm/day. Liquid rain plus melt enters AquaCrop. Snow cover or freezing daily mean temperature sets the effective atmospheric evaporation demand to zero in this simplified snow treatment. Snow physics omit sublimation, frozen-soil infiltration and refreezing.

The accounting identity, with each term in mm, is

```text
change in soil + surface + snow water
  = raw precipitation + delivered irrigation + capillary/groundwater inflows
    − runoff − deep/tile drainage − soil evaporation
    − cash-crop transpiration − rye transpiration
```

The daily liquid balance is checked to 0.000001 mm and the full annual balance to 0.00001 mm. Both are independent calculations from the native fluxes and saved physical states. Optional traces expose each day and the 0–30 cm water content. Net irrigation in mm is multiplied by 10 for m³/ha.

## Cash crops and irrigation

AquaCrop-OSPy 3.1.0 handles the daily cash-crop canopy, photosynthetic water productivity, biomass, harvest index, soil evaporation, infiltration, runoff, drainage and water stress. Thermal stage thresholds for soybean come from the native soybean calendar template converted using the 1984–2000 weather normal. Its 2,091.59°C-day maturity threshold is a climate-normal transfer. Maize uses the native 1,700°C-day template. Sorghum and sunflower retain generic native species profiles. Their crop-specific thresholds and transfer assumptions affect projected ranks. Oat and alfalfa have dedicated crop behavior described in [the forage specification](forages.md). [AquaCrop-OSPy](https://github.com/aquacropos/aquacrop) · [FAO AquaCrop](https://www.fao.org/aquacrop/overview/en/)

The spring policy tests the mean of the **five preceding completed days** inside the crop's sowing window. Maize and soybean use 14.75°C and 17.75°C as fitted regional management triggers, respectively. These use the West Central Iowa USDA district survey for 1998–2015. Mean absolute planting errors in the 2016–2025 holdout are 7.2 and 8.3 days. They describe the surveyed timing of planting across acreage. Sorghum and sunflower use trial thresholds of 15.6°C and 10°C. A fixed month-day is also supported. A missed window yields a failed season and retains all fallow water fluxes. The native model's auxiliary day-equivalent stage constants are calculated from the frozen historical temperature normal. If that normal lacks heat for a late-sown generic crop, the auxiliary conversion uses the same normal anchored on May 5. Real daily GDD and water calculations continue on the actual sow date.

For annual grain crops an emerged, still-growing crop exposed to a daily minimum at or below the configured killing temperature stops gaining yield. Grain already formed is retained. This truncation avoids charging another complete grain-fill loss. Emergence, flowering, native termination, native maturity flag, weather thermal target, frost and the operational harvest date are separate fields. Operational harvest includes a crop-specific earliest date and a 14-day dry-down assumption for the original spring crops. These harvest dates are simulated management events. Thermal feasibility is a climatic proxy and cannot establish observed physiological maturity.

The irrigation controller asks the native soil-moisture-target algorithm for a depth **before the day's weather is consumed**. It receives the last soil profile, root depth, past potential evaporation/transpiration and a known crop stage. The stage target is (100(1-α)) percent. At α = 1 the crop is rainfed. Other policies cap net delivery at the configured equipment capacity, 8 mm/day in the default trial. The water-adequate diagnostic uses a separate idealized cap of 1,000 mm/day to separate water-limited yield from the crop's climate and cultivar limitations. No pump-capacity estimate is implied for this site.

The model reports a reproductive-stage moisture diagnostic using FAO-style readily available water and the actual native water profile. It adjusts the tabulated depletion fraction with simulated daily E + Tr. This approximation is kept separate from the native crop stress response. The water strategy uses a paired rainfed counterfactual of the same cycle, phase, management and weather. For an initialization (η), its score is the ratio of mean extra margin to mean net irrigation volume, with the conservative score taken across initializations. Zero-water plans have no ratio. [FAO crop water stress](https://www.fao.org/4/x0490e/x0490e0e.htm)

## Living rye and residues

Postharvest rye is established after the actual modeled field operation. Early rye can instead start September 1 in standing maize. Other crop years use the postharvest option. At the following spring boundary, rye terminates ten days before the maize window opens or on the earliest allowed sowing date for other spring crops. This conservative operating rule avoids anticipating a future temperature trigger. Costs use actual seeding and termination events, which can occur in different calendar years. Wheat occupies its own autumn slot. A following rye can start in a free post-wheat autumn, from September 15.

The cover consumes water from the shared 0–0.5 m soil profile. Its light availability is the fraction left exposed by the larger of the current and previous cash canopy. The cover's transpiration is bounded by extractable soil water, temperature-driven growth, cover fraction and atmospheric demand remaining after the native crop and soil. Water removed from each compartment is proportional to its extractable storage; it cannot be extracted a second time. Aboveground rye dry matter increases by **47 kg/ha per mm of actual rye transpiration**, based on an Iowa study. The growth cap of 2 kg/ha per positive degree-day, 5% establishment demand, 2 Mg/ha full green cover, 0.5 m extraction depth and 1.2 reference-ET total-demand cap are transfer or scenario parameters. Heat, light and water limit the response. This is a simplified competition module and remains unvalidated for interseeded yield at this point. [Martínez-Feria et al., 2016](https://www.sciencedirect.com/science/article/abs/pii/S0378429016302027) · [Iowa field water comparison](https://doi.org/10.2136/vzj2008.0163)

Dry retained shoot residue equals simulated aboveground dry biomass minus physical dry harvest, times retention. The surface exposure index sums residue masses weighted by a crop-specific mass-to-cover coefficient. Ground-contact cover is (1−e^{-index}). The original soil strategy's 3% decay per half-month and 70% conventional burial at planting and after harvest apply to this surface index. They change the surface protection of residue. Buried material can still enter the soil-carbon calculation. Living rye shade and dead surface mulch adjust native evaporation; the same underlying cover quantities feed erosion. The native organic mulch evaporation multiplier is 0.5. No-till status and residue retention at the coordinate are planning assumptions. [USDA WEPS technical documentation](https://www.nrcs.usda.gov/sites/default/files/2022-12/WEPS-Technical-Documentation-p272.pdf) · [USDA RUSLE2 user reference guide, equation 9.9](https://www.ars.usda.gov/ARSUserFiles/60600505/RUSLE/RUSLE2_User_Ref_Guide.pdf) · [Soybean residue coefficient](https://doi.org/10.4081/ija.2006.677)

## Cross-year winter wheat

The spring predecessor is run up to the actual field handoff. Wheat can be sown from September 25 to October 31 on the first free date when the preceding five days average at most 15°C. The model transfers every soil compartment, snow, surface water, evaporation memory and residue at the end of the previous day. Wheat's single crop state spans December 31. Each flux day enters exactly one calendar-year report. The two calendar years are joined by the same measured-in-model storage. If planting fails, grain is zero and the native fallow fluxes persist. [Iowa winter wheat planting guidance](https://practicalfarmers.org/resources/articles/best-management-strategies-for-winter-wheat/)

The default clock uses the published Arapahoe coefficients for Nebraska winter wheat. Karl 92 is an alternative cultivar sensitivity. Each day accumulates effective vernalization using cardinal temperatures −1.3, 4.9 and 15.7°C. Before terminal spikelet, the rate depends on temperature, civil-twilight photoperiod and (V^5/(22.5^5+V^5)). After terminal spikelet the photoperiod and temperature continue to drive anthesis; subsequent reproductive development depends on temperature. The clock shifts the native flowering, senescence and maturity milestones together. It gates grain formation and stops further growth at the external maturity date. Native maturity and externally modeled maturity are separately visible. Vegetative winter wheat survives ordinary dormant nights. A post-anthesis killing frost truncates grain filling. Air temperature substitutes for crown and soil temperatures, and winterkill from prolonged ice cover is unmodeled. The output also records degrees above 34°C in grain fill for the climate module. [Streck et al., modified Wang–Engel model and Nebraska field study](https://doi.org/10.1016/S0168-1923(02)00228-9)

Winter crop parameters have external cultivar evidence. No paired Loess Hills wheat harvests or observed local anthesis dates were supplied. The independent test script compares site simulations to 2014–2018 Iowa statewide wheat yields and 2024–2025 northern Iowa trial harvest dates and yield ranges, with geographic differences retained in the output. The northern trial's 2025 lodging failure is reported explicitly. [USDA Iowa Agricultural Statistics, p. 11](https://www.nass.usda.gov/Statistics_by_State/Iowa/Publications/Annual_Statistical_Bulletin/2019-Iowa-Ag-Statistics-Bulletin.pdf) · [Iowa State variety trials](https://crops.extension.iastate.edu/post/winter-wheat-variety-trials-2024-and-2025)

## Reproduce the physical checks

```sh
python -m unittest discover -s tests -p test_engine.py -v
python -m unittest discover -s tests -p test_winter.py -v
python tools/check_winter_wheat.py
```

The independent wheat yield comparison returned a 7.70 bu/acre regional RMSE and a −2.73 bu/acre mean bias across five statewide years. The modeled operations preceded three separate northern Iowa trial harvest dates by 21–23 days.

Three neutral fixtures repeat seven annual outputs from the standalone water model. They use its fixed sowing and historical median-freeze policy. Additional tests verify weather causality, no-sow and frost behavior, dual-species shared storage, rye biomass–water closure, rain/irrigation capacity, full-year forcing and the cross-year wheat boundaries.

The pinned input weather can also be rebuilt from the original POWER date batches. This command writes a separate data snapshot and records whether each downloaded response matches the archived response hash. NASA may revise past records. The supplied snapshots reproduce all historical and partial-date rows from the task's original archives.

```sh
python tools/prepare_observed_weather.py --raw-dir raw-power --output rebuilt-weather --download
```

## Optional numerical acceleration

For larger catalogs, `python tools/run_accelerated.py` accepts the same arguments and reads the same exact-physics cache as `python -m fieldshift`. It checks the installed upstream AquaCrop source hash, then substitutes a NumPy implementation of root-zone storage in each worker process. Compartment-level rounding and sequential addition follow the upstream operations. It does not memoize soil parameters. Changed profile arrays therefore take effect on the next calculation. The standard launcher uses the upstream implementation.

```sh
python tools/check_acceleration.py
python tools/run_accelerated.py --workers 4
```

The numerical check covers 3,004 storage evaluations on four soil geometries and full daily records and restart states across 18 seasonal simulations. The native and accelerated outputs produced the same digest. On the verification machine, process CPU time was 12.02 seconds with the upstream implementation and 6.51 seconds with NumPy. A separate spawned-worker check produced identical year output and cache signatures. Wall time depends on the number of workers and other processes.
