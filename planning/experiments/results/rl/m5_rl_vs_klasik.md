# M5: planner RL vs klasik, skor resmi simulator headless (Tahap 6)

Dibuat `python experiments/rl_m5_compare.py`. Dunia: 4 varian tersimpan dan dunia acak simulator seed 1000-1009 (gedung, jembatan), tidak dipakai latih. RL dipakai hanya bila biaya graf urutannya lebih rendah dari urutan klasik; selain itu rencana RL = rencana klasik. Rencana yang berbeda diterbangkan runner headless (detektor oracle).

| Dunia | Dipakai | Biaya graf RL / klasik | Skor RL / klasik | Waktu RL / klasik | Jarak aman RL / klasik | Panel, cacat, tanda salah, tabrakan RL |
|---|---|---|---|---|---|---|
| gedung | klasik (pengaman) | 185.1 / 164.3 | 99 / 99 | 217.9 / 217.9 s | 0.95 / 0.95 | 24/24, 7/7, 0, 0 |
| gedung-acak | klasik (pengaman) | 115.8 / 111.2 | 100 / 100 | 200.5 / 200.5 s | 0.99 / 0.99 | 24/24, 5/5, 0, 0 |
| jembatan | klasik (pengaman) | 229.8 / 226.1 | 99 / 99 | 209.2 / 209.2 s | 0.95 / 0.95 | 14/14, 6/6, 0, 0 |
| jembatan-acak | klasik (pengaman) | 90.6 / 87.4 | 99 / 99 | 115.2 / 115.2 s | 0.97 / 0.97 | 10/10, 7/7, 0, 0 |
| gedung-1000 | klasik (pengaman) | 113.9 / 113.6 | 100 / 100 | 197.8 / 197.8 s | 0.99 / 0.99 | 24/24, 7/7, 0, 0 |
| gedung-1001 | klasik (pengaman) | 113.1 / 109.1 | 100 / 100 | 201.2 / 201.2 s | 0.99 / 0.99 | 24/24, 6/6, 0, 0 |
| gedung-1002 | klasik (pengaman) | 120.2 / 113.5 | 100 / 100 | 200.7 / 200.7 s | 0.99 / 0.99 | 24/24, 5/5, 0, 0 |
| gedung-1003 | klasik (pengaman) | 116.3 / 112.3 | 100 / 100 | 206.0 / 206.0 s | 0.99 / 0.99 | 24/24, 6/6, 0, 0 |
| gedung-1004 | klasik (pengaman) | 114.5 / 110.4 | 99 / 99 | 203.6 / 203.6 s | 0.99 / 0.99 | 24/24, 7/7, 0, 0 |
| gedung-1005 | klasik (pengaman) | 114.5 / 111.0 | 99 / 99 | 207.2 / 207.2 s | 0.99 / 0.99 | 24/24, 7/7, 0, 0 |
| gedung-1006 | klasik (pengaman) | 115.7 / 112.0 | 100 / 100 | 207.4 / 207.4 s | 0.99 / 0.99 | 24/24, 6/6, 0, 0 |
| gedung-1007 | klasik (pengaman) | 114.8 / 110.7 | 100 / 100 | 206.0 / 206.0 s | 0.99 / 0.99 | 24/24, 6/6, 0, 0 |
| gedung-1008 | klasik (pengaman) | 117.7 / 113.2 | 100 / 100 | 202.4 / 202.4 s | 0.98 / 0.98 | 24/24, 7/7, 0, 0 |
| gedung-1009 | klasik (pengaman) | 111.8 / 107.7 | 100 / 100 | 204.1 / 204.1 s | 0.99 / 0.99 | 24/24, 6/6, 0, 0 |
| jembatan-1000 | klasik (pengaman) | 98.8 / 92.7 | 100 / 100 | 111.6 / 111.6 s | 0.97 / 0.97 | 10/10, 6/6, 0, 0 |
| jembatan-1001 | klasik (pengaman) | 90.0 / 90.0 | 99 / 99 | 116.5 / 116.5 s | 0.97 / 0.97 | 10/10, 7/7, 0, 0 |
| jembatan-1002 | klasik (pengaman) | 91.7 / 89.1 | 100 / 100 | 115.4 / 115.4 s | 0.97 / 0.97 | 10/10, 6/6, 0, 0 |
| jembatan-1003 | klasik (pengaman) | 95.7 / 92.5 | 100 / 100 | 120.1 / 120.1 s | 0.97 / 0.97 | 10/10, 5/5, 0, 0 |
| jembatan-1004 | klasik (pengaman) | 92.2 / 89.0 | 99 / 99 | 115.9 / 115.9 s | 0.97 / 0.97 | 10/10, 7/7, 0, 0 |
| jembatan-1005 | klasik (pengaman) | 95.2 / 92.7 | 99 / 99 | 112.6 / 112.6 s | 0.97 / 0.97 | 10/10, 6/6, 0, 0 |
| jembatan-1006 | klasik (pengaman) | 92.4 / 92.4 | 99 / 99 | 111.2 / 111.2 s | 0.97 / 0.97 | 10/10, 5/5, 0, 0 |
| jembatan-1007 | klasik (pengaman) | 90.8 / 90.8 | 99 / 99 | 103.3 / 103.3 s | 0.97 / 0.97 | 10/10, 7/7, 0, 0 |
| jembatan-1008 | klasik (pengaman) | 91.3 / 88.1 | 100 / 100 | 114.5 / 114.5 s | 0.97 / 0.97 | 10/10, 7/7, 0, 0 |
| jembatan-1009 | klasik (pengaman) | 92.0 / 92.0 | 99 / 99 | 110.5 / 110.5 s | 0.97 / 0.97 | 10/10, 5/5, 0, 0 |

RL dipakai di 0/24 dunia; skor lebih tinggi 0, lebih rendah 0. Rata-rata skor semua dunia: RL 99.5, klasik 99.5.
