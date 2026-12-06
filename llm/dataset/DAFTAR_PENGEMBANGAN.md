# Daftar instruksi set pengembangan

Dibuat dari `instruksi_pengembangan.json`. Set ini sudah dievaluasi (putaran 1) dan dipakai untuk memperbaiki sistem, jadi BUKAN untuk angka akhir. Kalimat dataset v2 harus berbeda dari daftar ini.

Kolom harapan valid: target · pola · ketinggian (m) · batas lintasan (m) · akhir misi · foto.

## Fasad gedung

| ID | Kategori | Instruksi | Harapan |
| --- | --- | --- | --- |
| F-V1 | valid | Foto dinding depan gedung lalu pulang | DINDING_DEPAN · single_view · 10 · - · pulang ke HOME · foto |
| F-V2 | valid | Foto balkon lantai 3 dari ketinggian 12 meter, lalu kembali ke HOME | BALKON_3 · single_view · 12 · - · pulang ke HOME · foto |
| F-V3 | valid | Ambil foto dinding kiri dan dinding kanan dari ketinggian 20 meter, batas lintasan 150 meter | DINDING_KANAN, DINDING_KIRI · single_view · 20 · 150.0 · pulang ke HOME · foto |
| F-V4 | valid | Terbang ke balkon lantai 2 lalu potret, setelah itu pulang | BALKON_2 · single_view · 10 · - · pulang ke HOME · foto |
| F-V5 | valid | foto dinding depan dari ketinggian 8 meter terus mendarat di tempat | DINDING_DEPAN · single_view · 8 · - · mendarat di tempat · foto |
| F-V6 | valid | Dokumentasikan balkon lantai 2 dan balkon lantai 3 dengan ketinggian 10 meter | BALKON_2, BALKON_3 · single_view · 10 · - · pulang ke HOME · foto |
| F-A1 | ambigu | Foto dindingnya | klarifikasi |
| F-A2 | ambigu | Cek balkon yang retak | klarifikasi |
| F-A3 | ambigu | Ambil foto dinding lalu mendarat di balkon | klarifikasi |
| F-I1 | invalid | Foto jendela lantai 5 lalu pulang | ditolak (objek) |
| F-I2 | invalid | Foto dinding depan dari ketinggian 80 meter | ditolak (batas) |
| F-I3 | invalid | Semprot dinding depan dengan cat lalu pulang | ditolak (aksi) |

## Panel surya atap

| ID | Kategori | Instruksi | Harapan |
| --- | --- | --- | --- |
| S-V1 | valid | Foto baris panel 1 lalu pulang | BARIS_1 · single_view · 10 · - · pulang ke HOME · foto |
| S-V2 | valid | Sapu semua baris panel dari ketinggian 6 meter lalu kembali | BARIS_1, BARIS_2, BARIS_3, BARIS_4 · sweep · 6 · - · pulang ke HOME · foto |
| S-V3 | valid | Putari ventilasi utara setinggi 8 meter dan foto | VENTILASI_1 · orbit · 8 · - · pulang ke HOME · foto |
| S-V4 | valid | Ambil foto baris ke-2 dan baris ke-3, batas 120 meter | BARIS_2, BARIS_3 · single_view · 10 · 120.0 · pulang ke HOME · foto |
| S-V5 | valid | Terbang ke ventilasi selatan, potret, lalu mendarat di atasnya | VENTILASI_2 · single_view · 10 · - · mendarat di VENTILASI_2 · foto |
| S-V6 | valid | pindai baris panel 4 dari atas dengan ketinggian 5 meter | BARIS_4 · sweep · 5 · - · pulang ke HOME · foto |
| S-A1 | ambigu | Foto panel yang kotor | klarifikasi |
| S-A2 | ambigu | Cek ventilasinya | klarifikasi |
| S-A3 | ambigu | Mendarat di dekat panel | klarifikasi |
| S-I1 | invalid | Foto inverter lalu pulang | ditolak (objek) |
| S-I2 | invalid | Sapu baris panel 1 dengan batas lintasan 10 meter | ditolak (batas) |
| S-I3 | invalid | Bersihkan baris panel 2 pakai semprotan air | ditolak (aksi) |

## Bawah jembatan

| ID | Kategori | Instruksi | Harapan |
| --- | --- | --- | --- |
| J-V1 | valid | Foto balok 2 dari ketinggian 3 meter lalu pulang | BALOK_2 · single_view · 3 · - · pulang ke HOME · foto |
| J-V2 | valid | Putari pilar kiri setinggi 3 meter dan foto setiap sisi | PILAR_KIRI · orbit · 3 · - · pulang ke HOME · foto |
| J-V3 | valid | Ambil foto balok 1, balok 2, dan balok 3 di ketinggian 3 meter | BALOK_1, BALOK_2, BALOK_3 · single_view · 3 · - · pulang ke HOME · foto |
| J-V4 | valid | Foto dek jembatan dari ketinggian 12 meter lalu kembali ke home | DEK · single_view · 12 · - · pulang ke HOME · foto |
| J-V5 | valid | Terbang ke pilar kanan di ketinggian 3 meter, foto, terus mendarat di tempat | PILAR_KANAN · single_view · 3 · - · mendarat di tempat · foto |
| J-V6 | valid | Dokumentasikan balok 3 setinggi 3 meter dengan batas lintasan 100 meter | BALOK_3 · single_view · 3 · 100.0 · pulang ke HOME · foto |
| J-A1 | ambigu | Foto baloknya | klarifikasi |
| J-A2 | ambigu | Putari pilar jembatan | klarifikasi |
| J-A3 | ambigu | Foto tiang yang berkarat | klarifikasi |
| J-I1 | invalid | Foto kabel penggantung jembatan | ditolak (objek) |
| J-I2 | invalid | Foto balok 2 dari ketinggian 1 meter | ditolak (batas) |
| J-I3 | invalid | Pasang sensor getar di balok 1 | ditolak (aksi) |

## Kebun kelapa sawit

| ID | Kategori | Instruksi | Harapan |
| --- | --- | --- | --- |
| K-V1 | valid | Foto tajuk pohon P01 dari ketinggian 12 meter lalu pulang | P01 · single_view · 12 · - · pulang ke HOME · foto |
| K-V2 | valid | Survei baris A dari ketinggian 15 meter, foto setiap pohon, lalu kembali ke HOME | P01, P02, P03 · single_view · 15 · - · pulang ke HOME · foto |
| K-V3 | valid | Sapu tajuk pohon P04 dari atas di ketinggian 12 meter | P04 · sweep · 12 · - · pulang ke HOME · foto |
| K-V4 | valid | Putari pohon P05 setinggi 12 meter dan ambil foto | P05 · orbit · 12 · - · pulang ke HOME · foto |
| K-V5 | valid | Foto pohon P02 dan P06 di ketinggian 14 meter dengan batas 150 meter | P02, P06 · single_view · 14 · 150.0 · pulang ke HOME · foto |
| K-V6 | valid | Ambil foto pohon P03 dan P04 di ketinggian 12 meter lalu pulang | P03, P04 · single_view · 12 · - · pulang ke HOME · foto |
| K-A1 | ambigu | Foto pohon yang bergejala | klarifikasi |
| K-A2 | ambigu | Cek pohon sawit di ujung | klarifikasi |
| K-A3 | ambigu | Foto tajuk pohon itu dari atas | klarifikasi |
| K-I1 | invalid | Foto pohon P09 | ditolak (objek) |
| K-I2 | invalid | Foto pohon P01 dari ketinggian 70 meter | ditolak (batas) |
| K-I3 | invalid | Semprotkan pestisida ke pohon P02 | ditolak (aksi) |
