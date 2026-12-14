# Replan M5 planner B di simulator (kontrak v0.3 tahap 5)

Dibuat `python experiments/m5_replan_compare.py`. Tiap rute dipotong seperti tombol "Rencanakan ulang" dengan detektor `oracle` headless; `progress` dari simulator dikirim ke `/plan` (dunia tanpa letak cacat), skrip replan B diterbangkan dari detik potong di run yang sama. Skor resmi simulator headless; angka dalam kurung = skor bila drone berhenti di detik potong. Lulus = panel >= 90 %, 0 tabrakan, 0 tanda salah, misi selesai (mendarat di H). Baris "deteksi ragu": progress yang sama dengan semua deteksi dikirim `marked: false`, `conf` 0,4, untuk menguji tembakan dekat (oracle selalu memberi skor 1).

| Rute awal | Potong | Sesudah potong | Skor (berhenti) | Panel | Cacat | Tanda salah | Jarak aman | Tabrakan | Waktu | Baterai akhir | Lulus |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gedung-A | – | penuh | 97 | 24/24 | 7/7 | 0 | 0.77 | 0 | 361.8 s | 65% | ya |
| gedung-A | 72 s (20 %) | replan B | 98 (41) | 24/24 | 7/7 | 0 | 0.89 | 0 | 256.1 s | 78% | ya |
| gedung-A | 145 s (40 %) | replan B | 98 (54) | 24/24 | 7/7 | 0 | 0.86 | 0 | 278.8 s | 74% | ya |
| gedung-A | 145 s | replan tiruan A | 96 | 24/24 | 7/7 | 0 | 0.72 | 0 | 391.1 s | 60% | ya |
| gedung-A | 145 s (40 %) | replan B, deteksi ragu (3 tembakan dekat) | 98 (54) | 24/24 | 7/7 | 0 | 0.88 | 0 | 316.7 s | 71% | ya |
| gedung-A | 199 s (55 %) | replan B | 98 (66) | 24/24 | 7/7 | 0 | 0.85 | 0 | 299.9 s | 71% | ya |
| gedung-A | 253 s (70 %) | replan B | 97 (71) | 24/24 | 7/7 | 0 | 0.83 | 0 | 322.4 s | 69% | ya |
| gedung-A | 253 s | replan tiruan A | 96 | 24/24 | 7/7 | 0 | 0.72 | 0 | 388.8 s | 60% | ya |
| gedung-A | 307 s (85 %) | replan B | 97 (82) | 24/24 | 7/7 | 0 | 0.80 | 0 | 336.6 s | 67% | ya |
| gedung-B | – | penuh | 99 | 24/24 | 7/7 | 0 | 0.95 | 0 | 217.9 s | 82% | ya |
| gedung-B | 44 s (20 %) | replan B | 99 (49) | 24/24 | 7/7 | 0 | 0.93 | 0 | 225.3 s | 82% | ya |
| gedung-B | 87 s (40 %) | replan B | 99 (62) | 24/24 | 7/7 | 0 | 0.93 | 0 | 221.8 s | 82% | ya |
| gedung-B | 87 s (40 %) | replan B, deteksi ragu (4 tembakan dekat) | 99 (62) | 24/24 | 7/7 | 0 | 0.95 | 0 | 256.6 s | 79% | ya |
| gedung-B | 120 s (55 %) | replan B | 99 (74) | 24/24 | 7/7 | 0 | 0.93 | 0 | 223.7 s | 82% | ya |
| gedung-B | 153 s (70 %) | replan B | 99 (79) | 24/24 | 7/7 | 0 | 0.93 | 0 | 219.0 s | 82% | ya |
| gedung-B | 185 s (85 %) | replan B | 99 (91) | 24/24 | 7/7 | 0 | 0.93 | 0 | 218.7 s | 82% | ya |
| gedung-acak-A | – | penuh | 97 | 24/24 | 5/5 | 0 | 0.82 | 0 | 318.5 s | 70% | ya |
| gedung-acak-A | 64 s (20 %) | replan B | 99 (56) | 24/24 | 5/5 | 0 | 0.94 | 0 | 226.7 s | 81% | ya |
| gedung-acak-A | 127 s (40 %) | replan B | 98 (82) | 24/24 | 5/5 | 0 | 0.89 | 0 | 236.7 s | 79% | ya |
| gedung-acak-A | 127 s | replan tiruan A | 97 | 24/24 | 5/5 | 0 | 0.81 | 0 | 303.9 s | 72% | ya |
| gedung-acak-A | 127 s (40 %) | replan B, deteksi ragu (3 tembakan dekat) | 98 (82) | 24/24 | 5/5 | 0 | 0.90 | 0 | 264.6 s | 77% | ya |
| gedung-acak-A | 175 s (55 %) | replan B | 98 (86) | 24/24 | 5/5 | 0 | 0.85 | 0 | 260.9 s | 76% | ya |
| gedung-acak-A | 223 s (70 %) | replan B | 97 (89) | 24/24 | 5/5 | 0 | 0.82 | 0 | 281.0 s | 74% | ya |
| gedung-acak-A | 223 s | replan tiruan A | 97 | 24/24 | 5/5 | 0 | 0.82 | 0 | 325.3 s | 70% | ya |
| gedung-acak-A | 271 s (85 %) | replan B | 97 (97) | 24/24 | 5/5 | 0 | 0.82 | 0 | 281.4 s | 74% | ya |
| gedung-acak-B | – | penuh | 100 | 24/24 | 5/5 | 0 | 0.99 | 0 | 200.5 s | 84% | ya |
| gedung-acak-B | 40 s (20 %) | replan B | 99 (50) | 24/24 | 5/5 | 0 | 0.96 | 0 | 202.5 s | 84% | ya |
| gedung-acak-B | 80 s (40 %) | replan B | 99 (64) | 24/24 | 5/5 | 0 | 0.96 | 0 | 206.4 s | 83% | ya |
| gedung-acak-B | 80 s (40 %) | replan B, deteksi ragu (2 tembakan dekat) | 99 (64) | 24/24 | 5/5 | 0 | 0.97 | 0 | 224.1 s | 81% | ya |
| gedung-acak-B | 110 s (55 %) | replan B | 99 (88) | 24/24 | 5/5 | 0 | 0.97 | 0 | 204.9 s | 83% | ya |
| gedung-acak-B | 140 s (70 %) | replan B | 99 (92) | 24/24 | 5/5 | 0 | 0.96 | 0 | 204.8 s | 83% | ya |
| gedung-acak-B | 170 s (85 %) | replan B | 99 (97) | 24/24 | 5/5 | 0 | 0.97 | 0 | 208.5 s | 83% | ya |
| jembatan-A | – | penuh | 87 | 14/14 | 6/6 | 0 | 0.17 | 0 | 260.2 s | 72% | ya |
| jembatan-A | 52 s (20 %) | replan B | 96 (9) | 14/14 | 6/6 | 0 | 0.74 | 0 | 232.7 s | 76% | ya |
| jembatan-A | 104 s (40 %) | replan B | 92 (32) | 14/14 | 6/6 | 0 | 0.50 | 0 | 232.4 s | 76% | ya |
| jembatan-A | 104 s | replan tiruan A | 87 | 14/14 | 6/6 | 0 | 0.15 | 0 | 314.0 s | 63% | ya |
| jembatan-A | 104 s (40 %) | replan B, deteksi ragu (1 tembakan dekat) | 93 (32) | 14/14 | 6/6 | 0 | 0.53 | 0 | 245.6 s | 75% | ya |
| jembatan-A | 143 s (55 %) | replan B | 91 (46) | 14/14 | 6/6 | 0 | 0.40 | 0 | 217.7 s | 77% | ya |
| jembatan-A | 182 s (70 %) | replan B | 89 (66) | 14/14 | 6/6 | 0 | 0.28 | 0 | 237.1 s | 75% | ya |
| jembatan-A | 182 s | replan tiruan A | 87 | 14/14 | 6/6 | 0 | 0.15 | 0 | 311.0 s | 63% | ya |
| jembatan-A | 221 s (85 %) | replan B | 87 (87) | 14/14 | 6/6 | 0 | 0.17 | 0 | 239.9 s | 74% | ya |
| jembatan-B | – | penuh | 99 | 14/14 | 6/6 | 0 | 0.95 | 0 | 209.2 s | 78% | ya |
| jembatan-B | 42 s (20 %) | replan B | 99 (18) | 14/14 | 6/6 | 0 | 0.92 | 0 | 215.3 s | 77% | ya |
| jembatan-B | 84 s (40 %) | replan B | 99 (47) | 14/14 | 6/6 | 0 | 0.92 | 0 | 215.1 s | 77% | ya |
| jembatan-B | 84 s (40 %) | replan B, deteksi ragu (2 tembakan dekat) | 99 (47) | 14/14 | 6/6 | 0 | 0.93 | 0 | 234.2 s | 76% | ya |
| jembatan-B | 115 s (55 %) | replan B | 99 (69) | 14/14 | 6/6 | 0 | 0.92 | 0 | 215.5 s | 77% | ya |
| jembatan-B | 146 s (70 %) | replan B | 99 (76) | 14/14 | 6/6 | 0 | 0.93 | 0 | 217.8 s | 77% | ya |
| jembatan-B | 178 s (85 %) | replan B | 99 (99) | 14/14 | 6/6 | 0 | 0.92 | 0 | 207.2 s | 78% | ya |
| jembatan-acak-A | – | penuh | 94 | 10/10 | 7/7 | 0 | 0.61 | 0 | 158.9 s | 84% | ya |
| jembatan-acak-A | 32 s (20 %) | replan B | 97 (44) | 10/10 | 7/7 | 0 | 0.81 | 0 | 125.9 s | 89% | ya |
| jembatan-acak-A | 64 s (40 %) | replan B | 97 (67) | 10/10 | 7/7 | 0 | 0.78 | 0 | 128.2 s | 88% | ya |
| jembatan-acak-A | 64 s | replan tiruan A | 94 | 10/10 | 7/7 | 0 | 0.61 | 0 | 158.7 s | 84% | ya |
| jembatan-acak-A | 64 s (40 %) | replan B, deteksi ragu (4 tembakan dekat) | 97 (67) | 10/10 | 7/7 | 0 | 0.83 | 0 | 169.1 s | 85% | ya |
| jembatan-acak-A | 87 s (55 %) | replan B | 96 (73) | 10/10 | 7/7 | 0 | 0.71 | 0 | 133.1 s | 87% | ya |
| jembatan-acak-A | 111 s (70 %) | replan B | 95 (92) | 10/10 | 7/7 | 0 | 0.67 | 0 | 141.3 s | 86% | ya |
| jembatan-acak-A | 111 s | replan tiruan A | 94 | 10/10 | 7/7 | 0 | 0.61 | 0 | 158.9 s | 84% | ya |
| jembatan-acak-A | 135 s (85 %) | replan B | 94 (94) | 10/10 | 7/7 | 0 | 0.63 | 0 | 150.9 s | 85% | ya |
| jembatan-acak-B | – | penuh | 99 | 10/10 | 7/7 | 0 | 0.97 | 0 | 115.2 s | 90% | ya |
| jembatan-acak-B | 23 s (20 %) | replan B | 99 (33) | 10/10 | 7/7 | 0 | 0.92 | 0 | 124.8 s | 90% | ya |
| jembatan-acak-B | 46 s (40 %) | replan B | 99 (56) | 10/10 | 7/7 | 0 | 0.93 | 0 | 120.2 s | 90% | ya |
| jembatan-acak-B | 46 s (40 %) | replan B, deteksi ragu (3 tembakan dekat) | 99 (56) | 10/10 | 7/7 | 0 | 0.95 | 0 | 153.6 s | 87% | ya |
| jembatan-acak-B | 63 s (55 %) | replan B | 99 (65) | 10/10 | 7/7 | 0 | 0.94 | 0 | 124.7 s | 90% | ya |
| jembatan-acak-B | 81 s (70 %) | replan B | 99 (78) | 10/10 | 7/7 | 0 | 0.93 | 0 | 121.2 s | 90% | ya |
| jembatan-acak-B | 98 s (85 %) | replan B | 99 (90) | 10/10 | 7/7 | 0 | 0.93 | 0 | 124.1 s | 90% | ya |

Replan B lulus: 48/48.
