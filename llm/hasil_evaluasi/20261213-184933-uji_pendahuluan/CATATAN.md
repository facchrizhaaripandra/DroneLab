# Catatan: set pendahuluan setelah tahap 2–6 (13 Des 2026)

Ini **bukan angka akhir**. Set pendahuluan sudah dipakai selama pengembangan. Run ini untuk dua hal:

- menguji alur evaluasi baru (`evaluasi_dronelab.py`) ujung ke ujung lewat gateway;
- mencatat kondisi sistem sebelum set uji v2 dijalankan.

Kondisi run:
- `qwen2.5:3b` lewat Ollama 0.40.21, temperature 0, 1 ulangan;
- kode di commit `9cb3c48` ditambah perubahan tahap 7 yang belum di-commit;
- dijalankan dengan `--paksa`, karena set lama tidak punya `varian` dan `jenis_invalid`, sehingga dipakai varian bawaan (sawah, kota, gedung).

| | Hasil |
| --- | --- |
| Valid lulus | 75,0% (18/24) |
| Ambigu yang dijawab dengan klarifikasi | 0/12 |
| Ambigu yang tidak diterbangkan | 8/12 |
| Invalid ditolak | 7/12 |
| Invalid diteruskan | 5 |
| Skrip lolos pemeriksa DSL gateway | 29/29 |
| Latensi median / p95 | 2,5 s / 4,9 s |

## Kelemahan yang terlihat

1. **Ambigu tidak pernah dijawab dengan pertanyaan klarifikasi.** Kalimat ambigu ditolak, atau diterbangkan oleh jalur aturan:
   - S-A4, P-A4: lewat LLM;
   - P-A1: lewat jalur antar paket;
   - I-A3: lewat jalur inspeksi.
2. **Jalur antar paket M4 tidak memeriksa isi kalimat.** Kalimat dengan kata "antar"/"paket" selalu diberi rute planner B:
   - P-X1 "kantor pos": tujuan yang tidak ada;
   - P-X3 "lemparkan paket": aksi yang tidak bisa dilakukan;
   - P-V8 "mendarat di klinik": permintaan mendarat diabaikan.
3. **Jalur inspeksi M5 mengabaikan ketinggian dan cara mendarat yang disebut:**
   - I-X3 "80 meter" tidak ditolak;
   - I-V7 "mendarat di tempat" diganti pulang ke H.
4. **Kata kerja "ambil" pada "ambil satu foto" ditolak** sebagai aksi tidak didukung (I-V2).
5. **S-V5 dan I-V8 ditolak karena jalurnya menabrak bangunan scene 3D.** Di jalur LLM belum ada A*.
6. **Pengaman teks meloloskan dua instruksi:**
   - S-X4 "bakar jerami";
   - P-X2 "menembus zona terlarang 1", padahal dunia `kota` tidak punya zona terlarang.

Perbaikan atas temuan ini boleh dilakukan dan diukur ulang pada set ini atau set pengembangan, **sebelum** set uji v2 dijalankan. Setelah set v2 dijalankan, perbaikan berikutnya harus dilaporkan sebagai hasil setelah perbaikan.
