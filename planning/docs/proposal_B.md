# Bagian B — Perencanaan Jalur (Coverage Path Planning dan Routing/VRP)

Proyek: DroneLab3D (simulator drone berbasis web). Peran B bertanggung jawab atas satu kerangka perencana bersama (`Planner`) yang dipakai dua skenario: **penyiraman/pupuk** (coverage path planning, CPP) dan **pengiriman** (routing/VRP). Angka eksperimen di bagian 7 berasal dari `experiments/results/` dan dihitung dengan model buatan sendiri (rancangan awal). Angka integrasi di bagian 8 adalah skor resmi dari kode simulator A yang dijalankan headless (tanpa peramban), ditambah beberapa run M3 lewat peramban (lihat bagian 8 dan 10).

## 1. Latar Belakang

Drone semprot dan drone kurir hanya berguna bila jalurnya direncanakan dengan baik. Pada penyemprotan lahan, jalur harus menutup seluruh petak dengan dosis cairan yang merata, tanpa tumpang tindih berlebihan, dan tanpa melewati zona terlarang. Pada pengiriman, drone yang baterainya terbatas harus memilih urutan paket dan kapan pulang mengisi ulang, serta menghindari zona larang terbang. Jalur yang buruk menghabiskan baterai dan cairan, menambah waktu, dan bisa gagal menyelesaikan misi.

Kedua masalah ini berbeda bentuknya tetapi sama perannya di platform: menerima deskripsi misi, menghasilkan urutan titik tujuan (waypoint) beserta aksinya, lalu diukur dengan metrik yang sama (jarak, waktu, energi, pelanggaran). Karena itu kedua algoritma dibangun di atas satu antarmuka perencana, sehingga platform dan skenario lain (inspeksi bangunan oleh C) dapat memakainya tanpa mengubah kode pemanggil.

## 2. Rumusan Masalah dan Tujuan

**Rumusan masalah**
1. Bagaimana merancang satu kerangka perencana yang dapat melayani skenario penyemprotan dan pengiriman dengan format masukan, keluaran, dan metrik yang seragam?
2. Bagaimana merencanakan jalur penyemprotan sawah yang menutup lahan, menjaga dosis tetap benar, dan menangani tangki yang habis, dengan energi sekecil mungkin?
3. Bagaimana menentukan urutan pengiriman dan titik isi ulang baterai yang menekan jarak tempuh dengan tetap menghindari zona larang terbang?
4. Seberapa besar metode usulan mengungguli baseline, dan dalam kondisi apa keunggulan itu hilang?

**Tujuan**
1. Menyediakan kelas dasar `Planner`, `Problem`, `Plan`, pabrik (`PlannerFactory`), modul geometri, metrik, dan visualisasi yang dipakai bersama.
2. Membangun perencana coverage: baseline lawnmower dan metode usulan boustrophedon dengan pencarian sudut, ketinggian, dan urutan lajur.
3. Membangun perencana routing: baseline Nearest Neighbor dan metode usulan Clarke-Wright yang diperbaiki 2-opt dan Or-opt, dengan pembanding untuk mengukur selisih terhadap solusi terbaik yang ditemukan.
4. Menghubungkan keluaran perencana ke simulator lewat skrip perintah dan antarmuka HTTP/JSON.
5. Mengukur perbandingan baseline dan usulan pada tiga ukuran masalah dengan 5 ulangan, dan melaporkan keterbatasannya apa adanya.

## 3. Tinjauan Pustaka Singkat

**Coverage path planning.** CPP adalah masalah menentukan jalur yang melewati seluruh area yang diminati sambil menghindari rintangan. Galceran dan Carreras (2013) merangkum pendekatannya; pola gerak bolak-balik (boustrophedon) dan dekomposisi sel adalah pendekatan klasik untuk robot penutup area [1], [2], [3]. Choset dan Pignon (1997) memperkenalkan dekomposisi sel boustrophedon yang membagi area bebas rintangan menjadi sel-sel yang masing-masing dapat disapu dengan gerak bolak-balik [2]. Untuk lahan persegi panjang tanpa rintangan dalam, satu sel sudah cukup, sehingga masalah tinggal memilih arah lajur, jarak antar lajur, dan urutannya.

**Routing dan VRP.** Masalah rute kendaraan (VRP) mencari rute berbiaya minimum bagi satu atau lebih kendaraan dengan kendala seperti kapasitas; Toth dan Vigo (2014) adalah rujukan buku untuk ragam masalah dan metodenya [4]. Algoritma penghematan Clarke dan Wright (1964) membangun rute dengan menggabungkan dua rute bila penggabungan itu menghemat jarak [5]. Heuristik tetangga terdekat (Nearest Neighbor) sederhana tetapi kualitasnya dapat jauh dari optimal; analisisnya ada pada Rosenkrantz, Stearns, dan Lewis (1977) [6]. Perbaikan lokal 2-opt memotong dua sisi rute dan menyambungnya ulang bila rute menjadi lebih pendek [7]; Or-opt memindahkan sepotong simpul ke posisi lain. Simulated Annealing menerima langkah yang lebih buruk dengan peluang yang mengecil sehingga dapat keluar dari optimum lokal [8]. Penghindaran zona larang di bidang datar dapat memakai graf visibilitas, yaitu graf yang menghubungkan sudut-sudut rintangan yang saling terlihat [9].

**OR-Tools.** Panduan tugas menyebut OR-Tools sebagai pembanding VRP. Modul pembandingnya (`routing/ortools_solver.py`, ortools 9.15) sudah dijalankan: pada 10/30/60 node dengan batas 20 s, jarak usulan setara dengan OR-Tools (selisih ≤ 0,13 %; OR-Tools lebih pendek pada 3 dari 9 instans) dengan waktu hitung 0,01–3,3 s (`docs/analisis_eksperimen.md` bagian 3a). Rujukan resminya belum kami verifikasi, sehingga tidak dimasukkan ke daftar pustaka. Gap di tabel utama tetap terhadap pembanding buatan sendiri.

## 4. Desain Kerangka Perencana Bersama

Konvensi koordinat: satuan meter, sumbu **y** tegak (y-up), bidang datar `(x, z)`, titik asal `(0, 0)` adalah pad H yang juga depot dan titik isi ulang. Waypoint berbentuk `{x, y, z, action, arg, t}`; `y` adalah ketinggian.

```
Mission JSON ──► PlannerFactory ──► Planner.solve(Problem) ──► Plan (routes + metrics + metadata)
                    │                    ├─ CoveragePlanner  (spray)
                    │                    └─ RoutingPlanner   (delivery)
                    └─ validasi masukan (ProblemError)           └─ core.metrics.simulate (metrik seragam)
```

Paket berada di `planning/dronelab_planner/` (`core/`, `coverage/`, `routing/`, `integration/`).

- `core/planner.py`: kelas dasar `Planner` dengan satu metode `solve(problem) -> Plan`, serta `Problem` dan `Plan`.
- `core/factory.py`: `PlannerFactory.create(skenario, config)` dan `PlannerFactory.from_mission(mission)` memilih perencana dan memvalidasi masukan.
- `core/geometry.py`: jarak, polygon, pemotongan garis terhadap polygon, jarak titik ke kotak.
- `core/metrics.py`: `simulate` memutar ulang plan dengan model baterai, tangki, dan dosis yang sama, lalu menghitung jarak, waktu, energi, coverage, dosis benar, belokan, isi ulang, dan pelanggaran. Dipakai juga oleh pengujian sebagai penentu kebenaran.
- `core/viz.py`: gambar jalur untuk debugging dan laporan.

Perencana baru (misalnya inspeksi dari C) cukup mewarisi `Planner` dan didaftarkan di pabrik.

## 5. Metode Coverage (Penyiraman/Pupuk)

**Model.** Lebar semprot = `clamp(0,8·y, 2, 7)` m, dosis tiap sel = `flow / (lebar × kecepatan)` dengan `flow` 10 L/s dan tangki 200 L. Kecepatan tetap 4 m/s. Rentang dosis benar 0,4–1,2 (satuan diasumsikan L/m²; belum terverifikasi). Tangki habis memicu terbang ke H, isi ulang, lalu kembali ke titik terakhir.

**Baseline.** Lawnmower: lajur sejajar sumbu pada sudut 0°, ketinggian tetap 4 m, urutan lajur dari z kecil ke besar.

**Metode usulan.** Boustrophedon dengan pencarian terhadap tiga hal: sudut sapuan, ketinggian terbang, dan urutan lajur. Untuk tiap kombinasi dibangun rencana lengkap (lajur berjarak tepat selebar semprot, pemindaian garis terhadap lahan, lajur dipotong menghindari zona no_spray yang diperluas setengah lebar semprot), lalu disimulasikan. Pemilihan berurutan: tanpa pelanggaran, coverage ≥ 98 %, dosis benar ≥ 95 %, energi terkecil, lalu belokan paling sedikit. Ketinggian dibatasi ≤ 7 m agar dosis nominal berada di dalam rentang benar dengan margin 10 %.

**Alur singkat.**
1. Bentuk lahan menjadi polygon, kurangi zona no_spray.
2. Untuk tiap sudut dan ketinggian, hitung lebar semprot dan posisi lajur.
3. Potong lajur oleh lahan dan zona, lalu susun urutan bolak-balik (beberapa pilihan urutan).
4. Sisipkan siklus isi ulang bila tangki tak cukup untuk lajur berikutnya.
5. Simulasikan, nilai dengan kriteria di atas, simpan yang terbaik.

**Model simulator (sejak integrasi).** Untuk misi M3 sungguhan perencana memakai model yang meniru kode simulator: dosis per sel dari `src/agri.js` (`core/simdose.py`, termasuk profil percepatan, hanyutan semprot oleh angin, dan cakupan harapan di bawah hembusan acak), kecepatan semprot 3,5 m/s, titik ancang-ancang 12 m sebelum tiap lajur, lajur sejajar angin bila angin ≥ 2 m/s dan digeser melawan hanyutan, air per lajur dihitung dengan kecepatan melawan angin, jeda isi air dan ganti baterai di H, serta lompatan naik-seberang-turun di atas rintangan (`integration/obstacles.py`). Bila simulator mengirim peta dosis sesudah terbang (`params.progress`), perencana hanya menyusun lajur tambalan, dan hanya bila perkiraan skor run naik (`docs/replan.md`). Kesesuaian model dengan simulator diuji: lihat `docs/rl.md` (paritas 53/53 berangin).

**Belum dibangun:** dekomposisi sel untuk lahan non-konveks dengan rintangan di dalam (`coverage/cell_decomp.py` hanya penanda); pemeriksaan baterai di tengah sortie penyemprotan (sekarang hanya peringatan bila baterai diperkirakan < 5 %); penghindaran noFly pada skenario spray.

## 6. Metode Routing/VRP (Pengiriman)

**Bentuk masalah.** Satu drone, satu paket (1,5 kg) per penerbangan; tiap node adalah pasangan titik ambil (radius 3 m) dan titik antar (radius 4 m). Solusi adalah urutan node. Sebelum mengerjakan paket berikutnya, drone memeriksa apakah baterai cukup untuk ke titik ambil, titik antar, pulang ke H, dan turun, ditambah cadangan 5 %; bila tidak, ia pulang, mendarat di H, dan mengisi ulang. Zona noFly dihindari dengan graf visibilitas (sudut zona digeser 1 m ke luar) dan jarak terpendek Floyd–Warshall. Karena kendala utamanya baterai dan bukan muatan, VRP di sini disesuaikan dari bentuk baku [4]: tidak ada kapasitas muatan dan tidak ada jendela waktu (tw ditunda).

**Baseline.** Nearest Neighbor: selalu mengambil node terdekat berikutnya.

**Metode usulan.** Konstruksi Clarke-Wright [5] (penghematan `s(i,j) = d(drop_i,H) + d(H,pickup_j) − d(drop_i,pickup_j)`, gabung selama satu sortie masih muat baterai), diperbaiki 2-opt [7] dan Or-opt dengan batas waktu 20 detik.

**Pembanding.** Enumerasi eksak untuk n ≤ 8; di atasnya Simulated Annealing [8] 20 detik dari solusi Clarke-Wright. Gap dilaporkan terhadap pembanding ini, **bukan** terhadap OR-Tools, dan hanya berarti "dekat dengan terbaik yang ditemukan", bukan bukti optimal.

**Alur singkat.**
1. Hitung matriks jarak terpendek antar titik (dengan penghindaran noFly).
2. Bangun urutan awal (Clarke-Wright atau Nearest Neighbor).
3. Perbaiki dengan 2-opt dan Or-opt sampai tak ada perbaikan atau waktu habis.
4. `_walk` menyusun sortie dan isi ulang sesuai batas baterai, lalu menghasilkan waypoint dan metrik.

## 7. Rancangan Evaluasi

| Aspek | Coverage | Routing |
|---|---|---|
| Skenario | sawah polos 30×28, 60×50, 100×60 m | 10, 30, 60 node |
| Ulangan | 5 seed; seed menggeser posisi lahan (jarak dari depot 30–60 m, geser samping ±20 m) | 5 seed; instans acak dengan titik ambil dekat H dan titik antar 20–160 m, satu zona noFly |
| Baseline | lawnmower 0°, 4 m | Nearest Neighbor |
| Usulan | boustrophedon + sudut × ketinggian | Clarke-Wright + 2-opt + Or-opt |
| Ablasi | sudut saja; ketinggian saja | NN + 2-opt/Or-opt; Clarke-Wright saja |
| Metrik | energi (%), jarak, waktu, coverage, dosis benar, belokan, isi ulang, pelanggaran | jarak, energi, sortie, waktu hitung, gap terhadap pembanding, pelanggaran |

Pengujian otomatis: 240 tes (`python -m pytest -q`, 2026-12-12) mencakup geometri, metrik, pabrik, coverage, routing, integrasi HTTP, dan eksperimen.

### Hasil ringkas

Coverage (rata-rata 5 seed):

| Ukuran | Energi baseline → usulan | Hemat | Belokan | Isi ulang | Dosis benar |
|---|---|---|---|---|---|
| kecil | 26,5 → 14,6 % | 44,8 % | 27 → 13 | 3 → 1 | 97,1 → 100 % |
| sedang | 99,3 → 57,0 % | 42,6 % | 68 → 36 | 12 → 6 | 85,1 → 100 % |
| besar | 219,1 → 127,5 % | 41,8 % | 109 → 76 | 24 → 13 | 96,9 → 99,4 % |

Hampir seluruh penghematan berasal dari ketinggian (ketinggian saja: 44,8 / 42,6 / 38,7 %); optimasi sudut saja hanya 0 / 3,1 / 2,6 %. Untuk lahan persegi panjang sejajar sumbu, sudut hampir tidak berperan. Penghematan bergantung pada asumsi satuan dan rentang dosis; bila simulator menilai dosis berbeda, angkanya berubah. Pada uji tambahan dengan 2 rumah (zona no_spray), usulan hemat 31,1 % (sedang) dan 41,9 % (besar) tetapi 25,6 % lebih boros pada lahan kecil, karena aturan pemilihan mengutamakan coverage.

Routing (rata-rata 5 seed):

| Ukuran | Jarak NN → usulan | Hemat | Gap NN | Gap usulan | Waktu hitung usulan |
|---|---|---|---|---|---|
| 10 node | 1952 → 1924 m | 1,52 % | 1,66 % | 0,10 % | < 0,01 s |
| 30 node | 5789 → 5662 m | 2,19 % | 2,28 % | 0,03 % | 0,14 s |
| 60 node | 11384 → 11209 m | 1,54 % | 1,65 % | 0,08 % | 1,20 s |

Kolom "Hemat" adalah rata-rata persentase per seed (bukan persentase dari rata-rata jarak, sehingga dapat berbeda sedikit, misalnya 1,52 % vs 1,47 % pada 10 node). Usulan lebih pendek pada 5 dari 5 seed di semua ukuran, tetapi selisihnya tipis (1,5–2,2 %). Perbaikan lokal yang berperan: Clarke-Wright saja hanya 0,3–1,1 % lebih baik dari Nearest Neighbor, dan NN + 2-opt/Or-opt hampir sama dengan Clarke-Wright + 2-opt/Or-opt. Analisis lengkap ada di `docs/analisis_eksperimen.md`.

## 8. Integrasi dengan Platform (A) dan Skenario Inspeksi (C)

**Dengan platform A (gateway).** Perencana tersedia sebagai pustaka Python (`dronelab_planner.integration.contract.plan_gateway`) dan sebagai server HTTP/JSON FastAPI (`python -m dronelab_planner.integration.server`, port **8001**, kontrak gateway v0.2.2). Endpoint `POST /plan` menerima `{scenario, world, goal, params}` (dunia dari `world`, atau `params.variant` dari `backend/worlds/`; batas dari `params.limits`) dan menjawab `waypoints` (dengan `speed` dan `action`), `stats`, `script`, `scripts` (≤ 60 pernyataan per bagian), `warnings`, `meta`. Galat `{"error": {code, message}}` dengan kode HTTP yang sesuai; `POST /api/v1/plan` tetap ada sebagai format lama. Skrip memakai `takeoff(h)`, `goto(x, z, y)`, `speed(v)`, `spray("on"/"off")`, `hover(s)`, `pickup()`, `drop()`, `land()`; isi ulang berupa terbang ke H dan `land()`. Server memakai FastAPI dengan OpenAPI di `/docs` (`docs/asumsi.md` butir 27).

Status (2026-12-12): skrip keempat dunia uji (`sawah`, `lahan`, `kota`, `acak`) lolos `parse()` simulator dan dijalankan dengan runner headless simulator; skor resmi sebagai satu run (semua bagian) memakai kode skor simulator. Tanpa angin: sawah 98, lahan 99, kota 98, acak 97 (semua gold; rumus skor kontrak v0.2.2, `docs/hasil_integrasi.md`). A sekarang mengirim angin run (`params.wind`) dan peta dosis untuk replan (`params.progress`), dan simulator membuat jeda isi air/ganti baterai di H. Uji ujung-ke-ujung gateway A → perencana B → run headless pada 10 petak sawah acak: semua selesai (skor 79–92 pada angin 4,5 m/s, 97–98 tenang). Pada 24 calon petak sawah + lahan, perencana klasik: tenang skor sawah rata-rata 91,9, angin 4,5 m/s 86,1, semua selesai, 0 tabrakan (`experiments/results/rl/rl_vs_klasik_angin.md`). Uji lewat peramban (`docs/angin.md`): dua run sawah dengan angin acak 4,5 m/s dan 1,1 m/s, skor resmi gateway 94 dan 97 (emas), cakupan 100 % dan 99 %, 0 tabrakan; baterai berlanjut antar skrip dan jeda di H berjalan. Editor tidak mengirim `params.planner`; B menambah bawaan server `DRONELAB_PLANNER=rl` untuk uji. Run RL M3 sawah di peramban: 3 run sah, skor resmi 90, 89 dan 79 (angin 3,2 / 4,7 / 10,9 m/s), tanpa tangki kosong dan tanpa tabrakan; M3 lahan 85 (6,3 m/s); M4 kota 94 dan acak 89 (7,4 m/s). Satu run RL lain tidak sah karena alat uji menjalankan bagian berikutnya sebelum bagian sebelumnya selesai (diselidiki dari telemetri, `docs/angin.md`). Bawaan tetap planner klasik.

Status kontrak v0.3 (2026-12-15): B juga merencanakan **M5 inspeksi** (`/plan` `m5_inspeksi`, metode `inspect`): titik foto per panel fasad dan per deteksi, graf transit di pita aman 3–8 m dengan collider peta 3D, `goto` + `rotate` untuk arah hadap (`docs/m5_inspeksi.md`). Di 24 dunia simulator skor 99–100, jarak aman 0,95–0,99, 0 tabrakan. **Replan M4 dan M5** dari `params.progress` (metode `replan`) menyusun rute dari posisi drone untuk paket atau panel yang tersisa, dengan tembakan dekat untuk deteksi yang belum ditandai atau ragu dan batas baterai yang membuang panel lebih dulu: 20/20 dan 48/48 run selesai di simulator (`docs/replan.md`). Uji peramban: M5 gedung dengan rencana ulang di tengah run skor resmi 99, M4 kota dengan rencana ulang 94. RL M5 (urutan titik foto, `rl_inspection-v1-s0`) tidak mengalahkan urutan klasik dan dijaga pengaman biaya graf, jadi bawaan tetap klasik (`docs/rl.md` Tahap 6).

**Jalur pembelajaran (RL, `docs/rl.md`).** Sebagai tambahan, urutan lajur M3 dan urutan paket M4 dapat dipilih kebijakan RL beku (`params.planner = "rl"`, inferensi numpy). Kebijakan M3 `rl_coverage-v3-s2` dilatih di lingkungan berangin yang lulus uji paritas dengan simulator, dengan reward = perkiraan skor resmi M3, dan dipakai hanya bila perkiraan skornya lebih tinggi dari urutan klasik. Hasil skor resmi pada 75 kasus (24 petak + lahan × tenang, 3 m/s, 4,5 m/s): rata-rata +0,2 poin terhadap klasik (13 lebih baik, 4 lebih buruk), sama saat tenang. Ini bukan keunggulan yang meyakinkan; perencana klasik tetap bawaan.

**Batas ruang lingkup.** B tidak memiliki fisika, PID, atau mesin misi drone (milik A di `src/`). B menghasilkan rute dan skrip; eksekusinya oleh `commander` simulator. Lintasan di sekitar rintangan memakai lompatan naik-seberang-turun (`integration/obstacles.py`), bukan A* atau RRT*; perencana jalur berbasis graf seperti itu tidak termasuk pekerjaan B saat ini. Rute M4 dimiliki B; aturan rute C tetap sebagai cadangan (`docs/selaras_c.md`).

**Dengan skenario inspeksi (C).** Satuan dan sistem koordinat sama (meter, y-up, `(x, z)`). Inspeksi dapat memakai kerangka yang sama dengan menambah subkelas `Planner` (misalnya orbit bangunan atau lintasan titik pandang) dan mendaftarkannya di pabrik; modul geometri, metrik, dan penerjemah skrip dapat dipakai ulang. Saat ini skenario selain spray dan pengiriman ditolak dengan kode `unsupported_scenario`. Daftar pertanyaan koordinasi ada di `docs/review_silang.md`.

## 9. Jadwal dan Pembagian Kerja

Jadwal mengikuti panduan (20 hari; dapat disesuaikan dengan tenggat sebenarnya).

| Tahap | Hari | Isi | Status |
|---|---|---|---|
| 1 Persiapan dan kesepakatan | 1–2 | format JSON, struktur, spesifikasi | selesai |
| 2 Kerangka bersama | 3–4 | `Planner`, pabrik, geometri, metrik, visualisasi, tes | selesai |
| 3 Coverage | 5–8 | baseline, optimasi, isi ulang tangki | selesai (dekomposisi sel belum) |
| 4 Routing/VRP | 9–12 | NN, Clarke-Wright + 2-opt, kendala baterai | selesai (jendela waktu belum); pembanding OR-Tools dijalankan, setara dengan usulan |
| 5 Integrasi | 13–14 | server HTTP, skrip simulator | selesai; replay headless, uji gateway A → B → run headless, dan uji peramban M3 dan M4 (skor 79–97) (`docs/hasil_integrasi.md`, `docs/angin.md`) |
| 6 Evaluasi | 15–17 | CSV, tabel, grafik, analisis | selesai |
| 7 Penulisan | 18–20 | proposal B, README, review silang | proposal dan README selesai; review silang menunggu A dan C |
| Lanjutan R1–R10 | – | RL urutan, angin, replan, jeda di H | selesai; kebijakan beku `rl_coverage-v3-s2` dan `rl_delivery-v1-s0` (`docs/rl.md`) |

Pembagian kerja: **B** (bagian ini) memegang kerangka perencana, coverage, routing, adaptor skrip, eksperimen. **A** memegang mesin misi, gateway, format JSON/WebSocket, sistem skor, dan parameter simulasi. **C** memegang persepsi dan skenario inspeksi. Sambungan antarperan dirinci di `docs/review_silang.md`.

## 10. Risiko dan Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Format data tidak cocok dengan A | misi ditolak atau skrip salah | skema JSON dan contoh di `docs/contoh_integrasi/`; validasi masukan; tes integrasi; sepakati dengan A |
| Angka dosis/baterai di model berbeda dari simulator | penghematan coverage bisa bergeser | model dosis meniru `src/agri.js` (`core/simdose.py`) dan diuji paritas dengan replay simulator (tanpa angin semua lulus, berangin 53/53 dalam 5 poin cakupan dan 10 % waktu); konstanta dicek terhadap `sim-params.json` (`rl/simparams.py`) |
| Skrip tidak diterima simulator (batas 60 pernyataan) | lahan besar gagal dijalankan | skrip dipecah otomatis per sortie; replay headless menerbangkan semua bagian dalam satu run dengan baterai dan tangki berlanjut |
| Angin dan hembusan di peramban berbeda dari uji headless | skor di peramban bisa lebih rendah | perencana menerima `params.wind`; cakupan dihitung sebagai harapan di bawah hembusan acak; uji dengan beberapa seed hembusan; uji peramban M3 dan M4 pada angin 1–11 m/s, skor 79–97 |
| VRP lambat untuk node besar | waktu tunggu lama | perbaikan lokal dibatasi waktu (20 detik); 60 node selesai sekitar 1,2 detik |
| Lahan non-konveks atau berintangan | rencana kurang bagus | pemindaian garis sudah menangani polygon cekung; dekomposisi sel disimpan sebagai pekerjaan lanjutan |
| Pembanding utama bukan OR-Tools | klaim "dekat optimal" lebih lemah | gap dilaporkan terhadap Simulated Annealing dengan jelas; OR-Tools 20 s dijalankan sebagai pembanding tambahan (setara, bagian 3a analisis) |
| Seed coverage kurang variatif | simpangan baku kecil, tidak mewakili dunia nyata | dicatat sebagai keterbatasan; tambah bentuk lahan dan rintangan bila ada |
| Waktu terbatas | fitur tertunda | prioritas: baseline dan satu metode usulan per skenario (sudah tercapai) |

## 11. Daftar Pustaka

[1] M. Galceran dan M. Carreras, "A survey on coverage path planning for robotics," *Robotics and Autonomous Systems*, vol. 61, no. 12, hlm. 1258–1276, 2013.

[2] H. Choset dan P. Pignon, "Coverage path planning: The boustrophedon cellular decomposition," dalam *Field and Service Robotics*, Springer, 1998, hlm. 203–209 (prosiding 1997).

[3] H. Choset, "Coverage for robotics – A survey of recent results," *Annals of Mathematics and Artificial Intelligence*, vol. 31, hlm. 113–126, 2001.

[4] P. Toth dan D. Vigo (ed.), *Vehicle Routing: Problems, Methods, and Applications*, edisi ke-2, SIAM, 2014.

[5] G. Clarke dan J. W. Wright, "Scheduling of vehicles from a central depot to a number of delivery points," *Operations Research*, vol. 12, no. 4, hlm. 568–581, 1964.

[6] D. J. Rosenkrantz, R. E. Stearns, dan P. M. Lewis II, "An analysis of several heuristics for the traveling salesman problem," *SIAM Journal on Computing*, vol. 6, no. 3, hlm. 563–581, 1977.

[7] G. A. Croes, "A method for solving traveling-salesman problems," *Operations Research*, vol. 6, no. 6, hlm. 791–812, 1958.

[8] S. Kirkpatrick, C. D. Gelatt Jr., dan M. P. Vecchi, "Optimization by simulated annealing," *Science*, vol. 220, no. 4598, hlm. 671–680, 1983.

[9] T. Lozano-Pérez dan M. A. Wesley, "An algorithm for planning collision-free paths among polyhedral obstacles," *Communications of the ACM*, vol. 22, no. 10, hlm. 560–570, 1979.

*Catatan: rincian volume dan halaman diperiksa lewat pencarian web pada tahap penulisan; mohon cek ulang dengan sumber asli sebelum dikumpulkan. Rujukan [2] diterbitkan dalam buku prosiding tahun 1998 untuk konferensi 1997.*
