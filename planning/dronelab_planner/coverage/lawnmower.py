"""Baseline: lawnmower sederhana.

Lajur sejajar sumbu X, ketinggian dan kecepatan tetap dari `constraints`
(tanpa penyetelan), lajur dikunjungi dari z kecil ke besar. Refill dan zona
no_spray tetap ditangani (memakai pembangun sapuan yang sama dengan metode
usulan) supaya perbandingan adil: yang berbeda hanya keputusan optimasinya.
"""
from __future__ import annotations

from typing import Any

from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.coverage.sweep import SweepConfig, build_sweep_plan, choose_speed


def plan_lawnmower(problem: Problem, config: dict[str, Any] | None = None) -> Plan:
    """Rencana baseline: sudut 0°, ketinggian & kecepatan sesuai kendala."""
    config = config or {}
    params = problem.params()
    cfg = SweepConfig(
        angle_deg=0.0,
        altitude=float(params["altitude"]),
        speed=choose_speed(params, params["altitude"], tune=False),
        reverse_order=False,
        tank_reserve=float(config.get("tank_reserve", 0.02)),
    )
    plan = build_sweep_plan(problem, cfg)
    plan.metadata["method"] = "lawnmower"
    return plan
