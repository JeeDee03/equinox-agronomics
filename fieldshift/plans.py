"""Enumerate cyclic rotations and management actions independently of weather."""
from dataclasses import dataclass, replace
from itertools import product

CROPS = {
    "maize": ("grass", 0), "soybean": ("legume", 1),
    "winter_wheat": ("grass", 1), "sorghum": ("grass", 1),
    "sunflower": ("aster", 3), "oats": ("grass", 1), "alfalfa": ("legume", 0),
}
CLIMATE_CROPS = tuple(CROPS)[:5]


def phases(cycle):
    return [cycle[i:] + cycle[:i] for i in range(len(cycle))]


def canonical(cycle):
    return min(phases(tuple(cycle)))


def rotation_issue(cycle):
    n = len(cycle)
    if not n or n > 4 or any(c not in CROPS for c in cycle):
        return "Unknown crop or unsupported cycle length"
    if tuple(cycle) == ("maize",):
        return None  # Explicit continuous-maize comparator.
    if any(n % i == 0 and tuple(cycle[:i]) * (n // i) == tuple(cycle) for i in range(1, n)):
        return "Repeated copy of a shorter cycle"
    if any(cycle.count(c) / n > .75 for c in cycle):
        return "Crop share exceeds 75%"
    for i, crop in enumerate(cycle):
        if any(cycle[(i - j) % n] == crop for j in range(1, CROPS[crop][1] + 1)):
            return "Minimum crop return interval violated"
        if all(CROPS[cycle[(i+j) % n]][0] == CROPS[crop][0] for j in (1, 2)):
            return "Three consecutive crops of one family"
    return None


def generate_cycles(crops=CLIMATE_CROPS):
    unique = {canonical(c) for n in range(1, 5) for c in product(crops, repeat=n)
              if rotation_issue(c) is None}
    return sorted(unique, key=lambda c: (len(c), c))


@dataclass(frozen=True)
class Plan:
    cycle: tuple
    phase: int
    cover: str
    tillage: str
    alpha: float
    sowing: str = "temperature"

    def crop(self, index):
        return self.cycle[(index + self.phase) % len(self.cycle)]

    @property
    def id(self):
        return f"{'-'.join(self.cycle)}.p{self.phase}.{self.cover}.{self.tillage}.a{self.alpha:g}.{self.sowing}"

    def rainfed(self):
        return replace(self, alpha=1.0)

    def operations(self):
        operations = {"cash_crop_planting"}
        if any(c!="alfalfa" for c in self.cycle):
            operations.add("grain_harvest")
        if "alfalfa" in self.cycle:
            operations.add("hay_cutting_and_baling")
        operations.add("direct_seeding" if self.tillage == "no_till" else "conventional_tillage")
        if self.cover != "none":
            operations.update({"cover_termination", "cover_drilling"})
        if self.cover in ("early_rye", "early_rye_green"):
            operations.add("interseeding")
        if self.alpha < 1:
            operations.add("irrigation")
        return operations


def make_plans(settings, supported, *, full_catalog=False):
    catalog = generate_cycles()
    configured = [tuple(c) for c in settings["cycles"]]
    requested = list(dict.fromkeys(catalog + configured)) if full_catalog or settings.get("screen_all_cycles") else configured
    plans = {}
    exclusions = []
    for raw in requested:
        cycle = canonical(raw)
        issue = rotation_issue(cycle)
        missing = sorted(set(cycle) - set(supported))
        if issue or missing:
            exclusions.append({"cycle": cycle, "reason": issue or f"Missing crop process: {', '.join(missing)}"})
            continue
        for p, cover, till, alpha, sow in product(range(len(cycle)), settings["covers"], settings["tillage"],
                                                  settings["irrigation_alpha"], settings["sowing"]):
            panel = settings.get("pilot_management", {}).get("-".join(cycle))
            if not full_catalog and settings.get("screen_all_cycles") and panel is None:
                panel = [["none", "no_till", 1.0]]
            if not full_catalog and panel is not None and [cover, till, alpha] not in panel:
                continue
            plan = Plan(cycle, p, cover, till, float(alpha), sow)
            unavailable = sorted(op for op in plan.operations() if settings["equipment"].get(op) is False)
            if unavailable:
                exclusions.append({"plan": plan.id, "reason": "Unavailable operations: " + ", ".join(unavailable)})
            else:
                plans[plan.id] = plan
                # A water-return comparison always needs the same physical rainfed control.
                plans[plan.rainfed().id] = plan.rainfed()
    return list(plans.values()), exclusions
