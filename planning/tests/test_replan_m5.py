"""Replan M5 (kontrak v0.3 bagian 3): `/plan m5_inspeksi` dengan `params.progress`."""
from __future__ import annotations

import copy
import json
import math
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from dronelab_planner.inspection.planner import box_dist
from dronelab_planner.integration.contract import PlanError, plan_gateway
from tests.test_contract import REPO, _m5_body, needs_backend
from tests.test_inspection import needs_sim

CASES = REPO / "backend" / "contracts" / "rl-cases" / "m5_inspeksi.json"
pytestmark = [needs_backend, pytest.mark.skipif(not CASES.is_file(),
                                                reason="rl-cases/m5_inspeksi.json tidak ada")]


def _case(variant: str, kind: str = "replan") -> dict[str, Any]:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    w = next(x for x in data["worlds"] if x["world"] == f"m5_inspeksi__{variant}")
    return next(c for c in w["cases"] if c["kind"] == kind)


def _progress(variant: str = "gedung") -> dict[str, Any]:
    """`cut.progress` simulator (detektor oracle) dari kasus acuan A, replan di 40 %."""
    return copy.deepcopy(_case(variant)["cut"]["progress"])


def _goto(line: str) -> tuple[float, float, float]:
    x, z, y = (float(v) for v in line[line.index("(") + 1:line.index(")")].split(","))
    return x, y, z


def test_replan_skips_done_panels_and_exits_the_facade_first():
    prog = _progress()
    body = _m5_body("gedung", progress=prog)
    out = plan_gateway(body)
    assert out["meta"]["method"] == "replan"
    panels = {w["params"]["panel"] for w in out["waypoints"] if "panel" in w["params"]}
    assert panels and not panels & set(prog["panels_done"])
    n = len(body["world"]["mission"]["panels"])
    assert panels | set(prog["panels_done"]) == set(range(1, n + 1))
    assert out["stats"]["coverage_pct"] == 100.0
    lines = out["scripts"][0].split("\n")
    assert not lines[0].startswith("takeoff(")                # drone sudah terbang
    first = _goto(next(ln for ln in lines if ln.startswith("goto(")))
    pos = prog["pos"]
    s = body["world"]["mission"]["structure"]
    h = math.hypot(first[0] - pos[0], first[2] - pos[2])
    assert h > 4.2 and first[1] == pytest.approx(pos[1], abs=0.01)   # keluar mendatar > 3 m
    assert box_dist(s, first) > box_dist(s, pos)                      # menjauhi fasad
    joined = "\n".join(out["scripts"])
    assert joined.rstrip().endswith("land();")
    for part in out["scripts"]:
        assert sum(1 + ln.count("{") for ln in part.split("\n")) <= 60
    assert not [w for w in out["warnings"] if "arah hadap" in w]
    assert any("Rute ulang dimulai dari posisi drone" in w for w in out["warnings"])


def test_replan_reshoots_unmarked_or_doubtful_detections():
    prog = _progress()
    assert len(prog["detections"]) >= 2
    prog["detections"][0]["marked"] = False
    prog["detections"][1]["conf"] = 0.3
    out = plan_gateway(_m5_body("gedung", progress=prog))
    shots = [w for w in out["waypoints"] if "detection" in w["params"]]
    assert sorted(w["params"]["detection"] for w in shots) == [0, 1]
    for w in shots:                                   # 4 m dari letak deteksi (kontrak)
        d = prog["detections"][w["params"]["detection"]]["world_pos"]
        assert math.hypot(w["x"] - d[0], w["z"] - d[2]) == pytest.approx(4.0, abs=0.6)
    assert any("tembakan dekat" in w for w in out["warnings"])


def test_replan_low_battery_drops_panels_before_detections():
    prog = _progress()
    prog["detections"][0]["marked"] = False
    prog["battery"] = 12
    out = plan_gateway(_m5_body("gedung", progress=prog))
    assert any("baterai tidak cukup" in w for w in out["warnings"])
    assert any("detection" in w["params"] for w in out["waypoints"])  # deteksi dipertahankan
    assert out["stats"]["coverage_pct"] < 100.0
    assert out["stats"]["est_energy"] <= 12 - 5 + 0.5
    prog["battery"] = 1
    out = plan_gateway(_m5_body("gedung", progress=prog))
    assert out["waypoints"] == [] and "\n".join(out["scripts"]).rstrip().endswith("land();")
    assert any("pulang ke H saja" in w for w in out["warnings"])


def test_replan_nothing_left_on_the_pad_is_empty():
    body = _m5_body("gedung")
    n = len(body["world"]["mission"]["panels"])
    out = plan_gateway(_m5_body("gedung", progress={
        "part_done": 1, "elapsed_s": 300.0, "battery": 50, "pos": [0.5, 0.0, 0.3],
        "panels_done": list(range(1, n + 1)), "detections": []}))
    assert out["scripts"] == [] and out["script"] is None
    assert any("tidak ada yang diterbangkan" in w for w in out["warnings"])
    assert not any("Rute ulang dimulai dari posisi drone" in w for w in out["warnings"])


def test_replan_from_the_ground_takes_off_in_place():
    out = plan_gateway(_m5_body("gedung", progress={
        "part_done": 1, "elapsed_s": 30.0, "battery": 90, "pos": [5.0, 0.0, 4.0],
        "panels_done": [], "detections": []}))
    assert out["scripts"][0].startswith("takeoff(")
    assert out["stats"]["coverage_pct"] == 100.0


@pytest.mark.parametrize(("progress", "where"), [
    ({"pos": [1, 2]}, "pos"),
    ({"pos": [0, 5, 0], "panels_done": "semua"}, "panels_done"),
    ({"pos": [0, 5, 0], "detections": [{"conf": 0.4}]}, "world_pos"),
    ({"pos": [0, 5, 0], "battery": -3}, "battery"),
])
def test_replan_bad_progress_is_400(progress, where):
    with pytest.raises(PlanError) as e:
        plan_gateway(_m5_body("gedung", progress=progress))
    assert e.value.status == 400 and where in e.value.message


@needs_sim
def test_simulator_flies_replan_after_cut():
    """Rute tiruan A gedung-acak dipotong di 40 % (detik dan progress dari kasus acuan), lalu
    replan B diterbangkan di run yang sama: semua panel dan cacat, 0 tabrakan, 0 tanda salah."""
    case = _case("gedung-acak")
    out = plan_gateway(_m5_body("gedung-acak", progress=case["cut"]["progress"]))
    with tempfile.TemporaryDirectory() as d:
        files, after = [], []
        for name, scripts, acc in (("a", case["scripts"], files), ("b", out["scripts"], after)):
            for i, sc in enumerate(scripts):
                f = Path(d) / f"{name}{i}.dsl"
                f.write_text(sc, encoding="utf-8")
                acc.append(str(f))
        res = subprocess.run(
            ["node", str(REPO / "planning" / "experiments" / "replay_parts.mjs"),
             "m5_inspeksi__gedung-acak", *files, "--oracle", "--cut", f"{case['cut_at_s']:g}",
             "--after", ",".join(after)],
            capture_output=True, text=True, encoding="utf-8", cwd=REPO, check=True).stdout
    c = json.loads(res)["combined"]
    assert c["cut"]["progress"] == case["cut"]["progress"]
    assert c["panels"]["covered"] == c["panels"]["total"]
    assert c["defects"]["found"] == c["defects"]["total"]
    assert c["collisions"] == 0 and c["wrong_marks"] == 0 and c["mission_completed"]
    assert c["score"] >= case["sim"]["score"]
