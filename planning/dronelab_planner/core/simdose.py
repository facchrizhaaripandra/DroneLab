"""Tiruan model semprot simulator (`src/agri.js`) untuk menilai rencana M3 seperti skor resmi.

Model simulator:
  - lahan = grid sel persegi `cell` dari field.min..max (nx = round(lebar / cell));
    sel yang pusatnya di dalam zona noSpray tidak dihitung sebagai target;
  - tiap sampel 10 Hz saat menyemprot mengeluarkan flow*dt liter dari tangki dan membaginya rata
    ke semua sel (termasuk sel di luar grid) yang pusatnya di dalam lingkaran berjari-jari
    swath(y)/2 + 0,35*cell di bawah drone (y absolut). Bagian di luar grid = terbuang, di sel
    noSpray = terbuang;
  - cakupan = sel target dengan dosis di [lo, hi] * cell^2 liter (dosis tepat), dibagi jumlah
    sel target; pemborosan = (luar + noSpray + kelebihan di atas hi) / total;
  - tangki kosong saat menyemprot dihitung sekali per kejadian; isi ulang saat mendarat di H.

Gerak drone saat `goto` ditiru dengan profil kecepatan dari jejak replay (lihat
docs/hasil_integrasi.md): semprot dinyalakan saat drone masih bergerak ~1,5 m/s, kecepatan naik
ke batas `speed()` dengan konstanta waktu ~0,5 s, dan turun ke ~1 m/s di ujung segmen
(perlambatan ~4 m/s^2). Angin bisa ditambahkan (`wind` = {speed, dir}); jatuhnya semprot
bergeser alt/4 * kecepatan angin searah tiupan, seperti simulator.

Angin juga memengaruhi gerak drone (src/flight.js): saat terbang melawan angin, komponen kecepatan
ke arah datangnya angin dikurangi pecahan k = min(0,6; 0,5 * angin / WIND_RESIST), jadi drone
lebih lambat dan dosis per sel naik (angin 4,5 m/s: lajur tepat melawan angin ~21 % lebih
lambat). Ini ditiru. Hembusan (gust) yang mendorong drone bolak-balik dan arah angin yang
berayun TIDAK ditiru (acak menurut waktu sim); itu sisa selisih model vs resmi pada angin kencang.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from dronelab_planner.core.geometry import bbox
from dronelab_planner.core.planner import Waypoint

SPRAY_RADIUS_CELLS = 0.35
SAMPLE_DT = 0.1
START_SPEED = 1.5       # m/s saat spray("on") dijalankan (goto sebelumnya selesai bila v < 1,2)
RISE_TAU = 0.5          # s, konstanta waktu naik ke batas kecepatan
DECEL = 4.0             # m/s^2, perlambatan di ujung goto
END_SPEED = 1.0         # m/s, kecepatan saat goto dianggap sampai
FALL_SPEED = 4.0        # m/s, kecepatan jatuh semprotan (geser angin)
SWATH = (0.8, 2.0, 7.0)  # faktor, min, max (src/agri.js SWATH)
WIND_RESIST = 10.7      # m/s, src/config.js windResist


def swath(y: float) -> float:
    f, lo, hi = SWATH
    return min(hi, max(lo, f * y))


def disk_radius(y: float, cell: float) -> float:
    """Jari-jari lingkaran jatuhnya semprot pada ketinggian y."""
    return swath(y) / 2.0 + cell * SPRAY_RADIUS_CELLS


def wind_drift(wind: dict[str, Any] | None, y: float) -> tuple[float, float]:
    """Geser (dx, dz) tempat jatuh semprot dari ketinggian y oleh angin {speed, dir} (arah tiup,
    derajat, seperti simulator: x += sin(dir) * t * v, z -= cos(dir) * t * v, t = y / 4)."""
    if not wind or not wind.get("speed"):
        return (0.0, 0.0)
    d = math.radians(float(wind.get("dir", 0.0)))
    t = y / FALL_SPEED * float(wind["speed"])
    return (math.sin(d) * t, -math.cos(d) * t)


def segment_samples(length: float, speed: float, dt: float = SAMPLE_DT) -> np.ndarray:
    """Jarak tempuh (m) di tiap sampel sepanjang satu goto lurus sepanjang `length`."""
    out = []
    s = t = 0.0
    v0 = min(START_SPEED, speed)
    while s < length - 1e-9 and t < 600:
        rise = speed - (speed - v0) * math.exp(-t / RISE_TAU)
        brake = math.sqrt(END_SPEED ** 2 + 2.0 * DECEL * max(0.0, length - s))
        s = min(length, s + min(rise, brake) * dt)
        t += dt
        out.append(s)
    return np.array(out)


def segment_time(length: float, speed: float) -> float:
    """Lama satu goto lurus (s) menurut profil kecepatan."""
    return len(segment_samples(length, speed)) * SAMPLE_DT


class DoseGrid:
    """Grid dosis seperti `makeAgri` simulator."""

    def __init__(self, area: Sequence[tuple[float, float]], cell: float,
                 no_spray: Sequence[Any], dose_lo: float, dose_hi: float) -> None:
        box = bbox(list(area))
        self.x0, self.z0, self.cell = box.min_x, box.min_z, float(cell)
        self.nx = int(round((box.max_x - box.min_x) / cell))
        self.nz = int(round((box.max_z - box.min_z) / cell))
        cx = self.x0 + (np.arange(self.nx) + 0.5) * cell
        cz = self.z0 + (np.arange(self.nz) + 0.5) * cell
        X, Z = np.meshgrid(cx, cz, indexing="ij")
        self.nospray = np.zeros((self.nx, self.nz), dtype=bool)
        for r in no_spray:
            self.nospray |= (X >= r.min_x) & (X <= r.max_x) & (Z >= r.min_z) & (Z <= r.max_z)
        self.dose = np.zeros((self.nx, self.nz))
        self.nospray_cells = np.zeros((self.nx, self.nz))   # semprot yang jatuh di sel noSpray
        area_cell = cell * cell
        self.lo, self.hi = dose_lo * area_cell, dose_hi * area_cell
        self.total = self.outside = self.nospray_dose = 0.0

    def deposit(self, xs: np.ndarray, zs: np.ndarray, amounts: np.ndarray, rr: float) -> None:
        """Sebar `amounts[k]` liter di lingkaran berjari-jari rr di sekitar (xs[k], zs[k])."""
        if len(xs) == 0:
            return
        c = self.cell
        k = int(math.ceil(2 * rr / c)) + 2
        i0 = np.floor((xs - rr - self.x0) / c).astype(int)
        j0 = np.floor((zs - rr - self.z0) / c).astype(int)
        off = np.arange(k)
        ii_ = i0[:, None, None] + off[None, :, None]                 # (N, k, 1)
        jj_ = j0[:, None, None] + off[None, None, :]                 # (N, 1, k)
        px = self.x0 + (ii_ + 0.5) * c - xs[:, None, None]
        pz = self.z0 + (jj_ + 0.5) * c - zs[:, None, None]
        inside = np.hypot(px, pz) <= rr                             # (N, k, k)
        n = inside.sum(axis=(1, 2))
        self.total += float(amounts.sum())
        none = n == 0
        self.outside += float(amounts[none].sum())
        share = np.where(none, 0.0, amounts / np.maximum(n, 1))
        ii_, jj_ = np.broadcast_arrays(ii_, jj_)
        sh = np.broadcast_to(share[:, None, None], inside.shape)
        in_grid = inside & (ii_ >= 0) & (jj_ >= 0) & (ii_ < self.nx) & (jj_ < self.nz)
        self.outside += float(sh[inside & ~in_grid].sum())
        ii, jj, vv = ii_[in_grid], jj_[in_grid], sh[in_grid]
        ns = self.nospray[ii, jj]
        self.nospray_dose += float(vv[ns].sum())
        np.add.at(self.nospray_cells, (ii[ns], jj[ns]), vv[ns])
        np.add.at(self.dose, (ii[~ns], jj[~ns]), vv[~ns])

    def summary(self) -> dict[str, float]:
        target = ~self.nospray
        n_target = int(target.sum())
        good = (self.dose >= self.lo - 1e-9) & (self.dose <= self.hi + 1e-9) & target
        excess = float(np.clip(self.dose - self.hi, 0.0, None)[target].sum())
        wasted = self.outside + self.nospray_dose + excess
        return {
            "coverage": 100.0 * int(good.sum()) / n_target if n_target else 0.0,
            "sprayed": (100.0 * int(((self.dose > 0) & target).sum()) / n_target
                        if n_target else 0.0),
            "under": int(((self.dose < self.lo - 1e-9) & target).sum()),
            "over": int(((self.dose > self.hi + 1e-9) & target).sum()),
            "waste": 100.0 * min(1.0, wasted / self.total) if self.total > 0 else 100.0,
            "total": self.total,
            "sprayed_nospray_cells": int((self.nospray_cells > 1e-12).sum()),
        }


def upwind_speed(speed: float, ux: float, uz: float, wind: dict[str, Any] | None) -> float:
    """Kecepatan nyata drone yang diperintah `speed` ke arah satuan (ux, uz) dalam angin `wind`
    (src/flight.js: komponen melawan angin dikurangi k)."""
    if not wind or not wind.get("speed"):
        return speed
    ws = float(wind["speed"])
    d = math.radians(float(wind.get("dir", 0.0)))
    along = ux * math.sin(d) - uz * math.cos(d)
    if along >= 0:
        return speed
    k = min(0.6, ws / WIND_RESIST * 0.5)
    # sim: v - k (v . d) d; drone menjaga garis lurus, jadi yang dihitung komponen sepanjang lajur
    return speed * (1.0 - k * along * along)


def simulate_dose(area: Sequence[tuple[float, float]], no_spray: Sequence[Any],
                  params: dict[str, Any], wps: Sequence[Waypoint],
                  wind: dict[str, float] | None = None,
                  initial: np.ndarray | None = None) -> dict[str, Any]:
    """Nilai jalur semprot dengan model simulator. Kembalikan ringkasan + tangki + waktu semprot.

    `initial`: dosis (liter per sel, bentuk (nx, nz), tata letak src/agri.js) yang sudah ada
    sebelum jalur ini (R10: replan dari keadaan nyata)."""
    cell, flow = float(params["cell"]), float(params["flow"])
    capacity = float(params["tank_capacity"])
    speed = float(params["speed"])
    grid = DoseGrid(area, cell, no_spray, float(params["dose_lo"]), float(params["dose_hi"]))
    if initial is not None:
        if initial.shape != grid.dose.shape:
            raise ValueError(f"dosis awal {initial.shape} tidak cocok dengan grid lahan "
                             f"{grid.dose.shape}")
        grid.dose = grid.dose + np.where(grid.nospray, 0.0, initial)
    tank, empties, empty, spray_time = capacity, 0, False, 0.0
    drift = wind_drift(wind, FALL_SPEED)          # geser per meter ketinggian = drift / 4
    spraying = False
    prev: Waypoint | None = None
    for w in wps:
        act = w.get("action", "goto")
        if act == "refill":
            tank, empty = capacity, False
        if spraying and prev is not None and act not in ("takeoff", "refill"):
            ax, az, ay = prev["x"], prev["z"], prev["y"]
            dx, dz, dy = w["x"] - ax, w["z"] - az, w["y"] - ay
            length = math.sqrt(dx * dx + dz * dz + dy * dy)
            if length > 1e-9:
                flat = math.hypot(dx, dz)
                v = (upwind_speed(speed, dx / flat, dz / flat, wind) if flat > 1e-9 else speed)
                s = segment_samples(length, v)
                amt = np.full(len(s), flow * SAMPLE_DT)
                spray_time += len(s) * SAMPLE_DT
                # tangki: keluarkan sampai habis
                cum = np.cumsum(amt)
                give = np.clip(tank - (cum - amt), 0.0, amt)
                if tank > 1e-9 and cum[-1] >= tank - 1e-9 and not empty:
                    empties += 1
                    empty = True
                tank = max(0.0, tank - float(cum[-1]))
                f = s / length
                ys = ay + dy * f
                xs = ax + dx * f + drift[0] * ys / FALL_SPEED
                zs = az + dz * f + drift[1] * ys / FALL_SPEED
                for y in np.unique(np.round(ys, 2)):
                    m = np.round(ys, 2) == y
                    grid.deposit(xs[m], zs[m], give[m], disk_radius(float(y), cell))
        if act == "spray":
            spraying = str(w.get("arg", "on")).lower() == "on"
        elif act in ("land", "takeoff"):
            spraying = False
        if act != "refill":
            prev = w
    out = grid.summary()
    out.update({"empties": empties, "spray_time": spray_time})
    return out
