"""Buat ulang contoh permintaan/jawaban `POST /plan` (kontrak gateway v0.2.1).

Berkas ditulis ke docs/contoh_integrasi/.

    python experiments/contoh_integrasi.py

Permintaan meniru isi yang diteruskan gateway (`replay_worlds.gateway_request`): `world` = config
berkas dunia, `params.variant`, dan `params.limits` dengan `bounds` = limits berkas dunia.
Uji simulator `tests/planner-scripts.test.js` mem-`parse()` setiap skrip jawaban dengan batas
editor dari `params.limits.bounds` permintaan pasangannya, jadi batas itu wajib ada (kota: titik
antar z = -125, di luar batas bawaan 100).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from dronelab_planner.integration.contract import plan_gateway  # noqa: E402
from replay_worlds import gateway_request  # noqa: E402

OUT = HERE.parent / "docs" / "contoh_integrasi"
EXAMPLES = [("m3_agri", "sawah"), ("m4_delivery", "kota")]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for scenario, variant in EXAMPLES:
        request = gateway_request(scenario, variant)
        reply = plan_gateway(request)
        reply["stats"]["compute_ms"] = 0.0          # agar berkas tidak berubah tiap dibuat ulang
        stem = f"{scenario}_{variant}"
        for suffix, data in (("request", request), ("response", reply)):
            (OUT / f"{stem}_{suffix}.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{stem}: {len(reply['scripts'])} skrip, {len(reply['waypoints'])} waypoint")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
