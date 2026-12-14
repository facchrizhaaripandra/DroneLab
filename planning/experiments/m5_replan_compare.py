"""Tahap 5 kontrak v0.3: replan M5 (`/plan m5_inspeksi` dengan `params.progress`) di simulator.

    python experiments/m5_replan_compare.py [--jobs 6]

Empat varian tersimpan. Rute awal: rute penuh planner tiruan A (kasus "rute penuh" di
`backend/contracts/rl-cases/m5_inspeksi.json`) dan rute penuh planner klasik B. Tiap rute dipotong
di 20, 40, 55, 70 dan 85 % waktu run penuhnya, seperti tombol "Rencanakan ulang", dengan
detektor `oracle` headless (peristiwa `detection` seperti layanan C, skor 1):
1. run dipotong -> `cut.progress` (posisi, `panels_done`, `detections`), dan skor bila drone
   berhenti di sana (tanpa replan);
2. `/plan` dalam proses dengan progress itu, dunia TANPA `mission.defects` (seperti gateway);
3. run yang sama diulang, dari detik potong diterbangkan skrip replan B (`--cut --after`).
Untuk rute A 40/70 % dibandingkan juga dengan replan tiruan A (`sim` di berkas kasus).
Ukuran berhasil (surat A): cakupan fasad kembali >= 90 %, 0 tabrakan, 0 tanda salah.
Hasil: experiments/results/m5/m5_replan.md dan .json.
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
sys.path.insert(0, str(HERE))

from m5_compare import INSPECT, VARIANTS, _stored

from dronelab_planner.integration.contract import plan_gateway

REPO = HERE.parent.parent
OUT = HERE / "results" / "m5"
CASES = REPO / "backend" / "contracts" / "rl-cases" / "m5_inspeksi.json"
FRACTIONS = (0.2, 0.4, 0.55, 0.7, 0.85)
KEYS = ("score", "sim_seconds", "reason", "mission_completed", "collisions", "battery_end",
        "wrong_marks", "safe_share")


def _body(world: dict[str, Any], progress: dict[str, Any] | None = None) -> dict[str, Any]:
    config = dict(world["config"])
    config["mission"] = {k: v for k, v in config["mission"].items() if k != "defects"}
    params: dict[str, Any] = {"limits": {"max_statements": 60, "bounds": world.get("limits"),
                                         "inspect": INSPECT}}
    if progress is not None:
        params["progress"] = progress
    return {"scenario": "m5_inspeksi", "world": config, "goal": {}, "params": params}


def _replay(work: Path, world_file: Path, scripts: list[str], cut: float | None = None,
            after: list[str] | None = None) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    files = []
    for i, sc in enumerate(scripts):
        f = work / f"bagian{i + 1}.dsl"
        f.write_text(sc, encoding="utf-8")
        files.append(str(f))
    args = ["node", str(HERE / "replay_parts.mjs"), str(world_file), *files, "--oracle"]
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
        raise RuntimeError(f"replay {work}: {proc.stderr[-800:]}")
    rep = json.loads(proc.stdout)
    bad = [p for p in rep["parts"] if not p["parse_ok"]]
    if bad:
        raise RuntimeError(f"{work}: skrip tidak lolos parser {bad[0]['parse_errors']}")
    c = rep["combined"]
    if not c.get("ok", True) and "score" not in c:
        raise RuntimeError(f"{work}: {c.get('errors')}")
    return c


def _summary(c: dict[str, Any]) -> dict[str, Any]:
    return {k: c[k] for k in KEYS} | {"panels": c["panels"]["covered"],
                                      "panels_total": c["panels"]["total"],
                                      "defects": c["defects"]["found"],
                                      "defects_total": c["defects"]["total"]}


def _one(label: str, world: dict[str, Any], wf: Path, scripts: list[str], full_s: float,
         frac: float, work: Path, doubt: bool = False) -> dict[str, Any]:
    """`doubt`: semua deteksi dikirim `marked: false`, `conf` 0,4 (uji tembakan dekat; oracle
    selalu memberi skor 1 dan pola skrip menandai semua cacat yang terdeteksi)."""
    cut = round(frac * full_s, 2)
    d = work / f"{label}_{int(frac * 100)}{'_ragu' if doubt else ''}"
    stop = _replay(d / "potong", wf, scripts, cut)
    prog = stop["cut"]["progress"]
    if doubt:
        prog = dict(prog, detections=[dict(x, marked=False, conf=0.4)
                                      for x in prog["detections"]])
    plan = plan_gateway(_body(world, prog))
    res = _replay(d / "replan", wf, scripts, cut, plan["scripts"]) if plan["scripts"] else stop
    shots = sum(1 for w in plan["waypoints"] if "detection" in w["params"])
    return {"route": label, "frac": frac, "cut_s": cut,
            "method": "replan, deteksi ragu" if doubt else "replan", "shots": shots,
            "cut_panels": len(prog["panels_done"]), "cut_detections": len(prog["detections"]),
            "stop_score": stop["score"], "warnings": plan["warnings"],
            "est_time_s": plan["stats"]["est_time_s"], **_summary(res)}


def run(jobs: int) -> list[dict[str, Any]]:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    ref = {w["world"].split("__")[1]: w["cases"] for w in data["worlds"]}
    work = OUT / "kerja_replan"
    rows: list[dict[str, Any]] = []
    tasks = []
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for var in VARIANTS:
            world = _stored(var)
            wf = work / f"{var}_dunia.json"
            wf.parent.mkdir(parents=True, exist_ok=True)
            wf.write_text(json.dumps(world), encoding="utf-8")
            full_a = next(c for c in ref[var] if c["kind"] == "full")
            plan_b = plan_gateway(_body(world))
            for who, scripts in (("A", full_a["scripts"]), ("B", plan_b["scripts"])):
                label = f"{var}-{who}"
                full = _summary(_replay(work / f"{label}_penuh", wf, scripts))
                rows.append({"route": label, "frac": None, "cut_s": None, "method": "penuh",
                             **full})
                for frac in FRACTIONS:
                    tasks.append(ex.submit(_one, label, world, wf, scripts,
                                           full["sim_seconds"], frac, work))
                tasks.append(ex.submit(_one, label, world, wf, scripts, full["sim_seconds"],
                                       0.4, work, True))
            for c in ref[var]:
                if c["kind"] == "replan":
                    s = c["sim"]
                    rows.append({"route": f"{var}-A", "frac": None, "cut_s": c["cut_at_s"],
                                 "method": "replan tiruan A", **{k: s[k] for k in KEYS},
                                 "panels": s["panels"]["covered"],
                                 "panels_total": s["panels"]["total"],
                                 "defects": s["defects"]["found"],
                                 "defects_total": s["defects"]["total"]})
        rows += [t.result() for t in tasks]
    rows.sort(key=lambda r: (r["route"], r["cut_s"] or 0, r["method"]))
    return rows


def _ok(r: dict[str, Any]) -> bool:
    return (r["panels"] >= 0.9 * r["panels_total"] and r["collisions"] == 0
            and r["wrong_marks"] == 0 and r["mission_completed"])


def table(rows: list[dict[str, Any]]) -> list[str]:
    out = [("| Rute awal | Potong | Sesudah potong | Skor (berhenti) | Panel | Cacat | Tanda salah | "
            "Jarak aman | Tabrakan | Waktu | Baterai akhir | Lulus |"), "|" + "---|" * 12]
    for r in rows:
        cut = "–" if r["cut_s"] is None else (
            f"{r['cut_s']:.0f} s" + (f" ({100 * r['frac']:.0f} %)" if r["frac"] else ""))
        how = {"replan": "replan B", "replan, deteksi ragu":
               f"replan B, deteksi ragu ({r.get('shots', 0)} tembakan dekat)"}.get(r["method"],
                                                                               r["method"])
        stop = f" ({r['stop_score']})" if "stop_score" in r else ""
        out.append(f"| {r['route']} | {cut} | {how} | {r['score']}{stop} | {r['panels']}/"
                   f"{r['panels_total']} | {r['defects']}/{r['defects_total']} | "
                   f"{r['wrong_marks']} | {r['safe_share']:.2f} | {r['collisions']} | "
                   f"{r['sim_seconds']:.1f} s | {r['battery_end']}% | "
                   f"{'ya' if _ok(r) else 'TIDAK'} |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args(argv)
    rows = run(args.jobs)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "m5_replan.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False),
                                        encoding="utf-8")
    replans = [r for r in rows if r["method"].startswith("replan,") or r["method"] == "replan"]
    ok = sum(_ok(r) for r in replans)
    lines = ["# Replan M5 planner B di simulator (kontrak v0.3 tahap 5)", "",
             ("Dibuat `python experiments/m5_replan_compare.py`. Tiap rute dipotong seperti tombol "
              "\"Rencanakan ulang\" dengan detektor `oracle` headless; `progress` dari simulator "
              "dikirim ke `/plan` (dunia tanpa letak cacat), skrip replan B diterbangkan dari "
              "detik potong di run yang sama. Skor resmi simulator headless; angka dalam kurung = "
              "skor bila drone berhenti di detik potong. Lulus = panel >= 90 %, 0 tabrakan, "
              "0 tanda salah, misi selesai (mendarat di H). Baris \"deteksi ragu\": progress yang sama "
              "dengan semua deteksi dikirim `marked: false`, `conf` 0,4, untuk menguji tembakan "
              "dekat (oracle selalu memberi skor 1)."), "", *table(rows), "",
             f"Replan B lulus: {ok}/{len(replans)}.", ""]
    (OUT / "m5_replan.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if ok == len(replans) else 1


if __name__ == "__main__":
    raise SystemExit(main())
