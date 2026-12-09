import pytest
from dronelab_planner.core.metrics import (
    GOTO_OVERHEAD_S,
    GRAB_S,
    TURN_S_PER_180,
    assign_times,
    compute_metrics,
    count_turns,
    path_length,
    simulate,
    swath_width,
)
from dronelab_planner.core.planner import Plan, Problem, make_wp
from dronelab_planner.core.viz import plot_plan

from tests.conftest import lanes_plan


def test_swath_width_clamp():
    assert swath_width(1) == 2 and swath_width(5) == 4 and swath_width(20) == 7


def test_path_length_and_times():
    wps = [make_wp(0, 0, 10, "takeoff"), make_wp(30, 40, 10)]  # naik 10, lalu 50 m
    assert path_length(wps) == pytest.approx(60.0)
    timed = assign_times(wps, speed=5)
    # takeoff naik 2,5 m/s seperti simulator (4 s), lalu 50 m datar pada 5 m/s (10 s),
    # + biaya goto 2 x GOTO_OVERHEAD_S (belum ada belokan: arah mendatar pertama)
    assert timed[-1]["t"] == pytest.approx(14.0 + 2 * GOTO_OVERHEAD_S)
    assert "t" in wps[0] and wps[0]["t"] == 0.0  # input tidak berubah


def test_vertical_moves_follow_simulator_climb_limits():
    # goto naik 12 m sambil maju 4 m: dibatasi naik 3 m/s -> 4 s (bukan 12,6 m / 8 m/s)
    wps = [make_wp(0, 0, 20, "takeoff"), make_wp(4, 0, 32), make_wp(4, 0, 32),
           make_wp(4, 0, 0, "land")]
    t = [w["t"] for w in assign_times(wps, speed=8)]
    k = GOTO_OVERHEAD_S
    assert t[0] == pytest.approx(8.0 + k)             # 20 m / 2,5 m/s
    assert t[1] - t[0] == pytest.approx(4.0 + k)
    assert t[2] == t[1]                               # tidak berpindah: tanpa biaya
    assert t[3] - t[2] == pytest.approx(32 / 1.5 + k)  # land() 1,5 m/s


def test_turns_cost_time_like_simulator_goto():
    straight = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 20, 5), make_wp(0, 40, 5)]
    back = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 20, 5), make_wp(0, 0, 5)]
    ts, tb = assign_times(straight, speed=4)[-1]["t"], assign_times(back, speed=4)[-1]["t"]
    assert tb - ts == pytest.approx(TURN_S_PER_180)   # balik arah = putar 180 derajat


def test_count_turns_zigzag():
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 10, 5), make_wp(4, 10, 5), make_wp(4, 0, 5)]
    assert count_turns(wps) == 2  # naik vertikal & start tidak dihitung
    assert count_turns([make_wp(0, 0, 5), make_wp(0, 5, 5), make_wp(0, 9, 5)]) == 0  # lurus


def test_energy_model_with_payload(delivery_problem, monkeypatch):
    monkeypatch.setenv("DRONELAB_SIM_GRAB", "0")          # angka persis tanpa manuver capit
    params = {**delivery_problem.params(), "speed": 4}
    wps = [make_wp(0, 0, 10, "takeoff"),                  # naik 10 m = 2.5 s, 0.13 %/s
           make_wp(40, 0, 10, "pickup", 1.5),             # 10 s, 0.13 %/s
           make_wp(80, 0, 10, "drop")]                    # 10 s, bermuatan 0.205 %/s
    sim = simulate(params, (0, 0), wps)
    assert 100 - sim["final_battery"] == pytest.approx(0.325 + 1.3 + 2.05)
    params["drain_mul"] = 2
    assert 100 - simulate(params, (0, 0), wps)["final_battery"] == pytest.approx(2 * 3.675)


def test_grab_manoeuvre_time_and_energy(delivery_problem, monkeypatch):
    """Capit otomatis (src/grab.js): pickup/drop menambah waktu, dan baterai seperti melayang."""
    params = {**delivery_problem.params(), "speed": 4}
    wps = [make_wp(0, 0, 10, "takeoff"), make_wp(40, 0, 10, "pickup", 1.5),
           make_wp(80, 0, 10, "drop")]
    monkeypatch.setenv("DRONELAB_SIM_GRAB", "0")
    t0, s0 = assign_times(wps, speed=4), simulate(params, (0, 0), wps)
    monkeypatch.setenv("DRONELAB_SIM_GRAB", "1")
    t1, s1 = assign_times(wps, speed=4), simulate(params, (0, 0), wps)
    gp, gd = GRAB_S["pickup"], GRAB_S["drop"]
    assert t1[1]["t"] - t0[1]["t"] == pytest.approx(gp)       # event pickup setelah capit
    assert t1[2]["t"] - t0[2]["t"] == pytest.approx(gp + gd)
    assert s1["total_time"] - s0["total_time"] == pytest.approx(gp + gd)
    idle, kg = params["drain_idle"] * params["drain_mul"], params["drain_kg"] * 1.5
    assert s0["final_battery"] - s1["final_battery"] == pytest.approx(
        idle * gp + (idle + kg * params["drain_mul"]) * gd)


def test_no_drain_on_ground(spray_problem):
    p = spray_problem.params()
    sim = simulate(p, (0, 0), [make_wp(0, 0, 0, "refill"), make_wp(0, 0, 0, "refill")])
    assert sim["final_battery"] == 100


def test_full_coverage_no_overlap(spray_problem):
    m = compute_metrics(spray_problem, lanes_plan([2, 6]))
    assert m["coverage"] == pytest.approx(100.0)
    assert m["overlap"] == 0.0 and m["dose_ok"] == pytest.approx(100.0)
    assert m["passes"] == 2 and m["turns"] >= 2
    assert m["spray_liters"] == pytest.approx(2 * 10 / 3 * 10)  # 2 lajur x 10 m / 3 m/s x 10 L/s
    assert m["feasible"] and m["violation_total"] == 0


def test_partial_coverage_and_overlap(spray_problem):
    assert compute_metrics(spray_problem, lanes_plan([2]))["coverage"] == pytest.approx(50.0)
    m = compute_metrics(spray_problem, lanes_plan([2, 4, 6]))
    assert m["coverage"] == pytest.approx(100.0)
    assert m["overlap"] == pytest.approx(50.0)  # kolom x=3 dan x=5 terkena dua pass


def test_dose_outside_range_is_flagged(spray_problem):
    spray_problem.constraints["speed"] = 1.0  # dosis 10/(4*1)=2.5 > 1.2
    assert compute_metrics(spray_problem, lanes_plan([2, 6]))["dose_ok"] == 0.0


def test_nospray_zone_violation():
    p = Problem.from_dict({
        "scenario": "spray", "area": {"min": [0, 0], "max": [8, 10]},
        "constraints": {"speed": 3, "altitude": 5, "cell": 2},
        "zones": {"no_spray": [{"min": [2.5, 2.5], "max": [3.5, 3.5]}]},
    })
    m = compute_metrics(p, lanes_plan([2, 6]))
    assert m["violations"]["sprayed_nospray_cells"] == 1
    assert m["target_cells"] == 19 and m["coverage"] == pytest.approx(100.0)
    assert not m["feasible"]


def test_tank_violation_and_refill():
    p = Problem.from_dict({
        "scenario": "spray", "area": {"min": [0, 0], "max": [8, 10]},
        "constraints": {"speed": 3, "altitude": 5, "cell": 2, "tank_capacity": 40},
    })
    assert compute_metrics(p, lanes_plan([2, 6]))["violations"]["tank"] == 1  # 66.7 L > 40 L
    y = 5
    wps = [make_wp(0, 0, y, "takeoff"),
           make_wp(2, 0, y, "spray", "on"), make_wp(2, 10, y, "spray", "off"),
           make_wp(0, 0, y), make_wp(0, 0, 0, "land"), make_wp(0, 0, 0, "refill"),
           make_wp(0, 0, y, "takeoff"),
           make_wp(6, 0, y, "spray", "on"), make_wp(6, 10, y, "spray", "off"),
           make_wp(0, 0, y), make_wp(0, 0, 0, "land")]
    m = compute_metrics(p, Plan.from_routes([wps]))
    assert m["violations"]["tank"] == 0 and m["refills"] == 1
    assert m["coverage"] == pytest.approx(100.0)


def test_battery_violation(spray_problem):
    spray_problem.constraints["battery"] = 1.0
    assert compute_metrics(spray_problem, lanes_plan([2, 6]))["violations"]["battery"] == 1


def test_no_fly_and_altitude_violation(delivery_problem):
    wps = [make_wp(0, 0, 20, "takeoff"), make_wp(-48, -60, 20), make_wp(0, 0, 60),
           make_wp(0, 0, 0, "land")]
    v = compute_metrics(delivery_problem, Plan.from_routes([wps]))["violations"]
    assert v["no_fly"] >= 1 and v["altitude"] == 1


def test_delivery_counts(delivery_problem):
    wps = [make_wp(0, 0, 20, "takeoff"), make_wp(-29, 2, 20, "pickup", 1.5),
           make_wp(-57, -125, 20, "drop"), make_wp(0, 0, 20), make_wp(0, 0, 0, "land")]
    m = compute_metrics(delivery_problem, Plan.from_routes([wps]))
    assert (m["pickups"], m["drops"], m["sorties"]) == (1, 1, 1)
    assert m["energy"] > 0 and m["vehicles_used"] == 1


def test_plot_saves_png(spray_problem, tmp_path):
    out = tmp_path / "jalur.png"
    plot_plan(spray_problem, lanes_plan([2, 6]), out)
    assert out.exists() and out.stat().st_size > 1000


def test_battery_recharged_at_refill_by_default_and_flag():
    from dronelab_planner.core.metrics import simulate
    p = Problem.from_dict({"scenario": "spray", "area": {"min": [0, 0], "max": [8, 10]},
                           "constraints": {"speed": 4, "tank_capacity": 200}})
    wps = [make_wp(0, 0, 10, "takeoff"), make_wp(100, 0, 10), make_wp(0, 0, 10),
           make_wp(0, 0, 0, "land"), make_wp(0, 0, 0, "refill")]
    par = p.params()
    assert par["battery_recharge_at_depot"] is True
    assert simulate(par, (0, 0), wps)["final_battery"] == pytest.approx(100.0)   # terisi penuh
    par["battery_recharge_at_depot"] = False
    assert simulate(par, (0, 0), wps)["final_battery"] < 100.0


def test_energy_is_total_drain_even_when_recharged(spray_problem):
    wps = [make_wp(0, 0, 10, "takeoff"), make_wp(0, 0, 0, "land"), make_wp(0, 0, 0, "refill")]
    one = compute_metrics(spray_problem, Plan.from_routes([wps]))
    again = [make_wp(0, 0, 10, "takeoff"), make_wp(0, 0, 0, "land"), make_wp(0, 0, 0, "refill")]
    two = compute_metrics(spray_problem, Plan.from_routes([wps + again]))
    assert one["battery_end"] == pytest.approx(100.0)       # terisi penuh di akhir
    assert one["energy"] > 0 and two["energy"] == pytest.approx(2 * one["energy"])
