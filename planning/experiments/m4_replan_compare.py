"""Tahap 4 kontrak v0.3: replan M4 (`/plan m4_delivery` dengan `params.progress`) di simulator.

    python experiments/m4_replan_compare.py [--jobs 4]

Dunia: dua dunia kasus acuan A (`backend/contracts/rl-cases/m4_replan.json`, paket undian seed 7).
Rute awal: rute penuh planner tiruan A (kasus "rute penuh") dan rute penuh planner klasik B.
Tiap rute dipotong di 20, 40, 55, 70 dan 85 % waktu run penuhnya, seperti tombol
"Rencanakan ulang":
1. run headless dipotong di detik itu -> `cut.progress` simulator (`replay_parts.mjs --cut`);
2. `/plan` dalam proses dengan `params.progress` itu -> skrip replan B;
3. run yang sama diulang, dari detik potong diterbangkan skrip replan B (`--cut S --after`).
Dibandingkan dengan run penuh tanpa potong dan, untuk kasus A 40/70 %, dengan skrip replan tiruan
A (`sim` di berkas kasus). Hasil: experiments/results/m4/m4_replan.md dan .json.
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
OUT = HERE / "results" / "m4"
CASES = REPO / "backend" / "contracts" / "rl-cases" / "m4_replan.json"
FRACTIONS = (0.2, 0.4, 0.55, 0.7, 0.85)


def _replay(work: Path, world_file: Path, scripts: list[str], cut: float | None = None,
            after: list[str] | None = None) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    files = []
    for i, sc in enumerate(scripts):
        f = work / f"bagian{i + 1}.dsl"
        f.write_text(sc, encoding="utf-8")
        files.append(str(f))
    args = ["node", str(HERE / "replay_parts.mjs"), str(world_file), *files]
    if cut is not None:
        args += ["--cut", f"{cut:g}"]
    if after:
        names = []
        for i, sc in enumerate(after):
            f = work / f"lanjut{i + 1}.dsl"
            f.write_text(sc, encoding="utf-8")
            names.append(str(f))
        args += ["--after", ",".join(names)]
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", cwd=REPO,
                          check=False)
    if proc.returncode:
        raise RuntimeError(f"replay {work.name}: {proc.stderr[-800:]}")
    rep = json.loads(proc.stdout)
    bad = [p for p in rep["parts"] if not p["parse_ok"]]
    if bad:
        raise RuntimeError(f"{work.name}: skrip tidak lolos parser {bad[0]['parse_errors']}")
    return rep["combined"]


def _summary(c: dict[str, Any]) -> dict[str, Any]:
    late = [lg for lg in c["legs"] if lg.get("late")]
    return {k: c[k] for k in ("score", "sim_seconds", "reason", "mission_completed",
                              "collisions", "battery_end", "delivered", "parcels")} | {
        "late_legs": len(late), "late_s": round(sum(lg["dur_s"] - lg["limit_s"] for lg in late), 1)}


def _one(label: str, world: dict[str, Any], wf: Path, scripts: list[str], full_s: float,
         frac: float, work: Path) -> dict[str, Any]:
    cut = round(frac * full_s, 2)
    d = work / f"{label}_{int(frac * 100)}"
    stop = _replay(d / "potong", wf, scripts, cut)
    prog = stop["cut"]["progress"]
    plan = plan_gateway({"scenario": "m4_delivery", "world": world,
                         "params": {"progress": prog}})
    res = _replay(d / "replan", wf, scripts, cut, plan["scripts"])
    return {"route": label, "frac": frac, "cut_s": cut, "progress": prog,
            "method": plan["meta"]["method"], "warnings": plan["warnings"],
            "replan_statements": sum(len(s.splitlines()) for s in plan["scripts"]),
            "est_time_s": plan["stats"]["est_time_s"], **_summary(res)}


def run(jobs: int) -> list[dict[str, Any]]:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    work = OUT / "kerja"
    rows: list[dict[str, Any]] = []
    tasks = []
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for w in data["worlds"]:
            world, var = w["world"], w["world"]["variant"]
            wf = work / f"{var}_dunia.json"
            wf.parent.mkdir(parents=True, exist_ok=True)
            wf.write_text(json.dumps(world), encoding="utf-8")
            full_a = next(c for c in w["cases"] if c["kind"] == "full")
            plan_b = plan_gateway({"scenario": "m4_delivery", "world": world, "params": {}})
            for who, scripts in (("A", full_a["scripts"]), ("B", plan_b["scripts"])):
                label = f"{var}-{who}"
                full = _summary(_replay(work / f"{label}_penuh", wf, scripts))
                rows.append({"route": label, "frac": None, "cut_s": None, "method": "penuh",
                             **full})
                for frac in FRACTIONS:
                    tasks.append(ex.submit(_one, label, world, wf, scripts,
                                           full["sim_seconds"], frac, work))
            for c in w["cases"]:
                if c["kind"] == "replan":
                    s = c["sim"]
                    late = [lg for lg in s["legs"] if lg.get("late")]
                    rows.append({"route": f"{var}-A", "frac": None, "cut_s": c["cut_at_s"],
                                 "method": "replan tiruan A", "score": s["score"],
                                 "sim_seconds": s["sim_seconds"], "reason": s["reason"],
                                 "mission_completed": s["mission_completed"],
                                 "collisions": s["collisions"], "battery_end": s["battery_end"],
                                 "delivered": s["delivered"], "parcels": s["parcels"],
                                 "late_legs": len(late),
                                 "late_s": round(sum(lg["dur_s"] - lg["limit_s"]
                                                     for lg in late), 1)})
        rows += [t.result() for t in tasks]
    rows.sort(key=lambda r: (r["route"], r["cut_s"] or 0, r["method"]))
    return rows


def table(rows: list[dict[str, Any]]) -> list[str]:
    out = [("| Rute awal | Potong | Rute sesudah potong | Skor | Terkirim | Tabrakan | Waktu | "
            "Kaki terlambat (detik) | Baterai akhir |"), "|" + "---|" * 9]
    for r in rows:
        cut = "–" if r["cut_s"] is None else (
            f"{r['cut_s']:.0f} s" + (f" ({100 * r['frac']:.0f} %)" if r["frac"] else ""))
        how = "replan B" if r["method"] == "replan" else r["method"]
        if r["method"] not in ("replan", "penuh", "replan tiruan A"):
            how = f"pulang ({r['method']})"
        out.append(f"| {r['route']} | {cut} | {how} | {r['score']} | {r['delivered']}/"
                   f"{r['parcels']} | {r['collisions']} | {r['sim_seconds']:.1f} s | "
                   f"{r['late_legs']} ({r['late_s']:g}) | {r['battery_end']}% |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args(argv)
    rows = run(args.jobs)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "m4_replan.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False),
                                        encoding="utf-8")
    replans = [r for r in rows if r["method"] == "replan"]
    ok = sum(r["mission_completed"] and r["collisions"] == 0 for r in replans)
    lines = ["# Replan M4 planner B di simulator (kontrak v0.3 tahap 4)", "",
             ("Dibuat `python experiments/m4_replan_compare.py`. Tiap rute dipotong seperti tombol "
              "\"Rencanakan ulang\"; `progress` dari simulator dikirim ke `/plan`, skrip replan B "
              "diterbangkan dari detik potong di run yang sama (`replay_parts.mjs --cut --after`). "
              "Skor dan waktu adalah skor resmi simulator headless."), "", *table(rows), "",
             f"Replan B selesai tanpa tabrakan: {ok}/{len(replans)}.", ""]
    (OUT / "m4_replan.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if ok == len(replans) else 1


if __name__ == "__main__":
    raise SystemExit(main())
