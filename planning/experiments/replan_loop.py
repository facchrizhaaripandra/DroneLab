"""R10 tahap 2: replan antar-bagian dari peta dosis nyata, dari skor resmi simulator.

Tiga cara terbang, semua dengan `params.wind` = angin run (R10 tahap 1):
  sekali     rencana awal saja (semua bagian)
  akhir      rencana awal, lalu satu rencana tambalan dari peta dosis sesudahnya
  antar      sesudah SETIAP bagian, `/plan` diminta lagi dengan `params.progress` (peta dosis
             dan detik sim sejauh ini). Bila ada tambalan yang sebanding waktunya, tambalan itu
             menggantikan sisa antrean; bila tidak, sisa antrean diteruskan. Paling banyak
             MAX_PARTS bagian
Peta dosis diambil dari replay headless (`replay_parts.mjs`, `combined.dose_grid`), yaitu angka
yang sama dengan skor M3 simulator. Simulator di browser belum mengirimnya (permintaan ke A).

    python experiments/replan_loop.py                     # 4 petak + lahan, angin 3 m/s x 4 arah
    python experiments/replan_loop.py --speeds 1.5,3,4.5 --dirs 45,225
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from dronelab_planner.integration.contract import plan_gateway  # noqa: E402
from dronelab_planner.rl.worlds import gateway_body  # noqa: E402
from random_worlds import REPO, plan_case  # noqa: E402
from wind_parity import test_worlds  # noqa: E402

MAX_PARTS = 8
MIN_GAIN = 0.5      # poin persen perkiraan tambahan cakupan agar tambalan masih diterbangkan
MODES = ("sekali", "akhir", "antar")
TIME_LIMIT_S = 30.0


def replay(world_file: str, files: list[str], wind: tuple[float, float]) -> dict[str, Any]:
    proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), world_file, *files,
                           "--wind", f"{wind[0]},{wind[1]}"],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"replay gagal: {proc.stderr[-800:]}")
    return json.loads(proc.stdout)


def _progress(grid: dict[str, Any], done: int, elapsed: float, battery: float
              ) -> dict[str, Any]:
    return {"part_done": done, "elapsed_s": round(elapsed, 1),
            "battery": round(min(100.0, max(0.0, battery)), 1),
            "dose_grid": {k: grid[k] for k in ("cell", "origin", "cols", "rows", "values")}}


def _gain(reply: dict[str, Any]) -> float:
    m = [re.search(r"cakupan sekarang ([\d.]+)%.*cakupan akhir ([\d.]+)%", x)
         for x in reply["warnings"]]
    m = [x for x in m if x]
    return float(m[0].group(2)) - float(m[0].group(1)) if m else 0.0


def fly(scenario: str, variant: str, label: str, world: dict, wind: tuple[float, float],
        mode: str, out_dir: Path, base_wind: bool = True) -> dict[str, Any]:
    """Satu penerbangan lengkap dengan cara `mode`; kembalikan ringkasan resmi gabungan.
    `base_wind=False`: rencana awal dibuat TANPA params.wind (seperti simulator sekarang), replan
    sudah tahu angin (params.progress dan params.wind dikirim bersama)."""
    # batas waktu planner dilonggarkan: replay sejajar berebut CPU, batas hanya membatalkan
    base = plan_case(scenario, variant, f"{label}|{mode}|{base_wind}", world, out_dir, wind,
                     base_wind,
                     {"time_limit_s": TIME_LIMIT_S})
    wf, stem = base["world_file"], Path(base["files"][0]).stem.rsplit("_", 1)[0]
    flown: list[str] = []
    todo = list(base["files"])
    replans = 0

    def ask(done: int, combined: dict[str, Any]) -> list[str]:
        nonlocal replans
        body = gateway_body(scenario, variant, world, wind={"speed": wind[0], "dir": wind[1]},
                            progress=_progress(combined["dose_grid"], done,
                                               combined["sim_seconds"],
                                               combined["battery_end"]),
                            time_limit_s=TIME_LIMIT_S)
        reply = plan_gateway(body)
        if not reply["scripts"] or _gain(reply) < MIN_GAIN:
            return []
        replans += 1
        files = []
        for i, part in enumerate(reply["scripts"]):
            f = out_dir / f"{stem}_r{replans}_{i + 1}.dsl"
            f.write_text(part + "\n", encoding="utf-8")
            files.append(str(f))
        return files

    if mode in ("sekali", "akhir"):
        flown = todo
        result = replay(wf, flown, wind)
        if mode == "akhir":
            extra = ask(len(flown), result["combined"])
            if extra:
                flown = flown + extra
                result = replay(wf, flown, wind)
    else:
        result = None
        while todo and len(flown) < MAX_PARTS:
            flown.append(todo.pop(0))
            result = replay(wf, flown, wind)
            # tambalan baru menggantikan sisa antrean; tanpa tambalan, antrean diteruskan
            todo = ask(len(flown), result["combined"]) or todo
        assert result is not None
    c = result["combined"]
    coll = sum(p.get("collisions", 0) for p in result["parts"])
    return {"world": f"{variant} {label}", "wind": list(wind), "mode": mode,
            "base_wind": base_wind, "parts": len(flown),
            "replans": replans, "coverage": c["coverage"], "nospray_l": c["nospray_l"],
            "waste": c["waste"], "run_score": c["score"], "completed": c["completed"],
            "time_s": c["sim_seconds"], "collisions": coll}


def run(speeds: list[float], dirs: list[float], out_dir: Path, workers: int,
        base_wind: bool = True) -> list[dict[str, Any]]:
    jobs = [(sc, var, label, w, (s, d), mode) for sc, var, label, w in test_worlds()
            for s in speeds for d in dirs for mode in MODES]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda j: fly(*j, out_dir, base_wind), jobs))


def table(rows: list[dict[str, Any]]) -> str:
    out = ["| Lahan | Angin (m/s, arah) | Cara | Bagian (replan) | Cakupan resmi | Terbuang | "
           "noSpray | Skor run | Waktu |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['world']} | {r['wind'][0]:g}, {r['wind'][1]:g} | {r['mode']} | "
                   f"{r['parts']} ({r['replans']}) | {100 * r['coverage']:.1f}% | "
                   f"{100 * r['waste']:.1f}% | {r['nospray_l']:.1f} L | {r['run_score']} | "
                   f"{r['time_s']:.0f} s |")
    return "\n".join(out)


def summary(rows: list[dict[str, Any]]) -> list[str]:
    out = []
    for mode in MODES:
        sel = [r for r in rows if r["mode"] == mode]
        cov = [r["coverage"] for r in sel]
        out.append(f"- {mode}: cakupan resmi rata-rata {100 * statistics.mean(cov):.1f}% "
                   f"(terendah {100 * min(cov):.1f}%), >= 98%: "
                   f"{sum(c >= 0.98 for c in cov)}/{len(sel)}, skor run rata-rata "
                   f"{statistics.mean(r['run_score'] for r in sel):.1f}, waktu rata-rata "
                   f"{statistics.mean(r['time_s'] for r in sel):.0f} s, noSpray "
                   f"{sum(r['nospray_l'] for r in sel):.1f} L, tabrakan "
                   f"{sum(r['collisions'] for r in sel)}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--speeds", default="3")
    ap.add_argument("--dirs", default="0,90,180,270")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--base-no-wind", action="store_true",
                    help="rencana awal tanpa params.wind (replan tetap dengan angin)")
    ap.add_argument("--out", default=str(HERE / "results" / "angin" / "kerja"))
    ap.add_argument("--json", default=str(HERE / "results" / "angin" / "replan.json"))
    args = ap.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = run([float(v) for v in args.speeds.split(",")],
               [float(v) for v in args.dirs.split(",")], out_dir, args.jobs,
               not args.base_no_wind)
    text = table(rows) + "\n\n" + "\n".join(summary(rows))
    print(text)
    Path(args.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    Path(args.json).with_suffix(".md").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
