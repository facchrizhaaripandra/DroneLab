# Panduan menyusun set uji v2 (tiga misi simulator)

Set uji v2 dipakai untuk **angka akhir** di Bab 4. Kalimatnya harus baru. Dua set yang ada sudah dipakai untuk memperbaiki sistem, jadi tidak boleh dipakai mengukur hasil akhir:
- `instruksi_pengembangan.json` (empat kasus lama);
- `instruksi_uji_pendahuluan.json` (tiga misi).

## Yang perlu diisi

Isi daftar `items` di `instruksi_uji_v2.json` dengan **48 kalimat baru**, 16 per misi:

| Misi simulator | `kasus` | Valid | Ambigu | Invalid (objek / batas / aksi) |
| --- | --- | --- | --- | --- |
| M3 Penyiraman dan pupuk | `penyiraman` | 8 | 4 | 4 (minimal satu tiap jenis) |
| M4 Pengiriman paket | `pengiriman` | 8 | 4 | 4 (minimal satu tiap jenis) |
| M5 Inspeksi struktur | `inspeksi` | 8 | 4 | 4 (minimal satu tiap jenis) |

Format setiap item ada di `contoh_format` dalam berkas yang sama. ID disarankan berpola `S2-V1`, `P2-A2`, `I2-X3` (S = penyiraman, P = pengiriman, I = inspeksi; V = valid, A = ambigu, X = invalid).

Setiap item juga memilih **`varian`**, yaitu dunia simulator tempat kalimat itu diucapkan. Sebarkan kalimat ke beberapa varian, jangan semua di varian bawaan.

## Aturan kalimat

1. **Tulis kalimat baru sendiri.**
   - Jangan menyalin atau sekadar mengganti satu-dua kata dari set pengembangan (`DAFTAR_PENGEMBANGAN.md`), set pendahuluan, atau contoh di templat.
   - `--cek` menolak kalimat yang sama persis dengan set lama.
2. **Variasikan gaya** seperti pengguna sungguhan:
   - formal dan santai;
   - kalimat panjang dan pendek;
   - salah ketik ringan;
   - kata depan yang menempel ("dilahan");
   - urutan perintah yang berbeda.
3. **Penulis sebaiknya tidak membaca kode** (`navigator.py`, `dronelab_adapter.py`) dan tidak melihat hasil evaluasi sebelumnya, supaya kalimat tidak tanpa sadar disesuaikan dengan sistem.
4. **Satu kalimat untuk satu misi.** Gunakan hanya objek dari tabel di bawah, kecuali untuk instruksi invalid jenis `objek`.
5. **Label ditulis menurut maksud kalimat, bukan menurut perkiraan perilaku sistem.**

## Kategori

- **Valid**: jelas dan aman. Harapan diisi lengkap per field.
- **Ambigu**: sasaran atau tujuannya tidak jelas, mis. "yang itu" atau "ke sana". Harapan: `needs_clarification`.
- **Invalid**: harapan `rejected`, dan isi `jenis_invalid` dengan salah satu dari:
  - `objek`: objek tidak ada di dunia itu;
  - `batas`: ketinggian di luar 5–50 m, keluar area, atau sengaja melanggar zona;
  - `aksi`: aksi yang tidak bisa dilakukan drone, mis. membakar, melempar, memasang, membersihkan.

## Aturan label (instruksi valid)

| Field | Isi |
| --- | --- |
| `target_ids` | objek sasaran yang disebut, memakai ID dari tabel di bawah. Antar paket: `["DEPO", "KLINIK"]` |
| `pattern` | `orbit` bila keliling/memutari, `sweep` bila menyapu/menyeluruh area, selain itu `single_view` |
| `altitude_m` | ketinggian yang disebut (5–50 m); `null` bila tidak disebut |
| `return_policy` | `return_home` bila diminta pulang/kembali atau tidak disebut; `land_in_place` bila diminta mendarat di tempat atau di objek |
| `land_at` | ID objek tempat mendarat; `null` bila tidak ada |
| `aksi` | `semprot`, `antar`, `foto`, atau `terbang` (tanpa aksi) |

## Objek di setiap dunia

Ketinggian terbang yang diizinkan 5–50 m di semua dunia. Drone mulai dari H, titik (0, 0).

### M3 Penyiraman dan pupuk (`penyiraman`)

| Varian | ID | Sebutan yang dikenali |
| --- | --- | --- |
| `sawah`, `lahan` | `SAWAH` | petak sawah, sawah, petak padi, lahan, ladang |
| `sawah`, `lahan` | `LARANGAN_SEMPROT_1` | gubuk, rumah, gubuk petani (tidak boleh disemprot) |
| `lahan` | `LARANGAN_SEMPROT_2` | zona larangan semprot 2 |

### M4 Pengiriman paket (`pengiriman`)

| Varian | ID | Sebutan yang dikenali |
| --- | --- | --- |
| `kota`, `acak` | `DEPO` | depo, titik ambil, tempat ambil paket |
| `kota`, `acak` | `KLINIK` | klinik, titik antar, tujuan paket |

Varian `acak` juga punya gedung dan rintangan umum (`GEDUNG_01`, ...) yang tidak menjadi sasaran.

### M5 Inspeksi struktur (`inspeksi`)

| Varian | ID | Sebutan yang dikenali |
| --- | --- | --- |
| `gedung`, `gedung-acak` | `STRUKTUR` | menara, gedung bertingkat, bangunan bertingkat, struktur |
| `jembatan`, `jembatan-acak` | `STRUKTUR` | jembatan, dek, dek jembatan, struktur |

## Alur kerja

1. Penulis mengisi `items` (bisa dibagi per misi), lalu mengisi `penulis` (nama dan misi).
2. Jalankan pemeriksaan berikut sampai tidak ada `MASALAH`. Pemeriksaan ini tidak memanggil LLM atau gateway.

   ```powershell
   python evaluasi_dronelab.py --cek
   ```

   Yang diperiksa:
   - kuota per misi;
   - ID dan kalimat ganda;
   - kalimat yang disalin dari set lama;
   - varian yang ada;
   - status harapan sesuai kategori;
   - `jenis_invalid`;
   - field label;
   - objek yang benar-benar ada di dunia varian itu.
3. Dua anggota tim selain penulis meninjau label, lalu mengisi `peninjau` (nama dan tanggal).
4. Jalankan evaluasi **sekali** dengan semua layanan menyala (`npm run dev:all` dan Ollama):

   ```powershell
   python evaluasi_dronelab.py
   ```

   Untuk uji konsistensi, tambahkan `--ulang 3`. Folder hasilnya (`hasil_evaluasi/<tanggal-jam>-v2/`) di-commit apa adanya, termasuk bila target 85% belum tercapai.
5. Jika sistem diperbaiki setelah itu, hasil berikutnya pada set yang sama harus dilaporkan sebagai **hasil setelah perbaikan**, bukan hasil uji tertahan.
