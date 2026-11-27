# Equinox Agronomics

Equinox Agronomics compares crop rotations for water use, soil health and climate resilience. Each candidate has one crop calendar, one soil-water history and one set of harvests. The three strategies evaluate those shared records.

## Team

Built for the NASA Space Apps Challenge 2026 (*Field Shift: Adapting Farms with NASA Data*).

| Member | Contribution | Links |
|---|---|---|
| Güney Doğrul | Soil health model: erosion and soil organic carbon | [LinkedIn](https://www.linkedin.com/in/guneydogrul/) |
| Bora Beceren | Water efficiency model | [GitHub](https://github.com/Bora-Beceren) · [LinkedIn](https://www.linkedin.com/in/bora-beceren-842b94264/) |
| Yarkın Eşer | Climate resilience model | [GitHub](https://github.com/Yarkineser) · [LinkedIn](https://www.linkedin.com/in/yarkineser/) |

## Open the results

Open **results/index.html** for the farmer interface, or double-click **Open Results.command** on macOS. Choose the location, current crop order, tillage, annual net irrigation and a priority. Compare up to three modeled alternatives against the matched current plan. The Iowa pilot runs offline. Choose **Enter field coordinates** for internet-connected local screening using NASA POWER, SoilGrids and an optional NASA NEX future scenario. See [the coordinate model](docs/global-screening.md). Open **results/technical.html** for the full scientific report.

For the competition, use **demo/index.html**. The [hosting and submission guide](docs/competition-demo.md) explains how to share the interactive site and the short walkthrough. Run `python tools/build_demo.py` to refresh the static pages after a new model run.

The reference location is **41.7000° N, 95.8000° W**, Harrison County, Iowa. The USDA Cropland Data Layer classifies the point as grassland/pasture in 2016–2018 and developed land in 2019–2025. Maize–soybean is the requested test rotation. Results describe cropping scenarios using the local mapped soil and weather. A producer would need a verified cropped parcel, equipment and management history before using these as farm instructions. Soil pilot segments A and B have their own coordinates and benchmarks.

## Published result at the reference point

**All 168 tested plans exceeded the annual erosion tolerance in at least one year of the historical period or one of the four projections.** The tolerance for this mapped 25% slope is 11.21 Mg of soil per hectare per year. Six plans met every other active requirement. The dashboard shows which limit prevented each plan from qualifying.

| Plan | Historical operating margin, USD/ha/year | Net irrigation, m³/ha/year | Additional margin per m³ against its own rainfed counterpart | 30-year soil carbon change, Mg C/ha | Historical erosion exceedances |
|---|---:|---:|---:|---:|---:|
| Maize first, then soybean; rainfed, no-till, no cover (reference) | 635 | 0 | Undefined | −5.87 | 20 of 30 |
| Soybean first, then maize; postharvest rye, no-till, irrigation α = 0.5 | 943 | 1,293 | 0.260 USD/m³ | −2.63 | 0 of 30 |

The second plan also stayed below the erosion limit in every year of three projections. In MRI-ESM2-0 it exceeded the limit in 3 of 31 years, with its highest annual loss reaching 1.34 times the tolerance. This illustrates how an improvement relative to the reference can still fall short of a required limit. Both water initializations produced the same exceedance counts.

The run contains 42 crop cycles, 168 phase and management combinations, and 51,744 annual records. An independent calculation reconstructed the reported results in 502,656 comparisons. All 44 automated tests passed on the extracted project. The browser report also passed offline checks at desktop and phone widths.

## Run the project

Use Python 3.12. On macOS or Linux run these commands from the extracted project directory.

```sh
./run.sh --pilot --output pilot-results
./run.sh
```

The first command evaluates a smaller management panel. The second reproduces the full published comparison. The helper creates a virtual environment on first use. Internet access is needed only for that initial dependency installation. All inputs for the published run are bundled. The daily simulations use multiple CPU cores and cache completed histories. Repeating the same command resumes an interrupted run. The launcher uses a verified numerical acceleration for the pinned AquaCrop version.

On Windows, open PowerShell in the project directory.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python tools/run_accelerated.py
.\.venv\Scripts\python -m unittest discover -s tests
```

On macOS or Linux the test command after setup is `.venv/bin/python -m unittest discover -s tests`. Use `python -m fieldshift --help` inside the environment for other options. `--workers 2` trades speed for lower CPU and memory use. `--output` and `--cache` select the report and simulation directories.

## What the published run compares

- **Site and weather.** One dominant SSURGO Monona soil component at the requested coordinates. Historical water and soil use 1996–2025 NASA POWER daily weather. The climate baseline is 1998–2025. NASA daily SSP2-4.5 projections cover 2040–2070 with earlier forcing for warm-up. A 30-year future soil change stops at the end of 2069. Contemporary prices are held constant in the projected climate.
- **Rotations.** The five-crop generator checks return intervals, plant family, crop share and the last-to-first transition. It yields 40 distinct cycles, including the continuous maize comparator. Two more rotations introduce oats and a perennial alfalfa stand. Every distinct starting phase is evaluated. The default screens all cycles under rainfed no-till, and adds named tillage, irrigation and rye comparisons in `settings.json`. Use `--catalog` to cross every allowed cycle with every configured management choice. This larger search uses substantially more computing time.
- **Shared physiology.** AquaCrop-OSPy 3.1.0 advances crop and water state daily. Snow, rye water use, residue, cash-crop events, thermal feasibility, cross-year wheat, oats and multi-cut alfalfa have explicit state and dates. The season ledger uses kg dry matter/ha for harvest and shoots. Market moisture adjustments are applied for economics.
- **Water.** Additional operating margin per delivered m³ compares each irrigated plan with the identical rainfed management plan. Both start from a common rainfed conditioning history. Water-free plans keep a margin and have an undefined irrigation return. The ideal-water benchmark is separate from the hypothetical 8 mm/day equipment case. The three inherited water protection profiles are reported as sensitivity cases. Choose one in `required_water_profile` to make it binding.
- **Soil.** Half-month canopy, surface residue, harvested biomass and topsoil moisture drive hillslope erosion and a two-pool 0–30 cm carbon budget. Annual soil loss must stay within tolerance in every tested year and forcing. The county erosivity climatology is fixed in the main comparison. The weather-dependent erosivity-density calculation is a sensitivity case.
- **Climate.** Relative yield is scored using a fixed reference yield for each crop, all seasons, and the worst 10% of yields. Model scores and failures are visible separately. Humid-air, dry-spell, flowering heat and scouting indicators are evaluated from the same weather and events. Calibrated disease and pest yield-loss inputs are optional; the supplied implementation does not estimate actual field infections or insect damage.
- **Decision.** A plan must pass the active model constraints before it can enter the eligible Pareto set. The four axes are annual operating margin, annual net irrigation, historical 30-year soil carbon change and climate resilience. A separate diagnostic frontier remains available when all plans fail. The producer sees each strategy's preferred feasible plan, or an empty result if its requirements cannot be satisfied.

## Change a decision

Make a copy of `settings.json`, then run `python -m fieldshift --settings my-settings.json --output my-results`. Use a new output directory to retain the original report.

| Setting | Interpretation |
|---|---|
| `equipment` | Set an operation to `false` to exclude plans that require it. `true` means available, `null` means unknown and the output identifies the assumption. |
| `capacity_mm_day`, `irrigation_alpha` | Net irrigation delivery limit and trigger policies. Alpha 1 is rainfed. Other alpha values are translated to the native soil-moisture target. |
| `pilot_management`, `cycles`, `covers`, `tillage`, `sowing` | Predeclared comparisons and management alternatives. The optional catalog mode uses the cross-product rather than the named panel. |
| `failure_limit`, `failed_model_share_limit`, `tail_weight` | Climate guard and relative weight of the poorest seasons. |
| `required_water_profile` | Set to the exact name of one of the three profiles to enforce its yield-loss, sensitive-stage stress and thermal requirements. |
| `unsown_cost_treatment` | `committed` retains planned non-yield-dependent annual crop costs as a conservative case when sowing fails. `avoid_seed` removes the published seed line if planting never took place; a planted crop that later fails keeps the seed cost. |
| `maize_after_maize_factor`, `irrigation_cost_scale` | The empirical harvest multiplier after maize defaults to 0.86. The multiplier on fixed and volumetric irrigation costs defaults to 1. Historical sensitivity results also show a neutral predecessor, irrigation costs 25% lower or higher and the unsown seed alternative. |
| `calibrated_climate_coefficients` | Optional evidence-backed weather-exposure coefficients. Baseline responses fit before the training cutoff and are frozen for future climate. |
| `site` and data directory | This release includes a complete data package for one point. Another site requires its own complete weather, soil, erosivity, climate and management data. Changing the coordinate alone triggers a validation error. |

## Files and evidence

| File | Use |
|---|---|
| `results/index.html` | Farmer input form and side-by-side changes from the matched plan. |
| `results/technical.html` | All plans, member-level constraints, sensitivity and trade-off chart. |
| `demo/` | Static competition site, evidence page and captioned walkthrough video. |
| `results/plans.csv` | One row per evaluated plan and starting phase. |
| `results/results.json` | All scores, rainfed comparisons, soil constraints, phase ranges, uncertainty and calibration metadata. JSON null means unavailable or undefined. |
| `results/season-ledger.jsonl.gz` | Calendar-year records keyed by plan, forcing, initialization and year, with half-month inputs, water and carbon fluxes, economic components and event dates. |
| `data/validation/` | Regional crop progress, county yields, CDL point classifications, model checks and coverage. |
| `data/climate/` | NASA projection series, source/version hashes, CO₂ and historical forcing checks. |
| `data/economics/budgets.json` | Crop prices, market units, operating budgets, irrigation and rye operation costs with source notes. |
| `docs/` | Mathematical model, crop and water physics, soil, climate, forage and evidence boundaries. |
| `tools/` | Source retrieval, calibration and validation utilities. The normal model run uses the packaged snapshots. |

The soil and climate reports supplied by the team contained the mathematical designs and pilot evidence. Their separate source repositories and stand-alone parameter library were unavailable. Those components have been implemented from the documented methods and cited public sources. The water core was checked against independently saved outputs from the earlier model. Early rye in standing maize is an experimental comparison. It remains outside eligible recommendations until its effect on the cash crop is independently checked.

[Model and evidence guide](docs/integrated-model.md) · [Crop and water equations](docs/crop-water.md) · [Soil model](docs/soil.md) · [Climate model](docs/climate.md) · [Forage model](docs/forages.md)

[Satellite checks](docs/satellite-checks.md) · [Rainfall comparison](docs/precipitation-check.md) · [Irrigation and rye sensitivity](docs/management-sensitivity.md)

The release ZIP includes a SHA-256 inventory. To verify a copy without running the simulations, use `python tools/release.py verify path/to/Field-Shift-Integrated-Model.zip` from the extracted project. Verification uses only the Python standard library and checks consistency across the dashboard, scores, CSV and season records.

Run `python tools/check_scores.py results` to reconstruct the published scores directly from the compressed season records. This independent calculation checks the economic margin, matched irrigation return, annual erosion limits, thirty-year carbon change, climate failure frequencies, lower-tail yields and the ensemble quartile. It runs without installing model dependencies.
