"""R10-3: RL vs klasik M3 dari skor resmi simulator pada semua calon petak sawah + lahan, tenang
dan berangin, beberapa seed hembusan.

    python experiments/rl_compare_wind.py                 # bobot di planning/models/
    python experiments/rl_compare_wind.py --models folder --jobs 6

Tiap dunia (24 petak sawah dari `random_worlds.cases`, lahan tetap) x angin (tenang, 3 m/s ke 90°,
4,5 m/s ke 225°; planner diberi tahu angin lewat `params.wind`) x planner (`params.planner`
classical, rl): `/plan` dalam proses -> skrip -> semua bagian diterbangkan sebagai satu run
(`replay_parts.mjs`, skor `combined`). Berangin: diterbangkan dengan `--seeds` seed hembusan
(browser mengundi hembusan per run) dan dirata-rata. Kolom skor = skor run resmi simulator.
Hasil: experiments/results/rl/rl_vs_klasik_angin.md dan .json.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import random_worlds as rw  # noqa: E402
from rl_compare import official  # noqa: E402

REPO = HERE.parent.parent
RESULTS = HERE / "results" / "rl"
WINDS: tuple[tuple[float, float] | None, ...] = (None, (3.0, 90.0), (4.5, 225.0))
SEED_STEP = 7.3          # sama dengan rl_parity.py


def _fly(job: tuple[str, Any, str, dict[str, Any]], seeds: int) -> dict[str, Any]:
    planner, wind, label, run = job
    per_seed = []
    for k in range(seeds if wind else 1):
        extra = ["--wind", f"{wind[0]},{wind[1]},{k * SEED_STEP:g}"] if wind else []
        proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), run["world_file"],
                               *run["files"], *extra], capture_output=True, text=True,
                              encoding="utf-8", cwd=REPO, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"replay {label} gagal: {proc.stderr[-800:]}")
        per_seed.append(official(dict(run, replay=json.loads(proc.stdout))))
    first = per_seed[0]
    return {"planner": planner, "wind": list(wind) if wind else None, "label": label,
            "planner_used": first["planner_used"], "model_version": first["model_version"],
            "warnings": [w for w in run["warnings"] if "RL" in w],
            "score": statistics.mean(o["run_score"] or 0 for o in per_seed),
            "scores": [o["run_score"] for o in per_seed],
            "coverage": statistics.mean(o["coverage"] for o in per_seed),
            "time_s": statistics.mean(o["time_s"] for o in per_seed),
            "nospray_l": sum(o["nospray_l"] for o in per_seed),
            "collisions": sum(o["collisions"] for o in per_seed),
            "completed": all(o["completed"] for o in per_seed)}


def run(out_dir: Path, seeds: int, jobs: int) -> list[dict[str, Any]]:
    cases = rw.cases(0, m3=True, m4=False)
    planned = []
    for planner in ("classical", "rl"):
        folder = out_dir / planner
        folder.mkdir(parents=True, exist_ok=True)
        extra = {"planner": "rl"} if planner == "rl" else {}
        for wind in WINDS:
            for sc, var, label, world in cases:
                planned.append((planner, wind, label,
                                rw.plan_case(sc, var, label, world, folder, wind, bool(wind),
                                             extra)))
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        return list(pool.map(lambda j: _fly(j, seeds), planned))


def _wind_name(w: list[float] | None) -> str:
    return "tenang" if not w else f"{w[0]:g} m/s ke {w[1]:g}°"


def table(rows: list[dict[str, Any]]) -> list[str]:
    head = ("| Angin | Planner | Skor sawah rata-rata (terendah) | Cakupan sawah | Skor lahan | "
            "RL dipakai | RL − klasik per dunia: lebih baik / sama / lebih buruk (> 0,5 poin) | "
            "Rata-rata selisih | Tabrakan | noSpray (L) |")
    out = [head, "|" + "---|" * 10]
    for w in WINDS:
        wl = list(w) if w else None
        base = {r["label"]: r for r in rows if r["planner"] == "classical" and r["wind"] == wl}
        for planner in ("classical", "rl"):
            rs = [r for r in rows if r["planner"] == planner and r["wind"] == wl]
            saw = [r for r in rs if r["label"] != "tetap"]
            lahan = next(r for r in rs if r["label"] == "tetap")
            used = sum(r["planner_used"] == "rl" for r in rs)
            if planner == "rl":
                d = [r["score"] - base[r["label"]]["score"] for r in rs]
                cmp = (f"{sum(x > 0.5 for x in d)} / {sum(abs(x) <= 0.5 for x in d)} / "
                       f"{sum(x < -0.5 for x in d)}")
                mean_d = f"{statistics.mean(d):+.2f}"
            else:
                cmp, mean_d = "–", "–"
            out.append(f"| {_wind_name(wl)} | {planner} | "
                       f"{statistics.mean(r['score'] for r in saw):.2f} "
                       f"({min(r['score'] for r in saw):.0f}) | "
                       f"{100 * statistics.mean(r['coverage'] for r in saw):.1f}% | "
                       f"{lahan['score']:.1f} | {used}/{len(rs)} | {cmp} | {mean_d} | "
                       f"{sum(r['collisions'] for r in rs)} | "
                       f"{sum(r['nospray_l'] for r in rs):.1f} |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--models", default=None, help="folder bobot (bawaan planning/models)")
    ap.add_argument("--seeds", type=int, default=3, help="seed hembusan per kasus berangin")
    ap.add_argument("--jobs", type=int, default=6, help="replay sejajar")
    ap.add_argument("--work", default=str(HERE / "results" / "acak" / "rl_angin"),
                    help="folder dunia dan skrip")
    ap.add_argument("--out", default=str(RESULTS))
    args = ap.parse_args(argv)
    if args.models:
        os.environ["DRONELAB_RL_MODELS"] = str(Path(args.models).resolve())
    rows = run(Path(args.work), args.seeds, args.jobs)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "rl_vs_klasik_angin.json").write_text(
        json.dumps({"seeds": args.seeds, "rows": rows}, indent=1, ensure_ascii=False),
        encoding="utf-8")
    versions = sorted({r["model_version"] for r in rows if r["model_version"]})
    allrl = [r["score"] - next(b["score"] for b in rows if b["planner"] == "classical"
                               and b["wind"] == r["wind"] and b["label"] == r["label"])
             for r in rows if r["planner"] == "rl"]
    intro = ("Dibuat oleh `python experiments/rl_compare_wind.py`. 24 calon petak sawah + lahan "
             f"tetap; berangin dirata-rata {args.seeds} seed hembusan. Skor = skor run resmi "
             "(semua bagian satu run). \"RL dipakai\": rencana yang lolos pengaman "
             "(`rl/planner.py`: perkiraan skor RL harus lebih tinggi dari urutan klasik); "
             "sisanya rencana klasik.")
    total = (f"Semua {len(allrl)} kasus: rata-rata selisih RL − klasik "
             f"{statistics.mean(allrl):+.2f} poin, lebih baik {sum(x > 0.5 for x in allrl)}, "
             f"lebih buruk {sum(x < -0.5 for x in allrl)}.")
    md = [f"# RL vs klasik M3 berangin: skor run resmi simulator ({', '.join(versions)})", "",
          intro, "", *table(rows), "", total, ""]
    (out / "rl_vs_klasik_angin.md").write_text("\n".join(md), encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
