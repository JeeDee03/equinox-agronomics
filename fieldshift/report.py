"""Self-contained farmer-facing results and auditable machine-readable outputs."""

import csv
import html
import json
from pathlib import Path
from .simulation import save_json
from .consistency import audit
from .economics import DATA
from .farmer import write_farmer


def evidence_summaries(checks):
    """Plain-English evidence shared by the offline HTML and the JSON export."""
    cards = []
    projection = checks.get("forcing-validation", {}).get("periods", {}).get("held_out")
    if projection and projection["models"]:
        first, last = projection["years"]
        members = [v["difference_from_power"] for v in projection["models"].values()]
        rain = [m["mean_annual_precip_mm"] for m in members]
        sun = [m["mean_solar_mj_m2"] for m in members]
        cards.append(
            {
                "heading": "Projected weather against NASA POWER",
                "text": f"During {first}–{last}, POWER averaged {projection['power']['mean_annual_precip_mm']:,.0f} mm of rain per year. "
                f"Across {len(members)} climate models, annual rainfall differed from POWER by {min(rain):+.0f} to {max(rain):+.0f} mm "
                f"and mean daily solar radiation differed by {min(sun):+.2f} to {max(sun):+.2f} MJ/m². "
                "These differences affect projected irrigation demand. Individual model storms have their own timing.",
            }
        )
    smap = checks.get("smap-comparison")
    if smap and smap.get("all_paired_months", {}).get("n", 0) >= 2:
        monthly = smap["all_paired_months"]
        first, last = smap["paired_dates"]
        cards.append(
            {
                "heading": "Root-zone moisture against NASA SMAP",
                "text": f"From {first} to {last}, {monthly['n']} months had enough matched days to compare the top metre of soil. "
                f"The simulated rainfed rotation minus the 9 km satellite analysis averaged {monthly['mean_bias_m3_m3']:+.3f} m³/m³. "
                f"Monthly correlation was {monthly['pearson_r']:.2f} and root mean square error was {monthly['rmse_m3_m3']:.3f} m³/m³. "
                "The grid cell contains land with different uses.",
            }
        )
    hls = checks.get("hls-pixel-check")
    if hls:
        observations = []
        for key, label in (
            ("reference", "decision site"),
            ("soil_pilot_A", "soil pilot A"),
            ("soil_pilot_B", "soil pilot B"),
        ):
            stats = hls["sites"][key]
            observations.append(
                f"{stats['nov_apr_samples_ndvi_over_0_35']} of {stats['nov_apr_sample_n']} at the {label}"
                if key == "reference"
                else f"{stats['nov_apr_samples_ndvi_over_0_35']} of {stats['nov_apr_sample_n']} at {label}"
            )
        period = hls["metrics_period"].split(" ", 1)[0]
        cards.append(
            {
                "heading": "Off-season greenness in 30 m Landsat pixels",
                "text": f"In November–April {period}, clear samples crossed the 0.35 NDVI greenness threshold in "
                + ", ".join(observations)
                + ". A green pixel can contain a cover crop, weeds or another plant.",
            }
        )
    imerg = checks.get("imerg-power-check", {}).get("holdout", {})
    if imerg.get("months", 0) >= 2:
        cards.append(
            {
                "heading": "NASA POWER rainfall against IMERG",
                "text": f"The held-out comparison covered {imerg['months']} complete months from {imerg['from']} through {imerg['through']}. "
                f"POWER minus IMERG averaged {imerg['power_minus_imerg_mean_bias_mm_month']:+.1f} mm/month, "
                f"with correlation {imerg['correlation']:.2f} and root mean square error {imerg['rmse_mm_month']:.1f} mm/month. "
                "These regional rainfall products use different day boundaries. The model kept its original precipitation inputs.",
            }
        )
    management = checks.get("management-sensitivity", {})
    returns = [
        v["paired_water"]["water_roi_usd_m3"]
        for v in management.get("cases", [])
        if v["paired_water"].get("water_roi_usd_m3") is not None
    ]
    if returns:
        first, last = management["years"]
        cards.append(
            {
                "heading": "Sensitivity to irrigation and rye management",
                "text": f"Across {len(returns)} maize–soybean trials in {first}–{last}, irrigation added ${min(returns):.3f} to ${max(returns):.3f} of margin per cubic metre. The trials varied delivery capacity, rye growth per unit water and rye termination timing one at a time.",
            }
        )
    pilots = checks.get("neighbouring-pilots", {})
    if pilots.get("A") and pilots.get("B"):
        a, b = pilots["A"], pilots["B"]
        cards.append(
            {
                "heading": "Nearby soil pilot fields",
                "text": f"The team's earlier soil study reported a {a['slope_pct']}% slope at field A and a {b['slope_pct']}% slope at field B. Its {pilots['period_years']}-year benchmarks describe those two fields. The decision site uses its own soil and slope.",
            }
        )
    return cards


def write_report(results, folder):
    folder = Path(folder)
    results["physical_audit"] = audit(results, folder)
    external = {}
    for name in (
        "smap-comparison",
        "hls-pixel-check",
        "imerg-power-check",
        "management-sensitivity",
        "winter-wheat-regional-check",
        "forage-pilot",
        "frozen-sowing-trial",
        "frozen-maize-maturity-trial",
    ):
        path = DATA / "validation" / (name + ".json")
        if path.exists():
            external[name] = json.loads(path.read_text())
    forcing = DATA / "climate/forcing-validation.json"
    if forcing.exists():
        external["forcing-validation"] = json.loads(forcing.read_text())
    pilots = DATA / "soil/neighbouring-pilots.json"
    if pilots.exists():
        external["neighbouring-pilots"] = json.loads(pilots.read_text())
    results["independent_checks"] = external
    results["evidence_summary"] = evidence_summaries(external)
    save_json(folder / "results.json", results)
    cols = [
        "id",
        "first_crop",
        "margin_usd_ha_year",
        "water_m3_ha_year",
        "water_roi_usd_m3",
        "delta_soc_30_mg_c_ha",
        "historical_erosion_violations",
        "historical_max_a_over_t",
        "j_clim",
        "rainfed_j_clim",
        "constraint_pass",
    ]
    with (folder / "plans.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results["plans"])
    bundle = json.dumps(results, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    template = (Path(__file__).with_name("report-template.html")).read_text()
    cards = "".join(
        "<article><h3>"
        + html.escape(c["heading"])
        + "</h3><p>"
        + html.escape(c["text"])
        + "</p></article>"
        for c in results["evidence_summary"]
    )
    (folder / "technical.html").write_text(
        template.replace("FIELD_SHIFT_EVIDENCE_PANEL", cards).replace(
            "FIELD_SHIFT_RESULT_OBJECT", bundle
        ),
        encoding="utf8",
    )
    write_farmer(results, folder)
