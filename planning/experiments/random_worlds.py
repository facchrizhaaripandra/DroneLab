"""Target acak per run: rencana planner B untuk SEMUA calon petak sawah dan banyak undian paket,
diterbangkan dan dinilai oleh kode simulator (replay_parts.mjs). Satu perintah:

    python experiments/random_worlds.py            # 24 petak sawah + lahan + 10 undian x 2 kota
    python experiments/random_worlds.py --m4-seeds 30 --json experiments/results/acak/hasil.json
    python experiments/random_worlds.py --wind 3,90 --send-wind   # R10: berangin, planner tahu

Sejak main d7d31b9 gateway mengundi target tiap run (M3 sawah: 1-2 petak dari 24 calon; M4: tiga
paket berurutan). Angka di sini dari skor resmi simulator; perkiraan model B dipisahkan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PLANNING = HERE.parent
REPO = PLANNING.parent
sys.path.insert(0, str(PLANNING))
sys.path.insert(0, str(HERE))

from dronelab_planner.integration.contract import plan_gateway  # noqa: E402
from dronelab_planner.integration.picks import field_candidates, parcel_world  # noqa: E402
from dronelab_planner.rl.worlds import gateway_body  # noqa: E402
from rl_compare import official  # noqa: E402


def _load(scenario: str, variant: str) -> dict[str, Any]:
    path = REPO / "backend" / "worlds" / f"{scenario}__{variant}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def cases(m4_seeds: int, m3: bool = True, m4: bool = True) -> list[tuple[str, str, str, dict]]:
    """(scenario, variant, label, berkas dunia hasil undian) untuk semua kasus uji."""
    out: list[tuple[str, str, str, dict]] = []
    if m3:
        for i, w in enumerate(field_candidates(_load("m3_agri", "sawah"))):
            f = w["config"]["mission"]["field"]
            label = f"petak {i + 1:02d} ({w['pick']['paddies']} petak, {f['min']}..{f['max']})"
            out.append(("m3_agri", "sawah", label, w))
        out.append(("m3_agri", "lahan", "tetap", _load("m3_agri", "lahan")))
    if m4:
        for variant in ("kota", "acak"):
            stored = _load("m4_delivery", variant)
            for seed in range(m4_seeds):
                w = parcel_world(stored, seed)
                trips = ", ".join(f"{a}->{b}" for a, b in w["pick"]["parcels"])
                out.append(("m4_delivery", variant, f"undian {seed}: {trips}", w))
    return out


def plan_case(scenario: str, variant: str, label: str, world: dict[str, Any], out_dir: Path,
              wind: tuple[float, float] | None = None, send_wind: bool = False,
              extra_params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Rencanakan lewat `/plan` (bentuk gateway); tulis dunia dan skrip ke `out_dir`."""
    tag = f"{label}|{wind}|{send_wind}|{sorted(extra_params.items()) if extra_params else ''}"
    key = f"{scenario}__{variant}_{hashlib.sha1(tag.encode()).hexdigest()[:8]}"
    world_file = out_dir / f"{key}_dunia.json"
    world_file.write_text(json.dumps(world, ensure_ascii=False), encoding="utf-8")
    params: dict[str, Any] = dict(extra_params or {})
    if wind and send_wind:
        params["wind"] = {"speed": wind[0], "dir": wind[1]}
    reply = plan_gateway(gateway_body(scenario, variant, world, **params))
    files = []
    for i, part in enumerate(reply["scripts"]):
        f = out_dir / f"{key}_{i + 1}.dsl"
        f.write_text(part + "\n", encoding="utf-8")
        files.append(str(f))
    return {"scenario": scenario, "variant": variant, "label": label, "stats": reply["stats"],
            "wind": list(wind) if wind else None, "send_wind": bool(wind and send_wind),
            "meta": reply["meta"], "warnings": reply["warnings"], "parts": len(files),
            "world_file": str(world_file), "files": files}


def replay_case(run: dict[str, Any]) -> dict[str, Any]:
    """Terbangkan skrip `plan_case` di simulator headless dan nilai dengan skor resmi."""
    wind = run["wind"]
    extra = ["--wind", f"{wind[0]},{wind[1]}"] if wind else []
    proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), run["world_file"], *run["files"],
                           *extra],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"replay {run['label']} gagal: {proc.stderr[-800:]}")
    run = dict(run, replay=json.loads(proc.stdout))
    run["official"] = official(run)
    return run


def run_case(scenario: str, variant: str, label: str, world: dict[str, Any], out_dir: Path,
             wind: tuple[float, float] | None = None, send_wind: bool = False,
             extra_params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Rencanakan lewat `/plan` (bentuk gateway), lalu terbangkan di simulator headless."""
    return replay_case(plan_case(scenario, variant, label, world, out_dir, wind, send_wind,
                                 extra_params))


def run_many(jobs: list[tuple], out_dir: Path, workers: int = 1) -> list[dict[str, Any]]:
    """`run_case` untuk banyak kasus. Perencanaan berurutan (batas waktu planner tidak terganggu
    thread lain); replay node sejajar sebanyak `workers`. Urutan hasil = urutan `jobs`. Tiap job:
    (scenario, variant, label, world[, wind, send_wind, extra_params])."""
    planned = [plan_case(sc, var, label, world, out_dir, *rest)
               for sc, var, label, world, *rest in jobs]
    if workers <= 1:
        return [replay_case(r) for r in planned]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(replay_case, planned))


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{100 * v:.1f}%"


def table(runs: list[dict[str, Any]]) -> str:
    rows = ["| Dunia | Kasus | Bagian | Skor resmi run (per bagian) | Selesai | Ringkasan resmi | "
            "Perkiraan B |",
            "|---|---|---|---|---|---|---|"]
    for r in runs:
        o = r["official"]
        scores = f"{o['run_score']} ({', '.join(str(v) for v in o['scores'])})"
        if "coverage" in o:
            summary = (f"cakupan {_pct(o['coverage'])}, terbuang {_pct(o['waste'])}, envelope "
                       f"{_pct(o['envelope'])}, noSpray {o['nospray_l']:.1f} L, "
                       f"{o['collisions']} tabrakan")
            est = f"cakupan {r['stats']['coverage_pct']:.0f}%"
        else:
            summary = (f"pickup/drop {_count(r, 'pickup')}/{_count(r, 'drop')}, "
                       f"{o['time_s']:.0f} s, baterai terpakai {o['battery_used']:.0f}%, "
                       f"{o['collisions']} tabrakan")
            est = f"{r['stats']['est_time_s']:.0f} s"
        rows.append(f"| {r['scenario']}/{r['variant']} | {r['label']} | {r['parts']} | {scores} | "
                    f"{'ya' if o['completed'] else 'TIDAK'} | {summary} | {est} |")
    return "\n".join(rows)


def _count(run: dict[str, Any], kind: str) -> int:
    return sum(p.get("counts", {}).get(kind, 0) for p in run["replay"]["parts"])


def summary(runs: list[dict[str, Any]]) -> list[str]:
    """Ringkasan per dunia: selesai, skor resmi, cakupan terendah/rata-rata (M3)."""
    out = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        groups.setdefault(f"{r['scenario']}/{r['variant']}", []).append(r)
    for name, rs in groups.items():
        os_ = [r["official"] for r in rs]
        done = sum(1 for o in os_ if o["completed"])
        sc = [o["run_score"] for o in os_]
        line = (f"- {name}: {len(rs)} kasus, selesai {done}/{len(rs)}, skor resmi run rata-rata "
                f"{statistics.mean(sc):.1f} (terendah {min(sc):.0f})")
        if "coverage" in os_[0]:
            cov = [o["coverage"] for o in os_]
            line += (f", cakupan rata-rata {_pct(statistics.mean(cov))}, terendah "
                     f"{_pct(min(cov))}, noSpray total {sum(o['nospray_l'] for o in os_):.1f} L")
        line += f", tabrakan {sum(o['collisions'] for o in os_)}"
        out.append(line)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(HERE / "results" / "acak" / "kerja"),
                    help="skrip dan dunia hasil undian (tidak di-commit)")
    ap.add_argument("--json", default=None, help="simpan hasil lengkap ke berkas JSON ini")
    ap.add_argument("--m4-seeds", type=int, default=10, help="undian paket per dunia M4")
    ap.add_argument("--only", choices=("m3", "m4"), default=None)
    ap.add_argument("--wind", default=None, help='terbang berangin tetap "kecepatan,arah"')
    ap.add_argument("--send-wind", action="store_true", help="kirim angin itu sebagai params.wind")
    ap.add_argument("--jobs", type=int, default=4, help="replay sejajar")
    args = ap.parse_args(argv)
    wind = None
    if args.wind:
        s, d = (float(v) for v in args.wind.split(","))
        wind = (s, d)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(*c, wind, args.send_wind)
            for c in cases(args.m4_seeds, args.only != "m4", args.only != "m3")]
    runs = run_many(jobs, out_dir, args.jobs)
    print(table(runs))
    print()
    print("\n".join(summary(runs)))
    if args.json:
        Path(args.json).write_text(json.dumps(runs, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
