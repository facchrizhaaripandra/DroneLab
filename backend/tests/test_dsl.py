"""The gateway's DSL check gives the same verdict, lines and messages as src/dsl.js."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.dsl import editor_bounds, parse

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")

SCRIPTS = [
    'takeoff(5); goto(5,2); rotate(360); if (detect("target")) { hover(3); } land();',
    "takeoff(30);\ngoto(-29, 2, 30);\ngoto(-29, 2, 2);\npickup();\ndrop();",
    'takeoff(6); speed(4); spray("on"); goto(0, -30, 6); spray("off"); land();',
    "speed(0.2);",
    "speed(9);",
    "takeoff(0);",
    "takeoff(51); hover(61); rotate(-721); look(31);",
    "goto(101, 0);",
    "goto(-57, -125, 35);",
    "goto(1, 2, 51);",
    "move(maju, 10); move(kiri, 0.4); move(atas, 5); move(5, 5);",
    'record("start"); record(start); record("pause"); spray(on); spray("x");',
    "repeat(3) { move(naik, 1); }",
    "repeat(0) { land(); } repeat(2.5) { land(); } repeat(21) { land(); }",
    "if (battery < 30) { return_home(); } else { photo(); }",
    "if (battery <= 30) { land(); } if (battery == 5) { land(); } if (battery ! 5) { land(); }",
    'if (detect("kucing")) { land(); }',
    "if (wind > 3) { land(); }",
    'detect("person");',
    "terbang(5);",
    "takeoff(5)",
    "takeoff 5;",
    "takeoff(5;",
    "takeoff(5, 6);",
    "goto(1);",
    'takeoff(5); spray("on);',
    "takeoff(5); @",
    "",
    "   \n  \n",
    "repeat(2) { land();",
    "if (battery < 30) land();",
    "takeoff(\n5\n)\n;\nland(\n);",
    "takeoff(-5);",
    "hover(007); rotate(-0);",
    "land(); " * 60,
    "land(); " * 61,
    "repeat(2) { " + "photo(); " * 59 + "}",
    "repeat(2) { " + "photo(); " * 60 + "}",
    "pickup(); drop(); mark(); photo(); return_home();",
    "goto(1, 2, 3, 4);",
    "takeoff(1e3);",
]
BOUNDS = [100, 341, 30]


def test_known_verdicts():
    assert parse("takeoff(5); land();") == {"ok": True, "errors": [], "count": 2}
    assert parse("speed(9);")["errors"] == [
        {"line": 1, "message": "speed: nilai 9 di luar batas 0.5 sampai 8"}
    ]
    assert parse("goto(-57, -125, 35);", bounds=341)["ok"]
    assert parse("goto(-57, -125, 35);")["errors"][0]["message"] == (
        "goto: z = -125 di luar batas peta (-100 sampai 100)"
    )
    assert parse("")["errors"] == [{"line": 1, "message": "Skrip kosong"}]
    assert parse("land(); " * 61)["errors"][0]["message"] == "Skrip maksimal 60 pernyataan"


def test_editor_bounds_follow_the_map():
    assert editor_bounds(None) == 100
    assert editor_bounds({"minX": -341, "maxX": 55, "minZ": -322, "maxZ": 74}) == 341
    assert editor_bounds({"minX": -132.47, "maxX": 122.47, "minZ": -176, "maxZ": 20}) == 176


@pytest.mark.skipif(NODE is None, reason="Node.js tidak ada")
def test_same_verdict_as_the_simulator(tmp_path):
    cases = [{"src": s, "bounds": b} for s in SCRIPTS for b in BOUNDS]
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    js = (
        "import fs from 'node:fs'; import { parse } from './src/dsl.js';"
        "const cases = JSON.parse(fs.readFileSync(process.argv[1], 'utf8'));"
        "console.log(JSON.stringify(cases.map((c) => {"
        " const r = parse(c.src, { bounds: c.bounds });"
        " return { ok: r.ok, errors: r.errors, count: r.count }; })));"
    )
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", js, str(tmp_path / "cases.json")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    expected = json.loads(done.stdout)
    for case, want in zip(cases, expected, strict=True):
        assert parse(case["src"], bounds=case["bounds"]) == want, case
