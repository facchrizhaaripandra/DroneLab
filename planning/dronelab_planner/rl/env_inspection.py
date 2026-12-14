"""Model penerbangan skrip M5 untuk lingkungan latih (kontrak v0.3 bagian 1, paritas tahap 4 A).

Skrip DSL M5 (`takeoff`, `goto`, `rotate`, `look`, `hover`, `photo`, `if (detect(..)) { mark(); }`,
`speed`, `land`, `return_home`) diterbangkan dengan model waktu yang sama dengan planner
(`core/metrics.py`: `travel_time`, biaya goto, laju putar) dan aturan arah hadap simulator
(`src/commander.js`: goto lebih dari 3 m memutar drone ke tujuan; `rotate` relatif). Hasilnya
perkiraan model B, bukan skor simulator:
  - `time_s`: lama run (skrip selesai; bila tidak mendarat di H ditambah `TAIL_S` seperti headless);
  - `panels`: panel terfoto menurut aturan penilai (`src/scoring.js` inspectionState: pusat panel di
    bingkai kamera 16:9 FOV tegak 70 derajat, menghadap fasad, jarak <= `panel_range`);
  - `safe_share`: bagian waktu dekat struktur (<= `near_band`) yang berada di pita `safe`.
Cacat tidak dimodelkan (planner tidak tahu letaknya).

`fly_inspection(mission, parts, cut_at_s=None, after=None)` meniru `runHeadless` dengan `cutAtS` dan
`after`: skrip dipotong di detik itu (posisi diinterpolasi di perintah yang sedang berjalan) lalu
`after` diterbangkan dari keadaan model itu.
"""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

import numpy as np

from dronelab_planner.core.metrics import LAND_SPEED, TAKEOFF_SPEED
from dronelab_planner.inspection.planner import INSPECT_DEFAULTS, _box_dists, wrap180

TAIL_S = 3.0                 # src/headless.js: tunggu sesudah skrip selesai
GOTO_TURN = 3.0              # src/commander.js: goto lebih jauh dari ini memutar drone
HOME_CRUISE = 34.0           # src/autopilot.js: return_home naik ke >= 34 m
VFOV, ASPECT = 70.0, 16.0 / 9.0
_TAN = math.tan(math.radians(VFOV / 2))
_STMT = re.compile(r"([A-Za-z_]+)\s*\(([^()]*(?:\([^()]*\))?[^()]*)\)\s*;?")

Point3 = tuple[float, float, float]


def parse_statements(text: str) -> list[tuple[str, list[Any]]]:
    """Perintah skrip berurutan. `if (detect(..)) { ... }` dibuka: isinya dianggap berjalan (mark
    tidak memakan waktu dan tidak mengubah gerak, jadi hasil detect tidak penting untuk model)."""
    out: list[tuple[str, list[Any]]] = []
    src = re.sub(r"//[^\n]*", "", text)
    src = re.sub(r"if\s*\(\s*detect\([^)]*\)\s*\)\s*\{", "", src).replace("}", "")
    for m in _STMT.finditer(src):
        name, raw = m.group(1), m.group(2).strip()
        args: list[Any] = []
        for a in [x.strip() for x in raw.split(",")] if raw else []:
            args.append(a.strip('"') if a.startswith('"') else float(a))
        out.append((name, args))
    return out


def project(pos: Sequence[float], yaw: float, pitch: float, o: Sequence[float]
            ) -> tuple[float, float, float] | None:
    """(jarak, u, v) titik `o` di bingkai kamera, atau None bila di belakang (src/camera-model.js)."""
    y, p = math.radians(yaw), math.radians(pitch)
    sy, cy, sp, cp = math.sin(y), math.cos(y), math.sin(p), math.cos(p)
    dx, dy, dz = o[0] - pos[0], o[1] - pos[1], o[2] - pos[2]
    z = dx * sy * cp + dy * sp - dz * cy * cp
    if z < 0.5:
        return None
    x = dx * cy + dz * sy
    up = -dx * sy * sp + dy * cp + dz * cy * sp
    u = 0.5 + x / (z * _TAN * ASPECT) / 2
    v = 0.5 - up / (z * _TAN) / 2
    return math.sqrt(dx * dx + dy * dy + dz * dz), u, v


def panels_in_photo(mission: dict[str, Any], pos: Sequence[float], yaw: float, pitch: float,
                    panel_range: float) -> set[int]:
    out = set()
    for p in mission["panels"]:
        facing = (pos[0] - p["x"]) * p["nx"] + (pos[2] - p["z"]) * p["nz"] > 0
        pr = project(pos, yaw, pitch, (p["x"], p["y"], p["z"]))
        if pr and facing and pr[0] <= panel_range and 0 <= pr[1] <= 1 and 0 <= pr[2] <= 1:
            out.add(int(p["id"]))
    return out


# ------------------------------------------------------------------ dinamika (src/flight.js PHYS)
STEP = 1.0 / 60.0
SAMPLE_STEPS = 6                   # src/headless.js: sampel 10 Hz
MAX_H, MAX_V, MAX_YAW = 8.0, 3.0, 90.0
TAU_H, TAU_V, TAU_YAW = 0.45, 0.3, 0.2
ACC_H, ACC_V = 12.0, 6.0
HOME_R = 3.0                       # src/missions.js: mendarat di H dalam radius ini


def _approach(v: float, target: float, tau: float, cap: float) -> float:
    dv = (target - v) * (1.0 - math.exp(-STEP / tau))
    return v + max(-cap * STEP, min(cap * STEP, dv))


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else min(v, hi)


class Flight:
    """Tiruan simulator tanpa angin: fisika `src/flight.js` (laju menyusul target dengan tau dan
    batas percepatan) dan kontroler perintah `src/commander.js` / `src/autopilot.js`, satu langkah
    1/60 s. Drone mulai mendarat di H menghadap -Z, gimbal -10 (src/headless.js)."""

    def __init__(self) -> None:
        self.pos = [0.0, 0.0, 0.0]
        self.vel = [0.0, 0.0, 0.0]
        self.yaw, self.yaw_rate = 0.0, 0.0
        self.mode = "landed"
        self.takeoff_alt = 0.0
        self.gimbal = -10.0
        self.cap: float | None = None
        self.steps = 0
        self.samples: list[tuple[float, float, float]] = []
        self.photos: list[tuple[float, tuple[float, float, float], float, float]] = []
        self.prog: list[tuple[str, list[Any]]] = []
        self.pc = 0
        self.cur: dict[str, Any] | None = None
        self.state = "done"
        self.ap: dict[str, Any] | None = None

    @property
    def t(self) -> float:
        return self.steps * STEP

    # ---- perintah
    def load(self, stmts: list[tuple[str, list[Any]]]) -> None:
        self.prog, self.pc, self.cur, self.cap, self.state = stmts, 0, None, None, "running"
        self.ap = None

    def _command(self) -> tuple[float, float, float, float]:
        """Aksi (yaw, climb, strafe, forward) langkah ini dari skrip."""
        for _ in range(500):
            if self.cur is None:
                if self.pc >= len(self.prog):
                    self.state = "done"
                    return (0.0, 0.0, 0.0, 0.0)
                name, args = self.prog[self.pc]
                self.pc += 1
                self.cur = {"name": name, "args": args, "t": 0.0, "started": False}
            done, act = self._exec(self.cur)
            if not done:
                return act
            self.cur = None
        return (0.0, 0.0, 0.0, 0.0)

    def _exec(self, c: dict[str, Any]) -> tuple[bool, tuple[float, float, float, float]]:
        z = (0.0, 0.0, 0.0, 0.0)
        n, ar = c["name"], c["args"]
        c["t"] += STEP
        if n in ("look", "photo", "mark", "speed", "spray", "record"):
            if n == "look":
                self.gimbal = float(ar[0])
            elif n == "speed":
                self.cap = float(ar[0])
            elif n == "photo":
                self.photos.append((self.t, (self.pos[0], self.pos[1], self.pos[2]),
                                    self.yaw % 360.0, self.gimbal))
            return True, z
        if n == "takeoff":
            if not c["started"]:
                c["started"] = True
                if self.mode == "landed":
                    self.takeoff_alt = _clamp(float(ar[0]), 1.0, 50.0)
                    self.mode = "takeoff"
            if self.mode == "flying":
                e = float(ar[0]) - self.pos[1]
                return abs(e) < 0.4 and abs(self.vel[1]) < 0.5, (0.0, _clamp(e * 0.8, -1, 1), 0.0, 0.0)
            return False, z
        if n == "land":
            if self.mode == "landed":
                return True, z
            if not c["started"]:
                c["started"] = True
                if self.mode in ("flying", "takeoff"):
                    self.mode = "landing"
            return False, z
        if n == "hover":
            return c["t"] >= float(ar[0]), z
        if n == "return_home":
            if not c["started"]:
                c["started"] = True
                if self.mode == "landed":
                    return True, z
                self.ap = {"phase": "climb", "cruise": max(self.pos[1], HOME_CRUISE)}
            act = self._autopilot()
            return self.ap is None and self.mode == "landed", act
        if self.mode != "flying":
            return False, z
        if n == "rotate":
            if not c["started"]:
                c["started"] = True
                c["target"] = self.yaw + float(ar[0])
            err = c["target"] - self.yaw
            return (abs(err) < 2 and abs(self.yaw_rate) < 10), (_clamp(err / 30, -1, 1), 0.0, 0.0, 0.0)
        if n == "goto":
            if not c["started"]:
                c["started"] = True
                c["tx"], c["tz"] = float(ar[0]), float(ar[1])
                c["ty"] = float(ar[2]) if len(ar) > 2 else self.pos[1]
            ex, ez, ey = c["tx"] - self.pos[0], c["tz"] - self.pos[2], c["ty"] - self.pos[1]
            dist = math.hypot(ex, ez)
            climb = _clamp(ey * 0.8, -1, 1)
            if dist > GOTO_TURN:
                err = wrap180(math.degrees(math.atan2(ex, -ez)) - self.yaw)
                yaw = _clamp(err / 30, -1, 1)
                fwd = _clamp(dist / 6, 0, 1) * max(0.0, math.cos(math.radians(err)))
                strafe = 0.0
            else:
                y = math.radians(self.yaw)
                fwd = _clamp((ex * math.sin(y) - ez * math.cos(y)) / 4, -1, 1)
                strafe = _clamp((ex * math.cos(y) + ez * math.sin(y)) / 4, -1, 1)
                yaw = 0.0
            if self.cap is not None:
                limit, h = self.cap / MAX_H, math.hypot(fwd, strafe)
                if h > limit:
                    fwd, strafe = fwd * limit / h, strafe * limit / h
            speed = math.hypot(self.vel[0], self.vel[2])
            return (dist < 1.0 and abs(ey) < 0.6 and speed < 1.2), (yaw, climb, strafe, fwd)
        return True, z                       # perintah lain (pickup, drop, ...) diabaikan di M5

    def _autopilot(self) -> tuple[float, float, float, float]:
        ap = self.ap
        if ap is None or self.mode != "flying":
            self.ap = None
            return (0.0, 0.0, 0.0, 0.0)
        climb = _clamp((ap["cruise"] - self.pos[1]) * 0.8, -1, 1)
        if ap["phase"] == "climb":
            if self.pos[1] >= ap["cruise"] - 0.5:
                ap["phase"] = "cruise"
            return (0.0, climb, 0.0, 0.0)
        dx, dz = -self.pos[0], -self.pos[2]
        dist = math.hypot(dx, dz)
        if dist < 1 and math.hypot(self.vel[0], self.vel[2]) < 1:
            self.mode = "landing"
            self.ap = None
            return (0.0, climb, 0.0, 0.0)
        err = wrap180(math.degrees(math.atan2(dx, -dz)) - self.yaw)
        return (_clamp(err / 30, -1, 1), climb, 0.0,
                _clamp(dist / 12, 0, 1) * max(0.0, math.cos(math.radians(err))))

    # ---- fisika
    def _physics(self, a: tuple[float, float, float, float]) -> None:
        ayaw, climb, strafe, fwd = a
        yr = math.radians(self.yaw)
        fx, fz, rx, rz = math.sin(yr), -math.cos(yr), math.cos(yr), math.sin(yr)
        tvx = tvy = tvz = tyaw = 0.0
        if self.mode == "takeoff":
            rem = self.takeoff_alt - self.pos[1]
            tvy = _clamp(rem * 1.2, 0.3, TAKEOFF_SPEED)
            if rem <= 0.05:
                self.mode = "flying"
        elif self.mode == "flying":
            f, s = fwd * MAX_H, strafe * MAX_H
            tvx, tvz = fx * f + rx * s, fz * f + rz * s
            tvy, tyaw = climb * MAX_V, ayaw * MAX_YAW
        elif self.mode == "landing":
            tvy = -_clamp(0.4 + self.pos[1] * 1.1, 0.4, LAND_SPEED)
        if self.mode == "landed":
            return
        self.vel[0] = _approach(self.vel[0], tvx, TAU_H, ACC_H)
        self.vel[2] = _approach(self.vel[2], tvz, TAU_H, ACC_H)
        self.vel[1] = _approach(self.vel[1], tvy, TAU_V, ACC_V)
        self.yaw_rate = _approach(self.yaw_rate, tyaw, TAU_YAW, 1e9)
        self.yaw += self.yaw_rate * STEP
        for k in range(3):
            self.pos[k] += self.vel[k] * STEP
        if self.pos[1] <= 0.03 and self.vel[1] <= 0 and (
                self.mode == "landing"
                or (self.mode == "flying" and math.hypot(self.vel[0], self.vel[2]) < 2)):
            self.pos[1] = 0.0
            self.vel = [0.0, 0.0, 0.0]
            self.yaw_rate = 0.0
            self.mode = "landed"

    def step(self) -> None:
        act = self._command() if self.state == "running" else (0.0, 0.0, 0.0, 0.0)
        self._physics(act)
        self.steps += 1
        if self.steps % SAMPLE_STEPS == 0:
            self.samples.append((self.pos[0], self.pos[1], self.pos[2]))

    def landed_home(self) -> bool:
        return self.mode == "landed" and math.hypot(self.pos[0], self.pos[2]) < HOME_R


def _parts(scripts: str | Sequence[str]) -> list[tuple[str, list[Any]]]:
    seq = [scripts] if isinstance(scripts, str) else list(scripts)
    return [s for part in seq for s in parse_statements(part)]


def fly_inspection(mission: dict[str, Any], scripts: str | Sequence[str], *,
                   cut_at_s: float | None = None, after: str | Sequence[str] | None = None,
                   inspect: dict[str, Any] | None = None, max_s: float = 1200.0
                   ) -> dict[str, Any]:
    """Perkiraan model B untuk satu run M5 (lihat docstring modul), urutan langkah seperti
    `runHeadless`: bagian berikutnya dimuat sesudah bagian sebelumnya selesai, potongan di
    `cut_at_s` mengganti skrip dengan `after`, run berakhir saat mendarat di H dengan semua panel
    terfoto (cacat dianggap ikut ditemukan) atau `TAIL_S` sesudah skrip habis."""
    lim = {**INSPECT_DEFAULTS, **(inspect or {})}
    pr = float(lim["panel_range"])
    seq = [scripts] if isinstance(scripts, str) else list(scripts)
    parts = [parse_statements(p) for p in seq]
    rest = None if after is None else [parse_statements(p) for p in
                                       ([after] if isinstance(after, str) else list(after))]
    f = Flight()
    f.load(parts[0])
    part, tail, cut_pos = 0, 0.0, None
    covered: set[int] = set()
    n_photo = 0
    all_ids = {int(p["id"]) for p in mission["panels"]}
    while f.steps < round(max_s / STEP):
        f.step()
        for _, pos, yaw, pitch in f.photos[n_photo:]:
            covered |= panels_in_photo(mission, pos, yaw, pitch, pr)
        n_photo = len(f.photos)
        if f.landed_home() and covered >= all_ids:
            break                                    # misi selesai (mendarat di H)
        if f.state == "done" and part < len(parts) - 1:
            part += 1
            f.load(parts[part])
            tail = 0.0
        if cut_pos is None and cut_at_s is not None and f.t >= cut_at_s:
            cut_pos = list(f.pos)
            if rest is None:
                break
            parts, part = rest, 0
            f.load(parts[0])
            tail = 0.0
        if f.state != "running":
            tail += STEP
            if tail >= TAIL_S:
                break
    s = {k: float(v) for k, v in mission["structure"].items()}
    safe = mission.get("safe") or {"min": lim["safe_min"], "max": lim["safe_max"]}
    pts = np.array(f.samples) if f.samples else np.zeros((0, 3))
    pts = pts[pts[:, 1] >= 0.5] if len(pts) else pts
    share = 0.0
    if len(pts):
        d = _box_dists(s, pts)
        near = d <= float(lim["near_band"])
        ok = near & (d >= float(safe["min"])) & (d <= float(safe["max"]))
        share = float(ok.sum() / near.sum()) if near.any() else 0.0
    return {"time_s": round(f.t, 2), "panels": sorted(covered),
            "coverage_pct": round(100.0 * len(covered) / len(mission["panels"]), 2),
            "safe_share": round(share, 3), "photos": len(f.photos), "cut_pos": cut_pos,
            "landed_home": f.landed_home()}
