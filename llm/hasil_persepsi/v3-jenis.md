# Jenis cacat retak/karat pada split uji Dataset beku v3

Dibuat oleh `python -m persepsi.latih_jenis uji` (2026-12-14T19:32:08Z). Kontrak v0.3 bagian 4.

## Cara kerja

- YOLO tetap `dronelab_v3.onnx` (9 kelas). Tiap deteksi `defect` dipotong dengan margin 20 % lalu
  diklasifikasikan oleh `persepsi/jenis.py`.
- Fitur: kegelapan, piksel gelap di sepanjang diagonal kotak (retak = batang tipis dari sudut ke
  sudut, karat = bercak yang memenuhi kotak), bentuk piksel yang menonjol, ukuran kotak, dan warna
  (karat `0xb5532a`, beda warna kotak dan sekelilingnya). `/detect` tidak menerima mode kamera, jadi
  foto panas dikenali dari warna seluruh gambar, dan di foto panas fitur warna dimatikan (seluruh
  dinding berwarna jingga).
- Model: regresi logistik L2 (numpy saja), 218 cacat latih.
  L2 = 3,0 dan suhu T = 0,732 dipilih di 90 cacat validasi.
  Split uji hanya dibuka sekali, untuk laporan ini.
- Validasi: akurasi 96,7 % (normal 97,4 %, panas
  91,7 %); ECE sebelum kalibrasi
  0,0479, sesudah 0,0304.

## Hasil pada split uji (16 gedung yang tidak pernah dilihat)

| Kotak | Akurasi | Selang 95 % (Wilson) | Foto normal | Foto panas | ECE |
| --- | --- | --- | --- | --- | --- |
| (a) ground truth | 40/40 = **100,0 %** | 91,2 % – 100,0 % | 30/30 | 10/10 | 0,0251 |
| (b) hasil YOLO | 28/28 = **100,0 %** | 87,9 % – 100,0 % | 24/24 | 4/4 | 0,0239 |

Target A: akurasi >= 85 % dengan kotak ground truth.

(b) hanya menghitung cacat yang ditemukan YOLO dengan IoU >= 0,5 pada ambang
0,4: 12 cacat tidak terdeteksi, dan
2 kotak `defect` YOLO tidak berpasangan dengan cacat mana pun.

### (a) Confusion matrix, kotak ground truth

| Sebenarnya \ AI | retak | karat |
| --- | --- | --- |
| retak | 20 | 0 |
| karat | 0 | 20 |

### (b) Confusion matrix, kotak hasil YOLO

| Sebenarnya \ AI | retak | karat |
| --- | --- | --- |
| retak | 13 | 0 |
| karat | 0 | 15 |

## Waktu

Tambahan per cacat di CPU (AMD64 Family 25 Model 68 Stepping 1, AuthenticAMD): median 1,32 ms,
p95 2,24 ms, maks 2,65 ms.
Batas dari A: < 15 ms per gambar.

## Catatan

- Split uji hanya 40 cacat, jadi satu jawaban = 2,5 poin. Selang 95 % di atas lebih jujur daripada
  angka tunggal, dan angka validasi (96,7 %, 90 cacat) adalah perkiraan yang lebih
  realistis untuk gedung baru.
- Rancangan fitur (diagonal dan warna yang dimatikan di foto panas) dipilih dengan melihat
  kesalahan di split validasi, bukan di split uji. Foto panas paling lemah: validasi
  91,7 % dari 12 cacat saja.
- (b) memakai kotak YOLO yang biasanya sedikit bergeser dari kotak ground truth. Cacat yang tidak
  ditemukan YOLO tidak mendapat jenis sama sekali.
- `kind_conf` = peluang jenis yang dipilih sesudah temperature scaling, antara 0,5 dan 1. ECE
  mengukur selisih rata-rata keyakinan dengan ketepatannya; makin kecil makin baik.
