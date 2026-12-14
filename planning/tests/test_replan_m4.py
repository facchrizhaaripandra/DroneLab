"""Replan M4 (kontrak v0.3 bagian 2): `/plan m4_delivery` dengan `params.progress`."""
from __future__ import annotations

import copy
import json
import math
from itertools import pairwise
from typing import Any

import pytest

from dronelab_planner.core.geometry import Rect, segment_hits_rect
from dronelab_planner.integration.adapter import parse_script
from dronelab_planner.integration.contract import (
    PlanError,
    plan_gateway,
    prepare_gateway,
)
from dronelab_planner.rl.worlds import gateway_body
from tests.test_contract import REPO, needs_backend

CASES = REPO / "backend" / "contracts" / "rl-cases" / "m4_replan.json"
pytestmark = [needs_backend, pytest.mark.skipif(not CASES.is_file(),
                                                reason="rl-cases/m4_replan.json tidak ada")]


def _world() -> dict[str, Any]:
    """Dunia kota dengan tiga paket undian (seed 7) dari kasus acuan A, seperti run sungguhan."""
    data = json.loads(CASES.read_text(encoding="utf-8"))
    return next(w["world"] for w in data["worlds"] if w["world"]["variant"] == "kota")


def _body(progress: dict[str, Any], **params: Any) -> dict[str, Any]:
    body = gateway_body("m4_delivery", "kota", stored=copy.deepcopy(_world()), **params)
    body["params"]["progress"] = progress
    return body


def _nodes() -> list[dict[str, Any]]:
    nodes = prepare_gateway(gateway_body("m4_delivery", "kota", stored=_world())).mission["nodes"]
    assert len(nodes) == 3
    return nodes


def _stmts(r: dict[str, Any]) -> list[tuple[str, tuple]]:
    return [s for sc in r["scripts"] for s in parse_script(sc)]


def _prog(**kw: Any) -> dict[str, Any]:
    p = {"part_done": 1, "elapsed_s": 100.0, "battery": 70, "pos": [10.0, 30.0, -5.0],
         "carrying": False, "parcel_index": 0, "parcels_done": [], "leg": None}
    p.update(kw)
    return p


def _near(a: tuple, x: float, z: float, r: float = 0.5) -> bool:
    return math.hypot(a[0] - x, a[1] - z) <= r


def test_replan_carrying_drops_first_then_the_rest_then_home():
    nodes = _nodes()
    r = plan_gateway(_body(_prog(carrying=True, parcel_index=1,
                                 parcels_done=[nodes[0]["id"]])))
    assert r["meta"]["method"] == "replan" and r["meta"]["planner"] == "classical"
    st = _stmts(r)
    assert st[0][0] == "takeoff" and st[0][1][0] >= 30.0      # naik di tempat, tidak turun dulu
    acts = [n for n, _ in st if n in ("pickup", "drop")]
    assert acts == ["drop", "pickup", "drop"]                  # paket 2 dibawa, lalu paket 3
    gotos = [a for n, a in st if n == "goto"]
    drop1 = next(a for a in gotos if _near(a, nodes[1]["drop"]["x"], nodes[1]["drop"]["z"]))
    assert drop1 is not None
    assert st[-1][0] == "land" and _near(gotos[-1], 0.0, 0.0)  # pulang ke H
    assert not any(_near(a, nodes[0]["pickup"]["x"], nodes[0]["pickup"]["z"]) for a in gotos)
    assert r["stats"]["est_time_s"] > 0 and r["waypoints"][0]["params"]["op"] == "takeoff"
    assert r["waypoints"][0]["x"] == pytest.approx(10.0)
    assert any("Rute ulang dimulai dari posisi drone" in w for w in r["warnings"])


def test_replan_at_the_pickup_column_goes_straight_down():
    """Dipotong saat drone turun ke titik ambil: tegak ke tinggi layanan, tanpa naik jelajah."""
    p = _nodes()[1]["pickup"]
    r = plan_gateway(_body(_prog(pos=[p["x"] + 0.4, 6.0, p["z"]], parcel_index=1,
                                 parcels_done=[_nodes()[0]["id"]])))
    st = _stmts(r)
    assert st[0][0] == "takeoff" and st[0][1][0] < 3.0
    assert [n for n, _ in st[1:3]] == ["goto", "pickup"] and st[1][1][2] < 3.0


def test_replan_low_battery_flies_home_only():
    r = plan_gateway(_body(_prog(battery=6, pos=[-200.0, 40.0, -150.0])))
    acts = [n for n, _ in _stmts(r)]
    assert "pickup" not in acts and "drop" not in acts and acts[-1] == "land"
    assert any("rute pulang ke H saja" in w for w in r["warnings"])


def test_replan_all_delivered_flies_home():
    nodes = _nodes()
    r = plan_gateway(_body(_prog(parcel_index=len(nodes),
                                 parcels_done=[n["id"] for n in nodes])))
    acts = [n for n, _ in _stmts(r)]
    assert acts[0] == "takeoff" and acts[-1] == "land" and "pickup" not in acts
    assert any("Semua paket sudah diantar" in w for w in r["warnings"])


def test_replan_late_leg_is_warned_and_rl_falls_back():
    r = plan_gateway(_body(_prog(leg={"kind": "pickup", "parcel": 1, "left_s": 1.0}),
                           planner="rl"))
    assert r["meta"]["planner"] == "classical"
    assert any("diperkirakan terlambat" in w for w in r["warnings"])
    assert any("urutan paket tetap" in w for w in r["warnings"])


def test_replan_start_avoids_nofly():
    """Jalan dari posisi drone memutari zona noFly (graf visibilitas planner)."""
    body = _body(_prog(pos=[-20.0, 20.0, -50.0], parcel_index=0))
    zone = {"min": [-60, -72], "max": [-36, -48]}
    p = _nodes()[0]["pickup"]
    assert segment_hits_rect((-20.0, -50.0), (p["x"], p["z"]), Rect.from_dict(zone))
    body["world"]["mission"]["noFly"] = [zone]
    r = plan_gateway(body)
    rect = Rect.from_dict(zone)
    pts = [(w["x"], w["z"]) for w in r["waypoints"]]
    assert not any(segment_hits_rect(a, b, rect) for a, b in pairwise(pts))


@pytest.mark.parametrize(("progress", "where"), [
    ({"pos": [1, 2]}, "pos"),
    ({"carrying": "ya"}, "carrying"),
    ({"parcel_index": 9}, "parcel_index"),
    ({"parcel_index": 3, "carrying": True}, "carrying"),
    ({"battery": 120}, "battery"),
])
def test_replan_bad_progress_is_400(progress, where):
    with pytest.raises(PlanError) as e:
        plan_gateway(_body(_prog(**progress)))
    assert e.value.status == 400 and where in e.value.message
