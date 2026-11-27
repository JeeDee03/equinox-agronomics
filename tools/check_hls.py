"""Retrieve a monthly sample of 30 m HLS L30 vegetation and tillage proxies at three separate points.

One least-cloudy scene per month is chosen before examining point values. Adjacent
MGRS tile duplicates are removed. Red, NIR, the two SWIR bands and Fmask are read
together from the same scene, and individual pixel quality flags determine acceptance.
"""

from concurrent.futures import ThreadPoolExecutor
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data/validation"
POINTS = {
    "reference": (41.7, -95.8),
    "soil_pilot_A": (41.725164, -95.873096),
    "soil_pilot_B": (41.726629, -95.873042),
}
SERVER = "https://planetarycomputer.microsoft.com/api"
COLLECTION = "hls2-l30"
LAST = "2026-11-15"


def response(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--connect-timeout",
                "8",
                "--max-time",
                "50",
                "--retry",
                "3",
                "--retry-all-errors",
                url,
                "-o",
                str(tmp),
            ],
            check=True,
        )
        tmp.replace(path)
    return json.loads(path.read_bytes())


def catalog(cache):
    scenes = {}
    for year in range(2016, 2027):
        last = LAST if year == 2026 else f"{year}-12-31"
        q = {
            "collections": COLLECTION,
            "bbox": "-95.874,41.699,-95.799,41.727",
            "datetime": f"{year}-01-01T00:00:00Z/{last}T23:59:59Z",
            "limit": 1000,
        }
        url = SERVER + "/stac/v1/search?" + urlencode(q)
        catalog = response(url, cache / f"catalog-{year}.json")
        if any(link["rel"] == "next" for link in catalog["links"]):
            raise ValueError("Incomplete HLS catalog page")
        for feature in catalog["features"]:
            item = feature["id"]
            if ".T15TTG." not in item:
                continue
            d = feature["properties"]["datetime"][:10]
            key = d[:7]
            cloud = float(feature["properties"]["eo:cloud_cover"])
            # Choose minimum tile cloud cover, then first date, before consulting point pixels.
            if key not in scenes or (cloud, d, item) < scenes[key]:
                scenes[key] = (cloud, d, item)
    return list(sorted(scenes.values(), key=lambda s: s[1]))


def sample(task, cache):
    site, (lat, lon), scene = task
    cloud, d, item = scene
    params = [("collection", COLLECTION), ("item", item)] + [
        ("assets", x) for x in ["B04", "B05", "B06", "B07", "Fmask"]
    ]
    url = f"{SERVER}/data/v1/item/point/{lon},{lat}?" + urlencode(params)
    obj = response(url, cache / "points" / f"{item}-{site}.json")
    bands = obj["values"]
    if obj["band_names"] != ["B04_b1", "B05_b1", "B06_b1", "B07_b1", "Fmask_b1"] or obj[
        "coordinates"
    ] != [lon, lat]:
        raise ValueError(f"Unexpected HLS pixel coordinates or band order for {item}")
    red, nir, swir1, swir2, qa = bands
    valid_reflectance = all(x is not None and 0 <= x <= 10000 for x in bands[:4])
    valid_qa = (
        qa is not None and 0 <= qa < 255 and int(qa) & 63 == 0 and int(qa) >> 6 < 3
    )
    valid = bool(valid_reflectance and valid_qa)
    ndvi = (nir - red) / (nir + red) if valid and nir + red > 0 else None
    ndti = (swir1 - swir2) / (swir1 + swir2) if valid and swir1 + swir2 > 0 else None
    return {
        "site": site,
        "latitude": lat,
        "longitude": lon,
        "date": d,
        "scene_id": item,
        "tile_cloud_percent": cloud,
        "red_dn": red,
        "nir_dn": nir,
        "swir1_dn": swir1,
        "swir2_dn": swir2,
        "fmask": qa,
        "accepted": valid,
        "ndvi": ndvi,
        "ndti": ndti,
    }


def main(cache):
    scenes = catalog(cache)
    tasks = [(name, coord, s) for s in scenes for name, coord in POINTS.items()]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda task: sample(task, cache), tasks))
    csvfile = DEST / "hls-monthly-points.csv"
    with csvfile.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    summary = {}
    for name in POINTS:
        site = [v for v in results if v["site"] == name]
        usable = [v for v in site if v["accepted"] and v["ndvi"] is not None]
        winter = [
            v["ndvi"]
            for v in usable
            if int(v["date"][5:7]) in [11, 12, 1, 2, 3, 4]
            and int(v["date"][:4]) <= 2025
        ]
        summer = [
            v["ndvi"]
            for v in usable
            if int(v["date"][5:7]) in [6, 7, 8] and int(v["date"][:4]) <= 2025
        ]
        spring_tillage = [
            v["ndti"]
            for v in usable
            if v["ndti"] is not None
            and int(v["date"][5:7]) in [3, 4]
            and int(v["date"][:4]) <= 2025
        ]
        summary[name] = {
            "coordinate": POINTS[name],
            "sampled_dates": len(site),
            "accepted_dates": len(usable),
            "earliest_accepted": min((v["date"] for v in usable), default=None),
            "latest_accepted": max((v["date"] for v in usable), default=None),
            "spring_median_ndti": statistics.median(spring_tillage)
            if spring_tillage
            else None,
            "summer_median_ndvi": statistics.median(summer) if summer else None,
            "nov_apr_sample_n": len(winter),
            "nov_apr_samples_ndvi_over_0_35": sum(n > 0.35 for n in winter),
            "nov_apr_max_ndvi": max(winter) if winter else None,
        }
    report = {
        "collection": COLLECTION,
        "primary_source": "https://hls.gsfc.nasa.gov/data-access-and-tools/",
        "stac_api": SERVER + "/stac/v1",
        "point_api": SERVER + "/data/v1/item/point/",
        "period": ["2016-01-01", LAST],
        "metrics_period": "2016–2025 full historical years; 2026 incomplete rows archived separately",
        "method": "One least-cloudy Landsat scene per month using T15TTG; per-point QA bits 0–5 off (cirrus/cloud/adjacent/shadow/snow/water), reject high aerosol and invalid reflectance. NDVI=(NIR-red)/(NIR+red); NDTI=(SWIR1-SWIR2)/(SWIR1+SWIR2). Nearest 30 m pixel at each coordinate.",
        "interpretation": "Sparse sample of pixel greenness and spectral tillage proxies. Greenness can include weeds or other plants. Soil moisture, background and crop residues also affect NDTI. Neither crop identity nor tillage, residue percentage, rye or physiological maturity can be established by a threshold alone.",
        "sha256": hashlib.sha256(csvfile.read_bytes()).hexdigest(),
        "sites": summary,
    }
    (DEST / "hls-pixel-check.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / ".download-cache/hls")
    main(p.parse_args().cache)
