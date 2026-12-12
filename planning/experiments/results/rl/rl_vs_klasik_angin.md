# RL vs klasik M3 berangin: skor run resmi simulator (rl_coverage-v3-s2)

Dibuat oleh `python experiments/rl_compare_wind.py`. 24 calon petak sawah + lahan tetap; berangin dirata-rata 3 seed hembusan. Skor = skor run resmi (semua bagian satu run). "RL dipakai": rencana yang lolos pengaman (`rl/planner.py`: perkiraan skor RL harus lebih tinggi dari urutan klasik); sisanya rencana klasik.

| Angin | Planner | Skor sawah rata-rata (terendah) | Cakupan sawah | Skor lahan | RL dipakai | RL − klasik per dunia: lebih baik / sama / lebih buruk (> 0,5 poin) | Rata-rata selisih | Tabrakan | noSpray (L) |
|---|---|---|---|---|---|---|---|---|---|
| tenang | classical | 91.88 (85) | 97.8% | 99.0 | 0/25 | – | – | 0 | 0.0 |
| tenang | rl | 91.79 (85) | 97.7% | 99.0 | 1/25 | 0 / 24 / 1 | -0.08 | 0 | 0.0 |
| 3 m/s ke 90° | classical | 91.86 (83) | 98.4% | 87.7 | 0/25 | – | – | 0 | 0.0 |
| 3 m/s ke 90° | rl | 92.14 (83) | 98.4% | 89.0 | 7/25 | 7 / 18 / 0 | +0.32 | 0 | 0.0 |
| 4.5 m/s ke 225° | classical | 86.11 (79) | 93.6% | 87.3 | 0/25 | – | – | 0 | 2.9 |
| 4.5 m/s ke 225° | rl | 86.51 (79) | 95.5% | 86.7 | 10/25 | 6 / 16 / 3 | +0.36 | 0 | 2.2 |

Semua 75 kasus: rata-rata selisih RL − klasik +0.20 poin, lebih baik 13, lebih buruk 4.
