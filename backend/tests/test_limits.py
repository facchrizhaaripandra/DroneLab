"""Inputs a real client never sends must not break a run, slow the gateway or fill the disk."""

import json

import pytest
from api_helpers import fastest, finish, frame, send_event, start, world_file

from app.mission.engine import run_engine
from app.scoring.jsmath import js_fixed

POSE = {"pos": [0, 5, 0], "yaw": 0, "pitch": -10, "roll": 0}


# ---- 1: many photos or marks without reaching the goals stay fast ----
@pytest.mark.parametrize(
    ("mission_id", "variant", "kind"),
    [
        ("m5_inspeksi", "gedung", "photo"),
        ("m5_inspeksi", "gedung", "mark"),
        ("m1_sar", "gedung", "mark"),
        ("m2_foto", "hotel", "photo"),
    ],
)
def test_a_thousand_actions_without_reaching_the_goal_are_checked_quickly(
    mission_id, variant, kind
):
    w = world_file(mission_id, variant)
    log = [{"t_ms": 0, "type": "takeoff"}]
    log += [
        {"t_ms": i * 100, "type": "sample", "pos": [0, 5, 0], "vel": [0, 0, 0]} for i in range(6000)
    ]
    log += [{"t_ms": i * 400, "type": kind, "pose": POSE, "visible": []} for i in range(1000)]
    kind = {"m5_inspeksi": "inspection", "m1_sar": "sar", "m2_foto": "photo"}[mission_id]
    end = {"t_ms": 599_000, "battery": 30, "reason": "completed"}
    out = {}

    def prepare():
        return lambda: out.update(engine=run_engine(kind, 300, w["config"], w["limits"], log, end))

    assert fastest(prepare, limit=0.5) < 0.5
    engine = out["engine"]
    assert engine.state == "mendarat"
    assert "kembali" not in [t["state"] for t in engine.transitions]


def test_inspection_goal_is_still_found_incrementally():
    """The incremental check must reach the same verdict as checking the whole log."""
    from app.scoring import SCORERS

    w = world_file("m5_inspeksi", "jembatan")
    m = w["config"]["mission"]
    log = []
    for p in m["panels"]:
        pose = {
            "pos": [p["x"] + p["nx"] * 6, p["y"], p["z"] + p["nz"] * 6],
            "yaw": (0 if p["nz"] > 0 else 180) if p["nx"] == 0 else (270 if p["nx"] > 0 else 90),
            "pitch": 0,
        }
        log.append({"t_ms": len(log) * 500, "type": "photo", "pose": pose, "visible": []})
    seen = [{"label": "defect", "id": d["id"], "dist": 5, "area": 0.003} for d in m["defects"]]
    log.append({"t_ms": 90_000, "type": "photo", "pose": POSE, "visible": seen})
    log.append({"t_ms": 90_500, "type": "mark", "pose": POSE, "visible": seen})
    scorer = SCORERS["inspection"]
    tracker = scorer.tracker(w["config"])
    verdicts = []
    for i, e in enumerate(log):
        tracker.feed(e)
        verdicts.append((tracker.met, scorer.objectives_met(w["config"], log[: i + 1])))
    assert all(a == b for a, b in verdicts)
    assert verdicts[-1] == (True, True)


# ---- 2: strange values are ignored or refused, never a server error ----
def test_fixed_point_text_handles_huge_and_infinite_numbers():
    assert js_fixed(1e30, 1) == "1000000000000000019884624838656.0"
    assert js_fixed(float("inf"), 1) == "Infinity"
    assert js_fixed(float("-inf"), 2) == "-Infinity"


STRANGE_EVENTS = [
    (
        "m5_inspeksi",
        "gedung",
        {
            "t_ms": 1,
            "type": "mark",
            "pose": POSE,
            "visible": [{"label": "defect", "dist": 1, "id": [1]}],
        },
    ),
    (
        "m5_inspeksi",
        "gedung",
        {
            "t_ms": 1,
            "type": "photo",
            "pose": POSE,
            "visible": [{"label": "defect", "dist": 1, "id": {"a": 1}}],
        },
    ),
    (
        "m1_sar",
        "gedung",
        {"t_ms": 1, "type": "mark", "pose": POSE, "visible": [{"label": ["person"], "id": 1}]},
    ),
    ("m4_delivery", "kota", {"t_ms": 1, "type": "drop", "pose": {**POSE, "pos": [1e30, 0, 0]}}),
    ("m3_agri", "sawah", {"t_ms": 0, "type": "wind", "wind": {"speed": 1e300, "dir": 10}}),
    ("m3_agri", "sawah", {"t_ms": 0, "type": "refill", "pose": {**POSE, "pos": [0, 1e300, 0]}}),
]


@pytest.mark.parametrize(("mission_id", "variant", "event"), STRANGE_EVENTS)
def test_strange_events_never_break_a_run(client, mission_id, variant, event):
    run = start(client, mission_id, variant)
    r = send_event(client, run["run_id"], event)
    assert r.status_code in (200, 400), r.text
    assert client.get(f"/api/v1/runs/{run['run_id']}").status_code == 200
    if mission_id == "m5_inspeksi":
        assert client.get(f"/api/v1/runs/{run['run_id']}/report").status_code == 200
    assert 0 <= finish(client, run["run_id"])["score"] <= 100


def test_impossible_times_and_positions_are_refused(client):
    run = start(client)
    assert send_event(client, run["run_id"], {"t_ms": 1e30, "type": "x"}).status_code == 400
    assert send_event(client, run["run_id"], {"t_ms": True, "type": "x"}).status_code == 400
    r = client.post(
        f"/api/v1/runs/{run['run_id']}/finish",
        json={"t_ms": 1e30, "battery": 50, "reason": "battery"},
    )
    assert r.status_code == 400
    r = client.post(
        f"/api/v1/runs/{run['run_id']}/finish",
        json={"t_ms": True, "battery": True, "reason": "completed"},
    )
    assert r.status_code == 400
    with client.websocket_connect(f"/ws/v1/runs/{run['run_id']}?ack=1") as ws:
        ws.send_json(frame(100, (1e30, 0, 0)))
        ws.send_json(frame(200, (0, 1, 0), battery=True))
        ws.send_json(frame(300, (0, 1, 0)))
        assert ws.receive_json() == {"type": "ack", "t_ms": 300}


def test_a_run_already_poisoned_in_the_database_can_still_be_finished(client):
    """Data stored before these checks existed must not block finish forever."""
    run = start(client, "m3_agri", "sawah")
    client.app.state.repo.add_entries(
        run["run_id"],
        [
            {"t_ms": 0, "type": "wind", "wind": {"speed": 1e300, "dir": 1}},
            {
                "t_ms": 100,
                "type": "sample",
                "pos": [0, 1e10, 0],
                "vel": [0, 0, 0],
                "spraying": True,
            },
            {
                "t_ms": 200,
                "type": "sample",
                "pos": [0, 1e10, 0],
                "vel": [0, 0, 0],
                "spraying": True,
            },
            {"t_ms": 300, "type": "zone_enter", "kind": "fire"},
        ],
    )
    assert 0 <= finish(client, run["run_id"])["score"] <= 100


# ---- 3: size limits ----
def test_oversized_bodies_are_refused(client):
    run = start(client)
    r = send_event(client, run["run_id"], {"t_ms": 1, "type": "x", "blob": "a" * 2_000_000})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"
    assert client.app.state.repo.get_log(run["run_id"]) == []
    # a normal 640x360 JPEG still fits through detect (the AI service is down here)
    r = client.post("/api/v1/detect", json={"image": "a" * 200_000})
    assert r.status_code == 503


def test_oversized_bodies_without_a_length_header_are_refused(client):
    def chunks():
        yield b'{"t_ms": 1, "type": "x", "blob": "'
        for _ in range(40):
            yield b"a" * 65_536
        yield b'"}'

    run = start(client)
    r = client.post(
        f"/api/v1/runs/{run['run_id']}/events",
        content=chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 413


def test_oversized_telemetry_frames_are_skipped(client):
    run = start(client)
    with client.websocket_connect(f"/ws/v1/runs/{run['run_id']}?ack=1") as ws:
        ws.send_json({**frame(100, (0, 1, 0)), "junk": "a" * 100_000})
        ws.send_json(frame(200, (0, 1, 0)))
        assert ws.receive_json() == {"type": "ack", "t_ms": 200}


def test_a_run_stops_storing_events_at_the_limit(client, monkeypatch):
    monkeypatch.setattr("app.service.MAX_EVENTS_PER_RUN", 3)
    run = start(client)
    for i in range(3):
        assert send_event(client, run["run_id"], {"t_ms": i, "type": "photo"}).status_code == 200
    r = send_event(client, run["run_id"], {"t_ms": 9, "type": "photo"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "run_too_large"
    assert finish(client, run["run_id"])["score"] >= 0


def test_a_run_stops_storing_telemetry_at_the_limit(client, monkeypatch):
    monkeypatch.setattr("app.telemetry.MAX_SAMPLES_PER_RUN", 5)
    run = start(client)
    with client.websocket_connect(f"/ws/v1/runs/{run['run_id']}") as ws:
        for i in range(8):
            ws.send_json(frame(i * 100, (0, 1, 0)))
    log = client.app.state.repo.get_log(run["run_id"])
    assert len([e for e in log if e["type"] == "sample"]) == 5


@pytest.mark.parametrize(
    ("mission_id", "variant", "key"),
    [
        ("m5_inspeksi", "gedung", "panels"),
        ("m5_inspeksi", "gedung", "defects"),
        ("m1_sar", "gedung-acak", "victims"),
        ("m2_foto", "hotel-acak", "shots"),
    ],
)
def test_worlds_with_too_many_objects_are_refused(client, mission_id, variant, key):
    w = world_file(mission_id, variant)
    items = w["config"]["mission"][key]
    w["config"]["mission"][key] = [
        dict(items[0], id=i if key != "shots" else f"s{i}") for i in range(1001)
    ]
    body = {
        "mission_id": mission_id,
        "variant": "besar",
        "limits": w["limits"],
        "config": w["config"],
    }
    r = client.post(
        "/api/v1/worlds", content=json.dumps(body), headers={"Content-Type": "application/json"}
    )
    assert r.status_code in (400, 413), r.text


def test_thousands_of_short_clips_are_scored_quickly():
    from app.scoring import score_run

    missions = json.loads((world_file.__globals__["WORLDS"] / "missions.json").read_text("utf-8"))
    m2 = next(m for m in missions if m["id"] == "m2_foto")
    log = []
    for i in range(3000):
        log.append({"t_ms": i * 10, "type": "record_start"})
        log.append({"t_ms": i * 10 + 5, "type": "record_stop"})
    log += [
        {"t_ms": i * 100, "type": "sample", "pos": [0, 5, 0], "vel": [0, 0, 0]} for i in range(6000)
    ]
    fin = {"t_ms": 600_000, "battery": 50, "reason": "completed"}
    config = world_file("m2_foto", "hotel")["config"]
    assert fastest(lambda: lambda: score_run(m2, config, log, fin), limit=1.0) < 1.0
