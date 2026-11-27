"""Fetch catalog-filtered raw USDA CDL raster values at the fixed reference point."""
import json
import subprocess
import urllib.parse
from pathlib import Path

BASE = "https://pdi.scinet.usda.gov/image/rest/services/CDL_WM/ImageServer"
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "validation" / "landcover.json"
POINT = {"x": -95.8, "y": 41.7, "spatialReference": {"wkid": 4326}}


def samples():
    request = {"geometry": json.dumps(POINT), "geometryType": "esriGeometryPoint",
               "outFields": "Year,Name", "returnFirstValueOnly": "false",
               "interpolation": "RSP_NearestNeighbor",
               "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicAttribute", "where": "Year >= 2016 AND Year <= 2025"}),
               "renderingRule": json.dumps({"rasterFunction": "None"}), "f": "pjson"}
    rows = []
    urls = []
    for year in range(2016, 2026):
        request["mosaicRule"] = json.dumps({"mosaicMethod": "esriMosaicAttribute", "where": f"Year = {year}"})
        url = BASE + "/getSamples?" + urllib.parse.urlencode(request)
        raw = json.loads(subprocess.check_output(["curl", "-fsSL", "--retry", "2", "--max-time", "40", url]))
        if "samples" not in raw:
            raise ValueError(f"Unexpected USDA response for {year}: {raw}")
        hits = [s for s in raw["samples"] if int(s["attributes"]["Year"]) == year]
        if len(hits) == 1:
            sample = hits[0]
            rows.append({"year": year, "class": int(sample["value"]), "raster_name": sample["attributes"]["Name"]})
        elif len(hits) > 1:
            raise ValueError(f"More than one CDL source for {year}; inspect the catalog before selecting.")
        urls.append(url)
    if not rows:
        raise ValueError("Empty point history")
    return {"coordinate": [41.7, -95.8], "source": BASE,
            "method": "Nearest native raster cell per annual catalog item; one point is not a farm boundary.",
            "legend": {"121":"Developed, open space","122":"Developed, low intensity","176":"Grassland/pasture"},
            "requests": urls, "samples": rows}


if __name__ == "__main__":
    result = samples()
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n")
    print(result["samples"])
