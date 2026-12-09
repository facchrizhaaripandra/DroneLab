"""A10 and A12: the gateway answers in one error shape whatever B or C do, checks the planner's
DSL like the simulator editor, and tells the AI service which world is on screen."""

import json
from contextlib import contextmanager

import httpx
import pytest
from api_helpers import start, world_file
from fastapi.testclient import TestClient

from app.main import create_app

STATS = {"length_m": 30, "est_time_s": 10, "est_energy": 1, "coverage_pct": 90, "compute_ms": 4}
WAYPOINT = {"id": 0, "x": 0, "y": 5, "z": 0, "speed": 3, "action": "fly", "params": {}}


def refuse(request):
    raise httpx.ConnectError("refused", request=request)


@contextmanager
def gateway(settings, ai=refuse, planner=refuse, raise_errors=True):
    app = create_app(
        settings,
        ai_transport=httpx.MockTransport(ai),
        planner_transport=httpx.MockTransport(planner),
    )
    with TestClient(app, raise_server_exceptions=raise_errors) as client:
        yield client


def planner_says(**extra):
    return lambda r: httpx.Response(200, json={"waypoints": [WAYPOINT], "stats": STATS, **extra})


def error(r):
    return r.status_code, r.json()["error"]["code"]


# ---- the planner's script is checked with the simulator's DSL rules ----
def test_a_valid_script_gets_no_warning(settings):
    with gateway(settings, planner=planner_says(script="takeoff(5);\nland();")) as client:
        body = client.post(
            "/api/v1/plan", json={"scenario": "m3_agri", "world": {}, "goal": {}}
        ).json()
    assert body["script"] == "takeoff(5);\nland();"
    assert "warnings" not in body  # the planner sent none and the gateway found nothing


def test_a_bad_script_is_kept_with_a_warning(settings):
    reply = planner_says(script="takeoff(5);\nterbang(3);", warnings=["angin"])
    with gateway(settings, planner=reply) as client:
        body = client.post(
            "/api/v1/plan", json={"scenario": "m3_agri", "world": {}, "goal": {}}
        ).json()
    assert body["script"] == "takeoff(5);\nterbang(3);"
    assert body["warnings"] == [
        "angin",
        "Gateway: skrip tidak lolos pemeriksaan DSL, baris 2: Perintah tidak dikenal: terbang",
    ]


def test_each_part_is_checked_against_the_map_of_the_world(settings):
    parts = ["takeoff(30);\ngoto(-57, -125, 30);", "speed(9);\nland();"]
    plan = {"scenario": "m4_delivery", "world": {}, "goal": {}, "params": {"variant": "kota"}}
    with gateway(settings, planner=planner_says(scripts=parts)) as client:
        warnings = client.post("/api/v1/plan", json=plan).json()["warnings"]
        no_map = client.post("/api/v1/plan", json={**plan, "params": {}}).json()["warnings"]
    # the kota map reaches 341 m, so goto(-57, -125) is fine there; speed(9) is not
    assert warnings == [
        "Gateway: skrip bagian 2 tidak lolos pemeriksaan DSL, baris 1: "
        "speed: nilai 9 di luar batas 0.5 sampai 8"
    ]
    assert no_map[0].startswith("Gateway: skrip bagian 1 tidak lolos") and "-125" in no_map[0]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (lambda r: httpx.Response(200, content=b"<html>"), (502, "planner_bad_response")),
        (lambda r: httpx.Response(200, json=[1, 2]), (502, "planner_bad_response")),
        (lambda r: httpx.Response(504), (502, "planner_error")),
    ],
)
def test_a_planner_answer_never_becomes_a_500(settings, answer, expected):
    with gateway(settings, planner=answer) as client:
        r = client.post("/api/v1/plan", json={"scenario": "m3_agri", "world": {}, "goal": {}})
    assert error(r) == expected


def test_a_slow_planner_is_down(settings):
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with gateway(settings, planner=slow) as client:
        r = client.post("/api/v1/plan", json={"scenario": "m3_agri", "world": {}, "goal": {}})
    assert error(r) == (503, "planner_down")


# ---- the AI service ----
def test_an_ai_service_without_decide_answers_501(settings):
    def no_decide(request):
        if request.url.path == "/decide":
            return httpx.Response(404, json={"detail": "Not Found"})
        return httpx.Response(200, json={"status": "ok"})

    with gateway(settings, ai=no_decide) as client:
        r = client.post("/api/v1/decide", json={"obs": [0, 1]})
        assert client.get("/health").json()["ai"] == "ok"  # the service itself is alive
    assert error(r) == (501, "ai_not_supported")
    assert "/decide" in r.json()["error"]["message"]


def test_an_ai_refusal_keeps_its_code(settings):
    refusal = {"error": {"code": "ambiguous_command", "message": "Sebutkan gedung yang mana"}}
    with gateway(settings, ai=lambda r: httpx.Response(422, json=refusal)) as client:
        r = client.post("/api/v1/command", json={"text": "foto itu"})
    assert r.status_code == 422 and r.json() == refusal


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (lambda r: httpx.Response(400, json={"detail": "x"}), (502, "ai_bad_response")),
        (lambda r: httpx.Response(200, content=b"not json"), (502, "ai_bad_response")),
        (lambda r: httpx.Response(200, json=["x"]), (502, "ai_bad_response")),
    ],
)
def test_an_ai_answer_never_becomes_a_500(settings, answer, expected):
    with gateway(settings, ai=answer) as client:
        assert error(client.post("/api/v1/command", json={"text": "naik"})) == expected


def test_a_bug_in_the_gateway_still_answers_in_the_error_shape(settings):
    app = create_app(settings, ai_transport=httpx.MockTransport(refuse))

    @app.get("/boom")
    def boom():
        raise RuntimeError("bug")

    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/boom")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "Galat di gateway"}}


# ---- A12: /command carries the world on screen ----
def recorder():
    seen = []

    def ai(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"script": "photo();"})

    return seen, ai


def test_command_with_a_run_gets_the_world_of_that_run(settings):
    seen, ai = recorder()
    with gateway(settings, ai=ai) as client:
        run = start(client, "m4_delivery", "acak")
        client.post("/api/v1/command", json={"text": "antar", "context": {"run_id": run["run_id"]}})
    ctx = seen[0]["context"]
    stored = world_file("m4_delivery", "acak")
    assert ctx["mission_id"] == "m4_delivery" and ctx["variant"] == "acak"
    assert {k: ctx["world"][k] for k in ("mission_id", "variant", "seed", "limits")} == {
        k: stored[k] for k in ("mission_id", "variant", "seed", "limits")
    }
    # the same world the simulator flies in, with the parcels drawn for this run (not the pool)
    assert ctx["world"]["config"] == run["config"]
    assert "spotPool" not in ctx["world"]["config"]["mission"]


def test_command_with_a_custom_world_gets_it_from_the_database(settings):
    seen, ai = recorder()
    custom = world_file("m4_delivery", "acak")
    custom["config"]["mission"]["pickup"] = {"x": 10, "z": 10, "r": 3}
    body = {k: custom[k] for k in ("mission_id", "seed", "limits", "config")}
    with gateway(settings, ai=ai) as client:
        assert client.post("/api/v1/worlds", json={**body, "variant": "uji"}).status_code == 201
        ctx = {"mission_id": "m4_delivery", "variant": "uji"}
        client.post("/api/v1/command", json={"text": "antar", "context": ctx})
    assert seen[0]["context"]["world"]["config"]["mission"]["pickup"] == {"x": 10, "z": 10, "r": 3}


def test_command_context_without_a_stored_world_is_left_alone(settings):
    seen, ai = recorder()
    free = {"mission_id": "freeroam", "pose": {"pos": [0, 0, 0], "yaw": 0}}
    own = {"mission_id": "m4_delivery", "variant": "kota", "world": {"config": {"mine": True}}}
    with gateway(settings, ai=ai) as client:
        client.post("/api/v1/command", json={"text": "naik", "context": free})
        client.post("/api/v1/command", json={"text": "naik", "context": own})
        lost = client.post("/api/v1/command", json={"text": "naik", "context": {"run_id": "r_999"}})
    assert seen[0]["context"] == free
    assert seen[1]["context"] == own  # a world sent by the caller is not replaced
    assert error(lost) == (404, "unknown_run")
