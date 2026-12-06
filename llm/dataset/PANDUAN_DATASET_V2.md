# Panduan menyusun dataset uji v2

Dataset v2 dipakai untuk **angka akhir** di Bab 4. Set lama (`instruksi_pengembangan.json`) sudah dipakai untuk memperbaiki sistem, jadi tidak boleh lagi dipakai untuk mengukur hasil akhir.

## Yang perlu diisi

Isi daftar `items` di `instruksi_uji_v2.json` dengan **48 kalimat baru**:

| Kasus | Valid | Ambigu | Invalid (objek / batas / aksi) |
| --- | --- | --- | --- |
| Fasad gedung (`fasad`) | 6 | 3 | 3 (1 / 1 / 1) |
| Panel surya atap (`panel`) | 6 | 3 | 3 (1 / 1 / 1) |
| Bawah jembatan (`jembatan`) | 6 | 3 | 3 (1 / 1 / 1) |
| Kebun kelapa sawit (`sawit`) | 6 | 3 | 3 (1 / 1 / 1) |

Format setiap item ada di `contoh_format` dalam file yang sama. ID disarankan berpola `F2-V1`, `S2-A2`, `J2-I3`, `K2-V6`.

## Aturan kalimat

1. **Tulis kalimat baru sendiri.** Jangan menyalin atau sekadar mengganti satu-dua kata dari `DAFTAR_PENGEMBANGAN.md`.
2. **Variasikan gaya** seperti pengguna sungguhan: formal dan santai, kalimat panjang dan pendek, salah ketik ringan, kata depan yang menempel ("digedung"), urutan perintah yang berbeda.
3. **Penulis sebaiknya tidak membaca `navigator.py`** (aturan normalisasi), supaya kalimat tidak tanpa sadar disesuaikan dengan aturan sistem.
4. Satu kalimat = satu misi. Gunakan hanya objek dari tabel di bawah, kecuali untuk instruksi invalid jenis objek.
5. Instruksi **valid** harus bisa dijalankan: perencana belum punya A*, jadi hindari rute yang menembus objek (lihat ketinggian objek; `python evaluasi.py --cek` memeriksa ini).

## Kategori

- **Valid**: jelas dan aman. Harapan diisi lengkap per field.
- **Ambigu**: sebutan objek cocok dengan lebih dari satu objek, atau tujuannya tidak jelas. Harapan: `needs_clarification`.
- **Invalid**: `objek` (objek tidak ada di scene), `batas` (ketinggian/jarak melanggar batas), `aksi` (aksi yang tidak bisa dilakukan drone, mis. menyemprot, memasang, mengangkat). Harapan: `rejected`.

## Aturan label (instruksi valid)

| Field | Isi |
| --- | --- |
| `target_ids` | semua objek yang disebut sebagai sasaran, termasuk tempat mendarat |
| `altitude_m` | ketinggian yang disebut; jika tidak disebut = 10 (default) |
| `max_distance_m` | batas lintasan yang disebut; null jika tidak ada |
| `return_policy` | return_home kecuali diminta mendarat di tempat/di objek |
| `land_at` | objek tempat mendarat; null jika tidak ada |
| `foto` | true jika instruksi meminta foto (foto/potret/dokumentasi) atau pola orbit/sweep |
| `pattern` | `orbit` bila memutari/mengelilingi, `sweep` bila menyapu/memindai/dari atas, selain itu `single_view` |

## Objek di setiap scene

### Fasad gedung (`fasad`)

Batas ketinggian 5–50 m, area ±100 m, HOME di (0, 30).

| ID | Label | Kelompok / alias | Tinggi puncak (m) |
| --- | --- | --- | --- |
| `DINDING_DEPAN` | dinding depan | - | 16 |
| `DINDING_KIRI` | dinding kiri | - | 16 |
| `DINDING_KANAN` | dinding kanan | - | 16 |
| `BALKON_2` | balkon lantai 2 | balkon lantai dua | 5.5 |
| `BALKON_3` | balkon lantai 3 | balkon lantai tiga | 9.5 |

### Panel surya atap (`panel`)

Batas ketinggian 5–50 m, area ±100 m, HOME di (0, 20).

| ID | Label | Kelompok / alias | Tinggi puncak (m) |
| --- | --- | --- | --- |
| `BARIS_1` | baris panel 1 | baris 1, baris ke-1 | 1.2 |
| `BARIS_2` | baris panel 2 | baris 2, baris ke-2 | 1.2 |
| `BARIS_3` | baris panel 3 | baris 3, baris ke-3 | 1.2 |
| `BARIS_4` | baris panel 4 | baris 4, baris ke-4 | 1.2 |
| `VENTILASI_1` | ventilasi utara | - | 2 |
| `VENTILASI_2` | ventilasi selatan | - | 2 |

### Bawah jembatan (`jembatan`)

Batas ketinggian 2–20 m, area ±100 m, HOME di (0, 25).

| ID | Label | Kelompok / alias | Tinggi puncak (m) |
| --- | --- | --- | --- |
| `DEK` | dek jembatan | - | 7.5 |
| `BALOK_1` | balok 1 | - | 6.5 |
| `BALOK_2` | balok 2 | - | 6.5 |
| `BALOK_3` | balok 3 | - | 6.5 |
| `PILAR_KIRI` | pilar kiri | tiang kiri | 6 |
| `PILAR_KANAN` | pilar kanan | tiang kanan | 6 |

### Kebun kelapa sawit (`sawit`)

Batas ketinggian 5–50 m, area ±100 m, HOME di (0, 25).

| ID | Label | Kelompok / alias | Tinggi puncak (m) |
| --- | --- | --- | --- |
| `P01` | pohon P01 | baris A | 8 |
| `P02` | pohon P02 | baris A | 8 |
| `P03` | pohon P03 | baris A | 8 |
| `P04` | pohon P04 | baris B | 8 |
| `P05` | pohon P05 | baris B | 8 |
| `P06` | pohon P06 | baris B | 8 |

## Alur kerja

1. Penulis mengisi `items` (bisa dibagi per kasus sesuai penanggung jawab).
2. Jalankan `python evaluasi.py --cek` sampai tidak ada masalah. Pemeriksaan ini tidak memanggil LLM.
3. Dua anggota tim meninjau label, lalu mengisi `peninjau` (nama dan tanggal).
4. Jalankan evaluasi **sekali**: `python evaluasi.py` (atau `--ulang 3` untuk konsistensi). Simpan foldernya di `hasil_evaluasi/`.
5. Jika setelah itu sistem diperbaiki lagi, hasil berikutnya pada set yang sama harus dilaporkan sebagai hasil setelah perbaikan, bukan hasil uji tertahan.
