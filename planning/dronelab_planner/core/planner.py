"""Kerangka perencana bersama: Planner (ABC), Problem, Plan, Waypoint.

Satu antarmuka untuk dua skenario:
- "spray"    -> CoveragePlanner (penyiraman/pupuk)
- "delivery" -> RoutingPlanner  (pengiriman)

Konvensi: meter, y-up. Bidang datar (x, z), ketinggian y, origin (0, 0) = pad H.
Semua nilai baterai dalam persen (0-100), tangki dalam liter.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TypedDict

from .geometry import Point, Rect, normalize_area, polygon_area

SCENARIOS = ("spray", "delivery")

# Aksi waypoint. Mengikuti perintah simulator, ditambah "refill" yang
# merupakan penanda tingkat-perencana (mendarat di H lalu isi tangki).
ACTIONS = ("takeoff", "goto", "spray", "pickup", "drop", "hover",
           "refill", "land", "return_home")

# ---- Nilai bawaan kendala (sumber: keterangan pemilik simulator) ----------
DEFAULT_COMMON: dict[str, Any] = {
    "speed": 4.0,               # m/s (batas penyemprotan M3: <= 4)
    "battery": 100.0,           # persen, awal misi
    "drain_idle": 0.05,         # %/s melayang
    "drain_speed": 0.02,        # %/s per (m/s)
    "drain_kg": 0.05,           # %/s per kg muatan
    "drain_mul": 1.0,
    # dikonfirmasi: baterai bisa diisi ulang (ASUMSI: di H, instan)
    "battery_recharge_at_depot": True,
    "y_max": 50.0,              # batas atas ketinggian (m)
}
DEFAULT_SPRAY: dict[str, Any] = {
    "altitude": 4.0,            # m (rentang bagus 3-8)
    "cell": 2.0,                # ukuran sel grid coverage (m)
    "flow": 10.0,               # L/s
    "tank_capacity": 200.0,     # liter
    "dose_lo": 0.4,             # batas dosis benar per sel (satuan L/m2, ASUMSI)
    "dose_hi": 1.2,
    "overlap_ratio": 0.0,       # tumpang tindih antar jalur (0..1)
}
DEFAULT_DELIVERY: dict[str, Any] = {
    "altitude": 20.0,           # tinggi cruise pilihan kita (bukan aturan sistem)
    "payload_kg": 1.5,
    "vehicles": 1,              # satu drone; banyak sortie dari H
}


class Waypoint(TypedDict, total=False):
    """Satu titik jalur. `t` = waktu kumulatif (detik) sejak misi mulai."""

    x: float
    y: float
    z: float
    action: str
    arg: Any
    t: float


def make_wp(x: float, z: float, y: float, action: str = "goto",
            arg: Any = None, t: float = 0.0) -> Waypoint:
    """Buat waypoint. Perhatikan urutan argumen: bidang datar (x, z) lalu y."""
    wp: Waypoint = {"x": float(x), "y": float(y), "z": float(z), "action": action, "t": float(t)}
    if arg is not None:
        wp["arg"] = arg
    return wp


class ProblemError(ValueError):
    """Masalah (input) tidak valid."""


@dataclass
class Problem:
    """Deskripsi masalah perencanaan.

    scenario    "spray" | "delivery"
    area        polygon lahan [(x, z), ...] (spray)
    nodes       daftar pengiriman (delivery):
                {"id", "pickup": {x,z,r}, "drop": {x,z,r}, "payload_kg", "tw"?}
    constraints kendala; nilai yang tidak diisi memakai bawaan (lihat `params()`)
    depot       pad H, bawaan (0, 0)
    zones       {"no_spray": [rect...], "no_fly": [rect...]}; rect = {"min":[x,z],"max":[x,z]}
    """

    scenario: str
    area: list[Point] = field(default_factory=list)
    nodes: list[dict[str, Any]] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    depot: Point = (0.0, 0.0)
    zones: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    # ---- konstruksi / serialisasi -----------------------------------------
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Problem:
        """Bangun Problem dari JSON misi, lalu validasi."""
        try:
            area = normalize_area(d["area"]) if d.get("area") else []
        except ValueError as exc:
            raise ProblemError(str(exc)) from exc
        depot_raw = d.get("depot", (0.0, 0.0))
        try:
            depot = (float(depot_raw[0]), float(depot_raw[1]))
        except (TypeError, ValueError, IndexError) as exc:
            raise ProblemError(f"depot tidak valid: {depot_raw!r}") from exc
        problem = cls(
            scenario=str(d.get("scenario", "")),
            area=area,
            nodes=[dict(n) for n in d.get("nodes", [])],
            constraints=dict(d.get("constraints", {})),
            depot=depot,
            zones={k: [dict(z) for z in v] for k, v in d.get("zones", {}).items()},
        )
        problem.validate()
        return problem

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "area": [list(p) for p in self.area],
            "nodes": self.nodes,
            "constraints": self.constraints,
            "depot": list(self.depot),
            "zones": self.zones,
        }

    # ---- akses ------------------------------------------------------------
    def params(self) -> dict[str, Any]:
        """Kendala efektif = bawaan + nilai dari `constraints`."""
        merged = dict(DEFAULT_COMMON)
        if self.scenario == "spray":
            merged.update(DEFAULT_SPRAY)
        elif self.scenario == "delivery":
            merged.update(DEFAULT_DELIVERY)
        merged.update(self.constraints)
        return merged

    def rects(self, kind: str) -> list[Rect]:
        """Zona bertipe `kind` ("no_spray" | "no_fly") sebagai Rect."""
        return [Rect.from_dict(z) for z in self.zones.get(kind, [])]

    # ---- validasi ---------------------------------------------------------
    def validate(self) -> None:
        """Lempar ProblemError berisi semua kesalahan yang ditemukan."""
        errs: list[str] = []
        if self.scenario not in SCENARIOS:
            raise ProblemError(f"scenario harus salah satu dari {SCENARIOS}, "
                               f"bukan {self.scenario!r}")
        p = self.params()
        for key in ("speed", "battery", "y_max", "drain_mul"):
            if not _is_num(p[key]) or p[key] <= 0:
                errs.append(f"{key} harus > 0")
        for key in ("drain_idle", "drain_speed", "drain_kg"):
            if not _is_num(p[key]) or p[key] < 0:
                errs.append(f"{key} harus >= 0")
        for kind in ("no_spray", "no_fly"):
            for z in self.zones.get(kind, []):
                try:
                    if not Rect.from_dict(z).is_valid():
                        errs.append(f"zona {kind} tidak valid (min harus < max): {z}")
                except ValueError as exc:
                    errs.append(str(exc))

        if self.scenario == "spray":
            if len(self.area) < 3:
                errs.append("area spray butuh minimal 3 titik")
            elif polygon_area(self.area) <= 0:
                errs.append("area spray berluas nol")
            for key in ("cell", "flow", "tank_capacity"):
                if not _is_num(p[key]) or p[key] <= 0:
                    errs.append(f"{key} harus > 0")
            if not (0 < p["altitude"] <= p["y_max"]):
                errs.append("altitude harus di (0, y_max]")
            if not p["dose_lo"] < p["dose_hi"]:
                errs.append("dose_lo harus < dose_hi")
            if not 0 <= p["overlap_ratio"] < 1:
                errs.append("overlap_ratio harus di [0, 1)")
        else:  # delivery
            if not self.nodes:
                errs.append("delivery butuh minimal 1 node")
            ids = [n.get("id") for n in self.nodes]
            if len(set(ids)) != len(ids):
                errs.append("id node harus unik")
            for n in self.nodes:
                for part in ("pickup", "drop"):
                    pt = n.get(part)
                    if not isinstance(pt, dict) or "x" not in pt or "z" not in pt:
                        errs.append(f"node {n.get('id')}: {part} harus berisi x dan z")
                if float(n.get("payload_kg", p["payload_kg"])) < 0:
                    errs.append(f"node {n.get('id')}: payload_kg tidak boleh negatif")
                tw = n.get("tw")
                if tw is not None and not (len(tw) == 2 and tw[0] <= tw[1]):
                    errs.append(f"node {n.get('id')}: tw harus [awal, akhir] dengan awal <= akhir")
        if errs:
            raise ProblemError("; ".join(errs))


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


@dataclass
class Plan:
    """Hasil perencanaan.

    waypoints  gabungan seluruh waypoint berurutan
    routes     [{"vehicle": int, "waypoints": [...]}] (spray: satu rute)
    metadata   info bebas (nama metode, parameter terpilih, dst.). Kunci "speed"
               (m/s), bila ada, = kecepatan terbang yang dipilih rencana dan dipakai
               metrik sebagai pengganti `constraints["speed"]`
    metrics    diisi oleh `Planner.solve()` lewat `evaluate()`
    """

    waypoints: list[Waypoint] = field(default_factory=list)
    routes: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_routes(cls, routes: list[list[Waypoint]],
                    metadata: dict[str, Any] | None = None) -> Plan:
        """Bangun Plan dari daftar rute (satu list waypoint per kendaraan)."""
        packed = [{"vehicle": i, "waypoints": wps} for i, wps in enumerate(routes)]
        flat = [w for wps in routes for w in wps]
        return cls(waypoints=flat, routes=packed, metadata=dict(metadata or {}))

    def to_dict(self) -> dict[str, Any]:
        """Format keluaran untuk mesin misi: routes + metrics (+ metadata)."""
        return {"routes": self.routes, "metrics": self.metrics, "metadata": self.metadata}


class Planner(ABC):
    """Antarmuka perencana. Mesin misi cukup memanggil `solve()`."""

    name: str = "planner"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config: dict[str, Any] = dict(config or {})

    @abstractmethod
    def plan(self, problem: Problem) -> Plan:
        """Hasilkan jalur untuk `problem`."""

    @abstractmethod
    def evaluate(self, problem: Problem, plan: Plan) -> dict[str, Any]:
        """Hitung metrik `plan` terhadap `problem`."""

    def solve(self, problem: Problem) -> Plan:
        """Validasi -> plan -> evaluate; isi metrics dan runtime."""
        problem.validate()
        t0 = time.perf_counter()
        plan = self.plan(problem)
        runtime = time.perf_counter() - t0
        plan.metadata.setdefault("planner", self.name)
        plan.metrics = self.evaluate(problem, plan)
        plan.metrics["runtime_s"] = runtime
        return plan
