"""Planner RL untuk `/plan` (`params.planner = "rl"`, R5/R6): hanya inferensi numpy di CPU.

Urutan dipilih kebijakan beku (`models/rl_coverage.npz`, `models/rl_delivery.npz`); rencana dibangun
oleh planner klasik dengan urutan itu (lajur, ancang-ancang, isi ulang, lompatan rintangan, turun ke
1,5 m), lalu dinilai dengan metrik yang sama. Galat apa pun (bobot hilang, hash tidak cocok, rencana
melanggar aturan) dilempar sebagai `RLUnavailable`; pemanggil jatuh ke planner klasik.
"""
from __future__ import annotations

import time
from typing import Any

from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.rl.env_coverage import CoverageEnv, best_config
from dronelab_planner.rl.env_delivery import DeliveryEnv
from dronelab_planner.rl.policy import MaskedPolicy, rollout

MODEL = {"spray": "rl_coverage", "delivery": "rl_delivery"}


class RLUnavailable(Exception):
    """Planner RL tidak bisa dipakai untuk permintaan ini (alasan di pesan)."""


def plan_rl(mission: dict[str, Any], kind: str, options: dict[str, Any],
            postprocess: Any = None) -> tuple[Plan, dict[str, Any]]:
    """Rencana dari kebijakan RL. Kembalikan (plan, meta {model_version, seed, sha256})."""
    t0 = time.perf_counter()
    try:
        policy = MaskedPolicy.load(MODEL[kind])
    except (OSError, ValueError, KeyError) as exc:
        raise RLUnavailable(f"bobot RL tidak bisa dimuat: {exc}") from exc
    problem = Problem.from_dict(mission)
    if kind == "delivery" and problem.params().get("fixed_order"):
        # RL pengiriman hanya memilih URUTAN paket; bila simulator menetapkan urutannya
        # (paket diundi per run, diterbangkan berurutan) tidak ada yang bisa dipilih kebijakan.
        raise RLUnavailable("urutan paket ditetapkan simulator (mission.parcels)")
    try:
        if kind == "spray":
            env: Any = CoverageEnv(problem, best_config(problem, options), postprocess)
        else:
            env = DeliveryEnv(problem)
    except ValueError as exc:                       # mis. lajur/paket melebihi ukuran kebijakan
        raise RLUnavailable(str(exc)) from exc
    if env.observation_size != policy.meta.get("observation_size", env.observation_size):
        raise RLUnavailable("ukuran state kebijakan tidak cocok dengan lingkungan")
    _, info = rollout(env, policy)
    plan = env.plan()
    if kind == "delivery" and postprocess is not None:
        plan = postprocess(plan)
    plan.metrics = compute_metrics(problem, plan)
    if plan.metrics["violation_total"] > 0:
        bad = {k: v for k, v in plan.metrics["violations"].items() if v}
        raise RLUnavailable(f"rencana RL melanggar aturan {bad}")
    plan.metrics["runtime_s"] = time.perf_counter() - t0
    plan.metadata.update({"method": "rl", "rl_order": info.get("order")})
    meta = {k: policy.meta.get(k) for k in ("model_version", "seed", "sha256")}
    return plan, meta
