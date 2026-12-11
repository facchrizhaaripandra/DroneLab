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
from dronelab_planner.coverage.boustrophedon import (
    DEFAULT_LEAD,
    PIECE_OVERHEAD,
    _zones_on_grid,
    wind_axis,
)
from dronelab_planner.coverage.sweep import SweepConfig, build_sweep_plan

MAX_GAP = 2                      # sel; celah sel cukup dosis di antara sel kurang yang digabung
ALTITUDES = (3.0, 3.5, 4.0, 5.0, 6.0)  # m; 3 m: lingkaran 1,9 m < 2 m, tidak tumpah ke sel zona
SPEED_FACTORS = (1.0, 0.75)      # x kecepatan semprot; lebih lambat = dosis per lintasan lebih
SPACING_FACTOR = 0.75            # x diameter lingkaran semprot (sama dengan sapuan biasa)
# Skor M3 (src/scoring.js, bobot src/catalog.js): 40 x cakupan + 20 x efisiensi x cakupan + ...,
# efisiensi = 0,5 x faktor waktu (1 sampai acuan 300 s, turun linear ke 0 di 600 s)
#           + 0,5 x min(1, baterai / 40).
# Tambalan diterbangkan hanya bila perkiraan selisih skor run (`score_gain`) positif.
PAR_TIME_S = 300.0
# Baterai tidak diisi ulang di H selama run (src/main.js); tambalan yang memakai lebih dari sisa
# baterai dikurangi cadangan ini tidak dikirim (drone bisa jatuh di tengah tambalan).
BATTERY_RESERVE = 5.0          # %


def under_cells(problem: Problem, dose: np.ndarray) -> np.ndarray:
    """Mask (nx, nz) sel target yang dosisnya di bawah batas bawah."""
    p = problem.params()
    g = DoseGrid(problem.area, float(p["cell"]), problem.rects("no_spray"),
                 float(p["dose_lo"]), float(p["dose_hi"]))
    if dose.shape != g.dose.shape:
        raise ValueError(f"peta dosis {dose.shape} tidak cocok dengan grid lahan {g.dose.shape}")
    return (~g.nospray) & (dose < g.lo - 1e-9)


def score_gain(cov0: float, cov1: float, elapsed: float | None, patch_s: float,
               battery: float | None, drain: float) -> float:
    """Perkiraan selisih skor run M3 (poin) bila tambalan diterbangkan. Cakupan dalam persen.
    `elapsed` tidak diketahui: dianggap tepat di waktu acuan. `battery` tidak diketahui: komponen
    baterai dianggap tidak berubah (sudah di bawah 40 %)."""
    def tf(t: float) -> float:
        return min(1.0, max(0.0, 2.0 - t / PAR_TIME_S))

    def bf(b: float | None) -> float:
        return 0.0 if b is None else min(1.0, max(0.0, b / 40.0))

    e = PAR_TIME_S if elapsed is None else float(elapsed)
    b1 = None if battery is None else float(battery) - drain
    c0, c1 = cov0 / 100.0, cov1 / 100.0
    eff0 = 0.5 * tf(e) + 0.5 * bf(battery)
    eff1 = 0.5 * tf(e + patch_s) + 0.5 * bf(b1)
    return 40.0 * (c1 - c0) + 20.0 * (eff1 * c1 - eff0 * c0)


def coverage_now(problem: Problem, dose: np.ndarray) -> float:
    """Cakupan (%) peta dosis ini menurut aturan skor (sel target dengan dosis tepat)."""
    p = problem.params()
    g = DoseGrid(problem.area, float(p["cell"]), problem.rects("no_spray"),
                 float(p["dose_lo"]), float(p["dose_hi"]))
    g.dose = np.where(g.nospray, 0.0, dose)
    return float(g.summary()["coverage"])


def patch_lanes(problem: Problem, under: np.ndarray, angle: float, spacing: float
                ) -> list[list[tuple[tuple[float, float], tuple[float, float]]]]:
    """Lajur bersudut `angle` (derajat dari sumbu x, sama dengan `make_lanes`) yang menutup sel
    `under`. Pusat sel diproyeksikan ke (u sepanjang lajur, n tegak lurus); sel dengan n dalam
    satu jendela selebar max(cell/2, spacing - cell) menjadi satu lajur di tengahnya, dan
    sepanjang lajur hanya potongan yang melewati sel itu (celah <= MAX_GAP sel digabung)."""
    p = problem.params()
    c = float(p["cell"])
    x0 = min(x for x, _ in problem.area)
    z0 = min(z for _, z in problem.area)
    ii, jj = np.nonzero(under)
    if len(ii) == 0:
        return []
    th = math.radians(angle)
    cs, sn = math.cos(th), math.sin(th)
    xs, zs = x0 + (ii + 0.5) * c, z0 + (jj + 0.5) * c
    us, ns = cs * xs + sn * zs, -sn * xs + cs * zs
    window = max(c / 2.0, spacing - c)
    order = np.argsort(ns, kind="stable")
    lanes = []
    k = 0
    while k < len(order):
        n0 = ns[order[k]]
        band = [int(i) for i in order[k:] if ns[i] < n0 + window - 1e-9]
        k += len(band)
        pos = (min(ns[band]) + max(ns[band])) / 2.0
        runs: list[list[float]] = []
        for u in sorted(float(us[i]) for i in band):
            if runs and u - runs[-1][1] <= (MAX_GAP + 1) * c + 1e-9:
                runs[-1][1] = u
            else:
                runs.append([u, u])
        segs = []
        for ua, ub in runs:
            a, b = ua - c / 2.0, ub + c / 2.0
            segs.append(((cs * a - sn * pos, sn * a + cs * pos),
                         (cs * b - sn * pos, sn * b + cs * pos)))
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
        axis = wind_axis(p.get("wind"))
        for angle in ((axis,) if axis is not None else (0.0, 90.0)):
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
    info["patch_s"] = float(plan.waypoints[-1].get("t") or 0.0)
    drain = float(compute_metrics(problem, plan)["energy"])
    info["score_gain"] = score_gain(info["coverage_now"], after, config.get("elapsed_s"),
                                    info["patch_s"], config.get("battery"), drain)
    info["drain"] = drain
    battery = config.get("battery")
    info["battery_short"] = battery is not None and drain > float(battery) - BATTERY_RESERVE
    info["worth"] = info["score_gain"] > 0.0 and not info["battery_short"]
    plan.metadata.update({"method": "patch", "patch_under_cells": info["under"],
                          "coverage_now": info["coverage_now"], "coverage_after": after})
    return plan, info


__all__ = ["score_gain", "plan_patch", "patch_lanes", "under_cells", "coverage_now"]
