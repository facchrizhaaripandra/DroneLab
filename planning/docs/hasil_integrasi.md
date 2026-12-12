# Hasil integrasi B8/B9: skrip planner di simulator

Tahap 4 daftar perbaikan peran B. Semua angka di bagian **Skor resmi** dihitung oleh kode simulator
sendiri (`src/dsl.js` `parse()`, `src/headless.js` `runHeadless`, `src/scoring.js` `replayAgri`,
`src/agri.js` `agriSummary`), bukan oleh model B. Angka model B (`stats.coverage_pct`, `est_time_s`)
ditulis terpisah di kolom **Perkiraan B**.

## Cara mengulang

Dari folder `planning/` (butuh Node.js, folder `src/` dan `backend/` repo):

```bash
python experiments/replay_worlds.py                          # tanpa angin (seperti replay headless)
python experiments/replay_worlds.py --wind-from-world        # terbang dengan angin config dunia
python experiments/replay_worlds.py --wind-from-world --send-wind   # + angin dikirim sebagai params.wind
```

Alurnya per dunia:

1. Permintaan dibentuk seperti yang diteruskan gateway: `world` = config `backend/worlds/<misi>__<varian>.json`,
   `params.variant`, dan `params.limits` dari `backend/app/plan_limits.py` (near_alt 3, max_speed 8,
   spray_env 3–8 m / 4 m/s, max_statements 60, bounds = limits berkas dunia).
2. `plan_gateway()` (isi `POST /plan`) menghasilkan `scripts`.
3. `experiments/replay_parts.mjs` menjalankan `parse()` simulator pada tiap bagian, lalu `runHeadless`.
4. Untuk M3, semua bagian juga diterbangkan dalam **satu run** `runHeadless` (sejak A `26707f2`):
   baterai dan tangki berlanjut, mendarat di H menahan drone untuk isi ulang dan ganti baterai, dan skor
   resmi menghitung jeda itu. Ini sama dengan simulator di peramban yang menjalankan `scripts` berurutan
   dalam satu misi ("Bagian 1 dimuat. Jalankan, lalu pilih bagian berikutnya").

Kode simulator (`src/`) tidak diubah. `replay_parts.mjs` hanya mengimpornya.

## Skor resmi tanpa angin (B8 + B9)

Diulang 2026-12-12 dengan rumus skor yang berlaku (kontrak v0.2.2, `sim-params.json` `m3_score`, A
`26707f2`): efisiensi M3 = 0,5 × faktor waktu (penuh sampai 360 s, nol di 660 s, jeda di H ikut dihitung)
+ 0,5 × faktor baterai (−0,25 per ganti baterai), dikali cakupan. Skor M3 adalah skor **satu run** semua
bagian.

| Dunia | Bagian (pernyataan) | parse() | Skor resmi (satu run) | Ringkasan resmi | Perkiraan B |
|---|---|---|---|---|---|
| m3_agri/sawah | 3 (20, 44, 37) | lolos | **98 gold** | cakupan **98%**, terbuang 6%, envelope 100%, noSpray 0,0 L, tangki kosong 0×, 3× isi ulang, 0 ganti baterai, 356 s, 0 tabrakan | cakupan 97% |
| m3_agri/lahan | 1 (50) | lolos | **99 gold** | cakupan **100%**, terbuang 8%, envelope 100%, noSpray 0,0 L, tangki kosong 0×, 1× isi ulang, 149 s, 0 tabrakan | cakupan 100% |
| m4_delivery/kota | 1 (11) | lolos | **98 gold** | jatuh 0,0 m dari pusat zona; 0 tabrakan; tepat waktu 2/2 kaki (sisa 46 s, 17,8/20); baterai 90%; 0,0 s di zona terlarang | 95 s* |
| m4_delivery/acak | 1 (13) | lolos | **97 gold** | jatuh 0,0 m dari pusat zona; 0 tabrakan; tepat waktu 2/2 kaki (sisa 32 s, 17,4/20); baterai 90%; 0,0 s di zona terlarang | 88 s* |

Rincian M3 sawah: cakupan 39,2/40, pemborosan 18,9/20, efisiensi 19,6/20 (356 s, tepat di bawah 360 s),
ketinggian/kecepatan 10/10, tangki 10/10. M4 kehilangan 2–3 poin hanya di "Ketepatan waktu" (sisa waktu
per kaki), bukan karena rute: jatuh tepat di pusat zona, tanpa tabrakan, tanpa zona terlarang.

\* `stats.est_time_s` (`docs/asumsi.md` butir 45): waktu terbang sampai mendarat lagi di H. Misi M4 di
simulator selesai saat `drop()` berhasil (57 s kota, 59 s acak).

**Riwayat (rumus dan planner sebelum `26707f2`, 2026-12-07, tidak dipakai lagi):** sawah 2 bagian
(59, 33) dinilai per bagian 73 silver dan 65 bronze (cakupan gabungan 99%), lahan 97 gold (99%), kota
dan acak 100 gold. Angka itu dihitung dengan rumus efisiensi lama dan tanpa jeda di H, jadi tidak
sebanding dengan tabel di atas; selisihnya sebagian karena rumus, sebagian karena planner sejak itu
(jeda di H, isi ulang, skrip 3 bagian).

### Kriteria bagian 4

| Kriteria | sawah | lahan | kota | acak |
|---|---|---|---|---|
| `parse()` lolos tiap bagian | ya | ya | ya | ya |
| ≤ 60 pernyataan per bagian (lebih → `scripts`) | ya (20 + 44 + 37) | ya | ya | ya |
| Berjalan sampai selesai, 0 tabrakan | ya | ya | ya | ya |
| M3: tidak menyemprot di `noSpray` | 0,0 L | 0,0 L | – | – |
| M3: envelope ≥ 90% | 100% | 100% | – | – |
| M3: cakupan ≥ 98% (skor resmi) | 98% | 100% | – | – |
| M4: `pickup`/`drop` diterima, misi `completed` | – | – | ya | ya |
| M4: tidak masuk `nofly` | – | – | 0,0 s | 0,0 s |
| M4: grade ≥ silver | – | – | gold | gold |

Semua kriteria terpenuhi tanpa angin.

**Catatan skor M3.** Skor di tabel adalah satu run semua bagian (A `26707f2` menambah mode beberapa
bagian dalam satu run ke `runHeadless`). Alat replay juga masih menerbangkan tiap bagian sendiri-sendiri
untuk memeriksa bagian itu (skor per bagian sawah 56, 55, 65); angka per bagian itu tidak dipakai, karena
tiap bagian hanya menyiram sebagian lahan. Run headless berakhir seperti pemain menekan Selesai begitu
skrip habis (`ended_by_player`); di peramban misi M3 baru berakhir sendiri bila cakupan ≥ 90% dan drone
di H.

## Dengan angin (uji kepekaan)

Replay headless tanpa angin. Di peramban, simulator mengundi angin acak tiap run (`randomWind`: 0,5–7 m/s,
kadang 9–12 m/s), jadi angka di bawah memakai angin tetap dari config dunia untuk melihat kepekaan rute:
sawah 1,5 m/s ke 270°, lahan 1,54 m/s ke 40°, hembusan 0,2.

Diulang 2026-12-12 (rumus sekarang, satu run):

| Dunia | Tanpa kompensasi | Dengan `params.wind` | Perkiraan B (dengan `params.wind`) |
|---|---|---|---|
| m3_agri/sawah | **91 gold**: cakupan 89%, noSpray 10,5 L, terbuang 14% | **97 gold**: cakupan 97%, noSpray **0,0 L**, terbuang 6% | 97% |
| m3_agri/lahan | **88 gold**: cakupan 85%, noSpray 17,9 L, terbuang 16% | **95 gold**: cakupan 96%, noSpray **0,0 L**, terbuang 12% | 99% |
| m4_delivery/kota, acak | 98 dan 97 gold | 98 dan 97 gold | – |

(Riwayat 2026-12-07: sawah 90% → 96%, lahan 81% → 90%.)

Envelope tetap 100%, tangki tidak pernah kosong, 0 tabrakan di semua kasus.

**Kompensasi (`params.wind`, opsional).** Semprot jatuh bergeser `tinggi/4 × kecepatan angin` searah
tiupan (`src/agri.js`). Bila `params.wind = {speed, dir}` dikirim:

- lajur dihitung di tempat semprot jatuh, lalu jalur drone digeser melawan angin sejauh hanyutan itu;
- zona rintangan ikut digeser ke koordinat jatuh;
- model dosis B memakai angin yang sama.

Hasilnya, semprot di zona noSpray hilang (10–18 L → 0 L), cakupan naik 8–11 poin, dan skor naik 6–7.

### Gap yang tersisa dan sebabnya

1. **Cakupan dengan angin < 98%** (sawah 97%, lahan 96%), dan model B sedikit optimis (lahan: 99% vs
   resmi 96%; saat 2026-12-07 selisihnya 100% vs 90%). Peta dosis resmi lahan menunjukkan 5 sel kurang dan 2 sel lebih. Semuanya di ujung lajur
   dekat blok noSpray, tempat drone mengerem dan berbelok. Sebabnya efek angin pada gerak drone yang tidak
   ditiru model B (`src/flight.js`):
   - hembusan mendorong drone (`speed × gust × 0,45`);
   - terbang melawan angin memperlambat drone (≈ 7% pada 1,5 m/s), jadi dosis per sel naik;
   - arah angin berayun (`veer`).

   Model B hanya meniru geser jatuhnya semprot. Karena angin di peramban diundi tiap run, menyetel rute
   pada satu seed angin tidak akan menjamin hasil di run lain. Gap ini dicatat, bukan ditutupi.
2. **Angin harus diketahui saat merencanakan.** Sejak A `24d3700` gateway mengisi `params.wind` dari angin
   run (permintaan 1 di bawah, selesai); tanpa angin itu planner merencanakan untuk angin nol.
3. **Model B vs resmi tanpa angin:** sawah 97% vs 98%, lahan 100% vs 100%. Selisih ±2 poin berasal dari
   profil kecepatan `goto` yang ditiru secara rata-rata (`core/simdose.py`).

## Perubahan B yang membuat kriteria tercapai

| Perubahan | Berkas | Alasan (diukur dengan replay) |
|---|---|---|
| Model dosis simulator (`spray_model = "sim"`) | `core/simdose.py`, `core/metrics.py` | model lama (lebar sapuan) menganggap sel tersapu = dosis cukup, tidak sesuai skor resmi; model baru meniru grid sel, lingkaran jatuh `swath/2 + 0,35·cell`, dosis tepat `[lo, hi]`, profil kecepatan `goto` (mulai 1,5 m/s, τ 0,5 s, rem 4 m/s²), tangki 200 L / 10 L/s |
| Jarak lajur = 0,7–0,8 × diameter lingkaran jatuh | `coverage/boustrophedon.py` | jarak = lebar sapuan meninggalkan sel di antara lajur di bawah `lo` |
| Titik ancang-ancang 12 m sebelum lajur | `coverage/sweep.py` | `goto` jauh membelok ke target; tanpa ancang-ancang simpangan lajur ~1 m, dengan ancang-ancang 0,25–0,38 m |
| Dipendekkan/dibuang bila menabrak atau keluar peta | `integration/obstacles.py` `shorten_leads` | lahan: gedung di dalam lahan |
| Ujung lajur di tepi noSpray dipendekkan 0,35 m | `coverage/sweep.py` | drone melewati titik akhir ~0,3 m dan mulai menyemprot ~0,25 m lebih awal |
| Diam 1 s sebelum menyemprot setelah lompatan | `integration/obstacles.py` | menyemprot saat masih turun dari lompatan menumpahkan semprot ke noSpray |
| Lajur tidak dipotong untuk isi ulang bila muat satu tangki penuh | `coverage/sweep.py` | sambungan potongan memberi dosis berlebih |
| Zona rintangan memotong lajur | `coverage/sweep.py`, `contract.py` | lompatan pendek di tengah lajur memberi potongan nol dan tabrakan |
| `params.wind` opsional | `contract.py`, `coverage/sweep.py`, `core/simdose.py` | lihat bagian angin |

## Permintaan ke A (tidak diubah oleh B)

1. **(Selesai, A `24d3700`.) Kirim angin run ke planner** sebagai `params.wind = {speed, dir}` (konvensi `Flight.wind`: `dir` =
   arah tiup, derajat). Angin diundi di peramban (`randomWind`), jadi hanya gateway/peramban yang tahu.
   Planner menerimanya sekarang (divalidasi: `speed` 0–30, `dir` −360–720). Tanpa kiriman ini rencana
   M3 tidak mengompensasi angin.
2. **(Selesai, A `26707f2`: baterai dan tangki berlanjut antarbagian, di headless dan peramban.) Baterai tidak dibawa antarbagian** di replay headless (`runHeadless` mulai 100% tiap bagian). Bila
   simulator di peramban juga mengisi baterai di H, tidak ada beda. Bila tidak, A perlu memastikan
   bagian berikutnya mulai dengan baterai sisa. Tiap bagian rencana selalu berakhir mendarat di H.
3. (Selesai, A `26707f2`.) (Saran) Mode headless "beberapa skrip dalam satu misi" agar grade gabungan M3 bisa dihitung resmi tanpa
   menyambung log.

## Uji otomatis

`tests/test_simdose.py`:

- model dosis: kekekalan liter, noSpray, tangki kosong, waktu lajur 16 m = 5,1 s seperti jejak replay;
- geser angin sesuai konvensi simulator;
- pemendekan ujung lajur dan ancang-ancang;
- zona rintangan;
- validasi `params.wind`;
- cakupan model ≥ 95% di sawah/lahan dengan dan tanpa angin;
- replay M4 acak dengan `parse()` dan `runHeadless` simulator (dilewati bila Node.js atau `src/` tidak ada).
