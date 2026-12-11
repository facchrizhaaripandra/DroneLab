"""Pembanding VRP memakai Google OR-Tools (opsional; `pip install ortools`).

Model: tiap *sortie* = satu kendaraan OR-Tools (maksimal n kendaraan, yang tak terpakai tidak
dikenai biaya). Satu node = satu pelanggan (titik ambil lalu titik antar). Kendala baterai = dimensi
"energi" dengan kapasitas `battery - reserve`, sama dengan aturan `RoutingInstance._walk`.

- biaya busur (jarak, m)  : i -> j = d(antar_i, ambil_j) + d(ambil_j, antar_j); dari/ke H ditambah
                            tinggi naik/turun (alt) per sortie.
- energi busur (% x 1000) : memakai tabel energi yang sama dengan `RoutingInstance`.
Urutan akhir = rute semua kendaraan disambung; biaya sebenarnya SELALU dihitung ulang dengan
`inst.cost` (jadi angka yang dilaporkan konsisten dengan planner lain).

Catatan: modul ini hanya perlu `ortools` saat `ortools_order` dipanggil. Tanpa ortools, `import`
modul ini tetap aman dan `ortools_available()` bernilai False.
"""
from __future__ import annotations

from typing import Any

from .model import RoutingInstance

DIST_SCALE = 100      # jarak (m) -> bilangan bulat
ENERGY_SCALE = 1000   # energi (%) -> bilangan bulat


def ortools_available() -> bool:
    try:
        import ortools  # noqa: F401
    except ImportError:
        return False
    return True


def build_arc_data(inst: RoutingInstance) -> dict[str, Any]:
    """Matriks biaya & energi (bilangan bulat) untuk OR-Tools. Indeks 0 = H, node k -> k+1.

    Fungsi murni Python (tanpa ortools) agar bisa diuji di mana saja.
    """
    n, alt, D, E0, EL, climb = inst.n, inst.alt, inst._D, inst._E0, inst._EL, inst._climb
    size = n + 1
    dist = [[0] * size for _ in range(size)]
    energy = [[0] * size for _ in range(size)]
    for i in range(size):
        for j in range(size):
            if i == j:
                continue
            d = e = 0.0
            if j >= 1:                       # menuju node j: terbang ke ambil lalu antar
                pj, qj = 1 + 2 * (j - 1), 2 + 2 * (j - 1)
                src = 0 if i == 0 else 2 + 2 * (i - 1)
                d += D[src][pj] + D[pj][qj] + inst._SDn[j - 1]   # + turun-naik ambil/antar
                e += E0[src][pj] + EL[j - 1]
                if i == 0:                   # lepas landas sortie baru
                    d += alt
                    e += climb
            else:                            # pulang ke H
                src = 2 + 2 * (i - 1)
                d += D[src][0] + alt
                e += E0[src][0] + climb
            dist[i][j] = int(round(d * DIST_SCALE))
            energy[i][j] = int(round(e * ENERGY_SCALE))
    capacity = int((inst.battery - inst.reserve) * ENERGY_SCALE)
    return {"dist": dist, "energy": energy, "capacity": capacity, "n": n}


def _load_api() -> tuple[Any, Any]:
    """Muat modul routing OR-Tools dari lokasi mana pun yang ada.

    Lokasi berpindah antar versi: lama `ortools.constraint_solver.pywrapcp`, baru `ortools.routing`.
    Dicoba berurutan; bila semua gagal, pesan galat memuat versi dan daftar modul yang terpasang."""
    import importlib

    candidates = [("ortools.routing.python.routing", "ortools.routing.enums_pb2"),  # OR-Tools 10
                  ("ortools.routing.pywraprouting", "ortools.routing.enums_pb2"),
                  ("ortools.routing", "ortools.routing.enums_pb2"),
                  ("ortools.constraint_solver.pywrapcp",
                   "ortools.constraint_solver.routing_enums_pb2")]
    errors: list[str] = []
    for mod_name, enum_name in candidates:
        try:
            mod = importlib.import_module(mod_name)
            enums = importlib.import_module(enum_name)
        except ImportError as exc:
            errors.append(f"{mod_name}: {exc}")
            continue
        if hasattr(mod, "RoutingModel") and hasattr(mod, "RoutingIndexManager"):
            return mod, enums
        errors.append(f"{mod_name}: tidak punya RoutingModel/RoutingIndexManager")
    try:
        import pkgutil

        import ortools
        found = sorted(m.name for m in pkgutil.walk_packages(ortools.__path__, "ortools.")
                       if "rout" in m.name)
        info = f"ortools {getattr(ortools, '__version__', '?')}; modul berisi 'rout': {found}"
    except Exception as exc:  # noqa: BLE001 - hanya untuk pesan diagnosa
        info = f"(diagnosa gagal: {exc})"
    raise ImportError("API routing OR-Tools tidak ditemukan. " + info + " | " + "; ".join(errors))


def ortools_order(inst: RoutingInstance, time_limit: float = 10.0, seed: int = 0) -> list[int]:
    """Urutan node (indeks 0..n-1) dari OR-Tools.

    Melempar ImportError bila ortools tak terpasang."""
    pywrapcp, routing_enums_pb2 = _load_api()

    data = build_arc_data(inst)
    n = data["n"]
    if n == 0:
        return []
    n_veh = n
    manager = pywrapcp.RoutingIndexManager(n + 1, n_veh, 0)
    routing = pywrapcp.RoutingModel(manager)

    dist, energy = data["dist"], data["energy"]

    def dist_cb(a: int, b: int) -> int:
        return dist[manager.IndexToNode(a)][manager.IndexToNode(b)]

    def energy_cb(a: int, b: int) -> int:
        return energy[manager.IndexToNode(a)][manager.IndexToNode(b)]

    cb = routing.RegisterTransitCallback(dist_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    ecb = routing.RegisterTransitCallback(energy_cb)
    # slack 0; kapasitas dimensi energi = baterai - cadangan (kendaraan tak terpakai = 0)
    routing.AddDimension(ecb, 0, data["capacity"], True, "energi")
    # node yang tak muat satu baterai pun boleh dilewati (ditambahkan sendiri di akhir)
    for k in range(1, n + 1):
        routing.AddDisjunction([manager.NodeToIndex(k)], 10 ** 9)

    params = pywrapcp.DefaultRoutingSearchParameters()
    enums = routing_enums_pb2
    params.first_solution_strategy = enums.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = enums.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(max(1, int(time_limit * 1000)))
    sol = routing.SolveWithParameters(params)
    if sol is None:
        return list(range(n))

    order: list[int] = []
    for v in range(n_veh):
        idx = routing.Start(v)
        while not routing.IsEnd(idx):
            node = manager.IndexToNode(idx)
            if node != 0:
                order.append(node - 1)
            idx = sol.Value(routing.NextVar(idx))
    seen = set(order)
    order.extend(k for k in range(n) if k not in seen)    # node yang tak terlayani
    return order
