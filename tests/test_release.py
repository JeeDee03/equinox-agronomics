import csv
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.root = self.base / "EquinoxAgronomics"
        self.root.mkdir()
        # The fixture uses real entrypoint names and a tiny complete set of annual records.
        for name in release.REQUIRED:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"fixture\n")
        # Small fixture has a distinct declared panel digest.
        digest = hashlib.sha256(b"plan\n").hexdigest()
        self.enterContext(patch.object(release, "PUBLISHED_PLAN_DIGEST", digest))
        for name in release.CHECK_SOURCES.values():
            self.write(name, {})
        self.settings = {"screen_all_cycles": True, "initializations": ["wet", "dry"],
                         "historical": [1999, 2000], "future": [2040, 2041], "cycles": [["maize"]]}
        self.write("settings.json", self.settings)
        modes = {mode: {"soil": {m: {} for m in ("historical", *release.MODELS)},
                        "climate": {"models": {m: {} for m in release.MODELS}}} for mode in ("wet", "dry")}
        plan = {"id": "plan", "plan": {"cycle": ["maize"], "phase": 0, "alpha": 1, "tillage": "no_till",
                                       "cover": "none", "sowing": "temperature"}, "by_initialization": modes}
        self.results = {"independent_checks": dict.fromkeys(release.CHECK_SOURCES, {}), "settings": self.settings, "models": list(release.MODELS), "plans": [plan],
                        "reference_id": "plan", "distinct_evaluated_cycles": 1, "catalog_cycle_count": 1,
                        "strategy_choices": dict.fromkeys(("water", "soil", "climate")),
                        "physical_audit": {"status": "passed", "checked_candidate_phases_and_managements": 1,
                                           "unique_series": 10, "checked_season_records": 20}}
        self.publish_report()
        with (self.root / "results/plans.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerows([["id"], ["plan"]])
        self.rows = []
        for forcing in ("historical", *release.MODELS):
            for mode in modes:
                for year in ((1999, 2000) if forcing == "historical" else (2040, 2041)):
                    self.rows.append({"plan": "plan", "forcing": forcing, "initialization": mode,
                                      "year": year, "half_months": [None] * 24})
        self.write_ledger()

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value))

    def publish_report(self):
        self.write("results/results.json", self.results)
        for page in ("results/index.html", "demo/index.html"):
            (self.root / page).write_text('<script id="farmer-data" type="application/json">' + json.dumps({"plans":self.results["plans"]}) + '</script>')
        (self.root / "results/technical.html").write_text(
            '<script id="result" type="application/json">' + json.dumps(self.results) + '</script>')

    def write_ledger(self):
        lines = "\n".join(json.dumps(row) for row in self.rows).encode() + b"\n"
        (self.root / "results/season-ledger.jsonl.gz").write_bytes(gzip.compress(lines, mtime=0))

    def test_rebuild_identical_and_verify_without_cache(self):
        for name in (".fieldshift-cache/large.json", "pilot-results/results.json", "tools/__pycache__/old.pyc"):
            p = self.root / name
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(b"never release")
        a, b = self.base / "a.zip", self.base / "b.zip"
        first, second = release.build(self.root, a), release.build(self.root, b)
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(release.verify(a)["season_records"], 20)
        with zipfile.ZipFile(a) as z:
            self.assertEqual(z.getinfo("EquinoxAgronomics/Open Results.command").external_attr >> 16, 0o100755)
            self.assertIn("EquinoxAgronomics/data/soil/ia-rusle2-climate.zip", z.namelist())
            self.assertFalse(any("cache" in name or "pilot-results" in name for name in z.namelist()))

    def test_incomplete_ledger_preserves_previous_release(self):
        dst = self.base / "delivered.zip"
        dst.write_bytes(b"previous release")
        self.rows[1]["year"] = self.rows[0]["year"]
        self.write_ledger()
        with self.assertRaisesRegex(release.ReleaseError, "season coverage"):
            release.build(self.root, dst)
        self.assertEqual(dst.read_bytes(), b"previous release")

    def test_digest_mismatch_even_if_zip_crc_passes(self):
        valid, altered = self.base / "valid.zip", self.base / "altered.zip"
        release.build(self.root, valid)
        with zipfile.ZipFile(valid) as source, zipfile.ZipFile(altered, "w") as dest:
            for entry in source.infolist():
                data = source.read(entry)
                if entry.filename == "EquinoxAgronomics/run.sh":
                    data += b"# revised\n"
                dest.writestr(entry, data)
        with zipfile.ZipFile(altered) as z:
            self.assertIsNone(z.testzip())
        with self.assertRaisesRegex(release.ReleaseError, "SHA-256"):
            release.verify(altered)

    def test_dashboard_and_validation_must_match_published_files(self):
        dst = self.base / "trial.zip"
        (self.root / "results/technical.html").write_text('<script id="result" type="application/json">{}</script>')
        with self.assertRaisesRegex(release.ReleaseError, "dashboard"):
            release.build(self.root, dst)
        self.publish_report()
        self.write(release.CHECK_SOURCES["imerg-power-check"], {"held_out": "changed"})
        with self.assertRaisesRegex(release.ReleaseError, "validation differs"):
            release.build(self.root, dst)

    def test_incomplete_panel_rejected(self):
        with patch.object(release, "PUBLISHED_PLAN_DIGEST", "unknown"):
            with self.assertRaisesRegex(release.ReleaseError, "Plan IDs"):
                release.build(self.root, self.base / "missing-plan.zip")

    def test_missing_results_cannot_be_packaged(self):
        (self.root / "results/index.html").unlink()
        with self.assertRaisesRegex(release.ReleaseError, "Missing results/index.html"):
            release.build(self.root, self.base / "unfinished.zip")


if __name__ == "__main__":
    unittest.main()
