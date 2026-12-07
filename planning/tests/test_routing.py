"""Tes routing/VRP: model biaya, noFly, baterai, metode, pembanding."""
from __future__ import annotations

import random

import pytest
from dronelab_planner.core.metrics import check_deliveries, compute_metrics
from dronelab_planner.core.planner import Problem, ProblemError, make_wp
from dronelab_planner.routing.clarke_wright import clarke_wright
from dronelab_planner.routing.local_search import improve
from dronelab_planner.routing.model import RoutingInstance
from dronelab_planner.routing.nearest_neighbor import nearest_neighbor
from dronelab_planner.routing.ortools_ref import exact_best, reference_solution
from dronelab_planner.routing.routing_planner import RoutingPlanner

NOFLY = {"min": [-60, -72], "max": [-36, -48]}


def make_problem(n: int, seed: int = 0, nofly: bool = True, **constraints) -> Problem:
    rng = random.Random(seed)
    nodes = []
    for i in range(n):
        while True:
            drop = (rng.uniform(-80, 80), rng.uniform(-140, -20))
            if not (-62 <= drop[0] <= -34 and -74 <= drop[1] <= -46):
                break
        nodes.append({"id": i + 1,
                      "pickup": {"x": rng.uniform(-40, 40), "z": rng.uniform(-20, 20), "r": 3},
                      "drop": {"x": drop[0], "z": drop[1], "r": 4}, "payload_kg": 1.5})
    return Problem.from_dict({"scenario": "delivery", "nodes": nodes, "constraints": constraints,
                              "zones": {"no_fly": [NOFLY] if nofly else []}})


def test_distance_avoids_nofly(delivery_problem):
    inst = RoutingInstance(delivery_problem)
    straight = ((-29 + 57) ** 2 + (2 + 125) ** 2) ** 0.5
    assert inst.dist(1, 2) > straight + 1e-6          # memutar, lebih panjang dari garis lurus
    assert inst.detour(1, 2)                          # ada titik belok
    assert inst.dist(0, 3) == pytest.approx(((10) ** 2 + 5 ** 2) ** 0.5)  # tidak terhalang


def test_point_inside_nofly_rejected():
    d = {"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 0}, "drop": {"x": -50, "z": -60}}],
        "zones": {"no_fly": [NOFLY]}}
    with pytest.raises(ProblemError, match="no_fly"):
        RoutingInstance(Problem.from_dict(d))


@pytest.mark.parametrize("method", ["nearest_neighbor", "clarke_wright", "proposed"])
def test_all_methods_feasible_and_serve_all(method):
    problem = make_problem(12, seed=1)
    plan = RoutingPlanner({"method": method, "ls_time_limit": 3}).solve(problem)
    m = plan.metrics
    assert m["feasible"] and m["violation_total"] == 0
    assert m["pickups"] == m["drops"] == 12
    assert m["violations"]["unserved"] == 0 and m["violations"]["no_fly"] == 0


def test_planner_numbers_match_simulation():
    """Jarak & energi hitungan perencana harus sama dengan simulasi metrik."""
    problem = make_problem(15, seed=2)
    inst = RoutingInstance(problem)
    order = nearest_neighbor(inst)
    plan = inst.build_plan(order)
    s = inst.summary(order)
    m = compute_metrics(problem, plan)
    assert m["total_distance"] == pytest.approx(s["distance"], rel=1e-9)
    assert m["energy"] == pytest.approx(s["energy"], rel=1e-9)
    assert m["sorties"] == s["sorties"]


def test_pickup_and_drop_happen_low_with_climb_back():
    """B3: simulator menerima pickup/drop hanya bila y <= 3 m; drone turun lalu naik lagi."""
    problem = make_problem(3, seed=4)
    inst = RoutingInstance(problem)
    wps = inst.build_plan(nearest_neighbor(inst)).waypoints
    for i, w in enumerate(wps):
        if w["action"] in ("pickup", "drop"):
            assert w["y"] == pytest.approx(1.5)
            before, after = wps[i - 1], wps[i + 1]
            for o in (before, after):
                assert (o["x"], o["z"], o["y"]) == (w["x"], w["z"], inst.alt)
    low = RoutingInstance(make_problem(3, seed=4, service_altitude=1.0))
    assert low.service_alt == 1.0
    assert low.summary([0])["distance"] > inst.summary([0])["distance"]


def test_battery_never_negative_and_refills_happen():
    problem = make_problem(30, seed=3)
    plan = RoutingPlanner({"method": "nearest_neighbor"}).solve(problem)
    assert plan.metrics["sorties"] >= 2                # 30 paket tidak muat dalam satu baterai
    assert plan.metrics["refills"] == plan.metrics["sorties"] - 1
    assert plan.metrics["violations"]["battery"] == 0


def test_infeasible_node_is_reported_not_hidden():
    """Satu paket yang terlalu jauh untuk satu baterai -> pelanggaran baterai terlapor."""
    d = {"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 5}, "drop": {"x": 0, "z": -1500}}]}
    plan = RoutingPlanner({"method": "nearest_neighbor"}).solve(Problem.from_dict(d))
    assert plan.metadata["infeasible_nodes"] == 1
    assert plan.metrics["violations"]["battery"] == 1 and not plan.metrics["feasible"]


def test_local_search_never_worse_than_start():
    problem = make_problem(20, seed=4)
    inst = RoutingInstance(problem)
    start = nearest_neighbor(inst)
    better = improve(inst, start, time_limit=5)
    assert inst.cost(better) <= inst.cost(start) + 1e-9
    assert sorted(better) == list(range(20))           # permutasi sah


def test_proposed_not_worse_than_baseline():
    for seed in range(3):
        problem = make_problem(30, seed=seed)
        base = RoutingPlanner({"method": "nearest_neighbor"}).solve(problem)
        prop = RoutingPlanner({"method": "proposed", "ls_time_limit": 8}).solve(problem)
        base, prop = base.metrics["total_distance"], prop.metrics["total_distance"]
        assert prop <= base + 1e-6


def test_exact_reference_is_optimal_and_heuristics_close():
    problem = make_problem(7, seed=5)
    inst = RoutingInstance(problem)
    opt = inst.cost(exact_best(inst))
    orders = (nearest_neighbor(inst), clarke_wright(inst), improve(inst, clarke_wright(inst), 5))
    for order in orders:
        assert inst.cost(order) >= opt - 1e-9          # tidak ada yang mengalahkan eksak
    assert inst.cost(improve(inst, clarke_wright(inst), 5)) <= opt * 1.05


def test_reference_switches_to_sa_for_large_n():
    inst = RoutingInstance(make_problem(12, seed=6))
    order, name = reference_solution(inst, nearest_neighbor(inst), time_limit=1.0)
    assert name == "SA" and sorted(order) == list(range(12))


def test_deterministic():
    problem = make_problem(15, seed=7)
    a = RoutingPlanner({"method": "proposed", "ls_time_limit": 5}).solve(problem).metadata["order"]
    b = RoutingPlanner({"method": "proposed", "ls_time_limit": 5}).solve(problem).metadata["order"]
    assert a == b


def test_check_deliveries_detects_problems(delivery_problem):
    # hanya mengambil paket 1 lalu mengambil lagi paket 2 tanpa mengantar
    # -> double_pickup + unserved
    wps = [make_wp(-29, 2, 20, "pickup", 1.5), make_wp(10, 5, 20, "pickup", 1.5),
           make_wp(30, -40, 20, "drop")]
    r = check_deliveries(delivery_problem, wps)
    assert r["double_pickup"] == 1 and r["unserved"] == 1   # paket 2 terantar, paket 1 tidak


def test_wrong_scenario_and_unknown_method():
    with pytest.raises(ValueError):
        spray = {"scenario": "spray", "area": {"min": [0, 0], "max": [5, 5]}}
        RoutingPlanner().plan(Problem.from_dict(spray))
    with pytest.raises(ValueError, match="tidak dikenal"):
        RoutingPlanner({"method": "x"}).plan(make_problem(2))


def test_plan_json_roundtrip(delivery_problem):
    import json
    plan = RoutingPlanner().solve(delivery_problem)
    out = json.loads(json.dumps(plan.to_dict()))
    assert out["routes"][0]["waypoints"][0]["action"] == "takeoff"
    assert out["routes"][0]["waypoints"][-1]["action"] == "land"


# ---- OR-Tools (opsional) ----------------------------------------------------
def test_ortools_arc_data_matches_instance_tables():
    from dronelab_planner.routing.ortools_solver import ENERGY_SCALE, build_arc_data
    prob = make_problem(4, seed=1)
    inst = RoutingInstance(prob)
    data = build_arc_data(inst)
    assert len(data["dist"]) == inst.n + 1
    assert data["capacity"] == int((inst.battery - inst.reserve) * ENERGY_SCALE)
    # satu node saja: H -> node -> H harus sama dengan jarak sortie tunggal dari model
    one = inst.summary([0])
    total = (data["dist"][0][1] + data["dist"][1][0]) / 100
    assert abs(total - one["distance"]) < 0.05


def test_ortools_order_is_valid_and_not_worse_than_nn():
    pytest.importorskip("ortools")
    from dronelab_planner.routing.ortools_solver import _load_api, ortools_order
    try:
        _load_api()
    except ImportError as exc:  # OR-Tools opsional: versi dengan API berbeda tidak menggagalkan tes
        pytest.skip(str(exc)[:200])
    prob = make_problem(8, seed=2)
    inst = RoutingInstance(prob)
    order = ortools_order(inst, time_limit=3.0)
    assert sorted(order) == list(range(inst.n))
    assert inst.cost(order) <= inst.cost(nearest_neighbor(inst)) * 1.02
