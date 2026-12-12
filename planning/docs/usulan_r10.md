# Usulan R10: planner yang menyesuaikan diri dengan angin (draf untuk dibahas dengan A)

Status (2026-12-12): **dikerjakan.** Ditulis 9 Des 2026 oleh Peran B sebagai draf; ketiga tahap yang
diusulkan sudah berjalan:

- Tahap A (planner diberi angin run): A mengirim `params.wind` (24d3700); planner menggeser lajur
  (`docs/angin.md`).
- Tahap C (replan antar-bagian): A mengirim `params.progress` (24d3700); planner menyusun tambalan
  hanya bila perkiraan skor naik (`docs/replan.md`).
- Tahap B (RL dengan angin): lingkungan berangin lulus paritas 53/53, kebijakan
  `rl_coverage-v3-s2` dibekukan (`docs/rl.md` R10-3 dan R10-3b).
- Tambahan dari uji ujung-ke-ujung: jeda isi air dan ganti baterai di H (A, 26707f2;
  `docs/permintaan_ke_A_r10.md`).

R1 (keputusan K5 tentang RL) masih tercatat menunggu persetujuan A. Isi di bawah adalah usulan
asli 9 Des dan tidak diubah.

## 1. Masalah

Planner B sekarang bekerja **sebelum terbang**: ia menghasilkan skrip, lalu drone menjalankannya tanpa umpan balik.

- Simulator mengacak angin tiap run (`randomWind`, `src/sky.js`), misalnya "Angin pelan 2.9 m/s dari timur
  laut", tetapi **tidak mengirim angin ke planner**. Yang dikirim `planRoute()` (`src/main.js`) hanya
  `run_id` atau `variant`.
- Planner sebenarnya sudah bisa menggeser lajur melawan hanyutan semprot bila diberi `params.wind`
  (Tahap 4, `integration/contract.py` `parse_wind`), tetapi dalam pemakaian nyata fitur itu tidak pernah aktif.
- Cakupan resmi 99% (sawah, lahan) diukur **tanpa angin**. Dengan angin, cakupan bisa turun, dan tidak ada
  yang bereaksi.
- RL yang ada hanya belajar **urutan** lajur dan paket secara offline, di lingkungan latih **tanpa angin**.

Tujuan R10: cakupan semprot tetap mendekati target meskipun ada angin, dengan planner yang **memakai keadaan
nyata** dan **memperbaiki rencana di tengah misi**.

## 2. Dua hal yang dibedakan

| | Belajar | Beradaptasi saat terbang (R10) |
|---|---|---|
| Kapan | sebelum misi, di lingkungan latih | selama misi |
| Apa | kebijakan dilatih coba-coba, termasuk dengan angin | rencana disusun ulang dari keadaan nyata (angin, sel yang kurang tersiram, baterai) |
| Aturan bersama | bobot RL dibekukan 18 Des; tidak melatih saat layanan berjalan | tidak ada pelatihan, hanya inferensi atau planner klasik |

Agar planner "belajar dari angin", keduanya dibutuhkan. Usulan ini memprioritaskan adaptasi (bagian 3.1 dan 3.2)
karena paling cepat memberi hasil yang bisa diukur dengan skor resmi.

## 3. Usulan

### 3.1 Tahap A: planner diberi angin run (kecil)

- **Perubahan di simulator (Peran A):** `planRoute()` menambahkan angin run ke `params`:
  `params.wind = {speed, dir}`, dengan bentuk yang sama seperti `wind` di config simulator.
- **Gateway:** tidak perlu diubah. `complete_plan_request` (`backend/app/plan_limits.py`) sudah meneruskan semua
  `params` dari simulator.
- **Planner (Peran B):** sudah siap. Lajur digeser melawan hanyutan, dan model dosis memakai angin itu.
- Hasil: rute tetap dihitung sekali di awal, tetapi sudah memperhitungkan angin run tersebut.

### 3.2 Tahap C: replan antar-bagian (inti R10, sedang)

Skrip yang panjang sudah dipecah menjadi beberapa bagian (`scripts`) yang dijalankan berurutan dengan tombol ▶.
Saat bagian berikutnya diminta, planner diberi keadaan nyata dan **menyusun ulang sisa pekerjaan untuk menambal
sel yang kurang tersiram**.

- **Kontrak (tambahan opsional, v0.2.2):** `POST /plan` menerima `params.progress`:

  ```json
  {
    "progress": {
      "part_done": 1,
      "dose_grid": {"cell": 2.0, "origin": [-132.5, -176.0], "cols": 128, "rows": 98, "values_b64": "..."},
      "pose": {"x": 0, "y": 0, "z": 0},
      "battery": 83,
      "tank": 200,
      "wind": {"speed": 2.9, "dir": 45}
    }
  }
  ```

  `dose_grid` adalah dosis per sel lahan yang sudah tercapai, dari model skor simulator (`src/agri.js`).
  Bentuk persisnya perlu disepakati dengan A. Tanpa `progress`, `/plan` bekerja seperti sekarang, jadi kontrak
  lama tetap berlaku.

- **Planner (Peran B):**
  1. Tandai sel yang dosisnya kurang dari target. Dosis yang benar dihitung seperti `docs/asumsi.md` butir 38–41.
  2. Susun lajur hanya untuk daerah yang kurang, dengan kompensasi angin terbaru dan larangan semprot di noSpray.
  3. Hasilkan skrip bagian berikutnya (≤ 60 pernyataan), mulai dari posisi dan isi tangki yang dikirim.
  4. `meta.replan = {part, cells_missing_before, est_coverage_after}` untuk ditampilkan di log editor.

- **Perubahan di simulator (Peran A):** saat ▶ (bagian berikutnya) ditekan, simulator meminta `/plan` dengan
  `params.progress`, lalu memuat skrip hasilnya sebagai bagian berikutnya.

- Mula-mula versi klasik, tanpa RL. Bila waktu cukup, kebijakan RL bisa memilih urutan tambalan.

### 3.3 Tahap B (bila waktu cukup): RL dilatih dengan angin

- Lingkungan latih memakai angin acak tiap episode (`rl/env_coverage.py`, `rl/worlds.py`).
- **Syarat sebelum melatih:** uji paritas R3 diulang **dengan angin**. Replay headless sudah mendukung
  `--wind`. Aturan bersama melarang melatih pada lingkungan yang paritasnya belum lulus.
- Batas waktu: bobot baru hanya boleh bila dilatih dan dibekukan sebelum 18 Des, atau ada kesepakatan baru
  dengan A.

### 3.4 Tidak diusulkan sekarang: kendali tertutup per langkah

Kebijakan yang memutuskan setiap beberapa detik membutuhkan jembatan langkah demi langkah antara simulator dan
Python, serta pelatihan yang jauh lebih lama. Risikonya terlalu besar untuk tenggat akhir Desember.

## 4. Pembagian kerja

| Siapa | Pekerjaan | Tahap |
|---|---|---|
| A | `planRoute()` mengirim `params.wind` dari angin run | 3.1 |
| A | Sepakati bentuk `params.progress`, terutama `dose_grid` | 3.2 |
| A | Tombol ▶ meminta `/plan` dengan `params.progress` lalu memuat skrip hasilnya | 3.2 |
| B | Tes kontrak untuk `params.wind` dari simulator; catat di `docs/hasil_integrasi.md` | 3.1 |
| B | `params.progress`: validasi masukan, galat seragam, tes kontrak | 3.2 |
| B | Penyusun lajur tambalan dari `dose_grid` (klasik) | 3.2 |
| B | Uji headless: `replay_parts.mjs` mengeluarkan `dose_grid` tiap bagian agar replan bisa diuji tanpa browser | 3.2 |
| B | Paritas dengan angin, lalu latih RL dengan angin | 3.3 |

Bagian B pada tahap 3.2 bisa dikerjakan dan diuji penuh secara headless sebelum perubahan A selesai.

## 5. Cara mengukur dan kriteria selesai

Semua angka dari **skor resmi simulator** (replay headless dengan `--wind`), bukan dari model B.

- **Uji:** sawah dan lahan, beberapa angin tetap (mis. 0, 1,5, 3, 4,5 m/s; 4 arah), dibandingkan:
  1. sekarang (tanpa angin, tanpa replan),
  2. tahap A (dengan `params.wind`),
  3. tahap A + C (dengan replan antar-bagian).
- **Satu perintah** menghasilkan tabelnya, seperti `experiments/rl_compare.py`.
- **Selesai bila:**
  - pada angin ≤ 3 m/s, cakupan resmi tahap A + C ≥ 98% (target B) pada sawah dan lahan, atau selisihnya dicatat
    beserta sebabnya;
  - noSpray tetap 0,0 L, envelope 3–8 m dan ≤ 4 m/s tetap terpenuhi, 0 tabrakan;
  - tanpa `params.progress` / `params.wind`, jawaban `/plan` sama seperti sekarang (tes kontrak lama tetap lulus);
  - demonstrasi satu skenario di simulator (sesuai kriteria R10 di daftar tugas).

## 6. Risiko

- **Model hanyutan belum diuji paritasnya dengan angin.** Kompensasi bisa salah arah atau salah besar. Mitigasi:
  paritas dengan angin dulu (3.3), sebelum mengklaim hasil.
- **Angin di browser acak, di headless tetap.** Uji headless memakai sekumpulan angin tetap, jadi hasilnya
  merupakan sampel, bukan jaminan.
- **Ukuran `dose_grid`.** Peta sawah sekitar 128 × 98 sel. Perlu dipadatkan (base64) agar permintaan tetap kecil
  (batas server 1 MB).
- **Batas 60 pernyataan per bagian.** Tambalan yang tersebar bisa butuh banyak `goto`. Planner memilih tambalan
  terbesar dulu dan melaporkan sisanya di `warnings`.
- **Waktu.** Tenggat akhir Desember, dan bobot RL dibekukan 18 Des. Tahap 3.1 dan 3.2 tidak bergantung pada
  pelatihan ulang.

## 7. Yang perlu diputuskan bersama A

1. Setuju tahap 3.1 (simulator mengirim `params.wind`)?
2. Setuju tahap 3.2 dan bentuk `params.progress`, termasuk `dose_grid` dari `src/agri.js`?
3. Tahap 3.3 (RL dengan angin) dikerjakan sebelum 18 Des, ditunda, atau dibatalkan?
4. Ambang target: tetap cakupan ≥ 98% pada angin ≤ 3 m/s?
