"""Baseline Nearest Neighbor untuk pengiriman.

Dari posisi saat ini (H di awal, lalu titik antar terakhir) pilih node yang titik ambilnya
paling dekat (jarak jalur, sudah menghindari noFly). Aturan baterai tidak dipakai saat memilih;
pulang & isi ulang ditangani pembangun sortie (`RoutingInstance._walk`).
"""
from __future__ import annotations

from .model import RoutingInstance


def nearest_neighbor(inst: RoutingInstance) -> list[int]:
    """Urutan node hasil Nearest Neighbor (indeks node 0..n-1)."""
    remaining = set(range(inst.n))
    order: list[int] = []
    pos = 0                                  # titik penting: 0 = H
    while remaining:
        nxt = min(remaining, key=lambda k: (inst.dist(pos, 1 + 2 * k), k))
        order.append(nxt)
        remaining.remove(nxt)
        pos = 2 + 2 * nxt                    # sekarang di titik antar node itu
    return order
