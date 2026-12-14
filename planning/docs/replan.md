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

## Uji lewat peramban kontrak v0.3 (Tahap 7, 2026-12-15)

`npm run dev:all -- --skip ai` (gateway 8000, planner B 8001, Vite 5173), gateway tersambung (run resmi).
Angin diundi peramban; planner M5 dan uji headless B tanpa angin. Editor perintah → "Rencanakan jalur" →
Jalankan (bagian berikutnya menyusul otomatis), lalu di tengah run **Hentikan** → "Rencanakan ulang" →
Jalankan. Skor dari layar hasil (skor resmi gateway).

| Run | Misi | Rencana awal | Dipotong | Rencana ulang | Hasil resmi |
|---|---|---|---|---|---|
| r_18 | M5 gedung (peta realistis) | klasik, 316 m, perkiraan 219 s, 4 bagian | 85 s, **tanpa Hentikan** | klasik, 190 m, perkiraan 129 s, 2 bagian | **tidak sah (prosedur uji)**: 1 tabrakan, drone tersangkut, run ditinggalkan |
| r_19 | M5 gedung (peta realistis), angin 2,6 m/s | sama | Hentikan pada 79 s | klasik, 256 m, perkiraan 156 s, 3 bagian | **99 emas**: 24/24 panel, 7/7 cacat ditandai, 0 tanda salah, jarak aman 92 %; rute ulang 157 s (perkiraan 156 s) |
| – | M4 kota (peta realistis) | klasik, 1551 m, perkiraan 338 s | Hentikan pada 124 s (paket 1 sudah diantar) | klasik, 978 m, perkiraan 214 s sampai H | **94 emas**: 3/3 paket, 0,1 m dari pusat zona, 0 tabrakan, tepat waktu 6/6 kaki, baterai 46 % |
| – | M5 gedung (acak), `DRONELAB_PLANNER=rl` | pengaman menolak RL (biaya urutan RL 115,8 vs klasik 111,2), dipakai klasik 290 m, 4 bagian | – | – | peringatan tampil di editor; tidak diterbangkan |

**Kenapa r_18 gagal** (telemetri gateway `GET /api/v1/runs/r_18/telemetry`, hanya dibaca):

- "Rencanakan ulang" memuat rute ke editor **tanpa menghentikan skrip yang berjalan**. Rute ulang diminta
  pada 85 s tetapi baru dijalankan 9 s kemudian; drone sudah terbang ke titik foto berikutnya. Rute
  ulang lalu memotong dari posisi itu dan menyentuh tiang fasad (x −10,45; z −44,7) pada 103,6 s.
- Replay telemetri lewat fisika Rapier peramban memberi tabrakan yang sama (103,7 s); fisika AABB
  runner headless tidak (jarak 0,01 m di dalam radius drone 0,5 m).
- Perbaikan B: tiap rencana ulang yang drone-nya tidak mendarat di H kini membawa peringatan "Rute ulang
  dimulai dari posisi drone saat diminta. Hentikan skrip yang sedang berjalan sebelum menekan Rencanakan
  ulang, atau jalankan rute ini segera; bila drone sudah berpindah, minta rencana ulang lagi." (M4 dan M5,
  `integration/contract.py` `REPLAN_START_NOTE`, diuji di `tests/test_replan_m4.py` dan
  `tests/test_replan_m5.py`). r_19 dan M4 memakai prosedur Hentikan dulu.

**Tabrakan semu di r_19 (bagian A, bukan rute B).** Layar run r_19 mencatat 1 tabrakan pada 217,8 s
saat drone melayang dan berputar (`rotate`) di titik foto (−15,43; 27; −28,67). Titik itu **5,06 m** dari
kotak tabrakan terdekat di `scene.json`, jadi tidak ada benda yang tersentuh. Replay telemetri r_19 pada
60 Hz lewat `createRapierPhysics` (`src/physics.js`) menemukan "tabrakan" serupa pada 76,9 s, 3,85 m dari
kotak mana pun: Rapier memotong gerak sekitar 3·10⁻⁶ m, sedangkan ambang `resolve` 10⁻⁶ m. Skor M5
tidak memakai jumlah tabrakan (`scoreM5` di `src/scoring.js`; r_19 tetap 99), tetapi skor M4 (kondisi
barang, `1 - tabrakan/3`) dan latihan terpengaruh bila tabrakan semu terjadi di sana. Usulan ke A: ambang lebih besar (misal 10⁻⁴ m) atau hanya menghitung tabrakan bila ada
kontak dengan kecepatan normal > 0.

Kesimpulan: rencana awal M5, rencana ulang M5 dan M4, dan pengaman RL M5 berjalan di peramban dengan
skor resmi 99 (M5) dan 94 (M4). Ini uji jalan, bukan pembanding; pembanding resmi ada di
`experiments/results/m4/m4_replan.md` dan `experiments/results/m5/m5_replan.md`. Deteksi ragu
(conf < 0,5) belum terlihat di peramban karena AI C tidak dijalankan (`--skip ai`); perlu uji ulang
dengan YOLO C.
