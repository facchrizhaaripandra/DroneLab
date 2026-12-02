# Asumsi & Penyimpangan dari Panduan (Tugas B)

Sumber fakta: keterangan pemilik simulator + contoh konfigurasi dunia. Tanda **[ASUMSI]** = belum terverifikasi.

## Konvensi
- Satuan meter. Sumbu tegak **y** (y-up). Bidang datar **(x, z)**. Origin (0, 0) = pad H (depot, titik isi ulang).
- Waypoint: `{x, y, z, action, arg, t}` — `y` = ketinggian (di panduan awal `z` = tinggi).
- Baterai persen 0–100, awal 100, tidak turun di darat. Drain terbang = `(drain_idle + drain_speed·v + drain_kg·kg) × drain_mul` %/s (0,05 / 0,02 / 0,05; `drain_mul` = 1,0).
- Tangki liter (bawaan 200 L), `flow` 10 L/s. Lebar semprot = `clamp(0,8·y, 2, 7)` m. Dosis sel = `flow / (lebar × v)`; rentang benar 0,4–1,2 (**[ASUMSI]** satuan L/m²).
- Ketinggian bukan konstan: spray bagus 3–8 m, kecepatan ≤ 4 m/s; batas atas 50 m. Tinggi cruise pengiriman 20 m = pilihan kita, bukan aturan sistem.
- Aksi simulator: `takeoff, goto, spray(on/off), pickup, drop, hover, land, return_home`. `refill` = penanda perencana (mendarat di H lalu isi tangki), **[ASUMSI]** diterjemahkan mesin misi.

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
4. Jalur mulai dari tanah di H; kecepatan konstan = `speed`; takeoff/pickup/drop/refill instan.
5. Sel di tepi lahan yang tidak penuh dipotong sesuai batas lahan; coverage dihitung per sel (`cell` = 2 m).
6. `pickup` berargumen bobot (kg); `payload_kg` bawaan 1,5.

## Tambahan Tahap 3 (coverage)
7. **Kecepatan tidak bisa diatur** (dikonfirmasi): kecepatan semprot tetap = `constraints.speed` (bawaan 4 m/s). Penyetelan kecepatan hanya aktif bila `optimize_speed=True`. Nilai kecepatan tetap = **4 m/s** (dikonfirmasi pemilik simulator, kasus persawahan).
8. **Zona no_spray** diperluas setengah lebar semprot + 0,05 m saat memotong lajur, supaya tepi semprotan tidak masuk zona. Konservatif: sel di dekat zona bisa tidak tersemprot (coverage < 100 %). Aturan sebenarnya di simulator belum diketahui.
9. **Penempatan lajur:** jarak tepat selebar semprot (tanpa tumpang tindih agar dosis tidak berlipat); kelebihan lebar dibagi di kedua tepi.
10. **Refill:** terbang lurus ke H pada ketinggian semprot, `land`, `refill`, `takeoff`, lalu kembali ke titik terakhir. Cadangan tangki 2 %. Zona `no_fly` tidak dihindari pada skenario spray (dilaporkan sebagai pelanggaran).
11. **Pemilihan metode usulan:** semua kombinasi (sudut x ketinggian x urutan) dievaluasi penuh; rencana baseline ikut sebagai kandidat. Kriteria: tanpa pelanggaran -> coverage >= 98 % -> dosis benar >= 95 % -> energi terkecil -> belokan. Ambang 98/95 adalah **ASUMSI** (bobot sistem skor belum diketahui; pemilik meminta tetap memakai asumsi ini untuk sementara).
12. **Baseline:** sudut 0°, ketinggian & kecepatan tetap dari `constraints`, urutan lajur z kecil -> besar; refill & zona no_spray tetap ditangani agar perbandingan adil.
13. Dekomposisi sel (`cell_decomp.py`) belum dibuat; lahan cekung ditangani oleh pemindaian garis (diuji dengan polygon huruf U), tanpa rintangan di dalam lahan selain zona no_spray.
14. Pembangun sapuan belum memeriksa baterai di tengah sortie; sortie dipecah hanya karena tangki habis (tangki 200 L habis tiap ~80 m semprot). Bila tangki jauh lebih besar, baterai bisa habis lebih dulu; metrik akan melaporkannya sebagai pelanggaran baterai. **Zona no_spray:** kasus yang dikerjakan adalah persawahan; seluruh lahan harus tersemprot kecuali zona no_spray (rumah). Cara simulator menilai sel di tepi semprotan yang menyentuh zona belum diketahui, jadi aturan konservatif (zona diperluas setengah lebar semprot) tetap dipakai. **[Perlu dicek di `agri.js`]**
15. **Kasus yang dipakai: sawah polos** (tanpa zona no_spray; dikonfirmasi pemilik simulator). Dukungan zona no_spray tetap ada dan diuji, tetapi tidak dipakai di eksperimen utama (`--rumah N` untuk uji ekstra). Tanpa unsur acak, 3 seed memberi hasil identik; variasi uji berikutnya (posisi lahan/depot) ditentukan di Tahap 6.
16. **Margin dosis:** dengan kecepatan tetap 4 m/s, ketinggian dibatasi agar dosis nominal berada di [0,44 ; 1,08] L/m² (batas 0,4–1,2 dengan margin 10 %), sehingga ketinggian terpilih <= 7,0 m. Alasan: hitungan dosis simulator belum terverifikasi, jadi tidak dipilih ketinggian yang dosisnya tipis di atas batas bawah.

## Tambahan Tahap 4 (routing / pengiriman)
17. **Bentuk masalah:** satu drone, satu paket per terbang (pickup -> drop), tanpa kapasitas muatan dan tanpa jendela waktu (`tw` diabaikan). Solusi = urutan node. Node = pasangan titik ambil dan titik antar; 10/30/60 node di eksperimen.
18. **Sortie & baterai:** tiap sortie mulai dari H dengan baterai penuh. Sebelum mengerjakan paket berikutnya, drone cek: sisa baterai >= (ke titik ambil + antar + pulang ke H + turun) + **cadangan 5 % [ASUMSI]**. Bila tidak cukup, drone pulang ke H, `land`, `refill`, `takeoff`, lalu lanjut. Paket yang tidak muat dalam satu baterai penuh dikerjakan juga tetapi dilaporkan sebagai pelanggaran baterai (`infeasible_nodes`).
19. **Tinggi pickup/drop [ASUMSI]:** aksi `pickup`/`drop` dilakukan pada tinggi cruise (20 m), di pusat radius (3 m ambil, 4 m antar). Syarat tinggi di simulator belum diketahui; bila drone harus turun, tinggi itu perlu ditambahkan.
20. **noFly:** dihindari pada skenario delivery lewat graf visibilitas (sudut zona digeser 1 m ke luar) + Floyd-Warshall. Titik ambil/antar di dalam zona noFly ditolak dengan `ProblemError`. noFly = kotak 2D di semua ketinggian (terbang di atasnya tidak dihitung).
21. **Biaya:** objektif = total jarak (termasuk naik/turun tiap sortie dan pulang ke H), pemutus seri = energi. Rumus energi sama dengan `core.metrics.simulate` (diuji sama).
22. **Metode:** baseline Nearest Neighbor; konstruktif Clarke-Wright (satu rute = satu sortie; penghematan `s(i,j) = d(drop_i,H) + d(H,pickup_j) - d(drop_i,pickup_j)`; gabung bila masih muat satu baterai); usulan = Clarke-Wright + 2-opt + Or-opt (first-improvement, batas waktu 20 s).
23. **Pembanding:** OR-Tools tidak bisa dipasang di sini. Gap dihitung terhadap pembanding sendiri dengan model biaya yang sama: enumerasi eksak untuk n <= 8, selain itu Simulated Annealing 20 s dari solusi Clarke-Wright ("terbaik yang ditemukan", bukan bukti optimal). Angka gap **bukan** gap terhadap OR-Tools.
24. **Pembangkit instans eksperimen [ASUMSI]:** titik ambil acak x in [-40,40], z in [-20,20]; titik antar acak x in [-80,80], z in [-140,-20] di luar noFly; satu zona noFly (-60,-72)-(-36,-48); meniru contoh konfigurasi dunia. Berbeda dengan coverage, tiap seed menghasilkan instans berbeda.
25. **Pengecekan pengiriman:** `unserved` = node yang tidak memiliki pasangan pickup lalu drop dalam radiusnya; `double_pickup` = pickup saat masih membawa paket. Keduanya harus 0.

## Tambahan Tahap 5 (integrasi)
26. **Endpoint usulan [perlu disepakati/ditambahkan di gateway]:** `POST /api/v1/plan` pada server planner terpisah (port bawaan **8100** [ASUMSI]; gateway di 8000). Ini belum ada di spesifikasi gateway; gateway cukup meneruskan permintaan, atau memanggil `integration.adapter.plan_response` langsung bila satu proses Python.
27. **Tanpa FastAPI:** server memakai pustaka standar (FastAPI tidak terpasang di lingkungan kerja ini). Perilaku galat meniru gateway: `{code, message}`. Server hanya mendengarkan 127.0.0.1 secara bawaan dan tanpa autentikasi (pengembangan).
28. **Format skrip** mengikuti `COMMANDS` di `src/dsl.js` (jawaban pemilik proyek): `takeoff(h)`, `goto(x, z, y)`, `spray("on"|"off")`, `pickup()`, `drop()`, `land()`; tanpa komentar. Maksimal **60 pernyataan** per skrip; bila lebih, rencana dipecah per sortie ke `scripts` dan diberi peringatan. **[Belum diketahui]** apakah keadaan simulator (posisi, tangki, baterai) berlanjut antar skrip.
29. **Isi ulang:** tidak ada perintah `refill`; planner menerbangkan drone ke H tepat (0, 0) lalu `land()` agar masuk radius isi ulang otomatis (3 m). **[ASUMSI]** pendaratan di H juga mengisi baterai (dikonfirmasi baterai bisa diisi ulang, mekanismenya belum diketahui).
30. **Config simulator hanya punya satu paket** (`mission.pickup/drop` tunggal), jadi dari `config` selalu 1 node. VRP banyak node hanya lewat format `mission` asli (`nodes`). Format banyak paket di config simulator belum ada.
31. **Batas peta:** `bounds` hanya dipakai untuk peringatan (titik di luar ±bounds); contoh drop di z = −125 melewati bounds 100, jadi tidak ditolak.
32. `field.y` (0,8), `wind`, `scene` diabaikan oleh perencana. Skenario selain spray/pengiriman (inspeksi) ditolak dengan kode `unsupported_scenario`.
33. **Pengujian end-to-end baru dengan pemutar ulang buatan sendiri** (`tests/test_integration.py` membaca ulang skrip dengan aturan DSL di atas dan mencocokkan jarak & liter dengan metrik). Skrip belum dijalankan di simulator sungguhan; contoh skrip di `docs/contoh_integrasi/` perlu ditempel dan dicoba di editor skrip simulator.

## Tambahan Tahap 6 (eksperimen)
34. **Variasi seed coverage (disetujui pemilik proyek):** pada sawah polos tiap seed menggeser lahan (jarak dari depot 30–60 m, geser samping ±20 m; ukuran tetap). Ini hanya mengubah jarak transit, bukan pekerjaan penyemprotan, sehingga simpangan baku kecil dan tidak mewakili ketidakpastian dunia nyata. Hasil tanpa variasi (3 seed identik) tetap disimpan di `coverage_results.csv`.
35. **Jumlah ulangan (disetujui):** 5 seed (panduan: minimal 3). Routing memakai instans acak berbeda per seed (butir 24); seed 0–2 sama dengan eksperimen Tahap 4.
36. **Ablasi:** `sudut_saja` = usulan tanpa mengubah ketinggian (4 m); `tinggi_saja` = usulan dengan sudut tetap 0°; routing: `nn_ls` = perbaikan lokal dimulai dari Nearest Neighbor. Opsi baru `angles` pada metode boustrophedon untuk memberi daftar sudut eksplisit.
37. **Gap routing (disetujui; ditulis jujur sebagai gap terhadap SA, bukan OR-Tools)** terhadap Simulated Annealing 20 s dari solusi Clarke-Wright (bukan OR-Tools); gap negatif berarti metode menemukan rute lebih pendek daripada pembanding.

## Tambahan setelah Tahap 7
38. **Modul OR-Tools (`routing/ortools_solver.py`) ditulis tetapi BELUM dijalankan.** Lingkungan kerja tidak punya `ortools`; yang teruji baru pembangun matriks (`build_arc_data`) dan alur eksperimen tanpa OR-Tools. Model: satu sortie = satu kendaraan, dimensi energi berkapasitas baterai - cadangan, pencarian PATH_CHEAPEST_ARC + GUIDED_LOCAL_SEARCH. Biaya akhir dihitung ulang dengan `RoutingInstance.cost`. Hasil `--ortools` perlu dijalankan di komputer pemilik proyek; sampai itu dilakukan, proposal tetap menyebut pembanding = Simulated Annealing.
