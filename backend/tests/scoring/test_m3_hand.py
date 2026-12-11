"""M3 spraying, calculated by hand.

Weights: coverage 40, waste 20, efficiency 20, envelope 10, tank 10.
World: field 4 x 2 m = 2 cells of 4 m2, target dose 0.4..1.2 per m2 = 1.6..4.8 per cell,
flow 10 units/s, tank 200, no wind. The drone hovers at (2, 5, 1), one sample per 100 ms.
At 5 m the spray circle (radius 2.7 m) covers 6 cell centres: 2 in the field, 4 outside.
With k spraying intervals each field cell receives k/6 and 4/6 of the spray is wasted.
  coverage   = cells inside the target range / cells
  waste      = 1 - (outside + no-spray + excess) / total
  efficiency = (0.5 * time factor + 0.5 * battery factor) * coverage   (R10)
               time factor 1 up to 360 s, 0 from 660 s, straight line between;
               battery factor = max(0, 1 - 0.25 * battery swaps)
  envelope   = share of spray time at 3..8 m and <= 4 m/s
  tank       = 1 - 0.5 * times the tank ran dry (0 when nothing was sprayed)
A run that does not end as completed halves efficiency and tank.
Base: k = 18 (dose 3.0), 1.8 s, no swap: 40 + 6.7 + 20 + 10 + 10 = 86.7 -> 87.
"""

import pytest
from helpers import event, finish, run, sample

from app.scoring.base import is_usable
from app.scoring.m3_agri import replay_agri


def world(capacity=200, no_spray=()):
    return {
        "mission": {
            "field": {"min": [0, 0], "max": [4, 2], "cell": 2},
            "noSpray": list(no_spray),
            "dose": {"lo": 0.4, "hi": 1.2, "flow": 10, "capacity": capacity},
        }
    }


def spray(k=18, speed=0):
    return [sample(i * 100, (2, 5, 1), vel=(speed, 0, 0), spraying=True) for i in range(k + 1)]


HOUSE = {"min": [2, 0], "max": [4, 2]}
SWAP = event(1900, "battery_swap", level_before=40, duration_s=25)

CASES = [
    ("base", world(), spray(), finish(1800, 40), 87),
    # nothing sprayed: waste counts as 100%, tank 0
    ("no samples", world(), [], finish(1800, 40), 0),
    # dose 0.83 < 1.6: coverage 0, efficiency 0; 6.7 + 10 + 10 = 26.7 -> 27
    ("too little", world(), spray(5), finish(500, 40), 27),
    # dose 6.0 > 4.8: excess 2.4 of 36, wasted 26.4/36 -> 5.3; 5.3 + 10 + 10 -> 25
    ("too much", world(), spray(36), finish(3600, 40), 25),
    # the battery left no longer counts (R10): 87
    ("battery 20", world(), spray(), finish(1800, 20), 87),
    # one swap: battery factor 0.75 -> efficiency 17.5; 84.2 -> 84
    ("1 battery swap", world(), [*spray(), SWAP], finish(1800, 40), 84),
    # four swaps: battery factor 0 -> efficiency 10; 76.7 -> 77
    ("4 battery swaps", world(), [*spray(), *[SWAP] * 4], finish(1800, 40), 77),
    # time factor still 1 at 360 s: 87
    ("360 s", world(), spray(), finish(360_000, 40), 87),
    # time factor (660 - 450) / 300 = 0.7 -> efficiency 17; 83.7 -> 84
    ("450 s", world(), spray(), finish(450_000, 40), 84),
    # time factor 0 -> efficiency 10; 76.7 -> 77
    ("660 s", world(), spray(), finish(660_000, 40), 77),
    # envelope 0; 76.7 -> 77
    ("too fast", world(), spray(speed=5), finish(1800, 40), 77),
    # efficiency 10, tank 5; 71.7 -> 72
    ("timeout", world(), spray(), finish(1800, 40, "timeout"), 72),
    # one target cell, waste 5/6 -> 3.3; 40 + 3.3 + 20 + 10 + 10 = 83.3 -> 83
    ("house on one cell", world(no_spray=[HOUSE]), spray(), finish(1800, 40), 83),
    # 10 units then dry: dose 1.67, tank 5; 81.7 -> 82
    ("tank runs dry", world(capacity=10), spray(), finish(1800, 40), 82),
]


@pytest.mark.parametrize(
    ("name", "config", "log", "fin", "score"), CASES, ids=[c[0] for c in CASES]
)
def test_m3_hand(name, config, log, fin, score):
    assert run("m3_agri", config, log, fin)["score"] == score


def test_refill_only_counts_near_home():
    far = event(5000, "refill", pos=(30, 0, 30))
    near = event(5000, "refill", pos=(1, 0, 1))
    assert replay_agri(world(), [*spray(), far]).refills == 0
    assert replay_agri(world(), [*spray(), near]).refills == 1


def test_wind_event_wins_over_config_and_bad_wind_is_ignored():
    gale = {"t_ms": 0, "type": "wind", "wind": {"speed": 8, "dir": 90}}
    calm = run("m3_agri", world(), spray(), finish(1800, 40))
    blown = run("m3_agri", world(), [gale, *spray()], finish(1800, 40))
    assert blown["coverage"] == 0 and calm["coverage"] == 1
    broken = {"t_ms": 0, "type": "wind", "wind": {"speed": "strong"}}
    assert run("m3_agri", world(), [broken, *spray()], finish(1800, 40)) == calm


# ---- R10: gradual refill at H (`added` litres) and battery swap events ----
def test_a_refill_adds_only_the_litres_it_pumped():
    # capacity 20, 18 sprayed samples of 1 unit each: 2 left
    assert replay_agri(world(capacity=20), spray()).tank == pytest.approx(2)
    part = event(5000, "refill", pos=(1, 0, 1), added=5, duration_s=7.5)
    a = replay_agri(world(capacity=20), [*spray(), part])
    assert (a.tank, a.refills) == (pytest.approx(7), 1)
    more = event(5000, "refill", pos=(1, 0, 1), added=50, duration_s=15)
    assert replay_agri(world(capacity=20), [*spray(), more]).tank == 20  # never above capacity
    old = event(5000, "refill", pos=(1, 0, 1))  # logs from before R10 fill up
    assert replay_agri(world(capacity=20), [*spray(), old]).tank == 20


def test_an_empty_refill_is_not_counted():
    none = event(5000, "refill", pos=(1, 0, 1), added=0, duration_s=3)
    assert replay_agri(world(capacity=20), [*spray(), none]).refills == 0


def test_malformed_refill_and_battery_swap_events_are_ignored():
    good_refill = event(1, "refill", pos=(1, 0, 1), added=5, duration_s=7.5)
    good_swap = event(1, "battery_swap", level_before=42.5, duration_s=25)
    assert is_usable(good_refill) and is_usable(good_swap)
    assert not is_usable({**good_refill, "added": -1})
    assert not is_usable({**good_refill, "added": "full"})
    assert not is_usable({**good_swap, "level_before": 150})
    assert not is_usable({**good_swap, "duration_s": None})
