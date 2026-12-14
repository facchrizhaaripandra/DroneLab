# M5 inspeksi: planner klasik B dinilai simulator

Dibuat `python experiments/m5_compare.py`. Skor, panel, cacat, tanda salah, jarak aman, dan tabrakan dari run headless simulator (`src/headless.js`), bukan model B. Angka dalam kurung: rute planner tiruan A di dunia yang sama (`backend/contracts/rl-cases/m5_inspeksi.json`).

| Dunia | Skor B (tiruan A) | Panel | Cacat | Tanda salah | Jarak aman B (tiruan A) | Tabrakan | Waktu B (tiruan A) | Baterai akhir | Bagian | Lulus ukuran |
|---|---|---|---|---|---|---|---|---|---|---|
| gedung | 99 (97) | 24/24 | 7/7 | 0 | 0.95 (0.77) | 0 | 218 s (362 s) | 82 % | 4 | ya |
| gedung-acak | 100 (97) | 24/24 | 5/5 | 0 | 0.99 (0.82) | 0 | 201 s (319 s) | 84 % | 4 | ya |
| jembatan | 99 (87) | 14/14 | 6/6 | 0 | 0.95 (0.17) | 0 | 209 s (260 s) | 78 % | 3 | ya |
| jembatan-acak | 99 (94) | 10/10 | 7/7 | 0 | 0.97 (0.61) | 0 | 115 s (159 s) | 90 % | 2 | ya |
| gedung-seed1 | 100 | 24/24 | 6/6 | 0 | 0.99 | 0 | 200 s | 84 % | 4 | ya |
| gedung-seed2 | 100 | 24/24 | 5/5 | 0 | 0.99 | 0 | 209 s | 83 % | 4 | ya |
| gedung-seed3 | 99 | 24/24 | 6/6 | 0 | 0.99 | 0 | 204 s | 83 % | 4 | ya |
| gedung-seed4 | 100 | 24/24 | 7/7 | 0 | 0.99 | 0 | 205 s | 83 % | 4 | ya |
| gedung-seed5 | 100 | 24/24 | 5/5 | 0 | 0.99 | 0 | 208 s | 83 % | 4 | ya |
| gedung-seed6 | 100 | 24/24 | 5/5 | 0 | 0.99 | 0 | 201 s | 84 % | 4 | ya |
| gedung-seed7 | 100 | 24/24 | 6/6 | 0 | 0.99 | 0 | 200 s | 84 % | 4 | ya |
| gedung-seed8 | 100 | 24/24 | 5/5 | 0 | 0.99 | 0 | 195 s | 84 % | 4 | ya |
| gedung-seed9 | 100 | 24/24 | 7/7 | 0 | 0.99 | 0 | 208 s | 83 % | 4 | ya |
| gedung-seed10 | 99 | 24/24 | 6/6 | 0 | 0.99 | 0 | 210 s | 83 % | 4 | ya |
| jembatan-seed1 | 100 | 10/10 | 6/6 | 0 | 0.97 | 0 | 115 s | 90 % | 2 | ya |
| jembatan-seed2 | 99 | 10/10 | 5/5 | 0 | 0.97 | 0 | 113 s | 90 % | 2 | ya |
| jembatan-seed3 | 100 | 10/10 | 6/6 | 0 | 0.97 | 0 | 115 s | 90 % | 2 | ya |
| jembatan-seed4 | 100 | 10/10 | 5/5 | 0 | 0.97 | 0 | 103 s | 91 % | 2 | ya |
| jembatan-seed5 | 100 | 10/10 | 7/7 | 0 | 0.97 | 0 | 113 s | 90 % | 2 | ya |
| jembatan-seed6 | 99 | 10/10 | 5/5 | 0 | 0.97 | 0 | 116 s | 90 % | 2 | ya |
| jembatan-seed7 | 99 | 10/10 | 7/7 | 0 | 0.97 | 0 | 116 s | 90 % | 2 | ya |
| jembatan-seed8 | 100 | 10/10 | 5/5 | 0 | 0.97 | 0 | 118 s | 90 % | 2 | ya |
| jembatan-seed9 | 100 | 10/10 | 7/7 | 0 | 0.97 | 0 | 111 s | 91 % | 2 | ya |
| jembatan-seed10 | 99 | 10/10 | 5/5 | 0 | 0.97 | 0 | 114 s | 90 % | 2 | ya |

Dunia acak: 20/20 lulus ukuran, skor rata-rata 99.7 (terendah 99), jarak aman terendah 0.97, tabrakan 0.
