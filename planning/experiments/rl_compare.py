"""R9: tabel RL vs klasik dari skor resmi simulator, satu perintah.

    python experiments/rl_compare.py                 # 3 ulangan, tabel ke layar dan berkas
    python experiments/rl_compare.py --repeats 1

Untuk tiap dunia (sawah, lahan, kota, acak) dan tiap planner (`params.planner` classical, rl):
`/plan` dalam proses -> skrip DSL -> `parse()` -> terbang headless dengan kode simulator
(`replay_worlds.run_world`), diulang `--repeats` kali. Kolom "resmi" dari simulator; kolom "model B"
dari `stats` planner dan diberi label terpisah, tidak dipakai untuk kesimpulan.
Hasil: experiments/results/rl/rl_vs_klasik.md dan .json (semua ulangan mentah).
Butuh Node.js, folder src/ dan backend/ di repo, dan bobot di planning/models/ (tanpa bobot,
baris RL ditandai "fallback classical").
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from replay_worlds import WORLDS, run_world  # noqa: E402

PLANNERS = ("classical", "rl")
RESULTS = HERE / "results" / "rl"


def _note_number(part: dict[str, Any], name: str) -> float | None:
    for b in part.get("breakdown", []):
        if b["name"] == name:
            m = re.search(r"-?\d+(\.\d+)?", b["note"])
            return float(m.group()) if m else None
    return None


def official(run: dict[str, Any]) -> dict[str, Any]:
    """Angka resmi satu ulangan (dari replay simulator) + perkiraan model B."""
    rp, parts = run["replay"], run["replay"]["parts"]
    out: dict[str, Any] = {
        "planner_used": run["meta"]["planner"],
        "model_version": run["meta"].get("model_version"),
        "parse_ok": all(p["parse_ok"] for p in parts),
        "scores": [p.get("score") for p in parts],
        "grades": [p.get("grade") for p in parts],
        "score": statistics.mean(p.get("score") or 0 for p in parts),
        "battery_used": sum(100 - p.get("battery_end", 100) for p in parts),
        "collisions": sum(p.get("collisions", 0) for p in parts),
        "model_length_m": run["stats"]["length_m"],
        "model_time_s": run["stats"]["est_time_s"],
        "model_energy": run["stats"]["est_energy"],
    }
    c = rp.get("combined")
    if c:                                                   # M3 semprot
        out.update(coverage=c["coverage"], waste=c["waste"], envelope=c["envelope"],
                   nospray_l=c["nospray_l"], empties=c["empties"], time_s=c["sim_seconds"],
                   completed=all(p.get("ok") and not p.get("errors") for p in parts) and (
                       bool(parts[-1].get("mission_completed"))
                       or all(p.get("script_state") == "done" for p in parts)),
                   model_coverage=run["stats"]["coverage_pct"] / 100,
                   run_score=c.get("score"))
    else:                                                   # M4 antar
        last = parts[-1]
        out.update(time_s=last.get("sim_seconds"), completed=bool(last.get("mission_completed")),
                   nofly_s=_note_number(last, "Kepatuhan zona"),
                   drop_err_m=_note_number(last, "Ketepatan"), run_score=last.get("score"))
    return out


def aggregate(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Rata-rata dan sebaran (simpangan baku populasi) atas ulangan."""
    agg: dict[str, Any] = {"n": len(runs)}
    for k in ("run_score", "score", "coverage", "waste", "time_s", "battery_used", "nospray_l", "nofly_s",
              "model_length_m", "model_time_s", "model_energy", "model_coverage"):
        vals = [r[k] for r in runs if r.get(k) is not None]
        if vals:
            agg[k] = (statistics.mean(vals), statistics.pstdev(vals))
    first = runs[0]
    agg.update(scores=first["scores"], grades=first["grades"],
               planner_used=sorted({r["planner_used"] for r in runs}),
               model_version=first["model_version"],
               all_completed=all(r["completed"] for r in runs),
               all_parse_ok=all(r["parse_ok"] for r in runs),
               collisions=max(r["collisions"] for r in runs),
               identical=all(r["scores"] == first["scores"]
                             and r.get("time_s") == first.get("time_s") for r in runs))
    return agg


def _ms(v: tuple[float, float] | None, fmt: str, scale: float = 1.0) -> str:
    if v is None:
        return "–"
    mean, sd = v[0] * scale, v[1] * scale
    return format(mean, fmt) + ("" if sd < 1e-9 else f" ± {format(sd, fmt)}")


def table(summary: dict[str, dict[str, dict[str, Any]]]) -> str:
    head = ("| Dunia | Planner | Skor resmi satu run (per bagian) | Cakupan | Terbuang | Waktu sim (s) | "
            "Baterai terpakai (%) | Pelanggaran zona | Misi selesai | Model B: panjang (m) / "
            "waktu (s) / energi |")
    rows = [head, "|" + "---|" * 10]
    for world, by_planner in summary.items():
        for planner, a in by_planner.items():
            used = "/".join(a["planner_used"])
            label = planner if used == planner else f"{planner} (fallback {used})"
            if a.get("model_version"):
                label += f" `{a['model_version']}`"
            per_part = ", ".join(f"{s} {g}" for s, g in zip(a["scores"], a["grades"], strict=True))
            if "coverage" in a:
                zone = f"noSpray {_ms(a.get('nospray_l'), '.1f')} L"
            else:
                zone = f"noFly {_ms(a.get('nofly_s'), '.1f')} s"
            if a["collisions"]:
                zone += f", {a['collisions']} tabrakan"
            done = "ya" if a["all_completed"] and a["all_parse_ok"] else "**tidak**"
            model = (f"{_ms(a.get('model_length_m'), '.0f')} / {_ms(a.get('model_time_s'), '.0f')}"
                     f" / {_ms(a.get('model_energy'), '.1f')}")
            run = a.get("run_score") or a["score"]
            rows.append(f"| {world} | {label} | {_ms(run, '.1f')} ({per_part}) | "
                        f"{_ms(a.get('coverage'), '.1f', 100)}{'%' if 'coverage' in a else ''} | "
                        f"{_ms(a.get('waste'), '.1f', 100)}{'%' if 'waste' in a else ''} | "
                        f"{_ms(a.get('time_s'), '.1f')} | {_ms(a.get('battery_used'), '.0f')} | "
                        f"{zone} | {done} | {model} |")
    return "\n".join(rows)


def verdict(summary: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    """Selisih skor resmi satu run RL − klasik per dunia (kalimat apa adanya). M3 sejak R10:
    semua bagian diterbangkan sebagai satu run (`replay_parts.mjs` combined), jadi rata-rata
    skor per bagian tidak sebanding bila jumlah bagian berbeda."""
    lines = []
    for world, p in summary.items():
        if "classical" not in p or "rl" not in p:
            continue
        key = "run_score" if "run_score" in p["rl"] and "run_score" in p["classical"] else "score"
        d = p["rl"][key][0] - p["classical"][key][0]
        word = "sama" if abs(d) < 0.05 else ("RL lebih baik" if d > 0 else "RL lebih buruk")
        extra = ""
        if "coverage" in p["rl"]:
            dc = 100 * (p["rl"]["coverage"][0] - p["classical"]["coverage"][0])
            extra = f", cakupan {dc:+.1f} poin"
        lines.append(f"- {world}: skor run {d:+.1f} ({word}){extra}")
    return lines


def run(repeats: int, out_dir: Path) -> dict[str, dict[str, dict[str, Any]]]:
    raw: dict[str, dict[str, list[dict[str, Any]]]] = {}
    replay_dir = HERE / "results" / "replay"
    replay_dir.mkdir(parents=True, exist_ok=True)
    for scenario, variant in WORLDS:
        world = f"{scenario}/{variant}"
        raw[world] = {}
        for planner in PLANNERS:
            raw[world][planner] = [official(run_world(scenario, variant, replay_dir,
                                                       planner=planner))
                                   for _ in range(repeats)]
    summary = {w: {p: aggregate(rs) for p, rs in ps.items()} for w, ps in raw.items()}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "rl_vs_klasik.json").write_text(
        json.dumps({"repeats": repeats, "runs": raw}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    identical = all(a["identical"] for ps in summary.values() for a in ps.values())
    md = [f"# RL vs klasik: skor resmi simulator ({repeats} ulangan per sel)", "",
          "Dibuat oleh `python experiments/rl_compare.py`. Skor, cakupan, terbuang, waktu, "
          "baterai, dan pelanggaran berasal dari kode simulator (replay headless, tanpa angin). "
          "Kolom \"Model B\" adalah perkiraan planner, bukan skor resmi. Nilai ditulis "
          "rata-rata ± simpangan baku (tanpa ± bila semua ulangan sama).", "",
          table(summary), "",
          "Misi selesai = semua bagian berjalan tanpa galat, dan misi simulator `completed` "
          "(lahan, kota, acak: berhenti saat target tercapai) atau semua bagian skrip tuntas "
          "(sawah: dua bagian berurutan, tiap bagian dinilai sebagai run sendiri).", "",
          "Selisih RL − klasik:", *verdict(summary), "",
          ("Semua ulangan identik (kebijakan dan replay headless deterministik)." if identical else
           "Ada ulangan yang berbeda; lihat sebaran di tabel."), ""]
    (out_dir / "rl_vs_klasik.md").write_text("\n".join(md), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--out", default=str(RESULTS))
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")         # konsol Windows (cp1252): tanda − dsb.
    summary = run(args.repeats, Path(args.out))
    print(table(summary))
    print("\n".join(["", "Selisih RL − klasik:", *verdict(summary)]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
