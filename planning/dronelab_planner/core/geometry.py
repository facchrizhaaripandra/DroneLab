"""Modul geometri: jarak, polygon, persegi (rect), clipping segmen, grid sel.

Konvensi koordinat (disepakati dengan pemilik simulator):
- satuan meter, sumbu tegak = Y (y-up, seperti three.js)
- bidang datar = (x, z); ketinggian = y
- titik asal (0, 0) = pad lepas landas (H)

Hanya bergantung pada numpy (shapely opsional, tidak dipakai di sini).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

Point = tuple[float, float]          # (x, z)
Point3 = tuple[float, float, float]  # (x, y, z)

EPS = 1e-9


def dist2d(a: Point, b: Point) -> float:
    """Jarak Euclid di bidang datar (x, z)."""
    return math.hypot(b[0] - a[0], b[1] - a[1])


def dist3d(a: Point3, b: Point3) -> float:
    """Jarak Euclid 3D untuk titik berformat (x, y, z)."""
    return math.sqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2)


def polyline_length(points: Sequence[Point]) -> float:
    """Panjang total poligaris 2D."""
    return sum(dist2d(points[i], points[i + 1]) for i in range(len(points) - 1))


# --------------------------------------------------------------------------
# Rect (persegi panjang sejajar sumbu)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Rect:
    """Persegi panjang sejajar sumbu: [min_x, max_x] x [min_z, max_z]."""

    min_x: float
    min_z: float
    max_x: float
    max_z: float

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Rect:
        """Dari format simulator: {"min": [x, z], "max": [x, z], ...}."""
        try:
            (x0, z0), (x1, z1) = d["min"], d["max"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Rect tidak valid: {d!r}") from exc
        return cls(float(x0), float(z0), float(x1), float(z1))

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_z - self.min_z

    def is_valid(self) -> bool:
        return self.max_x > self.min_x and self.max_z > self.min_z

    def contains(self, x: float, z: float) -> bool:
        return (self.min_x - EPS <= x <= self.max_x + EPS
                and self.min_z - EPS <= z <= self.max_z + EPS)

    def to_polygon(self) -> list[Point]:
        """Empat sudut berlawanan arah jarum jam."""
        return [(self.min_x, self.min_z), (self.max_x, self.min_z),
                (self.max_x, self.max_z), (self.min_x, self.max_z)]


# --------------------------------------------------------------------------
# Polygon
# --------------------------------------------------------------------------
def normalize_area(area: Any) -> list[Point]:
    """Ubah `area` menjadi daftar titik polygon [(x, z), ...].

    Menerima dua bentuk:
    - list titik: [[x, z], ...]  (format panduan)
    - dict persegi: {"min": [x, z], "max": [x, z]}  (format konfigurasi dunia)
    """
    if isinstance(area, dict):
        return Rect.from_dict(area).to_polygon()
    try:
        poly = [(float(p[0]), float(p[1])) for p in area]
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError(f"area tidak valid: {area!r}") from exc
    return poly


def polygon_area(poly: Sequence[Point]) -> float:
    """Luas polygon (rumus tali sepatu / shoelace), selalu positif."""
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, z1 = poly[i]
        x2, z2 = poly[(i + 1) % n]
        s += x1 * z2 - x2 * z1
    return abs(s) / 2.0


def bbox(poly: Sequence[Point]) -> Rect:
    """Kotak pembatas polygon."""
    xs = [p[0] for p in poly]
    zs = [p[1] for p in poly]
    return Rect(min(xs), min(zs), max(xs), max(zs))


def is_axis_aligned_rect(poly: Sequence[Point]) -> bool:
    """True bila polygon adalah persegi panjang sejajar sumbu (4 titik)."""
    if len(poly) != 4:
        return False
    def key(pts: Sequence[Point]) -> list[Point]:
        return sorted((round(x, 9), round(z, 9)) for x, z in pts)

    return key(poly) == key(bbox(poly).to_polygon())


def points_in_polygon(X: np.ndarray, Z: np.ndarray, poly: Sequence[Point]) -> np.ndarray:
    """Uji titik-dalam-polygon (ray casting), versi vektor untuk array X, Z."""
    X = np.asarray(X, dtype=float)
    Z = np.asarray(Z, dtype=float)
    inside = np.zeros(X.shape, dtype=bool)
    n = len(poly)
    for i in range(n):
        x1, z1 = poly[i]
        x2, z2 = poly[(i + 1) % n]
        cond = (z1 > Z) != (z2 > Z)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_int = (x2 - x1) * (Z - z1) / (z2 - z1) + x1
        inside ^= cond & (X < x_int)
    return inside


def point_in_polygon(x: float, z: float, poly: Sequence[Point]) -> bool:
    """Uji satu titik di dalam polygon."""
    return bool(points_in_polygon(np.array(x), np.array(z), poly))


# --------------------------------------------------------------------------
# Segmen
# --------------------------------------------------------------------------
def segment_rect_interval(a: Point, b: Point, rect: Rect) -> tuple[float, float] | None:
    """Rentang parameter [t0, t1] (0..1) bagian segmen a-b yang berada di dalam rect.

    Memakai Liang–Barsky: titik segmen P(t) = a + t*(b-a). Mengembalikan None
    bila segmen tidak menyentuh rect.
    """
    dx, dz = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - rect.min_x), (dx, rect.max_x - a[0]),
                 (-dz, a[1] - rect.min_z), (dz, rect.max_z - a[1])):
        if abs(p) < EPS:
            if q < 0:
                return None
        else:
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
            if t0 > t1:
                return None
    return (t0, t1)


def segment_rect_overlap(a: Point, b: Point, rect: Rect) -> float:
    """Panjang bagian segmen a-b yang berada di dalam rect."""
    iv = segment_rect_interval(a, b, rect)
    if iv is None:
        return 0.0
    return max(0.0, (iv[1] - iv[0]) * math.hypot(b[0] - a[0], b[1] - a[1]))


def horizontal_intervals(poly: Sequence[Point], v: float) -> list[tuple[float, float]]:
    """Irisan garis {koordinat kedua = v} dengan polygon, sebagai rentang koordinat pertama.

    Titik polygon berformat (u, n); garis dipindai pada n = v. Berlaku untuk
    polygon cekung (hasilnya bisa lebih dari satu rentang), diurutkan menaik.
    """
    xs: list[float] = []
    count = len(poly)
    for i in range(count):
        u1, n1 = poly[i]
        u2, n2 = poly[(i + 1) % count]
        if (n1 > v) != (n2 > v):
            xs.append(u1 + (v - n1) * (u2 - u1) / (n2 - n1))
    xs.sort()
    return [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def segment_hits_rect(a: Point, b: Point, rect: Rect) -> bool:
    """True bila segmen a-b masuk ke dalam rect (termasuk segmen berpanjang nol)."""
    if dist2d(a, b) < EPS:
        return rect.contains(a[0], a[1])
    return segment_rect_overlap(a, b, rect) > EPS


def point_segment_distance(X: np.ndarray, Z: np.ndarray, a: Point, b: Point) -> np.ndarray:
    """Jarak titik-titik (X, Z) ke segmen a-b (vektor)."""
    ax, az = a
    dx, dz = b[0] - ax, b[1] - az
    l2 = dx * dx + dz * dz
    if l2 < 1e-18:
        return np.hypot(X - ax, Z - az)
    t = np.clip(((X - ax) * dx + (Z - az) * dz) / l2, 0.0, 1.0)
    return np.hypot(X - (ax + t * dx), Z - (az + t * dz))


def heading(a: Point, b: Point) -> float:
    """Arah gerak a→b (radian) di bidang (x, z)."""
    return math.atan2(b[1] - a[1], b[0] - a[0])


def turn_angle(h1: float, h2: float) -> float:
    """Selisih sudut terkecil antara dua arah, rentang [0, pi]."""
    d = abs(h2 - h1) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


# --------------------------------------------------------------------------
# Grid sel
# --------------------------------------------------------------------------
def cell_centers(rect: Rect, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """Pusat sel grid berukuran `cell` m yang menutupi rect.

    Sel di tepi yang tidak penuh dipotong sesuai batas rect, lalu pusatnya
    dihitung dari sel terpotong tersebut. Mengembalikan meshgrid (X, Z)
    berbentuk (nz, nx).
    """
    if cell <= 0:
        raise ValueError("cell harus > 0")
    nx = max(1, math.ceil(rect.width / cell - 1e-9))
    nz = max(1, math.ceil(rect.height / cell - 1e-9))
    ex = np.minimum(rect.min_x + np.arange(nx + 1) * cell, rect.max_x)
    ez = np.minimum(rect.min_z + np.arange(nz + 1) * cell, rect.max_z)
    cx = (ex[:-1] + ex[1:]) / 2.0
    cz = (ez[:-1] + ez[1:]) / 2.0
    return np.meshgrid(cx, cz)
