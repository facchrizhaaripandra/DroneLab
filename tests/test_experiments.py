"""Tes pendukung eksperimen Tahap 6: variasi seed, opsi ablasi, fungsi analisis."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import analyze  # noqa: E402
import run_coverage  # noqa: E402
from core.factory import PlannerFactory  # noqa: E402


def test_default_mission_unchanged_and_variasi_differs():
    base = run_coverage.make_mission("kecil", 0)
    assert base["area"] == {"min": [-30.0, -68.0], "max": [0.0, -40.0]}     # lahan contoh simulator
    assert run_coverage.make_mission("kecil", 0) == base                     # deterministik
    var = [run_coverage.make_mission("kecil", s, variasi=True)["area"] for s in range(4)]
    assert len({str(a) for a in var}) == 4                                    # tiap seed beda posisi
    for a in var:
        w = a["max"][0] - a["min"][0]
        h = a["max"][1] - a["min"][1]
        assert (w, h) == (30.0, 28.0)                                         # ukuran tetap
        assert -60 - 28 <= a["min"][1] and a["max"][1] <= -30                 # jarak 30-60 m dari depot


def test_ablation_configs_run():
    mission = run_coverage.make_mission("kecil", 0)
    for name in ("sudut_saja", "tinggi_saja"):
        planner, problem = PlannerFactory.from_mission(mission, run_coverage.METHOD_CONFIG[name])
        plan = planner.solve(problem)
        assert plan.metrics["feasible"]
    only_height = PlannerFactory.from_mission(mission, run_coverage.METHOD_CONFIG["tinggi_saja"])[0].solve(
        PlannerFactory.from_mission(mission)[1])
    assert only_height.metadata["angle_deg"] == 0.0
    only_angle = PlannerFactory.from_mission(mission, run_coverage.METHOD_CONFIG["sudut_saja"])[0].solve(
        PlannerFactory.from_mission(mission)[1])
    assert only_angle.metadata["altitude"] == 4.0                             # ketinggian tetap bawaan


def test_analysis_helpers():
    assert analyze.mean_std([2.0, 4.0]) == (3.0, pytest.approx(2 ** 0.5))
    assert analyze.mean_std([5.0]) == (5.0, 0.0)
    rows = [{"size": "kecil", "seed": s, "method": m, "energy": e, "feasible": True}
            for s, (b, u) in enumerate([(100.0, 50.0), (200.0, 120.0)])
            for m, e in (("lawnmower", b), ("boustrophedon", u))]
    gain = analyze.paired_gain(rows, "lawnmower", "boustrophedon", "energy")
    assert gain["kecil"][0] == pytest.approx((50.0 + 40.0) / 2)
    assert analyze.wins(rows, "lawnmower", "boustrophedon", "energy")["kecil"] == "2/2"
