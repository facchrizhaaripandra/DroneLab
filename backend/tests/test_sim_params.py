"""The gateway and the scorers take the simulator's numbers from contracts/sim-params.json."""

import json
from pathlib import Path

from app.plan_limits import SIM_LIMITS
from app.scoring import agri

PARAMS = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "sim-params.json").read_text("utf-8")
)


def test_plan_limits_come_from_the_file():
    assert SIM_LIMITS == {
        "near_alt": PARAMS["delivery"]["near_alt"],
        "max_speed": PARAMS["flight"]["max_speed"],
        "spray_env": PARAMS["spray"]["env"],
        "swath_width": PARAMS["spray"]["swath_width"],
        "max_statements": PARAMS["dsl"]["max_statements"],
    }


def test_the_python_spray_model_uses_the_file():
    spray = PARAMS["spray"]
    assert (agri.ENV_ALT, agri.ENV_SPEED) == (
        (spray["env"]["alt_min"], spray["env"]["alt_max"]),
        spray["env"]["speed_max"],
    )
    assert agri.FALL_SPEED == spray["fall_speed"]
    assert agri.RADIUS_EXTRA_CELLS == spray["radius_extra_cells"]
    assert agri.MAX_STEP_S == spray["max_step_s"]
    assert agri.REFILL_RADIUS == spray["refill_radius"]
    w = spray["swath_width"]
    for alt in (1, 2.5, 5, 9, 20):
        assert agri.swath_width(alt) == min(max(alt * w["factor"], w["min"]), w["max"])


def test_the_file_says_where_per_world_values_live():
    assert "backend/worlds" in PARAMS["_doc"]["per_world"]
