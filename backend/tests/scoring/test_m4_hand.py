"""M4 delivery, calculated by hand.

Weights: accuracy 30, cargo 20, time 20, battery 15, zones 15.
  accuracy = 1 - (drop distance - 1) / 7        cargo   = 1 - collisions / 3
  battery  = min(1, battery / 60)                zones   = 1 - ms in no-fly / 5000
  time     = mean over the legs (H -> pickup, pickup -> drop) of
             on time: 0.8 + 0.2 * left / limit   late: 0.6 * (1 - late / limit)   not reached: 0
  limit    = ceil(distance / 5 + 35) s: H -> pickup (0 m) 35 s, pickup -> drop (50 m) 45 s
Without a drop, cargo, battery and zones are halved. Points are rounded to 0.1, the total half up.
Base run: takeoff 0 s, pickup 15 s (20 s left: 0.914), drop 40 s (20 s left: 0.889)
  -> time 20 * 0.9016 = 18.0; 30 + 20 + 18.0 + 15 + 15 = 98.
"""

import pytest
from helpers import event, finish, points, run

CONFIG = {"mission": {"pickup": {"x": 0, "z": 0, "r": 3}, "drop": {"x": 50, "z": 0, "r": 4}}}


def drop(distance=0.0, t=40_000):
    return event(t, "drop", pos=(50 + distance, 2, 0))


def flown(distance=0.0, drop_t=40_000):
    """Takeoff at 0 s, pickup at 15 s, drop at drop_t."""
    return [event(0, "takeoff"), event(15_000, "pickup"), drop(distance, drop_t)]


def collisions(n):
    return [event(1000 + i, "collision") for i in range(n)]


NOFLY = [event(1000, "zone_enter", kind="nofly"), event(3500, "zone_exit", kind="nofly")]

CASES = [
    # name, log, finish, expected score
    ("base", flown(), finish(100_000), 98),
    # accuracy 1 - 3.5/7 = 0.5 -> 15; 83
    ("drop 4.5 m", flown(4.5), finish(100_000), 83),
    # accuracy 0; 68
    ("drop 8 m", flown(8), finish(100_000), 68),
    # drop leg 55 s, 10 s late: 0.6 * (1 - 10/45) = 0.467; time (0.914 + 0.467) / 2 -> 13.8; 93.8
    ("drop 10 s late", flown(drop_t=70_000), finish(100_000), 94),
    # drop leg 90 s = twice its limit: 0; time 0.914 / 2 -> 9.1; 89.1
    ("drop 45 s late", flown(drop_t=105_000), finish(120_000), 89),
    # battery 30/60 = 0.5 -> 7.5; 90.5 -> 91
    ("battery 30", flown(), finish(100_000, battery=30), 91),
    # cargo 2/3 -> 13.3; 91.3
    ("1 collision", [*flown(), *collisions(1)], finish(100_000), 91),
    # cargo 0; 78
    ("3 collisions", [*flown(), *collisions(3)], finish(100_000), 78),
    # zones 1 - 2500/5000 = 0.5 -> 7.5; 90.5 -> 91
    ("2.5 s in no-fly", [*flown(), *NOFLY], finish(100_000), 91),
    # no drop: accuracy 0, cargo 20*0.5=10, time 0, battery 7.5, zones 7.5 -> 25
    ("no delivery, battery empty", [], finish(100_000, battery=60, reason="battery"), 25),
]


@pytest.mark.parametrize(("name", "log", "fin", "score"), CASES, ids=[c[0] for c in CASES])
def test_m4_hand(name, log, fin, score):
    assert run("m4_delivery", CONFIG, log, fin)["score"] == score


def test_grades_and_breakdown():
    gold = run("m4_delivery", CONFIG, flown(), finish(100_000))
    assert gold["grade"] == "gold" and gold["completed"] is True
    assert [row["max"] for row in gold["breakdown"]] == [30, 20, 20, 15, 15]
    assert points(gold)["Ketepatan"] == 30
    assert run("m4_delivery", CONFIG, [], finish(1, 60, "battery"))["grade"] == "none"


def test_entry_order_does_not_change_the_score():
    log = [*flown(), *collisions(2), *NOFLY]
    a = run("m4_delivery", CONFIG, log, finish(100_000))
    b = run("m4_delivery", CONFIG, list(reversed(log)), finish(100_000))
    assert a == b


def test_broken_entries_are_ignored_instead_of_crashing():
    broken = [
        {"t_ms": 5, "type": "drop"},  # no pose
        {"t_ms": 6, "type": "drop", "pose": {"pos": [1, 2]}},  # pose too short
        {"t_ms": "7", "type": "collision"},  # t_ms is not a number
        {"type": "collision"},
    ]
    result = run("m4_delivery", CONFIG, broken, finish(100_000, 60, "battery"))
    assert result["score"] == 25
