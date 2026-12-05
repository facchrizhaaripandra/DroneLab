"""Perencana rute sederhana: MissionIntent -> daftar waypoint.

Versi tahap 1. Rute disusun dari viewpoint di sekitar objek target lalu
disambung dengan segmen lurus. Setiap segmen diperiksa terhadap batas area,
rentang ketinggian, dan tabrakan dengan objek lain. Jika segmen terhalang,
rute ditolak (penyambungan dengan A* direncanakan untuk tahap berikutnya).

Koordinat mengikuti Three.js: sumbu Y ke atas, satuan meter.
Posisi objek adalah titik tengah kotak (sama seperti mesh.position di Three.js).
"""

from __future__ import annotations

import math
from typing import Literal, Optional

from pydantic import BaseModel, Field

# --- Parameter perencana (meter) ---
STANDOFF_M = 6.0        # jarak kamera dari sisi objek
CLEARANCE_M = 2.0       # jarak aman minimum dari objek mana pun
ORBIT_POINTS = 8        # jumlah viewpoint pada pola orbit
SWEEP_SPACING_M = 4.0   # jarak antarbaris pada pola sapu


class PlanningError(Exception):
    """Rute tidak dapat dibuat atau melanggar batas. Pesan ditujukan ke pengguna."""


# --- Model data scene ---
class Vec3(BaseModel):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class SceneObject(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: str = "object"
    label: Optional[str] = None
    aliases: list[str] = Field(default_factory=list)  # sebutan lain, mis. ["gedung kampus"]
    group: Optional[str] = None  # kelompok objek, mis. "baris A" untuk pohon P01-P03
    solid: bool = True  # False untuk objek datar (petak sawah, area, landasan): boleh dilintasi drone
    position: Vec3
    size: Vec3 = Field(default_factory=lambda: Vec3(x=1.0, y=1.0, z=1.0))

    def bounds(self, pad: float = 0.0) -> tuple[Vec3, Vec3]:
        hx, hy, hz = self.size.x / 2 + pad, self.size.y / 2 + pad, self.size.z / 2 + pad
        p = self.position
        return (Vec3(x=p.x - hx, y=p.y - hy, z=p.z - hz),
                Vec3(x=p.x + hx, y=p.y + hy, z=p.z + hz))

    @property
    def top(self) -> float:
        return self.position.y + self.size.y / 2


class SceneLimits(BaseModel):
    xz_limit: float = 100.0   # area aman: -xz_limit..xz_limit untuk X dan Z
    alt_min: float = 5.0
    alt_max: float = 50.0


class Scene(BaseModel):
    scene_id: str = "demo"
    revision: int = 1
    home: Vec3 = Field(default_factory=lambda: Vec3(x=25.0, y=0.0, z=25.0))
    objects: list[SceneObject] = Field(default_factory=list)
    limits: SceneLimits = Field(default_factory=SceneLimits)

    def get(self, object_id: str) -> Optional[SceneObject]:
        return next((o for o in self.objects if o.id == object_id), None)


def default_scene() -> Scene:
    """Scene demo yang sama dengan index.html."""
    return Scene(objects=[
        SceneObject(id="GEDUNG_A", type="building", label="Gedung utama",
                    position=Vec3(x=0, y=10, z=0), size=Vec3(x=8, y=20, z=8)),
        SceneObject(id="MENARA_B", type="tower", label="Menara kecil",
                    position=Vec3(x=-22, y=6, z=14), size=Vec3(x=4, y=12, z=4)),
    ])


# --- Model data rute ---
class Waypoint(BaseModel):
    x: float
    y: float
    z: float
    actions: list[str] = Field(default_factory=list)
    target_id: Optional[str] = None
    look_at: Optional[Vec3] = None


class Route(BaseModel):
    waypoints: list[Waypoint]
    total_distance_m: float
    max_distance_m: Optional[float] = None


# --- Geometri ---
def _dist(a: Vec3 | Waypoint, b: Vec3 | Waypoint) -> float:
    return math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))


def _segment_hits_box(a: Waypoint, b: Waypoint, lo: Vec3, hi: Vec3) -> bool:
    """Uji potong segmen-kotak (metode slab)."""
    t0, t1 = 0.0, 1.0
    for axis in ("x", "y", "z"):
        p, q = getattr(a, axis), getattr(b, axis)
        d = q - p
        mn, mx = getattr(lo, axis), getattr(hi, axis)
        if abs(d) < 1e-9:
            if p < mn or p > mx:
                return False
            continue
        ta, tb = (mn - p) / d, (mx - p) / d
        if ta > tb:
            ta, tb = tb, ta
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return False
    return True


def _look_point(obj: SceneObject, altitude: float) -> Vec3:
    y = min(max(altitude, obj.position.y - obj.size.y / 2), obj.top)
    return Vec3(x=obj.position.x, y=y, z=obj.position.z)


def _viewpoints(obj: SceneObject, pattern: str, altitude: float, current: Waypoint) -> list[tuple[float, float, float, Vec3]]:
    """Kandidat viewpoint (x, y, z, look_at) untuk satu objek."""
    cx, cz = obj.position.x, obj.position.z
    radius = max(obj.size.x, obj.size.z) / 2 + STANDOFF_M
    if pattern == "orbit":
        # Tali busur antar-viewpoint tidak boleh memotong sudut kotak (objek persegi panjang):
        # titik tengah tali busur berjarak radius*cos(pi/N) dari pusat.
        half_diag = math.hypot(obj.size.x / 2, obj.size.z / 2)
        radius = max(radius, (half_diag + CLEARANCE_M + 0.5) / math.cos(math.pi / ORBIT_POINTS))
    start = math.atan2(current.z - cz, current.x - cx)  # mulai dari sisi terdekat

    if pattern == "single_view":
        return [(cx + radius * math.cos(start), altitude, cz + radius * math.sin(start),
                 _look_point(obj, altitude))]

    if pattern == "orbit":
        pts = []
        for i in range(ORBIT_POINTS):
            ang = start + 2 * math.pi * i / ORBIT_POINTS
            pts.append((cx + radius * math.cos(ang), altitude, cz + radius * math.sin(ang),
                        _look_point(obj, altitude)))
        return pts

    if pattern == "sweep":
        if altitude < obj.top + CLEARANCE_M:
            raise PlanningError(
                f"Pola sweep di atas {obj.id} butuh ketinggian minimal {obj.top + CLEARANCE_M:.1f} m "
                f"(puncak objek {obj.top:.1f} m + jarak aman {CLEARANCE_M:.0f} m).")
        x0, x1 = obj.position.x - obj.size.x / 2, obj.position.x + obj.size.x / 2
        z0, z1 = obj.position.z - obj.size.z / 2, obj.position.z + obj.size.z / 2
        rows = max(1, math.ceil((z1 - z0) / SWEEP_SPACING_M))
        pts = []
        for r in range(rows + 1):
            z = min(z0 + r * SWEEP_SPACING_M, z1)
            xs = (x0, x1) if r % 2 == 0 else (x1, x0)
            for x in xs:
                pts.append((x, altitude, z, Vec3(x=x, y=obj.top, z=z)))
        return pts

    raise PlanningError(f"Pola inspeksi tidak dikenal: {pattern}")


def compile_route(intent, scene: Scene) -> Route:
    """Ubah MissionIntent (sudah lolos validasi) menjadi rute yang aman.

    `intent` membutuhkan atribut: steps, target_ids, pattern, altitude_m,
    max_distance_m, return_policy.
    """
    alt = float(intent.altitude_m)
    lim = scene.limits
    home = scene.home

    # Urutan target: sesuai kemunculan di steps, lalu sisa target_ids.
    order: list[str] = []
    for s in intent.steps:
        if s.target_id and s.target_id not in order:
            order.append(s.target_id)
    for t in intent.target_ids:
        if t not in order:
            order.append(t)

    wants_capture = any(s.action == "capture" for s in intent.steps)
    land_obj = scene.get(intent.land_at) if getattr(intent, "land_at", None) else None
    wants_hover = any(s.action == "hover" for s in intent.steps)

    wps: list[Waypoint] = [Waypoint(x=home.x, y=home.y, z=home.z, actions=["start"])]
    wps.append(Waypoint(x=home.x, y=alt, z=home.z, actions=["takeoff"]))

    for tid in order:
        obj = scene.get(tid)
        if obj is None:  # seharusnya sudah ditolak validator
            raise PlanningError(f"Objek {tid} tidak ada di scene.")
        if land_obj is not None and tid == land_obj.id and not any(s.target_id == tid for s in intent.steps):
            continue  # hanya tujuan mendarat
        for x, y, z, look in _viewpoints(obj, intent.pattern, alt, wps[-1]):
            acts = ["goto", "aim_camera"]
            if wants_hover:
                acts.append("hover")
            if wants_capture:
                acts.append("capture")
            wps.append(Waypoint(x=x, y=y, z=z, actions=acts, target_id=tid, look_at=look))

    last = wps[-1]
    if land_obj is not None:
        over = max(alt, land_obj.top + CLEARANCE_M + 1)
        if over > alt:  # naik dulu di tempat agar tidak menyerempet objek
            wps.append(Waypoint(x=last.x, y=over, z=last.z, actions=["climb"]))
        p = land_obj.position
        wps.append(Waypoint(x=p.x, y=over, z=p.z, actions=["goto"], target_id=land_obj.id))
        wps.append(Waypoint(x=p.x, y=land_obj.top, z=p.z, actions=["land"], target_id=land_obj.id))
    elif intent.return_policy == "return_home":
        wps.append(Waypoint(x=home.x, y=alt, z=home.z, actions=["return"]))
        wps.append(Waypoint(x=home.x, y=home.y, z=home.z, actions=["land"]))
    else:
        wps.append(Waypoint(x=last.x, y=0.0, z=last.z, actions=["land"]))

    # --- Pemeriksaan batas ---
    for i, w in enumerate(wps):
        if abs(w.x) > lim.xz_limit or abs(w.z) > lim.xz_limit:
            raise PlanningError(
                f"Waypoint {i} ({w.x:.1f}, {w.z:.1f}) di luar area aman ±{lim.xz_limit:.0f} m.")
        airborne = not ({"start", "land"} & set(w.actions))
        if airborne and not (lim.alt_min <= w.y <= lim.alt_max):
            raise PlanningError(
                f"Ketinggian {w.y:.1f} m di luar rentang {lim.alt_min:.0f}–{lim.alt_max:.0f} m.")

    # --- Pemeriksaan tabrakan per segmen ---
    for i in range(len(wps) - 1):
        a, b = wps[i], wps[i + 1]
        for obj in scene.objects:
            if not obj.solid:
                continue
            if land_obj is not None and obj.id == land_obj.id and i >= len(wps) - 3:
                continue  # segmen mendekat dan turun ke atap objek tujuan
            lo, hi = obj.bounds(pad=CLEARANCE_M)
            if _segment_hits_box(a, b, lo, hi):
                raise PlanningError(
                    f"Segmen {i}→{i + 1} melewati {obj.id} (termasuk jarak aman {CLEARANCE_M:.0f} m). "
                    "Coba ketinggian lain; penyambungan A* belum tersedia di versi ini.")

    total = sum(_dist(wps[i], wps[i + 1]) for i in range(len(wps) - 1))
    if intent.max_distance_m is not None and total > intent.max_distance_m:
        raise PlanningError(
            f"Total lintasan {total:.1f} m melebihi batas {intent.max_distance_m:.1f} m "
            "(termasuk perjalanan pulang).")

    return Route(waypoints=wps, total_distance_m=round(total, 1),
                 max_distance_m=intent.max_distance_m)
