"""Pembangun jalur sapuan (lajur sejajar), dipakai bersama oleh baseline & usulan.

Alur:
1. Buat lajur sejajar arah `angle_deg`; jarak antar lajur <= lebar semprot.
2. Potong tiap lajur dengan polygon lahan (scanline) dan dengan zona no_spray
   (zona diperluas setengah lebar semprot agar tepi semprotan tidak masuk zona).
3. Kunjungi lajur berurutan; arah tiap lajur dipilih dari ujung yang terdekat,
   sehingga otomatis bolak-balik (boustrophedon).
4. Bila tangki tidak cukup: semprot sampai habis, terbang ke H, mendarat, isi
   ulang, lalu kembali ke titik terakhir dan lanjut.

Keterbatasan (lihat docs/asumsi.md): perpindahan antar lajur dan ke H berupa garis
lurus; zona no_fly TIDAK dihindari pada skenario spray (dilaporkan sebagai
pelanggaran oleh metrik).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from dronelab_planner.core.geometry import (
    Point,
    Rect,
    dist2d,
    horizontal_intervals,
    segment_rect_interval,
)
from dronelab_planner.core.metrics import assign_times, swath_width
from dronelab_planner.core.planner import Plan, Problem, Waypoint, make_wp

Segment = tuple[Point, Point]

MIN_STEP = 0.5          # m; sisa tangki di bawah ini dianggap kosong
MIN_PIECE = 0.05        # m; potongan lajur lebih pendek dibuang
ZONE_MARGIN = 0.05      # m; tambahan di luar setengah lebar semprot


@dataclass(frozen=True)
class SweepConfig:
    """Parameter satu rancangan sapuan."""

    angle_deg: float            # arah lajur terhadap sumbu x (0 = sejajar X)
    altitude: float             # ketinggian semprot (m)
    speed: float                # kecepatan semprot (m/s)
    reverse_order: bool = False  # False: lajur dari normal kecil ke besar
    tank_reserve: float = 0.02   # sisa tangki yang tidak dipakai (pecahan)


def choose_speed(params: dict, altitude: float, tune: bool, margin: float = 0.1) -> float:
    """Kecepatan semprot.

    tune=False: pakai `speed` apa adanya (baseline).
    tune=True : secepat mungkin (<= `speed`) selama dosis = flow/(lebar*v) tidak
    turun di bawah dose_lo*(1+margin). Terbang lebih cepat berarti jalur lebih
    singkat dan cairan lebih hemat.
    """
    v = float(params["speed"])
    if not tune:
        return v
    w = swath_width(altitude)
    v_max = params["flow"] / (w * params["dose_lo"] * (1.0 + margin))
    return min(v, v_max)


def inflate(r: Rect, d: float) -> Rect:
    """Perbesar rect sejauh d ke semua sisi."""
    return Rect(r.min_x - d, r.min_z - d, r.max_x + d, r.max_z + d)


def make_lanes(poly: list[Point], angle_deg: float, swath: float,
               overlap_ratio: float) -> list[list[Segment]]:
    """Lajur-lajur sapuan; tiap lajur = daftar segmen (satu per irisan dengan polygon).

    Lajur berjarak tepat swath*(1-overlap_ratio) (bawaan: selebar semprot, tanpa
    tumpang tindih agar dosis tidak berlipat). Jumlah lajur k = minimum yang menutup
    seluruh lebar lahan; kelebihan lebar dibagi sama ke kedua tepi (lajur terluar
    sedikit melebar keluar lahan, tetapi garis tengahnya tetap di dalam lahan).
    """
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    uv = [(c * x + s * z, -s * x + c * z) for x, z in poly]
    n_min = min(n for _, n in uv)
    n_max = max(n for _, n in uv)
    width = n_max - n_min
    spacing = swath * (1.0 - overlap_ratio)
    mid = (n_min + n_max) / 2.0
    if width <= swath:
        positions = [mid]
    else:
        k = math.ceil((width - swath) / spacing - 1e-9) + 1
        first = mid - (k - 1) * spacing / 2.0
        positions = [min(max(first + i * spacing, n_min + 1e-6), n_max - 1e-6) for i in range(k)]

    lanes: list[list[Segment]] = []
    for pos in positions:
        segs: list[Segment] = []
        for u0, u1 in horizontal_intervals(uv, pos):
            if u1 - u0 > 1e-6:
                segs.append(((c * u0 - s * pos, s * u0 + c * pos),
                             (c * u1 - s * pos, s * u1 + c * pos)))
        if segs:
            lanes.append(segs)
    return lanes


def split_by_rects(a: Point, b: Point, rects: list[Rect]) -> list[Segment]:
    """Potong segmen a-b dengan membuang bagian yang berada di dalam `rects`."""
    cuts = []
    for r in rects:
        iv = segment_rect_interval(a, b, r)
        if iv is not None and iv[1] - iv[0] > 1e-9:
            cuts.append(iv)
    cuts.sort()

    def at(t: float) -> Point:
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))

    pieces: list[Segment] = []
    t = 0.0
    for t0, t1 in cuts:
        if t0 > t:
            pieces.append((at(t), at(t0)))
        t = max(t, t1)
    if t < 1.0:
        pieces.append((at(t), at(1.0)))
    return [p for p in pieces if dist2d(*p) >= MIN_PIECE]


def build_sweep_plan(problem: Problem, cfg: SweepConfig) -> Plan:
    """Susun jalur lengkap: takeoff, sapuan, refill saat perlu, pulang, mendarat."""
    params = problem.params()
    y, v = cfg.altitude, cfg.speed
    w = swath_width(y)
    depot = problem.depot
    cap = float(params["tank_capacity"]) * (1.0 - cfg.tank_reserve)
    liters_per_m = float(params["flow"]) / v
    if cap / liters_per_m < 2 * MIN_STEP:
        raise ValueError("tank_capacity terlalu kecil untuk menyemprot satu lajur pendek")

    zones = [inflate(r, w / 2.0 + ZONE_MARGIN) for r in problem.rects("no_spray")]
    lanes = make_lanes(problem.area, cfg.angle_deg, w, float(params["overlap_ratio"]))
    if cfg.reverse_order:
        lanes.reverse()

    wps: list[Waypoint] = [make_wp(depot[0], depot[1], y, "takeoff")]
    state = {"pos": depot, "tank": cap, "refills": 0, "spray_len": 0.0}

    def refill_trip() -> None:
        """Pulang ke H, mendarat, isi tangki, lepas landas lagi."""
        if dist2d(state["pos"], depot) > 1e-9:
            wps.append(make_wp(depot[0], depot[1], y, "goto"))
        wps.append(make_wp(depot[0], depot[1], 0.0, "land"))
        wps.append(make_wp(depot[0], depot[1], 0.0, "refill"))
        wps.append(make_wp(depot[0], depot[1], y, "takeoff"))
        state["pos"], state["tank"] = depot, cap
        state["refills"] += 1

    def spray_piece(p: Point, q: Point) -> None:
        start, remaining = p, dist2d(p, q)
        ux, uz = (q[0] - p[0]) / remaining, (q[1] - p[1]) / remaining
        while True:
            need = remaining * liters_per_m
            if need <= state["tank"] + 1e-9:
                wps.append(make_wp(start[0], start[1], y, "spray", "on"))
                wps.append(make_wp(q[0], q[1], y, "spray", "off"))
                state["tank"] -= need
                state["pos"] = q
                state["spray_len"] += remaining
                return
            reach = state["tank"] / liters_per_m
            if reach > MIN_STEP:
                x = (start[0] + ux * reach, start[1] + uz * reach)
                wps.append(make_wp(start[0], start[1], y, "spray", "on"))
                wps.append(make_wp(x[0], x[1], y, "spray", "off"))
                state["spray_len"] += reach
                remaining -= reach
                start = x
                state["pos"] = x
            refill_trip()

    for lane in lanes:
        pieces: list[Segment] = []
        for a, b in lane:
            pieces.extend(split_by_rects(a, b, zones))
        if not pieces:
            continue
        if dist2d(state["pos"], pieces[-1][1]) < dist2d(state["pos"], pieces[0][0]):
            pieces = [(q, p) for p, q in reversed(pieces)]  # balik arah lajur
        for p, q in pieces:
            spray_piece(p, q)

    if dist2d(state["pos"], depot) > 1e-9:
        wps.append(make_wp(depot[0], depot[1], y, "goto"))
    wps.append(make_wp(depot[0], depot[1], 0.0, "land"))

    timed = assign_times(wps, v, depot)
    return Plan.from_routes([timed], {
        "angle_deg": cfg.angle_deg, "altitude": y, "speed": v, "swath_width": w,
        "lane_count": len(lanes), "reverse_order": cfg.reverse_order,
        "spray_length": state["spray_len"], "dose_nominal": float(params["flow"]) / (w * v),
        "refills_planned": state["refills"],
    })
