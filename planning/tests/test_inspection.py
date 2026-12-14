"""Planner klasik M5 (kontrak v0.3 bagian 1): titik foto, graf transit, urutan, skrip."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from dronelab_planner.inspection.planner import (
    InspectConfig,
    View,
    bearing,
    box_dist,
    count_statements,
    make_views,
    order_tour,
    plan_inspection,
    split_blocks,
)
from dronelab_planner.integration.obstacles import Obstacles, world_boxes

REPO = Path(__file__).resolve().parents[2]
WORLDS = REPO / "backend" / "worlds"
needs_worlds = pytest.mark.skipif(not (WORLDS / "m5_inspeksi__gedung.json").is_file(),
                                  reason="backend/worlds tidak ada")
needs_sim = pytest.mark.skipif(shutil.which("node") is None
                               or not (REPO / "src" / "headless.js").is_file(),
                               reason="butuh node dan src/headless.js")
BOX = {"structure": {"x": 0.0, "z": -30.0, "w": 16.0, "d": 12.0, "y0": 0.0, "y1": 20.0},
       "safe": {"min": 3, "max": 8}}


def _world(variant: str) -> dict[str, Any]:
    return json.loads((WORLDS / f"m5_inspeksi__{variant}.json").read_text(encoding="utf-8"))


def _mission(variant: str) -> dict[str, Any]:
    m = _world(variant)["config"]["mission"]
    return {k: v for k, v in m.items() if k != "defects"}


def _panel(pid: int, face: str, nx: float, nz: float, x: float, y: float, z: float
           ) -> dict[str, Any]:
    return {"id": pid, "face": face, "nx": nx, "nz": nz, "x": x, "y": y, "z": z}


def test_bearing_matches_simulator_yaw():
    # yaw 0 = -Z, searah jarum jam (forward = (sin yaw, -cos yaw))
    assert bearing(0, 0, 0, -1) == pytest.approx(0.0)
    assert bearing(0, 0, 1, 0) == pytest.approx(90.0)
    assert bearing(0, 0, 0, 1) == pytest.approx(180.0)
    assert bearing(0, 0, -1, 0) == pytest.approx(270.0)


def test_box_distance_like_scorer():
    s = BOX["structure"]
    assert box_dist(s, (0, 10, -30)) == 0.0
    assert box_dist(s, (8 + 4, 10, -30)) == pytest.approx(4.0)
    assert box_dist(s, (8 + 3, 25, -30)) == pytest.approx(math.hypot(3, 5))


def test_views_face_the_panel_and_sit_in_safe_band():
    m = {**BOX, "panels": [_panel(1, "N", 0, -1, 0, 5, -36.1), _panel(2, "E", 1, 0, 8.1, 15, -30),
                           _panel(3, "S", 0, 1, 0, -1.0, -23.9)]}
    v1, v2, v3 = make_views(m, InspectConfig())
    assert v1.pos == pytest.approx((0, 5, -40.1)) and v1.yaw == pytest.approx(180.0)
    assert v2.pos == pytest.approx((12.1, 15, -30)) and v2.yaw == pytest.approx(270.0)
    assert v1.tilt == 0 and v2.tilt == 0
    # panel di bawah photo_floor: difoto dari atas dengan kamera miring ke bawah
    assert v3.pos[1] == pytest.approx(2.0) and v3.tilt == -37
    for v in (v1, v2, v3):
        assert 3 <= box_dist(BOX["structure"], v.pos) <= 8


def test_order_tour_finds_line_order():
    xs = [5.0, 1.0, 3.0, 2.0, 4.0]
    n = len(xs)
    pts = [*xs, 0.0, 6.0]                    # start 0, end 6
    c = [[abs(a - b) for b in pts] for a in pts]
    import numpy as np
    order = order_tour(np.array(c), n, n + 1, list(range(n)))
    assert [xs[k] for k in order] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_split_blocks_keeps_panel_blocks_whole():
    block = ["goto(1, 2, 3);", "look(0);", "hover(1);", "photo();",
             'if (detect("defect")) { mark(); }']
    assert count_statements(block) == 6
    parts = split_blocks([["takeoff(3);"]] + [list(block) for _ in range(25)], ["speed(5);"])
    assert all(count_statements(p.split("\n")) <= 60 for p in parts)
    assert sum(p.count("photo();") for p in parts) == 25
    assert all(p.startswith("speed(5);") for p in parts[1:])


def test_plan_on_open_box_visits_every_panel_in_band():
    panels = []
    for i, (face, nx, nz, x, z) in enumerate([("N", 0, -1, 0, -36.1), ("S", 0, 1, 0, -23.9),
                                              ("E", 1, 0, 8.1, -30), ("W", -1, 0, -8.1, -30)]):
        for j, y in enumerate((5.0, 15.0)):
            panels.append(_panel(2 * i + j + 1, face, nx, nz, x, y, z))
    plan = plan_inspection({**BOX, "panels": panels}, Obstacles([]))
    assert sorted(plan.order) == list(range(1, 9)) and not plan.skipped
    text = "\n".join(plan.scripts)
    assert text.count("photo();") == 8 and text.startswith("takeoff(")
    assert text.rstrip().endswith("land();")
    # semua goto di luar 3 m dari struktur (tidak ada jalan pintas menembus kotak)
    for x, z, y in re.findall(r"goto\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)", text):
        assert box_dist(BOX["structure"], (float(x), float(y), float(z))) >= 3 - 1e-6


@needs_worlds
def test_bridge_end_panel_view_is_raised_above_abutment():
    cfg_world = _world("jembatan")["config"]
    boxes, _ = world_boxes(cfg_world)
    views = {v.panel: v for v in make_views(_mission("jembatan"), InspectConfig(), None,
                                             Obstacles(boxes))}
    assert views[13].pos[1] > 4.5 and views[14].pos[1] > 4.5       # kepala jembatan s.d. 3,2 m
    assert views[1].pos[1] == pytest.approx(2.0)


@needs_worlds
@pytest.mark.parametrize("variant", ["gedung", "jembatan"])
def test_plan_reaches_every_panel_on_scene_worlds(variant):
    cfg_world = _world(variant)["config"]
    boxes, warnings = world_boxes(cfg_world)
    assert not warnings
    m = _mission(variant)
    plan = plan_inspection(m, Obstacles(boxes))
    assert not plan.skipped and sorted(plan.order) == sorted(p["id"] for p in m["panels"])
    assert not [w for w in plan.warnings if "arah hadap" in w]


@needs_worlds
@needs_sim
def test_simulator_scores_plan_on_bridge():
    """Rencana jembatan-acak diterbangkan simulator headless: semua panel dan cacat, 0 tabrakan,
    0 tanda salah, jarak aman >= 80 % (ukuran berhasil surat A)."""
    cfg_world = _world("jembatan-acak")["config"]
    boxes, _ = world_boxes(cfg_world)
    plan = plan_inspection(_mission("jembatan-acak"), Obstacles(boxes))
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        files = []
        for i, sc in enumerate(plan.scripts):
            f = Path(d) / f"b{i}.dsl"
            f.write_text(sc, encoding="utf-8")
            files.append(str(f))
        out = subprocess.run(["node", str(REPO / "planning" / "experiments" / "replay_parts.mjs"),
                              "m5_inspeksi__jembatan-acak", *files], capture_output=True,
                             text=True, encoding="utf-8", cwd=REPO, check=True).stdout
    c = json.loads(out)["combined"]
    assert c["panels"]["covered"] == c["panels"]["total"]
    assert c["defects"]["found"] == c["defects"]["total"]
    assert c["collisions"] == 0 and c["wrong_marks"] == 0 and c["safe_share"] >= 0.8
    assert abs(plan.est_time_s - c["sim_seconds"]) <= 0.1 * c["sim_seconds"]


def test_view_dataclass_is_frozen():
    v = View(1, "N", (0.0, -1.0), (0.0, 5.0, -40.0), 180.0, 0)
    with pytest.raises(AttributeError):
        v.panel = 2  # type: ignore[misc]
