# Site files

A site file describes one field. `fieldshift/site.py` validates it before
any simulation; the pilot is `sites/harrison-pilot.json`. Paths are relative
to the project root.

| Key | Meaning |
|---|---|
| `id`, `name`, `description` | Identifier and human description |
| `latitude`, `longitude` | Field location (decimal degrees) |
| `weather.historical` | Daily weather table: `date, tmin_c, tmax_c, precip_mm, et0_mm, …` (`tools/prepare_observed_weather.py` builds it from NASA POWER) |
| `erosivity.rusle2_climate_xml` | RUSLE2 county climate file: half-month erosivity and the 10-year EI |
| `reference_management` | Today's system: `cycle`, `phase` (crop of 1996 = `cycle[phase]`), `cover`, `tillage`, `irrigation_alpha`, `observed` (true when it comes from records), `evidence`, `observed_years` |
| `segments[]` | One entry per hillslope (below); `area_share` values must add up to 1 |
| `soil_calibration` | Optional `k_ref` for soil carbon turnover, written by `tools/calibrate_soil_decay.py --write` |

Each segment:

| Key | Meaning |
|---|---|
| `id`, `name`, `latitude`, `longitude`, `area_share` | Identification and share of the field |
| `ssurgo_horizons`, `ssurgo_fragments` | Soil Data Access rows for the dominant component (horizons, rock fragments) |
| `water_profile` | Soil-water profile for AquaCrop: horizons with wilting point, field capacity, saturation and Ksat, plus compartment depths |
| `slope_pct`, `slope_length_m`, `p_factor` | RUSLE topography and support practice (P = 1 for none) |
| `support_options[]` | Optional practices the screen may propose: `id`, `label`, `slope_length_m` and/or `p_factor`, `evidence` |
| `soil_ph_surface` | Optional surface pH with source; used by the crop-pool filter |

Run all segments, combine them and build the planner with
`tools/run_field.py SITE --answers ANSWERS --output FOLDER`. The weather
and water profile are the only inputs that enter the cached simulations.
Soil, erosion and calibration changes take effect without re-simulating.
