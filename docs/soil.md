# Erosion and soil carbon

The soil model uses the annual records produced by the common crop and water engine. Each row covers a unique calendar year and carries 24 half-month summaries. The engine provides dry shoot biomass, physical harvested yield, rye biomass at termination, retained residue fraction, living canopy, ground-contact residue, near-surface moisture and weather. A missed planting keeps zero crop production and still incurs precipitation-driven soil loss. This is an independent implementation of the supplied soil model specification. The team's original Python modules, parameter workbook and plot records were unavailable.

## Site and regional rainfall

The pilot field lies at 41.726° N, 95.873° W in Harrison County (`sites/harrison-pilot.json`). Two slope segments carry their own SSURGO components: A is Monona silt loam on 7% slopes, 64% of the area, slope length 213 m, P = 0.5. B is Ida silt loam on 17% slopes, 36% of the area, slope length 86 m, P = 0.8. Slope lengths were measured between the field's contour grass strips. The observed management is corn, corn, soybean under no-till (USDA CDL 2016–2025, NASA HLS). The earlier reference point at 41.7000° N, 95.8000° W (mapped Monona 20–30% slopes, not cropland) remains available as `sites/loess-hills-reference.json`.

* The component's representative slope is 25%, USLE slope length 37 m, surface whole-soil K 0.32 in US units (0.042144 SI), and T is 5 short tons/ac/year (11.2085 Mg/ha/year). The default P of 1 assumes no credit for terraces, contouring or grass strips. It is a management scenario. Confirm practices and slope segments before using the result on a parcel. [USDA Soil Data Access](https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest) · [SSURGO metadata and units](https://www.nrcs.usda.gov/sites/default/files/2022-08/SSURGO-Metadata-Tables-and-Columns-Report.pdf)
* The top 18 cm have 2.7% OM and bulk density 1.28 g/cm³. The next 12 cm have 0.7% OM and bulk density 1.33. Multiplying each horizon's thickness, fine-earth density and OM yields 73.38 Mg OM/ha in a 3,900 Mg/ha layer. An assumed C:OM of 0.58 gives **42.56 Mg C/ha**. No coarse fragments were reported for these horizons. The 0–30 cm water limits are thickness-weighted volume fractions. Current survey attributes provide the common initial condition in the controlled scenario comparison. They are not historic or projected SOC observations. [USDA Soil Data Access](https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest)
* Harrison County's official RUSLE2 climate file contains an annual R of 147.331 in US units or **2,507.57 MJ mm ha⁻¹ h⁻¹ yr⁻¹**. Its twelve monthly densities multiplied by reference monthly precipitation recover the published annual value within rounding. The default experiment apportions each monthly erosivity between its two half-months in proportion to their day counts. This represents long-term seasonal storm climatology. Year-specific variation in soil loss then reflects the calendar, canopy and residue under the shared weather. This is a RUSLE-style screening implementation. NRCS official assessments use the complete RUSLE2 software and database. [Iowa climate archive](https://fargo.nserl.purdue.edu/RUSLE2_ftp/Climate_data/IA%20clim011603.zip) · [USDA RUSLE2](https://www.nrcs.usda.gov/resources/tech-tools/water-erosion-rusle2)
* The optional `density_times_precipitation` scenario multiplies each half-month's **common accumulated precipitation** (mm) by its month's climatological erosivity density in SI per mm. Its rainfall timing and annual amount vary with weather. Density transfer to a new climate assumes unchanged storm intensity per unit rainfall within each month. Changing high-intensity storm structure is unresolved; neither mode observes event EI30. The same mode must be used for all comparison plans. [USDA RUSLE2 science](https://www.ars.usda.gov/ARSUserFiles/60600505/RUSLE/RUSLE2_Science_Doc.pdf)

## Annual surface loss

```text
A_y = K · LS · P · sum_i (R_i · CC_i · SC_i)                  [Mg soil / ha / year]
s = sin(arctan(slope_pct/100))
beta = (s/0.0896) / (3 s^0.8 + 0.56), m = beta/(1+beta)
L = (length_m/22.13)^m
S = 10.8s + 0.03 (slope < 9%), or 16.8s − 0.50
LS = L · S
CC = 1 − Fc exp(−0.34 H_c) − (1 − Fc) Fr exp(−0.34 H_r)
SC = exp(−0.035 · 100 · F_residue)
```

Fc and Fr are normalised canopy fractions for the cash crop and rye. Rye receives the canopy share still open below the cash crop. This overlap closure is a screening assumption; half-month means cannot resolve the exact day of an operation. Droplet fall heights H are in metres. Cash heights interpolate USDA AH-703 Table 5-2 after planting. Alfalfa uses the established forage value in Table 5-3. Sunflower uses the maize height curve as an explicit proxy; winter rye before termination uses the 0.2 ft small-grain dormant/vegetative height. Ground cover consists of the engine's retained dead residue. It never includes the same live rye biomass until termination. Prior-land-use, roughness and soil-moisture erosion subfactors remain neutral pending field-specific parameterization. Ground cover carries the direct tillage effect. The C index cannot be interpreted as a validation of plot erosion, gullies or sediment leaving the field. [USDA Agricultural Handbook 703](https://www.ars.usda.gov/ARSUserFiles/60600505/RUSLE/AH_703%20-%20Predicting%20Soil%20Erosion%20by%20Water%20-%20A%20Guide%20to%20Conservation%20Planning%20With%20the%20RUSLE%20%28RUSLE%29.pdf)

The erosion rule passes only when every simulated calendar year satisfies A ≤ T. A missing T gives an unknown status. A favourable thirty-year mean cannot cancel one bad year. The neighbouring soil pilot A (7%, 213 m) and B (17%, 86 m) remain separate benchmarks. Their independently recalculated LS and SOC initialization agree within the report's rounding. For pilot B the reported early-rye mean of 9.4 Mg/ha/year is below 11.2, but one of thirty years violated T. The archive retains that failure. Its source HLS observations, management time series and code were unavailable for exact replay. See `data/soil/neighbouring-pilots.json`.

## Carbon balance and uncertainty

```text
surface C = 0.45 · (retained cash stover DM + terminated rye shoot DM)
root C = sum[(root tissue C + rhizodeposition C) · fraction in 0–30 cm]
retained C = h_root · root C + h_residue · surface C
exposure = sum_halfmonths[days · 2^((T−10)/10) · fW] / days_in_year
mineralized C = active_start · [1 − exp(−k_ref · f_tillage · exposure)]
eroded C = min(available SOC, A_y · CER · SOC_start / M_top)
SOC_end = SOC_start + retained C − mineralized C − eroded C
J_soil = SOC_end_of_year_30 − SOC_initial                           [Mg C / ha]
```

The site starts with 65% of its SOC in a stable pool. Mineralization removes carbon from the active pool, erosion draws proportionally from both remaining pools, and retained crop inputs feed the active pool. The annual ledger reports all flows, end pools and the closure residual. Residue carbon means physical retained material at harvest; carbon processing occurs through the annual humification calculation. The engine's surface mulch decay describes loss of protective cover. It does not add a second SOC input. The belowground transfer of a perennial is a turnover scenario; repeated harvests cannot create independent full root stocks.

* Half-month moisture is the common field simulation's 0–30 cm volume-average theta. The default response `fW=clip[(theta−WP)/(FC−WP),0,1]` and Q10 based on air temperature are transparent transfer assumptions. They do not calibrate decomposition at the reference point or capture anoxic suppression. Switch `moisture_mode="neutral"` to test the earlier pilot assumption.
* For a site file with `soil_calibration`, k_ref is the equilibrium value under the observed management on the site's main segment (`tools/calibrate_soil_decay.py`; pilot: 0.01387/year after the v1.0 water and maize changes). Without it the default is 0.040/year, the alternative Iowa field-experiment calibration **reported in the supplied study**, which also remains a sensitivity case. Neither is a direct measurement. Compare at least 0.0125, 0.019, 0.040 and 0.044. Default h_root/h_residue are 0.20/0.06 and CER=2.0. The no-till/reduced/conventional decomposition multipliers 0.80/0.90/1.00 are scenario coefficients from the pilot. Their independence from k, sensitivity to root depth and modern residue return require local observations. Other useful ranges in the source are CER 1.2–3, h_root 0.16–0.30, OM carbon share 0.50–0.58 and root input ±30%.
* Iowa measurements give mean **root carbon** of 0.8107/0.6075 Mg C/ha in maize/soybean. This parameter already contains root tissue C. The upper observed root-to-shoot ratios of 0.13/0.26 and tissue C fractions 0.3962/0.4141 bound the root input in low-biomass years. Rhizodeposition is applied once. Depth fractions are the midpoints of published Iowa 0–30 cm ranges (52–94% and 54–84%), giving 0.73 and 0.69. Midpoints and the low-growth cap are modeling choices. [Ordóñez et al. 2020](https://doi.org/10.1016/j.eja.2020.126130) · [Nichols et al. 2019](https://agris.fao.org/search/en/records/65dfe2340f3e94b9e5dd364e)
* Sorghum, sunflower and wheat use USDA root:shoot coefficients 0.18, 0.06 and 0.20. Oats/alfalfa use the original report's root-C caps of 0.36/1.50 Mg/ha bounded at low biomass by USDA ratios. A rye cover dry-shoot:root ratio of 3.667 and exudation factor of 0.31 come from SoilManageR. The other species' topsoil allocation of 0.70 and additional crops' exudation of ~0.65 are transfer scenarios, with larger local uncertainty. Root retention is applied only to the fraction entering the modeled layer. The fall-height, depth and allocation table is in `data/soil/soil-crop-traits.json`. Alfalfa is the deepest-rooting temperate crop in Fan et al. (2016) (fitted maximum depth 177 cm), so its true 0–30 cm share is likely below the 0.70 transfer; established stands can also hold more root carbon than the 1.5 Mg C/ha cap. The soil sensitivity therefore brackets alfalfa root inputs from ×0.79 (topsoil share 0.55) to ×2.0 (root carbon doubled); on pilot segment A this moves the alfalfa–alfalfa–maize–oats 30-year SOC change from +1.55 to between +1.03 and +3.95 Mg C/ha. [Fan et al. 2016](https://doi.org/10.1016/j.fcr.2016.02.013) [USDA entity-scale methods, Table 3-3](https://www.usda.gov/sites/default/files/documents/USDA-Methods-Report-Chapter-3.pdf) · [SoilManageR](https://doi.org/10.1111/ejss.70102)
* Carbon dynamics do not update water holding capacity. Cumulative soil loss sufficient to remove the surface survey horizon invalidates fixed K and the original 0–30 cm hydraulic profile. The simulator keeps the diagnostic ledger, flags the domain break and withholds a scored SOC change after that break. Earlier smaller changes also carry profile uncertainty. The stock changes are scenario differences, unsuitable as independently verified sequestration credits.

## Exact data extraction

The included `ssurgo-response.json` and `ssurgo-fragments.json` are direct returns from two read-only queries to USDA Soil Data Access, retrieved November 15, 2026. Use `format=JSON+COLUMNNAME` with the HTTP POST service above.

```sql
SELECT co.cokey, co.mukey, co.compname, co.tfact, co.slope_r, co.slopelenusle_r,
       ch.hzdept_r, ch.hzdepb_r, ch.kffact, ch.kwfact, ch.om_r, ch.dbthirdbar_r,
       ch.wthirdbar_r, ch.wfifteenbar_r, ch.chkey
FROM SDA_Get_Mukey_from_intersection_with_WktWgs84('POINT(-95.8 41.7)') loc
JOIN component co ON co.mukey=loc.mukey
JOIN chorizon ch ON ch.cokey=co.cokey
WHERE co.majcompflag='Yes'
ORDER BY co.comppct_r DESC, ch.hzdept_r;

SELECT ch.chkey, SUM(COALESCE(f.fragvol_r,0)) AS fragments_pct
FROM chorizon ch LEFT JOIN chfrags f ON f.chkey=ch.chkey
WHERE ch.cokey='28642384' GROUP BY ch.chkey ORDER BY ch.chkey;
```

The official `ia-rusle2-climate.zip` contains a SQLite 2.1 database, IA clim011603.gdb. `harrison-climate.xml` is the unmodified record extracted using the SQLite 2.8.17 shell with `SELECT data FROM climates WHERE name='Harrison County'`. The archive file date is 2007 and the county climate scientific version is 20021206. This is the currently distributed county climatology in that archive. It is not a 2026 estimate. The integration runtime reads the extracted record directly and needs no legacy database library.
