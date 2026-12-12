"""R10 tahap 1: `params.wind` dari simulator (bentuk `randomWind()` src/sky.js) dipakai planner.
Angka resmi berangin: experiments/wind_parity.py (butuh node)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from dronelab_planner.integration.contract import PlanError, plan_gateway
from dronelab_planner.integration.picks import field_candidates

REPO = Path(__file__).resolve().parents[2]
WORLDS = REPO / "backend" / "worlds"
needs_worlds = pytest.mark.skipif(not (WORLDS / "m3_agri__sawah.json").is_file(),
                                  reason="backend/worlds belum ada")
LIMITS = {"near_alt": 3, "max_speed": 8, "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
          "swath_width": {"factor": 0.8, "min": 2, "max": 7}, "max_statements": 60}
# persis seperti config.wind simulator: randomWind() menambah gust dan seed
SIM_WIND = {"speed": 3.0, "dir": 90, "gust": 0.31, "seed": 42.7}


def sawah() -> dict:
    stored = json.loads((WORLDS / "m3_agri__sawah.json").read_text(encoding="utf-8"))
    return field_candidates(stored)[0]


def body(world: dict, **params) -> dict:
    return {"scenario": "m3_agri", "world": world["config"], "goal": {},
            "params": {"limits": {**LIMITS, "bounds": world.get("limits")}, **params}}


def spray_lanes(reply: dict) -> list[tuple[float, float, float, float]]:
    out, on, prev = [], False, None
    for w in reply["waypoints"]:
        op = w["params"]["op"]
        if on and prev is not None:
            out.append((prev["x"], prev["z"], w["x"], w["z"]))
        if op == "spray":
            on = w["params"].get("arg") == "on"
        prev = w
    return out


@needs_worlds
def test_simulator_wind_shape_is_accepted_and_shifts_lanes_upwind():
    w = sawah()
    calm = plan_gateway(body(w))
    windy = plan_gateway(body(w, wind=SIM_WIND))
    note = [x for x in windy["warnings"] if x.startswith("Angin 3 m/s ke arah 90°")]
    assert note and "digeser" in note[0]
    assert not any(x.startswith("Angin") for x in calm["warnings"])
    # angin ke arah 90° = ke +X (src/agri.js: x += sin(dir) * jatuh): lajur digeser ke -X
    mx = [sum((a + c) / 2 for a, _, c, _ in spray_lanes(r)) / len(spray_lanes(r))
          for r in (calm, windy)]
    alt = max(p["y"] for p in windy["waypoints"] if p["action"] == "spray")
    assert mx[1] < mx[0] - 0.5 * alt / 4 * 3.0
    assert windy["stats"]["coverage_pct"] >= 99.0                # model B dengan angin itu


@needs_worlds
def test_calm_wind_and_no_wind_give_the_same_plan():
    w = sawah()
    a = plan_gateway(body(w))
    b = plan_gateway(body(w, wind={"speed": 0, "dir": 200, "gust": 0.2, "seed": 1}))
    assert a["scripts"] == b["scripts"] and a["warnings"] == b["warnings"]


@needs_worlds
@pytest.mark.parametrize("wind", [{"speed": -1, "dir": 0}, {"speed": "x", "dir": 0}, [3, 90],
                                  {"speed": 31, "dir": 0}])
def test_bad_wind_is_bad_request(wind):
    with pytest.raises(PlanError) as exc:
        plan_gateway(body(sawah(), wind=wind))
    assert exc.value.status == 400 and exc.value.code == "bad_request"


def test_wind_note_drift_matches_simulator_fall():
    from dronelab_planner.integration.contract import wind_note
    note = wind_note({"speed": 4.0, "dir": 270.0}, 6.0)
    assert "digeser 6.0 m" in note                              # 6 m / 4 m/s x 4 m/s


def test_wind_axis_follows_blow_direction():
    from dronelab_planner.coverage.boustrophedon import wind_axis
    assert wind_axis({"speed": 3, "dir": 90}) == 0.0          # ke +X: lajur sejajar X
    assert wind_axis({"speed": 3, "dir": 180}) == 90.0        # ke +Z: lajur sejajar Z
    assert wind_axis({"speed": 3, "dir": 45}) == 135.0
    assert wind_axis({"speed": 1.5, "dir": 90}) is None       # lemah: arah lajur bebas
    assert wind_axis(None) is None


@needs_worlds
@pytest.mark.parametrize("wdir", [90, 180])
def test_spray_lanes_run_along_the_wind(wdir):
    lanes = spray_lanes(plan_gateway(body(sawah(), wind={"speed": 4.5, "dir": wdir})))
    along_x = [abs(c - a) > abs(d - b) for a, b, c, d in lanes if abs(c - a) + abs(d - b) > 1]
    assert along_x and all(x == (wdir == 90) for x in along_x)


def test_rotate_in_place_before_long_transit_after_lane():
    from dronelab_planner.core.planner import make_wp
    from dronelab_planner.integration.heading import align_heading
    wps = [make_wp(0, 0, 0, "takeoff"), make_wp(0, -10, 6, "goto"),
           make_wp(0, -10, 6, "spray", "on"), make_wp(0, -40, 6, "goto"),
           make_wp(0, -40, 6, "spray", "off"), make_wp(30, -40, 6, "goto"),   # belok 90°, 30 m
           make_wp(30, -40, 0, "land")]
    out, _ = align_heading(wps)
    k = next(i for i, w in enumerate(out) if w["x"] == 30 and w["action"] == "goto")
    assert out[k - 1]["action"] == "rotate" and out[k - 1]["arg"] == 90.0


@needs_worlds
def test_obstacle_zones_reach_past_the_field_by_the_drift():
    from dronelab_planner.integration.contract import prepare_gateway
    w = sawah()
    calm = prepare_gateway(body(w)).mission["zones"]["obstacle"]
    windy = prepare_gateway(body(w, wind={"speed": 4.5, "dir": 270})).mission["zones"]["obstacle"]
    assert len(windy) > len(calm)


def _tree_under_canopy(x: float, z: float):
    from dronelab_planner.integration.obstacles import Box
    return [Box(x - 0.4, z - 0.4, x + 0.4, z + 0.4, 0.0, 7.0),          # batang
            Box(x - 4.0, z - 4.0, x + 4.0, z + 4.0, 9.0, 60.0)]         # tajuk tinggi


def test_transit_from_a_lane_end_under_a_canopy_backs_off_along_the_lane():
    from dronelab_planner.core.planner import make_wp
    from dronelab_planner.integration.obstacles import Obstacles, avoid, path_clear
    obs = Obstacles(_tree_under_canopy(62.0, -1.0))
    wps = [make_wp(0, 0, 0, "takeoff"), make_wp(20, 0, 5, "goto"), make_wp(20, 0, 5, "spray", "on"),
           make_wp(60, 0, 5, "goto"), make_wp(60, 0, 5, "spray", "off"),
           make_wp(0, 40, 5, "goto"), make_wp(0, 40, 0, "land")]
    out, notes = avoid(wps, obs)
    assert not any("tidak bisa" in n for n in notes)
    assert path_clear(out, obs) == 0


def test_far_obstacle_with_a_canopy_over_the_lane_end_backs_off_before_the_hop():
    """Petak sawah acak, angin 4,5 m/s: rintangan dekat H di jalur pulang, tetapi ujung lajur di
    bawah tajuk, jadi tidak bisa naik tegak di sana. Dulu tidak dilompati (drone menabrak)."""
    from dronelab_planner.core.planner import make_wp
    from dronelab_planner.integration.obstacles import Box, Obstacles, avoid, path_clear
    obs = Obstacles([Box(65.6, -1.4, 66.4, -0.6, 0.0, 12.0),           # batang
                     Box(57.0, -6.0, 72.0, 5.0, 12.0, 60.0),            # tajuk di atas ujung lajur
                     Box(8.0, 14.0, 12.0, 19.0, 0.0, 14.0)])            # pohon dekat H
    wps = [make_wp(0, 0, 0, "takeoff"), make_wp(20, 0, 5, "goto"), make_wp(20, 0, 5, "spray", "on"),
           make_wp(60, 0, 5, "goto"), make_wp(60, 0, 5, "spray", "off"),
           make_wp(0, 20, 5, "goto"), make_wp(0, 20, 0, "land")]
    out, notes = avoid(wps, obs)
    assert not any("tidak bisa" in n for n in notes)
    assert path_clear(out, obs) == 0


def test_lane_start_under_a_canopy_is_reached_low_from_inside_the_lane():
    from dronelab_planner.core.planner import make_wp
    from dronelab_planner.integration.obstacles import Obstacles, avoid, path_clear
    obs = Obstacles(_tree_under_canopy(62.0, -1.0))
    wps = [make_wp(0, 0, 0, "takeoff"), make_wp(60, 0, 5, "goto"), make_wp(60, 0, 5, "spray", "on"),
           make_wp(20, 0, 5, "goto"), make_wp(20, 0, 5, "spray", "off"), make_wp(0, 0, 0, "land")]
    out, notes = avoid(wps, obs)
    assert not any("tidak bisa" in n for n in notes)
    assert path_clear(out, obs) == 0


def test_model_battery_counts_airspeed_against_the_wind():
    from dronelab_planner.core.metrics import simulate
    from dronelab_planner.core.planner import DEFAULT_COMMON, make_wp
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 5, "hover", 10.0), make_wp(0, 0, 0, "land")]
    params = dict(DEFAULT_COMMON, payload_kg=0.0)
    calm = simulate(params, (0.0, 0.0), wps)["total_drain"]
    windy = simulate(dict(params, wind={"speed": 4.5, "dir": 90}), (0.0, 0.0), wps)["total_drain"]
    # melayang 10 s menahan angin: + 0,02 x 4,5 %/s (src/battery.js, main.js); naik dan turun
    # tegak di tengah angin juga menahan angin, jadi selisih totalnya sedikit lebih besar
    hover = 10 * 0.02 * 4.5 * params["drain_mul"]
    assert hover <= windy - calm <= 1.25 * hover


@needs_worlds
def test_spray_plan_warns_when_one_battery_is_not_enough():
    from dronelab_planner.core.planner import Plan
    from dronelab_planner.integration.contract import spray_battery_note
    plan = Plan.from_routes([[]])
    plan.metrics = {"energy": 140.0, "min_battery": -8.0}
    note = spray_battery_note(plan, {"speed": 4.5, "dir": 225})
    assert note and "-8%" in note and "angin 4.5 m/s" in note and "60%" in note
    # 140 % terpakai tetapi baterai diganti di H: tidak pernah di bawah cadangan
    plan.metrics = {"energy": 140.0, "min_battery": 30.0}
    assert spray_battery_note(plan, None) is None


def test_gust_spread_lowers_coverage_only_for_cells_near_the_dose_limits():
    """R10-3: hembusan acak (src/flight.js) mengubah dosis lokal; cakupan model = cakupan harapan."""
    import numpy as np
    from dronelab_planner.core.simdose import DoseGrid, gust_dose_factors
    g = DoseGrid([(0, 0), (8, 0), (8, 2), (0, 2)], 2.0, [], 0.4, 1.2)     # 4 sel, lo 1,6 hi 4,8
    g.dose = np.array([[3.2], [3.0], [4.7], [1.65]])                       # 2 aman, 2 dekat batas
    assert g.summary()["coverage"] == 100.0
    assert gust_dose_factors(3.5, None) is None
    calm = g.summary(gust_dose_factors(3.5, {"speed": 1.0, "dir": 0}))["coverage"]
    windy = g.summary(gust_dose_factors(3.5, {"speed": 4.5, "dir": 0}))["coverage"]
    assert 50.0 < windy < calm <= 100.0
    f = gust_dose_factors(3.5, {"speed": 4.5, "dir": 0})
    assert f.min() < 1.0 < f.max() and abs(float(np.median(f)) - 1.0) < 0.01
