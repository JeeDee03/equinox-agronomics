"""Refresh the field planner and its uploadable static edition from a completed run."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.farmer import write_farmer


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--results", type=Path, default=ROOT / "results")
    cli.add_argument("--output", type=Path, default=ROOT / "demo")
    args = cli.parse_args()
    result = json.loads((args.results / "results.json").read_text(encoding="utf8"))
    if not (args.results / "technical.html").exists():
        raise SystemExit("Generate the technical report before exporting the farmer interface.")
    write_farmer(result, args.results)
    write_farmer(result, args.output, evidence="evidence.html")
    source = (ROOT / "fieldshift" / "farmer-evidence.html").read_text(encoding="utf8")
    s = result["settings"]
    substitutions = {"PLANS": len(result["plans"]), "CYCLES": result["distinct_evaluated_cycles"],
                     "MEMBERS": len(result["models"]), "PAST": "–".join(map(str,s["historical"])),
                     "FUTURE": "–".join(map(str,s["future"])), "PASS": result["feasible_count"]}
    for key, value in substitutions.items():
        source = source.replace("{{"+key+"}}", str(value))
    (args.output / "evidence.html").write_text(source, encoding="utf8")


if __name__ == "__main__":
    main()
