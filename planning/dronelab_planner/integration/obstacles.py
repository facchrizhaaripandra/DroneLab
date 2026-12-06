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
from collections.abc import Sequence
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

    def hits(self, a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float] | None:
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
        m = self.column_margin if abs(dx) < 1e-9 and abs(dz) < 1e-9 else self.margin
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

    def blocked_point(self, x: float, z: float, y_lo: float, y_hi: float) -> bool:
        """Kolom tegak di (x, z) antara y_lo..y_hi menabrak kotak?"""
        return self.hits((x, y_lo, z), (x, y_hi, z)) is not None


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
        tops = [hit[2] for hit in (obs.hits(p, q) for p, q in legs) if hit is not None]
        if not tops:
            return h
        h = max(h, max(tops) + CLEARANCE)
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
    for w in wps:
        act = w.get("action", "goto")
        if prev is None or act in ("takeoff", "land", "refill") or prev.get("action") == "land":
            out.append(w)
            prev = w if act != "refill" else prev
            spraying = spraying and act not in ("land", "takeoff")
            continue
        hit = obs.hits((prev["x"], prev["y"], prev["z"]), (w["x"], w["y"], w["z"]))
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
            if h is None:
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
                    out.append(w)
        if act == "spray":
            spraying = str(w.get("arg", "on")).lower() == "on"
        prev = w
    if hops:
        warnings.append(f"{hops} segmen melewati rintangan; diganti lompatan naik-seberang-turun.")
    if unsolved:
        warnings.append(f"{unsolved} segmen menabrak rintangan yang tidak bisa dilompati "
                        "(terlalu tinggi atau di jalur turun-naik); jalur mungkin menabrak.")
    return out, warnings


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
           "scenes_dir", "CLEARANCE"]
