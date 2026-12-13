"""Dataset beku simulator (?export=1): pemeriksaan, data.yaml, tabel mAP, bobot bawaan layanan.

Tanpa torch dan ultralytics, jadi bisa diuji di CI dan dipakai dari llm/main.py.
"""

import json
from collections import Counter
from pathlib import Path

# Urutan kelas = LABELS di DSL simulator = indeks YOLO di Dataset beku (sama di v1 dan v2).
CLASSES = [
    "person",
    "fire",
    "smoke",
    "landmark",
    "dropzone",
    "defect",
    "building",
    "obstacle",
    "target",
]
SPLITS = ("train", "val", "test")
# Sidik rencana tiap Dataset beku. v2: label hanya objek yang terlihat, kotak dropzone = penanda.
# v3: tiap misi punya gedung di tiap split, foto M5 ke cacat dan foto M1 ke api (mode panas).
FROZEN_HASHES = {"v1": "8a0ad7ef", "v2": "fb14da6f", "v3": "ae8cff15"}
CURRENT_VERSION = "v3"


def weights_for(version: str) -> Path:
    """Bobot ONNX hasil latih pada Dataset beku `version`, relatif terhadap folder llm/."""
    return Path("models") / f"dronelab_{version}.onnx"


TRAINED_WEIGHTS = weights_for(CURRENT_VERSION)
COCO_WEIGHTS = "yolov8n.pt"


def check_dataset(root) -> dict:
    """Periksa ekspor: urutan kelas, satu gedung hanya di satu split, tiap gambar punya label.

    problems = alasan dataset tidak boleh dipakai; warnings = catatan yang tidak menghalangi.
    Jumlah gambar dan objek dihitung dari berkas di disk (manifest bisa memuat entri ganda).
    """
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    problems, warnings = [], []

    classes = manifest.get("classes")
    if classes != CLASSES:
        problems.append(f"Urutan kelas berbeda dari {CLASSES}: {classes}")
        classes = classes or CLASSES

    split_of = {}
    for it in manifest["items"]:
        split_of.setdefault(it["group"], set()).add(it["split"])
    for group, splits in sorted(split_of.items()):
        if len(splits) > 1:
            problems.append(f"Gedung {group} ada di lebih dari satu split: {sorted(splits)}")

    dup = [f for f, n in Counter(it["file"] for it in manifest["items"]).items() if n > 1]
    if dup:
        names = ", ".join(Path(f).stem for f in sorted(dup)[:4])
        warnings.append(f"{len(dup)} entri manifest ganda (berkas di ZIP tertimpa): {names}")

    splits = {}
    for split in SPLITS:
        images = sorted((root / "images" / split).glob("*.jpg"))
        inst = Counter()
        for img in images:
            lbl = root / "labels" / split / (img.stem + ".txt")
            if not lbl.exists():
                problems.append(f"Gambar tanpa label: {split}/{img.stem}")
                continue
            for line in lbl.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    inst[classes[int(line.split()[0])]] += 1
        groups = {g for g, s in split_of.items() if s == {split}}
        splits[split] = {
            "images": len(images),
            "groups": len(groups),
            "instances": {c: inst.get(c, 0) for c in classes},
        }

    version, plan_hash = manifest.get("dataset_version"), manifest.get("plan_hash")
    if FROZEN_HASHES.get(version) != plan_hash:
        known = ", ".join(f"{v} {h}" for v, h in FROZEN_HASHES.items())
        warnings.append(f"Sidik rencana {plan_hash} bukan Dataset beku {version} ({known})")
    return {
        "version": version,
        "plan_hash": plan_hash,
        "splits": splits,
        "problems": problems,
        "warnings": warnings,
    }


def write_data_yaml(root, out) -> Path:
    """data.yaml untuk Ultralytics dengan path mutlak (data.yaml di ZIP memakai 'path: .')."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"path: {Path(root).resolve().as_posix()}\n"
        "train: images/train\nval: images/val\ntest: images/test\n"
        f"nc: {len(CLASSES)}\nnames: [{', '.join(CLASSES)}]\n",
        encoding="utf-8",
    )
    return out


def map_table(names, per_class: dict, counts: dict, overall) -> str:
    """Tabel Markdown mAP50 dan mAP50-95 per kelas. Kelas tanpa contoh uji ditulis '-'."""
    rows = [
        "| Kelas | Objek uji | mAP50 | mAP50-95 |",
        "|---|---:|---:|---:|",
        f"| semua | {sum(counts.values())} | {overall[0]:.3f} | {overall[1]:.3f} |",
    ]
    for c in names:
        if counts.get(c, 0) == 0:
            rows.append(f"| {c} | 0 | - | - |")
        else:
            m50, m5095 = per_class[c]
            rows.append(f"| {c} | {counts[c]} | {m50:.3f} | {m5095:.3f} |")
    return "\n".join(rows) + "\n"


def default_weights(env_value: str | None, llm_dir) -> str:
    """YOLO_MODEL_PATH bila diisi, lalu models/dronelab_v3.onnx, lalu yolov8n.pt (COCO)."""
    if env_value:
        return env_value
    trained = Path(llm_dir) / TRAINED_WEIGHTS
    return str(trained) if trained.exists() else COCO_WEIGHTS
