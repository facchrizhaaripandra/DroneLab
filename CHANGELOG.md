# Changelog

## Belum dirilis

### Diubah

- **Menu Misi hanya berisi penyemprotan air di sawah (M3), pengantaran barang (M4 kota), dan inspeksi bangunan (M5 gedung dan jembatan), semuanya di peta realistis.** Peta acak, M1, M2, dan misi latihan tidak lagi ditawarkan, dan tombol "Mulai" (latihan terbang) di menu utama dihapus. Daftarnya ada di `PLAYABLE` (`src/catalog.js`). Dunia acak tetap ada sebagai data untuk tes paritas, latihan RL B, dan tes C; gateway dan kontrak tidak berubah.

### Diperbaiki (temuan B, uji peramban tahap 7)

- **"Rencanakan ulang" (M4, M5) dan "Tambal" (M3) kini menghentikan skrip yang berjalan** lalu menunggu drone melayang (di bawah 0,3 m/s, paling lama 4 s) sebelum mengirim `params.progress`. Sebelumnya drone terus terbang selagi planner menjawab, dan rute ulang dimulai dari posisi yang sudah ditinggalkan (run r_18 B: tabrakan tiang fasad). Saat capit M4 sedang bekerja, permintaan ditolak dengan pesan "tunggu capit selesai bekerja".
- **Tabrakan semu Rapier:** gerak yang dipotong Rapier kurang dari 10⁻⁴ m (sebelumnya 10⁻⁶ m), atau tanpa collider yang tersentuh menurut controller, tidak lagi dihitung tabrakan (`CONTACT_EPS` di `src/physics.js`). B mengukur potongan sekitar 3·10⁻⁶ m saat melayang 3,9–5 m dari kotak mana pun (r_19), yang memotong skor kondisi barang M4. Sentuhan nyata tetap terhitung (menekan dinding 0,1 m/s memotong 1,7·10⁻³ m per langkah). Kontak yang sudah berjalan bertahan selama potongan masih di atas 10⁻⁶ m (`CONTACT_HOLD`), sehingga drone yang menekan dinding pelan tidak tercatat sebagai banyak tabrakan.
- Runner headless: opsi `physics` untuk terbang dengan mesin lain, misalnya `createRapierPhysics(RAPIER)` seperti di peramban.

### Ditambahkan
- **Kontrak v0.3 tahap 4 (paritas RL dan replan untuk B):**
  - Runner headless: opsi `cutAtS` (potong run seperti "Rencanakan ulang", hasilnya memuat `params.progress` yang akan dikirim simulator), `after` (terbangkan rute replan di run yang sama), dan `detector: "oracle"` (M5: peristiwa `detection` dengan jenis sebenarnya, hanya untuk uji offline, hanya cacat di fasad yang menghadap kamera).
  - Kasus acuan `backend/contracts/rl-cases/` (`scripts/make_rl_cases.mjs`, dijaga `tests/rl-cases.test.js`): 12 kasus M5 (4 varian x rute penuh, replan 40 %, replan 70 %) dan 6 kasus replan M4 (kota, acak), masing-masing dengan rute, keadaan saat dipotong, rute replan, dan hasil simulator. Semua selesai tanpa tabrakan.
  - Planner tiruan M5: transit minimal 12 m (tepi jembatan punya rangka dan pohon sampai 11 m yang tidak dikirim ke planner), naik tegak lurus di tempat sebelum bergerak, dan replan dari dalam cincin keluar dulu tegak lurus fasad sebelum berkeliling.
- **Kontrak v0.3 tahap 3 (simulator):**
  - Tombol "Rencanakan ulang" di editor untuk M4 dan M5 (M3 tetap "Tambal"). Tombol ini mengirim `params.progress` dari keadaan nyata run (`src/inspectai.js`): M4 berisi posisi, paket yang sudah diantar, paket yang dibawa, dan sisa waktu kaki; M5 berisi panel yang sudah terfoto dan deteksi AI yang digabung per posisi. Letak cacat sebenarnya tidak pernah dikirim.
  - Peristiwa `detection` di M5: jawaban `/detect` untuk tiap foto dicatat beserta pose foto dan jenis cacatnya, dan log editor menulis "AI: jenis cacat retak 90%". Bila layanan C tidak mengirim `world_pos`, posisi cacat diperkirakan dari sinar kamera yang lewat pusat kotak ke kotak struktur. Peristiwa ini tidak dinilai.
  - Laporan inspeksi (`/report`, `inspectionReport` di JS dan `inspection_report` di Python) dan kartu cacat di layar akhir menampilkan jenis menurut AI, misalnya "AI: karat 91% ✓", beserta akurasinya ("jenis menurut AI benar 4 dari 5"). Kasus paritas M5 dibuat ulang; yang berubah hanya field AI.
- **Kontrak v0.3** (disahkan A, B, C 2026-12-14; `backend/contracts/contract-v0.3.md`, `VERSION` 0.3.0), tahap 2 di gateway:
  - `/plan` untuk `m5_inspeksi`: gateway menghapus `mission.defects` dari `world` sebelum meneruskannya ke planner, juga dari dunia yang dikirim klien. Run tersimpan tetap memuat cacat untuk penilaian.
  - `params.limits.inspect`: angka penilai M5 (bagian baru `inspection` di `sim-params.json`, dibaca juga oleh `src/scoring.js` `INSPECT` dan `backend/app/scoring/m5_inspection.py`), ditambah `safe_min`/`safe_max` dari dunia.
  - `progress` replan M4 dan M5 diteruskan apa adanya (sudah begitu sejak R10, kini ada tesnya).
  - `/detect`: field opsional `kind` (`retak`/`karat`) dan `kind_conf` (0..1) dari layanan C, diteruskan ke simulator sebagai `kind` dan `kind_score`; nilai di luar kontrak menjadi 502 `ai_bad_response`.
  - Mock server: planner tiruan M5 (titik pandang 4 m di depan tiap panel, berkeliling di cincin 7,5 m dari struktur, transit minimal 10 m, panel rendah difoto dari 6 m dengan kamera miring), replan M4/M5 tiruan, dan `MOCK_DEFECTS=1` untuk detektor yang mengembalikan cacat dengan jenisnya. Rute tiruan di runner headless: gedung 96, gedung-acak 97, jembatan 87, jembatan-acak 93; semua panel terfoto, semua cacat ditemukan, tanpa tanda salah dan tanpa tabrakan.
- **Kontrak 0.2.3 (disahkan A, B, C 2026-12-14; tag `contract-v0.2.3`):** beban dan baterai lemah memotong laju (`src/load.js`, bagian `load` dan `load_model` di `backend/contracts/sim-params.json`). Beban = paket M4 + air di tangki M3 (tangki penuh 2 kg). Beban rancangan 2,5 kg memotong laju 35 % dan kecepatan naik 40 %; di bawah 30 % baterai laju turun lurus sampai 70 % saat habis. Batas laju = 8 m/s x faktor kerusakan x faktor beban x faktor baterai, sama di peramban dan runner headless. Air tangki kini ikut menguras baterai lewat `drain_kg`. `speed(v)` di skrip tetap berarti v m/s selama di bawah batas. Batas waktu kaki M4 tidak berubah (dengan paket 1,5 kg batas laju 6,3 m/s, di atas 5 m/s yang diasumsikan). HUD menampilkan batas laju gabungan dan penyebabnya, serta berat air di panel tangki. Dampak ke B: `planning/tests/test_rl.py::test_parity_tool_runs_one_case` gagal (waktu lingkungan RL 55,4 s vs simulator 65,7 s) sampai lingkungan RL memakai model beban yang sama.
- Panel drone di HUD (`src/dronepanel.js`, menggantikan panel telemetri teks): baling-baling dari atas dengan kesehatan tiap rotor (hijau sehat, kuning bengkok, merah patah), daya angkat dan arah tarikan; sel baterai dengan garis batas pulang ke H (memperhitungkan jarak, ketinggian, beban, dan kerusakan baterai) serta perkiraan sisa waktu terbang; busur kecepatan dengan bagian yang terkunci oleh kerusakan baling. Panel beban baru di bawahnya: tangki air M3 (liter, laju semprot, sisa detik semprot, isi air atau ganti baterai di H), paket M4 (berat, tujuan, status tiap paket), dan jarak ke fasad M5 (pita aman 3-8 m, kamera tajam atau goyang). Peringatan "baling-baling patah" muncul di tengah layar. Hanya tampilan: fisika dan skor tidak berubah.
- Rekaman hasil misi di layar akhir (`src/debrief.js`, `src/debriefview.js`): skor dan rinciannya di kiri, denah dari atas dengan jalur terbang yang digambar ulang dari telemetri 10 Hz di kanan. M3 menampilkan dosis per sel lahan, cakupan, waktu misi, dan garis waktu semprot/isi air/ganti baterai. M4 menampilkan waktu tiap kaki terhadap batasnya dan titik jatuh tiap paket beserta jaraknya ke pusat zona. M5 menampilkan kartu bukti foto tiap cacat (gambar kecil 320x180 dari foto pertama yang memuatnya, hanya tersimpan di peramban) dengan sisi, tinggi, dan titik bernomor di denah; posisi cacat yang belum ditemukan tidak dibuka. Semua dihitung dari log run, jadi skor tidak berubah.
- Dataset beku **v3** (permintaan C setelah v2, yang split ujinya tidak punya label `defect`). Split sekarang dibagi per varian dunia, jadi tiap misi punya minimal 2 gedung di validasi dan 2 di uji. Separuh foto M5 diarahkan ke cacat dari depan fasadnya, dan 3 foto per dunia M1 diarahkan ke api dalam mode panas. Perkiraan label uji: 40 `defect` (gedung 21, jembatan 19) dan 14 `fire`. Aturan label v2 tetap. Rencana v1 (`8a0ad7ef`) dan v2 (`fb14da6f`) tetap bisa dibuat ulang.
- Simulator memanggil detektor C (`POST /api/v1/detect`, permintaan C butir 7): setiap foto yang berhasil mengirim gambar kamera drone 640x360 (dengan filter panas bila mode panas menyala) beserta `camera_pose`. Kotak hasilnya tampil 3 s di popup kamera atau layar penuh, dan satu baris masuk ke log editor. Hanya tampilan: penilaian dan `detect("label")` di skrip tidak berubah.

### Diperbaiki
- `detect("defect")` di skrip hanya bernilai benar untuk cacat sejauh `mark_range` (10 m), sama dengan `mark()` di penilaian. Sebelumnya cacat yang terlihat dari 18 m membuat pola `if (detect("defect")) { mark(); }` (kontrak v0.3 bagian 1) menghasilkan tanda salah: di gedung-acak 10 tanda salah menghapus seluruh nilai "Cacat ditemukan" meski 5 dari 5 cacat sudah ditandai.
- Rute yang terbagi beberapa bagian (planner atau LLM, maksimal 60 pernyataan per bagian) sekarang berjalan berurutan dengan sendirinya. Begitu bagian yang dijalankan dengan Jalankan selesai, bagian berikutnya dimuat dan dijalankan di run yang sama, dengan log "Bagian 2/2 dimulai otomatis". Sebelumnya M3 sawah berhenti di H setelah bagian 1 dengan cakupan sekitar 49% dan log "Skrip selesai", jadi misi tampak macet sampai pemain menekan ▶ dan Jalankan. Hentikan, galat, kontrol yang digerakkan, Langkah, atau teks bagian yang diubah memutus rantai ini. Tombol ◀ ▶ tetap bisa dipakai untuk memilih bagian sendiri.
- Dataset beku **v2** (permintaan C, tahap 6): label hanya untuk objek yang terlihat kamera. Garis pandang diuji terhadap semua collider dunia (gedung, termasuk gedung umum varian acak, rintangan, pohon, jembatan), dan cacat di sisi gedung yang membelakangi kamera tidak diberi label (juga di mode panas). Kotak cacat di dinding timur/barat kini tipis melintang dinding.
- Eksportir menggambar penanda tujuan M4 (cincin dan sinar hijau), sehingga kotak `dropzone` jatuh pada penanda. Sebelumnya penanda hanya muncul saat misi berjalan.
- Rencana dataset tidak lagi memuat dunia yang sama dua kali (v1: `m5_inspeksi_gedung` muncul ganda dan berkasnya saling menimpa). Rencana v1 tetap bisa dibuat ulang dengan `unique: false` (sidik `8a0ad7ef`).

### Diubah
- Batas waktu `/command` gateway 10 s menjadi 20 s (`LLM_TIMEOUT_S`), karena panggilan pertama menunggu Ollama memuat model. Simulator menunggu 25 s supaya galat dari gateway sampai lebih dulu.

## Kontrak v0.2.2 (2026-12-12, disahkan A, B, C; tag `contract-v0.2.2`)

### Ditambahkan
- `action` waypoint planner boleh `pickup`, `land`, dan `takeoff` (sebelumnya `hover` + `params.op`). Planner sebaiknya tetap mengirim `params.op` selama satu versi.

### Diperbaiki
- Skrip yang berhenti sebelum selesai (Jalankan saat skrip lain berjalan, Hentikan, galat, ganti dunia) menutup nosel semprot, dengan pesan "Semprotan dimatikan" di log editor. Sebelumnya drone terus menyemprot menuju titik awal skrip baru dan tangki bisa habis di udara (temuan review B).

## Kontrak v0.2.1 (2026-12-04, disahkan bersama v0.2.2)

### Ditambahkan
- Jawaban planner boleh memuat `script`, `scripts`, `warnings`, dan `meta`; gateway meneruskannya ke simulator (A1).
- Gateway selalu mengirim `params.limits` ke planner (tinggi ambil/antar, kecepatan maksimum, rentang semprot, lebar semprot, batas pernyataan DSL, batas peta). Dengan `params.run_id` atau `params.variant`, gateway juga mengisi `world` dan batas peta dari dunia tersimpan (A5).
- Simulator mengirim `variant` dalam `context` permintaan `/command` (A3).
- Perintah DSL `speed(v)`: batas kecepatan `goto` dan `move` berikutnya (0,5 sampai 8 m/s), supaya penyemprotan M3 bisa tetap di bawah 4 m/s (A4).
- `backend/contracts/sim-params.json`: satu sumber angka simulator untuk gateway, scorer, dan planner. Scorer M3 Python dan `params.limits` membacanya; tes di kedua sisi memastikan sama dengan simulator (A15).
- Penjalan tanpa browser: `node scripts/replay.mjs <dunia> <skrip>` menerbangkan skrip DSL di dunia misi dan mencetak skornya; `--log` menulis log yang bisa dinilai backend dengan `python tools/score_log.py`. Contoh skrip M3 dan M4 di `examples/scripts/` (A9).
- Tombol "Rencanakan jalur" di editor perintah: meminta rute ke planner lewat `POST /api/v1/plan` dan memuat `script` (atau `scripts` per bagian, dengan tombol ◀ ▶) ke editor untuk diperiksa sebelum dijalankan. Mock server punya `/api/v1/plan` contoh untuk M3 dan M4 (`MOCK_PLANNER=down` untuk planner mati) (A2).
- Gateway memeriksa skrip DSL dari planner dengan port Python `src/dsl.js` (`backend/app/dsl.py`, diuji sama hasilnya dengan parser JS) dan menambahkan peringatan bila tidak lolos (A10).
- `/command` membawa `context.run_id` dari simulator; gateway mengisi `context.world` dari run atau dunia tersimpan, termasuk dunia custom yang tidak punya berkas (A12).
- Dataset beku v1 untuk Peran C: tombol "Dataset beku v1" di `?export=1` (1200 gambar, seed 7, dengan mode panas, sidik rencana `8a0ad7ef`). Satu gedung hanya ada di satu split, label cacat menyebut jenisnya (`retak`, `karat`) di manifest, dan ZIP memuat README (A11).
- `npm run dev:all` (atau `scripts\dev-all.ps1`): satu perintah menjalankan gateway 8000, planner 8001, layanan AI 8002, dan simulator 5173, memeriksa Ollama, lalu menampilkan tabel status. `--setup` membuat lingkungan Python dan memasang paket, `--check` hanya memeriksa, `--skip ai,planner` melewati layanan (A7).
- CI: job `planning` (berjalan setelah `planning/` digabung) dan job `llm` (tes smoke layanan AI tanpa Ollama dan YOLO di `integration/llm/`). Tes lintas-bahasa memeriksa contoh skrip planner dengan `src/dsl.js` (A8).

### Diubah
- Collider dunia dipindah ke `src/colliders.js` dan pembacaan `scene.json` ke `sceneFromMeta()` di `src/terrain.js`, supaya browser dan penjalan tanpa browser memakai kotak yang sama.

### Diperbaiki
- Penolakan planner (4xx, misalnya `unsupported_scenario`) tidak lagi diubah menjadi 503 `planner_down`; kode dan pesannya diteruskan apa adanya. Planner yang gagal (5xx) dilaporkan sebagai 502 `planner_error`.
- `node mock-server/server.js` (dan `npm run mock`) kini benar-benar menyalakan server di Windows; sebelumnya keluar diam-diam karena perbandingan jalur berkas.
- Image Docker backend menyertakan `contracts/sim-params.json` yang kini dibaca gateway.
- Layanan AI yang mati atau gagal tidak lagi menjadi 500 polos di gateway: 503 `ai_down`, 5xx menjadi 502 `ai_error`, penolakan 4xx diteruskan, jalur yang belum ada (`/decide`) menjadi 501 `ai_not_supported`. Simulator tidak lagi menganggap AI mati karena penolakan 4xx atau 501. Galat tak terduga menjadi 500 `internal_error` berformat JSON (A6).
- Tes backend berbatas waktu (tulis telemetri, penilaian penerbangan panjang, layanan yang macet) tidak lagi gagal acak di CI: waktu diukur hingga tiga kali dan diambil yang tercepat, dengan batas yang sama.
- Tes ZIP dataset kini berjalan di Windows (stub `python3` Microsoft Store tidak lagi membuat tes gagal).

## 0.2.1 (2026-11-28)

### Diperbaiki
- Penilaian M5 dengan ratusan foto tanpa menyelesaikan misi melewati batas tunggu simulator 1,5 detik (600 foto: 5,5 detik, sekarang 0,16 detik). Pengecekan tujuan M5 dan M1 kini bertahap.
- Galat 500 yang membuat run tidak bisa dinilai lagi: `id` cacat berupa list atau objek, angka sangat besar (`1e30`), dan angin `1e300`. Data seperti ini sekarang ditolak (400) atau diabaikan saat penilaian, termasuk yang sudah tersimpan sebelumnya.
- Nilai `true`/`false` tidak lagi diterima sebagai angka.
- Ribuan klip video pendek di M2 dinilai jauh lebih cepat.

### Ditambahkan
- Batas ukuran body, ukuran bingkai telemetri, jumlah peristiwa dan bingkai per run, serta jumlah objek per dunia (lihat `docs/api.md`).

## 0.2.0 (2026-11-28)

### Ditambahkan
- Backend Peran A di `backend/`: gateway FastAPI (REST dan WebSocket), mesin misi, lima scorer, penyimpanan SQLite, replay, CRUD misi dan dunia, penerusan ke planner dan detektor.
- Drone tiruan, uji latensi, ekspor skema, dan contract v0.2 (menunggu persetujuan B dan C).
- `scripts/export_worlds.mjs` dan `scripts/make_parity_cases.mjs`.
- `docs/api.md`, `backend/README.md`, Dockerfile, Docker Compose, dan alur GitHub Actions.

### Diubah
- Simulator mengirim peristiwa `wind` saat misi mulai; skor M3 memakai angin itu (`src/main.js`, `src/scoring.js`).
- Simulator menunggu peristiwa terkirim sebelum `finish` (`src/gateway.js`).
- `.gitignore` mencakup berkas Python, konfigurasi lokal, basis data, dan berkas sementara.

### Dihapus
- `_to_delete/`, `scripts/blender/_to_delete/`, dan folder `__pycache__`.

## 0.1.0

Simulator 3D (Fase 1 sampai Tahap 14), mock gateway Node. Lihat `README.md`.
