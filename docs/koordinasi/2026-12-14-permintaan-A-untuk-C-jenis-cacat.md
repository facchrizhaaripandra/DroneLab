# Permintaan A untuk C: jenis cacat retak/karat di `/detect` (2026-12-14)

Kontrak yang dipakai: v0.3 (disahkan 2026-12-14), [`backend/contracts/contract-v0.3.md`](../../backend/contracts/contract-v0.3.md), bagian 4. Mohon tanggapan atas bagian itu dan pertanyaan nomor 3–4 sebelum mulai menulis kode.

## 0. Dari v0.2.3 (sudah disahkan)

- `CONTRACT_VERSION` di `llm/dronelab_adapter.py` naik ke `"0.2.3"`.
- Asisten dan rute LLM boleh memakai aturan baru: beban dan baterai < 30 % memotong laju (`sim-params.json` bagian `load`). `speed(v)` tetap berarti v m/s selama v di bawah batas laju.

## 1. Cara kerja yang disepakati: dua tahap

1. **YOLO tetap seperti v3**: 9 kelas, `defect` satu kelas, bobot ONNX yang sama. Dataset beku v3 dan angka mAP yang sudah dilaporkan tidak berubah.
2. **Tahap kedua**, khusus deteksi `defect`: potong kotaknya dari gambar (ditambah margin sekitar 20 %), lalu klasifikasikan menjadi `retak` atau `karat`.

Data latih untuk tahap kedua sudah ada di Dataset beku v3. Setiap label `defect` di `manifest.json` punya field `sub` (`retak` atau `karat`) dari simulator, jadi tidak perlu memberi label ulang. Pembagian train/val/test mengikuti split gedung v3, supaya gedung uji tetap tidak pernah dilihat saat latih.

Pilihan model terserah C. Catatan dari `persepsi/latih.py`: karat digambar dengan warna polos `0xb5532a`, sedangkan retak berwarna hitam dan mirip jendela. Karena itu pembanding sederhana (misalnya histogram warna dengan regresi logistik) mungkin sudah cukup sebagai acuan, sebelum mencoba CNN kecil.

## 2. Yang diminta

| Butir | Isi |
|---|---|
| `/detect` | tiap `Detection` dengan `cls: "defect"` mendapat `kind` (`"retak"`/`"karat"`) dan `kind_conf` (0..1). Deteksi lain mendapat `kind: null` atau tanpa field itu. |
| Waktu | tambahan waktu per gambar sebaiknya < 15 ms di CPU (`/detect` sekarang 25 ms). |
| Laporan | `llm/hasil_persepsi/v3-jenis.md`: akurasi dan confusion matrix retak/karat pada split uji v3. Pisahkan dua angka: (a) dari kotak ground truth, (b) dari kotak hasil YOLO. |
| Kalibrasi | bila bisa, `kind_conf` dikalibrasi (misalnya dengan temperature scaling pada split val), sehingga replan M5 bisa memakai ambang 0,5. |
| Tanpa model | bila bobot pengklasifikasi tidak ada, `/detect` tetap berjalan tanpa `kind`. Tes CI tidak boleh bergantung pada bobot. |

**Ukuran berhasil:** akurasi jenis >= 85 % pada split uji v3 untuk kotak ground truth.

## 3. Asisten (opsional)

Setelah peristiwa `detection` tersedia (tahap 3 A), `context.world` pada `/command` bisa dilengkapi ringkasan deteksi run itu. Dengan begitu asisten bisa menjawab pertanyaan seperti "ada berapa karat di sisi utara?". Isinya diusulkan terpisah, setelah bagian 2 selesai.

## Yang disediakan A

| Tahap | Isi |
|---|---|
| 2 | gateway: `kind` dan `kind_conf` diterima di `Detection`, lalu diteruskan sebagai `kind` dan `kind_score` di `DetectedObject`; skema dan tes kontrak; detektor tiruan di `mock-server/` mengembalikan `kind` untuk uji |
| 3 | simulator: hasil YOLO tiap `photo()` di M5 dicatat sebagai peristiwa `detection`; laporan inspeksi menampilkan jenis menurut AI di samping jenis sebenarnya, beserta akurasinya |
