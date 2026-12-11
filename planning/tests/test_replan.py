"""R10 tahap 2: `params.progress` (peta dosis nyata) -> rencana tambalan sel kurang dosis.
Angka resmi: experiments/replan_loop.py (butuh node)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from dronelab_planner.core.planner import Problem
from dronelab_planner.coverage.patch import patch_lanes, plan_patch, under_cells
from dronelab_planner.integration.contract import PlanError, plan_gateway
from dronelab_planner.integration.picks import field_candidates

REPO = Path(__file__).resolve().parents[2]
WORLDS = REPO / "backend" / "worlds"
needs_worlds = pytest.mark.skipif(not (WORLDS / "m3_agri__sawah.json").is_file(),
                                  reason="backend/worlds belum ada")
LIMITS = {"near_alt": 3, "max_speed": 8, "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
          "swath_width": {"factor": 0.8, "min": 2, "max": 7}, "max_statements": 60}

FIELD = Problem.from_dict({"scenario": "spray", "area": {"min": [0, 0], "max": [20, 12]},
                           "constraints": {"cell": 2, "spray_model": "sim", "speed": 3.5},
                           "zones": {"no_spray": [{"min": [16, 0], "max": [20, 4]}]}})


def good_dose(problem: Problem) -> np.ndarray:
    p = problem.params()
    return np.full((10, 6), 0.8 * p["cell"] ** 2)          # di tengah [lo, hi] (0,4-1,2 L/m2)


def test_under_cells_ignore_nospray_and_good_cells():
    dose = good_dose(FIELD)
    dose[0:3, 2] = 0.0                                   # tiga sel kurang di baris z = 5
    dose[9, 0] = 0.0                                     # sel noSpray: bukan target
    under = under_cells(FIELD, dose)
    assert under.sum() == 3 and under[0:3, 2].all()


def test_patch_lanes_cover_only_the_under_cells():
    dose = good_dose(FIELD)
    dose[1:4, 4] = 0.0                                   # x 2..8, z 8..10
    lanes = patch_lanes(FIELD, under_cells(FIELD, dose), 0.0, 4.0)
    assert len(lanes) == 1 and len(lanes[0]) == 1
    (a, b), = lanes[0]
    assert a == (2.0, 9.0) and b == (8.0, 9.0)           # tepi sel, tengah baris z = 9
    vert = patch_lanes(FIELD, under_cells(FIELD, dose), 90.0, 4.0)
    assert all(seg[0][0] == seg[1][0] for lane in vert for seg in lane)


def test_patch_plan_none_when_nothing_is_missing_and_better_when_something_is():
    plan, info = plan_patch(FIELD, good_dose(FIELD))
    assert plan is None and info["under"] == 0 and info["coverage_after"] == 100.0
    dose = good_dose(FIELD)
    dose[0:8, 3] = 0.1
    plan, info = plan_patch(FIELD, dose)
    assert plan is not None and plan.metadata["method"] == "patch"
    assert info["coverage_now"] < info["coverage_after"]
    assert info["coverage_after"] >= 95.0


# ---- lewat /plan -----------------------------------------------------------------------------
def sawah() -> dict:
    stored = json.loads((WORLDS / "m3_agri__sawah.json").read_text(encoding="utf-8"))
    return field_candidates(stored)[0]


def body(world: dict, **params) -> dict:
    return {"scenario": "m3_agri", "world": world["config"], "goal": {},
            "params": {"limits": {**LIMITS, "bounds": world.get("limits")}, **params}}


def grid_of(world: dict, value: float | list[float]) -> dict:
    f = world["config"]["mission"]["field"]
    cols = round((f["max"][0] - f["min"][0]) / f["cell"])
    rows = round((f["max"][1] - f["min"][1]) / f["cell"])
    values = value if isinstance(value, list) else [value] * (cols * rows)
    return {"part_done": 1, "dose_grid": {"cell": f["cell"], "origin": list(f["min"]),
                                          "cols": cols, "rows": rows, "values": values}}


@needs_worlds
def test_progress_with_all_cells_dosed_returns_nothing_to_fly():
    w = sawah()
    reply = plan_gateway(body(w, progress=grid_of(w, 0.8 * 4)))
    assert reply["scripts"] == [] and reply["waypoints"] == []
    assert any("tidak ada sel kurang dosis" in x for x in reply["warnings"])


@needs_worlds
def test_progress_with_a_missed_strip_plans_a_short_patch():
    w = sawah()
    full = plan_gateway(body(w))
    g = grid_of(w, 0.8 * 4)
    rows = g["dose_grid"]["rows"]
    for i in range(g["dose_grid"]["cols"]):               # satu baris z terlewat
        g["dose_grid"]["values"][i * rows + 5] = 0.0
    reply = plan_gateway(body(w, progress=g))
    note = [x for x in reply["warnings"] if x.startswith("Replan dari keadaan nyata")]
    assert note and "sel kurang dosis" in note[0]
    assert reply["meta"]["method"] == "patch" and reply["scripts"]
    assert reply["stats"]["length_m"] < 0.6 * full["stats"]["length_m"]
    # dosis lama + tambalan (model B); tetangga yang sudah cukup bisa sedikit berlebih
    now = float(note[0].split("cakupan sekarang ")[1].split("%")[0])
    assert reply["stats"]["coverage_pct"] >= max(97.0, now + 3.0)


@needs_worlds
@pytest.mark.parametrize("bad", [
    {"dose_grid": {"cell": 2, "origin": [0, 0], "cols": 1, "rows": 1, "values": [0]}},
    "x", {"dose_grid": None}])
def test_progress_that_does_not_match_the_field_is_bad_request(bad):
    with pytest.raises(PlanError) as exc:
        plan_gateway(body(sawah(), progress=bad))
    assert exc.value.status == 400


@needs_worlds
def test_progress_values_must_be_non_negative_numbers():
    w = sawah()
    g = grid_of(w, 0.0)
    g["dose_grid"]["values"][0] = -1
    with pytest.raises(PlanError):
        plan_gateway(body(w, progress=g))
