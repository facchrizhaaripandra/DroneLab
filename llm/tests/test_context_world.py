"""/command memakai dunia yang sedang diterbangkan (context.world), bukan berkas dunia statis.

Tanpa Ollama, YOLO, dan cv2: hanya router adapter yang dipasang, LLM dan planner diganti tiruan.
Jalankan dari folder llm/:  python -m pytest tests -q
"""

import json

from conftest import stored_world
from navigator import MissionIntent, build_system_prompt


def test_delivery_flies_to_the_parcel_of_the_run(ai):
    world = stored_world("m4_delivery__kota")
    world["config"]["mission"]["pickup"] = {"x": 0, "z": -169, "r": 3}
    world["config"]["mission"]["drop"] = {"x": -279, "z": 28, "r": 4}

    r = ai["command"]("antar paket", mission_id="m4_delivery", variant="kota", world=world)

    script = r.json()["script"]
    assert "goto(0, -169, 1.5);" in script
    assert "goto(-279, 28, 1.5);" in script


def test_spray_plans_the_field_of_the_run(ai):
    world = stored_world("m3_agri__sawah")
    picked = world["config"]["mission"]["fieldPool"][0]
    world["config"]["mission"].update(field=picked["field"], noSpray=picked["noSpray"])
    ai["intent"] = MissionIntent(target_ids=["SAWAH"], pattern="sweep")

    ai["command"]("semprot sawah", mission_id="m3_agri", variant="sawah", world=world)

    field = ai["plan"]["goal"]["fields"][0]
    assert (field["min"], field["max"]) == (picked["field"]["min"], picked["field"]["max"])
    assert ai["plan"]["world"]["config"]["mission"]["field"] == picked["field"]


def test_custom_variant_without_a_file_uses_the_sent_world(ai):
    world = stored_world("m4_delivery__kota")
    world["variant"] = "buatan-1"

    r = ai["command"]("antar paket", mission_id="m4_delivery", variant="buatan-1", world=world)

    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_unknown_variant_is_an_error_not_the_first_variant(ai):
    r = ai["command"]("foto menara", mission_id="m5_inspeksi", variant="tidak-ada")

    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unknown_world"
    assert "tidak-ada" in r.json()["error"]["message"]
    assert ai["scenes"] == []


def test_missing_variant_is_reported_in_warnings(ai):
    r = ai["command"]("foto menara", mission_id="m5_inspeksi")

    assert r.status_code == 200
    assert any("Varian tidak dikirim" in w for w in r.json()["warnings"])


def test_sent_variant_gives_no_variant_warning(ai):
    r = ai["command"]("foto jembatan", mission_id="m5_inspeksi", variant="jembatan")

    assert not any("Varian" in w for w in r.json()["warnings"])
    assert "jembatan" in [o.label for o in ai["scenes"][0].objects]


def test_answer_key_reaches_neither_the_prompt_nor_the_log(ai):
    world = stored_world("m5_inspeksi__jembatan")
    assert world["config"]["mission"]["defects"], "dunia uji harus berisi kunci jawaban"

    ai["command"]("foto jembatan", mission_id="m5_inspeksi", variant="jembatan", world=world)

    prompt = build_system_prompt(ai["scenes"][0])
    assert "defect" not in prompt and "retak" not in prompt and "karat" not in prompt
    assert "defects" not in json.dumps(ai["logs"])


def test_delivery_to_a_rooftop_descends_to_the_roof_not_to_the_ground(ai):
    world = stored_world("m4_delivery__kota")
    mission = world["config"]["mission"]
    mission["drop"] = next(d for d in mission["spotPool"]["drops"] if d["id"] == "helipad")
    roof = mission["drop"]["y"]
    x, z = mission["drop"]["x"], mission["drop"]["z"]

    r = ai["command"]("antar paket", mission_id="m4_delivery", variant="kota", world=world)

    lines = r.json()["script"].splitlines()
    heights = [
        float(ln.rstrip(");").split(", ")[2]) for ln in lines if ln.startswith(f"goto({x}, {z}, ")
    ]
    assert heights and min(heights) == roof + 1.5
    assert max(heights) > roof + 3  # datang dan pergi di atas atap
    assert lines[lines.index("drop();") + 1] == f"goto({x}, {z}, {max(heights):g});"
