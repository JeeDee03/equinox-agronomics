# Climate resilience

The engine applies a rotation to one common daily soil-water ledger under each weather realization. Historical weather is the NASA POWER cell at 41.7° N, 95.8° W, which also contains the Harrison County pilot field. The climate objective evaluates 1998–2025 separately from the 2040–2070 SSP2-4.5 ensemble. The projections include 2036–2039 for warm-up. No partial 2026 season contributes to the historical climate score.

## Inputs and reproducibility

| Forcing | Source and units | Interpretation |
|---|---|---|
| Historical weather | NASA POWER, local solar day. Temperature in °C, rain in mm/day, radiation in MJ/m²/day, 2 m wind in m/s and pressure in kPa | Complete days drive the historical AquaCrop run. |
| Future daily weather | NASA NEX-GDDP-CMIP6, nearest 0.25° cell centered at 41.625° N, 95.875° W; SSP2-4.5 | Each member supplies its own simultaneous daily sequence of maximum and minimum air temperature, precipitation, relative humidity, shortwave irradiance and wind. |
| Historical atmospheric CO₂ | NOAA/GML Mauna Loa annual means | The 2025 annual value is 427.35 ppm. Historical weather and historical CO₂ have separate sources. |
| Projected atmospheric CO₂ | SSP2-4.5 global annual means supplied with AquaCrop-OSPy 3.1.0, Meinshausen et al. | The crop engine receives year-specific concentrations. The 2070 value is 563.92 ppm. |
| Historical weather cross-check | A separate UTC NASA POWER series from 2015–2025 | The UTC series supports like-for-like seasonal and multi-year distribution diagnostics without aligning individual weather events between a GCM and POWER. |
| Crop timing validation | USDA NASS weekly West Central Iowa district crop-progress percentages, archived by Iowa State University | The district includes Harrison County. Dates bracket the time at which 50% of reported acreage reached a stage. Field-level timing and cultivar identity remain unobserved. |

NASA publishes the NEX product with a statistical bias adjustment. Equinox Agronomics uses that released product. Extra local statistical adjustment would require a separate trained and tested correction. The validation output includes the 2015–2020 development and untouched 2021–2025 comparison periods for each member, covering temperature levels and extremes, precipitation totals and wet-day frequency, air humidity, shortwave radiation and wind. The available 2015–2025 model data are the SSP2-4.5 realization alongside the observed period. Climate model weather is free-running, so a particular rainfall event has no expected counterpart on the same observed date. [NASA NEX-GDDP-CMIP6](https://nccs.smce.nasa.gov/data-collections/nex-gddp-cmip6/) · [NASA POWER projection API](https://power.larc.nasa.gov/docs/services/api/projection/) · [NOAA/GML CO₂](https://gml.noaa.gov/ccgg/trends/data.html) · [SSP greenhouse gas concentrations](https://doi.org/10.5194/gmd-13-3571-2020)

## Ensemble selection and data quality

The four selected GCMs are from different modeling centers and meet the design's 1.4–2.2 K transient-climate-response screen. Shared forcings and model ancestry can still produce correlated responses.

| GCM | Member | TCR, K |
|---|---|---:|
| GFDL-ESM4 | r1i1p1f1 | 1.60 |
| MPI-ESM1-2-LR | r1i1p1f1 | 1.84 |
| GISS-E2-1-G | r1i1p1f2 | 1.80 |
| MRI-ESM2-0 | r1i1p1f1 | 1.64 |

The live POWER daily store also listed EC-Earth3 and IPSL-CM6A-LR, whose TCR values exceed the upper bound. CESM2 met the TCR bound but its SSP2-4.5 catalog lacked daily temperature extrema. Four members support a small, explicitly identified uncertainty sample. The ensemble quartile is a sample statistic; it cannot assign a probability to a particular future weather sequence. [IPCC AR6, chapter 7 supplement, table 7.SM.5](https://www.ipcc.ch/report/ar6/wg1/downloads/report/IPCC_AR6_WGI_Chapter_07_Supplementary_Material.pdf) · [NOAA GFDL sensitivity](https://www.gfdl.noaa.gov/transient-and-equilibrium-climate-sensitivity/)

Two input defects required independent checks.

1. POWER's beta projection API returned missing dates near many year ends and a missing GISS minimum-temperature series. The preparation script requests the actual point records from each selected realization's newest source files listed in the NASA NCCS catalog. Where both archives report data, the extraction checks a neighboring overlap and rejects disagreement. It retrieves MRI directly from NCCS. Missing forcing and source failure stop that simulation.
2. In the beta projection response, daily shortwave numbers were reported in W/m² while the JSON unit label said MJ/m²/day. For example, the first GFDL 2040 daily entry is 73.79. The original cell reports 73.79185 W/m². Equinox Agronomics converts to MJ/m²/day by multiplying by 0.0864 and checks both sources in the neighborhood of patched dates. The regression test uses this independent value. [Original NASA cell and unit](https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/rsds/rsds_day_GFDL-ESM4_ssp245_r1i1p1f1_gr1_2040_v2.0.nc?var=rsds&latitude=41.7&longitude=-95.8&time_start=2040-01-01T00:00:00Z&time_end=2040-01-03T23:59:59Z&accept=csv)

Some original GISS minimum-temperature files omit the variable-level unit string. Equinox Agronomics uses kelvin from the NASA version 2 product specification and checks the numerical range before conversion. [NASA NEX technical note](https://www.nccs.nasa.gov/wp-content/uploads/2025/06/NEX-GDDP-CMIP6-v2-Tech_Note.pdf)

NASA files carry model-native calendars. GFDL and GISS use 365-day calendars. For AquaCrop's Gregorian dates, February 28 thermal/humidity/wind/radiation conditions are repeated on February 29 and the native February 28 precipitation is split equally across those two dates. The transformation preserves monthly precipitation and introduces an explicit artificial calendar day. Regional GCM weather and grid-elevation weather cannot resolve local storm cells or canopy conditions.

The full original source URLs, exact response hashes and derived file hashes are in each member's source manifest. NASA distributes the NEX-GDDP-CMIP6 outputs under CC0. Credit NASA NEX and the corresponding CMIP6 modeling centers when citing the downscaled data. Equinox Agronomics prepared the point series and calendar and unit transformations. [NASA dataset article](https://doi.org/10.1038/s41597-022-01393-4) · [NASA technical note and updated license](https://www.nccs.nasa.gov/wp-content/uploads/2024/03/NEX-GDDP-CMIP6-Tech_Note_4.pdf)

In the 2021–2025 comparison, POWER averaged 693 mm of precipitation per year. Across the four model members, mean annual precipitation was 65–226 mm higher, mean daily maximum temperature was 0.47–1.19 °C lower, and mean shortwave input was 3.15–3.61 MJ/m²/day higher. In summer the members gave mean daily precipitation from 2.88 to 3.95 mm, compared with 3.12 mm for POWER. The short overlap mixes internal climate variability with product differences and qualifies future estimates of irrigation demand. [Held-out and seasonal forcing checks](../data/climate/forcing-validation.json)

## Daily reference evapotranspiration

Equinox Agronomics derives projection ET₀ using daily FAO-56 Penman–Monteith. Mean temperature is the midpoint of the source extrema. Actual vapor pressure uses mean RH and saturation vapor pressure at the two extrema, capped at saturation at the daily minimum. Atmospheric pressure uses the elevation relationship at 359.23 m. The FAO logarithmic correction converts 10 m wind to 2 m. Clear-sky radiation and the solar geometry use the actual day and latitude. Net radiation includes shortwave and outgoing longwave terms. Soil heat flux is zero at the daily scale. ET₀ is floored at zero; snow is handled in the shared hydrology. CO₂ enters the crop model once. [FAO-56 weather and unit conversions](https://www.fao.org/4/x0490e/x0490e07.htm)

## Objective, guard and denominator

For each crop, freeze its median unadjusted historical reference dry yield under the same modeled site and reference management. Every plan and climate member uses those same denominators. Let each season's relative yield be its adjusted grain yield divided by the reference for that crop. For a fixed starting phase and climate member, calculate

```text
R = (1 − λ) × mean(relative yield) + λ × lower-tail mean(relative yield, 10%)
Jclim = min(Rhistorical, 25th percentile of Rfuture across selected GCMs)
```

The default λ is 0.5. The lower-tail mean includes fractional mass at the cutoff, so the lowest 3.1 seasons contribute to a 31-season run. The ensemble quartile uses linear interpolation. A low yield (<50% of the reference), failed sowing or failed thermal feasibility counts once as a failed crop-year. The default guard allows up to 10% failure in history and up to 25% of future members to exceed that failure rate. For four members, two exceedances fail the guard. Since v1.0 the guard is relative by default: a plan may fail at most 5 percentage points more often than the reference rotation under the same weather member, and never less strictly than the 10% limit; the absolute verdict is kept as `guard_pass_absolute` ([water-checks.md](water-checks.md#relative-climate-guard)). The failure count uses the engine's recorded thermal-feasibility proxy relative to frost; field observations of physiological maturity are absent. The output records numeric scores even when the guard fails. Every crop-year counts once per phase. Starting phases and separate future models retain separate outcomes.

## Sowing and maturity observations

Harrison is in the West Central crop reporting district. The bundled progress file includes 1998–2026 records where available. The archive contains occasional unusable dates, blank cells and conflicting entries. The extractor keeps documented in-range district percentages and requires unambiguous weekly reports bracketing 50% within 14 days. It interpolates a district median date within that bracket. Complete through-2025 weather permits independent testing in 2016–2025. Pilot data from another coordinate are never used as local observations. [Iowa State archive of NASS reports](https://mesonet.agron.iastate.edu/agweather/) · [USDA district lookup](https://data.nass.usda.gov/Statistics_by_State/Iowa/Publications/Crop_Report/IA_Ag_Districts_Map.pdf)

The team fitted the preceding-five-day air-temperature trigger using 1998–2015 district planting reports. The windows were held fixed and absolute errors minimized. For maize the frozen trigger is 14.75 °C; for soybean it is 17.75 °C. On ten held-out years, median predicted date minus median reported date was −3.5 days for maize and −5.0 days for soybean. Mean absolute errors were 7.2 and 8.3 days. These are management timing parameters, not crop germination thresholds. The oats trial used six development years and failed to sow in one of ten test years. The maize potential-maturity trial increased the native 1,700 °C·d to 1,820.93 °C·d, but on the held-out years the predicted median still preceded district maturity by 9.5 days. It misses the predeclared seven-day test. Soybean leaf drop cannot serve as a direct observation of physiological maturity. Site-specific winter wheat flowering data are absent from the district archive.

## Agronomic diagnostics and optional adjustments

The season ledger counts consecutive days receiving under 1 mm of precipitation between planting and native termination. For winter wheat that interval includes autumn establishment and winter dormancy. Flowering heat counts days above 35 °C between flowering and grain-fill onset. Grain-fill heat sums degrees above 34 °C from grain-fill onset to native termination. Humid-hour exposure starts at flowering. The standard 35 °C diagnostic is a common reporting threshold across crops. AquaCrop applies native crop-specific temperature stress during daily simulation.

High-humidity hours are estimated by reconstructing a daily temperature cycle and vapor pressure, then counting modeled hours with RH ≥90%. The held-out 2024–2025 check against 731 complete days of hourly NASA POWER 2 m humidity gives mean bias +0.42 h/day, mean absolute error 3.46 h/day and correlation 0.57. This is a coarse atmospheric moisture indicator. Actual leaf wetness, disease incidence, cultivar susceptibility and the duration of rainfall await field observations. For maize, the western bean cutworm scouting date uses Iowa State's 2,577 °F·d threshold from March 1, 38 °F base and 75 °F cap. The potential timing overlap counts active days between threshold crossing and simulated flowering. It measures a scouting opportunity without inferring insect abundance or yield damage. [Original WBC flight model](https://academic.oup.com/jee/article-abstract/108/4/1728/2379857) · [Iowa State corn scouting](https://crops.extension.iastate.edu/encyclopedia/western-bean-cutworm) · [Iowa State foliar disease context](https://crops.extension.iastate.edu/post/update-corn-diseases-and-fungicide-decisions-iowa)

A documented, calibrated slope can enable a grain-fill, humidity or pest effect. The exponential response is exp(−slope × seasonal exposure). Humidity/pest responses are divided by the frozen average of their historical responses for that crop and predecessor; grain-fill heat applies only to wheat and uses its own direct grain effect. The existing maize-after-maize penalty applies separately once. Neutral defaults reflect the absence of local impact coefficients and infection or insect observations. The common grain value feeds economic accounting and leaves biomass accounting consistent. An unsupported exposure, unfitted class or grain value exceeding available dry matter is rejected. Forage dry matter has no inferred grain disease-loss factor.

## Rebuild and audit

The ordinary integrated project runs offline with its bundled daily data. The optional preparation scripts require network access, curl, the Python dependencies and the original source services.

```sh
python tools/fetch_climate.py
python tools/check_climate_forcing.py
curl -fsSL 'https://mesonet.agron.iastate.edu/cgi-bin/request/nass_iowa.py' -o /tmp/west-central-iowa.xlsx
python tools/calibrate_phenology.py --workbook /tmp/west-central-iowa.xlsx
python -m unittest discover -s tests -p test_climate.py
```

The calibration source script also uses openpyxl to read the optional original workbook. Scripts place retained source downloads beneath the climate cache and use source-file hashes in the manifest. GCM statistics and humidity validation are written to `data/climate/forcing-validation.json`. The district weekly data, annual brackets and frozen trial results are under `data/validation/`. GCM numerical tables are keyed by date and column name. The source manifests identify the packed snapshots by byte hash. Public archive updates can change data on a subsequent extraction. The separate satellite checks compare root-zone water and seasonal greenness. [Satellite checks](satellite-checks.md)
