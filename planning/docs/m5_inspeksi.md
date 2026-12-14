# M5 inspeksi: planner klasik B (Tahap 2, kontrak v0.3 bagian 1)

Kode: `dronelab_planner/inspection/planner.py`, dipanggil `/plan` untuk `scenario: "m5_inspeksi"`
(`integration/contract.py::inspect_gateway`). Jawaban: `scripts` (bagian <= 60 pernyataan), `waypoints`
(satu `capture` per panel, `params.panel`), `stats`, `warnings`, `meta.method: "inspect"`. Planner tidak
membaca `mission.defects`, walaupun gateway lupa menghapusnya.

## Cara kerja

1. **Titik foto.** Tiap panel difoto dari 4 m di depan pusatnya, searah normal fasad (4,1 m dari kotak
   struktur, di dalam pita aman 3–8 m), setinggi panel. Panel di bawah 2 m (sisi dek jembatan, y −1,15)
   difoto dari 2 m dengan `look` miring ke bawah. Titik yang jatuh di dalam rintangan, misalnya kepala
   jembatan di depan panel ujung, dinaikkan sampai bebas, paling banyak 6 m.
2. **Graf transit.** Simpulnya: titik foto, kolom tegak di atas tiap titik foto, titik sudut struktur
   pada 3 jarak (4,5 / 8 / 12 m diagonal), dan kolom di atas H. Ketinggiannya mengikuti tinggi foto,
   atap + 5 m, dan 12 / 20 m. Sisi graf adalah segmen lurus yang lolos dua syarat: bebas dari kotak
   tabrakan dunia (`integration/obstacles.py`, termasuk collider peta 3D `public/scenes`), dan tidak
   lebih dekat dari `safe.min` ke struktur.
   - Biaya sisi = waktu terbang × (1 + 20 × bagian sampel yang dekat struktur (≤ `near_band` 15 m)
     tetapi di luar 3–8 m). Komponen skor "Jarak aman" menghitung bagian waktu itu.
   - Rangka dan pohon jembatan yang dikhawatirkan A (surat tahap 4 butir 1) ada di collider peta 3D,
     jadi planner menghindarinya tanpa field kontrak baru.
3. **Urutan.** Jalur terbuka H → semua panel → H pada matriks biaya jalur terpendek
   (Floyd–Warshall), dengan tetangga terdekat lalu 2-opt dan or-opt.
4. **Arah hadap.** Hanya `goto` dan `rotate`.
   - `goto` yang lebih dari 3 m memutar drone ke tujuannya, lalu arah itu ditahan di 3 m terakhir;
     `goto` yang lebih pendek tidak memutar (`src/commander.js`). Planner melacak arah hadap dari kaki
     `goto` terakhir dan memberi `rotate(sudut)` relatif di titik foto.
   - Kaki 1,8–4,2 m tidak dipakai, karena drone tiba sampai 1 m dari tujuan sehingga arahnya sesudah
     kaki itu tidak pasti.
   - Sebelum `goto` panjang yang arahnya lebih dari 30° dari arah hadap, drone diputar dulu.
     Tanpa ini, `goto` maju sambil berputar dan lintasannya melengkung ke fasad: drone sampai 2,0 m
     dari dinding, dan jarak aman gedung hanya 0,79.
   - `move()` tidak dipakai. Geraknya relatif terhadap arah hadap sebenarnya, jadi galat arah
     menggeser drone ke arah dinding (uji pertama: 3 tabrakan).
5. **Skrip per panel:** jalur transit, `goto` titik foto, `rotate`, `look`, `hover(1)`, `photo()`,
   `if (detect("defect")) { mark(); }`. Di akhir: kembali ke atas H lalu `land()`. Tidak memakai
   `return_home()`, karena autopilotnya naik ke ≥ 34 m lalu terbang lurus, dan bisa melintasi gedung
   36 m.
6. **Perkiraan.**
   - Waktu = jarak / laju + 1,07 s per `goto` + 0,019 s per derajat `rotate` + 0,12 s per `rotate`
     + hover + lepas landas/mendarat. Dikalibrasi dari 24 run; galat ≤ 2 %.
   - Baterai = `drain_idle` × waktu + `drain_speed` × jarak, rumus `src/battery.js`. Peringatan
     muncul bila > 85 %.

## Hasil simulator (`python experiments/m5_compare.py`)

Hasil lengkap ada di `experiments/results/m5/m5_klasik.md`. Ringkasan (angka dalam kurung: rute
planner tiruan A di dunia yang sama, `backend/contracts/rl-cases/m5_inspeksi.json`):

| Dunia | Skor | Panel | Cacat | Tanda salah | Jarak aman | Tabrakan | Waktu |
|---|---|---|---|---|---|---|---|
| gedung | 99 (97) | 24/24 | 7/7 | 0 | 0,95 (0,77) | 0 | 218 s (362 s) |
| gedung-acak | 100 (97) | 24/24 | 5/5 | 0 | 0,99 (0,82) | 0 | 201 s (319 s) |
| jembatan | 99 (87) | 14/14 | 6/6 | 0 | 0,95 (0,17) | 0 | 209 s (260 s) |
| jembatan-acak | 99 (94) | 10/10 | 7/7 | 0 | 0,97 (0,61) | 0 | 115 s (159 s) |

Ditambah 20 dunia acak (`makeMissionConfig` seed 1–10, gedung dan jembatan buatan): 20/20 lulus ukuran
berhasil, skor rata-rata 99,7 (terendah 99), jarak aman terendah 0,97, 0 tabrakan.

Ukuran berhasil dari surat A (cakupan fasad ≥ 90 %, 0 tabrakan, 0 tanda salah, jarak aman ≥ 80 %)
terpenuhi di semua 24 dunia.

Sisa waktu di luar pita aman hampir seluruhnya saat lepas landas dan mendarat di H. Di dunia gedung,
H berjarak 14,5 m dari fasad selatan, jadi masih di dalam `near_band`.

## Replan M5 (Tahap 5, kontrak v0.3 bagian 3)

`/plan m5_inspeksi` dengan `params.progress` (`pos`, `battery`, `panels_done`, `detections`)
menjawab rute dari posisi drone dengan `meta.method: "replan"`:

- **Isi rute.** Urutannya diatur oleh tur yang sama dengan rute penuh (graf transit di pita aman).
  Isinya:
  1. tembakan dekat untuk deteksi yang belum `marked` atau `conf` < 0,5. Tiap deteksi menjadi
     panel semu di `world_pos`, dengan normal dari panel terdekat, lalu difoto dari 4 m dengan
     `hover(1)`, `photo()` dan `if (detect("defect")) { mark(); }`. Waypoint-nya berisi
     `params.detection`;
  2. panel yang belum ada di `panels_done`;
  3. pulang ke H dan mendarat.
- **Awal rute.** `progress` tidak memuat arah hadap drone. Bila drone dekat struktur (≤ 15 m), ia
  keluar dulu tegak lurus fasad terdekat sejauh 4,3 m (atau 6 m bila terhalang). `goto` lebih dari
  3 m memutar drone ke arah terbang, jadi arah hadapnya diketahui untuk `rotate` berikutnya. Cara
  ini juga mencegah lintasan diagonal melintasi struktur, sesuai catatan A. Drone yang di darat
  lepas landas di tempat.
- **Batas baterai.** Batasnya `progress.battery` dikurangi cadangan 5 %, dengan rumus energi yang
  sama dengan perkiraan rute (idle × waktu + drain_speed × jarak). Titik foto dibuang satu per satu,
  mulai dari yang paling menghemat energi; panel dibuang sebelum tembakan dekat. Bila skrip jadi
  masih melebihi batas, batasnya dikurangi selisihnya dan direncanakan ulang. Yang dibuang
  disebutkan di `warnings`. Bila tidak ada yang muat, jawabannya rute pulang saja.
- **Tidak ada yang diterbangkan.** Bila semua panel sudah terfoto, tidak ada deteksi yang perlu
  difoto ulang, dan drone sudah di H, jawabannya `scripts: []` dengan alasan di `warnings`.

Hasil simulator ada di `python experiments/m5_replan_compare.py` dan
`experiments/results/m5/m5_replan.md`. Ujinya memakai 4 varian. Rute penuh tiruan A dan rute penuh
B masing-masing dipotong di 20, 40, 55, 70 dan 85 % waktunya, dengan detektor oracle. Ada juga 8 run
"deteksi ragu": semua deteksi dikirim `marked: false`, `conf` 0,4.

Hasilnya, **48/48 lulus**: semua panel dan semua cacat, 0 tanda salah, 0 tabrakan, dan misi
selesai di H.
- Skor bila drone berhenti di detik potong: 9–97. Sesudah replan: 87–99.
- Dari rute B, skor replan 99 di semua potongan (run penuh 99–100).
- Dari rute tiruan A, skor replan 87–98, sedangkan lanjutan tiruan A mendapat 87–97. Jarak aman
  replan lebih baik (jembatan 0,28–0,74 vs 0,15), dan waktunya 18–112 s lebih cepat.
- Tembakan dekat (1–4 per run) menambah 13–41 s, tanpa tanda salah.

Tes ada di `tests/test_replan_m5.py`: 10 tes, termasuk satu penerbangan headless (gedung-acak 40 %,
progress dari kasus acuan).

## Batasan

- Tanpa angin. Kontrak M5 tidak mengirim `params.wind`. Di peramban angin tetap diundi; run uji
  dengan angin 2,6 m/s dan rencana ulang di tengah run selesai dengan skor resmi 99 (`docs/replan.md`,
  uji peramban Tahap 7).
- "Rencanakan ulang" di editor tidak menghentikan skrip yang berjalan. Rute ulang dimulai dari posisi
  saat diminta, jadi pemain harus menekan Hentikan dulu; planner memberi peringatan itu di tiap rencana
  ulang yang dimulai di udara.
- Replan M5 tidak tahu arah hadap drone, karena `progress` tidak memuat `yaw` (usulan B untuk
  versi berikutnya). Karena itu, dekat struktur drone selalu keluar tegak lurus fasad dulu.
- Tembakan dekat baru diuji dengan deteksi yang dibuat ragu. Oracle headless selalu memberi skor 1,
  dan pola skrip langsung menandai cacat yang terdeteksi. Bagian ini diuji ulang setelah YOLO
  sungguhan dari C tersedia.
- RL M5 (Tahap 6, `docs/rl.md`) tidak mengalahkan urutan klasik. Pengaman biaya graf membuat
  `params.planner: "rl"` menjawab rencana klasik dengan peringatan, di 24 dari 24 dunia uji.
- Waktu hitung 0,3–1,7 s. Paling lama di gedung, karena peta 3D-nya punya 2181 collider.
