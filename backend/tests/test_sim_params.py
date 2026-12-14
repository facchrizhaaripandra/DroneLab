"""The gateway and the scorers take the simulator's numbers from contracts/sim-params.json."""

import json
from pathlib import Path

from app.plan_limits import SIM_LIMITS
from app.scoring import agri
from app.scoring import m5_inspection as m5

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
        "inspect": PARAMS["inspection"],
    }


def test_the_m5_scorer_uses_the_file():
    i = PARAMS["inspection"]
    assert (m5.MARK_RANGE, m5.PANEL_RANGE, m5.NEAR) == (
        i["mark_range"],
        i["panel_range"],
        i["near_band"],
    )
    assert m5.sharpness(i["sharp_speed"], i["sharp_yaw_rate"]) == 1
    assert m5.sharpness(i["sharp_speed"] + i["sharp_speed_span"], 0) == 0
    assert m5.sharpness(0, i["sharp_yaw_rate"] + i["sharp_yaw_span"] / 2) == 0.5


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
