# Tabel routing (10/30/60 node, 5 seed)

Nilai = rata-rata ± simpangan baku sampel. Gap = (jarak - jarak pembanding)/jarak pembanding; pembanding = solusi terbaik yang ditemukan (Simulated Annealing 20 s dari solusi Clarke-Wright; bukan OR-Tools). Gap negatif = metode menemukan rute lebih pendek daripada pembanding.

Pembanding per ukuran: besar: SA, kecil: SA, sedang: SA

| Ukuran | Metode | Jarak (m) | Gap terhadap pembanding (%) | Sortie | Energi (%) | Runtime (s) | Layak |
|---|---|---|---|---|---|---|---|
| kecil | Baseline (Nearest Neighbor) | 1952 ± 137 | 1.66 ± 1.28 | 1.0 ± 0.0 | 81.9 ± 5.8 | 0.00 ± 0.00 | 5/5 |
| kecil | Usulan (CW + 2-opt/Or-opt) | 1924 ± 153 | 0.10 ± 0.22 | 1.0 ± 0.0 | 81.0 ± 6.4 | 0.00 ± 0.00 | 5/5 |
| kecil | Clarke-Wright saja | 1935 ± 152 | 0.67 ± 0.45 | 1.0 ± 0.0 | 81.3 ± 6.3 | 0.00 ± 0.00 | 5/5 |
| kecil | Ablasi: NN + 2-opt/Or-opt | 1922 ± 153 | 0.01 ± 0.03 | 1.0 ± 0.0 | 80.9 ± 6.4 | 0.00 ± 0.00 | 5/5 |
| sedang | Baseline (Nearest Neighbor) | 5789 ± 87 | 2.28 ± 0.47 | 3.0 ± 0.0 | 242.8 ± 3.3 | 0.00 ± 0.00 | 5/5 |
| sedang | Usulan (CW + 2-opt/Or-opt) | 5662 ± 100 | 0.03 ± 0.06 | 3.0 ± 0.0 | 238.7 ± 3.8 | 0.14 ± 0.05 | 5/5 |
| sedang | Clarke-Wright saja | 5728 ± 106 | 1.19 ± 0.25 | 3.0 ± 0.0 | 240.8 ± 4.0 | 0.00 ± 0.00 | 5/5 |
| sedang | Ablasi: NN + 2-opt/Or-opt | 5669 ± 106 | 0.15 ± 0.21 | 3.0 ± 0.0 | 238.9 ± 4.0 | 0.12 ± 0.02 | 5/5 |
| besar | Baseline (Nearest Neighbor) | 11384 ± 307 | 1.65 ± 0.53 | 5.8 ± 0.4 | 478.5 ± 13.5 | 0.01 ± 0.00 | 5/5 |
| besar | Usulan (CW + 2-opt/Or-opt) | 11209 ± 325 | 0.08 ± 0.10 | 5.8 ± 0.4 | 472.8 ± 14.1 | 1.20 ± 0.27 | 5/5 |
| besar | Clarke-Wright saja | 11353 ± 350 | 1.36 ± 0.33 | 5.8 ± 0.4 | 477.5 ± 14.9 | 0.02 ± 0.00 | 5/5 |
| besar | Ablasi: NN + 2-opt/Or-opt | 11210 ± 326 | 0.09 ± 0.04 | 5.8 ± 0.4 | 472.9 ± 14.1 | 1.24 ± 0.10 | 5/5 |

## Penghematan jarak usulan terhadap baseline (per seed)

| Ukuran | Jarak | Seed dengan jarak lebih pendek |
|---|---|---|
| kecil | 1.52 ± 1.32 % | 5/5 |
| sedang | 2.19 ± 0.45 % | 5/5 |
| besar | 1.54 ± 0.52 % | 5/5 |
