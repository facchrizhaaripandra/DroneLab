# Jalur pembelajaran (RL) planner B

Status (2026-12-12): **R1 (usulan, menunggu persetujuan A); R2–R9 selesai; R10-3 selesai: kebijakan M3
berangin `rl_coverage-v3-s2` dibekukan (bagian R10-3b), M4 tetap `rl_delivery-v1-s0`.** Tabel R8–R9 di bawah
adalah hasil v1 sebelum R10 (tanpa angin, tanpa jeda di H); tabel terbaru ada di R10-3b dan
`experiments/results/rl/rl_vs_klasik*.md`.
Pustaka latih (`requirements-rl.txt`: PyTorch CPU, Gymnasium, stable-baselines3, sb3-contrib) hanya untuk
`experiments/rl_train.py`; layanan `/plan` cukup numpy.

## R1. Keputusan K5 (usulan untuk disetujui A)

| Hal | Usulan | Alasan |
|---|---|---|
| Yang dipelajari | **Urutan**, bukan geometri. M3: lajur berikutnya + arahnya. M4: paket berikutnya. | Lajur, ancang-ancang, isi ulang, kompensasi angin, lompatan rintangan, turun 1,5 m untuk pickup/drop sudah lolos skor resmi di planner klasik (`docs/hasil_integrasi.md`). RL tidak boleh merusak keselamatan; ruang aksi kecil muat jadwal latih. |
| Lintasan antar titik | Tetap planner klasik: graf visibilitas noFly (M4), garis lurus + lompatan rintangan (M3, M4). | Sama dengan default K5. |
| Algoritma | PPO dengan topeng aksi (MaskablePPO, sb3-contrib), CPU. Inferensi di layanan **tanpa PyTorch**: bobot diekspor ke `.npz`, forward pass numpy. | Aksi diskrit bertopeng; layanan tetap ringan (keputusan 6 Des). |
| State, aksi, reward | lihat R2 | |
| Definisi "jalan" | Dari simulator, `params.planner="rl"` pada sawah, lahan, kota, acak: jalur RL → skrip DSL → drone terbang sendiri sampai misi `completed`, tanpa pelanggaran fatal (noFly, semprot di noSpray, pickup/drop di atas 3 m), skor resmi dicatat. Tidak wajib mengalahkan klasik; dilaporkan jujur (R9). | Default K5. |
| Fallback | Bobot hilang, inferensi gagal, atau lewat batas waktu → planner klasik, `warnings`, `meta.planner = "classical"`. | Aturan RL bersama. |

**Batas yang perlu disadari A.** Dunia M4 di simulator hanya punya **satu paket** (`mission.pickup/drop`
tunggal). Urutan satu paket hanya satu, jadi pada kota dan acak RL pasti memberi rute yang sama dengan
klasik. RL M4 dilatih pada instans acak banyak paket (`rl/worlds.py random_delivery`), tetapi
perbedaannya hanya terlihat bila format dunia banyak paket ada. Pada M3, sawah punya 8 lajur dan lahan 5
lajur (16 dan 10 aksi): ruang kecil, sehingga RL kemungkinan besar menyamai urutan klasik, bukan
melampauinya.

## R2. Lingkungan latih (`dronelab_planner/rl/`)

Antarmuka gaya Gymnasium (`reset`, `step`, `action_masks`), hanya numpy.

| | M3 `CoverageEnv` | M4 `DeliveryEnv` |
|---|---|---|
| Dunia | `rl.worlds.gateway_problem(misi, varian)`: problem **sama persis** dengan `/plan` (batas gateway, rintangan, angin). Kurikulum: `random_field(seed)` (lahan 16–40 × 12–32 m, 0–2 noSpray, tepi di grid sel) | `gateway_problem` (kota, acak) dan `random_delivery(seed)` (2–8 paket, 0–2 noFly) |
| Dasar | Rancangan sapuan terbaik boustrophedon (`best_config`) atau cepat (`quick_config`); RL mengisi `SweepConfig.order` | `RoutingInstance` (jalan memutar noFly, turun 1,5 m, sortie & isi baterai) |
| State | tiap lajur: ujung awal/akhir (ternormalisasi), panjang, sudah; + posisi, sisa tangki, progres (maks 24 lajur → 148 angka) | tiap paket: ambil, antar, muatan, sudah; + posisi, sisa baterai, progres (maks 8 paket → 52 angka) |
| Aksi | 2 × lajur + arah; topeng: lajur selesai, dan **arah tanpa ancang-ancang lurus** (lihat R3) | indeks paket; topeng: sudah dikirim |
| Reward | −Δ panjang jalur 3D / panjang lajur total tiap langkah; akhir episode: −0,5 per poin cakupan < 100 (model dosis simulator), −5 per pelanggaran (sel noSpray tersemprot, tangki kosong, …) | −Δ jarak / (2 × jarak terjauh dari H) − 10 × Δ paket tak layak baterai; jumlahnya = −biaya planner klasik |
| Parameter fisika | `backend/contracts/sim-params.json` (A15): `rl.simparams.mismatches()` memastikan konstanta planner sama (tes) | sama |

Urutan klasik yang dimainkan di lingkungan memberi rencana **identik** dengan planner klasik (tes
`test_external_lane_order_reproduces_classical_plan`). Satu langkah ±2 ms.

## R3. Uji paritas lingkungan ↔ simulator

`python experiments/rl_parity.py`: jalur yang sama dinilai lingkungan latih (metrik planner) dan simulator
(skrip → `parse()` → `runHeadless`, kode simulator sendiri). Tanpa angin. Toleransi: cakupan ≤ 5 poin,
waktu ≤ 10%, pelanggaran zona identik.

| Kasus | Cakupan latih / sim (selisih) | Waktu latih / sim (selisih) | Pelanggaran zona latih / sim | Lulus |
|---|---|---|---|---|
| sawah: urutan klasik | 96.9% / 99.0% (-2.1) | 302 s / 303 s (0%) | tidak / tidak | ya |
| sawah: urutan dibalik | 96.9% / 93.8% (+3.1) | 304 s / 304 s (0%) | tidak / tidak | ya |
| sawah: urutan acak 0 | 96.9% / 95.9% (+1.0) | 343 s / 342 s (0%) | tidak / tidak | ya |
| sawah: urutan acak 1 | 97.4% / 97.9% (-0.5) | 352 s / 348 s (1%) | tidak / tidak | ya |
| sawah: urutan acak 2 | 96.9% / 93.8% (+3.1) | 355 s / 352 s (1%) | tidak / tidak | ya |
| lahan: urutan klasik | 100.0% / 98.5% (+1.5) | 123 s / 124 s (1%) | tidak / tidak | ya |
| lahan: urutan dibalik | 94.1% / 82.4% (+11.8) | 122 s / 122 s (0%) | tidak / tidak | **tidak** (ditopeng, tidak bisa dipilih RL) |
| lahan: urutan acak 0 | 100.0% / 95.6% (+4.4) | 124 s / 124 s (1%) | tidak / tidak | ya |
| lahan: urutan acak 1 | 100.0% / 100.0% (+0.0) | 122 s / 124 s (1%) | tidak / tidak | ya |
| lahan: urutan acak 2 | 100.0% / 98.5% (+1.5) | 137 s / 138 s (1%) | tidak / tidak | ya |
| lahan: lajur menembus noSpray (sengaja) | 100.0% / 98.5% (+1.5) | 139 s / 139 s (0%) | ya (16 sel) / ya (40,5 L) | ya |
| kota: urutan klasik | – | 52 s / 54 s (5%) | tidak / tidak | ya |
| acak: urutan klasik | – | 52 s / 54 s (3%) | tidak / tidak | ya |
| kota (+ zona noFly uji): rute menembus noFly (sengaja) | – | 50 s / 52 s (4%) | ya (2 segmen) / ya (3,1 s) | ya |

Sejak Peran A menghapus zona noFly M4, kasus pelanggaran noFly memakai dunia uji sendiri: salinan peta kota ditambah satu zona noFly di jalur lurus (`rl_parity.nofly_test_world`; `replay_parts.mjs` menerima path berkas dunia). Waktu M4 menghitung manuver capit otomatis bila simulator memilikinya (`docs/asumsi.md` butir 51).

**Lulus untuk semua jalur yang bisa dipilih RL.** Yang diperbaiki agar lulus (temuan R3):

1. **Sel noSpray tersemprot selalu terhitung 0** di model dosis (`core/simdose.py`): semprot yang jatuh di
   sel noSpray masuk total liter, bukan grid, padahal hitungan sel membaca grid. Sekarang dihitung per sel.
   Rencana klasik tidak terpengaruh (skor resmi noSpray 0,0 L), tetapi tanpa perbaikan ini RL tidak
   dihukum bila menyemprot zona larangan.
2. **Model waktu** (`core/metrics.py`), diukur terhadap simulator:
   - naik/turun dibatasi kecepatan tegak simulator (`goto` 3 m/s, `takeoff` 2,5 m/s, `land` 1,5 m/s);
   - M3: `speed(3.5)` hanya dari `spray("on")` pertama sampai `spray("off")` terakhir tiap sortie, selebihnya
     `speed(8)` (seperti skrip);
   - biaya tiap `goto` **0,35 s + 2,5 s per 180° belok** (memutar badan menghadap target). Dua angka ini
     dipas dari 10 kasus pertama; uji silang tinggalkan-satu ≤ 4,7%, dan dua urutan acak yang tidak ikut
     dipas (sawah/lahan acak 1–2) ≤ 1%;
   - M4: misi simulator selesai saat `drop()` berhasil (`src/missions.js`), jadi waktu yang dinilai =
     `time_to_last_drop`. `est_time_s` tetap waktu terbang penuh sampai mendarat di H.
3. **Lajur tanpa ancang-ancang lurus** (lahan dibalik): titik ancang-ancang di belakang gedung dibuang,
   drone mulai menyemprot sambil memutar badan, lajur melengkung; model dosis menganggap lajur lurus
   (94% vs 82%). Arah seperti itu **ditopeng** di `CoverageEnv` bila arah sebaliknya punya ancang-ancang.

**Risiko yang tersisa.** Selisih cakupan sampai 4,4 poin (model lebih optimis pada beberapa urutan).
RL bisa belajar memanfaatkan selisih ini. Mitigasi: angka akhir R8/R9 hanya dari skor resmi simulator;
bila RL memilih urutan yang skor resminya turun, itu dilaporkan. Angin tidak diuji di paritas (replay
headless tanpa angin; lihat `docs/hasil_integrasi.md`).

## R4. Pelatihan (`experiments/rl_train.py`)

MaskablePPO (sb3-contrib 2.9.2, PyTorch 2.15 CPU), MLP 64-64 tanh, lr 3e-4, n_steps 1024, batch 128,
gamma 1, ent_coef 0,01, seed 0. Episode: dunia acak ber-seed (80%) atau dunia gateway (20%). Uji: 50 seed
(1 000 000–1 000 049) yang tidak pernah dipakai latih, dinilai dengan reward lingkungan.

| Tugas | Langkah | Waktu latih | Kurva (reward rata-rata 10% awal → 10% akhir) | Uji 50 seed: RL vs klasik (lebih baik / sama / lebih buruk) | Dunia gateway (reward RL / klasik) |
|---|---|---|---|---|---|
| coverage | 200 000 | 745 s | −7,44 → −7,00 | −6,86 vs −6,75 (18 / 0 / 32) | sawah −4,97 / −5,91; lahan −5,06 / −5,50 |
| delivery | 300 000 | 386 s | −6,19 → −6,09 | −7,38 vs −6,62 (0 / 8 / 42) | kota, acak: sama (1 paket) |

Kurva lengkap: `experiments/results/rl/<tugas>_kurva.csv`. Pada M4, kebijakan RL kalah dari Clarke–Wright +
pencarian lokal di instans acak banyak paket; pada M3 RL sedikit kalah rata-rata di lahan acak, tetapi
menurut model latih RL lebih baik di sawah dan lahan.

## R5–R7. Layanan dan bobot beku

- `params.planner = "rl"` di `/plan`: `rl/planner.py` memuat bobot, memainkan kebijakan (numpy, deterministik),
  membangun rencana dengan planner klasik (`CoverageEnv.plan` / `DeliveryEnv.plan`), menilai dengan metrik yang
  sama, dan menolak rencana yang melanggar aturan. Jika bobot tidak ada, hash tidak cocok, waktu habis, atau
  rencana melanggar aturan, layanan jatuh ke planner klasik, menulis `warnings`, dan mengisi
  `meta.planner = "classical"` (tes `test_rl_request_falls_back_to_classical_with_warning`,
  `test_rl_planner_used_when_weights_exist`). Default tetap klasik.
- Bobot beku (`models/`, dibaca `rl/policy.py`; lokasi dapat diganti dengan env `DRONELAB_RL_MODELS`):

| Berkas | `model_version` | seed | sha256 |
|---|---|---|---|
| `rl_coverage.npz` | `rl_coverage-v1-s0` | 0 | `59b662428593…` (lengkap di `rl_coverage.json`) |
| `rl_delivery.npz` | `rl_delivery-v1-s0` | 0 | `e13a88f0a749…` (lengkap di `rl_delivery.json`) |

  Saat ekspor, aksi inferensi numpy diperiksa sama dengan aksi PyTorch.

## R8–R9. Skor resmi simulator: RL vs klasik (v1, sebelum R10)

Satu perintah (sekitar 30 s):

```bash
python experiments/rl_compare.py            # --repeats 3 (bawaan)
```

Perintah ini menjalankan dua planner × empat dunia × 3 ulangan: `/plan` → skrip DSL → `parse()` → terbang
headless dengan kode simulator, tanpa angin. Tabel ditulis ke
`experiments/results/rl/rl_vs_klasik.md`, dan semua ulangan mentah ke `rl_vs_klasik.json`. Ketiga ulangan
identik, karena kebijakan dan replay headless sama-sama deterministik, jadi sebarannya 0. Kolom "Model B"
adalah perkiraan planner, bukan skor resmi.

Catatan 2026-12-12: tabel ini riwayat R3 (model `rl_coverage-v1-s0`, rumus skor M3 sebelum A `26707f2`,
skor sawah per bagian). Angka yang berlaku, dengan rumus sekarang dan skor satu run, ada di
`experiments/results/rl/rl_vs_klasik.md`: sawah klasik 98 dan RL v3 98, lahan 99 (RL jatuh ke klasik), kota
98, acak 97 gold.

| Dunia | Planner | Skor resmi (per bagian) | Cakupan | Terbuang | Waktu sim (s) | Baterai terpakai (%) | Pelanggaran zona | Misi selesai | Model B: panjang (m) / waktu (s) / energi |
|---|---|---|---|---|---|---|---|---|---|
| m3_agri/sawah | classical | 69.0 (73 silver, 65 bronze) | 99.0% | 5.6% | 310.5 | 38 | noSpray 0.0 L | ya | 1096 / 302 / 37.7 |
| m3_agri/sawah | rl `rl_coverage-v1-s0` | 69.0 (70 silver, 68 bronze) | 97.9% | 5.7% | 290.2 | 33 | noSpray 0.0 L | ya | 963 / 281 / 33.1 |
| m3_agri/lahan | classical | 97.0 (97 gold) | 98.5% | 10.0% | 124.6 | 15 | noSpray 0.0 L | ya | 403 / 123 / 13.8 |
| m3_agri/lahan | rl `rl_coverage-v1-s0` | 96.0 (96 gold) | 97.1% | 9.9% | 112.8 | 13 | noSpray 0.0 L | ya | 374 / 111 / 12.8 |
| m4_delivery/kota | classical | 100.0 (100 gold) | – | – | 54.5 | 10 | noFly 0.0 s | ya | 418 / 94 / 12.6 |
| m4_delivery/kota | rl `rl_delivery-v1-s0` | 100.0 (100 gold) | – | – | 54.5 | 10 | noFly 0.0 s | ya | 418 / 94 / 12.6 |
| m4_delivery/acak | classical | 100.0 (100 gold) | – | – | 53.6 | 9 | noFly 0.0 s | ya | 299 / 82 / 9.1 |
| m4_delivery/acak | rl `rl_delivery-v1-s0` | 100.0 (100 gold) | – | – | 53.6 | 9 | noFly 0.0 s | ya | 299 / 82 / 9.1 |

Keempat dunia jalan dengan RL: `parse()` lolos, misi selesai, noSpray 0,0 L, 0 tabrakan, 0 s di noFly.

**Kesimpulan jujur: RL tidak mengalahkan klasik dalam skor.**
- **M4:** hasil identik, karena dunia simulator hanya punya satu paket.
- **sawah:** skor rata-rata sama (69,0). Cakupan RL 1,0 poin lebih rendah (99,0% → 97,9%), tetapi RL lebih
  cepat 20 s dan memakai baterai 5 poin lebih sedikit.
- **lahan:** skor RL turun 1 (97 → 96). Cakupan turun 1,5 poin (98,5% → 97,1%), dan RL lebih cepat 12 s.

Model latih justru menilai urutan RL lebih baik (cakupan 97% / 100%). Inilah risiko yang dicatat di R3:
kebijakan memanfaatkan selisih model dosis dengan simulator (sampai ±4 poin). Planner klasik tetap default.
RL hanya dipakai bila diminta dengan `params.planner = "rl"`.

Perbaikan yang mungkin (belum dikerjakan): mempersempit selisih model dosis pada urutan non-boustrophedon,
menambah dunia M4 banyak paket di simulator (permintaan ke A), dan menambah langkah latih delivery.

## R10-3. Paritas dengan angin dan jeda di H (2026-12-12)

Lingkungan latih M3 sekarang memakai aturan simulator 26707f2 (jeda di H, ganti baterai < 60 %,
`core/padservice.py`) dan angin (`params.wind` → `constraints.wind`). Paritas diulang:

- `python experiments/rl_parity.py`: tanpa angin, **semua jalur yang bisa dipilih RL lulus**
  (sawah selisih waktu 1 %, lahan 2–7 %). Hasil: `experiments/results/rl/paritas_tenang.{md,json}`.
- `python experiments/rl_parity.py --wind --seeds 5 --jobs 6`: petak sawah 01, 10, 14, 17 dan
  lahan tetap × angin 1,5 m/s ke 0°, 3 m/s ke 90°, 4,5 m/s ke 225° × 4 urutan = 60 kasus, 53 bisa
  dipilih RL; simulator diterbangkan dengan 5 seed hembusan dan model dibandingkan dengan
  rata-ratanya. **53/53 lulus.** Cakupan: selisih rata-rata 0,3–1,0 poin per kecepatan angin,
  terbesar 4,0. Waktu: semua ≤ 10 % (model 4–7 % lebih cepat, sama dengan lahan tanpa angin).
  Zona noSpray identik, 0 tabrakan. Sebaran cakupan simulator antar-seed: rata-rata 1,2 poin,
  terbesar 5,9. Hasil: `experiments/results/rl/paritas_angin.{md,json}`.

Mengapa rata-rata seed: browser mengundi hembusan per run (`src/sky.js`: kekuatan 0,15–0,45 dan
seed acak), jadi satu replay seed 0 hanya satu kemungkinan. Contoh lahan tetap, angin 3 m/s, urutan
klasik: seed 0 memberi 80,9 %, 10 seed memberi 80,9–86,8 % (rata-rata 84,3 %); model 87,3 %.

Yang diperbaiki agar lulus (urutan temuan):

1. **Alat ukur** (`rl_parity.py`, `replay_parts.mjs`): waktu dibandingkan tanpa jeda di H (bagian
   diterbangkan satu per satu, model dikurangi `pad_s`), cakupan dari semua bagian diterbangkan
   penuh (`parts_joined`; run tunggal berhenti begitu cakupan ≥ 90 %), tangki diisi penuh di awal
   tiap bagian pada log gabungan (event `refill` sekarang hanya membawa air yang sempat masuk).
2. **Waktu melawan angin** (`core/metrics.py` `_Clock`): gerak mendatar melawan angin lebih lambat,
   sama dengan model dosis (`simdose.upwind_speed`). Sebelumnya waktu model 7–9 % terlalu cepat
   dalam angin (38/53 lulus → 49/53).
3. **Hembusan** (`core/simdose.py` `gust_dose_factors`): sebagian hembusan lolos dari koreksi
   kontroler (`src/flight.js`: 0,45 × hembusan × angin) dan mendorong drone sepanjang lajur, jadi
   dosis lokal naik-turun sampai ±20 % pada 4,5 m/s. Model dosis rata-rata selalu lebih optimis:
   sel di dekat batas lo/hi bisa keluar batas. Cakupan model sekarang **cakupan harapan**: rata-rata
   bagian sel tepat dosis bila dosis dikali 9 kuantil faktor hembusan (kekuatan 0,3, rata-rata
   browser). Tambalan (`coverage/patch.py`) tetap memakai dosis rata-rata agar sebanding dengan
   dosis nyata. (49/53 → 52/53 seed 0 → 53/53 rata-rata 5 seed.)

Dampak ke planner klasik (`random_worlds.py --only m3 --send-wind`, 24 petak sawah + lahan):
angin 4,5 m/s ke 225° skor rata-rata sawah 84,1 → 85,7, angin 3 m/s ke 90° 91,8; semua selesai,
0 tabrakan.

Dampak perbaikan isi ulang (di bawah) ke paritas: diulang, tetap 53/53 berangin dan 13/13 tanpa
angin.

## R10-3b. Kebijakan M3 berangin `rl_coverage-v3-s2` (beku 2026-12-12)

Lingkungan (`rl/env_coverage.py`):

- **State** 151 = 24 slot lajur × 6 + [posisi x, z, sisa tangki, pecahan lajur selesai, angin x, z
  (m/s ÷ 5, arah tiup), baterai 0..1]. Kurikulum dunia acak berangin (`rl/worlds.py
  curriculum_wind`: 25 % tenang, sisanya 1–5 m/s), dunia gateway sawah/lahan tenang, 3 m/s ke 90°,
  4,5 m/s ke 225°.
- **Reward (v3)**: jumlah satu episode = perkiraan skor resmi M3 − 100 (`core/padservice.py
  m3_score_estimate`, rumus `src/scoring.js`: cakupan 40, pemborosan 20, efisiensi 20 = faktor
  waktu 360–660 s dan ganti baterai × cakupan, ketinggian/kecepatan 10, tangki 10), −5 per
  pelanggaran lain. Per langkah: poin efisiensi yang hilang karena tambahan waktu/ganti baterai;
  di akhir koreksi dari model dosis. (v2 memakai waktu + 0,5/poin cakupan dan kalah 0,5–0,7 poin
  dari klasik pada angin tenang dan 3 m/s.)
- **Isi ulang mengikuti angin** (`coverage/sweep.py liters`): air per lajur dihitung dengan
  kecepatan melawan angin (`simdose.upwind_speed`). Sebelumnya, pada 4,5 m/s, 10–18 dari 25
  rencana RL ditolak karena tangki habis di tengah lajur (klasik lolos karena pencariannya
  membuang rencana yang melanggar).

Pelatihan: MaskablePPO, 200.000 langkah, 3 seed (±15 menit per seed, CPU). Seed 2 dipilih dari
perbandingan skor resmi di bawah (dunia yang sama dipakai untuk memilih, jadi angkanya sedikit
optimis). `models/rl_coverage.json` memuat hash, hyperparameter, dan hasil uji model B.

**Pengaman** (`rl/planner.py`): rencana RL M3 dibandingkan dengan rencana urutan klasik pada
rancangan sapuan yang sama dengan `m3_score_estimate`; RL dipakai hanya bila perkiraannya lebih
tinggi ≥ 0,05 poin, selain itu rencana klasik + peringatan ("perkiraan skor rencana RL … tidak lebih
tinggi …"), `meta.planner = "classical"`. Tanpa pengaman, kebijakan kadang memilih urutan yang
menurut model B sendiri lebih lambat (petak 16: 650 s vs 549 s).

Skor resmi (`python experiments/rl_compare_wind.py`, hasil
`experiments/results/rl/rl_vs_klasik_angin.{md,json}`, 3 seed hembusan, selisih RL − klasik per
dunia, 24 petak sawah + lahan):

| Angin | Skor sawah klasik → RL | Lahan klasik → RL | RL dipakai | Lebih baik / sama / lebih buruk | Rata-rata |
|---|---|---|---|---|---|
| tenang | 91,88 → 91,79 | 99,0 → 99,0 | 1/25 | 0 / 24 / 1 | −0,08 |
| 3 m/s ke 90° | 91,86 → 92,14 | 87,7 → 89,0 | 7/25 | 7 / 18 / 0 | +0,32 |
| 4,5 m/s ke 225° | 86,11 → 86,51 (cakupan 93,6 → 95,5 %) | 87,3 → 86,7 | 10/25 | 6 / 16 / 3 | +0,36 |

Semua 75 kasus: +0,20 poin rata-rata, 13 lebih baik, 4 lebih buruk; 0 tabrakan, semua selesai,
noSpray 2,2 L vs 2,9 L (4,5 m/s, jumlah 3 seed). Ringkasnya RL
setara sampai sedikit lebih baik dari klasik saat berangin, sama saat tenang (pengaman hampir selalu
memilih klasik). Ini **bukan** keunggulan yang meyakinkan: selisih rata-rata sekitar +0,2 poin,
dengan beberapa petak RL kalah sampai 2 poin karena model B memperkirakan RL lebih baik tetapi
simulator tidak (selisih cakupan kecil di bawah batas paritas 5 poin).

Tabel gateway (`python experiments/rl_compare.py`, tanpa angin): M3 sawah skor run 98 vs 98
(cakupan RL +0,5 poin), lahan memakai klasik karena pengaman (99), M4 sama (98, 97).
`rl_compare.py` sekarang menilai M3 dengan skor satu run (semua bagian; R10): rata-rata skor per
bagian tidak sebanding bila jumlah bagian berbeda (klasik 3 bagian, RL 2 bagian memberi "+9,8"
palsu).

## v0.3 tahap 3 B. Paritas kasus acuan A: M5 dan replan M4 (2026-12-14)

A menyediakan 18 kasus acuan di `backend/contracts/rl-cases/`: rute planner tiruan A dan angka dari
runner headless simulator. Ada 12 kasus M5 (4 varian × rute penuh, replan di 40 %, replan di 70 %) dan
6 kasus replan M4 (kota dan acak, dengan dunia dari berkas kasus). Lingkungan latih B menilai skrip
yang sama (`scripts`, lalu `after` dari detik `cut_at_s`):

- **M5, `rl/env_inspection.py::fly_inspection`.** Tiruan dinamika simulator tanpa angin, langkah
  1/60 s:
  - fisika `src/flight.js`: laju menyusul target dengan τ 0,45 s (mendatar), 0,3 s (tegak), dan
    0,2 s (putar), dengan batas percepatan 12 dan 6 m/s²;
  - kontroler `src/commander.js` (`goto`, `rotate`, `hover`, `takeoff`, `land`) dan
    `src/autopilot.js` (`return_home`);
  - panel terfoto dengan aturan penilai, dan jarak aman dari sampel 10 Hz.

  Model waktu kasar M3/M4 (0,35 s per `goto`, 2,5 s per 180°) dicoba lebih dulu. Hasilnya meleset
  9–16 % pada rute B (`speed(5)` dengan banyak `rotate`), dan jarak aman rute A meleset 0,11–0,21,
  karena waktu perlambatan menjelang tiap titik ikut menentukan jarak aman. Diukur di simulator:
  - `rotate`: 30° = 0,85 s, 90° = 1,95 s, 180° = 2,96 s;
  - `goto` mendatar: jarak/laju + 0,84 s (laju 3), 0,98 s (laju 5), atau 1,15 s (laju 8).

  Karena itu modelnya diganti tiruan dinamika. Satu run M5 sekitar 0,2 s.
- **Replan M4, `rl/env_delivery.py::replan_times`.** Skrip diubah menjadi waypoint model planner
  (`core/metrics.simulate`, yang juga dipakai lingkungan latih). Rute dipotong di `cut_at_s` pada
  posisi model, lalu waypoint `after` disambung dari sana.

Hasil (`python experiments/rl_parity.py --rl-cases`, `experiments/results/rl/paritas_rl_cases.md`):
**18/18 lulus**.
- M5: waktu sama sampai 0,1 s, cakupan panel sama, jarak aman selisih ≤ 0,01.
- Posisi model saat dipotong < 1 m dari `cut.progress.pos` simulator.
- Replan M4: waktu sampai drop terakhir selisih ≤ 1,4 %, tiap kaki ≤ 8,1 %.
- Toleransi: waktu 10 %, cakupan 5 poin, jarak aman 0,05 (usulan B; A belum menetapkan), tiap kaki
  M4 10 %.

Rute planner klasik B sendiri (24 dunia `experiments/m5_compare.py`) juga cocok: waktu sama, jarak
aman selisih ≤ 0,01.

Tes: `tests/test_rl.py`, yaitu satu kasus M5 penuh, satu kasus M5 replan (termasuk posisi potong),
satu kasus replan M4, dan semua 18 kasus lewat `rl_parity.rl_case_rows`.

`replay_parts.mjs` sekarang meneruskan `--cut S`, `--after a.dsl,b.dsl`, dan `--oracle` ke run
gabungan (`combined.cut` berisi `progress`), dan punya run gabungan M4. Kasus gedung 40 % dihasilkan
ulang persis: 391,08 s, skor 96, jarak aman 0,72, dan `progress` identik.

## Tahap 6: RL M5, urutan titik foto (`rl_inspection-v1-s0`, beku 2026-12-15)

**Lingkungan** (`rl/env_inspect_tour.py`):
- Kebijakan memilih titik foto berikutnya, bertopeng, dengan paling banyak 32 slot. Slot berisi
  panel, ditambah tembakan dekat bila replan.
- Dunia disiapkan planner klasik M5 lewat `plan_inspection(order_fn=...)`: titik foto, graf transit
  di pita aman dengan collider peta, dan matriks biaya antar titik.
- Reward = −biaya kaki / 100, sehingga jumlahnya = −biaya rute. Ini objektif yang sama dengan
  `order_tour` klasik (tetangga terdekat, 2-opt, or-opt).
- Separuh episode mirip replan: 20–80 % titik sudah dikunjungi, dan drone mulai di salah satunya.
- Skrip dari urutan mana pun diterbangkan model `env_inspection`, yang sudah lulus paritas di
  Tahap 3.

**Latih** (`python experiments/rl_train.py --task inspection --steps 400000 --seed 0`):
- MaskablePPO dengan MLP 64×64.
- Dunia: 120 dunia acak simulator (`makeMissionConfig` seed 0–59, gedung dan jembatan), ditambah
  4 varian tersimpan dengan peluang 20 %. Persiapan dunia 86 s, latih 514 s, di CPU.
- Uji pada 20 dunia seed 1000–1009 yang tidak dipakai latih, masing-masing sebagai rute penuh dan
  dua awal replan (60 episode).
- Hasil uji biaya: RL tidak pernah lebih murah. Hasilnya sama di 18 episode dan lebih mahal di 42;
  rata-rata −0,764 vs −0,736 klasik, atau 4 % lebih mahal.

**Pakai** (`params.planner: "rl"`, `rl/planner.py::inspection_order_fn`):
- Urutan RL hanya dipakai bila biaya grafnya lebih rendah dari `order_tour`. Seri atau kalah
  berarti dijawab klasik, dengan peringatan dan `meta.rl_guard` {rl, classical}.
- Bobot yang hilang atau rusak juga dijawab klasik.

**Skor resmi** (`python experiments/rl_m5_compare.py`, `experiments/results/rl/m5_rl_vs_klasik.md`;
4 varian tersimpan dan 20 dunia uji, runner headless):
- RL dipakai di **0/24** dunia. Biaya graf urutan RL sama di 4 dunia dan 0,3–13 % lebih mahal di
  20 dunia (gedung 185 vs 164).
- Skor semua dunia identik dengan klasik (rata-rata 99,5).
- **RL M5 tidak mengalahkan planner klasik.** Dengan 10–24 titik, 2-opt dan or-opt sudah mendekati
  optimum, sedangkan skor klasik sudah 99–100, jadi ruang perbaikannya hampir tidak ada.
- Bawaan tetap klasik. Bobot beku disimpan sebagai hasil percobaan; karena ada pengaman, bobot ini
  tidak mengubah jawaban `/plan`.
