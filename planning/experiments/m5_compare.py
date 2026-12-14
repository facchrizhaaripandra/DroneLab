"""Tahap 2 kontrak v0.3: planner klasik M5 (`/plan`, `m5_inspeksi`) dinilai simulator.

    python experiments/m5_compare.py                 # 4 varian + dunia acak seed 1..10
    python experiments/m5_compare.py --seeds 0       # hanya 4 varian tersimpan

Tiap dunia: `/plan` dalam proses dengan dunia TANPA `mission.defects` (seperti gateway) ->
`scripts` -> semua bagian diterbangkan dalam satu run headless (`replay_parts.mjs`, `combined`).
Varian tersimpan dibandingkan dengan rute planner tiruan A pada dunia yang sama
(`backend/contracts/rl-cases/m5_inspeksi.json`, kasus "rute penuh", angka `sim`). Dunia acak:
`makeMissionConfig("m5_inspeksi", seed, "gedung" | "jembatan")` simulator (bangunan buatan,
seperti varian -acak) untuk menguji ketahanan di luar 4 varian.
Ukuran berhasil (surat A): cakupan fasad >= 90 %, 0 tabrakan, 0 tanda salah, jarak aman >= 80 %.
Hasil: experiments/results/m5/m5_klasik.md dan .json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from dronelab_planner.integration.contract import plan_gateway

REPO = HERE.parent.parent
OUT = HERE / "results" / "m5"
VARIANTS = ("gedung", "gedung-acak", "jembatan", "jembatan-acak")
INSPECT = {"safe_min": 3, "safe_max": 8, "near_band": 15, "panel_range": 12, "mark_range": 10,
           "sharp_speed": 0.5, "sharp_yaw_rate": 10}


def _stored(variant: str) -> dict[str, Any]:
    path = REPO / "backend" / "worlds" / f"m5_inspeksi__{variant}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _random_world(seed: int, variant: str) -> dict[str, Any]:
    js = ("import('./src/worldconfig.js').then((m) => console.log(JSON.stringify("
          f"m.makeMissionConfig('m5_inspeksi', {seed}, '{variant}'))))")
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True,
                         text=True, encoding="utf-8", cwd=REPO, check=True).stdout
    config = json.loads(out)
    return {"mission_id": "m5_inspeksi", "variant": f"{variant}-{seed}", "seed": seed,
            "limits": None, "config": config}


def _plan(world: dict[str, Any]) -> dict[str, Any]:
    config = dict(world["config"])
    config["mission"] = {k: v for k, v in config["mission"].items() if k != "defects"}
    body = {"scenario": "m5_inspeksi", "world": config, "goal": {},
            "params": {"limits": {"max_statements": 60, "bounds": world.get("limits"),
                                  "inspect": INSPECT}}}
    return plan_gateway(body)


def _fly(label: str, world: dict[str, Any], work: Path) -> dict[str, Any]:
    plan = _plan(world)
    d = work / label
    d.mkdir(parents=True, exist_ok=True)
    wf = d / "dunia.json"
    wf.write_text(json.dumps(world), encoding="utf-8")
    files = []
    for i, sc in enumerate(plan["scripts"]):
        f = d / f"bagian{i + 1}.dsl"
        f.write_text(sc, encoding="utf-8")
        files.append(str(f))
    proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), str(wf), *files],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO, check=False)
    if proc.returncode:
        raise RuntimeError(f"replay {label}: {proc.stderr[-800:]}")
    rep = json.loads(proc.stdout)
    bad = [p for p in rep["parts"] if not p["parse_ok"]]
    if bad:
        raise RuntimeError(f"{label}: skrip tidak lolos parser simulator {bad[0]['parse_errors']}")
    c = rep["combined"]
    return {"label": label, "parts": len(plan["scripts"]), "compute_ms": plan["stats"]["compute_ms"],
            "est_time_s": plan["stats"]["est_time_s"], "warnings": plan["warnings"],
            **{k: c[k] for k in ("score", "grade", "sim_seconds", "reason", "collisions",
                                 "battery_end", "panels", "defects", "wrong_marks", "safe_share",
                                 "quality")},
            "breakdown": {b["name"]: round(b["points"], 1) for b in c["breakdown"]}}


def _mock_reference() -> dict[str, dict[str, Any]]:
    data = json.loads((REPO / "backend" / "contracts" / "rl-cases" / "m5_inspeksi.json")
                      .read_text(encoding="utf-8"))
    out = {}
    for w in data["worlds"]:
        full = next(c for c in w["cases"] if c["kind"] == "full")
        out[w["world"].split("__")[1]] = full["sim"]
    return out


def _ok(r: dict[str, Any]) -> bool:
    p = r["panels"]
    return (p["covered"] >= 0.9 * p["total"] and r["collisions"] == 0 and r["wrong_marks"] == 0
            and r["safe_share"] >= 0.8)


def table(rows: list[dict[str, Any]], ref: dict[str, dict[str, Any]]) -> list[str]:
    out = [("| Dunia | Skor B (tiruan A) | Panel | Cacat | Tanda salah | Jarak aman B (tiruan A) | "
            "Tabrakan | Waktu B (tiruan A) | Baterai akhir | Bagian | Lulus ukuran |"),
           "|" + "---|" * 11]
    for r in rows:
        m = ref.get(r["label"])
        sc = f"{r['score']}" + (f" ({m['score']})" if m else "")
        sf = f"{r['safe_share']:.2f}" + (f" ({m['safe_share']:.2f})" if m else "")
        tm = f"{r['sim_seconds']:.0f} s" + (f" ({m['sim_seconds']:.0f} s)" if m else "")
        out.append(f"| {r['label']} | {sc} | {r['panels']['covered']}/{r['panels']['total']} | "
                   f"{r['defects']['found']}/{r['defects']['total']} | {r['wrong_marks']} | {sf} | "
                   f"{r['collisions']} | {tm} | {r['battery_end']} % | {r['parts']} | "
                   f"{'ya' if _ok(r) else 'TIDAK'} |")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=10, help="dunia acak per jenis (seed 1..N)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    out = Path(args.out)
    work = out / "kerja"
    jobs = [(v, _stored(v)) for v in VARIANTS]
    for kind in ("gedung", "jembatan"):
        jobs += [(f"{kind}-seed{s}", _random_world(s, kind)) for s in range(1, args.seeds + 1)]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        rows = list(pool.map(lambda j: _fly(j[0], j[1], work), jobs))
    ref = _mock_reference()
    out.mkdir(parents=True, exist_ok=True)
    (out / "m5_klasik.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    acak = [r for r in rows if r["label"] not in VARIANTS]
    lines = ["# M5 inspeksi: planner klasik B dinilai simulator", "",
             ("Dibuat `python experiments/m5_compare.py`. Skor, panel, cacat, tanda salah, jarak "
              "aman, dan tabrakan dari run headless simulator (`src/headless.js`), bukan model B. "
              "Angka dalam kurung: rute planner tiruan A di dunia yang sama "
              "(`backend/contracts/rl-cases/m5_inspeksi.json`)."), "",
             *table(rows, ref), ""]
    if acak:
        lines += [(f"Dunia acak: {sum(_ok(r) for r in acak)}/{len(acak)} lulus ukuran, skor "
                   f"rata-rata {sum(r['score'] for r in acak) / len(acak):.1f} (terendah "
                   f"{min(r['score'] for r in acak)}), jarak aman terendah "
                   f"{min(r['safe_share'] for r in acak):.2f}, tabrakan "
                   f"{sum(r['collisions'] for r in acak)}."), ""]
    (out / "m5_klasik.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
