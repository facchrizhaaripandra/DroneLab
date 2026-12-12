"""Uji cepat penerjemah instruksi dengan Ollama sungguhan (tanpa server FastAPI).

Jalankan dari folder proyek (venv aktif, Ollama menyala):
    python eval_navigator.py

Setiap instruksi melewati alur yang sama dengan /api/ai/navigate:
Ollama -> normalisasi -> validator -> planner. Hasil dibandingkan dengan status
yang diharapkan, lalu dicetak ringkasan. Hasil lengkap disimpan ke
eval_result.json untuk bahan analisis.
"""

import json
import time

from navigator import (
    OLLAMA_MODEL,
    OllamaUnavailable,
    call_ollama,
    command_violations,
    normalize_intent,
    validate_intent,
)
from route_planner import PlanningError, compile_route, default_scene

# (instruksi, status yang diharapkan, pemeriksaan tambahan opsional)
CASES = [
    ("Terbang memutari GEDUNG_A setinggi 15 meter, foto tiap sisi, lalu pulang", "ok",
     lambda i: i.pattern == "orbit" and i.return_policy == "return_home" and i.altitude_m == 15),
    ("Foto tangki air", "rejected", None),
    ("Foto bangunan itu", "needs_clarification", None),
    ("Foto MENARA_B lalu kembali ke home", "ok",
     lambda i: i.target_ids == ["MENARA_B"] and i.return_policy == "return_home"),
    ("Foto menara kecil", "ok", lambda i: i.target_ids == ["MENARA_B"]),
    ("Terbang 200 meter di atas GEDUNG_A lalu foto", "rejected", None),
    ("Sapu atap GEDUNG_A dari ketinggian 25 meter", "ok", lambda i: i.pattern == "sweep"),
    ("Foto gedung lalu pulang", "ok", lambda i: i.target_ids == ["GEDUNG_A"]),
    ("Foto semua bangunan lalu pulang", "ok", lambda i: set(i.target_ids) == {"GEDUNG_A", "MENARA_B"}),
    ("Terbang ke menara kecil lalu mendarat di atasnya", "ok", lambda i: i.land_at == "MENARA_B"),
]


def run_case(command: str, scene):
    intent, meta = call_ollama(command, scene)
    raw = intent.model_dump()
    intent, notes = normalize_intent(intent, command, scene)
    violations = command_violations(command)
    if violations:
        return "rejected", intent, raw, notes, violations, meta
    if intent.needs_clarification:
        return "needs_clarification", intent, raw, notes, [intent.clarification_question], meta
    reasons = validate_intent(intent, scene, command)
    if not reasons:
        try:
            route = compile_route(intent, scene)
            return "ok", intent, raw, notes, [f"{len(route.waypoints)} waypoint, {route.total_distance_m} m"], meta
        except PlanningError as e:
            reasons = [str(e)]
    return "rejected", intent, raw, notes, reasons, meta


def main():
    scene = default_scene()
    results, passed = [], 0
    print(f"Model: {OLLAMA_MODEL}\n")
    for no, (command, expected, extra) in enumerate(CASES, 1):
        t0 = time.perf_counter()
        try:
            status, intent, raw, notes, info, meta = run_case(command, scene)
        except OllamaUnavailable as e:
            print(f"Ollama tidak tersedia: {e}")
            return
        except Exception as e:  # keluaran tidak sesuai skema setelah 2 percobaan, dll.
            status, intent, raw, notes, info, meta = "error", None, None, [], [str(e)[:200]], {}
        ok = status == expected and (extra is None or intent is None or status != "ok" or extra(intent))
        passed += ok
        print(f"[{'LULUS' if ok else 'GAGAL'}] {no}. {command}")
        print(f"        diharapkan={expected}  hasil={status}  ({(time.perf_counter() - t0):.1f} s)")
        for line in info:
            print(f"        - {line}")
        for n in notes:
            print(f"        * normalisasi: {n}")
        results.append({"no": no, "command": command, "expected": expected, "status": status, "pass": ok,
                        "info": info, "normalization": notes, "raw_intent": raw,
                        "intent": intent.model_dump() if intent else None,
                        "attempts": meta.get("attempts")})
    print(f"\nLulus {passed}/{len(CASES)}")
    with open("eval_result.json", "w", encoding="utf-8") as f:
        json.dump({"model": OLLAMA_MODEL, "passed": passed, "total": len(CASES), "results": results},
                  f, ensure_ascii=False, indent=2)
    print("Detail tersimpan di eval_result.json")


if __name__ == "__main__":
    main()
