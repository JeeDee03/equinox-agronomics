# Satellite comparisons at the three pilot points

## Root-zone water at the decision site

The NASA POWER archive distributes SMAP Level 4 root-zone soil moisture as a satellite-assimilated analysis. Equinox Agronomics extracts its 0–100 cm daily mean at the 9 km grid cell centered on 41.666435° N, 95.835067° W. The packaged series contains 4,184 published values from March 31, 2015 through September 13, 2026. The original nominal precision is 0.01 m³/m³. Exact source chunk hashes are recorded in `data/validation/smap-source.json`. [NASA POWER hydrology sources](https://power.larc.nasa.gov/docs/methodology/data/sources_hydrology/) · [NASA open SMAP archive](https://nasa-power-smap.s3.amazonaws.com/smap/temporal/power_smap_daily_temporal_utc.zarr/.zmetadata)

The comparison uses the project's reference rotation with maize in even years and soybean in odd years, rainfed no-till management and temperature-triggered sowing. The engine carries water across crop years. For each day, the contributing thickness of each soil compartment within the first metre weights its volumetric water content. Averaging adjacent end-of-day values approximates the daily mean. The UTC satellite grid and local-solar-day crop model have different spatial supports and time boundaries. Land cover at the decision point also differs from the modeled maize–soybean scenario. [Packaged comparison and scenario](../data/validation/smap-comparison.json)

| Comparison through December 2025 | Sample | Model minus grid (m³/m³) | RMSE (m³/m³) | Correlation |
|---|---:|---:|---:|---:|
| Paired daily means | 3,928 days | −0.106 | 0.108 | 0.891 |
| Month means with ≥25 matched days | 129 months | −0.106 | 0.108 | 0.900 |
| April–October monthly means | 77 months | −0.110 | 0.112 | 0.911 |
| Held-out 2021–2025 monthly means | 60 months | −0.108 | 0.109 | 0.907 |

These figures predate the Stage 3 water fixes; current values, anomaly correlations and the offset explanation are in [water-checks.md](water-checks.md). The model followed broad moisture fluctuations and estimated a substantially drier top metre throughout the comparison. The held-out discrepancy constrains interpretation of simulated local water storage and irrigation schedules. The project did not tune soil properties to SMAP.

## Surface greenness at the decision site and soil pilot fields

The HLS L30 analysis reads red, near-infrared, both shortwave infrared bands and Fmask from the same 30 m Landsat pixel. The 2016–November 2026 catalog search selected the scene with the lowest tile cloud percentage per available month in tile T15TTG. The point filter excluded cirrus, cloud, adjacent cloud, shadow, snow, water, high aerosol and invalid reflectance. Eighty-five acquisition dates were sampled at each of the three points. The latest valid acquisition at all three points was October 5, 2026. Acquisition gaps and quality exclusions reduce the number entering each seasonal summary. [NASA HLS data and user guide](https://hls.gsfc.nasa.gov/data-access-and-tools/) · [Source point rows](../data/validation/hls-monthly-points.csv) · [Selection, flags and results](../data/validation/hls-pixel-check.json)

NDVI = (NIR − red) / (NIR + red). NDTI = (SWIR1 − SWIR2) / (SWIR1 + SWIR2). For full historical years, June–August NDVI describes summer greenness, November–April NDVI screens cool-season greenness and March–April NDTI summarizes a residue-sensitive spectral contrast.

| Site and coordinates | Accepted dates through 2026 | Summer median NDVI, through 2025 | Nov–Apr samples over NDVI 0.35, through 2025 | Spring median NDTI, through 2025 |
|---|---:|---:|---:|---:|
| Reference, 41.700000 / −95.800000 | 45 | 0.720 | 1 / 15 | 0.139 |
| Soil pilot A, 41.725164 / −95.873096 | 57 | 0.879 | 0 / 19 | 0.103 |
| Soil pilot B, 41.726629 / −95.873042 | 55 | 0.854 | 0 / 18 | 0.096 |

These observations describe each sampled pixel. A low winter NDVI can occur on fallow ground or during crop dormancy. A high value can reflect a cash crop, a cover crop, weeds or other green vegetation. NDTI varies with moisture, soil background and residue. Crop identity, planted rye, tillage practice and residue mass require independent management records or field observations.

## Reproducing the checks

From the project directory, `python tools/check_smap.py` recomputes the comparison offline using the bundled source series. To re-extract the source chunks, install the optional `numcodecs==0.13.1` dependency and run `python tools/check_smap.py --fetch`. `python tools/check_hls.py` refreshes the HLS point rows from the public STAC and data APIs. Both acquisition scripts accept `--cache DIRECTORY` for reusable source responses.
