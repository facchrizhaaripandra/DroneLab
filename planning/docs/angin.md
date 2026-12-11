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
