"""Lingkungan latih M4 (R2): pilih paket berikutnya.

- state  : tiap slot paket [ambil x, z, antar x, z (dinormalisasi), muatan kg, sudah dikirim],
           lalu [posisi drone x, z, sisa baterai (0..1), pecahan paket terkirim].
- aksi   : indeks paket berikutnya (0..max_nodes-1), dengan topeng: hanya paket yang belum
           dikirim dan ada.
- reward : -(tambahan jarak rencana) / skala - 10 x (tambahan paket tidak layak baterai).
           Jumlah reward satu episode = -(biaya `RoutingInstance` urutan itu), jadi yang
           dioptimalkan sama dengan planner klasik (jarak, termasuk jalan memutar noFly, turun-naik
           pickup/drop, dan pulang isi baterai).
- episode selesai saat semua paket terkirim. `plan()` mengubah urutan menjadi `Plan` yang sama
  dengan planner klasik (`RoutingInstance.build_plan`).
"""
from __future__ import annotations

from typing import Any

import numpy as np

from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.routing.model import RoutingInstance

MAX_NODES = 8
INFEASIBLE_PENALTY = 10.0


class DeliveryEnv:
    """Satu instans pengiriman. `reset()` mengulang dari H dengan baterai penuh."""

    def __init__(self, problem: Problem, max_nodes: int = MAX_NODES) -> None:
        self.inst = RoutingInstance(problem)
        if self.inst.n > max_nodes:
            raise ValueError(f"{self.inst.n} paket melebihi max_nodes={max_nodes}")
        self.max_nodes = max_nodes
        pts = np.array(self.inst.key_pts)
        self._center = pts.mean(axis=0)
        self._scale = max(1.0, float(np.abs(pts - self._center).max()))
        # skala reward: jarak bolak-balik H ke titik terjauh
        self._dscale = max(1.0, 2.0 * float(np.hypot(*(pts - pts[0]).T).max()))
        self.observation_size = 6 * max_nodes + 4
        self.action_size = max_nodes
        self.order: list[int] = []
        self._dist = self._bad = 0.0

    def _norm(self, x: float, z: float) -> tuple[float, float]:
        return (x - self._center[0]) / self._scale, (z - self._center[1]) / self._scale

    def observation(self) -> np.ndarray:
        inst = self.inst
        obs = np.zeros(self.observation_size, dtype=np.float32)
        done = set(self.order)
        for i in range(inst.n):
            px, pz = self._norm(*inst.key_pts[1 + 2 * i])
            dx, dz = self._norm(*inst.key_pts[2 + 2 * i])
            obs[6 * i:6 * i + 6] = (px, pz, dx, dz, inst.kg[i] / 5.0, float(i in done))
        if self.order:
            inst._walk(self.order)
            pos, batt, _ = inst.last_state
        else:
            pos, batt = 0, inst.battery
        k = 6 * self.max_nodes
        obs[k:k + 2] = self._norm(*inst.key_pts[pos])
        obs[k + 2] = batt / inst.battery
        obs[k + 3] = len(self.order) / inst.n
        return obs

    def action_masks(self) -> np.ndarray:
        m = np.zeros(self.max_nodes, dtype=bool)
        m[:self.inst.n] = True
        m[self.order] = False
        return m

    def reset(self, seed: int | None = None) -> tuple[np.ndarray, dict[str, Any]]:
        self.order = []
        self._dist = self._bad = 0.0
        return self.observation(), {}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        if not self.action_masks()[action]:
            raise ValueError(f"aksi {action} tidak sah (paket sudah dikirim atau tidak ada)")
        self.order.append(int(action))
        dist, _, _, bad, _ = self.inst._walk(self.order)
        reward = -(dist - self._dist) / self._dscale - INFEASIBLE_PENALTY * (bad - self._bad)
        self._dist, self._bad = dist, bad
        done = len(self.order) == self.inst.n
        info: dict[str, Any] = {}
        if done:
            info = {"order": list(self.order), **self.inst.summary(self.order)}
        return self.observation(), float(reward), done, False, info

    def plan(self, order: list[int] | None = None) -> Plan:
        order = list(self.order if order is None else order)
        return self.inst.build_plan(order, {"method": "rl", "order_source": "rl"})


# ---------------------------------------------------------------------------
# Paritas replan M4 (kontrak v0.3 bagian 2, kasus backend/contracts/rl-cases/m4_replan.json)
# ---------------------------------------------------------------------------
def script_waypoints(scripts: str | list[str], start: tuple[float, float, float] = (0.0, 0.0, 0.0)
                     ) -> list[dict[str, Any]]:
    """Skrip DSL M4 -> waypoint model planner (`goto` = fly, `takeoff` = naik tegak, `pickup`/
    `drop` di tempat). `takeoff` saat drone sudah di udara (awal skrip replan) = naik tegak."""
    from dronelab_planner.core.planner import make_wp
    from dronelab_planner.rl.env_inspection import parse_statements

    seq = [scripts] if isinstance(scripts, str) else list(scripts)
    pos = list(start)
    out: list[dict[str, Any]] = []
    for part in seq:
        for name, args in parse_statements(part):
            if name == "takeoff":
                pos[1] = float(args[0])
                out.append(make_wp(pos[0], pos[2], pos[1], "takeoff" if not out and start[1] <= 0
                                   else "goto"))
            elif name == "goto":
                pos = [float(args[0]), float(args[2]) if len(args) > 2 else pos[1], float(args[1])]
                out.append(make_wp(pos[0], pos[2], pos[1]))
            elif name in ("pickup", "drop"):
                out.append(make_wp(pos[0], pos[2], pos[1], name))
            elif name == "land":
                pos[1] = 0.0
                out.append(make_wp(pos[0], pos[2], 0.0, "land"))
    return out


def replan_times(problem: Problem, scripts: str | list[str], cut_at_s: float | None = None,
                 after: str | list[str] | None = None) -> dict[str, Any]:
    """Waktu model B (`core/metrics.simulate`, sama dengan lingkungan latih) untuk rute `scripts`,
    dipotong di `cut_at_s` lalu dilanjutkan `after` dari posisi model saat itu, seperti
    `runHeadless(..., {cutAtS, after})`. Hasil: waktu sampai drop terakhir (misi M4 selesai di
    sana) dan lama tiap kaki (ambil = dari drop sebelumnya / mulai; antar = dari ambil)."""
    from dronelab_planner.core.metrics import simulate

    params = problem.params()
    wps = script_waypoints(scripts)
    if cut_at_s is not None and after is not None:
        times = simulate(params, problem.depot, wps)["times"]
        i = next((k for k, t in enumerate(times) if t >= cut_at_s), len(wps))
        keep = wps[:i]
        if i < len(wps):
            t0 = times[i - 1] if i > 0 else 0.0
            a = keep[-1] if keep else {"x": problem.depot[0], "y": 0.0, "z": problem.depot[1]}
            b = wps[i]
            k = 0.0 if times[i] <= t0 else (cut_at_s - t0) / (times[i] - t0)
            cut = tuple(a[c] + (b[c] - a[c]) * k for c in ("x", "y", "z"))
            from dronelab_planner.core.planner import make_wp
            keep = [*keep, make_wp(cut[0], cut[2], cut[1])]
        else:
            cut = (keep[-1]["x"], keep[-1]["y"], keep[-1]["z"])
        wps = keep + script_waypoints(after, start=cut)  # type: ignore[arg-type]
    sim = simulate(params, problem.depot, wps)
    legs, last = [], 0.0
    for w, t in zip(wps, sim["times"], strict=True):
        if w.get("action") in ("pickup", "drop"):
            legs.append({"kind": w["action"], "dur_s": round(t - last, 2)})
            last = t
    drops = [t for w, t in zip(wps, sim["times"], strict=True) if w.get("action") == "drop"]
    return {"time_s": round(drops[-1] if drops else sim["total_time"], 2), "legs": legs,
            "delivered": len(drops)}
