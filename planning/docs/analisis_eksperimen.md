# Analisis Eksperimen (Tahap 6)

Semua angka berasal dari `experiments/results/` (tabel lengkap: `tabel_coverage.md`, `tabel_routing.md`; grafik di `plots/grafik_*.png`) dan dihitung dari model sendiri, belum dicocokkan dengan simulator.

## 1. Rancangan eksperimen
| Aspek | Coverage (penyiraman/pupuk) | Routing (pengiriman) |
|---|---|---|
| Ukuran | lahan kecil 30×28, sedang 60×50, besar 100×60 m | 10, 30, 60 node |
| Ulangan | 5 seed | 5 seed |
| Pembeda antar seed | posisi lahan: jarak dari depot 30–60 m, geser samping ±20 m **[ASUMSI Tahap 6]** | titik ambil/antar acak (asumsi 24) |
| Baseline | lawnmower, sudut 0°, ketinggian 4 m | Nearest Neighbor |
| Usulan | boustrophedon + pencarian sudut × ketinggian | Clarke-Wright + 2-opt + Or-opt |
| Ablasi | sudut saja; ketinggian saja | NN + 2-opt/Or-opt; Clarke-Wright saja |
| Pembanding gap | – | Simulated Annealing 20 s (bukan OR-Tools) |
| Kasus | sawah polos (tanpa rumah), kecepatan tetap 4 m/s | satu drone, satu paket per terbang, satu zona noFly |

Catatan: pada sawah polos tanpa unsur acak, 3 seed memberi hasil identik (`coverage_results.csv`). Karena itu seed diberi variasi posisi lahan. Variasi ini hanya mengubah jarak transit dari/ke lahan, bukan bentuk pekerjaan penyemprotannya, jadi simpangan baku coverage kecil dan **tidak mewakili ketidakpastian dunia nyata**.

## 2. Hasil coverage (rata-rata 5 seed)
| Ukuran | Energi baseline → usulan | Hemat | Belokan | Refill | Dosis benar |
|---|---|---|---|---|---|
| kecil | 26,5 → 14,6 % | 44,8 % | 27 → 13 | 3 → 1 | 97,1 → 100 % |
| sedang | 99,3 → 57,0 % | 42,6 % | 68 → 36 | 12 → 6 | 85,1 → 100 % |
| besar | 219,1 → 127,5 % | 41,8 % | 109 → 76 | 24 → 13 | 96,9 → 99,4 % |

Usulan lebih hemat energi pada 5 dari 5 seed di tiap ukuran. Jarak turun dengan persentase yang sama dengan energi (kecepatan tetap). Pada lahan besar coverage usulan 99,4 % (baseline 100 %): usulan melewati ambang 98 % yang kita tetapkan, tetapi tidak sempurna.

**Sumber penghematan (ablasi).**
- *Ketinggian saja* sudah memberi hampir seluruh penghematan: 44,8 / 42,6 / 38,7 %.
- *Sudut saja* hampir tidak berguna: 0,0 / 3,1 / 2,6 %.
- Kombinasi sudut + ketinggian hanya menambah pada lahan besar (5,1 % di atas ketinggian saja); pada lahan kecil dan sedang tidak ada tambahan.
- Jadi untuk lahan persegi panjang sejajar sumbu, "optimasi sudut sapuan" dari panduan hampir tidak berperan: hanya sudut 0° dan 90° yang relevan. Sudut baru bermakna untuk lahan miring atau tidak beraturan.

**Mengapa ketinggian menghemat.** Lebar semprot = clamp(0,8·y, 2, 7) m dan dosis = flow/(lebar × kecepatan). Pada y = 4 m dosis nominal 0,78 L/m²; pada y = 7 m (ketinggian terpilih) 0,45 L/m². Terbang lebih tinggi berarti lajur lebih sedikit **dan** cairan per luas lebih sedikit, sehingga tangki 200 L lebih jarang habis (refill turun hampir setengah) dan drone lebih jarang pulang ke H. Penghematan ini bergantung pada dua hal yang belum terverifikasi: satuan dan rentang dosis benar 0,4–1,2 (asumsi), dan ketinggian dibatasi 7 m oleh margin dosis 10 % (butir 16 asumsi). Bila simulator menilai dosis berbeda, angka ini berubah.

**Tambahan: dengan 2 rumah (zona no_spray) per lahan** (aturan zona masih konservatif, butir 8 dan 14 asumsi):
- sedang: usulan hemat 31,1 % (65,2 vs 94,7 %), dosis benar 97,7 vs 84,4 %;
- besar: usulan hemat 41,9 %, tetapi coverage 98,3 vs 99,0 %;
- kecil: usulan **lebih boros** 25,6 % (27,6 vs 22,0 %) karena memilih rencana dengan coverage lebih tinggi (96,2 vs 90,4 %); keduanya masih di bawah 98 %.

Jadi keunggulan usulan tidak mutlak: pada lahan kecil berumah, aturan pemilihan (coverage dulu, baru energi) menukar energi dengan coverage.

## 3. Hasil routing (rata-rata 5 seed)
| Ukuran | Jarak NN (baseline) | Jarak usulan | Hemat jarak | Gap NN | Gap usulan | Runtime usulan |
|---|---|---|---|---|---|---|
| 10 node | 1952 m | 1924 m | 1,52 % | 1,66 % | 0,10 % | < 0,01 s |
| 30 node | 5789 m | 5662 m | 2,19 % | 2,28 % | 0,03 % | 0,14 s |
| 60 node | 11384 m | 11209 m | 1,54 % | 1,65 % | 0,08 % | 1,20 s |

Usulan lebih pendek dari baseline pada 5 dari 5 seed di semua ukuran; energi turun 1,2 / 1,7 / 1,2 %. Semua rencana layak (tanpa pelanggaran baterai, noFly, atau paket tak terantar). Jumlah sortie sama untuk semua metode (1 / 3 / 5,8): jumlah isi ulang ditentukan oleh batas baterai, bukan oleh urutan.

**Ablasi.** Clarke-Wright saja hanya 0,9 / 1,1 / 0,3 % lebih baik dari Nearest Neighbor. Nearest Neighbor + 2-opt/Or-opt hasilnya hampir sama dengan Clarke-Wright + 2-opt/Or-opt (selisih −1,6 / +6,7 / +1,0 m dari rata-rata). Jadi **perbaikan lokal yang berperan, bukan penggabungan Clarke-Wright**. Pada masalah ini Clarke-Wright adalah penyesuaian (kendalanya baterai, bukan kapasitas muatan) dan keunggulan di atas Nearest Neighbor kecil.

**Mengapa selisih kecil (± 2 %).** Jarak didominasi bolak-balik ke titik antar yang jauh (sekitar 20–160 m dari H), sedangkan titik ambil dekat H. Urutan hanya mengubah sebagian kecil panjang rute. Gap usulan terhadap pembanding SA di bawah 0,2 %, jadi hasilnya mendekati terbaik yang ditemukan SA; ini bukan bukti optimal.

## 3a. Pembanding OR-Tools (2026-12-12)

`python experiments/run_routing.py --ortools` (ortools 9.15, batas waktu 20 s untuk OR-Tools,
Simulated Annealing, dan perbaikan lokal; 3 seed; hasil `experiments/results/routing_results_ortools.csv`).
Jarak dihitung ulang dengan model biaya yang sama (`RoutingInstance.cost`); gap terhadap SA 20 s.
Instans dibangun ulang oleh pembangkit sekarang, jadi jaraknya tidak sama dengan tabel bagian 3
(5 seed, dibuat lebih awal); bandingkan antar metode di tabel ini saja.

| Ukuran | Nearest Neighbor | Clarke-Wright | Usulan (CW + 2-opt + Or-opt) | OR-Tools 20 s |
|---|---|---|---|---|
| 10 node | 2839,7 m (gap 1,73 %) | 2833,9 m (1,47 %) | 2801,5 m (0,34 %), 0,01 s | 2800,6 m (0,29 %) |
| 30 node | 8030,7 m (1,80 %) | 7974,4 m (1,09 %) | **7903,9 m (0,20 %)**, 0,20 s | 7907,4 m (0,25 %) |
| 60 node | 15824,8 m (1,64 %) | 15762,2 m (1,24 %) | **15602,1 m (0,21 %)**, 3,3 s | 15623,1 m (0,34 %) |

Semua solusi layak (0 pelanggaran, sortie sama). Usulan setara dengan OR-Tools (selisih ≤ 0,13 %):
OR-Tools sedikit lebih pendek pada 10 node (0,9 m), usulan sedikit lebih pendek pada 30 dan 60 node,
dengan waktu hitung jauh lebih kecil (0,01–3,3 s vs 20 s). Per seed: OR-Tools lebih pendek pada 3 dari 9
instans (10 node seed 1 dan 2, 30 node seed 2; selisih 6–35 m), usulan lebih pendek pada 6. Model OR-Tools di sini: satu sortie =
satu kendaraan, dimensi energi baterai (asumsi butir 38); bukan bukti optimal.

## 4. Kapan usulan unggul
- **Coverage:** unggul besar ketika ketinggian bisa dinaikkan tanpa melanggar dosis dan tangki sering habis (lahan sedang–besar); sebagai contoh refill turun dari 24 ke 13 pada lahan besar. Unggul kecil bila hanya sudut yang berubah (lahan persegi panjang).
- **Routing:** unggul konsisten tetapi tipis; makin banyak node dan makin berat batas baterai, makin besar peluang perbaikan lokal. Biayanya waktu hitung: 1,2 s untuk 60 node versus 0,01 s untuk baseline.

## 5. Keterbatasan
1. Semua angka dari model sendiri (drain, dosis, tangki, pengisian ulang instan di H); belum diuji di simulator (lihat butir 29 dan 33 asumsi).
2. Pembanding routing bukan OR-Tools (tidak terpasang); gap adalah gap terhadap Simulated Annealing buatan sendiri.
3. Variasi seed pada coverage hanya posisi lahan (asumsi Tahap 6 yang perlu disetujui); instans routing acak buatan sendiri dengan rentang koordinat yang meniru contoh konfigurasi.
4. Simulator hanya punya satu paket per misi; VRP banyak node tidak punya skenario nyata di simulator saat ini, hanya di format misi perencana.
5. Dekomposisi sel, jendela waktu (VRPTW), dan pemeriksaan baterai di tengah sortie penyemprotan belum dikerjakan.
6. Aturan zona no_spray masih konservatif dan noFly tidak dihindari pada skenario spray.
7. Batas 60 pernyataan per skrip membuat lahan besar harus dipecah menjadi beberapa skrip (butir 28 asumsi).
