"""R10 tahap 2: lajur tambalan dari keadaan nyata (peta dosis simulator).

Masukan: dosis per sel yang SUDAH jatuh di lahan (`params.progress.dose_grid`, dari model skor
simulator src/agri.js, tata letak i * rows + j). Keluaran: rencana yang hanya menyemprot sel
target yang dosisnya masih di bawah batas bawah (belum tersiram atau kurang karena angin/
simpangan), memakai mesin sapuan yang sama (zona noSpray, rintangan, kompensasi angin,
ancang-ancang, isi ulang tangki).

Cara menyusun:
1. sel kurang = sel target (bukan noSpray) dengan dosis < batas bawah;
2. untuk arah lajur 0° dan 90°, sel kurang dikelompokkan menjadi pita selebar jarak lajur
   (rakus dari tepi), satu lajur di tengah tiap pita; sepanjang lajur hanya potongan yang
   melewati sel kurang (celah <= MAX_GAP sel digabung);
3. tiap kandidat (arah, tinggi, kecepatan) dinilai model dosis DENGAN dosis awal; dipilih
   cakupan akhir terbaik, lalu jalur terpendek.
Sel yang sudah kelebihan dosis tidak bisa diperbaiki (cairan tidak bisa diambil lagi).
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import numpy as np

from dronelab_planner.core.metrics import assign_times, compute_metrics
from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.core.simdose import DoseGrid, disk_radius, simulate_dose
from dronelab_planner.coverage.boustrophedon import DEFAULT_LEAD, PIECE_OVERHEAD, _zones_on_grid
from dronelab_planner.coverage.sweep import SweepConfig, build_sweep_plan

MAX_GAP = 2                      # sel; celah sel cukup dosis di antara sel kurang yang digabung
ALTITUDES = (4.0, 5.0, 6.0)      # m, kandidat tinggi tambalan (amplop semprot 3-8 m)
SPEED_FACTORS = (1.0, 0.75)      # x kecepatan semprot; lebih lambat = dosis per lintasan lebih
SPACING_FACTOR = 0.75            # x diameter lingkaran semprot (sama dengan sapuan biasa)


def under_cells(problem: Problem, dose: np.ndarray) -> np.ndarray:
    """Mask (nx, nz) sel target yang dosisnya di bawah batas bawah."""
    p = problem.params()
    g = DoseGrid(problem.area, float(p["cell"]), problem.rects("no_spray"),
                 float(p["dose_lo"]), float(p["dose_hi"]))
    if dose.shape != g.dose.shape:
        raise ValueError(f"peta dosis {dose.shape} tidak cocok dengan grid lahan {g.dose.shape}")
    return (~g.nospray) & (dose < g.lo - 1e-9)


def coverage_now(problem: Problem, dose: np.ndarray) -> float:
    """Cakupan (%) peta dosis ini menurut aturan skor (sel target dengan dosis tepat)."""
    p = problem.params()
    g = DoseGrid(problem.area, float(p["cell"]), problem.rects("no_spray"),
                 float(p["dose_lo"]), float(p["dose_hi"]))
    g.dose = np.where(g.nospray, 0.0, dose)
    return float(g.summary()["coverage"])


def patch_lanes(problem: Problem, under: np.ndarray, angle: float, spacing: float
                ) -> list[list[tuple[tuple[float, float], tuple[float, float]]]]:
    """Lajur (0°: sejajar X, 90°: sejajar Z) yang menutup sel `under`."""
    p = problem.params()
    c = float(p["cell"])
    x0 = min(x for x, _ in problem.area)
    z0 = min(z for _, z in problem.area)
    ii, jj = np.nonzero(under)
    if len(ii) == 0:
        return []
    along_x = abs(angle) < 45.0
    # u = indeks sepanjang lajur, n = indeks tegak lurus
    us, ns = (ii, jj) if along_x else (jj, ii)
    band = max(1, int(math.floor(spacing / c + 1e-9)))
    left = sorted(set(int(n) for n in ns))
    lanes = []
    while left:
        n0 = left[0]
        rows = [n for n in left if n < n0 + band]
        left = [n for n in left if n >= n0 + band]
        pos = (min(rows) + max(rows) + 1) / 2.0          # tengah pita (satuan sel)
        cols = sorted(set(int(u) for u, n in zip(us, ns, strict=True) if int(n) in rows))
        runs: list[list[int]] = []
        for u in cols:
            if runs and u - runs[-1][1] <= MAX_GAP + 1:
                runs[-1][1] = u
            else:
                runs.append([u, u])
        segs = []
        for a, b in runs:
            ua, ub = a * c, (b + 1) * c                     # tepi sel, satuan meter
            if along_x:
                segs.append(((x0 + ua, z0 + pos * c), (x0 + ub, z0 + pos * c)))
            else:
                segs.append(((x0 + pos * c, z0 + ua), (x0 + pos * c, z0 + ub)))
        lanes.append(segs)
    return lanes


Lane = list[tuple[tuple[float, float], tuple[float, float]]]


def build_in_sorties(problem: Problem, cfg: SweepConfig, lanes: list[Lane],
                     fits: Callable[[Plan], bool]) -> Plan:
    """Rencana tambalan yang tiap sortinya (takeoff..land) lolos `fits` (mis. <= 60 pernyataan
    simulator: satu sortie tidak bisa dipecah ke dua skrip). Lajur dimasukkan berurutan ke sortie
    yang sama selama masih muat; bila satu lajur saja tidak muat, lajur itu tetap jadi sortie
    sendiri (pemanggil memberi peringatan)."""
    def build(group: list[Lane]) -> Plan:
        plan = build_sweep_plan(problem, replace(cfg, lanes=tuple(tuple(x) for x in group)))
        assert isinstance(plan, Plan)
        return plan

    whole = build(lanes)
    if fits(whole):
        return whole
    groups: list[list[Lane]] = []
    for lane in lanes:
        if groups and fits(build(groups[-1] + [lane])):
            groups[-1].append(lane)
        else:
            groups.append([lane])
    plans = [build(g) for g in groups]
    wps = [{k: v for k, v in w.items() if k != "t"} for p in plans for w in p.waypoints]
    timed = assign_times(wps, cfg.speed, problem.depot)
    meta = dict(plans[0].metadata, lane_count=len(lanes), patch_sorties=len(plans),
                spray_length=sum(p.metadata["spray_length"] for p in plans))
    return Plan.from_routes([timed], meta)


def plan_patch(problem: Problem, dose: np.ndarray, config: dict[str, Any] | None = None,
               fits: Callable[[Plan], bool] | None = None) -> tuple[Plan | None, dict[str, Any]]:
    """Rencana tambalan terbaik untuk peta dosis `dose` (liter per sel, bentuk (nx, nz)).

    `fits(plan)`: syarat tiap sortie (lihat `build_in_sorties`); None = tanpa syarat.
    Kembalikan (plan atau None bila tidak ada sel kurang, info {under, cells, coverage_now,
    coverage_after})."""
    config = config or {}
    p = problem.params()
    c = float(p["cell"])
    under = under_cells(problem, dose)
    info: dict[str, Any] = {"under": int(under.sum()), "coverage_now": coverage_now(problem, dose)}
    if not under.any():
        info["coverage_after"] = info["coverage_now"]
        return None, info
    speed = float(p["speed"])
    reserve = float(config.get("tank_reserve", 0.02))
    best: tuple[tuple, Plan, float] | None = None
    for alt in ALTITUDES:
        if not float(config.get("altitude_min", 3.0)) <= alt <= float(p["y_max"]):
            continue
        rr = disk_radius(alt, c)
        pad = rr - (c / 2.0 if _zones_on_grid(problem, c) else 0.0) + 0.05
        sp = SPACING_FACTOR * 2.0 * rr
        for angle in (0.0, 90.0):
            lanes = patch_lanes(problem, under, angle, sp)
            if not lanes:
                continue
            for f in SPEED_FACTORS:
                v = round(max(0.5, speed * f), 2)
                cfg = SweepConfig(angle, alt, v, False, reserve, spacing=sp,
                                  lead=float(config.get("lead", DEFAULT_LEAD)),
                                  zone_pad=max(pad, 0.05), piece_overhead=PIECE_OVERHEAD)
                plan = build_in_sorties(problem, cfg, lanes, fits or (lambda _: True))
                pp = dict(p, speed=v)
                d = simulate_dose(problem.area, problem.rects("no_spray"), pp, plan.waypoints,
                                  p.get("wind"), initial=dose)
                length = compute_metrics(problem, plan)["total_distance"]
                key = (d["empties"], -round(d["coverage"], 2), round(length, 1))
                if best is None or key < best[0]:
                    best = (key, plan, float(d["coverage"]))
    if best is None:
        info["coverage_after"] = info["coverage_now"]
        return None, info
    _, plan, after = best
    info["coverage_after"] = after
    plan.metadata.update({"method": "patch", "patch_under_cells": info["under"],
                          "coverage_now": info["coverage_now"], "coverage_after": after})
    return plan, info


__all__ = ["plan_patch", "patch_lanes", "under_cells", "coverage_now"]
