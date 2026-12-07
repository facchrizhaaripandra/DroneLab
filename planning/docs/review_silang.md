# Review Silang dan Checklist Akhir — Modul B

Dokumen ini menyiapkan bahan koordinasi dengan A (infrastruktur) dan C (persepsi/inspeksi), serta checklist akhir dari panduan (Bagian 12). Kolom "Status" memuat apa yang sudah terjadi, bukan yang diharapkan.

## 1. Untuk A (infrastruktur): yang perlu dicek
| # | Topik | Yang sudah ada di B | Yang perlu dikonfirmasi A |
|---|---|---|---|
| 1 | Format JSON | Misi spray/delivery dan plan (`routes`, `metrics`, `metadata`) di README; contoh di `docs/contoh_integrasi/` | Apakah skema `mission` ini yang dipakai gateway, atau B cukup memakai `config` dunia simulator? |
| 2 | Endpoint | **Disepakati:** `POST /plan` kontrak gateway v0.2.1 di port 8001 (`dronelab_planner/integration/server.py`); `/api/v1/plan` alias lama | Selesai (gateway memanggil `http://localhost:8001/plan`) |
| 3 | WebSocket | B tidak memakai WebSocket; hanya menghasilkan skrip | Apakah status eksekusi dikirim ke B? Bila ya, format pesannya? |
| 4 | Metrik ke skor | `metrics` dikirim di jawaban plan (jarak, waktu, energi, coverage, dosis benar, pelanggaran) | Metrik mana yang masuk sistem skor, dengan satuan dan bobot apa? Apakah skor dihitung dari plan atau dari hasil simulasi sebenarnya? |
| 5 | Parameter simulasi | Kecepatan semprot `speed(3.5)` (≤ 4 m/s envelope, dikoreksi tahap 3); model dosis meniru `src/agri.js` (tahap 4); angka di bawah dari rancangan awal: drain 0,05 + 0,02·v + 0,05·kg %/s; tangki 200 L; flow 10 L/s; lebar semprot clamp(0,8y, 2, 7); dosis benar 0,4–1,2 | Apakah angka ini benar? Satuan dosis? Apakah pendaratan di H mengisi baterai dan tangki? |
| 6 | Skrip DSL | `takeoff, goto, speed, spray, hover, pickup, drop, land`; maks 60 pernyataan per skrip; `pickup`/`drop` di 1,5 m (≤ `near_alt` 3 m) | Apakah baterai bertahan antar skrip di peramban (replay headless: tidak)? |
| 7 | Misi banyak paket | Perencana mendukung `nodes` banyak | Config simulator hanya punya satu paket; adakah rencana format banyak paket? |
| 8 | noFly | Dihindari di delivery, dianggap kotak 2D semua ketinggian | Apakah terbang di atas noFly dilarang? Apakah tidak dihindari di spray boleh? |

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
| VRP: baseline + usulan + pembanding teruji | selesai, pembanding bukan OR-Tools | `tests/test_routing.py`, `routing_results_ablasi.csv` (pembanding = eksak/Simulated Annealing, butir 23 asumsi) |
| Integrasi ke platform A berhasil end-to-end | **sebagian**: `/plan` sesuai kontrak; skrip keempat dunia lolos `parse()` dan replay headless simulator (M3 99%, M4 100 gold tanpa angin); uji lewat gateway + peramban belum | `docs/hasil_integrasi.md`, `tests/test_simdose.py`, `tests/test_contract.py` |
| Hasil eksperimen (tabel + grafik) tersedia | selesai | `experiments/results/tabel_*.md`, `plots/` |
| Bagian proposal B selesai dan direview | ditulis; **review oleh A dan C belum** | `docs/proposal_B.md` |
| README dan contoh JSON lengkap | selesai | `README.md`, `docs/contoh_integrasi/` |

## 4. Hal yang belum dikerjakan (jujur)
- Dekomposisi sel, jendela waktu (VRPTW), pemeriksaan baterai di tengah sortie spray, modul OR-Tools.
- Uji lewat gateway dan peramban (angin acak); kompensasi angin butuh `params.wind` dari A (`docs/hasil_integrasi.md`).
- Penyelarasan rute dengan C: permintaan di `docs/selaras_c.md`.
- Review oleh A dan C: pertanyaan di atas perlu dijawab keduanya sebelum proposal digabung.
