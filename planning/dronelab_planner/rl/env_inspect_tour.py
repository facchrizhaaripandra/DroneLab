"""Lingkungan latih M5 (Tahap 6): pilih titik foto berikutnya.

Dunia M5 disiapkan planner klasik (`inspection/planner.py`): titik foto tiap panel (dan tembakan
dekat replan), graf transit di pita aman dengan collider peta, dan matriks biaya `c` antar titik
(waktu terbang x (1 + hukuman bagian tidak aman), Floyd-Warshall di graf). Kebijakan hanya
memilih URUTAN; skrip dibangun planner klasik dari urutan itu (`plan_inspection(order_fn=...)`).

- state  : tiap slot titik foto [x, y, z relatif pusat titik foto (/ POS_SCALE), normal nx, nz,
           sudah dikunjungi, ada, biaya dari posisi sekarang (/ COST_SCALE)], lalu
           [posisi sekarang x, y, z, pecahan dikunjungi, biaya sekarang -> H].
- aksi   : indeks slot (0..MAX_VIEWS-1), bertopeng: slot yang ada, belum dikunjungi, terjangkau.
- reward : -(biaya kaki) / COST_SCALE; langkah terakhir ditambah kaki pulang ke H. Jumlah reward =
           -(biaya rute) / COST_SCALE, objektif yang sama dengan `order_tour` klasik
           (tetangga terdekat + 2-opt + or-opt).
- episode: rute penuh dari H, atau seperti replan (`reset(options={"done", "start"})`): sebagian
           titik sudah dikunjungi dan drone mulai di salah satu titik foto itu.

Paritas: biaya `c` adalah biaya planner; skrip dari urutan apa pun diterbangkan model
`env_inspection.fly_inspection` yang lulus paritas 12 kasus acuan A dan 24 rute B (Tahap 3).
"""
from __future__ import annotations

import random
from typing import Any

import numpy as np

from dronelab_planner.inspection.planner import order_tour

MAX_VIEWS = 32
SLOT = 8
EXTRA = 5
POS_SCALE = 40.0
COST_SCALE = 100.0


class InspectTourEnv:
    """Satu dunia M5 (ctx dari `plan_inspection(order_fn=...)`)."""

    def __init__(self, ctx: dict[str, Any], max_views: int = MAX_VIEWS) -> None:
        items = list(ctx["items"])
        if len(items) > max_views:
            raise ValueError(f"{len(items)} titik foto > {max_views} slot kebijakan")
        self.c = np.asarray(ctx["c"], dtype=np.float64)
        self.S, self.E, self.items = int(ctx["S"]), int(ctx["E"]), items
        self.max = max_views
        views = ctx["views"]
        pos = np.array([views[k].pos for k in items], dtype=np.float64).reshape(-1, 3)
        self.center = pos.mean(axis=0) if len(pos) else np.zeros(3)
        self.pos = pos
        self.normal = np.array([views[k].normal for k in items], dtype=np.float64).reshape(-1, 2)
        self.start_pos = np.array(ctx["start"], dtype=np.float64)
        self.observation_size = SLOT * max_views + EXTRA
        self.reset()

    # ---- keadaan
    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None
              ) -> tuple[np.ndarray, dict[str, Any]]:
        opts = options or {}
        self.visited = np.zeros(len(self.items), dtype=bool)
        for i in opts.get("done", ()):
            self.visited[int(i)] = True
        start = opts.get("start")
        self.cur = self.S if start is None else self.items[int(start)]
        self.cur_pos = self.start_pos if start is None else self.pos[int(start)]
        self.order: list[int] = []
        return self.observation(), {}

    def observation(self) -> np.ndarray:
        n = len(self.items)
        o = np.zeros(self.observation_size, dtype=np.float32)
        if n:
            rel = (self.pos - self.center) / POS_SCALE
            cost = np.minimum(self.c[self.cur, self.items], 10 * COST_SCALE) / COST_SCALE
            slots = np.column_stack([rel, self.normal, self.visited.astype(float),
                                     np.ones(n), cost])
            o[:SLOT * n] = slots.reshape(-1)
        base = SLOT * self.max
        o[base:base + 3] = (np.asarray(self.cur_pos) - self.center) / POS_SCALE
        o[base + 3] = self.visited.mean() if n else 1.0
        o[base + 4] = min(self.c[self.cur, self.E], 10 * COST_SCALE) / COST_SCALE
        return o

    def action_masks(self) -> np.ndarray:
        m = np.zeros(self.max, dtype=bool)
        n = len(self.items)
        m[:n] = ~self.visited & np.isfinite(self.c[self.cur, self.items])
        return m

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        if not self.action_masks()[action]:
            raise ValueError(f"aksi {action} tidak sah")
        k = self.items[action]
        r = -self.c[self.cur, k] / COST_SCALE
        self.visited[action] = True
        self.cur, self.cur_pos = k, self.pos[action]
        self.order.append(k)
        done = bool(self.visited.all() or not self.action_masks().any())
        info: dict[str, Any] = {}
        if done:
            r -= self.c[k, self.E] / COST_SCALE
            info = {"order": list(self.order)}
        return self.observation(), float(r), done, False, info

    # ---- pembanding
    def classical_order(self) -> list[int]:
        """Urutan `order_tour` (planner klasik) dari keadaan sekarang, sebagai indeks slot."""
        left = [self.items[i] for i in range(len(self.items)) if not self.visited[i]]
        tour = order_tour(self.c, self.cur, self.E, left)
        return [self.items.index(k) for k in tour]

    def random_replan(self, rng: random.Random) -> dict[str, Any]:
        """Opsi `reset` acak seperti replan: 20-80 % titik sudah dikunjungi, mulai di salah satunya."""
        n = len(self.items)
        if n < 3:
            return {}
        k = rng.randint(max(1, n // 5), max(1, 4 * n // 5))
        done = rng.sample(range(n), k)
        return {"done": done, "start": rng.choice(done)}
