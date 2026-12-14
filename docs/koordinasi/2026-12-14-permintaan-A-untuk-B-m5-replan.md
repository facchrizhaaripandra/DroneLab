# Permintaan A untuk B: perencanaan jalur dan RL M5, replan M4 dan M5 (2026-12-14)

Kontrak yang dipakai: v0.3 (disahkan 2026-12-14), [`backend/contracts/contract-v0.3.md`](../../backend/contracts/contract-v0.3.md). Mohon tanggapan atas bagian 1–3 dan pertanyaan nomor 1–2 di dokumen itu sebelum mulai menulis kode.

## 0. Dari v0.2.3 (sudah disahkan)

- Lingkungan RL dan model biaya rute memakai aturan beban dan baterai lemah (`sim-params.json` bagian `load`).
- `planning/tests/test_rl.py::test_parity_tool_runs_one_case` saat ini gagal karena simulator membawa paket lebih lambat (lingkungan RL 55,4 s, simulator 65,7 s, batas selisih 10 %). Tes ini lulus lagi setelah `env_delivery` memakai faktor beban.
- `CONTRACT_VERSION` di `integration/contract.py` naik ke `"0.2.3"`.

## 1. Planner klasik M5 (`/plan`, `scenario: "m5_inspeksi"`)

**Masukan:** dunia tanpa `mission.defects`; `mission.structure`, `mission.panels` (24 panel), `mission.safe`, `params.limits.inspect`.

**Yang diminta:**
1. Titik pandang per panel: di depan pusat panel, searah normal fasad (`nx`, `nz`), sejauh 5 m dari permukaan (di dalam pita 3–8 m). Panel tinggi boleh memakai `look()` dengan sudut, bukan menaikkan drone di atas batas.
2. Urutan titik pandang: rute terpendek mengelilingi struktur. Perpindahan antarsisi melewati sudut struktur pada jarak aman, bukan menembus struktur. Bisa memakai `routing/` yang sudah ada.
3. Skrip per titik: `goto`, `look`, `hover(1)`, `photo()`, `if (detect("defect")) { mark(); }`. Tiap bagian maksimal 60 pernyataan, jadi 24 panel terbagi ke beberapa bagian (simulator menjalankan bagian berikutnya otomatis).
4. Baterai: perkirakan dengan model baterai 0.2.3. Bila tidak cukup, sisipkan pulang ke H. M5 tidak punya ganti baterai di pad; tanyakan ke A bila perlu.
5. `meta.method: "inspect"`.

**Ukuran berhasil** (replay headless, varian `gedung`, `gedung-acak`, `jembatan`, `jembatan-acak`):
- cakupan fasad >= 90 % panel;
- 0 tabrakan dan 0 tanda salah;
- jarak aman >= 80 % waktu dekat struktur;
- skor run M5 tercatat di `experiments/results/`, seperti untuk M3 dan M4.

## 2. RL M5 (`env_inspection`)

- Keadaan: posisi, baterai, panel yang sudah terfoto. Aksi: titik pandang berikutnya (atau sisi dan ketinggian berikutnya). Hadiah: panel baru, dikurangi waktu dan waktu di luar pita aman.
- Angka dari `sim-params.json` (`flight`, `battery_default`, `load`, dan `inspection` baru), lewat `rl/simparams.py` seperti sekarang.
- Paritas: A menambah kasus M5 di `scripts/make_parity_cases.mjs`. Mohon `test_rl.py` membandingkan waktu, cakupan panel, dan jarak aman dengan toleransi yang sama seperti M4.
- `meta.planner: "rl"` dan `model_version` seperti M3/M4.

## 3. Replan M4 dan M5 (`params.progress`)

Bentuknya ada di bagian 2 dan 3 kontrak usulan. Ringkasnya:
- **M4:** rute dari `pos` sekarang untuk sisa paket (urutan tetap), lalu pulang. Bila `carrying`, langsung ke zona antar paket itu. Bila baterai tidak cukup, jawab rute pulang saja dengan alasan di `warnings`.
- **M5:** tembakan dekat (4 m) untuk deteksi YOLO yang belum ditandai atau `conf` < 0,5, lalu panel yang belum terfoto, lalu pulang.
- Keduanya `meta.method: "replan"`. Bila tidak ada yang perlu diterbangkan, `scripts: []` dengan alasan di `warnings`, seperti replan M3.

**Ukuran berhasil:**
- M4: dari 10 posisi acak di tengah kaki, rute baru menyelesaikan semua paket tanpa tabrakan dan tanpa melewati zona larangan.
- M5: setelah rencana awal dipotong di tengah, replan menaikkan cakupan fasad kembali ke >= 90 %.

## Yang disediakan A

| Tahap | Isi | Status |
|---|---|---|
| 1 | kontrak 0.2.3 sah; usulan v0.3; surat ini | selesai |
| 2 | gateway: `m5_inspeksi` ke planner tanpa `defects`, `params.limits.inspect`, `sim-params.json` bagian `inspection`, `progress` M4/M5 diteruskan; planner tiruan di `mock-server/` untuk uji | setelah v0.3 disetujui |
| 3 | simulator: tombol **Rencanakan ulang** untuk M4 dan M5 yang mengirim `progress`; peristiwa `detection` dari YOLO; laporan jenis cacat menurut AI | setelah tahap 2 |
| 4 | kasus paritas M5 dan replan M4 dari runner headless (`scripts/make_parity_cases.mjs`) | bersama tahap 3 |
