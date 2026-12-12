# Review Silang dan Checklist Akhir — Modul B

Dokumen ini menyiapkan bahan koordinasi dengan A (infrastruktur) dan C (persepsi/inspeksi), serta checklist akhir dari panduan (Bagian 12). Kolom "Status" memuat apa yang sudah terjadi, bukan yang diharapkan. Diperbarui 2026-12-12: kolom "Yang perlu dikonfirmasi A" memuat jawaban yang sudah ada di kode A; yang ditandai **terbuka** belum terjawab.

## 1. Untuk A (infrastruktur): yang perlu dicek
| # | Topik | Yang sudah ada di B | Yang perlu dikonfirmasi A |
|---|---|---|---|
| 1 | Format JSON | Misi spray/delivery dan plan (`routes`, `metrics`, `metadata`) di README; contoh di `docs/contoh_integrasi/` | Terjawab: gateway mengirim `{scenario, world, goal, params}` (kontrak v0.2.1); B mengubah `config` dunia simulator menjadi misinya sendiri (`integration/adapter.py`). |
| 2 | Endpoint | **Disepakati:** `POST /plan` kontrak gateway v0.2.1 di port 8001 (`dronelab_planner/integration/server.py`); `/api/v1/plan` alias lama | Selesai (gateway memanggil `http://localhost:8001/plan`) |
| 3 | WebSocket | B tidak memakai WebSocket; hanya menghasilkan skrip | Terjawab: keadaan sesudah terbang dikirim lewat `/plan` biasa sebagai `params.progress` (peta dosis, waktu, baterai; A 24d3700) untuk replan M3 (`docs/replan.md`). |
| 4 | Metrik ke skor | `metrics` dikirim di jawaban plan (jarak, waktu, energi, coverage, dosis benar, pelanggaran) | Terjawab: skor dihitung simulator dari log run (`src/scoring.js`), bukan dari plan. M3: cakupan 40, pemborosan 20, efisiensi 20, ketinggian/kecepatan 10, tangki 10 (`src/catalog.js`); B meniru rumusnya di `core/padservice.py m3_score_estimate`. |
| 5 | Parameter simulasi | Kecepatan semprot `speed(3.5)` (≤ 4 m/s envelope, dikoreksi tahap 3); model dosis meniru `src/agri.js` (tahap 4); angka di bawah dari rancangan awal: drain 0,05 + 0,02·v + 0,05·kg %/s; tangki 200 L; flow 10 L/s; lebar semprot clamp(0,8y, 2, 7); dosis benar 0,4–1,2 | Terjawab: konstanta ada di `sim-params.json` (A15) dan dicek sama oleh `rl/simparams.py`. Di H (M3): tangki diisi bertahap, baterai diganti hanya bila < 60 % saat mendarat (A 26707f2). |
| 6 | Skrip DSL | `takeoff, goto, speed, spray, hover, pickup, drop, land`; maks 60 pernyataan per skrip; `pickup`/`drop` di 1,5 m (≤ `near_alt` 3 m) | Terjawab: baterai dan tangki berlanjut antar bagian, di runner headless A (`runHeadless` dengan beberapa bagian) dan di peramban (uji 2026-12-12: bagian 1 berakhir 72 %, bagian 2 mulai 72 %; `docs/angin.md`). |
| 7 | Misi banyak paket | Perencana mendukung `nodes` banyak | Terjawab: simulator mengundi paket per run (`mission.parcels`, `src/parcelpick.js`), diterbangkan berurutan satu per satu tanpa isi baterai di H; urutan ditetapkan simulator, jadi RL M4 tidak dipakai di sana. |
| 8 | noFly | Dihindari di delivery, dianggap kotak 2D semua ketinggian | **Terbuka:** apakah terbang di atas noFly dilarang, dan apakah tidak dihindari di spray boleh? |

## 2. Untuk C (persepsi/inspeksi): yang perlu dicek
| # | Topik | Yang sudah ada di B | Yang perlu dikonfirmasi C |
|---|---|---|---|
| 1 | Tumpang tindih | B tidak mengerjakan inspeksi; `unsupported_scenario` untuk skenario lain | Tidak ada tugas yang sama? (C = inspeksi/orbit) |
| 2 | Pemakaian ulang | Kelas dasar `Planner`/`Problem`/`Plan` + pabrik; tinggal `PlannerFactory` mendaftar perencana baru | Apakah C perlu planner jalur orbit atau titik pandang dari B, atau menulis sendiri? |
| 3 | Satuan dan koordinat | meter, y-up, bidang `(x, z)`, origin = H | Apakah sistem persepsi memakai sumbu dan satuan yang sama (terutama y-up)? |
| 4 | Aksi | Aksi plan: takeoff, spray on/off, pickup, drop, land | Aksi apa untuk inspeksi (hover, foto, arah kamera)? Perlu ditambah di adaptor skrip? |
| 5 | Metrik | `total_distance, time, energy, violations, ...` | Metrik inspeksi apa (cakupan fasad, jumlah titik terlihat)? |

## 3. Checklist akhir (panduan Bagian 12)
| Item | Status | Bukti |
|---|---|---|
| Kerangka `Planner` bersama berjalan untuk kedua skenario | selesai | `core/`, `tests/test_planner_factory.py`, `PlannerFactory.from_mission` |
| Coverage: baseline + usulan teruji | selesai | `tests/test_coverage.py`, `experiments/results/coverage_results_*.csv` |
| VRP: baseline + usulan + pembanding teruji | selesai; pembanding utama eksak/Simulated Annealing, OR-Tools 20 s sebagai pembanding tambahan (setara dengan usulan, selisih ≤ 0,13 %) | `tests/test_routing.py`, `routing_results_ablasi.csv`, `routing_results_ortools.csv`, `docs/analisis_eksperimen.md` 3a |
| Integrasi ke platform A berhasil end-to-end | selesai: `/plan` sesuai kontrak; replay headless; uji gateway A → B → run headless (10 petak); 24 petak + lahan × 3 angin; uji peramban M3 sawah: klasik 2 run (skor 94 dan 97), RL 1 run (skor 90, lewat `DRONELAB_PLANNER=rl`), 0 tabrakan | `docs/hasil_integrasi.md`, `docs/angin.md`, `experiments/results/rl/rl_vs_klasik_angin.md`, `tests/test_contract.py` |
| Hasil eksperimen (tabel + grafik) tersedia | selesai | `experiments/results/tabel_*.md`, `plots/` |
| Bagian proposal B selesai dan direview | ditulis; **review oleh A dan C belum** | `docs/proposal_B.md` |
| README dan contoh JSON lengkap | selesai | `README.md`, `docs/contoh_integrasi/` |
| Tambahan: RL urutan (R1–R10) | selesai; setara klasik (M3 berangin +0,2 poin rata-rata, 75 kasus), klasik tetap bawaan | `docs/rl.md`, `models/`, `experiments/results/rl/` |

## 4. Hal yang belum dikerjakan (jujur)
- Dekomposisi sel, jendela waktu (VRPTW), pemeriksaan baterai di tengah sortie spray (sekarang hanya peringatan).
- Planner RL lewat peramban (`DRONELAB_PLANNER=rl`) baru 1 run sah (3,2 m/s, skor 90 emas); satu run lain tidak sah karena alat uji menjalankan bagian berikutnya terlalu cepat (`docs/angin.md`). Bawaan tetap klasik.
- Uji peramban baru 2 run M3 sawah (planner klasik); M4 dan lahan belum lewat peramban.
- Penyelarasan rute dengan C: permintaan di `docs/selaras_c.md`.
- Review oleh A dan C: pertanyaan di atas perlu dijawab keduanya sebelum proposal digabung.
