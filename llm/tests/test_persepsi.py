"""Persepsi: pemeriksaan Dataset beku, data.yaml, tabel mAP, pemilihan bobot (tanpa YOLO, torch)."""

import json

import pytest
from persepsi import dataset as ds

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


def make_dataset(root, items, classes=CLASSES, plan_hash="8a0ad7ef", skip_label=(), version="v1"):
    """Dataset tiruan berbentuk ekspor ?export=1: images/, labels/, manifest.json."""
    for it in items:
        img = root / it["file"]
        img.parent.mkdir(parents=True, exist_ok=True)
        img.write_bytes(b"\xff\xd8 jpeg tiruan")
        if it["file"] in skip_label:
            continue
        lbl = root / it["file"].replace("images/", "labels/").replace(".jpg", ".txt")
        lbl.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{classes.index(lab['cls'])} 0.5 0.5 0.1 0.1" for lab in it["labels"]]
        lbl.write_text("\n".join(lines) + "\n", encoding="utf-8")
    groups = {it["group"]: it["split"] for it in items}
    manifest = {
        "dataset_version": version,
        "plan_hash": plan_hash,
        "classes": classes,
        "groups": groups,
        "items": items,
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def item(split, group, n, *labels):
    return {
        "file": f"images/{split}/{group}_{n}.jpg",
        "split": split,
        "group": group,
        "labels": [{"cls": c} for c in labels],
    }


GOOD = [
    item("train", "m5_inspeksi_gedung_1001", 0, "building", "defect", "defect"),
    item("train", "m1_sar_hutan_1002", 0, "person", "smoke"),
    item("val", "m5_inspeksi_gedung_2001", 0, "defect"),
    item("test", "m5_inspeksi_jembatan_3001", 0, "defect", "obstacle"),
]


def test_good_dataset_has_no_problems_and_counts_instances(tmp_path):
    report = ds.check_dataset(make_dataset(tmp_path, GOOD))

    assert report["problems"] == []
    assert report["plan_hash"] == "8a0ad7ef"
    assert report["splits"]["train"]["images"] == 2
    assert report["splits"]["train"]["instances"]["defect"] == 2
    assert report["splits"]["test"]["instances"]["obstacle"] == 1
    assert report["splits"]["val"]["groups"] == 1


@pytest.mark.parametrize(
    ("version", "plan_hash"), [("v1", "8a0ad7ef"), ("v2", "fb14da6f"), ("v3", "ae8cff15")]
)
def test_known_frozen_dataset_gives_no_hash_warning(tmp_path, version, plan_hash):
    report = ds.check_dataset(make_dataset(tmp_path, GOOD, plan_hash=plan_hash, version=version))

    assert report["version"] == version
    assert report["warnings"] == []


def test_hash_not_matching_its_version_is_a_warning(tmp_path):
    report = ds.check_dataset(make_dataset(tmp_path, GOOD, plan_hash="fb14da6f", version="v1"))

    assert any("fb14da6f" in w and "v1" in w for w in report["warnings"])


def test_weights_file_follows_dataset_version():
    assert ds.weights_for("v3").as_posix() == "models/dronelab_v3.onnx"
    assert ds.TRAINED_WEIGHTS == ds.weights_for(ds.CURRENT_VERSION)


def test_building_in_two_splits_is_a_problem(tmp_path):
    leak = GOOD + [item("test", "m5_inspeksi_gedung_1001", 1, "defect")]
    report = ds.check_dataset(make_dataset(tmp_path, leak))

    assert any("m5_inspeksi_gedung_1001" in p for p in report["problems"])


def test_duplicate_manifest_entries_are_a_warning_not_a_problem(tmp_path):
    dup = GOOD + [GOOD[0]]
    report = ds.check_dataset(make_dataset(tmp_path, dup))

    assert report["problems"] == []
    assert any("m5_inspeksi_gedung_1001_0" in w for w in report["warnings"])
    assert report["splits"]["train"]["images"] == 2  # dihitung dari berkas, bukan dari manifest


def test_other_class_order_is_a_problem(tmp_path):
    swapped = ["fire", "person"] + CLASSES[2:]
    report = ds.check_dataset(make_dataset(tmp_path, GOOD, classes=swapped))

    assert any("kelas" in p.lower() for p in report["problems"])


def test_image_without_label_file_is_a_problem(tmp_path):
    report = ds.check_dataset(make_dataset(tmp_path, GOOD, skip_label={GOOD[1]["file"]}))

    assert any("m1_sar_hutan_1002_0" in p for p in report["problems"])


def test_data_yaml_points_at_the_dataset_with_classes_in_order(tmp_path):
    root = make_dataset(tmp_path / "v1", GOOD)
    out = ds.write_data_yaml(root, tmp_path / "data.yaml")
    text = out.read_text(encoding="utf-8")

    assert f"path: {root.resolve().as_posix()}" in text
    assert (
        "train: images/train" in text and "val: images/val" in text and "test: images/test" in text
    )
    assert "nc: 9" in text
    assert (
        "names: [person, fire, smoke, landmark, dropzone, defect, building, obstacle, target]"
        in text
    )


def test_map_table_lists_every_class_with_test_instances():
    per_class = {c: (0.5, 0.25) for c in CLASSES}
    counts = {c: 3 for c in CLASSES}
    counts["fire"] = 0
    table = ds.map_table(CLASSES, per_class, counts, overall=(0.6, 0.3))

    assert "| semua | 24 | 0.600 | 0.300 |" in table
    assert "| defect | 3 | 0.500 | 0.250 |" in table
    assert "| fire | 0 | - | - |" in table  # tanpa contoh uji, mAP tidak bermakna


@pytest.mark.parametrize(
    ("env", "has_onnx", "expected"),
    [
        ("lain.pt", True, "lain.pt"),
        (None, True, "models/dronelab_v3.onnx"),
        (None, False, "yolov8n.pt"),
    ],
)
def test_default_weights(tmp_path, env, has_onnx, expected):
    if has_onnx:
        (tmp_path / "models").mkdir()
        (tmp_path / "models" / "dronelab_v3.onnx").write_bytes(b"onnx")
    got = ds.default_weights(env, tmp_path)

    assert got == (str(tmp_path / expected) if expected.startswith("models") else expected)
