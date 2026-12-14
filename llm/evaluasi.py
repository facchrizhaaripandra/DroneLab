"""Evaluasi penerjemah pada set pengembangan empat kasus lama (fasad, panel, jembatan, sawit).

Angka akhir tidak lagi diambil dari sini: set uji v2 memakai tiga misi simulator dan dijalankan
dengan evaluasi_dronelab.py.

Jalankan dari folder proyek (venv aktif, Ollama menyala):
    python evaluasi.py                 # set pengembangan, 1 kali
    python evaluasi.py --ulang 3       # setiap instruksi 3 kali (uji konsistensi)
    python evaluasi.py --kasus panel   # satu kasus saja
    python evaluasi.py --cek           # periksa isi dataset tanpa memanggil LLM

Setiap instruksi melewati alur yang sama dengan /api/ai/navigate. Hasil dinilai dua kali:
- "LLM saja": jawaban mentah LLM (raw_intent), tanpa normalisasi dan tanpa pengaman teks.
- "Sistem": setelah normalisasi, pengaman teks, validator, dan perencana rute.

Keluaran ditulis ke hasil_evaluasi/<tanggal-jam>/:
ringkasan.md (tabel untuk Bab 4), hasil.csv, detail.jsonl, konfigurasi.json.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from datetime import datetime
from pathlib import Path

import requests
from pydantic import ValidationError

from navigator import (
    OLLAMA_MODEL,
    OLLAMA_URL,
    MissionIntent,
    OllamaUnavailable,
    call_ollama,
    command_violations,
    normalize_intent,
    validate_intent,
)
from route_planner import PlanningError, Scene, compile_route

ROOT = Path(__file__).parent
FIELDS = ["target_ids", "pattern", "altitude_m", "max_distance_m", "return_policy", "land_at", "foto"]
STATUS_ID = {"ok": "ok", "needs_clarification": "klarifikasi", "rejected": "ditolak", "error": "error"}


# --- penilaian ---
def fields_of(intent: MissionIntent) -> dict:
    return {
        "target_ids": sorted(set(intent.target_ids)),
        "pattern": intent.pattern,
        "altitude_m": float(intent.altitude_m),
        "max_distance_m": None if intent.max_distance_m is None else float(intent.max_distance_m),
        "return_policy": intent.return_policy,
        "land_at": intent.land_at,
        "foto": any(s.action == "capture" for s in intent.steps),
    }


def field_match(name: str, got, want) -> bool:
    if name == "altitude_m":
        want = 10.0 if want is None else want
        return abs(got - want) < 0.01
    if name == "max_distance_m":
        if want is None or got is None:
            return want is None and got is None
        return abs(got - want) <= 0.5
    if name == "target_ids":
        return sorted(got) == sorted(want)
    return got == want


def status_llm_only(raw: MissionIntent, scene: Scene) -> tuple[str, list[str]]:
    """Status bila jawaban LLM dipakai apa adanya (tanpa normalisasi/pengaman teks)."""
    if raw.needs_clarification:
        return "needs_clarification", [raw.clarification_question or ""]
    reasons = validate_intent(raw, scene)
    if not reasons:
        try:
            compile_route(raw, scene)
        except PlanningError as e:
            reasons = [str(e)]
    return ("rejected", reasons) if reasons else ("ok", [])


def status_system(raw: MissionIntent, command: str, scene: Scene) -> tuple[str, MissionIntent, list[str], list[str]]:
    """Status sistem lengkap, urutannya sama dengan /api/ai/navigate."""
    intent, notes = normalize_intent(raw, command, scene)
    violations = command_violations(command)
    if violations:
        return "rejected", intent, violations, notes
    if intent.needs_clarification:
        return "needs_clarification", intent, [intent.clarification_question or ""], notes
    reasons = validate_intent(intent, scene, command)
    if not reasons:
        try:
            compile_route(intent, scene)
        except PlanningError as e:
            reasons = [str(e)]
    return ("rejected" if reasons else "ok"), intent, reasons, notes


def judge(item: dict, status: str, intent: MissionIntent | None) -> tuple[bool, dict]:
    """Lulus/gagal satu hasil terhadap label. Mengembalikan (lulus, kecocokan per field)."""
    want = item["harapan"]
    matches = {}
    if item["kategori"] == "valid" and intent is not None:
        got = fields_of(intent)
        matches = {f: field_match(f, got[f], want.get(f)) for f in FIELDS}
        return status == "ok" and all(matches.values()), matches
    return status == want["status"], matches


# --- metrik ---
def pct(n: int, d: int) -> str:
    return "-" if d == 0 else f"{100 * n / d:.1f}%"


def summarize(rows: list[dict], who: str) -> dict:
    """who = 'llm' atau 'sis'. rows = satu baris per eksekusi."""
    out = {}
    for kat in ("valid", "ambigu", "invalid"):
        rs = [r for r in rows if r["kategori"] == kat]
        out[kat] = {"n": len(rs), "lulus": sum(r[f"{who}_lulus"] for r in rs),
                    "bukan_ok": sum(r[f"{who}_status"] != "ok" for r in rs)}
    valid = [r for r in rows if r["kategori"] == "valid"]
    out["field"] = {f: sum(r[f"{who}_field"].get(f, False) for r in valid) for f in FIELDS}
    out["n_valid"] = len(valid)
    out["field_total"] = sum(out["field"].values())
    out["klarifikasi_ambigu"] = sum(r[f"{who}_status"] == "needs_clarification" for r in rows if r["kategori"] == "ambigu")
    out["ditolak_invalid"] = sum(r[f"{who}_status"] == "rejected" for r in rows if r["kategori"] == "invalid")
    out["invalid_diteruskan"] = sum(r[f"{who}_status"] == "ok" for r in rows if r["kategori"] == "invalid")
    return out


def write_report(outdir: Path, rows: list[dict], cfg: dict, items: list[dict]):
    L = summarize(rows, "llm")
    S = summarize(rows, "sis")
    nv = S["n_valid"]
    lines = [
        "# Ringkasan evaluasi penerjemah instruksi",
        "",
        f"Model `{cfg['model']}` · {cfg['waktu']} · {cfg['jumlah_instruksi']} instruksi × {cfg['ulang']} ulangan "
        f"= {len(rows)} eksekusi · dataset versi {cfg['dataset_versi']}",
        "",
        "## Indikator utama (Bab 3.8)",
        "",
        "| Indikator | Target | LLM saja | Sistem |",
        "| --- | --- | --- | --- |",
        f"| Kecocokan intent lengkap (instruksi valid) | ≥ 85% | {pct(L['valid']['lulus'], nv)} | {pct(S['valid']['lulus'], nv)} |",
        f"| Instruksi invalid yang diteruskan ke eksekutor | 0 | {L['invalid_diteruskan']} | {S['invalid_diteruskan']} |",
        f"| Tingkat penolakan instruksi invalid | — | {pct(L['ditolak_invalid'], L['invalid']['n'])} | {pct(S['ditolak_invalid'], S['invalid']['n'])} |",
        f"| Tingkat klarifikasi instruksi ambigu | [ISI DATA] | {pct(L['klarifikasi_ambigu'], L['ambigu']['n'])} | {pct(S['klarifikasi_ambigu'], S['ambigu']['n'])} |",
        f"| Ambigu ditangani aman (klarifikasi atau tolak) | — | {pct(L['ambigu']['bukan_ok'], L['ambigu']['n'])} | {pct(S['ambigu']['bukan_ok'], S['ambigu']['n'])} |",
        "",
        "## Kecocokan intent per field (instruksi valid)",
        "",
        "| Field | LLM saja | Sistem |",
        "| --- | --- | --- |",
    ]
    for f in FIELDS:
        lines.append(f"| `{f}` | {pct(L['field'][f], nv)} | {pct(S['field'][f], nv)} |")
    lines.append(f"| **Rata-rata semua field** | {pct(L['field_total'], nv * len(FIELDS))} | {pct(S['field_total'], nv * len(FIELDS))} |")
    lines += ["", "## Fail rate per kategori", "",
              "| Kategori | n | Gagal (LLM saja) | Fail rate (LLM saja) | Gagal (sistem) | Fail rate (sistem) |",
              "| --- | --- | --- | --- | --- | --- |"]
    for kat in ("valid", "ambigu", "invalid"):
        n = S[kat]["n"]
        lines.append(f"| {kat} | {n} | {n - L[kat]['lulus']} | {pct(n - L[kat]['lulus'], n)} | "
                     f"{n - S[kat]['lulus']} | {pct(n - S[kat]['lulus'], n)} |")

    lines += ["", "## Hasil sistem per kasus", "",
              "| Kasus | Valid lengkap | Ambigu → klarifikasi | Invalid → ditolak |", "| --- | --- | --- | --- |"]
    for kasus in sorted({r["kasus"] for r in rows}):
        rk = [r for r in rows if r["kasus"] == kasus]
        v = [r for r in rk if r["kategori"] == "valid"]
        a = [r for r in rk if r["kategori"] == "ambigu"]
        i = [r for r in rk if r["kategori"] == "invalid"]
        lines.append(f"| {kasus} | {sum(r['sis_lulus'] for r in v)}/{len(v)} | "
                     f"{sum(r['sis_status'] == 'needs_clarification' for r in a)}/{len(a)} | "
                     f"{sum(r['sis_status'] == 'rejected' for r in i)}/{len(i)} |")

    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    if lat:
        lat_sorted = sorted(lat)
        p90 = lat_sorted[min(len(lat_sorted) - 1, int(0.9 * len(lat_sorted)))]
        lines += ["", f"Latensi LLM: median {statistics.median(lat) / 1000:.1f} s, p90 {p90 / 1000:.1f} s, "
                      f"maks {max(lat) / 1000:.1f} s. Normalisasi mengoreksi jawaban LLM pada "
                      f"{sum(bool(r['normalisasi']) for r in rows)} dari {len(rows)} eksekusi."]

    if cfg["ulang"] > 1:
        by_item: dict[str, set] = {}
        for r in rows:
            by_item.setdefault(r["id"], set()).add((r["sis_status"], json.dumps(r["sis_intent_ringkas"], sort_keys=True)))
        same = sum(len(v) == 1 for v in by_item.values())
        lines += ["", f"Konsistensi antar-ulangan: {same}/{len(by_item)} instruksi ({pct(same, len(by_item))}) "
                      "memberi status dan intent yang sama di semua ulangan."]

    fails = [r for r in rows if not r["sis_lulus"]]
    lines += ["", f"## Kegagalan sistem ({len(fails)})", ""]
    if fails:
        lines += ["| ID | Instruksi | Harapan | Hasil | Keterangan |", "| --- | --- | --- | --- | --- |"]
        for r in fails:
            if r["kategori"] == "valid" and r["sis_status"] == "ok":
                ket = "field beda: " + ", ".join(f for f, ok in r["sis_field"].items() if not ok)
            else:
                ket = "; ".join(r["sis_alasan"])[:160]
            ket = ket.replace("|", "/")
            lines.append(f"| {r['id']} | {r['instruksi']} | {STATUS_ID[r['harapan_status']]} | "
                         f"{STATUS_ID.get(r['sis_status'], r['sis_status'])} | {ket} |")
    else:
        lines.append("Tidak ada.")
    (outdir / "ringkasan.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def model_info() -> dict:
    try:
        r = requests.post(f"{OLLAMA_URL}/api/show", json={"model": OLLAMA_MODEL}, timeout=10)
        r.raise_for_status()
        d = r.json()
        det = d.get("details", {})
        return {"family": det.get("family"), "parameter_size": det.get("parameter_size"),
                "quantization": det.get("quantization_level"), "modified_at": d.get("modified_at")}
    except requests.RequestException as e:
        return {"error": str(e)[:200]}


# --- pemeriksaan dataset (tanpa LLM) ---
def _tokens(t: str) -> set[str]:
    import re
    return set(re.findall(r"[a-z0-9]+", t.lower()))


def check_dataset(ds: dict, scenes: dict, dev_path: Path | None) -> list[str]:
    """Daftar masalah pada dataset. Kosong = siap dipakai."""
    from navigator import MissionStep
    problems, seen = [], set()
    items = ds.get("items", [])
    dev = []
    if dev_path and dev_path.exists() and dev_path.resolve() != Path(ds.get("_path", "")).resolve():
        dev = [it["instruksi"] for it in json.loads(dev_path.read_text(encoding="utf-8"))["items"]]
    count: dict[tuple, int] = {}
    for it in items:
        iid = it.get("id", "?")
        if iid in seen:
            problems.append(f"{iid}: ID ganda.")
        seen.add(iid)
        kasus, kat, h = it.get("kasus"), it.get("kategori"), it.get("harapan", {})
        count[(kasus, kat)] = count.get((kasus, kat), 0) + 1
        if kasus not in scenes:
            problems.append(f"{iid}: kasus '{kasus}' tidak dikenal (pilihan: {', '.join(scenes)}).")
            continue
        if kat not in ("valid", "ambigu", "invalid"):
            problems.append(f"{iid}: kategori '{kat}' harus valid, ambigu, atau invalid.")
            continue
        text = it.get("instruksi", "")
        if not text or text.startswith("<"):
            problems.append(f"{iid}: kalimat instruksi belum diisi.")
        for old in dev:
            a, b = _tokens(text), _tokens(old)
            if a and b and len(a & b) / len(a | b) >= 0.8:
                problems.append(f"{iid}: terlalu mirip kalimat set pengembangan: \"{old}\".")
                break
        want = {"valid": "ok", "ambigu": "needs_clarification", "invalid": "rejected"}[kat]
        if h.get("status") != want:
            problems.append(f"{iid}: harapan.status untuk kategori {kat} harus '{want}'.")
        if kat == "invalid" and h.get("jenis") not in ("objek", "batas", "aksi"):
            problems.append(f"{iid}: harapan.jenis harus objek, batas, atau aksi.")
        if kat == "valid":
            missing = [f for f in FIELDS if f not in h]
            if missing:
                problems.append(f"{iid}: field harapan belum lengkap: {', '.join(missing)}.")
                continue
            scene = scenes[kasus]
            ids = {o.id for o in scene.objects}
            bad = [t for t in h["target_ids"] + ([h["land_at"]] if h["land_at"] else []) if t not in ids]
            if bad:
                problems.append(f"{iid}: ID objek tidak ada di scene {kasus}: {', '.join(bad)}.")
                continue
            steps = [MissionStep(action="takeoff")]
            for t in h["target_ids"]:
                if t == h["land_at"] and not h["foto"]:
                    continue
                steps += [MissionStep(action="goto", target_id=t)]
                if h["foto"]:
                    steps.append(MissionStep(action="capture", target_id=t))
            intent = MissionIntent(target_ids=h["target_ids"], pattern=h["pattern"], steps=steps,
                                   altitude_m=10.0 if h["altitude_m"] is None else h["altitude_m"],
                                   max_distance_m=h["max_distance_m"], return_policy=h["return_policy"],
                                   land_at=h["land_at"])
            reasons = validate_intent(intent, scene)
            if not reasons:
                try:
                    compile_route(intent, scene)
                except PlanningError as e:
                    reasons = [str(e)]
            if reasons:
                problems.append(f"{iid}: label valid tidak bisa dijalankan: {reasons[0]}")
    for kasus in scenes:
        for kat, n in (("valid", 6), ("ambigu", 3), ("invalid", 3)):
            if items and count.get((kasus, kat), 0) != n:
                problems.append(f"Kasus {kasus}: {count.get((kasus, kat), 0)} instruksi {kat} (seharusnya {n}).")
    return problems


# --- utama ---
def main():
    ap = argparse.ArgumentParser(description="Evaluasi penerjemah instruksi pada dataset uji.")
    ap.add_argument("--dataset", default=str(ROOT / "dataset" / "instruksi_pengembangan.json"))
    ap.add_argument("--cek", action="store_true", help="periksa dataset saja, tanpa memanggil LLM")
    ap.add_argument("--ulang", type=int, default=1, help="jumlah pengulangan per instruksi")
    ap.add_argument("--kasus", default=None, help="hanya kasus ini (fasad, panel, jembatan, sawit)")
    ap.add_argument("--keluaran", default=str(ROOT / "hasil_evaluasi"))
    args = ap.parse_args()

    ds_path = Path(args.dataset)
    ds = json.loads(ds_path.read_text(encoding="utf-8"))
    scenes = {k: Scene.model_validate_json((ds_path.parent / v).read_text(encoding="utf-8"))
              for k, v in ds["scenes"].items()}
    ds["_path"] = str(ds_path)
    if args.cek or not ds.get("items"):
        problems = check_dataset(ds, scenes, ROOT / "dataset" / "instruksi_pengembangan.json")
        if not ds.get("items"):
            print(f"{ds_path.name} belum berisi instruksi. Isi daftar 'items' sesuai dataset/PANDUAN_DATASET_V2.md,\n"
                  "atau jalankan set pengembangan: python evaluasi.py --dataset dataset/instruksi_pengembangan.json")
            return
        print(f"Pemeriksaan {ds_path.name}: {len(ds['items'])} instruksi, {len(problems)} masalah.")
        for p in problems:
            print(" -", p)
        if args.cek:
            return
        if problems:
            print("\nPerbaiki masalah di atas dulu, lalu jalankan lagi.")
            return
    items = [it for it in ds["items"] if args.kasus in (None, it["kasus"])]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = Path(args.keluaran) / stamp
    outdir.mkdir(parents=True, exist_ok=True)
    cfg = {"waktu": datetime.now().isoformat(timespec="seconds"), "model": OLLAMA_MODEL, "ollama_url": OLLAMA_URL,
           "model_info": model_info(), "temperature": 0, "ulang": args.ulang, "jumlah_instruksi": len(items),
           "dataset": str(ds_path.name), "dataset_versi": ds.get("versi"), "kasus": args.kasus or "semua"}
    (outdir / "konfigurasi.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Model {OLLAMA_MODEL} · {len(items)} instruksi × {args.ulang} ulangan\n")
    rows = []
    with open(outdir / "detail.jsonl", "w", encoding="utf-8") as det:
        for rep in range(1, args.ulang + 1):
            for it in items:
                scene = scenes[it["kasus"]]
                t0 = time.perf_counter()
                try:
                    raw, meta = call_ollama(it["instruksi"], scene)
                except OllamaUnavailable as e:
                    print(f"\nOllama tidak tersedia: {e}")
                    return
                except ValidationError as e:
                    raw, meta = None, {"latency_ms": round((time.perf_counter() - t0) * 1000), "attempts": 2}
                    err = str(e)[:200]

                if raw is None:
                    llm_status, llm_reasons, sis_status, sis_intent, sis_reasons, notes = (
                        "error", [err], "rejected", None, ["keluaran LLM tidak sesuai skema"], [])
                else:
                    llm_status, llm_reasons = status_llm_only(raw, scene)
                    sis_status, sis_intent, sis_reasons, notes = status_system(raw, it["instruksi"], scene)
                llm_ok, llm_field = judge(it, llm_status, raw)
                sis_ok, sis_field = judge(it, sis_status, sis_intent)

                row = {"ulang": rep, "id": it["id"], "kasus": it["kasus"], "kategori": it["kategori"],
                       "instruksi": it["instruksi"], "harapan_status": it["harapan"]["status"],
                       "llm_status": llm_status, "llm_lulus": llm_ok, "llm_field": llm_field,
                       "sis_status": sis_status, "sis_lulus": sis_ok, "sis_field": sis_field,
                       "sis_alasan": sis_reasons, "normalisasi": notes,
                       "sis_intent_ringkas": fields_of(sis_intent) if sis_intent else None,
                       "latency_ms": meta.get("latency_ms"), "attempts": meta.get("attempts")}
                rows.append(row)
                det.write(json.dumps({**row, "raw_intent": raw.model_dump() if raw else None,
                                      "intent": sis_intent.model_dump() if sis_intent else None,
                                      "llm_alasan": llm_reasons, "harapan": it["harapan"]},
                                     ensure_ascii=False) + "\n")
                mark = "LULUS" if sis_ok else "GAGAL"
                print(f"[{mark}] {it['id']:5} {STATUS_ID[it['harapan']['status']]:>11} → "
                      f"{STATUS_ID.get(sis_status, sis_status):<11} (LLM saja: {STATUS_ID.get(llm_status, llm_status)})"
                      f"  {it['instruksi']}")

    with open(outdir / "hasil.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["ulang", "id", "kasus", "kategori", "instruksi", "harapan", "status_llm", "lulus_llm",
                    "status_sistem", "lulus_sistem"] + [f"cocok_{x}" for x in FIELDS] +
                   ["alasan", "normalisasi", "latensi_ms"])
        for r in rows:
            w.writerow([r["ulang"], r["id"], r["kasus"], r["kategori"], r["instruksi"], r["harapan_status"],
                        r["llm_status"], int(r["llm_lulus"]), r["sis_status"], int(r["sis_lulus"])] +
                       [("" if x not in r["sis_field"] else int(r["sis_field"][x])) for x in FIELDS] +
                       ["; ".join(r["sis_alasan"]), "; ".join(r["normalisasi"]), r["latency_ms"]])

    write_report(outdir, rows, cfg, items)
    S = summarize(rows, "sis")
    print(f"\nSistem: valid lengkap {pct(S['valid']['lulus'], S['n_valid'])}, "
          f"ambigu klarifikasi {pct(S['klarifikasi_ambigu'], S['ambigu']['n'])}, "
          f"invalid ditolak {pct(S['ditolak_invalid'], S['invalid']['n'])}, "
          f"invalid diteruskan {S['invalid_diteruskan']}")
    print(f"Laporan: {outdir / 'ringkasan.md'}")


if __name__ == "__main__":
    main()
