"""Rute M3 dan M4 dari planner Peran B (/plan); aturan C hanya cadangan saat planner mati."""

import io
import json
import random

import dronelab_adapter as adapter
import pytest
from app.dsl import editor_bounds, parse
from app.parcelpick import with_picked_parcels
from conftest import stored_world
from navigator import MissionIntent

PART_1 = 'takeoff(5);\nspeed(3.5);\nspray("on");\ngoto(-20, -60, 5);\nspray("off");'
PART_2 = 'speed(3.5);\nspray("on");\ngoto(-10, -60, 5);\nspray("off");'
PART_3 = "goto(0, 0, 5);\nland();"


def spray_ready(ai):
    ai["intent"] = MissionIntent(target_ids=["SAWAH"], pattern="sweep")
    return stored_world("m3_agri__sawah")


def test_spray_flies_the_planner_parts_as_they_are(ai):
    world = spray_ready(ai)
    ai["plan_reply"] = {
        "script": None,
        "scripts": [PART_1, PART_2, PART_3],
        "warnings": ["angin 4 m/s"],
        "waypoints": [{"id": 0, "x": 0, "y": 5, "z": 0, "speed": 8, "action": "fly"}],
    }

    r = ai["command"]("semprot sawah", mission_id="m3_agri", variant="sawah", world=world).json()

    assert r["status"] == "ok"
    assert r["script"] == PART_1
    assert r["scripts"] == [PART_1, PART_2, PART_3]
    assert r["route_source"] == "planner"
    assert any("angin 4 m/s" in w for w in r["warnings"])
    assert any("3 bagian" in w for w in r["warnings"])


def test_spray_with_one_planner_script_sends_no_parts(ai):
    world = spray_ready(ai)
    ai["plan_reply"] = {"script": PART_1, "scripts": [PART_1], "waypoints": []}

    r = ai["command"]("semprot sawah", mission_id="m3_agri", variant="sawah", world=world).json()

    assert r["script"] == PART_1
    assert "scripts" not in r


def test_spray_without_planner_says_it_is_the_c_fallback(ai):
    world = spray_ready(ai)

    r = ai["command"]("semprot sawah", mission_id="m3_agri", variant="sawah", world=world).json()

    assert r["status"] == "ok"
    assert r["route_source"] == "fallback"
    assert any("rute cadangan c" in w.lower() for w in r["warnings"])


def test_delivery_asks_the_planner_first(ai):
    world = stored_world("m4_delivery__kota")
    ai["plan_reply"] = {"script": PART_3, "scripts": [PART_3], "waypoints": []}

    r = ai["command"]("antar paket", mission_id="m4_delivery", variant="kota", world=world).json()

    assert ai["plan"]["mission_id"] == "m4_delivery"
    assert r["script"] == PART_3
    assert r["route_source"] == "planner"


@pytest.mark.parametrize("variant", ["kota", "acak"])
@pytest.mark.parametrize("seed", range(8))
def test_delivery_fallback_flies_all_three_parcels(ai, variant, seed):
    world = stored_world(f"m4_delivery__{variant}")
    world["config"] = with_picked_parcels(world["config"], random.Random(seed).random)
    parcels = world["config"]["mission"]["parcels"]

    r = ai["command"]("antar paket", mission_id="m4_delivery", variant=variant, world=world).json()

    assert r["status"] == "ok", r["warnings"]
    assert any("rute cadangan c" in w.lower() for w in r["warnings"])
    lines = r["script"].splitlines()
    assert [ln for ln in lines if ln in ("pickup();", "drop();")] == ["pickup();", "drop();"] * 3
    for n, p in enumerate(parcels):
        grips = [i for i, ln in enumerate(lines) if ln in ("pickup();", "drop();")]
        for spot, at in ((p["pickup"], grips[2 * n]), (p["drop"], grips[2 * n + 1])):
            x, z, y = (float(v) for v in lines[at - 1][5:-2].split(", "))
            # skrip menulis 1 desimal; radius titik ambil/antar 3-4 m
            assert (x, z, y) == pytest.approx(
                (spot["x"], spot["z"], spot.get("y", 0) + 1.5), abs=0.05
            )
    checked = parse(r["script"], editor_bounds(world["limits"]))
    assert checked["ok"], checked["errors"]


def wp(x, y, z, action="fly", speed=8.0):
    return {"x": x, "y": y, "z": z, "speed": speed, "action": action}


def test_waypoints_use_the_v022_actions_and_speed():
    lines = adapter.plan_waypoints_to_script(
        [
            wp(0, 20, 0, "takeoff"),
            wp(-29, 20, 2),
            wp(-29, 1.5, 2, "pickup", speed=2),
            wp(-57, 1.5, -125, "drop", speed=2),
            wp(0, 3, 0, "land"),
            wp(0, 5, 0, "takeoff"),
            wp(-20, 5, -60, "spray", speed=3.5),
            wp(0, 3, 0, "land"),
        ],
        "return_home",
    )

    assert lines == [
        "takeoff(20);",
        "speed(8);",
        "goto(-29, 2, 20);",
        "speed(2);",
        "goto(-29, 2, 1.5);",
        "pickup();",
        "goto(-57, -125, 1.5);",
        "drop();",
        "speed(8);",
        "goto(0, 0, 3);",
        "land();",
        "takeoff(5);",
        "speed(3.5);",
        'spray("on");',
        "goto(-20, -60, 5);",
        'spray("off");',
        "speed(8);",
        "goto(0, 0, 3);",
        "land();",
    ]


def test_long_waypoint_route_is_split_into_parts_of_at_most_60():
    route = (
        [wp(0, 5, 0, "takeoff")]
        + [wp(i % 20 - 10, 5, -i, "spray" if i % 2 else "fly", 3.5) for i in range(1, 70)]
        + [wp(0, 3, 0, "land")]
    )
    lines = adapter.plan_waypoints_to_script(route, "return_home")

    parts = adapter.split_parts(lines)

    assert len(parts) > 1
    assert [ln for p in parts for ln in p] == lines
    assert all(adapter._count_statements(p) <= adapter.MAX_STATEMENTS for p in parts)
    for p in parts:  # tidak ada bagian yang berhenti dengan nosel menyala
        assert sum(ln == 'spray("on");' for ln in p) == sum(ln == 'spray("off");' for ln in p)


def test_planner_reply_with_only_waypoints_is_translated(ai):
    world = spray_ready(ai)
    ai["plan_reply"] = {
        "waypoints": [wp(0, 5, 0, "takeoff"), wp(-20, 5, -60, "spray", 3.5), wp(0, 3, 0, "land")]
    }

    r = ai["command"]("semprot sawah", mission_id="m3_agri", variant="sawah", world=world).json()

    assert r["route_source"] == "planner"
    assert 'spray("on");' in r["script"] and r["script"].endswith("land();")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.mark.parametrize(
    ("context", "params"),
    [
        ({"run_id": "r1", "variant": "sawah"}, {"run_id": "r1"}),
        ({"variant": "sawah"}, {"variant": "sawah"}),
    ],
)
def test_plan_request_names_the_run_or_variant_and_sends_the_world(monkeypatch, context, params):
    sent = {}

    def fake_urlopen(req, timeout):
        sent.update(json.loads(req.data))
        return FakeResponse(json.dumps({"script": PART_1}).encode())

    monkeypatch.setattr(adapter.urllib.request, "urlopen", fake_urlopen)
    world = stored_world("m3_agri__sawah")

    data, _ = adapter.request_plan("m3_agri", world, {"type": "spray"}, "semprot", context)

    assert data["script"] == PART_1
    assert sent["world"] == world
    assert {k: sent["params"].get(k) for k in ("run_id", "variant")} == {
        "run_id": None,
        "variant": None,
        **params,
    }
