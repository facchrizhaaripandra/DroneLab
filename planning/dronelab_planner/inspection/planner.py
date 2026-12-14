"""Planner klasik M5 inspeksi (kontrak v0.3 bagian 1).

Masukan: `mission.structure` {x, z, w, d, y0, y1}, `mission.panels` {id, face, nx, nz, x, y, z},
`mission.safe` {min, max}, `params.limits.inspect`, dan kotak tabrakan dunia (`Obstacles`, termasuk
collider peta 3D). Letak cacat tidak diketahui.

Cara kerja:
1. Titik foto V tiap panel: `standoff` m di depan pusat panel searah normal fasad, setinggi panel
   (tidak di bawah `photo_floor`; panel jembatan di bawah dek difoto dari atas dengan `look`
   miring).
2. Perpindahan lewat graf simpul: semua V, kolom tegak di atas tiap V, titik sudut struktur
   (`corner_gaps`) di tiap ketinggian (foto, atap + `top_gap`, `transit_ys`), kolom di atas H.
   Semua perpindahan memakai `goto` ke titik mutlak (`move` relatif terhadap arah hadap sebenarnya,
   jadi galat arah menggeser drone ke dinding). Sisi graf = segmen lurus yang bebas rintangan
   (`Obstacles.hits`) dan tidak masuk lebih dekat dari `safe.min` ke struktur. Biaya sisi = waktu
   terbang x (1 + `unsafe_weight` x bagian sampel di dalam `near_band` tetapi di luar pita aman;
   komponen skor "Jarak aman" menghitung bagian waktu itu).
3. Urutan panel: jalur terbuka H -> semua panel -> H, tetangga terdekat lalu 2-opt dan or-opt
   pada matriks biaya jalur terpendek.
4. Arah hadap: `goto` yang jaraknya lebih dari 3 m memutar drone ke tujuannya dan arah itu
   ditahan di 3 m terakhir; `goto` yang lebih pendek tidak memutar. Planner melacak arah hadap dari
   kaki `goto` terakhir dan menambah `rotate(sudut)` (relatif) di V agar kamera menghadap panel.
   Kaki yang jaraknya dekat 3 m (antara `turn_low` dan `turn_high`, karena drone tiba sampai 1 m
   dari tujuan) tidak dipakai, sebab arah hadap sesudahnya tidak pasti. `goto` panjang yang arahnya
   jauh dari arah hadap didahului `rotate` (`pre_turn`): tanpa itu drone maju sambil berputar dan
   lintasannya melengkung ke fasad.
5. Skrip: `takeoff`, lalu per panel jalur transit, `goto` V, `rotate`, `look`, `hover(1)`,
   `photo()`, `if (detect("defect")) { mark(); }`; terakhir kembali ke atas H dan `land()`.
   Dibagi per blok panel menjadi bagian <= 60 pernyataan.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np

from dronelab_planner.integration.obstacles import Obstacles

MAX_STATEMENTS = 60
Y_MIN, Y_MAX = 0.0, 50.0                 # batas y goto (src/dsl.js)
GOTO_TURN = 3.0                          # m; goto lebih jauh dari ini memutar drone ke tujuan
# Perkiraan waktu (s): di atas jarak/laju, tiap goto (percepat, perlambat, tiba < 1 m) dan tiap
# rotate. Dikalibrasi dari 24 run headless experiments/m5_compare.py (galat maks 1,9 %).
T_GOTO, T_ROTATE_DEG, T_ROTATE = 1.07, 0.019, 0.12
TAKEOFF_SPEED, LAND_SPEED = 2.5, 1.5
INSPECT_DEFAULTS = {"safe_min": 3.0, "safe_max": 8.0, "near_band": 15.0, "panel_range": 12.0,
                    "mark_range": 10.0, "sharp_speed": 0.5, "sharp_yaw_rate": 10.0}

Point3 = tuple[float, float, float]


@dataclass(frozen=True)
class InspectConfig:
    """Angka planner M5 (m, m/s, s)."""

    standoff: float = 4.0        # titik foto dari pusat panel (panel 0,1 m di luar kotak struktur)
    turn_low: float = 1.8        # kaki goto lebih pendek dari ini pasti tidak memutar drone
    turn_high: float = 4.2       # kaki goto lebih panjang dari ini pasti memutar drone
    rotate_tol: float = 5.0      # derajat; selisih arah hadap lebih kecil tidak di-rotate
    pre_turn: float = 30.0       # derajat; goto panjang yang arahnya lebih jauh dari arah hadap
                                 # didahului rotate: goto maju sambil berputar, lintasannya melengkung
                                 # ke arah hadap lama (ke fasad sesudah memotret)
    corner_gaps: tuple[float, ...] = (4.5, 8.0, 12.0)  # simpul sudut: geser diagonal dari sudut kotak
    transit_ys: tuple[float, ...] = (12.0, 20.0)       # ketinggian transit tambahan (bila > foto)
    raise_max: float = 6.0       # titik foto yang terhalang dinaikkan paling banyak segini
    top_gap: float = 5.0         # lintasan di atas atap: tinggi di atas y1
    photo_floor: float = 2.0     # titik foto tidak lebih rendah dari ini
    takeoff: float = 3.0         # tinggi lepas landas dan simpul H
    speed: float = 5.0           # speed() untuk seluruh rute
    unsafe_weight: float = 20.0  # biaya tambahan per detik di luar pita aman dekat struktur
    sample: float = 0.5          # m; jarak sampel saat menilai jarak aman sebuah segmen
    hover_s: float = 1.0


# ------------------------------------------------------------------ geometri
def box_dist(s: dict[str, float], p: Sequence[float]) -> float:
    """Jarak titik ke kotak struktur, sama dengan penilai (scoreM5)."""
    dx = max(s["x"] - s["w"] / 2 - p[0], 0.0, p[0] - (s["x"] + s["w"] / 2))
    dy = max(s["y0"] - p[1], 0.0, p[1] - s["y1"])
    dz = max(s["z"] - s["d"] / 2 - p[2], 0.0, p[2] - (s["z"] + s["d"] / 2))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _box_dists(s: dict[str, float], pts: np.ndarray) -> np.ndarray:
    dx = np.maximum.reduce([s["x"] - s["w"] / 2 - pts[:, 0], np.zeros(len(pts)),
                            pts[:, 0] - (s["x"] + s["w"] / 2)])
    dy = np.maximum.reduce([s["y0"] - pts[:, 1], np.zeros(len(pts)), pts[:, 1] - s["y1"]])
    dz = np.maximum.reduce([s["z"] - s["d"] / 2 - pts[:, 2], np.zeros(len(pts)),
                            pts[:, 2] - (s["z"] + s["d"] / 2)])
    return np.sqrt(dx * dx + dy * dy + dz * dz)


def bearing(ax: float, az: float, bx: float, bz: float) -> float:
    """Arah (derajat, 0 = -Z, searah jarum jam) dari A ke B, konvensi yaw simulator."""
    return math.degrees(math.atan2(bx - ax, -(bz - az))) % 360.0


def wrap180(a: float) -> float:
    return (a + 540.0) % 360.0 - 180.0


def _r(v: float) -> float:
    return round(float(v), 2)


def _fmt(v: float) -> str:
    s = f"{_r(v):.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ------------------------------------------------------------------ titik foto
@dataclass(frozen=True)
class View:
    """Titik foto satu panel."""

    panel: int
    face: str
    normal: tuple[float, float]
    pos: Point3                 # V
    yaw: float                  # arah hadap kamera (ke fasad)
    tilt: int                   # sudut look()


def _free(obs: Obstacles | None, p: Point3) -> bool:
    return obs is None or obs.hits((p[0], p[1] - 0.05, p[2]), (p[0], p[1] + 0.05, p[2])) is None


def make_views(mission: dict[str, Any], cfg: InspectConfig, skip: set[int] | None = None,
               obs: Obstacles | None = None, panel_range: float = 12.0) -> list[View]:
    """Titik foto tiap panel. Yang terhalang rintangan (mis. kepala jembatan di depan panel ujung)
    dinaikkan sampai bebas, selama pusat panel masih dalam `panel_range`."""
    out = []
    for p in mission["panels"]:
        if skip and p["id"] in skip:
            continue
        nx, nz = float(p["nx"]), float(p["nz"])
        y = min(max(float(p["y"]), cfg.photo_floor), Y_MAX)
        x, z = p["x"] + nx * cfg.standoff, p["z"] + nz * cfg.standoff
        y0 = y
        while not _free(obs, (x, y, z)) and y < y0 + cfg.raise_max:
            y += 0.5
        if not _free(obs, (x, y, z)) or math.hypot(cfg.standoff, y - float(p["y"])) > panel_range - 1:
            y = y0                         # tetap terhalang: jalurnya akan ditolak graf
        v = (x, y, z)
        tilt = round(-math.degrees(math.atan2(y - float(p["y"]), cfg.standoff)))
        out.append(View(int(p["id"]), str(p.get("face", "")), (nx, nz), v,
                        bearing(v[0], v[2], p["x"], p["z"]), max(-90, min(30, tilt))))
    return out


# ------------------------------------------------------------------ graf transit
class TransitGraph:
    """Simpul transit dan jalur terpendek di antaranya (Floyd-Warshall, simpul sedikit)."""

    def __init__(self, nodes: list[Point3], structure: dict[str, float], safe: dict[str, float],
                 near_band: float, obs: Obstacles, cfg: InspectConfig) -> None:
        self.nodes, self.s, self.cfg, self.obs = nodes, structure, cfg, obs
        self.safe_min, self.safe_max, self.near = safe["min"], safe["max"], near_band
        n = len(nodes)
        self.cost = np.full((n, n), np.inf)
        np.fill_diagonal(self.cost, 0.0)
        for i in range(n):
            for j in range(i + 1, n):
                c = self.edge_cost(nodes[i], nodes[j])
                if c is not None:
                    self.cost[i, j] = self.cost[j, i] = c
        self.dist = self.cost.copy()
        self.nxt = np.where(np.isfinite(self.cost), np.arange(n)[None, :], -1)
        for k in range(n):
            via = self.dist[:, k:k + 1] + self.dist[k:k + 1, :]
            better = via < self.dist
            self.dist = np.where(better, via, self.dist)
            self.nxt = np.where(better, self.nxt[:, k:k + 1], self.nxt)

    def edge_cost(self, a: Point3, b: Point3) -> float | None:
        """Biaya segmen lurus a -> b, atau None bila menabrak / terlalu dekat struktur."""
        length = math.dist(a, b)
        if length < 1e-6:
            return 0.0
        h = math.hypot(b[0] - a[0], b[2] - a[2])
        if self.cfg.turn_low < h < self.cfg.turn_high:
            return None                      # arah hadap sesudahnya tidak pasti
        if self.obs.hits(a, b, transit=True) is not None:
            return None
        k = max(2, math.ceil(length / self.cfg.sample) + 1)
        t = np.linspace(0.0, 1.0, k)
        pts = np.asarray(a)[None, :] + t[:, None] * (np.asarray(b) - np.asarray(a))[None, :]
        d = _box_dists(self.s, pts)
        if d.min() < self.safe_min - 1e-6:
            return None
        unsafe = float(np.mean((d <= self.near) & ((d < self.safe_min) | (d > self.safe_max))))
        tt = length / self.cfg.speed
        return tt * (1.0 + self.cfg.unsafe_weight * unsafe)

    def path(self, i: int, j: int) -> list[int]:
        if not math.isfinite(self.dist[i, j]):
            return []
        out = [i]
        while i != j:
            i = int(self.nxt[i, j])
            out.append(i)
        return out


def _levels(views: list[View], s: dict[str, float], cfg: InspectConfig) -> list[float]:
    lv = {_r(v.pos[1]) for v in views} | {_r(float(s["y1"]) + cfg.top_gap)}
    lo = min(lv) if lv else cfg.photo_floor
    lv |= {_r(y) for y in cfg.transit_ys if y > lo}
    return sorted(y for y in lv if cfg.photo_floor <= y <= Y_MAX - 2.0)


def _corners(s: dict[str, float], gap: float) -> list[tuple[float, float]]:
    hx, hz = s["w"] / 2 + gap, s["d"] / 2 + gap
    return [(s["x"] + sx * hx, s["z"] + sz * hz) for sx, sz in ((1, 1), (-1, 1), (-1, -1), (1, -1))]


# ------------------------------------------------------------------ urutan
def _route_cost(order: list[int], c: np.ndarray, start: int, end: int) -> float:
    seq = [start, *order, end]
    return float(sum(c[a, b] for a, b in pairwise(seq)))


def order_tour(c: np.ndarray, start: int, end: int, items: list[int]) -> list[int]:
    """Urutan jalur terbuka start -> items -> end dengan biaya minimum (heuristik)."""
    if not items:
        return []
    left, cur, order = set(items), start, []
    while left:
        nxt = min(left, key=lambda k: (c[cur, k], k))
        order.append(nxt)
        left.remove(nxt)
        cur = nxt
    best = _route_cost(order, c, start, end)
    improved = True
    while improved:
        improved = False
        n = len(order)
        for i in range(n - 1):                         # 2-opt
            for j in range(i + 1, n):
                cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                cc = _route_cost(cand, c, start, end)
                if cc < best - 1e-9:
                    order, best, improved = cand, cc, True
        for seg in (1, 2, 3):                          # or-opt
            for i in range(len(order) - seg + 1):
                chunk = order[i:i + seg]
                rest = order[:i] + order[i + seg:]
                for j in range(len(rest) + 1):
                    if j == i:
                        continue
                    for ch in (chunk, chunk[::-1]):
                        cand = rest[:j] + ch + rest[j:]
                        cc = _route_cost(cand, c, start, end)
                        if cc < best - 1e-9:
                            order, best, improved = cand, cc, True
                            break
                    if improved:
                        break
                if improved:
                    break
            if improved:
                break
    return order


# ------------------------------------------------------------------ rencana
@dataclass
class InspectPlan:
    scripts: list[str]
    waypoints: list[dict[str, Any]]
    order: list[int]                       # id panel urut kunjungan
    length_m: float
    est_time_s: float
    warnings: list[str]
    skipped: list[int]                     # panel tanpa jalur aman
    tour_cost: float = 0.0                 # biaya graf urutan (waktu x hukuman tidak aman)


def plan_inspection(mission: dict[str, Any], obs: Obstacles, *,
                    inspect: dict[str, Any] | None = None,
                    bounds: dict[str, float] | None = None,
                    home: Point3 = (0.0, 0.0, 0.0),
                    start: Point3 | None = None,
                    skip: set[int] | None = None,
                    cfg: InspectConfig | None = None,
                    budget: tuple[float, float, float] | None = None,
                    keep: set[int] | None = None,
                    order_fn: Any = None) -> InspectPlan:
    """Rute inspeksi M5. Bawaan lepas landas di H.

    Replan (kontrak v0.3 bagian 3): `start` (x, y, z) = posisi drone; di darat (y < 0,5) lepas
    landas di tempat. Arah hadap drone tidak dikirim simulator, jadi bila drone dekat struktur ia
    keluar dulu tegak lurus fasad terdekat sejauh EXIT_M (lebih dari 3 m, goto memutar drone ke arah
    terbang), sehingga `rotate` berikutnya punya arah awal yang pasti. `skip`: id panel yang sudah
    terfoto. `budget` = (baterai yang boleh dipakai %, drain_idle, drain_speed): titik foto dibuang
    satu per satu (yang paling menghemat energi, yang di `keep` paling akhir) sampai perkiraan
    energi muat. `order_fn(ctx)` (planner RL): urutan titik foto pengganti `order_tour`; ctx =
    {c, S, E, items, views} (matriks biaya graf, indeks mulai/akhir, titik yang terjangkau).
    `InspectPlan.tour_cost` = biaya graf urutan sebelum batas baterai (pembanding RL/klasik)."""
    cfg = cfg or InspectConfig()
    lim = {**INSPECT_DEFAULTS, **(inspect or {})}
    s = {k: float(v) for k, v in mission["structure"].items()}
    safe = {"min": float(lim["safe_min"]), "max": float(lim["safe_max"])}
    if isinstance(mission.get("safe"), dict):
        safe = {"min": float(mission["safe"].get("min", safe["min"])),
                "max": float(mission["safe"].get("max", safe["max"]))}
    warnings: list[str] = []

    def inside(p: Sequence[float]) -> bool:
        if bounds is None:
            return True
        return bounds["minX"] <= p[0] <= bounds["maxX"] and bounds["minZ"] <= p[2] <= bounds["maxZ"]

    views = make_views(mission, cfg, skip, obs, float(lim["panel_range"]))
    levels = _levels(views, s, cfg)
    hx, _, hz = home
    nodes: list[Point3] = []

    def add(p: Sequence[float]) -> int:
        nodes.append((float(p[0]), float(p[1]), float(p[2])))
        return len(nodes) - 1

    h0 = add((hx, cfg.takeoff, hz))
    for y in levels:
        add((hx, y, hz))
    grounded = start is not None and start[1] < 0.5
    pre: list[str] = []                       # perintah sebelum graf (replan)
    exit_len = 0.0
    if start is None:
        st = h0
    else:
        s0 = (float(start[0]), cfg.takeoff if grounded else float(start[1]), float(start[2]))
        if grounded:
            pre.append(f"takeoff({_fmt(cfg.takeoff)});")
        ex = _exit_point(s, s0, obs, float(lim["near_band"]), inside)
        if ex is not None:
            exit_len = math.dist(s0, ex)
        st = add(ex if ex is not None else s0)
    for gap in cfg.corner_gaps:
        for cx, cz in _corners(s, gap):
            for y in levels:
                if inside((cx, y, cz)) and _free(obs, (cx, y, cz)):
                    add((cx, y, cz))
    vp = [add(v.pos) for v in views]
    for v in views:                           # kolom tegak di atas/bawah tiap titik foto
        for y in levels:
            q = (v.pos[0], y, v.pos[2])
            if abs(y - v.pos[1]) > 0.5 and inside(q) and _free(obs, q):
                add(q)
    g = TransitGraph(nodes, s, safe, float(lim["near_band"]), obs, cfg)

    n = len(views)
    S, E = n, n + 1
    c = np.full((n + 2, n + 2), np.inf)
    for j in range(n):
        c[S, j] = g.dist[st, vp[j]]
        c[j, E] = g.dist[vp[j], h0]
        for i in range(n):
            if i != j:
                c[i, j] = g.dist[vp[i], vp[j]]
    items = [k for k in range(n) if math.isfinite(c[S, k]) and math.isfinite(c[k, E])]
    skipped = [views[k].panel for k in range(n) if k not in items]
    if skipped:
        warnings.append(f"panel {', '.join(map(str, skipped))} tidak punya jalur aman; dilewati")
    if order_fn is None:
        order = order_tour(c, S, E, items)
    else:
        order = list(order_fn({"c": c, "S": S, "E": E, "items": items, "views": views,
                               "start": nodes[st], "home": nodes[h0]}))
        if sorted(order) != sorted(items):
            raise ValueError("order_fn harus mengunjungi semua titik foto yang terjangkau tepat sekali")
    tour_cost = _route_cost(order, c, S, E)
    dropped: list[int] = []
    if budget is not None:
        order, dropped = _fit_budget(order, g, vp, st, h0, views, cfg, budget, keep or set(),
                                     exit_len)

    # ---- skrip
    def goto(p: Point3) -> str:
        return f"goto({_fmt(p[0])}, {_fmt(p[2])}, {_fmt(p[1])});"

    pos: Point3 = nodes[st]
    heading: float | None = None              # perkiraan yaw drone (None = belum diketahui)
    length = exit_len
    n_goto, rot_deg, n_rot = 0, 0.0, 0
    if exit_len:
        s0 = (float(start[0]), cfg.takeoff if grounded else float(start[1]),  # type: ignore[index]
              float(start[2]))  # type: ignore[index]
        heading = bearing(s0[0], s0[2], pos[0], pos[2])
        n_goto = 1

    def rotate(turn: float) -> str:
        nonlocal rot_deg, n_rot
        rot_deg += abs(round(turn))
        n_rot += 1
        return f"rotate({round(turn)});"

    def fly(a_idx: int, b_idx: int) -> list[str]:
        nonlocal pos, heading, length, n_goto
        out = []
        for k in g.path(a_idx, b_idx)[1:]:
            q = nodes[k]
            h = math.hypot(q[0] - pos[0], q[2] - pos[2])
            if h >= cfg.turn_high:
                want = bearing(pos[0], pos[2], q[0], q[2])
                if heading is not None and abs(wrap180(want - heading)) > cfg.pre_turn:
                    out.append(rotate(wrap180(want - heading)))
                heading = want
            elif h > cfg.turn_low:
                heading = None
            length += math.dist(pos, q)
            n_goto += 1
            out.append(goto(q))
            pos = q
        return out

    head = [f"speed({_fmt(cfg.speed)});"]
    blocks: list[list[str]] = []
    wps: list[dict[str, Any]] = []
    first = [f"takeoff({_fmt(cfg.takeoff)});", *head] if start is None else [*pre, *head]
    if exit_len:
        first.append(goto(pos))
    if dropped:
        warnings.append("baterai tidak cukup untuk semua titik foto; dilewati: "
                        + ", ".join(map(str, dropped)))
    src = st
    for k in order:
        v = views[k]
        lines = first + fly(src, vp[k])
        first = []
        if heading is None:
            warnings.append(f"panel {v.panel}: arah hadap tidak pasti, kamera mungkin tidak menghadap")
        else:
            turn = wrap180(v.yaw - heading)
            if abs(turn) > cfg.rotate_tol:
                lines.append(rotate(turn))
            heading = v.yaw
        lines += [f"look({v.tilt});", f"hover({_fmt(cfg.hover_s)});", "photo();",
                  'if (detect("defect")) { mark(); }']
        blocks.append(lines)
        wps.append({"id": len(wps), "x": _r(v.pos[0]), "y": _r(v.pos[1]), "z": _r(v.pos[2]),
                    "speed": cfg.speed, "action": "capture", "params": {"panel": v.panel}})
        src = vp[k]
    blocks.append(first + fly(src, h0) + ["land();"])
    scripts = split_blocks(blocks, head_each=head)
    est = (length / cfg.speed + len(order) * cfg.hover_s + n_goto * T_GOTO
           + rot_deg * T_ROTATE_DEG + n_rot * T_ROTATE + cfg.takeoff / LAND_SPEED
           + (cfg.takeoff / TAKEOFF_SPEED if start is None or grounded else 0.0))
    return InspectPlan(scripts, wps, [views[k].panel for k in order], round(length, 1),
                       round(est, 1), warnings, skipped + dropped, tour_cost)


EXIT_M = (4.3, 6.0)   # m keluar tegak lurus fasad di awal replan (> GOTO_TURN dan > turn_high)


def _exit_point(s: dict[str, float], p: Point3, obs: Obstacles, near_band: float,
                inside: Any) -> Point3 | None:
    """Titik keluar tegak lurus fasad terdekat dari `p` (replan dekat struktur), None bila jauh
    dari struktur, di atas/bawah tapak struktur, atau jalan keluar terhalang."""
    if box_dist(s, p) > near_band:
        return None
    cx = min(max(p[0], s["x"] - s["w"] / 2), s["x"] + s["w"] / 2)
    cz = min(max(p[2], s["z"] - s["d"] / 2), s["z"] + s["d"] / 2)
    dx, dz = p[0] - cx, p[2] - cz
    n = math.hypot(dx, dz)
    if n < 0.1:
        return None
    for d in EXIT_M:
        q = (p[0] + dx / n * d, p[1], p[2] + dz / n * d)
        if inside(q) and _free(obs, q) and obs.hits(p, q, transit=True) is None:
            return q
    return None


def _fit_budget(order: list[int], g: TransitGraph, vp: list[int], st: int, h0: int,
                views: list[View], cfg: InspectConfig, budget: tuple[float, float, float],
                keep: set[int], extra_m: float) -> tuple[list[int], list[int]]:
    """Buang titik foto sampai energi = idle x waktu + drain_speed x jarak <= budget (rumus
    perkiraan yang sama dengan skrip). Kembalikan (urutan, id panel yang dibuang)."""
    avail, idle, per_m = budget
    memo: dict[tuple[int, int], tuple[float, int]] = {}

    def leg(a: int, b: int) -> tuple[float, int]:
        if (a, b) not in memo:
            path = g.path(a, b)
            memo[(a, b)] = (sum(math.dist(g.nodes[i], g.nodes[j])
                                for i, j in pairwise(path)), len(path) - 1)
        return memo[(a, b)]

    def energy(seq: list[int]) -> float:
        length, n_goto, src = extra_m, 0, st
        for k in [*[vp[i] for i in seq], h0]:
            m, n = leg(src, k)
            length += m
            n_goto += n
            src = k
        t = (length / cfg.speed + n_goto * T_GOTO
             + len(seq) * (cfg.hover_s + T_ROTATE + 60 * T_ROTATE_DEG) + cfg.takeoff / LAND_SPEED)
        return idle * t + per_m * length

    seq, dropped = list(order), []
    while seq and energy(seq) > avail:
        pool = [i for i in seq if views[i].panel not in keep] or list(seq)
        best = min(pool, key=lambda i: energy([j for j in seq if j != i]))
        seq.remove(best)
        dropped.append(views[best].panel)
    return seq, dropped


def count_statements(lines: Sequence[str]) -> int:
    """Jumlah pernyataan seperti parser simulator: `if (...) { mark(); }` = 2."""
    return sum(1 + line.count("{") for line in lines)


def split_blocks(blocks: list[list[str]], head_each: list[str],
                 limit: int = MAX_STATEMENTS) -> list[str]:
    """Bagian <= `limit` pernyataan tanpa memotong blok panel. Tiap bagian sesudah yang pertama
    diawali `head_each` (speed), karena batas laju tidak dijamin terbawa antarbagian."""
    parts: list[list[str]] = []
    cur: list[str] = []
    for b in blocks:
        if cur and count_statements(cur + b) > limit:
            parts.append(cur)
            cur = list(head_each)
        cur += b
    if cur:
        parts.append(cur)
    return ["\n".join(p) for p in parts]
