# Satellite rainfall cross-check

Equinox Agronomics compares the historical rainfall forcing used by all three strategies with NASA's IMERG Version 07 Late daily precipitation estimate. This check is independent of crop yield and soil parameters and makes no changes to the weather fed into the model. It uses the fixed 41.7° N, 95.8° W location even though its recent land cover is developed. Precipitation can be compared there without an observed crop. [IMERG V07 technical documentation](https://gpm.nasa.gov/resources/documents/imerg-v07-technical-documentation) · [POWER meteorological data](https://power.larc.nasa.gov/docs/methodology/data/sources_meteorology/)

## Spatial and temporal support

The coordinate lies on the boundary of four 0.1-degree IMERG pixels. A symmetrical box includes their cell centers at 41.65°/41.75° N and 95.75°/95.85° W. ClimateSERV takes their arithmetic mean for each day. POWER contributes the existing corrected rainfall series extracted at the same coordinate on its coarser meteorological grid. POWER uses local solar time and IMERG reports UTC days, which can put part of a storm in a different calendar month. These are gridded products with different spatial and temporal support. Neither supplies a field rain gauge. [IMERG data and grid](https://gpm.nasa.gov/data/imerg) · [ClimateSERV API, V07 Late dataset 226](https://climateserv.servirglobal.net/develop-api)

## Reproducing the comparison

From the project folder, run `python tools/check_imerg.py` to regenerate the monthly table and diagnostics offline. Add `--refresh` to retrieve or resume the source files through the public ClimateSERV API. Choose a new directory with `--cache PATH` to re-query the service from scratch. The refresh task requests five blocks of five complete years, caches remote job IDs for resumption, then saves the daily precipitation values and the exact request URL for each block. The source manifest records the daily file's SHA-256 hash. `imerg-power-monthly.csv` includes only complete months with both products present. The JSON lists excluded months and their actual sample counts. Zero precipitation remains a valid measurement.

A prespecified Mann–Whitney U test compares monthly `IMERG / POWER` precipitation ratios before June 2014 and from June 2014 onward. A Pettitt test locates a possible single break anywhere in the same development period. The normal approximation for U includes tie and continuity corrections. The reported Pettitt significance uses its conventional asymptotic approximation. Both tests use **2001–2020** only. A supplemental 1,999-permutation check reorders complete calendar years so it retains seasonality and dependence within a year. It assumes exchangeability across years. Serial dependence and a seasonal annual cycle limit their nominal significance. A change could arise in either product. June 2014 is the published TRMM/GPM calibration boundary. [NASA algorithm documentation](https://gpm.nasa.gov/resources/documents/imerg-v07-technical-documentation)

The five most recent complete POWER calendar years, **2021–2025**, provide a separate comparison of monthly rainfall totals. A positive signed bias means POWER gives more rainfall. The ratio is the sum of IMERG rainfall divided by the sum of POWER rainfall. Neither a daily total nor this monthly comparison measures a storm's 30-minute peak intensity, so the erosion engine retains its independent NRCS erosivity series. [USDA RUSLE2 model documentation](https://www.ars.usda.gov/southeast-area/oxford-ms/national-sedimentation-laboratory/watershed-physical-processes-research/research/rusle2/)

## Fixed-point results

| Period | Complete monthly pairs | Mean POWER − IMERG (mm/month) | RMSE (mm/month) | Correlation |
| --- | ---: | ---: | ---: | ---: |
| 2001–2020 development | 239 of 240 | −2.88 | 34.00 | 0.854 |
| 2021–2025 held out | 57 of 60 | −6.68 | 30.45 | 0.800 |
| 2001–2025 combined | 296 of 300 | −3.61 | 33.35 | 0.848 |

The service supplied 9,091 valid daily values. June 2014 was missing its first seven days, December 2023 and January 2024 each lacked one day, and May 2024 lacked all days. None of those four months entered the statistics. The held-out means were 56.00 mm/month for POWER and 62.69 mm/month for IMERG. Correlation includes the common seasonal rainfall cycle.

Among development months, median IMERG/POWER was 1.057 before June 2014 and 0.962 afterward. The prespecified rank comparison returned p = 0.267. The largest Pettitt statistic split after January 2014, p = 0.950. Whole-year permutations gave p = 0.557 and 0.680 respectively. Neither test detected a difference at 5%. These comparisons have limited ability to resolve a change during the seven missing days of the transition itself. [Bundled summary](../data/validation/imerg-power-check.json) · [Monthly pairs](../data/validation/imerg-power-monthly.csv) · [Source requests](../data/validation/imerg-source.json)
