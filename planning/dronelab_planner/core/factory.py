"""PlannerFactory: memilih perencana berdasarkan field "scenario"."""
from __future__ import annotations

import importlib
from typing import Any

from .planner import Planner, Problem

# scenario -> kelas (objek) atau "modul:Kelas" (diimpor malas saat dipakai)
_REGISTRY: dict[str, type[Planner] | str] = {
    "spray": "dronelab_planner.coverage.coverage_planner:CoveragePlanner",
    "delivery": "dronelab_planner.routing.routing_planner:RoutingPlanner",
}


class PlannerFactory:
    """Pabrik perencana. Mesin misi memanggil `from_mission()` atau `create()`."""

    @staticmethod
    def register(scenario: str, planner: type[Planner] | str) -> None:
        """Daftarkan/ganti perencana (kelas, atau string "modul:Kelas")."""
        _REGISTRY[scenario] = planner

    @staticmethod
    def available() -> list[str]:
        return sorted(_REGISTRY)

    @staticmethod
    def create(scenario: str, config: dict[str, Any] | None = None) -> Planner:
        """Buat perencana untuk `scenario`."""
        if scenario not in _REGISTRY:
            raise ValueError(f"scenario tidak dikenal: {scenario!r}; "
                             f"tersedia: {PlannerFactory.available()}")
        target = _REGISTRY[scenario]
        if isinstance(target, str):
            module_name, _, cls_name = target.partition(":")
            target = getattr(importlib.import_module(module_name), cls_name)
        return target(config)

    @staticmethod
    def from_problem(problem: Problem, config: dict[str, Any] | None = None) -> Planner:
        return PlannerFactory.create(problem.scenario, config)

    @staticmethod
    def from_mission(mission: dict[str, Any],
                     config: dict[str, Any] | None = None) -> tuple[Planner, Problem]:
        """Dari mission JSON: kembalikan (perencana, problem yang sudah tervalidasi)."""
        problem = Problem.from_dict(mission)
        return PlannerFactory.from_problem(problem, config), problem
