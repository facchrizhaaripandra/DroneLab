"""RoutingPlanner (pengiriman): memilih metode lewat config["method"]."""
from __future__ import annotations

from typing import Any

from core.metrics import compute_metrics
from core.planner import Plan, Planner, Problem
from routing.clarke_wright import clarke_wright
from routing.local_search import improve
from routing.model import RoutingInstance
from routing.nearest_neighbor import nearest_neighbor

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
