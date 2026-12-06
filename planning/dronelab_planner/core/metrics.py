"""Metrik & simulasi ringan sebuah jalur.

Inti: `simulate()` menjalankan jalur waypoint dan melacak waktu, baterai (%),
tangki (L), muatan (kg), dan status semprot. Metrik lain dibangun di atasnya.

Model (dari keterangan pemilik simulator):
- laju drain saat terbang = (drain_idle + drain_speed*v + drain_kg*muatan) * drain_mul  [%/s]
- tidak ada drain saat di darat; baterai diisi penuh saat aksi `refill` di H
  (`battery_recharge_at_depot`, bawaan True; set False bila tidak ada pengisian ulang)
- penyemprotan: flow (L/s) selama spray aktif; lebar semprot = clamp(0.8*y, 2, 7) m
- dosis per sel = flow / (lebar * kecepatan)  [L/m2, satuan masih asumsi]

ASUMSI (lihat docs/asumsi.md): jalur dimulai dari tanah di depot (y=0); kecepatan
konstan sama dengan `speed`; takeoff/pickup/drop/refill dianggap instan.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from .geometry import (
    Point,
    bbox,
    cell_centers,
    dist3d,
    heading,
    point_segment_distance,
    points_in_polygon,
    segment_hits_rect,
    turn_angle,
)
from .planner import Plan, Problem, Waypoint
from .simdose import simulate_dose

EPS = 1e-9


def swath_width(y: float) -> float:
    """Lebar semprot (m) pada ketinggian y: clamp(0.8*y, 2, 7)."""
    return float(min(7.0, max(2.0, 0.8 * y)))


def _start(depot: Point) -> tuple[float, float, float]:
    return (depot[0], 0.0, depot[1])


def path_length(wps: Sequence[Waypoint], depot: Point = (0.0, 0.0)) -> float:
    """Panjang jalur 3D (m), dihitung dari tanah di depot."""
    prev = _start(depot)
    total = 0.0
    for w in wps:
        cur = (w["x"], w["y"], w["z"])
        total += dist3d(prev, cur)
        prev = cur
    return total


def count_turns(wps: Sequence[Waypoint], depot: Point = (0.0, 0.0),
                min_angle_deg: float = 30.0) -> int:
    """Jumlah belokan: perubahan arah horizontal >= min_angle_deg.

    Gerakan murni vertikal (naik/turun) diabaikan.
    """
    prev = (depot[0], depot[1])
    last_heading: float | None = None
    turns = 0
    for w in wps:
        cur = (w["x"], w["z"])
        if math.hypot(cur[0] - prev[0], cur[1] - prev[1]) < EPS:
            continue
        h = heading(prev, cur)
        if last_heading is not None and math.degrees(turn_angle(last_heading, h)) >= min_angle_deg:
            turns += 1
        last_heading = h
        prev = cur
    return turns


def assign_times(wps: Sequence[Waypoint], speed: float,
                 depot: Point = (0.0, 0.0)) -> list[Waypoint]:
    """Salinan waypoint dengan `t` kumulatif (detik). `hover` menambah `arg` detik."""
    out: list[Waypoint] = []
    prev = _start(depot)
    t = 0.0
    for w in wps:
        cur = (w["x"], w["y"], w["z"])
        t += dist3d(prev, cur) / speed if speed > 0 else 0.0
        if w.get("action") == "hover":
            t += float(w.get("arg") or 0.0)
        nw: Waypoint = dict(w)  # type: ignore[assignment]
        nw["t"] = t
        out.append(nw)
        prev = cur
    return out


def simulate(params: dict[str, Any], depot: Point, wps: Sequence[Waypoint]) -> dict[str, Any]:
    """Jalankan jalur; kembalikan lintasan keadaan dan total.

    Keluaran: total_time, distance, final_battery, total_drain, min_battery, min_tank,
    spray_liters, segments (daftar segmen dengan status spray & nomor pass).
    """
    speed = float(params["speed"])
    battery = float(params["battery"])
    tank = float(params.get("tank_capacity", 0.0))
    capacity = tank
    flow = float(params.get("flow", 0.0))
    mul = float(params["drain_mul"])
    default_kg = float(params.get("payload_kg", 0.0))

    pos = _start(depot)
    t = 0.0
    payload = 0.0
    spraying = False
    pass_id = -1
    min_batt, min_tank = battery, tank
    liters = 0.0
    distance = 0.0
    drained = 0.0   # total pemakaian baterai (tetap naik walau baterai diisi ulang)
    segments: list[dict[str, Any]] = []

    for w in wps:
        cur = (w["x"], w["y"], w["z"])
        d = dist3d(pos, cur)
        dt = d / speed if speed > 0 else 0.0
        airborne = pos[1] > EPS or cur[1] > EPS
        if airborne and d > EPS:
            use = (params["drain_idle"] + params["drain_speed"] * speed
                   + params["drain_kg"] * payload) * mul * dt
            battery -= use
            drained += use
        if w.get("action") == "hover":
            hs = float(w.get("arg") or 0.0)
            use = (params["drain_idle"] + params["drain_kg"] * payload) * mul * hs
            battery -= use
            drained += use
            t += hs
        if spraying and d > EPS:
            used = flow * dt
            tank -= used
            liters += used
        segments.append({"a": (pos[0], pos[2]), "b": (cur[0], cur[2]),
                         "ya": pos[1], "yb": cur[1], "spray": spraying and d > EPS,
                         "pass": pass_id, "length": d, "dt": dt})
        t += dt
        distance += d

        action = w.get("action")
        if action == "spray":
            on = str(w.get("arg", "on")).lower() == "on"
            if on and not spraying:
                pass_id += 1
            spraying = on
        elif action == "pickup":
            arg = w.get("arg")
            payload = float(arg) if arg is not None else default_kg
        elif action == "drop":
            payload = 0.0
        elif action == "refill":
            tank = capacity
            if params.get("battery_recharge_at_depot"):
                battery = float(params["battery"])
        min_batt = min(min_batt, battery)
        min_tank = min(min_tank, tank)
        pos = cur

    return {"total_time": t, "distance": distance, "final_battery": battery, "total_drain": drained,
            "min_battery": min_batt, "min_tank": min_tank, "spray_liters": liters,
            "segments": segments}


def spray_grid_metrics(problem: Problem, params: dict[str, Any],
                       sim: dict[str, Any]) -> dict[str, Any]:
    """Coverage/overlap/dosis per sel grid (hanya skenario spray).

    - sel target = sel di dalam lahan dan di luar zona no_spray
    - satu "pass" = rentetan segmen antara spray on dan spray off; satu pass
      paling banyak dihitung sekali per sel (agar sambungan segmen tidak
      dianggap tumpang tindih)
    - coverage % = sel target yang terkena semprot / sel target
    - overlap  % = sel yang terkena >= 2 pass / sel yang terkena >= 1 pass
    - dose_ok  % = sel target dengan dosis di [dose_lo, dose_hi]
    """
    area_box = bbox(problem.area)
    X, Z = cell_centers(area_box, params["cell"])
    in_field = points_in_polygon(X, Z, problem.area)
    nospray = np.zeros(X.shape, dtype=bool)
    for r in problem.rects("no_spray"):
        nospray |= (X >= r.min_x) & (X <= r.max_x) & (Z >= r.min_z) & (Z <= r.max_z)
    target = in_field & ~nospray

    dose = np.zeros(X.shape)
    hits = np.zeros(X.shape, dtype=int)
    by_pass: dict[int, list[dict[str, Any]]] = {}
    for s in sim["segments"]:
        if s["spray"]:
            by_pass.setdefault(s["pass"], []).append(s)
    speed, flow = float(params["speed"]), float(params["flow"])
    for segs in by_pass.values():
        pdose = np.zeros(X.shape)
        for s in segs:
            w = swath_width((s["ya"] + s["yb"]) / 2.0)
            near = point_segment_distance(X, Z, s["a"], s["b"]) <= w / 2.0 + EPS
            pdose = np.maximum(pdose, np.where(near, flow / (w * speed), 0.0))
        dose += pdose
        hits += (pdose > 0).astype(int)

    n_target = int(target.sum())
    covered = (dose > 0) & target
    n_cov = int(covered.sum())
    n_hit = int(((hits >= 1) & target).sum())
    ok = (dose >= params["dose_lo"] - EPS) & (dose <= params["dose_hi"] + EPS) & target
    return {
        "coverage": 100.0 * n_cov / n_target if n_target else 0.0,
        "overlap": 100.0 * int(((hits >= 2) & target).sum()) / n_hit if n_hit else 0.0,
        "dose_ok": 100.0 * int(ok.sum()) / n_target if n_target else 0.0,
        "target_cells": n_target,
        "sprayed_nospray_cells": int(((dose > 0) & nospray & in_field).sum()),
        "passes": len(by_pass),
    }


def check_violations(problem: Problem, params: dict[str, Any], wps: Sequence[Waypoint],
                     sim: dict[str, Any]) -> dict[str, int]:
    """Hitung pelanggaran kendala (semuanya harus 0 agar layak)."""
    no_fly = problem.rects("no_fly")
    fly_hits = 0
    for s in sim["segments"]:
        if any(segment_hits_rect(s["a"], s["b"], r) for r in no_fly):
            fly_hits += 1
    alt = sum(1 for w in wps if w["y"] < -EPS or w["y"] > params["y_max"] + EPS)
    return {
        "battery": int(sim["min_battery"] < -EPS),
        "tank": int(sim["min_tank"] < -EPS) if problem.scenario == "spray" else 0,
        "no_fly": fly_hits,
        "altitude": alt,
    }


def check_deliveries(problem: Problem, wps: Sequence[Waypoint]) -> dict[str, int]:
    """Periksa pengiriman: node yang tidak terlayani, dan pickup saat masih membawa paket.

    Node terlayani = ada `pickup` dalam radius titik ambilnya, lalu `drop` dalam radius
    titik antarnya. Satu waypoint hanya dihitung untuk satu node.
    """
    nodes = problem.nodes
    state = ["none"] * len(nodes)          # none -> picked -> done
    carrying = None
    double = 0
    for w in wps:
        act = w.get("action")
        pt = (w["x"], w["z"])
        if act == "pickup":
            if carrying is not None:
                double += 1
            carrying = None
            # node terdekat yang belum diambil dan masih dalam radius
            best_d, best_i = None, None
            for i, nd in enumerate(nodes):
                if state[i] == "none":
                    r = float(nd["pickup"].get("r", 3.0))
                    dd = math.hypot(pt[0] - nd["pickup"]["x"], pt[1] - nd["pickup"]["z"])
                    if dd <= r + EPS and (best_d is None or dd < best_d):
                        best_d, best_i = dd, i
            if best_i is not None:
                state[best_i] = "picked"
                carrying = best_i
        elif act == "drop" and carrying is not None:
            nd = nodes[carrying]
            r = float(nd["drop"].get("r", 4.0))
            if math.hypot(pt[0] - nd["drop"]["x"], pt[1] - nd["drop"]["z"]) <= r + EPS:
                state[carrying] = "done"
                carrying = None
    return {"unserved": sum(1 for st in state if st != "done"), "double_pickup": double}


def compute_metrics(problem: Problem, plan: Plan) -> dict[str, Any]:
    """Metrik lengkap untuk `plan`. Dipakai oleh `Planner.evaluate()` semua metode."""
    params = problem.params()
    if plan.metadata.get("speed") is not None:   # kecepatan terbang yang dipilih rencana
        params["speed"] = float(plan.metadata["speed"])
    wps = plan.waypoints or [w for r in plan.routes for w in r["waypoints"]]
    sim = simulate(params, problem.depot, wps)
    viol = check_violations(problem, params, wps, sim)

    m: dict[str, Any] = {
        "total_distance": sim["distance"],
        "time": sim["total_time"],
        "energy": sim["total_drain"],   # total pemakaian baterai selama misi (%)
        "battery_end": sim["final_battery"],
        "turns": count_turns(wps, problem.depot),
        "refills": sum(1 for w in wps if w.get("action") == "refill"),
        "sorties": sum(1 for w in wps if w.get("action") == "takeoff"),
        "num_waypoints": len(wps),
        "vehicles_used": len([r for r in plan.routes if r["waypoints"]]),
    }
    if problem.scenario == "spray":
        g = spray_grid_metrics(problem, params, sim)
        m["spray_liters"] = sim["spray_liters"]
        if params.get("spray_model") == "sim":
            # nilai seperti skor resmi simulator (core/simdose.py): cakupan = sel dosis tepat
            d = simulate_dose(problem.area, problem.rects("no_spray"), params, wps,
                              params.get("wind"))
            g.update({"coverage": d["coverage"], "dose_ok": d["coverage"],
                      "sprayed_nospray_cells": d["sprayed_nospray_cells"]})
            m.update({"waste": d["waste"], "spray_liters": d["total"],
                      "cells_under": d["under"], "cells_over": d["over"]})
            viol["tank"] = max(viol["tank"], d["empties"])
        viol["sprayed_nospray_cells"] = g.pop("sprayed_nospray_cells")
        m.update(g)
    else:
        m["pickups"] = sum(1 for w in wps if w.get("action") == "pickup")
        m["drops"] = sum(1 for w in wps if w.get("action") == "drop")
        viol.update(check_deliveries(problem, wps))
    m["violations"] = viol
    m["violation_total"] = int(sum(viol.values()))
    m["feasible"] = m["violation_total"] == 0
    return _to_builtin(m)


def _to_builtin(obj: Any) -> Any:
    """Ubah tipe numpy ke tipe Python agar aman untuk JSON."""
    if isinstance(obj, dict):
        return {k: _to_builtin(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_builtin(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj
