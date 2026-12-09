"""Random M3 target: same rule as src/fieldpick.js."""

import json
from pathlib import Path

from app.fieldpick import pick_field, with_picked_field

WORLD = Path(__file__).resolve().parents[1] / "worlds" / "m3_agri__sawah.json"


def pool():
    return json.loads(WORLD.read_text(encoding="utf-8"))["config"]["mission"]["fieldPool"]


def test_pool_has_one_and_two_petak_targets_on_whole_cells():
    p = pool()
    assert {c["paddies"] for c in p} == {1, 2}
    for c in p:
        f = c["field"]
        for a in (0, 1):
            n = (f["max"][a] - f["min"][a]) / f["cell"]
            assert n == int(n) and n >= 10
        for z in c["noSpray"]:  # only no-spray zones that touch this target
            assert z["min"][0] < f["max"][0] and z["max"][0] > f["min"][0]


def test_pick_follows_the_simulator_rule():
    p = pool()
    one = [c for c in p if c["paddies"] == 1]
    two = [c for c in p if c["paddies"] == 2]
    seq = iter([0.1, 0.0])  # < 0.6: a single petak, the first one
    assert pick_field(p, lambda: next(seq)) == one[0]
    seq = iter([0.9, 0.999])  # >= 0.6: two petak, the last pair
    assert pick_field(p, lambda: next(seq)) == two[-1]


def test_other_worlds_are_left_alone():
    cfg = {"mission": {"field": {"min": [0, 0], "max": [4, 4], "cell": 2}}}
    assert with_picked_field(cfg) is cfg
    world = json.loads(WORLD.read_text(encoding="utf-8"))["config"]
    out = with_picked_field(world, lambda: 0.0)
    assert "fieldPool" in world["mission"] and "fieldPool" not in out["mission"]
