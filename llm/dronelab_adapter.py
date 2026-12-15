"""Adapter layanan AI untuk simulator DroneLab3D (repo github.com/facchrizhaaripandra/DroneLab).

Di repo itu simulator tidak memanggil AI langsung. Alurnya:
simulator -> gateway backend (port 8000) -> layanan AI "Peran C" di DETECTOR_URL (bawaan port 8002).
Server ini (main.py) dijalankan di port 8002 dan menyediakan jalur yang diminta gateway:

- GET  /health  -> 200 bila Ollama dan modelnya siap, 503 bila tidak (HUD: "Server AI terhubung"/"AI offline")
- POST /command -> {"text", "context": {"pose", "battery", "mission_id", "variant"?}}
                -> {"script", "source": "llm", "warnings", "status", ...}
- POST /detect  -> {"frame_id", "image_b64", "camera_pose"} -> {"frame_id", "detections", "model"}
  (world_pos dari camera_pose dengan anggapan tanah datar, persepsi/posisi.py)

/command memakai alur yang sama dengan /api/ai/navigate:
Ollama -> MissionIntent -> normalisasi -> pengaman teks -> validator -> planner.compile_route,
lalu waypoint diterjemahkan ke bahasa skrip editor simulator (src/dsl.js):
takeoff(alt), goto(x, z, alt), rotate(deg), look(pitch), hover(s), photo(), land(), return_home(),
spray("on"|"off"), pickup(), drop().

Bahasa skrip itu tidak punya komentar, jadi alasan penolakan dan pertanyaan klarifikasi dikirim lewat
"warnings" dengan "script" kosong. Editor lalu menampilkannya di log tanpa menjalankan apa pun.

Daftar objek diambil dari context.world yang ditambahkan gateway: dunia yang sedang diterbangkan,
termasuk petak M3 dan paket M4 yang diacak tiap run. Tanpa context.world dipakai berkas
backend/worlds/<misi>__<varian>.json. Posisi korban (M1) dan cacat (M5) adalah kunci jawaban
penilaian, jadi sengaja tidak dimasukkan ke daftar objek AI maupun ke log.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import route_planner as planner
import tanya_deteksi
from persepsi.posisi import world_pos
from navigator import (
    OllamaUnavailable,
    call_ollama,
    check_ollama,
    command_violations,
    match_scene_objects,
    normalize_intent,
    vague_reference,
    validate_intent,
)
from navigator import _DEICTIC, _LAND_HERE, _LAND_WORD, _RETURN_WORDS
from route_planner import PlanningError, Scene, SceneLimits, SceneObject, Vec3, compile_route

router = APIRouter(tags=["DroneLab3D (gateway Peran C)"])

def _default_worlds() -> Path:
    """Folder data dunia simulator di repo ini: ../backend/worlds (relatif terhadap llm/)."""
    return Path(__file__).resolve().parent.parent / "backend" / "worlds"


WORLDS_DIR = Path(os.getenv("DRONELAB_WORLDS") or _default_worlds())
DEFAULT_VARIANT = os.getenv("DRONELAB_VARIANT", "").strip()  # mis. "gedung-acak"; kosong = varian pertama

MAX_STATEMENTS = 60      # batas src/dsl.js
ALT_MAX_DSL = 50.0       # takeoff 1..50, goto alt 0..50
TALL_ZONE_M = 50.0       # zona larangan dianggap kotak setinggi batas terbang
MIN_TURN_DEG = 3.0       # rotate lebih kecil dari ini dilewati
CARRY_ALT_M = 35.0       # ketinggian jelajah M4: di atas gedung tertinggi kota (30 m)

_hooks: dict[str, Callable] = {}
log = logging.getLogger("dronelab_adapter")
_sweep_lock = threading.Lock()


CONTRACT_VERSION = "0.3.0"  # kontrak antarperan yang diikuti layanan ini (backend/contracts/contract-v0.3.md)
GATEWAY_PATHS = {"/health", "/command", "/detect", "/decide"}


def configure(*, run_yolo: Optional[Callable], decode_image: Optional[Callable], write_log: Callable,
              yolo_status: Optional[Callable] = None, yolo_unavailable: type = RuntimeError,
              model_name: str = "yolo", classify_kind: Optional[Callable] = None,
              kind_model: Optional[str] = None):
    """Dipanggil dari main.py agar adapter memakai model YOLO dan logger yang sama.

    model_name = nama berkas bobot, dikirim di field "model" jawaban /detect.
    classify_kind(frame, box) -> ("retak" | "karat", keyakinan): jenis cacat (kontrak v0.3 bagian 4,
    persepsi/jenis.py). None bila bobotnya tidak ada; /detect lalu menjawab tanpa kind.
    """
    _hooks.update(run_yolo=run_yolo, decode_image=decode_image, write_log=write_log,
                  yolo_status=yolo_status, yolo_unavailable=yolo_unavailable, model_name=model_name,
                  classify_kind=classify_kind, kind_model=kind_model)


def api_error(status: int, code: str, message: str) -> JSONResponse:
    """Galat untuk gateway: {"error": {"code", "message"}} (kontrak, format galat)."""
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


# --- Model request dari gateway ---
class CommandBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    text: str = Field(min_length=1, max_length=2000)
    context: dict = Field(default_factory=dict)


class DetectBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    frame_id: str = "f_0"
    image_b64: str
    camera_pose: Optional[dict] = None


# --- Dunia -> Scene ---
@lru_cache(maxsize=1)
def _missions() -> dict[str, list[str]]:
    path = WORLDS_DIR / "missions.json"
    if not path.exists():
        return {}
    return {m["id"]: m.get("variants", []) for m in json.loads(path.read_text(encoding="utf-8"))}


def world_path(mission_id: str, variant: Optional[str]) -> Optional[Path]:
    variants = _missions().get(mission_id, [])
    for v in [variant, DEFAULT_VARIANT, *variants]:
        if v and (WORLDS_DIR / f"{mission_id}__{v}.json").exists():
            return WORLDS_DIR / f"{mission_id}__{v}.json"
    return None


FLAT_TYPES = {"pad", "field", "area", "zone", "pool", "lake"}  # boleh dilintasi drone


def _box(oid, typ, label, x, z, w, d, h, y0=0.0, aliases=(), group=None) -> SceneObject:
    return SceneObject(id=oid, type=typ, label=label, aliases=list(aliases), group=group,
                       solid=typ not in FLAT_TYPES,
                       position=Vec3(x=x, y=y0 + h / 2, z=z), size=Vec3(x=w, y=h, z=d))


def _rect(oid, typ, label, mn, mx, h, y0=0.0, aliases=(), group=None) -> SceneObject:
    return _box(oid, typ, label, (mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2,
                abs(mx[0] - mn[0]), abs(mx[1] - mn[1]), h, y0, aliases, group)


def scene_from_world(world: dict, pose: Optional[list] = None) -> Scene:
    """Bangun Scene dari file dunia. Objek misi diberi nama yang bisa disebut pengguna."""
    cfg = world.get("config", {})
    mission = cfg.get("mission", {})
    mid = world.get("mission_id", "")
    objs: list[SceneObject] = []

    # Penghalang umum (varian "-acak"). Varian realistis (scene Blender) tidak mencantumkannya.
    for i, b in enumerate(cfg.get("buildings", []), 1):
        objs.append(_box(f"GEDUNG_{i:02d}", "building", f"gedung {i}", b["x"], b["z"], b["w"], b["d"], b["h"]))
    for i, b in enumerate(cfg.get("obstacles", []), 1):
        objs.append(_box(f"RINTANGAN_{i:02d}", "obstacle", f"rintangan {i}", b["x"], b["z"], b["w"], b["d"], b["h"]))
    for i, b in enumerate(cfg.get("trees", []), 1):
        objs.append(_box(f"POHON_{i:02d}", "tree", f"pohon {i}", b["x"], b["z"], b["w"], b["d"], b["h"]))
    for i, b in enumerate(cfg.get("solids", []), 1):
        objs.append(_box(f"PADAT_{i:02d}", "obstacle", f"bangunan padat {i}", b["x"], b["z"], b["w"], b["d"],
                         b["h"], b.get("y0", 0.0)))

    if mid == "m5_inspeksi" and mission.get("structure"):
        s = mission["structure"]
        jembatan = mission.get("variant", "").startswith("jembatan")
        objs.append(_box("STRUKTUR", "bridge" if jembatan else "building",
                         "jembatan" if jembatan else "menara",
                         s["x"], s["z"], s["w"], s["d"], s["y1"] - s["y0"], s["y0"],
                         aliases=["dek", "dek jembatan", "struktur"] if jembatan
                         else ["gedung bertingkat", "struktur", "bangunan bertingkat"]))
    elif mid == "m4_delivery":
        if mission.get("pickup"):
            p = mission["pickup"]
            objs.append(_box("DEPO", "pad", "depo", p["x"], p["z"], 2 * p["r"], 2 * p["r"], 0.2,
                             p.get("y", 0.0), aliases=["titik ambil", "tempat ambil paket"]))
        if mission.get("drop"):
            p = mission["drop"]
            objs.append(_box("KLINIK", "pad", "klinik", p["x"], p["z"], 2 * p["r"], 2 * p["r"], 0.2,
                             p.get("y", 0.0), aliases=["titik antar", "tujuan paket"]))
        for i, z in enumerate(mission.get("noFly", []), 1):
            objs.append(_rect(f"ZONA_TERLARANG_{i}", "no_fly", f"zona terlarang {i}", z["min"], z["max"],
                              TALL_ZONE_M, group="zona terlarang"))
    elif mid == "m3_agri":
        if mission.get("field"):
            f = mission["field"]
            objs.append(_rect("SAWAH", "field", "petak sawah", f["min"], f["max"], f.get("y", 0.8),
                              aliases=["sawah", "petak padi", "lahan", "ladang"]))
        for i, z in enumerate(mission.get("noSpray", []), 1):
            label = "gubuk" if z.get("kind") == "house" else f"zona larangan semprot {i}"
            # Zona larangan semprot dianggap datar: tabrakan dengan bangunannya diperiksa lewat collider scene 3D.
            objs.append(_rect(f"LARANGAN_SEMPROT_{i}", "zone", label, z["min"], z["max"], 0.5,
                              aliases=["rumah", "gubuk petani"] if z.get("kind") == "house" else []))
    elif mid == "m2_foto":
        for lm in mission.get("landmarks", []):
            w = lm.get("w", 2 * lm.get("hx", lm.get("r", 5)))
            d = lm.get("d", w)
            h = lm.get("h", 2 * lm.get("hy", 5))
            y0 = max(0.0, lm.get("y", 0.0) - h / 2) if lm.get("kind") in ("box", "roof") else 0.0
            objs.append(_box(lm["id"].upper(), lm.get("kind", "landmark"), lm.get("name", lm["id"]).lower(),
                             lm["x"], lm["z"], w, d, max(h, 0.5), y0, aliases=[lm["id"]]))
    elif mid == "m1_sar":
        if mission.get("area"):
            a = mission["area"]
            objs.append(_rect("AREA_PENCARIAN", "area", "area pencarian", a["min"], a["max"], 0.2,
                              aliases=["area", "zona pencarian", "lokasi korban"]))
        if isinstance(mission.get("safe"), dict) and "x" in mission["safe"]:
            s = mission["safe"]
            objs.append(_box("TITIK_AMAN", "pad", "titik aman", s["x"], s["z"], 2 * s["r"], 2 * s["r"], 0.2,
                             aliases=["titik kumpul", "zona aman"]))
        for i, f in enumerate(mission.get("fires", []), 1):
            if isinstance(f, dict) and "x" in f:
                r = f.get("r", 4)
                objs.append(_box(f"API_{i}", "fire", f"api {i}", f["x"], f["z"], 2 * r, 2 * r, 15.0,
                                 group="api"))

    bounds = float(cfg.get("bounds", 100))
    lim = world.get("limits") or {}
    if cfg.get("scene") and lim:  # scene Blender: simulator memakai batas peta dari limits (src/realworld.js)
        bounds = float(math.ceil(max(abs(float(v)) for v in lim.values())))
    home = Vec3(x=float(pose[0]), y=0.0, z=float(pose[2])) if pose and len(pose) >= 3 else Vec3()
    return Scene(scene_id=f"{mid}__{world.get('variant', '')}", home=home, objects=objs,
                 limits=SceneLimits(xz_limit=bounds, alt_min=5.0, alt_max=ALT_MAX_DSL))


SCENES_DIR = Path(os.getenv("DRONELAB_SCENES", WORLDS_DIR.parent.parent / "public" / "scenes"))
COLLIDER_MIN_H = 0.3   # sama dengan sceneColliders(list, 0.3) di simulator; atap tipis (mis. gubuk) tetap dihitung
COLLIDER_MIN_TOP = 3.0  # drone terbang minimal 5 m; puncak di bawah 3 m tidak mungkin tertabrak di udara
SCENE3D_PREFIX = "_S3D_"


@lru_cache(maxsize=4)
def scene_colliders(scene_id: str) -> tuple[SceneObject, ...]:
    """Kotak tabrakan scene Blender (public/scenes/<id>/scene.json), sudah dalam koordinat simulator.

    Dipakai hanya untuk memeriksa jalur, tidak masuk daftar objek LLM (jumlahnya ribuan).
    """
    path = SCENES_DIR / scene_id / "scene.json"
    if not scene_id or not path.exists():
        return ()
    meta = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for i, c in enumerate(meta.get("colliders", [])):
        x0, y0, z0, x1, y1, z1 = c
        if y1 - y0 < COLLIDER_MIN_H or y1 < COLLIDER_MIN_TOP:
            continue
        out.append(SceneObject(id=f"{SCENE3D_PREFIX}{i}", type="scene3d", label="bangunan scene 3D",
                               position=Vec3(x=(x0 + x1) / 2, y=(y0 + y1) / 2, z=(z0 + z1) / 2),
                               size=Vec3(x=max(x1 - x0, 0.1), y=y1 - y0, z=max(z1 - z0, 0.1))))
    return tuple(out)


def planning_scene(scene: Scene, world: Optional[dict], land_at: Optional[str] = None) -> Scene:
    """Scene untuk planner: objek misi + kotak tabrakan scene 3D (bila varian realistis)."""
    sid = (world or {}).get("config", {}).get("scene")
    extra = list(scene_colliders(sid)) if sid else []
    land = scene.get(land_at) if land_at else None
    if land is not None:  # collider gedung tujuan mendarat tidak boleh menghalangi pendaratan di atapnya
        lo, hi = land.bounds(pad=planner.CLEARANCE_M)
        extra = [o for o in extra if not (lo.x <= o.position.x <= hi.x and lo.z <= o.position.z <= hi.z)]
    if not extra:
        return scene
    return scene.model_copy(update={"objects": [*scene.objects, *extra]})


def _clean_msg(msg: str) -> str:
    return re.sub(rf"{SCENE3D_PREFIX}\d+", "bangunan di scene 3D", msg)


class UnknownWorld(Exception):
    pass


def pose_of(context: dict) -> tuple[Optional[list], float]:
    """(pos [x, y, z] atau None, yaw derajat) dari context.pose {pos, yaw}; bentuk lain dianggap tidak ada."""
    pose = context.get("pose")
    if not isinstance(pose, dict):
        return None, 0.0
    try:
        pos = [float(v) for v in pose.get("pos")]
        pos = pos if len(pos) >= 3 else None
    except (TypeError, ValueError):
        pos = None
    try:
        yaw = float(pose.get("yaw") or 0.0)
    except (TypeError, ValueError):
        yaw = 0.0
    return pos, yaw


def load_scene(context: dict) -> tuple[Scene, Optional[dict], list[str]]:
    """(scene, dunia, catatan). Urutan sumber dunia: context.world, lalu berkas misi + varian."""
    pose, _ = pose_of(context)
    mission_id = str(context.get("mission_id", ""))
    sent = context.get("world")
    if isinstance(sent, dict) and isinstance(sent.get("config"), dict):
        world = {**sent, "mission_id": sent.get("mission_id") or mission_id}
        return scene_from_world(world, pose), world, []

    variants = _missions().get(mission_id, [])
    variant = context.get("variant")
    if variants and variant and not (WORLDS_DIR / f"{mission_id}__{variant}.json").exists():
        raise UnknownWorld(f"Dunia '{mission_id}' varian '{variant}' tidak ada. "
                           f"Varian tersedia: {', '.join(variants)}.")
    path = world_path(mission_id, variant)
    if path is None:  # freeroam atau misi tanpa file dunia
        home = Vec3(x=float(pose[0]), y=0.0, z=float(pose[2])) if pose and len(pose) >= 3 else Vec3()
        return Scene(scene_id=mission_id or "freeroam", home=home, objects=[],
                     limits=SceneLimits(xz_limit=100.0, alt_min=5.0, alt_max=ALT_MAX_DSL)), None, []
    world = json.loads(path.read_text(encoding="utf-8"))
    notes = []
    if not variant and len(variants) > 1:
        notes.append(f"Varian tidak dikirim, jadi dipakai dunia '{world.get('variant')}'.")
    return scene_from_world(world, pose), world, notes


# --- Waypoint -> skrip DSL ---
class ScriptError(Exception):
    pass


def _f(v: float) -> str:
    s = f"{v:.1f}"
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


def _wrap180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _heading(dx: float, dz: float) -> float:
    """Yaw simulator: 0 menghadap -Z, positif searah jarum jam dilihat dari atas."""
    return math.degrees(math.atan2(dx, -dz))


def route_to_script(route, *, yaw0: float = 0.0, home_return: bool = False) -> list[str]:
    """Terjemahkan waypoint planner ke perintah DSL.

    Saat goto lebih jauh dari 3 m simulator menghadapkan drone ke arah gerak, lalu arah itu dipertahankan.
    Karena itu arah hadap dilacak di sini dan rotate() ditambahkan sebelum foto agar kamera menghadap objek.
    """
    wps = route.waypoints
    out: list[str] = []
    yaw = yaw0
    pitch_now: Optional[float] = None
    pos = (wps[0].x, wps[0].z)
    alt = wps[1].y if len(wps) > 1 else 5.0
    out.append(f"takeoff({_f(alt)});")
    for w in wps[2:]:
        acts = set(w.actions)
        if "land" in acts and home_return:
            break
        if "return" in acts and home_return:
            break
        if "land" in acts:
            if math.dist(pos, (w.x, w.z)) > 0.5:
                out.append(f"goto({_f(w.x)}, {_f(w.z)}, {_f(max(w.y, 0.0) + 1.5)});")
            break
        dx, dz = w.x - pos[0], w.z - pos[1]
        if math.hypot(dx, dz) > 3.0:
            yaw = _heading(dx, dz)
        out.append(f"goto({_f(w.x)}, {_f(w.z)}, {_f(w.y)});")
        pos = (w.x, w.z)
        if "capture" in acts or ("aim_camera" in acts and "hover" in acts):
            if w.look_at is not None:
                lx, lz = w.look_at.x - w.x, w.look_at.z - w.z
                if math.hypot(lx, lz) > 0.5:
                    turn = _wrap180(_heading(lx, lz) - yaw)
                    if abs(turn) >= MIN_TURN_DEG:
                        out.append(f"rotate({_f(turn)});")
                        yaw += turn
                pitch = math.degrees(math.atan2(w.look_at.y - w.y, max(math.hypot(lx, lz), 0.1)))
                pitch = round(max(-90.0, min(30.0, pitch)), 1)
                if pitch_now is None or abs(pitch - pitch_now) >= 1.0:
                    out.append(f"look({_f(pitch)});")
                    pitch_now = pitch
        if "hover" in acts:
            out.append("hover(2);")
        if "capture" in acts:
            out.append("photo();")
    out.append("return_home();" if home_return else "land();")
    return out


_LAPS = re.compile(r"\b(\d+|satu|dua|tiga|empat|lima)\s*(?:x|kali|putaran|lap)\b", re.IGNORECASE)
_LAP_NUM = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5}
MAX_LAPS = 10


def orbit_laps(text: str) -> int:
    """Jumlah putaran orbit yang diminta ("2 kali", "dua putaran"); 1 bila tidak disebut."""
    m = _LAPS.search(text)
    if not m:
        return 1
    w = m.group(1).lower()
    n = int(w) if w.isdigit() else _LAP_NUM[w]
    return max(1, min(n, MAX_LAPS))


def orbit_script(route, laps: int, **kw) -> list[str]:
    """Skrip orbit beberapa putaran: putaran 1 seperti biasa, putaran berikutnya dalam satu repeat(n) { }.

    Putaran ke-2 dan seterusnya identik (mulai dari titik terakhir dengan arah hadap yang sama),
    jadi cukup ditulis sekali di dalam repeat agar tidak melebihi batas 60 perintah editor.
    """
    one = route_to_script(route, **kw)
    wps = route.waypoints
    end = next((i for i in range(2, len(wps)) if {"land", "return"} & set(wps[i].actions)), len(wps))
    loop = wps[2:end]
    if laps <= 1 or len(loop) < 2:
        return one
    with_laps = lambda n: route_to_script(SimpleNamespace(waypoints=wps[:end] + loop * (n - 1) + wps[end:]), **kw)
    two, three = with_laps(2), with_laps(3)
    k = len(two) - len(one)
    for tail in range(1, 4):
        cut = len(one) - tail
        lap = two[cut:cut + k]
        if one[:cut] == two[:cut] and one[cut:] == two[cut + k:] and three == one[:cut] + lap + lap + one[cut:]:
            return one[:cut] + [f"repeat({laps - 1}) {{"] + lap + ["}"] + one[cut:]
    raise ScriptError("Putaran orbit tidak bisa diulang dengan aman. Coba satu putaran saja.")


def _check_script(lines: list[str], scene: Scene) -> None:
    count = _count_statements(lines)
    if count > MAX_STATEMENTS:
        raise ScriptError(
            f"Skrip butuh {count} perintah, melebihi batas editor {MAX_STATEMENTS}. "
            "Persempit area atau pilih pola yang lebih sederhana.")
    lim = scene.limits.xz_limit
    for ln in lines:
        m = re.match(r"goto\((-?[\d.]+), (-?[\d.]+), (-?[\d.]+)\);", ln)
        if m:
            x, z, a = map(float, m.groups())
            if abs(x) > lim or abs(z) > lim or not (0 <= a <= ALT_MAX_DSL):
                raise ScriptError(f"Titik ({_f(x)}, {_f(z)}, {_f(a)}) di luar batas peta ±{_f(lim)} m "
                                  f"atau ketinggian 0–{_f(ALT_MAX_DSL)} m.")


def _compile(intent, scene: Scene):
    """compile_route dengan jarak lajur sweep yang diperlebar bila area terlalu luas untuk 60 perintah."""
    if intent.pattern != "sweep":
        return compile_route(intent, scene)
    depth = max((scene.get(t).size.z for t in intent.target_ids if scene.get(t)), default=0.0)
    per_row = 2 * (2 + (1 if any(s.action == "capture" for s in intent.steps) else 0))
    max_rows = max(1, (MAX_STATEMENTS - 6) // max(per_row, 1) - 1)
    spacing = max(planner.SWEEP_SPACING_M, depth / max_rows)
    with _sweep_lock:
        old = planner.SWEEP_SPACING_M
        planner.SWEEP_SPACING_M = spacing
        try:
            return compile_route(intent, scene)
        finally:
            planner.SWEEP_SPACING_M = old


# --- Misi khusus: antar paket (M4) ---
_ALT_WORDS = re.compile(r"\b(ketinggian|setinggi|tinggi)\b|\d+\s*(m|meter)\b")
_DELIVERY_WORDS = re.compile(r"\b(antar|antarkan|kirim|kirimkan|bawa|ambil paket|paket)\b")
# Kata kerja misi yang memang dikerjakan jalur khusus (M3 semprot, M4 antar), jadi bukan "aksi tidak didukung".
_MISSION_VERBS = re.compile(r"semprot\w*|menyemprot\w*|siram\w*|menyiram\w*|antar|mengantar|bawa|membawa|ambil",
                            re.IGNORECASE)
_STATED_ALT = re.compile(r"\b(?:ketinggian|setinggi|tinggi)\D{0,12}?(\d+(?:[.,]\d+)?)\s*(?:m|meter)\b",
                         re.IGNORECASE)
# "ke <tempat>" sampai penghubung berikutnya; tempat pulang dan arah tidak diperiksa.
_DEST = re.compile(r"\bke\s+(.+?)(?=\s*(?:[,.;]|$)|\s+(?:lalu|dan|kemudian|setelah|sesudah|terus|lewat|"
                   r"melalui|hindari|sambil|untuk|dengan|di)\b)", re.IGNORECASE)
_NOT_A_PLACE = re.compile(r"^(?:h|home|rumah|pangkalan|asal|awal|atas|bawah|udara|titik\s+(?:awal|lepas\s+landas|"
                          r"start)|tempat\s+(?:semula|asal|awal))\b", re.IGNORECASE)


def altitude_problems(text: str, scene: Scene) -> list[str]:
    """Ketinggian yang disebut di luar batas. Jalur aturan tidak lewat validator intent, jadi dicek di sini."""
    lim = scene.limits
    out = []
    for m in _STATED_ALT.finditer(text):
        v = float(m.group(1).replace(",", "."))
        if not lim.alt_min <= v <= lim.alt_max:
            out.append(f"Ditolak: Ketinggian {_f(v)} m di luar batas {_f(lim.alt_min)}–{_f(lim.alt_max)} m.")
    return out


def unknown_destinations(text: str, scene: Scene) -> list[str]:
    """Tempat tujuan ("ke ...") yang tidak cocok dengan objek mana pun di dunia ini."""
    out = []
    for m in _DEST.finditer(text):
        place = m.group(1).strip()
        if not place or _NOT_A_PLACE.match(place) or _DEICTIC.search(place):
            continue
        specific, generic = match_scene_objects(place, scene)
        if not (specific or generic):
            out.append(place)
    return out


def lands_at_drop(text: str, scene: Scene) -> bool:
    """Diminta mendarat di titik antar (klinik) atau di tempat, tanpa diminta pulang sesudahnya."""
    m = _LAND_WORD.search(text)
    if not m or _RETURN_WORDS.search(text[m.end():]):
        return False
    if _LAND_HERE.search(text):
        return True
    specific, generic = match_scene_objects(text[m.end():], scene)
    return bool(specific | generic) and (specific | generic) <= {"KLINIK"}


def land_after_last_drop(script: str) -> str:
    """Potong rute sesudah drop() terakhir lalu mendarat di sana."""
    lines = script.splitlines()
    idx = max((i for i, ln in enumerate(lines) if ln.strip() == "drop();"), default=None)
    return script if idx is None else "\n".join([*lines[: idx + 1], "land();"])


def parcels_of(mission: dict) -> list[tuple[dict, dict]]:
    """Paket run ini berurutan [(ambil, antar)]: mission.parcels (diacak tiap run), atau pickup/drop."""
    out = [(p["pickup"], p["drop"]) for p in mission.get("parcels") or []
           if isinstance(p, dict) and p.get("pickup") and p.get("drop")]
    if not out and mission.get("pickup") and mission.get("drop"):
        out = [(mission["pickup"], mission["drop"])]
    return out


def delivery_script(scene: Scene, parcels: Optional[list[tuple[dict, dict]]] = None) -> list[str]:
    """Rute cadangan C: ambil dan antar tiap paket berurutan sambil menghindari zona terlarang.

    Dipakai bila perencana Peran B tidak terjangkau. Tanpa `parcels` dipakai objek DEPO dan KLINIK.
    """
    if parcels is None:
        depo, klinik = scene.get("DEPO"), scene.get("KLINIK")
        if depo is None or klinik is None:
            raise ScriptError("Titik depo atau klinik tidak ada di dunia misi ini.")
        parcels = [tuple({"x": o.position.x, "z": o.position.z, "y": o.position.y - o.size.y / 2}
                         for o in (depo, klinik))]
    if not parcels:
        raise ScriptError("Titik depo atau klinik tidak ada di dunia misi ini.")
    # (x, z, tinggi permukaan); helipad di atap gedung punya tinggi > 0
    stops = [tuple((float(s["x"]), float(s["z"]), float(s.get("y") or 0.0)) for s in pair) for pair in parcels]
    zones = [o for o in scene.objects if o.type == "no_fly"]
    obstacles = [o for o in scene.objects if o.type in ("building", "obstacle", "tree", "scene3d")]
    # di atas gedung tertinggi (scene Blender tidak mencantumkan gedungnya) dan di atas atap tujuan
    alt = min(ALT_MAX_DSL, max(CARRY_ALT_M, *(s[2] + 5 for pair in stops for s in pair)))

    def blocked(a, b, objs, h):
        wa = planner.Waypoint(x=a[0], y=h, z=a[1])
        wb = planner.Waypoint(x=b[0], y=h, z=b[1])
        return any(planner._segment_hits_box(wa, wb, *o.bounds(pad=planner.CLEARANCE_M)) for o in objs)

    blockers = zones + [o for o in obstacles if o.top + planner.CLEARANCE_M > alt]
    corners: list[tuple[float, float]] = []
    for o in blockers:
        lo, hi = o.bounds(pad=planner.CLEARANCE_M + 2)
        for c in [(lo.x, lo.z), (lo.x, hi.z), (hi.x, lo.z), (hi.x, hi.z)]:
            inside = any(b.bounds(pad=planner.CLEARANCE_M)[0].x < c[0] < b.bounds(pad=planner.CLEARANCE_M)[1].x
                         and b.bounds(pad=planner.CLEARANCE_M)[0].z < c[1] < b.bounds(pad=planner.CLEARANCE_M)[1].z
                         for b in blockers)
            if max(abs(c[0]), abs(c[1])) <= scene.limits.xz_limit and not inside:
                corners.append(c)

    def leg(a, b) -> list[tuple[float, float]]:
        """Jalur terpendek lewat sudut-sudut penghalang (graf visibilitas + Dijkstra), tanpa titik awal."""
        nodes = [a, b, *corners]
        dist = {0: 0.0}
        prev: dict[int, int] = {}
        todo = set(range(len(nodes)))
        while todo:
            u = min((i for i in todo if i in dist), key=lambda i: dist[i], default=None)
            if u is None or u == 1:
                break
            todo.discard(u)
            for v in todo:
                if not blocked(nodes[u], nodes[v], blockers, alt):
                    d = dist[u] + math.dist(nodes[u], nodes[v])
                    if d < dist.get(v, math.inf):
                        dist[v], prev[v] = d, u
        if 1 not in dist:
            raise ScriptError("Jalur ke tujuan terhalang zona terlarang dan tidak ada jalan memutar yang aman.")
        path, i = [], 1
        while i != 0:
            path.append(nodes[i])
            i = prev[i]
        return path[::-1]

    here = (scene.home.x, scene.home.z)
    lines = [f"takeoff({_f(alt)});"]
    for n, (pick, drop) in enumerate(stops):
        last = n == len(stops) - 1
        for spot, act in ((pick, "pickup();"), (drop, "drop();")):
            for x, z in leg(here, spot[:2]):
                lines.append(f"goto({_f(x)}, {_f(z)}, {_f(alt)});")
            lines += [f"goto({_f(spot[0])}, {_f(spot[1])}, {_f(spot[2] + 1.5)});", act]
            # naik lagi sebelum kaki berikutnya; return_home naik sendiri kecuali dari atap
            if act == "pickup();" or not last or spot[2] > 0:
                lines.append(f"goto({_f(spot[0])}, {_f(spot[1])}, {_f(alt)});")
            here = spot[:2]
    lines.append("return_home();")
    return lines


# --- Misi khusus: inspeksi fasad (M5) ---
# Penilai M5: panel terfoto bila jaraknya <= 12 m, pusatnya dalam bingkai dan kamera di depan sisinya;
# cacat dihitung bila difoto dan ditandai dari <= 10 m; waktu dekat struktur sebaiknya 3–8 m dari permukaan.
# Pola: tiap baris panel, drone menyusuri sisi-sisi struktur sejauh INSPECT_STANDOFF_M sambil menghadap dinding,
# berhenti tiap <= INSPECT_STEP_M untuk memotret, dan menandai hanya bila kamera melihat cacat (detect). Posisi
# cacat (kunci jawaban) tidak dipakai; yang dipakai bentuk struktur dan letak panel, sama seperti yang dilihat pemain.
#
# DSL tidak punya perintah arah hadap mutlak, dan goto yang lebih jauh dari 3 m memutar drone ke arah target
# dengan hasil yang bergantung pada luncuran sebelumnya. Karena itu rute ini tidak memakai goto jauh sama sekali:
# arah hadap dilacak sejak lepas landas (0 derajat), hanya diubah rotate() kelipatan 90 derajat, dan perpindahan
# memakai move() pada kerangka badan drone. goto <= 3 m (yang tidak memutar drone) dipakai untuk menambat ulang
# posisi. Angka koreksi diukur di simulator headless (src/headless.js) dan tidak berubah oleh angin.
_INSPECT_WORDS = re.compile(
    r"\b(inspeksi|inspeksikan|periksa|memeriksa|cek|kelilingi|mengelilingi|keliling|susuri|menyusuri|fasad|"
    r"cacat|retak|retakan|kerusakan|karat)\b")
INSPECT_STANDOFF_M = 5.0   # di tengah rentang aman 3–8 m; cacat di tepi bingkai tetap <= 10 m (syarat tanda)
INSPECT_STEP_M = 8.0       # lebar bingkai pada 5 m sekitar 12 m, jadi titik foto tiap 8 m saling tumpang
INSPECT_TAKEOFF_MIN_M = 5.0  # lepas landas paling rendah; baris yang lebih rendah dicapai dengan turun
INSPECT_MIN_Y = 1.5        # baris panel di bawah ini (dek jembatan rendah) difoto dari atas dengan kamera menunduk
INSPECT_KEEPOUT_M = 3.5   # perpindahan antarsisi tidak boleh lebih dekat dari ini ke struktur
INSPECT_CHUNK = 6          # paling banyak sekian titik foto berurutan sebelum posisi ditambat ulang dengan goto
ROTATE_OVERSHOOT_DEG = 0.75  # rotate(+-90/180) berhenti sekitar 0,75 derajat lewat sasaran
MOVE_OVERSHOOT_M = 0.3       # move() 6–30 m berhenti sekitar 0,3 m lewat sasaran (langkah pendek lebih jauh)
FACE_NORMALS = {"N": (0.0, -1.0), "S": (0.0, 1.0), "E": (1.0, 0.0), "W": (-1.0, 0.0)}
FACE_NAMES = {"N": "utara", "S": "selatan", "E": "timur", "W": "barat"}
RING = ["N", "W", "S", "E"]  # menghadap dinding lalu bergeser ke kanan: N -> W -> S -> E -> N (tiap sisi -90 derajat)


def wants_inspection(text: str) -> bool:
    return bool(_INSPECT_WORDS.search(text))


def _face(s: dict, key: str) -> dict:
    """Sisi struktur: titik tengah, normal, arah kanan saat menghadap dinding, panjang, yaw hadap."""
    nx, nz = FACE_NORMALS[key]
    yaw = _heading(-nx, -nz)
    r = math.radians(yaw)
    return {"key": key, "n": (nx, nz), "right": (math.cos(r), math.sin(r)), "yaw": yaw,
            "c": (s["x"] + nx * s["w"] / 2, s["z"] + nz * s["d"] / 2),
            "len": s["w"] if nx == 0 else s["d"]}


def _at(f: dict, along: float, out: float) -> tuple[float, float]:
    return (f["c"][0] + f["right"][0] * along + f["n"][0] * out,
            f["c"][1] + f["right"][1] * along + f["n"][1] * out)


def _rotate_cmd(turn: float) -> Optional[str]:
    turn = _wrap180(turn)
    if abs(turn) < 1.0:
        return None
    if abs(abs(turn) - 180.0) < 1.0:
        turn = 180.0
    return f"rotate({_f(turn - math.copysign(ROTATE_OVERSHOOT_DEG, turn))});"


def _move_cmd(direction: str, dist: float) -> Optional[str]:
    if dist < 0.5:
        return None
    return f"move({direction}, {_f(max(0.5, dist - MOVE_OVERSHOOT_M))});"


def _body(yaw: float, dx: float, dz: float) -> tuple[float, float]:
    """Perpindahan dunia (dx, dz) dalam kerangka badan drone: (maju, kanan)."""
    r = math.radians(yaw)
    return dx * math.sin(r) - dz * math.cos(r), dx * math.cos(r) + dz * math.sin(r)


def inspection_script(scene: Scene, world: dict, standoff: float = INSPECT_STANDOFF_M) -> tuple[list[str], dict]:
    """Skrip inspeksi fasad dan ringkasannya. ScriptError bila tidak ada jalur yang aman."""
    mission = world["config"]["mission"]
    s = mission["structure"]
    faces = [k for k in RING if any(p.get("face") == k for p in mission.get("panels", []))] or list(RING)
    rows = sorted({float(p["y"]) for p in mission.get("panels", [])}) or [(s["y0"] + s["y1"]) / 2]
    fly_y = [max(y, INSPECT_MIN_Y) for y in rows]
    pitches = {round(math.degrees(math.atan2(r - y, standoff)), 1) for r, y in zip(rows, fly_y)}
    if len(pitches) > 1:
        raise ScriptError("Sudut kamera tiap baris panel berbeda, jadi pola inspeksi tidak bisa disusun.")
    plan = planning_scene(scene, world)
    lo_s = Vec3(x=s["x"] - s["w"] / 2 - INSPECT_KEEPOUT_M, y=s["y0"] - INSPECT_KEEPOUT_M,
                z=s["z"] - s["d"] / 2 - INSPECT_KEEPOUT_M)
    hi_s = Vec3(x=s["x"] + s["w"] / 2 + INSPECT_KEEPOUT_M, y=s["y1"] + INSPECT_KEEPOUT_M,
                z=s["z"] + s["d"] / 2 + INSPECT_KEEPOUT_M)

    def clear(a, b, y0, y1=None):
        """Bebas tabrakan dan tidak lebih dekat dari INSPECT_KEEPOUT_M ke struktur (lintasan sisi di 5 m tetap boleh)."""
        y1 = y0 if y1 is None else y1
        wa, wb = planner.Waypoint(x=a[0], y=y0, z=a[1]), planner.Waypoint(x=b[0], y=y1, z=b[1])
        return _clear((*a, y0), (*b, y1), plan) and not planner._segment_hits_box(wa, wb, lo_s, hi_s)

    info = {}
    for k in faces:
        f = _face(s, k)
        n = max(1, math.ceil(f["len"] / INSPECT_STEP_M))
        step = f["len"] / n
        f.update(stops=n, step=step, first=_at(f, -f["len"] / 2 + step / 2, standoff),
                 last=_at(f, f["len"] / 2 + step / 2, standoff))
        info[k] = f
    # Sisi yang lintasan sejajarnya terhalang (mis. kepala jembatan di ujung) dilewati.
    used = [k for k in faces if all(clear(info[k]["first"], info[k]["last"], y) for y in fly_y)]
    if not used:
        raise ScriptError(f"Semua sisi struktur terhalang pada jarak {_f(standoff)} m dari dinding.")
    skipped = [k for k in faces if k not in used]
    home = (scene.home.x, scene.home.z)
    start = min(used, key=lambda k: math.dist(home, info[k]["first"]))
    order = used[used.index(start):] + used[:used.index(start)]
    top = max(s["y1"], max((o.top for o in plan.objects if o.solid), default=0.0))

    def plan_legs(p, q, yaw):
        """Dua kaki move() pada kerangka badan, dua urutan: [(titik tengah, kaki 1, kaki 2)]."""
        fwd, right = _body(yaw, q[0] - p[0], q[1] - p[1])
        r = math.radians(yaw)
        kanan = ("kanan", "kiri", right)
        maju = ("maju", "mundur", fwd)
        return [((p[0] + math.cos(r) * right, p[1] + math.sin(r) * right), kanan, maju),
                ((p[0] + math.sin(r) * fwd, p[1] - math.cos(r) * fwd), maju, kanan)]

    def mv(leg):
        a, b, d = leg
        return _move_cmd(a if d >= 0 else b, abs(d))

    def travel(p, q, y, yaw, absolute):
        """Lines dari p ke q di ketinggian y dengan arah hadap tetap, lewat atas bila perlu. Tambat ulang di q."""
        anchor = f"goto({_f(q[0])}, {_f(q[1])}, {_f(y)});" if absolute else f"goto({_f(q[0])}, {_f(q[1])});"
        options = plan_legs(p, q, yaw)
        for mid, l1, l2 in options:
            if clear(p, mid, y) and clear(mid, q, y):
                return [mv(l1), mv(l2), anchor], 0
        if not absolute:
            return None, 0
        # Lewat atas: naik di p atau di titik tengah, turun di titik tengah atau di q.
        for t in sorted({y + 4.0, y + 8.0, s["y1"] + 4.0, 20.0, 35.0, min(ALT_MAX_DSL, top + 3.0)}):
            if not y < t <= ALT_MAX_DSL:
                continue
            up = _move_cmd("naik", t - y)
            down = _move_cmd("turun", t - y)
            for mid, l1, l2 in options:
                for seq in (
                    [(p, p, y, t, up), (p, mid, t, t, mv(l1)), (mid, q, t, t, mv(l2)), (q, q, t, y, down)],
                    [(p, mid, y, y, mv(l1)), (mid, mid, y, t, up), (mid, q, t, t, mv(l2)), (q, q, t, y, down)],
                    [(p, p, y, t, up), (p, mid, t, t, mv(l1)), (mid, mid, t, y, down), (mid, q, y, y, mv(l2))],
                ):
                    if all(clear(a, b, y0, y1) for a, b, y0, y1, _ in seq):
                        return [cmd for *_, cmd in seq] + [anchor], 1
        raise ScriptError("Perpindahan antarsisi struktur terhalang, bahkan lewat atas.")

    def face_pass(f, y, absolute):
        """Titik foto sepanjang sisi f, mulai di titik pertama sambil menghadap dinding."""
        out, left = [], f["stops"]
        while left > 0:  # per kelompok; kelompok berikutnya ditambat ulang dengan goto <= 3 m
            chunk = min(left, INSPECT_CHUNK)
            out += [f"repeat({chunk}) {{", "hover(0.5);", "photo();", 'if (detect("defect")) {', "mark();", "}",
                    _move_cmd("kanan", f["step"]), "}"]
            left -= chunk
            if left:
                q = _at(f, -f["len"] / 2 + f["step"] / 2 + (f["stops"] - left) * f["step"], standoff)
                out.append(f"goto({_f(q[0])}, {_f(q[1])}, {_f(y)});" if absolute else f"goto({_f(q[0])}, {_f(q[1])});")
        return out

    def turn_to(yaw, target):
        cmd = _rotate_cmd(target - yaw)
        return [cmd, "hover(0.5);"] if cmd else []

    def ring(y, absolute):
        """Satu putaran di ketinggian y, mulai dan (bila relatif) berakhir di titik pertama sisi pertama."""
        out, hops = [], 0
        seq = order + ([order[0]] if not absolute else [])
        for i, k in enumerate(seq):
            f = info[k]
            if i:
                prev = info[seq[i - 1]]
                out += turn_to(prev["yaw"], f["yaw"])
                path, h = travel(prev["last"], f["first"], y, f["yaw"], absolute)
                if path is None:
                    return None
                out += path
                hops += h
            if i < len(order):
                out += face_pass(f, y, absolute)
        return out, hops

    # Masuk: lepas landas (arah hadap 0), hadapkan ke sisi pertama, lalu ke titik foto pertamanya.
    f0, y0 = info[start], fly_y[0]
    t0 = max(y0, INSPECT_TAKEOFF_MIN_M)  # takeoff() rendah (dek jembatan) belum membuat drone dianggap terbang
    lines = [f"takeoff({_f(t0)});", *turn_to(0.0, f0["yaw"])]
    lines += travel(home, f0["first"], t0, f0["yaw"], True)[0]
    if t0 > y0:
        if not clear(f0["first"], f0["first"], t0, y0):
            raise ScriptError("Tidak bisa turun ke baris panel pertama: ada benda di bawah titik foto.")
        lines += [_move_cmd("turun", t0 - y0), f"goto({_f(f0['first'][0])}, {_f(f0['first'][1])}, {_f(y0)});"]
    lines.append(f"look({_f(pitches.pop())});")
    same = None
    if len(fly_y) > 1 and len({round(b - a, 2) for a, b in zip(fly_y, fly_y[1:])}) == 1:
        same = ring(y0, absolute=False)
    hops = 0
    if same is not None and same[0] is not None:  # baris sama: satu putaran dalam repeat, naik di akhir putaran
        lines += [f"repeat({len(fly_y)}) {{", *same[0], _move_cmd("naik", fly_y[1] - fly_y[0]), "}"]
    else:
        for i, y in enumerate(fly_y):
            if i:  # baris berikutnya: kembali ke titik pertama sisi pertama
                lines += turn_to(info[order[-1]]["yaw"], f0["yaw"])
                lines += travel(info[order[-1]]["last"], f0["first"], fly_y[i - 1], f0["yaw"], True)[0]
                lines += [_move_cmd("naik", y - fly_y[i - 1]), f"goto({_f(f0['first'][0])}, {_f(f0['first'][1])}, {_f(y)});"]
            body, h = ring(y, absolute=True)
            lines += body
            hops += h
    lines.append("return_home();")
    stops = sum(info[k]["stops"] for k in order) * len(fly_y)
    return [ln for ln in lines if ln], {"rows": rows, "faces": order, "skipped": skipped, "stops": stops,
                                        "standoff": standoff, "hops": hops}


def inspection_command(text: str, low: str, scene: Scene, world: Optional[dict], done):
    if not (((world or {}).get("config") or {}).get("mission") or {}).get("structure"):
        return done("rejected", [], ["Dunia M5 tanpa data struktur, jadi rute inspeksi tidak bisa disusun."],
                    route_source="inspection")
    bad = altitude_problems(text, scene)
    if bad:
        return done("rejected", [], bad, route_source="inspection")
    errors = []
    for standoff in (INSPECT_STANDOFF_M, 6.0, 4.0, 7.0):
        try:
            lines, info = inspection_script(scene, world, standoff)
            _check_script(lines, scene)
            break
        except ScriptError as e:
            errors.append(str(e))
    else:
        return done("rejected", [], [f"Ditolak: {errors[0]}"], route_source="inspection")
    rows = " dan ".join(f"{_f(y)} m" for y in info["rows"])
    notes = [f"Inspeksi fasad (aturan C, bukan LLM): {len(info['faces'])} sisi, baris panel {rows}, "
             f"{info['stops']} titik foto {_f(info['standoff'])} m dari dinding; tanda dipasang bila kamera melihat cacat."]
    if info["skipped"]:
        names = " dan ".join(FACE_NAMES[k] for k in info["skipped"])
        notes.append(f"Sisi {names} dilewati karena terhalang (mis. kepala jembatan atau pagar); "
                     "panel di sisi itu perlu difoto manual.")
    if info["hops"]:
        notes.append(f"{info['hops']} perpindahan antarsisi lewat atas karena jalur rendahnya terhalang.")
    asked = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:m|meter)\b", low)
    if asked and _ALT_WORDS.search(low):
        notes.append(f"Ketinggian {asked.group(1)} m tidak dipakai: panel ada di ketinggian {rows}, "
                     "jadi drone terbang di baris-baris itu.")
    if _LAND_HERE.search(text) and not _RETURN_WORDS.search(text) and lines and lines[-1] == "return_home();":
        lines = [*lines[:-1], "land();"]
        notes.append("Mendarat di tempat sesudah titik foto terakhir sesuai permintaan, tidak pulang ke H.")
    return done("ok", lines, notes, mode="rule", route_source="inspection")


def _count_statements(lines: list[str]) -> int:
    """Jumlah pernyataan menurut src/dsl.js: repeat dihitung satu, isinya dihitung terpisah, "}" tidak."""
    return sum(1 for ln in lines if ln.strip() and ln.strip() != "}")


# --- Endpoint ---
@router.get("/health")
def gateway_health():
    """200 bila Ollama dan modelnya siap (YOLO tidak wajib: /command tetap jalan tanpanya), 503 bila tidak."""
    o = check_ollama()
    ok = bool(o["reachable"] and o["model_available"])
    status_fn = _hooks.get("yolo_status")
    body = {"status": "ok" if ok else "down", "llm": ok, "model": o["model"],
            "ollama": {k: o[k] for k in ("url", "reachable", "model_available") if k in o},
            "yolo": status_fn() if status_fn else {"loaded": False, "available": False},
            "kind": {"loaded": bool(_hooks.get("classify_kind")), "model": _hooks.get("kind_model")},
            "contract": CONTRACT_VERSION, "worlds": WORLDS_DIR.exists()}
    return body if ok else JSONResponse(body, status_code=503)


def _reply(status: str, script_lines: list[str], warnings: list[str], **extra) -> dict:
    return {"status": status, "script": "\n".join(script_lines), "source": "llm",
            "warnings": warnings, **extra}


# --- Misi penyiraman/pemupukan (M3): AI menafsirkan, rute dari perencana jalur Peran B ---
# Peran C mengenali instruksi semprot, menafsirkan sasaran/ketinggian/kebijakan kembali dengan LLM, memvalidasi,
# lalu meminta rute ke perencana jalur Peran B lewat gateway (POST /api/v1/plan, kontrak v0.2.2) dan memakai
# `scripts` apa adanya. Bila perencana tidak terjangkau, dipakai rute cadangan C (sapuan sederhana).
_SPRAY_WORDS = re.compile(
    r"\b(semprot\w*|menyemprot\w*|penyemprotan|siram\w*|menyiram\w*|penyiraman|pupuk\w*|memupuk\w*|"
    r"pemupukan)\b", re.IGNORECASE)
_AVOID_WORDS = re.compile(r"\b(hindari|menghindari|jangan|kecuali|selain|tanpa|lewati)\b", re.IGNORECASE)
PLAN_URL = os.getenv("PLAN_URL", "http://127.0.0.1:8000/api/v1/plan")  # gateway -> planner Peran B
PLAN_TIMEOUT_S = float(os.getenv("PLAN_TIMEOUT_S", "3"))
SPRAY_ALT_DEFAULT = 5.0      # m; amplop semprot simulator 3-8 m (src/agri.js SPRAY_ENV), batas scene minimal 5 m
SPRAY_ALT_GOOD = (3.0, 8.0)


def _swath(alt: float) -> float:
    return min(max(alt * 0.8, 2.0), 7.0)  # sama dengan swathWidth di src/agri.js


def wants_spray(text: str) -> bool:
    return bool(_SPRAY_WORDS.search(text))


def spray_targets(intent, text: str, scene: Scene) -> tuple[list[str], list[str], list[str]]:
    """(lahan, zona yang dihindari, alasan penolakan) dari intent hasil LLM + normalisasi."""
    fields = [t for t in intent.target_ids if (o := scene.get(t)) is not None and o.type == "field"]
    zones = [t for t in intent.target_ids if (o := scene.get(t)) is not None and o.type == "zone"]
    others = [t for t in intent.target_ids if t not in fields and t not in zones]
    # Lahan harus benar-benar disebut pengguna (nama, alias, atau jenisnya). Bila LLM memilih SAWAH padahal
    # pengguna menyebut "kebun jagung", itu tebakan LLM dan ditolak.
    specific, generic = match_scene_objects(text, scene)
    said = {t for t in (specific | generic) if scene.get(t) and scene.get(t).type == "field"}
    if not said and fields and not others:
        lahan = ", ".join(f"{o.label or o.id} ({o.id})" for o in scene.objects if o.type == "field")
        return [], [], [f"Lahan yang disebut tidak ada di scene. Lahan tersedia: {lahan}."]
    fields = [t for t in fields if t in said] or sorted(said)
    reasons: list[str] = []
    if not fields:
        if zones:
            names = ", ".join((scene.get(z).label or z) for z in zones)
            reasons.append(f"Tidak boleh menyemprot {names}: area itu zona larangan semprot.")
        elif others:
            reasons.append(f"Objek tidak ada di scene atau bukan lahan pertanian: {', '.join(others)}.")
        else:
            reasons.append("Instruksi tidak menyebut lahan yang akan disemprot.")
    elif zones and not _AVOID_WORDS.search(text):
        names = ", ".join((scene.get(z).label or z) for z in zones)
        reasons.append(f"Tidak boleh menyemprot {names}: area itu zona larangan semprot.")
    return fields, [o.id for o in scene.objects if o.type == "zone"], reasons


def plan_goal(intent, fields: list[str], zones: list[str], scene: Scene, alt: float) -> dict:
    """Isi `goal` untuk POST /plan. Bentuk goal per misi belum dibakukan di kontrak v0.2 (pertanyaan 4 untuk B)."""
    def rect(oid):
        lo, hi = scene.get(oid).bounds()
        return {"id": oid, "min": [round(lo.x, 2), round(lo.z, 2)], "max": [round(hi.x, 2), round(hi.z, 2)]}
    return {"type": "spray", "target_ids": fields, "fields": [rect(f) for f in fields],
            "no_spray": [rect(z) for z in zones], "altitude_m": alt,
            "return_policy": intent.return_policy, "land_at": intent.land_at}


def request_plan(mission_id: str, world: dict, goal: dict, text: str,
                 context: Optional[dict] = None) -> tuple[Optional[dict], str]:
    """Minta rute ke perencana Peran B lewat gateway. Mengembalikan (jawaban /plan atau None, keterangan).

    params.run_id (run resmi) atau params.variant memberi tahu gateway dunia dan angin run itu;
    `world` dikirim juga agar planner memakai target yang sama dengan yang diterbangkan.
    """
    ctx = context or {}
    params: dict[str, Any] = {"source": "peran_c", "instruction": text}
    if ctx.get("run_id") is not None:
        params["run_id"] = ctx["run_id"]
    elif ctx.get("variant"):
        params["variant"] = ctx["variant"]
    body = json.dumps({"scenario": mission_id, "world": world, "goal": goal, "params": params}).encode("utf-8")
    req = urllib.request.Request(PLAN_URL, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=PLAN_TIMEOUT_S) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return None, f"perencana jalur menjawab HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return None, f"perencana jalur tidak terjangkau ({type(e).__name__})"
    if not isinstance(data, dict):
        return None, "jawaban perencana jalur tidak dikenali"
    return data, "rute dari perencana jalur Peran B"


def plan_parts(data: dict, return_policy: str) -> Optional[list[str]]:
    """Skrip dari jawaban /plan: `scripts` atau `script` apa adanya; bila hanya ada waypoint, diterjemahkan."""
    parts = [p for p in data.get("scripts") or [] if isinstance(p, str) and p.strip()]
    if not parts and isinstance(data.get("script"), str) and data["script"].strip():
        parts = [data["script"]]
    if not parts and data.get("waypoints"):
        parts = ["\n".join(p) for p in split_parts(plan_waypoints_to_script(data["waypoints"], return_policy))]
    return parts or None


def planner_notes(data: dict, parts: list[str]) -> list[str]:
    out = [f"Planner: {w}" for w in data.get("warnings") or [] if isinstance(w, str)]
    if len(parts) > 1:
        out.append(f"Rute dibagi {len(parts)} bagian (maks. {MAX_STATEMENTS} perintah per bagian); "
                   "bagian 1 dimuat, bagian berikutnya ada di `scripts`.")
    return out


def plan_waypoints_to_script(wps: list[dict], return_policy: str) -> list[str]:
    """Waypoint kontrak v0.2.2 -> skrip editor (dipakai bila planner tidak mengirim skrip).

    "spray" = nosel menyala sepanjang segmen menuju waypoint itu, "fly" = nosel mati. Setelah tiba:
    "pickup" -> pickup(), "drop" -> drop(), "capture" -> photo(), "hover" -> hover(params.s), "land" -> land().
    "takeoff" -> takeoff(y) di tempat. `speed` diteruskan dengan speed(v) saat nilainya berubah.
    """
    lines: list[str] = []
    spraying, airborne, speed_now = False, False, None
    for w in wps:
        act = w.get("action", "fly")
        y = max(0.0, min(ALT_MAX_DSL, float(w["y"])))
        if act == "takeoff":
            lines.append(f"takeoff({_f(max(1.0, y))});")
            airborne = True
            continue
        if not airborne:
            lines.append(f"takeoff({_f(max(1.0, y))});")
            airborne = True
        on = act == "spray"
        if spraying and not on:  # nosel mati dulu, baru kecepatan transit
            lines.append('spray("off");')
            spraying = False
        if w.get("speed") is not None:
            v = round(max(0.5, min(8.0, float(w["speed"]))), 1)
            if v != speed_now:
                lines.append(f"speed({_f(v)});")
                speed_now = v
        if on and not spraying:  # kecepatan semprot dulu, baru nosel menyala
            lines.append('spray("on");')
            spraying = True
        lines.append(f"goto({_f(float(w['x']))}, {_f(float(w['z']))}, {_f(y)});")
        if act in ("pickup", "drop", "land"):
            lines.append(f"{act}();")
            airborne = act != "land"
        elif act == "capture":
            lines.append("photo();")
        elif act == "hover":
            lines.append(f"hover({_f(float((w.get('params') or {}).get('s', 1)))});")
    if spraying:
        lines.append('spray("off");')
    if airborne:
        lines.append("return_home();" if return_policy == "return_home" else "land();")
    return lines


def split_parts(lines: list[str], limit: int = MAX_STATEMENTS) -> list[list[str]]:
    """Pecah skrip tanpa blok menjadi bagian <= limit pernyataan, tidak pernah saat nosel menyala.

    Potongan dipilih sesudah land() bila ada, selain itu titik terakhir yang aman sebelum batas.
    """
    parts: list[list[str]] = []
    start = 0
    while _count_statements(lines[start:]) > limit:
        spraying, safe, landed = False, [], []
        for i in range(start, len(lines)):
            if _count_statements(lines[start:i + 1]) > limit:
                break
            ln = lines[i]
            spraying = True if ln == 'spray("on");' else False if ln == 'spray("off");' else spraying
            if not spraying:
                safe.append(i + 1)
                if ln == "land();":
                    landed.append(i + 1)
        cut = (landed or safe or [start + limit])[-1]
        parts.append(lines[start:cut])
        start = cut
    parts.append(lines[start:])
    return parts


def _clear(a: tuple, b: tuple, plan: Scene) -> bool:
    wa = planner.Waypoint(x=a[0], y=a[2], z=a[1])
    wb = planner.Waypoint(x=b[0], y=b[2], z=b[1])
    for o in plan.objects:
        if o.solid:
            lo, hi = o.bounds(pad=planner.CLEARANCE_M)
            if planner._segment_hits_box(wa, wb, lo, hi):
                return False
    return True


def fallback_spray_script(plan: Scene, fields: list[str], zones: list[str], alt: float,
                          return_policy: str) -> list[str]:
    """Rute sapu sederhana bila perencana Peran B belum tersedia.

    Lajur sejajar sisi terpanjang lahan, jarak lajur 90% lebar semprot. Nosel dimatikan di atas zona larangan
    semprot. Drone naik ke ketinggian transit yang bebas penghalang, baru turun ke ketinggian semprot di atas lahan.
    Kecepatan dan dosis belum dioptimalkan: itu tugas perencana jalur.
    """
    sw = _swath(alt)
    home = (plan.home.x, plan.home.z)
    zone_boxes = []
    for z in zones:
        lo, hi = plan.get(z).bounds(pad=1.0)
        zone_boxes.append((lo.x, hi.x, lo.z - sw / 2, hi.z + sw / 2))
    body: list[str] = []
    entry = None
    for fid in fields:
        lo, hi = plan.get(fid).bounds()
        along_x = (hi.x - lo.x) >= (hi.z - lo.z)
        a0, a1 = (lo.x, hi.x) if along_x else (lo.z, hi.z)
        c0, c1 = (lo.z, hi.z) if along_x else (lo.x, hi.x)
        spacing = sw * 0.9
        for attempt in range(6):
            n = max(1, math.ceil((c1 - c0 - sw) / spacing) + 1)
            cs = [c0 + sw / 2 + i * (c1 - c0 - sw) / max(n - 1, 1) for i in range(n)] if n > 1 else [(c0 + c1) / 2]
            lanes = []
            for i, c in enumerate(cs):
                p, q = (a0 + 0.5, a1 - 0.5) if i % 2 == 0 else (a1 - 0.5, a0 + 0.5)
                cuts = []
                for (zx0, zx1, zz0, zz1) in zone_boxes:
                    (u0, u1, v0, v1) = (zx0, zx1, zz0, zz1) if along_x else (zz0, zz1, zx0, zx1)
                    if v0 <= c <= v1:
                        cuts.append((u0, u1))
                pieces, cur = [], p
                step = 1 if q > p else -1
                for (u0, u1) in sorted(cuts, key=lambda t: t[0] * step):
                    s0, s1 = (u0, u1) if step > 0 else (u1, u0)
                    if (s0 - cur) * step > 0:
                        pieces.append((cur, s0, True))
                    pieces.append((s0, s1, False))
                    cur = s1
                pieces.append((cur, q, True))
                lanes.append((c, pieces))
            est = sum(1 + sum(3 for (_, _, on) in pcs) for _, pcs in lanes) + 6
            if est <= MAX_STATEMENTS or attempt == 5:
                break
            spacing *= 1.25
        pt = (lambda u, c: (u, c)) if along_x else (lambda u, c: (c, u))
        for li, (c, pieces) in enumerate(lanes):
            start = pt(pieces[0][0], c)
            if entry is None:
                entry = start
            else:
                body.append(f"goto({_f(start[0])}, {_f(start[1])}, {_f(alt)});")
            for (u0, u1, on) in pieces:
                beg, end = pt(u0, c), pt(u1, c)
                if on:
                    body += ['spray("on");', f"goto({_f(end[0])}, {_f(end[1])}, {_f(alt)});", 'spray("off");']
                    continue
                # di atas zona larangan: nosel mati, naik secukupnya bila ada bangunan (mis. gubuk)
                hop = next((t for t in [alt + k for k in range(0, 21)] if t <= ALT_MAX_DSL
                            and _clear((beg[0], beg[1], alt), (beg[0], beg[1], t), plan)
                            and _clear((beg[0], beg[1], t), (end[0], end[1], t), plan)
                            and _clear((end[0], end[1], t), (end[0], end[1], alt), plan)), None)
                if hop is None:
                    raise ScriptError("Tidak ada ketinggian aman untuk melintasi zona larangan semprot.")
                if hop > alt:
                    body += [f"goto({_f(beg[0])}, {_f(beg[1])}, {_f(hop)});",
                             f"goto({_f(end[0])}, {_f(end[1])}, {_f(hop)});"]
                body.append(f"goto({_f(end[0])}, {_f(end[1])}, {_f(alt)});")
    if entry is None:
        raise ScriptError("Tidak ada lahan yang bisa disemprot.")
    # lajur di ketinggian semprot harus bebas penghalang
    pts = [(entry[0], entry[1], alt)] + [tuple(float(v) for v in m.groups()) for ln in body
                                          if (m := re.match(r"goto\((-?[\d.]+), (-?[\d.]+), (-?[\d.]+)\);", ln))]
    for a, b in zip(pts, pts[1:]):
        if not _clear(a, b, plan):
            raise ScriptError("Lajur semprot melewati penghalang di atas lahan. Coba ketinggian semprot lain.")
    transit = next((t for t in sorted({alt, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0}) if t >= alt
                    and _clear((home[0], home[1], t), (entry[0], entry[1], t), plan)
                    and _clear((entry[0], entry[1], t), (entry[0], entry[1], alt), plan)), None)
    if transit is None:
        raise ScriptError("Tidak ada ketinggian transit yang bebas penghalang menuju lahan.")
    head = [f"takeoff({_f(transit)});", f"goto({_f(entry[0])}, {_f(entry[1])}, {_f(transit)});"]
    if transit > alt:
        head.append(f"goto({_f(entry[0])}, {_f(entry[1])}, {_f(alt)});")
    tail = ["return_home();"] if return_policy == "return_home" else ["land();"]
    return head + body + tail


@router.post("/command")
def gateway_command(body: CommandBody):
    t0 = time.perf_counter()
    ctx = body.context or {}
    text = body.text.strip()
    try:
        scene, world, world_notes = load_scene(ctx)
    except UnknownWorld as e:
        return api_error(422, "unknown_world", str(e))
    mission_id = str(ctx.get("mission_id", ""))
    _, yaw0 = pose_of(ctx)
    log: dict[str, Any] = {"source": "dronelab_gateway", "command": text, "scene_id": scene.scene_id,
                           "objects": [o.id for o in scene.objects],
                           # context.world memuat kunci jawaban penilaian, jadi tidak ikut dicatat
                           "context": {k: v for k, v in ctx.items() if k != "world"}}
    write_log = _hooks.get("write_log", lambda r: None)
    low = text.lower()

    def done(status, lines, warnings, **extra):
        warnings = [*warnings, *world_notes]
        rec = {**log, "status": status, "script": "\n".join(lines), "reasons": warnings,
               "total_ms": round((time.perf_counter() - t0) * 1000), **extra}
        write_log(rec)
        return _reply(status, lines, warnings, **extra)

    # Pertanyaan tentang cacat yang sudah dilihat AI: dijawab dari context.detections, tanpa skrip dan LLM.
    if tanya_deteksi.is_question(text):
        dets = ctx.get("detections")
        mission = ((world or {}).get("config") or {}).get("mission") or {}
        struct = mission.get("structure") if isinstance(mission.get("structure"), dict) else None
        reply = tanya_deteksi.answer(text, dets if isinstance(dets, list) else None, struct)
        return done("ok", [], [reply], mode="answer", answer=reply)

    # Rujukan samar tanpa objek ("ke sana", "yang tadi"): tanya dulu, kecuali aksinya memang tidak bisa.
    vague = vague_reference(text, scene)
    if vague and not command_violations(text, allow=_MISSION_VERBS):
        return done("needs_clarification", [], [f"Perlu klarifikasi: {vague}"])

    # M4: antar paket tidak dimodelkan MissionIntent. Rute dari planner Peran B; aturan C hanya cadangan.
    if mission_id == "m4_delivery" and _DELIVERY_WORDS.search(low):
        bad = command_violations(text, allow=_MISSION_VERBS) + altitude_problems(text, scene)
        if bad:
            return done("rejected", [], bad)
        unknown = unknown_destinations(text, scene)
        if unknown:
            places = ", ".join(o.label or o.id for o in scene.objects if o.type == "pad")
            return done("rejected", [], [f"Ditolak: Tujuan tidak ada di dunia ini: {', '.join(unknown)}. "
                                         f"Tempat yang ada: {places or '-'}."])
        land_note = ["Mendarat di titik antar terakhir sesuai permintaan, tidak pulang ke H."]
        land_here = lands_at_drop(text, scene)
        data, how = request_plan(mission_id, world or {}, {"type": "delivery"}, text, ctx)
        parts = plan_parts(data, "return_home") if data else None
        if parts:
            if land_here:
                parts = [*parts[:-1], land_after_last_drop(parts[-1])]
            return done("ok", parts[0].splitlines(), ["Rute antar paket dari planner Peran B.",
                                                      *planner_notes(data, parts),
                                                      *(land_note if land_here else [])],
                        mode="planner", route_source="planner", **({"scripts": parts} if len(parts) > 1 else {}))
        try:
            parcels = parcels_of((world or {}).get("config", {}).get("mission", {})) if world else None
            lines = delivery_script(planning_scene(scene, world), parcels)
            if land_here:
                lines = land_after_last_drop("\n".join(lines)).splitlines()
            _check_script(lines, scene)
        except ScriptError as e:
            return done("rejected", [], [str(e)], route_source="fallback")
        n = sum(ln == "drop();" for ln in lines)
        return done("ok", lines, [f"Rute cadangan C ({n} paket, aturan, bukan LLM) karena {how}.",
                                  *(land_note if land_here else [])],
                    mode="rule", route_source="fallback")

    guarded = text

    # M5: inspeksi fasad tidak dimodelkan MissionIntent (yang hanya kenal orbit satu ketinggian). Pola dari aturan C,
    # tanpa LLM, kecuali kalimatnya melanggar aturan (mis. "bakar gedung itu").
    if mission_id == "m5_inspeksi" and wants_inspection(low) and not command_violations(text):
        return inspection_command(text, low, scene, world, done)

    # M3 (dan misi lain yang punya lahan): instruksi semprot ditangani jalur khusus.
    if wants_spray(low) and any(o.type == "field" for o in scene.objects):
        return spray_command(text, low, scene, world, mission_id, done, ctx)

    violations = command_violations(guarded)
    if violations:
        return done("rejected", [], violations)

    try:
        intent, meta = call_ollama(guarded, scene)
    except OllamaUnavailable as e:
        write_log({**log, "status": "ollama_error", "error": str(e)})
        return api_error(503, "llm_down", f"Ollama tidak siap: {e}")
    except ValidationError as e:
        return done("rejected", [], ["Keluaran LLM tidak sesuai skema MissionIntent setelah 2 percobaan."],
                    error=str(e)[:300])

    raw = intent.model_dump()
    intent, notes = normalize_intent(intent, guarded, scene)
    extra = {"intent": intent.model_dump(), "normalization": notes, "model": meta["model"],
             "latency_ms": meta["latency_ms"], "raw_intent": raw}

    if intent.needs_clarification:
        q = intent.clarification_question or "Instruksi kurang jelas. Objek mana yang dimaksud?"
        return done("needs_clarification", [], [f"Perlu klarifikasi: {q}"], **extra)

    reasons = validate_intent(intent, scene, guarded)
    lines: list[str] = []
    detours = 0
    if not reasons:
        try:
            plan = planning_scene(scene, world, intent.land_at)
            try:
                route = _compile(intent, plan)
            except PlanningError as e:
                # compile_route sudah memutari penghalang per segmen (A* datar, lalu lewat atas). Bila tetap
                # menabrak dan pengguna tidak menyebut ketinggian, coba seluruh rute lebih tinggi sebelum menolak.
                if "melewati" not in str(e) or _ALT_WORDS.search(low):
                    raise
                route = None
                tops = [o.top for o in plan.objects if o.solid and o.type not in ("no_fly",)]
                for alt in sorted({min(ALT_MAX_DSL, round(max(tops, default=0) + 3)), 35.0, 45.0}):
                    if alt <= float(intent.altitude_m):
                        continue
                    try:
                        route = _compile(intent.model_copy(update={"altitude_m": alt}), plan)
                        notes.append(f"Ketinggian dinaikkan dari {_f(intent.altitude_m)} ke {_f(alt)} m "
                                     "agar jalur tidak menabrak.")
                        intent = intent.model_copy(update={"altitude_m": alt})
                        extra["intent"] = intent.model_dump()
                        break
                    except PlanningError:
                        continue
                if route is None:
                    raise e
            detours = sum(1 for w in route.waypoints if w.actions == ["detour"])
            laps = orbit_laps(low) if intent.pattern == "orbit" else 1
            lines = orbit_script(route, laps, yaw0=yaw0,
                                 home_return=intent.return_policy == "return_home" and not intent.land_at)
            if laps > 1:
                notes.append(f"Orbit diulang {laps} putaran.")
            _check_script(lines, scene)
        except (PlanningError, ScriptError) as e:
            reasons = [_clean_msg(str(e))]
    if reasons:
        return done("rejected", [], [f"Ditolak: {r}" for r in reasons], **extra)
    notes_out = [f"{_count_statements(lines)} perintah dari {meta['model']}"]
    if detours:
        notes_out.append(f"Jalur dibelokkan lewat {detours} titik agar tidak menabrak bangunan.")
    if any(ln.startswith("repeat(") for ln in lines):
        notes_out.append(f"Orbit {orbit_laps(low)} putaran.")
    if world and world.get("config", {}).get("scene"):
        if not scene_colliders(world["config"]["scene"]):
            notes_out.append("Kotak tabrakan scene 3D tidak ditemukan, jadi jalur hanya diperiksa terhadap "
                             "objek misi. Awasi drone saat skrip berjalan.")
    return done("ok", lines, notes_out, **extra)


def _kind_of(frame, box) -> dict:
    """{"kind", "kind_conf"} untuk satu defect; kind null bila klasifikasi gagal (kontrak v0.3 bagian 4)."""
    try:
        kind, conf = _hooks["classify_kind"](frame, box)
    except Exception as e:  # potongan aneh tidak boleh menggagalkan seluruh /detect
        log.warning("Klasifikasi jenis cacat gagal: %s", e)
        return {"kind": None}
    return {"kind": kind, "kind_conf": round(float(conf), 3)}


@router.post("/detect")
def gateway_detect(body: DetectBody):
    """Deteksi YOLO. Tanpa YOLO: 501 detector_unavailable (gateway: ai_not_supported, AI tetap "terhubung")."""
    s = body.image_b64.strip()
    if s.startswith("data:"):
        _, _, s = s.partition(",")
    try:
        img = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        return api_error(400, "bad_image", "image_b64 bukan base64 yang valid.")
    if not _hooks.get("run_yolo") or not _hooks.get("decode_image"):
        return api_error(501, "detector_unavailable", "YOLO belum dikonfigurasi di layanan AI.")
    try:
        frame = _hooks["decode_image"](img)
        res = _hooks["run_yolo"](frame, 0.4)
    except _hooks.get("yolo_unavailable", RuntimeError) as e:
        return api_error(501, "detector_unavailable", str(e))
    except HTTPException as e:  # gambar rusak atau terlalu besar
        return api_error(e.status_code, "bad_image", str(e.detail))
    h, w = (getattr(frame, "shape", None) or (360, 640))[:2]
    dets = []
    for o in res["objects"]:
        box = [o["bbox"]["x1"], o["bbox"]["y1"], o["bbox"]["x2"], o["bbox"]["y2"]]
        det = {"cls": o["label"], "conf": o["confidence"], "bbox": box,
               "world_pos": world_pos(box, o["label"], body.camera_pose, w, h)}
        if o["label"] == "defect" and _hooks.get("classify_kind"):
            det.update(_kind_of(frame, box))
        dets.append(det)
    return {"frame_id": body.frame_id, "detections": dets, "model": _hooks.get("model_name") or "yolo"}


@router.post("/decide")
def gateway_decide():
    """Belum ada kebijakan /decide (opsional di kontrak); jawab jelas agar gateway memberi ai_not_supported."""
    return api_error(501, "not_supported", "Layanan AI Peran C belum menyediakan /decide.")


def spray_command(text: str, low: str, scene: Scene, world: Optional[dict], mission_id: str, done,
                  ctx: Optional[dict] = None):
    """Jalur semprot: pengaman teks (tanpa kata semprot) -> LLM -> normalisasi -> validasi -> /plan atau rute bawaan."""
    masked = _SPRAY_WORDS.sub(" ", text)
    violations = command_violations(masked)
    if violations:
        return done("rejected", [], violations, mission_action="spray")
    try:
        intent, meta = call_ollama(text, scene)
    except OllamaUnavailable as e:
        return api_error(503, "llm_down", f"Ollama tidak siap: {e}")
    except ValidationError as e:
        return done("rejected", [], ["Keluaran LLM tidak sesuai skema MissionIntent setelah 2 percobaan."],
                    error=str(e)[:300], mission_action="spray")
    raw = intent.model_dump()
    intent, notes = normalize_intent(intent, masked, scene)
    extra = {"raw_intent": raw, "model": meta["model"], "latency_ms": meta["latency_ms"], "mission_action": "spray"}
    fields, zones, reasons = spray_targets(intent, low, scene)
    if reasons:
        return done("rejected", [], [f"Ditolak: {' '.join(reasons)}"], intent=intent.model_dump(),
                    normalization=notes, **extra)
    alt = float(intent.altitude_m) if _ALT_WORDS.search(low) else SPRAY_ALT_DEFAULT
    intent = intent.model_copy(update={"target_ids": fields, "pattern": "sweep", "altitude_m": alt,
                                       "needs_clarification": False, "clarification_question": None})
    extra["intent"] = intent.model_dump()
    extra["normalization"] = notes
    bad = validate_intent(intent, scene, masked)
    if bad:
        return done("rejected", [], [f"Ditolak: {' '.join(bad)}"], **extra)
    warnings = []
    if not (SPRAY_ALT_GOOD[0] <= alt <= SPRAY_ALT_GOOD[1]):
        warnings.append(f"Ketinggian {_f(alt)} m di luar rentang semprot efektif "
                        f"{_f(SPRAY_ALT_GOOD[0])}-{_f(SPRAY_ALT_GOOD[1])} m; cakupan bisa rendah.")
    plan = planning_scene(scene, world, intent.land_at)
    goal = plan_goal(intent, fields, zones, scene, alt)
    data, how = request_plan(mission_id, world or {}, goal, text, ctx)
    parts = plan_parts(data, intent.return_policy) if data else None
    if parts:
        msg = [f"Rute semprot dari planner Peran B, ditafsirkan {meta['model']}.", *warnings,
               *planner_notes(data, parts)]
        return done("ok", parts[0].splitlines(), msg, plan_goal=goal, route_source="planner",
                    **({"scripts": parts} if len(parts) > 1 else {}), **extra)
    try:
        lines = fallback_spray_script(plan, fields, zones, alt, intent.return_policy)
        _check_script(lines, scene)
    except ScriptError as e:
        return done("rejected", [], [f"Ditolak: {e}"], plan_goal=goal, route_source="fallback", **extra)
    warnings.append(f"Rute cadangan C karena {how}.")
    msg = [f"{_count_statements(lines)} perintah semprot dari {meta['model']}"] + warnings
    return done("ok", lines, msg, plan_goal=goal, route_source="fallback", **extra)
