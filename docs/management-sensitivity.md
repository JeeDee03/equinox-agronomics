# Water delivery and rye management sensitivity

This check follows one maize–soybean rotation for 1996–2025 at 41.7° N, 95.8° W. Maize comes first. Both branches use no-till and sow cereal rye after the modeled harvest. A common wet-start rainfed maize–soybean history runs from 1984 through 1993, followed by two rainfed warm-up years with each trial's rye parameters. Every irrigation return uses the incremental operating margin over its own matched rainfed branch, divided by net irrigation volume. The irrigation controller uses α = 0.5. The underlying weather, original cash sowing windows and regional constant-price budget are shared across all cases. [Weather and canopy model](crop-water.md) · [Budget](../data/economics/budgets.json)

The production baseline uses 8 mm/day delivery capacity, rye shoot production of 47 kg dry matter/ha per mm transpired, and termination ten days before the maize sowing window opens on April 20. Each row changes one assumption. The 4 mm/day capacity, ±20% rye conversion and four-day advance are trial settings. The site has no observations of these operations or of its equipment capacity.

| Historical scenario | Irrigation, m³/ha/year | Extra margin, USD/ha/year | Extra margin/water, USD/m³ | 30-year ΔSOC, rainfed / irrigated, Mg C/ha | Years over erosion tolerance, rainfed / irrigated |
| --- | ---: | ---: | ---: | ---: | ---: |
| Production baseline | 1,304 | 361.40 | 0.277 | −3.49 / −3.07 | 8 / 3 |
| Delivery limited to 4 mm/day | 1,235 | 356.59 | 0.289 | −3.49 / −3.02 | 8 / 3 |
| Rye conversion 37.6 kg/ha/mm | 1,373 | 382.50 | 0.279 | −3.92 / −3.43 | 9 / 3 |
| Rye conversion 56.4 kg/ha/mm | 1,272 | 360.65 | 0.284 | −3.16 / −2.84 | 8 / 3 |
| Rye termination April 6 before maize | 1,296 | 360.50 | 0.278 | −3.53 / −3.11 | 8 / 3 |

Halving delivery capacity reduced average applied water by 69.3 m³/ha/year and incremental operating margin by USD 4.81/ha/year. Reducing rye productivity lowered mean irrigated rye shoot mass at termination from 1,209 to 1,023 kg dry matter/ha. Raising productivity increased it to 1,340. Earlier termination reduced it to 1,179. Across all five assumptions, every irrigated history exceeded the annual soil loss limit in three years. These results do not qualify this rotation for the integrated recommendation. Other rotations, future climates and initial moisture bounds have separate comparisons.

All branches preserved the same 29 planting operations, and soybean missed its sowing trigger in 1997. Rye termination before maize was April 10 in the baseline and April 6 in the timing trial. The maximum daily water balance residual was 3.14 × 10⁻¹³ mm or smaller, annual residuals were below 3.48 × 10⁻¹² mm, and water storage matched exactly across annual boundaries. Maximum carbon balance residual was below 1.43 × 10⁻¹⁴ Mg C/ha. These checks verify numerical accounting. [Full year-by-year results](../data/validation/management-sensitivity.json)

From the project folder, `python tools/check_management_sensitivity.py` reproduces the experiment in one process using only bundled inputs. The trial uses a private copy of the rye efficiency setting and checks every cash planting date against the production thermal policy. It writes only the sensitivity JSON and does not alter the main simulation cache. [Reproduction tool](../tools/check_management_sensitivity.py)
