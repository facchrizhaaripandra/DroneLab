"""M3 sawah: the spray target is 1 petak or 2 neighbouring petak, picked anew for every run.

The world file lists the candidates in config.mission.fieldPool (src/fieldpools.js, built from scene.json).
The run stores the config with the picked field, so the score uses the target the pilot saw.
Same rule as pickField() / withPickedField() in src/fieldpick.js.
"""

import copy
import random
from collections.abc import Callable

ONE_PADDY = 0.6  # share of runs with a single petak


def pick_field(pool: list[dict], rnd: Callable[[], float] = random.random) -> dict:
    one = [c for c in pool if c["paddies"] == 1]
    two = [c for c in pool if c["paddies"] == 2]
    group = two if two and (not one or rnd() >= ONE_PADDY) else one
    return group[min(len(group) - 1, int(rnd() * len(group)))]


def with_picked_field(config: dict, rnd: Callable[[], float] = random.random) -> dict:
    """A copy of the config with its own target; the pool itself is left out. Other configs are returned as they are."""
    mission = config.get("mission") if isinstance(config, dict) else None
    pool = mission.get("fieldPool") if isinstance(mission, dict) else None
    if not pool:
        return config
    pick = pick_field(pool, rnd)
    out = copy.deepcopy(config)
    del out["mission"]["fieldPool"]
    out["mission"]["field"] = copy.deepcopy(pick["field"])
    out["mission"]["noSpray"] = copy.deepcopy(pick["noSpray"])
    return out
