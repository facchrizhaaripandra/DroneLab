# RL vs klasik: skor resmi simulator (3 ulangan per sel)

Dibuat oleh `python experiments/rl_compare.py`. Skor, cakupan, terbuang, waktu, baterai, dan pelanggaran berasal dari kode simulator (replay headless, tanpa angin). Kolom "Model B" adalah perkiraan planner, bukan skor resmi. Nilai ditulis rata-rata ± simpangan baku (tanpa ± bila semua ulangan sama).

| Dunia | Planner | Skor resmi satu run (per bagian) | Cakupan | Terbuang | Waktu sim (s) | Baterai terpakai (%) | Pelanggaran zona | Misi selesai | Model B: panjang (m) / waktu (s) / energi |
|---|---|---|---|---|---|---|---|---|---|
| m3_agri/sawah | classical | 98.0 (56 bronze, 55 bronze, 65 bronze) | 97.9% | 5.5% | 356.4 | 38 | noSpray 0.0 L | ya | 1096 / 361 / 38.6 |
| m3_agri/sawah | rl `rl_coverage-v3-s2` | 98.0 (64 bronze, 73 silver) | 98.5% | 5.5% | 362.2 | 39 | noSpray 0.0 L | ya | 1111 / 367 / 39.2 |
| m3_agri/lahan | classical | 99.0 (99 gold) | 100.0% | 7.7% | 148.8 | 15 | noSpray 0.0 L | ya | 403 / 154 / 14.7 |
| m3_agri/lahan | rl (fallback classical) | 99.0 (99 gold) | 100.0% | 7.7% | 148.8 | 15 | noSpray 0.0 L | ya | 403 / 154 / 14.7 |
| m4_delivery/kota | classical | 98.0 (98 gold) | – | – | 57.5 | 10 | noFly 0.0 s | ya | 410 / 95 / 12.8 |
| m4_delivery/kota | rl `rl_delivery-v1-s0` | 98.0 (98 gold) | – | – | 57.5 | 10 | noFly 0.0 s | ya | 410 / 95 / 12.8 |
| m4_delivery/acak | classical | 97.0 (97 gold) | – | – | 59.4 | 10 | noFly 0.0 s | ya | 299 / 88 / 9.6 |
| m4_delivery/acak | rl `rl_delivery-v1-s0` | 97.0 (97 gold) | – | – | 59.4 | 10 | noFly 0.0 s | ya | 299 / 88 / 9.6 |

Misi selesai = semua bagian berjalan tanpa galat, dan misi simulator `completed` (lahan, kota, acak: berhenti saat target tercapai) atau semua bagian skrip tuntas (sawah: dua bagian berurutan, tiap bagian dinilai sebagai run sendiri).

Selisih RL − klasik:
- m3_agri/sawah: skor run +0.0 (sama), cakupan +0.5 poin
- m3_agri/lahan: skor run +0.0 (sama), cakupan +0.0 poin
- m4_delivery/kota: skor run +0.0 (sama)
- m4_delivery/acak: skor run +0.0 (sama)

Semua ulangan identik (kebijakan dan replay headless deterministik).
