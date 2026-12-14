"""Kontrak gateway v0.3.0: POST /plan (B1), galat seragam (B2), batas dari params.limits (B5).

Jawaban divalidasi terhadap skema yang dibekukan gateway
(backend/contracts/schemas/PlanResponse.json) dengan validator kecil tanpa dependensi, dan
terhadap model Pydantic `PlanResponse` bila pydantic terpasang.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import time
from pathlib import Path
from typing import Any

import pytest

from dronelab_planner.integration import contract
from dronelab_planner.integration.client import request_plan
from dronelab_planner.integration.contract import (
    CONTRACT_VERSION,
    PlanError,
    plan_gateway,
)
from tests.server_helpers import create_server, serve_in_thread, server_module

REPO = Path(__file__).resolve().parents[2]
SCHEMA_FILE = REPO / "backend" / "contracts" / "schemas" / "PlanResponse.json"
MODEL_FILE = REPO / "backend" / "app" / "models" / "contract.py"
WORLDS = REPO / "backend" / "worlds"
FOUR = [("m3_agri", "sawah"), ("m3_agri", "lahan"), ("m4_delivery", "kota"),
        ("m4_delivery", "acak")]

needs_backend = pytest.mark.skipif(not WORLDS.is_dir() or not SCHEMA_FILE.is_file(),
                                   reason="backend/ (dunia dan skema kontrak) belum ada")


# ---- validator skema JSON kecil (cukup untuk skema Pydantic gateway) ---------
def _check(value: Any, schema: dict[str, Any], defs: dict[str, Any], where: str) -> None:
    if "$ref" in schema:
        _check(value, defs[schema["$ref"].split("/")[-1]], defs, where)
        return
    if "anyOf" in schema:
        errors = []
        for option in schema["anyOf"]:
            try:
                _check(value, option, defs, where)
                return
            except AssertionError as exc:
                errors.append(str(exc))
        raise AssertionError(f"{where}: tidak cocok dengan anyOf ({errors})")
    if "enum" in schema:
        assert value in schema["enum"], f"{where}: {value!r} bukan salah satu {schema['enum']}"
    kind = schema.get("type")
    checks = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
              "string": lambda v: isinstance(v, str), "null": lambda v: v is None,
              "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
              "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
              "boolean": lambda v: isinstance(v, bool)}
    if kind:
        assert checks[kind](value), f"{where}: {value!r} bukan {kind}"
    if "minimum" in schema:
        assert value >= schema["minimum"], f"{where}: {value} < {schema['minimum']}"
    if kind == "object":
        for key in schema.get("required", []):
            assert key in value, f"{where}: kunci wajib '{key}' tidak ada"
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                _check(value[key], sub, defs, f"{where}.{key}")
    if kind == "array" and "items" in schema:
        for i, item in enumerate(value):
            _check(item, schema["items"], defs, f"{where}[{i}]")


def assert_plan_response(reply: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    _check(reply, schema, schema.get("$defs", {}), "PlanResponse")
    json.dumps(reply, allow_nan=False)  # tidak ada NaN/inf


def _pydantic_model():
    pytest.importorskip("pydantic")
    spec = importlib.util.spec_from_file_location("gateway_contract", MODEL_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PlanResponse


def world_file(scenario: str, variant: str) -> dict[str, Any]:
    return json.loads((WORLDS / f"{scenario}__{variant}.json").read_text(encoding="utf-8"))


def gateway_body(scenario: str, variant: str, **params: Any) -> dict[str, Any]:
    """Permintaan seperti yang diteruskan gateway: world dan params.limits sudah terisi."""
    stored = world_file(scenario, variant)
    limits = {"near_alt": 3, "max_speed": 8,
              "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
              "swath_width": {"factor": 0.8, "min": 2, "max": 7},
              "max_statements": 60, "bounds": stored["limits"]}
    return {"scenario": scenario, "world": stored["config"], "goal": {},
            "params": {"variant": variant, "limits": limits, **params}}


# ---- B1: bentuk jawaban -------------------------------------------------------
@needs_backend
@pytest.mark.parametrize("scenario,variant", FOUR)
def test_four_worlds_by_variant_match_contract(scenario, variant):
    r = plan_gateway({"scenario": scenario, "world": {}, "goal": {},
                      "params": {"variant": variant}})
    assert_plan_response(r)
    assert r["scripts"] and r["waypoints"]
    # skrip yang dipecah tidak dikirim utuh di `script` (gateway memeriksa batas 60 per skrip)
    assert (r["script"] == r["scripts"][0]) if len(r["scripts"]) == 1 else r["script"] is None
    assert all(len([s for s in part.split(";") if s.strip()]) <= 60 for part in r["scripts"])
    assert r["meta"]["planner"] == "classical" and r["meta"]["seed"] == 42
    assert [w["id"] for w in r["waypoints"]] == list(range(len(r["waypoints"])))
    assert r["stats"]["length_m"] > 0 and r["stats"]["compute_ms"] > 0


@needs_backend
@pytest.mark.parametrize("scenario,variant", FOUR)
def test_four_worlds_validate_with_gateway_pydantic_model(scenario, variant):
    model = _pydantic_model()
    model.model_validate(plan_gateway(gateway_body(scenario, variant)))


@needs_backend
def test_waypoint_actions_follow_contract():
    spray = plan_gateway(gateway_body("m3_agri", "sawah"))
    actions = {w["action"] for w in spray["waypoints"]}
    assert "spray" in actions and actions <= {"fly", "spray", "hover", "takeoff", "land"}
    assert {"takeoff", "land"} <= actions                       # v0.2.2: refill di H = land, takeoff
    assert spray["stats"]["coverage_pct"] > 90
    assert all(w["speed"] > 0 for w in spray["waypoints"])
    delivery = plan_gateway(gateway_body("m4_delivery", "kota"))
    ops = [w["params"]["op"] for w in delivery["waypoints"]]
    acts = [w["action"] for w in delivery["waypoints"]]
    assert acts[ops.index("pickup")] == "pickup" and acts[ops.index("drop")] == "drop"
    assert all(a == o for a, o in zip(acts, ops) if o in ("pickup", "takeoff", "land"))
    assert delivery["stats"]["coverage_pct"] == 0
    assert "refill" not in ops


@needs_backend
def test_world_in_stored_file_shape_is_unwrapped():
    stored = world_file("m4_delivery", "kota")
    r = plan_gateway({"scenario": "m4_delivery", "world": stored, "goal": {}, "params": {}})
    assert_plan_response(r)
    assert not any("batas peta" in w for w in r["warnings"])   # limits ikut dari berkas


@needs_backend
def test_world_sent_wins_over_variant():
    body = gateway_body("m3_agri", "sawah")
    body["params"]["variant"] = "tidak-ada"      # world terisi -> variant tidak dibaca
    assert_plan_response(plan_gateway(body))


# ---- B5: batas peta -----------------------------------------------------------
@needs_backend
def test_bounds_from_limits_no_false_warning_on_kota():
    """config.bounds = 100 tetapi titik antar z = -125: sah menurut batas scene (minZ -322)."""
    r = plan_gateway(gateway_body("m4_delivery", "kota"))
    assert not any("batas peta" in w for w in r["warnings"])


@needs_backend
@pytest.mark.parametrize("scenario,variant", FOUR)
def test_no_false_bounds_warning_on_four_worlds(scenario, variant):
    r = plan_gateway(gateway_body(scenario, variant))
    assert not any("batas peta" in w for w in r["warnings"])


@needs_backend
def test_bounds_warning_when_outside_limits():
    body = gateway_body("m4_delivery", "kota")
    body["params"]["limits"]["bounds"] = {"minX": -100, "maxX": 100, "minZ": -100, "maxZ": 100}
    r = plan_gateway(body)
    assert any("batas peta" in w for w in r["warnings"])


@needs_backend
def test_no_bounds_known_gives_no_bounds_warning():
    body = gateway_body("m4_delivery", "kota")
    body["params"]["limits"]["bounds"] = None    # dunia custom tanpa batas tersimpan
    body["params"].pop("variant")
    r = plan_gateway(body)
    assert not any("batas peta" in w for w in r["warnings"])


# ---- B2: galat ------------------------------------------------------------------
def _error(body: Any) -> PlanError:
    with pytest.raises(PlanError) as info:
        plan_gateway(body)
    return info.value


@pytest.mark.parametrize("body,status,code", [
    ([], 400, "bad_request"),
    ({"world": {}}, 400, "bad_request"),
    ({"scenario": "", "world": {}}, 400, "bad_request"),
    ({"scenario": "x" * 41, "world": {}}, 400, "bad_request"),
    ({"scenario": "m3_agri", "world": [], "params": {}}, 400, "bad_request"),
    ({"scenario": "m3_agri", "world": {}, "params": []}, 400, "bad_request"),
    ({"scenario": "m3_agri", "world": {}, "goal": 5, "params": {}}, 400, "bad_request"),
    ({"scenario": "m2_foto", "world": {}, "params": {"variant": "hotel"}}, 422,
     "unsupported_scenario"),
    ({"scenario": "m5_inspeksi", "world": {}, "params": {}}, 422, "unknown_world"),
    ({"scenario": "m5_inspeksi", "world": {"mission": {}}, "params": {}}, 422, "bad_config"),
    ({"scenario": "m1_sar", "world": {}, "params": {}}, 422, "unsupported_scenario"),
    ({"scenario": "m3_agri", "world": {}, "params": {}}, 422, "unknown_world"),
    ({"scenario": "m3_agri", "world": {}, "params": {"run_id": "abc"}}, 422, "unknown_world"),
    ({"scenario": "m3_agri", "world": {}, "params": {"variant": "../../etc"}}, 422,
     "unknown_world"),
    ({"scenario": "m3_agri", "world": {}, "params": {"variant": "tidak-ada"}}, 422,
     "unknown_world"),
])
def test_errors_have_code_and_status(body, status, code):
    err = _error(body)
    assert (err.status, err.code) == (status, code) and err.message


@needs_backend
def test_mismatched_world_is_bad_config():
    body = gateway_body("m4_delivery", "kota")
    body["scenario"] = "m3_agri"
    err = _error(body)
    assert (err.status, err.code) == (422, "bad_config")


@needs_backend
@pytest.mark.parametrize("params,field", [({"planner": "genetik"}, "planner"),
                                          ({"method": 3}, "method"),
                                          ({"options": []}, "options"),
                                          ({"time_limit_s": 0}, "time_limit_s"),
                                          ({"time_limit_s": True}, "time_limit_s")])
def test_bad_params_are_bad_request(params, field):
    body = gateway_body("m3_agri", "sawah", **params)
    err = _error(body)
    assert (err.status, err.code) == (400, "bad_request") and field in err.message


@needs_backend
def test_timeout_is_504(monkeypatch):
    def slow(*_args, **_kwargs):
        time.sleep(2.0)

    monkeypatch.setattr(contract, "solve_mission", slow)
    err = _error(gateway_body("m3_agri", "sawah", time_limit_s=0.5))
    assert (err.status, err.code) == (504, "planner_timeout")


@needs_backend
def test_delivery_respects_time_budget():
    t0 = time.perf_counter()
    plan_gateway(gateway_body("m4_delivery", "acak", time_limit_s=2.0))
    assert time.perf_counter() - t0 < 2.0


@needs_backend
def test_rl_request_falls_back_to_classical_with_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONELAB_RL_MODELS", str(tmp_path))     # bobot RL "hilang"
    r = plan_gateway(gateway_body("m3_agri", "sawah", planner="rl"))
    assert r["meta"]["planner"] == "classical"
    assert any("RL" in w for w in r["warnings"])


@needs_backend
def test_worlds_dir_from_environment(monkeypatch, tmp_path):
    (tmp_path / "m3_agri__uji.json").write_text(
        json.dumps(world_file("m3_agri", "sawah")), encoding="utf-8")
    monkeypatch.setenv("DRONELAB_WORLDS", str(tmp_path))
    r = plan_gateway({"scenario": "m3_agri", "world": {}, "params": {"variant": "uji"}})
    assert r["scripts"]


# ---- HTTP -----------------------------------------------------------------------
@pytest.fixture
def url():
    server = create_server(port=0)
    serve_in_thread(server)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@needs_backend
def test_http_plan_contract(url):
    r = request_plan(url, gateway_body("m4_delivery", "kota"), path="/plan")
    assert r.pop("ok")
    assert_plan_response(r)


def test_http_plan_errors_are_uniform(url):
    host = url.split("//")[1]
    c = http.client.HTTPConnection(host)
    c.request("POST", "/plan", body=json.dumps({"scenario": "m1_sar", "world": {}}),
              headers={"Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 422 and json.loads(r.read()) == {"error": {
        "code": "unsupported_scenario",
        "message": "misi 'm1_sar' tidak didukung planner B (hanya m3_agri, m4_delivery)"}}
    c.request("GET", "/plan")
    r = c.getresponse()
    assert r.status == 405 and json.loads(r.read())["error"]["code"] == "method_not_allowed"
    c.request("POST", "/plan", body=b"{", headers={"Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 400 and json.loads(r.read())["error"]["code"] == "bad_json"
    bad = request_plan(url, {"scenario": "m3_agri", "world": {}, "params": {}}, path="/plan")
    assert not bad["ok"] and bad["code"] == "unknown_world"


def test_health_reports_contract(url):
    host = url.split("//")[1]
    c = http.client.HTTPConnection(host)
    c.request("GET", "/health")
    body = json.loads(c.getresponse().read())
    assert body["status"] == "ok" and body["contract"] == contract.CONTRACT_VERSION


def test_default_port_is_8001():
    assert server_module().DEFAULT_PORT == 8001


@needs_backend
def test_delivery_replan_not_supported_yet():
    """v0.3: tombol Rencanakan ulang M4 mengirim params.progress; sampai replan M4 dikerjakan,
    planner menolak (422) alih-alih menjawab rute penuh dari H untuk drone yang sedang terbang."""
    body = gateway_body("m4_delivery", "kota")
    body["params"]["progress"] = {"part_done": 1, "elapsed_s": 30.0, "battery": 80,
                                  "pos": [10.0, 20.0, -5.0], "carrying": True}
    with pytest.raises(PlanError) as e:
        plan_gateway(body)
    assert e.value.status == 422 and e.value.code == "unsupported_scenario"


@needs_backend
def _m5_body(variant: str, **params: Any) -> dict[str, Any]:
    body = gateway_body("m5_inspeksi", variant, **params)
    body["world"] = {k: v for k, v in body["world"].items()}
    body["world"]["mission"] = {k: v for k, v in body["world"]["mission"].items()
                                if k != "defects"}       # gateway menghapus letak cacat
    body["params"]["limits"]["inspect"] = {"safe_min": 3, "safe_max": 8, "near_band": 15,
                                           "panel_range": 12, "mark_range": 10,
                                           "sharp_speed": 0.5, "sharp_yaw_rate": 10}
    return body


@pytest.mark.parametrize("variant", ["gedung", "gedung-acak", "jembatan", "jembatan-acak"])
def test_inspection_plan_shape(variant):
    out = plan_gateway(_m5_body(variant))
    assert out["meta"]["method"] == "inspect" and out["meta"]["planner"] == "classical"
    assert out["meta"]["contract"] == CONTRACT_VERSION
    n = len(world_file("m5_inspeksi", variant)["config"]["mission"]["panels"])
    assert out["stats"]["coverage_pct"] == 100.0
    assert sorted(w["params"]["panel"] for w in out["waypoints"]) == list(range(1, n + 1))
    assert all(w["action"] == "capture" for w in out["waypoints"])
    for part in out["scripts"]:
        lines = part.split("\n")
        assert sum(1 + ln.count("{") for ln in lines) <= 60
    joined = "\n".join(out["scripts"])
    assert joined.count("photo();") == n and joined.count('if (detect("defect")) { mark(); }') == n
    assert out["scripts"][0].startswith("takeoff(") and joined.rstrip().endswith("land();")


def test_inspection_replan_not_supported_yet():
    body = _m5_body("gedung", progress={"panels_done": [1], "pos": [0, 9, -10]})
    with pytest.raises(PlanError) as e:
        plan_gateway(body)
    assert e.value.status == 422 and e.value.code == "unsupported_scenario"


def test_inspection_rl_falls_back_to_classical():
    out = plan_gateway(_m5_body("jembatan-acak", planner="rl"))
    assert out["meta"]["planner"] == "classical"
    assert any("RL M5" in w for w in out["warnings"])
