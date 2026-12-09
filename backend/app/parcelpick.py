"""M4 delivery: three parcels with their own pickup and drop spot, drawn anew for every run.

The world file lists the candidates in config.mission.spotPool ({pickups, drops, minLeg, maxLeg}).
The run stores the config with the drawn parcels, so the score uses the targets the pilot saw.
Same rule as pickParcels() / withPickedParcels() in src/parcelpick.js.
"""

import copy
import math
import random
from collections.abc import Callable

PARCELS = 3


def _spot(s: dict) -> dict:
    keys = ("id", "name", "x", "z", "r", "y") if "y" in s else ("id", "name", "x", "z", "r")
    return {k: s[k] for k in keys}


def pick_parcels(
    pool: dict, rnd: Callable[[], float] = random.random, n: int = PARCELS
) -> list[dict]:
    depots = list(pool["pickups"])
    for i in range(len(depots) - 1, 0, -1):
        j = math.floor(rnd() * (i + 1))
        depots[i], depots[j] = depots[j], depots[i]
    used: set = set()
    parcels = []
    for k in range(n):
        p = depots[k % len(depots)]
        free = [d for d in pool["drops"] if d["id"] not in used]
        fit = [
            d
            for d in free
            if pool["minLeg"] <= math.hypot(d["x"] - p["x"], d["z"] - p["z"]) <= pool["maxLeg"]
        ]
        group = fit or free
        d = group[min(len(group) - 1, math.floor(rnd() * len(group)))]
        used.add(d["id"])
        parcels.append({"id": k + 1, "pickup": _spot(p), "drop": _spot(d)})
    return parcels


def with_picked_parcels(config: dict, rnd: Callable[[], float] = random.random) -> dict:
    """The config with its own parcels, without the pool. Other configs come back unchanged."""
    mission = config.get("mission") if isinstance(config, dict) else None
    pool = mission.get("spotPool") if isinstance(mission, dict) else None
    if not pool:
        return config
    parcels = pick_parcels(pool, rnd)
    out = copy.deepcopy(config)
    del out["mission"]["spotPool"]
    out["mission"]["parcels"] = parcels
    out["mission"]["pickup"] = copy.deepcopy(parcels[0]["pickup"])
    out["mission"]["drop"] = copy.deepcopy(parcels[0]["drop"])
    return out


def parcels_of(mission: dict) -> list[dict]:
    """The drawn parcels, or one parcel from pickup/drop (scripts, tests, old runs)."""
    if mission.get("parcels"):
        return mission["parcels"]
    if mission.get("pickup") and mission.get("drop"):
        return [{"id": 1, "pickup": mission["pickup"], "drop": mission["drop"]}]
    return []


# ---- Countdowns: one per leg (to the pickup, then pickup -> drop), same as src/parcelpick.js ----
LEG_SPEED = 5  # m/s the limit assumes
LEG_EXTRA_S = 35  # s on top: climb to a safe height, descend, gripper


def leg_limit_s(a: dict, b: dict) -> int:
    return math.ceil(math.hypot(b["x"] - a["x"], b["z"] - a["z"]) / LEG_SPEED + LEG_EXTRA_S)


def legs_of(mission: dict) -> list[dict]:
    """The legs in order: to pickup k (from the pad H, then the previous drop), then to drop k."""
    out = []
    start = {"x": 0, "z": 0}
    for p in parcels_of(mission):
        out.append(
            {"parcel": p["id"], "kind": "pickup", "limit_s": leg_limit_s(start, p["pickup"])}
        )
        out.append(
            {"parcel": p["id"], "kind": "drop", "limit_s": leg_limit_s(p["pickup"], p["drop"])}
        )
        start = p["drop"]
    return out


def leg_times(legs: list[dict], log: list[dict]) -> list[dict]:
    """Seconds each leg took (None when not finished); see legTimes() in src/parcelpick.js."""
    take = next((e for e in log if e["type"] == "takeoff"), None)
    start = take["t_ms"] if take else 0
    seen = {"pickup": 0, "drop": 0}
    out = []
    for leg in legs:
        if start is None:
            out.append({**leg, "dur_s": None})
            continue
        n = seen[leg["kind"]]
        seen[leg["kind"]] += 1
        found = [e for e in log if e["type"] == leg["kind"]]
        e = next((x for x in found if x.get("parcel") == leg["parcel"]), None)
        if e is None and n < len(found) and "parcel" not in found[n]:
            e = found[n]
        if e is None:
            start = None
            out.append({**leg, "dur_s": None})
            continue
        out.append({**leg, "dur_s": (e["t_ms"] - start) / 1000})
        start = e["t_ms"]
    return out


def leg_factor(dur: float | None, limit: float) -> float:
    """On time 0.8 plus up to 0.2 for the time left; late at most 0.6; not reached 0."""
    if dur is None:
        return 0
    if dur <= limit:
        return 0.8 + 0.2 * (limit - dur) / limit
    return 0.6 * max(0, 1 - (dur - limit) / limit)
