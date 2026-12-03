"""What the gateway adds to a planning request: the simulator's rules and the map of the run.

The planner (role B) must not guess these. The numbers mirror the simulator:
  near_alt        src/missions.js NEAR_ALT          pickup()/drop() only this low
  max_speed       src/config.js PHYS.maxSpeed      horizontal speed at full stick
  spray_env       src/agri.js SPRAY_ENV            spraying that counts in the M3 score
  swath_width     src/agri.js swathWidth           width = clamp(alt * factor, min, max)
  max_statements  src/dsl.js                       statements per script
"""

from app.db.repo import Repo
from app.errors import ApiError

SIM_LIMITS = {
    "near_alt": 3,
    "max_speed": 8,
    "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
    "swath_width": {"factor": 0.8, "min": 2, "max": 7},
    "max_statements": 60,
}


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


def complete_plan_request(repo: Repo, body: dict) -> dict:
    """The request as the planner gets it. The simulator's limits win over the caller's."""
    params = dict(body.get("params") or {})
    stored = _stored_world(repo, body["scenario"], params)
    world = body.get("world") or {}
    bounds = None
    if stored is not None:
        config, bounds = stored
        world = world or config  # a world sent by the caller is kept as it is
    params["limits"] = {**SIM_LIMITS, "bounds": bounds}
    return {**body, "world": world, "params": params}
