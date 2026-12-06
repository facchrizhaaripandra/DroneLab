"""Adapter layanan AI untuk simulator DroneLab3D (repo github.com/facchrizhaaripandra/DroneLab).

Di repo itu simulator tidak memanggil AI langsung. Alurnya:
simulator -> gateway backend (port 8000) -> layanan AI "Peran C" di DETECTOR_URL (bawaan port 8002).
Server ini (main.py) dijalankan di port 8002 dan menyediakan jalur yang diminta gateway:

- GET  /health  -> 200 bila Ollama dan modelnya siap, 503 bila tidak (HUD: "Server AI terhubung"/"AI offline")
- POST /command -> {"text", "context": {"pose", "battery", "mission_id", "variant"?}}
                -> {"script", "source": "llm", "warnings", "status", ...}
- POST /detect  -> {"frame_id", "image_b64", "camera_pose"} -> {"frame_id", "detections", "model"}

/command memakai alur yang sama dengan /api/ai/navigate:
Ollama -> MissionIntent -> normalisasi -> pengaman teks -> validator -> planner.compile_route,
lalu waypoint diterjemahkan ke bahasa skrip editor simulator (src/dsl.js):
takeoff(alt), goto(x, z, alt), rotate(deg), look(pitch), hover(s), photo(), land(), return_home(),
spray("on"|"off"), pickup(), drop().

Bahasa skrip itu tidak punya komentar, jadi alasan penolakan dan pertanyaan klarifikasi dikirim lewat
"warnings" dengan "script" kosong. Editor lalu menampilkannya di log tanpa menjalankan apa pun.

Daftar objek tidak dikirim simulator (context hanya berisi mission_id), jadi diambil dari
backend/worlds/<misi>__<varian>.json di repo simulator. Posisi korban (M1) dan cacat (M5) adalah kunci
jawaban penilaian, jadi sengaja tidak dimasukkan ke daftar objek AI.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import planner
from navigator import (
    OllamaUnavailable,
    call_ollama,
    check_ollama,
    command_violations,
    normalize_intent,
    validate_intent,
)
from planner import PlanningError, Scene, SceneLimits, SceneObject, Vec3, compile_route

router = APIRouter(tags=["DroneLab3D (gateway Peran C)"])

WORLDS_DIR = Path(os.getenv(
    "DRONELAB_WORLDS", Path(__file__).parent / "dronelab" / "backend" / "worlds"))
DEFAULT_VARIANT = os.getenv("DRONELAB_VARIANT", "").strip()  # mis. "gedung-acak"; kosong = varian pertama

MAX_STATEMENTS = 60      # batas src/dsl.js
ALT_MAX_DSL = 50.0       # takeoff 1..50, goto alt 0..50
TALL_ZONE_M = 50.0       # zona larangan dianggap kotak setinggi batas terbang
MIN_TURN_DEG = 3.0       # rotate lebih kecil dari ini dilewati
CARRY_ALT_M = 35.0       # ketinggian jelajah M4: di atas gedung tertinggi kota (30 m)

_hooks: dict[str, Callable] = {}
_sweep_lock = threading.Lock()


def configure(*, run_yolo: Callable, decode_image: Callable, write_log: Callable):
    """Dipanggil dari main.py agar adapter memakai model YOLO dan logger yang sama."""
    _hooks.update(run_yolo=run_yolo, decode_image=decode_image, write_log=write_log)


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
                             aliases=["titik ambil", "tempat ambil paket"]))
        if mission.get("drop"):
            p = mission["drop"]
            objs.append(_box("KLINIK", "pad", "klinik", p["x"], p["z"], 2 * p["r"], 2 * p["r"], 0.2,
                             aliases=["titik antar", "tujuan paket"]))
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
COLLIDER_MIN_H = 2.0   # collider lebih pendek dari ini (pagar, marka) diabaikan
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


def load_scene(context: dict) -> tuple[Scene, Optional[dict]]:
    pose = (context.get("pose") or {}).get("pos")
    path = world_path(str(context.get("mission_id", "")), context.get("variant"))
    if path is None:  # freeroam atau misi tanpa file dunia
        home = Vec3(x=float(pose[0]), y=0.0, z=float(pose[2])) if pose and len(pose) >= 3 else Vec3()
        return Scene(scene_id=str(context.get("mission_id") or "freeroam"), home=home, objects=[],
                     limits=SceneLimits(xz_limit=100.0, alt_min=5.0, alt_max=ALT_MAX_DSL)), None
    world = json.loads(path.read_text(encoding="utf-8"))
    return scene_from_world(world, pose), world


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


def delivery_script(scene: Scene) -> list[str]:
    """Depo -> klinik dengan menghindari zona terlarang (satu titik belok bila jalur lurus terhalang)."""
    depo, klinik = scene.get("DEPO"), scene.get("KLINIK")
    if depo is None or klinik is None:
        raise ScriptError("Titik depo atau klinik tidak ada di dunia misi ini.")
    zones = [o for o in scene.objects if o.type == "no_fly"]
    obstacles = [o for o in scene.objects if o.type in ("building", "obstacle", "tree", "scene3d")]
    alt = CARRY_ALT_M  # di atas gedung tertinggi; scene Blender tidak mencantumkan gedungnya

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
        """Jalur terpendek lewat sudut-sudut penghalang (graf visibilitas + Dijkstra)."""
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
    p, q = (depo.position.x, depo.position.z), (klinik.position.x, klinik.position.z)
    lines = [f"takeoff({_f(alt)});"]
    for x, z in leg(here, p):
        lines.append(f"goto({_f(x)}, {_f(z)}, {_f(alt)});")
    lines += [f"goto({_f(p[0])}, {_f(p[1])}, 1.5);", "pickup();", f"goto({_f(p[0])}, {_f(p[1])}, {_f(alt)});"]
    for x, z in leg(p, q):
        lines.append(f"goto({_f(x)}, {_f(z)}, {_f(alt)});")
    lines += [f"goto({_f(q[0])}, {_f(q[1])}, 1.5);", "drop();", "return_home();"]
    return lines


def _count_statements(lines: list[str]) -> int:
    """Jumlah pernyataan menurut src/dsl.js: repeat dihitung satu, isinya dihitung terpisah, "}" tidak."""
    return sum(1 for ln in lines if ln.strip() and ln.strip() != "}")


# --- Endpoint ---
@router.get("/health")
def gateway_health():
    o = check_ollama()
    ok = bool(o["reachable"] and o["model_available"])
    body = {"status": "ok" if ok else "down", "llm": ok, "model": o["model"],
            "worlds": WORLDS_DIR.exists()}
    return body if ok else JSONResponse(body, status_code=503)


def _reply(status: str, script_lines: list[str], warnings: list[str], **extra) -> dict:
    return {"status": status, "script": "\n".join(script_lines), "source": "llm",
            "warnings": warnings, **extra}


@router.post("/command")
def gateway_command(body: CommandBody):
    t0 = time.perf_counter()
    ctx = body.context or {}
    text = body.text.strip()
    scene, world = load_scene(ctx)
    mission_id = str(ctx.get("mission_id", ""))
    yaw0 = float((ctx.get("pose") or {}).get("yaw") or 0.0)
    log: dict[str, Any] = {"source": "dronelab_gateway", "command": text, "scene_id": scene.scene_id,
                           "objects": [o.id for o in scene.objects], "context": ctx}
    write_log = _hooks.get("write_log", lambda r: None)
    low = text.lower()

    def done(status, lines, warnings, **extra):
        rec = {**log, "status": status, "script": "\n".join(lines), "reasons": warnings,
               "total_ms": round((time.perf_counter() - t0) * 1000), **extra}
        write_log(rec)
        return _reply(status, lines, warnings, **extra)

    # M4: antar paket tidak dimodelkan MissionIntent; dikerjakan aturan deterministik.
    if mission_id == "m4_delivery" and _DELIVERY_WORDS.search(low):
        try:
            lines = delivery_script(planning_scene(scene, world))
            _check_script(lines, scene)
        except ScriptError as e:
            return done("rejected", [], [str(e)])
        return done("ok", lines, ["Rute antar paket dibuat aturan (bukan LLM): depo -> klinik -> pulang."],
                    mode="rule")

    guarded = text

    violations = command_violations(guarded)
    if violations:
        return done("rejected", [], violations)

    try:
        intent, meta = call_ollama(guarded, scene)
    except OllamaUnavailable as e:
        write_log({**log, "status": "ollama_error", "error": str(e)})
        raise HTTPException(status_code=503, detail=str(e))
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
    if not reasons:
        try:
            plan = planning_scene(scene, world, intent.land_at)
            try:
                route = _compile(intent, plan)
            except PlanningError as e:
                # Simulator tidak punya A*: bila jalur menabrak dan pengguna tidak menyebut ketinggian,
                # coba terbang lebih tinggi (di atas penghalang tertinggi) sebelum menolak.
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
            lines = route_to_script(route, yaw0=yaw0,
                                    home_return=intent.return_policy == "return_home" and not intent.land_at)
            _check_script(lines, scene)
        except (PlanningError, ScriptError) as e:
            reasons = [_clean_msg(str(e))]
    if reasons:
        return done("rejected", [], [f"Ditolak: {r}" for r in reasons], **extra)
    notes_out = [f"{_count_statements(lines)} perintah dari {meta['model']}"]
    if world and world.get("config", {}).get("scene"):
        if not scene_colliders(world["config"]["scene"]):
            notes_out.append("Kotak tabrakan scene 3D tidak ditemukan, jadi jalur hanya diperiksa terhadap "
                             "objek misi. Awasi drone saat skrip berjalan.")
    return done("ok", lines, notes_out, **extra)


@router.post("/detect")
def gateway_detect(body: DetectBody):
    if "run_yolo" not in _hooks:
        raise HTTPException(status_code=503, detail="YOLO belum dikonfigurasi.")
    s = body.image_b64.strip()
    if s.startswith("data:"):
        _, _, s = s.partition(",")
    try:
        img = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="image_b64 bukan base64 yang valid.")
    frame = _hooks["decode_image"](img)
    res = _hooks["run_yolo"](frame, 0.4)
    dets = [{"cls": o["label"], "conf": o["confidence"],
             "bbox": [o["bbox"]["x1"], o["bbox"]["y1"], o["bbox"]["x2"], o["bbox"]["y2"]],
             "world_pos": None} for o in res["objects"]]
    return {"frame_id": body.frame_id, "detections": dets, "model": "yolo"}
