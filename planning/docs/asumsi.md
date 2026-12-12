# Asumsi & Penyimpangan dari Panduan (Tugas B)

Sumber fakta: keterangan pemilik simulator + contoh konfigurasi dunia. Tanda **[ASUMSI]** = belum terverifikasi.

## Konvensi
- Satuan meter. Sumbu tegak **y** (y-up). Bidang datar **(x, z)**. Origin (0, 0) = pad H (depot, titik isi ulang).
- Waypoint: `{x, y, z, action, arg, t}` — `y` = ketinggian (di panduan awal `z` = tinggi).
- Baterai persen 0–100, awal 100, tidak turun di darat. Drain terbang = `(drain_idle + drain_speed·v + drain_kg·kg) × drain_mul` %/s (0,05 / 0,02 / 0,05; `drain_mul` = 1,0).
- Tangki liter (bawaan 200 L), `flow` 10 L/s. Lebar semprot = `clamp(0,8·y, 2, 7)` m. Dosis sel = `flow / (lebar × v)`; rentang benar 0,4–1,2 (**[ASUMSI]** satuan L/m²).
- Ketinggian bukan konstan: spray bagus 3–8 m, kecepatan ≤ 4 m/s; batas atas 50 m. Tinggi cruise pengiriman 20 m = pilihan kita, bukan aturan sistem. Lewat `POST /plan` batas ini diambil dari `params.limits` gateway (`spray_env`, `max_speed`, `near_alt`).
- Aksi simulator: `takeoff, goto, speed, spray(on/off), pickup, drop, hover, land, return_home`. `refill` = penanda perencana (mendarat di H lalu isi tangki); tidak menjadi perintah karena tangki terisi otomatis saat mendarat di H.

## Penyimpangan dari file panduan (sudah diberitahukan & disetujui)
| Panduan | Dipakai |
|---|---|
| `z` = tinggi | `y` = tinggi; polygon memakai `[x, z]` |
| `depot` di JSON | tetap (0, 0); field `depot` opsional |
| `battery: 1200`, `tank_capacity: 10` | persen 0–100; liter (200) |
| `swath_width` tetap | turunan ketinggian |
| `vehicles`, `demand`, `tw` | satu drone, satu paket per terbang (1,5 kg), `tw` opsional/ditunda |
| VRP Clarke-Wright | masalah = urutan pasangan pickup→drop dengan batas baterai; Clarke-Wright disesuaikan (kendala = baterai, bukan kapasitas muatan), lihat butir 17–24 |
| Pembanding OR-Tools | OR-Tools tidak terpasang/tak bisa dipasang; pembanding sendiri: eksak (n ≤ 8) atau Simulated Annealing, model biaya sama (butir 23) |
| Plan: waypoints, routes, metadata | + `metrics` (diisi `solve()`) |
| Problem: scenario, area, nodes, constraints | + `depot`, `zones` (`no_spray`, `no_fly`) |
| Struktur folder Bagian 7 | + `core/viz.py`, `coverage/coverage_planner.py`, `routing/routing_planner.py`, `routing/model.py`, folder `integration/` (adapter, server, client) |

## Asumsi eksplisit (belum terverifikasi)
1. Baterai **bisa diisi ulang** (dikonfirmasi pemilik simulator): `battery_recharge_at_depot=True` (bawaan). **[ASUMSI]** pengisian terjadi di H pada aksi `refill` (bersama isi tangki) dan instan. `energy` = total % baterai terpakai selama misi (bisa > 100 bila banyak sortie); pelanggaran baterai = baterai < 0 dalam satu sortie.
2. `bounds: 100` bukan pagar keras (contoh drop di z = −125).
3. `field.y: 0.8` bukan ketinggian terbang. `noFly` = kotak 2D di semua ketinggian. `wind` diabaikan.
4. Jalur mulai dari tanah di H; kecepatan konstan = `speed` (dikoreksi tahap 3: transit sebenarnya memakai `max_speed`, lihat butir 7); takeoff/pickup/drop/refill instan.
5. Sel di tepi lahan yang tidak penuh dipotong sesuai batas lahan; coverage dihitung per sel (`cell` = 2 m).
6. `pickup` berargumen bobot (kg); `payload_kg` bawaan 1,5.

## Tambahan Tahap 3 (coverage)
7. **Kecepatan bisa diatur dengan `speed(v)` (dikoreksi tahap 3, B4).** Simulator punya perintah `speed(v)` (0,5–8 m/s) yang membatasi kecepatan datar `goto` berikutnya dan direset di awal tiap skrip; tanpa `speed()` drone terbang hingga 8 m/s. Envelope semprot dinilai dengan kecepatan 3D ≤ `spray_env.speed_max` (4). Karena itu planner memakai kecepatan semprot `min(4, speed_max − 0,5)` = **3,5 m/s** (selisih 0,5 karena `goto` sedikit melampaui batas), menyisipkan `speed(3.5)` sebelum `spray("on")` pertama tiap sortie dan `speed(max_speed)` setelah `spray("off")` terakhir. Model dosis dan metrik memakai 3,5 m/s. Pengiriman memakai `max_speed` (8 m/s). Hasil replay: 100 % waktu semprot di dalam envelope (sebelumnya 34 %).
8. **Zona no_spray** diperluas setengah lebar semprot + 0,05 m saat memotong lajur, supaya tepi semprotan tidak masuk zona. Konservatif: sel di dekat zona bisa tidak tersemprot (coverage < 100 %). Aturan sebenarnya di simulator belum diketahui.
9. **Penempatan lajur:** jarak tepat selebar semprot (tanpa tumpang tindih agar dosis tidak berlipat); kelebihan lebar dibagi di kedua tepi.
10. **Refill:** terbang lurus ke H pada ketinggian semprot, `land`, `refill`, `takeoff`, lalu kembali ke titik terakhir. Cadangan tangki 2 %. Zona `no_fly` tidak dihindari pada skenario spray (dilaporkan sebagai pelanggaran).
11. **Pemilihan metode usulan:** semua kombinasi (sudut x ketinggian x urutan) dievaluasi penuh; rencana baseline ikut sebagai kandidat. Kriteria: tanpa pelanggaran -> coverage >= 98 % -> dosis benar >= 95 % -> energi terkecil -> belokan. Ambang 98/95 adalah **ASUMSI** (bobot sistem skor belum diketahui; pemilik meminta tetap memakai asumsi ini untuk sementara).
12. **Baseline:** sudut 0°, ketinggian & kecepatan tetap dari `constraints`, urutan lajur z kecil -> besar; refill & zona no_spray tetap ditangani agar perbandingan adil.
13. Dekomposisi sel (`cell_decomp.py`) belum dibuat; lahan cekung ditangani oleh pemindaian garis (diuji dengan polygon huruf U), tanpa rintangan di dalam lahan selain zona no_spray.
14. Pembangun sapuan belum memeriksa baterai di tengah sortie; sortie dipecah hanya karena tangki habis (tangki 200 L habis tiap ~80 m semprot). Bila tangki jauh lebih besar, baterai bisa habis lebih dulu; metrik akan melaporkannya sebagai pelanggaran baterai. **Zona no_spray:** kasus yang dikerjakan adalah persawahan; seluruh lahan harus tersemprot kecuali zona no_spray (rumah). Cara simulator menilai sel di tepi semprotan yang menyentuh zona belum diketahui, jadi aturan konservatif (zona diperluas setengah lebar semprot) tetap dipakai. **[Perlu dicek di `agri.js`]**
15. **Kasus yang dipakai: sawah polos** (tanpa zona no_spray; dikonfirmasi pemilik simulator). Dukungan zona no_spray tetap ada dan diuji, tetapi tidak dipakai di eksperimen utama (`--rumah N` untuk uji ekstra). Tanpa unsur acak, 3 seed memberi hasil identik; variasi uji berikutnya (posisi lahan/depot) ditentukan di Tahap 6.
16. **Margin dosis:** dengan kecepatan semprot tetap (3,5 m/s, butir 7), ketinggian dibatasi agar dosis nominal berada di [0,44 ; 1,08] L/m² (batas 0,4–1,2 dengan margin 10 %). Rentang ketinggian yang dicari = `spray_env.alt_min + 0,5` … `alt_max − 0,5` (3,5–7,5 m). Alasan: hitungan dosis simulator belum terverifikasi; replay tahap 3 menunjukkan cakupan "dosis tepat" simulator (33–66 %) jauh di bawah perkiraan planner, jadi model dosis/tangki perlu dikalibrasi (tahap 4).

## Tambahan Tahap 4 (routing / pengiriman)
17. **Bentuk masalah:** satu drone, satu paket per terbang (pickup -> drop), tanpa kapasitas muatan dan tanpa jendela waktu (`tw` diabaikan). Solusi = urutan node. Node = pasangan titik ambil dan titik antar; 10/30/60 node di eksperimen.
18. **Sortie & baterai:** tiap sortie mulai dari H dengan baterai penuh. Sebelum mengerjakan paket berikutnya, drone cek: sisa baterai >= (ke titik ambil + antar + pulang ke H + turun) + **cadangan 5 % [ASUMSI]**. Bila tidak cukup, drone pulang ke H, `land`, `refill`, `takeoff`, lalu lanjut. Paket yang tidak muat dalam satu baterai penuh dikerjakan juga tetapi dilaporkan sebagai pelanggaran baterai (`infeasible_nodes`).
19. **Tinggi pickup/drop (dikoreksi tahap 3, B3):** simulator hanya menerima `pickup()`/`drop()` bila drone di y ≤ `near_alt` (3 m) dan dekat titiknya. Planner terbang di cruise (20 m) sampai di atas titik, turun ke tinggi layanan `min(1,5, near_alt/2)` m, melakukan aksi, lalu naik lagi ke cruise. Jarak dan energi turun-naik (4 × (cruise − tinggi layanan) per paket, dengan/tanpa muatan) ikut dihitung di model rute dan sama dengan simulasi metrik. Hasil replay kota/acak: paket terantar, skor 100.
20. **noFly:** dihindari pada skenario delivery lewat graf visibilitas (sudut zona digeser 1 m ke luar) + Floyd-Warshall. Titik ambil/antar di dalam zona noFly ditolak dengan `ProblemError`. noFly = kotak 2D di semua ketinggian (terbang di atasnya tidak dihitung).
21. **Biaya:** objektif = total jarak (termasuk naik/turun tiap sortie dan pulang ke H), pemutus seri = energi. Rumus energi sama dengan `core.metrics.simulate` (diuji sama).
22. **Metode:** baseline Nearest Neighbor; konstruktif Clarke-Wright (satu rute = satu sortie; penghematan `s(i,j) = d(drop_i,H) + d(H,pickup_j) - d(drop_i,pickup_j)`; gabung bila masih muat satu baterai); usulan = Clarke-Wright + 2-opt + Or-opt (first-improvement, batas waktu 20 s).
23. **Pembanding:** OR-Tools tidak bisa dipasang di sini. Gap dihitung terhadap pembanding sendiri dengan model biaya yang sama: enumerasi eksak untuk n <= 8, selain itu Simulated Annealing 20 s dari solusi Clarke-Wright ("terbaik yang ditemukan", bukan bukti optimal). Angka gap **bukan** gap terhadap OR-Tools.
24. **Pembangkit instans eksperimen [ASUMSI]:** titik ambil acak x in [-40,40], z in [-20,20]; titik antar acak x in [-80,80], z in [-140,-20] di luar noFly; satu zona noFly (-60,-72)-(-36,-48); meniru contoh konfigurasi dunia. Berbeda dengan coverage, tiap seed menghasilkan instans berbeda.
25. **Pengecekan pengiriman:** `unserved` = node yang tidak memiliki pasangan pickup lalu drop dalam radiusnya; `double_pickup` = pickup saat masih membawa paket. Keduanya harus 0.

## Tambahan Tahap 5 (integrasi)
26. **Endpoint (dikoreksi tahap 2):** planner menjalankan `POST /plan` (kontrak gateway v0.2.1) di port **8001**; `POST /api/v1/plan` tetap ada sebagai format lama. Gateway (8000) memanggil `http://localhost:8001/plan`. Lihat `README.md`.
27. **Server FastAPI (B7; diubah 7 Des 2026, menggantikan keputusan 6 Des "tanpa FastAPI"):** server `/plan` memakai FastAPI + Uvicorn dengan versi yang sama dengan gateway A (`fastapi~=0.165`, `uvicorn[standard]~=0.54`), sehingga ada OpenAPI dari planner sendiri (`/docs`, `/openapi.json`) dan tumpukan yang sama dengan `backend/` dan `llm/`. Isi permintaan sengaja dibaca mentah dan diteruskan ke `plan_gateway` / `plan_response`, bukan divalidasi model Pydantic, agar kode dan pesan galat kontrak (`{"error": {code, message}}`, 400/404/405/413/422/500/504) tetap sama persis; perencanaan berjalan di threadpool. Antarmuka `create_server` / `serve_in_thread` dipertahankan (soket diikat dulu lalu diberikan ke Uvicorn), jadi uji HTTP lama dan `npm run dev:all` tidak berubah. Kesesuaian kontrak tetap diuji terhadap skema beku `backend/contracts/schemas/PlanResponse.json` dan model Pydantic gateway. Server hanya mendengarkan 127.0.0.1 secara bawaan dan tanpa autentikasi (pengembangan).
28. **Format skrip** mengikuti `COMMANDS` di `src/dsl.js` (jawaban pemilik proyek): `takeoff(h)`, `goto(x, z, y)`, `spray("on"|"off")`, `pickup()`, `drop()`, `land()`; tanpa komentar. Maksimal **60 pernyataan** per skrip; bila lebih, rencana dipecah per sortie ke `scripts` dan diberi peringatan. **[Belum diketahui]** apakah keadaan simulator (posisi, tangki, baterai) berlanjut antar skrip. Tiap bagian berakhir mendarat di H; `speed()` diulang tiap bagian karena kembali ke bawaan.
29. **Isi ulang:** tidak ada perintah `refill`; planner menerbangkan drone ke H tepat (0, 0) lalu `land()` agar masuk radius isi ulang otomatis (3 m). **[ASUMSI]** pendaratan di H juga mengisi baterai (dikonfirmasi baterai bisa diisi ulang, mekanismenya belum diketahui).
30. **Config simulator hanya punya satu paket** (`mission.pickup/drop` tunggal), jadi dari `config` selalu 1 node. VRP banyak node hanya lewat format `mission` asli (`nodes`). Format banyak paket di config simulator belum ada.
31. **Batas peta:** `bounds` hanya dipakai untuk peringatan (titik di luar ±bounds); contoh drop di z = −125 melewati bounds 100, jadi tidak ditolak.
32. `field.y` (0,8) dan `scene` diabaikan oleh perencana (rintangan scene dibaca terpisah, butir 35). `config.wind` diabaikan karena peramban mengundi angin tiap run; angin hanya dipakai bila dikirim sebagai `params.wind` (butir 41). Skenario selain spray/pengiriman (inspeksi) ditolak dengan kode `unsupported_scenario`. *(dikoreksi tahap 4)*
33. **Pengujian end-to-end baru dengan pemutar ulang buatan sendiri** (`tests/test_integration.py` membaca ulang skrip dengan aturan DSL di atas dan mencocokkan jarak & liter dengan metrik). Skrip belum dijalankan di simulator sungguhan; contoh skrip di `docs/contoh_integrasi/` perlu ditempel dan dicoba di editor skrip simulator. **Dikoreksi tahap 4:** skrip kini dijalankan dengan kode simulator sendiri (`parse()` + `runHeadless`) lewat `experiments/replay_worlds.py`; hasil di `docs/hasil_integrasi.md`.

## Tambahan Tahap 6 (eksperimen)
34. **Variasi seed coverage (disetujui pemilik proyek):** pada sawah polos tiap seed menggeser lahan (jarak dari depot 30–60 m, geser samping ±20 m; ukuran tetap). Ini hanya mengubah jarak transit, bukan pekerjaan penyemprotan, sehingga simpangan baku kecil dan tidak mewakili ketidakpastian dunia nyata. Hasil tanpa variasi (3 seed identik) tetap disimpan di `coverage_results.csv`.
35. **Jumlah ulangan (disetujui):** 5 seed (panduan: minimal 3). Routing memakai instans acak berbeda per seed (butir 24); seed 0–2 sama dengan eksperimen Tahap 4.
36. **Ablasi:** `sudut_saja` = usulan tanpa mengubah ketinggian (4 m); `tinggi_saja` = usulan dengan sudut tetap 0°; routing: `nn_ls` = perbaikan lokal dimulai dari Nearest Neighbor. Opsi baru `angles` pada metode boustrophedon untuk memberi daftar sudut eksplisit.
37. **Gap routing (disetujui; ditulis jujur sebagai gap terhadap SA, bukan OR-Tools)** terhadap Simulated Annealing 20 s dari solusi Clarke-Wright (bukan OR-Tools); gap negatif berarti metode menemukan rute lebih pendek daripada pembanding.

## Tambahan setelah Tahap 7
38. **Modul OR-Tools (`routing/ortools_solver.py`) sudah dijalankan (2026-12-12, ortools 9.15).** Hasil di `experiments/results/routing_results_ortools.csv` dan `docs/analisis_eksperimen.md` bagian 3a. (Catatan lama: dulu lingkungan kerja tidak punya `ortools`.) Model: satu sortie = satu kendaraan, dimensi energi berkapasitas baterai - cadangan, pencarian PATH_CHEAPEST_ARC + GUIDED_LOCAL_SEARCH. Biaya akhir dihitung ulang dengan `RoutingInstance.cost`. Gap di tabel utama tetap terhadap Simulated Annealing; OR-Tools dilaporkan sebagai pembanding tambahan.

## Rintangan (tahap 3)

35. **Sumber rintangan** mengikuti `src/colliders.js`: dunia buatan (lahan, acak) memakai `buildings`, `obstacles`, `trees`, `solids` dari config; peta realistis (sawah, kota) hanya memakai kotak `colliders` dari `public/scenes/<scene>/scene.json` (yang tingginya < 0,3 m diabaikan, seperti simulator). Folder scene bisa diganti dengan env `DRONELAB_SCENES`.
36. **Ukuran aman:** collider gedung bisa lebih tinggi dari `h` sampai 3 m (atap/kanopi ruko) dan diberi cadangan 0,5 m ke samping. Drone = bola 0,5 m; jarak aman datar 1,0 m (simpangan saat `goto`), 0,3 m saat naik/turun tegak; jarak aman tegak 1,0 m, dan lompatan 2 m di atasnya.
37. **Cara menghindar:** pasca-proses waypoint. Segmen yang menabrak diganti lompatan naik tegak, seberang, turun tegak. Pada lajur semprot hanya bagian terhalang yang dilompati dan semprot dimatikan selama lompatan. Tinggi lompatan dinaikkan sampai ketiga potongannya bebas (mis. tajuk pohon di atas ketinggian terbang). Bila tidak mungkin (di atas 50 m atau di kolom turun-naik) jalur dibiarkan dan diberi peringatan. Metrik dihitung ulang untuk jalur hasilnya. Replay: 0 tabrakan di keempat dunia (sebelumnya sawah menabrak pohon dekat H).

## Model semprot simulator dan replay (tahap 4)

38. **Mode `spray_model = "sim"`** (diisi `apply_limits` untuk `/plan` semprot): cakupan, dosis, pemborosan dan tangki dihitung dengan tiruan `src/agri.js` (`core/simdose.py`): grid sel `cell`, lingkaran jatuh `swath(y)/2 + 0,35·cell`, dosis tepat di `[lo, hi]·cell²`, sampel 10 Hz, tangki 200 L / 10 L/s. Format `mission` lama tanpa kunci ini tetap memakai model lebar sapuan.
39. **Profil kecepatan `goto`** dari jejak replay: semprot mulai saat drone ~1,5 m/s, naik ke `speed()` dengan τ 0,5 s, rem ~4 m/s² sampai ~1 m/s. Model rata-rata ini meleset ±2 poin cakupan dari skor resmi.
40. **Bentuk lajur (dari percobaan replay, bukan dari dokumen):** jarak lajur 0,7/0,75/0,8 × diameter lingkaran jatuh, ancang-ancang 12 m (dipendekkan ke 8/4 m atau dibuang bila terhalang/di luar peta), ujung di tepi noSpray dipendekkan 0,35 m, diam 1 s sebelum menyemprot setelah lompatan, lajur tidak dipotong untuk isi ulang bila muat satu tangki. Pencarian: ketinggian × faktor jarak × sudut (0°/90° untuk lahan persegi) × geser lajur (0, 1/3, 2/3).
41. **Angin (`params.wind`, opsional):** `{speed, dir}` dengan konvensi simulator (`dir` = arah tiup). Lajur digeser melawan hanyutan `tinggi/4 × speed`; dorongan hembusan dan perlambatan melawan angin (`src/flight.js`) **tidak** ditiru, jadi dengan angin model B terlalu optimis (lahan: 100% vs resmi 90%). Gateway belum mengirim angin (permintaan ke A).
42. **Skor gabungan M3 multi-bagian** dihitung dengan menyambung log sampel tiap bagian lalu `replayAgri`/`agriSummary` simulator; baterai tidak dibawa antarbagian di replay headless. **[Belum diketahui]** apakah peramban membawa baterai antarbagian.

## Penyelarasan dengan C (tahap 5)

43. **Pemilik rute (K2):** B untuk M3 dan M4; aturan rute C cadangan. Ketinggian `pickup`/`drop` sama (1,5 m); ketinggian jelajah dan cara pulang berbeda dengan sengaja (B: 20 m + lompatan, `goto(0,0)` + `land()`; C: 35 m, `return_home()`). Uji dan permintaan ke C di `docs/selaras_c.md`.
44. **`params.op` sumber kebenaran aksi waypoint:** enum `action` kontrak tidak punya `pickup`/`land`; B mengirim pickup sebagai `hover` + `params.op = "pickup"`. Konsumen waypoint (C) harus membaca `params.op` atau memakai `script`.

## Lingkungan RL dan model waktu (tahap 6)

45. **Model waktu (dikoreksi tahap 6, diukur terhadap simulator):** naik/turun dibatasi 3 m/s (`goto`), 2,5 m/s (`takeoff`), 1,5 m/s (`land`); M3 memakai `speed(3.5)` hanya selama penyemprotan tiap sortie dan `transit_speed` (8 m/s) di luar itu; tiap `goto` menambah 0,35 s + 2,5 s per 180° belok (dipas dari replay, `docs/rl.md` R3). **Energi tidak ikut dikoreksi**: tetap jarak 3D / kecepatan semprot, agar sama dengan biaya `RoutingInstance` (penyederhanaan, baterai M4 akhir 90–91% di skor resmi).
46. **Waktu M4 yang dinilai** = sampai `drop()` terakhir berhasil (`metrics["time_to_last_drop"]`); misi simulator selesai di situ (`src/missions.js`). `stats.est_time_s` tetap waktu sampai mendarat di H.
47. **Sel noSpray tersemprot** dihitung per sel di `core/simdose.py` (sebelumnya selalu 0 karena dosis zona tidak masuk grid). Rencana klasik keempat dunia tidak berubah.
48. **sim-params.json (A15):** konstanta planner (lebar semprot, jatuh semprot, jari-jari sel, laju baterai, ketinggian maks, 60 pernyataan) dicek sama (`rl/simparams.py`). Belum dipakai planner: `delivery.zone_margin` 1,5 m (jalan memutar noFly memakai 1,0 m; skor resmi 0 s di zona) dan `spray.refill_radius` 5 m (planner mendarat tepat di H).
49. **RL (usulan K5, `docs/rl.md`):** RL memilih urutan lajur/paket saja; geometri dan aturan keselamatan dari planner klasik. Dunia M4 simulator hanya satu paket, jadi pada kota/acak urutan RL = klasik.
50. **Bobot RL beku** `rl_coverage-v1-s0` dan `rl_delivery-v1-s0` (seed 0, hash di `models/*.json`) diperiksa saat dimuat; inferensi numpy deterministik, jadi replay berulang identik. Skor resmi RL tidak lebih baik dari klasik (`docs/rl.md` R9), sehingga default `params.planner` tetap klasik.
51. **Capit otomatis M4 (perubahan Peran A, branch `feature/visual-semprot-paket`):** `pickup()`/`drop()` memicu manuver `src/grab.js` (turun dari 1,5 m ke ~0,2 m, menjepit/melepas 0,45 s, pickup naik lagi) dan skrip menunggu manuver selesai. Diukur dari replay headless pada rute yang sama dengan dan tanpa capit: **pickup +3,06 s, drop +2,72 s** (`core/metrics.py` `GRAB_S`); baterai selama manuver dihitung seperti melayang, juga di `RoutingInstance` agar cek baterai sortie sama dengan metrik. Waktu ini dihitung bila simulator di repo punya capit (`src/grab.js` ada) atau planner dipakai tanpa `src/`; env `DRONELAB_SIM_GRAB=1/0` memaksa. Dengan capit, selisih waktu sampai drop model vs simulator 1,4–2,1 s (≤ 4%), sama seperti sebelum ada capit. Rute dan skrip tidak berubah: ketinggian layanan 1,5 m tetap diterima. Zona noFly M4 dihapus A (`mission.noFly = []`); kasus paritas pelanggaran noFly kini memakai dunia uji sendiri (peta kota + satu zona uji, `rl_parity.nofly_test_world`).

## Target acak per run (main d7d31b9)
52. **Undian target milik gateway/simulator.** `/plan` memakai config run apa adanya (sawah: `field`/`noSpray` hasil undian; M4: `parcels`). Planner tidak mengundi; `integration/picks.py` hanya menyalin aturan `src/fieldpick.js`/`src/parcelpick.js` untuk uji semua calon tanpa gateway. Dunia tanpa undian (dipanggil dengan `variant` saja) tetap memakai `field`/`pickup`/`drop` berkas dunia.
53. **M4 berurutan, tanpa isi ulang baterai.** Simulator menerima paket berikutnya saja dan tidak punya pengisian baterai di H (tidak ada kode isi ulang di `src/`), dan misi selesai saat drop terakhir. Planner tidak mencari urutan dan tidak membuat sortie baru; bila baterai diperkirakan habis, rute tetap dikirim utuh dengan peringatan "mulai paket N" (keputusan bersama 11 Des).
54. **Helipad atap (`y` titik antar).** Kaki menuju/dari titik ber-`y` terbang pada `max(cruise, y + ROOF_CLEAR)` (ROOF_CLEAR = 5 m, ASUMSI), naik/turun tegak di ujung kaki, layanan di `y + 1,5 m` (aturan simulator: tinggi di atas permukaan titik ≤ 3 m). Model jarak/energi menghitung naik-turun itu dan tetap sama dengan metrik (`tests/test_random_targets.py`).
55. **Arah hadap sebelum lajur.** `goto` simulator memutar badan sambil maju bila target > 3 m dan selesai bila < 1 m dan < 1,2 m/s, jadi drone yang tiba dengan arah hadap lain berbelok 0,9-1,5 m dari garis lajur. Planner menelusuri yaw yang diperkirakan (0 = -Z, searah jarum jam; goto jauh berakhir menghadap arah terbangnya) dan menyisipkan `rotate(delta)` bila selisih > 8°. Diukur pada petak 14: cakupan resmi 84,5% → 98,8%.
56. **Titik ancang-ancang di bawah tajuk** tidak dipakai (kolom tegak di atasnya harus bebas sampai 50 m), karena lompatan rintangan turun tegak ke titik itu; dulu lompatan gagal dan segmen dibiarkan menembus batang pohon (petak 09, 18, 22, 23 menabrak).

