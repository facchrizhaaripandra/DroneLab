"""R10: jeda di H (isi air, ganti baterai < 60 %) dan skor efisiensi M3 baru di model B.
Aturan simulator: src/missions.js `_stepPad`, src/scoring.js `scoreM3` (Peran A 26707f2)."""
from __future__ import annotations

import pytest
from dronelab_planner.core.metrics import simulate
from dronelab_planner.core.padservice import (
    PAD_SERVICE,
    m3_battery_factor,
    m3_time_factor,
    pad_pause,
    refill_seconds,
)
from dronelab_planner.core.planner import DEFAULT_COMMON, make_wp


def test_refill_time_follows_the_missing_water():
    assert refill_seconds(200, 200) == pytest.approx(15)          # kosong -> penuh
    assert refill_seconds(100, 200) == pytest.approx(10)          # setengah
    assert refill_seconds(0.4, 200) == 0                          # <= 0,5 L: tidak ada jeda


def test_pause_is_the_longer_of_refill_and_battery_swap():
    assert pad_pause(200, 200, 59.9) == (pytest.approx(25), True)
    assert pad_pause(200, 200, 60.0) == (pytest.approx(15), False)  # 60 %: tidak diganti
    assert pad_pause(0, 200, 30) == (pytest.approx(25), True)
    assert pad_pause(0, 200, 90) == (0.0, False)


def test_m3_score_factors():
    assert m3_time_factor(360) == 1 and m3_time_factor(660) == 0
    assert m3_time_factor(510) == pytest.approx(0.5)
    assert m3_battery_factor(0) == 1 and m3_battery_factor(2) == 0.5 and m3_battery_factor(5) == 0


def _two_sorties(hover_s: float) -> list:
    """Dua sortie melayang, mendarat di H di antaranya (titik `refill`)."""
    return [make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 5, "hover", hover_s),
            make_wp(0, 0, 0, "refill"),
            make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 5, "hover", hover_s),
            make_wp(0, 0, 0, "land")]


def _params(**extra):
    return dict(DEFAULT_COMMON, payload_kg=0.0, tank_capacity=200.0, flow=10.0, **extra)


def test_model_swaps_the_battery_only_below_60_and_adds_the_pause():
    base = simulate(_params(), (0.0, 0.0), _two_sorties(200))      # lama: isi penuh seketika
    pad = simulate(_params(pad_service=dict(PAD_SERVICE)), (0.0, 0.0), _two_sorties(200))
    # melayang 200 s = 10 %: mendarat dengan ~89 % -> tidak diganti, tangki penuh -> tanpa jeda
    assert pad["battery_swaps"] == 0 and pad["pad_s"] == 0
    assert pad["final_battery"] < base["final_battery"]            # baterai terbawa ke sortie 2
    long = simulate(_params(pad_service=dict(PAD_SERVICE)), (0.0, 0.0), _two_sorties(900))
    # melayang 900 s = 45 %: mendarat < 60 % -> ganti 25 s, sortie 2 mulai dari 100 %
    assert long["battery_swaps"] == 1 and long["pad_s"] == pytest.approx(25)
    assert long["min_battery"] > 40
    no_pad = simulate(_params(), (0.0, 0.0), _two_sorties(900))
    assert long["total_time"] == pytest.approx(no_pad["total_time"] + 25)


def test_last_landing_adds_no_pause():
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 5, "hover", 900.0), make_wp(0, 0, 0, "refill")]
    sim = simulate(_params(pad_service=dict(PAD_SERVICE)), (0.0, 0.0), wps)
    assert sim["pad_s"] == 0 and sim["battery_swaps"] == 0


def test_battery_start_below_full():
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 0, 5, "hover", 200.0), make_wp(0, 0, 0, "land")]
    sim = simulate(_params(battery_start=20.0), (0.0, 0.0), wps)
    assert sim["min_battery"] < 10


def test_m3_adapter_sends_the_pad_rules():
    from dronelab_planner.integration.adapter import config_to_mission
    m = config_to_mission({"mission": {"field": {"min": [0, 0], "max": [10, 10], "cell": 2},
                                       "dose": {"capacity": 200}}})
    assert m["constraints"]["pad_service"] == PAD_SERVICE


def test_m3_score_estimate_follows_the_simulator_formula():
    from dronelab_planner.core.padservice import m3_score_estimate
    assert m3_score_estimate(100, 0, 300, 0, 0) == pytest.approx(100.0)
    # 90 % cakupan, 10 % terbuang, 510 s (faktor waktu 0,5), 1 ganti baterai (0,75), 1 tangki kosong
    eff = 0.5 * 0.5 + 0.5 * 0.75
    assert m3_score_estimate(90, 10, 510, 1, 1) == pytest.approx(
        40 * 0.9 + 20 * 0.9 + 20 * eff * 0.9 + 10 + 10 * 0.5)
