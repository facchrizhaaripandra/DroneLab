"""What the gateway adds to planner and AI requests: the simulator's rules and the run's world.

The planner (role B) must not guess these. They come from contracts/sim-params.json, which
tests on both sides keep equal to the simulator:
  near_alt        src/missions.js NEAR_ALT          pickup()/drop() only this low
  max_speed       src/config.js PHYS.maxSpeed      horizontal speed at full stick
  spray_env       src/agri.js SPRAY_ENV            spraying that counts in the M3 score
  swath_width     src/agri.js SWATH                width = clamp(alt * factor, min, max)
  max_statements  src/dsl.js MAX_STATEMENTS        statements per script
  inspect         src/scoring.js INSPECT           M5 (v0.3): ranges and photo sharpness of the
                                                   scorer, plus safe_min/safe_max from the world

M5 (v0.3): the planner never sees where the defects are. complete_plan_request drops
config.mission.defects from the world it forwards, also from a world the caller sent.
"""

from app.db.repo import Repo
from app.dsl import editor_bounds, parse
from app.errors import ApiError
from app.sim_params import SIM_PARAMS

SIM_LIMITS = {
    "near_alt": SIM_PARAMS["delivery"]["near_alt"],
    "max_speed": SIM_PARAMS["flight"]["max_speed"],
    "spray_env": dict(SIM_PARAMS["spray"]["env"]),
    "swath_width": dict(SIM_PARAMS["spray"]["swath_width"]),
    "max_statements": SIM_PARAMS["dsl"]["max_statements"],
    "inspect": dict(SIM_PARAMS["inspection"]),
}
HIDDEN_FROM_PLANNER = {"m5_inspeksi": ("defects",)}  # mission fields the score is about


def _stored_world(repo: Repo, scenario: str, params: dict) -> tuple[dict, dict] | None:
    """(config, limits) of the run or world the request names, or None when it names neither."""
    run_id, variant = params.get("run_id"), params.get("variant")
    if run_id is not None:
        run = repo.get_run(str(run_id))
        if run is None:
            raise ApiError(404, "unknown_run", "Run tidak ditemukan")
        return run["config"], run["limits"]
    if variant is not None:
        world = repo.get_world(scenario, str(variant))
        if world is None:
            raise ApiError(404, "unknown_world", "Dunia untuk misi dan varian ini belum ada")
        return world["config"], world["limits"]
    return None


def _run_wind(repo: Repo, run_id) -> dict | None:
    """{speed, dir} of the run, from the wind event the simulator sent. Not the stored config's
    wind: the simulator draws a new wind for every run (src/sky.js randomWind)."""
    wind = repo.run_wind(str(run_id))
    if not isinstance(wind, dict) or "speed" not in wind or "dir" not in wind:
        return None
    return {"speed": wind["speed"], "dir": wind["dir"]}


def complete_plan_request(repo: Repo, body: dict) -> dict:
    """The request as the planner gets it. The simulator's limits win over the caller's.
    params.wind (R10): kept when the caller sends it, else taken from the run named by run_id."""
    params = dict(body.get("params") or {})
    stored = _stored_world(repo, body["scenario"], params)
    world = body.get("world") or {}
    bounds = None
    if stored is not None:
        config, bounds = stored
        world = world or config  # a world sent by the caller is kept as it is
        if params.get("wind") is None and params.get("run_id") is not None:
            wind = _run_wind(repo, params["run_id"])
            if wind is not None:
                params["wind"] = wind
    world = _without_hidden(body["scenario"], world)
    params["limits"] = {**SIM_LIMITS, "inspect": _inspect_limits(world), "bounds": bounds}
    return {**body, "world": world, "params": params}


def _without_hidden(scenario: str, world: dict) -> dict:
    """A copy of the world without the mission fields the planner must not know (M5 defects).
    The stored run config is not touched."""
    hidden = HIDDEN_FROM_PLANNER.get(scenario, ())
    mission = world.get("mission") if isinstance(world, dict) else None
    if not isinstance(mission, dict) or not any(k in mission for k in hidden):
        return world
    return {**world, "mission": {k: v for k, v in mission.items() if k not in hidden}}


def _inspect_limits(world: dict) -> dict:
    """The scorer's M5 numbers and the safe band of this world (None when it has none)."""
    mission = world.get("mission") if isinstance(world, dict) else None
    safe = mission.get("safe") if isinstance(mission, dict) else None
    safe = safe if isinstance(safe, dict) else {}
    return {**SIM_LIMITS["inspect"], "safe_min": safe.get("min"), "safe_max": safe.get("max")}


def script_warnings(reply, bounds: dict | None) -> list[str]:
    """Checks the planner's DSL the way the simulator editor will (same grammar, limits and map).
    A bad script is not refused: the route stays usable, the simulator shows why it will not run."""
    limit = editor_bounds(bounds)
    parts = [("", reply.script)] if reply.script else []
    if reply.scripts:
        many = len(reply.scripts) > 1
        parts += [(f"bagian {i} " if many else "", s) for i, s in enumerate(reply.scripts, 1)]
    out = []
    for where, src in parts:
        result = parse(src, bounds=limit)
        if not result["ok"]:
            e = result["errors"][0]
            more = (
                f" (dan {len(result['errors']) - 1} galat lain)"
                if len(result["errors"]) > 1
                else ""
            )
            out.append(
                f"Gateway: skrip {where}tidak lolos pemeriksaan DSL, baris {e['line']}: "
                f"{e['message']}{more}"
            )
    return out


def complete_command_context(repo: Repo, body: dict) -> dict:
    """/command as the AI service gets it. With context.run_id (or mission_id and variant) the
    gateway adds context.world, the world the simulator is flying in, in the shape of the files in
    backend/worlds/. The AI service then does not depend on files that may differ from the stored
    world (a world changed with PUT /api/v1/worlds)."""
    ctx = dict(body.get("context") or {})
    if ctx.get("world"):
        return body  # the caller's world is kept as it is
    world = None
    if ctx.get("run_id") is not None:
        run = repo.get_run(str(ctx["run_id"]))
        if run is None:
            raise ApiError(404, "unknown_run", "Run tidak ditemukan")
        world = {k: run[k] for k in ("mission_id", "variant", "seed", "limits", "config")}
    elif ctx.get("mission_id") and ctx.get("variant"):
        stored = repo.get_world(str(ctx["mission_id"]), str(ctx["variant"]))
        if stored is not None:  # practice missions and freeroam have no stored world
            world = {
                k: stored.get(k) for k in ("mission_id", "variant", "seed", "limits", "config")
            }
    if world is None:
        return body
    ctx.setdefault("mission_id", world["mission_id"])
    ctx.setdefault("variant", world["variant"])
    return {**body, "context": {**ctx, "world": world}}
