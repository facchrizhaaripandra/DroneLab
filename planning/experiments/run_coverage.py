"""Eksperimen coverage: 3 ukuran lahan x 3 seed x 2 metode -> CSV.

Jalankan dari folder planning/:
    python experiments/run_coverage.py              # sawah polos (kasus yang dipakai)
    python experiments/run_coverage.py --rumah 2    # + 2 zona no_spray acak per lahan (uji ekstra)
    python experiments/run_coverage.py --variasi --seeds 5   # posisi lahan beda tiap seed (Tahap 6)
    python experiments/run_coverage.py --variasi --ablasi    # + ablasi (sudut saja / tinggi saja)
Keluaran: experiments/results/coverage_results.csv dan plot contoh (seed 0) di
experiments/results/plots/. Penempatan rumah (bila ada) dibangkitkan dari seed;
depot tetap di (0, 0) dan lahan berada 40 m dari depot.
"""
from __future__ import annotations

import argparse
import csv
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dronelab_planner.core.factory import PlannerFactory  # noqa: E402
from dronelab_planner.core.viz import plot_plan  # noqa: E402

SIZES = {                      # nama: (lebar x, panjang z)
    "kecil": (30.0, 28.0),     # sama dengan lahan contoh "sawah"
    "sedang": (60.0, 50.0),
    "besar": (100.0, 60.0),
}
SEEDS = (0, 1, 2)
METHODS = ("lawnmower", "boustrophedon")
# Konfigurasi tiap metode. Ablasi memisahkan sumber penghematan metode usulan:
#   sudut_saja   = usulan tanpa mengubah ketinggian (tetap 4 m, hanya sudut dicari)
#   tinggi_saja  = usulan tanpa mengubah sudut (tetap 0 derajat, hanya ketinggian dicari)
METHOD_CONFIG = {
    "lawnmower": {"method": "lawnmower"},
    "boustrophedon": {"method": "boustrophedon"},
    "sudut_saja": {"method": "boustrophedon", "optimize_altitude": False},
    "tinggi_saja": {"method": "boustrophedon", "angles": [0.0]},
}
ABLATION = ("sudut_saja", "tinggi_saja")
HOUSE = (6.0, 8.0)             # ukuran rumah (x, z) seperti contoh konfigurasi
GAP = 40.0                     # jarak lahan dari depot (m)
FIELDS = ("size", "seed", "method", "coverage", "overlap", "dose_ok", "total_distance", "time",
          "energy", "turns", "refills", "spray_liters", "violation_total", "feasible",
          "altitude", "angle_deg", "speed", "runtime_s")


def make_mission(size: str, seed: int, n_house: int = 0, variasi: bool = False) -> dict:
    """Bangun misi spray: lahan persegi (+ n_house rumah acak yang tidak saling tumpang tindih).

    variasi=True (ASUMSI Tahap 6): tiap seed menggeser lahan: jarak dari depot 30-60 m dan
    geser samping -20..+20 m, supaya seed menghasilkan instans berbeda pada sawah polos.
    """
    w, h = SIZES[size]
    rng = random.Random(f"{size}-{seed}")
    gap, shift = GAP, 0.0
    if variasi:
        vr = random.Random(f"var-{size}-{seed}")
        gap, shift = round(vr.uniform(30.0, 60.0), 1), round(vr.uniform(-20.0, 20.0), 1)
    x0, z0 = -w + shift, -(gap + h)
    houses: list[dict] = []
    for _ in range(500):
        if len(houses) == n_house:
            break
        hx = rng.uniform(x0 + 3, x0 + w - 3 - HOUSE[0])
        hz = rng.uniform(z0 + 3, z0 + h - 3 - HOUSE[1])
        box = (hx, hz, hx + HOUSE[0], hz + HOUSE[1])
        if all(box[2] + 2 < o["min"][0] or o["max"][0] + 2 < box[0]
               or box[3] + 2 < o["min"][1] or o["max"][1] + 2 < box[1] for o in houses):
            houses.append({"min": [round(box[0], 2), round(box[1], 2)],
                           "max": [round(box[2], 2), round(box[3], 2)], "kind": "house"})
    return {"scenario": "spray", "area": {"min": [x0, z0], "max": [x0 + w, z0 + h]},
            "constraints": {"cell": 2}, "zones": {"no_spray": houses}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rumah", type=int, default=0,
                        help="jumlah rumah (zona no_spray) per lahan")
    parser.add_argument("--variasi", action="store_true",
                        help="geser posisi lahan per seed (ASUMSI Tahap 6)")
    parser.add_argument("--ablasi", action="store_true",
                        help="tambah metode ablasi (sudut_saja, tinggi_saja)")
    parser.add_argument("--seeds", type=int, default=len(SEEDS), help="jumlah seed (0..n-1)")
    args = parser.parse_args()
    n_house = args.rumah
    methods = METHODS + (ABLATION if args.ablasi else ())
    suffix = ("_variasi" if args.variasi else "") + (f"_rumah{n_house}" if n_house else "") \
        + ("_ablasi" if args.ablasi else "")
    out_dir = ROOT / "experiments" / "results"
    (out_dir / "plots").mkdir(parents=True, exist_ok=True)
    rows = []
    for size in SIZES:
        for seed in range(args.seeds):
            mission = make_mission(size, seed, n_house, args.variasi)
            for method in methods:
                planner, problem = PlannerFactory.from_mission(mission, METHOD_CONFIG[method])
                plan = planner.solve(problem)
                m = plan.metrics
                keys = ("coverage", "overlap", "dose_ok", "total_distance", "time", "energy",
                        "turns", "refills", "spray_liters", "violation_total", "feasible",
                        "runtime_s")
                rows.append({"size": size, "seed": seed, "method": method,
                             **{k: m[k] for k in keys},
                             "altitude": plan.metadata["altitude"],
                             "angle_deg": plan.metadata["angle_deg"],
                             "speed": round(plan.metadata["speed"], 3)})
                if seed == 0 and not suffix and method in METHODS:
                    plot_plan(problem, plan, out_dir / "plots" / f"{size}_{method}.png",
                              f"{size} / {method} (seed 0)")
    path = out_dir / f"coverage_results{suffix}.csv"
    with open(path, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=FIELDS)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    print(f"Disimpan: {path}\n")
    print(f"{'ukuran':8}{'metode':15}{'coverage%':>10}{'dose_ok%':>10}{'jarak(m)':>10}{'energi%':>9}"
          f"{'refill':>7}{'belok':>6}{'layak':>7}")
    for size in SIZES:
        for method in methods:
            sel = [r for r in rows if r["size"] == size and r["method"] == method]
            mean = lambda k, sel=sel: statistics.mean(r[k] for r in sel)  # noqa: E731
            ok = sum(1 for r in sel if r["feasible"])
            print(f"{size:8}{method:15}{mean('coverage'):10.1f}{mean('dose_ok'):10.1f}"
                  f"{mean('total_distance'):10.0f}{mean('energy'):9.1f}{mean('refills'):7.1f}"
                  f"{mean('turns'):6.0f}{ok:>5}/{len(sel)}")


if __name__ == "__main__":
    main()
