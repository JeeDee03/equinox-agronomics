"""Refresh the field planner and its uploadable static edition from a completed run."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fieldshift.farmer import field_summary_data, library_packet, write_farmer


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--results", type=Path, default=ROOT / "results")
    cli.add_argument("--output", type=Path, default=ROOT / "demo")
    cli.add_argument("--field", type=Path, help="Field results folder (tools/combine_segments.py); "
                     "--results then names one segment folder, used for the technical report and settings.")
    cli.add_argument("--segments", nargs="*", default=[], help="SEGMENT=folder for every segment of --field.")
    cli.add_argument("--site", type=Path, help="Site file: climate normals, soil pH and observed management for predictions.")
    cli.add_argument("--answers", type=Path, help="Farmer answers that seed the planner.")
    args = cli.parse_args()
    result = json.loads((args.results / "results.json").read_text(encoding="utf8"))
    if not (args.results / "technical.html").exists():
        raise SystemExit("Generate the technical report before exporting the farmer interface.")
    packet = None
    if args.field:
        field = json.loads((args.field / "field-results.json").read_text(encoding="utf8"))
        segs = {k: json.loads((Path(v) / "results.json").read_text(encoding="utf8"))
                for k, v in (x.split("=", 1) for x in args.segments)}
        packet = field_summary_data(field, segs)
    library = library_packet(args.site, args.answers)
    write_farmer(result, args.results, packet_data=packet, library=library)
    write_farmer(result, args.output, evidence="evidence.html", packet_data=packet, library=library)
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
