"""Pertanyaan tentang cacat yang sudah dilihat AI ("ada berapa karat di sisi utara?").

Sumbernya hanya context.detections (bentuk progress.detections, kontrak v0.3 bagian 3), tidak pernah
kunci jawaban config.mission.defects.
"""

import dronelab_adapter as adapter
import pytest
import tanya_deteksi as td
from fastapi import FastAPI
from fastapi.testclient import TestClient

STRUCT = {"x": 35.0, "z": 10.0, "w": 16, "d": 12, "y0": 0, "y1": 20}


def det(x, y, z, kind, kind_conf=0.9, marked=True, conf=0.8):
    return {
        "world_pos": [x, y, z],
        "kind": kind,
        "kind_conf": kind_conf,
        "conf": conf,
        "marked": marked,
    }


DETS = [
    det(35, 4, 3.9, "karat"),  # utara (z kecil = -z)
    det(30, 15, 3.9, "karat", marked=False),  # utara
    det(43.1, 4, 12, "retak"),  # timur
    det(35, 14, 16.1, "retak", marked=False),  # selatan
    det(26.9, 8, 9, "karat", kind_conf=0.55),  # barat
    det(27, 3, 11, None, kind_conf=None),  # barat, jenis belum diketahui
]


@pytest.mark.parametrize(
    "text",
    [
        "Ada berapa karat di sisi utara?",
        "berapa retak yang sudah ditemukan",
        "Di mana saja cacatnya?",
        "Cacat apa saja yang belum ditandai?",
        "sebutkan kerusakan di sisi timur",
    ],
)
def test_questions_about_defects_are_recognised(text):
    assert td.is_question(text)


@pytest.mark.parametrize(
    "text",
    [
        "Foto karat di sisi utara",
        "Inspeksi sisi depan gedung dari ketinggian 15 meter lalu pulang",
        "terbang ke menara lalu foto",
        "berapa baterai sekarang?",
    ],
)
def test_commands_and_other_questions_are_not(text):
    assert not td.is_question(text)


@pytest.mark.parametrize(
    "pos, side",
    [
        ([35, 5, 3.9], "utara"),
        ([35, 5, 16.1], "selatan"),
        ([43.1, 5, 10], "timur"),
        ([26.9, 5, 10], "barat"),
    ],
)
def test_side_follows_simulator_faces(pos, side):
    """Sama dengan src/worldconfig.js: N = -z, S = +z, E = +x, W = -x."""
    assert td.side_of(pos, STRUCT) == side


def test_counts_one_kind_on_one_side():
    a = td.answer("Ada berapa karat di sisi utara?", DETS, STRUCT)
    assert a.startswith("Menurut deteksi AI di run ini: 2 karat di sisi utara")
    assert "1 sudah ditandai, 1 belum" in a


def test_overview_counts_every_detection_and_flags_unsure_kinds():
    a = td.answer("Di mana saja cacatnya?", DETS, STRUCT)
    assert "6 cacat" in a
    assert "karat 3" in a and "retak 2" in a
    assert "2 cacat jenisnya belum pasti" in a  # kind_conf 0,55 masih dihitung karat, tapi disebut


def test_unmarked_filter():
    a = td.answer("Cacat apa saja yang belum ditandai?", DETS, STRUCT)
    assert "2 cacat yang belum ditandai" in a


def test_unsure_kind_is_not_counted_for_that_kind():
    dets = [det(35, 4, 3.9, "karat", kind_conf=0.3), det(36, 4, 3.9, "karat", kind_conf=0.95)]
    assert "1 karat" in td.answer("berapa karat?", dets, STRUCT)


def test_no_detection_yet():
    assert "Belum ada cacat yang terdeteksi AI" in td.answer("berapa karat?", [], STRUCT)


def test_without_detection_data_it_says_so():
    assert "belum dikirim" in td.answer("berapa karat?", None, STRUCT)


def client():
    app = FastAPI()
    app.include_router(adapter.router)
    return TestClient(app)


def world_with_answer_key():
    world = adapter.load_scene({"mission_id": "m5_inspeksi", "variant": "gedung-acak"})[1]
    assert world["config"]["mission"]["defects"]  # kunci jawaban ada di dunia
    return world


def test_command_answers_from_detections_without_script_or_llm(monkeypatch):
    def no_llm(*a, **k):
        raise AssertionError("pertanyaan deteksi tidak boleh ke LLM")

    monkeypatch.setattr(adapter, "call_ollama", no_llm)
    world = world_with_answer_key()
    s = world["config"]["mission"]["structure"]
    dets = [det(s["x"], 4, s["z"] - s["d"] / 2 - 0.1, "karat")]
    body = {
        "text": "Ada berapa karat di sisi utara?",
        "context": {
            "mission_id": "m5_inspeksi",
            "variant": "gedung-acak",
            "world": world,
            "detections": dets,
        },
    }
    r = client().post("/command", json=body).json()
    assert r["status"] == "ok"
    assert r["script"] == ""
    assert r["mode"] == "answer"
    assert r["answer"].startswith("Menurut deteksi AI di run ini: 1 karat di sisi utara")
    assert r["warnings"][0] == r["answer"]  # simulator sekarang menampilkan warnings di log editor


def test_command_never_counts_the_answer_key(monkeypatch):
    monkeypatch.setattr(adapter, "call_ollama", lambda *a, **k: None)
    world = world_with_answer_key()
    body = {
        "text": "berapa cacat yang sudah ditemukan?",
        "context": {"mission_id": "m5_inspeksi", "variant": "gedung-acak", "world": world},
    }
    r = client().post("/command", json=body).json()
    assert r["mode"] == "answer"
    assert "belum dikirim" in r["answer"]
    n = len(world["config"]["mission"]["defects"])
    assert f"{n} cacat" not in r["answer"]
