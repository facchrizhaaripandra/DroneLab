"""Lingkungan latih M3 (R2): pilih lajur berikutnya dan arahnya.

Lajur berasal dari rancangan sapuan klasik (`SweepConfig`: ketinggian, jarak lajur, sudut, geser,
ancang-ancang; bawaan = pilihan terbaik boustrophedon), jadi semua aturan keselamatan dan dosis
tetap dari planner klasik. RL hanya mengatur urutan kunjungan (`SweepConfig.order`).

- state  : tiap slot lajur [awal x, z, akhir x, z (dinormalisasi), panjang / panjang terbesar,
           sudah disemprot], lalu [posisi drone x, z, sisa tangki (0..1), pecahan lajur selesai,
           angin x, z (m/s / WIND_SCALE, arah tiup), baterai (0..1)] (v2, R10-3).
- aksi   : 2 x indeks lajur + arah (0 = maju, 1 = dibalik); topeng: lajur yang ada dan belum
           disemprot, dan arah tanpa ancang-ancang lurus (titik ancang-ancang dibuang karena
           terhalang/di luar peta) bila arah sebaliknya punya. Tanpa ancang-ancang drone mulai
           menyemprot sambil memutar badan dan lajurnya melengkung; model dosis tidak meniru itu
           (uji paritas R3, docs/rl.md), jadi RL tidak boleh memilihnya.
- reward : (v3, R10-3) jumlah reward satu episode = perkiraan skor resmi M3 - 100 (poin,
           `core/padservice.py m3_score_estimate`: cakupan 40, pemborosan 20, efisiensi 20 =
           faktor waktu 360-660 s dan ganti baterai x cakupan, ketinggian/kecepatan 10, tangki
           10), dikurangi 5 per pelanggaran lain (sel noSpray tersemprot, zona noFly, dsb.).
           Per langkah: -(tambahan kehilangan poin efisiensi) dari model waktu/baterai
           (`core/metrics.py simulate`: melawan angin lebih lambat, transit, isi ulang, jeda di H
           termasuk ganti baterai), dengan anggapan cakupan penuh. Di akhir episode rencana
           dipasca-proses (rintangan), dinilai dengan model dosis simulator (cakupan harapan di
           bawah hembusan), dan selisihnya ke perkiraan skor ditambahkan.
           (v1: panjang jalur + 0,5/poin cakupan; v2: waktu + 0,5/poin cakupan.)
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import numpy as np

from dronelab_planner.core.geometry import bbox, dist2d
from dronelab_planner.core.metrics import compute_metrics, simulate
from dronelab_planner.core.padservice import M3_WEIGHTS, m3_efficiency, m3_score_estimate
from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.core.simdose import SAMPLE_DT, segment_time, upwind_speed
from dronelab_planner.coverage.boustrophedon import (
    DEFAULT_LEAD,
    PIECE_OVERHEAD,
    _zones_on_grid,
    plan_boustrophedon,
)
from dronelab_planner.coverage.sweep import SweepConfig, build_sweep_plan, sweep_lanes

MAX_LANES = 24
EXTRA = 7               # angka keadaan sesudah slot lajur (lihat docstring "state")
WIND_SCALE = 5.0        # m/s; angin kurikulum 1-5 m/s
VIOLATION_WEIGHT = 5.0     # poin per pelanggaran selain tangki kosong (yang sudah ada di skor)


def best_config(problem: Problem, options: dict[str, Any] | None = None) -> SweepConfig:
    """Rancangan sapuan pilihan boustrophedon (tanpa urutan); dasar lajur untuk RL."""
    plan = plan_boustrophedon(problem, options or {})
    cfg = plan.metadata.get("sweep_config")
    if not cfg:
        raise ValueError("rencana terbaik bukan sapuan lajur; tidak ada lajur untuk RL")
    return SweepConfig(**cfg)


def quick_config(problem: Problem, altitude: float = 4.0, factor: float = 0.75) -> SweepConfig:
    """Rancangan sapuan cepat tanpa pencarian (untuk kurikulum dunia acak): lajur sejajar sisi
    terpanjang, jarak = factor x diameter lingkaran semprot, ancang-ancang bawaan."""
    from dronelab_planner.core.simdose import disk_radius

    p = problem.params()
    cell = float(p["cell"])
    box = bbox(list(problem.area))
    angle = 0.0 if (box.max_x - box.min_x) >= (box.max_z - box.min_z) else 90.0
    rr = disk_radius(altitude, cell)
    pad = rr - (cell / 2.0 if _zones_on_grid(problem, cell) else 0.0) + 0.05
    return SweepConfig(angle, altitude, float(p["speed"]), False, 0.02, spacing=factor * 2 * rr,
                       lead=DEFAULT_LEAD, zone_pad=max(pad, 0.05), piece_overhead=PIECE_OVERHEAD)


class CoverageEnv:
    """Satu lahan dengan satu rancangan sapuan. `reset()` mengulang dari H dengan tangki penuh."""

    def __init__(self, problem: Problem, cfg: SweepConfig | None = None,
                 postprocess: Callable[[Plan], Plan] | None = None,
                 max_lanes: int = MAX_LANES) -> None:
        self.problem = problem
        self.cfg = replace(cfg or best_config(problem), order=None)
        self.postprocess = postprocess
        self.lanes = sweep_lanes(problem, self.cfg)
        if not self.lanes:
            raise ValueError("tidak ada lajur yang bisa disemprot")
        if len(self.lanes) > max_lanes:
            raise ValueError(f"{len(self.lanes)} lajur melebihi max_lanes={max_lanes}")
        self.max_lanes = max_lanes
        p = problem.params()
        self._cap = float(p["tank_capacity"]) * (1.0 - self.cfg.tank_reserve)
        self._flow = float(p["flow"])
        box = bbox(list(problem.area))
        self._center = ((box.min_x + box.max_x) / 2, (box.min_z + box.max_z) / 2)
        self._scale = max(1.0, (box.max_x - box.min_x) / 2, (box.max_z - box.min_z) / 2)
        self._lens = [sum(dist2d(p0, q0) for p0, q0 in lane) for lane in self.lanes]
        self._dscale = max(1.0, float(sum(self._lens)))
        self._params = dict(p, speed=float(self.cfg.speed))
        self._battery = float(p["battery"])
        wind = p.get("wind") or {}
        ws, wd = float(wind.get("speed") or 0.0), math.radians(float(wind.get("dir", 0.0)))
        self._wind = (math.sin(wd) * ws / WIND_SCALE, -math.cos(wd) * ws / WIND_SCALE)
        self._cache: tuple[tuple, dict[str, Any]] | None = None
        self.observation_size = 6 * max_lanes + EXTRA
        self.action_size = 2 * max_lanes
        self.order: list[tuple[int, bool]] = []
        self._loss = 0.0
        self.approach_ok = [[self._straight_approach(i, r) for r in (False, True)]
                            for i in range(len(self.lanes))]

    def _straight_approach(self, lane: int, rev: bool, min_lead: float = 4.0) -> bool:
        """Arah lajur ini didahului titik ancang-ancang segaris (>= min_lead m) setelah
        pasca-proses rintangan? Tidak bergantung urutan (lihat shorten_leads)."""
        if self.cfg.lead <= 0:
            return True
        wps = [w for r in self.plan([(lane, rev)]).routes for w in r["waypoints"]]
        for i, w in enumerate(wps):
            if w.get("action") == "spray" and str(w.get("arg")) == "on":
                # rotate (integration/heading.py) tidak memindahkan drone: lihat titik sebelumnya
                prev = next(x for x in reversed(wps[:i]) if x.get("action") != "rotate")
                nxt = next(x for x in wps[i + 1:] if x.get("action") == "spray")
                ux, uz = nxt["x"] - w["x"], nxt["z"] - w["z"]
                n = math.hypot(ux, uz)
                px, pz = prev["x"] - w["x"], prev["z"] - w["z"]
                behind = -(px * ux + pz * uz) / n
                side = abs(-px * uz + pz * ux) / n
                if prev.get("action") != "goto" or behind < min_lead - 1e-6 or side > 0.2:
                    return False
        return True

    # ---- rencana ------------------------------------------------------------
    def plan(self, order: list[tuple[int, bool]] | None = None, post: bool = True) -> Plan:
        """Rencana lengkap untuk urutan (bawaan: urutan episode); `post` = pasca-proses
        rintangan."""
        order = self.order if order is None else order
        plan = build_sweep_plan(self.problem, replace(self.cfg, order=tuple(order)))
        assert isinstance(plan, Plan)
        plan.metadata.update({"method": "rl", "order": [list(o) for o in order]})
        if post and self.postprocess is not None:
            plan = self.postprocess(plan)
        return plan

    def classical_order(self) -> list[tuple[int, bool]]:
        """Urutan yang dipilih planner klasik untuk rancangan yang sama (pembanding)."""
        plan = build_sweep_plan(self.problem, self.cfg)
        assert isinstance(plan, Plan)
        starts = []
        wps = [w for r in plan.routes for w in r["waypoints"]]
        for w in wps:
            if w.get("action") == "spray" and str(w.get("arg")) == "on":
                starts.append((w["x"], w["z"]))
        out: list[tuple[int, bool]] = []
        for x, z in starts:
            for i, lane in enumerate(self.lanes):
                if any((i, r) in out for r in (False, True)):
                    continue
                if dist2d((x, z), lane[0][0]) < 1e-6:
                    out.append((i, False))
                    break
                if dist2d((x, z), lane[-1][1]) < 1e-6:
                    out.append((i, True))
                    break
        return out

    def _sim(self) -> dict[str, Any]:
        """Model waktu/baterai (`simulate`) untuk urutan sekarang tanpa pasca-proses (di-cache)."""
        key = tuple(self.order)
        if self._cache is None or self._cache[0] != key:
            wps = [w for r in self.plan(post=False).routes for w in r["waypoints"]]
            self._cache = (key, simulate(self._params, self.problem.depot, wps))
        return self._cache[1]

    # ---- antarmuka gaya Gymnasium -----------------------------------------
    def _state(self) -> tuple[tuple[float, float], float]:
        """Posisi dan sisa tangki (pecahan) setelah urutan sekarang, dari rencana planner."""
        if not self.order:
            return tuple(self.problem.depot), 1.0      # type: ignore[return-value]
        plan = self.plan(post=False)
        wps = [w for r in plan.routes for w in r["waypoints"]]
        tank, on = self._cap, None
        for w in wps[:-2]:                              # tanpa pulang + mendarat akhir
            if w.get("action") == "refill":
                tank = self._cap
            if w.get("action") == "spray":
                if str(w.get("arg")) == "on":
                    on = (w["x"], w["z"])
                elif on is not None:
                    length = dist2d(on, (w["x"], w["z"]))
                    ux, uz = ((w["x"] - on[0]) / length, (w["z"] - on[1]) / length) if length else (0, 0)
                    vv = upwind_speed(self.cfg.speed, ux, uz, self._params.get("wind"))
                    tank -= self._flow * (segment_time(length, vv) + SAMPLE_DT)
                    on = None
        last = next(w for w in reversed(wps) if w.get("action") == "spray")
        return (last["x"], last["z"]), max(0.0, tank / self._cap)

    def _norm(self, x: float, z: float) -> tuple[float, float]:
        return (x - self._center[0]) / self._scale, (z - self._center[1]) / self._scale

    def observation(self) -> np.ndarray:
        obs = np.zeros(self.observation_size, dtype=np.float32)
        done = {i for i, _ in self.order}
        big = max(self._lens)
        for i, lane in enumerate(self.lanes):
            a, b = lane[0][0], lane[-1][1]
            obs[6 * i:6 * i + 6] = (*self._norm(*a), *self._norm(*b), self._lens[i] / big,
                                    float(i in done))
        pos, tank = self._state()
        k = 6 * self.max_lanes
        obs[k:k + 2] = self._norm(*pos)
        obs[k + 2] = tank
        obs[k + 3] = len(self.order) / len(self.lanes)
        obs[k + 4:k + 6] = self._wind
        obs[k + 6] = (max(0.0, self._sim()["final_battery"]) / self._battery
                      if self.order else 1.0)
        return obs

    def action_masks(self) -> np.ndarray:
        m = np.zeros(self.action_size, dtype=bool)
        for i, ok in enumerate(self.approach_ok):
            m[2 * i:2 * i + 2] = ok if any(ok) else (True, True)
        for i, _ in self.order:
            m[2 * i:2 * i + 2] = False
        return m

    def reset(self, seed: int | None = None) -> tuple[np.ndarray, dict[str, Any]]:
        self.order = []
        self._loss = 0.0
        return self.observation(), {}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        if not self.action_masks()[action]:
            raise ValueError(f"aksi {action} tidak sah (lajur sudah disemprot atau tidak ada)")
        self.order.append((int(action) // 2, bool(action % 2)))
        sim = self._sim()
        loss = M3_WEIGHTS["efficiency"] * (1.0 - m3_efficiency(float(sim["total_time"]),
                                                                int(sim["battery_swaps"])))
        reward = -(loss - self._loss)
        self._loss = loss
        done = len(self.order) == len(self.lanes)
        info: dict[str, Any] = {}
        if done:
            plan = self.plan()
            m = compute_metrics(self.problem, plan)
            empties = int(m["violations"].get("tank", 0))
            est = m3_score_estimate(m["coverage"], m["waste"], m["time"], m["battery_swaps"],
                                    empties)
            # total episode = est - 100 - 5 x pelanggaran lain
            reward += (est - 100.0 + self._loss
                       - VIOLATION_WEIGHT * (m["violation_total"] - empties))
            info = {"order": list(self.order), "metrics": m, "score_estimate": est}
        return self.observation(), float(reward), done, False, info
