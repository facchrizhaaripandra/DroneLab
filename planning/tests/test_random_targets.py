"""Target acak per run (main d7d31b9): petak sawah undian, tiga paket berurutan, helipad atap,
arah hadap sebelum lajur. Angka resmi ada di experiments/random_worlds.py (butuh node)."""
from __future__ import annotations

import copy
import json
import math
import random
from pathlib import Path

import pytest
from dronelab_planner.core.metrics import compute_metrics
from dronelab_planner.core.planner import Problem, make_wp
from dronelab_planner.integration.adapter import parse_script, plan_to_script
from dronelab_planner.integration.contract import plan_gateway
from dronelab_planner.integration.heading import align_heading, heading_of
from dronelab_planner.integration.picks import field_candidates, parcel_world, pick_parcels
from dronelab_planner.routing.model import ROOF_CLEAR, RoutingInstance

REPO = Path(__file__).resolve().parents[2]
WORLDS = REPO / "backend" / "worlds"
needs_worlds = pytest.mark.skipif(not (WORLDS / "m4_delivery__kota.json").is_file(),
                                  reason="backend/worlds belum ada")

LIMITS = {"near_alt": 3, "max_speed": 8, "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
          "swath_width": {"factor": 0.8, "min": 2, "max": 7}, "max_statements": 60}


def stored(name: str) -> dict:
    return json.loads((WORLDS / f"{name}.json").read_text(encoding="utf-8"))


def body(world: dict, scenario: str, **params) -> dict:
    return {"scenario": scenario, "world": world["config"], "goal": {},
            "params": {"limits": {**LIMITS, "bounds": world.get("limits")}, **params}}


def actions(reply: dict) -> list[str]:
    return [ln.split("(")[0] for s in reply["scripts"] for ln in s.splitlines()]


# ---- undian (salinan aturan src/fieldpick.js, src/parcelpick.js) ---------------------------
POOL = {"minLeg": 30, "maxLeg": 200,
        "pickups": [{"id": f"p{i}", "name": "", "x": 10.0 * i, "z": 0.0, "r": 3} for i in range(3)],
        "drops": [{"id": f"d{i}", "name": "", "x": 0.0, "z": -40.0 - 10 * i, "r": 4}
                  for i in range(6)] + [{"id": "atap", "name": "", "x": 50, "z": -60, "r": 4,
                                         "y": 30}]}


def test_pick_parcels_follow_simulator_rules():
    for seed in range(30):
        parcels = pick_parcels(POOL, random.Random(seed))
        assert [p["id"] for p in parcels] == [1, 2, 3]
        assert len({p["pickup"]["id"] for p in parcels}) == 3      # depo baru tiap paket
        assert len({p["drop"]["id"] for p in parcels}) == 3        # titik antar tidak berulang
        for p in parcels:
            leg = math.hypot(p["drop"]["x"] - p["pickup"]["x"], p["drop"]["z"] - p["pickup"]["z"])
            assert POOL["minLeg"] <= leg <= POOL["maxLeg"]
    assert pick_parcels(POOL, random.Random(4)) == pick_parcels(POOL, random.Random(4))


@needs_worlds
def test_field_candidates_are_the_pool_without_the_pool():
    sawah = stored("m3_agri__sawah")
    pool = sawah["config"]["mission"]["fieldPool"]
    worlds = field_candidates(sawah)
    assert len(worlds) == len(pool) >= 2
    for w, c in zip(worlds, pool, strict=True):
        m = w["config"]["mission"]
        assert "fieldPool" not in m and m["field"] == c["field"] and m["noSpray"] == c["noSpray"]
    assert len(field_candidates(stored("m3_agri__lahan"))) == 1    # tanpa pool: apa adanya


# ---- M4: tiga paket berurutan ----------------------------------------------------------------
@needs_worlds
@pytest.mark.parametrize("variant", ["kota", "acak"])
def test_three_parcels_flown_in_the_drawn_order(variant):
    for seed in range(4):
        w = parcel_world(stored(f"m4_delivery__{variant}"), seed)
        reply = plan_gateway(body(w, "m4_delivery"))
        acts = [a for a in actions(reply) if a in ("pickup", "drop")]
        assert acts == ["pickup", "drop"] * 3
        wps = [p for p in reply["waypoints"] if p["params"]["op"] in ("pickup", "drop")]
        for k, p in enumerate(w["config"]["mission"]["parcels"]):
            for part, wp in (("pickup", wps[2 * k]), ("drop", wps[2 * k + 1])):
                spot = p[part]
                assert math.hypot(wp["x"] - spot["x"], wp["z"] - spot["z"]) <= spot["r"]
                assert wp["y"] - spot.get("y", 0) <= LIMITS["near_alt"]
        assert reply["meta"]["method"] and not any("Baterai" in x for x in reply["warnings"])


def test_roof_drop_is_served_above_the_roof_and_numbers_match():
    roof = {"x": 60.0, "z": -50.0, "r": 4, "y": 30.0}
    nodes = [{"id": 1, "pickup": {"x": 10, "z": 0, "r": 3}, "drop": roof, "payload_kg": 1.5},
             {"id": 2, "pickup": {"x": -10, "z": 5, "r": 3},
              "drop": {"x": -40, "z": -60, "r": 4}, "payload_kg": 1.5}]
    problem = Problem.from_dict({"scenario": "delivery", "nodes": nodes,
                                 "constraints": {"fixed_order": True,
                                                 "battery_recharge_at_depot": False}})
    inst = RoutingInstance(problem)
    plan = inst.build_plan([0, 1])
    drop = next(w for w in plan.waypoints if w["action"] == "drop")
    assert drop["y"] == pytest.approx(30.0 + inst.service_alt)
    # di atas atap sebelum turun: tinggi pendekatan >= atap + ROOF_CLEAR
    i = plan.waypoints.index(drop)
    assert plan.waypoints[i - 1]["y"] >= 30.0 + ROOF_CLEAR - 1e-9
    m, s = compute_metrics(problem, plan), inst.summary([0, 1])
    assert m["total_distance"] == pytest.approx(s["distance"], rel=1e-9)
    assert m["energy"] == pytest.approx(s["energy"], rel=1e-9)


def test_fixed_order_and_no_recharge_warn_instead_of_returning_home():
    far = [{"id": k + 1, "pickup": {"x": 0, "z": -5, "r": 3},
            "drop": {"x": 0, "z": -400 - 50 * k, "r": 4}, "payload_kg": 1.5} for k in range(3)]
    problem = Problem.from_dict({"scenario": "delivery", "nodes": list(reversed(far)),
                                 "constraints": {"fixed_order": True,
                                                 "battery_recharge_at_depot": False,
                                                 "drain_speed": 0.2}})
    from dronelab_planner.routing.routing_planner import RoutingPlanner
    plan = RoutingPlanner().plan(problem)
    assert plan.metadata["order"] == [3, 2, 1]                 # urutan daftar, tidak dicari
    assert plan.metadata["sorties"] == [[3, 2, 1]]             # tidak pulang isi ulang
    assert plan.metadata["battery_short_at"] is not None
    assert not any(w["action"] == "refill" for w in plan.waypoints)


@needs_worlds
def test_battery_warning_and_rl_falls_back_for_fixed_order():
    w = parcel_world(stored("m4_delivery__kota"), 1)
    w = copy.deepcopy(w)
    w["config"]["battery"]["drain_speed"] = 0.2                # baterai jauh lebih boros
    reply = plan_gateway(body(w, "m4_delivery", planner="rl"))
    assert reply["meta"]["planner"] == "classical"
    assert any("urutan paket ditetapkan" in x for x in reply["warnings"])
    assert any(x.startswith("Baterai diperkirakan tidak cukup mulai paket")
               for x in reply["warnings"])
    assert [a for a in actions(reply) if a in ("pickup", "drop")] == ["pickup", "drop"] * 3


# ---- M3: arah hadap sebelum lajur --------------------------------------------------------
def test_align_heading_turns_before_the_lane():
    # dari H langsung ke titik ancang-ancang (miring), lalu lajur ke -Z: drone tiba menghadap
    # arah terbangnya, jadi harus diputar dulu di titik ancang-ancang
    wps = [make_wp(0, 0, 4, "takeoff"), make_wp(30, -8, 4, "goto"),
           make_wp(30, -20, 4, "spray", "on"), make_wp(30, -60, 4, "spray", "off")]
    out, n = align_heading(wps)
    rot = [w for w in out if w["action"] == "rotate"]
    assert n == len(rot) == 1
    assert out.index(rot[0]) == 2 and (rot[0]["x"], rot[0]["z"]) == (30, -8)
    assert heading_of(0, 0, 30, -8) + rot[0]["arg"] == pytest.approx(0.0, abs=0.1)
    # sudah segaris (datang dari belakang titik ancang-ancang searah lajur): tanpa rotate
    straight = [make_wp(0, 0, 4, "takeoff"), make_wp(30, 0, 4, "goto"), make_wp(30, -8, 4, "goto"),
                make_wp(30, -20, 4, "spray", "on"), make_wp(30, -60, 4, "spray", "off")]
    assert align_heading(straight)[1] == 0
    # turun tegak di awal lajur (ancang-ancang terhalang): putar ke arah lajur di titik itu
    down = [make_wp(0, 0, 18, "takeoff"), make_wp(40, 0, 18, "goto"), make_wp(40, 0, 4, "goto"),
            make_wp(40, 0, 4, "spray", "on"), make_wp(40, -40, 4, "spray", "off")]
    out, n = align_heading(down)
    assert n == 1 and heading_of(0, 0, 40, 0) + out[3]["arg"] == pytest.approx(0.0, abs=0.1)


def test_rotate_is_written_and_parsed():
    wps = [make_wp(0, 0, 4, "takeoff"), make_wp(0, 0, 4, "rotate", -37.5),
           make_wp(0, -10, 4, "goto"), make_wp(0, 0, 0, "land")]
    from dronelab_planner.core.planner import Plan
    script = plan_to_script(Plan.from_routes([wps], {}), None)["script"]
    assert "rotate(-37.5);" in script.splitlines()
    assert ("rotate", (-37.5,)) in parse_script(script)


@needs_worlds
def test_sawah_candidates_plan_without_unsolved_obstacles():
    """Semua petak calon: tidak ada segmen yang dibiarkan menabrak (dulu: titik ancang-ancang di
    bawah tajuk pohon membuat lompatan mustahil), dan setiap lajur didahului arah hadap lurus."""
    for w in field_candidates(stored("m3_agri__sawah"))[::4]:
        reply = plan_gateway(body(w, "m3_agri"))
        assert not any("tidak bisa dilompati" in x for x in reply["warnings"]), reply["warnings"]
        assert reply["stats"]["coverage_pct"] >= 99.0
