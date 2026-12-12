# Permintaan Peran B ke Peran A: R10 (angin dan replan dari keadaan nyata)

Status: butir 1–2 **selesai dikerjakan A** (24d3700). Permintaan tambahan jeda isi air dan ganti
baterai di H **selesai dikerjakan A** (26707f2), sudah diikuti B (lihat bagian terakhir). B tidak mengubah `src/` atau
`backend/`. Field `params` di butir 1–2 opsional: planner tetap bekerja bila tidak dikirim, dan
kontrak v0.2.1 tidak berubah bentuk.

## 1. `params.wind` saat "Rencanakan jalur" (M3)

`src/main.js` `planRoute()` sekarang mengirim `params: { run_id }` atau `{ variant }` saja.
Mohon tambahkan angin run:

```js
const params = { ...(session.runId && gateway.official ? { run_id: session.runId } : { variant: session.variant || undefined }),
                 wind: config.wind || undefined };   // { speed, dir, gust, seed } dari randomWind()
```

Pilihan lain yang setara: gateway mengisi `params.wind` dari config run yang tersimpan saat
`run_id` dikirim, sama seperti ia mengisi `world` dan `params.limits`.

- Bentuk `randomWind()` diterima apa adanya. `gust` dan `seed` diabaikan; `speed` 0–30, `dir` derajat.
- Manfaat (replay headless B, `docs/angin.md`): cakupan M3 pada angin 3 m/s naik dari 82,1 %
  ke 96,5 %, pada 4,5 m/s dari 71,4 % ke 95,0 %. noSpray turun ke ≈ 0, tanpa tabrakan.
- Jawaban `/plan` menambah satu baris `warnings`: "Angin X m/s ke arah Y°: lajur semprot digeser …".

## 2. `params.progress` untuk replan antar-bagian (M3)

Sesudah bagian TERAKHIR selesai (atau run terhenti), editor bisa meminta `/plan` sekali lagi
dengan peta dosis yang SUDAH jatuh. Planner lalu hanya menyusun lajur tambalan untuk sel yang
masih kurang dosis, dan hanya bila perkiraan skor run naik. Disarankan sesudah bagian terakhir,
bukan sesudah setiap bagian (lihat `docs/replan.md`: replan sesudah setiap bagian menurunkan
skor bila rencana awal sudah tahu angin).

```json
"params": {
  "run_id": "...", "wind": { "speed": 3, "dir": 90 },
  "progress": {
    "part_done": 2, "elapsed_s": 410.5, "battery": 35,
    "dose_grid": { "cell": 2, "origin": [52, -112], "cols": 30, "rows": 14,
                   "values": [0.0, 1.6, ...] }
  }
}
```

- `values`: `Array.from(agri.dose)`, yaitu liter per sel dengan tata letak `src/agri.js`
  (indeks `i * rows + j`, `cols = agri.nx`, `rows = agri.nz`). `cell` dan `origin` diambil dari
  `mission.field`. Contoh pembuatnya: `doseGrid()` di `planning/experiments/replay_parts.mjs`.
- `elapsed_s` (detik sim sejak run mulai) dan `battery` (% sisa) opsional. Keduanya dipakai
  menilai apakah tambalan menaikkan skor run (efisiensi = waktu + baterai, `src/scoring.js`).
- Grid harus sama dengan grid lahan run. Bila tidak sama, jawabannya 400 `bad_request`.
- Jawaban: skrip tambalan biasa (`scripts`, setiap sortie ≤ 60 pernyataan), `meta.method = "patch"`,
  dan satu baris `warnings` "Replan dari keadaan nyata: N sel kurang dosis (cakupan sekarang
  X %); lajur tambalan, perkiraan cakupan akhir Y %". Bila tidak ada sel kurang, `scripts` kosong
  dan `warnings` memberi tahu bahwa tidak ada yang perlu diterbangkan.
- Manfaat (replay headless B, rencana awal tanpa angin seperti sekarang): skor run rata-rata
  70,5 → 74,0, cakupan 79,6 % → 85,1 %. Bila rencana awal sudah dengan `params.wind`, skor tetap
  (83,0), karena tambalan hampir tidak pernah perlu. Rincian ada di `docs/replan.md`.

## Status (2026-12-11)

Dikerjakan A di 24d3700: `planParams()` mengirim `params.wind`, gateway mengisi angin dari event
`"wind"` run, dan tombol **Tambal** mengirim `params.progress` (`planProgress()`). Diuji B ujung ke
ujung (gateway A dalam proses → service planner B asli → replay headless):

- angin diketahui sejak awal: cakupan 97–98 %, Tambal menjawab "tidak perlu diterbangkan";
- rencana tanpa angin lalu Tambal: cakupan 84,7 % → 100 %, skor run 73 → 94;
- tes A (`backend/tests/test_plan.py` 17, `node --test` 272) dan B (pytest) lulus.

## Permintaan tambahan ke A/C: jeda isi air dan ganti baterai di H (wajib)

**Status (2026-12-12): selesai di 26707f2.** Semua butir dibuat dengan angka yang sama; tes A lulus
(Node 286, backend 398). Syarat petak ganda di angin 4,5 m/s terpenuhi (uji B: selesai, skor 81,
2 kali ganti baterai). B sudah menyesuaikan model, peringatan, tambalan, dan replay
(`docs/angin.md`). Opsional untuk A: `params.progress.battery_swaps` (jumlah event
`battery_swap` sejauh ini) agar perkiraan skor tambalan tepat; tanpa itu B menganggap 0.

**Masalah.** Di angin 4,5 m/s, petak sawah ganda butuh 130–150 % baterai, karena menahan angin
memakai baterai (`src/main.js`) dan baterai tidak pernah diganti di H. Misi itu tidak bisa selesai
apa pun rencananya; planner hanya bisa memberi peringatan. Tangki juga terisi seketika saat
mendarat (`src/missions.js` `_stepAgri`), jadi mendarat di H tidak ada biayanya.

**Yang harus dibuat** (M3; isi air dan ganti baterai punya jeda sendiri-sendiri):

1. **Isi air (A, `src/agri.js`, `src/missions.js`)**
   - Jeda = 5 s + waktu pompa sebanding dengan air yang kurang; dari kosong ke penuh 15 s.
   - Air masuk bertahap selama jeda. Lepas landas sebelum selesai: tangki terisi sebagian,
     sesuai lama jeda yang sudah berjalan.
2. **Ganti baterai (A, `src/battery.js`, `src/missions.js`)**
   - Jeda tetap 25 s, hanya bila baterai < 60 % saat mendarat di H. Di atas 60 % hanya isi air.
   - Sesudah jeda baterai menjadi 100 %. Semua-atau-tidak: lepas landas sebelum 25 s berarti
     baterai tidak diganti.
3. **Berjalan bersamaan.** Lama jeda di H = max(jeda isi air, jeda ganti baterai), tidak
   dijumlahkan.
4. **Perilaku simulator (A)**
   - Drone ditahan di H selama jeda; HUD menampilkan hitung mundur, contoh
     "Isi air 8 s · Ganti baterai 22 s".
   - Pengguna manual boleh lepas landas lebih cepat (dengan akibat di butir 1–2).
   - Runner skrip menunggu jeda selesai sebelum menjalankan bagian berikutnya. Format skrip DSL
     tidak berubah.
5. **Event run (A, `backend/`)**
   - `refill` membawa `added` (air yang masuk) dan `duration_s`.
   - Event baru `battery_swap` membawa `level_before` dan `duration_s`.
   - Scoring resmi (`src/scoring.js`) memutar ulang keduanya dari event, sama seperti `refill`
     sekarang.
6. **Skor M3 (C, `src/scoring.js`)**
   - Jeda ikut dihitung dalam waktu run. Faktor waktu efisiensi digeser 60 s: penuh pada 360 s,
     nol pada 660 s.
   - Komponen baterai efisiensi `min(1, baterai/40)` diganti `max(0, 1 − 0,25 × jumlah ganti
     baterai)`. Rumus efisiensi menjadi `(0,5 × faktor waktu + 0,5 × faktor baterai) × cakupan`.
   - Bobot komponen M3 (cakupan 40, pemborosan 20, efisiensi 20, batas terbang 10, tangki 10)
     tidak berubah.
7. **Angka di `sim-params.json`**, bukan tertanam di kode: `refill_base_s` 5, `refill_full_s` 15,
   `battery_swap_s` 25, `battery_swap_below` 60, `par_time_s` 360, `zero_time_s` 660,
   `battery_swap_penalty` 0,25. B membaca angka yang sama untuk model dan lingkungan RL.

**Syarat diterima**
- Tes Node baru: jeda isi air sebagian / penuh, ganti baterai < 60 % dan ≥ 60 %, lepas landas
  lebih cepat, lama jeda = max, scoring memutar ulang `battery_swap` dan hasilnya sama dengan
  hitungan langsung.
- Tes backend: event `battery_swap` dan `refill` dengan field baru tersimpan dan terbaca kembali.
- Petak sawah ganda di angin 4,5 m/s selesai tanpa baterai habis saat diterbangkan dengan
  rencana B.

**Batas waktu.** Selesai sebelum training RL R10-3 dimulai, karena lingkungan RL harus memakai
aturan yang sama dan model dibekukan sebelum 18 Desember.

**Yang dikerjakan B sesudahnya:** model waktu menambah jeda tiap pendaratan, model baterai
kembali 100 % sesudah ganti, untung-rugi tambalan memasukkan jeda, peringatan baterai dihitung
per bagian, lingkungan RL mengikuti aturan yang sama, lalu uji ujung-ke-ujung ulang dengan
gateway A.

## Yang tidak diminta

- Tidak ada perubahan fisika terbang, pemakaian baterai saat terbang, atau format skrip. Perubahan
  skor hanya yang tertulis di permintaan jeda di atas.
- `progress` belum dipakai untuk M4. Bila dikirim di misi lain, nilainya diabaikan dengan peringatan.
