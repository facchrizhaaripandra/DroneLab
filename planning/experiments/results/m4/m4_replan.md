# Replan M4 planner B di simulator (kontrak v0.3 tahap 4)

Dibuat `python experiments/m4_replan_compare.py`. Tiap rute dipotong seperti tombol "Rencanakan ulang"; `progress` dari simulator dikirim ke `/plan`, skrip replan B diterbangkan dari detik potong di run yang sama (`replay_parts.mjs --cut --after`). Skor dan waktu adalah skor resmi simulator headless.

| Rute awal | Potong | Rute sesudah potong | Skor | Terkirim | Tabrakan | Waktu | Kaki terlambat (detik) | Baterai akhir |
|---|---|---|---|---|---|---|---|---|
| acak-A | – | penuh | 89 | 3/3 | 0 | 339.2 s | 4 (29) | 46% |
| acak-A | 68 s (20 %) | replan B | 95 | 3/3 | 0 | 243.3 s | 2 (10.9) | 60% |
| acak-A | 136 s (40 %) | replan B | 94 | 3/3 | 0 | 267.4 s | 2 (13.1) | 57% |
| acak-A | 136 s | replan tiruan A | 88 | 3/3 | 0 | 349.4 s | 5 (37.5) | 45% |
| acak-A | 187 s (55 %) | replan B | 92 | 3/3 | 0 | 292.1 s | 3 (20.3) | 53% |
| acak-A | 237 s (70 %) | replan B | 91 | 3/3 | 0 | 312.4 s | 3 (20.5) | 51% |
| acak-A | 237 s | replan tiruan A | 89 | 3/3 | 0 | 339.2 s | 4 (29.1) | 46% |
| acak-A | 288 s (85 %) | replan B | 90 | 3/3 | 0 | 330.2 s | 3 (20.5) | 48% |
| acak-B | – | penuh | 98 | 3/3 | 0 | 196.7 s | 0 (0) | 66% |
| acak-B | 39 s (20 %) | replan B | 98 | 3/3 | 0 | 196.7 s | 0 (0) | 66% |
| acak-B | 79 s (40 %) | replan B | 98 | 3/3 | 0 | 196.5 s | 0 (0) | 66% |
| acak-B | 108 s (55 %) | replan B | 98 | 3/3 | 0 | 196.7 s | 0 (0) | 66% |
| acak-B | 138 s (70 %) | replan B | 98 | 3/3 | 0 | 196.7 s | 0 (0) | 66% |
| acak-B | 167 s (85 %) | replan B | 98 | 3/3 | 0 | 196.7 s | 0 (0) | 66% |
| kota-A | – | penuh | 88 | 3/3 | 0 | 395.5 s | 2 (14) | 32% |
| kota-A | 79 s (20 %) | replan B | 92 | 3/3 | 0 | 333.1 s | 0 (0) | 41% |
| kota-A | 158 s (40 %) | replan B | 90 | 3/3 | 0 | 355.2 s | 1 (9) | 38% |
| kota-A | 158 s | replan tiruan A | 88 | 3/3 | 0 | 396.0 s | 2 (14) | 31% |
| kota-A | 218 s (55 %) | replan B | 90 | 3/3 | 0 | 360.4 s | 1 (9) | 37% |
| kota-A | 277 s (70 %) | replan B | 90 | 3/3 | 0 | 368.7 s | 1 (9) | 36% |
| kota-A | 277 s | replan tiruan A | 88 | 3/3 | 0 | 395.5 s | 2 (14) | 32% |
| kota-A | 336 s (85 %) | replan B | 89 | 3/3 | 0 | 388.5 s | 1 (9) | 33% |
| kota-B | – | penuh | 93 | 3/3 | 0 | 316.2 s | 0 (0) | 43% |
| kota-B | 63 s (20 %) | replan B | 93 | 3/3 | 0 | 318.8 s | 0 (0) | 43% |
| kota-B | 126 s (40 %) | replan B | 93 | 3/3 | 0 | 316.2 s | 0 (0) | 43% |
| kota-B | 174 s (55 %) | replan B | 93 | 3/3 | 0 | 316.1 s | 0 (0) | 43% |
| kota-B | 221 s (70 %) | replan B | 93 | 3/3 | 0 | 315.4 s | 0 (0) | 43% |
| kota-B | 269 s (85 %) | replan B | 93 | 3/3 | 0 | 316.8 s | 0 (0) | 43% |

Replan B selesai tanpa tabrakan: 20/20.
