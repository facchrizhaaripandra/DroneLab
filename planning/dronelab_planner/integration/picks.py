"""Undian target per run, versi planner (untuk uji dan eksperimen, bukan untuk `/plan`).

Sejak main d7d31b9, gateway dan simulator mengundi target tiap run dan menyimpan config hasil
undian bersama run itu:
  - M3 sawah: `mission.fieldPool` (24 calon: 1 petak atau 2 petak berdampingan) -> satu
    `field` + `noSpray`-nya (src/fieldpick.js, backend/app/fieldpick.py);
  - M4: `mission.spotPool` -> tiga `parcels` berurutan (src/parcelpick.js,
    backend/app/parcelpick.py).
`/plan` lewat gateway menerima config hasil undian itu (params.run_id), jadi planner tidak
mengundi sendiri. Modul ini meniru undiannya agar planner bisa diuji pada SEMUA calon petak dan
banyak undian paket tanpa gateway. Aturannya disalin dari src/*.js (bukan diimpor: planner tidak
bergantung pada kode A); tes `tests/test_picks.py` menjaga bentuknya.
"""
from __future__ import annotations

import copy
import math
import random
from typing import Any

PARCELS = 3


def field_candidates(stored: dict[str, Any]) -> list[dict[str, Any]]:
    """Semua calon target M3 sawah sebagai berkas dunia utuh (bentuk backend/worlds/), satu per
    calon, dengan `field`/`noSpray` hasil pilihan dan `fieldPool` dibuang. Dunia tanpa
    `fieldPool` dikembalikan apa adanya (satu calon)."""
    pool = stored["config"]["mission"].get("fieldPool")
    if not pool:
        return [copy.deepcopy(stored)]
    out = []
    for c in pool:
        world = copy.deepcopy(stored)
        m = world["config"]["mission"]
        m.pop("fieldPool", None)
        m["field"] = dict(c["field"])
        m["noSpray"] = [dict(z) for z in c.get("noSpray", [])]
        world["pick"] = {"paddies": c.get("paddies"), "field": m["field"]}
        out.append(world)
    return out


def _spot(p: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "name", "x", "z", "r") + (("y",) if "y" in p else ())
    return {k: p[k] for k in keys if k in p}


def pick_parcels(pool: dict[str, Any], rnd: random.Random, n: int = PARCELS
                 ) -> list[dict[str, Any]]:
    """Salinan `pickParcels` (src/parcelpick.js): depo diacak (depo baru tiap paket selama
    cukup); titik antar tidak pernah dipakai dua kali, kaki ambil->antar di [minLeg, maxLeg]
    bila bisa."""
    depots = list(pool["pickups"])
    for i in range(len(depots) - 1, 0, -1):
        j = math.floor(rnd.random() * (i + 1))
        depots[i], depots[j] = depots[j], depots[i]
    used: set[str] = set()
    parcels = []
    for k in range(n):
        p = depots[k % len(depots)]
        free = [d for d in pool["drops"] if d["id"] not in used]
        fit = [d for d in free
               if pool["minLeg"] <= math.hypot(d["x"] - p["x"], d["z"] - p["z"]) <= pool["maxLeg"]]
        lst = fit or free
        d = lst[min(len(lst) - 1, math.floor(rnd.random() * len(lst)))]
        used.add(d["id"])
        parcels.append({"id": k + 1, "pickup": _spot(p), "drop": _spot(d)})
    return parcels


def parcel_world(stored: dict[str, Any], seed: int) -> dict[str, Any]:
    """Berkas dunia M4 dengan tiga paket hasil undian ber-seed (`spotPool` dibuang; pickup/drop =
    paket pertama, seperti `withPickedParcels`). Dunia tanpa `spotPool` dikembalikan apa adanya."""
    world = copy.deepcopy(stored)
    m = world["config"]["mission"]
    pool = m.pop("spotPool", None)
    if not pool:
        return world
    parcels = pick_parcels(pool, random.Random(seed))
    m["parcels"] = parcels
    m["pickup"] = dict(parcels[0]["pickup"])
    m["drop"] = dict(parcels[0]["drop"])
    world["pick"] = {"seed": seed, "parcels": [(p["pickup"]["id"], p["drop"]["id"])
                                               for p in parcels]}
    return world


__all__ = ["PARCELS", "field_candidates", "pick_parcels", "parcel_world"]
