"""Surface residue decomposition driven by temperature and recent rain.

Residue is tracked, as before, as a cover index I with ground cover = 1 - exp(-I);
I is proportional to residue mass (crop-specific mass-to-cover coefficients in
engine.MASS_TO_COVER). Decomposition reduces I each day by

    I <- I * exp(-k * f_T * f_W)

    f_T = 2 ** ((T - 25) / 10), capped at 1, and 0 at or below 0 degC
    f_W = min(1, W / 5 mm), where W is a 15-day exponential mean of liquid water

k is the residue's rate per optimal decomposition day. Residue from different
crops shares one index; its rate is the index-weighted mean of the rates of the
material added, so slow wheat straw and fast soybean stover mix without
separate pools.

The crop rates are calibrated (tools/calibrate_residue.py) so that, under the
bundled Harrison County weather (1996-2025), surface residue left at harvest in
mid-October loses on average the field-measured 10-month mass fractions reported
for soybean 74%, maize 71%, sunflower 61% and wheat 36%. Those measurements come
from a long-term dryland study, not from Iowa; they bound the order of magnitude
and the ranking between crops, and the fitted rates are a transfer assumption.
The previous constant decay (0.97 per half-month) removed only about 52% per year
in every climate and for every crop, so no-till residue accumulated to near-full
cover after soybean as well as after maize.
"""
from __future__ import annotations

import math

# Rates per optimal decomposition day, fitted by tools/calibrate_residue.py.
RATE = {"soybean": 0.02099, "maize": 0.01926, "sunflower": 0.0146, "winter_wheat": 0.00688}
# Crops without a measured rate borrow the closest material.
RATE_ALIAS = {"sorghum": "maize", "oats": "winter_wheat", "rye": "soybean", "alfalfa": "soybean"}
WETNESS_DAYS = 15.0
WET_REFERENCE_MM = 5.0
DEFAULT_WETNESS_MM = 2.5


def rate(crop: str) -> float:
    return RATE[RATE_ALIAS.get(crop, crop)]


def response(temp_c: float, wetness_mm: float) -> float:
    if temp_c <= 0:
        return 0.0
    return min(1.0, 2 ** ((temp_c - 25.0) / 10.0)) * min(1.0, max(0.0, wetness_mm) / WET_REFERENCE_MM)


def update_wetness(wetness_mm: float, liquid_mm: float) -> float:
    return wetness_mm + (liquid_mm - wetness_mm) / WETNESS_DAYS


def decay(index: float, k: float, temp_c: float, wetness_mm: float) -> float:
    return index * math.exp(-k * response(temp_c, wetness_mm))


def add(index: float, k: float, crop: str, added_index: float) -> tuple[float, float]:
    """Add residue of one crop; return the new index and its index-weighted rate."""
    if added_index <= 0:
        return index, k
    total = index + added_index
    return total, (index * k + added_index * rate(crop)) / total
