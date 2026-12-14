"""Parameter simulator dari `backend/contracts/sim-params.json` (A15) dan cek kecocokan dengan
konstanta planner. Lingkungan latih RL wajib memakai angka yang sama dengan simulator (R2)."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

_DEFAULT = Path(__file__).resolve().parents[3] / "backend" / "contracts" / "sim-params.json"


def sim_params_path() -> Path:
    """Lokasi sim-params.json; bisa diganti dengan env `DRONELAB_SIM_PARAMS`."""
    return Path(os.environ.get("DRONELAB_SIM_PARAMS", str(_DEFAULT)))


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_sim_params() -> dict[str, Any]:
    """Isi sim-params.json (FileNotFoundError bila backend/ tidak ada)."""
    return _load(str(sim_params_path()))


def planner_constants() -> dict[str, float]:
    """Konstanta yang dipakai planner B dan lingkungan latih, dengan kunci jalur sim-params."""
    from dronelab_planner.core import simdose
    from dronelab_planner.core.load import LOAD, MAX_SPEED
    from dronelab_planner.core.metrics import MAX_CLIMB
    from dronelab_planner.core.padservice import M3_SCORE, PAD_SERVICE
    from dronelab_planner.core.planner import DEFAULT_COMMON
    from dronelab_planner.inspection.planner import INSPECT_DEFAULTS
    from dronelab_planner.integration.adapter import MAX_STATEMENTS

    f, lo, hi = simdose.SWATH
    return {
        "spray.swath_width.factor": f, "spray.swath_width.min": lo, "spray.swath_width.max": hi,
        "spray.fall_speed": simdose.FALL_SPEED,
        "spray.radius_extra_cells": simdose.SPRAY_RADIUS_CELLS,
        "battery_default.drain_idle": DEFAULT_COMMON["drain_idle"],
        "battery_default.drain_speed": DEFAULT_COMMON["drain_speed"],
        "battery_default.drain_kg": DEFAULT_COMMON["drain_kg"],
        "flight.max_alt": DEFAULT_COMMON["y_max"],
        "flight.max_speed": MAX_SPEED,
        "flight.max_climb": MAX_CLIMB,
        **{f"load.{k}": v for k, v in LOAD.items()},
        "dsl.max_statements": MAX_STATEMENTS,
        **{f"pad_service.{k}": v for k, v in PAD_SERVICE.items()},
        **{f"m3_score.{k}": v for k, v in M3_SCORE.items()},
        # M5 (v0.3): angka penilai yang dipakai planner inspeksi bila params.limits.inspect kosong;
        # safe_min/safe_max datang dari mission.safe, bukan bagian ini
        **{f"inspection.{k}": v for k, v in INSPECT_DEFAULTS.items() if not k.startswith("safe_")},
    }


def _get(d: dict[str, Any], dotted: str) -> Any:
    for k in dotted.split("."):
        d = d[k]
    return d


def mismatches(params: dict[str, Any] | None = None) -> list[str]:
    """Konstanta planner yang berbeda dari sim-params.json (kosong = cocok)."""
    params = params if params is not None else load_sim_params()
    out = []
    for key, mine in planner_constants().items():
        try:
            theirs = _get(params, key)
        except (KeyError, TypeError):
            out.append(f"{key}: tidak ada di sim-params.json")
            continue
        if abs(float(theirs) - float(mine)) > 1e-9:
            out.append(f"{key}: planner {mine}, sim-params {theirs}")
    return out
