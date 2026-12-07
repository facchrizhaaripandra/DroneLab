"""Tes pendukung eksperimen Tahap 6: variasi seed, opsi ablasi, fungsi analisis."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import analyze  # noqa: E402
import run_coverage  # noqa: E402
from dronelab_planner.core.factory import PlannerFactory  # noqa: E402


def test_default_mission_unchanged_and_variasi_differs():
    base = run_coverage.make_mission("kecil", 0)
    assert base["area"] == {"min": [-30.0, -68.0], "max": [0.0, -40.0]}     # lahan contoh simulator
    assert run_coverage.make_mission("kecil", 0) == base                     # deterministik
    var = [run_coverage.make_mission("kecil", s, variasi=True)["area"] for s in range(4)]
    # tiap seed beda posisi
    assert len({str(a) for a in var}) == 4
    for a in var:
        w = a["max"][0] - a["min"][0]
        h = a["max"][1] - a["min"][1]
        assert (w, h) == (30.0, 28.0)                                         # ukuran tetap
        # jarak 30-60 m dari depot
        assert -60 - 28 <= a["min"][1] and a["max"][1] <= -30


def test_ablation_configs_run():
    mission = run_coverage.make_mission("kecil", 0)
    for name in ("sudut_saja", "tinggi_saja"):
        planner, problem = PlannerFactory.from_mission(mission, run_coverage.METHOD_CONFIG[name])
        plan = planner.solve(problem)
        assert plan.metrics["feasible"]
    cfg = run_coverage.METHOD_CONFIG
    only_height = PlannerFactory.from_mission(mission, cfg["tinggi_saja"])[0].solve(
        PlannerFactory.from_mission(mission)[1])
    assert only_height.metadata["angle_deg"] == 0.0
    only_angle = PlannerFactory.from_mission(mission, cfg["sudut_saja"])[0].solve(
        PlannerFactory.from_mission(mission)[1])
    # ketinggian tetap bawaan
    assert only_angle.metadata["altitude"] == 4.0


def test_analysis_helpers():
    assert analyze.mean_std([2.0, 4.0]) == (3.0, pytest.approx(2 ** 0.5))
    assert analyze.mean_std([5.0]) == (5.0, 0.0)
    rows = [{"size": "kecil", "seed": s, "method": m, "energy": e, "feasible": True}
            for s, (b, u) in enumerate([(100.0, 50.0), (200.0, 120.0)])
            for m, e in (("lawnmower", b), ("boustrophedon", u))]
    gain = analyze.paired_gain(rows, "lawnmower", "boustrophedon", "energy")
    assert gain["kecil"][0] == pytest.approx((50.0 + 40.0) / 2)
    assert analyze.wins(rows, "lawnmower", "boustrophedon", "energy")["kecil"] == "2/2"


# ---- R9: rl_compare (tanpa Node; data replay tiruan) ----------------------------
def _fake_run(planner: str, score: int, coverage: float | None) -> dict:
    part = {"parse_ok": True, "ok": True, "errors": [], "score": score, "grade": "gold",
            "battery_end": 85, "collisions": 0, "script_state": "running",
            "mission_completed": True, "sim_seconds": 50.0,
            "breakdown": [{"name": "Kepatuhan zona", "note": "0.0 s di zona terlarang"},
                          {"name": "Ketepatan", "note": "jatuh 0.4 m dari pusat zona"}]}
    combined = None if coverage is None else {
        "coverage": coverage, "waste": 0.1, "envelope": 1.0, "nospray_l": 0.0, "empties": 0,
        "sim_seconds": 120.0}
    version = "rl_x-v1-s0" if planner == "rl" else None
    return {"meta": {"planner": planner, "model_version": version},
            "stats": {"length_m": 400.0, "est_time_s": 110.0, "est_energy": 12.0,
                      "coverage_pct": 100.0},
            "replay": {"parts": [part], "combined": combined}}


def test_rl_compare_summarizes_official_scores():
    import rl_compare

    m3 = {p: rl_compare.aggregate([rl_compare.official(_fake_run(p, s, c))] * 3)
          for p, s, c in (("classical", 97, 0.985), ("rl", 96, 0.971))}
    m4 = {p: rl_compare.aggregate([rl_compare.official(_fake_run(p, 100, None))])
          for p in ("classical", "rl")}
    assert m3["rl"]["identical"] and m3["rl"]["all_completed"]
    assert m4["rl"]["nofly_s"] == (0.0, 0.0)
    summary = {"m3_agri/lahan": m3, "m4_delivery/kota": m4}
    text = rl_compare.table(summary)
    assert "98.5%" in text and "rl `rl_x-v1-s0`" in text and "noFly 0.0 s" in text
    lines = rl_compare.verdict(summary)
    assert "-1.0 (RL lebih buruk), cakupan -1.4 poin" in lines[0] and "(sama)" in lines[1]
    # rl yang jatuh ke klasik ditandai, bukan dilaporkan sebagai RL
    fb = rl_compare.aggregate([rl_compare.official(_fake_run("classical", 97, 0.985))])
    assert "fallback classical" in rl_compare.table({"w": {"rl": fb}})
