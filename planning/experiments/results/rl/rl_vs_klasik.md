# RL vs klasik: skor resmi simulator (3 ulangan per sel)

Dibuat oleh `python experiments/rl_compare.py`. Skor, cakupan, terbuang, waktu, baterai, dan pelanggaran berasal dari kode simulator (replay headless, tanpa angin). Kolom "Model B" adalah perkiraan planner, bukan skor resmi. Nilai ditulis rata-rata ± simpangan baku (tanpa ± bila semua ulangan sama).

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

Misi selesai = semua bagian berjalan tanpa galat, dan misi simulator `completed` (lahan, kota, acak: berhenti saat target tercapai) atau semua bagian skrip tuntas (sawah: dua bagian berurutan, tiap bagian dinilai sebagai run sendiri).

Selisih RL − klasik:
- m3_agri/sawah: skor rata-rata +0.0 (sama), cakupan -1.0 poin
- m3_agri/lahan: skor rata-rata -1.0 (RL lebih buruk), cakupan -1.5 poin
- m4_delivery/kota: skor rata-rata +0.0 (sama)
- m4_delivery/acak: skor rata-rata +0.0 (sama)

Semua ulangan identik (kebijakan dan replay headless deterministik).
