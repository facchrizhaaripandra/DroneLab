"""Evaluasi set uji v2 pada tiga misi simulator (M3, M4, M5) lewat gateway, satu perintah.

Setiap instruksi dikirim ke gateway (POST /api/v1/command) persis seperti simulator mengirimnya
(mission_id, variant, pose, battery). Jawaban lengkap disimpan, lalu dinilai dengan aturan di
penilaian.py: status, field intent, dan skrip yang diperiksa ulang dengan pemeriksa DSL gateway
(backend/app/dsl.py) memakai batas peta dunia varian itu.

Gateway (8000), layanan AI (8002), planner B (8001) dan Ollama harus menyala
(mis. `npm run dev:all`).

    python evaluasi_dronelab.py --cek              # periksa dataset saja, tanpa memanggil layanan
    python evaluasi_dronelab.py                    # evaluasi set uji v2 (angka akhir)
    python evaluasi_dronelab.py --ulang 3          # tiap instruksi 3 kali (uji konsistensi)
    python evaluasi_dronelab.py --nilai-ulang hasil_evaluasi\\<folder>   # nilai ulang tanpa layanan

Hasil di hasil_evaluasi/<tanggal-jam>-v2/: ringkasan.md, hasil.csv, detail.jsonl, konfigurasi.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import subprocess
import sys
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import penilaian as pn
import requests

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DATASET_DIR = ROOT / "dataset"
WORLDS_DIR = REPO / "backend" / "worlds"
GATEWAY = "http://127.0.0.1:8000"
AI = "http://127.0.0.1:8002"
OLLAMA = "http://127.0.0.1:11434"
CLIENT_TIMEOUT_S = 60


def kalimat_lama(folder: Path) -> set[str]:
    """Kalimat set pengembangan, set pendahuluan, dan contoh templat v2 (dinormalkan)."""
    out: set[str] = set()
    for name, key in (
        ("instruksi_pengembangan.json", "items"),
        ("instruksi_uji_pendahuluan.json", "items"),
        ("instruksi_uji_v2.json", "contoh_format"),
    ):
        path = folder / name
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            out |= {pn.normal(it["instruksi"]) for it in data.get(key, []) if it.get("instruksi")}
    return out


@lru_cache(maxsize=16)
def _bounds(misi: str, varian: str) -> float:
    if str(REPO / "backend") not in sys.path:
        sys.path.insert(0, str(REPO / "backend"))
    from app.dsl import editor_bounds

    path = WORLDS_DIR / f"{misi}__{varian}.json"
    limits = json.loads(path.read_text(encoding="utf-8")).get("limits") if path.exists() else None
    return editor_bounds(limits)


def cek_skrip(reply: dict, misi: str, varian: str) -> bool | None:
    """Semua bagian skrip lolos pemeriksa DSL gateway. None bila jawaban tidak berstatus ok."""
    if reply.get("status") != "ok":
        return None
    if str(REPO / "backend") not in sys.path:
        sys.path.insert(0, str(REPO / "backend"))
    from app.dsl import parse

    parts = reply.get("scripts") if isinstance(reply.get("scripts"), list) else None
    parts = parts or [reply.get("script") or ""]
    bounds = _bounds(misi, varian)
    return all(parse(str(p), bounds)["ok"] for p in parts)


def _get(url: str, timeout: float = 5) -> dict:
    try:
        r = requests.get(url, timeout=timeout)
        return r.json()
    except (requests.RequestException, ValueError) as e:
        return {"error": str(e)[:200]}


def _git() -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    return {
        "commit": run("rev-parse", "--short", "HEAD"),
        "berubah": bool(run("status", "--porcelain", "--", ".")),
    }


def konfigurasi(ds: dict, dataset: Path, ulang: int) -> dict:
    """Yang dibutuhkan untuk mengulang run: model dan digest-nya, versi Ollama, commit kode."""
    from navigator import OLLAMA_MODEL

    tags = _get(f"{OLLAMA}/api/tags").get("models", [])
    model = next((m for m in tags if m.get("name") == OLLAMA_MODEL), {})
    return {
        "waktu": datetime.now().isoformat(timespec="seconds"),
        "model": OLLAMA_MODEL,
        "model_digest": model.get("digest"),
        "model_detail": model.get("details"),
        "ollama": _get(f"{OLLAMA}/api/version").get("version"),
        "opsi_llm": {"temperature": 0},
        "ulang": ulang,
        "dataset": dataset.name,
        "dataset_versi": ds.get("versi"),
        "jumlah_instruksi": len(ds.get("items", [])),
        "peninjau": ds.get("peninjau"),
        "kode": _git(),
        "health": {"gateway": _get(f"{GATEWAY}/health"), "ai": _get(f"{AI}/health")},
        "mesin": platform.platform(),
        "prosesor": platform.processor(),
        "python": platform.python_version(),
    }


def kirim(it: dict) -> tuple[dict, int]:
    """(jawaban, latensi ms dari sisi klien). Galat jaringan menjadi {"error": ...}."""
    misi = pn.KASUS[it["kasus"]]
    ctx = {
        "mission_id": misi,
        "variant": it.get("varian") or pn.VARIAN_BAWAAN[it["kasus"]],
        "pose": {"pos": [0, 0, 0], "yaw": 0},
        "battery": 100,
    }
    t0 = time.perf_counter()
    try:
        r = requests.post(
            f"{GATEWAY}/api/v1/command",
            json={"text": it["instruksi"], "context": ctx},
            timeout=CLIENT_TIMEOUT_S,
        )
        reply = r.json()
        if r.status_code >= 400 and "error" not in reply:
            reply = {"error": {"code": f"http_{r.status_code}", "message": str(reply)[:300]}}
    except (requests.RequestException, ValueError) as e:
        reply = {"error": {"code": "client", "message": str(e)[:300]}}
    return reply, round((time.perf_counter() - t0) * 1000)


def _row(rec: dict) -> dict:
    it, reply = rec["item"], rec["reply"]
    varian = it.get("varian") or pn.VARIAN_BAWAAN[it["kasus"]]
    row = pn.nilai(it, reply, cek_skrip(reply, pn.KASUS[it["kasus"]], varian))
    err = reply.get("error")
    alasan = (err.get("message") if isinstance(err, dict) else err) or next(
        iter(reply.get("warnings") or []), ""
    )
    return {
        **row,
        "kasus": it["kasus"],
        "varian": varian,
        "ulang": rec["ulang"],
        "instruksi": it["instruksi"],
        "ms": rec["ms"],
        "alasan": alasan if not row["lulus"] else "",
    }


def nilai_folder(folder: Path) -> list[dict]:
    """Nilai detail.jsonl di folder, lalu tulis ringkasan.md dan hasil.csv. Tanpa layanan."""
    recs = [
        json.loads(ln)
        for ln in (folder / "detail.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    rows = [_row(r) for r in recs]
    cfg = json.loads((folder / "konfigurasi.json").read_text(encoding="utf-8"))
    (folder / "ringkasan.md").write_text(pn.ringkasan(rows, cfg), encoding="utf-8")
    cols = [
        "ulang",
        "id",
        "kasus",
        "varian",
        "kategori",
        "instruksi",
        "harapan",
        "status",
        "jalur",
        "skrip_valid",
        "lulus",
        "ms",
        "alasan",
    ]
    with open(folder / "hasil.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([*cols, "field_beda"])
        for r in rows:
            beda = ",".join(k for k, ok in r["field"].items() if not ok)
            w.writerow([*(r.get(c, "") for c in cols), beda])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dataset", default=str(DATASET_DIR / "instruksi_uji_v2.json"))
    ap.add_argument("--cek", action="store_true", help="periksa dataset saja")
    ap.add_argument("--ulang", type=int, default=1)
    ap.add_argument(
        "--nilai-ulang", metavar="FOLDER", help="nilai ulang hasil yang sudah tersimpan"
    )
    ap.add_argument(
        "--paksa", action="store_true", help="jalankan walau dataset bermasalah (bukan angka akhir)"
    )
    args = ap.parse_args()

    if args.nilai_ulang:
        rows = nilai_folder(Path(args.nilai_ulang))
        print(f"{len(rows)} eksekusi dinilai ulang -> {Path(args.nilai_ulang) / 'ringkasan.md'}")
        return 0

    dataset = Path(args.dataset)
    ds = json.loads(dataset.read_text(encoding="utf-8"))
    masalah, peringatan = pn.cek_dataset(ds, pn.objek_dunia, kalimat_lama(DATASET_DIR))
    for m in masalah:
        print(f"MASALAH    {m}")
    for p in peringatan:
        print(f"PERINGATAN {p}")
    print(
        f"{len(ds.get('items', []))} instruksi, {len(masalah)} masalah, "
        f"{len(peringatan)} peringatan."
    )
    if args.cek:
        return 1 if masalah else 0
    if masalah and not args.paksa:
        print("Perbaiki masalah dulu (atau --paksa untuk set lama; hasilnya bukan angka akhir).")
        return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = "v2" if ds.get("peran") == "uji_akhir" else dataset.stem.removeprefix("instruksi_")
    outdir = ROOT / "hasil_evaluasi" / f"{stamp}-{suffix}"
    outdir.mkdir(parents=True, exist_ok=True)
    cfg = konfigurasi(ds, dataset, args.ulang)
    cfg["masalah_dataset"] = masalah
    # Panggilan pertama ikut menanggung Ollama memuat model (bisa lewat batas 10 s gateway).
    # Tidak dinilai.
    warm = {"id": "pemanasan", "kasus": "pengiriman", "instruksi": "Terbang ke depo lalu pulang"}
    reply, ms = kirim(warm)
    cfg["pemanasan"] = {
        "instruksi": warm["instruksi"],
        "status": reply.get("status", "error"),
        "ms": ms,
    }
    (outdir / "konfigurasi.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Model {cfg['model']} ({cfg['model_digest'] or 'digest tidak terbaca'}), "
        f"{len(ds['items'])} instruksi x {args.ulang} ulangan -> {outdir}"
    )

    n = 0
    with open(outdir / "detail.jsonl", "w", encoding="utf-8") as det:
        for rep in range(1, args.ulang + 1):
            for it in ds["items"]:
                reply, ms = kirim(it)
                det.write(
                    json.dumps(
                        {"ulang": rep, "item": it, "reply": reply, "ms": ms}, ensure_ascii=False
                    )
                    + "\n"
                )
                det.flush()
                n += 1
                print(
                    f"[{n:3}] u{rep} {it['id']:6} {reply.get('status', 'error')!s:<20} {ms:6} ms  "
                    f"{it['instruksi']}"
                )
    rows = nilai_folder(outdir)
    lulus = sum(r["lulus"] for r in rows)
    print(f"\nSelesai: {n} eksekusi, {lulus} lulus. Ringkasan: {outdir / 'ringkasan.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
