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


def write_farmer(result, folder, evidence="technical.html"):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    markup = (ASSETS / "farmer-template.html").read_text(encoding="utf8")
    packet = json.dumps(summary_data(result), allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    scripts = "\n".join((ASSETS / f).read_text(encoding="utf8") for f in ("farmer-matching.js", "live-site.js", "live-view.js", "farmer-view.js"))
    photo = base64.b64encode((ASSETS / "field-view.jpg").read_bytes()).decode("ascii")
    markup = markup.replace("./field-view.jpg", "data:image/jpeg;base64," + photo)
    markup = markup.replace('href="technical.html"', f'href="{html.escape(evidence)}"')
    markup = markup.replace("FIELD_SHIFT_FARMER_DATA", packet).replace("FIELD_SHIFT_FARMER_SCRIPT", scripts)
    (folder / "index.html").write_text(markup, encoding="utf8")
