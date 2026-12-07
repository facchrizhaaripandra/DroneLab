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
4. Untuk M3, log sampel semua bagian disambung berurutan waktu dan dinilai ulang dengan
   `replayAgri`/`agriSummary`. Ini meniru simulator yang menjalankan `scripts` berurutan dalam satu misi
   ("Bagian 1 dimuat. Jalankan, lalu pilih bagian berikutnya").

Kode simulator (`src/`) tidak diubah. `replay_parts.mjs` hanya mengimpornya.

## Skor resmi tanpa angin (B8 + B9)

| Dunia | Bagian (pernyataan) | parse() | Skor per bagian | Ringkasan resmi | Perkiraan B |
|---|---|---|---|---|---|
| m3_agri/sawah | 2 (59, 33) | lolos | 73 silver, 65 bronze | cakupan **99%**, terbuang 6%, envelope 100%, noSpray 0,0 L, tangki kosong 0×, 0 tabrakan | cakupan 97% |
| m3_agri/lahan | 1 (41) | lolos | 97 gold | cakupan **99%**, terbuang 10%, envelope 100%, noSpray 0,0 L, tangki kosong 0×, 0 tabrakan | cakupan 100% |
| m4_delivery/kota | 1 (15) | lolos | **100 gold** | jatuh 0,0 m dari pusat zona; 0 tabrakan; baterai 90%; 0,0 s di zona terlarang | 94 s* |
| m4_delivery/acak | 1 (13) | lolos | **100 gold** | jatuh 0,0 m dari pusat zona; 0 tabrakan; baterai 91%; 0,0 s di zona terlarang | 82 s* |

\* `stats.est_time_s` dengan model waktu tahap 6 (`docs/asumsi.md` butir 45): waktu terbang sampai mendarat
lagi di H. Misi M4 di simulator selesai saat `drop()` berhasil; waktu sampai drop menurut model 52 s
(kota) dan 52 s (acak), simulator 54 s (`docs/rl.md` R3). Saat tahap 4 kolom ini 52 s dan 37 s (model
lama tanpa batas naik/turun).

### Kriteria bagian 4

| Kriteria | sawah | lahan | kota | acak |
|---|---|---|---|---|
| `parse()` lolos tiap bagian | ya | ya | ya | ya |
| ≤ 60 pernyataan per bagian (lebih → `scripts`) | ya (59 + 33) | ya | ya | ya |
| Berjalan sampai selesai, 0 tabrakan | ya | ya | ya | ya |
| M3: tidak menyemprot di `noSpray` | 0,0 L | 0,0 L | – | – |
| M3: envelope ≥ 90% | 100% | 100% | – | – |
| M3: cakupan ≥ 98% (skor resmi) | 99% | 99% | – | – |
| M4: `pickup`/`drop` diterima, misi `completed` | – | – | ya | ya |
| M4: tidak masuk `nofly` | – | – | 0,0 s | 0,0 s |
| M4: grade ≥ silver | – | – | gold | gold |

Semua kriteria terpenuhi tanpa angin.

**Catatan skor per bagian M3.** Tiap bagian sawah dinilai sendiri oleh `runHeadless`, seolah pemain menekan
Selesai setelah bagian itu (`ended_by_player`), jadi tiap bagian hanya melihat sebagian lahan (73 dan 65).
Skor yang relevan adalah gabungan kedua bagian (kolom Ringkasan resmi). Grade gabungan tidak dihitung
karena `runHeadless` tidak punya mode "beberapa skrip dalam satu misi". Yang dinilai ulang hanya komponen
dosis, envelope dan tangki dengan kode simulator.

## Dengan angin (uji kepekaan)

Replay headless tanpa angin. Di peramban, simulator mengundi angin acak tiap run (`randomWind`: 0,5–7 m/s,
kadang 9–12 m/s), jadi angka di bawah memakai angin tetap dari config dunia untuk melihat kepekaan rute:
sawah 1,5 m/s ke 270°, lahan 1,54 m/s ke 40°, hembusan 0,2.

| Dunia | Tanpa kompensasi | Dengan `params.wind` | Perkiraan B (dengan `params.wind`) |
|---|---|---|---|
| m3_agri/sawah | cakupan 90%, noSpray 9,0 L, terbuang 12% | cakupan **96%**, noSpray **0,0 L**, terbuang 6% | 97% |
| m3_agri/lahan | cakupan 81%, noSpray 9,7 L, terbuang 14% | cakupan **90%**, noSpray **0,0 L**, terbuang 11% | 100% |
| m4_delivery/kota, acak | 100 gold | 100 gold | – |

Envelope tetap 100%, tangki tidak pernah kosong, 0 tabrakan di semua kasus.

**Kompensasi (`params.wind`, opsional).** Semprot jatuh bergeser `tinggi/4 × kecepatan angin` searah
tiupan (`src/agri.js`). Bila `params.wind = {speed, dir}` dikirim:

- lajur dihitung di tempat semprot jatuh, lalu jalur drone digeser melawan angin sejauh hanyutan itu;
- zona rintangan ikut digeser ke koordinat jatuh;
- model dosis B memakai angin yang sama.

Hasilnya, semprot di zona noSpray hilang (9 L → 0 L) dan cakupan naik 6–9 poin.

### Gap yang tersisa dan sebabnya

1. **Cakupan dengan angin < 98%** (sawah 96%, lahan 90%), dan model B terlalu optimis (lahan: 100% vs
   resmi 90%). Peta dosis resmi lahan menunjukkan 5 sel kurang dan 2 sel lebih. Semuanya di ujung lajur
   dekat blok noSpray, tempat drone mengerem dan berbelok. Sebabnya efek angin pada gerak drone yang tidak
   ditiru model B (`src/flight.js`):
   - hembusan mendorong drone (`speed × gust × 0,45`);
   - terbang melawan angin memperlambat drone (≈ 7% pada 1,5 m/s), jadi dosis per sel naik;
   - arah angin berayun (`veer`).

   Model B hanya meniru geser jatuhnya semprot. Karena angin di peramban diundi tiap run, menyetel rute
   pada satu seed angin tidak akan menjamin hasil di run lain. Gap ini dicatat, bukan ditutupi.
2. **Gateway belum mengirim angin.** Kompensasi hanya bekerja bila angin run diketahui saat merencanakan.
   Ini permintaan ke A (di bawah). Tanpa itu planner merencanakan untuk angin nol.
3. **Model B vs resmi tanpa angin:** sawah 97% vs 99%, lahan 100% vs 99%. Selisih ±2 poin berasal dari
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

1. **Kirim angin run ke planner** sebagai `params.wind = {speed, dir}` (konvensi `Flight.wind`: `dir` =
   arah tiup, derajat). Angin diundi di peramban (`randomWind`), jadi hanya gateway/peramban yang tahu.
   Planner menerimanya sekarang (divalidasi: `speed` 0–30, `dir` −360–720). Tanpa kiriman ini rencana
   M3 tidak mengompensasi angin.
2. **Baterai tidak dibawa antarbagian** di replay headless (`runHeadless` mulai 100% tiap bagian). Bila
   simulator di peramban juga mengisi baterai di H, tidak ada beda. Bila tidak, A perlu memastikan
   bagian berikutnya mulai dengan baterai sisa. Tiap bagian rencana selalu berakhir mendarat di H.
3. (Saran) Mode headless "beberapa skrip dalam satu misi" agar grade gabungan M3 bisa dihitung resmi tanpa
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
