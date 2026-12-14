# R10 tahap 1: angin (`params.wind`)

Simulator mengundi angin per run (`randomWind()` src/sky.js: `{speed, dir, gust, seed}`). Bila
`params.wind` dikirim ke `/plan` (bentuk itu diterima apa adanya; `gust` dan `seed` diabaikan),
planner M3:

1. **Menggeser lajur melawan hanyutan**, sejauh tinggi semprot / 4 × kecepatan angin
   (sama dengan `src/agri.js`). Peringatan: "Angin X m/s ke arah Y°: lajur semprot digeser Z m …".
2. **Mengarahkan lajur sejajar angin** bila angin ≥ 2 m/s (`WIND_ALIGN_MIN`,
   `coverage/boustrophedon.py`). Hembusan di `src/flight.js` mendorong drone bolak-balik searah
   angin. Kalau lajurnya tegak lurus angin, drone bergoyang ke samping dan sel di antara lajur
   kurang dosis (petak 14, 4,5 m/s: 43 sel kurang). Kalau sejajar, hanya kecepatannya yang
   berubah (2 sel kurang). Pada 1,5 m/s, arah bebas masih sedikit lebih baik.
3. **Mengambil rintangan di pinggir petak** sejauh hanyutan terbesar. Lajur yang digeser keluar
   petak tidak boleh berakhir di bawah tajuk pohon.
4. **Memutar drone di tempat sebelum transit jauh sesudah lajur** (≥ 10 m, belok > 45°,
   `integration/heading.py`). Tanpa ini, drone berbelok sambil maju dan menyerempet pohon di
   ujung lajur.
5. **Keluar dari bawah kanopi lewat lajurnya sendiri.** Bila ujung lajur atau awal lajur berada di
   bawah tajuk sehingga drone tidak bisa naik/turun tegak di sana, drone mundur (atau masuk)
   menyusuri lajur 3–15 m, lalu naik/turun di sana (`_retreat`/`_advance`,
   `integration/obstacles.py`).

Model B (`core/simdose.py`) sekarang juga meniru perlambatan saat terbang melawan angin
(`src/flight.js`: k = min(0,6; 0,5 × angin / 10,7)). Dorongan hembusan dan ayunan arah angin
TIDAK ditiru, karena bergantung pada waktu sim. Itulah sisa selisih paritas.

## Hasil resmi (`experiments/wind_parity.py`, replay headless)

Petak 01, 10, 14, 17 dan lahan tetap; angin 1,5 / 3 / 4,5 m/s × arah 0, 45, 90, 180, 225, 270.
Setiap kombinasi diterbangkan dua kali, dengan dan tanpa `params.wind` (180 run). Tabel lengkap
ada di `experiments/results/angin/paritas.md`.

| Angin | Cakupan resmi tanpa `params.wind` | Dengan `params.wind` | noSpray |
|---|---|---|---|
| 1,5 m/s | 92,3 % (terendah 82,4) | 98,0 % (terendah 91,2) | 76,1 L → 0 |
| 3 m/s | 82,1 % (terendah 70,1) | 96,5 % (terendah 79,4) | 165,1 L → 0,2 L |
| 4,5 m/s | 71,4 % (terendah 55,2) | 95,0 % (terendah 80,9) | 233,4 L → 0,6 L |

- Tabrakan: 0 dari 180 run. Sebelum perbaikan 3–5 ada 3 tabrakan, dan petak 14 pada 4,5 m/s
  cakupannya hanya 24 %.
- Paritas model B vs resmi, rencana dengan `params.wind`: rata-rata 1,4 pp; 6/90 di atas 5 pp
  (terbesar 8,8 pp), semuanya di lahan tetap pada angin 3–4,5 m/s. Untuk rencana tanpa
  `params.wind`: rata-rata 4,7 pp; 23/90 di atas 5 pp.
- Titik terlemah tetap lahan tetap pada 3–4,5 m/s (79–88 %). Di sana model B juga rendah,
  jadi ini batas rencananya, bukan selisih model.
- Tanpa angin tidak ada regresi (`random_worlds.py --only m3`): sawah 24/24 selesai, cakupan
  99,1 % (terendah 96,4), skor run 91,9, 0 tabrakan; lahan 100 %, skor 98.

Angka di atas angka model/replay B, bukan skor resmi dari simulator di browser. Sejak 24d3700
(Peran A) simulator mengirim `params.wind` saat "Rencanakan jalur", dan gateway mengisinya dari
event angin run. Catatan: replay headless saat itu mengisi baterai penuh di awal setiap bagian; sejak
26707f2 replay menerbangkan semua bagian dalam satu run (lihat bagian berikut).

## Baterai dalam angin (ditemukan saat uji ujung-ke-ujung dengan gateway A)

Simulator menghitung pemakaian baterai dari kecepatan **terhadap udara**, |v − angin|
(`src/main.js`, `src/battery.js`: 0,05 %/s + 0,02 %/s per m/s). Drone yang menahan angin 4,5 m/s
saat melayang memakai hampir dua kali lipat. Model B (`core/metrics.py`) sekarang ikut menghitung
begitu; selisih dengan replay ±12 % (15 rencana: 5 lahan × tenang / 3 m/s / 4,5 m/s).

Pada angin 4,5 m/s, petak besar (dua petak) butuh 130–150 % baterai. Dulu baterai tidak diisi
ulang di H, jadi misi itu tidak bisa selesai. Atas permintaan B, Peran A (26707f2) membuat **jeda
di H**: isi air bertahap (sampai 15 s) dan ganti baterai 25 s bila baterai < 60 % saat mendarat,
berjalan bersamaan; skor efisiensi M3 menghitung jeda sebagai waktu dan memotong 0,25 faktor
baterai per ganti baterai (`core/padservice.py`, angka dari `sim-params.json`).

Model B sekarang mengikuti aturan itu (`core/metrics.py` `pad_service`): jeda menambah waktu
rencana, baterai hanya kembali 100 % bila < 60 % saat mendarat. Peringatan `/plan` M3 muncul bila
baterai diperkirakan turun di bawah 5 % di tengah sortie (bukan lagi bila total pemakaian > 95 %).
`experiments/replay_parts.mjs` menerbangkan semua bagian dalam satu run headless.

Uji ujung-ke-ujung (gateway A → planner B → satu run headless, sawah, 10 petak acak):

| Angin | Hasil |
|---|---|
| 4,5 m/s ke 225° (6 petak) | semua selesai; skor 79–92; 1–2 kali ganti baterai; petak ganda (dulu 144 %) skor 81 |
| tenang (4 petak) | semua selesai; skor 97–98; tanpa ganti baterai |

Waktu perkiraan model B (termasuk jeda) selisih 0–7 % dari simulator; selisih terbesar pada
petak ganda, karena run selesai begitu cakupan ≥ 90 % sebelum bagian terakhir.

Satu petak di angin 4,5 m/s (x 83–111) sempat mencatat 1 tabrakan di dekat H. Sebabnya: jalur pulang
dari ujung lajur terakhir melewati pohon dekat H, tetapi ujung lajur itu di bawah tajuk pohon lain,
jadi drone tidak bisa naik tegak di sana untuk melompat. Cara "mundur menyusuri lajur dulu"
(`_retreat`) hanya dicoba bila rintangan ada di awal segmen. Sekarang dicoba juga bila lompatan
gagal karena tajuk di atas titik naik (`integration/obstacles.py` `avoid`, tes
`test_far_obstacle_with_a_canopy_over_the_lane_end_backs_off_before_the_hop`).

Sesudah perbaikan (`random_worlds.py --only m3`, satu run headless dengan jeda di H):

| Angin | Sawah 24 petak | Lahan tetap |
|---|---|---|
| 4,5 m/s ke 225° (`--send-wind`) | 24/24 selesai, skor 84,1 (terendah 74), cakupan 94,0 %, 0 tabrakan | skor 87, 0 tabrakan |
| tenang | 24/24 selesai, skor 91,9 (terendah 85), cakupan 97,8 %, 0 tabrakan | skor 99, 0 tabrakan |

## Uji lewat peramban (2026-12-12)

`npm run dev:all -- --skip ai` (gateway 8000, planner B 8001, Vite 5173), misi "Penyiraman dan pupuk:
sawah (peta realistis)", gateway tersambung (run resmi). Angin dan hembusan diundi peramban
(`src/sky.js`); editor perintah → "Rencanakan jalur" → jalankan bagian 1, lalu bagian 2. Skor dari
layar hasil (skor resmi gateway).

| Run | Angin | Rencana planner | Skor | Cakupan | Terbuang | Waktu | Ganti baterai | Isi ulang | Tabrakan |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 4,5 m/s ke 176° | klasik, 2 bagian (44 + 38 pernyataan), lajur digeser 5,6 m | **94** emas | 100 % | 13 % | 389 s | 1 | 3 | 0 |
| 2 | 1,1 m/s ke 9° | klasik, 954 m, perkiraan 269 s, 2 bagian | **97** emas | 99 % | 13 % | 270 s | 0 | 2 | 0 |

Yang terlihat di peramban:

- `params.wind` sampai ke planner (peringatan "Angin 4.5 m/s ke arah 176°: lajur semprot digeser
  …"), juga lompatan rintangan dan pemecahan skrip.
- Baterai **berlanjut antar skrip**: bagian 1 run 1 mendarat dengan 72 %, bagian 2 mulai dengan
  72 % (tidak diganti karena ≥ 60 %). Di tengah bagian 2 baterai 59 % saat mendarat → jeda di H
  "isi air 8 s · ganti baterai 30 s" lalu `takeoff` menunggu, sama dengan runner headless.
- Waktu perkiraan model B (269 s) hampir sama dengan simulator (270 s) pada run 2.
- Editor tidak mengirim `params.planner`. Untuk RL lewat peramban, B menambah bawaan server:
  `DRONELAB_PLANNER=rl` (atau `--planner rl`); tanpa itu tetap `classical`.

### Planner RL lewat peramban (`DRONELAB_PLANNER=rl`)

| Run | Angin | Rencana | Hasil |
|---|---|---|---|
| 3 | 1,0 m/s ke 93° | pengaman menolak RL (perkiraan skor RL 97,1 tidak lebih tinggi), dipakai klasik | tidak diterbangkan |
| 4 | 5,5 m/s ke 34°, hembusan 0,31 | **RL**: petak 24, 1908 m, perkiraan 760 s, 4 bagian | **tidak sah (kesalahan prosedur uji)**: waktu habis 1200 s, skor 59 |
| 5, 6 | 1,9 dan 2 m/s | pengaman menolak RL (98,0 vs 98,2; 89,2 vs 91,2) | tidak diterbangkan |
| 7 | 3,2 m/s ke 333° | **RL**: 1874 m, perkiraan 529 s, 2 bagian, perkiraan cakupan 99,7 % | **skor 90 emas**, cakupan 99 %, terbuang 9 %, 517 s, 1 ganti baterai, 0 tangki kosong, 3 isi ulang, 100 % waktu semprot dalam batas |

**Kenapa run 4 gagal** (diselidiki dari telemetri run di basis data gateway, `backend/data/dronelab.db`,
run 6, hanya dibaca):

- Kemajuan per bagian sama dengan replay headless pada bagian 1 dan 2 (26 % vs 28,2 %, 53 % vs 54,0 %),
  lalu menyimpang di bagian 3 (68 % vs 84,2 %).
- Pada 677 s, di tengah lajur pertama sortie kedua bagian 3, drone berhenti, naik ke 18 m, ke H, lalu
  ke (−20,08; −16,89) dan turun ke 5 m. Itu persis pembuka skrip bagian 4. **Bagian 4 dijalankan
  saat bagian 3 belum selesai**: alat uji menandai selesai dengan mencari teks "Skrip selesai" di
  seluruh halaman, dan teks lama dari bagian sebelumnya masih ada di log.
- Skrip baru menggantikan skrip yang sedang berjalan tanpa mematikan semprotan, jadi tangki habis
  dipakai menyemprot sambil melompat di 18 m (20 s semprot = 200 L). Dua lajur terakhir bagian 3 tidak
  pernah diterbangkan, dan bagian 4 kehabisan air.
- Replay headless petak 24 dengan angin persis run itu (5,5 m/s, 34°, hembusan 0,31, seed 47,17):
  skor 82, cakupan 98 %, 759 s, 0 tangki kosong. Hembusan 0,15–0,45 × 5 seed: skor 77–83, semua
  selesai.

Jadi kegagalan run 4 bukan karena planner RL. Uji ulang (run 7) menandai selesai dari **baris
terakhir** log editor dan selesai dengan skor 90. Catatan untuk A (bukan bug B): menekan "Jalankan"
saat skrip lain masih berjalan menggantikan skrip itu tanpa `spray("off")`; pemain yang sama
cerobohnya akan kehilangan isi tangki.

Kesimpulan: bawaan server tetap `classical` (keunggulan RL di tabel resmi kecil, +0,2 poin rata-rata);
`DRONELAB_PLANNER=rl` dipakai untuk uji dan demo. 5,5 m/s ada di luar rentang latih RL (1–5 m/s),
tetapi replay headless pada angin itu tetap selesai.

### Uji peramban lanjutan: M3 lahan, M4, dan RL tambahan (2026-12-12)

Server dengan `DRONELAB_PLANNER=rl` (pengaman RL tetap berlaku). Tiap bagian baru dijalankan setelah
**baris terakhir** log editor berbunyi "Skrip selesai". Misi M3 berakhir sendiri hanya bila cakupan
≥ 90 % dan drone di H (`src/missions.js`); di bawah itu run diakhiri lewat menu jeda "Akhiri dan lihat
skor", sama dengan runner headless yang menutup run seperti tombol Selesai begitu skrip habis.

| Misi | Angin | Planner dipakai | Skor resmi | Rincian |
|---|---|---|---|---|
| M3 lahan (acak) | 6,3 m/s ke 229° | RL (324 m, perkiraan cakupan 78,3 %), lalu tambalan klasik | **85 emas** | cakupan 79 % (tambalan tidak menambah), 271 s, 0 tangki kosong, diakhiri lewat menu |
| M4 kota | (acak) | klasik (urutan paket ditetapkan simulator, RL tidak dipakai) | **94 emas** | 3/3 paket, 0,1 m dari pusat zona, tepat waktu 6/6 kaki, 0 tabrakan, 0 s di zona terlarang, baterai 48 % |
| M4 acak | 7,4 m/s | klasik (alasan sama) | **89 emas** | 3/3 paket, 0,6 m, tepat waktu 6/6, 0 tabrakan, baterai 26 % |
| M3 sawah | 4,7 m/s ke 234° | **RL** (1353 m, perkiraan 469 s, 2 bagian) | **89 emas** | cakupan 95 %, 459 s, 1 ganti baterai, 0 tangki kosong |
| M3 sawah | 10,9 m/s ke 106° | **RL** (1220 m, perkiraan cakupan 74,3 %) | **79 perak** | cakupan 78 %, 438 s, 87 % waktu semprot dalam batas, 0 tangki kosong, 0 tabrakan, diakhiri lewat menu |

Undian sawah yang ditolak pengaman (dipakai klasik, tidak diterbangkan): 2,5 m/s (83,3 vs 83,4),
2,7 m/s (92,0 vs 94,0), 2,2 m/s (83,4 vs 83,6).

Ringkasan RL M3 di peramban: 3 run sah (3,2 / 4,7 / 10,9 m/s), skor 90, 89, 79, semuanya tanpa
tangki kosong dan tanpa tabrakan; waktu nyata dekat perkiraan planner (517 vs 529 s, 459 vs 469 s).
Di bawah 3 m/s pengaman hampir selalu memilih klasik. Ini hanya uji jalan, bukan pembanding: tiap run
punya petak dan angin sendiri, jadi skor RL tidak dibandingkan dengan klasik di sini (pembanding ada
di `experiments/results/rl/rl_vs_klasik_angin.md`).

Catatan: pada angin > 6 m/s cakupan dibatasi hanyutan (perkiraan planner 74–78 %), sehingga misi tidak
bisa berakhir sendiri (syarat 90 %); pemain harus mengakhiri lewat menu. Ini sifat simulator, bukan
kegagalan rencana; perkiraan cakupan planner cocok dengan hasil (78,3 vs 79 %, 74,3 vs 78 %).

### Paritas berangin sesudah kontrak 0.2.3 (beban): petak sawah 17 (2026-12-14)

Sesudah simulator memperlambat drone yang membawa beban (air tangki M3, `src/load.js`), paritas
berangin turun dari 53/53 ke **50/53**. Ketiga kasus yang gagal ada di petak sawah 17, angin 4,5 m/s ke
225°: simulator mencatat 0,1–0,3 L semprot di noSpray, model B 0 L. Waktu dan cakupan tetap dalam
toleransi; paritas tenang 13/13 dan M4 (selisih waktu 2–3 %) lulus.

Penyelidikan (skrip B identik dengan run sebelumnya, jadi yang berubah hanya simulator):

| Uji | Hasil |
|---|---|
| beban dimatikan di simulator (di memori, `src/` tidak diubah), 20 seed hembusan | 0/20 seed bocor di ketiga kasus |
| beban seperti kontrak | 6–8 dari 20 seed bocor, maks 0,29 L |
| hanya faktor laju atau hanya faktor naik dimatikan | 0 bocor; baterai lemah tidak berpengaruh |

Tempatnya lajur terakhir sebelum rumah (noSpray x −18…−12, z −57…−49). Lajur itu mengarah ke barat laut,
searah angin, dan pemendekan ujung lajur di tepi zona (`ZONE_END_TRIM` 0,35 m) hanya menyisakan ≈ 0,3 m
antara lingkaran jatuh semprot dan rumah. Diukur pada 225 ujung lajur (5 seed): dengan angin searah lajur
drone melewati titik akhir sampai **0,65 m** (p90 ≈ 0,5 m), dengan atau tanpa beban. Beban membuat ujung
lajur ini dicapai ±12 s lebih lambat dan lewatannya sampai ~0,5 m, sehingga lajur yang sudah mepet itu
bocor.

Perbaikan yang dicoba, dinilai dengan skor resmi simulator (25 dunia, planner klasik, 3 seed hembusan):

| Pemendekan ujung lajur | Paritas berangin | Sawah 3 / 4,5 m/s | Lahan 3 / 4,5 m/s | noSpray total 4,5 m/s |
|---|---|---|---|---|
| 0,35 m tetap (dipakai) | 50/53 | 88,60 / 83,76 | **89,3 / 86,3** | 1,88 L |
| 0,35 + 0,07 × angin searah lajur | 54/54 | 88,60 / 83,72 | 86,7 / 84,3 | 1,73 L |
| 0,7 m tetap | 53/54 | – | cakupan lahan −4 sampai −6 poin | – |

Pemendekan tambahan meluluskan paritas tetapi menurunkan skor resmi lahan 2–2,6 poin dan hampir tidak
mengurangi semprot di noSpray, jadi **tidak dipakai**. Paritas berangin dicatat 50/53 dengan sebab di
atas. Model RL M3 sudah beku dan tidak dilatih ulang, jadi aturan "tidak melatih pada lingkungan yang
belum lulus paritas" tidak terlanggar; bila M3 dilatih lagi, kasus ini harus diselesaikan dulu (misalnya
model dosis B ikut meniru lewatan ujung lajur searah angin, tanpa mengubah lajur planner).
