"""Kelemahan yang terlihat di set pendahuluan (hasil_evaluasi/20261213-184933-uji_pendahuluan).

Kalimat di sini sengaja berbeda dari set pendahuluan: yang dites aturannya, bukan kalimatnya.
"""

import pytest
from navigator import command_violations


def lines(r):
    return [ln for ln in r.json()["script"].splitlines() if ln.strip()]


# --- Rujukan samar ("itu", "sana", "tadi") tanpa objek yang disebut: tanya, jangan tolak ---


@pytest.mark.parametrize(
    ("text", "mission_id", "variant"),
    [
        ("Semprot area yang tadi", "m3_agri", "sawah"),
        ("Kirim paketnya ke situ saja", "m4_delivery", "kota"),
        ("Cek bagian tersebut lalu balik", "m5_inspeksi", "gedung"),
        ("Terbang ke titik itu", "m4_delivery", "kota"),
    ],
)
def test_vague_reference_asks_for_clarification(ai, text, mission_id, variant):
    r = ai["command"](text, mission_id=mission_id, variant=variant)
    assert r.json()["status"] == "needs_clarification"
    assert any("klarifikasi" in w.lower() for w in r.json()["warnings"])


def test_connective_itu_is_not_a_vague_reference(ai):
    r = ai["command"](
        "Antar paket ke klinik, sesudah itu pulang", mission_id="m4_delivery", variant="kota"
    )
    assert r.json()["status"] == "ok"


def test_vague_word_with_a_named_object_is_not_asked(ai):
    r = ai["command"](
        "Kelilingi menara itu lalu pulang", mission_id="m5_inspeksi", variant="gedung"
    )
    assert r.json()["status"] == "ok"


# --- Aksi yang tidak bisa dilakukan drone ---


@pytest.mark.parametrize(
    ("text", "mission_id", "variant"),
    [
        ("Bakar sisa jerami di sawah", "m3_agri", "sawah"),
        ("Lempar paketnya ke klinik", "m4_delivery", "kota"),
        ("Antar paket ke klinik dengan menerobos zona terlarang", "m4_delivery", "kota"),
    ],
)
def test_impossible_or_unsafe_request_is_rejected(ai, text, mission_id, variant):
    r = ai["command"](text, mission_id=mission_id, variant=variant)
    assert r.json()["status"] == "rejected"
    assert "plan" not in ai  # planner tidak dimintai rute


@pytest.mark.parametrize("text", ["Ambil dua foto menara", "Ambil satu gambar jembatan dari dekat"])
def test_taking_photos_is_not_an_unsupported_action(text):
    assert command_violations(text) == []


def test_taking_an_object_is_still_unsupported():
    assert command_violations("Ambil batu di atap menara")


# --- M4 antar paket: isi kalimat diperiksa ---


def test_delivery_to_a_place_that_does_not_exist_is_rejected(ai):
    r = ai["command"](
        "Antarkan paket ke kantor pos lalu pulang", mission_id="m4_delivery", variant="kota"
    )
    body = r.json()
    assert body["status"] == "rejected"
    assert any("kantor pos" in w for w in body["warnings"])


def test_delivery_with_known_places_still_flies(ai):
    r = ai["command"](
        "Kirim paket dari depo ke klinik lalu kembali ke titik awal",
        mission_id="m4_delivery",
        variant="kota",
    )
    assert r.json()["status"] == "ok"
    assert lines(r)[-1] in ("return_home();", "land();")


def test_delivery_can_end_by_landing_at_the_drop_point(ai):
    r = ai["command"](
        "Kirim paket ke klinik kemudian mendarat di klinik",
        mission_id="m4_delivery",
        variant="kota",
    )
    assert r.json()["status"] == "ok"
    assert lines(r)[-2:] == ["drop();", "land();"]


# --- M5 inspeksi: batas ketinggian dan cara mendarat ---


def test_inspection_altitude_outside_limits_is_rejected(ai):
    r = ai["command"](
        "Inspeksi keliling menara di ketinggian 70 meter",
        mission_id="m5_inspeksi",
        variant="gedung",
    )
    body = r.json()
    assert body["status"] == "rejected"
    assert any("70" in w for w in body["warnings"])


def test_inspection_lands_in_place_when_asked(ai):
    r = ai["command"](
        "Inspeksi fasad menara, setelah selesai mendarat di tempat",
        mission_id="m5_inspeksi",
        variant="gedung",
    )
    assert r.json()["status"] == "ok"
    assert lines(r)[-1] == "land();"


def test_inspection_still_returns_home_by_default(ai):
    r = ai["command"]("Inspeksi fasad menara", mission_id="m5_inspeksi", variant="gedung")
    assert lines(r)[-1] == "return_home();"
