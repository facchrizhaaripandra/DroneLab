"""world_pos /detect: kotak piksel + camera_pose -> posisi dunia (anggapan tanah datar y = 0)."""

import base64
import math

import dronelab_adapter as adapter
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from persepsi import posisi

W, H = 640, 360


def quat_yaw_pitch(yaw_deg, pitch_deg):
    """Kuaternion [x, y, z, w] Three.js, urutan YXZ: yaw di sumbu y, lalu pitch di sumbu x."""
    hy, hp = math.radians(yaw_deg) / 2, math.radians(pitch_deg) / 2
    qy = (0.0, math.sin(hy), 0.0, math.cos(hy))
    qx = (math.sin(hp), 0.0, 0.0, math.cos(hp))
    x1, y1, z1, w1 = qy
    x2, y2, z2, w2 = qx
    return [
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    ]


def box_of(pose, foot, height, width=0.2):
    """Kotak piksel [x1, y1, x2, y2] dari tiang tegak setinggi `height` di titik `foot` (y = 0)."""
    x, _, z = foot
    pts = [
        posisi.project(pose, (x + dx, y, z), W, H)
        for dx in (-width / 2, width / 2)
        for y in (0.0, height)
    ]
    us, vs = [p[0] for p in pts], [p[1] for p in pts]
    return [min(us), min(vs), max(us), max(vs)]


POSE = {"pos": [0.0, 20.0, 0.0], "quat": quat_yaw_pitch(30, -35), "fov": 70.0}


@pytest.mark.parametrize(
    ("cls", "foot", "height"),
    [
        ("person", (-12.0, 0.0, -20.0), 1.8),
        ("building", (-20.0, 0.0, -35.0), 12.0),
        ("dropzone", (-8.0, 0.0, -14.0), 0.05),
    ],
)
def test_grounded_object_comes_back_at_its_place(cls, foot, height):
    got = posisi.world_pos(box_of(POSE, foot, height), cls, POSE, W, H)

    assert got is not None
    assert got[0] == pytest.approx(foot[0], abs=0.1)
    assert got[2] == pytest.approx(foot[2], abs=0.1)
    assert got[1] == pytest.approx(height / 2, abs=0.1)  # pusat tiang


def test_zoom_narrows_fov_and_is_still_correct():
    pose = dict(POSE, fov=20.0)
    foot = (-16.0, 0.0, -28.0)
    got = posisi.world_pos(box_of(pose, foot, 1.8), "person", pose, W, H)

    assert got[0] == pytest.approx(foot[0], abs=0.1) and got[2] == pytest.approx(foot[2], abs=0.1)


@pytest.mark.parametrize("cls", ["defect", "smoke"])
def test_objects_not_standing_on_ground_have_no_position(cls):
    """Cacat di dinding dan asap tidak menyentuh tanah, jadi posisinya tidak dihitung."""
    box = box_of(POSE, (-12.0, 0.0, -20.0), 2.0)

    assert posisi.world_pos(box, cls, POSE, W, H) is None


def test_foot_cut_by_the_image_edge_has_no_position():
    assert posisi.world_pos([300, 200, 340, H], "building", POSE, W, H) is None


def test_ray_above_the_horizon_has_no_position():
    up = {"pos": [0.0, 20.0, 0.0], "quat": quat_yaw_pitch(0, 10), "fov": 70.0}

    assert posisi.world_pos([300, 100, 340, 150], "person", up, W, H) is None


@pytest.mark.parametrize(
    "pose",
    [None, {}, {"pos": [0, 20, 0]}, {"pos": [0, 20], "quat": [0, 0, 0, 1], "fov": 70}],
)
def test_missing_or_broken_pose_gives_none(pose):
    assert posisi.world_pos([300, 200, 340, 250], "person", pose, W, H) is None


def test_detect_fills_world_pos_from_camera_pose(monkeypatch):
    foot = (-12.0, 0.0, -20.0)
    x1, y1, x2, y2 = box_of(POSE, foot, 1.8)
    res = {
        "objects": [
            {
                "label": "person",
                "confidence": 0.9,
                "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
            },
            {"label": "defect", "confidence": 0.8, "bbox": {"x1": 1, "y1": 2, "x2": 30, "y2": 40}},
        ]
    }

    class Frame:
        shape = (H, W, 3)

    monkeypatch.setattr(adapter, "_hooks", dict(adapter._hooks))
    adapter.configure(
        run_yolo=lambda frame, conf: res,
        decode_image=lambda b: Frame(),
        write_log=lambda r: None,
        model_name="dronelab_v3.onnx",
    )
    app = FastAPI()
    app.include_router(adapter.router)
    image = base64.b64encode(b"jpeg").decode()
    body = {"frame_id": "f_3", "image_b64": image, "camera_pose": POSE}
    dets = TestClient(app).post("/detect", json=body).json()["detections"]

    person, defect = dets
    assert person["world_pos"][0] == pytest.approx(foot[0], abs=0.1)
    assert person["world_pos"][2] == pytest.approx(foot[2], abs=0.1)
    assert defect["world_pos"] is None
