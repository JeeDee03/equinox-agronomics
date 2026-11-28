"""Field definitions: one JSON file per field, one or more slope segments.

A field shares weather, erosivity climate and management. Each segment has its
own soil survey component, water-holding profile and hillslope geometry. The
active field and segment come from the environment so worker processes (which
may be spawned, not forked) see the same choice:

    EQUINOX_SITE     path to a site file (default: sites/loess-hills-reference.json)
    EQUINOX_SEGMENT  segment id inside that file (default: the first segment)

All file paths inside a site file are relative to the project root.
"""
from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SITE = ROOT / "sites" / "loess-hills-reference.json"
SITE_ENV, SEGMENT_ENV = "EQUINOX_SITE", "EQUINOX_SEGMENT"

_REQUIRED = ("id", "name", "latitude", "longitude", "weather", "erosivity",
             "reference_management", "segments")
_SEGMENT_REQUIRED = ("id", "name", "latitude", "longitude", "area_share",
                     "ssurgo_horizons", "ssurgo_fragments", "water_profile")


def resolve(path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else ROOT / path


def _validate(site: dict, source: Path) -> dict:
    missing = [k for k in _REQUIRED if k not in site]
    if missing:
        raise ValueError(f"{source}: missing site keys {missing}")
    if not site["segments"]:
        raise ValueError(f"{source}: a field needs at least one segment")
    ids = [s.get("id") for s in site["segments"]]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{source}: segment ids must be unique")
    for seg in site["segments"]:
        missing = [k for k in _SEGMENT_REQUIRED if k not in seg]
        if missing:
            raise ValueError(f"{source}: segment {seg.get('id')} missing {missing}")
        if not 0 < float(seg["area_share"]) <= 1:
            raise ValueError(f"{source}: segment {seg['id']} area_share must be in (0, 1]")
    share = sum(float(s["area_share"]) for s in site["segments"])
    if abs(share - 1) > 1e-6:
        raise ValueError(f"{source}: segment area shares must sum to 1 (got {share})")
    ref = site["reference_management"]
    for k in ("cycle", "phase", "cover", "tillage", "irrigation_alpha", "observed"):
        if k not in ref:
            raise ValueError(f"{source}: reference_management needs {k}")
    for path in [site["weather"]["historical"], site["erosivity"]["rusle2_climate_xml"],
                 *(seg[k] for seg in site["segments"]
                   for k in ("ssurgo_horizons", "ssurgo_fragments", "water_profile"))]:
        if not resolve(path).is_file():
            raise ValueError(f"{source}: referenced file not found: {path}")
    return site


@lru_cache(maxsize=None)
def load_site_file(path: str) -> dict:
    source = resolve(path)
    return _validate(json.loads(source.read_text()), source)


def active_site_path() -> Path:
    return resolve(os.environ.get(SITE_ENV) or DEFAULT_SITE)


def active_site() -> dict:
    return load_site_file(str(active_site_path()))


def active_segment(site: dict | None = None) -> dict:
    site = active_site() if site is None else site
    wanted = os.environ.get(SEGMENT_ENV)
    if not wanted:
        return site["segments"][0]
    for seg in site["segments"]:
        if seg["id"] == wanted:
            return seg
    raise ValueError(f"Segment {wanted!r} not found in site {site['id']}")


def select(site_path=None, segment=None) -> None:
    """Choose the active field/segment for this process and its workers."""
    if site_path is not None:
        os.environ[SITE_ENV] = str(resolve(site_path))
    if segment is not None:
        os.environ[SEGMENT_ENV] = segment
    elif site_path is not None:
        os.environ.pop(SEGMENT_ENV, None)


def reference_plan_fields(site: dict, first_year: int) -> dict:
    """Reference management as Plan fields, with the phase checked against observed years.

    Plan.crop(i) is cycle[(i + phase) % n] for simulated year first_year + i. When the
    site records observed crops by year, the phase must reproduce every one of them.
    """
    ref = site["reference_management"]
    cycle = tuple(ref["cycle"])
    phase = int(ref["phase"])
    if not 0 <= phase < len(cycle):
        raise ValueError(f"{site['id']}: reference phase {phase} outside cycle {cycle}")
    observed = ref.get("observed_years") or {}
    wrong = {y: c for y, c in observed.items()
             if cycle[(int(y) - first_year + phase) % len(cycle)] != c}
    if wrong:
        fits = [p for p in range(len(cycle))
                if all(cycle[(int(y) - first_year + p) % len(cycle)] == c for y, c in observed.items())]
        hint = f" Phase {fits[0]} matches all observed years." if fits else ""
        raise ValueError(f"{site['id']}: reference phase {phase} contradicts observed crops {wrong}.{hint}")
    return {"cycle": cycle, "phase": phase, "cover": ref["cover"],
            "tillage": ref["tillage"], "alpha": float(ref["irrigation_alpha"])}


def input_files(site: dict | None = None, segment: dict | None = None) -> list[Path]:
    """Files the crop-water simulation reads for the active field and segment.

    Soil-carbon and erosion inputs (survey horizons, erosivity, k_ref, P,
    slope length) are applied after simulation and are deliberately left out,
    so recalibrating them does not invalidate cached simulations.
    """
    site = active_site() if site is None else site
    segment = active_segment(site) if segment is None else segment
    return [resolve(site["weather"]["historical"]), resolve(segment["water_profile"])]


def physics_fingerprint(site: dict | None = None) -> str:
    """Site-file values the crop-water simulation uses besides its input files."""
    site = active_site() if site is None else site
    return json.dumps({"latitude": site["latitude"]}, sort_keys=True)
