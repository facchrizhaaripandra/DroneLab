import base64
import binascii
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import importlib.util

import numpy as np
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError

import dronelab_adapter
from navigator import (
    OllamaUnavailable,
    call_ollama,
    check_ollama,
    command_violations,
    normalize_intent,
    validate_intent,
    warm_up,
)
from persepsi import jenis
from persepsi.dataset import default_weights
from route_planner import PlanningError, Scene, compile_route, default_scene

# --- KONFIGURASI (bisa diubah lewat environment variable) ---
# Bawaan: bobot hasil latih models/dronelab_v3.onnx (9 kelas simulator) bila ada, kalau tidak yolov8n.pt (COCO).
YOLO_MODEL_PATH = default_weights(os.getenv("YOLO_MODEL_PATH"), Path(__file__).parent)
# Jenis cacat retak/karat (kontrak v0.3 bagian 4); tanpa berkas ini /detect menjawab tanpa kind.
KIND_MODEL_PATH = os.getenv("KIND_MODEL_PATH") or str(Path(__file__).parent / jenis.WEIGHTS_FILE)
KIND_CLASSIFIER = jenis.load(KIND_MODEL_PATH)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
# Daftar origin frontend yang diizinkan, dipisah koma. "*" = semua (hanya untuk pengembangan).
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
# Jika diisi, setiap request ke /api/ai/navigate dan /api/ai/vision-* wajib mengirim header X-API-Key.
API_KEY = os.getenv("API_KEY", "")
# Default di luar folder proyek agar penulisan log tidak memicu auto-reload (Live Server / --reload).
LOG_DIR = Path(os.getenv("LOG_DIR") or Path.home() / ".dronelab3d" / "logs")
# Salinan simulator web tim (opsional). Jika ada, disajikan di "/" agar path relatif api/* mengarah ke server ini.
SIM_INDEX = Path(__file__).parent / "sim" / "index.html"

app = FastAPI(
    title="Dronelab 3D - Multi-Modal AI Co-Pilot API",
    description="API Service untuk Navigasi LLM (Ollama) dan Computer Vision (YOLO)"
)

# Konfigurasi CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_log_lock = threading.Lock()


# --- YOLO: dimuat saat pertama dibutuhkan ---
# Tanpa ultralytics, opencv, atau bobot YOLO, layanan tetap hidup: /command dan /health tetap jalan,
# /detect menjawab 501 detector_unavailable. Bobot dipanaskan di latar belakang saat start (YOLO_PRELOAD=0
# mematikannya) agar /detect pertama tidak lambat.
class YoloUnavailable(Exception):
    pass


_yolo: dict = {"model": None, "error": None}
_yolo_lock = threading.Lock()


def get_yolo():
    """Model YOLO; dimuat sekali. Kegagalan memuat diingat sampai layanan dijalankan ulang."""
    with _yolo_lock:
        if _yolo["model"] is None and _yolo["error"] is None:
            try:
                from ultralytics import YOLO

                # task wajib untuk .onnx (Ultralytics tidak bisa menebaknya dari berkas ONNX).
                _yolo["model"] = YOLO(YOLO_MODEL_PATH, task="detect")
            except Exception as e:  # paket tidak ada, bobot tidak ada, unduhan gagal
                _yolo["error"] = f"{type(e).__name__}: {e}"[:300]
        if _yolo["model"] is None:
            raise YoloUnavailable(f"YOLO tidak tersedia ({_yolo['error']}).")
        return _yolo["model"]


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def yolo_status() -> dict:
    """Status YOLO tanpa memuatnya (dipakai /health)."""
    out = {"loaded": _yolo["model"] is not None, "available": _module_available("ultralytics"),
           "weights": Path(YOLO_MODEL_PATH).name}
    if _yolo["error"]:
        out["error"] = _yolo["error"]
    if _yolo["model"] is not None:
        names = _yolo["model"].names
        out["classes"] = list(names.values()) if isinstance(names, dict) else list(names)
    return out


def _preload_yolo() -> None:
    """Muat bobot dan jalankan satu deteksi pada gambar kosong 640x360: Ultralytics baru membuat sesi
    (onnxruntime atau torch) saat deteksi pertama, dan itu bisa lebih lama dari batas gateway (2 detik)."""
    try:
        model = get_yolo()
    except YoloUnavailable:
        return
    try:
        model(np.zeros((360, 640, 3), dtype=np.uint8), verbose=False)
    except Exception as e:  # pemanasan saja: /detect sendiri melaporkan galatnya
        print(f"Pemanasan YOLO gagal: {type(e).__name__}: {e}")


# Panaskan model Ollama di background agar perintah pertama tidak lambat.
threading.Thread(target=warm_up, daemon=True).start()
if os.getenv("YOLO_PRELOAD", "1") != "0":
    threading.Thread(target=_preload_yolo, daemon=True).start()


# --- KEAMANAN ---
def require_api_key(x_api_key: Optional[str] = Header(default=None)):
    """Aktif hanya jika env API_KEY diisi."""
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key tidak valid atau tidak dikirim (header X-API-Key).")


# --- MODEL DATA (PYDANTIC) ---
class DroneCommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=1000)
    scene: Optional[Scene] = None  # jika kosong, dipakai scene demo (lihat route_planner.default_scene)

class VisionBase64Request(BaseModel):
    image_base64: str  # String gambar format base64 (bisa dengan atau tanpa prefix 'data:image/...')
    confidence_threshold: float = Field(default=0.4, ge=0.0, le=1.0)


# --- FUNGSI HELPER ---
def write_log(record: dict):
    """Simpan satu baris log per perintah navigasi (bahan evaluasi)."""
    record["timestamp"] = datetime.now(timezone.utc).isoformat()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with _log_lock, open(LOG_DIR / "navigate.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_yolo_inference(frame: np.ndarray, conf_threshold: float = 0.4):
    """Menjalankan deteksi objek YOLO pada frame OpenCV dan mengembalikan hasil terstruktur."""
    yolo_model = get_yolo()
    results = yolo_model(frame, conf=conf_threshold, verbose=False)
    img_height, img_width = frame.shape[:2]

    detections = []
    for result in results:
        for box in result.boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            center_x = (x1 + x2) / 2

            if center_x < img_width * 0.35:
                horizontal_pos = "left"
            elif center_x > img_width * 0.65:
                horizontal_pos = "right"
            else:
                horizontal_pos = "center"

            detections.append({
                "label": yolo_model.names[int(box.cls[0])],
                "confidence": round(float(box.conf[0]), 2),
                "relative_position": horizontal_pos,
                "bbox": {
                    "x1": round(x1, 1),
                    "y1": round(y1, 1),
                    "x2": round(x2, 1),
                    "y2": round(y2, 1)
                }
            })

    return {
        "image_size": {"width": img_width, "height": img_height},
        "total_objects": len(detections),
        "objects": detections
    }


def decode_image(image_bytes: bytes) -> np.ndarray:
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Ukuran gambar maksimal 10 MB.")

    try:
        import cv2
    except ImportError as e:
        raise YoloUnavailable("opencv tidak terpasang.") from e
    frame = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise HTTPException(status_code=400, detail="Gambar tidak valid atau gagal di-decode.")
    return frame



# --- ENDPOINTS ---
@app.get("/")
def home():
    if SIM_INDEX.exists():
        return FileResponse(SIM_INDEX)
    return {"message": "Dronelab 3D Multi-Modal AI Service (Ollama + YOLO) Active!"}


@app.get("/api/ai/health")
def health():
    """Status backend, model YOLO, dan koneksi ke Ollama."""
    yolo = yolo_status()
    ollama = check_ollama()
    return {
        "status": "ready" if ollama["reachable"] and ollama["model_available"] else "degraded",
        "model": yolo["weights"],
        "classes": yolo.get("classes", []),
        "yolo": yolo,
        "ollama": ollama,
        "log_dir": str(LOG_DIR.resolve()),
    }


@app.post("/api/ai/navigate", dependencies=[Depends(require_api_key)])
def process_drone_command(data: DroneCommandRequest):
    """Instruksi bahasa alami -> MissionIntent (LLM) -> validasi -> rute.

    Respons:
    - 200 status "ok": intent dan rute siap dipratinjau.
    - 200 status "needs_clarification": LLM butuh klarifikasi dari pengguna.
    - 422 status "rejected": intent/rute melanggar aturan; lihat "reasons".
    - 503: Ollama tidak dapat dihubungi.
    """
    scene = data.scene or default_scene()
    log = {"command": data.command, "scene_id": scene.scene_id, "scene_revision": scene.revision}

    try:
        intent, meta = call_ollama(data.command, scene)
    except OllamaUnavailable as e:
        write_log({**log, "status": "ollama_error", "error": str(e)})
        raise HTTPException(status_code=503, detail=str(e))
    except ValidationError as e:
        reasons = ["Keluaran LLM tidak sesuai skema MissionIntent setelah 2 percobaan."]
        write_log({**log, "status": "rejected", "reasons": reasons, "error": str(e)[:500]})
        return JSONResponse(status_code=422, content={"status": "rejected", "reasons": reasons})

    raw_intent = intent.model_dump()
    intent, notes = normalize_intent(intent, data.command, scene)
    log.update(model=meta["model"], attempts=meta["attempts"], latency_ms=meta["latency_ms"],
               raw_intent=raw_intent, intent=intent.model_dump(), normalization=notes)
    base = {"intent": intent.model_dump(), "normalization": notes,
            "model": meta["model"], "latency_ms": meta["latency_ms"]}

    violations = command_violations(data.command)
    if violations:
        write_log({**log, "status": "rejected", "reasons": violations})
        return JSONResponse(status_code=422, content={"status": "rejected", "reasons": violations, **base})

    if intent.needs_clarification:
        question = intent.clarification_question or "Instruksi kurang jelas. Objek mana yang dimaksud?"
        write_log({**log, "status": "needs_clarification", "question": question})
        return {"status": "needs_clarification", "question": question, **base}

    reasons = validate_intent(intent, scene, data.command)
    if not reasons:
        try:
            route = compile_route(intent, scene)
        except PlanningError as e:
            reasons = [str(e)]

    if reasons:
        write_log({**log, "status": "rejected", "reasons": reasons})
        return JSONResponse(status_code=422, content={"status": "rejected", "reasons": reasons, **base})

    write_log({**log, "status": "ok", "total_distance_m": route.total_distance_m,
               "waypoint_count": len(route.waypoints)})
    return {"status": "ok", "route": route.model_dump(), **base}


@app.post("/api/ai/vision-base64", dependencies=[Depends(require_api_key)])
def detect_from_base64(data: VisionBase64Request):
    """Endpoint utama untuk menerima screenshot kamera drone dari Web 3D (Three.js) dalam format Base64."""
    base64_str = data.image_base64.strip()
    if base64_str.startswith("data:"):
        header, separator, base64_str = base64_str.partition(",")
        if not separator or ";base64" not in header:
            raise HTTPException(status_code=400, detail="Data URL gambar harus menggunakan base64.")

    if len(base64_str) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise HTTPException(status_code=413, detail="Ukuran gambar maksimal 10 MB.")

    try:
        img_bytes = base64.b64decode(base64_str, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(status_code=400, detail="Format gambar base64 tidak valid.") from e

    try:
        frame = decode_image(img_bytes)
        vision_result = run_yolo_inference(frame, data.confidence_threshold)
    except YoloUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"status": "success", "data": vision_result}


@app.post("/api/ai/vision-upload", dependencies=[Depends(require_api_key)])
async def detect_from_file(
    file: UploadFile = File(...),
    confidence_threshold: float = Query(default=0.4, ge=0.0, le=1.0),
):
    """Endpoint alternatif untuk upload file gambar langsung (berguna untuk testing & Java multipart)."""
    img_bytes = await file.read(MAX_IMAGE_BYTES + 1)
    try:
        frame = decode_image(img_bytes)
        vision_result = run_yolo_inference(frame, confidence_threshold)
    except YoloUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"status": "success", "data": vision_result}


# --- ADAPTER SIMULATOR WEB TIM (/api/health, /api/command, /api/vision) ---
dronelab_adapter.configure(run_yolo=run_yolo_inference, decode_image=decode_image, write_log=write_log,
                           yolo_status=yolo_status, yolo_unavailable=YoloUnavailable,
                           model_name=Path(YOLO_MODEL_PATH).name,
                           classify_kind=KIND_CLASSIFIER.classify if KIND_CLASSIFIER else None,
                           kind_model=Path(KIND_MODEL_PATH).name if KIND_CLASSIFIER else None)
app.include_router(dronelab_adapter.router)


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    """Jalur gateway menjawab galat berbentuk {error:{code,message}} (kontrak); jalur /api/ai/* tetap seperti dulu."""
    if request.url.path in dronelab_adapter.GATEWAY_PATHS:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        return JSONResponse({"error": {"code": "bad_request",
                                       "message": f"Isi permintaan tidak valid: {where} {first.get('msg', '')}".strip()}},
                            status_code=422)
    return JSONResponse({"detail": exc.errors()}, status_code=422)
