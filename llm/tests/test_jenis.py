"""Jenis cacat (retak/karat) di /detect, kontrak v0.3 bagian 4. Tanpa bobot latih, tanpa cv2."""

import base64
from pathlib import Path

import dronelab_adapter as adapter
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from persepsi import jenis

H, W = 360, 640
RUST_BGR = (42, 83, 181)  # 0xb5532a, warna karat di simulator


def wall(seed):
    """Dinding abu-abu dengan sedikit derau, BGR seperti keluaran cv2.imdecode."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), 120, np.uint8)
    noise = rng.integers(-12, 12, size=(H, W, 1))
    return np.clip(img.astype(int) + noise, 0, 255).astype(np.uint8)


def with_rust(seed):
    rng = np.random.default_rng(seed)
    img = wall(seed)
    w, h = int(rng.integers(10, 30)), int(rng.integers(10, 30))
    x, y = int(rng.integers(50, 550)), int(rng.integers(50, 300))
    img[y : y + h, x : x + w] = RUST_BGR
    return img, [x, y, x + w, y + h]


def with_crack(seed):
    rng = np.random.default_rng(seed)
    img = wall(seed)
    n = int(rng.integers(14, 34))
    x, y = int(rng.integers(50, 550)), int(rng.integers(50, 300))
    slope = float(rng.uniform(-0.6, 0.6))
    for i in range(n):
        yy = y + int(round(i * slope))
        img[yy : yy + 2, x + i] = 10
    ys = [y, y + int(round((n - 1) * slope))]
    return img, [x, min(ys), x + n, max(ys) + 2]


def sample(seeds):
    xs, ys = [], []
    for s in seeds:
        for make, label in ((with_crack, 0), (with_rust, 1)):
            img, box = make(s)
            xs.append(jenis.features(img, box))
            ys.append(label)
    return np.array(xs), np.array(ys)


@pytest.fixture(scope="module")
def trained():
    x, y = sample(range(30))
    xv, yv = sample(range(100, 110))
    return jenis.train(x, y, xv, yv)


def test_features_have_fixed_length_even_for_tiny_or_edge_boxes():
    img = wall(0)
    n = len(jenis.features(img, [100, 100, 120, 118]))
    for box in ([0, 0, 3, 2], [630, 350, 640, 360], [-5, -5, 4, 4], [300, 200, 300, 200]):
        f = jenis.features(img, box)
        assert len(f) == n
        assert np.all(np.isfinite(f))


def test_classifier_tells_rust_patches_from_black_cracks(trained):
    for s in range(200, 215):
        assert trained.classify(*with_rust(s))[0] == "karat"
        assert trained.classify(*with_crack(s))[0] == "retak"


def test_confidence_is_a_probability_of_the_chosen_kind(trained):
    for make in (with_rust, with_crack):
        kind, conf = trained.classify(*make(300))
        assert kind in jenis.KINDS
        assert 0.5 <= conf <= 1.0


def test_saved_weights_give_the_same_answer(trained, tmp_path):
    path = tmp_path / "jenis.json"
    trained.save(path)
    again = jenis.load(path)
    img, box = with_rust(400)
    assert again.classify(img, box) == trained.classify(img, box)


def test_missing_weights_load_as_none(tmp_path):
    assert jenis.load(tmp_path / "tidak_ada.json") is None


def test_temperature_softens_overconfident_logits():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 400)
    z = np.where(y == 1, 1.0, -1.0) * 8.0
    flip = rng.random(400) < 0.2  # 20 % salah, padahal yakin sekali
    z[flip] = -z[flip]
    t = jenis.fit_temperature(z, y)
    assert t > 2.0
    p = 1 / (1 + np.exp(-z / t))
    assert 0.7 < float(np.mean(np.maximum(p, 1 - p))) < 0.9


def client_with(res, classify_kind=None):
    class Frame:
        shape = (H, W, 3)

    adapter.configure(
        run_yolo=lambda frame, conf: res,
        decode_image=lambda b: Frame(),
        write_log=lambda r: None,
        model_name="dronelab_v3.onnx",
        classify_kind=classify_kind,
    )
    app = FastAPI()
    app.include_router(adapter.router)
    return TestClient(app)


RES = {
    "objects": [
        {"label": "person", "confidence": 0.9, "bbox": {"x1": 1, "y1": 2, "x2": 3, "y2": 4}},
        {"label": "defect", "confidence": 0.8, "bbox": {"x1": 10, "y1": 20, "x2": 30, "y2": 40}},
    ]
}


def detect(client):
    body = {"frame_id": "f_1", "image_b64": base64.b64encode(b"jpeg").decode()}
    r = client.post("/detect", json=body)
    assert r.status_code == 200, r.text
    return r.json()["detections"]


def test_detect_adds_kind_only_to_defects(monkeypatch):
    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))
    seen = []

    def classify(frame, box):
        seen.append(box)
        return "karat", 0.87

    person, defect = detect(client_with(RES, classify))
    assert "kind" not in person and "kind_conf" not in person
    assert defect["kind"] == "karat"
    assert defect["kind_conf"] == 0.87
    assert seen == [[10, 20, 30, 40]]


def test_detect_without_classifier_has_no_kind(monkeypatch):
    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))
    person, defect = detect(client_with(RES))
    assert "kind" not in defect and "kind_conf" not in defect


def test_classifier_failure_gives_null_kind_not_a_500(monkeypatch):
    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))

    def broken(frame, box):
        raise ValueError("potongan kosong")

    _, defect = detect(client_with(RES, broken))
    assert defect["kind"] is None
    assert "kind_conf" not in defect


def test_contract_version_is_v0_3():
    assert adapter.CONTRACT_VERSION == "0.3.0"


@pytest.mark.parametrize("hook, loaded", [(None, False), (lambda f, b: ("retak", 0.9), True)])
def test_health_says_whether_the_kind_classifier_is_loaded(monkeypatch, hook, loaded):
    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))
    monkeypatch.setattr(
        adapter,
        "check_ollama",
        lambda: {"reachable": True, "model_available": True, "model": "m", "url": "u"},
    )
    client = client_with(RES, hook)
    assert client.get("/health").json()["kind"]["loaded"] is loaded


def test_committed_weights_match_this_feature_code():
    """Bobot di models/ harus terbaca oleh kode ini; bila fitur diubah, latih ulang."""
    path = Path(__file__).resolve().parents[1] / jenis.WEIGHTS_FILE
    if not path.exists():
        pytest.skip("models/jenis_v3.json tidak ada")
    clf = jenis.load(path)
    assert clf is not None
    assert clf.classify(*with_rust(7))[0] == "karat"
    assert clf.classify(*with_crack(7))[0] == "retak"
