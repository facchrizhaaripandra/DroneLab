"""Latih dan uji pengklasifikasi jenis cacat (retak/karat) pada Dataset beku v3.

Jalankan dari folder llm/ dengan venv layanan (numpy, opencv; ultralytics untuk kotak YOLO):

    python -m persepsi.latih_jenis latih --data D:/yolo/v3
    python -m persepsi.latih_jenis uji --data D:/yolo/v3

latih: fitur dari kotak ground truth split latih, L2 dan suhu dipilih di split validasi, bobot ke
models/jenis_v3.json. Split uji tidak dibuka.
uji: split uji, sekali di akhir. (a) kotak ground truth, (b) kotak hasil YOLO dronelab_v3.onnx yang
cocok dengan cacat ground truth (IoU >= 0,5). Laporan ke hasil_persepsi/v3-jenis.json dan .md.
"""

import argparse
import json
import math
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from persepsi import jenis
from persepsi.dataset import FROZEN_HASHES, check_dataset, weights_for

LLM = Path(__file__).resolve().parents[1]
RESULTS = LLM / "hasil_persepsi"
IOU_MATCH = 0.5
YOLO_CONF = 0.4  # ambang yang sama dengan /detect


def gt_defects(root, split):
    """[(berkas, kotak xyxy piksel, sub, foto panas)] semua label defect di split itu."""
    import cv2

    manifest = json.loads((Path(root) / "manifest.json").read_text(encoding="utf-8"))
    out, seen = [], set()
    for it in manifest["items"]:
        if it["split"] != split or it["file"] in seen:
            continue
        seen.add(it["file"])
        defects = [o for o in it["labels"] if o["cls"] == "defect"]
        if not defects:
            continue
        img = cv2.imread(str(Path(root) / it["file"]))
        h, w = img.shape[:2]
        for o in defects:
            cx, cy, bw, bh = o["box"]
            box = [(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h]
            out.append((it["file"], box, o["sub"], bool(it.get("thermal"))))
    return out


def feature_matrix(root, rows):
    import cv2

    cache, xs = {}, []
    for file, box, _, _ in rows:
        if file not in cache:
            cache = {file: cv2.imread(str(Path(root) / file))}
        xs.append(jenis.features(cache[file], box))
    return np.array(xs), np.array([jenis.KINDS.index(r[2]) for r in rows], float)


def check_v3(root):
    report = check_dataset(root)
    if report["problems"] or report["plan_hash"] != FROZEN_HASHES["v3"]:
        sys.exit(f"Bukan Dataset beku v3 yang utuh: {report['problems'] or report['plan_hash']}")


def cmd_latih(args):
    check_v3(args.data)
    tr, va = gt_defects(args.data, "train"), gt_defects(args.data, "val")
    x, y = feature_matrix(args.data, tr)
    xv, yv = feature_matrix(args.data, va)
    clf = jenis.train(x, y, xv, yv)
    pv = clf.proba(xv)
    thermal = np.array([r[3] for r in va])
    clf.info.update(
        dataset="v3 " + FROZEN_HASHES["v3"],
        val_acc_normal=round(float(np.mean((pv[~thermal] >= 0.5) == (yv[~thermal] == 1))), 4),
        val_acc_panas=round(float(np.mean((pv[thermal] >= 0.5) == (yv[thermal] == 1))), 4),
        val_ece=round(ece(pv, yv), 4),
        val_ece_tanpa_kalibrasi=round(ece(_raw(clf, xv), yv), 4),
    )
    out = LLM / jenis.WEIGHTS_FILE
    clf.save(out)
    print(json.dumps(clf.info, indent=1))
    print(f"Bobot: {out}")


def _raw(clf, x):
    return 1.0 / (1.0 + np.exp(-clf.logits(x)))


def ece(p, y, bins=5):
    """Expected calibration error untuk keyakinan jenis yang dipilih."""
    conf = np.maximum(p, 1 - p)
    right = (p >= 0.5) == (y == 1)
    edges = np.linspace(0.5, 1.0, bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (conf >= lo) & ((conf < hi) if hi < 1.0 else (conf <= hi))
        if m.any():
            total += m.mean() * abs(conf[m].mean() - right[m].mean())
    return float(total)


def wilson(k, n, z=1.96):
    """Selang kepercayaan 95 % Wilson untuk proporsi k/n."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - r), min(1.0, c + r))


def summary(truth, pred, conf, thermal):
    """Akurasi, confusion matrix (baris = sebenarnya), angka per mode kamera."""
    truth, pred, conf, thermal = (np.asarray(a) for a in (truth, pred, conf, thermal))
    right = truth == pred
    cm = {t: {p: int(np.sum((truth == t) & (pred == p))) for p in jenis.KINDS} for t in jenis.KINDS}
    k, n = int(right.sum()), len(truth)
    lo, hi = wilson(k, n)
    part = {}
    for name, m in (("normal", ~thermal), ("panas", thermal)):
        part[name] = {"benar": int(right[m].sum()), "n": int(m.sum())}
    return {
        "benar": k,
        "n": n,
        "akurasi": round(k / n, 4) if n else None,
        "ci95": [round(lo, 4), round(hi, 4)],
        "confusion": cm,
        "per_mode": part,
        "keyakinan_rata": round(float(conf.mean()), 3) if n else None,
        "ece": round(ece(np.where(pred == "karat", conf, 1 - conf), truth == "karat"), 4)
        if n
        else None,
    }


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def cmd_uji(args):
    import cv2

    check_v3(args.data)
    clf = jenis.load(LLM / jenis.WEIGHTS_FILE)
    if clf is None:
        sys.exit("Bobot jenis belum ada: jalankan perintah latih dulu.")
    rows = gt_defects(args.data, "test")

    gt = {"t": [], "p": [], "c": [], "h": []}
    times = []
    images = {}
    for file, box, sub, thermal in rows:
        img = images.setdefault(file, cv2.imread(str(Path(args.data) / file)))
        t0 = time.perf_counter()
        kind, conf = clf.classify(img, box)
        times.append((time.perf_counter() - t0) * 1000)
        for k, v in zip("tpch", (sub, kind, conf, thermal), strict=True):
            gt[k].append(v)

    from ultralytics import YOLO

    weights = LLM / weights_for("v3")
    yolo = YOLO(str(weights), task="detect")
    yo = {"t": [], "p": [], "c": [], "h": []}
    missed, extra = 0, 0
    by_file = {}
    for r in rows:
        by_file.setdefault(r[0], []).append(r)
    for file, truth in by_file.items():
        img = images[file]
        res = yolo(img, conf=YOLO_CONF, verbose=False)[0]
        names = res.names
        boxes = [b.xyxy[0].tolist() for b in res.boxes if names[int(b.cls[0])] == "defect"]
        used = set()
        for _, gbox, sub, thermal in truth:
            best, bi = 0.0, None
            for i, b in enumerate(boxes):
                if i not in used and iou(gbox, b) > best:
                    best, bi = iou(gbox, b), i
            if bi is None or best < IOU_MATCH:
                missed += 1
                continue
            used.add(bi)
            kind, conf = clf.classify(img, boxes[bi])
            for k, v in zip("tpch", (sub, kind, conf, thermal), strict=True):
                yo[k].append(v)
        extra += len(boxes) - len(used)

    report = {
        "waktu": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": "v3 " + FROZEN_HASHES["v3"],
        "bobot": jenis.WEIGHTS_FILE,
        "latih": clf.info,
        "suhu": round(clf.temperature, 3),
        "kotak_gt": summary(gt["t"], gt["p"], gt["c"], gt["h"]),
        "kotak_yolo": {
            **summary(yo["t"], yo["p"], yo["c"], yo["h"]),
            "cacat_tidak_terdeteksi": missed,
            "kotak_defect_tanpa_pasangan": extra,
            "iou_min": IOU_MATCH,
            "yolo_conf": YOLO_CONF,
        },
        "waktu_ms_per_cacat": {
            "median": round(float(np.median(times)), 2),
            "p95": round(float(np.percentile(times, 95)), 2),
            "maks": round(float(np.max(times)), 2),
        },
        "cpu": platform.processor() or platform.machine(),
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "v3-jenis.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (RESULTS / "v3-jenis.md").write_text(markdown(report), encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False))


def _cm_table(s):
    lines = ["| Sebenarnya \\ AI | retak | karat |", "| --- | --- | --- |"]
    for t in jenis.KINDS:
        lines.append(f"| {t} | {s['confusion'][t]['retak']} | {s['confusion'][t]['karat']} |")
    return "\n".join(lines)


def _num(x):
    return str(x).replace(".", ",")


def _pct(x):
    return f"{x * 100:.1f} %".replace(".", ",")


def _row(name, s):
    lo, hi = s["ci95"]
    n, p = s["per_mode"]["normal"], s["per_mode"]["panas"]
    return (
        f"| {name} | {s['benar']}/{s['n']} = **{_pct(s['akurasi'])}** | {_pct(lo)} – {_pct(hi)} "
        f"| {n['benar']}/{n['n']} | {p['benar']}/{p['n']} | {_num(s['ece'])} |"
    )


def markdown(r):
    g, y = r["kotak_gt"], r["kotak_yolo"]
    t = r["waktu_ms_per_cacat"]
    info = r["latih"]
    return f"""# Jenis cacat retak/karat pada split uji Dataset beku v3

Dibuat oleh `python -m persepsi.latih_jenis uji` ({r["waktu"]}). Kontrak v0.3 bagian 4.

## Cara kerja

- YOLO tetap `dronelab_v3.onnx` (9 kelas). Tiap deteksi `defect` dipotong dengan margin 20 % lalu
  diklasifikasikan oleh `persepsi/jenis.py`.
- Fitur: kegelapan, piksel gelap di sepanjang diagonal kotak (retak = batang tipis dari sudut ke
  sudut, karat = bercak yang memenuhi kotak), bentuk piksel yang menonjol, ukuran kotak, dan warna
  (karat `0xb5532a`, beda warna kotak dan sekelilingnya). `/detect` tidak menerima mode kamera, jadi
  foto panas dikenali dari warna seluruh gambar, dan di foto panas fitur warna dimatikan (seluruh
  dinding berwarna jingga).
- Model: regresi logistik L2 (numpy saja), {info["n_train"]} cacat latih.
  L2 = {_num(info["l2"])} dan suhu T = {_num(r["suhu"])} dipilih di {info["n_val"]} cacat validasi.
  Split uji hanya dibuka sekali, untuk laporan ini.
- Validasi: akurasi {_pct(info["val_acc"])} (normal {_pct(info["val_acc_normal"])}, panas
  {_pct(info["val_acc_panas"])}); ECE sebelum kalibrasi
  {_num(info["val_ece_tanpa_kalibrasi"])}, sesudah {_num(info["val_ece"])}.

## Hasil pada split uji (16 gedung yang tidak pernah dilihat)

| Kotak | Akurasi | Selang 95 % (Wilson) | Foto normal | Foto panas | ECE |
| --- | --- | --- | --- | --- | --- |
{_row("(a) ground truth", g)}
{_row("(b) hasil YOLO", y)}

Target A: akurasi >= 85 % dengan kotak ground truth.

(b) hanya menghitung cacat yang ditemukan YOLO dengan IoU >= {_num(y["iou_min"])} pada ambang
{_num(y["yolo_conf"])}: {y["cacat_tidak_terdeteksi"]} cacat tidak terdeteksi, dan
{y["kotak_defect_tanpa_pasangan"]} kotak `defect` YOLO tidak berpasangan dengan cacat mana pun.

### (a) Confusion matrix, kotak ground truth

{_cm_table(g)}

### (b) Confusion matrix, kotak hasil YOLO

{_cm_table(y)}

## Waktu

Tambahan per cacat di CPU ({r["cpu"]}): median {_num(t["median"])} ms,
p95 {_num(t["p95"])} ms, maks {_num(t["maks"])} ms.
Batas dari A: < 15 ms per gambar.

## Catatan

- Split uji hanya 40 cacat, jadi satu jawaban = 2,5 poin. Selang 95 % di atas lebih jujur daripada
  angka tunggal, dan angka validasi ({_pct(info["val_acc"])}, 90 cacat) adalah perkiraan yang lebih
  realistis untuk gedung baru.
- Rancangan fitur (diagonal dan warna yang dimatikan di foto panas) dipilih dengan melihat
  kesalahan di split validasi, bukan di split uji. Foto panas paling lemah: validasi
  {_pct(info["val_acc_panas"])} dari 12 cacat saja.
- (b) memakai kotak YOLO yang biasanya sedikit bergeser dari kotak ground truth. Cacat yang tidak
  ditemukan YOLO tidak mendapat jenis sama sekali.
- `kind_conf` = peluang jenis yang dipilih sesudah temperature scaling, antara 0,5 dan 1. ECE
  mengukur selisih rata-rata keyakinan dengan ketepatannya; makin kecil makin baik.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("perintah", choices=["latih", "uji"])
    ap.add_argument("--data", required=True, help="folder Dataset beku v3 (manifest.json)")
    args = ap.parse_args()
    {"latih": cmd_latih, "uji": cmd_uji}[args.perintah](args)


if __name__ == "__main__":
    main()
