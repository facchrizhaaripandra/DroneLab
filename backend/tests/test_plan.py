"""POST /api/v1/plan, contract v0.2.1: optional script fields, planner errors, params.limits."""

import json
from contextlib import contextmanager

import httpx
import pytest
from api_helpers import send_event, start, world_file
from fastapi.testclient import TestClient

from app.main import create_app

REPLY = {
    "waypoints": [{"id": 0, "x": 0, "y": 5, "z": 0, "speed": 3, "action": "spray", "params": {}}],
    "stats": {
        "length_m": 30,
        "est_time_s": 10,
        "est_energy": 1,
        "coverage_pct": 90,
        "compute_ms": 4,
    },
}
PLAN = {"scenario": "m3_agri", "world": {}, "goal": {}, "params": {}}


@contextmanager
def gateway(settings, planner):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    app = create_app(
        settings,
        ai_transport=httpx.MockTransport(refuse),
        planner_transport=httpx.MockTransport(planner),
    )
    with TestClient(app) as client:
        yield client


def recorder(reply=REPLY, status=200):
    seen = []

    def planner(request):
        seen.append(json.loads(request.content))
        return httpx.Response(status, json=reply)

    return seen, planner


def error(r):
    return r.status_code, r.json()["error"]["code"]


# ---- A1: optional fields added in v0.2.1 reach the simulator unchanged ----
def test_script_fields_from_the_planner_are_kept(settings):
    extra = {
        "script": 'takeoff(5);\nspray("on");',
        "scripts": ["takeoff(5);", "land();"],
        "warnings": ["rute dipotong menjadi dua bagian"],
        "meta": {"planner": "classical", "model_version": None, "seed": 7},
    }
    _, planner = recorder({**REPLY, **extra})
    with gateway(settings, planner) as client:
        body = client.post("/api/v1/plan", json=PLAN).json()
    for key, value in extra.items():
        assert body[key] == value


def test_a_v0_2_reply_without_the_new_fields_still_works(settings):
    _, planner = recorder()
    with gateway(settings, planner) as client:
        body = client.post("/api/v1/plan", json=PLAN).json()
    assert body["waypoints"][0]["action"] == "spray"
    for key in ("script", "scripts", "warnings", "meta"):  # optional: absent when not sent
        assert key not in body
    assert body["stats"]["coverage_pct"] == 90


def test_new_fields_with_the_wrong_type_are_a_bad_reply(settings):
    _, planner = recorder({**REPLY, "scripts": "takeoff(5);"})
    with gateway(settings, planner) as client:
        assert error(client.post("/api/v1/plan", json=PLAN)) == (502, "planner_bad_response")


# ---- planner errors keep their own status and code ----
def test_a_planner_refusal_is_passed_through(settings):
    refusal = {"error": {"code": "unsupported_scenario", "message": "Inspeksi tidak direncanakan"}}
    _, planner = recorder(refusal, status=422)
    with gateway(settings, planner) as client:
        r = client.post("/api/v1/plan", json={**PLAN, "scenario": "m5_inspeksi"})
    assert error(r) == (422, "unsupported_scenario")
    assert r.json()["error"]["message"] == "Inspeksi tidak direncanakan"


def test_a_refusal_without_the_error_shape_is_a_bad_reply(settings):
    _, planner = recorder({"detail": "nope"}, status=400)
    with gateway(settings, planner) as client:
        assert error(client.post("/api/v1/plan", json=PLAN)) == (502, "planner_bad_response")


def test_a_crashing_planner_is_reported_as_a_planner_error(settings):
    _, planner = recorder({"error": {"code": "boom", "message": "x"}}, status=500)
    with gateway(settings, planner) as client:
        assert error(client.post("/api/v1/plan", json=PLAN)) == (502, "planner_error")


# ---- A5: the gateway tells the planner the simulator's rules ----
FIXED = {
    "near_alt": 3,
    "max_speed": 8,
    "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
    "swath_width": {"factor": 0.8, "min": 2, "max": 7},
    "max_statements": 60,
}


def test_fixed_limits_are_always_sent(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        client.post("/api/v1/plan", json=PLAN)
    limits = seen[0]["params"]["limits"]
    assert {k: limits[k] for k in FIXED} == FIXED
    assert limits["bounds"] is None  # no world given: the gateway does not guess


def test_bounds_and_world_come_from_the_stored_world_of_a_variant(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        body = {**PLAN, "scenario": "m4_delivery", "params": {"variant": "kota", "planner": "rl"}}
        client.post("/api/v1/plan", json=body)
    stored = world_file("m4_delivery", "kota")
    sent = seen[0]
    assert sent["params"]["limits"]["bounds"] == stored["limits"]
    assert sent["params"]["limits"]["bounds"]["minX"] == -341  # the real map, not +-100
    assert sent["world"] == stored["config"]  # an empty world is filled in
    assert sent["params"]["planner"] == "rl"  # other params are kept


def test_a_run_id_selects_the_world_of_that_run(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")
        client.post("/api/v1/plan", json={**PLAN, "params": {"run_id": run["run_id"]}})
    assert seen[0]["params"]["limits"]["bounds"] == world_file("m3_agri", "sawah")["limits"]
    assert seen[0]["world"] == run["config"]


def test_a_world_sent_by_the_caller_is_not_replaced(settings):
    seen, planner = recorder()
    own = {"mission": {"field": {"min": [0, 0], "max": [4, 2], "cell": 2}}}
    with gateway(settings, planner) as client:
        client.post("/api/v1/plan", json={**PLAN, "world": own, "params": {"variant": "sawah"}})
    assert seen[0]["world"] == own
    assert seen[0]["params"]["limits"]["bounds"] == world_file("m3_agri", "sawah")["limits"]


def test_limits_from_the_caller_cannot_override_the_simulator(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        params = {"variant": "sawah", "limits": {"max_speed": 50, "max_statements": 999}}
        client.post("/api/v1/plan", json={**PLAN, "params": params})
    assert seen[0]["params"]["limits"]["max_speed"] == 8
    assert seen[0]["params"]["limits"]["max_statements"] == 60


def test_unknown_run_or_variant_is_refused_before_calling_the_planner(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        r = client.post("/api/v1/plan", json={**PLAN, "params": {"run_id": "r_999"}})
        assert error(r) == (404, "unknown_run")
        r = client.post("/api/v1/plan", json={**PLAN, "params": {"variant": "bulan"}})
        assert error(r) == (404, "unknown_world")
    assert seen == []


# ---- R10: the run's wind and the dose already on the field reach the planner ----
WIND = {"t_ms": 0, "type": "wind", "wind": {"speed": 3.4, "dir": 90, "gust": 0.3, "seed": 7.5}}


def test_the_wind_of_a_run_is_added_when_the_simulator_does_not_send_it(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")
        send_event(client, run["run_id"], WIND)
        client.post("/api/v1/plan", json={**PLAN, "params": {"run_id": run["run_id"]}})
    assert seen[0]["params"]["wind"] == {"speed": 3.4, "dir": 90}  # gust and seed are not sent


def test_the_last_wind_event_of_the_run_counts(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")
        send_event(client, run["run_id"], WIND)
        send_event(client, run["run_id"], {**WIND, "t_ms": 5, "wind": {"speed": 1, "dir": 200}})
        client.post("/api/v1/plan", json={**PLAN, "params": {"run_id": run["run_id"]}})
    assert seen[0]["params"]["wind"] == {"speed": 1, "dir": 200}


def test_a_wind_sent_by_the_simulator_is_kept(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")
        send_event(client, run["run_id"], WIND)
        params = {"run_id": run["run_id"], "wind": {"speed": 2, "dir": 45}}
        client.post("/api/v1/plan", json={**PLAN, "params": params})
    assert seen[0]["params"]["wind"] == {"speed": 2, "dir": 45}


def test_no_wind_is_made_up(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")  # no wind event yet
        client.post("/api/v1/plan", json={**PLAN, "params": {"run_id": run["run_id"]}})
        client.post("/api/v1/plan", json={**PLAN, "params": {"variant": "sawah"}})
    assert "wind" not in seen[0]["params"]
    assert "wind" not in seen[1]["params"]  # a variant is not a run: it has no wind


def test_progress_reaches_the_planner_unchanged(settings):
    seen, planner = recorder({**REPLY, "scripts": [], "meta": {"method": "patch"}})
    progress = {
        "part_done": 2,
        "elapsed_s": 410.5,
        "battery": 35,
        "dose_grid": {
            "cell": 2,
            "origin": [52, -112],
            "cols": 2,
            "rows": 2,
            "values": [0, 1.6, 0.25, 0],
        },
    }
    with gateway(settings, planner) as client:
        run = start(client, "m3_agri", "sawah")
        params = {"run_id": run["run_id"], "progress": progress}
        r = client.post("/api/v1/plan", json={**PLAN, "params": params})
    assert r.status_code == 200
    assert r.json()["meta"]["method"] == "patch"
    assert r.json()["scripts"] == []
    assert seen[0]["params"]["progress"] == progress


# ---- v0.3: M5 inspection plans and M4/M5 replan ----
INSPECT = {
    "panel_range": 12,
    "mark_range": 10,
    "near_band": 15,
    "sharp_speed": 0.5,
    "sharp_speed_span": 2.5,
    "sharp_yaw_rate": 10,
    "sharp_yaw_span": 50,
}
M5 = {**PLAN, "scenario": "m5_inspeksi"}


def test_the_m5_planner_never_sees_the_defects(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        run = start(client, "m5_inspeksi", "gedung")
        client.post("/api/v1/plan", json={**M5, "params": {"run_id": run["run_id"]}})
        client.post("/api/v1/plan", json={**M5, "params": {"variant": "jembatan-acak"}})
        stored = client.get(f"/api/v1/runs/{run['run_id']}").json()["config"]
    by_run, by_variant = seen
    assert "defects" not in by_run["world"]["mission"]
    assert "defects" not in by_variant["world"]["mission"]
    # everything else of the run's world is sent
    expected = {k: v for k, v in run["config"]["mission"].items() if k != "defects"}
    assert by_run["world"]["mission"] == expected
    assert len(by_run["world"]["mission"]["panels"]) == 24
    assert {k: by_run["world"][k] for k in by_run["world"] if k != "mission"} == {
        k: v for k, v in run["config"].items() if k != "mission"
    }
    # the stored run keeps its defects: the score needs them
    assert stored["mission"]["defects"] == run["config"]["mission"]["defects"]


def test_defects_in_a_world_sent_by_the_caller_are_dropped_too(settings):
    seen, planner = recorder()
    defects = [{"id": 1, "kind": "karat"}]
    own = {"mission": {"panels": [], "defects": defects, "safe": {"min": 2, "max": 6}}}
    with gateway(settings, planner) as client:
        client.post("/api/v1/plan", json={**M5, "world": own})
    assert seen[0]["world"] == {"mission": {"panels": [], "safe": {"min": 2, "max": 6}}}
    assert own["mission"]["defects"]  # the caller's object is not changed


def test_other_missions_keep_their_world_as_it_is(settings):
    seen, planner = recorder()
    own = {"mission": {"defects": ["not M5"], "field": {"min": [0, 0], "max": [4, 2], "cell": 2}}}
    with gateway(settings, planner) as client:
        client.post("/api/v1/plan", json={**PLAN, "world": own})
    assert seen[0]["world"] == own


def test_inspection_limits_carry_the_scorer_numbers_and_the_safe_band(settings):
    seen, planner = recorder()
    with gateway(settings, planner) as client:
        client.post("/api/v1/plan", json={**M5, "params": {"variant": "gedung"}})
        client.post("/api/v1/plan", json=M5)  # no world: no safe band is made up
    assert seen[0]["params"]["limits"]["inspect"] == {**INSPECT, "safe_min": 3, "safe_max": 8}
    assert seen[1]["params"]["limits"]["inspect"] == {
        **INSPECT,
        "safe_min": None,
        "safe_max": None,
    }


@pytest.mark.parametrize(
    ("mission", "variant", "progress"),
    [
        (
            "m4_delivery",
            "acak",
            {
                "part_done": 1,
                "elapsed_s": 142.3,
                "battery": 48,
                "pos": [31.2, 12.0, -40.5],
                "carrying": True,
                "parcel_index": 1,
                "parcels_done": [1],
                "leg": {"kind": "drop", "parcel": 2, "left_s": 21.4},
            },
        ),
        (
            "m5_inspeksi",
            "gedung",
            {
                "part_done": 1,
                "elapsed_s": 210.0,
                "battery": 41,
                "pos": [4.0, 9.0, -8.5],
                "panels_done": [1, 2, 3],
                "detections": [
                    {
                        "world_pos": [-0.7, 8.2, -14.4],
                        "kind": "retak",
                        "kind_conf": 0.91,
                        "conf": 0.78,
                        "marked": True,
                    }
                ],
            },
        ),
    ],
)
def test_replan_progress_of_m4_and_m5_reaches_the_planner_unchanged(
    settings, mission, variant, progress
):
    seen, planner = recorder({**REPLY, "meta": {"method": "replan"}})
    with gateway(settings, planner) as client:
        run = start(client, mission, variant)
        params = {"run_id": run["run_id"], "progress": progress}
        r = client.post("/api/v1/plan", json={**PLAN, "scenario": mission, "params": params})
    assert r.status_code == 200 and r.json()["meta"]["method"] == "replan"
    assert seen[0]["params"]["progress"] == progress
