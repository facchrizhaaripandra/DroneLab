"""Model masalah pengiriman: jarak (dengan menghindari noFly), energi, dan pembangun sortie.

Masalah (satu drone, satu paket per terbang):
- Tiap node punya titik ambil (pickup) dan titik antar (drop). Drone mengangkut SATU paket
  sekali jalan: pickup -> drop, lalu boleh langsung ke pickup berikutnya.
- Baterai terbatas. Bila sisa baterai tidak cukup untuk menyelesaikan paket berikutnya
  DAN pulang ke H, drone pulang ke H dulu (mendarat, isi ulang, lepas landas lagi).
- Solusi = URUTAN node. Pembangun sortie (`_walk`) mengubah urutan itu menjadi rangkaian sortie
  dengan aturan di atas, sehingga setiap urutan selalu menghasilkan rencana yang konsisten.

Biaya dihitung dengan rumus yang sama dengan `core.metrics.simulate`, jadi angka perencana
dan angka metrik tidak berbeda (diuji di tests/test_routing.py).

Titik penting diberi nomor: 0 = depot H; node k: pickup = 1+2k, drop = 2+2k.

Misi berpaket dari simulator (`mission.parcels`, M4 sejak paket diundi tiap run):
- `fixed_order`: paket diterbangkan menurut urutan daftar (simulator hanya menerima paket
  berikutnya), jadi urutan tidak dicari.
- `battery_recharge_at_depot` False: simulator tidak mengisi baterai di H, jadi tidak ada sortie
  baru; paket yang tidak terjangkau baterai dihitung tidak layak (`short_at` = paket pertama).
- titik ber-`y` (helipad atap): kaki menuju/dari titik itu terbang di atas atap
  (`y + ROOF_CLEAR`), naik/turun tegak di ujung kaki, layanan di `y + tinggi layanan`.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from dronelab_planner.core.geometry import segment_hits_rect
from dronelab_planner.core.load import effective_speed
from dronelab_planner.core.metrics import grab_seconds
from dronelab_planner.core.planner import Plan, Problem, ProblemError, Waypoint, make_wp

DEFAULT_RESERVE = 5.0      # cadangan baterai (%) sisa setelah satu paket + pulang (ASUMSI)
DEFAULT_MARGIN = 1.0       # jarak aman (m) sudut zona noFly saat memutar
DEFAULT_SERVICE_ALT = 1.5  # tinggi (m) saat pickup/drop; simulator menerima bila y <= near_alt (3)
REPLAN_NEAR = 2.0          # m, replan dari kolom titik layanan: tegak saja (tanpa naik jelajah)
Y_MAX = 50.0               # m, batas goto/takeoff simulator
ROOF_CLEAR = 5.0           # tinggi (m) di atas permukaan titik atap saat mendekat/menjauh (ASUMSI)


class RoutingInstance:
    """Data siap hitung untuk satu `Problem` pengiriman."""

    def __init__(self, problem: Problem, reserve: float | None = None,
                 margin: float = DEFAULT_MARGIN) -> None:
        if problem.scenario != "delivery":
            raise ProblemError("RoutingInstance hanya untuk scenario 'delivery'")
        self.problem = problem
        p = problem.params()
        self.params = p
        self.speed = float(p["speed"])
        self.alt = float(p["altitude"])
        # pickup/drop: turun dari cruise ke tinggi layanan, lalu naik lagi (B3)
        self.service_alt = min(float(p.get("service_altitude", DEFAULT_SERVICE_ALT)), self.alt)
        self.battery = float(p["battery"])
        self.fixed_order = bool(p.get("fixed_order", False))
        self.recharge = bool(p.get("battery_recharge_at_depot", True))
        self.reserve = float(p.get("battery_reserve", DEFAULT_RESERVE)
                             if reserve is None else reserve)
        self.depot = (float(problem.depot[0]), float(problem.depot[1]))
        mul = float(p["drain_mul"])
        self._rate0 = (p["drain_idle"] + p["drain_speed"] * self.speed) * mul
        self.nodes = problem.nodes
        self.n = len(self.nodes)
        self.ids = [nd["id"] for nd in self.nodes]
        self.kg = [float(nd.get("payload_kg", p["payload_kg"])) for nd in self.nodes]
        self.rects = problem.rects("no_fly")

        # titik penting: 0 = H; node k -> pickup 1+2k, drop 2+2k
        self.key_pts: list[tuple[float, float]] = [self.depot]
        ground: list[float] = [0.0]                # tinggi permukaan titik (atap > 0)
        for nd in self.nodes:
            for part in ("pickup", "drop"):
                self.key_pts.append((float(nd[part]["x"]), float(nd[part]["z"])))
                ground.append(max(0.0, float(nd[part].get("y", 0.0) or 0.0)))
        # top = tinggi tiba/berangkat di atas titik; low = tinggi layanan (aksi pickup/drop)
        self.top = [self.alt if g <= 0 else max(self.alt, g + ROOF_CLEAR) for g in ground]
        self.low = [g + self.service_alt for g in ground]
        self.low[0] = 0.0
        self._check_points()
        self._build_distances(margin)
        kk = len(self.key_pts)
        tops = np.array(self.top)
        # naik-turun tegak di ujung kaki a -> b yang terbang pada max(top_a, top_b)
        self._vleg = 2.0 * np.maximum(tops[:, None], tops[None, :]) - tops[:, None] - tops[None, :]
        self.short_at: int | None = None          # urutan ke- paket pertama yang tidak terjangkau

        # tabel biaya yang dipakai di loop panas (list biasa, lebih cepat dari numpy)
        r0 = self._rate0
        k = kk
        legs = self._dkey + self._vleg               # jarak kaki = datar + naik-turun di ujungnya
        self._D = legs.tolist()
        self._E0 = (legs * (r0 / self.speed)).tolist()
        # turun-naik di titik ambil dan antar: 2 x h meter di tiap titik (h = top - low). Turun
        # ke ambil dan naik dari antar tanpa muatan; naik dari ambil dan turun ke antar bermuatan.
        hh = [self.top[i] - self.low[i] for i in range(k)]
        self._SDn = [2.0 * (hh[1 + 2 * i] + hh[2 + 2 * i]) for i in range(self.n)]
        # kaki bermuatan: beban memotong laju (kontrak 0.2.3, core/load.py), jadi energi per meter
        # = (idle + drain_speed x laju efektif + drain_kg x kg) / laju efektif; sama dengan simulate
        self._EL = [(legs[1 + 2 * i, 2 + 2 * i] + hh[1 + 2 * i] + hh[2 + 2 * i])
                    * self._loaded_rate(p, mul, self.kg[i])
                    + (hh[1 + 2 * i] + hh[2 + 2 * i]) * r0 / self.speed
                    + self._grab_energy(p, mul, self.kg[i])
                    for i in range(self.n)]
        self._climb = self.alt / self.speed * r0     # energi naik = turun (muatan 0)
        assert len(self._D) == k

    # ---- persiapan ----------------------------------------------------------
    def _loaded_rate(self, p: dict[str, Any], mul: float, kg: float) -> float:
        """Baterai (%) per meter terbang membawa `kg` (baterai lemah tidak dihitung di sini)."""
        v = effective_speed(self.speed, kg)
        return (p["drain_idle"] + p["drain_speed"] * v + p["drain_kg"] * kg) * mul / v

    @staticmethod
    def _grab_energy(p: dict[str, Any], mul: float, kg: float) -> float:
        """Baterai manuver capit (melayang) di ambil (tanpa muatan) dan antar (bermuatan); sama
        dengan `core.metrics.simulate`. Nol bila simulator tanpa capit (`grab_enabled`)."""
        idle = float(p["drain_idle"]) * mul
        return (idle * grab_seconds("pickup")
                + (idle + float(p["drain_kg"]) * kg * mul) * grab_seconds("drop"))

    def _check_points(self) -> None:
        """Titik ambil/antar tidak boleh berada di dalam zona noFly."""
        for i, (x, z) in enumerate(self.key_pts):
            for r in self.rects:
                if r.contains(x, z):
                    kind = "pickup" if i % 2 == 1 else "drop"
                    what = "depot" if i == 0 else f"{kind} node {self.ids[(i - 1) // 2]}"
                    raise ProblemError(f"{what} ({x}, {z}) berada di dalam zona no_fly")

    def _build_distances(self, margin: float) -> None:
        """Graf visibilitas (titik penting + sudut zona noFly) lalu Floyd-Warshall."""
        pts = list(self.key_pts)
        for r in self.rects:
            for c in ((r.min_x - margin, r.min_z - margin), (r.max_x + margin, r.min_z - margin),
                      (r.max_x + margin, r.max_z + margin), (r.min_x - margin, r.max_z + margin)):
                if not any(o.contains(*c) for o in self.rects):
                    pts.append(c)
        n = len(pts)
        d = np.full((n, n), np.inf)
        nxt = np.full((n, n), -1, dtype=int)
        for i in range(n):
            d[i, i] = 0.0
            nxt[i, i] = i
            for j in range(i + 1, n):
                if not any(segment_hits_rect(pts[i], pts[j], r) for r in self.rects):
                    w = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                    d[i, j] = d[j, i] = w
                    nxt[i, j], nxt[j, i] = j, i
        for k in range(n):                        # Floyd-Warshall (vektor)
            cand = d[:, k, None] + d[None, k, :]
            better = cand < d - 1e-12
            d = np.where(better, cand, d)
            nxt = np.where(better, nxt[:, k, None], nxt)
        kk = len(self.key_pts)
        if np.isinf(d[:kk, :kk]).any():
            raise ProblemError("ada titik ambil/antar yang tidak terjangkau karena zona no_fly")
        self._pts = pts
        self._full = d
        self._nxt = nxt
        self._dkey = d[:kk, :kk]

    # ---- jarak & jalur ------------------------------------------------------
    def dist(self, a: int, b: int) -> float:
        """Jarak horizontal terpendek antar dua titik penting (menghindari noFly)."""
        return float(self._dkey[a, b])

    def detour(self, a: int, b: int) -> list[tuple[float, float]]:
        """Titik-titik antara (sudut zona) pada jalur terpendek a -> b, tanpa a dan b."""
        out: list[tuple[float, float]] = []
        cur = a
        while cur != b:
            cur = int(self._nxt[cur, b])
            if cur != b:
                out.append(self._pts[cur])
        return out

    # ---- pembangun sortie ---------------------------------------------------
    def _walk(self, order: list[int], collect: bool = False
              ) -> tuple[float, float, int, int, list[list[int]] | None]:
        """Jalankan `order` dengan aturan sortie.

        Mengembalikan (jarak total, energi total %, jumlah sortie, jumlah paket yang tidak layak,
        daftar sortie bila `collect`). Paket "tidak layak" = tidak muat dalam satu baterai penuh
        (dikerjakan juga, tetapi dihitung sebagai pelanggaran).
        """
        D, E0, EL, SDn = self._D, self._E0, self._EL, self._SDn
        B, res, alt, climb = self.battery, self.reserve, self.alt, self._climb
        dist = energy = 0.0
        bad = n_s = 0
        pos = 0
        batt = 0.0
        air = False
        sorties: list[list[int]] | None = [] if collect else None
        cur: list[int] = []
        short_at: int | None = None
        for step, it in enumerate(order):
            p = 1 + 2 * it
            q = p + 1
            if not air:                            # lepas landas sortie pertama / baru
                air = True
                n_s += 1
                dist += alt
                energy += climb
                batt = B - climb
                pos = 0
                if collect:
                    cur = []
                    sorties.append(cur)            # type: ignore[union-attr]
            if not self.recharge:
                # tanpa isi ulang di H: cukup sampai paket ini diantar (misi selesai di drop
                # terakhir); pulang sesudahnya tidak disyaratkan
                if E0[pos][p] + EL[it] > batt - res:
                    bad += 1
                    if short_at is None:
                        short_at = step
                e = E0[pos][p] + EL[it]
                dist += D[pos][p] + D[p][q] + SDn[it]
                energy += e
                batt -= e
                pos = q
                if collect:
                    cur.append(it)
                continue
            need = E0[pos][p] + EL[it] + E0[q][0] + climb
            if need > batt - res:
                if pos != 0:                       # pulang, isi ulang, sortie baru
                    dist += D[pos][0] + alt
                    energy += E0[pos][0] + climb
                    n_s += 1
                    dist += alt
                    energy += climb
                    batt = B - climb
                    pos = 0
                    if collect:
                        cur = []
                        sorties.append(cur)        # type: ignore[union-attr]
                    need = E0[0][p] + EL[it] + E0[q][0] + climb
                if need > batt - res:
                    bad += 1
            e = E0[pos][p] + EL[it]
            dist += D[pos][p] + D[p][q] + SDn[it]
            energy += e
            batt -= e
            pos = q
            if collect:
                cur.append(it)
        self.last_state = (pos, batt, air)         # posisi (titik penting) & baterai sebelum pulang
        self.short_at = short_at
        if air:                                    # pulang & mendarat
            dist += D[pos][0] + alt
            energy += E0[pos][0] + climb
        return dist, energy, n_s, bad, sorties

    def cost(self, order: list[int]) -> float:
        """Biaya skalar untuk pencarian: pelanggaran >> jarak total >> energi (pemutus seri)."""
        dist, energy, _, bad, _ = self._walk(order)
        return bad * 1e6 + dist + 1e-3 * energy

    def summary(self, order: list[int]) -> dict[str, Any]:
        """Ringkasan hitungan perencana (untuk uji silang dengan metrik simulasi)."""
        dist, energy, n_s, bad, sorties = self._walk(order, collect=True)
        return {"distance": dist, "energy": energy, "sorties": n_s, "infeasible": bad,
                "sortie_ids": [[self.ids[i] for i in s] for s in (sorties or [])]}

    # ---- keluaran -----------------------------------------------------------
    def _leg(self, wps: list[Waypoint], a: int, b: int) -> None:
        """Kaki a -> b: naik tegak di a bila perlu, terbang datar pada max(top_a, top_b) lewat
        sudut zona noFly, tiba di atas b (lalu turun tegak ke top_b bila kaki lebih tinggi)."""
        c = max(self.top[a], self.top[b])
        ax, az = self.key_pts[a]
        if c > self.top[a] + 1e-9:
            wps.append(make_wp(ax, az, c, "goto"))
        for (x, z) in self.detour(a, b):
            wps.append(make_wp(x, z, c, "goto"))
        if c > self.top[b] + 1e-9:
            bx, bz = self.key_pts[b]
            wps.append(make_wp(bx, bz, c, "goto"))

    def _serve(self, wps: list[Waypoint], k: int, action: str, arg: float | None) -> None:
        """Pickup/drop di titik k: di atas titik (top), turun ke tinggi layanan, aksi, naik lagi."""
        x, z = self.key_pts[k]
        y, low = self.top[k], self.low[k]
        if y - low <= 1e-9:
            wps.append(make_wp(x, z, y, action, arg))
            return
        wps.append(make_wp(x, z, y, "goto"))
        wps.append(make_wp(x, z, low, action, arg))
        wps.append(make_wp(x, z, y, "goto"))

    def path_from(self, start: tuple[float, float], b: int) -> list[tuple[float, float]] | None:
        """Titik antara (sudut zona noFly) jalur terpendek dari titik sembarang `start` ke titik
        penting `b`, tanpa `b`. None bila tidak ada jalan. Zona yang memuat `start` diabaikan
        (drone yang sudah di dalam zona keluar lewat jalan terpendek)."""
        rects = [r for r in self.rects if not r.contains(*start)]
        best, via = math.inf, -1
        for v, pt in enumerate(self._pts):
            d = float(self._full[v, b])
            if math.isinf(d) or any(segment_hits_rect(start, pt, r) for r in rects):
                continue
            d += math.hypot(pt[0] - start[0], pt[1] - start[1])
            if d < best - 1e-12:
                best, via = d, v
        if via < 0:
            return None
        out = [] if via == b else [self._pts[via]]
        cur = via
        while cur != b:
            cur = int(self._nxt[cur, b])
            if cur != b:
                out.append(self._pts[cur])
        return out

    def build_replan(self, start: tuple[float, float, float], carrying: bool,
                     metadata: dict[str, Any] | None = None, home_only: bool = False) -> Plan:
        """Replan M4 (kontrak v0.3 bagian 2) dari posisi drone `start` (x, y, z). Instans ini
        hanya berisi paket yang tersisa, berurutan; `carrying` = paket pertama sudah di capit
        (langsung diantar). Drone naik tegak ke tinggi jelajah di tempat (`takeoff` saat terbang =
        naik), terbang ke titik berikutnya lewat sudut zona noFly, lalu seperti `build_plan` dan
        pulang ke H. `home_only`: langsung pulang (baterai tidak cukup)."""
        sx, sy, sz = start
        hx, hz = self.depot
        wps: list[Waypoint] = []
        unreachable = False

        def first_leg(b: int) -> bool:
            """Kaki pertama ke titik penting b. True = drone sudah di kolom titik layanan b
            (dipotong saat turun/naik di sana): tegak ke tinggi layanan, tanpa naik ke jelajah."""
            nonlocal unreachable
            bx, bz = self.key_pts[b]
            if b != 0 and math.hypot(sx - bx, sz - bz) <= REPLAN_NEAR and sy <= self.top[b] + 0.5:
                wps.append(make_wp(bx, bz, max(1.0, self.low[b]), "takeoff"))
                return True
            # tidak turun dulu bila drone sudah lebih tinggi dari jelajah (turun tegak di ujung kaki)
            c = max(self.top[b], self.alt, min(sy, Y_MAX))
            wps.append(make_wp(sx, sz, c, "takeoff"))
            via = self.path_from((sx, sz), b)
            if via is None:
                unreachable, via = True, []
            for (x, z) in via:
                wps.append(make_wp(x, z, c, "goto"))
            if c > self.top[b] + 1e-9:
                wps.append(make_wp(bx, bz, c, "goto"))
            return False

        def serve(k: int, action: str, arg: float | None, near: bool) -> None:
            if not near:
                self._serve(wps, k, action, arg)
                return
            x, z = self.key_pts[k]
            wps.append(make_wp(x, z, self.low[k], action, arg))
            if self.top[k] - self.low[k] > 1e-9:
                wps.append(make_wp(x, z, self.top[k], "goto"))

        pos = 0
        if home_only or self.n == 0:
            first_leg(0)
        else:
            for k in range(self.n):
                p, q = 1 + 2 * k, 2 + 2 * k
                near = False
                if k == 0 and carrying:
                    near = first_leg(q)
                else:
                    if k == 0:
                        serve(p, "pickup", self.kg[k], first_leg(p))
                    else:
                        self._leg(wps, pos, p)
                        self._serve(wps, p, "pickup", self.kg[k])
                    self._leg(wps, p, q)
                serve(q, "drop", None, near)
                pos = q
            self._leg(wps, pos, 0)
        wps.append(make_wp(hx, hz, self.alt, "goto"))
        wps.append(make_wp(hx, hz, 0.0, "land"))
        meta = dict(metadata or {})
        meta.update(self._meta(), method="replan", home_only=home_only or self.n == 0,
                    start_unreachable=unreachable)
        return Plan.from_routes([wps], meta)

    def _meta(self) -> dict[str, Any]:
        return {"battery_reserve": self.reserve, "cruise_altitude": self.alt,
                "service_altitude": self.service_alt,
                "service_points": [
                    {"name": f"{'pickup' if k % 2 else 'drop'} paket "
                             f"{self.ids[(k - 1) // 2]}",
                     "x": self.key_pts[k][0], "z": self.key_pts[k][1],
                     "low": self.low[k], "top": self.top[k]}
                    for k in range(1, len(self.key_pts))]}

    def build_plan(self, order: list[int], metadata: dict[str, Any] | None = None) -> Plan:
        """Ubah urutan node menjadi `Plan` (waypoint takeoff/goto/pickup/drop/land/refill)."""
        _, _, _, bad, sorties = self._walk(order, collect=True)
        hx, hz = self.depot
        y = self.alt
        wps: list[Waypoint] = []
        for si, sortie in enumerate(sorties or []):
            wps.append(make_wp(hx, hz, y, "takeoff"))
            pos = 0
            for it in sortie:
                p, q = 1 + 2 * it, 2 + 2 * it
                self._leg(wps, pos, p)
                self._serve(wps, p, "pickup", self.kg[it])
                self._leg(wps, p, q)
                self._serve(wps, q, "drop", None)
                pos = q
            self._leg(wps, pos, 0)
            wps.append(make_wp(hx, hz, y, "goto"))
            wps.append(make_wp(hx, hz, 0.0, "land"))
            if si < len(sorties or []) - 1:
                wps.append(make_wp(hx, hz, 0.0, "refill"))
        meta = dict(metadata or {})
        meta.update({"order": [self.ids[i] for i in order],
                     "sorties": [[self.ids[i] for i in s] for s in (sorties or [])],
                     "infeasible_nodes": bad,
                     "battery_short_at": (None if self.short_at is None
                                          else self.ids[order[self.short_at]]),
                     **self._meta()})
        return Plan.from_routes([wps], meta)
