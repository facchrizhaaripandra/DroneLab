"""Shared steps for tests that talk to the gateway like the simulator does."""

import json
import time
from pathlib import Path

from app.parcelpick import parcels_of

WORLDS = Path(__file__).resolve().parents[1] / "worlds"


def world_file(mission_id: str, variant: str) -> dict:
    return json.loads((WORLDS / f"{mission_id}__{variant}.json").read_text(encoding="utf-8"))


def start(client, mission_id="m4_delivery", variant=None, player="tes") -> dict:
    body = {"mission_id": mission_id, "player": player}
    if variant:
        body["variant"] = variant
    r = client.post("/api/v1/runs", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def send_event(client, run_id: str, event: dict):
    return client.post(f"/api/v1/runs/{run_id}/events", json=event)


def finish(client, run_id: str, t_ms=90_000, battery=80, reason="completed") -> dict:
    body = {"t_ms": t_ms, "battery": battery, "reason": reason}
    r = client.post(f"/api/v1/runs/{run_id}/finish", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _pose(point: dict) -> dict:
    return {"pos": [point["x"], 1.5, point["z"]], "yaw": 0, "pitch": -10, "roll": 0}


def delivery_events(config: dict) -> list[dict]:
    """Every parcel of the run picked up and dropped in its zone, in order (60 s for all)."""
    events = [{"t_ms": 0, "type": "takeoff", "pose": _pose({"x": 0, "z": 0})}]
    for i, p in enumerate(parcels_of(config["mission"])):
        t = 10_000 + i * 20_000
        for dt, kind in ((0, "pickup"), (10_000, "drop")):
            events.append({"t_ms": t + dt, "type": kind, "pose": _pose(p[kind]), "parcel": p["id"]})
    return events


def frame(t_ms, pos, vel=(0, 0, 0), **extra) -> dict:
    """A telemetry frame exactly as src/main.js sends it."""
    base = {
        "t_ms": t_ms,
        "pos": list(pos),
        "vel": list(vel),
        "yaw": 90,
        "roll": 0,
        "pitch": 0,
        "gimbal": -10,
        "battery": 80,
        "payload_kg": 0,
        "spraying": False,
        "collision": False,
    }
    return {**base, **extra}


def fastest(prepare, tries: int = 3, limit: float | None = None) -> float:
    """Seconds taken by the fastest of a few attempts.

    A shared CI machine sometimes stalls for a moment (garbage collection, a busy neighbour), so
    one measurement against a tight limit fails at random. Code that is really too slow is slow
    every time. `prepare()` does the untimed setup and returns the action to time. Stops early
    once the fastest attempt is under `limit`.
    """
    best = float("inf")
    for _ in range(tries):
        action = prepare()
        before = time.perf_counter()
        action()
        best = min(best, time.perf_counter() - before)
        if limit is not None and best < limit:
            break
    return best
