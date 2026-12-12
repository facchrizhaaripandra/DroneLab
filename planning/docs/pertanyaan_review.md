# Pertanyaan review untuk A dan C (Peran B, 2026-12-12)

Dua pesan siap kirim. Rincian dan bukti ada di `docs/review_silang.md` dan `docs/selaras_c.md`.

**Pembaruan 2026-12-12 (origin/main 2f85ff9, sudah digabung ke cabang B):** A sudah menjawab permintaan
aksi waypoint dan temuan semprotan. Kontrak v0.2.2 menambah aksi `pickup`, `land`, `takeoff`, dan B sudah
mengirimnya (tetap juga di `params.op`). Skrip yang dihentikan, diganti, atau galat kini mematikan
semprotan. Pesan untuk A di bawah sudah disesuaikan: tinggal soal noFly.

---

## Untuk A (infrastruktur)

Halo A, terima kasih untuk kontrak v0.2.2 dan perbaikan semprotan saat skrip diganti; keduanya sudah
digabung ke cabang B, planner B sekarang mengirim aksi `pickup`/`takeoff`/`land` (tetap dengan
`params.op`), dan semua tes lulus. Peran B minta review untuk bagian B di proposal
(`planning/docs/proposal_B.md`), dan tinggal satu hal yang perlu jawaban:

1. **Aturan noFly.**
   a. Apakah drone boleh terbang **di atas** zona noFly (misalnya lewat 20 m di atasnya), atau zona itu
      berlaku untuk semua ketinggian? B sekarang menganggapnya kotak 2D untuk semua ketinggian.
   b. Di misi semprot (M3), B belum menghindari noFly saat terbang transit, hanya tidak menyemprot di
      dalamnya. Apakah itu boleh, atau transit di atas noFly juga dihitung pelanggaran?

Status integrasi dari sisi B: `/plan` sesuai kontrak v0.2.2; uji lewat peramban M3 sawah/lahan dan M4
kota/acak semua selesai tanpa tabrakan (skor resmi 79–97, `planning/docs/angin.md`). Planner RL opsional
lewat `DRONELAB_PLANNER=rl` di server planner; bawaan tetap klasik.

---

## Untuk C (persepsi/LLM)

Halo C, Peran B minta review untuk bagian B di proposal (`planning/docs/proposal_B.md`). Sesuai
keputusan K2, B pemilik rute M3 dan M4, dan aturan rute C jadi cadangan. Saat ini adaptor C
(`llm/dronelab_adapter.py`) masih menyusun skrip sendiri dari `waypoints` jawaban `/plan`. Kami
menjalankan aturan itu di simulator headless dengan waypoint B:

| Dunia | Skrip B apa adanya | Waypoint B → aturan C |
|---|---|---|
| M3 sawah | 98 gold, cakupan 98 % (3 bagian) | ditolak (> 60 pernyataan) |
| M3 lahan | 99 gold, cakupan 100 % | 61 bronze: cakupan 52 %, envelope 29 % (tidak ada `speed()`) |
| M4 kota / acak | 98 / 97 gold | 25, tanpa peringkat (tidak ada `pickup()`) |

Permintaan dan pertanyaan:

1. Bisakah adaptor memakai **`scripts`** dari jawaban `/plan` apa adanya, berurutan (satu bagian = satu
   skrip), dan `waypoints` hanya untuk tampilan atau cadangan?
2. Untuk M4, bisakah C meminta rute ke `/plan` dulu (seperti M3), dan memakai `delivery_script` hanya
   bila planner tidak terjangkau, dengan peringatan "rute cadangan C"?
3. Kalau C tetap menerjemahkan `waypoints`: sejak kontrak v0.2.2 `action` waypoint B bisa `pickup`, `land`,
   `takeoff` (sama dengan `params.op`, yang tetap dikirim). Tolong baca salah satunya,
   tulis `speed(v)` saat kecepatan berubah, dan pecah per 60 pernyataan.
4. `PLAN_URL` di adaptor menyebut kontrak v0.2; yang berlaku v0.2.2 (`script`, `scripts`, `warnings`,
   `meta`). Apakah jalur gateway yang C pakai meneruskan field itu?
5. Apakah C butuh sesuatu dari kerangka planner B (misalnya perencana titik pandang atau orbit untuk
   inspeksi lewat `PlannerFactory`), atau C menulis sendiri?
6. Satuan dan koordinat B: meter, y ke atas, bidang `(x, z)`, origin di H. Apakah persepsi C memakai
   sistem yang sama?

Catatan: `delivery_script` C belum kami jalankan di simulator (butuh `pydantic`, tidak terpasang di
lingkungan B), jadi perbandingan M4 di atas memakai waypoint B dengan aturan C, bukan rute C sendiri.
