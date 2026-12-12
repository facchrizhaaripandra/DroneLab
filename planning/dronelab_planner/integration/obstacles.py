"""Rintangan dunia simulator dan penghindarannya dengan "lompatan" vertikal.

Planner inti hanya mengenal zona noFly/noSpray. Simulator juga menabrakkan drone ke benda padat
(`src/colliders.js`):
  - dunia buatan (tanpa `config.scene`): gedung (`buildings`, collider bisa melebar sampai ~3 m
    di luar ukuran dasar dan tingginya), `obstacles` dan `trees` (x±w/2, z±d/2, 0..h), `solids`
    (y0..y0+h);
  - peta realistis (`config.scene`): hanya kotak `colliders` dari
    `public/scenes/<scene>/scene.json` ([minX, minY, minZ, maxX, maxY, maxZ]; yang tingginya
    < 0,3 m diabaikan simulator). Daftar gedung/rintangan config tidak dipakai di sana.
Sesudah tabrakan drone jatuh, jadi jalur harus bebas dari semua kotak itu.

Cara menghindar (pasca-proses waypoint, `avoid`): segmen yang lewat terlalu dekat atau terlalu
rendah di atas kotak diganti: naik tegak lurus di tepi kotak sampai di atas puncak tertinggi +
`CLEARANCE`, menyeberang, lalu turun lagi. Pada lajur semprot hanya bagian yang terhalang yang
dilompati (semprot dimatikan selama lompatan); pada perjalanan biasa seluruh segmen dilompati
(lebih sedikit pernyataan). Kotak tidak dipindah, jadi lompatan selalu mungkin selama puncaknya
di bawah `Y_MAX - CLEARANCE`.
"""
from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from dronelab_planner.core.planner import Waypoint, make_wp

_DEFAULT_SCENES = Path(__file__).resolve().parents[3] / "public" / "scenes"
MIN_SCENE_HEIGHT = 0.3     # simulator mengabaikan collider scene lebih pendek dari ini
# collider gedung (src/buildings.js): di dunia lahan/acak tidak melebar ke samping, tetapi bisa
# lebih tinggi dari h sampai 3 m (atap/kanopi ruko). Diberi sedikit cadangan ke samping.
BUILDING_GROW_SIDE = 0.5
BUILDING_GROW_UP = 3.0
DRONE_RADIUS = 0.5         # bola tabrakan drone (src/config.js)
H_MARGIN = 1.0             # jarak datar aman tambahan (simpangan saat goto) di luar radius drone
COLUMN_MARGIN = 0.3        # jarak datar tambahan saat naik/turun tegak (drone diam di tempat)
EDGE_GAP = 0.1             # titik naik/turun lajur semprot sedikit di luar batas aman
SETTLE_S = 1.0             # hover (s) sesudah turun dari lompatan, sebelum menyemprot
TRANSIT_GAP = 1.0          # perjalanan tanpa semprot (belokan di ujung lajur): drone masih meluncur
V_MARGIN = 1.0             # jarak tegak aman tambahan (simpangan ketinggian saat goto)
CLEARANCE = 2.0            # tambahan di atas puncak (sudah + radius + V_MARGIN) saat melompat
Y_MAX = 50.0               # batas y perintah goto


@dataclass(frozen=True)
class Box:
    """Kotak tabrakan sejajar sumbu (koordinat simulator)."""

    min_x: float
    min_z: float
    max_x: float
    max_z: float
    bottom: float
    top: float


def scenes_dir() -> Path:
    """Folder scene simulator: env DRONELAB_SCENES, atau public/scenes di repo."""
    return Path(os.environ.get("DRONELAB_SCENES") or _DEFAULT_SCENES)


@lru_cache(maxsize=8)
def _scene_boxes(path: str) -> tuple[Box, ...]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for c in data.get("colliders") or []:
        if len(c) != 6 or c[4] - c[1] < MIN_SCENE_HEIGHT:
            continue
        out.append(Box(float(c[0]), float(c[2]), float(c[3]), float(c[5]),
                       float(c[1]), float(c[4])))
    return tuple(out)


def world_boxes(config: dict[str, Any]) -> tuple[list[Box], list[str]]:
    """Kotak tabrakan sebuah config dunia dan peringatan (mis. scene tidak ditemukan).

    Kotak dikembalikan dengan ukuran asli kecuali gedung (diperbesar `BUILDING_GROW_*`).
    """
    warnings: list[str] = []
    scene = config.get("scene")
    if scene:
        if not isinstance(scene, str) or "/" in scene or "\\" in scene or ".." in scene:
            return [], ["nama scene tidak sah; rintangan peta tidak diperiksa"]
        path = scenes_dir() / scene / "scene.json"
        if not path.is_file():
            return [], [f"scene '{scene}' tidak ditemukan; rintangan peta tidak diperiksa"]
        return list(_scene_boxes(str(path))), warnings

    boxes: list[Box] = []
    g = BUILDING_GROW_SIDE
    for b in config.get("buildings") or []:
        y0 = float(b.get("y0") or 0.0)
        boxes.append(Box(b["x"] - b["w"] / 2 - g, b["z"] - b["d"] / 2 - g,
                         b["x"] + b["w"] / 2 + g, b["z"] + b["d"] / 2 + g,
                         y0, y0 + b["h"] + BUILDING_GROW_UP))
    for b in [*(config.get("obstacles") or []), *(config.get("trees") or [])]:
        boxes.append(Box(b["x"] - b["w"] / 2, b["z"] - b["d"] / 2,
                         b["x"] + b["w"] / 2, b["z"] + b["d"] / 2, 0.0, float(b["h"])))
    for b in config.get("solids") or []:
        y0 = float(b.get("y0") or 0.0)
        boxes.append(Box(b["x"] - b["w"] / 2, b["z"] - b["d"] / 2,
                         b["x"] + b["w"] / 2, b["z"] + b["d"] / 2, y0, y0 + b["h"]))
    return boxes, warnings


class Obstacles:
    """Kotak yang sudah diperbesar jarak aman, dalam array numpy untuk uji segmen cepat.

    Segmen datar/miring memakai `margin`; segmen tegak (naik/turun di tempat) memakai
    `column_margin` yang lebih rapat, karena drone tidak meleset ke samping saat diam.
    """

    def __init__(self, boxes: Sequence[Box], margin: float = DRONE_RADIUS + H_MARGIN,
                 column_margin: float = DRONE_RADIUS + COLUMN_MARGIN) -> None:
        a = np.array([[b.min_x, b.min_z, b.max_x, b.max_z, b.bottom, b.top] for b in boxes],
                     dtype=float).reshape(-1, 6)
        self._box = a
        self.margin, self.column_margin = margin, column_margin
        self.bottom = a[:, 4] - DRONE_RADIUS - V_MARGIN
        self.top = a[:, 5] + DRONE_RADIUS + V_MARGIN
        self.n = len(a)

    def hits(self, a: Sequence[float], b: Sequence[float], transit: bool = False
             ) -> tuple[float, float, float] | None:
        """Segmen 3D a -> b (x, y, z) menabrak? Kembalikan (t_masuk, t_keluar, puncak) atau None.

        Uji datar: irisan segmen dengan persegi yang diperbesar (slab). Uji tegak: kotak
        terkena bila rentang y segmen di dalam rentang [bawah, puncak] kotak (kotak di atas
        drone, mis. dek jembatan, dilewati di bawahnya hanya bila jelas lebih tinggi).
        """
        if not self.n:
            return None
        ax, ay, az = a
        bx, by, bz = b
        dx, dz = bx - ax, bz - az
        if abs(dx) < 1e-9 and abs(dz) < 1e-9:
            m = self.column_margin
        else:
            m = self.margin + (TRANSIT_GAP if transit else 0.0)
        box = self._box
        t0 = np.zeros(self.n)
        t1 = np.ones(self.n)
        ok = np.ones(self.n, dtype=bool)
        for p, d, lo, hi in ((ax, dx, box[:, 0] - m, box[:, 2] + m),
                             (az, dz, box[:, 1] - m, box[:, 3] + m)):
            if abs(d) < 1e-12:
                ok &= (lo <= p) & (p <= hi)
            else:
                u0, u1 = (lo - p) / d, (hi - p) / d
                t0 = np.maximum(t0, np.minimum(u0, u1))
                t1 = np.minimum(t1, np.maximum(u0, u1))
        ok &= t0 <= t1
        ylo, yhi = min(ay, by), max(ay, by)
        ok &= (self.top > ylo) & (self.bottom < yhi)
        if not ok.any():
            return None
        return float(t0[ok].min()), float(t1[ok].max()), float(self.top[ok].max())

    def zones_near(self, min_x: float, min_z: float, max_x: float, max_z: float
                   ) -> list[dict[str, Any]]:
        """Kotak (sudah diperbesar jarak aman + EDGE_GAP) yang menyentuh persegi itu, sebagai zona
        {min, max, bottom, top} untuk memotong lajur semprot."""
        out = []
        m = self.margin + EDGE_GAP
        for b, lo, hi in zip(self._box, self.bottom, self.top, strict=True):
            x0, z0, x1, z1 = b[0] - m, b[1] - m, b[2] + m, b[3] + m
            if x1 < min_x or x0 > max_x or z1 < min_z or z0 > max_z:
                continue
            out.append({"min": [float(x0), float(z0)], "max": [float(x1), float(z1)],
                        "bottom": float(lo), "top": float(hi)})
        return out

    def blocked_point(self, x: float, z: float, y_lo: float, y_hi: float) -> bool:
        """Kolom tegak di (x, z) antara y_lo..y_hi menabrak kotak?"""
        return self.hits((x, y_lo, z), (x, y_hi, z)) is not None


def _is_spray_on(w: Waypoint) -> bool:
    return w.get("action") == "spray" and str(w.get("arg", "on")).lower() == "on"


def _lerp(a: Waypoint, b: Waypoint, t: float) -> tuple[float, float, float]:
    return (a["x"] + (b["x"] - a["x"]) * t, a["y"] + (b["y"] - a["y"]) * t,
            a["z"] + (b["z"] - a["z"]) * t)


def hop_height(obs: Obstacles, a: Sequence[float], b: Sequence[float], top: float,
               y_max: float = Y_MAX) -> float | None:
    """Tinggi lompatan a -> b (x, y, z): naik tegak di a, datar ke b, turun tegak di b.

    Mulai dari `top` + CLEARANCE lalu dinaikkan selama salah satu dari tiga potongan itu masih
    menabrak (mis. tajuk pohon yang lebih tinggi dari kotak di ketinggian terbang). None bila
    melebihi `y_max`.
    """
    h = top + CLEARANCE
    for _ in range(20):
        if h > y_max:
            return None
        legs = (((a[0], a[1], a[2]), (a[0], h, a[2])), ((a[0], h, a[2]), (b[0], h, b[2])),
                ((b[0], h, b[2]), (b[0], b[1], b[2])))
        tops = [hit[2] for hit in (obs.hits(p, q, transit=True) for p, q in legs)
                if hit is not None]
        if not tops:
            return h
        h = max(h, max(tops) + CLEARANCE)
    return None


RETREATS = (3.0, 6.0, 10.0, 15.0)   # m mundur menyusuri lajur sebelum transit (lihat _retreat)


def _retreat(obs: Obstacles, lane_from: Waypoint | None, prev: Waypoint, w: Waypoint,
             y_max: float) -> list[Waypoint] | None:
    """Transit dari ujung lajur yang terlalu dekat pohon dan tidak bisa dilompati di tempat
    (kanopi di atasnya): mundur menyusuri lajur yang baru disemprot (bebas rintangan) sejauh
    RETREATS, lalu transit langsung atau lompat dari sana. Kembalikan waypoint sisipan sampai w."""
    if lane_from is None:
        return None
    lx, lz = prev["x"] - lane_from["x"], prev["z"] - lane_from["z"]
    n = math.hypot(lx, lz)
    if n < 1e-6:
        return None
    a = (prev["x"], prev["y"], prev["z"])
    b = (w["x"], w["y"], w["z"])
    for d in RETREATS:
        if d >= n:
            break
        r = (prev["x"] - lx / n * d, prev["y"], prev["z"] - lz / n * d)
        if obs.hits(a, r) is not None:
            break
        hit = obs.hits(r, b, transit=True)
        if hit is None:
            return [make_wp(r[0], r[2], r[1], "goto"), w]
        if hit[0] <= 1e-9:
            continue                                  # masih terlalu dekat: mundur lagi
        h = hop_height(obs, r, b, hit[2], y_max)
        if h is not None:
            return [make_wp(r[0], r[2], r[1], "goto"), make_wp(r[0], r[2], h, "goto"),
                    make_wp(w["x"], w["z"], h, "goto"), w]
    return None


def _advance(obs: Obstacles, prev: Waypoint, w: Waypoint, nxt: Waypoint | None,
             y_max: float) -> list[Waypoint] | None:
    """Kebalikan `_retreat`: awal lajur `w` di bawah kanopi (tidak bisa turun tegak di sana).
    Lompat ke titik sejauh RETREATS di dalam lajur w -> nxt, turun di sana, lalu terbang rendah
    mundur ke w."""
    if nxt is None:
        return None
    lx, lz = nxt["x"] - w["x"], nxt["z"] - w["z"]
    n = math.hypot(lx, lz)
    if n < 1e-6:
        return None
    a = (prev["x"], prev["y"], prev["z"])
    b = (w["x"], w["y"], w["z"])
    for d in RETREATS:
        if d >= n:
            break
        r = (w["x"] + lx / n * d, w["y"], w["z"] + lz / n * d)
        if obs.hits(r, b) is not None:
            break
        hit = obs.hits(a, r, transit=True)
        if hit is None:
            return [make_wp(r[0], r[2], r[1], "goto"), w]
        h = hop_height(obs, a, r, hit[2], y_max)
        if h is not None:
            return [make_wp(a[0], a[2], h, "goto"), make_wp(r[0], r[2], h, "goto"),
                    make_wp(r[0], r[2], r[1], "goto"), w]
    return None


def _next_move(wps: list[Waypoint], k: int) -> Waypoint | None:
    """Waypoint sesudah wps[k] yang berpindah tempat datar (arah lajur yang dimulai di wps[k])."""
    w = wps[k]
    for v in wps[k + 1:]:
        if v.get("action") in ("land", "takeoff", "refill"):
            return None
        if math.hypot(v["x"] - w["x"], v["z"] - w["z"]) > 1e-6:
            return v
    return None


def avoid(wps: list[Waypoint], obs: Obstacles, y_max: float = Y_MAX
          ) -> tuple[list[Waypoint], list[str]]:
    """Sisipkan lompatan vertikal pada segmen yang menabrak rintangan.

    Mengembalikan (waypoint baru, peringatan). Waypoint asli tidak diubah kecuali aksinya
    saat lajur semprot harus dilanjutkan sesudah lompatan.
    """
    out: list[Waypoint] = []
    warnings: list[str] = []
    hops = 0
    unsolved = 0
    spraying = False
    prev: Waypoint | None = None
    lane_from: Waypoint | None = None      # titik sebelum prev (awal lajur terakhir)
    for k, w in enumerate(wps):
        act = w.get("action", "goto")
        if prev is None or act in ("takeoff", "land", "refill") or prev.get("action") == "land":
            out.append(w)
            prev = w if act != "refill" else prev
            spraying = spraying and act not in ("land", "takeoff")
            continue
        hit = obs.hits((prev["x"], prev["y"], prev["z"]), (w["x"], w["y"], w["z"]),
                       transit=not spraying)
        if hit is None:
            out.append(w)
        else:
            t_in, t_out, top = hit
            vertical = math.hypot(w["x"] - prev["x"], w["z"] - prev["z"]) < 1e-6
            pa, pb = (prev["x"], prev["y"], prev["z"]), (w["x"], w["y"], w["z"])
            if spraying:                       # lajur semprot: lompati bagian terhalang saja
                seg = math.dist((prev["x"], prev["z"]), (w["x"], w["z"]))
                eps = EDGE_GAP / seg if seg > 0 else 0.0
                t_in, t_out = max(0.0, t_in - eps), min(1.0, t_out + eps)
                pa, pb = _lerp(prev, w, t_in), _lerp(prev, w, t_out)
                pa, pb = (pa[0], pa[1], pa[2]), (pb[0], pb[1], pb[2])
            h = None if vertical else hop_height(obs, pa, pb, top, y_max)
            back = None
            if h is None and not spraying and not vertical:
                # rintangan di awal segmen, ATAU rintangan jauh tetapi tidak bisa naik tegak di
                # ujung lajur (tajuk pohon di atasnya): mundur menyusuri lajur dulu
                back = _retreat(obs, lane_from, prev, w, y_max)
                if back is None:
                    back = _advance(obs, prev, w, _next_move(wps, k), y_max)
            if back is not None:
                hops += 1
                out.extend(back)
            elif h is None:
                unsolved += 1
                out.append(w)
            else:
                hops += 1
                if spraying:
                    # semprot sampai tepi rintangan, lompat, lanjutkan semprot sesudahnya
                    xin, yin, zin = pa
                    xout, yout, zout = pb
                    out.append(make_wp(xin, zin, yin, "spray", "off"))
                    out.append(make_wp(xin, zin, h, "goto"))
                    out.append(make_wp(xout, zout, h, "goto"))
                    if t_out < 1.0 - 1e-6:
                        out.append(make_wp(xout, zout, yout, "spray", "on"))
                        out.append(w)
                    else:                     # rintangan sampai ujung lajur
                        end = dict(w)
                        if end.get("action") == "spray" and end.get("arg") != "on":
                            end["action"] = "goto"
                            end.pop("arg", None)
                        out.append(end)       # type: ignore[arg-type]
                        if w.get("action") != "spray":
                            out.append(make_wp(w["x"], w["z"], w["y"], "spray", "on"))
                else:
                    out.append(make_wp(prev["x"], prev["z"], h, "goto"))
                    out.append(make_wp(w["x"], w["z"], h, "goto"))
                    if _is_spray_on(w):
                        # lompatan berakhir di awal lajur: turun dan tenang dulu, baru menyemprot
                        # (goto selesai saat |ey| < 0,6 m; menyemprot sambil turun = semprotan
                        # lebih lebar dan bisa jatuh di zona terlarang)
                        out.append(make_wp(w["x"], w["z"], w["y"], "goto"))
                        out.append(make_wp(w["x"], w["z"], w["y"], "hover", SETTLE_S))
                    out.append(w)
        if act == "spray":
            spraying = str(w.get("arg", "on")).lower() == "on"
        if math.hypot(w["x"] - prev["x"], w["z"] - prev["z"]) > 1e-6:
            lane_from = prev
        prev = w
    if hops:
        warnings.append(f"{hops} segmen melewati rintangan; diganti lompatan naik-seberang-turun.")
    if unsolved:
        warnings.append(f"{unsolved} segmen menabrak rintangan yang tidak bisa dilompati "
                        "(terlalu tinggi atau di jalur turun-naik); jalur mungkin menabrak.")
    return out, warnings


def shorten_leads(wps: list[Waypoint], obs: Obstacles,
                  inside: Callable[[float, float], bool] | None = None,
                  steps: Sequence[float] = (8.0, 4.0)) -> tuple[list[Waypoint], int]:
    """Titik ancang-ancang (waypoint berkunci "lead") yang jalurnya ke awal lajur terhalang
    rintangan, atau yang di luar batas peta, dipendekkan (8 m, 4 m) atau dibuang.
    Kembalikan (waypoint, jumlah diubah)."""
    out: list[Waypoint] = []
    changed = 0
    for i, w in enumerate(wps):
        if "lead" not in w or i == 0 or i + 1 >= len(wps):
            out.append(w)
            continue
        start = wps[i + 1]
        dx, dz = w["x"] - start["x"], w["z"] - start["z"]
        full = math.hypot(dx, dz)
        chosen: Waypoint | None = None
        for d in (full, *[s for s in steps if s < full]):
            k = d / full if full > 0 else 0.0
            cand = dict(w, x=start["x"] + dx * k, z=start["z"] + dz * k, lead=d)
            # jalan menuju titik ancang-ancang boleh dilompati (avoid); potongan ancang-ancang
            # ke awal lajur harus lurus dan bebas, agar drone menghadap arah lajur
            ok = inside is None or inside(cand["x"], cand["z"])
            ok = ok and obs.hits((cand["x"], cand["y"], cand["z"]),
                                 (start["x"], start["y"], start["z"]), transit=True) is None
            # kolom tegak di atas titik ancang-ancang harus bebas: lompatan rintangan turun
            # tegak ke titik ini (titik di bawah tajuk pohon = lompatan mustahil, drone menabrak
            # batang; ditemukan pada petak sawah acak)
            ok = ok and not obs.blocked_point(cand["x"], cand["z"], cand["y"], Y_MAX)
            if ok:
                chosen = cand                       # type: ignore[assignment]
                break
        if chosen is None or chosen["lead"] != full:
            changed += 1
        if chosen is not None:
            out.append(chosen)
    return out, changed


def check_points(points: Sequence[tuple[str, float, float, float]], obs: Obstacles,
                 y_hi: float) -> list[str]:
    """Peringatan untuk titik layanan (nama, x, z, y_rendah) yang kolom tegaknya terhalang."""
    out = []
    for name, x, z, y in points:
        if obs.blocked_point(x, z, y, y_hi):
            out.append(f"Kolom turun-naik di {name} ({x:g}, {z:g}) terhalang rintangan.")
    return out


def path_clear(wps: Sequence[Waypoint], obs: Obstacles) -> int:
    """Jumlah segmen yang masih menabrak (untuk uji)."""
    bad = 0
    for a, b in zip(wps, wps[1:], strict=False):
        if b.get("action") in ("takeoff", "refill") or a.get("action") in ("land", "refill"):
            continue
        if obs.hits((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) is not None:
            bad += 1
    return bad


__all__ = ["Box", "Obstacles", "world_boxes", "avoid", "check_points", "path_clear",
           "shorten_leads", "scenes_dir", "CLEARANCE"]
