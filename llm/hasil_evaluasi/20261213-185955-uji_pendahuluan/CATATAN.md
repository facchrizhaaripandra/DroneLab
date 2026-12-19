# Catatan: set pendahuluan setelah perbaikan (13 Des 2026)

Ini run kedua pada set yang sama dengan `20261213-184933-uji_pendahuluan`, sesudah kelemahan di catatan run itu diperbaiki. Kondisinya sama:
- `qwen2.5:3b`, Ollama 0.40.21, temperature 0, 1 ulangan;
- dijalankan dengan `--paksa`.

**Angka ini optimistis.** Perbaikannya disusun dengan melihat kegagalan di set ini. Angka akhir tetap harus diambil dari set uji v2 yang ditulis tim.

| | Sebelum | Sesudah |
| --- | --- | --- |
| Valid lulus | 75,0% (18/24) | 87,5% (21/24) |
| Ambigu yang dijawab dengan klarifikasi | 0/12 | 10/12 |
| Ambigu yang tidak diterbangkan | 8/12 | 12/12 |
| Invalid ditolak | 7/12 | 12/12 |
| Invalid diteruskan | 5 | 0 |
| Skrip lolos pemeriksa DSL gateway | 29/29 | 21/21 |

## Yang diubah

Aturannya dibuat umum, dan dites dengan kalimat lain di `tests/test_pengaman_kalimat.py`.

1. **Rujukan samar** ("itu", "sana", "situ", "tadi", "tersebut") tanpa objek dunia yang disebut dijawab dengan pertanyaan klarifikasi.
   - Berlaku di semua jalur.
   - "setelah itu" dan sejenisnya dianggap penghubung, bukan rujukan.
2. **Pengaman teks:**
   - membakar dan melempar sekarang termasuk aksi tidak didukung;
   - menembus atau menerobos zona sekarang termasuk melanggar batas;
   - "ambil satu foto" tidak lagi dianggap mengambil benda.
3. **Jalur antar paket M4:**
   - memeriksa aksi, ketinggian, dan tempat tujuan ("ke ...") terhadap objek dunia;
   - bila diminta mendarat di klinik atau di tempat, rute berhenti di titik antar terakhir.
4. **Jalur inspeksi M5:**
   - menolak ketinggian di luar 5–50 m;
   - bila diminta "mendarat di tempat", mendarat setelah titik foto terakhir.

Set pengembangan empat kasus lama tidak terpengaruh: penilaian pengaman teks pada 48 kalimatnya sama persis sebelum dan sesudah perubahan.

## Yang masih gagal (dibiarkan)

- **S-V5, S-V8, I-V8:** jalur LLM menabrak bangunan scene 3D. Untuk memperbaikinya, perlu penyambungan jalur (A*) di perencana rute, atau rute dari planner B.
- **S-A2 "Siram yang kering saja", I-A1 "Foto bagian yang rusak":** ambigu tanpa kata rujukan. Aturan khusus untuk dua kalimat ini akan terlalu menyesuaikan dengan set ini, jadi tidak dibuat.
