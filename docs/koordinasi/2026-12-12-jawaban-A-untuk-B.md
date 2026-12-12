# Jawaban Peran A untuk Peran B (review, 2026-12-12)

Menjawab `planning/docs/pertanyaan_review.md` bagian "Untuk A", lalu catatan review proposal B
(`planning/docs/proposal_B.md`). Kode yang disebut ada di `main` sampai `2f85ff9`.

## 1. Jawaban tiga pertanyaan

### 1a. noFly berlaku untuk semua ketinggian

Simulator memeriksa noFly sebagai kotak 2D di bidang (x, z) tanpa melihat tinggi (`src/missions.js`,
bagian M4). Terbang di atas zona tetap tercatat sebagai `zone_enter` / `zone_exit` dengan
`kind: "nofly"`, dan komponen M4 "Kepatuhan zona" turun ke 0 setelah total 5 detik di dalam zona
(`src/scoring.js`). Anggapan B (kotak 2D untuk semua ketinggian) sudah benar. A tidak berencana
menambah batas ketinggian, supaya aturannya sama dengan zona larangan terbang sungguhan dan scorer
tetap sederhana.

Catatan: di dunia bawaan M4 sekarang (`kota`, `acak`) daftar `noFly` kosong. Aturan di atas berlaku
untuk dunia buatan pengguna (CRUD) dan dunia uji.

### 1b. M3 tidak punya noFly, transit boleh

M3 hanya punya `noSpray`. Zona itu melarang semprotan jatuh di dalamnya; terbang di atasnya, termasuk
transit, bukan pelanggaran. Perilaku B sekarang (transit boleh lewat, semprot dimatikan) sudah benar.

### 2. Aksi waypoint `pickup`, `land`, `takeoff` (selesai)

Masuk kontrak **v0.2.2** (A `2f85ff9`). Enum `action`: `fly`, `spray`, `drop`, `capture`, `hover`,
`pickup`, `land`, `takeoff`. Gateway tetap menolak nilai lain (`502 planner_bad_response`).
`params.op` tetap dikirim selama satu versi untuk konsumen lama. B sudah memakainya (`617ee56`).
Kontrak v0.2.2 sudah disetujui A, B, dan C (lihat `backend/contracts/contract-v0.2.md`).

### 3. Semprotan saat skrip diganti (selesai)

Benar, dan Hentikan serta skrip yang berhenti karena galat punya masalah yang sama. Sejak `2f85ff9`,
setiap skrip yang berhenti sebelum selesai (Jalankan ulang, Hentikan, galat, ganti dunia, misi
berakhir) menutup nosel, mencatat event `spray` `on: false`, dan menulis "Semprotan dimatikan: …" di
log editor. Tidak ada dialog konfirmasi: mematikan nosel selalu aman, dan skrip baru tinggal
menyalakannya lagi. Skrip yang selesai normal tetap membiarkan semprotan seperti yang diaturnya.

Ini kemungkinan juga menjelaskan run RL yang tidak sah di `docs/angin.md` (bagian berikutnya
dijalankan sebelum bagian sebelumnya selesai): dulu semprotan bagian lama tetap menyala.

## 2. Catatan review proposal B

Fokus pada bagian yang menyentuh A (7, 8, 9). Semua klaim tentang gateway, kontrak, dan simulator
sudah dicek terhadap kode A. Tidak ada yang salah; ada beberapa saran penulisan.

| Bagian | Klaim | Hasil cek | Saran |
|---|---|---|---|
| 8 | Server `/plan` port 8001, kontrak v0.2.2 | Sesuai: gateway memanggil `PLANNER_URL` bawaan `http://localhost:8001` (`backend/app/config.py`), enum aksi v0.2.2 | – |
| 8 | Gateway mengisi `world` dari `params.variant` / `run_id`, dan `params.limits` | Sesuai | Sebut bahwa `params.limits` selalu ditimpa gateway, jadi nilai dari klien tidak berlaku |
| 8 | `params.wind`, `params.progress`, jeda di H | Sesuai (`24d3700`, `26707f2`) | Tambahkan bahwa `takeoff()` di skrip menunggu sendiri sampai jeda di H selesai, jadi skrip B tidak perlu `hover()` tambahan setelah `land()` |
| 8 | Skor resmi dari kode skor simulator | Sesuai | Sebut bahwa skor M3 memakai rumus efisiensi baru (`26707f2`: waktu penuh sampai 360 s, nol di 660 s, −0,25 faktor baterai per ganti baterai, batas run 1200 s). Bila ada angka skor yang diambil sebelum `26707f2`, tandai atau ulangi |
| 8 | Satu run RL tidak sah karena alat uji | Penjelasannya masuk akal | Sebut bahwa bug semprotan saat skrip diganti sudah diperbaiki A (`2f85ff9`) |
| 8 | B tidak memiliki fisika, PID, mesin misi | Sesuai dengan pembagian kerja | – |
| 7 | Routing dengan satu zona noFly | Konsisten dengan aturan noFly 2D (jawaban 1a) | – |
| 9 | A memegang mesin misi, gateway, format JSON/WebSocket, sistem skor, parameter simulasi | Sesuai | Tahap 7: "review silang menunggu A dan C" bisa diganti "review A selesai 2026-12-12" |
| 10 | Risiko "format data tidak cocok dengan A" | Mitigasinya sudah berjalan: kontrak v0.2.2 disahkan, schema di `backend/contracts/schemas/`, tes kontrak di kedua sisi | Sebut kontrak yang disahkan sebagai mitigasi |

Kesimpulan A: bagian B **disetujui** untuk digabung ke proposal, dengan saran di atas sebagai
perbaikan opsional.
