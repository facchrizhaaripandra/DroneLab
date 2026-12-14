"""Smoke test of role C's AI service (llm/) against the gateway contract, with no Ollama, YOLO, cv2.

Lives outside llm/ because that folder belongs to role C. Runs in CI with light packages only:
    pip install fastapi uvicorn pydantic requests numpy python-multipart httpx pytest
    pytest integration/llm -q
"""

import base64
import importlib
import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LLM = ROOT / "llm"
pytestmark = pytest.mark.skipif(
    not (LLM / "main.py").exists(), reason="llm/ is not in this checkout"
)


class _FakeYolo:
    names = {0: "person", 1: "fire"}

    def __init__(self, *_a, **_k):
        pass


@pytest.fixture(scope="module")
def ai(tmp_path_factory):
    """The AI service app, with the heavy packages replaced and Ollama pointed at a closed port."""
    os.environ.update(
        DRONELAB_WORLDS=str(ROOT / "backend" / "worlds"),
        DRONELAB_SCENES=str(ROOT / "public" / "scenes"),
        OLLAMA_URL="http://127.0.0.1:9",  # nothing listens: the warm-up thread fails at once
        LOG_DIR=str(tmp_path_factory.mktemp("logs")),
    )
    sys.modules.setdefault("cv2", types.ModuleType("cv2"))
    sys.modules.setdefault("ultralytics", types.SimpleNamespace(YOLO=_FakeYolo))
    for p in (str(LLM), str(ROOT / "backend")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from fastapi.testclient import TestClient

    main = importlib.import_module("main")
    return types.SimpleNamespace(
        main=main, adapter=importlib.import_module("dronelab_adapter"), client=TestClient(main.app)
    )


def test_health_says_down_without_ollama(ai):
    r = ai.client.get("/health")
    assert r.status_code == 503
    assert r.json()["status"] == "down"
    assert r.json()["worlds"] is True  # DRONELAB_WORLDS reached the adapter


def test_command_without_ollama_is_503_so_the_gateway_reports_ai_down(ai, monkeypatch):
    def offline(*_a, **_k):
        raise ai.adapter.OllamaUnavailable("Ollama mati")

    monkeypatch.setattr(ai.adapter, "call_ollama", offline)
    r = ai.client.post(
        "/command", json={"text": "terbang ke menara", "context": {"mission_id": "m1_sar"}}
    )
    assert r.status_code == 503


def test_delivery_rule_gives_a_script_the_gateway_accepts(ai):
    """M4 needs no LLM; its script must pass the gateway's DSL check (same rules as src/dsl.js)."""
    from app.dsl import editor_bounds, parse

    world = json.loads(
        (ROOT / "backend" / "worlds" / "m4_delivery__kota.json").read_text(encoding="utf-8")
    )
    r = ai.client.post(
        "/command",
        json={
            "text": "antar paket ke klinik",
            "context": {"mission_id": "m4_delivery", "variant": "kota"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok" and body["source"] == "llm"
    checked = parse(body["script"], editor_bounds(world["limits"]))
    assert checked["ok"], checked["errors"]


def test_detect_answers_in_contract_shape(ai, monkeypatch):
    def fake_yolo(_frame, _conf):
        return {
            "objects": [
                {"label": "person", "confidence": 0.9, "bbox": {"x1": 1, "y1": 2, "x2": 3, "y2": 4}}
            ]
        }

    monkeypatch.setitem(ai.adapter._hooks, "run_yolo", fake_yolo)
    monkeypatch.setitem(ai.adapter._hooks, "decode_image", lambda b: b)
    img = base64.b64encode(b"\xff\xd8 not really a jpeg").decode()
    r = ai.client.post("/detect", json={"frame_id": "f_7", "image_b64": img})
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body.pop("model"), str)  # nama berkas bobot, mis. "dronelab_v3.onnx"
    assert body == {
        "frame_id": "f_7",
        "detections": [{"cls": "person", "conf": 0.9, "bbox": [1, 2, 3, 4], "world_pos": None}],
    }
    assert ai.client.post("/detect", json={"image_b64": "%%%"}).status_code == 400
