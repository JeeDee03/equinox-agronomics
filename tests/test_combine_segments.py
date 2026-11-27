import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from combine_segments import combine  # noqa: E402


def plan(pid, soc, viol, ok):
    return {"id": pid, "plan": {"cycle": ["maize"]}, "margin_usd_ha_year": 100.0, "water_m3_ha_year": 0.0,
            "delta_soc_30_mg_c_ha": soc, "j_clim": 0.5, "historical_erosion_violations": viol,
            "historical_max_a_over_t": 1.2 if viol else 0.4, "constraint_pass": ok,
            "failed_constraints": [] if ok else ["Annual soil loss exceeds tolerance or is unknown"]}


class CombineSegments(unittest.TestCase):
    def test_area_weights_and_every_slope_must_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirs = {}
            for seg, rows in {"A": [plan("ref", 1.0, 0, True), plan("alt", 3.0, 0, True)],
                              "B": [plan("ref", -2.0, 5, False), plan("alt", 0.0, 0, True)]}.items():
                d = Path(tmp) / seg
                d.mkdir()
                (d / "results.json").write_text(json.dumps({"reference_id": "ref", "plans": rows}))
                dirs[seg] = d
            field = combine("sites/harrison-pilot.json", dirs)
        by = {p["id"]: p for p in field["plans"]}
        self.assertAlmostEqual(by["ref"]["delta_soc_30_mg_c_ha"], 0.64 * 1.0 + 0.36 * -2.0)
        self.assertFalse(by["ref"]["constraint_pass"])          # fails on B only
        self.assertTrue(by["alt"]["constraint_pass"])
        self.assertEqual(field["feasible_ids"], ["alt"])
        self.assertAlmostEqual(by["alt"]["against_reference"]["delta_soc_30_mg_c_ha"], 0.64 * 2 + 0.36 * 2)


if __name__ == "__main__":
    unittest.main()
