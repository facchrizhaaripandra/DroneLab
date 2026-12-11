"""R3: uji paritas lingkungan latih RL <-> simulator.

Jalur yang sama dinilai dua kali:
  - lingkungan latih (`dronelab_planner.rl`): metrik planner (`core/metrics.py`, model dosis
    `core/simdose.py`) atas rencana yang sudah dipasca-proses seperti `/plan`;
  - simulator: skrip rencana itu (`plan_to_script`) di-`parse()` dan diterbangkan headless dengan
    kode simulator sendiri (`experiments/replay_parts.mjs`).
Kasus: urutan klasik, urutan lain (dibalik, acak), dan jalur yang sengaja melanggar zona
(lajur menembus noSpray; rute M4 menembus noFly).

Toleransi (usulan docs/rl.md): cakupan <= 5 poin persen, waktu <= 10%, pelanggaran zona identik
(ada/tidak).

    python experiments/rl_parity.py [--out folder] [--json hasil.json]   # tanpa angin (R3)
    python experiments/rl_parity.py --wind --seeds 5 [--jobs 6]          # dengan angin (R10-3)

`--wind`: M3 saja. Petak sawah hasil undian dan lahan tetap (dunia `wind_parity.py`), angin
1,5 m/s ke 0°, 3 m/s ke 90°, 4,5 m/s ke 225°. `params.wind` dikirim seperti simulator (planner tahu
angin), dan replay terbang dengan angin yang sama (`replay_parts.mjs --wind`).
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PLANNING = HERE.parent
REPO = PLANNING.parent
sys.path.insert(0, str(PLANNING))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from dronelab_planner.core.metrics import compute_metrics  # noqa: E402
from dronelab_planner.core.planner import Plan, Problem  # noqa: E402
from dronelab_planner.coverage.sweep import build_sweep_plan  # noqa: E402
from dronelab_planner.integration.adapter import plan_to_script  # noqa: E402
from dronelab_planner.integration.contract import worlds_dir  # noqa: E402
from dronelab_planner.rl.env_coverage import CoverageEnv, best_config  # noqa: E402
from dronelab_planner.rl.env_delivery import DeliveryEnv  # noqa: E402
from dronelab_planner.rl.worlds import gateway_problem  # noqa: E402
from dronelab_planner.routing.model import RoutingInstance  # noqa: E402

TAIL_S = 3.0                       # src/headless.js: detik tunggu setelah skrip selesai
COVERAGE_TOL, TIME_TOL = 5.0, 0.10
_ZONE_S = re.compile(r"([\d.]+)\s*s di zona terlarang")


def _without(problem: Problem, kind: str) -> Problem:
    d = problem.to_dict()
    d["zones"] = {k: v for k, v in d["zones"].items() if k != kind}
    return Problem.from_dict(d)


# Zona noFly uji di peta kota, tepat di jalur lurus ambil -> antar (zona pertama kota sebelum A
# menghapus noFly M4). Kasus pelanggaran noFly tidak bergantung pada isi backend/worlds.
TEST_NOFLY = {"min": [-60, -72], "max": [-36, -48]}


def nofly_test_world() -> dict[str, Any]:
    """Isi berkas dunia kota + satu zona noFly uji (bentuk sama dengan backend/worlds/*.json)."""
    stored = json.loads((worlds_dir() / "m4_delivery__kota.json").read_text(encoding="utf-8"))
    stored = copy.deepcopy(stored)
    stored["config"]["mission"]["noFly"] = [TEST_NOFLY]
    return stored


def _replay(world: str | dict[str, Any], scripts: list[str], out: Path,
            name: str, wind: tuple[float, ...] | None = None) -> dict[str, Any]:
    """`world`: nama dunia di backend/worlds, atau isi berkas dunia (ditulis ke `out`)."""
    if isinstance(world, dict):
        wf = out / f"{name}_dunia.json"
        wf.write_text(json.dumps(world), encoding="utf-8")
        world = str(wf)
    files = []
    for i, s in enumerate(scripts):
        f = out / f"{name}_{i + 1}.dsl"
        f.write_text(s + "\n", encoding="utf-8")
        files.append(str(f))
    extra = ["--wind", ",".join(f"{v:g}" for v in wind)] if wind else []
    p = subprocess.run(["node", str(HERE / "replay_parts.mjs"), world, *files, *extra], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8", check=False)
    if p.returncode != 0:
        raise RuntimeError(f"replay {name} gagal: {p.stderr[-500:]}")
    return json.loads(p.stdout)


def _sim_summary(rp: dict[str, Any]) -> dict[str, Any]:
    parts = rp["parts"]
    if not all(p.get("parse_ok") and p.get("ok") for p in parts):
        return {"ok": False, "errors": [p.get("parse_errors") or p.get("errors") for p in parts]}
    t = sum(p["sim_seconds"] - (0.0 if p["mission_completed"] else TAIL_S) for p in parts)
    out: dict[str, Any] = {"ok": True, "time": t, "collisions": sum(p["collisions"] for p in parts)}
    if rp.get("parts_joined"):
        # M3: semua bagian diterbangkan penuh satu per satu (tanpa jeda di H); jeda dibandingkan
        # terpisah (`pad_s`: jeda yang tercatat di run tunggal, lihat `_pad_seconds`)
        c = rp["parts_joined"]
        out.update(coverage=100.0 * c["coverage"], zone=c["nospray_l"] > 1e-6,
                   zone_amount=c["nospray_l"])
    else:
        notes = " ".join(b["note"] for b in parts[-1].get("breakdown", []))
        m = _ZONE_S.search(notes)
        secs = float(m.group(1)) if m else 0.0
        out.update(zone=secs > 0, zone_amount=secs, score=parts[-1]["score"],
                   completed=parts[-1]["mission_completed"])
    return out


def _env_summary(problem: Problem, plan: Plan, kind: str) -> dict[str, Any]:
    m = compute_metrics(problem, plan)
    # M4: misi simulator selesai saat drop berhasil, jadi bandingkan waktu sampai drop
    # M3: waktu terbang tanpa jeda di H, sebanding dengan bagian yang diterbangkan satu per satu
    out = {"time": m["time"] - m.get("pad_s", 0.0) if kind == "spray" else m["time_to_last_drop"]}
    if kind == "spray":
        cells = m["violations"].get("sprayed_nospray_cells", 0)
        out.update(coverage=m["coverage"], zone=cells > 0, zone_amount=cells)
    else:
        out.update(zone=m["violations"].get("no_fly", 0) > 0,
                   zone_amount=m["violations"].get("no_fly", 0))
    return out


def cases() -> list[tuple[str, str, str, Problem, Plan, Any]]:
    """(nama, dunia, kind, problem untuk menilai, rencana, prepared)."""
    out = []
    rnd = random.Random(0)
    for var in ("sawah", "lahan"):
        prob, pre = gateway_problem("m3_agri", var)
        env = CoverageEnv(prob, best_config(prob, pre.options), pre.postprocess)
        co = env.classical_order()
        out.append((f"{var}: urutan klasik", f"m3_agri__{var}", "spray", prob, env.plan(co), pre))
        rev = [(i, not r) for i, r in reversed(co)]
        masked = not all(env.approach_ok[i][r] or not any(env.approach_ok[i]) for i, r in rev)
        out.append((f"{var}: urutan dibalik" + (" (ditopeng)" if masked else ""),
                    f"m3_agri__{var}", "spray", prob, env.plan(rev), pre))
        for k in range(3):                  # acak 1-2: tidak dipakai saat memas model waktu
            order = []
            env.reset(seed=k)
            while len(order) < len(env.lanes):
                a = rnd.choice([int(a) for a in np.flatnonzero(env.action_masks())])
                env.step(a)
                order.append((a // 2, bool(a % 2)))
            out.append((f"{var}: urutan acak {k}", f"m3_agri__{var}", "spray", prob,
                        env.plan(order), pre))
    # sengaja melanggar: lajur dirancang tanpa zona noSpray, dinilai dengan zona aslinya
    prob, pre = gateway_problem("m3_agri", "lahan")
    cfg = replace(best_config(prob, pre.options), order=None)
    bad = build_sweep_plan(_without(prob, "no_spray"), cfg)
    assert isinstance(bad, Plan)
    out.append(("lahan: lajur menembus noSpray", "m3_agri__lahan", "spray", prob,
                pre.postprocess(bad), pre))
    for var in ("kota", "acak"):
        prob, pre = gateway_problem("m4_delivery", var)
        env = DeliveryEnv(prob)
        out.append((f"{var}: urutan klasik", f"m4_delivery__{var}", "delivery", prob,
                    pre.postprocess(env.plan([0])), pre))
    test_world = nofly_test_world()
    prob, pre = gateway_problem("m4_delivery", "kota", stored=test_world)
    assert prob.to_dict()["zones"].get("no_fly"), "dunia uji harus punya zona noFly"
    bad_route = RoutingInstance(_without(prob, "no_fly")).build_plan([0], {"method": "lurus"})
    out.append(("kota (+ zona noFly uji): rute menembus noFly", test_world, "delivery", prob,
                pre.postprocess(bad_route), pre))
    return out


WINDS = ((1.5, 0.0), (3.0, 90.0), (4.5, 225.0))


def wind_cases() -> list[tuple[str, Any, str, Problem, Plan, Any, tuple[float, float]]]:
    """M3 berangin: (nama, dunia, kind, problem, rencana, prepared, angin)."""
    from wind_parity import test_worlds

    out = []
    rnd = random.Random(0)
    for sc, var, label, stored in test_worlds():
        for wind in WINDS:
            prob, pre = gateway_problem(sc, var, stored=stored,
                                        wind={"speed": wind[0], "dir": wind[1]})
            env = CoverageEnv(prob, best_config(prob, pre.options), pre.postprocess)
            tag = f"{var} {label}, angin {wind[0]:g} m/s ke {wind[1]:g}°"
            co = env.classical_order()
            orders = [("urutan klasik", co)]
            rev = [(i, not r) for i, r in reversed(co)]
            masked = not all(env.approach_ok[i][r] or not any(env.approach_ok[i])
                             for i, r in rev)
            orders.append(("urutan dibalik" + (" (ditopeng)" if masked else ""), rev))
            for k in range(2):
                order = []
                env.reset(seed=k)
                while len(order) < len(env.lanes):
                    a = rnd.choice([int(a) for a in np.flatnonzero(env.action_masks())])
                    env.step(a)
                    order.append((a // 2, bool(a % 2)))
                orders.append((f"urutan acak {k}", order))
            for name, order in orders:
                out.append((f"{tag}: {name}", stored, "spray", prob, env.plan(order), pre, wind))
    return out


SEED_STEP = 7.3    # seed hembusan ke-k = k x SEED_STEP (k = 0 sama dengan replay biasa)


def _mean_sims(sims: list[dict[str, Any]]) -> dict[str, Any]:
    """Rata-rata beberapa seed hembusan: cakupan dan waktu rata-rata, zona bila ada seed yang
    melanggar, tabrakan dijumlah. Cakupan tiap seed disimpan di `coverage_seeds`."""
    if not all(s["ok"] for s in sims):
        return next(s for s in sims if not s["ok"])
    out = dict(sims[0])
    out["time"] = sum(s["time"] for s in sims) / len(sims)
    out["collisions"] = sum(s["collisions"] for s in sims)
    if "coverage" in out:
        out["coverage_seeds"] = [round(s["coverage"], 2) for s in sims]
        out["coverage"] = sum(s["coverage"] for s in sims) / len(sims)
        out["zone"] = any(s["zone"] for s in sims)
        out["zone_amount"] = max(s["zone_amount"] for s in sims)
    return out


def run(out: Path, wind: bool = False, jobs: int = 1, seeds: int = 1) -> list[dict[str, Any]]:
    """`seeds` > 1 (hanya dengan angin): simulator diterbangkan dengan sekian seed hembusan dan
    model dibandingkan dengan rata-ratanya (browser mengundi hembusan per run; model menghitung
    cakupan harapan, `simdose.gust_dose_factors`)."""
    out.mkdir(parents=True, exist_ok=True)
    todo = (wind_cases() if wind
            else [(*c, None) for c in cases()])
    prepared = []
    for k, (name, world, kind, prob, plan, pre, w) in enumerate(todo):
        script = plan_to_script(plan, pre.bounds, pre.spray_speed, pre.transit_speed)
        prepared.append((k, name, world, kind, _env_summary(prob, plan, kind),
                         script["scripts"], w))

    def fly(item: tuple) -> dict[str, Any]:
        k, _, world, _, _, scripts, w = item
        if not w or seeds <= 1:
            return _sim_summary(_replay(world, scripts, out, f"kasus{k + 1}", w))
        return _mean_sims([_sim_summary(_replay(world, scripts, out, f"kasus{k + 1}",
                                                (*w, s * SEED_STEP)))
                           for s in range(seeds)])

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        sims = list(pool.map(fly, prepared))
    rows = []
    for (_, name, _, kind, env, _, _), sim in zip(prepared, sims, strict=True):
        row: dict[str, Any] = {"case": name, "kind": kind, "env": env, "sim": sim}
        if sim["ok"]:
            dt = abs(env["time"] - sim["time"]) / sim["time"]
            row["time_rel"] = dt
            row["zone_same"] = env["zone"] == sim["zone"]
            ok = dt <= TIME_TOL and row["zone_same"]
            if kind == "spray":
                row["coverage_diff"] = env["coverage"] - sim["coverage"]
                ok = ok and abs(row["coverage_diff"]) <= COVERAGE_TOL
            row["pass"] = ok
        else:
            row["pass"] = False
        row["masked"] = "(ditopeng)" in name      # jalur yang tidak bisa dipilih RL
        rows.append(row)
    return rows


def table(rows: list[dict[str, Any]]) -> str:
    lines = ["| Kasus | Cakupan latih / sim (selisih) | Waktu latih / sim (selisih) | "
             "Pelanggaran zona latih / sim | Lulus |", "|---|---|---|---|---|"]
    for r in rows:
        e, s = r["env"], r["sim"]
        if not s["ok"]:
            lines.append(f"| {r['case']} | – | – | – | gagal dijalankan: {s['errors']} |")
            continue
        cov = (f"{e['coverage']:.1f}% / {s['coverage']:.1f}% ({r['coverage_diff']:+.1f})"
               if r["kind"] == "spray" else "–")
        masked = " (tidak bisa dipilih RL)" if r["masked"] else ""
        unit = "sel" if r["kind"] == "spray" else "segmen"
        sim_unit = "L" if r["kind"] == "spray" else "s"
        zone = (f"{'ya' if e['zone'] else 'tidak'} ({e['zone_amount']} {unit}) / "
                f"{'ya' if s['zone'] else 'tidak'} ({s['zone_amount']:.1f} {sim_unit})")
        lines.append(f"| {r['case']} | {cov} | {e['time']:.0f} s / {s['time']:.0f} s "
                     f"({100 * r['time_rel']:.0f}%) | {zone} | "
                     f"{'ya' if r['pass'] else 'TIDAK'}{masked} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(HERE / "results" / "rl_parity"))
    ap.add_argument("--json", default=None)
    ap.add_argument("--wind", action="store_true", help="kasus M3 berangin (R10-3)")
    ap.add_argument("--jobs", type=int, default=1, help="replay sejajar")
    ap.add_argument("--seeds", type=int, default=1,
                    help="dengan --wind: rata-rata sekian seed hembusan")
    args = ap.parse_args(argv)
    rows = run(Path(args.out).resolve(), args.wind, args.jobs, args.seeds)
    print(table(rows))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False, default=float),
                                   encoding="utf-8")
    return 0 if all(r["pass"] for r in rows if not r["masked"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
