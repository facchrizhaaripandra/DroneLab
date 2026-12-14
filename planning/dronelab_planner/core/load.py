"""Beban dan baterai lemah memotong laju dan kecepatan naik (kontrak 0.2.3, `src/load.js`).

Angka sama dengan `backend/contracts/sim-params.json` bagian `load`; `rl/simparams.py` memastikannya.

    beban (kg)     = paket yang dibawa (M4) + air di tangki (M3: water_kg_full x isi / kapasitas)
    faktor beban   = 1 - speed_loss x min(1, beban / max_load_kg)     (naik: climb_loss)
    faktor baterai = 1 bila baterai >= sag_from_pct, lalu turun lurus ke sag_min saat 0 %
    batas laju     = MAX_SPEED x faktor beban x faktor baterai; speed(v) tetap v bila v di bawahnya
    naik (goto, takeoff) x faktor naik x faktor baterai; land() tidak terpengaruh
"""
from __future__ import annotations

LOAD = {
    "water_kg_full": 2.0,
    "max_load_kg": 2.5,
    "speed_loss": 0.35,
    "climb_loss": 0.4,
    "sag_from_pct": 30.0,
    "sag_min": 0.7,
}
MAX_SPEED = 8.0          # src/config.js PHYS.maxSpeed (sim-params flight.max_speed)


def _clamp01(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def water_kg(tank: float, capacity: float) -> float:
    """Berat air di tangki M3 (kg)."""
    return LOAD["water_kg_full"] * _clamp01(tank / capacity) if capacity > 0 else 0.0


def battery_sag(level: float) -> float:
    """Faktor baterai lemah (1 di atas sag_from_pct)."""
    if level >= LOAD["sag_from_pct"]:
        return 1.0
    return LOAD["sag_min"] + (1 - LOAD["sag_min"]) * _clamp01(level / LOAD["sag_from_pct"])


def speed_scale(kg: float = 0.0, battery: float = 100.0) -> float:
    """Pengali batas laju mendatar."""
    return (1 - LOAD["speed_loss"] * _clamp01(kg / LOAD["max_load_kg"])) * battery_sag(battery)


def climb_scale(kg: float = 0.0, battery: float = 100.0) -> float:
    """Pengali kecepatan naik (goto, takeoff)."""
    return (1 - LOAD["climb_loss"] * _clamp01(kg / LOAD["max_load_kg"])) * battery_sag(battery)


def effective_speed(v: float, kg: float = 0.0, battery: float = 100.0) -> float:
    """Laju mendatar sebenarnya untuk perintah speed(v) (atau laju penuh)."""
    return min(v, MAX_SPEED * speed_scale(kg, battery))
