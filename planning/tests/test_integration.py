"""Tes integrasi: adapter config->misi, Plan->skrip, server HTTP nyata, klien."""
from __future__ import annotations

import http.client
import json
import math

import pytest
from dronelab_planner.integration.adapter import (
    MAX_STATEMENTS,
    AdapterError,
    config_to_mission,
    parse_script,
    plan_response,
)
from dronelab_planner.integration.client import request_plan

from tests.server_helpers import create_server, serve_in_thread

BATTERY = {"drain_idle": 0.05, "drain_speed": 0.02, "drain_kg": 0.05}
SPRAY_CFG = {"bounds": 100, "battery": BATTERY, "scene": "s5_sawah",
             "mission": {"variant": "sawah",
                         "field": {"min": [-30, -68], "max": [0, -40], "cell": 2, "y": 0.8},
                         "noSpray": [],
                         "dose": {"lo": 0.4, "hi": 1.2, "flow": 10, "capacity": 200}}}
DELIVERY_CFG = {"bounds": 100, "battery": BATTERY, "scene": "s6_kota_pengiriman",
                "mission": {"pickup": {"x": -29, "z": 2, "r": 3},
                            "drop": {"x": -57, "z": -125, "r": 4},
                            "noFly": [{"min": [-60, -72], "max": [-36, -48]},
                                      {"min": [-50, -110], "max": [-26, -90]}], "payload_kg": 1.5}}


@pytest.fixture(scope="module")
def url():
    server = create_server(port=0)
    serve_in_thread(server)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


# ---- config -> misi ---------------------------------------------------------
def test_config_to_mission_spray():
    m = config_to_mission(SPRAY_CFG)
    assert m["scenario"] == "spray" and m["area"] == {"min": [-30, -68], "max": [0, -40]}
    assert m["constraints"]["cell"] == 2 and m["constraints"]["tank_capacity"] == 200
    assert m["constraints"]["dose_lo"] == 0.4 and m["constraints"]["drain_kg"] == 0.05


def test_config_to_mission_delivery():
    m = config_to_mission(DELIVERY_CFG)
    assert m["scenario"] == "delivery" and len(m["nodes"]) == 1
    assert m["nodes"][0]["drop"]["z"] == -125 and len(m["zones"]["no_fly"]) == 2


def test_config_errors():
    with pytest.raises(AdapterError) as e:
        config_to_mission({"bounds": 100})
    assert e.value.code == "bad_config"
    with pytest.raises(AdapterError) as e:
        config_to_mission({"mission": {"targets": []}})        # mis. inspeksi
    assert e.value.code == "unsupported_scenario"


# ---- plan -> skrip ----------------------------------------------------------
def _replay(script: str):
    """Putar ulang skrip: (jarak 3D total, jarak saat menyemprot, jumlah per perintah)."""
    pos = (0.0, 0.0, 0.0)
    total = spray_d = 0.0
    spraying = False
    counts: dict[str, int] = {}
    for name, a in parse_script(script):
        counts[name] = counts.get(name, 0) + 1
        new = pos
        if name == "takeoff":
            new = (pos[0], a[0], pos[2])
        elif name == "land":
            new = (pos[0], 0.0, pos[2])
        elif name == "goto":
            new = (a[0], a[2] if a[2] is not None else pos[1], a[1])
        elif name == "spray":
            spraying = a[0] == "on"
        d = math.dist(pos, new)
        total += d
        spray_d += d if spraying else 0.0
        pos = new
    return total, spray_d, counts


def test_spray_script_valid_and_consistent_with_plan():
    r = plan_response({"config": SPRAY_CFG})
    total, spray_d, counts = _replay(r["script"])
    assert total == pytest.approx(r["metrics"]["total_distance"], rel=2e-3)
    assert counts["spray"] % 2 == 0
    assert counts["takeoff"] == counts["land"] == r["metrics"]["sorties"]
    speed = 4.0
    assert 10 * spray_d / speed == pytest.approx(r["metrics"]["spray_liters"], rel=1e-2)
    assert r["statements"] <= MAX_STATEMENTS and len(r["scripts"]) == 1
    assert r["metrics"]["feasible"] and r["warnings"] == []
    assert "refill" not in r["script"]                          # isi ulang otomatis saat land di H


def test_delivery_script_valid_and_consistent_with_plan():
    r = plan_response({"config": DELIVERY_CFG})
    total, _, counts = _replay(r["script"])
    assert total == pytest.approx(r["metrics"]["total_distance"], rel=2e-3)
    assert counts["pickup"] == counts["drop"] == 1
    lines = r["script"].splitlines()
    assert lines[0] == "takeoff(20);" and lines[-1] == "land();"
    assert r["metrics"]["feasible"]
    assert any("batas peta" in w for w in r["warnings"])        # drop z=-125 di luar bounds 100


def test_long_plan_is_split_into_scripts():
    big = {"scenario": "spray", "area": {"min": [-100, -100], "max": [0, -40]}}
    r = plan_response({"mission": big})
    assert r["statements"] > MAX_STATEMENTS
    assert len(r["scripts"]) >= 2
    assert all(len(s.splitlines()) <= MAX_STATEMENTS for s in r["scripts"])
    assert "\n".join(r["scripts"]) == r["script"]
    assert any("melebihi batas" in w for w in r["warnings"])
    for s in r["scripts"]:
        parse_script(s)                                         # tiap potongan sah


def test_native_multinode_delivery_mission():
    nodes = [{"id": i, "pickup": {"x": i * 3, "z": 5}, "drop": {"x": 10 + i * 4, "z": -30 - i * 5}}
             for i in range(1, 6)]
    r = plan_response({"mission": {"scenario": "delivery", "nodes": nodes},
                       "method": "nearest_neighbor"})
    _, _, counts = _replay("\n".join(r["scripts"][0:1]))        # sortie pertama sah
    assert r["method"] == "nearest_neighbor" and r["metrics"]["drops"] == 5
    assert counts["pickup"] >= 1


def test_parse_script_rejects_bad_scripts():
    with pytest.raises(AdapterError):
        parse_script("takeoff(80);")
    with pytest.raises(AdapterError):
        parse_script("fly(1, 2);")
    with pytest.raises(AdapterError):
        parse_script("\n".join(["hover(1);"] * 61))


# ---- server HTTP nyata ------------------------------------------------------
def test_http_health(url):
    host = url.split("//")[1]
    conn = http.client.HTTPConnection(host)
    conn.request("GET", "/health")
    res = conn.getresponse()
    assert res.status == 200 and json.loads(res.read())["status"] == "ok"


def test_http_plan_ok(url):
    r = request_plan(url, {"config": SPRAY_CFG, "method": "lawnmower"})
    assert r["ok"] and r["method"] == "lawnmower" and r["scenario"] == "spray"
    assert r["script"].startswith("takeoff(4);")
    assert r["api_version"] == "1"


def test_http_errors(url):
    host = url.split("//")[1]
    c = http.client.HTTPConnection(host)
    c.request("POST", "/api/v1/plan", body=b"{bukan json",
              headers={"Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 400 and json.loads(r.read())["error"]["code"] == "bad_json"
    c.request("GET", "/api/v1/plan")
    r = c.getresponse()
    assert r.status == 405 and json.loads(r.read())["error"]["code"] == "method_not_allowed"
    c.request("GET", "/tidak-ada")
    r = c.getresponse()
    assert r.status == 404 and json.loads(r.read())["error"]["code"] == "not_found"
    c.putrequest("POST", "/api/v1/plan")
    c.putheader("Content-Length", "5000000")
    c.endheaders()
    r = c.getresponse()
    assert r.status == 413 and json.loads(r.read())["error"]["code"] == "too_large"
    bad = request_plan(url, {"foo": 1})
    assert not bad["ok"] and bad["code"] == "bad_request"
    unsup = request_plan(url, {"config": {"mission": {"targets": []}}})
    assert not unsup["ok"] and unsup["code"] == "unsupported_scenario"
    wrong = request_plan(url, {"config": SPRAY_CFG, "method": "nearest_neighbor"})
    assert not wrong["ok"] and wrong["code"] == "bad_request"
    inz = request_plan(url, {"mission": {"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 0}, "drop": {"x": -50, "z": -60}}],
        "zones": {"no_fly": [{"min": [-60, -72], "max": [-36, -48]}]}}})
    assert not inz["ok"] and inz["code"] == "bad_problem" and "no_fly" in inz["message"]


def test_http_infeasible_returns_warning_not_error(url):
    far = {"mission": {"scenario": "delivery", "nodes": [
        {"id": 1, "pickup": {"x": 0, "z": 5}, "drop": {"x": 0, "z": -1500}}]}}
    r = request_plan(url, far)
    assert r["ok"] and not r["metrics"]["feasible"]
    assert any("battery" in w for w in r["warnings"])


def test_cors_header_only_when_enabled():
    server = create_server(port=0, cors=True)
    serve_in_thread(server)
    try:
        c = http.client.HTTPConnection(f"127.0.0.1:{server.server_address[1]}")
        c.request("OPTIONS", "/api/v1/plan")
        r = c.getresponse()
        r.read()
        assert r.status == 204 and r.getheader("Access-Control-Allow-Origin") == "*"
    finally:
        server.shutdown()
        server.server_close()


def test_browser_preflight_and_cors_off_by_default(url):
    server = create_server(port=0, cors=True)
    serve_in_thread(server)
    try:
        c = http.client.HTTPConnection(f"127.0.0.1:{server.server_address[1]}")
        c.request("OPTIONS", "/plan", headers={"Origin": "http://localhost:5173",
                                               "Access-Control-Request-Method": "POST"})
        r = c.getresponse()
        r.read()
        assert r.status == 200 and r.getheader("Access-Control-Allow-Origin") == "*"
    finally:
        server.shutdown()
        server.server_close()
    c = http.client.HTTPConnection(url.split("//")[1])
    c.request("GET", "/health", headers={"Origin": "http://localhost:5173"})
    r = c.getresponse()
    r.read()
    assert r.getheader("Access-Control-Allow-Origin") is None


def test_fastapi_app_docs_and_openapi():
    for mod in ("fastapi", "uvicorn", "httpx"):
        pytest.importorskip(mod)
    from dronelab_planner.integration.server import app
    from fastapi.testclient import TestClient

    client = TestClient(app)
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/health", "/plan", "/api/v1/plan"} <= set(paths)
    assert client.get("/docs").status_code == 200
    r = client.post("/plan", content=b"{bukan json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_json"


def test_client_offline_and_timeout():
    r = request_plan("http://127.0.0.1:9", {}, timeout=1.0)
    # Linux: koneksi ditolak -> "offline";
    # Windows: port tertutup sering menunggu sampai habis waktu -> "timeout".
    assert not r["ok"] and r["reason"] in ("offline", "timeout")
