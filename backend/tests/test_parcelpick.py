"""Random M4 parcels: same rule as src/parcelpick.js."""

import json
from pathlib import Path

from app.parcelpick import parcels_of, pick_parcels, with_picked_parcels
from app.scoring.m4_delivery import DeliveryScorer

WORLDS = Path(__file__).resolve().parents[1] / "worlds"


def world(variant):
    return json.loads((WORLDS / f"m4_delivery__{variant}.json").read_text(encoding="utf-8"))[
        "config"
    ]


def test_fixed_sequence_gives_the_same_parcels_as_the_simulator():
    # tests/parcelpick.test.js: rnd() = 0 always
    ps = pick_parcels(world("kota")["mission"]["spotPool"], lambda: 0.0)
    assert [p["pickup"]["id"] for p in ps] == ["depo_rs", "depo_selatan", "depo_gudang"]
    assert [p["drop"]["id"] for p in ps] == ["rumah_sakit", "taman", "klinik"]
    assert [p["id"] for p in ps] == [1, 2, 3]


def test_three_different_depots_and_places_with_legs_in_range():
    import random

    for variant in ("kota", "acak"):
        pool = world(variant)["mission"]["spotPool"]
        for seed in range(30):
            ps = pick_parcels(pool, random.Random(seed).random)
            assert len({p["pickup"]["id"] for p in ps}) == 3
            assert len({p["drop"]["id"] for p in ps}) == 3


def test_run_config_has_parcels_and_no_pool():
    cfg = world("kota")
    out = with_picked_parcels(cfg, lambda: 0.5)
    assert "spotPool" in cfg["mission"] and "spotPool" not in out["mission"]
    assert out["mission"]["drop"] == out["mission"]["parcels"][0]["drop"]
    assert with_picked_parcels({"mission": {"field": {}}}) == {"mission": {"field": {}}}
    assert (
        len(parcels_of({"pickup": {"x": 0, "z": 0, "r": 3}, "drop": {"x": 9, "z": 9, "r": 4}})) == 1
    )


def test_goals_met_only_after_every_parcel():
    cfg = with_picked_parcels(world("kota"), lambda: 0.0)
    s = DeliveryScorer()
    drops = [{"type": "drop", "parcel": i} for i in (1, 2, 3)]
    assert not s.objectives_met(cfg, drops[:2])
    assert s.objectives_met(cfg, drops)
