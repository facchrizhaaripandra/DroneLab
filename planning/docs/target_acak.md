# Target acak per run: dampak ke planner B dan perbaikannya

Sejak `main` d7d31b9 (Peran A), gateway dan simulator **mengundi target tiap run** dan menyimpan
config hasil undian bersama run itu. `/plan` lewat gateway (params.run_id) menerima config itu.

| Misi | Sebelum | Sekarang |
|---|---|---|
| M3 sawah | satu lahan tetap | 1 petak (60%) atau 2 petak berdampingan (40%) dari 24 calon `fieldPool`, beserta zona noSpray-nya |
| M4 kota/acak | 1 paket | 3 paket berurutan dari `spotPool` (satu capit; simulator hanya menerima paket berikutnya), titik antar bisa helipad atap `y = 40` |

## Masalah yang ditemukan (skor resmi, sebelum perbaikan)

Diukur dengan `experiments/random_worlds.py`, yaitu rencana `/plan` untuk **semua** 24 calon petak
dan 10 undian paket per dunia, diterbangkan dan dinilai kode simulator (`replay_parts.mjs`).

1. **M4: hanya paket pertama.** Planner membaca `mission.pickup/drop` (paket 1) saja, jadi skrip
   berhenti setelah 1 dari 3 paket dan misi tidak pernah selesai.
2. **Sawah: 4 dari 24 petak menabrak pohon** (petak 09, 18, 22, 23). Titik ancang-ancang lajur jatuh
   di bawah tajuk pohon; lompatan rintangan yang turun tegak ke titik itu mustahil, dan segmen
   dibiarkan lurus menembus batang.
3. **Sawah: cakupan resmi 85-93% pada petak besar** walau perkiraan model 100%. `goto` simulator
   memutar badan sambil maju (target > 3 m) dan selesai dalam 1 m, jadi drone yang tiba di awal lajur
   dengan arah hadap lain (dari H sesudah isi ulang) berbelok 0,9-1,5 m lalu terbang miring sampai
   ujung lajur. Petak besar mengisi ulang tiap lajur, jadi setiap lajur kena.

Sebelum perbaikan: sawah selesai 20/24, cakupan rata-rata 89,6% (terendah 47,4%), 6 tabrakan.

## Perbaikan (semua di planner B, tanpa mengubah `src/` atau `backend/`)

| Masalah | Perbaikan | Berkas |
|---|---|---|
| 1 | `mission.parcels` dibaca; urutan daftar dipakai (`fixed_order`), tanpa sortie isi ulang (`battery_recharge_at_depot = False`), peringatan bila baterai diperkirakan habis; RL pengiriman jatuh ke klasik | `integration/adapter.py`, `routing/model.py`, `routing/routing_planner.py`, `rl/planner.py`, `integration/contract.py` |
| 1 | Titik ber-`y` (helipad atap): kaki terbang di atas atap, layanan di `y + 1,5 m`, model jarak/energi menghitung naik-turunnya | `routing/model.py` |
| 2 | Titik ancang-ancang hanya dipakai bila kolom tegak di atasnya bebas | `integration/obstacles.py` (`shorten_leads`) |
| 3 | `rotate(delta)` sebelum mendekati awal lajur, dari arah hadap yang diperkirakan | `integration/heading.py`, `integration/adapter.py`, `core/metrics.py` |

## Hasil sesudah perbaikan (skor resmi)

`python experiments/random_worlds.py` (tabel lengkap: `experiments/results/acak/tabel.md`,
data: `hasil.json`), tanpa angin:

| Dunia | Kasus | Selesai | Skor resmi run, rata-rata (terendah) | Cakupan resmi, rata-rata (terendah) | noSpray | Tabrakan |
|---|---|---|---|---|---|---|
| sawah, semua calon petak | 24 | 24/24 | 92,0 (83) | 99,0% (96,4%) | 0 L | 0 |
| lahan (tetap) | 1 | 1/1 | 98 | 100% | 0 L | 0 |
| kota, 3 paket undian | 10 | 10/10, 3/3 paket | 95,5 (94) | - | - | 0 |
| acak, 3 paket undian | 10 | 10/10, 3/3 paket | 98,0 (98) | - | - | 0 |

Sawah 1 petak: skor run 95-98. Sawah 2 petak: 83-94, karena lahannya dua kali lebih luas
(4-6 isi ulang tangki, skrip 3-4 bagian), sehingga waktu dan baterai menurunkan komponen
efisiensi. Cakupannya tetap 96-99%. Perbandingan sebelum/sesudah pada petak yang sama:
petak 14 84,5% → 98,8%, petak 05 90,7% → 99,5%, petak 09 tabrakan → 95,9%.

Skor "run" menilai log semua bagian sebagai satu run dengan `scoreFromEvents` simulator (bagian
dijalankan berurutan dalam satu run; baterai tidak diisi ulang). Skor per bagian (bagian dinilai
sendiri-sendiri) rendah karena tiap bagian hanya menyiram sebagian lahan; angka itu tidak dipakai.

Dunia lama tanpa undian (`replay_worlds.py`) tidak turun: sawah 98%, lahan 100%, kota 98 dan acak
97 gold.

## Batas yang tersisa

- Perkiraan waktu M4 model B sekitar 15% lebih lama dari simulator, karena model menghitung pulang
  ke H sedangkan misi selesai saat drop terakhir. Ini hanya perkiraan, bukan skor.
- Uji tanpa angin. Angin acak simulator tidak dikirim ke planner; ini bagian R10
  (`docs/usulan_r10.md`).
- Undian di `integration/picks.py` disalin dari kode A. Bila A mengubah aturan undian, salinannya
  perlu diperbarui (planner sendiri tidak terpengaruh karena memakai config run).
