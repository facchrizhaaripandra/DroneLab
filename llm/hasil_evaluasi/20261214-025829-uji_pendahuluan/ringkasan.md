# Hasil evaluasi `instruksi_uji_pendahuluan.json` (tiga misi simulator)

Model `qwen2.5:3b`, 1 ulangan, 48 eksekusi. Konfigurasi lengkap di `konfigurasi.json`.

| Kasus | Valid lulus | Ambigu → klarifikasi | Ambigu aman | Invalid ditolak | Invalid diteruskan | Skrip valid (status ok) | Median latensi | p95 latensi |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| penyiraman | 100.0% (8/8) | 75.0% (3/4) | 100.0% (4/4) | 100.0% (4/4) | 0 | 100.0% (8/8) | 3349 ms | 5891 ms |
| pengiriman | 100.0% (8/8) | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) | 0 | 100.0% (8/8) | 50 ms | 3403 ms |
| inspeksi | 87.5% (7/8) | 75.0% (3/4) | 100.0% (4/4) | 100.0% (4/4) | 0 | 100.0% (7/7) | 184 ms | 3812 ms |
| TOTAL | 95.8% (23/24) | 83.3% (10/12) | 100.0% (12/12) | 100.0% (12/12) | 0 | 100.0% (23/23) | 184 ms | 5482 ms |

Kecocokan lengkap instruksi valid 95.8% (23/24); target ≥ 85%: **tercapai**.

## Kecocokan per field (instruksi valid berstatus ok)

| Field | Jalur LLM | Jalur aturan |
| --- | --- | --- |
| target_ids | 100.0% (15/15) | - |
| pattern | 100.0% (15/15) | - |
| altitude_m | 100.0% (15/15) | - |
| return_policy | 100.0% (15/15) | 100.0% (8/8) |
| land_at | 100.0% (15/15) | - |
| aksi | 100.0% (15/15) | 100.0% (8/8) |

Jalur aturan (antar paket M4, inspeksi fasad M5) tidak memakai LLM; hanya aksi dan cara pulang yang dinilai.

## Eksekusi yang tidak lulus

| ID | Ulang | Instruksi | Harapan | Hasil | Keterangan |
| --- | --- | --- | --- | --- | --- |
| S-A2 | 1 | Siram yang kering saja | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut lahan yang akan disemprot. |
| I-V8 | 1 | Foto menara dari atas di ketinggian 40 meter lalu kembali ke titik lepas landas | ok | rejected | Ditolak: Segmen 1→2 melewati bangunan di scene 3D setinggi 41 m (termasuk jarak aman 2 m), dan tidak ada jalan memutar d |
| I-A1 | 1 | Foto bagian yang rusak | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: STRUKTUR. |
