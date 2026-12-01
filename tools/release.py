"""Build and verify the complete offline Equinox Agronomics release using only Python's standard library."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "EquinoxAgronomics/"
MANIFEST = "release-manifest.json"
MODELS = ("gfdl_esm4", "giss_e2_1_g", "mpi_esm1_2_lr", "mri_esm2_0")
# Frozen default evaluation panel. A catalog expansion is a separate experiment.
# Hash the sorted plan IDs joined with LF and a final LF.
PUBLISHED_PLAN_DIGEST = "64100bc2147275cb91bb21b29604191c52f550b97840600c1ab2b44e55df63d2"
CHECK_SOURCES = {
    name: f"data/validation/{name}.json" for name in (
        "smap-comparison", "hls-pixel-check", "imerg-power-check", "winter-wheat-regional-check",
        "forage-pilot", "frozen-sowing-trial", "frozen-maize-maturity-trial",
    )
}
CHECK_SOURCES["forcing-validation"] = "data/climate/forcing-validation.json"
EXECUTABLE = {"run.sh", "Open Results.command"}
TOP = EXECUTABLE | {"README.md", "settings.json", "requirements.txt"}
RESULTS = {"results/index.html", "results/technical.html", "results/results.json", "results/plans.csv", "results/season-ledger.jsonl.gz"}
SUFFIXES = {
    "demo": {".html", ".mp4"}, "fieldshift": {".py", ".html", ".jpg", ".js"}, "tests": {".py", ".json", ".js"}, "tools": {".py"},
    "data": {".csv", ".gz", ".json", ".txt", ".xml", ".zip"}, "docs": {".md", ".txt", ".pdf"},
}
REQUIRED = TOP | RESULTS | {
    "demo/index.html","demo/evidence.html","demo/walkthrough.mp4","docs/competition-demo.md","tools/build_demo.py",
    "fieldshift/live-site.js","fieldshift/live-view.js","docs/global-screening.md","fieldshift/farmer-template.html","fieldshift/farmer-evidence.html","fieldshift/farmer.py","fieldshift/farmer-view.js","fieldshift/farmer-matching.js","fieldshift/field-view.jpg","tests/test_farmer_matching.js",
    "fieldshift/__init__.py", "fieldshift/__main__.py", "fieldshift/app.py",
    "fieldshift/configuration.py", "fieldshift/plans.py", "fieldshift/simulation.py",
    "fieldshift/engine.py", "fieldshift/forages.py", "fieldshift/winter.py",
    "fieldshift/economics.py", "fieldshift/soil.py", "fieldshift/climate.py",
    "fieldshift/exposure.py", "fieldshift/assessment.py", "fieldshift/consistency.py",
    "fieldshift/report.py", "fieldshift/report-template.html",
    "tools/release.py", "tools/check_scores.py", "docs/AquaCrop-license.txt", "docs/integrated-model.md",
    "docs/soil.md", "docs/climate.md", "docs/crop-water.md", "docs/forages.md",
    "tests/test_project.py", "tests/test_engine.py", "tests/test_climate.py", "tests/test_soil.py",
    "tests/test_winter.py", "tests/test_forages.py", "tests/legacy-water-reference.json",
    "data/power-daily.csv.gz", "data/power-provenance.json", "data/water-profile.json",
    "data/economics/budgets.json", "data/soil/soil-crop-traits.json", "data/soil/ssurgo-response.json",
    "data/soil/ssurgo-fragments.json", "data/soil/harrison-climate.xml", "data/soil/ia-rusle2-climate.zip",
    "data/climate/noaa_mauna_loa.txt", "data/climate/forcing-validation.json",
    "data/validation/county-yields.json", "data/validation/landcover.json",
    "fieldshift/acceleration.py", "tools/run_accelerated.py", "tools/check_acceleration.py",
    "tools/prepare_run.py", "tools/prepare_observed_weather.py",
    "tools/check_smap.py", "tools/check_hls.py", "tools/check_imerg.py", "tools/check_management_sensitivity.py",
    "tools/check_forages.py", "tools/check_winter_wheat.py", "tools/check_climate_forcing.py",
    "docs/satellite-checks.md", "docs/precipitation-check.md", "tests/test_imerg.py", "tests/test_release.py",
    "data/validation/imerg-source.json", "data/validation/imerg-daily.csv.gz",
    "data/validation/imerg-power-monthly.csv", "data/validation/smap-source.json",
    "data/validation/smap-rootzone-daily.csv.gz", "data/validation/hls-monthly-points.csv",
    "data/validation/management-sensitivity.json", "data/climate/power-utc-2015-2025.csv.gz",
} | set(CHECK_SOURCES.values()) | {
    f"data/climate/{model}-{suffix}" for model in MODELS for suffix in ("source.json", "ssp245.csv.gz")
}
CHUNK = 1024 * 1024


class ReleaseError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def allowed(name):
    p = PurePosixPath(name)
    if p.as_posix() != name or p.is_absolute() or "\\" in name:
        return False
    if any(part.startswith(".") or part == "__pycache__" for part in p.parts):
        return False
    return name in TOP or name in RESULTS or (len(p.parts) > 1 and p.suffix in SUFFIXES.get(p.parts[0], ()))


def collect(root):
    names = set(TOP)
    for sub in (*SUFFIXES, "results"):
        for folder, dirs, files in os.walk(root / sub):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
            for file in files:
                name = (Path(folder) / file).relative_to(root).as_posix()
                if allowed(name):
                    names.add(name)
    missing = sorted(p for p in REQUIRED if p not in names or not (root / p).is_file())
    require(not missing, "Incomplete release. Missing " + ", ".join(missing))
    for name in names:
        path = root / name
        require(not path.is_symlink() and path.resolve().is_relative_to(root.resolve()), f"Unexpected link: {name}")
    return sorted(names)


def copy_digest(source, destination=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := source.read(CHUNK):
        size += len(chunk)
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
    return {"bytes": size, "sha256": digest.hexdigest()}


def info_for(name):
    z = zipfile.ZipInfo(PREFIX + name, date_time=(1980, 1, 1, 0, 0, 0))
    z.create_system = 3
    z.external_attr = (0o100755 if name in EXECUTABLE else 0o100644) << 16
    z.compress_type = zipfile.ZIP_STORED if name.endswith((".gz", ".zip", ".pdf")) else zipfile.ZIP_DEFLATED
    return z


def write_archive(root, names, dest):
    files = {}
    with zipfile.ZipFile(dest, "w", allowZip64=True) as archive:
        for name in sorted(names):
            with (root / name).open("rb") as source, archive.open(info_for(name), "w", force_zip64=True) as out:
                files[name] = copy_digest(source, out)
        manifest = {"format": 1, "hash": "SHA-256", "files": files}
        archive.writestr(info_for(MANIFEST), json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def verify_inventory(archive, required=REQUIRED):
    entries = archive.infolist()
    names = {e.filename for e in entries}
    require(len(names) == len(entries), "Archive has duplicate member names")
    require(all(name.startswith(PREFIX) for name in names), "Unexpected top-level archive path")
    require(PREFIX + MANIFEST in names, "Missing SHA-256 manifest")
    manifest = json.loads(archive.read(PREFIX + MANIFEST))
    require(manifest["format"] == 1 and manifest["hash"] == "SHA-256", "Unknown release manifest format")
    files = manifest["files"]
    require(set(required) <= set(files), "Missing required assets: " + ", ".join(sorted(set(required) - set(files))))
    require(names == {PREFIX + p for p in files} | {PREFIX + MANIFEST}, "Archive and manifest contain different files")
    for name, recorded in files.items():
        require(allowed(name), f"Unexpected release member: {name}")
        z = archive.getinfo(PREFIX + name)
        require(z.external_attr >> 16 == (0o100755 if name in EXECUTABLE else 0o100644), f"Invalid file mode: {name}")
        with archive.open(z) as f:
            require(copy_digest(f) == recorded, f"Size or SHA-256 mismatch: {name}")
    # Decompress every entry and explicitly request the ZIP library's standard CRC test.
    require(archive.testzip() is None, "ZIP CRC check failed")
    return len(files)


def verify_results(archive):
    def read(name):
        return archive.read(PREFIX + name)
    cfg = json.loads(read("settings.json"))
    r = json.loads(read("results/results.json"))
    require(all(r["settings"].get(k) == v for k, v in cfg.items()), "Results do not match bundled settings")
    require(cfg.get("screen_all_cycles") is True, "Results are from a reduced pilot")
    require(set(r["models"]) == set(MODELS) and len(r["models"]) == len(MODELS), "Missing or duplicate climate member")
    require(set(cfg["initializations"]) == {"wet", "dry"}, "Both soil water initializations are required")
    plans = {p["id"]: p for p in r["plans"]}
    require(plans and len(plans) == len(r["plans"]) and r["reference_id"] in plans, "Invalid plan/reference identity")
    panel_digest = hashlib.sha256(("\n".join(sorted(plans)) + "\n").encode()).hexdigest()
    require(panel_digest == PUBLISHED_PLAN_DIGEST, "Plan IDs differ from the published 168-plan default panel")
    for key, name in CHECK_SOURCES.items():
        require(key in r["independent_checks"] and r["independent_checks"][key] == json.loads(read(name)),
                f"Published validation differs from its source: {key}")
    families = {}
    cycles = set()
    for p in plans.values():
        details = p["plan"]
        cycle = tuple(details["cycle"])
        cycles.add(cycle)
        family = (cycle, details["cover"], details["tillage"], details["alpha"], details["sowing"])
        phases = families.setdefault(family, set())
        require(details["phase"] not in phases, "Duplicate phase in management family")
        phases.add(details["phase"])
        require(set(p["by_initialization"]) == {"wet", "dry"}, "Strategy summary missing a water initialization")
        for v in p["by_initialization"].values():
            require(set(v["soil"]) == {"historical", *MODELS} and set(v["climate"]["models"]) == set(MODELS),
                    "Strategy summary missing a scenario")
    require(all(phases == set(range(len(key[0]))) for key, phases in families.items()), "Missing crop rotation phase")
    require(len(cycles) == r["distinct_evaluated_cycles"] and len(cycles) >= r["catalog_cycle_count"],
            "Incomplete rotation catalog")
    def canonical(c):
        c = tuple(c)
        return min(c[i:] + c[:i] for i in range(len(c)))
    require({canonical(c) for c in cfg["cycles"]} <= {canonical(c) for c in cycles}, "Missing configured crop rotation")
    require(set(r["strategy_choices"]) == {"water", "soil", "climate"}, "Missing strategy assessment")
    audited = r["physical_audit"]
    require(audited["status"] == "passed" and audited["checked_candidate_phases_and_managements"] == len(plans),
            "Physical audit did not pass for all plans")
    csv_plans = csv.DictReader(io.StringIO(read("results/plans.csv").decode("utf-8")))
    require([row["id"] for row in csv_plans] == list(plans), "CSV and JSON plan lists differ")

    for filename in ("results/index.html", "demo/index.html"):
        tag = '<script id="farmer-data" type="application/json">'
        _, sep, embedded = read(filename).decode("utf8").partition(tag)
        require(sep and [p["id"] for p in json.loads(embedded.partition("</script>")[0])["plans"]] == list(plans),
                "Farmer dashboard candidates differ from the model results")
    html = read("results/technical.html").decode("utf-8")
    tag = '<script id="result" type="application/json">'
    before, sep, after = html.partition(tag)
    data, end, _ = after.partition("</script>")
    require(sep and end and "FIELD_SHIFT_EVIDENCE_PANEL" not in before and json.loads(data) == r,
            "Offline dashboard lacks the complete published results")
    del html, before, after, data, r

    spans = {"historical": cfg["historical"], **{m: cfg["future"] for m in MODELS}}
    # Track contiguous annual sequences independently for each plan, initialization and climate member.
    counts = {(plan, scenario, mode): 0 for plan in plans for scenario in spans for mode in cfg["initializations"]}
    with archive.open(PREFIX + "results/season-ledger.jsonl.gz") as entry, gzip.GzipFile(fileobj=entry) as ledger:
        for line in ledger:
            record = json.loads(line)
            plan, scenario, mode = record["plan"], record["forcing"], record["initialization"]
            key = plan, scenario, mode
            require(key in counts, "Unexpected season series")
            first, last = spans[scenario]
            year = record["year"]
            require(year == first + counts[key] and year <= last and len(record["half_months"]) == 24,
                    f"Incorrect season coverage: {key}, {year}")
            counts[key] += 1
    require(all(n == spans[scenario][1] - spans[scenario][0] + 1 for (_, scenario, _), n in counts.items()),
            "Annual ledger incomplete")
    rows = sum(counts.values())
    require(audited["checked_season_records"] == rows and audited["unique_series"] == len(counts), "Audit count mismatch")
    return {"plans": len(plans), "cycles": len(cycles), "projections": len(MODELS), "season_records": rows}


def verify(path):
    with zipfile.ZipFile(path) as archive:
        files = verify_inventory(archive)
        summary = verify_results(archive)
    with path.open("rb") as raw:
        return {"archive": str(path), "files": files, **summary, **copy_digest(raw)}


def build(root, output):
    require(output.suffix.lower() == ".zip", "The output filename must end in .zip")
    names = collect(root)
    require(output.resolve() not in {(root / name).resolve() for name in names}, "Output would replace a source asset")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".fieldshift-release-", suffix=".tmp", dir=output.parent, delete=False) as f:
        temporary = Path(f.name)
    try:
        write_archive(root, names, temporary)
        summary = verify(temporary)
        os.chmod(temporary, 0o644)
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    summary["archive"] = str(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build_cmd = commands.add_parser("build", help="Package and verify the completed default experiment")
    build_cmd.add_argument("archive", type=Path)
    build_cmd.add_argument("--root", type=Path, default=ROOT)
    commands.add_parser("verify", help="Verify an existing archive without extracting or executing its code").add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        summary = build(args.root, args.archive) if args.command == "build" else verify(args.archive)
    except (ValueError, KeyError, TypeError, EOFError, OSError, zipfile.BadZipFile) as exc:
        print(f"Release check failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
