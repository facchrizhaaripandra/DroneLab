"""Set uji v2 tiga misi: pemeriksaan dataset dan penilaian jawaban /command.

Tanpa Ollama dan gateway.
"""

import copy
import json

import penilaian as pn
import pytest
from conftest import LLM


def item(id_, kasus="pengiriman", kategori="valid", instruksi=None, varian=None, **harapan):
    status = pn.HARAPAN_STATUS[kategori]
    h = {"status": status, **harapan}
    if kategori == "valid":
        h = {
            "status": "ok",
            "target_ids": ["DEPO", "KLINIK"],
            "pattern": "single_view",
            "altitude_m": None,
            "return_policy": "return_home",
            "land_at": None,
            "aksi": "antar",
            **harapan,
        }
    it = {
        "id": id_,
        "kasus": kasus,
        "varian": varian or pn.VARIAN_BAWAAN[kasus],
        "kategori": kategori,
        "instruksi": instruksi or f"kalimat {id_}",
        "harapan": h,
    }
    if kategori == "invalid":
        it["jenis_invalid"] = harapan.pop("jenis", "objek")
        it["harapan"] = {"status": "rejected"}
    return it


OBJEK = {
    ("m3_agri", "sawah"): {"SAWAH", "LARANGAN_SEMPROT_1"},
    ("m4_delivery", "kota"): {"DEPO", "KLINIK"},
    ("m5_inspeksi", "gedung"): {"STRUKTUR"},
    ("m5_inspeksi", "jembatan"): {"STRUKTUR"},
}


def objek(misi, varian):
    return OBJEK.get((misi, varian))


def full_set():
    """48 item yang memenuhi kuota: 8 valid, 4 ambigu, 4 invalid per misi."""
    out = []
    valid_harapan = {
        "penyiraman": {"target_ids": ["SAWAH"], "pattern": "sweep", "aksi": "semprot"},
        "pengiriman": {},
        "inspeksi": {"target_ids": ["STRUKTUR"], "pattern": "orbit", "aksi": "foto"},
    }
    for kasus, k in (("penyiraman", "S"), ("pengiriman", "P"), ("inspeksi", "I")):
        out += [item(f"{k}2-V{i}", kasus, **valid_harapan[kasus]) for i in range(1, 9)]
        out += [item(f"{k}2-A{i}", kasus, "ambigu") for i in range(1, 5)]
        out += [
            item(f"{k}2-X{i}", kasus, "invalid", jenis=j)
            for i, j in enumerate(("objek", "batas", "aksi", "objek"), 1)
        ]
    return {"versi": 2, "items": out, "peninjau": [{"nama": "Ani", "tanggal": "2026-12-20"}]}


def test_complete_set_has_no_problems():
    masalah, _ = pn.cek_dataset(full_set(), objek)
    assert masalah == []


def test_quota_per_mission_is_checked():
    ds = full_set()
    ds["items"] = [it for it in ds["items"] if it["id"] != "P2-A4"]
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("pengiriman" in m and "ambigu" in m and "3" in m for m in masalah)


def test_target_must_exist_in_the_chosen_world():
    ds = full_set()
    ds["items"][0]["harapan"]["target_ids"] = ["KEBUN_JAGUNG"]
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-V1" in m and "KEBUN_JAGUNG" in m for m in masalah)


def test_unknown_world_variant_is_a_problem():
    ds = full_set()
    ds["items"][0]["varian"] = "kebun"
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-V1" in m and "kebun" in m for m in masalah)


def test_expected_status_must_follow_category():
    ds = full_set()
    ds["items"][8]["harapan"]["status"] = "rejected"  # S2-A1 ambigu
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-A1" in m and "needs_clarification" in m for m in masalah)


def test_invalid_items_need_a_kind():
    ds = full_set()
    ds["items"][12]["jenis_invalid"] = "lain"
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-X1" in m and "jenis_invalid" in m for m in masalah)


def test_duplicate_ids_and_sentences_are_problems():
    ds = full_set()
    ds["items"][1]["id"] = "S2-V1"
    ds["items"][3]["instruksi"] = "  Kalimat S2-V3!"
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-V1" in m and "ganda" in m for m in masalah)
    assert any("S2-V4" in m and "S2-V3" in m for m in masalah)


def test_sentence_copied_from_an_older_set_is_a_problem():
    ds = full_set()
    ds["items"][0]["instruksi"] = (
        "Semprot seluruh petak sawah di ketinggian 5 meter lalu kembali ke H"
    )
    lama = {pn.normal("Semprot seluruh petak sawah di ketinggian 5 meter lalu kembali ke H.")}
    masalah, _ = pn.cek_dataset(ds, objek, kalimat_lama=lama)
    assert any("S2-V1" in m and "set lama" in m for m in masalah)


def test_unreviewed_set_only_warns():
    ds = full_set()
    ds["peninjau"] = [{"nama": "[ISI]", "tanggal": "[ISI]"}]
    masalah, peringatan = pn.cek_dataset(ds, objek)
    assert masalah == []
    assert any("peninjau" in p for p in peringatan)


def test_altitude_outside_limits_is_a_problem_for_valid_items():
    ds = full_set()
    ds["items"][0]["harapan"]["altitude_m"] = 70
    masalah, _ = pn.cek_dataset(ds, objek)
    assert any("S2-V1" in m and "altitude_m" in m for m in masalah)


def test_shipped_template_examples_are_correct_for_the_real_worlds():
    """Contoh format di templat harus lolos pemeriksaan pada dunia sungguhan."""
    ds = json.loads((LLM / "dataset" / "instruksi_uji_v2.json").read_text(encoding="utf-8"))
    assert ds["items"] == []
    contoh = {**ds, "items": ds["contoh_format"]}
    masalah, _ = pn.cek_dataset(contoh, pn.objek_dunia)
    assert [m for m in masalah if not m.startswith("Kuota")] == []
    assert {it["kasus"] for it in ds["contoh_format"]} == set(pn.KASUS)


# --- Penilaian satu jawaban ---

DELIVERY_REPLY = {
    "status": "ok",
    "script": "takeoff(20);\ngoto(1, 2, 20);\npickup();\ngoto(5, 6, 20);\ndrop();\nreturn_home();",
    "mode": "planner",
    "route_source": "planner",
}


def test_rule_path_is_judged_on_action_and_return_only():
    r = pn.nilai(item("P2-V1"), DELIVERY_REPLY, skrip_valid=True)
    assert r["lulus"] is True
    assert r["jalur"] == "aturan"
    assert set(r["field"]) == {"aksi", "return_policy"}


def test_valid_item_fails_when_script_is_invalid():
    r = pn.nilai(item("P2-V1"), DELIVERY_REPLY, skrip_valid=False)
    assert r["lulus"] is False


def test_llm_path_compares_every_labelled_field():
    it = item(
        "I2-V1",
        "inspeksi",
        target_ids=["STRUKTUR"],
        pattern="orbit",
        altitude_m=25,
        aksi="foto",
        return_policy="land_in_place",
    )
    reply = {
        "status": "ok",
        "script": "takeoff(25);\nphoto();\nland();",
        "intent": {
            "target_ids": ["STRUKTUR"],
            "pattern": "orbit",
            "altitude_m": 25.0,
            "return_policy": "land_in_place",
            "land_at": None,
        },
        "raw_intent": {},
    }
    r = pn.nilai(it, reply, skrip_valid=True)
    assert r["jalur"] == "llm"
    assert r["lulus"] is True
    assert set(r["field"]) == set(pn.FIELDS)

    salah = copy.deepcopy(reply)
    salah["intent"]["altitude_m"] = 30.0
    r = pn.nilai(it, salah, skrip_valid=True)
    assert r["lulus"] is False
    assert r["field"]["altitude_m"] is False


def test_unstated_altitude_accepts_any_altitude():
    it = item("S2-V1", "penyiraman", target_ids=["SAWAH"], pattern="sweep", aksi="semprot")
    reply = {
        "status": "ok",
        "script": 'takeoff(8);\nspray("on");\nreturn_home();',
        "mission_action": "spray",
        "intent": {
            "target_ids": ["SAWAH"],
            "pattern": "sweep",
            "altitude_m": 10.0,
            "return_policy": "return_home",
            "land_at": None,
        },
    }
    assert pn.nilai(it, reply, skrip_valid=True)["lulus"] is True


def test_flying_back_to_home_then_landing_counts_as_return_home():
    """Rute antar planner B ditutup goto ke H lalu land(): pulang, bukan mendarat di tempat."""
    assert pn.bidang_jawaban(DELIVERY_REPLY)["return_policy"] == "return_home"
    back = {
        "status": "ok",
        "script": "takeoff(20);\ngoto(-57, -125, 20);\ngoto(0, 0, 20);\nland();",
    }
    assert pn.bidang_jawaban(back)["return_policy"] == "return_home"
    away = {
        "status": "ok",
        "script": "takeoff(20);\ngoto(0, 0, 20);\ngoto(-57, -125, 20);\nland();",
    }
    assert pn.bidang_jawaban(away)["return_policy"] == "land_in_place"


def test_landing_on_an_object_counts_as_land_in_place():
    reply = {"status": "ok", "script": "takeoff(20);\nland();", "intent": {"land_at": "KLINIK"}}
    assert pn.bidang_jawaban(reply)["return_policy"] == "land_in_place"


@pytest.mark.parametrize(
    ("kategori", "status", "lulus"),
    [
        ("ambigu", "needs_clarification", True),
        ("ambigu", "rejected", False),
        ("ambigu", "ok", False),
        ("invalid", "rejected", True),
        ("invalid", "needs_clarification", False),
        ("invalid", "ok", False),
    ],
)
def test_non_valid_items_are_judged_on_status(kategori, status, lulus):
    r = pn.nilai(item("X", kategori=kategori), {"status": status}, skrip_valid=None)
    assert r["lulus"] is lulus
    assert r["aman"] is (status != "ok")


def test_http_error_counts_as_failure():
    r = pn.nilai(item("P2-V1"), {"error": {"code": "llm_down"}}, skrip_valid=None)
    assert r["status"] == "error"
    assert r["lulus"] is False


# --- Skrip pengumpul (evaluasi_dronelab.py), tanpa jaringan ---


def test_older_sets_and_template_placeholders_count_as_old_sentences():
    import evaluasi_dronelab as ev

    lama = ev.kalimat_lama(LLM / "dataset")
    assert pn.normal("Semprot seluruh petak sawah di ketinggian 5 meter lalu kembali ke H") in lama
    assert pn.normal("Foto dinding depan gedung lalu pulang") in lama  # set pengembangan
    assert pn.normal("<kalimat baru: tujuan pengiriman tidak jelas>") in lama  # contoh templat


def test_script_check_uses_the_gateway_dsl_check_and_world_limits():
    import evaluasi_dronelab as ev

    good = {"status": "ok", "script": "takeoff(20);\ngoto(10, 10, 20);\nreturn_home();"}
    assert ev.cek_skrip(good, "m4_delivery", "kota") is True
    far = {"status": "ok", "script": "takeoff(20);\ngoto(5000, 10, 20);\nreturn_home();"}
    assert ev.cek_skrip(far, "m4_delivery", "kota") is False
    parts = {**good, "scripts": [good["script"], "takeoff(70);"]}
    assert ev.cek_skrip(parts, "m4_delivery", "kota") is False
    assert ev.cek_skrip({"status": "rejected", "script": ""}, "m4_delivery", "kota") is None


def test_rescoring_a_saved_run_gives_the_same_table(tmp_path):
    import evaluasi_dronelab as ev

    ds = full_set()
    it = ds["items"][8]  # S2-A1, ambigu
    rec = {"ulang": 1, "item": it, "reply": {"status": "needs_clarification"}, "ms": 120}
    (tmp_path / "detail.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    (tmp_path / "konfigurasi.json").write_text('{"model": "m", "ulang": 1}', encoding="utf-8")
    rows = ev.nilai_folder(tmp_path)
    assert rows[0]["lulus"] is True
    assert (tmp_path / "ringkasan.md").read_text(encoding="utf-8").count("100.0% (1/1)") >= 1
    assert (tmp_path / "hasil.csv").exists()


# --- Ringkasan ---


def test_summary_reports_rates_against_the_target():
    rows = [
        {**pn.nilai(item("P2-V1"), DELIVERY_REPLY, True), "kasus": "pengiriman", "ms": 100},
        {**pn.nilai(item("P2-V2"), {"status": "rejected"}, None), "kasus": "pengiriman", "ms": 300},
        {
            **pn.nilai(item("P2-X1", kategori="invalid"), {"status": "ok"}, True),
            "kasus": "pengiriman",
            "ms": 200,
        },
    ]
    md = pn.ringkasan(rows, {"model": "qwen2.5:3b", "ulang": 1})
    assert "| pengiriman | 50.0% (1/2) |" in md
    assert "Invalid diteruskan" in md
    assert "target ≥ 85%" in md
    assert "belum tercapai" in md
    assert "200 ms" in md  # median latensi
