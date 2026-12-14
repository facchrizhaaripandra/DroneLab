"""Metrik & simulasi ringan sebuah jalur.

Inti: `simulate()` menjalankan jalur waypoint dan melacak waktu, baterai (%),
tangki (L), muatan (kg), dan status semprot. Metrik lain dibangun di atasnya.

Model (dari keterangan pemilik simulator):
- laju drain saat terbang = (drain_idle + drain_speed*v + drain_kg*muatan) * drain_mul  [%/s]
  dengan v = kecepatan terhadap UDARA |v_drone - angin| (src/main.js: menahan angin memakan
  baterai; melayang di angin 4,5 m/s hampir dua kali lipat). Angin = params["wind"] {speed, dir}.
- tidak ada drain saat di darat; baterai diisi penuh saat aksi `refill` di H
  (`battery_recharge_at_depot`, bawaan True; set False bila tidak ada pengisian ulang)
- M3 (`pad_service`, R10): mendarat di H (`refill`) menahan drone selama jeda isi air dan ganti
  baterai (core/padservice.py); baterai hanya diganti bila < 60 %, jeda ikut waktu run. Jeda
  pendaratan terakhir tidak dihitung (run selesai di sana). `battery_start`: baterai awal bila
  bukan penuh (tambalan sesudah sebagian run).
- replan M4 (kontrak v0.3 bagian 2): `start_pos` (x, y, z) = jalur dimulai dari posisi drone, bukan
  dari tanah di H; `start_payload_kg` = muatan yang sedang dibawa; `start_carrying` = indeks node
  yang paketnya sedang dibawa (`check_deliveries`: drop pertama untuk node itu tanpa pickup).
- penyemprotan: flow (L/s) selama spray aktif; lebar semprot = clamp(0.8*y, 2, 7) m
- dosis per sel = flow / (lebar * kecepatan)  [L/m2, satuan masih asumsi]

ASUMSI (lihat docs/asumsi.md): jalur dimulai dari tanah di depot (y=0); kecepatan
konstan sama dengan `speed`; takeoff/refill dianggap instan. pickup/drop memakan waktu manuver
capit (`GRAB_S`) bila simulator di repo punya capit otomatis (`grab_enabled`).
"""
from __future__ import annotations

import math
import os
from collections.abc import Sequence
from pathlib import Path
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
from .load import climb_scale, effective_speed, water_kg
from .padservice import pad_pause
from .planner import Plan, Problem, Waypoint
from .simdose import simulate_dose, upwind_speed

EPS = 1e-9
# kecepatan tegak simulator (src/config.js): naik/turun saat goto, takeoff(), land()
MAX_CLIMB = 3.0
TAKEOFF_SPEED = 2.5
LAND_SPEED = 1.5
# biaya tiap goto di simulator (percepatan, berhenti di titik, memutar badan menghadap target),
# dipas dari replay headless (experiments/rl_parity.py, docs/rl.md): galat waktu <= 5%
GOTO_OVERHEAD_S = 0.35       # detik per waypoint yang berpindah tempat
TURN_S_PER_180 = 2.5         # detik per 180 derajat perubahan arah mendatar
# M4: pickup()/drop() memicu manuver capit otomatis (src/grab.js, dari branch Peran A
# feature/visual-semprot-paket): dari 1,5 m turun ke ~0,2 m, menjepit/melepas (0,45 s), pickup naik
# lagi. Skrip menunggu manuver selesai. Diukur dari replay headless pada rute yang sama dengan dan
# tanpa capit (docs/asumsi.md butir 51).
GRAB_S = {"pickup": 3.06, "drop": 2.72}
_REPO_SRC = Path(__file__).resolve().parents[3] / "src"


def grab_enabled() -> bool:
    """Apakah waktu manuver capit dihitung. Env `DRONELAB_SIM_GRAB` = 1/0 memaksa; tanpa itu
    mengikuti simulator di repo (`src/grab.js` ada), dan aktif bila planner dipakai tanpa src/."""
    env = os.environ.get("DRONELAB_SIM_GRAB")
    if env in ("0", "1"):
        return env == "1"
    return (_REPO_SRC / "grab.js").is_file() or not _REPO_SRC.is_dir()


def grab_seconds(action: Any) -> float:
    """Detik manuver capit untuk aksi waypoint (0 untuk aksi lain atau tanpa capit)."""
    return GRAB_S.get(action, 0.0) if action in GRAB_S and grab_enabled() else 0.0


YAW_RATE = 90.0          # deg/s putaran penuh (src/config.js PHYS.maxYawRate)
ROTATE_SETTLE_S = 0.5    # s tambahan sampai rotate() dianggap selesai (|galat| < 2, laju < 10)


def rotate_seconds(w: Any) -> float:
    """Detik untuk waypoint `rotate` (putar di tempat, dihitung seperti melayang); 0 lainnya."""
    if not isinstance(w, dict) or w.get("action") != "rotate":
        return 0.0
    return abs(float(w.get("arg") or 0.0)) / YAW_RATE + ROTATE_SETTLE_S


class _Clock:
    """Penjumlah waktu terbang: gerak (`travel_time`) + biaya goto + biaya belok.
    `wind` ({speed, dir}): gerak mendatar melawan angin lebih lambat (src/flight.js, sama dengan
    model dosis `simdose.upwind_speed`)."""

    def __init__(self, wind: dict[str, Any] | None = None) -> None:
        self.heading: float | None = None
        self.wind = wind if wind and wind.get("speed") else None

    def step(self, a: tuple[float, float, float], b: tuple[float, float, float], action: Any,
             speed: float, kg: float = 0.0, battery: float = 100.0) -> float:
        """`kg`, `battery`: beban dan baterai saat segmen ini (kontrak 0.2.3, core/load.py)."""
        if math.dist(a, b) <= EPS:
            return 0.0
        speed = effective_speed(speed, kg, battery)
        horiz = math.hypot(b[0] - a[0], b[2] - a[2])
        if self.wind is not None and horiz > EPS:
            speed = upwind_speed(speed, (b[0] - a[0]) / horiz, (b[2] - a[2]) / horiz, self.wind)
        t = travel_time(a, b, action, speed, climb_scale(kg, battery)) + GOTO_OVERHEAD_S
        if math.hypot(b[0] - a[0], b[2] - a[2]) > EPS:
            h = math.atan2(b[2] - a[2], b[0] - a[0])
            if self.heading is not None:
                turn = abs((h - self.heading + math.pi) % (2 * math.pi) - math.pi)
                t += TURN_S_PER_180 * turn / math.pi
            self.heading = h
        return t


def travel_time(a: tuple[float, float, float], b: tuple[float, float, float], action: Any,
                speed: float, climb: float = 1.0) -> float:
    """Lama terbang a -> b (detik): mendatar dengan `speed`, tegak dibatasi kecepatan naik/turun
    simulator (gerak mendatar dan tegak berjalan bersamaan, yang paling lama menentukan).
    `climb`: pengali kecepatan naik dari beban dan baterai (core/load.py); land() tidak terpengaruh.
    Hanya untuk waktu; energi dihitung di `simulate`."""
    if speed <= 0:
        return 0.0
    horiz = math.hypot(b[0] - a[0], b[2] - a[2])
    vert = abs(b[1] - a[1])
    if action == "land":
        v_up = LAND_SPEED
    else:
        v_up = (TAKEOFF_SPEED if action == "takeoff" else MAX_CLIMB) * climb
    return max(math.hypot(horiz, vert) / speed, vert / v_up)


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


def segment_speeds(wps: Sequence[Waypoint], speed: float,
                   transit: float | None = None) -> list[float]:
    """Kecepatan mendatar segmen menuju tiap waypoint, sesuai `speed()` yang disisipkan adaptor
    skrip (integration/adapter.py `_statements`): `speed` (semprot) dari `spray("on")` pertama tiap
    sortie sampai `spray("off")` terakhirnya; selebihnya `transit`. transit=None: `speed` semua."""
    if transit is None:
        return [speed] * len(wps)
    more_on = [False] * len(wps)
    later = False
    for i in range(len(wps) - 1, -1, -1):
        more_on[i] = later
        if wps[i].get("action") == "takeoff":
            later = False
        elif wps[i].get("action") == "spray" and str(wps[i].get("arg", "on")).lower() == "on":
            later = True
    out, cur = [], transit
    for i, w in enumerate(wps):
        out.append(cur)
        if w.get("action") == "takeoff":
            cur = transit
        elif w.get("action") == "spray":
            if str(w.get("arg", "on")).lower() == "on":
                cur = speed
            elif not more_on[i]:
                cur = transit
    return out


def assign_times(wps: Sequence[Waypoint], speed: float,
                 depot: Point = (0.0, 0.0), transit: float | None = None,
                 tank_capacity: float = 0.0, flow: float = 0.0) -> list[Waypoint]:
    """Salinan waypoint dengan `t` kumulatif (detik). `hover` menambah `arg` detik.
    `transit`: kecepatan di luar penyemprotan (lihat `segment_speeds`).
    Beban paket (pickup/drop) dan air tangki (`tank_capacity`, `flow`, sama dengan `simulate`)
    memperlambat laju (core/load.py); baterai lemah hanya dihitung di `simulate`."""
    out: list[Waypoint] = []
    prev = _start(depot)
    t = 0.0
    payload = 0.0
    tank, spraying = tank_capacity, False
    clock = _Clock()
    for w, v in zip(wps, segment_speeds(wps, speed, transit), strict=True):
        cur = (w["x"], w["y"], w["z"])
        kg = payload + water_kg(tank, tank_capacity)
        if spraying:
            v_eff = effective_speed(speed, kg)
            tank -= flow * (dist3d(prev, cur) / v_eff if v_eff > 0 else 0.0)
        t += clock.step(prev, cur, w.get("action"), v, kg)
        a = w.get("action")
        if a == "pickup":
            payload = float(w.get("arg") or 0.0)
        elif a == "drop":
            payload = 0.0
        elif a == "spray":
            spraying = str(w.get("arg", "on")).lower() == "on"
        elif a == "refill":
            tank = tank_capacity
        if w.get("action") == "hover":
            t += float(w.get("arg") or 0.0)
        t += rotate_seconds(w)
        t += grab_seconds(w.get("action"))          # event pickup/drop dicatat setelah capit
        nw: Waypoint = dict(w)  # type: ignore[assignment]
        nw["t"] = t
        out.append(nw)
        prev = cur
    return out


def simulate(params: dict[str, Any], depot: Point, wps: Sequence[Waypoint]) -> dict[str, Any]:
    """Jalankan jalur; kembalikan lintasan keadaan dan total.

    Keluaran: total_time, distance, final_battery, total_drain, min_battery, min_tank,
    spray_liters, segments (daftar segmen dengan status spray & nomor pass), times (detik setelah
    tiap waypoint). Beban (paket + air tangki) dan baterai lemah memotong laju (core/load.py).
    """
    speed = float(params["speed"])
    full = float(params["battery"])
    battery = float(params.get("battery_start", full))
    tank = float(params.get("tank_capacity", 0.0))
    capacity = tank
    flow = float(params.get("flow", 0.0))
    mul = float(params["drain_mul"])
    default_kg = float(params.get("payload_kg", 0.0))

    sp = params.get("start_pos")
    pos = _start(depot) if sp is None else (float(sp[0]), float(sp[1]), float(sp[2]))
    t = 0.0
    payload = float(params.get("start_payload_kg") or 0.0)
    spraying = False
    pass_id = -1
    min_batt, min_tank = battery, tank
    liters = 0.0
    distance = 0.0
    drained = 0.0   # total pemakaian baterai (tetap naik walau baterai diisi ulang)
    pad = params.get("pad_service") or None
    pending: tuple[float, float] | None = None   # (air kurang, baterai) saat mendarat di H
    pad_s, swaps = 0.0, 0
    segments: list[dict[str, Any]] = []
    times: list[float] = []

    wind = params.get("wind") or {}
    ws = float(wind.get("speed") or 0.0)
    wd = math.radians(float(wind.get("dir", 0.0)))
    wx, wz = math.sin(wd) * ws, -math.cos(wd) * ws     # arah tiup, sama dengan src/flight.js

    def airspeed(vx: float, vy: float, vz: float) -> float:
        return math.sqrt((vx - wx) ** 2 + vy * vy + (vz - wz) ** 2)

    transit = params.get("transit_speed")
    speeds = segment_speeds(wps, speed, float(transit) if transit is not None else None)
    clock = _Clock(params.get("wind"))
    for w, v in zip(wps, speeds, strict=True):
        if pending is not None:                     # lepas landas lagi: jeda di H dulu
            secs, swap = pad_pause(pending[0], capacity, pending[1], pad)
            t += secs
            pad_s += secs
            if swap:
                battery = full
                swaps += 1
            pending = None
        cur = (w["x"], w["y"], w["z"])
        d = dist3d(pos, cur)
        kg = payload + water_kg(tank, capacity)
        level = 100.0 * battery / full if full > 0 else 100.0
        v_eff = effective_speed(speed, kg, level)
        dt = d / v_eff if v_eff > 0 else 0.0
        airborne = pos[1] > EPS or cur[1] > EPS
        if airborne and d > EPS:
            k = v_eff / d
            air = airspeed((cur[0] - pos[0]) * k, (cur[1] - pos[1]) * k, (cur[2] - pos[2]) * k)
            use = (params["drain_idle"] + params["drain_speed"] * air
                   + params["drain_kg"] * payload) * mul * dt
            battery -= use
            drained += use
        if w.get("action") in ("hover", "rotate"):
            hs = float(w.get("arg") or 0.0) if w.get("action") == "hover" else rotate_seconds(w)
            use = (params["drain_idle"] + params["drain_speed"] * ws
                   + params["drain_kg"] * payload) * mul * hs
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
        t += clock.step(pos, cur, w.get("action"), v, kg, level)
        distance += d

        action = w.get("action")
        gs = grab_seconds(action)
        if gs:                                      # manuver capit: dihitung seperti melayang
            use = (params["drain_idle"] + params["drain_speed"] * ws
                   + params["drain_kg"] * payload) * mul * gs
            battery -= use
            drained += use
            t += gs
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
        elif action == "refill" and pad:
            pending = (capacity - tank, battery)
            tank = capacity
        elif action == "refill":
            tank = capacity
            if params.get("battery_recharge_at_depot"):
                battery = full
        min_batt = min(min_batt, battery)
        min_tank = min(min_tank, tank)
        pos = cur
        times.append(t)

    return {"total_time": t, "distance": distance, "final_battery": battery, "total_drain": drained,
            "min_battery": min_batt, "min_tank": min_tank, "spray_liters": liters,
            "pad_s": pad_s, "battery_swaps": swaps, "segments": segments, "times": times}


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
    carrying = problem.params().get("start_carrying")   # replan M4: paket sudah di capit
    if carrying is not None:
        carrying = int(carrying)
        state[carrying] = "picked"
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
        "min_battery": sim["min_battery"],
        "pad_s": sim["pad_s"],              # jeda di H (M3), sudah termasuk dalam "time"
        "battery_swaps": sim["battery_swaps"],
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
        # misi M4 simulator selesai saat drop() terakhir berhasil (src/missions.js), bukan saat
        # mendarat lagi di H: waktu sampai drop terakhir = waktu yang dinilai
        # waktu dari simulate: beban paket dan baterai lemah ikut memperlambat (core/load.py)
        drops = [t for w, t in zip(wps, sim["times"], strict=True) if w.get("action") == "drop"]
        m["time_to_last_drop"] = drops[-1] if drops else m["time"]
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
