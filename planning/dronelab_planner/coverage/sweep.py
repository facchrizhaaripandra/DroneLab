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
from dataclasses import asdict, dataclass

from dronelab_planner.core.geometry import (
    Point,
    Rect,
    dist2d,
    horizontal_intervals,
    segment_hits_rect,
    segment_rect_interval,
)
from dronelab_planner.core.metrics import assign_times, swath_width
from dronelab_planner.core.planner import Plan, Problem, Waypoint, make_wp
from dronelab_planner.core.simdose import (
    SAMPLE_DT,
    segment_time,
    upwind_speed,
    wind_drift,
)

Segment = tuple[Point, Point]

MIN_STEP = 0.5          # m; sisa tangki di bawah ini dianggap kosong
MIN_PIECE = 0.05        # m; potongan lajur lebih pendek dibuang
ZONE_MARGIN = 0.05      # m; tambahan di luar setengah lebar semprot
LEAD_GAP = 1.0          # m; jarak tambahan dari rintangan untuk jalur ancang-ancang (transit)
ZONE_END_TRIM = 0.35    # m; ujung lajur yang berhenti di tepi zona dipendekkan (mode simulator)


@dataclass(frozen=True)
class SweepConfig:
    """Parameter satu rancangan sapuan."""

    angle_deg: float            # arah lajur terhadap sumbu x (0 = sejajar X)
    altitude: float             # ketinggian semprot (m)
    speed: float                # kecepatan semprot (m/s)
    reverse_order: bool = False  # False: lajur dari normal kecil ke besar
    tank_reserve: float = 0.02   # sisa tangki yang tidak dipakai (pecahan)
    # mode model simulator (lihat core/simdose.py); nilai bawaan = perilaku lama
    spacing: float | None = None   # jarak antar lajur (m); None = lebar semprot*(1-overlap)
    lead: float = 0.0              # titik ancang-ancang sejauh ini sebelum awal tiap lajur (m)
    zone_pad: float | None = None  # perluasan zona no_spray (m); None = setengah lebar semprot
    piece_overhead: float = 0.0    # detik semprot tambahan per potongan lajur (percepatan)
    shift: float = 0.0             # geser semua lajur tegak lurus arah sapuan (m)
    # urutan kunjungan dari luar (planner RL): ((indeks lajur, dibalik), ...) atas daftar
    # `sweep_lanes`; None = urutan sapuan biasa dengan arah dari ujung terdekat
    order: tuple[tuple[int, bool], ...] | None = None
    # lajur dari luar (R10 tambalan): tiap lajur = daftar segmen ((x, z), (x, z)) di tempat
    # semprot jatuh; menggantikan lajur sapuan biasa (zona, angin, ancang-ancang tetap berlaku)
    lanes: tuple[tuple[tuple[tuple[float, float], tuple[float, float]], ...], ...] | None = None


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
               overlap_ratio: float, shift: float = 0.0) -> list[list[Segment]]:
    """Lajur-lajur sapuan; tiap lajur = daftar segmen (satu per irisan dengan polygon).

    Lajur berjarak tepat swath*(1-overlap_ratio) (bawaan: selebar semprot, tanpa
    tumpang tindih agar dosis tidak berlipat). Jumlah lajur k = minimum yang menutup
    seluruh lebar lahan; kelebihan lebar dibagi sama ke kedua tepi (lajur terluar
    sedikit melebar keluar lahan, tetapi garis tengahnya tetap di dalam lahan).
    `shift` (m) menggeser semua lajur tegak lurus arah sapuan; lajur yang tergeser keluar
    diganti lajur di tepi seberang (dipakai untuk menyelaraskan lajur dengan tepi zona).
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
        if shift:
            raw = [first + shift + i * spacing for i in range(-1, k + 1)]
            raw = [p for p in raw if n_min - spacing / 2 < p < n_max + spacing / 2]
            positions = []
            for p in raw:
                p = min(max(p, n_min + 1e-6), n_max - 1e-6)
                if not positions or p - positions[-1] > spacing / 2:
                    positions.append(p)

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


def _trim_zone_ends(p: Point, q: Point, nospray: list[Rect]
                    ) -> tuple[Point, Point] | tuple[None, None]:
    """Pendekkan ujung potongan p-q yang berhenti di tepi zona no_spray (yang sudah diperluas)
    sejauh ZONE_END_TRIM: drone melewati titik akhir ~0,3 m dan bisa mulai menyemprot ~0,25 m
    sebelum titik awal, jadi semprotan bisa jatuh di sel zona terlarang.
    Pemendekan tambahan untuk ujung yang searah angin sudah dicoba (2026-12-14) dan menurunkan
    skor resmi lahan 2-2,6 poin, jadi tidak dipakai (docs/angin.md)."""
    d = dist2d(p, q)
    ux, uz = (q[0] - p[0]) / d, (q[1] - p[1]) / d
    def at_zone(pt: Point) -> bool:
        return any(inflate(r, 1e-6).contains(*pt) for r in nospray)

    t0 = ZONE_END_TRIM if at_zone(p) else 0.0
    t1 = ZONE_END_TRIM if at_zone(q) else 0.0
    if d - t0 - t1 < MIN_STEP:
        return None, None
    return (p[0] + ux * t0, p[1] + uz * t0), (q[0] - ux * t1, q[1] - uz * t1)


def sweep_lanes(problem: Problem, cfg: SweepConfig) -> list[list[Segment]]:
    """Lajur yang akan disemprot (tiap lajur = potongan berurutan, arah maju), sesudah dipotong
    zona dan digeser angin. Indeks daftar ini dipakai `SweepConfig.order`."""
    return build_sweep_plan(problem, cfg, lanes_only=True)  # type: ignore[return-value]


def build_sweep_plan(problem: Problem, cfg: SweepConfig,
                     lanes_only: bool = False) -> Plan | list[list[Segment]]:
    """Susun jalur lengkap: takeoff, sapuan, refill saat perlu, pulang, mendarat."""
    params = problem.params()
    y, v = cfg.altitude, cfg.speed
    w = swath_width(y)
    depot = problem.depot
    cap = float(params["tank_capacity"]) * (1.0 - cfg.tank_reserve)
    liters_per_m = float(params["flow"]) / v
    overhead = float(params["flow"]) * cfg.piece_overhead       # liter tambahan per potongan
    if (cap - overhead) / liters_per_m < 2 * MIN_STEP:
        raise ValueError("tank_capacity terlalu kecil untuk menyemprot satu lajur pendek")

    pad = w / 2.0 + ZONE_MARGIN if cfg.zone_pad is None else cfg.zone_pad
    drift = wind_drift(params.get("wind"), y) if cfg.piece_overhead > 0 else (0.0, 0.0)
    nospray = [inflate(r, pad) for r in problem.rects("no_spray")]
    zones = list(nospray)
    # rintangan padat setinggi lajur (zona "obstacle": {min, max, bottom, top}, sudah termasuk
    # jarak aman): lajur dipotong di sana; sel di bawahnya tetap target semprot
    # lajur dihitung di tempat semprot jatuh, jadi rintangan (tempat drone terbang) ikut digeser
    # searah hanyutan angin
    dx, dz = drift
    obstacles = [Rect(r.min_x + dx, r.min_z + dz, r.max_x + dx, r.max_z + dz)
                 for r in (Rect.from_dict(z) for z in problem.zones.get("obstacle", [])
                           if float(z.get("bottom", 0.0)) < y < float(z.get("top", math.inf)))]
    zones += obstacles

    def blocked_leads(pieces: list[Segment]) -> int:
        """Jumlah titik ancang-ancang yang jalurnya ke awal potongan menabrak rintangan."""
        if cfg.lead <= 0 or not obstacles:
            return 0
        n = 0
        for p, q in pieces:
            d = dist2d(p, q)
            lead = (p[0] - (q[0] - p[0]) / d * cfg.lead, p[1] - (q[1] - p[1]) / d * cfg.lead)
            n += any(segment_hits_rect(lead, p, inflate(r, LEAD_GAP)) for r in obstacles)
        return n
    if cfg.lanes is not None:
        lanes = [list(lane) for lane in cfg.lanes]
    elif cfg.spacing is None:
        lanes = make_lanes(problem.area, cfg.angle_deg, w, float(params["overlap_ratio"]))
    else:
        lanes = make_lanes(problem.area, cfg.angle_deg, cfg.spacing, 0.0, cfg.shift)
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

    def approach(start: Point, ux: float, uz: float) -> None:
        """Titik ancang-ancang di belakang awal lajur, agar drone sudah menghadap arah lajur
        saat semprot dinyalakan (goto memutar badan sambil maju; lihat core/simdose.py)."""
        if cfg.lead <= 0:
            return
        px, pz = state["pos"][0] - start[0], state["pos"][1] - start[1]
        behind, side = -(px * ux + pz * uz), abs(-px * uz + pz * ux)
        if side < 0.2 and behind >= cfg.lead - 1e-6:
            return                                      # sudah segaris di belakang awal lajur
        lead = make_wp(start[0] - ux * cfg.lead, start[1] - uz * cfg.lead, y, "goto")
        lead["lead"] = cfg.lead                         # type: ignore[typeddict-unknown-key]
        wps.append(lead)

    def liters(length: float, ux: float = 0.0, uz: float = 0.0) -> float:
        """Cairan untuk satu potongan lajur. Mode model simulator: lama goto menurut profil
        kecepatan (core/simdose.py), melawan angin lebih lambat (`upwind_speed`, sama dengan
        model dosis), + satu sampel cadangan; selain itu panjang/kecepatan."""
        if cfg.piece_overhead > 0:
            vv = upwind_speed(v, ux, uz, params.get("wind"))
            return float(params["flow"]) * (segment_time(length, vv) + SAMPLE_DT)
        return length * liters_per_m + overhead

    def spray_piece(p: Point, q: Point) -> None:
        start, remaining = p, dist2d(p, q)
        ux, uz = (q[0] - p[0]) / remaining, (q[1] - p[1]) / remaining
        while True:
            need = liters(remaining, ux, uz)
            if cfg.piece_overhead > 0 and state["tank"] < need <= cap:
                # mode simulator: jangan memotong lajur yang muat satu tangki penuh (sambungan
                # potongan menumpuk dosis karena drone melambat lalu mulai lagi di titik yang sama)
                refill_trip()
                continue
            if need <= state["tank"] + 1e-9:
                approach(start, ux, uz)
                wps.append(make_wp(start[0], start[1], y, "spray", "on"))
                wps.append(make_wp(q[0], q[1], y, "spray", "off"))
                state["tank"] -= need
                state["pos"] = q
                state["spray_len"] += remaining
                return
            reach = (state["tank"] - overhead) / liters_per_m
            while reach > MIN_STEP and liters(reach, ux, uz) > state["tank"] + 1e-9:
                reach -= 0.25 * v                     # model waktu: kurangi sampai muat
            if reach > MIN_STEP:
                x = (start[0] + ux * reach, start[1] + uz * reach)
                approach(start, ux, uz)
                wps.append(make_wp(start[0], start[1], y, "spray", "on"))
                wps.append(make_wp(x[0], x[1], y, "spray", "off"))
                state["spray_len"] += reach
                remaining -= reach
                start = x
                state["pos"] = x
            refill_trip()

    lane_pieces: list[list[Segment]] = []
    for lane in lanes:
        pieces: list[Segment] = []
        for a, b in lane:
            for p, q in split_by_rects(a, b, zones):
                if cfg.piece_overhead > 0:          # mode simulator: ujung di tepi zona
                    p, q = _trim_zone_ends(p, q, nospray)
                if p is not None:
                    # lajur dihitung di tempat semprot jatuh; drone terbang melawan hanyutan angin
                    pieces.append(((p[0] - drift[0], p[1] - drift[1]),
                                   (q[0] - drift[0], q[1] - drift[1])))
        if pieces:
            lane_pieces.append(pieces)
    if lanes_only:
        return lane_pieces

    def backward(pieces: list[Segment]) -> list[Segment]:
        return [(q, p) for p, q in reversed(pieces)]

    if cfg.order is None:
        for pieces in lane_pieces:
            back = backward(pieces)
            near_back = dist2d(state["pos"], pieces[-1][1]) < dist2d(state["pos"], pieces[0][0])
            # arah lajur: ancang-ancang yang bebas rintangan lebih dulu, lalu ujung terdekat
            if (blocked_leads(back), not near_back) < (blocked_leads(pieces), near_back):
                pieces = back                               # balik arah lajur
            for p, q in pieces:
                spray_piece(p, q)
    else:
        for idx, rev in cfg.order:
            for p, q in (backward(lane_pieces[idx]) if rev else lane_pieces[idx]):
                spray_piece(p, q)

    if dist2d(state["pos"], depot) > 1e-9:
        wps.append(make_wp(depot[0], depot[1], y, "goto"))
    wps.append(make_wp(depot[0], depot[1], 0.0, "land"))

    timed = assign_times(wps, v, depot, tank_capacity=float(params.get("tank_capacity", 0.0)),
                         flow=float(params.get("flow", 0.0)))
    return Plan.from_routes([timed], {
        "angle_deg": cfg.angle_deg, "altitude": y, "speed": v, "swath_width": w,
        "lane_count": len(lanes), "reverse_order": cfg.reverse_order,
        "spray_length": state["spray_len"], "dose_nominal": float(params["flow"]) / (w * v),
        "refills_planned": state["refills"], "lane_spacing": cfg.spacing or w,
        "lead": cfg.lead, "lane_shift": cfg.shift,
        "sweep_config": {k: v for k, v in asdict(cfg).items() if k not in ("order", "lanes")},
    })
