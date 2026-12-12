"""R10 tahap 1: paritas angin dan manfaat `params.wind`, dari skor resmi simulator.

Untuk tiap lahan uji dan tiap angin tetap (kecepatan x arah), rencana `/plan` dibuat dua kali:
tanpa angin (seperti sekarang: simulator tidak mengirimnya) dan dengan `params.wind` = angin yang
sama. Keduanya diterbangkan dan dinilai simulator dengan angin itu (`replay_parts.mjs --wind`).

  - Paritas: cakupan perkiraan model B (`compute_metrics`, angin sebenarnya) vs cakupan
    resmi, untuk KEDUA rencana. Toleransi sama dengan paritas RL: <= 5 poin persen.
  - Manfaat: cakupan resmi dengan vs tanpa `params.wind`.

    python experiments/wind_parity.py                       # 4 petak + lahan, 3 x 4 angin
    python experiments/wind_parity.py --speeds 3 --dirs 0,90 --jobs 6
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from dronelab_planner.core.metrics import compute_metrics  # noqa: E402
from dronelab_planner.core.planner import Problem  # noqa: E402
from dronelab_planner.integration.contract import (  # noqa: E402
    _solve_with_limit,
    prepare_gateway,
)
from dronelab_planner.integration.picks import field_candidates  # noqa: E402
from dronelab_planner.rl.worlds import gateway_body  # noqa: E402
from random_worlds import _load, run_many  # noqa: E402

TOL_PP = 5.0
# petak uji: 1 petak dekat H, 1 petak jauh, 2 petak (lajur panjang), 2 petak dengan rumah
PLOTS = (0, 9, 13, 16)


def test_worlds(plots: tuple[int, ...] = PLOTS) -> list[tuple[str, str, str, dict]]:
    sawah = field_candidates(_load("m3_agri", "sawah"))
    out = [("m3_agri", "sawah", f"petak {i + 1:02d}", sawah[i]) for i in plots]
    out.append(("m3_agri", "lahan", "tetap", _load("m3_agri", "lahan")))
    return out


def model_coverage(scenario: str, variant: str, world: dict, true_wind: dict[str, float],
                   send: bool) -> float:
    """Cakupan model B (sel dosis tepat) untuk rencana yang dikirim `/plan`, dinilai dengan angin
    SEBENARNYA (rencana tanpa angin juga dinilai berangin)."""
    params = {"wind": true_wind} if send else {}
    pre = prepare_gateway(gateway_body(scenario, variant, world, **params))
    plan = _solve_with_limit(pre.mission, pre.method, pre.options, pre.time_limit,
                             pre.postprocess)
    mission = dict(pre.mission, constraints={**pre.mission["constraints"], "wind": true_wind})
    return float(compute_metrics(Problem.from_dict(mission), plan)["coverage"]) / 100.0


def run(speeds: list[float], dirs: list[float], out_dir: Path, workers: int,
        plots: tuple[int, ...] = PLOTS) -> list[dict[str, Any]]:
    worlds = test_worlds(plots)
    jobs, keys = [], []
    for sc, var, label, w in worlds:
        for s in speeds:
            for d in dirs:
                for send in (False, True):
                    jobs.append((sc, var, label, w, (s, d), send))
                    keys.append((sc, var, label, w, {"speed": s, "dir": d}, send))
    runs = run_many(jobs, out_dir, workers)
    rows = []
    for (sc, var, label, w, wind, send), r in zip(keys, runs, strict=True):
        o = r["official"]
        rows.append({"world": f"{var} {label}", "wind": wind, "send_wind": send,
                     "official_coverage": o["coverage"], "nospray_l": o["nospray_l"],
                     "envelope": o["envelope"], "collisions": o["collisions"],
                     "completed": o["completed"], "run_score": o["run_score"],
                     "model_coverage": model_coverage(sc, var, w, wind, send),
                     "warnings": r["warnings"]})
    return rows


def _pct(v: float) -> str:
    return f"{100 * v:.1f}%"


def table(rows: list[dict[str, Any]]) -> str:
    out = ["| Lahan | Angin (m/s, arah) | Planner diberi angin | Cakupan resmi | Model B | "
           "Selisih (pp) | noSpray | Tabrakan | Skor run |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        gap = 100 * (r["model_coverage"] - r["official_coverage"])
        out.append(f"| {r['world']} | {r['wind']['speed']:g}, {r['wind']['dir']:g} | "
                   f"{'ya' if r['send_wind'] else 'tidak'} | {_pct(r['official_coverage'])} | "
                   f"{_pct(r['model_coverage'])} | {gap:+.1f} | {r['nospray_l']:.1f} L | "
                   f"{r['collisions']} | {r['run_score']} |")
    return "\n".join(out)


def summary(rows: list[dict[str, Any]]) -> list[str]:
    out = []
    for send in (False, True):
        sel = [r for r in rows if r["send_wind"] == send]
        gaps = [abs(r["model_coverage"] - r["official_coverage"]) * 100 for r in sel]
        bad = sum(g > TOL_PP for g in gaps)
        out.append(f"- Paritas, rencana {'dengan' if send else 'tanpa'} params.wind: selisih "
                   f"model-resmi rata-rata {statistics.mean(gaps):.1f} pp, terbesar "
                   f"{max(gaps):.1f} pp, {bad}/{len(sel)} di atas {TOL_PP:g} pp")
    for s in sorted({r["wind"]["speed"] for r in rows}):
        a = [r["official_coverage"] for r in rows if r["wind"]["speed"] == s and not r["send_wind"]]
        b = [r["official_coverage"] for r in rows if r["wind"]["speed"] == s and r["send_wind"]]
        na = sum(r["nospray_l"] for r in rows if r["wind"]["speed"] == s and not r["send_wind"])
        nb = sum(r["nospray_l"] for r in rows if r["wind"]["speed"] == s and r["send_wind"])
        out.append(f"- Angin {s:g} m/s: cakupan resmi tanpa params.wind {_pct(statistics.mean(a))} "
                   f"(terendah {_pct(min(a))}), dengan params.wind {_pct(statistics.mean(b))} "
                   f"(terendah {_pct(min(b))}); noSpray {na:.1f} L -> {nb:.1f} L")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--speeds", default="1.5,3,4.5")
    ap.add_argument("--dirs", default="0,90,180,270")
    ap.add_argument("--plots", default=",".join(str(i + 1) for i in PLOTS),
                    help="nomor petak sawah (1-24)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "angin" / "kerja"))
    ap.add_argument("--json", default=str(HERE / "results" / "angin" / "paritas.json"))
    args = ap.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    plots = tuple(int(v) - 1 for v in args.plots.split(","))
    rows = run([float(v) for v in args.speeds.split(",")], [float(v) for v in args.dirs.split(",")],
               out_dir, args.jobs, plots)
    text = table(rows) + "\n\n" + "\n".join(summary(rows))
    print(text)
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    Path(args.json).with_suffix(".md").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
