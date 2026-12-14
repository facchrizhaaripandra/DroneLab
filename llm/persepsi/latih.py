"""Latih YOLOv8n pada Dataset beku, ukur mAP per kelas pada gedung uji, dan ekspor ONNX.

Jalankan dari folder llm/ dengan venv yang punya torch (GPU disarankan) dan ultralytics:

    python -m persepsi.latih --data D:/yolo/v2 --runs D:/yolo/runs

Nama keluaran mengikuti dataset_version di manifest (vN): llm/models/dronelab_vN.onnx (v2 dipakai
/detect), llm/hasil_persepsi/vN.json dan vN.md (mAP), folder run <runs>/vN.
"""

import argparse
import json
import platform
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from persepsi.dataset import CLASSES, check_dataset, map_table, weights_for, write_data_yaml

LLM = Path(__file__).resolve().parents[1]
RESULTS = LLM / "hasil_persepsi"

DATA_NOTE_V1 = """
## Catatan data

Eksportir memberi label pada semua objek di dalam bingkai kamera; hanya asap yang dihitung
menghalangi. Objek di balik gedung dan cacat di sisi dinding yang membelakangi kamera tetap diberi
label, padahal tidak tampak. Ukuran kasarnya, label cacat karat yang kotaknya memuat piksel berwarna
karat (mode normal): {seen}. Karena itu mAP `defect` di atas lebih menggambarkan label yang tidak
tampak daripada kemampuan model; angka kelas ini baru bermakna setelah eksportir memeriksa halangan
pandangan.

Kotak `dropzone` tidak jatuh pada penanda yang tampak (6 gambar diperiksa mata: tanah kosong atau
dinding gedung; di satu gambar lingkaran putih titik antar terlihat tetapi tidak berlabel). Posisi
label dropzone di eksportir tampaknya tidak sama dengan posisi yang digambar, jadi mAP `dropzone`
belum bermakna.
"""

DATA_NOTE = """
## Catatan data

Sejak v2 eksportir hanya memberi label objek yang terlihat: objek di balik gedung, rintangan,
pohon, atau jembatan, dan cacat di sisi gedung yang membelakangi kamera, tidak diberi label; kotak
`dropzone` adalah cincin penanda yang digambar di tanah. Pemeriksaan kasar, label cacat karat yang
kotaknya memuat piksel berwarna karat (mode normal): {seen}.
"""


def per_class(metrics) -> dict:
    """{kelas: (mAP50, mAP50-95)} untuk kelas yang punya contoh di split yang diuji."""
    box = metrics.box
    return {
        CLASSES[int(c)]: (float(box.ap50[i]), float(box.ap[i]))
        for i, c in enumerate(box.ap_class_index)
    }


def evaluate(model, data_yaml, split, **kw) -> dict:
    m = model.val(data=str(data_yaml), split=split, plots=False, verbose=False, **kw)
    return {
        "map50": float(m.box.map50),
        "map50_95": float(m.box.map),
        "per_class": per_class(m),
        "ms": round(float(m.speed["inference"]), 1),
    }


def _version(pkg: str):
    try:
        from importlib.metadata import version

        return version(pkg)
    except Exception:
        return None


def rust_visibility(root) -> dict:
    """Per split: label cacat karat (mode normal) dan yang kotaknya memuat >= 3 piksel karat.

    Cacat karat digambar polos 0xb5532a, jadi warnanya mudah dikenali; retak (hitam) mirip jendela,
    jadi tidak diukur. Ini perkiraan kasar berapa label cacat yang benar-benar tampak di gambar.
    """
    import cv2
    import numpy as np

    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    out = {}
    for it in manifest["items"]:
        labels = [lab for lab in it["labels"] if lab.get("sub") == "karat"]
        if it.get("thermal") or not labels:
            continue
        hsv = cv2.cvtColor(cv2.imread(str(root / it["file"])), cv2.COLOR_BGR2HSV)
        h, w = hsv.shape[:2]
        row = out.setdefault(it["split"], {"label": 0, "terlihat": 0})
        for lab in labels:
            cx, cy, bw, bh = lab["box"]
            x0, x1 = max(0, int((cx - bw / 2) * w) - 1), int((cx + bw / 2) * w) + 2
            y0, y1 = max(0, int((cy - bh / 2) * h) - 1), int((cy + bh / 2) * h) + 2
            p = hsv[y0:y1, x0:x1].reshape(-1, 3)
            rust = int(np.count_nonzero((p[:, 0] <= 20) & (p[:, 1] > 110) & (p[:, 2] > 90)))
            row["label"] += 1
            row["terlihat"] += rust >= 3
    return {s: out[s] for s in ("train", "val", "test") if s in out}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--data", required=True, help="folder Dataset beku yang sudah diekstrak")
    ap.add_argument("--runs", required=True, help="folder kerja Ultralytics (di luar repo)")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--base", default="yolov8n.pt", help="bobot awal (COCO)")
    ap.add_argument("--device", default="0", help="0 = GPU pertama, cpu = tanpa GPU")
    ap.add_argument(
        "--tanpa-latih",
        action="store_true",
        help="pakai <runs>/vN/weights/best.pt yang sudah ada: hanya evaluasi dan ekspor ONNX",
    )
    args = ap.parse_args(argv)

    report = check_dataset(args.data)
    for w in report["warnings"]:
        print(f"Peringatan: {w}")
    if report["problems"]:
        sys.exit("Dataset tidak bisa dipakai:\n- " + "\n- ".join(report["problems"]))

    import torch
    import ultralytics
    from ultralytics import YOLO

    version = report["version"] or "v1"
    runs = Path(args.runs)
    data_yaml = write_data_yaml(args.data, runs / f"data_{version}.yaml")
    best = runs / version / "weights" / "best.pt"
    info_path = runs / version / "pelatihan.json"
    if not args.tanpa_latih:
        t0 = time.time()
        model = YOLO(args.base)
        model.train(
            data=str(data_yaml),
            epochs=args.epochs,
            imgsz=args.imgsz,
            batch=args.batch,
            seed=args.seed,
            deterministic=True,
            device=args.device,
            workers=2,
            project=str(runs),
            name=version,
            exist_ok=True,
            verbose=False,
        )
        info = {
            "base": Path(args.base).name,
            "epochs": args.epochs,
            "batch": args.batch,
            "imgsz": args.imgsz,
            "seed": args.seed,
            "deterministic": True,
            "menit": round((time.time() - t0) / 60, 1),
            "gpu": torch.cuda.get_device_name(0)
            if torch.cuda.is_available() and args.device != "cpu"
            else None,
        }
        info_path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    info = json.loads(info_path.read_text(encoding="utf-8"))

    trained = YOLO(str(best))
    val = evaluate(trained, data_yaml, "val", device=args.device)
    test = evaluate(trained, data_yaml, "test", device=args.device)

    # Gambar simulator 640x360: ONNX berbentuk tetap 384x640 (360 dibulatkan ke kelipatan stride 32)
    # lebih cepat dan lebih akurat di data uji daripada 640x640 berbingkai (mAP50 0,541 vs 0,524).
    onnx_shape = [384, args.imgsz]
    onnx_path = Path(trained.export(format="onnx", imgsz=onnx_shape, simplify=True))
    weights = weights_for(version)
    target = LLM / weights
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(onnx_path, target)
    test_onnx = evaluate(
        YOLO(str(target), task="detect"), data_yaml, "test", device="cpu", imgsz=onnx_shape, batch=1
    )

    counts = report["splits"]["test"]["instances"]
    record = {
        "dibuat": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": {
            "version": report["version"],
            "plan_hash": report["plan_hash"],
            "splits": report["splits"],
            "warnings": report["warnings"],
        },
        "pelatihan": info,
        "lingkungan": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "ultralytics": ultralytics.__version__,
            "onnxruntime": _version("onnxruntime"),
        },
        "val": val,
        "test": test,
        "test_onnx": test_onnx,
        "onnx": {
            "path": weights.as_posix(),
            "bytes": target.stat().st_size,
            "input": [1, 3, *onnx_shape],
        },
        "karat_terlihat": rust_visibility(args.data),
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{version}.json").write_text(
        json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    val_counts = report["splits"]["val"]["instances"]
    vis = record["karat_terlihat"]
    groups = {s: report["splits"][s]["groups"] for s in ("val", "test")}
    seen = ", ".join(f"{s} {v['terlihat']}/{v['label']}" for s, v in vis.items())
    warn = "; ".join(report["warnings"])
    md = (
        f"# Persepsi: YOLOv8n pada Dataset beku {version}\n\n"
        f"Dataset `{report['plan_hash']}`, seed {info['seed']}, {info['epochs']} epoch, "
        f"imgsz {info['imgsz']}, {info['gpu'] or 'CPU'}, {info['menit']} menit. "
        f"Dibuat oleh `python -m persepsi.latih` (catatan lengkap: `{version}.json`).\n\n"
        f"## Uji: {groups['test']} gedung yang tidak dipakai latih atau validasi\n\n"
        f"Bobot yang dipakai `/detect`: ONNX {onnx_shape[0]}x{onnx_shape[1]} di onnxruntime CPU, "
        f"{test_onnx['ms']:.0f} ms per gambar.\n\n"
        + map_table(
            CLASSES, test_onnx["per_class"], counts, (test_onnx["map50"], test_onnx["map50_95"])
        )
        + f"\nBobot PyTorch pada split yang sama: mAP50 {test['map50']:.3f}, "
        f"mAP50-95 {test['map50_95']:.3f}.\n\n"
        f"## Validasi: {groups['val']} gedung\n\n"
        + map_table(CLASSES, val["per_class"], val_counts, (val["map50"], val["map50_95"]))
        + (DATA_NOTE_V1 if version == "v1" else DATA_NOTE).format(seen=seen)
        + (f"\nPeringatan dataset: {warn}.\n" if warn else "")
    )
    (RESULTS / f"{version}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
