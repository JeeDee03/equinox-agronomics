"""Run a whole field: every slope segment, the field combination and the planner pages.

    python tools/run_field.py sites/harrison-pilot.json --answers sites/harrison-pilot-answers.json --output results

Writes <output>/segment-<id>/ (per-segment report, scores and season records),
<output>/field-results.json and field-plans.csv (area-weighted field result),
<output>/index.html (farmer planner) and <output>/technical.html (segment report
of the first segment). Re-running resumes from the simulation cache.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("site", type=Path)
    cli.add_argument("--answers", type=Path, help="Farmer answers; without them the settings panel is used.")
    cli.add_argument("--output", type=Path, default=ROOT / "results")
    cli.add_argument("--cache", type=Path, default=ROOT / "cache")
    cli.add_argument("--workers", type=int)
    cli.add_argument("--full", action="store_true", help="Full screen instead of the pilot management panel.")
    args = cli.parse_args()
    site = json.loads(args.site.read_text())
    segments = [s["id"] for s in site["segments"]]
    folders = {}
    for seg in segments:
        out = args.output / f"segment-{seg}"
        cmd = [sys.executable, str(ROOT / "tools/run_accelerated.py"), "--site", str(args.site), "--segment", seg,
               "--output", str(out), "--cache", str(args.cache)]
        if not args.full:
            cmd.append("--pilot")
        if args.answers:
            cmd += ["--answers", str(args.answers)]
        if args.workers:
            cmd += ["--workers", str(args.workers)]
        print("Segment", seg, flush=True)
        subprocess.run(cmd, check=True)
        folders[seg] = out
    if len(segments) > 1:
        subprocess.run([sys.executable, str(ROOT / "tools/combine_segments.py"), str(args.site),
                        *[f"{k}={v}" for k, v in folders.items()], "--output", str(args.output)], check=True)
    first = folders[segments[0]]
    shutil.copy(first / "technical.html", args.output / "technical.html")
    shutil.copy(first / "results.json", args.output / "results.json")
    demo = [sys.executable, str(ROOT / "tools/build_demo.py"), "--results", str(args.output),
            "--output", str(args.output / "site"), "--site", str(args.site)]
    if len(segments) > 1:
        demo += ["--field", str(args.output), "--segments", *[f"{k}={v}" for k, v in folders.items()]]
    if args.answers:
        demo += ["--answers", str(args.answers)]
    subprocess.run(demo, check=True)
    print("Planner:", args.output / "index.html")


if __name__ == "__main__":
    main()
