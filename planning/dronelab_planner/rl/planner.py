"""Planner RL untuk `/plan` (`params.planner = "rl"`, R5/R6): hanya inferensi numpy di CPU.

Urutan dipilih kebijakan beku (`models/rl_coverage.npz`, `models/rl_delivery.npz`); rencana dibangun
oleh planner klasik dengan urutan itu (lajur, ancang-ancang, isi ulang, lompatan rintangan, turun ke
1,5 m), lalu dinilai dengan metrik yang sama. Galat apa pun (bobot hilang, hash tidak cocok, rencana
melanggar aturan) dilempar sebagai `RLUnavailable`; pemanggil jatuh ke planner klasik.

Pengaman M3 (R10-3): rencana RL dibandingkan dengan rencana urutan klasik pada rancangan sapuan
yang sama, keduanya dinilai dengan perkiraan skor resmi (`m3_score_estimate`). Bila perkiraan RL
tidak lebih tinggi (seri termasuk: model tidak bisa membedakan, simulator memihak klasik),
`RLUnavailable` dilempar (pemain mendapat rencana klasik dan peringatannya).
"""
from __future__ import annotations

import time
from typing import Any

from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.padservice import m3_score_estimate
from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.rl.env_coverage import CoverageEnv, best_config
from dronelab_planner.rl.env_delivery import DeliveryEnv
from dronelab_planner.rl.policy import MaskedPolicy, rollout

MODEL = {"spray": "rl_coverage", "delivery": "rl_delivery"}
GUARD_MARGIN = 0.05  # poin; RL dipakai hanya bila perkiraannya lebih tinggi (seri = klasik)


def score_estimate(m: dict[str, Any]) -> float:
    """Perkiraan skor run M3 dari metrik rencana semprot (model simulator)."""
    return m3_score_estimate(m["coverage"], m.get("waste", 0.0), m["time"],
                             int(m.get("battery_swaps", 0)),
                             int(m["violations"].get("tank", 0)))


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
    guard = None
    if kind == "spray":
        classical = env.plan(env.classical_order())
        cm = compute_metrics(problem, classical)
        est_rl, est_cl = score_estimate(plan.metrics), score_estimate(cm)
        if cm["violation_total"] == 0 and est_rl < est_cl + GUARD_MARGIN:
            raise RLUnavailable(f"perkiraan skor rencana RL {est_rl:.1f} tidak lebih tinggi dari "
                                f"urutan klasik {est_cl:.1f}")
        guard = {"rl": round(est_rl, 2), "classical": round(est_cl, 2)}
    plan.metrics["runtime_s"] = time.perf_counter() - t0
    plan.metadata.update({"method": "rl", "rl_order": info.get("order")})
    if guard:
        plan.metadata["rl_guard"] = guard
    meta = {k: policy.meta.get(k) for k in ("model_version", "seed", "sha256")}
    return plan, meta


INSPECT_MODEL = "rl_inspection"


def inspection_order_fn(state: dict[str, Any]) -> Any:
    """`order_fn` untuk `plan_inspection` (M5, Tahap 6): urutan titik foto dari kebijakan beku
    `models/rl_inspection.npz` di `InspectTourEnv`. Pengaman: urutan RL dipakai hanya bila biaya
    grafnya (objektif planner) lebih rendah dari `order_tour` klasik; seri atau kalah = klasik.
    Keputusan dan alasannya ditulis ke `state` {used, why, meta, rl_cost, classical_cost}."""
    from dronelab_planner.inspection.planner import _route_cost, order_tour
    from dronelab_planner.rl.env_inspect_tour import InspectTourEnv

    def fn(ctx: dict[str, Any]) -> list[int]:
        classical = order_tour(ctx["c"], ctx["S"], ctx["E"], ctx["items"])
        state.update(used=False, why=None)
        try:
            policy = MaskedPolicy.load(INSPECT_MODEL)
            env = InspectTourEnv(ctx)
            if env.observation_size != policy.meta.get("observation_size"):
                raise RLUnavailable("ukuran state kebijakan tidak cocok dengan lingkungan")
        except (OSError, ValueError, KeyError, RLUnavailable) as exc:
            state["why"] = f"bobot RL M5 tidak bisa dipakai: {exc}"
            return classical
        _, info = rollout(env, policy)
        order = list(info.get("order") or [])
        cost_rl = _route_cost(order, ctx["c"], ctx["S"], ctx["E"])
        cost_cl = _route_cost(classical, ctx["c"], ctx["S"], ctx["E"])
        state.update(meta={k: policy.meta.get(k) for k in ("model_version", "seed", "sha256")},
                     rl_cost=round(cost_rl, 2), classical_cost=round(cost_cl, 2))
        if sorted(order) != sorted(ctx["items"]) or not cost_rl < cost_cl - 1e-6:
            state["why"] = (f"biaya rute urutan RL {cost_rl:.1f} tidak lebih rendah dari urutan "
                            f"klasik {cost_cl:.1f}")
            return classical
        state["used"] = True
        return order

    return fn
