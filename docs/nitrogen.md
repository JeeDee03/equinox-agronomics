# Nitrogen accounting

Equinox Agronomics does not simulate soil nitrogen pools. It reports three
planning numbers per plan, computed from the simulated seasons
(`fieldshift/nitrogen.py`, parameters and sources in `data/soil/nitrogen.json`).

**Fertilizer N (kg N/ha/yr).** Published rate guidance by crop and predecessor:

| Crop | Predecessor | Rate | Basis |
|---|---|---:|---|
| Maize | soybean | 153.6 kg/ha (137 lb/ac) | ISU Corn N Rate Calculator MRTN, high-price case |
| Maize | maize or other non-legume | 201.8 kg/ha (180 lb/ac) | ISU most-profitable range midpoint |
| Maize | alfalfa | 0 | Yost, Coulter & Russelle 2013–2014: first-year corn after a good stand rarely responds |
| Winter wheat | any | 67.3 kg/ha (60 lb/ac) | UNL EC143 dryland example |
| Oats, sunflower, sorghum | any | 45 / 67 / 101 kg/ha | planning defaults, not from a cited recommendation |
| Soybean, alfalfa | any | 0 | legumes |

The ISU rates are total rates for each rotation; no separate soybean credit is
subtracted.

**Harvested N (kg N/ha/yr).** Simulated dry harvest multiplied by IPNI removal
coefficients: maize 0.67 lb N/bu, soybean 3.25, winter wheat 1.17, sorghum 0.66,
alfalfa 51 lb N per ton of dry matter. Oats and sunflower use typical grain
composition.

**Nitrate-loss index (relative to the reference plan).** Nitrate leaving the root
zone ≈ concentration × drainage. Concentration starts from the maize–soybean
baseline of the Iowa Nutrient Reduction Strategy (INRS). It is reduced by the
INRS field-level practice efficiencies, which are multiplied because the INRS
reductions are not additive: rye cover −31%, extended rotation (at least two
alfalfa years in four or five) −42%. Drainage is the plan's modeled mean.
Dividing by the reference plan gives the index; 0.70 means 30% less nitrate
than today's management.

Crops outside the INRS evidence (winter wheat, sunflower, sorghum, oats outside
an extended rotation) get no practice credit. Their concentration is scaled by
fertilizer N relative to a maize–soybean rotation, and the plan is flagged
`approximate`.

Limits: no mineralization, immobilization or denitrification; one rate per
crop and predecessor, not field-tested; drainage inherits the water model's
limitations (see `water-checks.md`). The index ranks plans; it is not a load
estimate.

Sources: [ISU spring 2022 N rates](https://www.agronext.iastate.edu/soilfertility/currenttopics/Spring2022Nfertilization4-12-2022.pdf) ·
[ISU SP 435, INRS nitrogen practices](https://www.agronext.iastate.edu/soilfertility/info/SP435.pdf) ·
[UNL EC143](https://extensionpubs.unl.edu/publication/ec143/na/pdf/view) ·
[IPNI removal via Fertilizer Canada NutriFacts](https://fertilizercanada.ca/wp-content/uploads/2015/11/NutriFacts-NA-1.pdf) ·
[Yost et al., UMN](https://conservancy.umn.edu/items/5e23df97-f66d-4ef7-a3dd-42484fbb6cb9)
