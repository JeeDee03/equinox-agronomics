"""Candidate plans from strategy templates, farmer answers and the local crop pool.

build(answers, normals, segments) returns every candidate with the strategy that
produced it and a verdict from each filter:

  agronomic      return intervals and crop-family rules (plans.rotation_issue)
  climate_window ECOCROP suitability of every crop in the cycle (suitability.py)
  water          rainfall side of the same check, unless irrigation is available
  soil           soil pH per segment (flags only)
  equipment      operations the plan needs against the farmer's equipment answers
  market         every sold crop needs an outlet; alfalfa needs a forage outlet

A filter returns "pass", "flag" (allowed, shown to the farmer) or "fail".
Candidates with no "fail" are eligible. The detailed engine simulates eligible
candidates (all rotation phases); the coordinate screen ranks the same list.

Farmer answers (one JSON object):
  current            {"cycle": [...], "cover": "none", "tillage": "no_till", "irrigation_alpha": 1}
  irrigation_access  "yes" | "no" | "unknown"
  priorities         ordered subset of ["soil", "profit", "water", "risk", "nitrogen", "erosion", "workload"]
  change_appetite    "small" | "moderate" | "large"
  equipment          {operation: true | false | "unknown"}   (missing = unknown)
  markets            {crop: true | false | "unknown"}        (missing = unknown)
  forage_outlet      true | false | "unknown"  (livestock or a hay buyer)
"""
import json
from functools import lru_cache
from itertools import product
from pathlib import Path

from .plans import Plan, canonical, rotation_issue
from . import suitability

STRATEGIES = Path(__file__).resolve().parents[1] / "data/rotations/strategies.json"
OUTCOMES = ("pass", "flag", "fail")


@lru_cache(maxsize=None)
def strategies():
    return json.loads(STRATEGIES.read_text())


def _role(crop):
    return suitability.catalogue()["crops"][crop]["role"]


def _crops_by_role(pool):
    out = {}
    for crop in pool:
        out.setdefault(_role(crop), []).append(crop)
    return out


def _cycles(strategy, current, pool):
    """Cycles a strategy proposes from the current cycle and the usable crop pool."""
    rule = strategy["rule"]
    by_role = _crops_by_role(pool)
    cur = tuple(current["cycle"])
    if rule in ("current", "add_cover", "no_till"):
        return [cur]
    if rule == "replace_role":
        targets = [i for i, c in enumerate(cur) if _role(c) == strategy["replace"]]
        out = []
        for i in targets:
            for role in strategy["with_roles"]:
                for crop in by_role.get(role, []):
                    new = cur[:i] + (crop,) + cur[i + 1:]
                    if sum(_role(c) == strategy["replace"] for c in new) >= strategy.get("keep_at_least", 0):
                        out.append(new)
        if cur == ("maize",):
            out += [("maize", c) for role in strategy["with_roles"] for c in by_role.get(role, [])]
        return out
    if rule == "drop_role":
        targets = [i for i, c in enumerate(cur) if _role(c) == strategy["role"]]
        if len(targets) > strategy.get("keep_at_least", 0):
            return [cur[:i] + cur[i + 1:] for i in targets]
        if len(cur) == 1:  # continuous crop: pair it with a crop of a fallback role
            return [cur + (c,) for role in strategy.get("fallback_roles", []) for c in by_role.get(role, [])]
        return []
    if rule == "insert_after":
        out = []
        for i, c in enumerate(cur):
            if _role(c) not in strategy["after_roles"]:
                continue
            for role in strategy["insert_roles"]:
                for crop in by_role.get(role, []):
                    out.append(cur[:i + 1] + (crop,) + cur[i + 1:])
                    if strategy.get("also_replace"):
                        # Replace the crop after the legume instead of lengthening the cycle.
                        j = (i + 1) % len(cur)
                        if j != i:
                            out.append(tuple(crop if k == j else x for k, x in enumerate(cur)))
        return out
    if rule == "fixed":
        out = []
        for roles in strategy["cycles_by_role"]:
            options = [by_role.get(r, []) for r in roles]
            out += [tuple(c) for c in product(*options)]
        return out
    raise ValueError(f"Unknown strategy rule {rule}")


def _answer(mapping, key):
    value = (mapping or {}).get(key, "unknown")
    return value if value in (True, False) else "unknown"


def filters(plan, answers, suit_by_segment):
    """Verdict per filter for one plan; suit_by_segment: {segment: {crop: suitability}}."""
    out = {}
    issue = rotation_issue(plan.cycle)
    out["agronomic"] = ("fail", [issue]) if issue else ("pass", [])
    climate, water, soil = ("pass", []), ("pass", []), ("pass", [])
    for seg, suit in suit_by_segment.items():
        for crop in sorted(set(plan.cycle)):
            s = suit[crop]
            reasons = [f"{crop} ({seg}): {r}" for r in s["reasons"]]
            rain = [r for r in reasons if "rainfall" in r]
            ph = [r for r in reasons if "pH" in r]
            other = [r for r in reasons if r not in rain and r not in ph]
            if s["status"] == "unsuitable" and not ph:
                target = "water" if rain else "climate"
                if target == "water":
                    water = ("fail", water[1] + rain)
                else:
                    climate = ("fail", climate[1] + other)
            elif s["status"] == "marginal" or reasons:
                if rain:
                    water = (max(water[0], "flag", key=OUTCOMES.index), water[1] + rain)
                if other and s["score"] < suitability.PASS:
                    climate = (max(climate[0], "flag", key=OUTCOMES.index), climate[1] + other)
                if ph:
                    soil = (max(soil[0], "flag", key=OUTCOMES.index), soil[1] + ph)
    out["climate_window"], out["water"], out["soil"] = climate, water, soil
    if plan.alpha < 1 and answers.get("irrigation_access") == "no":
        out["water"] = ("fail", out["water"][1] + ["Irrigated plan without irrigation access"])
    equip, reasons = "pass", []
    for op in sorted(plan.operations()):
        a = _answer(answers.get("equipment"), op)
        if a is False:
            equip, reasons = "fail", reasons + [f"No equipment or contractor for {op.replace('_', ' ')}"]
        elif a == "unknown" and op not in ("cash_crop_planting", "grain_harvest", "direct_seeding", "conventional_tillage"):
            equip = max(equip, "flag", key=OUTCOMES.index)
            reasons.append(f"Confirm equipment or a contractor for {op.replace('_', ' ')}")
    out["equipment"] = (equip, reasons)
    market, reasons = "pass", []
    current = set(answers["current"]["cycle"])
    for crop in sorted(set(plan.cycle)):
        if crop == "alfalfa":
            a = answers.get("forage_outlet", "unknown")
            a = a if a in (True, False) else "unknown"
            label = "alfalfa needs livestock or a hay buyer"
        else:
            a = True if crop in current else _answer(answers.get("markets"), crop)
            label = f"no local buyer for {crop.replace('_', ' ')}"
        if a is False:
            market, reasons = "fail", reasons + [label]
        elif a == "unknown":
            market = max(market, "flag", key=OUTCOMES.index)
            reasons.append(f"Confirm a local outlet for {crop.replace('_', ' ')}")
    out["market"] = (market, reasons)
    return {k: {"outcome": v[0], "reasons": v[1]} for k, v in out.items()}


def build(answers, normals, segments):
    """segments: {segment_id: soil_ph or None}. Returns candidates and the crop pool."""
    cur = answers["current"]
    irrigated = answers.get("irrigation_access") == "yes"
    suit = {seg: {r["crop"]: r for r in suitability.local_pool(normals, irrigation=irrigated, soil_ph=ph)}
            for seg, ph in segments.items()}
    pool = [c for c in suitability.catalogue()["crops"]
            if all(suit[s][c]["status"] != "unsuitable" or any("pH" in r for r in suit[s][c]["reasons"]) for s in suit)]
    allowed = set(strategies()["appetite"][answers.get("change_appetite", "moderate")])
    till = cur["tillage"]
    alpha = float(cur.get("irrigation_alpha", 1))
    seen, out = set(), []

    def add(cycle, cover, tillage, a, strategy, role="candidate"):
        cycle = canonical(cycle)
        key = (cycle, cover, tillage, a)
        if key in seen:
            return
        seen.add(key)
        plan = Plan(cycle, 0, cover, tillage, a)
        verdict = filters(plan, answers, suit)
        eligible = all(v["outcome"] != "fail" for v in verdict.values())
        out.append({"cycle": list(cycle), "cover": cover, "tillage": tillage, "irrigation_alpha": a,
                    "strategy": strategy["id"], "strategy_label": strategy["label"], "change": strategy["change"],
                    "goals": strategy["goals"], "why": strategy["why"], "role": role,
                    "eligible": eligible, "filters": verdict})

    for strategy in strategies()["strategies"]:
        if strategy["change"] not in allowed:
            continue
        for cycle in _cycles(strategy, cur, pool):
            if strategy["rule"] == "add_cover":
                for cover in strategy["covers"]:
                    if cover == "early_rye_green" and "maize" not in cycle:
                        continue
                    if cover != cur["cover"]:
                        add(cycle, cover, till, alpha, strategy)
            elif strategy["rule"] == "no_till":
                if till != "no_till":
                    add(cycle, cur["cover"], "no_till", alpha, strategy)
            else:
                add(cycle, cur["cover"], till, alpha, strategy)
                if strategy["rule"] != "current" and till != "no_till":
                    add(cycle, cur["cover"], "no_till", alpha, strategy)
        if strategy["id"] == "current" and irrigated and alpha == 1:
            add(tuple(cur["cycle"]), cur["cover"], till, 0.5, {**strategy, "id": "add_irrigation",
                "label": "Same crops with irrigation", "change": "moderate", "goals": ["risk", "profit"],
                "why": "Irrigation is available; compare its return against the rainfed system."})
    comp = {"id": "comparator", "label": "Comparator", "change": "none", "goals": [],
            "why": strategies()["comparators"]["about"]}
    for cycle in strategies()["comparators"]["cycles"]:
        add(tuple(cycle), cur["cover"], till, alpha, comp, role="comparator")
    priorities = answers.get("priorities") or []
    def rank(c):
        hits = [priorities.index(g) for g in c["goals"] if g in priorities]
        return (not c["eligible"], c["role"] != "candidate" and c["strategy"] != "current",
                min(hits) if hits else len(priorities), ["none", "small", "moderate", "large"].index(c["change"]))
    out.sort(key=rank)
    return {"crop_pool": suit, "usable_crops": pool, "candidates": out}


def management_panel(result):
    """Detailed-engine input: settings 'cycles' and 'pilot_management' from eligible candidates."""
    cycles, panel = [], {}
    for c in result["candidates"]:
        if not c["eligible"]:
            continue
        key = "-".join(c["cycle"])
        if c["cycle"] not in cycles:
            cycles.append(c["cycle"])
        entry = [c["cover"], c["tillage"], c["irrigation_alpha"]]
        if entry not in panel.setdefault(key, []):
            panel[key].append(entry)
    return {"cycles": cycles, "pilot_management": panel}
