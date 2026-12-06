"""Scores a flight written by `node scripts/replay.mjs ... --log file.json` the way the gateway
would (mission engine for the end reason, then the scorer) and compares it with the score the
simulator gave.

python tools/score_log.py file.json
Exit code 0 when both scores agree, 1 when they differ.
"""

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.mission.engine import run_engine  # noqa: E402
from app.scoring import score_run  # noqa: E402


def score_log(data: dict) -> dict:
    """{"backend", "simulator", "same"} for one replay.mjs log file."""
    worlds = BACKEND / "worlds"
    missions = json.loads((worlds / "missions.json").read_text(encoding="utf-8"))
    mission = next(m for m in missions if m["id"] == data["mission_id"])
    world_file = worlds / f"{data['mission_id']}__{data['variant']}.json"
    limits = json.loads(world_file.read_text(encoding="utf-8"))["limits"]
    config, log, finish = data["config"], data["log"], data["finish"]
    engine = run_engine(mission["scorer"], mission["par_time_s"], config, limits, log, finish)
    result = score_run(mission, config, log, {**finish, "reason": engine.reason})
    sim = data["result"]
    same = result["score"] == sim["score"] and [c["points"] for c in result["breakdown"]] == [
        c["points"] for c in sim["breakdown"]
    ]
    return {"backend": result, "simulator": sim, "reason": engine.reason, "same": same}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", help="JSON dari scripts/replay.mjs --log")
    args = parser.parse_args()
    out = score_log(json.loads(Path(args.log).read_text(encoding="utf-8")))
    print(
        json.dumps(
            {
                "same": out["same"],
                "reason": out["reason"],
                "backend": {"score": out["backend"]["score"], "grade": out["backend"]["grade"]},
                "simulator": {
                    "score": out["simulator"]["score"],
                    "grade": out["simulator"]["grade"],
                },
            },
            indent=2,
        )
    )
    if not out["same"]:
        for b, s in zip(out["backend"]["breakdown"], out["simulator"]["breakdown"], strict=False):
            if b["points"] != s["points"]:
                print(f"beda: {b['name']}: backend {b['points']} vs simulator {s['points']}")
    return 0 if out["same"] else 1


if __name__ == "__main__":
    sys.exit(main())
