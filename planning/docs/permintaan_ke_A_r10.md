# Permintaan Peran B ke Peran A: R10 (angin dan replan dari keadaan nyata)

Status: **usulan, menunggu A.** B tidak mengubah `src/` atau `backend/`. Semua field di bawah
**opsional**. Planner tetap bekerja seperti sekarang bila field itu tidak dikirim, dan kontrak
v0.2.1 tidak berubah bentuk (hanya isi `params` yang bertambah).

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

## Pertanyaan terbuka untuk A/C: baterai M3 dalam angin

Di angin 4,5 m/s, petak sawah ganda butuh 130–150 % baterai, karena menahan angin memakai
baterai (`src/main.js`) dan baterai tidak diisi ulang di H. Planner hanya bisa memberi
peringatan. Perlu keputusan desain: isi ulang baterai saat mendarat di H untuk isi tangki,
kurangi pemakaian saat menahan angin, atau batasi kecepatan angin M3.

## Yang tidak diminta

- Tidak ada perubahan skor, simulator fisika, atau format skrip.
- `progress` belum dipakai untuk M4. Bila dikirim di misi lain, nilainya diabaikan dengan peringatan.
