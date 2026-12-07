"""B8/B9: rencanakan keempat dunia lewat `POST /plan` (dalam proses), cek parse() simulator,
terbangkan headless, dan cetak tabel skor resmi.

Jalankan dari folder planning/ (butuh Node.js dan folder src/, backend/ di repo):
    python experiments/replay_worlds.py [--out experiments/results/replay] [--json hasil.json]
                                        [--wind-from-world] [--send-wind] [--planner rl]

Permintaan meniru isi yang diteruskan gateway: `world` = config berkas dunia, `params.variant`, dan
`params.limits` dari backend/app/plan_limits.py (near_alt 3, max_speed 8, spray_env 3-8 m / 4 m/s,
bounds = limits berkas dunia). Skor dihitung oleh kode simulator sendiri
(experiments/replay_parts.mjs), jadi angka ini skor resmi, bukan perkiraan model B (`stats`).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PLANNING = HERE.parent
REPO = PLANNING.parent
sys.path.insert(0, str(PLANNING))

from dronelab_planner.integration.contract import plan_gateway  # noqa: E402

WORLDS = [("m3_agri", "sawah"), ("m3_agri", "lahan"), ("m4_delivery", "kota"),
          ("m4_delivery", "acak")]


def gateway_request(scenario: str, variant: str) -> dict[str, Any]:
    stored = json.loads((REPO / "backend" / "worlds" / f"{scenario}__{variant}.json")
                        .read_text(encoding="utf-8"))
    limits = {"near_alt": 3, "max_speed": 8,
              "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
              "swath_width": {"factor": 0.8, "min": 2, "max": 7},
              "max_statements": 60, "bounds": stored["limits"]}
    return {"scenario": scenario, "world": stored["config"], "goal": {},
            "params": {"variant": variant, "limits": limits}}


def run_world(scenario: str, variant: str, out_dir: Path, world_wind: bool = False,
              send_wind: bool = False, planner: str = "classical") -> dict[str, Any]:
    request = gateway_request(scenario, variant)
    request["params"]["planner"] = planner
    wind = request["world"].get("wind")
    if send_wind and isinstance(wind, dict) and wind.get("speed"):
        request["params"]["wind"] = {"speed": wind["speed"], "dir": wind.get("dir", 0)}
    reply = plan_gateway(request)
    files = []
    for i, part in enumerate(reply["scripts"]):
        f = out_dir / f"{scenario}__{variant}_{planner}_{i + 1}.dsl"
        f.write_text(part + "\n", encoding="utf-8")
        files.append(str(f))
    extra: list[str] = []
    if world_wind and isinstance(wind, dict) and wind.get("speed"):
        extra = ["--wind", f"{wind['speed']},{wind.get('dir', 0)}"]
    proc = subprocess.run(["node", str(HERE / "replay_parts.mjs"), f"{scenario}__{variant}", *files,
                           *extra],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO,
                          check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"replay {scenario}/{variant} gagal: {proc.stderr[-800:]}")
    return {"scenario": scenario, "variant": variant, "stats": reply["stats"],
            "meta": reply["meta"],
            "warnings": reply["warnings"], "replay": json.loads(proc.stdout)}


def _pct(v: float) -> str:
    return f"{100 * v:.0f}%"


def table(results: list[dict[str, Any]]) -> str:
    rows = ["| Dunia | Planner | Bagian (pernyataan) | parse() | Skor per bagian | "
            "Ringkasan resmi | Perkiraan B |", "|---|---|---|---|---|---|---|"]
    for r in results:
        rp = r["replay"]
        parts = rp["parts"]
        stm = ", ".join(str(p["statements"]) for p in parts)
        parse_ok = "lolos" if all(p["parse_ok"] for p in parts) else "GAGAL"
        scores = ", ".join(f"{p.get('score', '-')} {p.get('grade', '')}".strip() for p in parts)
        coll = sum(p.get("collisions", 0) for p in parts)
        if rp["combined"]:
            c = rp["combined"]
            summary = (f"cakupan {_pct(c['coverage'])}, terbuang {_pct(c['waste'])}, envelope "
                       f"{_pct(c['envelope'])}, noSpray {c['nospray_l']:.1f} L, tangki kosong "
                       f"{c['empties']}x, {coll} tabrakan")
            est = f"cakupan {r['stats']['coverage_pct']:.0f}%"
        else:
            p = parts[-1]
            notes = {b["name"]: b["note"] for b in p.get("breakdown", [])}
            summary = "; ".join(f"{k}: {v}" for k, v in notes.items())
            est = f"{r['stats']['est_time_s']:.0f} s"
        planner = r["meta"]["planner"] + (f" ({r['meta']['model_version']})"
                                          if r["meta"].get("model_version") else "")
        rows.append(f"| {r['scenario']}/{r['variant']} | {planner} | {len(parts)} ({stm}) | "
                    f"{parse_ok} | {scores} | {summary} | {est} |")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(HERE / "results" / "replay"))
    ap.add_argument("--json", default=None, help="simpan hasil lengkap ke berkas JSON ini")
    ap.add_argument("--wind-from-world", action="store_true",
                    help="terbang dengan angin tetap dari config dunia (uji kepekaan)")
    ap.add_argument("--planner", choices=("classical", "rl"), default="classical",
                    help="params.planner yang dikirim (rl jatuh ke klasik bila bobot tidak ada)")
    ap.add_argument("--send-wind", action="store_true",
                    help="kirim angin config dunia sebagai params.wind (kompensasi hanyutan)")
    args = ap.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = [run_world(s, v, out_dir, args.wind_from_world, args.send_wind, args.planner)
               for s, v in WORLDS]
    print(table(results))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2, ensure_ascii=False),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
