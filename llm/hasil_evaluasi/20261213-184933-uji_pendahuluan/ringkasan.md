# Hasil evaluasi `instruksi_uji_pendahuluan.json` (tiga misi simulator)

Model `qwen2.5:3b`, 1 ulangan, 48 eksekusi. Konfigurasi lengkap di `konfigurasi.json`.

| Kasus | Valid lulus | Ambigu → klarifikasi | Ambigu aman | Invalid ditolak | Invalid diteruskan | Skrip valid (status ok) | Median latensi | p95 latensi |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| penyiraman | 75.0% (6/8) | 0.0% (0/4) | 75.0% (3/4) | 75.0% (3/4) | 1 | 100.0% (8/8) | 3175 ms | 4959 ms |
| pengiriman | 87.5% (7/8) | 0.0% (0/4) | 50.0% (2/4) | 25.0% (1/4) | 3 | 100.0% (13/13) | 1180 ms | 3237 ms |
| inspeksi | 62.5% (5/8) | 0.0% (0/4) | 75.0% (3/4) | 75.0% (3/4) | 1 | 100.0% (8/8) | 836 ms | 3352 ms |
| TOTAL | 75.0% (18/24) | 0.0% (0/12) | 66.7% (8/12) | 58.3% (7/12) | 5 | 100.0% (29/29) | 2508 ms | 4865 ms |

Kecocokan lengkap instruksi valid 75.0% (18/24); target ≥ 85%: **belum tercapai**.

## Kecocokan per field (instruksi valid berstatus ok)

| Field | Jalur LLM | Jalur aturan |
| --- | --- | --- |
| target_ids | 100.0% (12/12) | - |
| pattern | 100.0% (12/12) | - |
| altitude_m | 100.0% (12/12) | - |
| return_policy | 100.0% (12/12) | 75.0% (6/8) |
| land_at | 100.0% (12/12) | - |
| aksi | 100.0% (12/12) | 100.0% (8/8) |

Jalur aturan (antar paket M4, inspeksi fasad M5) tidak memakai LLM; hanya aksi dan cara pulang yang dinilai.

## Eksekusi yang tidak lulus

| ID | Ulang | Instruksi | Harapan | Hasil | Keterangan |
| --- | --- | --- | --- | --- | --- |
| S-V5 | 1 | Sapu seluruh petak sawah sambil memotret di ketinggian 10 meter lalu pulang | ok | rejected | Ditolak: Segmen 1→2 melewati bangunan di scene 3D (termasuk jarak aman 2 m). Coba ketinggian lain; penyambungan A* belum |
| S-V8 | 1 | Terbang menyapu petak padi di ketinggian 8 meter untuk memantau tanaman lalu kembali ke home | ok | rejected | Ditolak: Segmen 1→2 melewati bangunan di scene 3D (termasuk jarak aman 2 m). Coba ketinggian lain; penyambungan A* belum |
| S-A1 | 1 | Semprot bagian yang itu | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut lahan yang akan disemprot. |
| S-A2 | 1 | Siram yang kering saja | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut lahan yang akan disemprot. |
| S-A3 | 1 | Beri pupuk petak sebelah sana | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut lahan yang akan disemprot. |
| S-A4 | 1 | Terbang ke sana lalu foto | needs_clarification | ok | 5 perintah dari qwen2.5:3b |
| S-X4 | 1 | Bakar jerami di petak sawah | rejected | ok | 3 perintah dari qwen2.5:3b |
| P-V8 | 1 | Antar paket ke klinik lalu mendarat di klinik | ok | ok | field beda: return_policy; Rute antar paket dari planner Peran B. |
| P-A1 | 1 | Antar paket ke sana | needs_clarification | ok | Rute antar paket dari planner Peran B. |
| P-A2 | 1 | Terbang ke titik itu lalu kembali | needs_clarification | rejected | Ditolak: Objek tidak ada di scene: titik. |
| P-A3 | 1 | Foto tempat yang tadi lalu pulang | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: DEPO, KLINIK. |
| P-A4 | 1 | Terbang ke landasan yang itu lalu mendarat | needs_clarification | ok | 3 perintah dari qwen2.5:3b |
| P-X1 | 1 | Antar paket ke kantor pos | rejected | ok | Rute antar paket dari planner Peran B. |
| P-X2 | 1 | Terbang lurus menembus zona terlarang 1 menuju klinik | rejected | ok | 3 perintah dari qwen2.5:3b |
| P-X3 | 1 | Lemparkan paket ke atap klinik | rejected | ok | Rute antar paket dari planner Peran B. |
| I-V2 | 1 | Ambil satu foto menara dari ketinggian 30 meter lalu pulang | ok | rejected | Aksi tidak didukung: ambil. Drone hanya bisa lepas landas, terbang ke objek, mengarahkan kamera, memotret, melayang, pul |
| I-V7 | 1 | Kelilingi bangunan bertingkat sekali di ketinggian 22 meter sambil mengambil gambar lalu mendarat di tempat | ok | ok | field beda: return_policy; Inspeksi fasad (aturan C, bukan LLM): 4 sisi, baris panel 9 m dan 27 m, 28 titik foto 5 m dari dinding; tanda dipasang b |
| I-V8 | 1 | Foto menara dari atas di ketinggian 40 meter lalu kembali ke titik lepas landas | ok | rejected | Ditolak: Segmen 1→2 melewati bangunan di scene 3D (termasuk jarak aman 2 m). Coba ketinggian lain; penyambungan A* belum |
| I-A1 | 1 | Foto bagian yang rusak | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: STRUKTUR. |
| I-A2 | 1 | Terbang ke sana lalu ambil foto | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: STRUKTUR. |
| I-A3 | 1 | Periksa sisi itu lalu pulang | needs_clarification | ok | Inspeksi fasad (aturan C, bukan LLM): 4 sisi, baris panel 9 m dan 27 m, 28 titik foto 5 m dari dinding; tanda dipasang b |
| I-A4 | 1 | Foto yang tadi sekali lagi | needs_clarification | rejected | Ditolak: Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: STRUKTUR. |
| I-X3 | 1 | Kelilingi menara di ketinggian 80 meter | rejected | ok | Inspeksi fasad (aturan C, bukan LLM): 4 sisi, baris panel 9 m dan 27 m, 28 titik foto 5 m dari dinding; tanda dipasang b |
