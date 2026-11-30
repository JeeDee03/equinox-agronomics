"""Refresh the ECOCROP block of data/rotations/crops.json from the Recocrop package.

Needs `pip install rdata` and a clone of https://github.com/cran/Recocrop:
    python tools/import_ecocrop.py path/to/Recocrop/inst/parameters/ecocrop.rds
Only the ECOCROP numbers change; roles, markets and other fields are kept.
"""
import json
import sys
from pathlib import Path

import rdata

CATALOGUE = Path(__file__).resolve().parents[1] / "data/rotations/crops.json"
FIELDS = ["GMIN", "GMAX", "KTMP", "TMIN", "TOPMN", "TOPMX", "TMAX", "RMIN", "ROPMN", "ROPMX", "RMAX"]

table = rdata.read_rds(sys.argv[1])
cat = json.loads(CATALOGUE.read_text())
for crop, spec in cat["crops"].items():
    name = spec["ecocrop"]["ecocrop_name"]
    row = table[table.NAME.astype(str) == name].iloc[0]
    spec["ecocrop"].update({f.lower(): float(row[f]) for f in FIELDS})
    spec["ecocrop"].update(ph_min=float(row["PHMIN"]), ph_max=float(row["PHMAX"]))
CATALOGUE.write_text(json.dumps(cat, indent=1) + "\n")
print(f"Updated {len(cat['crops'])} crops")
