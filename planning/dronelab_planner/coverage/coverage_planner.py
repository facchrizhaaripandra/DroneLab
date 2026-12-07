"""CoveragePlanner (penyiraman/pupuk): memilih metode lewat config["method"]."""
from __future__ import annotations

from typing import Any

from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import Plan, Planner, Problem
from dronelab_planner.coverage.boustrophedon import plan_boustrophedon
from dronelab_planner.coverage.lawnmower import plan_lawnmower

METHODS = ("boustrophedon", "lawnmower")


class CoveragePlanner(Planner):
    """Pembungkus metode coverage.

    config["method"]: "boustrophedon" (usulan, bawaan) | "lawnmower" (baseline)
    Opsi lain: angles (daftar sudut eksplisit, mis. [0.0]), angle_step, altitude_min/max/step,
    optimize_altitude, dose_margin, optimize_speed (False), tank_reserve, min_coverage (98),
    min_dose_ok (95), objective ("energy" | "time" | "distance").
    """

    name = "coverage"

    def plan(self, problem: Problem) -> Plan:
        if problem.scenario != "spray":
            raise ValueError("CoveragePlanner hanya untuk scenario 'spray'")
        method = self.config.get("method", "boustrophedon")
        if method == "lawnmower":
            return plan_lawnmower(problem, self.config)
        if method == "boustrophedon":
            return plan_boustrophedon(problem, self.config)
        raise ValueError(f"method tidak dikenal: {method!r}; pilih salah satu dari {METHODS}")

    def evaluate(self, problem: Problem, plan: Plan) -> dict[str, Any]:
        return compute_metrics(problem, plan)
