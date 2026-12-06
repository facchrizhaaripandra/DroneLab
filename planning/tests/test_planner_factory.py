import json

import pytest

from dronelab_planner.core.factory import PlannerFactory
from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import Plan, Planner, Problem, ProblemError, make_wp
from dronelab_planner.coverage.coverage_planner import CoveragePlanner
from dronelab_planner.routing.routing_planner import RoutingPlanner

SPRAY = {
    "scenario": "spray",
    "area": [[0, 0], [100, 0], [100, 60], [0, 60]],
    "constraints": {"speed": 4, "tank_capacity": 200},
}


def test_problem_from_dict_polygon_and_rect():
    p = Problem.from_dict(SPRAY)
    assert len(p.area) == 4 and p.depot == (0.0, 0.0)
    q = Problem.from_dict({"scenario": "spray", "area": {"min": [-30, -68], "max": [0, -40]},
                           "zones": {"no_spray": [{"min": [-18, -57], "max": [-12, -49],
                                                   "kind": "house"}]}})
    assert q.rects("no_spray")[0].width == 6
    assert q.rects("no_fly") == []


def test_params_defaults_and_override():
    p = Problem.from_dict(SPRAY)
    par = p.params()
    assert par["battery"] == 100.0 and par["flow"] == 10.0 and par["drain_mul"] == 1.0
    assert par["tank_capacity"] == 200 and par["speed"] == 4
    d = Problem.from_dict({"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 1}, "drop": {"x": 5, "z": 5}}]})
    assert d.params()["payload_kg"] == 1.5 and "flow" not in d.params()


def test_problem_roundtrip_json():
    p = Problem.from_dict(SPRAY)
    p2 = Problem.from_dict(json.loads(json.dumps(p.to_dict())))
    assert p2.area == p.area and p2.constraints == p.constraints


@pytest.mark.parametrize("bad, msg", [
    ({"scenario": "inspeksi"}, "scenario"),
    ({"scenario": "spray", "area": [[0, 0], [1, 1]]}, "minimal 3 titik"),
    ({"scenario": "spray", "area": [[0, 0], [1, 1], [2, 2]]}, "luas nol"),
    ({**SPRAY, "constraints": {"tank_capacity": 0}}, "tank_capacity"),
    ({**SPRAY, "constraints": {"speed": -1}}, "speed"),
    ({**SPRAY, "constraints": {"dose_lo": 2, "dose_hi": 1}}, "dose_lo"),
    ({**SPRAY, "zones": {"no_fly": [{"min": [5, 5], "max": [1, 1]}]}}, "no_fly"),
    ({"scenario": "delivery", "nodes": []}, "minimal 1 node"),
    ({"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 0}, "drop": {"x": 1, "z": 1}},
        {"id": 1, "pickup": {"x": 0, "z": 0}, "drop": {"x": 1, "z": 1}}]}, "unik"),
    ({"scenario": "delivery",
      "nodes": [{"id": 1, "pickup": {"x": 0}, "drop": {"x": 1, "z": 1}}]}, "pickup"),
    ({"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 0}, "drop": {"x": 1, "z": 1}, "tw": [10, 5]}]}, "tw"),
])
def test_validation_errors(bad, msg):
    with pytest.raises(ProblemError, match=msg):
        Problem.from_dict(bad)


def test_plan_from_routes_and_to_dict():
    wps = [make_wp(0, 0, 10, "takeoff"), make_wp(0, 0, 0, "land")]
    plan = Plan.from_routes([wps], {"metode": "uji"})
    out = plan.to_dict()
    assert set(out) == {"routes", "metrics", "metadata"}
    assert out["routes"][0]["vehicle"] == 0 and len(plan.waypoints) == 2
    json.dumps(out)  # harus serializable


def test_planner_is_abstract():
    with pytest.raises(TypeError):
        Planner()  # type: ignore[abstract]


def test_factory_defaults_and_unknown():
    assert isinstance(PlannerFactory.create("spray"), CoveragePlanner)
    assert isinstance(PlannerFactory.create("delivery", {"metode": "nn"}), RoutingPlanner)
    assert PlannerFactory.create("delivery", {"metode": "nn"}).config == {"metode": "nn"}
    with pytest.raises(ValueError, match="tidak dikenal"):
        PlannerFactory.create("inspeksi")


def test_factory_from_mission_spray_and_delivery_both_work():
    planner, problem = PlannerFactory.from_mission(SPRAY)
    assert isinstance(planner, CoveragePlanner) and problem.scenario == "spray"
    assert planner.solve(problem).waypoints  # coverage sudah diimplementasi (Tahap 3)
    delivery = {"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 1}, "drop": {"x": 5, "z": 5}}]}
    rplanner, rproblem = PlannerFactory.from_mission(delivery)
    plan = rplanner.solve(rproblem)           # routing diimplementasi di Tahap 4
    assert plan.metrics["feasible"] and plan.metrics["drops"] == 1


def test_factory_register_and_solve_pipeline(spray_problem):
    class Dummy(Planner):
        name = "dummy"

        def plan(self, problem):
            return Plan.from_routes([[make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 0, "land")]])

        def evaluate(self, problem, plan):
            return compute_metrics(problem, plan)

    PlannerFactory.register("spray", Dummy)
    try:
        plan = PlannerFactory.from_problem(spray_problem).solve(spray_problem)
        assert plan.metadata["planner"] == "dummy"
        assert plan.metrics["runtime_s"] >= 0
        assert plan.metrics["total_distance"] == pytest.approx(10.0)
    finally:
        PlannerFactory.register("spray",
                                "dronelab_planner.coverage.coverage_planner:CoveragePlanner")
