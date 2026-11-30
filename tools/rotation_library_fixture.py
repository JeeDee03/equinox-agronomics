"""Write tests/fixtures/rotation-library.json: Python candidates for several farms.

tests/test_rotation_library.js checks that the browser library reproduces them, and
tests/test_candidates.py checks the fixture is current.
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift import candidates, suitability  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/rotation-library.json"


def cases():
    pilot = json.loads((ROOT / "sites/harrison-pilot-answers.json").read_text())
    iowa = suitability.climate_normals(pd.read_csv(ROOT / "data/power-daily.csv.gz"))
    warm = {"tavg_c": [12, 13, 16, 19, 23, 27, 29, 29, 26, 21, 16, 12], "tmin_c": [5, 6, 9, 12, 16, 20, 22, 22, 19, 14, 9, 5],
            "precip_mm": [40] * 12, "annual_precip_mm": 480.0}
    tilled = {**pilot, "current": {"cycle": ["maize"], "cover": "none", "tillage": "conventional", "irrigation_alpha": 1},
              "irrigation_access": "yes", "markets": {"sorghum": True, "sunflower": False}, "forage_outlet": True,
              "equipment": {"interseeding": False}}
    return [
        {"name": "pilot", "answers": pilot, "normals": iowa, "segments": {"A": 6.2, "B": 7.6}},
        {"name": "pilot-small-change", "answers": {**pilot, "change_appetite": "small"}, "normals": iowa, "segments": {"A": 6.2}},
        {"name": "tilled-continuous-maize-irrigated", "answers": tilled, "normals": iowa, "segments": {"main": None}},
        {"name": "warm-dry", "answers": {**pilot, "current": {"cycle": ["maize", "soybean"], "cover": "none", "tillage": "no_till", "irrigation_alpha": 1}},
         "normals": warm, "segments": {"main": 7.9}},
    ]


def build():
    out = []
    for case in cases():
        result = candidates.build(case["answers"], case["normals"], case["segments"])
        out.append({**case, "result": json.loads(json.dumps(result))})
    return out


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(build(), indent=1) + "\n")
    print(f"Wrote {FIXTURE}")
