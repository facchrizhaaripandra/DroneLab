"""M5: inspeksi fasad dari bahasa alami.

Skrip diterbangkan secara ideal (tanpa angin, dengan kelewatan move/rotate yang terukur) memakai
model kamera dan penilai M5 milik backend, supaya tes memeriksa hasil misi, bukan bentuk skrip.
"""

import math
import re

import pytest
from app.dsl import editor_bounds, parse
from app.scoring.camera import in_frame, project
from app.scoring.m5_inspection import InspectionState
from conftest import stored_world

VARIANTS = ["gedung", "jembatan", "gedung-acak", "jembatan-acak"]
DEG = math.pi / 180
# Diukur di simulator headless (src/headless.js), sama dengan atau tanpa angin:
# move() berhenti sekitar 0,3 m# lewat sasaran dan rotate(+-90) sekitar 0,75 derajat lewat sasaran.
SIM_MOVE_OVERSHOOT = 0.3
SIM_ROTATE_OVERSHOOT = 0.75


def heading(dx, dz):
    return math.degrees(math.atan2(dx, -dz))


NORMAL = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}


def defect_objects(mission):
    return [
        {
            "id": d["id"],
            "x": d["x"],
            "y": d["y"],
            "z": d["z"],
            "hx": d["size"] / 2,
            "hy": d["size"] / 2,
            "n": NORMAL.get(d.get("face")),
        }
        for d in mission["defects"]
    ]


def seen(pose, defects, walls):
    """Cacat dalam bingkai sampai 40 m, seperti src/vision.js.

    walls: peta realistis, tempat simulator menghalangi pandangan oleh dinding (wallBlocks), jadi
    cacat di sisi struktur yang membelakangi kamera tidak terlihat. Varian acak tidak punya dinding:
    semua cacat terlihat.
    """
    out = []
    for d in defects:
        if walls and d["n"] is not None:
            if (pose["pos"][0] - d["x"]) * d["n"][0] + (pose["pos"][2] - d["z"]) * d["n"][1] <= 0:
                continue
        p = project(pose, d)
        if p and p["dist"] <= 40 and in_frame(p):
            out.append(
                {"label": "defect", "id": d["id"], "dist": round(p["dist"], 1), "area": p["area"]}
            )
    return out


def block(lines, i):
    """Pernyataan dari baris i sampai "}" penutup: (daftar node, indeks setelahnya)."""
    body = []
    while i < len(lines) and lines[i] != "}":
        ln = lines[i]
        m = re.match(r"repeat\((\d+)\) \{$", ln)
        if m:
            inner, i = block(lines, i + 1)
            body.append(("repeat", int(m.group(1)), inner))
        elif ln == 'if (detect("defect")) {':
            inner, i = block(lines, i + 1)
            body.append(("if", inner))
        else:
            body.append(("call", ln))
        i += 1
    return body, i


def fly(script, world):
    """Terbangkan skrip secara ideal. Hasil: event foto/tanda, titik jalur, dan tanda yang salah."""
    mission = world["config"]["mission"]
    defects = defect_objects(mission)
    walls = bool(world["config"].get("scene"))
    s = {"pos": [0.0, 0.0, 0.0], "yaw": 0.0, "pitch": -10.0, "path": [], "events": []}

    def go(to):
        a = s["pos"]
        n = max(1, int(math.dist(a, to) / 0.5))
        s["path"] += [[a[k] + (to[k] - a[k]) * t / n for k in range(3)] for t in range(1, n + 1)]
        s["pos"] = list(to)

    def pose():
        return {"pos": list(s["pos"]), "yaw": s["yaw"], "pitch": s["pitch"]}

    def run(nodes):
        for node in nodes:
            if node[0] == "repeat":
                for _ in range(node[1]):
                    run(node[2])
                continue
            if node[0] == "if":
                if seen(pose(), defects, walls):
                    run(node[1])
                continue
            name, args = re.match(r"(\w+)\((.*)\);$", node[1]).groups()
            args = [a.strip().strip('"') for a in args.split(",")] if args else []
            x, y, z = s["pos"]
            if name == "takeoff":
                go([x, float(args[0]), z])
            elif name == "goto":
                tx, tz = float(args[0]), float(args[1])
                ty = float(args[2]) if len(args) > 2 else y
                if math.hypot(tx - x, tz - z) > 3:
                    s["yaw"] = heading(tx - x, tz - z)
                go([tx, ty, tz])
            elif name == "move":
                d, m = args[0], float(args[1]) + SIM_MOVE_OVERSHOOT
                yr = s["yaw"] * DEG
                f = {"maju": m, "mundur": -m}.get(d, 0.0)
                r = {"kanan": m, "kiri": -m}.get(d, 0.0)
                up = {"naik": m, "turun": -m}.get(d, 0.0)
                go(
                    [
                        x + math.sin(yr) * f + math.cos(yr) * r,
                        y + up,
                        z - math.cos(yr) * f + math.sin(yr) * r,
                    ]
                )
            elif name == "rotate":
                turn = float(args[0])
                s["yaw"] += turn + math.copysign(SIM_ROTATE_OVERSHOOT, turn)
            elif name == "look":
                s["pitch"] = float(args[0])
            elif name in ("photo", "mark"):
                s["events"].append(
                    {
                        "type": name,
                        "t_ms": len(s["events"]),
                        "pose": pose(),
                        "speed": 0,
                        "visible": seen(pose(), defects, walls),
                    }
                )
            elif name == "return_home":
                go([x, max(y, 34.0), z])
                go([0.0, max(y, 34.0), 0.0])
                go([0.0, 0.0, 0.0])

    lines = [ln.strip() for ln in script.splitlines() if ln.strip()]
    run(block(lines, 0)[0])
    state = InspectionState(world["config"])
    for e in s["events"]:
        state.feed(e)
    return state, s["path"]


def surface_distance(p, st):
    dx = max(st["x"] - st["w"] / 2 - p[0], 0, p[0] - (st["x"] + st["w"] / 2))
    dy = max(st["y0"] - p[1], 0, p[1] - st["y1"])
    dz = max(st["z"] - st["d"] / 2 - p[2], 0, p[2] - (st["z"] + st["d"] / 2))
    return math.hypot(dx, dy, dz)


def inspect(ai, variant, text="inspeksi seluruh fasad lalu pulang", world=None):
    world = world or stored_world(f"m5_inspeksi__{variant}")
    r = ai["command"](text, mission_id="m5_inspeksi", variant=variant, world=world).json()
    return r, world


@pytest.mark.parametrize("variant", VARIANTS)
def test_inspection_photographs_every_panel_without_the_llm(ai, variant):
    ai["intent"] = None  # LLM tidak dipakai: pola inspeksi dari aturan C
    r, world = inspect(ai, variant)

    assert r["status"] == "ok", r["warnings"]
    assert r["route_source"] == "inspection"
    parts = r.get("scripts") or [r["script"]]
    for part in parts:
        checked = parse(part, editor_bounds(world["limits"]))
        assert checked["ok"], checked["errors"]
    state, _ = fly("\n".join(parts), world)
    panels = world["config"]["mission"]["panels"]
    reachable = [p["id"] for p in panels if p["face"] not in SKIPPED.get(variant, ())]
    assert sorted(state.panels) == sorted(reachable)


# Jembatan realistis: kedua ujung dek menempel pada kepala jembatan dan pagar setinggi sekitar 9 m,
# jadi sisi barat dan timur tidak bisa disusuri 5 m dari dinding. Sisi itu dilewati dan disebut
# di peringatan.
SKIPPED = {"jembatan": ("W", "E")}


def test_inspection_names_the_faces_it_had_to_skip(ai):
    r, _ = inspect(ai, "jembatan")

    assert any("barat" in w and "timur" in w and "dilewati" in w for w in r["warnings"]), r[
        "warnings"
    ]


@pytest.mark.parametrize("variant", VARIANTS)
def test_inspection_fits_one_editor_script(ai, variant):
    r, _ = inspect(ai, variant)

    assert "scripts" not in r
    assert parse(r["script"], 1000)["count"] <= 60


@pytest.mark.parametrize("variant", VARIANTS)
def test_inspection_finds_and_marks_the_defects(ai, variant):
    r, world = inspect(ai, variant)

    state, _ = fly(r["script"], world)
    defects = world["config"]["mission"]["defects"]
    found = [d["id"] for d in defects if d["id"] in state.photographed and d["id"] in state.marked]
    assert len(found) == len(defects)


@pytest.mark.parametrize("variant", ["gedung", "jembatan"])
def test_inspection_marks_nothing_wrongly_where_walls_hide_the_far_side(ai, variant):
    r, world = inspect(ai, variant)

    state, _ = fly(r["script"], world)
    assert state.wrong == 0


@pytest.mark.parametrize("variant", VARIANTS)
def test_inspection_keeps_a_safe_distance_near_the_structure(ai, variant):
    r, world = inspect(ai, variant)

    _, path = fly(r["script"], world)
    mission = world["config"]["mission"]
    near = [surface_distance(p, mission["structure"]) for p in path if p[1] >= 0.5]
    near = [d for d in near if d <= 15]
    assert min(near) >= mission["safe"]["min"] - 0.3
    share = sum(mission["safe"]["min"] <= d <= mission["safe"]["max"] for d in near) / len(near)
    # Diukur per jarak tempuh; simulator mengukur per waktu, dan diam di tiap titik foto (aman)
    # menambah bagiannya.
    assert share >= 0.75


def test_inspection_route_does_not_use_the_defect_positions(ai):
    world = stored_world("m5_inspeksi__gedung")
    moved = stored_world("m5_inspeksi__gedung")
    for d in moved["config"]["mission"]["defects"]:
        d["x"] += 3
        d["y"] -= 2
    moved["config"]["mission"]["defects"] = moved["config"]["mission"]["defects"][:2]

    a, _ = inspect(ai, "gedung", world=world)
    b, _ = inspect(ai, "gedung", world=moved)

    assert a["script"] == b["script"]


def test_inspection_says_when_the_asked_altitude_is_not_used(ai):
    r, _ = inspect(
        ai, "gedung", text="kelilingi menara setinggi 20 meter sambil memotret lalu pulang"
    )

    assert r["route_source"] == "inspection"
    assert any("20 m" in w and "9" in w and "27" in w for w in r["warnings"])


def test_single_photo_request_still_goes_to_the_llm(ai):
    r, _ = inspect(ai, "gedung", text="foto menara dari ketinggian 25 meter lalu kembali")

    assert r.get("route_source") != "inspection"
    assert ai["scenes"], "kalimat foto tunggal harus tetap ditafsirkan LLM"
