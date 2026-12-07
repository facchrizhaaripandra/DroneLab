"""Tahap 3: rintangan (lompatan), speed() semprot (B4), pickup/drop rendah (B3) lewat /plan."""
from __future__ import annotations

from typing import Any

import pytest
from dronelab_planner.core.planner import make_wp
from dronelab_planner.integration.adapter import parse_script
from dronelab_planner.integration.contract import plan_gateway
from dronelab_planner.integration.obstacles import (
    Box,
    Obstacles,
    avoid,
    path_clear,
    world_boxes,
)

from tests.test_contract import FOUR, gateway_body, needs_backend, world_file

WALL = Box(-2.0, 8.0, 2.0, 12.0, 0.0, 10.0)        # kotak 4 x 4 m setinggi 10 m di z 8..12


def test_segment_through_box_is_hit_and_box_above_is_not():
    obs = Obstacles([WALL])
    assert obs.hits((0, 5, 0), (0, 5, 20)) is not None
    assert obs.hits((10, 5, 0), (10, 5, 20)) is None          # lewat samping, jauh
    assert obs.hits((0, 14, 0), (0, 14, 20)) is None          # di atas puncak + jarak aman
    bridge = Obstacles([Box(-2, 8, 2, 12, 20.0, 21.0)])
    assert bridge.hits((0, 5, 0), (0, 5, 20)) is None         # lewat di bawah dek tinggi


def test_transit_hop_climbs_over_and_clears():
    obs = Obstacles([WALL])
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 20, 5, "goto"), make_wp(0, 20, 0, "land")]
    new, warn = avoid(wps, obs)
    assert path_clear(new, obs) == 0 and warn
    hop = [w for w in new if w["y"] > 10]
    assert len(hop) == 2 and hop[0]["z"] == 0 and hop[1]["z"] == 20
    assert all(w["y"] <= 50 for w in new)


def test_spray_lane_skips_only_blocked_part():
    obs = Obstacles([WALL])
    wps = [make_wp(0, 0, 4, "takeoff"), make_wp(0, 0, 4, "spray", "on"),
           make_wp(0, 20, 4, "spray", "off"), make_wp(0, 0, 4, "goto"),
           make_wp(0, 0, 0, "land")]
    new, _ = avoid(wps, obs)
    assert path_clear(new, obs) == 0
    toggles = [(round(w["z"], 2), w["arg"]) for w in new if w["action"] == "spray"]
    # semprot sampai tepi aman (z 8 - 1,5 m - 0,1 m), mati, lompat, hidup lagi di z 13,6
    assert toggles[0] == (0, "on") and toggles[1] == (6.4, "off")
    assert toggles[2] == (13.6, "on") and toggles[-1] == (20, "off")
    # spray tidak pernah hidup saat drone di atas tinggi semprot
    on = False
    for w in new:
        if w["action"] == "spray":
            on = w["arg"] == "on"
        elif on:
            assert w["y"] == 4


def test_unreachable_top_is_reported_not_hidden():
    obs = Obstacles([Box(-2, 8, 2, 12, 0, 49)])
    wps = [make_wp(0, 0, 5, "takeoff"), make_wp(0, 20, 5, "goto"), make_wp(0, 20, 0, "land")]
    new, warn = avoid(wps, obs)
    assert new == wps and any("tidak bisa dilompati" in w for w in warn)


@needs_backend
def test_world_boxes_follow_simulator_sources():
    lahan, w1 = world_boxes(world_file("m3_agri", "lahan")["config"])
    sawah, w2 = world_boxes(world_file("m3_agri", "sawah")["config"])
    assert lahan and sawah and not w1 and not w2
    assert len(sawah) > 400                     # kotak scene.json (>= 0,3 m), bukan daftar config
    cfg = dict(world_file("m3_agri", "sawah")["config"], scene="tidak_ada")
    assert world_boxes(cfg) == ([], ["scene 'tidak_ada' tidak ditemukan; "
                                     "rintangan peta tidak diperiksa"])


def _as_planner_wps(reply: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"x": w["x"], "y": w["y"], "z": w["z"], "action": w["params"]["op"]}
            for w in reply["waypoints"]]


@needs_backend
@pytest.mark.parametrize("scenario,variant", FOUR)
def test_plans_of_four_worlds_are_collision_free(scenario, variant):
    reply = plan_gateway(gateway_body(scenario, variant))
    boxes, _ = world_boxes(world_file(scenario, variant)["config"])
    assert path_clear(_as_planner_wps(reply), Obstacles(boxes)) == 0
    for part in reply["scripts"]:
        parse_script(part)                      # tiap bagian sah menurut aturan DSL


@needs_backend
@pytest.mark.parametrize("variant", ["kota", "acak"])
def test_delivery_pickup_and_drop_below_near_alt(variant):
    reply = plan_gateway(gateway_body("m4_delivery", variant))
    stops = [w for w in reply["waypoints"] if w["params"]["op"] in ("pickup", "drop")]
    assert [w["params"]["op"] for w in stops] == ["pickup", "drop"]
    assert all(w["y"] <= 3 for w in stops)
    near = gateway_body("m4_delivery", variant)
    near["params"]["limits"]["near_alt"] = 2
    stops = [w for w in plan_gateway(near)["waypoints"] if w["params"]["op"] in ("pickup", "drop")]
    assert all(w["y"] <= 1.0 for w in stops)


@needs_backend
@pytest.mark.parametrize("variant", ["sawah", "lahan"])
def test_spray_scripts_cap_speed_before_spraying(variant):
    body = gateway_body("m3_agri", variant)
    reply = plan_gateway(body)
    smax = body["params"]["limits"]["spray_env"]["speed_max"]
    for part in reply["scripts"]:
        cap = None                              # simulator mereset speed() tiap skrip
        for name, args in parse_script(part):
            if name == "speed":
                cap = args[0]
            elif name == "takeoff":
                cap = None
            elif name == "spray" and args[0] == "on":
                assert cap is not None and cap <= smax
    assert all(w["speed"] <= smax for w in reply["waypoints"])
    env = body["params"]["limits"]["spray_env"]
    sprayed = [w for w in reply["waypoints"] if w["action"] == "spray"]
    assert sprayed and all(env["alt_min"] <= w["y"] <= env["alt_max"] for w in sprayed)


@needs_backend
def test_lower_spray_speed_limit_is_followed():
    body = gateway_body("m3_agri", "lahan")
    body["params"]["limits"]["spray_env"]["speed_max"] = 2.5
    reply = plan_gateway(body)
    assert "speed(2);" in reply["script"]
    assert all(w["speed"] == 2 for w in reply["waypoints"])
