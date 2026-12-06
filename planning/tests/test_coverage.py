import json
import math

import pytest

from dronelab_planner.core.factory import PlannerFactory
from dronelab_planner.core.geometry import Rect
from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import ACTIONS, Problem
from dronelab_planner.coverage.boustrophedon import candidate_altitudes, candidate_angles, score
from dronelab_planner.coverage.sweep import (
    SweepConfig,
    build_sweep_plan,
    choose_speed,
    make_lanes,
    split_by_rects,
)

SAWAH = {
    "scenario": "spray",
    "area": {"min": [-30, -68], "max": [0, -40]},
    "constraints": {"cell": 2},
    "zones": {"no_spray": [{"min": [-18, -57], "max": [-12, -49], "kind": "house"}]},
}


def solve(mission, **cfg):
    planner, problem = PlannerFactory.from_mission(mission, cfg)
    return problem, planner.solve(problem)


def test_make_lanes_rect_exact_spacing():
    poly = [(0, 0), (8, 0), (8, 10), (0, 10)]
    lanes = make_lanes(poly, 0.0, swath=4.0, overlap_ratio=0.0)
    assert len(lanes) == 3                       # 3 lajur x 4 m = 12 m >= 10 m
    zs = [seg[0][0][1] for seg in lanes]
    assert zs == pytest.approx([1.0, 5.0, 9.0])  # jarak tepat 4 m; kelebihan 2 m dibagi di tepi
    assert all(seg[0][0][0] == pytest.approx(0) and seg[0][1][0] == pytest.approx(8)
               for seg in lanes)


def test_make_lanes_narrow_field_single_lane_and_rotation():
    poly = [(0, 0), (8, 0), (8, 3), (0, 3)]
    assert len(make_lanes(poly, 0.0, swath=4.0, overlap_ratio=0.0)) == 1   # lebar 3 <= 4
    lanes90 = make_lanes([(0, 0), (8, 0), (8, 10), (0, 10)], 90.0, 4.0, 0.0)
    xs = sorted(seg[0][0][0] for seg in lanes90)
    assert len(lanes90) == 2 and xs == pytest.approx([2.0, 6.0])           # lajur sejajar sumbu z


def test_split_by_rects():
    pieces = split_by_rects((0, 0), (10, 0), [Rect(4, -1, 6, 1)])
    assert pieces == [((0, 0), (4.0, 0.0)), ((6.0, 0.0), (10.0, 0.0))]
    assert split_by_rects((0, 0), (10, 0), [Rect(-1, -1, 11, 1)]) == []    # semua tertutup zona
    assert split_by_rects((0, 5), (10, 5), [Rect(4, -1, 6, 1)]) == [((0, 5), (10, 5))]


def test_choose_speed():
    params = Problem.from_dict(SAWAH).params()
    assert choose_speed(params, 8.0, tune=False) == 4.0
    assert choose_speed(params, 4.0, tune=True) == 4.0                      # dosis masih aman
    # lebar 6.4 -> perlu pelan
    v8 = choose_speed(params, 8.0, tune=True)
    assert v8 < 4.0 and 10 / (6.4 * v8) >= 0.4 * 1.1 - 1e-9


def test_candidates():
    poly = [(0, 0), (8, 0), (8, 10), (0, 10)]
    assert candidate_angles(poly, 45.0) == [0.0, 45.0, 90.0, 135.0]
    tri = [(0, 0), (10, 0), (0, 10)]
    assert 135.0 in candidate_angles(tri, 90.0)                             # arah sisi miring
    alts = candidate_altitudes(50, 3, 8, 0.5)
    assert alts[0] == 3 and alts[-1] == 8
    assert candidate_altitudes(5, 3, 8, 0.5)[-1] == 5                       # dipotong y_max


def test_score_prefers_feasible_then_threshold_then_energy():
    base = {"violation_total": 0, "coverage": 99.0, "dose_ok": 96.0, "energy": 20.0, "turns": 10}
    cheaper = {**base, "energy": 15.0}
    more_cov = {**base, "coverage": 100.0, "energy": 30.0}      # coverage lebih tinggi tapi boros
    bad = {**base, "violation_total": 1, "energy": 1.0}
    assert score(cheaper) < score(base)
    assert score(cheaper) < score(more_cov)                     # di atas ambang -> pilih hemat
    assert score(base) < score(bad)
    assert score({**base, "coverage": 90.0}) > score(base)      # di bawah ambang -> kalah


def test_baseline_full_coverage_on_simple_field():
    # lahan 8 x 9.5 m: batas lajur (z=2.75, 6.75) tidak tepat di pusat sel sehingga tidak ada seri
    problem = Problem.from_dict({"scenario": "spray", "area": {"min": [0, 0], "max": [8, 9.5]},
                                 "constraints": {"cell": 2}})
    plan = build_sweep_plan(problem, SweepConfig(0.0, 5.0, 3.0))
    m = compute_metrics(problem, plan)
    assert m["coverage"] == pytest.approx(100.0) and m["dose_ok"] == pytest.approx(100.0)
    assert m["overlap"] == 0.0 and m["passes"] == 3
    assert m["feasible"] and m["refills"] == 0
    wps = plan.waypoints
    assert wps[0]["action"] == "takeoff" and wps[-1]["action"] == "land" and wps[-1]["y"] == 0
    ts = [w["t"] for w in wps]
    assert ts == sorted(ts) and ts[-1] == pytest.approx(m["time"])


def test_refill_when_tank_small():
    mission = {"scenario": "spray", "area": {"min": [-30, -68], "max": [0, -40]},
               "constraints": {"cell": 2, "tank_capacity": 50}}
    problem, plan = solve(mission, method="lawnmower")
    m = plan.metrics
    assert m["refills"] >= 5 and m["violations"]["tank"] == 0
    assert m["coverage"] == pytest.approx(100.0)
    actions = [w["action"] for w in plan.waypoints]
    i = actions.index("refill")                       # urutan: land -> refill -> takeoff, di H
    assert actions[i - 1] == "land" and actions[i + 1] == "takeoff"
    assert (plan.waypoints[i]["x"], plan.waypoints[i]["z"]) == (0.0, 0.0)


def test_refill_resumes_at_last_point_no_gap():
    # satu lajur panjang 100 m, tangki hanya cukup ~40 m: harus terbagi dan tetap tertutup penuh
    mission = {"scenario": "spray", "area": {"min": [-100, -10], "max": [0, -2]},
               "constraints": {"cell": 2, "tank_capacity": 120, "altitude": 5, "speed": 3}}
    problem, plan = solve(mission, method="lawnmower")
    assert plan.metrics["refills"] >= 2
    assert plan.metrics["coverage"] == pytest.approx(100.0)
    assert plan.metrics["violations"]["tank"] == 0


def test_no_spray_zone_never_sprayed_and_cells_nearby_reported():
    for method in ("lawnmower", "boustrophedon"):
        problem, plan = solve(SAWAH, method=method)
        assert plan.metrics["violations"]["sprayed_nospray_cells"] == 0
        assert plan.metrics["feasible"] and plan.metrics["coverage"] > 95


def test_boustrophedon_not_worse_than_baseline():
    _, base = solve(SAWAH, method="lawnmower")
    _, prop = solve(SAWAH, method="boustrophedon")
    assert prop.metrics["feasible"]
    assert prop.metrics["energy"] <= base.metrics["energy"] + 1e-9
    assert prop.metrics["coverage"] >= 98.0 and prop.metrics["dose_ok"] >= 95.0
    assert prop.metadata["candidates_evaluated"] > 100
    assert 3.0 <= prop.metadata["altitude"] <= 8.0


def test_deterministic_and_json_serializable():
    _, a = solve(SAWAH)
    _, b = solve(SAWAH)
    assert a.waypoints == b.waypoints
    json.dumps(a.to_dict())
    for w in a.waypoints:
        assert w["action"] in ACTIONS and 0 <= w["y"] <= 50
        assert all(math.isfinite(w[k]) for k in ("x", "y", "z", "t"))


def test_speed_in_metadata_is_used_by_metrics():
    problem = Problem.from_dict(SAWAH)
    plan = build_sweep_plan(problem, SweepConfig(0.0, 8.0, 3.0))
    m = compute_metrics(problem, plan)
    # waktu dihitung pada 3 m/s
    assert m["time"] == pytest.approx(plan.waypoints[-1]["t"])
    assert plan.metadata["dose_nominal"] == pytest.approx(10 / (6.4 * 3.0))


def test_planner_options_and_errors():
    problem = Problem.from_dict(SAWAH)
    planner = PlannerFactory.create("spray", {"method": "nggak-ada"})
    with pytest.raises(ValueError, match="method tidak dikenal"):
        planner.solve(problem)
    with pytest.raises(ValueError, match="objective"):
        PlannerFactory.create("spray", {"objective": "xx"}).solve(problem)
    with pytest.raises(ValueError, match="tank_capacity terlalu kecil"):
        build_sweep_plan(Problem.from_dict({**SAWAH, "constraints": {"tank_capacity": 2}}),
                         SweepConfig(0, 4, 4))
    fixed = PlannerFactory.create("spray", {"optimize_altitude": False,
                                            "angle_step": 90}).solve(problem)
    # tidak mengubah ketinggian
    assert fixed.metadata["altitude"] == 4.0


def test_works_with_concave_polygon_field():
    mission = {"scenario": "spray",
               "area": [[0, 0], [30, 0], [30, 30], [20, 30], [20, 10], [10, 10], [10, 30], [0, 30]],
               "constraints": {"cell": 2, "altitude": 4}}
    problem, plan = solve(mission, method="lawnmower")
    assert plan.metrics["coverage"] > 95
    assert plan.metrics["violations"]["sprayed_nospray_cells"] == 0


def test_speed_fixed_unless_optimize_speed_enabled():
    problem = Problem.from_dict(SAWAH)
    fixed = PlannerFactory.create("spray", {}).solve(problem)
    assert fixed.metadata["speed"] == problem.params()["speed"]            # kecepatan tidak diubah
    tuned = PlannerFactory.create("spray", {"optimize_speed": True, "altitude_min": 8,
                                            "altitude_max": 8}).solve(problem)
    assert tuned.metadata["speed"] < problem.params()["speed"]             # hanya bila diminta


def test_large_field_feasible_with_battery_recharge():
    mission = {"scenario": "spray", "area": {"min": [-100, -100], "max": [0, -40]},
               "constraints": {"cell": 2}}
    _, plan = solve(mission)
    assert plan.metrics["refills"] > 5 and plan.metrics["feasible"]
    _, no_recharge = solve({**mission,
                            "constraints": {"cell": 2, "battery_recharge_at_depot": False}})
    # tanpa isi ulang: baterai habis
    assert not no_recharge.metrics["feasible"]
