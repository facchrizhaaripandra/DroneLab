"""Dunia untuk lingkungan latih: dunia uji gateway (`backend/worlds`, lewat `prepare_gateway`
seperti `/plan`) dan dunia acak ber-seed untuk kurikulum pelatihan."""
from __future__ import annotations

import json
import random
from typing import Any

from dronelab_planner.core.padservice import PAD_SERVICE
from dronelab_planner.core.planner import Problem
from dronelab_planner.integration.contract import (
    Prepared,
    apply_limits,
    prepare_gateway,
    worlds_dir,
)
from dronelab_planner.rl.simparams import load_sim_params


def gateway_limits(stored_limits: Any = None) -> dict[str, Any]:
    """`params.limits` seperti yang diisi gateway (backend/app/plan_limits.py), dari
    sim-params."""
    sp = load_sim_params()
    return {"near_alt": sp["delivery"]["near_alt"], "max_speed": sp["flight"]["max_speed"],
            "spray_env": dict(sp["spray"]["env"]), "swath_width": dict(sp["spray"]["swath_width"]),
            "max_statements": sp["dsl"]["max_statements"], "bounds": stored_limits}


def gateway_body(scenario: str, variant: str, stored: dict[str, Any] | None = None,
                 **params: Any) -> dict[str, Any]:
    """Isi `POST /plan` seperti yang diteruskan gateway untuk dunia `backend/worlds/`.

    `stored` (isi berkas dunia, bentuk sama) dipakai sebagai ganti berkas, mis. dunia uji.
    """
    if stored is None:
        path = worlds_dir() / f"{scenario}__{variant}.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
    return {"scenario": scenario, "world": stored["config"], "goal": {},
            "params": {"variant": variant, "limits": gateway_limits(stored.get("limits")),
                       **params}}


def gateway_problem(scenario: str, variant: str, stored: dict[str, Any] | None = None,
                    **params: Any) -> tuple[Problem, Prepared]:
    """Problem planner untuk dunia uji, sama persis dengan yang dipakai `/plan`."""
    pre = prepare_gateway(gateway_body(scenario, variant, stored, **params))
    return Problem.from_dict(pre.mission), pre


def _rect(x0: float, z0: float, x1: float, z1: float, **extra: Any) -> dict[str, Any]:
    return {"min": [x0, z0], "max": [x1, z1], **extra}


def curriculum_wind(seed: int) -> dict[str, float] | None:
    """Angin kurikulum latih M3 (R10-3), ber-seed dan terpisah dari undian lahan: 25 % tenang,
    selebihnya 1–5 m/s (langkah 0,5) ke arah 0–355° (langkah 5°). Peramban mengundi angin per run
    lebih lebar (`src/sky.js` randomWind: 0,5–7 m/s, 6 % run 9–12 m/s) dan mengirimnya lewat
    `params.wind`; di atas 5 m/s model berada di luar rentang latih (pengaman tetap berlaku)."""
    rng = random.Random(seed * 7919 + 17)
    if rng.random() < 0.25:
        return None
    return {"speed": rng.randint(2, 10) / 2.0, "dir": 5.0 * rng.randint(0, 71)}


def random_field(seed: int, cell: float = 2.0,
                 wind: dict[str, float] | None = None) -> Problem:
    """Lahan persegi ber-seed (ukuran 16–40 x 12–32 m, 15–45 m dari H) dengan 0–2 zona noSpray,
    semua tepi di garis grid sel seperti dunia simulator. Batas semprot = gateway. `wind`
    ({speed, dir}) masuk ke `constraints.wind` seperti `params.wind` di `/plan`."""
    rng = random.Random(seed)
    w = cell * rng.randint(8, 20)
    h = cell * rng.randint(6, 16)
    side = rng.choice((-1, 1))
    x0 = side * rng.uniform(15, 45) - (w if side < 0 else 0)
    z0 = rng.uniform(-45, 15)
    x0, z0 = round(x0 / cell) * cell, round(z0 / cell) * cell
    zones = []
    for _ in range(rng.randint(0, 2)):
        zw, zh = cell * rng.randint(2, 4), cell * rng.randint(2, 4)
        zx = x0 + cell * rng.randint(0, int((w - zw) / cell))
        zz = z0 + cell * rng.randint(0, int((h - zh) / cell))
        zones.append(_rect(zx, zz, zx + zw, zz + zh, kind="house"))
    mission: dict[str, Any] = {
        "scenario": "spray", "area": _rect(x0, z0, x0 + w, z0 + h),
        "constraints": {"cell": cell, "flow": 10.0, "tank_capacity": 200.0,
                        "dose_lo": 0.4, "dose_hi": 1.2,           # sama dengan sawah/lahan
                        "pad_service": dict(PAD_SERVICE)},        # R10: jeda di H, adapter M3
        "zones": {"no_spray": zones},
    }
    if wind and wind.get("speed"):
        mission["constraints"]["wind"] = {"speed": float(wind["speed"]),
                                          "dir": float(wind.get("dir", 0.0))}
    apply_limits(mission, "spray", gateway_limits())
    return Problem.from_dict(mission)


def random_delivery(seed: int, n: int | None = None, max_nodes: int = 8) -> Problem:
    """Instans pengiriman ber-seed: n paket (2..max_nodes), titik dalam ±70 m, 0–2 zona noFly.
    Batas gateway: kecepatan 8 m/s, turun ke 1,5 m (near_alt 3)."""
    rng = random.Random(seed)
    n = n if n is not None else rng.randint(2, max_nodes)
    zones = []
    for _ in range(rng.randint(0, 2)):
        cx, cz = rng.uniform(-50, 50), rng.uniform(-50, 50)
        zw, zh = rng.uniform(8, 25), rng.uniform(8, 25)
        if abs(cx) < zw / 2 + 5 and abs(cz) < zh / 2 + 5:
            continue                                      # jangan menutup H
        zones.append(_rect(cx - zw / 2, cz - zh / 2, cx + zw / 2, cz + zh / 2))

    def point() -> dict[str, float]:
        while True:
            x, z = rng.uniform(-70, 70), rng.uniform(-70, 70)
            if not any(r["min"][0] - 2 <= x <= r["max"][0] + 2
                       and r["min"][1] - 2 <= z <= r["max"][1] + 2 for r in zones):
                return {"x": round(x, 1), "z": round(z, 1), "r": 3.0}

    nodes = [{"id": i + 1, "pickup": point(), "drop": point(),
              "payload_kg": round(rng.uniform(0.5, 2.5), 1)} for i in range(n)]
    mission: dict[str, Any] = {"scenario": "delivery", "nodes": nodes,
                               "constraints": {"altitude": 20.0}, "zones": {"no_fly": zones}}
    apply_limits(mission, "delivery", gateway_limits())
    return Problem.from_dict(mission)


# ---------------------------------------------------------------------------
# M5 (Tahap 6): dunia inspeksi acak dari simulator (makeMissionConfig) dan ctx planner
# ---------------------------------------------------------------------------
def inspection_configs(seeds: list[int], variant: str) -> list[dict[str, Any]]:
    """Konfigurasi dunia M5 acak dari simulator (`src/worldconfig.js` makeMissionConfig), satu
    panggilan node untuk semua seed. Butuh node di PATH."""
    import subprocess
    from pathlib import Path

    repo = Path(__file__).resolve().parents[3]
    js = ("import('./src/worldconfig.js').then((m) => console.log(JSON.stringify("
          f"{json.dumps(seeds)}.map((s) => m.makeMissionConfig('m5_inspeksi', s, "
          f"{json.dumps(variant)})))))")
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True,
                         text=True, encoding="utf-8", cwd=repo, check=True).stdout
    return json.loads(out)


def inspection_ctx(config: dict[str, Any], limits: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
    """ctx planner M5 (matriks biaya graf transit, titik foto) untuk `InspectTourEnv`."""
    from dronelab_planner.inspection import plan_inspection
    from dronelab_planner.integration.contract import map_bounds, world_boxes
    from dronelab_planner.integration.obstacles import Obstacles

    mission = {k: v for k, v in config["mission"].items() if k != "defects"}
    boxes, _ = world_boxes(config)
    got: dict[str, Any] = {}

    def capture(ctx: dict[str, Any]) -> list[int]:
        got.update(ctx)
        return order_tour_of(ctx)

    plan_inspection(mission, Obstacles(boxes), bounds=map_bounds({}, limits), order_fn=capture)
    return got


def order_tour_of(ctx: dict[str, Any]) -> list[int]:
    from dronelab_planner.inspection.planner import order_tour

    return order_tour(ctx["c"], ctx["S"], ctx["E"], ctx["items"])
