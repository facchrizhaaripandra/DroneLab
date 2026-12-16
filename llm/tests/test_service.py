"""Layanan AI (main.py) tetap hidup tanpa YOLO dan cv2.

Galat untuk gateway berbentuk {error:{code,message}}.
"""

import base64
import importlib
import sys
from typing import ClassVar

import dronelab_adapter as adapter
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def service(monkeypatch):
    """main.py diimpor ulang dengan ultralytics dan cv2 tidak terpasang."""
    # None di sys.modules = ImportError saat diimpor
    monkeypatch.setitem(sys.modules, "ultralytics", None)
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.delitem(sys.modules, "main", raising=False)
    main = importlib.import_module("main")
    yield main, TestClient(main.app)
    sys.modules.pop("main", None)


def error_of(r):
    body = r.json()
    assert set(body) == {"error"}, body
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    return body["error"]["code"]


def test_command_works_without_yolo(service, monkeypatch):
    _, client = service
    r = client.post(
        "/command",
        json={"text": "antar paket", "context": {"mission_id": "m4_delivery", "variant": "kota"}},
    )

    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_health_reports_ollama_yolo_and_contract(service):
    _, client = service
    r = client.get("/health")

    assert r.status_code == 503  # Ollama mati
    body = r.json()
    assert body["status"] == "down" and body["llm"] is False
    assert body["ollama"]["reachable"] is False
    assert body["yolo"]["loaded"] is False and body["yolo"]["available"] is False
    assert body["contract"] == "0.3.0"


def test_detect_without_yolo_is_501_so_ai_stays_online(service):
    _, client = service
    image = base64.b64encode(b"\xff\xd8 bukan jpeg sungguhan").decode()
    r = client.post("/detect", json={"frame_id": "f_1", "image_b64": image, "camera_pose": None})

    assert r.status_code == 501
    assert error_of(r) == "detector_unavailable"


def test_detect_names_the_weights_in_use(monkeypatch):
    res = {
        "objects": [
            {"label": "defect", "confidence": 0.8, "bbox": {"x1": 1, "y1": 2, "x2": 30, "y2": 40}}
        ]
    }
    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))
    adapter.configure(
        run_yolo=lambda frame, conf: res,
        decode_image=lambda b: "frame",
        write_log=lambda r: None,
        model_name="dronelab_v1.onnx",
    )
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(adapter.router)
    image = base64.b64encode(b"jpeg").decode()
    r = TestClient(app).post("/detect", json={"frame_id": "f_2", "image_b64": image})

    assert r.status_code == 200
    body = r.json()
    assert body["model"] == "dronelab_v1.onnx"
    assert body["detections"] == [
        {"cls": "defect", "conf": 0.8, "bbox": [1, 2, 30, 40], "world_pos": None}
    ]


def test_bad_base64_is_400_in_error_shape(service):
    _, client = service
    r = client.post("/detect", json={"frame_id": "f_1", "image_b64": "@@bukan base64@@"})

    assert r.status_code == 400
    assert error_of(r) == "bad_image"


def test_decide_is_not_supported_in_error_shape(service):
    _, client = service
    r = client.post("/decide", json={"obs": [0.0, 1.0]})

    assert r.status_code == 501
    assert error_of(r) == "not_supported"


def test_command_with_ollama_down_is_503_in_error_shape(service):
    _, client = service
    r = client.post(
        "/command",
        json={"text": "foto menara", "context": {"mission_id": "m5_inspeksi", "variant": "gedung"}},
    )

    assert r.status_code == 503
    assert error_of(r) == "llm_down"


def test_invalid_gateway_body_is_422_in_error_shape(service):
    _, client = service
    r = client.post("/command", json={"context": {}})

    assert r.status_code == 422
    assert error_of(r) == "bad_request"


def test_preload_also_runs_one_detection(monkeypatch):
    """Ultralytics membuat sesi ONNX saat deteksi pertama; itu harus terjadi saat start, bukan saat
    /detect pertama (gateway hanya menunggu 2 detik)."""
    frames = []

    class FakeYolo:
        names: ClassVar[dict] = {0: "person"}

        def __init__(self, path, task=None):
            pass

        def __call__(self, frame, **kw):
            frames.append(frame.shape)
            return []

    monkeypatch.setitem(sys.modules, "ultralytics", type(sys)("ultralytics"))
    sys.modules["ultralytics"].YOLO = FakeYolo
    monkeypatch.setitem(sys.modules, "cv2", type(sys)("cv2"))
    monkeypatch.delitem(sys.modules, "main", raising=False)
    main = importlib.import_module("main")
    try:
        main._preload_yolo()
        assert frames == [(360, 640, 3)]
    finally:
        sys.modules.pop("main", None)
        adapter.configure(run_yolo=None, decode_image=None, write_log=lambda r: None)


def test_yolo_loads_on_first_use_only(monkeypatch):
    calls = []

    class FakeYolo:
        names = {0: "person"}

        def __init__(self, path, task=None):
            calls.append(path)

    monkeypatch.setitem(sys.modules, "ultralytics", type(sys)("ultralytics"))
    sys.modules["ultralytics"].YOLO = FakeYolo
    monkeypatch.setitem(sys.modules, "cv2", type(sys)("cv2"))
    monkeypatch.delitem(sys.modules, "main", raising=False)
    main = importlib.import_module("main")
    try:
        assert calls == []
        assert main.yolo_status()["loaded"] is False
        assert main.get_yolo() is main.get_yolo()
        assert len(calls) == 1
        assert main.yolo_status()["loaded"] is True
    finally:
        sys.modules.pop("main", None)
        adapter.configure(run_yolo=None, decode_image=None, write_log=lambda r: None)


@pytest.mark.parametrize("pose", [[0, 0, 0], "bukan pose", 5, {"pos": "x", "yaw": "y"}])
def test_malformed_pose_is_ignored_not_a_500(service, pose):
    """pose yang tidak berbentuk {pos, yaw} tidak boleh membuat layanan galat 500."""
    _, client = service
    ctx = {"mission_id": "m5_inspeksi", "variant": "gedung", "pose": pose}
    r = client.post("/command", json={"text": "Inspeksi sisi depan gedung", "context": ctx})

    assert r.status_code == 200
    assert r.json()["status"] == "ok"
