"""Fixture bersama untuk pengujian."""
from __future__ import annotations

import pytest

from dronelab_planner.core.planner import Plan, Problem, make_wp


@pytest.fixture
def spray_problem() -> Problem:
    """Lahan 8x10 m, sel 2 m, y=5 -> lebar semprot 4 m, kecepatan 3 m/s."""
    return Problem.from_dict({
        "scenario": "spray",
        "area": {"min": [0, 0], "max": [8, 10]},
        "constraints": {"speed": 3, "altitude": 5, "cell": 2, "flow": 10, "tank_capacity": 200},
    })


@pytest.fixture
def delivery_problem() -> Problem:
    return Problem.from_dict({
        "scenario": "delivery",
        "nodes": [
            {"id": 1, "pickup": {"x": -29, "z": 2, "r": 3}, "drop": {"x": -57, "z": -125, "r": 4},
             "payload_kg": 1.5},
            {"id": 2, "pickup": {"x": 10, "z": 5, "r": 3}, "drop": {"x": 30, "z": -40, "r": 4},
             "payload_kg": 1.5},
        ],
        "constraints": {"speed": 4},
        "zones": {"no_fly": [{"min": [-60, -72], "max": [-36, -48]}]},
    })


def lanes_plan(xs: list[float], y: float = 5.0, z0: float = 0.0, z1: float = 10.0) -> Plan:
    """Jalur zig-zag: tiap x di `xs` satu lajur semprot, lalu pulang dan mendarat di H."""
    wps = [make_wp(0, 0, y, "takeoff")]
    for i, x in enumerate(xs):
        a, b = (z0, z1) if i % 2 == 0 else (z1, z0)
        wps.append(make_wp(x, a, y, "spray", "on"))
        wps.append(make_wp(x, b, y, "spray", "off"))
    wps += [make_wp(0, 0, y), make_wp(0, 0, 0, "land")]
    return Plan.from_routes([wps])
