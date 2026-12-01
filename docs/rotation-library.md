# Rotation library: strategy templates, farmer answers and filters

The screen does not start from a fixed list of rotations. It starts from what the
farmer does now and what grows and sells at the field, then proposes changes of
increasing size. The same candidate list feeds the detailed U.S. engine and the
global coordinate screen.

```
farmer answers ──┐
location normals ─┼─> local crop pool ──> strategy templates ──> candidates ──> filters ──> simulate & rank
soil pH per segment ┘
```

## Farmer questions

| Question | Field in the answers file | Used by |
|---|---|---|
| Where is the field? | site file (coordinates, segments) | weather, soil, crop pool |
| What do you grow now, in order? Cover crop? Tillage? | `current` | reference plan, every template |
| Can you irrigate? | `irrigation_access` | water filter, irrigated variant |
| What matters most? (rank) | `priorities` | ordering of candidates |
| How big a change would you consider? | `change_appetite` | which templates run |
| Do you have, or can you hire, these operations? | `equipment` | equipment filter |
| Can you sell these crops nearby? | `markets` | market filter |
| Do you keep livestock or know a hay buyer? | `forage_outlet` | alfalfa |

Unanswered items count as unknown. Unknown never excludes a plan; it shows up
as a flag the farmer confirms. Crops already grown are assumed sellable. The
pilot answers are in `sites/harrison-pilot-answers.json`.

## Local crop pool

`fieldshift/suitability.py` runs the EcoCrop limiting-factor model (Hijmans et
al. 2001; `dismo` and `Recocrop`) on monthly normals of any daily weather table.
NASA POWER makes it global. Crop requirements come from FAO ECOCROP
(`data/rotations/crops.json`).

- **Temperature:** mean temperature is scored on the TMIN–TOPMN–TOPMX–TMAX
  trapezoid. A month whose mean minimum minus 5 °C reaches the killing
  temperature scores zero.
- **Season length:** the minimum season plus one month (Recocrop's choice). The
  crop score is the best season start.
- **Rainfall:** annual rainfall on the ECOCROP rainfall trapezoid (annual totals
  are the database's units). With irrigation, only the excess side applies.
- **Winter wheat:** ECOCROP has no winter-hardy entry, so overwintering is checked
  separately. Wheat needs a cold month for vernalization. A coldest-month mean
  minimum below −16 °C is flagged as winterkill risk, not excluded: hardened
  crowns survive about −20 °C, and about 7 cm of snow protects them near −40 °C
  air (Aase & Siddoway 1979).
- **Soil pH:** outside the ECOCROP absolute range is a flag, not an exclusion.
  The species ranges are coarse; oats, for example, stop at 7.5, yet they grow on
  calcareous Iowa loess.

Statuses: suitable (score ≥ 0.5), marginal (0–0.5 or flagged), unsuitable (0).
At the pilot, all seven catalogue crops are usable. Oats are marginal on
segment B because of pH 7.6.

## Strategy templates (`data/rotations/strategies.json`)

Templates are written in crop roles (row cereal, grain legume, winter or spring
small grain, drought-tolerant cereal, oilseed, perennial forage), so they carry
over to places with a different crop pool.

| Template | Change | Rule |
|---|---|---|
| Keep the current system | none | reference |
| Add a cereal rye cover | small | same crops; post-harvest, early-seeded or planting-green rye |
| Switch to no-till | small | if the farm tills |
| Fewer maize years | small | drop one maize year (continuous maize → maize–legume) |
| Add a small grain | moderate | insert or substitute a winter/spring small grain after the legume |
| Drought hedge | moderate | swap one maize year for sorghum or sunflower |
| Legume and small grain, no maize | large | two-year legume–small-grain cycle |
| Extended forage | large | alfalfa–alfalfa–maize–small grain (needs a forage outlet) |

Continuous maize and maize–soybean are added as comparators. They are
simulated for context but never recommended.

## Filters

Each candidate gets pass / flag / fail per filter, with reasons:

- **agronomic:** return intervals and no three crops of one family in a row
  (`plans.rotation_issue`);
- **climate_window and water:** the crop-pool result for every crop on every
  segment; an irrigated plan fails without irrigation access;
- **soil:** pH flags per segment;
- **equipment:** operations the plan needs (cover drilling, interseeding,
  termination, hay cutting) against the answers;
- **market:** every sold crop needs an outlet; alfalfa needs livestock or a hay buyer.

Candidates with no failing filter are eligible. `--answers` on the command line
builds the list, simulates the eligible candidates and writes `candidates.json`
next to the results:

```
python tools/run_accelerated.py --pilot --site sites/harrison-pilot.json --segment A \
    --answers sites/harrison-pilot-answers.json --output results/pilot-A
```

For the pilot answers, the templates reproduce every plan in the former
hand-picked panel that applies to a maize–maize–soybean farm. They add
maize–soybean–winter wheat, maize–soybean–sorghum and oats–soybean.

## In the planner

The farmer page (`tools/build_demo.py --field … --site … --answers …`) puts the library to work:

- **What we see at your field.** For the pilot, the page shows the observed
  system (USDA CDL 2016–2025 and NASA HLS: corn, corn, soybean; no-till; no
  winter cover). It also shows the crops that suit the climate on every
  segment. The form underneath is pre-filled, so the farmer only corrects
  what is wrong. For entered coordinates, the page computes the crop pool from
  NASA POWER normals once the weather loads.
- **Your options.** Change appetite, local buyers for crops not grown now, a
  forage outlet, and the equipment for interseeding and hay.
- **Results.** Only plans that an eligible candidate proposes are shown. Each
  card names its strategy and the reason for it, lists what to check with the
  farmer (the flags), and states the hillslope practice needed to stay within
  the soil-loss limit. Plans hidden by the answers are counted, with the
  reason. On the coordinate screen the same candidates replace the published
  rotation list.

Known limit: the vernalization rule rejects winter wheat where the coldest
month stays above 10 °C. That excludes autumn-sown, low-vernalization wheat as
grown around the Mediterranean.

## Extending

Adding a crop means adding its ECOCROP parameters, role, family, return
interval, market type and operations to `crops.json`, and a crop process to
the engine. For the coordinate screen, a crop needs an FAO-56 profile. Adding
a strategy means adding a template; the filters apply unchanged.
