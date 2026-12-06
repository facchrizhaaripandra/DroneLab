"""The simulator flies the example scripts headless (scripts/replay.mjs) and the backend scores
the same log: both must give the same score, point for point. Needs Node.js; skipped without."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.score_log import score_log

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")

CASES = [
    ("m4_delivery__kota", "m4_kota", None),
    ("m4_delivery__acak", "m4_acak", "3,45"),
    ("m3_agri__sawah", "m3_sawah", "2,90"),
    ("m3_agri__lahan", "m3_lahan", "4,200"),
]


@pytest.mark.skipif(NODE is None, reason="Node.js tidak ada")
@pytest.mark.parametrize(("world", "script", "wind"), CASES)
def test_backend_scores_a_headless_flight_like_the_simulator(tmp_path, world, script, wind):
    log_file = tmp_path / "log.json"
    cmd = [NODE, "scripts/replay.mjs", world, f"examples/scripts/{script}.dsl"]
    cmd += ["--log", str(log_file)] + (["--wind", wind] if wind else [])
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr or done.stdout
    out = score_log(json.loads(log_file.read_text(encoding="utf-8")))
    assert out["backend"]["breakdown"] == out["simulator"]["breakdown"]
    assert out["same"], (out["backend"]["score"], out["simulator"]["score"])
    assert out["reason"] == "completed"
