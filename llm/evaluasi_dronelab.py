"""Pengumpulan data uji pendahuluan pada tiga studi kasus DroneLab (Bab 3.5).

Setiap instruksi dikirim ke gateway teman (POST /api/v1/command) persis seperti simulator mengirimnya,
lalu jawaban lengkap disimpan: status, skrip, peringatan, raw_intent (jawaban mentah LLM), intent akhir,
dan latensi dari sisi klien. Bila jalur sistem tidak memanggil LLM (ditolak pengaman teks atau rute antar
paket berbasis aturan), jawaban mentah LLM diambil dengan memanggil LLM yang sama secara langsung, agar
penilaian "LLM saja" tetap punya data.

Penilaian tidak dilakukan di sini; file ini hanya mengumpulkan data mentah ke
hasil_evaluasi/<tanggal-jam>-dronelab/detail.jsonl.

Jalankan (gateway port 8000 dan AI port 8002 harus sudah menyala):
    venv\\Scripts\\python.exe evaluasi_dronelab.py --ulang 3
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from datetime import datetime
from pathlib import Path

import requests
from pydantic import ValidationError

import dronelab_adapter as ad
from navigator import OLLAMA_MODEL, OLLAMA_URL, OllamaUnavailable, call_ollama

ROOT = Path(__file__).parent
GATEWAY = "http://127.0.0.1:8000"


def model_info() -> dict:
    try:
        r = requests.post(f"{OLLAMA_URL}/api/show", json={"model": OLLAMA_MODEL}, timeout=10)
        r.raise_for_status()
        det = r.json().get("details", {})
        return {"family": det.get("family"), "parameter_size": det.get("parameter_size"),
                "quantization": det.get("quantization_level")}
    except requests.RequestException as e:
        return {"error": str(e)[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(ROOT / "dataset" / "instruksi_uji_pendahuluan.json"))
    ap.add_argument("--ulang", type=int, default=3)
    args = ap.parse_args()

    ds = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    items = ds["items"]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = ROOT / "hasil_evaluasi" / f"{stamp}-dronelab"
    outdir.mkdir(parents=True, exist_ok=True)

    health = {}
    for name, url in (("gateway", f"{GATEWAY}/health"), ("ai", "http://127.0.0.1:8002/health")):
        try:
            health[name] = requests.get(url, timeout=5).json()
        except Exception as e:  # noqa: BLE001
            health[name] = {"error": str(e)[:200]}
    cfg = {"waktu": datetime.now().isoformat(timespec="seconds"), "model": OLLAMA_MODEL,
           "model_info": model_info(), "temperature": 0, "ulang": args.ulang, "jumlah_instruksi": len(items),
           "dataset": Path(args.dataset).name, "dataset_versi": ds.get("versi"), "gateway": GATEWAY,
           "health": health, "mesin": platform.platform(), "prosesor": platform.processor()}
    (outdir / "konfigurasi.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(health, ensure_ascii=False))
    print(f"Model {OLLAMA_MODEL} - {len(items)} instruksi x {args.ulang} ulangan -> {outdir}\n")

    n = 0
    with open(outdir / "detail.jsonl", "w", encoding="utf-8") as det:
        for rep in range(1, args.ulang + 1):
            for it in items:
                mission = ds["misi"][it["kasus"]]
                ctx = {"mission_id": mission, "pose": {"pos": [0, 0, 0], "yaw": 0}, "battery": 100}
                t0 = time.perf_counter()
                try:
                    r = requests.post(f"{GATEWAY}/api/v1/command", json={"text": it["instruksi"], "context": ctx},
                                      timeout=30)
                    http_status = r.status_code
                    reply = r.json()
                except Exception as e:  # noqa: BLE001
                    http_status, reply = None, {"error": str(e)[:300]}
                gw_ms = round((time.perf_counter() - t0) * 1000)

                raw, raw_src, llm_ms = reply.get("raw_intent"), "gateway", reply.get("latency_ms")
                if raw is None:  # jalur sistem tidak memanggil LLM: ambil jawaban mentah LLM langsung
                    scene, _ = ad.load_scene(ctx)
                    t1 = time.perf_counter()
                    try:
                        intent, meta = call_ollama(it["instruksi"], scene)
                        raw, raw_src, llm_ms = intent.model_dump(), "langsung", meta.get("latency_ms")
                    except ValidationError as e:
                        raw, raw_src = None, f"skema_gagal: {str(e)[:200]}"
                    except OllamaUnavailable as e:
                        raw, raw_src = None, f"ollama_error: {str(e)[:200]}"
                    llm_ms = llm_ms or round((time.perf_counter() - t1) * 1000)

                rec = {"ulang": rep, "id": it["id"], "kasus": it["kasus"], "kategori": it["kategori"],
                       "misi": mission, "instruksi": it["instruksi"], "harapan": it["harapan"],
                       "http_status": http_status, "gateway_ms": gw_ms, "reply": reply,
                       "raw_intent": raw, "raw_sumber": raw_src, "llm_ms": llm_ms}
                det.write(json.dumps(rec, ensure_ascii=False) + "\n")
                det.flush()
                n += 1
                print(f"[{n:3}] u{rep} {it['id']:5} {str(reply.get('status')):<20} {gw_ms:6} ms  {it['instruksi']}")
    (outdir / "SELESAI.txt").write_text(f"{n} eksekusi\n", encoding="utf-8")
    print(f"\nSelesai: {n} eksekusi. Data di {outdir}")


if __name__ == "__main__":
    main()
