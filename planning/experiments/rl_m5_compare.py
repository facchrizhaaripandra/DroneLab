"""Tahap 6: skor resmi simulator rencana M5 planner RL vs klasik (`/plan m5_inspeksi`).

    python experiments/rl_m5_compare.py [--jobs 6]

Dunia: 4 varian tersimpan dan dunia acak simulator seed 1000..1009 (gedung, jembatan; tidak dipakai
latih, `rl_train.INSPECT_EVAL`). Tiap dunia direncanakan dua kali lewat `/plan` dalam proses:
`planner: "classical"` dan `planner: "rl"` (kebijakan beku `models/rl_inspection`, pengaman biaya
graf). Bila pengaman memilih klasik, rencana RL = rencana klasik dan tidak diterbangkan ulang.
Rencana yang berbeda diterbangkan runner headless (`replay_parts.mjs`, detektor oracle).
Hasil: experiments/results/rl/m5_rl_vs_klasik.md dan .json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from m5_compare import INSPECT, VARIANTS, _random_world, _stored

from dronelab_planner.integration.contract import plan_gateway

REPO = HERE.parent.parent
OUT = HERE / "results" / "rl"
SEEDS = range(1000, 1010)


def _plan(world: dict[str, Any], planner: str) -> dict[str, Any]:
    config = dict(world["config"])
    config["mission"] = {k: v for k, v in config["mission"].items() if k != "defects"}
    return plan_gateway({"scenario": "m5_inspeksi", "world": config, "goal": {},
                         "params": {"planner": planner,
                                    "limits": {"max_statements": 60,
                                               "bounds": world.get("limits"),
                                               "inspect": INSPECT}}})


def _fly(work: Path, world: dict[str, Any], scripts: list[str]) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    wf = work / "dunia.json"
    wf.write_text(json.dumps(world), encoding="utf-8")
    files = []
    for i, sc in enumerate(scripts):
        f = work / f"bagian{i + 1}.dsl"
        f.write_text(sc, encoding="utf-8")
        files.append(str(f))
    proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), str(wf), *files, "--oracle"],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO, check=False)
    if proc.returncode:
        raise RuntimeError(f"replay {work}: {proc.stderr[-800:]}")
    c = json.loads(proc.stdout)["combined"]
    return {"score": c["score"], "sim_seconds": c["sim_seconds"], "collisions": c["collisions"],
            "panels": f"{c['panels']['covered']}/{c['panels']['total']}",
            "defects": f"{c['defects']['found']}/{c['defects']['total']}",
            "wrong_marks": c["wrong_marks"], "safe_share": c["safe_share"]}


def _one(label: str, world: dict[str, Any], work: Path) -> dict[str, Any]:
    cl = _plan(world, "classical")
    rl = _plan(world, "rl")
    used = rl["meta"]["planner"] == "rl"
    row: dict[str, Any] = {"world": label, "rl_used": used, "guard": rl["meta"].get("rl_guard"),
                           "rl_note": [w for w in rl["warnings"] if "RL" in w],
                           "classical": _fly(work / label / "klasik", world, cl["scripts"])}
    row["rl"] = (_fly(work / label / "rl", world, rl["scripts"]) if used
                 else dict(row["classical"]))
    return row


def run(jobs: int) -> list[dict[str, Any]]:
    worlds = [(v, _stored(v)) for v in VARIANTS]
    for variant in ("gedung", "jembatan"):
        worlds += [(f"{variant}-{s}", _random_world(s, variant)) for s in SEEDS]
    work = OUT / "kerja_m5"
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        return list(ex.map(lambda lw: _one(lw[0], lw[1], work), worlds))


def table(rows: list[dict[str, Any]]) -> list[str]:
    out = [("| Dunia | Dipakai | Biaya graf RL / klasik | Skor RL / klasik | Waktu RL / klasik | "
            "Jarak aman RL / klasik | Panel, cacat, tanda salah, tabrakan RL |"),
           "|" + "---|" * 7]
    for r in rows:
        g = r["guard"] or {}
        rl, cl = r["rl"], r["classical"]
        cost = f"{g['rl']:.1f} / {g['classical']:.1f}" if g else "–"
        out.append(f"| {r['world']} | {'RL' if r['rl_used'] else 'klasik (pengaman)'} | {cost} | "
                   f"{rl['score']} / {cl['score']} | {rl['sim_seconds']:.1f} / "
                   f"{cl['sim_seconds']:.1f} s | {rl['safe_share']:.2f} / {cl['safe_share']:.2f} | "
                   f"{rl['panels']}, {rl['defects']}, {rl['wrong_marks']}, {rl['collisions']} |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args(argv)
    rows = run(args.jobs)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "m5_rl_vs_klasik.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
    used = [r for r in rows if r["rl_used"]]
    better = sum(r["rl"]["score"] > r["classical"]["score"] for r in used)
    worse = sum(r["rl"]["score"] < r["classical"]["score"] for r in used)
    def mean(k: str) -> float:
        return sum(r[k]["score"] for r in rows) / len(rows)

    lines = ["# M5: planner RL vs klasik, skor resmi simulator headless (Tahap 6)", "",
             ("Dibuat `python experiments/rl_m5_compare.py`. Dunia: 4 varian tersimpan dan dunia "
              "acak simulator seed 1000-1009 (gedung, jembatan), tidak dipakai latih. RL dipakai "
              "hanya bila biaya graf urutannya lebih rendah dari urutan klasik; selain itu rencana "
              "RL = rencana klasik. Rencana yang berbeda diterbangkan runner headless (detektor "
              "oracle)."), "", *table(rows), "",
             (f"RL dipakai di {len(used)}/{len(rows)} dunia; skor lebih tinggi {better}, lebih "
              f"rendah {worse}. Rata-rata skor semua dunia: RL {mean('rl'):.1f}, klasik "
              f"{mean('classical'):.1f}."), ""]
    (OUT / "m5_rl_vs_klasik.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
