"""Tahap 6 (R2, R3): lingkungan latih RL dan kecocokannya dengan planner klasik dan simulator."""
from __future__ import annotations

import json
import math
import shutil
import sys
from dataclasses import replace

import numpy as np
import pytest

from dronelab_planner.coverage.sweep import build_sweep_plan, sweep_lanes
from dronelab_planner.rl.env_coverage import CoverageEnv, quick_config
from dronelab_planner.rl.env_delivery import DeliveryEnv
from dronelab_planner.rl.worlds import random_delivery, random_field
from dronelab_planner.routing.model import RoutingInstance
from tests.test_contract import REPO, needs_backend


def _wps(plan):
    return [w for r in plan.routes for w in r["waypoints"]]


def _rollout(env, pick):
    env.reset()
    total, info = 0.0, {}
    done = False
    while not done:
        _, r, done, _, info = env.step(pick(env.action_masks()))
        total += r
    return total, info


def test_random_worlds_are_seeded():
    assert random_field(3).to_dict() == random_field(3).to_dict()
    assert random_field(3).to_dict() != random_field(4).to_dict()
    assert random_delivery(5).to_dict() == random_delivery(5).to_dict()


def test_external_lane_order_reproduces_classical_plan():
    prob = random_field(1)
    cfg = quick_config(prob)
    env = CoverageEnv(prob, cfg)
    assert _wps(env.plan(env.classical_order(), post=False)) == _wps(build_sweep_plan(prob, cfg))
    assert len(sweep_lanes(prob, cfg)) == len(env.lanes)
    # urutan lain tetap menyemprot semua lajur, tetapi jalurnya berbeda
    rev = [(i, not r) for i, r in reversed(env.classical_order())]
    assert _wps(env.plan(rev, post=False)) != _wps(build_sweep_plan(prob, cfg))


def test_coverage_env_masks_and_episode():
    env = CoverageEnv(random_field(2), quick_config(random_field(2)))
    obs, _ = env.reset()
    assert obs.shape == (env.observation_size,) and obs.dtype == np.float32
    m = env.action_masks()
    assert m.sum() >= len(env.lanes) and not m[2 * len(env.lanes):].any()
    first = int(np.flatnonzero(m)[0])
    env.step(first)
    assert not env.action_masks()[2 * (first // 2):2 * (first // 2) + 2].any()
    with pytest.raises(ValueError):
        env.step(first)
    total, info = _rollout(env, lambda m: int(np.flatnonzero(m)[0]))
    assert len(info["order"]) == len(env.lanes)
    assert "coverage" in info["metrics"] and total < 0


def test_classical_order_scores_better_than_bad_order():
    prob = random_field(0)
    env = CoverageEnv(prob, quick_config(prob))
    classical = env.classical_order()
    it = iter(classical)
    good, _ = _rollout(env, lambda m: 2 * (o := next(it))[0] + int(o[1]))
    # urutan "zig-zag" lajur genap lalu ganjil: transit lebih panjang
    zz = [i for i in range(len(env.lanes)) if i % 2 == 0] + \
         [i for i in range(len(env.lanes)) if i % 2 == 1]
    it2 = iter(zz)
    bad, _ = _rollout(env, lambda m: 2 * next(it2))
    assert good > bad


def test_delivery_return_equals_planner_cost():
    prob = random_delivery(7, n=5)
    env = DeliveryEnv(prob)
    total, info = _rollout(env, lambda m: int(np.flatnonzero(m)[0]))
    inst = RoutingInstance(prob)
    dist, _, _, bad, _ = inst._walk(info["order"])
    assert bad == 0
    assert total == pytest.approx(-dist / env._dscale)
    plan = env.plan()
    assert sum(1 for w in _wps(plan) if w["action"] == "drop") == 5
    assert all(w["y"] <= 1.5 + 1e-9 for w in _wps(plan) if w["action"] in ("pickup", "drop"))


def test_delivery_env_rejects_too_many_nodes():
    with pytest.raises(ValueError):
        DeliveryEnv(random_delivery(1, n=6), max_nodes=4)


@needs_backend
def test_planner_constants_match_sim_params():
    from dronelab_planner.rl.simparams import mismatches

    assert mismatches() == []


@needs_backend
def test_lahan_masks_directions_without_straight_approach():
    from dronelab_planner.rl.env_coverage import best_config
    from dronelab_planner.rl.worlds import gateway_problem

    prob, pre = gateway_problem("m3_agri", "lahan")
    env = CoverageEnv(prob, replace(best_config(prob, pre.options), order=None), pre.postprocess)
    # gedung di dalam lahan: sebagian lajur hanya punya ancang-ancang dari satu arah
    assert any(ok.count(True) == 1 for ok in env.approach_ok)
    m = env.action_masks()
    for i, ok in enumerate(env.approach_ok):
        if any(ok):
            assert list(m[2 * i:2 * i + 2]) == ok


needs_sim = pytest.mark.skipif(shutil.which("node") is None
                               or not (REPO / "src" / "dsl.js").is_file(),
                               reason="butuh Node.js dan src/ simulator")


@needs_backend
@needs_sim
def test_parity_tool_runs_one_case(tmp_path):
    sys.path.insert(0, str(REPO / "planning" / "experiments"))
    import rl_parity

    case = next(c for c in rl_parity.cases() if c[0].endswith("rute menembus noFly"))
    name, world, kind, prob, plan, pre = case
    from dronelab_planner.integration.adapter import plan_to_script

    script = plan_to_script(plan, pre.bounds, pre.spray_speed, pre.transit_speed)
    sim = rl_parity._sim_summary(rl_parity._replay(world, script["scripts"], tmp_path, "k"))
    env = rl_parity._env_summary(prob, plan, kind)
    assert sim["ok"] and env["zone"] and sim["zone"]            # pelanggaran terlihat di keduanya
    assert abs(env["time"] - sim["time"]) / sim["time"] <= rl_parity.TIME_TOL
    assert json.dumps(sim)                                      # bisa disimpan


# ---- R6: inferensi numpy dan fallback ------------------------------------------
def _write_policy(folder, name, obs_size, act_size, prefer=None, tamper=False):
    from dronelab_planner.rl.policy import file_hash

    rng = np.random.default_rng(0)
    arrays = {"w0": rng.normal(size=(8, obs_size)), "b0": np.zeros(8),
              "wa": np.zeros((act_size, 8)), "ba": np.zeros(act_size)}
    if prefer is not None:
        arrays["ba"] = -np.arange(act_size, dtype=float) if prefer == "first" else \
            np.arange(act_size, dtype=float)
    np.savez(folder / f"{name}.npz", **arrays)
    sha = file_hash(folder / f"{name}.npz")
    meta = {"model_version": f"{name}-uji", "seed": 0, "observation_size": obs_size,
            "sha256": "0" * 64 if tamper else sha}
    (folder / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")


def test_masked_policy_picks_best_legal_action(tmp_path):
    from dronelab_planner.rl.policy import MaskedPolicy

    _write_policy(tmp_path, "p", 4, 5, prefer="last")
    pol = MaskedPolicy.load("p", tmp_path)
    mask = np.array([True, True, True, False, False])
    assert pol.act(np.zeros(4), mask) == 2                    # aksi 3-4 bertopeng
    with pytest.raises(ValueError):
        pol.act(np.zeros(4), np.zeros(5, dtype=bool))


def test_policy_with_wrong_hash_is_refused(tmp_path):
    from dronelab_planner.rl.policy import MaskedPolicy

    _write_policy(tmp_path, "p", 4, 5, tamper=True)
    with pytest.raises(ValueError):
        MaskedPolicy.load("p", tmp_path)


@needs_backend
def test_rl_planner_used_when_weights_exist(tmp_path, monkeypatch):
    from dronelab_planner.integration.contract import plan_gateway
    from dronelab_planner.rl.env_delivery import MAX_NODES
    from tests.test_contract import gateway_body

    _write_policy(tmp_path, "rl_delivery", 6 * MAX_NODES + 4, MAX_NODES, prefer="first")
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    r = plan_gateway(gateway_body("m4_delivery", "acak", planner="rl"))
    assert r["meta"]["planner"] == "rl" and r["meta"]["model_version"] == "rl_delivery-uji"
    assert "pickup();" in r["script"] and "drop();" in r["script"]
    # bobot dengan hash salah: jatuh ke klasik dengan peringatan, bukan galat
    _write_policy(tmp_path, "rl_delivery", 6 * MAX_NODES + 4, MAX_NODES, tamper=True)
    r = plan_gateway(gateway_body("m4_delivery", "acak", planner="rl"))
    assert r["meta"]["planner"] == "classical"
    assert any("RL" in w for w in r["warnings"])


def test_coverage_state_has_wind_and_battery_and_return_is_the_score_estimate():
    """v2/v3 (R10-3): angin dan baterai di state; jumlah reward = perkiraan skor M3 - 100."""
    from dronelab_planner.rl.env_coverage import (
        EXTRA,
        MAX_LANES,
        CoverageEnv,
        quick_config,
    )
    from dronelab_planner.rl.worlds import random_field
    prob = random_field(3, wind={"speed": 4.0, "dir": 90.0})
    env = CoverageEnv(prob, quick_config(prob))
    assert env.observation_size == 6 * MAX_LANES + EXTRA
    obs, _ = env.reset()
    k = 6 * MAX_LANES
    assert obs[k + 4] == pytest.approx(0.8) and abs(obs[k + 5]) < 1e-6   # 4 m/s ke timur (+x)
    assert obs[k + 6] == 1.0
    total = 0.0
    while True:
        a = int(np.flatnonzero(env.action_masks())[0])
        obs, r, done, _, info = env.step(a)
        total += r
        if done:
            break
    assert 0.0 < obs[k + 6] < 1.0
    assert total == pytest.approx(info["score_estimate"] - 100.0)


@needs_backend
def test_rl_spray_plan_is_used_only_when_its_score_estimate_beats_the_classical_order(
        tmp_path, monkeypatch):
    """Pengaman M3: rencana RL dengan perkiraan skor di bawah urutan klasik -> rencana klasik."""
    from dronelab_planner.integration.contract import plan_gateway
    from dronelab_planner.rl import planner as rlp
    from dronelab_planner.rl.env_coverage import EXTRA, MAX_LANES
    from tests.test_contract import gateway_body

    _write_policy(tmp_path, "rl_coverage", 6 * MAX_LANES + EXTRA, 2 * MAX_LANES, prefer="first")
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    calls = iter([91.0, 90.0])                                            # RL, lalu klasik
    monkeypatch.setattr(rlp, "score_estimate", lambda m: next(calls))
    r = plan_gateway(gateway_body("m3_agri", "lahan", planner="rl"))
    assert r["meta"]["planner"] == "rl"
    monkeypatch.setattr(rlp, "score_estimate", lambda m: 90.0)            # seri: klasik
    r = plan_gateway(gateway_body("m3_agri", "lahan", planner="rl"))
    assert r["meta"]["planner"] == "classical"
    calls = iter([80.0, 90.0])                                            # RL, lalu klasik
    monkeypatch.setattr(rlp, "score_estimate", lambda m: next(calls))
    r = plan_gateway(gateway_body("m3_agri", "lahan", planner="rl"))
    assert r["meta"]["planner"] == "classical"
    assert any("perkiraan skor rencana RL 80.0 tidak lebih tinggi" in w for w in r["warnings"])


@needs_backend
def test_server_default_planner_from_env(tmp_path, monkeypatch):
    """Editor simulator tidak mengirim params.planner: DRONELAB_PLANNER memilih bawaan server."""
    from dronelab_planner.integration.contract import default_planner, plan_gateway
    from dronelab_planner.rl.env_delivery import MAX_NODES
    from tests.test_contract import gateway_body

    _write_policy(tmp_path, "rl_delivery", 6 * MAX_NODES + 4, MAX_NODES, prefer="first")
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))
    monkeypatch.delenv("DRONELAB_PLANNER", raising=False)
    assert default_planner() == "classical"
    assert plan_gateway(gateway_body("m4_delivery", "acak"))["meta"]["planner"] == "classical"
    monkeypatch.setenv("DRONELAB_PLANNER", "RL")
    assert plan_gateway(gateway_body("m4_delivery", "acak"))["meta"]["planner"] == "rl"
    r = plan_gateway(gateway_body("m4_delivery", "acak", planner="classical"))
    assert r["meta"]["planner"] == "classical"                  # permintaan eksplisit menang
    monkeypatch.setenv("DRONELAB_PLANNER", "lain")
    assert default_planner() == "classical"


# ---- kontrak v0.3 tahap 4: kasus acuan A (backend/contracts/rl-cases) ---------------------
RL_CASES = REPO / "backend" / "contracts" / "rl-cases"
needs_rl_cases = pytest.mark.skipif(not (RL_CASES / "m5_inspeksi.json").is_file(),
                                    reason="backend/contracts/rl-cases tidak ada")


def _rl_case(file: str, world: str, kind: str) -> tuple[dict, dict]:
    data = json.loads((RL_CASES / file).read_text(encoding="utf-8"))
    w = next(x for x in data["worlds"] if x.get("world") == world or x.get("world_name") == world)
    return w, next(c for c in w["cases"] if c["kind"] == kind)


@needs_backend
@needs_rl_cases
@pytest.mark.parametrize("kind", ["full", "replan"])
def test_inspection_env_matches_simulator_reference(kind):
    """env_inspection menilai rute tiruan A (penuh, dan dipotong lalu dilanjutkan `after`) seperti
    simulator: waktu <= 10 %, cakupan panel <= 5 poin, jarak aman <= 0,05."""
    from dronelab_planner.rl.env_inspection import fly_inspection

    _, c = _rl_case("m5_inspeksi.json", "m5_inspeksi__gedung", kind)
    stored = json.loads((REPO / "backend" / "worlds" / "m5_inspeksi__gedung.json")
                        .read_text(encoding="utf-8"))
    mission = {k: v for k, v in stored["config"]["mission"].items() if k != "defects"}
    e = fly_inspection(mission, c["scripts"], cut_at_s=c.get("cut_at_s"), after=c.get("after"))
    s = c["sim"]
    assert abs(e["time_s"] - s["sim_seconds"]) <= 0.10 * s["sim_seconds"]
    assert abs(e["coverage_pct"] - 100.0 * s["panels"]["covered"] / s["panels"]["total"]) <= 5.0
    assert abs(e["safe_share"] - s["safe_share"]) <= 0.05
    if kind == "replan":
        cut = c["cut"]["progress"]["pos"]
        assert math.dist(e["cut_pos"], cut) < 1.0          # model di tempat yang sama saat dipotong


@needs_backend
@needs_rl_cases
def test_delivery_env_replan_matches_simulator_reference():
    """Replan M4 (dipotong 40 %, dilanjutkan `after`, dunia dari berkas kasus): waktu sampai drop
    terakhir dan tiap kaki <= 10 % dari simulator."""
    from dronelab_planner.rl.env_delivery import replan_times
    from dronelab_planner.rl.worlds import gateway_problem

    w, c = _rl_case("m4_replan.json", "m4_delivery__acak", "replan")
    prob, _ = gateway_problem("m4_delivery", w["world"]["variant"], stored=w["world"])
    e = replan_times(prob, c["scripts"], c["cut_at_s"], c["after"])
    s = c["sim"]
    assert e["delivered"] == s["delivered"] == 3
    assert abs(e["time_s"] - s["sim_seconds"]) <= 0.10 * s["sim_seconds"]
    for a, b in zip(e["legs"], s["legs"], strict=True):
        assert a["kind"] == b["kind"] and abs(a["dur_s"] - b["dur_s"]) <= 0.10 * b["dur_s"]


@needs_backend
@needs_rl_cases
def test_parity_tool_reads_rl_cases():
    sys.path.insert(0, str(REPO / "planning" / "experiments"))
    import rl_parity

    rows = rl_parity.rl_case_rows()
    assert len([r for r in rows if r["mission"] == "m5"]) == 12
    assert len([r for r in rows if r["mission"] == "m4"]) == 6
    assert all(r["pass"] for r in rows)
