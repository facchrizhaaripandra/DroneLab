"""Adapter simulator <-> perencana.

Menerjemahkan:
  config dunia simulator (`makeRunConfig`)  ->  misi perencana (Problem JSON)
  Plan (waypoint)                           ->  skrip simulator (teks, perintah DSL)

Aturan skrip (dari kode simulator `src/dsl.js`, sudah dikonfirmasi pemilik proyek):
  takeoff(h)        h 1-50 m
  land()
  hover(s)          s 0,5-60 detik
  goto(x, z[, y])   y 0-50
  spray("on") / spray("off")
  pickup() / drop()     berhasil hanya bila y <= 3 m (NEAR_ALT) dan dekat titiknya
  speed(v)          v 0,5-8 m/s; batas kecepatan datar goto berikutnya, direset tiap skrip
  return_home()
  Maksimal 60 pernyataan per skrip. Tangki terisi otomatis saat mendarat dalam radius H,
  jadi penanda `refill` dari perencana tidak menjadi perintah (cukup `land()` di H).
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

from dronelab_planner.core.factory import PlannerFactory
from dronelab_planner.core.padservice import PAD_SERVICE
from dronelab_planner.core.planner import Plan, ProblemError, Waypoint

API_VERSION = "1"
MAX_STATEMENTS = 60

# nilai bawaan baterai dari simulator bila config tidak menyebutkan
_BATTERY_KEYS = ("drain_idle", "drain_speed", "drain_kg")


class AdapterError(ValueError):
    """Permintaan tidak bisa diterjemahkan (kode galat + pesan untuk klien)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# config simulator -> misi perencana
# ---------------------------------------------------------------------------
def _spot(p: dict[str, Any]) -> dict[str, Any]:
    """Titik ambil/antar {x, z, r[, y]}; `y` = tinggi permukaan titik (helipad atap), bawaan 0."""
    out = {k: p[k] for k in ("x", "z", "r") if k in p}
    y = p.get("y")
    if isinstance(y, (int, float)) and not isinstance(y, bool) and y > 0:
        out["y"] = float(y)
    return out


def config_to_mission(config: dict[str, Any]) -> dict[str, Any]:
    """Ubah `config` dunia simulator menjadi misi perencana.

    Skenario dikenali dari isi `config["mission"]`:
      - ada `field`  -> spray   (field {min,max,cell}, noSpray [...], dose {lo,hi,flow,capacity})
      - ada `pickup` -> delivery (pickup {x,z,r}, drop {x,z,r}, noFly [...], payload_kg)
    Skenario lain (inspeksi, dll.) belum didukung planner B.
    """
    if not isinstance(config, dict) or not isinstance(config.get("mission"), dict):
        raise AdapterError("bad_config", "config harus berisi objek 'mission'")
    mission = config["mission"]
    constraints: dict[str, Any] = {}
    battery = config.get("battery")
    if isinstance(battery, dict):
        for key in _BATTERY_KEYS:
            if key in battery:
                constraints[key] = battery[key]
    if "drainMul" in config:
        constraints["drain_mul"] = config["drainMul"]

    if "field" in mission:
        field = mission["field"]
        dose = mission.get("dose") or {}
        if "cell" in field:
            constraints["cell"] = field["cell"]
        for src, dst in (("lo", "dose_lo"), ("hi", "dose_hi"), ("flow", "flow"),
                         ("capacity", "tank_capacity")):
            if src in dose:
                constraints[dst] = dose[src]
        # R10: mendarat di H = jeda isi air dan ganti baterai (< 60 %), bukan isi penuh seketika
        constraints["pad_service"] = dict(PAD_SERVICE)
        zones = {"no_spray": [dict(z) for z in mission.get("noSpray", [])],
                 "no_fly": [dict(z) for z in mission.get("noFly", [])]}
        return {"scenario": "spray", "area": {"min": field["min"], "max": field["max"]},
                "constraints": constraints, "zones": zones}

    parcels = mission.get("parcels")
    if isinstance(parcels, list) and parcels:
        # Paket hasil undian run (src/parcelpick.js): diterbangkan BERURUTAN satu per satu
        # (satu capit, simulator menolak paket lain), dan baterai tidak diisi ulang di H.
        nodes = []
        for k, p in enumerate(parcels):
            if not isinstance(p, dict) or not isinstance(p.get("pickup"), dict) \
                    or not isinstance(p.get("drop"), dict):
                raise AdapterError("bad_config", f"parcels[{k}] harus berisi pickup dan drop")
            node = {"id": p.get("id", k + 1), "pickup": _spot(p["pickup"]),
                    "drop": _spot(p["drop"])}
            if "payload_kg" in mission:
                node["payload_kg"] = mission["payload_kg"]
            nodes.append(node)
        constraints["fixed_order"] = True
        constraints["battery_recharge_at_depot"] = False
        return {"scenario": "delivery", "nodes": nodes, "constraints": constraints,
                "zones": {"no_fly": [dict(z) for z in mission.get("noFly", [])]}}

    if "pickup" in mission and "drop" in mission:
        node: dict[str, Any] = {"id": 1, "pickup": _spot(mission["pickup"]),
                                "drop": _spot(mission["drop"])}
        if "payload_kg" in mission:
            node["payload_kg"] = mission["payload_kg"]
        return {"scenario": "delivery", "nodes": [node], "constraints": constraints,
                "zones": {"no_fly": [dict(z) for z in mission.get("noFly", [])]}}

    raise AdapterError("unsupported_scenario",
                       "misi bukan penyemprotan (field) maupun pengiriman (pickup/drop); "
                       "belum didukung planner B")


# ---------------------------------------------------------------------------
# Plan -> skrip simulator
# ---------------------------------------------------------------------------
def _num(v: float) -> str:
    """Angka ringkas: 2 desimal, tanpa nol di belakang, tanpa '-0'."""
    s = f"{round(float(v), 2):.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _is_spray(w: Waypoint, on: bool) -> bool:
    return w.get("action") == "spray" and (str(w.get("arg", "on")).lower() == "on") == on


def _statements(wps: list[Waypoint], spray_speed: float | None = None,
                transit_speed: float | None = None) -> list[tuple[str, str]]:
    """Waypoint -> daftar (jenis, pernyataan). `refill` tidak menjadi perintah.

    `spray_speed`: bila diisi, `speed(v)` disisipkan sebelum `spray("on")` pertama tiap sortie,
    dan `speed(transit_speed)` setelah `spray("off")` terakhir sortie itu (perjalanan pulang).
    Simulator mereset `speed()` di awal tiap skrip dan sortie tidak pernah dipotong antar skrip,
    jadi batas ini berlaku benar di setiap bagian `scripts`.
    """
    # untuk tiap waypoint: masih adakah spray("on") sesudahnya dalam sortie yang sama?
    more_on = [False] * len(wps)
    later = False
    for i in range(len(wps) - 1, -1, -1):
        more_on[i] = later
        if wps[i].get("action") == "takeoff":
            later = False
        elif _is_spray(wps[i], True):
            later = True
    out: list[tuple[str, str]] = []
    cap: float | None = None                  # speed() yang berlaku (None = bawaan simulator)
    for i, w in enumerate(wps):
        act = w.get("action", "goto")
        x, y, z = _num(w["x"]), _num(w["y"]), _num(w["z"])
        if act == "takeoff":
            cap = None
            out.append(("takeoff", f"takeoff({y});"))
        elif act == "land":
            out.append(("land", "land();"))
        elif act == "refill":
            continue                          # otomatis saat mendarat di H
        elif act == "hover":
            out.append(("hover", f"hover({_num(w.get('arg') or 1)});"))
        elif act == "rotate":
            out.append(("rotate", f"rotate({_num(w.get('arg') or 0)});"))
        elif act == "return_home":
            out.append(("return_home", "return_home();"))
        else:
            out.append(("goto", f"goto({x}, {z}, {y});"))
            if act == "spray":
                on = str(w.get("arg", "on")).lower() == "on"
                if on and spray_speed is not None and cap != spray_speed:
                    cap = spray_speed
                    out.append(("speed", f"speed({_num(spray_speed)});"))
                out.append(("spray", f'spray("{"on" if on else "off"}");'))
                if (not on and cap is not None and transit_speed is not None
                        and not more_on[i] and transit_speed != cap):
                    cap = transit_speed
                    out.append(("speed", f"speed({_num(transit_speed)});"))
            elif act == "pickup":
                out.append(("pickup", "pickup();"))
            elif act == "drop":
                out.append(("drop", "drop();"))
    return out


def _sortie_groups(stmts: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Pecah pernyataan menjadi sortie (setiap `takeoff` memulai sortie baru)."""
    groups: list[list[tuple[str, str]]] = []
    for kind, text in stmts:
        if kind == "takeoff" or not groups:
            groups.append([])
        groups[-1].append((kind, text))
    return groups


def split_scripts(stmts: list[tuple[str, str]], limit: int = MAX_STATEMENTS) -> list[list[str]]:
    """Kelompokkan sortie ke dalam skrip berisi <= `limit` pernyataan (sortie tidak dipotong)."""
    scripts: list[list[str]] = []
    for group in _sortie_groups(stmts):
        texts = [t for _, t in group]
        if scripts and len(scripts[-1]) + len(texts) <= limit:
            scripts[-1].extend(texts)
        else:
            scripts.append(texts)
    return scripts or [[]]


def _outside(w: Waypoint, bounds: float | dict[str, float]) -> bool:
    """Titik di luar batas peta: angka = persegi ±bounds, dict = {minX, maxX, minZ, maxZ}."""
    eps = 1e-9
    if isinstance(bounds, dict):
        return not (bounds["minX"] - eps <= w["x"] <= bounds["maxX"] + eps
                    and bounds["minZ"] - eps <= w["z"] <= bounds["maxZ"] + eps)
    return abs(w["x"]) > bounds + eps or abs(w["z"]) > bounds + eps


def _bounds_text(bounds: float | dict[str, float]) -> str:
    if isinstance(bounds, dict):
        return (f"x {_num(bounds['minX'])}..{_num(bounds['maxX'])}, "
                f"z {_num(bounds['minZ'])}..{_num(bounds['maxZ'])} m")
    return f"±{_num(bounds)} m"


def plan_to_script(plan: Plan, bounds: float | dict[str, float] | None = None,
                   spray_speed: float | None = None,
                   transit_speed: float | None = None) -> dict[str, Any]:
    """Ubah `plan` menjadi {script, scripts, statements, warnings}.

    `bounds`: batas peta untuk peringatan; angka (persegi ±bounds, format lama) atau
    {minX, maxX, minZ, maxZ} dari params.limits.bounds gateway.
    `spray_speed`, `transit_speed`: `speed(v)` di sekitar penyemprotan (lihat `_statements`).
    """
    wps = plan.waypoints or [w for r in plan.routes for w in r["waypoints"]]
    stmts = _statements(wps, spray_speed, transit_speed)
    chunks = split_scripts(stmts)
    warnings: list[str] = []

    if len(stmts) > MAX_STATEMENTS:
        sizes = [len(c) for c in chunks]
        warnings.append(
            f"Skrip penuh {len(stmts)} pernyataan, melebihi batas {MAX_STATEMENTS}. Dibagi menjadi "
            f"{len(chunks)} skrip ({sizes}) di 'scripts'; jalankan berurutan.")
        for i, c in enumerate(chunks):
            if len(c) > MAX_STATEMENTS:
                warnings.append(f"Skrip ke-{i + 1} ({len(c)} pernyataan) satu sortie "
                                "dan tidak bisa dipecah lagi.")
    if bounds is not None:
        outside = sum(1 for w in wps if _outside(w, bounds))
        if outside:
            warnings.append(f"{outside} titik berada di luar batas peta ({_bounds_text(bounds)}); "
                            "goto bisa ditolak simulator.")
    m = plan.metrics
    if m:
        for key, n in (m.get("violations") or {}).items():
            if n:
                warnings.append(f"Pelanggaran '{key}': {n}.")
        if m.get("coverage") is not None and m["coverage"] < 100:
            warnings.append(f"Cakupan {m['coverage']:.1f}% (< 100%).")
        if m.get("dose_ok") is not None and m["dose_ok"] < 100:
            warnings.append(f"Dosis benar {m['dose_ok']:.1f}% sel.")
    return {"script": "\n".join(t for _, t in stmts),
            "scripts": ["\n".join(c) for c in chunks], "statements": len(stmts),
            "warnings": warnings}


# ---------------------------------------------------------------------------
# Validasi & pembacaan skrip (dipakai uji; mencerminkan aturan DSL simulator)
# ---------------------------------------------------------------------------
_NUM = r"-?\d+(?:\.\d+)?"
_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("takeoff", re.compile(rf"^takeoff\(({_NUM})\);$")),
    ("land", re.compile(r"^land\(\);$")),
    ("hover", re.compile(rf"^hover\(({_NUM})\);$")),
    ("rotate", re.compile(rf"^rotate\(({_NUM})\);$")),
    ("goto", re.compile(rf"^goto\(({_NUM}), ({_NUM})(?:, ({_NUM}))?\);$")),
    ("spray", re.compile(r'^spray\("(on|off)"\);$')),
    ("pickup", re.compile(r"^pickup\(\);$")),
    ("drop", re.compile(r"^drop\(\);$")),
    ("return_home", re.compile(r"^return_home\(\);$")),
    ("speed", re.compile(rf"^speed\(({_NUM})\);$")),
]


def parse_script(script: str) -> list[tuple[str, tuple[Any, ...]]]:
    """Baca skrip menjadi [(perintah, argumen)]. Lempar AdapterError bila melanggar aturan DSL."""
    lines = [ln.strip() for ln in script.splitlines() if ln.strip()]
    if len(lines) > MAX_STATEMENTS:
        raise AdapterError("bad_script", f"{len(lines)} pernyataan > {MAX_STATEMENTS}")
    out: list[tuple[str, tuple[Any, ...]]] = []
    for ln in lines:
        for name, rx in _RULES:
            mt = rx.match(ln)
            if mt:
                args = tuple(float(g) if g not in (None, "on", "off") else g for g in mt.groups())
                _check_range(name, args, ln)
                out.append((name, args))
                break
        else:
            raise AdapterError("bad_script", f"pernyataan tidak dikenal: {ln!r}")
    return out


def _check_range(name: str, args: tuple[Any, ...], line: str) -> None:
    if name == "takeoff" and not 1 <= args[0] <= 50:
        raise AdapterError("bad_script", f"takeoff di luar 1-50 m: {line}")
    if name == "hover" and not 0.5 <= args[0] <= 60:
        raise AdapterError("bad_script", f"hover di luar 0,5-60 s: {line}")
    if name == "rotate" and not -720 <= args[0] <= 720:
        raise AdapterError("bad_script", f"rotate di luar -720..720 derajat: {line}")
    if name == "speed" and not 0.5 <= args[0] <= 8:
        raise AdapterError("bad_script", f"speed di luar 0,5-8 m/s: {line}")
    if name == "goto" and args[2] is not None and not 0 <= args[2] <= 50:
        raise AdapterError("bad_script", f"goto: y di luar 0-50 m: {line}")


# ---------------------------------------------------------------------------
# jalur utama
# ---------------------------------------------------------------------------
def solve_mission(mission: dict[str, Any], method: str | None = None,
                  options: dict[str, Any] | None = None,
                  postprocess: Callable[[Plan], Plan] | None = None) -> Plan:
    """Validasi misi perencana, buat perencana sesuai scenario, kembalikan Plan dengan metrik.

    `postprocess`: ubahan jalur sesudah perencanaan (mis. lompatan rintangan); metrik dihitung
    ulang untuk jalur hasilnya.
    """
    config: dict[str, Any] = dict(options or {})
    if method:
        config["method"] = method
    try:
        planner, problem = PlannerFactory.from_mission(mission, config)
    except ProblemError as exc:
        raise AdapterError("bad_problem", str(exc)) from exc
    except ValueError as exc:
        raise AdapterError("bad_problem", str(exc)) from exc
    try:
        plan = planner.solve(problem)
        if postprocess is not None:
            runtime = plan.metrics.get("runtime_s")
            plan = postprocess(plan)
            plan.metrics = planner.evaluate(problem, plan)
            plan.metrics["runtime_s"] = runtime
        return plan
    except ProblemError as exc:
        raise AdapterError("bad_problem", str(exc)) from exc
    except ValueError as exc:                    # mis. nama method tidak dikenal
        raise AdapterError("bad_request", str(exc)) from exc


def plan_response(body: dict[str, Any]) -> dict[str, Any]:
    """Proses isi permintaan `POST /api/v1/plan` dan hasilkan jawaban JSON.

    Isi permintaan: salah satu dari
      {"config": <config dunia simulator>}  atau  {"mission": <misi perencana>}
    ditambah opsional {"method": "...", "options": {...}}.
    """
    if not isinstance(body, dict):
        raise AdapterError("bad_request", "isi permintaan harus objek JSON")
    bounds: float | None = None
    if "config" in body:
        mission = config_to_mission(body["config"])
        b = body["config"].get("bounds")
        bounds = float(b) if isinstance(b, (int, float)) and not isinstance(b, bool) else None
    elif "mission" in body:
        mission = body["mission"]
    else:
        raise AdapterError("bad_request", "isi permintaan harus punya 'config' atau 'mission'")
    options = body.get("options")
    if options is not None and not isinstance(options, dict):
        raise AdapterError("bad_request", "'options' harus objek")
    method = body.get("method")
    if method is not None and not isinstance(method, str):
        raise AdapterError("bad_request", "'method' harus teks")
    plan = solve_mission(mission, method, options)
    out = plan_to_script(plan, bounds)
    out.update({"api_version": API_VERSION, "scenario": mission.get("scenario"),
                "method": plan.metadata.get("method"), "metrics": plan.metrics,
                "plan": plan.to_dict()["routes"]})
    return _clean(out)


def _clean(obj: Any) -> Any:
    """Ganti nilai tak terhingga/NaN (tidak sah di JSON) dengan None."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj
