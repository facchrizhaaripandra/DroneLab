"""Jeda di H dan skor efisiensi M3 (R10, Peran A 26707f2).

Simulator (src/missions.js `_stepPad`): mendarat di H menahan drone selama
max(jeda isi air, jeda ganti baterai), lalu `takeoff()` di skrip baru jalan.
- Isi air: `refill_base_s` memasang selang, lalu pompa; tangki kosong penuh sesudah
  `refill_full_s` (sebanding dengan air yang kurang). Tidak ada jeda bila kurang <= 0,5 L.
- Ganti baterai: hanya bila baterai < `battery_swap_below` % saat mendarat, `battery_swap_s`
  detik, sesudahnya 100 %.
Skor (src/scoring.js `scoreM3`): efisiensi = (0,5 x faktor waktu + 0,5 x faktor baterai) x
cakupan; faktor waktu 1 sampai `par_time_s`, 0 mulai `zero_time_s` (jeda ikut dihitung); faktor
baterai = max(0, 1 - `battery_swap_penalty` x jumlah ganti baterai).

Angka-angka ini sama dengan `pad_service` dan `m3_score` di backend/contracts/sim-params.json;
`rl/simparams.py` memeriksa kecocokannya (tests/test_rl.py).
"""
from __future__ import annotations

PAD_SERVICE: dict[str, float] = {
    "refill_base_s": 5.0,
    "refill_full_s": 15.0,
    "battery_swap_s": 25.0,
    "battery_swap_below": 60.0,
}
M3_SCORE: dict[str, float] = {
    "par_time_s": 360.0,
    "zero_time_s": 660.0,
    "battery_swap_penalty": 0.25,
}
REFILL_MIN_L = 0.5      # src/missions.js: tangki dianggap penuh bila kurang <= 0,5 L


def refill_seconds(missing: float, capacity: float, pad: dict[str, float] | None = None) -> float:
    """Lama isi air (s) untuk `missing` liter yang kurang (src/agri.js `refillSeconds`)."""
    p = pad or PAD_SERVICE
    if missing <= REFILL_MIN_L or capacity <= 0:
        return 0.0
    share = min(1.0, missing / capacity)
    return p["refill_base_s"] + (p["refill_full_s"] - p["refill_base_s"]) * share


def pad_pause(missing: float, capacity: float, battery: float,
              pad: dict[str, float] | None = None) -> tuple[float, bool]:
    """(lama jeda di H dalam detik, baterai diganti?) saat mendarat dengan air kurang `missing`
    liter dan baterai `battery` %. Isi air dan ganti baterai berjalan bersamaan."""
    p = pad or PAD_SERVICE
    swap = battery < p["battery_swap_below"]
    water = refill_seconds(missing, capacity, p)
    return max(water, p["battery_swap_s"] if swap else 0.0), swap


def m3_time_factor(t: float) -> float:
    """Faktor waktu efisiensi M3 untuk run sepanjang `t` detik."""
    par, zero = M3_SCORE["par_time_s"], M3_SCORE["zero_time_s"]
    return min(1.0, max(0.0, (zero - t) / (zero - par)))


def m3_battery_factor(swaps: int) -> float:
    """Faktor baterai efisiensi M3 untuk `swaps` kali ganti baterai."""
    return max(0.0, 1.0 - M3_SCORE["battery_swap_penalty"] * swaps)


# bobot skor M3 (src/catalog.js m3_agri.weights)
M3_WEIGHTS = {"coverage": 40.0, "waste": 20.0, "efficiency": 20.0, "envelope": 10.0, "tank": 10.0}


def m3_efficiency(t: float, swaps: int) -> float:
    """Faktor efisiensi M3 sebelum dikali cakupan (src/scoring.js scoreM3)."""
    return 0.5 * m3_time_factor(t) + 0.5 * m3_battery_factor(swaps)


def m3_score_estimate(coverage: float, waste: float, t: float, swaps: int, empties: int,
                      envelope: float = 1.0) -> float:
    """Perkiraan skor run M3 (poin 0-100) dengan rumus src/scoring.js scoreM3. `coverage` dan
    `waste` dalam persen, `t` waktu run termasuk jeda di H. `envelope` (bagian waktu semprot di
    3-8 m dan <= 4 m/s) dianggap penuh: sapuan terbang di ketinggian dan kecepatan dalam batas."""
    w, c, ws = M3_WEIGHTS, coverage / 100.0, waste / 100.0
    return (w["coverage"] * c + w["waste"] * (0.0 if ws >= 1.0 else 1.0 - ws)
            + w["efficiency"] * m3_efficiency(t, swaps) * c + w["envelope"] * envelope
            + w["tank"] * max(0.0, 1.0 - 0.5 * empties))


__all__ = [
    "M3_SCORE",
    "M3_WEIGHTS",
    "PAD_SERVICE",
    "m3_battery_factor",
    "m3_efficiency",
    "m3_score_estimate",
    "m3_time_factor",
    "pad_pause",
    "refill_seconds",
]
