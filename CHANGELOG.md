# Changelog

## Belum dirilis: kontrak v0.2.1 (2026-12-04)

### Ditambahkan
- Jawaban planner boleh memuat `script`, `scripts`, `warnings`, dan `meta`; gateway meneruskannya ke simulator (A1).
- Gateway selalu mengirim `params.limits` ke planner (tinggi ambil/antar, kecepatan maksimum, rentang semprot, lebar semprot, batas pernyataan DSL, batas peta). Dengan `params.run_id` atau `params.variant`, gateway juga mengisi `world` dan batas peta dari dunia tersimpan (A5).
- Simulator mengirim `variant` dalam `context` permintaan `/command` (A3).

### Diperbaiki
- Penolakan planner (4xx, misalnya `unsupported_scenario`) tidak lagi diubah menjadi 503 `planner_down`; kode dan pesannya diteruskan apa adanya. Planner yang gagal (5xx) dilaporkan sebagai 502 `planner_error`.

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
