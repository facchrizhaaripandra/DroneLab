"""Tahap 4: model dosis simulator (core/simdose.py), mode "sim" sapuan, angin (params.wind),
pemendekan ancang-ancang, zona rintangan, dan pengecekan replay B8/B9 dengan kode simulator."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from dronelab_planner.core.geometry import Rect
from dronelab_planner.core.planner import make_wp
from dronelab_planner.core.simdose import (
    DoseGrid,
    disk_radius,
    segment_time,
    simulate_dose,
    wind_drift,
)
from dronelab_planner.coverage.sweep import _trim_zone_ends
from dronelab_planner.integration.contract import PlanError, plan_gateway
from dronelab_planner.integration.obstacles import Box, Obstacles, shorten_leads

from tests.test_contract import REPO, gateway_body, needs_backend

PARAMS = {"cell": 2.0, "flow": 10.0, "tank_capacity": 200.0, "speed": 3.5,
          "dose_lo": 0.6, "dose_hi": 1.6}
AREA = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)]


def test_wind_drift_follows_simulator_convention():
    # arah = ke mana angin bertiup; x += sin(dir), z -= cos(dir); waktu jatuh = tinggi / 4 m/s
    assert wind_drift({"speed": 2.0, "dir": 90}, 4.0) == pytest.approx((2.0, 0.0), abs=1e-9)
    assert wind_drift({"speed": 2.0, "dir": 0}, 8.0) == pytest.approx((0.0, -4.0), abs=1e-9)
    assert wind_drift(None, 4.0) == (0.0, 0.0)
    assert wind_drift({"speed": 0}, 4.0) == (0.0, 0.0)


def test_lane_time_matches_replay_trace():
    # lajur 16 m pada speed(3.5) memakan 5,1 s di jejak replay simulator
    assert segment_time(16.0, 3.5) == pytest.approx(5.1, abs=0.2)
    assert segment_time(16.0, 3.5) > 16.0 / 3.5                 # mulai 1,5 m/s dan mengerem


def test_dose_grid_conserves_liters_and_skips_no_spray():
    grid = DoseGrid(AREA, 2.0, [Rect(0.0, 0.0, 6.0, 6.0)], 0.6, 1.6)
    xs = np.array([1.0, 10.0, 25.0])                            # di zona, di tengah, di luar
    zs = np.array([1.0, 10.0, 10.0])
    grid.deposit(xs, zs, np.array([1.0, 1.0, 1.0]), disk_radius(4.0, 2.0))
    assert grid.total == pytest.approx(3.0)
    assert grid.dose.sum() + grid.outside + grid.nospray_dose == pytest.approx(3.0)
    assert grid.nospray_dose > 0 and grid.outside > 0
    s = grid.summary()
    assert s["sprayed_nospray_cells"] > 0                      # sel zona yang kena dihitung
    assert grid.dose[grid.nospray].sum() == 0                  # tetapi bukan dosis target
    assert 0 < s["sprayed"] < 100


def _lane(x: float, wind: dict | None = None) -> dict:
    wps = [make_wp(x, -12.0, 4.0, "takeoff"), make_wp(x, 0.0, 4.0, "goto"),
           make_wp(x, 0.0, 4.0, "spray", "on"), make_wp(x, 20.0, 4.0, "goto"),
           make_wp(x, 20.0, 4.0, "spray", "off"), make_wp(x, 20.0, 0.0, "land")]
    return simulate_dose(AREA, [], PARAMS, wps, wind)


def test_wind_moves_where_the_spray_lands():
    calm = _lane(10.0)
    assert 20.0 / 3.5 < calm["spray_time"] < 7.0 and calm["empties"] == 0
    # angin 2 m/s ke +x pada 4 m: jatuh 2 m ke kanan. Lajur di tepi kanan (x 19) lebih banyak
    # terbuang ke luar lahan saat angin daripada saat tenang
    edge_calm, edge_wind = _lane(19.0), _lane(19.0, {"speed": 2.0, "dir": 90})
    assert edge_wind["waste"] > edge_calm["waste"]
    # lajur digeser melawan angin (x 17) kembali seperti lajur tanpa angin di x 19
    back = _lane(17.0, {"speed": 2.0, "dir": 90})
    assert back["coverage"] == pytest.approx(edge_calm["coverage"], abs=1e-6)


def test_tank_runs_dry_on_long_spray():
    wps = [make_wp(0.0, 0.0, 4.0, "takeoff"), make_wp(0.0, 0.0, 4.0, "spray", "on"),
           make_wp(0.0, 100.0, 4.0, "goto"), make_wp(0.0, 100.0, 4.0, "spray", "off")]
    out = simulate_dose([(0, 0), (4, 0), (4, 100), (0, 100)], [], PARAMS, wps)
    assert out["empties"] == 1                                  # 200 L / 10 L/s = 20 s < 28 s


def test_lane_end_trimmed_only_at_no_spray_edge():
    zone = [Rect(0.0, 10.0, 4.0, 14.0)]
    p, q = _trim_zone_ends((2.0, 0.0), (2.0, 10.0), zone)       # berhenti di tepi zona
    assert p == (2.0, 0.0) and q == pytest.approx((2.0, 9.65))
    p, q = _trim_zone_ends((8.0, 0.0), (8.0, 10.0), zone)       # tidak menyentuh zona
    assert (p, q) == ((8.0, 0.0), (8.0, 10.0))
    assert _trim_zone_ends((2.0, 9.8), (2.0, 10.0), zone) == (None, None)


def test_lead_is_shortened_when_its_leg_hits_a_box():
    # kotak di z -14..-11 (+ jarak aman): ancang-ancang 12 m terhalang, 8 m bebas
    obs = Obstacles([Box(-2.0, -14.0, 2.0, -11.0, 0.0, 10.0)])
    wps = [make_wp(0.0, -20.0, 4.0, "takeoff"), dict(make_wp(0.0, -12.0, 4.0, "goto"), lead=12.0),
           make_wp(0.0, 0.0, 4.0, "goto"), make_wp(0.0, 0.0, 4.0, "spray", "on")]
    new, changed = shorten_leads(wps, obs)
    assert changed == 1
    lead = next(w for w in new if "lead" in w)
    assert lead["lead"] == 8.0 and lead["z"] == pytest.approx(-8.0)
    # di luar batas peta: dibuang
    new, changed = shorten_leads(wps, Obstacles([]), inside=lambda x, z: False)
    assert changed == 1 and not any("lead" in w for w in new)


def test_obstacle_zones_include_safety_margin():
    obs = Obstacles([Box(10.0, 10.0, 12.0, 12.0, 0.0, 6.0), Box(50.0, 50.0, 52.0, 52.0, 0.0, 6.0)])
    zones = obs.zones_near(0.0, 0.0, 20.0, 20.0)
    assert len(zones) == 1
    z = zones[0]
    assert z["min"][0] < 10.0 and z["max"][0] > 12.0 and z["top"] >= 6.0


@needs_backend
def test_params_wind_is_validated():
    body = gateway_body("m3_agri", "lahan", wind={"speed": "kencang"})
    with pytest.raises(PlanError) as err:
        plan_gateway(body)
    assert err.value.status == 400


@needs_backend
@pytest.mark.parametrize("variant", ["sawah", "lahan"])
def test_spray_plans_reach_full_model_coverage_with_and_without_wind(variant):
    calm = plan_gateway(gateway_body("m3_agri", variant))
    assert calm["stats"]["coverage_pct"] >= 95                  # model simulator (perkiraan B)
    windy = plan_gateway(gateway_body("m3_agri", variant, wind={"speed": 1.5, "dir": 40}))
    assert windy["stats"]["coverage_pct"] >= 95


REPLAY = REPO / "planning" / "experiments" / "replay_parts.mjs"
needs_sim = pytest.mark.skipif(shutil.which("node") is None
                               or not (REPO / "src" / "dsl.js").is_file(),
                               reason="butuh Node.js dan src/ simulator")


@needs_backend
@needs_sim
def test_delivery_script_passes_simulator_parse_and_scores(tmp_path: Path):
    reply = plan_gateway(gateway_body("m4_delivery", "acak"))
    files = []
    for i, part in enumerate(reply["scripts"]):
        f = tmp_path / f"bagian{i + 1}.dsl"
        f.write_text(part + "\n", encoding="utf-8")
        files.append(str(f))
    proc = subprocess.run(["node", str(REPLAY), "m4_delivery__acak", *files], cwd=REPO,
                          capture_output=True, text=True, check=False, timeout=300)
    assert proc.returncode == 0, proc.stderr[-500:]
    out = json.loads(proc.stdout)
    for part in out["parts"]:
        assert part["parse_ok"] and part["statements"] <= 60
        assert part["collisions"] == 0 and part["script_state"] != "error"
    last = out["parts"][-1]
    assert last["mission_completed"] and last["grade"] in ("silver", "gold")
    assert "pickup" in last["events"] and "drop" in last["events"]
