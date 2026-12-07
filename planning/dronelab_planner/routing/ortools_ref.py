"""Pembanding untuk menghitung gap solusi (pengganti OR-Tools).

OR-Tools tidak terpasang di lingkungan ini dan tidak bisa dipasang (tanpa jaringan), jadi
pembandingnya dibuat sendiri dengan model biaya yang SAMA dengan planner:
- n <= 8  : enumerasi semua urutan -> optimum eksak (untuk model ini).
- n  > 8  : Simulated Annealing (SA) dari solusi awal yang diberikan, dengan batas waktu;
            hasilnya "solusi terbaik yang ditemukan" (bukan bukti optimal).
Gap = (biaya metode - biaya pembanding) / biaya pembanding.
"""
from __future__ import annotations

import itertools
import math
import random
import time

from .model import RoutingInstance

EXACT_MAX_N = 8


def exact_best(inst: RoutingInstance) -> list[int]:
    """Urutan optimal dengan mencoba semua permutasi (hanya untuk n kecil)."""
    if inst.n > EXACT_MAX_N:
        raise ValueError(f"enumerasi eksak hanya untuk n <= {EXACT_MAX_N}")
    best_order: list[int] = list(range(inst.n))
    best = inst.cost(best_order)
    for perm in itertools.permutations(range(inst.n)):
        c = inst.cost(list(perm))
        if c < best - 1e-9:
            best, best_order = c, list(perm)
    return best_order


def simulated_annealing(inst: RoutingInstance, start: list[int], time_limit: float = 10.0,
                        seed: int = 0) -> list[int]:
    """SA dengan gerakan: tukar dua node, balik potongan, pindahkan satu node."""
    rng = random.Random(seed)
    n = inst.n
    cur = list(start)
    cur_c = inst.cost(cur)
    best, best_c = list(cur), cur_c
    if n < 2:
        return best
    t_start = max(1.0, 0.02 * cur_c / n)
    t_end = 1e-3
    t0 = time.perf_counter()
    while True:
        frac = (time.perf_counter() - t0) / time_limit
        if frac >= 1.0:
            break
        temp = t_start * (t_end / t_start) ** frac
        cand = list(cur)
        move = rng.random()
        i, j = sorted(rng.sample(range(n), 2))
        if move < 0.34:
            cand[i], cand[j] = cand[j], cand[i]
        elif move < 0.67:
            cand[i:j + 1] = cand[i:j + 1][::-1]
        else:
            cand.insert(j, cand.pop(i))
        c = inst.cost(cand)
        if c < cur_c or rng.random() < math.exp(-(c - cur_c) / temp):
            cur, cur_c = cand, c
            if c < best_c - 1e-9:
                best, best_c = list(cand), c
    return best


def reference_solution(inst: RoutingInstance, start: list[int], time_limit: float = 10.0,
                       seed: int = 0) -> tuple[list[int], str]:
    """Solusi pembanding terbaik: eksak bila n kecil, selain itu SA.

    Mengembalikan (urutan, nama)."""
    if inst.n <= EXACT_MAX_N:
        return exact_best(inst), "eksak"
    return simulated_annealing(inst, start, time_limit, seed), "SA"
