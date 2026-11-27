"""Prepare NASA daily SSP2-4.5 point forcing from POWER and original NCCS files.

All network responses are cached. Only the single grid point is requested. The
two archives are checked on overlapping sample days before filling POWER gaps.
Re-run offline with a populated cache, or omit --cache to start a new download.
"""

import argparse
import calendar
import concurrent.futures
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "climate"
sys.path.insert(0, str(ROOT))
from fieldshift.climate import penman_monteith

MODELS = {
    "gfdl_esm4": ("GFDL-ESM4", "r1i1p1f1", 1.60, True),
    "mpi_esm1_2_lr": ("MPI-ESM1-2-LR", "r1i1p1f1", 1.84, False),
    "giss_e2_1_g": ("GISS-E2-1-G", "r1i1p1f2", 1.80, True),
    "mri_esm2_0": ("MRI-ESM2-0", "r1i1p1f1", 1.64, False),
}
VARIABLES = {
    "tasmax": ("T2M_MAX", "tmax_c", "K"),
    "tasmin": ("T2M_MIN", "tmin_c", "K"),
    "pr": ("PRECTOTCORR", "precip_mm", "kg m-2 s-1"),
    "hurs": ("RH2M", "rh_percent", "%"),
    "rsds": ("ALLSKY_SFC_SW_DWN", "solar_mj_m2", "W m-2"),
    "sfcWind": ("WS10M", "wind10_m_s", "m s-1"),
}
HOST = "https://ds.nccs.nasa.gov/thredds"
YEARS = list(range(2015, 2026)) + list(range(2036, 2071))


def get(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".part")
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "5",
                "--retry-all-errors",
                "--retry-delay",
                "2",
                "--connect-timeout",
                "8",
                "--max-time",
                "65",
                url,
                "-o",
                str(temporary),
            ],
            check=True,
        )
        temporary.replace(path)
    return path.read_bytes()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def power(model, cache):
    query = {
        "parameters": "T2M_MAX,T2M_MIN,PRECTOTCORR,RH2M,ALLSKY_SFC_SW_DWN,WS10M,T2M",
        "community": "AG",
        "longitude": -95.8,
        "latitude": 41.7,
        "start": 20150101,
        "end": 20701231,
        "format": "JSON",
        "time-standard": "UTC",
        "model": model,
        "scenario": "ssp245",
    }
    url = "https://power.larc.nasa.gov/api/projection/daily/point?" + urlencode(query)
    raw = get(url, cache / f"fieldshift-climate-{model}.json")
    obj = json.loads(raw)
    if obj["header"]["model"] != model or obj["header"]["scenarios"] != ["ssp245"]:
        raise ValueError("Unexpected climate member")
    return {k: v["ssp245"] for k, v in obj["properties"]["parameter"].items()}, {
        "url": url,
        "sha256": sha(raw),
    }


def catalog(model, var, cache):
    name, realization, *_ = MODELS[model]
    path = f"AMES/NEX/GDDP-CMIP6/{name}/ssp245/{realization}/{var}/catalog.xml"
    url = f"{HOST}/catalog/{path}"
    root = ET.fromstring(get(url, cache / "catalog" / f"{model}-{var}.xml"))
    out = {}
    for node in root.iter():
        target = node.attrib.get("urlPath", "")
        match = re.search(r"_(\d{4})(?:_v([\d.]+))?\.nc$", target)
        if match:
            year, version = int(match[1]), float(match[2] or "1.0")
            if year not in out or version > out[year][0]:
                out[year] = (version, target)
    return out


def from_original(model, year, var, source, dates, cache):
    name, realization, tcr, noleap = MODELS[model]
    start, end = min(dates), max(dates)
    url = f"{HOST}/ncss/grid/{source}?" + urlencode(
        {
            "var": var,
            "latitude": 41.7,
            "longitude": -95.8,
            "time_start": start + "T00:00:00Z",
            "time_end": end + "T23:59:59Z",
            "accept": "csv",
        }
    )
    path = cache / "subsets" / f"{model}-{year}-{var}-{start}-{end}.csv"
    raw = get(url, path)
    records = csv.reader(io.StringIO(raw.decode()))
    header = next(records)
    # Some GISS v2 files omit tasmin units in the subset header. NASA's
    # v2 technical note specifies K. Validate both this case and its numeric scale.
    blank_giss_kelvin = (
        model == "giss_e2_1_g"
        and var == "tasmin"
        and header[-1] == 'tasmin[unit=""]'
        and "_v2.0.nc" in source
    )
    if VARIABLES[var][2] not in header[-1] and not blank_giss_kelvin:
        raise ValueError(f"Unexpected source units: {var}, {header[-1]}")
    values = {}
    for record in records:
        if (float(record[2]), float(record[3])) != (41.625, -95.875):
            raise ValueError(f"Unexpected cell {record[2:4]}")
        val = float(record[-1])
        if (
            not math.isfinite(val)
            or abs(val) > 1e10
            or blank_giss_kelvin
            and not 180 < val < 340
        ):
            raise ValueError(f"Invalid value in native NASA source: {path}")
        values[record[0][:10]] = val
    return values, {
        "url": url,
        "sha256": sha(raw),
        "rows": len(values),
        "unit_from_product_specification": blank_giss_kelvin,
    }


def canonical(var, value, native):
    if var.startswith("tas") and native:
        return value - 273.15
    if var == "pr" and native:
        return value * 86400
    if var == "rsds":
        return value * 0.0864
    return value


def variable(model, year, var, point, catalogs, cache):
    _, _, _, noleap = MODELS[model]
    indexes = pd.date_range(f"{year}-01-01", f"{year}-12-31")
    dates = [
        d.strftime("%Y-%m-%d")
        for d in indexes
        if not (noleap and d.month == 2 and d.day == 29)
    ]
    col = point.get(VARIABLES[var][0], {})
    values = {
        d: canonical(var, col[d.replace("-", "")], False)
        for d in dates
        if col.get(d.replace("-", ""), -999) != -999
    }
    missing = [d for d in dates if d not in values]
    evidence = None
    if missing:
        # Include an adjacent valid day to confirm both signatures agree.
        first = dates.index(missing[0])
        required = ([dates[first - 1]] if first else []) + missing
        native, evidence = from_original(
            model, year, var, catalogs[var][year][1], required, cache
        )
        for d in required:
            actual = canonical(var, native[d], True)
            if d in values and abs(actual - values[d]) > 0.021:
                raise ValueError(
                    f"Overlapping archives disagree: {model} {var} {d}: {values[d]} vs {actual}"
                )
            values[d] = actual
    return year, var, values, evidence


def run(model, cache, workers):
    name, member, tcr, noleap = MODELS[model]
    print(f"Preparing {name}", flush=True)
    point, pmeta = power(model, cache) if model != "mri_esm2_0" else ({}, None)
    catalogs = {var: catalog(model, var, cache) for var in VARIABLES}
    traces, annual = [], {year: {} for year in YEARS}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = [
            pool.submit(variable, model, year, var, point, catalogs, cache)
            for year in YEARS
            for var in VARIABLES
        ]
        for i, job in enumerate(concurrent.futures.as_completed(jobs), 1):
            year, var, values, trace = job.result()
            annual[year][VARIABLES[var][1]] = values
            if trace:
                traces.append({"year": year, "variable": var, **trace})
            if i % 60 == 0:
                print(f"{name}: {i}/{len(jobs)}", flush=True)
    frames = []
    for year, series in sorted(annual.items()):
        df = pd.DataFrame(series).sort_index()
        df.index = pd.to_datetime(df.index)
        if noleap and calendar.isleap(year):
            feb28 = pd.Timestamp(year, 2, 28)
            inserted = pd.Timestamp(year, 2, 29)
            # Preserve the model's February precipitation total through the calendar change.
            # Repeat intensive weather states; divide the boundary-day precipitation over its two mapped days.
            df.loc[feb28, "precip_mm"] /= 2
            df.loc[inserted] = df.loc[feb28]
            df = df.sort_index()
        target = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        if not df.index.equals(target) or df.isna().any().any():
            raise ValueError(f"Incomplete climate forcing, {name}, {year}")
        frames.append(df)
    df = pd.concat(frames)[[entry[1] for entry in VARIABLES.values()]]
    if (
        (df.tmin_c > df.tmax_c).any()
        or df.precip_mm.min() < 0
        or df.rh_percent.min() < 0
        or df.rh_percent.max() > 100
    ):
        raise ValueError(f"Out-of-range climate forcing for {name}")
    df["et0_mm"] = penman_monteith(df, 41.7, 359.23)
    co2src = Path(__import__("aquacrop").__file__).parent / "data/co2/CO2_SSP2-4.5.txt"
    co2 = pd.read_csv(co2src, sep=r"\s+", skiprows=2, names=["year", "ppm"]).set_index(
        "year"
    )["ppm"]
    df["co2_ppm"] = co2.loc[df.index.year].values
    path = DATA / f"{model}-ssp245.csv.gz"
    df.to_csv(
        path,
        index_label="date",
        float_format="%.5f",
        compression={"method": "gzip", "mtime": 0},
    )
    meta = {
        "model": name,
        "id": model,
        "realization": member,
        "scenario": "ssp245",
        "tcr_K": tcr,
        "time_standard": "native nominal model days (UTC fields)",
        "native_calendar": "365_day" if noleap else "Gregorian",
        "grid_center_lat_lon": [41.625, -95.875],
        "requested_lat_lon": [41.7, -95.8],
        "file": path.name,
        "sha256": sha(path.read_bytes()),
        "days": len(df),
        "years": YEARS,
        "point_api": pmeta,
        "carbon_dioxide_source": "AquaCrop-OSPy 3.1.0 data/co2/CO2_SSP2-4.5.txt, Meinshausen et al. 2020",
        "native_point_sources": sorted(
            traces, key=lambda r: (r["year"], r["variable"])
        ),
    }
    (DATA / f"{model}-source.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"{name}: wrote {len(df)} days", flush=True)


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--cache", type=Path, default=ROOT / ".download-cache" / "climate")
    arg.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    arg.add_argument("--models", nargs="+", default=list(MODELS), choices=MODELS)
    args = arg.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    for selected in args.models:
        run(selected, args.cache, args.workers)
