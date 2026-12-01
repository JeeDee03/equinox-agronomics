# Equinox Agronomics

Equinox Agronomics helps a farmer weigh a change of crop rotation against
what they do now. It accounts for water use, soil health, nitrogen and
climate risk. One daily crop-water simulation feeds every objective: each
plan has one crop calendar, one soil-water history and one set of harvests.
The water, soil and climate models all read the same records.

Built for the NASA Space Apps Challenge 2026 (*Field Shift: Adapting Farms
with NASA Data*).

[![tests](https://github.com/JeeDee03/equinox-agronomics/actions/workflows/tests.yml/badge.svg)](https://github.com/JeeDee03/equinox-agronomics/actions/workflows/tests.yml)
**Try the planner:** <https://jeedee03.github.io/equinox-agronomics/>

## Team

| Member | Contribution | Links |
|---|---|---|
| Güney Doğrul | Soil health model: erosion and soil organic carbon | [GitHub](https://github.com/JeeDee03) · [LinkedIn](https://www.linkedin.com/in/guneydogrul/) |
| Bora Beceren | Water efficiency model | [GitHub](https://github.com/Bora-Beceren) · [LinkedIn](https://www.linkedin.com/in/bora-beceren-842b94264/) |
| Yarkın Eşer | Climate resilience model | [GitHub](https://github.com/Yarkineser) · [LinkedIn](https://www.linkedin.com/in/yarkineser/) |

## What it does

1. **Predicts, then asks.** For a field, the planner shows what satellite
   data say is grown there now and which crops suit the local climate and
   soil. The farmer corrects the guess and answers a few questions: how big a
   change they would make, where they can sell, and what equipment they have.
2. **Proposes changes in steps.** Strategy templates turn the current system
   into candidates. The steps grow in size: add a rye cover, switch to no-till,
   drop a maize year, add a small grain, hedge against drought, go
   legume–small grain, or extend the rotation with alfalfa. Agronomic,
   climate-window, water, soil, equipment and market filters pass, flag or
   reject each candidate, with reasons.
3. **Simulates every candidate.** Daily AquaCrop crop and water physics runs
   over 30 historical years (NASA POWER) and four NASA NEX-GDDP-CMIP6
   projections. On top of it run RUSLE erosion on every hillslope, a two-pool
   soil carbon budget, nitrogen accounting, a climate-risk score and farm
   economics.
4. **Compares with today.** Every number is a change from the farmer's
   current rotation under the same weather. Hard limits (annual soil loss
   within tolerance on every slope segment; crop failures no more frequent
   than today's rotation) decide what can be recommended.

## Pilot field: Harrison County, Iowa

A no-till field in the Loess Hills (41.726° N, 95.873° W). USDA Cropland Data
Layer and NASA HLS imagery show corn, corn, soybean from 2016 to 2025, with
residue on the surface and no winter cover. The field has two slope segments
with their own SSURGO soils and measured slope lengths:

- **A:** Monona silt loam, 7% slope, 64% of the area, an existing contour
  strip (P = 0.5);
- **B:** Ida silt loam, 17% slope, 36% of the area.

| Plan (no-till, rainfed) | Soil carbon, 30 years, vs today | Operating margin vs today | Nitrate leaving the root zone (today = 1) | Years over the soil-loss limit on segment B (now / +1 grass strip / +2) |
|---|---:|---:|---:|---|
| Today: corn, corn, soybean | −3.0 t C/ha (absolute) | 625 $/ha/yr (absolute) | 1.00 | 30 / 28 / 21 of 30 |
| **Soybean, winter wheat** | **+4.4 t C/ha** | +5 $/ha | 0.60* | 22 / **0 / 0** |
| Corn, soybean, winter wheat | +3.9 | **+88** | 1.45* | 29 / 6 / 2 |
| Corn, corn, soybean + rye planted green | **+7.4** | −152 | 0.86 | 21 / 9 / 5 |
| Alfalfa, alfalfa, corn, oats | +2.1 | +252 | **0.38** | 24 / 10 / 3 |

\* Winter wheat lies outside the Iowa nitrate evidence, so the index is approximate.

Segment A stays within its soil-loss tolerance in every historical year
under all of these plans. Segment B is the problem: at 17% slope no crop
choice alone keeps it within tolerance. **Soybean–winter wheat with one more
contour grass strip on B** is the only plan that stays within the limit on
both segments in all 30 historical years. It also raises soil carbon, cuts
nitrate loss and keeps the margin. Under the four future climate projections,
no plan stays within the limit on both segments in every year. The farmer
page shows the year counts for each projection.

## Open the planner

Open **results/index.html** in a browser. It works offline for the pilot
field. Choose **Enter field coordinates** to screen any field on Earth. That
mode loads NASA POWER weather and SoilGrids soil, computes the local crop pool
and runs the same strategy templates through a simplified water balance (see
[the coordinate model](docs/global-screening.md)). **results/technical.html**
is the full scientific report for segment A; each segment has its own report
under `results/segment-*/`.

## Run it

Use Python 3.12. On macOS or Linux:

```sh
./run.sh --help                       # first use creates .venv and installs requirements
.venv/bin/python tools/run_field.py sites/harrison-pilot.json \
    --answers sites/harrison-pilot-answers.json --output results
.venv/bin/python -m unittest discover -s tests
for f in tests/*.js; do node --test "$f"; done
```

On Windows, in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python tools/run_field.py sites/harrison-pilot.json --answers sites/harrison-pilot-answers.json --output results
```

A full pilot run takes about two hours on two cores. Simulations are cached,
so repeating a command resumes it. The daily season records behind the
published results (`season-ledger-A.jsonl.gz`, `season-ledger-B.jsonl.gz`,
about 18 MB each) are attached to the
[v1.0.0 release](https://github.com/JeeDee03/equinox-agronomics/releases/tag/v1.0.0).
Put them in `results/segment-A/` and `results/segment-B/` as
`season-ledger.jsonl.gz` to run `tools/check_scores.py` without re-simulating.
The hackathon submission is preserved on the branch `hackathon-submission`.

**Another field in the United States** needs a site file like
`sites/harrison-pilot.json`. The file holds coordinates and weather files, a
RUSLE2 erosivity file, the observed management, and for each slope segment its
SSURGO component, water profile, slope, slope length, support practice, area
share and surface pH. Add an answers file like
`sites/harrison-pilot-answers.json`. `docs/site-files.md` lists every field,
and `tools/calibrate_soil_decay.py` fits the soil carbon turnover to the site.
The detailed model outside the United States (SoilGrids soils, global
erosivity) is planned for v1.1. Until then the coordinate screen covers
those fields.

## How the model fits together

| Part | What it does | Documentation |
|---|---|---|
| Site and segments | Field, weather, soils, slopes, observed management | [site-files.md](docs/site-files.md) |
| Crop and water | AquaCrop-OSPy 3.1.0 daily, carried across years with snow, residue, cover crops, winter wheat and multi-cut alfalfa | [crop-water.md](docs/crop-water.md), [water-checks.md](docs/water-checks.md), [forages.md](docs/forages.md) |
| Soil | Half-month RUSLE with weather-driven residue decay; two-pool 0–30 cm carbon with erosion coupling | [soil.md](docs/soil.md) |
| Nitrogen | Fertilizer N (ISU MRTN), harvested N (IPNI), nitrate-loss index (Iowa Nutrient Reduction Strategy) | [nitrogen.md](docs/nitrogen.md) |
| Climate | Relative yield over all seasons and the worst 10%, failure guard relative to today's rotation, NASA NEX projections | [climate.md](docs/climate.md) |
| Rotation library | ECOCROP crop pool, strategy templates, filters, farmer questions | [rotation-library.md](docs/rotation-library.md) |
| Decision | Hard limits first, then margin, irrigation, soil carbon and climate trade-offs | [integrated-model.md](docs/integrated-model.md) |

## How we checked it

- **County yields:** maize water stress was calibrated on Harrison County
  yields 1996–2015 (USDA NASS) and checked on 2016–2025. On the hold-out years
  the error in relative yield fell from 0.44 to 0.21.
- **Soil moisture:** the top-metre water content follows NASA SMAP L4. The
  anomaly correlation is 0.87; the remaining 0.10 m³/m³ offset comes from
  SMAP's own soil parameters ([water-checks.md](docs/water-checks.md)).
- **Rainfall and vegetation:** POWER rainfall is compared with NASA IMERG,
  and observed management with NASA HLS imagery
  ([precipitation-check.md](docs/precipitation-check.md),
  [satellite-checks.md](docs/satellite-checks.md)).
- **Native AquaCrop parity:** a regression test reproduces standard AquaCrop
  output.
- **Browser and Python parity:** the browser rotation library must give the
  same candidates as the Python one, and a test enforces this.
- **Independent score check:** `python tools/check_scores.py results/segment-A`
  rebuilds the published scores from the season records.

Known limits: soil nitrogen pools are not simulated; residue cover is not yet
validated against field measurements; the U.S. crop budgets hold today's
prices in future climates. Each document lists its own limits.

## How this project was built

The team designed the three models during the hackathon. We wrote the soil,
water and climate methods and chose the data and the pilot field; we measured
the slope lengths and read the satellite records. AI coding assistants helped
implement, test and document the software: **OpenAI Codex** during the
hackathon, and **Anthropic Claude** for the v1.0 work (pilot field, residue
and water fixes, maize calibration, nitrogen, rotation library and planner).
We reviewed the results and are responsible for them. Commits made with
assistance say so in their trailers.

## License and data

Code: [Apache License 2.0](LICENSE). Data sources and credits: [NOTICE](NOTICE).
Main sources: NASA POWER, NASA NEX-GDDP-CMIP6, NASA SMAP, IMERG and HLS, USDA
NRCS SSURGO and RUSLE2, USDA NASS Quick Stats and the Cropland Data Layer,
FAO ECOCROP, and Iowa State University and University of Nebraska–Lincoln
extension publications.

Cite as described in [CITATION.cff](CITATION.cff).
