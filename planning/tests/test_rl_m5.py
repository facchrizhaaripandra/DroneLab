"""Tahap 6: lingkungan latih M5 (urutan titik foto) dan planner RL M5 dengan pengaman."""
from __future__ import annotations

import json
import random

import numpy as np
import pytest

from dronelab_planner.inspection.planner import _route_cost, order_tour
from dronelab_planner.integration.contract import plan_gateway
from dronelab_planner.rl.env_inspect_tour import COST_SCALE, MAX_VIEWS, InspectTourEnv
from dronelab_planner.rl.policy import file_hash
from dronelab_planner.rl.worlds import inspection_ctx
from tests.test_contract import REPO, _m5_body, needs_backend

pytestmark = needs_backend


@pytest.fixture(scope="module")
def ctx():
    stored = json.loads((REPO / "backend" / "worlds" / "m5_inspeksi__jembatan-acak.json")
                        .read_text(encoding="utf-8"))
    return inspection_ctx(stored["config"], stored.get("limits"))


def _play(env: InspectTourEnv, actions: list[int]) -> tuple[float, dict]:
    total, info = 0.0, {}
    for a in actions:
        _, r, done, _, info = env.step(a)
        total += r
    assert done
    return total, info


def test_episode_return_is_minus_the_planner_route_cost(ctx):
    env = InspectTourEnv(ctx)
    env.reset()
    total, info = _play(env, env.classical_order())
    tour = order_tour(ctx["c"], ctx["S"], ctx["E"], ctx["items"])
    assert info["order"] == tour
    assert total == pytest.approx(-_route_cost(tour, ctx["c"], ctx["S"], ctx["E"]) / COST_SCALE)
    assert env.observation().shape == (env.observation_size,)


def test_masks_and_replan_start(ctx):
    env = InspectTourEnv(ctx)
    n = len(ctx["items"])
    env.reset()
    assert env.action_masks()[:n].all() and not env.action_masks()[n:].any()
    opts = env.random_replan(random.Random(3))
    env.reset(options=opts)
    mask = env.action_masks()
    assert not mask[opts["done"]].any() and mask.sum() == n - len(opts["done"])
    assert env.cur == ctx["items"][opts["start"]]
    with pytest.raises(ValueError):
        env.step(opts["done"][0])
    left = env.classical_order()
    total, _ = _play(env, left)
    assert total < 0


def _random_policy(folder, size: int) -> None:
    rng = np.random.default_rng(0)
    np.savez(folder / "rl_inspection.npz", w0=rng.normal(size=(8, size)), b0=np.zeros(8),
             wa=rng.normal(size=(MAX_VIEWS, 8)), ba=np.zeros(MAX_VIEWS))
    (folder / "rl_inspection.json").write_text(json.dumps({
        "model_version": "uji", "seed": 0, "observation_size": size,
        "sha256": file_hash(folder / "rl_inspection.npz")}), encoding="utf-8")


def test_rl_falls_back_when_weights_are_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    out = plan_gateway(_m5_body("jembatan-acak", planner="rl"))
    assert out["meta"]["planner"] == "classical"
    assert any("Planner RL M5 tidak dipakai" in w and "bobot" in w for w in out["warnings"])


def test_rl_guard_keeps_classical_when_rl_route_costs_more(tmp_path, monkeypatch, ctx):
    """Kebijakan acak hampir pasti lebih mahal dari order_tour: pengaman memilih klasik."""
    _random_policy(tmp_path, InspectTourEnv(ctx).observation_size)
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    cl = plan_gateway(_m5_body("jembatan-acak"))
    out = plan_gateway(_m5_body("jembatan-acak", planner="rl"))
    assert out["meta"]["planner"] == "classical"
    assert any("tidak lebih rendah dari urutan klasik" in w for w in out["warnings"])
    assert out["scripts"] == cl["scripts"]


def test_rl_order_is_used_when_cheaper(tmp_path, monkeypatch, ctx):
    """Bila urutan RL lebih murah, rencana memakai urutan itu (meta planner rl, rl_guard).
    Dibuat pasti: "klasik" diganti urutan buruk (biaya kaki pertama terbesar dulu), rollout
    kebijakan diganti urutan order_tour yang sebenarnya."""
    import dronelab_planner.inspection.planner as ip
    import dronelab_planner.rl.planner as rp

    _random_policy(tmp_path, InspectTourEnv(ctx).observation_size)
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    real = ip.order_tour
    monkeypatch.setattr(ip, "order_tour", lambda c, s, e, items: sorted(items, key=lambda k: -c[s, k]))
    monkeypatch.setattr(rp, "rollout",
                        lambda env, policy: (0.0, {"order": real(env.c, env.S, env.E, env.items)}))
    out = plan_gateway(_m5_body("jembatan-acak", planner="rl"))
    g = out["meta"]["rl_guard"]
    assert out["meta"]["planner"] == "rl" and out["meta"]["model_version"] == "uji"
    assert g["rl"] < g["classical"]
    assert not any("Planner RL M5 tidak dipakai" in w for w in out["warnings"])
