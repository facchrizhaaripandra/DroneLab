"""Arah hadap drone sebelum lajur semprot: sisipkan `rotate()` agar lajur diterbangkan lurus.

Perilaku `goto` simulator (src/commander.js): bila target lebih dari 3 m, drone memutar badan
ke arah target SAMBIL maju; dalam 3 m ia bergeser tanpa memutar badan. `goto` selesai bila
jarak < 1 m dan kecepatan < 1,2 m/s. Akibatnya drone yang tiba di titik ancang-ancang atau di
awal lajur dengan arah hadap lain (mis. dari H sesudah isi ulang, atau turun tegak dari
lompatan rintangan) berbelok ke samping saat mulai bergerak, lalu terbang lurus dari posisi
melenceng itu ke ujung lajur. Sel di antara lajur lalu kurang dosis (ditemukan pada petak sawah
acak: lajur 60 m, isi ulang tiap lajur, simpangan 0,9-1,5 m, cakupan resmi turun ke 85-90 %).

Perbaikannya murni di skrip: planner menelusuri arah hadap yang diperkirakan (yaw 0 = -Z,
positif searah jarum jam, sama dengan src/flight.js; `goto` jauh berakhir menghadap arah
terbangnya, `goto` dekat dan gerak tegak tidak mengubahnya) dan menyisipkan `rotate(delta)` di
titik terakhir sebelum mendekati awal lajur bila selisihnya melebihi `MIN_TURN`.

Hal yang sama di ujung lajur (R10): drone yang baru selesai menyemprot lalu langsung `goto` jauh
ke arah lain berbelok sambil maju dan melenceng beberapa meter dari garis lurus. Bila lajur
digeser melawan angin, ujung lajur bisa jatuh dekat pohon di luar petak dan belokan itu menabrak
(petak 14, angin 4,5 m/s). Maka sebelum transit pertama sesudah lajur yang lebih jauh dari
`TRANSIT_M` dengan belokan lebih dari `TRANSIT_TURN`, drone diputar dulu di tempat.
"""
from __future__ import annotations

import math

from dronelab_planner.core.planner import Waypoint, make_wp

FAR_M = 3.0      # jarak (m) di atas ini goto memutar badan ke arah target (src/commander.js)
MIN_TURN = 8.0   # derajat; selisih lebih kecil dibiarkan (rotate selesai bila galat < 2)
TRANSIT_M = 10.0     # m; transit sesudah lajur sepanjang ini atau lebih diputar dulu di tempat
TRANSIT_TURN = 45.0  # derajat; belokan sesudah lajur yang lebih kecil dibiarkan


def heading_of(ax: float, az: float, bx: float, bz: float) -> float:
    """Yaw (derajat) untuk terbang dari a ke b: 0 = menghadap -Z, positif searah jarum jam."""
    return math.degrees(math.atan2(bx - ax, -(bz - az)))


def wrap180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _spray_on(w: Waypoint) -> bool:
    return w.get("action") == "spray" and str(w.get("arg", "on")).lower() == "on"


def _lane_heading(wps: list[Waypoint], k: int) -> float | None:
    """Arah lajur yang dimulai di wps[k]: ke waypoint berikutnya yang berpindah tempat."""
    s = wps[k]
    for w in wps[k + 1:]:
        if math.hypot(w["x"] - s["x"], w["z"] - s["z"]) > 1e-6:
            return heading_of(s["x"], s["z"], w["x"], w["z"])
    return None


def align_heading(wps: list[Waypoint], start_yaw: float = 0.0
                  ) -> tuple[list[Waypoint], int]:
    """Sisipkan `rotate` sebelum pendekatan ke setiap awal lajur bila arah hadap yang
    diperkirakan belum sesuai, dan sebelum transit jauh sesudah lajur (lihat docstring modul).
    Kembalikan (waypoint baru, jumlah rotate)."""
    targets: dict[int, float] = {}
    transit: set[int] = set()
    for k in range(1, len(wps)):
        if not _spray_on(wps[k]):
            continue
        lane = _lane_heading(wps, k)
        if lane is None:
            continue
        p, s = wps[k - 1], wps[k]
        d = math.hypot(s["x"] - p["x"], s["z"] - p["z"])
        # pendekatan jauh (titik ancang-ancang): hadapkan ke awal lajur; dekat: ke arah lajur
        targets[k] = heading_of(p["x"], p["z"], s["x"], s["z"]) if d > FAR_M else lane

    # transit jauh pertama sesudah semprot dimatikan
    after = False
    prev_w: Waypoint | None = None
    for k, w in enumerate(wps):
        if w.get("action") == "spray" and not _spray_on(w):
            after = True
        elif w.get("action") in ("takeoff", "land", "refill"):
            after = False
        elif prev_w is not None and after:
            d = math.hypot(w["x"] - prev_w["x"], w["z"] - prev_w["z"])
            if d >= TRANSIT_M and k not in targets:
                targets[k] = heading_of(prev_w["x"], prev_w["z"], w["x"], w["z"])
                transit.add(k)
            if d > 1e-6:
                after = False
        if w.get("action") != "refill":
            prev_w = w

    out: list[Waypoint] = []
    yaw = start_yaw
    added = 0
    prev: Waypoint | None = None
    for k, w in enumerate(wps):
        if k in targets and prev is not None:
            delta = wrap180(targets[k] - yaw)
            if abs(delta) > (TRANSIT_TURN if k in transit else MIN_TURN):
                out.append(make_wp(prev["x"], prev["z"], prev["y"], "rotate", round(delta, 1)))
                yaw += delta
                added += 1
        if prev is not None and w.get("action") not in ("takeoff", "refill"):
            if math.hypot(w["x"] - prev["x"], w["z"] - prev["z"]) > FAR_M:
                yaw = heading_of(prev["x"], prev["z"], w["x"], w["z"])
        out.append(w)
        if w.get("action") != "refill":
            prev = w
    return out, added


__all__ = ["align_heading", "heading_of", "wrap180", "FAR_M", "MIN_TURN", "TRANSIT_M",
           "TRANSIT_TURN"]
