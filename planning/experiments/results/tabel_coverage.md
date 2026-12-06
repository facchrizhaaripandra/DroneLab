# Tabel coverage (sawah polos, posisi lahan divariasikan, 5 seed)

Nilai = rata-rata ± simpangan baku sampel. Energi = total % baterai terpakai (bisa > 100 karena ada isi ulang).

| Ukuran | Metode | Coverage (%) | Dosis benar (%) | Jarak (m) | Energi (%) | Belokan | Refill | Layak |
|---|---|---|---|---|---|---|---|---|
| kecil | Baseline (lawnmower) | 100.0 ± 0.0 | 97.1 ± 0.0 | 817 ± 25 | 26.5 ± 0.8 | 27 ± 0 | 3.0 ± 0.0 | 5/5 |
| kecil | Usulan (boustrophedon) | 100.0 ± 0.0 | 100.0 ± 0.0 | 451 ± 12 | 14.6 ± 0.4 | 13 ± 0 | 1.0 ± 0.0 | 5/5 |
| kecil | Ablasi: sudut saja | 100.0 ± 0.0 | 97.1 ± 0.0 | 817 ± 25 | 26.5 ± 0.8 | 27 ± 0 | 3.0 ± 0.0 | 5/5 |
| kecil | Ablasi: ketinggian saja | 100.0 ± 0.0 | 100.0 ± 0.0 | 451 ± 12 | 14.6 ± 0.4 | 13 ± 0 | 1.0 ± 0.0 | 5/5 |
| sedang | Baseline (lawnmower) | 100.0 ± 0.0 | 85.1 ± 0.0 | 3056 ± 175 | 99.3 ± 5.7 | 68 ± 0 | 12.0 ± 0.0 | 5/5 |
| sedang | Usulan (boustrophedon) | 100.0 ± 0.0 | 100.0 ± 0.0 | 1755 ± 93 | 57.0 ± 3.0 | 36 ± 0 | 6.0 ± 0.0 | 5/5 |
| sedang | Ablasi: sudut saja | 99.6 ± 0.4 | 97.1 ± 0.5 | 2960 ± 164 | 96.2 ± 5.3 | 73 ± 7 | 11.0 ± 0.0 | 5/5 |
| sedang | Ablasi: ketinggian saja | 100.0 ± 0.0 | 100.0 ± 0.0 | 1755 ± 93 | 57.0 ± 3.0 | 36 ± 0 | 6.0 ± 0.0 | 5/5 |
| besar | Baseline (lawnmower) | 100.0 ± 0.0 | 96.9 ± 0.0 | 6743 ± 567 | 219.1 ± 18.4 | 109 ± 1 | 24.0 ± 0.0 | 5/5 |
| besar | Usulan (boustrophedon) | 99.4 ± 0.2 | 99.4 ± 0.2 | 3924 ± 319 | 127.5 ± 10.4 | 76 ± 4 | 13.0 ± 0.0 | 5/5 |
| besar | Ablasi: sudut saja | 99.5 ± 0.1 | 96.5 ± 0.2 | 6569 ± 542 | 213.5 ± 17.6 | 112 ± 5 | 23.0 ± 0.0 | 5/5 |
| besar | Ablasi: ketinggian saja | 100.0 ± 0.0 | 100.0 ± 0.0 | 4134 ± 342 | 134.4 ± 11.1 | 63 ± 0 | 14.0 ± 0.0 | 5/5 |

## Penghematan usulan terhadap baseline (per seed, lalu dirata-rata)

| Ukuran | Energi | Jarak | Belokan | Seed dengan energi lebih kecil |
|---|---|---|---|---|
| kecil | 44.8 ± 0.2 % | 44.8 ± 0.2 % | 51.9 ± 0.0 % | 5/5 |
| sedang | 42.6 ± 0.2 % | 42.6 ± 0.2 % | 47.1 ± 0.0 % | 5/5 |
| besar | 41.8 ± 0.2 % | 41.8 ± 0.2 % | 30.6 ± 3.3 % | 5/5 |

## Tambahan: 2 rumah (zona no_spray) per lahan

Aturan zona no_spray masih konservatif (lihat docs/asumsi.md butir 8, 14).

| Ukuran | Metode | Coverage (%) | Dosis benar (%) | Jarak (m) | Energi (%) | Belokan | Refill | Layak |
|---|---|---|---|---|---|---|---|---|
| kecil | Baseline (lawnmower) | 90.4 ± 2.6 | 88.3 ± 2.8 | 677 ± 12 | 22.0 ± 0.4 | 24 ± 0 | 2.0 ± 0.0 | 5/5 |
| kecil | Usulan (boustrophedon) | 96.2 ± 0.4 | 92.9 ± 4.2 | 850 ± 110 | 27.6 ± 3.6 | 33 ± 6 | 2.6 ± 0.5 | 5/5 |
| sedang | Baseline (lawnmower) | 98.0 ± 0.7 | 84.4 ± 0.3 | 2914 ± 186 | 94.7 ± 6.1 | 64 ± 1 | 11.0 ± 0.0 | 5/5 |
| sedang | Usulan (boustrophedon) | 98.4 ± 0.2 | 97.7 ± 1.5 | 2007 ± 131 | 65.2 ± 4.2 | 46 ± 7 | 7.2 ± 0.8 | 5/5 |
| besar | Baseline (lawnmower) | 99.0 ± 0.3 | 96.0 ± 0.4 | 6538 ± 564 | 212.5 ± 18.3 | 106 ± 1 | 23.0 ± 0.0 | 5/5 |
| besar | Usulan (boustrophedon) | 98.3 ± 0.3 | 98.3 ± 0.3 | 3797 ± 310 | 123.4 ± 10.1 | 70 ± 5 | 12.4 ± 0.5 | 5/5 |
