# Catatan: set pendahuluan setelah jalur memutar (14 Des 2026)

Run ketiga pada set yang sama dengan `20261213-184933-uji_pendahuluan` dan `20261213-185955-uji_pendahuluan`.
Kondisinya sama:
- `qwen2.5:3b` (digest `357c53fb…`), Ollama 0.40.21, temperature 0, 1 ulangan, `--paksa`;
- dijalankan lewat gateway di branch integrasi: `main` (commit `b1d3946`, dengan batas tunggu `/command` 20 s)
  ditambah `llm/` dari `peran-c/context-world` (commit `43ab601` dan perubahan tahap 8 yang belum di-commit).

**Angka ini optimistis.** Perbaikannya disusun dengan melihat kegagalan di set ini. Angka akhir tetap harus
diambil dari set uji v2 yang ditulis tim.

| | Run 1 | Run 2 | Run 3 (ini) |
| --- | --- | --- | --- |
| Valid lulus | 75,0% (18/24) | 87,5% (21/24) | **95,8% (23/24)** |
| Ambigu yang dijawab dengan klarifikasi | 0/12 | 10/12 | 10/12 |
| Ambigu yang tidak diterbangkan | 8/12 | 12/12 | 12/12 |
| Invalid ditolak | 7/12 | 12/12 | 12/12 |
| Invalid diteruskan | 5 | 0 | 0 |
| Skrip lolos pemeriksa DSL gateway | 29/29 | 21/21 | 23/23 |

## Yang diubah sejak run 2

- **Jalur memutar di perencana rute** (`route_planner.py`). Segmen datar yang menembus objek atau kotak tabrakan
  scene 3D dibelokkan dengan A* pada kisi 2 m di ketinggian yang sama, lalu dirapikan. Bila tidak ada jalan,
  drone naik melewati atas penghalang selama masih di bawah 50 m. Tes: `tests/test_rute_memutar.py`.
- S-V5 dan S-V8 (sapu sawah 10 m dan 8 m) sekarang lulus: jalurnya dibelokkan lewat 2 dan 4 titik, dan
  jawabannya menyebut hal itu.

## Uji terbang S-V8 di simulator (sawah, peta realistis)

| Run | Angin | Tabrakan | Hasil |
| --- | --- | --- | --- |
| `r_4` | 10,2 m/s (sangat kencang) | 2 | Keduanya dalam 8 detik pertama, pada 8 m, dekat H |
| `r_5` | 5,2 m/s (sedang) | 0 | Skrip selesai sampai `return_home()`, 16 foto |

Pada `r_4` jalurnya berjarak lebih dari 2 m dari kotak tabrakan, tetapi angin mendorong drone 3 sampai 5 m dari
jalur, sehingga drone menyenggol tajuk pohon dekat H (kotak scene 3D 6,5–10 m). Perencana tidak tahu angin,
dan jarak amannya 2 m. Ini keterbatasan, bukan kesalahan jalur.

## Yang masih gagal (dibiarkan)

- **I-V8 "Foto menara dari atas di ketinggian 40 meter":** di atap menara ada elemen scene 3D sampai 45 m
  (antena), jadi sapuan pada 40 m memang tidak aman. Penolakan sekarang menyebut tinggi penghalangnya. Label
  "ok" pada kalimat ini tidak cocok dengan dunianya.
- **S-A2 "Siram yang kering saja", I-A1 "Foto bagian yang rusak":** ambigu tanpa kata rujukan; aturan khusus
  untuk dua kalimat ini akan terlalu menyesuaikan dengan set ini, jadi tidak dibuat.
