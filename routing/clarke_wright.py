"""Clarke-Wright Savings yang disesuaikan untuk pengiriman satu drone berbaterai terbatas.

Penyesuaian (diberitahukan di docs/asumsi.md): tidak ada kapasitas muatan, jadi kendala yang
membatasi penggabungan adalah BATERAI. Satu "rute" CW = satu sortie (H -> beberapa paket -> H).

1. Awalnya tiap node = satu sortie sendiri: H -> pickup -> drop -> H.
2. Penghematan menggabungkan akhir sortie A (node i) dengan awal sortie B (node j):
       s(i, j) = jarak(drop_i, H) + jarak(H, pickup_j) - jarak(drop_i, pickup_j)
3. Penghematan diurutkan menurun; gabungkan bila i ujung belakang A, j ujung depan B, A != B,
   dan sortie gabungan masih muat dalam satu baterai (dengan cadangan).
"""
from __future__ import annotations

from .model import RoutingInstance


def _fits_one_sortie(inst: RoutingInstance, items: list[int]) -> bool:
    """True bila `items` dikerjakan berurutan dalam SATU sortie tanpa pelanggaran."""
    _, _, n_sorties, bad, _ = inst._walk(items)
    return n_sorties == 1 and bad == 0


def clarke_wright(inst: RoutingInstance) -> list[int]:
    """Urutan node hasil Clarke-Wright (sortie digabung berurutan)."""
    n = inst.n
    routes: dict[int, list[int]] = {i: [i] for i in range(n)}   # id rute -> daftar node
    head: dict[int, int] = {i: i for i in range(n)}             # node -> id rute (bila ujung depan)
    tail: dict[int, int] = {i: i for i in range(n)}             # node -> id rute (bila ujung belakang)

    savings: list[tuple[float, int, int]] = []
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            s = (inst.dist(2 + 2 * i, 0) + inst.dist(0, 1 + 2 * j)
                 - inst.dist(2 + 2 * i, 1 + 2 * j))
            if s > 1e-9:
                savings.append((s, i, j))
    savings.sort(key=lambda t: (-t[0], t[1], t[2]))

    for _, i, j in savings:
        a, b = tail.get(i), head.get(j)
        if a is None or b is None or a == b:
            continue
        merged = routes[a] + routes[b]
        if not _fits_one_sortie(inst, merged):
            continue
        # i tidak lagi ujung belakang, j tidak lagi ujung depan
        del tail[i]
        del head[j]
        routes[a] = merged
        del routes[b]
        tail[merged[-1]] = a          # ujung belakang rute b kini ujung belakang rute a
    order: list[int] = []
    for rid in sorted(routes, key=lambda r: routes[r][0]):
        order.extend(routes[rid])
    return order
