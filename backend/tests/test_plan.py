"""POST /api/v1/plan, contract v0.2.1: optional script fields, planner errors, params.limits."""

import json
from contextlib import contextmanager

import httpx
from api_helpers import start, world_file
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
