"""Eksperimen routing: 3 ukuran masalah (10/30/60 node) x 3 seed x 3 metode + pembanding -> CSV.

Jalankan dari folder planning/:
    python experiments/run_routing.py                  # semua (butuh beberapa menit)
    python experiments/run_routing.py --cepat          # batas waktu SA/LS dipendekkan
    python experiments/run_routing.py --seeds 5 --ablasi   # 5 seed + metode ablasi nn_ls (Tahap 6)
Keluaran: experiments/results/routing_results.csv dan plot contoh (seed 0) di
experiments/results/plots/.

Pembangkit instans (ASUMSI, meniru contoh konfigurasi dunia): titik ambil acak di
x in [-40, 40], z in [-20, 20] (dekat H); titik antar acak di x in [-80, 80], z in [-140, -20];
satu zona noFly (-60,-72)-(-36,-48); radius ambil 3 m, antar 4 m; paket 1,5 kg.
Gap dihitung terhadap solusi pembanding terbaik (eksak bila n <= 8, selain itu SA);
OR-Tools tidak terpasang sehingga bukan pembandingnya.
"""
from __future__ import annotations

import argparse
import csv
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dronelab_planner.core.planner import Problem  # noqa: E402
from dronelab_planner.core.viz import plot_plan  # noqa: E402
from dronelab_planner.routing.clarke_wright import clarke_wright  # noqa: E402
from dronelab_planner.routing.model import RoutingInstance  # noqa: E402
from dronelab_planner.routing.ortools_ref import reference_solution  # noqa: E402
from dronelab_planner.routing.routing_planner import RoutingPlanner  # noqa: E402

SIZES = {"kecil": 10, "sedang": 30, "besar": 60}
SEEDS = (0, 1, 2)
METHODS = ("nearest_neighbor", "clarke_wright", "proposed")
# ablasi: perbaikan lokal dimulai dari Nearest Neighbor (bukan Clarke-Wright)
METHOD_CONFIG = {
    "nearest_neighbor": {"method": "nearest_neighbor"},
    "clarke_wright": {"method": "clarke_wright"},
    "proposed": {"method": "proposed"},
    "nn_ls": {"method": "proposed", "construct": "nearest_neighbor"},
}
ABLATION = ("nn_ls",)
NOFLY = {"min": [-60, -72], "max": [-36, -48]}
FIELDS = ("size", "n", "seed", "method", "total_distance", "time", "energy", "sorties", "refills",
          "vehicles_used", "violation_total", "feasible", "runtime_s", "ref_name",
          "ref_distance", "gap_pct")


def make_mission(n: int, seed: int) -> dict:
    """Bangun misi delivery acak dengan `n` node (deterministik terhadap seed)."""
    rng = random.Random(f"routing-{n}-{seed}")
    nodes = []
    for i in range(n):
        while True:
            drop = (rng.uniform(-80, 80), rng.uniform(-140, -20))
            if not (NOFLY["min"][0] - 2 <= drop[0] <= NOFLY["max"][0] + 2
                    and NOFLY["min"][1] - 2 <= drop[1] <= NOFLY["max"][1] + 2):
                break
        nodes.append({"id": i + 1,
                      "pickup": {"x": round(rng.uniform(-40, 40), 2),
                                 "z": round(rng.uniform(-20, 20), 2), "r": 3},
                      "drop": {"x": round(drop[0], 2), "z": round(drop[1], 2), "r": 4},
                      "payload_kg": 1.5})
    return {"scenario": "delivery", "nodes": nodes, "zones": {"no_fly": [NOFLY]}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cepat", action="store_true", help="batas waktu LS/SA lebih pendek")
    ap.add_argument("--seeds", type=int, default=len(SEEDS), help="jumlah seed (0..n-1)")
    ap.add_argument("--ablasi", action="store_true", help="tambah metode ablasi nn_ls")
    ap.add_argument("--ortools", action="store_true",
                    help="tambah metode 'ortools' (perlu `pip install ortools`); "
                         "hasil ke routing_results_ortools.csv")
    args = ap.parse_args()
    methods = METHODS + (ABLATION if args.ablasi else ())
    suffix = "_ablasi" if args.ablasi else ""
    if args.ortools:
        from dronelab_planner.routing.ortools_solver import ortools_available, ortools_order
        if not ortools_available():
            sys.exit("ortools belum terpasang: jalankan `pip install ortools` lalu ulangi.")
        methods = methods + ("ortools",)
        suffix += "_ortools"
    ls_t, sa_t = (3.0, 3.0) if args.cepat else (20.0, 20.0)

    rows: list[dict] = []
    out_dir = ROOT / "experiments" / "results"
    plot_dir = out_dir / "plots"
    plot_dir.mkdir(parents=True, exist_ok=True)

    for size, n in SIZES.items():
        for seed in range(args.seeds):
            problem = Problem.from_dict(make_mission(n, seed))
            inst = RoutingInstance(problem)
            ref_order, ref_name = reference_solution(inst, clarke_wright(inst), time_limit=sa_t,
                                                     seed=seed)
            ref_plan = inst.build_plan(ref_order)
            from dronelab_planner.core.metrics import compute_metrics
            ref_dist = compute_metrics(problem, ref_plan)["total_distance"]
            for method in methods:
                t0 = time.perf_counter()
                # pembanding OR-Tools (batas waktu = sa_t)
                if method == "ortools":
                    order = ortools_order(inst, time_limit=sa_t, seed=seed)
                    plan = inst.build_plan(order)
                    plan.metrics = compute_metrics(problem, plan)
                    plan.metrics["runtime_s"] = time.perf_counter() - t0
                else:
                    cfg = {**METHOD_CONFIG[method], "ls_time_limit": ls_t}
                    plan = RoutingPlanner(cfg).solve(problem)
                m = plan.metrics
                gap = 100.0 * (m["total_distance"] - ref_dist) / ref_dist
                rows.append({"size": size, "n": n, "seed": seed, "method": method,
                             "total_distance": round(m["total_distance"], 1),
                             "time": round(m["time"], 1), "energy": round(m["energy"], 1),
                             "sorties": m["sorties"], "refills": m["refills"],
                             "vehicles_used": m["vehicles_used"],
                             "violation_total": m["violation_total"],
                             "feasible": m["feasible"], "runtime_s": round(m["runtime_s"], 3),
                             "ref_name": ref_name, "ref_distance": round(ref_dist, 1),
                             "gap_pct": round(gap, 2)})
                print(f"{size:7s} seed={seed} {method:17s} jarak={m['total_distance']:8.1f} "
                      f"sortie={m['sorties']:2d} gap={gap:6.2f}% layak={m['feasible']} "
                      f"({time.perf_counter() - t0:.1f}s)", flush=True)
                if seed == 0 and not suffix and method in ("nearest_neighbor", "proposed"):
                    plot_plan(problem, plan, plot_dir / f"routing_{size}_{method}.png",
                              title=f"{size} ({n} node) - {method} - "
                                    f"{m['total_distance']:.0f} m, {m['sorties']} sortie")

    csv_path = out_dir / f"routing_results{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)

    print(f"\nRata-rata {args.seeds} seed (jarak m | gap % | sortie | runtime s):")
    for size in SIZES:
        for method in methods:
            sel = [r for r in rows if r["size"] == size and r["method"] == method]
            dist_mean = statistics.mean(r["total_distance"] for r in sel)
            print(f"{size:7s} {method:17s} {dist_mean:8.1f} | "
                  f"{statistics.mean(r['gap_pct'] for r in sel):6.2f} | "
                  f"{statistics.mean(r['sorties'] for r in sel):4.1f} | "
                  f"{statistics.mean(r['runtime_s'] for r in sel):6.2f}")
    print(f"\nTersimpan: {csv_path}")


if __name__ == "__main__":
    main()
