"""RoutingPlanner (pengiriman): memilih metode lewat config["method"]."""
from __future__ import annotations

from typing import Any

from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import Plan, Planner, Problem
from dronelab_planner.routing.clarke_wright import clarke_wright
from dronelab_planner.routing.local_search import improve
from dronelab_planner.routing.model import RoutingInstance
from dronelab_planner.routing.nearest_neighbor import nearest_neighbor

METHODS = ("proposed", "clarke_wright", "nearest_neighbor")


class RoutingPlanner(Planner):
    """Pembungkus metode routing.

    config["method"]:
      "proposed"         (usulan, bawaan) Clarke-Wright + 2-opt + Or-opt
      "clarke_wright"    konstruktif saja
      "nearest_neighbor" baseline
    Opsi lain: battery_reserve (%, bawaan 5), ls_time_limit (detik, bawaan 20),
    construct ("clarke_wright" | "nearest_neighbor": solusi awal untuk "proposed").
    """

    name = "routing"

    def plan(self, problem: Problem) -> Plan:
        if problem.scenario != "delivery":
            raise ValueError("RoutingPlanner hanya untuk scenario 'delivery'")
        method = self.config.get("method", "proposed")
        if method not in METHODS:
            raise ValueError(f"method tidak dikenal: {method!r}; pilih salah satu dari {METHODS}")
        inst = RoutingInstance(problem, reserve=self.config.get("battery_reserve"))
        if inst.fixed_order:
            # paket undian simulator: urutan daftar adalah urutan yang diterima simulator
            order = list(range(inst.n))
            return inst.build_plan(order, {"method": method, "fixed_order": True})
        if method == "nearest_neighbor":
            order = nearest_neighbor(inst)
        elif method == "clarke_wright":
            order = clarke_wright(inst)
        else:
            construct = self.config.get("construct", "clarke_wright")
            start = clarke_wright(inst) if construct == "clarke_wright" else nearest_neighbor(inst)
            order = improve(inst, start, time_limit=float(self.config.get("ls_time_limit", 20.0)))
        return inst.build_plan(order, {"method": method})

    def evaluate(self, problem: Problem, plan: Plan) -> dict[str, Any]:
        return compute_metrics(problem, plan)
