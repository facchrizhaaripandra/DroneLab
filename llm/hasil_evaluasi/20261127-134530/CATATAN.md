# Catatan putaran 1 (baseline)

- Tanggal: 27 November 2026, model `qwen2.5:3b` (Q4_K_M), 48 instruksi × 1 ulangan.
- Dataset: versi 1, saat itu bernama `instruksi_uji.json`, sekarang `dataset/instruksi_pengembangan.json`.
- Hasil sistem: kecocokan lengkap valid 75,0% (LLM saja 45,8%), 0 instruksi invalid diteruskan,
  penolakan invalid 83,3%, klarifikasi ambigu 83,3%.

Ini hasil **sebelum** perbaikan. Sepuluh kegagalan di run ini dipakai untuk menambah lima aturan
normalisasi (mendarat di tempat, target kosong, klarifikasi yang tidak perlu, sebutan umum ganda,
ID yang tidak ada). Karena itu dataset versi 1 dipindah menjadi set pengembangan, dan angka akhir
diambil dari `dataset/instruksi_uji_v2.json`.

Putar ulang jawaban mentah run ini lewat aturan baru memberi 48/48 lulus. Angka itu hanya
pemeriksaan bahwa perbaikan bekerja, bukan hasil uji, karena aturannya disusun dari kegagalan
yang sama.
