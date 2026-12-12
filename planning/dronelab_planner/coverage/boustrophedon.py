"""Usulan: boustrophedon dengan optimasi sudut sapuan, ketinggian, dan kecepatan.

Ruang pencarian (semua kombinasi dievaluasi penuh dengan `compute_metrics`):
- sudut sapuan: arah sisi polygon, 0°, 90°, dan kelipatan `angle_step` (bawaan 15°)
- ketinggian: `altitude_min`..`altitude_max` tiap `altitude_step` (bawaan 3..8 m, rentang
  "bagus" dari simulator); lebar semprot = clamp(0.8*y, 2, 7)
- ketinggian dibatasi agar dosis nominal berada di
  [dose_lo*(1+dose_margin), dose_hi*(1-dose_margin)] (bawaan margin 10%) selama kecepatan tetap
- kecepatan: TETAP = constraints["speed"] (simulator tidak bisa mengatur kecepatan);
  penyetelan kecepatan hanya aktif bila config["optimize_speed"] = True
- urutan lajur: dari sisi normal kecil atau besar
Rencana baseline ikut menjadi kandidat, sehingga hasil usulan tidak pernah lebih
buruk daripada baseline menurut kriteria pemilihan.

Kriteria (leksikografis, kecil lebih baik):
  (jumlah pelanggaran, kekurangan coverage thd `min_coverage`, kekurangan dosis benar
   thd `min_dose_ok`, objektif, belokan)
Coverage/dosis di atas ambang dianggap cukup, lalu dipilih yang paling hemat. Tanpa
ambang, rencana yang menambah coverage 1% bisa memboroskan hampir 50% baterai.
Ambang bawaan (98% dan 95%) adalah ASUMSI karena bobot sistem skor belum diketahui.
"""
from __future__ import annotations

import math
from typing import Any

from dronelab_planner.core.geometry import is_axis_aligned_rect
from dronelab_planner.core.metrics import compute_metrics, swath_width
from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.core.simdose import disk_radius
from dronelab_planner.coverage.lawnmower import plan_lawnmower
from dronelab_planner.coverage.sweep import SweepConfig, build_sweep_plan, choose_speed

OBJECTIVES = {"energy": "energy", "time": "time", "distance": "total_distance"}

# mode model simulator (constraints["spray_model"] = "sim"), dari percobaan replay tahap 4
DEFAULT_LEAD = 12.0                          # m ancang-ancang: arah hadap drone sudah lurus
DEFAULT_SPACING_FACTORS = (0.7, 0.75, 0.8)   # x diameter lingkaran semprot
PIECE_OVERHEAD = 0.5                         # s semprot tambahan per potongan (percepatan)
DEFAULT_LANE_PHASES = (0.0, 1 / 3, 2 / 3)    # geser lajur, pecahan jarak lajur
# R10: hembusan simulator (src/flight.js) mendorong drone bolak-balik searah angin. Lajur yang
# tegak lurus angin jadi bergoyang ke samping dan sel di antara lajur kurang dosis (petak 14,
# 4,5 m/s: 43 sel kurang); lajur sejajar angin hanya berubah kecepatan (2 sel). Model dosis tidak
# meniru hembusan, jadi arah lajur dipaksa sejajar angin mulai kecepatan ini.
WIND_ALIGN_MIN = 2.0                         # m/s; 1,5 m/s: arah bebas lebih baik (97,7 vs 98,4 %)


def wind_axis(wind: dict[str, Any] | None) -> float | None:
    """Sudut lajur (0..180, sumbu x = 0) yang sejajar arah tiup angin, atau None bila tenang."""
    if not wind or float(wind.get("speed") or 0.0) < WIND_ALIGN_MIN:
        return None
    d = math.radians(float(wind.get("dir", 0.0)))
    return round(math.degrees(math.atan2(-math.cos(d), math.sin(d))), 3) % 180.0


def _zones_on_grid(problem: Problem, cell: float) -> bool:
    """Tepi semua zona no_spray jatuh di garis grid sel lahan (seperti dunia simulator)."""
    xs = [x for x, _ in problem.area]
    zs = [z for _, z in problem.area]
    x0, z0 = min(xs), min(zs)

    def on(v: float, o: float) -> bool:
        k = (v - o) / cell
        return abs(k - round(k)) < 1e-6

    return all(on(r.min_x, x0) and on(r.max_x, x0) and on(r.min_z, z0) and on(r.max_z, z0)
               for r in problem.rects("no_spray"))


def candidate_angles(poly: list[tuple[float, float]], step_deg: float = 15.0) -> list[float]:
    """Sudut kandidat (0..180°): arah tiap sisi polygon, 0°, 90°, dan kelipatan step."""
    angles = {0.0, 90.0}
    for i, (x1, z1) in enumerate(poly):
        x2, z2 = poly[(i + 1) % len(poly)]
        if math.hypot(x2 - x1, z2 - z1) > 1e-9:
            angles.add(round(math.degrees(math.atan2(z2 - z1, x2 - x1)) % 180.0, 3))
    a = 0.0
    while a < 180.0 - 1e-9:
        angles.add(round(a, 3))
        a += step_deg
    return sorted(x for x in angles if x < 180.0)


def candidate_altitudes(y_max: float, lo: float, hi: float, step: float) -> list[float]:
    """Ketinggian kandidat dari lo sampai min(hi, y_max) (termasuk ujung)."""
    hi = min(hi, y_max)
    out, y = [], lo
    while y <= hi + 1e-9:
        out.append(round(y, 6))
        y += step
    return out or [min(lo, y_max)]


def score(m: dict[str, Any], objective: str = "energy",
          min_coverage: float = 98.0, min_dose_ok: float = 95.0) -> tuple:
    """Kunci pengurutan (kecil = lebih baik)."""
    return (m["violation_total"],
            round(max(0.0, min_coverage - m["coverage"]), 2),
            round(max(0.0, min_dose_ok - m["dose_ok"]), 2),
            round(m[OBJECTIVES[objective]], 3), m["turns"])


def plan_boustrophedon(problem: Problem, config: dict[str, Any] | None = None) -> Plan:
    """Cari rancangan sapuan terbaik; kembalikan Plan terbaik (+ info pencarian di metadata)."""
    config = config or {}
    objective = str(config.get("objective", "energy"))
    if objective not in OBJECTIVES:
        raise ValueError(f"objective harus salah satu dari {sorted(OBJECTIVES)}")
    params = problem.params()
    margin = float(config.get("dose_margin", 0.1))
    reserve = float(config.get("tank_reserve", 0.02))
    optimize_speed = bool(config.get("optimize_speed", False))
    sim_mode = params.get("spray_model") == "sim"
    # model simulator: cakupan = sel dosis tepat, jadi kejar 100% dulu baru hemat
    min_cov = float(config.get("min_coverage", 100.0 if sim_mode else 98.0))
    min_dose = float(config.get("min_dose_ok", 100.0 if sim_mode else 95.0))

    axis = wind_axis(params.get("wind")) if sim_mode else None
    if config.get("angles"):
        angles = [float(a) for a in config["angles"]]
    elif axis is not None:
        angles = [axis]                               # lajur sejajar angin (lihat WIND_ALIGN_MIN)
    elif sim_mode and is_axis_aligned_rect(problem.area):
        angles = [0.0, 90.0]                          # lahan persegi: lajur sejajar sisi
    else:
        angles = candidate_angles(problem.area, float(config.get("angle_step", 15.0)))
    if config.get("optimize_altitude", True):
        alts = candidate_altitudes(params["y_max"], float(config.get("altitude_min", 3.0)),
                                   float(config.get("altitude_max", 8.0)),
                                   float(config.get("altitude_step", 0.5)))
    else:
        alts = [float(params["altitude"])]
    if not optimize_speed and not sim_mode:
        # kecepatan tetap: buang ketinggian yang dosis nominalnya terlalu dekat ke batas
        # [dose_lo, dose_hi] (margin keamanan, karena hitungan dosis simulator belum terverifikasi)
        lo, hi = params["dose_lo"] * (1.0 + margin), params["dose_hi"] * (1.0 - margin)
        safe = [a for a in alts
                if lo <= params["flow"] / (swath_width(a) * params["speed"]) <= hi]
        alts = safe or alts

    best: tuple[tuple, Plan, dict[str, Any]] | None = None
    evaluated = 0

    def consider(plan: Plan) -> None:
        nonlocal best, evaluated
        m = compute_metrics(problem, plan)
        evaluated += 1
        key = score(m, objective, min_cov, min_dose)
        if best is None or key < best[0]:
            best = (key, plan, m)

    if axis is None:
        consider(plan_lawnmower(problem, config))      # baseline ikut berlomba (arah tetap)
    if sim_mode:
        # model simulator: jarak lajur = pecahan diameter lingkaran semprot, ancang-ancang di
        # depan tiap lajur, zona no_spray diperluas sejauh lingkaran semprot (dikurangi
        # setengah sel bila tepi zona sejajar grid). Dosis dinilai oleh core/simdose.py.
        cell = float(params["cell"])
        speed = float(params["speed"])
        lead = float(config.get("lead", DEFAULT_LEAD))
        factors = [float(f) for f in config.get("spacing_factors", DEFAULT_SPACING_FACTORS)]
        phases = [float(p) for p in config.get("lane_phases", DEFAULT_LANE_PHASES)]
        for alt in alts:
            rr = disk_radius(alt, cell)
            pad = rr - (cell / 2.0 if _zones_on_grid(problem, cell) else 0.0) + 0.05
            for fac in factors:
                sp = fac * 2.0 * rr
                for ang in angles:
                    for ph in phases:
                        for rev in (False, True):
                            consider(build_sweep_plan(problem, SweepConfig(
                                ang, alt, speed, rev, reserve, spacing=sp, lead=lead,
                                zone_pad=max(pad, 0.05), piece_overhead=PIECE_OVERHEAD,
                                shift=ph * sp)))
        alts = []
    for alt in alts:
        speed = choose_speed(params, alt, tune=optimize_speed, margin=margin)
        for ang in angles:
            for rev in (False, True):
                consider(build_sweep_plan(problem, SweepConfig(ang, alt, speed, rev, reserve)))

    assert best is not None
    _, plan, _ = best
    plan.metadata.update({"method": "boustrophedon", "objective": objective,
                          "candidates_evaluated": evaluated})
    return plan
