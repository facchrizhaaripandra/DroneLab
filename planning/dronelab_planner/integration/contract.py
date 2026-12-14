"""Kontrak planner (B) <-> gateway (A): `POST /plan`, kontrak v0.3.0.

M5 `m5_inspeksi` (bagian 1): planner klasik `inspection/`, `meta.method: "inspect"`.
Replan `params.progress`, `meta.method: "replan"`: M4 (bagian 2, `delivery_replan`) rute dari
posisi drone untuk paket tersisa; M5 (bagian 3, `inspect_gateway`) tembakan dekat untuk deteksi
yang belum ditandai atau ragu, panel yang belum terfoto, lalu pulang, dalam batas baterai.

Masuk  : {scenario, world, goal, params}
         params.limits (diisi gateway): near_alt, max_speed, spray_env, swath_width,
                                        max_statements, bounds {minX, maxX, minZ, maxZ} | null
         params.run_id | params.variant: dunia yang dimaksud (gateway mengisi `world` darinya)
         params.planner: "classical" (bawaan) | "rl"; params.method, params.options: opsional
Keluar : {waypoints[{id,x,y,z,speed,action,params}], stats{length_m, est_time_s, est_energy,
         coverage_pct, compute_ms}, script, scripts, warnings, meta{planner, model_version, seed}}
Galat  : PlanError -> {"error": {"code", "message"}} dengan status HTTP-nya.

Sumber kontrak: backend/app/models/contract.py (PlanRequest, PlanResponse) dan
backend/app/plan_limits.py (isi params.limits).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from dronelab_planner.core.planner import Plan, Problem
from dronelab_planner.core.simdose import FALL_SPEED
from dronelab_planner.integration.adapter import (
    AdapterError,
    config_to_mission,
    plan_to_script,
    solve_mission,
)
from dronelab_planner.integration.heading import align_heading
from dronelab_planner.integration.obstacles import (
    Obstacles,
    avoid,
    check_points,
    shorten_leads,
    world_boxes,
)
from dronelab_planner.routing.model import DEFAULT_SERVICE_ALT

CONTRACT_VERSION = "0.3.0"

# id misi gateway -> jenis masalah planner. Misi lain bukan tugas planner B.
SCENARIO_KIND = {"m3_agri": "spray", "m4_delivery": "delivery"}

# Kecepatan/ketinggian semprot (B4). Simulator menilai kecepatan 3D <= spray_env.speed_max;
# speed(v) hanya membatasi kecepatan datar dan goto sedikit melampaui, jadi diberi selisih.
DEFAULT_SPRAY_SPEED = 4.0
DEFAULT_SPRAY_ALT = 4.0
SPRAY_SPEED_MARGIN = 0.5
SPRAY_ALT_MARGIN = 0.5

# Batas waktu hitung. Gateway menunggu planner 10 s (PLANNER_TIMEOUT_S), jadi planner
# harus menjawab lebih cepat dari itu.
DEFAULT_TIME_LIMIT_S = 8.0
MAX_TIME_LIMIT_S = 30.0
# Bagian anggaran waktu untuk local search routing; sisanya untuk evaluasi dan skrip.
LS_SHARE = 0.6

# Folder dunia: variabel lingkungan DRONELAB_WORLDS (sama dengan layanan AI), atau
# backend/worlds/ di repositori gabungan (planning/ dan backend/ bersebelahan).
_DEFAULT_WORLDS = Path(__file__).resolve().parents[3] / "backend" / "worlds"
_VARIANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

# Aksi waypoint planner -> aksi kontrak. v0.2.2 menambah pickup, land, takeoff (sebelumnya hover/fly);
# params.op tetap dikirim selama satu versi supaya konsumen lama (adaptor C) tidak rusak.
_ACTION = {"pickup": "pickup", "drop": "drop", "hover": "hover", "rotate": "hover",
           "takeoff": "takeoff", "land": "land"}


class PlanError(AdapterError):
    """Galat yang dikirim ke gateway: kode, pesan, dan status HTTP."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code, message)
        self.status = status


# Status HTTP untuk galat adapter lama yang diteruskan lewat /plan.
STATUS = {"bad_json": 400, "bad_request": 400, "bad_config": 422, "bad_problem": 422,
          "unsupported_scenario": 422, "unknown_world": 422, "bad_script": 500}


def status_of(exc: AdapterError) -> int:
    return exc.status if isinstance(exc, PlanError) else STATUS.get(exc.code, 422)


# ---------------------------------------------------------------------------
# masukan
# ---------------------------------------------------------------------------
def worlds_dir() -> Path:
    env = os.environ.get("DRONELAB_WORLDS")
    return Path(env) if env else _DEFAULT_WORLDS


def _load_variant(scenario: str, variant: str) -> dict[str, Any]:
    """Berkas dunia tersimpan `<scenario>__<variant>.json` (bentuk backend/worlds/)."""
    if not _VARIANT_RE.match(scenario) or not _VARIANT_RE.match(variant):
        raise PlanError(422, "unknown_world", "nama misi atau varian tidak sah")
    path = worlds_dir() / f"{scenario}__{variant}.json"
    if not path.is_file():
        raise PlanError(422, "unknown_world", f"dunia {scenario}/{variant} tidak ditemukan")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PlanError(422, "unknown_world", f"berkas dunia {path.name} tidak terbaca") from exc


def resolve_world(scenario: str, world: Any, params: dict[str, Any]
                  ) -> tuple[dict[str, Any], dict[str, Any] | None, Any]:
    """(config dunia, batas peta tersimpan atau None, seed dunia) untuk permintaan ini.

    Urutan (K6): `world` yang terisi dipakai apa adanya (gateway mengisinya dari run_id/variant);
    bila kosong, `params.variant` dibaca dari folder dunia agar planner bisa diuji mandiri;
    `params.run_id` tanpa `world` hanya bisa diselesaikan gateway -> unknown_world.
    """
    if world is not None and not isinstance(world, dict):
        raise PlanError(400, "bad_request", "'world' harus objek")
    if world:
        # bentuk berkas dunia {mission_id, variant, seed, limits, config}
        if isinstance(world.get("config"), dict):
            return world["config"], world.get("limits"), world.get("seed")
        return world, None, world.get("seed")
    variant = params.get("variant")
    if variant is not None:
        stored = _load_variant(scenario, str(variant))
        config = stored.get("config")
        if not isinstance(config, dict):
            raise PlanError(422, "unknown_world", f"berkas dunia {scenario}/{variant} tanpa config")
        return config, stored.get("limits"), stored.get("seed", config.get("seed"))
    if params.get("run_id") is not None:
        raise PlanError(422, "unknown_world",
                        "run_id hanya bisa diselesaikan lewat gateway; "
                        "kirim 'world' atau 'variant'")
    raise PlanError(422, "unknown_world", "permintaan tanpa 'world', 'params.variant', atau run_id")


def _rect(b: Any) -> dict[str, float] | None:
    """Batas peta {minX, maxX, minZ, maxZ} bila lengkap dan berupa angka."""
    if not isinstance(b, dict):
        return None
    keys = ("minX", "maxX", "minZ", "maxZ")
    if not all(isinstance(b.get(k), (int, float)) and not isinstance(b.get(k), bool) for k in keys):
        return None
    return {k: float(b[k]) for k in keys}


def map_bounds(limits: dict[str, Any], stored: Any) -> dict[str, float] | None:
    """Batas peta dari params.limits.bounds (gateway), lalu dari dunia tersimpan.

    `config.bounds` (angka, mis. 100) sengaja tidak dipakai: simulator memakai batas scene
    saat dijalankan, dan di M4 kota titik antar z = -125 sah walau config.bounds = 100.
    """
    return _rect(limits.get("bounds")) or _rect(stored)


def _object(v: Any, name: str) -> dict[str, Any]:
    """Objek opsional: None -> {}, selain objek (termasuk [] atau "") -> bad_request."""
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise PlanError(400, "bad_request", f"'{name}' harus objek")
    return v


def _number(v: Any, name: str, lo: float, hi: float, default: float) -> float:
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= float(v) <= hi:
        raise PlanError(400, "bad_request", f"'{name}' harus angka {lo}-{hi}")
    return float(v)


# ---------------------------------------------------------------------------
# keluaran
# ---------------------------------------------------------------------------
def _speed_of(plan: Plan, mission: dict[str, Any]) -> float:
    speed = plan.metadata.get("speed")
    if speed is None:
        speed = (mission.get("constraints") or {}).get("speed", 4.0)
    return float(speed)


def to_waypoints(plan: Plan, speed: float) -> list[dict[str, Any]]:
    """Waypoint planner -> waypoint kontrak (v0.2.2). Aksi asli juga disimpan di params.op.

    `spray` menandai titik yang dicapai sambil menyemprot (lajur semprot berakhir di sana).
    `refill` bukan gerakan (tangki terisi saat mendarat di H), jadi tidak dikirim.
    """
    out: list[dict[str, Any]] = []
    spraying = False
    for w in plan.waypoints or [w for r in plan.routes for w in r["waypoints"]]:
        op = w.get("action", "goto")
        if op == "refill":
            continue
        if op == "spray":
            turning_on = str(w.get("arg", "on")).lower() == "on"
            action = "spray" if spraying else "fly"   # lajur yang baru selesai disemprot
            spraying = turning_on
        else:
            action = "spray" if spraying else _ACTION.get(op, "fly")
        p: dict[str, Any] = {"op": op}
        if "arg" in w:
            p["arg"] = w["arg"]
        if "t" in w:
            p["t"] = round(float(w["t"]), 2)
        out.append({"id": len(out), "x": round(float(w["x"]), 3), "y": round(float(w["y"]), 3),
                    "z": round(float(w["z"]), 3), "speed": round(speed, 3), "action": action,
                    "params": p})
    return out


def to_stats(plan: Plan, kind: str, compute_ms: float) -> dict[str, float]:
    """Metrik planner -> stats kontrak. Angka ini perkiraan model B, bukan skor simulator."""
    m = plan.metrics or {}

    def num(key: str) -> float:
        v = m.get(key)
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        return float(v) if ok else 0.0

    return {"length_m": round(num("total_distance"), 2), "est_time_s": round(num("time"), 2),
            "est_energy": round(num("energy"), 2),
            "coverage_pct": round(num("coverage"), 2) if kind == "spray" else 0.0,
            "compute_ms": round(compute_ms, 1)}


# ---------------------------------------------------------------------------
# batas dari gateway
# ---------------------------------------------------------------------------
def apply_limits(mission: dict[str, Any], kind: str, limits: dict[str, Any],
                 options: dict[str, Any] | None = None) -> tuple[float | None, float]:
    """Masukkan params.limits ke kendala misi. Kembalikan (kecepatan semprot, kecepatan transit).

    - transit: limits.max_speed (bawaan simulator 8 m/s, yaitu kecepatan tanpa speed()).
    - spray (B4): kecepatan = min(kendala, spray_env.speed_max - SPRAY_SPEED_MARGIN); dipakai
      juga oleh model dosis/metrik. Ketinggian semprot dijaga di dalam spray_env.
    - delivery (B3): tinggi layanan pickup/drop = min(1,5, near_alt/2); transit = max_speed.
    """
    cons = mission.setdefault("constraints", {})
    max_speed = _number(limits.get("max_speed"), "params.limits.max_speed", 0.5, 8.0, 8.0)
    if kind == "spray":
        env = _object(limits.get("spray_env"), "params.limits.spray_env")
        smax = _number(env.get("speed_max"), "params.limits.spray_env.speed_max", 0.5, 8.0, 4.0)
        amin = _number(env.get("alt_min"), "params.limits.spray_env.alt_min", 0.0, 50.0, 3.0)
        amax = _number(env.get("alt_max"), "params.limits.spray_env.alt_max", 0.0, 50.0, 8.0)
        want = float(cons.get("speed", DEFAULT_SPRAY_SPEED))
        speed = round(max(0.5, min(want, smax - SPRAY_SPEED_MARGIN, max_speed)), 2)
        cons["speed"] = speed
        cons["transit_speed"] = max_speed     # speed(max) di luar penyemprotan (waktu di metrik)
        cons["spray_model"] = "sim"           # nilai dosis seperti skor resmi (core/simdose.py)
        lo, hi = amin + SPRAY_ALT_MARGIN, amax - SPRAY_ALT_MARGIN
        if lo <= hi:
            cons["altitude"] = min(max(float(cons.get("altitude", DEFAULT_SPRAY_ALT)), lo), hi)
            if options is not None:            # pencarian ketinggian boustrophedon
                options.setdefault("altitude_min", lo)
                options.setdefault("altitude_max", hi)
        return speed, max_speed
    near = _number(limits.get("near_alt"), "params.limits.near_alt", 0.5, 50.0, 3.0)
    cons.setdefault("speed", max_speed)
    cons["service_altitude"] = min(DEFAULT_SERVICE_ALT, near / 2)
    return None, max_speed


def parse_wind(value: Any) -> dict[str, float]:
    """params.wind = {speed m/s, dir derajat arah tiup} seperti `wind` simulator. Opsional: bila
    dikirim, lajur semprot digeser melawan hanyutan (tinggi/4 * speed) dan model dosis
    memakainya."""
    w = _object(value, "params.wind")
    speed = _number(w.get("speed"), "params.wind.speed", 0.0, 30.0, 0.0)
    direction = _number(w.get("dir"), "params.wind.dir", -360.0, 720.0, 0.0)
    return {"speed": speed, "dir": direction % 360.0}


def wind_note(wind: dict[str, float], altitude: float) -> str:
    """Keterangan kompensasi angin (R10): lajur digeser melawan hanyutan semprot."""
    drift = altitude / FALL_SPEED * float(wind["speed"]) if altitude > 0 else 0.0
    return (f"Angin {wind['speed']:g} m/s ke arah {wind['dir']:g}°: lajur semprot digeser "
            f"{drift:.1f} m melawan hanyutan (tinggi semprot {altitude:g} m).")


# ---------------------------------------------------------------------------
# jalur utama
# ---------------------------------------------------------------------------
def _solve_with_limit(mission: dict[str, Any], method: str | None, options: dict[str, Any],
                      time_limit: float, postprocess: Any = None) -> Plan:
    """Jalankan planner dengan batas waktu; lewat batas -> 504 planner_timeout."""
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["plan"] = solve_mission(mission, method, options, postprocess)
        except BaseException as exc:  # noqa: BLE001 - diteruskan ke pemanggil
            result["error"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(time_limit)
    if worker.is_alive():
        raise PlanError(504, "planner_timeout",
                        f"perencanaan melebihi batas waktu {time_limit:g} s")
    if "error" in result:
        raise result["error"]
    return result["plan"]


@dataclass
class Prepared:
    """Permintaan /plan yang sudah divalidasi: misi planner (batas, angin, rintangan sudah masuk)
    dan pasca-proses rintangan. Dipakai planner klasik dan planner/lingkungan RL."""

    scenario: str
    kind: str
    config: dict[str, Any]
    mission: dict[str, Any]
    method: str | None
    options: dict[str, Any]
    time_limit: float
    planner: str
    seed: Any
    obs: Obstacles
    bounds: dict[str, float] | None
    spray_speed: float | None
    transit_speed: float
    warnings: list[str]
    postprocess: Callable[[Plan], Plan]


def prepare_gateway(body: Any) -> Prepared:
    """Validasi isi `POST /plan` dan susun misi planner. Melempar PlanError/AdapterError."""
    if not isinstance(body, dict):
        raise PlanError(400, "bad_request", "isi permintaan harus objek JSON")
    scenario = body.get("scenario")
    if not isinstance(scenario, str) or not 1 <= len(scenario) <= 40:
        raise PlanError(400, "bad_request", "'scenario' harus teks 1-40 karakter (id misi)")
    params = _object(body.get("params"), "params")
    limits = _object(params.get("limits"), "params.limits")
    goal = body.get("goal")
    if goal is not None and not isinstance(goal, (dict, list)):
        raise PlanError(400, "bad_request", "'goal' harus objek atau daftar")

    kind = SCENARIO_KIND.get(scenario)
    if kind is None:
        raise PlanError(422, "unsupported_scenario",
                        f"misi '{scenario}' tidak didukung planner B "
                        f"(hanya {', '.join(SCENARIO_KIND)})")  # m5_inspeksi: inspect_gateway
    config, stored_bounds, seed = resolve_world(scenario, body.get("world"), params)

    warnings: list[str] = []
    wanted = params.get("planner", default_planner())
    if wanted not in ("classical", "rl"):
        raise PlanError(400, "bad_request", "'params.planner' harus 'classical' atau 'rl'")

    mission = config_to_mission(config)
    if mission["scenario"] != kind:
        raise PlanError(422, "bad_config",
                        f"dunia berisi misi {mission['scenario']}, bukan {kind} untuk '{scenario}'")

    method = params.get("method")
    if method is not None and not isinstance(method, str):
        raise PlanError(400, "bad_request", "'params.method' harus teks")
    options = _object(params.get("options"), "params.options")
    time_limit = _number(params.get("time_limit_s"), "params.time_limit_s", 0.5,
                         MAX_TIME_LIMIT_S, DEFAULT_TIME_LIMIT_S)
    options = dict(options)
    if kind == "delivery":
        ls = float(options.get("ls_time_limit", time_limit * LS_SHARE))
        options["ls_time_limit"] = min(ls, time_limit * LS_SHARE)

    spray_speed, transit_speed = apply_limits(mission, kind, limits, options)
    if kind == "spray" and params.get("wind") is not None:
        mission["constraints"]["wind"] = parse_wind(params["wind"])
    boxes, box_warnings = world_boxes(config)
    warnings += box_warnings
    obs = Obstacles(boxes)
    if kind == "spray":
        # rintangan di sekitar lahan menjadi zona potong lajur (bukan sel larangan semprot)
        # lajur yang digeser angin keluar dari petak sejauh hanyutan: ambil juga rintangan di
        # pinggir petak sejauh hanyutan terbesar (dari tinggi semprot tertinggi)
        f = config["mission"]["field"]
        wind = mission["constraints"].get("wind") or {}
        pad = (float(wind.get("speed") or 0.0) * float(options.get("altitude_max", 8.0))
               / FALL_SPEED)
        mission["zones"]["obstacle"] = obs.zones_near(f["min"][0] - pad, f["min"][1] - pad,
                                                      f["max"][0] + pad, f["max"][1] + pad)

    bounds = map_bounds(limits, stored_bounds)

    def inside(x: float, z: float) -> bool:
        if bounds is None:
            return True
        return bounds["minX"] <= x <= bounds["maxX"] and bounds["minZ"] <= z <= bounds["maxZ"]

    def postprocess(plan: Plan) -> Plan:
        wps = plan.waypoints or [w for r in plan.routes for w in r["waypoints"]]
        wps, _ = shorten_leads(wps, obs, inside)
        new, notes = avoid(wps, obs)
        if kind == "spray":
            new, _ = align_heading(new)        # lajur lurus: hadap arah lajur sebelum semprot
        out = Plan.from_routes([new], plan.metadata)
        out.metadata["obstacle_warnings"] = notes
        return out

    return Prepared(scenario, kind, config, mission, method, options, time_limit, wanted, seed,
                    obs, bounds, spray_speed, transit_speed, warnings, postprocess)


def _try_rl(pre: Prepared) -> tuple[Plan | None, dict[str, Any] | None, str | None]:
    """Planner RL dengan batas waktu yang sama. Gagal apa pun -> (None, None, peringatan);
    pemanggil memakai planner klasik (aturan RL: tidak pernah galat 500 karena RL)."""
    from dronelab_planner.rl.planner import RLUnavailable, plan_rl

    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["out"] = plan_rl(pre.mission, pre.kind, pre.options, pre.postprocess)
        except RLUnavailable as exc:
            result["why"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - apa pun dari RL jatuh ke klasik
            result["why"] = f"{type(exc).__name__}: {exc}"

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(pre.time_limit)
    if worker.is_alive():
        return None, None, (f"Planner RL melebihi batas waktu {pre.time_limit:g} s; "
                            "memakai planner klasik.")
    if "out" in result:
        plan, meta = result["out"]
        return plan, meta, None
    return None, None, f"Planner RL tidak dipakai ({result.get('why')}); memakai planner klasik."


SPRAY_BATTERY_RESERVE = 5.0   # %, sama dengan cadangan tambalan (coverage/patch.py)


def spray_battery_note(plan: Plan, wind: dict[str, Any] | None) -> str | None:
    """M3 (R10): baterai diganti di H hanya bila < 60 % saat mendarat, jadi sortie yang mulai
    dengan 60-100 % bisa kehabisan baterai di tengah lahan. Peringatan bila model B
    (core/metrics.py, kecepatan terhadap udara, jeda di H) memperkirakan baterai turun di bawah
    cadangan. Selisih model dengan replay sampai sekitar 12 %. Rute tetap dikirim utuh."""
    low = (plan.metrics or {}).get("min_battery")
    if low is None or float(low) >= SPRAY_BATTERY_RESERVE:
        return None
    why = (f" (angin {float(wind['speed']):g} m/s menambah pemakaian: drone menahan angin)"
           if wind and wind.get("speed") else "")
    return (f"Baterai diperkirakan tidak cukup: di salah satu sortie baterai turun ke sekitar "
            f"{float(low):.0f}%{why}. Baterai hanya diganti saat mendarat di H bila di bawah "
            "60%. Drone bisa kehabisan baterai sebelum lahan selesai; rute tetap dikirim utuh.")


def delivery_warnings(plan: Plan, obs: Obstacles) -> list[str]:
    """Kolom turun-naik tiap titik layanan, dan baterai bila paket tidak terjangkau. Rute tetap
    dikirim utuh (simulator tidak mengisi baterai di H; keputusan bersama: rute + peringatan)."""
    meta = plan.metadata
    cruise = float(meta.get("cruise_altitude", 0.0))
    spots = meta.get("service_points") or []
    pts = [(s["name"], float(s["x"]), float(s["z"]), float(s["low"])) for s in spots]
    out: list[str] = []
    for (name, x, z, low), s in zip(pts, spots, strict=True):
        out += check_points([(name, x, z, low)], obs, max(cruise, float(s["top"])))
    short = meta.get("battery_short_at")
    if short is not None:
        out.append(f"Baterai diperkirakan tidak cukup mulai paket {short}; rute tetap dikirim "
                   "utuh (simulator tidak mengisi ulang baterai di H).")
    return out


REPLAN_RESERVE = 5.0   # % baterai yang harus tersisa saat drop terakhir (cadangan rute M4)


def parse_delivery_progress(value: Any, n_parcels: int) -> dict[str, Any]:
    """params.progress M4 (kontrak v0.3 bagian 2) -> {pos, carrying, index, battery, leg}."""
    prog = _object(value, "params.progress")
    state = progress_state(prog)
    pos = prog.get("pos")
    if (not isinstance(pos, list) or len(pos) != 3
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in pos)):
        raise PlanError(400, "bad_request", "params.progress.pos harus [x, y, z]")
    carrying = prog.get("carrying", False)
    if not isinstance(carrying, bool):
        raise PlanError(400, "bad_request", "params.progress.carrying harus true/false")
    index = prog.get("parcel_index")
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index <= n_parcels:
        raise PlanError(400, "bad_request",
                        f"params.progress.parcel_index harus bilangan bulat 0..{n_parcels}")
    if carrying and index >= n_parcels:
        raise PlanError(400, "bad_request",
                        "params.progress.carrying true tetapi semua paket sudah diantar")
    leg = prog.get("leg")
    left = leg.get("left_s") if isinstance(leg, dict) else None
    ok_left = isinstance(left, (int, float)) and not isinstance(left, bool)
    return {"pos": (float(pos[0]), max(0.0, float(pos[1])), float(pos[2])), "carrying": carrying,
            "index": index, "battery": state.get("battery"),
            "left_s": float(left) if ok_left else None,
            "parcels_done": prog.get("parcels_done")}


def delivery_replan(pre: Prepared, progress: Any) -> tuple[Plan, list[str]]:
    """Replan M4 (kontrak v0.3 bagian 2): rute dari `progress.pos` untuk paket yang tersisa
    (urutan tetap, paket yang dibawa diantar dulu), lalu pulang ke H. Baterai dari
    `progress.battery` dan muatan yang dibawa masuk model (`core/metrics.simulate`, beban 0.2.3).
    Bila baterai diperkirakan habis sebelum drop terakhir (misi M4 selesai di sana, src/missions.js)
    dengan cadangan REPLAN_RESERVE, jawabannya rute pulang saja dengan alasan di peringatan."""
    from dronelab_planner.core.metrics import compute_metrics, simulate
    from dronelab_planner.routing.model import RoutingInstance

    mission = pre.mission
    nodes = mission["nodes"]
    st = parse_delivery_progress(progress, len(nodes))
    notes: list[str] = []
    if pre.planner == "rl":
        notes.append("Rencana ulang M4 memakai planner klasik (urutan paket tetap, tidak ada "
                     "pilihan untuk RL).")
    done = st["parcels_done"]
    want = [nd["id"] for nd in nodes[:st["index"]]]
    if isinstance(done, list) and [str(d) for d in done] != [str(d) for d in want]:
        notes.append(f"params.progress.parcels_done {done} tidak sama dengan paket sebelum "
                     f"parcel_index ({want}); dipakai parcel_index.")
    left = nodes[st["index"]:]
    full = float(Problem.from_dict(mission).params()["battery"])
    cons = dict(mission["constraints"], start_pos=list(st["pos"]))
    if st["battery"] is not None:
        cons["battery_start"] = full * st["battery"] / 100.0
    if st["carrying"]:
        cons["start_carrying"] = 0
        kg = left[0].get("payload_kg", cons.get("payload_kg"))
        cons["start_payload_kg"] = float(kg if kg is not None else 0.0)
    sub = dict(mission, nodes=[dict(nd) for nd in (left or nodes[-1:])], constraints=cons)
    if not left:
        sub["constraints"] = {k: v for k, v in cons.items() if k != "start_carrying"}
    problem = Problem.from_dict(sub)
    inst = RoutingInstance(problem)

    def make(home_only: bool) -> Plan:
        plan = pre.postprocess(inst.build_replan(st["pos"], st["carrying"], {},
                                                 home_only=home_only or not left))
        plan.metrics = compute_metrics(problem, plan)
        return plan

    plan = make(False)
    start_batt = st["battery"] if st["battery"] is not None else 100.0
    if not left:
        notes.append("Semua paket sudah diantar; rute pulang ke H saja.")
    else:
        wps = plan.waypoints or [w for r in plan.routes for w in r["waypoints"]]
        last = max(i for i, w in enumerate(wps) if w.get("action") == "drop")
        upto = simulate(problem.params(), problem.depot, wps[:last + 1])
        at_drop = 100.0 * upto["final_battery"] / full
        if at_drop < REPLAN_RESERVE:
            plan = make(True)
            notes.append(f"Baterai {start_batt:.0f}% diperkirakan tidak cukup untuk mengantar "
                         f"{len(left)} paket tersisa (tersisa sekitar {at_drop:.0f}% saat drop "
                         f"terakhir, cadangan {REPLAN_RESERVE:g}%); rute pulang ke H saja.")
        elif st["left_s"] is not None:
            t_first = next(t for w, t in zip(wps, upto["times"], strict=False)
                           if w.get("action") in ("pickup", "drop"))
            late = t_first - st["left_s"]
            if late > 0:
                kind = "antar" if st["carrying"] else "ambil"
                notes.append(f"Kaki {kind} paket {left[0]['id']} diperkirakan terlambat sekitar "
                             f"{late:.0f} s dari batasnya.")
    if plan.metadata.get("home_only") and left:
        end = 100.0 * float(plan.metrics.get("battery_end", 0.0)) / full
        if end < 0:
            notes.append("Baterai diperkirakan habis bahkan sebelum tiba di H.")
    if plan.metadata.get("start_unreachable"):
        notes.append("Tidak ada jalan dari posisi drone yang menghindari zona noFly; rute "
                     "mulai lurus dari posisi itu.")
    plan.metadata["parcels_left"] = [nd["id"] for nd in left]
    if st["pos"][1] > 0.5:
        notes.append(REPLAN_START_NOTE)
    return plan, notes


def _params(body: Any) -> dict[str, Any]:
    return body.get("params") or {} if isinstance(body, dict) else {}


def parse_progress(value: Any, mission: dict[str, Any]) -> np.ndarray:
    """params.progress (R10) -> dosis per sel (nx, nz), tata letak src/agri.js (i * rows + j).

    Bentuk: {"part_done": int (opsional), "dose_grid": {"cell", "origin": [x, z], "cols", "rows",
    "values": [liter per sel, cols * rows angka]}} seperti `doseGrid()` di
    experiments/replay_parts.mjs.
    Grid harus sama dengan grid lahan misi (sel, titik asal, ukuran)."""
    prog = _object(value, "params.progress")
    g = _object(prog.get("dose_grid"), "params.progress.dose_grid")
    area = mission["area"]
    cell = float(mission["constraints"].get("cell", 2.0))
    x0, z0 = float(area["min"][0]), float(area["min"][1])
    cols = round((float(area["max"][0]) - x0) / cell)
    rows = round((float(area["max"][1]) - z0) / cell)
    origin = g.get("origin")
    ok = (isinstance(origin, list) and len(origin) == 2
          and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in origin))
    if (not ok or g.get("cell") != cell or g.get("cols") != cols or g.get("rows") != rows
            or abs(origin[0] - x0) > 1e-6 or abs(origin[1] - z0) > 1e-6):
        raise PlanError(400, "bad_request",
                        f"params.progress.dose_grid harus grid lahan ini: cell {cell:g}, origin "
                        f"[{x0:g}, {z0:g}], cols {cols}, rows {rows}")
    values = g.get("values")
    if not isinstance(values, list) or len(values) != cols * rows or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            and v >= 0 for v in values):
        raise PlanError(400, "bad_request",
                        f"params.progress.dose_grid.values harus {cols * rows} angka >= 0")
    return np.asarray(values, dtype=float).reshape(cols, rows)


def progress_state(value: dict[str, Any]) -> dict[str, float]:
    """params.progress.elapsed_s (detik sim sejauh ini), .battery (% sisa) dan .battery_swaps
    (ganti baterai sejauh ini, bawaan 0), semuanya opsional; dipakai menilai apakah tambalan
    menaikkan skor run (coverage/patch.py `score_gain`)."""
    out: dict[str, float] = {}
    for key, hi in (("elapsed_s", 86400.0), ("battery", 100.0), ("battery_swaps", 1000.0)):
        v = value.get(key)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= hi:
            raise PlanError(400, "bad_request", f"params.progress.{key} harus angka 0..{hi:g}")
        out[key] = float(v)
    return out


def _patch_with_limit(pre: Prepared, dose: np.ndarray, time_limit: float,
                      state: dict[str, float] | None = None) -> tuple[Plan | None, str]:
    """Rencana tambalan (coverage/patch.py) dengan batas waktu; keterangan untuk warnings."""
    from dronelab_planner.core.metrics import compute_metrics
    from dronelab_planner.coverage.patch import plan_patch
    from dronelab_planner.integration.adapter import (
        MAX_STATEMENTS,
        _sortie_groups,
        _statements,
    )

    problem = Problem.from_dict(pre.mission)
    result: dict[str, Any] = {}

    def fits(plan: Plan) -> bool:
        """Tiap sortie (sesudah postprocess, termasuk rotate) muat satu skrip simulator."""
        stmts = _statements(pre.postprocess(plan).waypoints, pre.spray_speed, pre.transit_speed)
        return all(len(g) <= MAX_STATEMENTS for g in _sortie_groups(stmts))

    def run() -> None:
        try:
            plan, info = plan_patch(problem, dose, {**pre.options, **(state or {})}, fits)
            if plan is not None:
                runtime = plan.metrics.get("runtime_s") if plan.metrics else None
                plan = pre.postprocess(plan)
                plan.metrics = compute_metrics(problem, plan)
                plan.metrics["coverage"] = info["coverage_after"]   # dosis lama + tambalan
                plan.metrics["runtime_s"] = runtime
            result["out"] = (plan, info)
        except BaseException as exc:  # noqa: BLE001 - diteruskan ke pemanggil
            result["error"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(time_limit)
    if worker.is_alive():
        raise PlanError(504, "planner_timeout",
                        f"perencanaan tambalan melebihi batas waktu {time_limit:g} s")
    if "error" in result:
        err = result["error"]
        if isinstance(err, ValueError):
            raise PlanError(422, "bad_problem", str(err)) from err
        raise err
    plan, info = result["out"]
    if plan is not None and info["battery_short"]:
        return None, (f"Replan dari keadaan nyata: {info['under']} sel kurang dosis (cakupan "
                      f"sekarang {info['coverage_now']:.1f}%); tambalan butuh baterai sekitar "
                      f"{info['drain']:.0f}% tetapi baterai saat mulai {info['battery_start']:.0f}% "
                      "(baterai hanya diganti di H bila di bawah 60%). "
                      "Tidak ada yang diterbangkan.")
    if plan is not None and not info["worth"]:
        return None, (f"Replan dari keadaan nyata: {info['under']} sel kurang dosis (cakupan "
                      f"sekarang {info['coverage_now']:.1f}%); tambalan terbaik hanya menambah "
                      f"{info['coverage_after'] - info['coverage_now']:.1f} pp dalam "
                      f"{info['patch_s']:.0f} s; perkiraan skor run {info['score_gain']:+.1f} "
                      "poin (waktu termasuk jeda di H, dan ganti baterai). "
                      "Tidak ada yang perlu diterbangkan.")
    if plan is None:
        return None, (f"Replan dari keadaan nyata: tidak ada sel kurang dosis (cakupan sekarang "
                      f"{info['coverage_now']:.1f}%); tidak ada yang perlu diterbangkan.")
    return plan, (f"Replan dari keadaan nyata: {info['under']} sel kurang dosis (cakupan sekarang "
                  f"{info['coverage_now']:.1f}%); lajur tambalan, perkiraan cakupan akhir "
                  f"{info['coverage_after']:.1f}%.")


def _empty_reply(kind: str, t0: float, warnings: list[str], seed: Any) -> dict[str, Any]:
    return {"waypoints": [], "stats": {"length_m": 0.0, "est_time_s": 0.0, "est_energy": 0.0,
                                       "coverage_pct": 0.0, "compute_ms":
                                       round((time.perf_counter() - t0) * 1000.0, 2)},
            "script": None, "scripts": [], "warnings": warnings,
            "meta": {"planner": "classical", "model_version": None,
                     "seed": seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
                     "method": "patch", "contract": CONTRACT_VERSION}}


PLANNER_ENV = "DRONELAB_PLANNER"


def default_planner() -> str:
    """Planner bila permintaan tidak mengirim `params.planner`: env `DRONELAB_PLANNER`
    ("classical" atau "rl"; server: `--planner`), selain itu "classical". Editor simulator tidak
    mengirim `params.planner`, jadi ini satu-satunya cara memakai RL dari peramban. Nilai lain
    diabaikan (klasik)."""
    v = os.environ.get(PLANNER_ENV, "").strip().lower()
    return v if v in ("classical", "rl") else "classical"


INSPECT_SCENARIO = "m5_inspeksi"


def inspect_gateway(body: dict[str, Any]) -> dict[str, Any]:
    """Jawaban `POST /plan` untuk M5 (kontrak v0.3 bagian 1). Dunia tanpa `mission.defects`; bila
    gateway tetap mengirimnya, planner tidak membacanya."""
    from dronelab_planner.inspection import plan_inspection

    t0 = time.perf_counter()
    params = _object(body.get("params"), "params")
    limits = _object(params.get("limits"), "params.limits")
    config, stored_bounds, seed = resolve_world(INSPECT_SCENARIO, body.get("world"), params)
    m = config.get("mission")
    ok = (isinstance(m, dict) and isinstance(m.get("structure"), dict)
          and isinstance(m.get("panels"), list) and m["panels"])
    if not ok:
        raise PlanError(422, "bad_config", "dunia M5 harus berisi mission.structure dan mission.panels")
    try:
        s = m["structure"]
        for k in ("x", "z", "w", "d", "y0", "y1"):
            float(s[k])
        for p in m["panels"]:
            int(p["id"]), float(p["x"]), float(p["y"]), float(p["z"]), float(p["nx"]), float(p["nz"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PlanError(422, "bad_config", f"struktur atau panel M5 tidak lengkap: {exc}") from exc
    wanted = params.get("planner", default_planner())
    if wanted not in ("classical", "rl"):
        raise PlanError(400, "bad_request", "'params.planner' harus 'classical' atau 'rl'")
    warnings: list[str] = []
    rl_state: dict[str, Any] = {}
    order_fn = None
    if wanted == "rl":
        from dronelab_planner.rl.planner import inspection_order_fn

        order_fn = inspection_order_fn(rl_state)
    inspect = limits.get("inspect") if isinstance(limits.get("inspect"), dict) else None
    boxes, box_warnings = world_boxes(config)
    warnings += box_warnings
    bounds = map_bounds(limits, stored_bounds)
    bat = config.get("battery") if isinstance(config.get("battery"), dict) else {}
    idle, per_m = float(bat.get("drain_idle", 0.05)), float(bat.get("drain_speed", 0.02))
    n_total = len(m["panels"])
    method, done = "inspect", 0
    progress = params.get("progress")

    def energy_of(pl: Any) -> float:
        return idle * pl.est_time_s + per_m * pl.length_m

    if progress is None:
        plan = plan_inspection(m, Obstacles(boxes), inspect=inspect, bounds=bounds,
                               order_fn=order_fn)
    else:
        rp = parse_inspect_progress(progress, m)
        method, done = "replan", len(rp["panels_done"])
        if rp["landed_home"] and not rp["shots"] and done == n_total:
            warnings.append("Semua panel sudah terfoto, tidak ada deteksi yang perlu difoto ulang, "
                            "dan drone sudah di H: tidak ada yang diterbangkan.")
            return _inspect_reply([], [], 0.0, 0.0, 0.0, 100.0, t0, warnings, seed, method)
        mission = dict(m, panels=[*m["panels"], *rp["shots"]])
        avail = rp["battery"] - INSPECT_REPLAN_RESERVE if rp["battery"] is not None else None
        target = avail
        for _ in range(4):
            # batas untuk membuang titik foto memakai perkiraan kasar (rotate rata-rata); bila
            # skrip jadi masih melebihi baterai yang boleh dipakai, batasnya dikurangi selisihnya
            plan = plan_inspection(mission, Obstacles(boxes), inspect=inspect, bounds=bounds,
                                   start=rp["pos"], skip=set(rp["panels_done"]),
                                   budget=None if target is None else (max(target, 0.0), idle,
                                                                       per_m),
                                   keep={int(p["id"]) for p in rp["shots"]}, order_fn=order_fn)
            if avail is None or not plan.order or energy_of(plan) <= avail:
                break
            target = target - (energy_of(plan) - avail) - 0.2  # type: ignore[operator]
        _label_shots(plan, rp["shots"])
        if not rp["landed_home"]:
            warnings.append(REPLAN_START_NOTE)
        if not plan.order:
            warnings.append("Tidak ada panel atau deteksi yang perlu difoto"
                            + (" dalam batas baterai" if plan.skipped else "")
                            + "; rute pulang ke H saja.")
    if wanted == "rl" and not rl_state.get("used"):
        warnings.append(f"Planner RL M5 tidak dipakai ({rl_state.get('why')}); memakai planner "
                        "klasik.")
    # id panel semu tembakan dekat (SHOT_ID + i) ditulis sebagai "deteksi i" di peringatan planner
    warnings += [re.sub(r"\b1(\d{4})\b", lambda mt: f"deteksi {int(mt.group(1))}", w)
                 for w in plan.warnings]
    if progress is not None and rp["battery"] is not None and energy_of(plan) > rp["battery"]:
        warnings.append(f"Baterai {rp['battery']:.0f}% diperkirakan tidak cukup sampai H "
                        f"(perlu sekitar {energy_of(plan):.0f}%).")
    # src/battery.js: (drain_idle + drain_speed x laju) %/s, jadi idle x waktu + drain_speed x jarak
    energy = idle * plan.est_time_s + per_m * plan.length_m
    if energy > 85.0 and progress is None:
        warnings.append(f"perkiraan baterai terpakai {energy:.0f} % (model B); rute bisa tidak selesai")
    shots = sum(1 for o in plan.order if o >= SHOT_ID)
    if shots:
        warnings.append(f"{shots} tembakan dekat untuk deteksi yang belum ditandai atau ragu "
                        f"(conf < {RESHOOT_CONF:g}).")
    planned = sum(1 for o in plan.order if o < SHOT_ID)
    cover = 100.0 * (done + planned) / n_total if n_total else 0.0
    out = _inspect_reply(plan.scripts, plan.waypoints, plan.length_m, plan.est_time_s, energy,
                         cover, t0, warnings, seed, method)
    if "rl_cost" in rl_state:              # kebijakan dijalankan: biaya graf kedua urutan
        out["meta"]["rl_guard"] = {"rl": rl_state["rl_cost"],
                                   "classical": rl_state["classical_cost"]}
    if rl_state.get("used"):
        out["meta"]["planner"] = "rl"
        out["meta"]["model_version"] = rl_state["meta"].get("model_version")
    return out


SHOT_ID = 10000              # id panel semu untuk tembakan dekat deteksi (replan M5)
RESHOOT_CONF = 0.5           # kontrak v0.3 bagian 3: foto ulang deteksi dengan conf < 0,5
INSPECT_REPLAN_RESERVE = 5.0  # % baterai yang disisakan saat tiba di H
# Peramban (uji Tahap 7): "Rencanakan ulang" memuat rute ke editor tanpa menghentikan skrip yang
# berjalan, jadi drone bisa sudah jauh dari `progress.pos` saat rute baru dijalankan.
REPLAN_START_NOTE = ("Rute ulang dimulai dari posisi drone saat diminta. Hentikan skrip yang sedang "
                     "berjalan sebelum menekan Rencanakan ulang, atau jalankan rute ini segera; "
                     "bila drone sudah berpindah, minta rencana ulang lagi.")


def parse_inspect_progress(value: Any, m: dict[str, Any]) -> dict[str, Any]:
    """params.progress M5 (kontrak v0.3 bagian 3) -> {pos, battery, panels_done, shots}.

    `shots`: panel semu (id SHOT_ID + i) di `world_pos` tiap deteksi yang belum `marked` atau
    `conf` < RESHOOT_CONF, dengan normal panel terdekat, jadi planner memotretnya dari 4 m
    (`InspectConfig.standoff`) seperti panel."""
    prog = _object(value, "params.progress")
    state = progress_state(prog)
    pos = prog.get("pos")
    if (not isinstance(pos, list) or len(pos) != 3
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in pos)):
        raise PlanError(400, "bad_request", "params.progress.pos harus [x, y, z]")
    ids = {int(p["id"]) for p in m["panels"]}
    done = prog.get("panels_done", [])
    if not isinstance(done, list) or not all(
            isinstance(i, int) and not isinstance(i, bool) for i in done):
        raise PlanError(400, "bad_request", "params.progress.panels_done harus daftar id panel")
    dets = prog.get("detections", [])
    if not isinstance(dets, list):
        raise PlanError(400, "bad_request", "params.progress.detections harus daftar")
    shots = []
    for i, d in enumerate(dets):
        wp = d.get("world_pos") if isinstance(d, dict) else None
        if (not isinstance(wp, list) or len(wp) != 3
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in wp)):
            raise PlanError(400, "bad_request",
                            f"params.progress.detections[{i}].world_pos harus [x, y, z]")
        conf = d.get("conf")
        conf = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else 0.0
        if d.get("marked") is True and conf >= RESHOOT_CONF:
            continue
        near = min(m["panels"], key=lambda p: math.dist(
            (float(p["x"]), float(p["y"]), float(p["z"])), wp))
        shots.append({"id": SHOT_ID + i, "face": near.get("face", ""),
                      "x": float(wp[0]), "y": float(wp[1]), "z": float(wp[2]),
                      "nx": float(near["nx"]), "nz": float(near["nz"]),
                      "detection": i, "kind": d.get("kind"), "conf": conf})
    x, y, z = (float(v) for v in pos)
    return {"pos": (x, max(0.0, y), z), "battery": state.get("battery"),
            "panels_done": sorted({i for i in done if i in ids}), "shots": shots,
            "landed_home": y < 0.5 and math.hypot(x, z) < 3.0}


def _label_shots(plan: Any, shots: list[dict[str, Any]]) -> None:
    """Waypoint `capture` tembakan dekat: params {detection, kind} alih-alih panel semu."""
    by_id = {s["id"]: s for s in shots}
    for w in plan.waypoints:
        s = by_id.get(w["params"].get("panel"))
        if s is not None:
            w["params"] = {"detection": s["detection"], "kind": s["kind"]}


def _inspect_reply(scripts: list[str], waypoints: list[dict[str, Any]], length: float,
                   est_time: float, energy: float, cover: float, t0: float,
                   warnings: list[str], seed: Any, method: str) -> dict[str, Any]:
    return {
        "waypoints": waypoints,
        "stats": {"length_m": length, "est_time_s": est_time, "est_energy": round(energy, 2),
                  "coverage_pct": round(cover, 2),
                  "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1)},
        "script": scripts[0] if len(scripts) == 1 else None,
        "scripts": scripts,
        "warnings": warnings,
        "meta": {"planner": "classical", "model_version": None,
                 "seed": seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
                 "method": method, "contract": CONTRACT_VERSION},
    }


def plan_gateway(body: Any) -> dict[str, Any]:
    """Jawaban `POST /plan` untuk isi permintaan gateway. Melempar PlanError/AdapterError."""
    if isinstance(body, dict) and body.get("scenario") == INSPECT_SCENARIO:
        return inspect_gateway(body)
    t0 = time.perf_counter()
    pre = prepare_gateway(body)
    kind, mission, obs = pre.kind, pre.mission, pre.obs
    bounds, seed, warnings = pre.bounds, pre.seed, pre.warnings
    method, options, time_limit = pre.method, pre.options, pre.time_limit
    postprocess = pre.postprocess
    spray_speed, transit_speed = pre.spray_speed, pre.transit_speed
    plan, rl_meta = None, None
    progress = _params(body).get("progress")
    if progress is not None and kind == "spray":
        plan, note = _patch_with_limit(pre, parse_progress(progress, mission), time_limit,
                                       progress_state(progress))
        warnings.append(note)
        if plan is None:                    # tidak ada sel kurang: tidak ada yang diterbangkan
            return _empty_reply(kind, t0, warnings, seed)
        spray_speed = float(plan.metadata.get("speed") or spray_speed or 0) or spray_speed
    elif progress is not None:
        plan, notes = delivery_replan(pre, progress)
        warnings += notes
    if plan is None and pre.planner == "rl":
        plan, rl_meta, note = _try_rl(pre)
        if note:
            warnings.append(note)
    if plan is None:
        plan = _solve_with_limit(mission, method, options, time_limit, postprocess)
    warnings += plan.metadata.get("obstacle_warnings", [])
    wind = mission["constraints"].get("wind") if kind == "spray" else None
    if wind and wind.get("speed"):
        alt = float(plan.metadata.get("altitude") or mission["constraints"].get("altitude") or 0)
        warnings.append(wind_note(wind, alt))
    if kind == "delivery":
        warnings += delivery_warnings(plan, obs)
    if kind == "spray" and progress is None:
        note = spray_battery_note(plan, wind)
        if note:
            warnings.append(note)
    script = plan_to_script(plan, bounds, spray_speed, transit_speed)
    compute_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "waypoints": to_waypoints(plan, _speed_of(plan, mission)),
        "stats": to_stats(plan, kind, compute_ms),
        # `script` hanya bila muat satu skrip simulator (<= 60 pernyataan). Bila dipecah,
        # bagian-bagiannya hanya di `scripts`: gateway (plan_limits.script_warnings) dan editor
        # simulator memeriksa setiap skrip dengan batas 60; src/gateway.js memakai `scripts` dulu.
        "script": script["script"] if len(script["scripts"]) <= 1 else None,
        "scripts": script["scripts"],
        "warnings": warnings + script["warnings"],
        "meta": {"planner": "rl" if rl_meta else "classical",
                 "model_version": rl_meta.get("model_version") if rl_meta else None,
                 "seed": seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
                 "method": plan.metadata.get("method"), "contract": CONTRACT_VERSION},
    }
