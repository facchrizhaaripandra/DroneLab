# R10 tahap 2: replan dari keadaan nyata (`params.progress`)

`/plan` (M3) bisa menerima peta dosis yang SUDAH jatuh di lahan. Planner lalu menyusun lajur
tambalan khusus untuk sel target yang dosisnya masih di bawah batas bawah
(`coverage/patch.py`).

```json
"params": { "wind": {"speed": 3, "dir": 90},
            "progress": { "part_done": 2, "elapsed_s": 410.5, "battery": 35,
                          "dose_grid": {"cell": 2, "origin": [52, -112], "cols": 30, "rows": 14,
                                        "values": [ ... liter per sel, i * rows + j ... ]} } }
```

## Cara kerja

1. **Cari sel yang kurang.** Sel kurang = sel target (bukan noSpray) dengan dosis < `dose.lo × cell²`.
   Sel yang kelebihan dosis tidak bisa diperbaiki, karena cairan tidak bisa diambil lagi.
2. **Susun lajur.** Lajur memakai sudut sumbu angin bila angin ≥ 2 m/s (alasannya sama dengan R10-1,
   lihat `docs/angin.md`); bila tidak, dipilih 0° atau 90°. Sel kurang dikelompokkan menjadi pita
   tegak lurus lajur, lalu satu lajur di tengah tiap pita, hanya sepanjang sel yang kurang. Lajur
   ini diterbangkan oleh mesin sapuan yang sama: geser angin, potong zona dan rintangan,
   ancang-ancang, isi ulang.
3. **Pilih kandidat.** Kandidat tinggi 3–6 m (3 m: lingkaran semprot 1,9 m < 2 m, jadi sel di
   samping zona noSpray masih bisa disemprot) × kecepatan 100/75 %. Yang dipilih adalah kandidat
   dengan perkiraan cakupan akhir tertinggi (model B dengan dosis awal), lalu jalur terpendek.
4. **Batasi panjang skrip.** Setiap sortie ≤ 60 pernyataan; bila lebih, lajur dibagi ke beberapa
   sortie (satu sortie tidak bisa dipecah ke dua skrip).
5. **Hanya kirim bila skor naik.** Tambalan hanya dikirim bila perkiraan selisih skor run M3
   positif (`score_gain`: 40 × Δcakupan + 20 × Δ(efisiensi × cakupan), dengan efisiensi
   seperti `src/scoring.js` sejak 26707f2: faktor waktu penuh sampai 360 s dan nol di 660 s,
   faktor baterai 1 − 0,25 × jumlah ganti baterai). Waktu tambalan termasuk jeda di H; baterai
   < 60 % diganti dulu sebelum tambalan lepas landas (+25 s, +1 ganti). `elapsed_s`, `battery`
   dan `battery_swaps` (ganti baterai sejauh ini, bawaan 0) opsional, tetapi tanpa itu
   perkiraannya kasar. Tambalan juga tidak dikirim bila baterai diperkirakan turun di bawah 5 %
   di tengah sortie. Bila tambalan tidak sebanding, jawaban berisi `scripts: []` beserta
   alasannya di `warnings`.

## Hasil resmi (`experiments/replan_loop.py`, replay headless)

Petak 01, 10, 14, 17 dan lahan tetap. Tiga cara terbang:

- **sekali**: hanya rencana awal;
- **akhir**: semua bagian, lalu satu permintaan replan;
- **antar**: replan sesudah setiap bagian; tambalan menggantikan sisa antrean.

Rencana awal **tanpa** `params.wind` (keadaan simulator sekarang), replan dengan angin;
angin 1,5 / 3 / 4,5 m/s × arah 90° dan 225°, 30 run per cara
(`results/angin/replan_tanpa_angin_awal.md`):

| Cara | Cakupan resmi | Skor run | Waktu | noSpray | Tabrakan |
|---|---|---|---|---|---|
| sekali | 79,6 % (terendah 55,2) | 70,5 | 370 s | 191 L | 0 |
| akhir | 85,1 % (terendah 55,2) | 74,0 | 480 s | 191 L | 0 |
| antar | 88,2 % (terendah 65,8) | 75,1 | 553 s | 153 L | 0 |

Rencana awal **dengan** `params.wind`, angin 4,5 m/s × 90°/225°, 10 run per cara
(`results/angin/replan.md`):

| Cara | Cakupan resmi | Skor run |
|---|---|---|
| sekali | 93,9 % | 83,0 |
| akhir | 94,0 % | 83,0 |
| antar | 88,9 % | 75,8 |

## Kesimpulan

- **Cara yang disarankan: "akhir".** Minta `/plan` dengan `params.progress` sekali sesudah
  bagian terakhir. Cara ini tidak pernah menurunkan skor (pada rencana yang sudah tahu angin,
  tambalan hampir tidak pernah dikirim). Pada rencana yang belum tahu angin, cara ini menaikkan
  skor run rata-rata +3,5 poin.
- **"antar" hanya untuk rencana awal yang dibuat tanpa angin.** Pada rencana yang sudah bagus,
  "antar" merugikan: sesudah bagian pertama, sebagian besar petak memang belum disemprot, dan
  lajur tambalan (pendek-pendek) di lapangan meleset lebih jauh daripada perkiraan model (petak 10,
  225°: perkiraan ≈ 99 %, resmi 79 %). Planner tidak bisa membedakan "belum disemprot" dari
  "meleset" tanpa tahu sisa rencana.
- Sisa yang tidak bisa diperbaiki tambalan: sel yang kelebihan dosis, dan sel di hilir rumah
  (lahan tetap: drone harus terbang di atas rumah, dan di ketinggian aman semprotnya tumpah ke
  zona noSpray).
- Paritas model tambalan masih lebih lemah daripada sapuan biasa. Karena itu keputusan "kirim
  atau tidak" memakai perkiraan model, yang cenderung optimistis untuk lajur pendek.

Angka di atas angka replay headless B, bukan skor dari simulator di browser. Simulator belum
mengirim `params.progress` (permintaan ke Peran A: `docs/permintaan_ke_A_r10.md`).

## Replan M4: rute dari posisi drone (kontrak v0.3 bagian 2, 2026-12-15)

Tombol **Rencanakan ulang** di M4 mengirim `params.progress` berisi:
- `pos`: posisi drone;
- `carrying` dan `parcel_index`: paket yang sedang dibawa atau paket berikutnya;
- `parcels_done`, `leg` (kaki yang sedang berjalan dan sisa waktunya), dan `battery`.

`/plan m4_delivery` menjawab rute dari `pos` dengan `meta.method: "replan"`
(`integration/contract.py::delivery_replan`, `routing/model.py::build_replan`):

- **Paket.** Hanya paket mulai `parcel_index`, dengan urutan tetap seperti aturan simulator. Bila
  `carrying`, paket itu langsung diantar. Bila `parcels_done` tidak sama dengan paket sebelum
  `parcel_index`, planner memakai `parcel_index` dan menambahkan peringatan.
- **Kaki pertama.** `takeoff(c)` di tempat. Saat drone terbang, perintah ini hanya mengubah
  tinggi, jadi skrip yang sama juga berlaku bila drone sedang di darat. `c` = tinggi jelajah,
  tetapi tidak lebih rendah dari tinggi drone saat ini, sehingga drone tidak turun lalu naik lagi.
  Lalu drone terbang ke titik berikutnya lewat sudut zona noFly. Graf visibilitas planner
  disambung ke titik mulai sembarang (`path_from`); zona yang memuat titik mulai diabaikan.
  Rintangan 3D ditangani pasca-proses yang sama dengan rute penuh (lompatan naik, seberang, turun).
- **Dipotong di kolom titik layanan.** Bila drone sedang turun atau naik di titik ambil/antar
  berikutnya (≤ 2 m mendatar), ia langsung bergerak tegak ke tinggi layanan, tanpa naik ke
  jelajah dulu. Tanpa aturan ini, tiga potongan rute B kehilangan 10–15 s.
- **Sesudah kaki pertama.** Sama dengan rute penuh, lalu pulang ke H dan mendarat.
- **Baterai.** Model `core/metrics.simulate` sekarang menerima titik mulai (`start_pos`), muatan
  yang sedang dibawa (`start_payload_kg`), dan `battery_start` dari `progress.battery`, dengan
  model beban 0.2.3. Misi M4 selesai di drop terakhir (`src/missions.js`). Karena itu, bila baterai
  diperkirakan turun di bawah cadangan 5 % sebelum drop terakhir, jawabannya rute pulang ke H saja
  dengan alasan di `warnings`. Ini cara B membaca "tidak cukup sampai H" di kontrak, dan perlu
  dikonfirmasi ke A.
- **Peringatan lain:**
  - kaki yang sedang berjalan diperkirakan melewati `leg.left_s`;
  - `planner: "rl"` dijawab planner klasik, karena urutan paket tetap sehingga tidak ada pilihan
    untuk RL;
  - semua paket sudah diantar, sehingga jawabannya rute pulang.

### Hasil simulator (`experiments/m4_replan_compare.py`, `experiments/results/m4/m4_replan.md`)

Dua dunia kasus acuan A (kota dan acak, tiga paket seed 7). Rute awalnya rute penuh tiruan A dan
rute penuh B, masing-masing dipotong di 20, 40, 55, 70, dan 85 % waktunya. Prosesnya:
1. `progress` diambil dari simulator saat dipotong;
2. progress itu dikirim ke `/plan`;
3. skrip B diterbangkan dari detik potong di run yang sama (`replay_parts.mjs --cut --after`).

Hasilnya, **20/20 replan selesai (3/3 paket) tanpa tabrakan**:
- **Dari rute B sendiri:** skor sama dengan run penuh (98 acak, 93 kota). Waktu selisih ≤ 2,6 s.
- **Dari rute tiruan A:** skor 89–95, sedangkan run penuh A dan lanjutan tiruan A mendapat skor
  88–89. Replan B mengganti jelajah 50 m rute A dengan jelajah B yang lebih rendah dan memutari
  rintangan, jadi sisa rute lebih cepat dan kaki yang terlambat berkurang.

Tes: `tests/test_replan_m4.py` (11 tes) memakai dunia kota tiga paket dari kasus acuan A.
