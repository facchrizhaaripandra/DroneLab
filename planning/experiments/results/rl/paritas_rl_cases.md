# Paritas kasus acuan A (kontrak v0.3 tahap 4)

Dibuat `python experiments/rl_parity.py --rl-cases`. Rute planner tiruan A (`backend/contracts/rl-cases/`), angka `sim` dari runner headless simulator. M5: `rl/env_inspection.fly_inspection` (tiruan dinamika simulator tanpa angin, langkah 1/60 s); replan M4: `rl/env_delivery.replan_times` (model waktu planner `core/metrics.simulate`). Toleransi: waktu <= 10%, cakupan panel <= 5 poin, jarak aman <= 0.05, tiap kaki M4 <= 10 %.

| Misi | Kasus | Waktu latih / sim (selisih) | Cakupan panel latih / sim | Jarak aman latih / sim | Kaki terburuk | Lulus |
|---|---|---|---|---|---|---|
| M5 | gedung: rute penuh | 361.8 s / 361.8 s (0.0%) | 100% / 100% | 0.77 / 0.77 | – | ya |
| M5 | gedung: rencana ulang di 40% | 391.1 s / 391.1 s (0.0%) | 100% / 100% | 0.72 / 0.72 | – | ya |
| M5 | gedung: rencana ulang di 70% | 388.8 s / 388.8 s (0.0%) | 100% / 100% | 0.72 / 0.72 | – | ya |
| M5 | gedung-acak: rute penuh | 318.5 s / 318.5 s (0.0%) | 100% / 100% | 0.82 / 0.82 | – | ya |
| M5 | gedung-acak: rencana ulang di 40% | 303.9 s / 303.9 s (0.0%) | 100% / 100% | 0.81 / 0.81 | – | ya |
| M5 | gedung-acak: rencana ulang di 70% | 325.3 s / 325.3 s (0.0%) | 100% / 100% | 0.82 / 0.82 | – | ya |
| M5 | jembatan: rute penuh | 260.2 s / 260.2 s (0.0%) | 100% / 100% | 0.17 / 0.17 | – | ya |
| M5 | jembatan: rencana ulang di 40% | 314.0 s / 314.0 s (0.0%) | 100% / 100% | 0.14 / 0.15 | – | ya |
| M5 | jembatan: rencana ulang di 70% | 311.0 s / 311.0 s (0.0%) | 100% / 100% | 0.14 / 0.15 | – | ya |
| M5 | jembatan-acak: rute penuh | 158.9 s / 158.9 s (0.0%) | 100% / 100% | 0.61 / 0.61 | – | ya |
| M5 | jembatan-acak: rencana ulang di 40% | 158.7 s / 158.7 s (0.0%) | 100% / 100% | 0.61 / 0.61 | – | ya |
| M5 | jembatan-acak: rencana ulang di 70% | 158.9 s / 158.9 s (0.0%) | 100% / 100% | 0.61 / 0.61 | – | ya |
| M4 | kota: rute penuh | 390.2 s / 395.5 s (1.3%) | – | – | 2.0% | ya |
| M4 | kota: rencana ulang di 40% | 390.6 s / 396.0 s (1.4%) | – | – | 2.0% | ya |
| M4 | kota: rencana ulang di 70% | 390.6 s / 395.5 s (1.2%) | – | – | 2.0% | ya |
| M4 | acak: rute penuh | 334.3 s / 339.2 s (1.4%) | – | – | 2.6% | ya |
| M4 | acak: rencana ulang di 40% | 349.2 s / 349.4 s (0.0%) | – | – | 8.1% | ya |
| M4 | acak: rencana ulang di 70% | 334.7 s / 339.2 s (1.3%) | – | – | 2.6% | ya |

Lulus 18/18.
