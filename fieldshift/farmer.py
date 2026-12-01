"""Build the offline field planner from already evaluated model scenarios."""
import base64
import html
import json
from pathlib import Path

ASSETS = Path(__file__).resolve().parent
FIELDS = ("id", "plan", "margin_usd_ha_year", "water_m3_ha_year", "water_roi_usd_m3",
          "delta_soc_30_mg_c_ha", "j_clim", "historical_erosion_violations", "constraint_pass",
          "failed_constraints", "required_unconfirmed_operations", "evidence_limits")


def summary_data(result):
    plans = []
    for row in result["plans"]:
        item = {field: row[field] for field in FIELDS}
        item["by_initialization"] = {
            mode: {"soil": {member: {key: soil[key] for key in ("violation_count", "years", "max_erosion_ratio")}
                            for member, soil in state["soil"].items()}}
            for mode, state in row["by_initialization"].items()
        }
        plans.append(item)
    return {"plans": plans, "settings": {"site": result["settings"]["site"]}, "reference_id": result["reference_id"]}


def field_summary_data(field, segment_results):
    """Planner packet for a multi-segment field (tools/combine_segments.py output).

    Field metrics are area-weighted; erosion counts and future erosion take the
    worst segment, because the hard limits hold on every hillslope.
    """
    seg_rows = {k: {p["id"]: p for p in r["plans"]} for k, r in segment_results.items()}
    first = next(iter(segment_results.values()))
    plans = []
    for row in field["plans"]:
        rows = {k: v[row["id"]] for k, v in seg_rows.items()}
        a = next(iter(rows.values()))
        worst = {}
        for seg_row in rows.values():
            for mode, state in seg_row["by_initialization"].items():
                for member, soil in state["soil"].items():
                    cur = worst.setdefault(mode, {}).get(member)
                    if cur is None or (soil["violation_count"] or 0) > (cur["violation_count"] or 0):
                        worst[mode][member] = {k: soil[k] for k in ("violation_count", "years", "max_erosion_ratio")}
        plans.append({
            "id": row["id"], "plan": row["plan"], "margin_usd_ha_year": row["margin_usd_ha_year"],
            "water_m3_ha_year": row["water_m3_ha_year"], "water_roi_usd_m3": a.get("water_roi_usd_m3"),
            "delta_soc_30_mg_c_ha": row["delta_soc_30_mg_c_ha"], "j_clim": row["j_clim"],
            "historical_erosion_violations": max(s["historical_erosion_violations"] for s in row["segments"].values()),
            "constraint_pass": row["constraint_pass"], "failed_constraints": row["failed_constraints"],
            "required_unconfirmed_operations": a.get("required_unconfirmed_operations"),
            "evidence_limits": a.get("evidence_limits"),
            "by_initialization": {m: {"soil": v} for m, v in worst.items()},
            "strategy": row.get("strategy"), "flags": row.get("flags", {}),
            "support_needed": row.get("support_needed"),
            "segment_erosion": {k: s["historical_erosion_violations"] for k, s in row["segments"].items()},
            "nitrate_index": (row.get("nitrogen") or {}).get("nitrate_index_vs_reference"),
        })
    site = dict(first["settings"]["site"])
    site.update(segment=None, name=field.get("site_name"))
    return {"plans": plans, "settings": {"site": site}, "reference_id": field["reference_id"],
            "segments": field["segments"]}


def library_packet(site_file=None, answers_file=None):
    """Crop catalogue, strategy templates and, for a site, predicted answers and climate normals."""
    import pandas as pd
    from . import suitability
    from .site import load_site_file, resolve
    root = ASSETS.parent
    out = {"crops": json.loads((root / "data/rotations/crops.json").read_text()),
           "strategies": json.loads((root / "data/rotations/strategies.json").read_text())}
    if site_file:
        site = load_site_file(str(site_file))
        out["normals"] = suitability.climate_normals(pd.read_csv(resolve(site["weather"]["historical"])))
        out["segments"] = {s["id"]: (s.get("soil_ph_surface") or {}).get("value") for s in site["segments"]}
        ref = site["reference_management"]
        out["observed"] = {"evidence": ref.get("evidence"), "years": ref.get("observed_years"),
                           "observed": ref.get("observed", False)}
    if answers_file:
        out["answers"] = json.loads(Path(answers_file).read_text())
    return out


def write_farmer(result, folder, evidence="technical.html", packet_data=None, library=None):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    markup = (ASSETS / "farmer-template.html").read_text(encoding="utf8")
    data = packet_data or summary_data(result)
    if library:
        data = {**data, "library": library}
    packet = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    scripts = "\n".join((ASSETS / f).read_text(encoding="utf8") for f in ("rotation-library.js", "farmer-matching.js", "live-site.js", "live-view.js", "farmer-view.js"))
    photo = base64.b64encode((ASSETS / "field-view.jpg").read_bytes()).decode("ascii")
    markup = markup.replace("./field-view.jpg", "data:image/jpeg;base64," + photo)
    markup = markup.replace('href="technical.html"', f'href="{html.escape(evidence)}"')
    markup = markup.replace("FIELD_SHIFT_FARMER_DATA", packet).replace("FIELD_SHIFT_FARMER_SCRIPT", scripts)
    (folder / "index.html").write_text(markup, encoding="utf8")
