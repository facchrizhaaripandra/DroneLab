"""Perbaikan lokal: 2-opt dan Or-opt pada URUTAN node.

Setiap kandidat dinilai penuh oleh `RoutingInstance.cost` (termasuk keputusan pulang-isi-ulang),
jadi perbaikan selalu menghormati batas baterai. Strategi: first-improvement, berulang sampai
tidak ada perbaikan atau waktu habis.

- 2-opt   : balik sebuah potongan urutan (node tetap pickup -> drop, hanya urutan antar node
            berubah).
- Or-opt  : pindahkan potongan 1-3 node berurutan ke posisi lain.
"""
from __future__ import annotations

import time

from .model import RoutingInstance

EPS = 1e-9


def two_opt_pass(inst: RoutingInstance, order: list[int], best: float,
                 deadline: float) -> tuple[list[int], float, bool]:
    """Satu putaran 2-opt. Mengembalikan (urutan, biaya, apakah ada perbaikan)."""
    improved = False
    n = len(order)
    for i in range(n - 1):
        for j in range(i + 1, n):
            if time.perf_counter() > deadline:
                return order, best, improved
            cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
            c = inst.cost(cand)
            if c < best - EPS:
                order, best, improved = cand, c, True
    return order, best, improved


def or_opt_pass(inst: RoutingInstance, order: list[int], best: float,
                deadline: float, max_seg: int = 3) -> tuple[list[int], float, bool]:
    """Satu putaran Or-opt (potongan 1..max_seg)."""
    improved = False
    n = len(order)
    for seg in range(1, min(max_seg, n - 1) + 1):
        i = 0
        while i <= n - seg:
            piece = order[i:i + seg]
            rest = order[:i] + order[i + seg:]
            moved = False
            for k in range(len(rest) + 1):
                if k == i:
                    continue
                if time.perf_counter() > deadline:
                    return order, best, improved
                cand = rest[:k] + piece + rest[k:]
                c = inst.cost(cand)
                if c < best - EPS:
                    order, best, improved, moved = cand, c, True, True
                    break
            i = i if moved else i + 1       # bila berpindah, periksa posisi yang sama lagi
    return order, best, improved


def improve(inst: RoutingInstance, order: list[int], time_limit: float = 20.0,
            max_rounds: int = 50) -> list[int]:
    """Perbaiki `order` dengan 2-opt + Or-opt sampai optimum lokal atau waktu habis."""
    deadline = time.perf_counter() + time_limit
    order = list(order)
    best = inst.cost(order)
    for _ in range(max_rounds):
        order, best, a = two_opt_pass(inst, order, best, deadline)
        order, best, b = or_opt_pass(inst, order, best, deadline)
        if not (a or b) or time.perf_counter() > deadline:
            break
    return order
