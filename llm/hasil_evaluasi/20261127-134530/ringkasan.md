# Ringkasan evaluasi penerjemah instruksi

Model `qwen2.5:3b` · 2026-11-27T13:45:30 · 48 instruksi × 1 ulangan = 48 eksekusi · dataset versi 1

## Indikator utama (Bab 3.8)

| Indikator | Target | LLM saja | Sistem |
| --- | --- | --- | --- |
| Kecocokan intent lengkap (instruksi valid) | ≥ 85% | 45.8% | 75.0% |
| Instruksi invalid yang diteruskan ke eksekutor | 0 | 4 | 0 |
| Tingkat penolakan instruksi invalid | — | 41.7% | 83.3% |
| Tingkat klarifikasi instruksi ambigu | [ISI DATA] | 66.7% | 83.3% |
| Ambigu ditangani aman (klarifikasi atau tolak) | — | 91.7% | 91.7% |

## Kecocokan intent per field (instruksi valid)

| Field | LLM saja | Sistem |
| --- | --- | --- |
| `target_ids` | 83.3% | 83.3% |
| `pattern` | 66.7% | 100.0% |
| `altitude_m` | 100.0% | 100.0% |
| `max_distance_m` | 100.0% | 100.0% |
| `return_policy` | 91.7% | 91.7% |
| `land_at` | 95.8% | 100.0% |
| `foto` | 100.0% | 100.0% |
| **Rata-rata semua field** | 91.1% | 96.4% |

## Fail rate per kategori

| Kategori | n | Gagal (LLM saja) | Fail rate (LLM saja) | Gagal (sistem) | Fail rate (sistem) |
| --- | --- | --- | --- | --- | --- |
| valid | 24 | 13 | 54.2% | 6 | 25.0% |
| ambigu | 12 | 4 | 33.3% | 2 | 16.7% |
| invalid | 12 | 7 | 58.3% | 2 | 16.7% |

## Hasil sistem per kasus

| Kasus | Valid lengkap | Ambigu → klarifikasi | Invalid → ditolak |
| --- | --- | --- | --- |
| fasad | 5/6 | 2/3 | 3/3 |
| jembatan | 5/6 | 3/3 | 2/3 |
| panel | 4/6 | 2/3 | 3/3 |
| sawit | 4/6 | 3/3 | 2/3 |

Latensi LLM: median 4.4 s, p90 7.3 s, maks 14.9 s. Normalisasi mengoreksi jawaban LLM pada 20 dari 48 eksekusi.

## Kegagalan sistem (10)

| ID | Instruksi | Harapan | Hasil | Keterangan |
| --- | --- | --- | --- | --- |
| F-V5 | foto dinding depan dari ketinggian 8 meter terus mendarat di tempat | ok | ok | field beda: return_policy |
| F-A1 | Foto dindingnya | klarifikasi | ditolak | Segmen 3→4 melewati DINDING_DEPAN (termasuk jarak aman 2 m). Coba ketinggian lain; penyambungan A* belum tersedia di versi ini. |
| S-V2 | Sapu semua baris panel dari ketinggian 6 meter lalu kembali | ok | ditolak | Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: BARIS_1, BARIS_2, BARIS_3, BARIS_4, VENTILASI_1, VENTILASI_2.; Langkah 2 (goto) tidak memiliki |
| S-V6 | pindai baris panel 4 dari atas dengan ketinggian 5 meter | ok | ok | field beda: target_ids |
| S-A2 | Cek ventilasinya | klarifikasi | ok |  |
| J-V5 | Terbang ke pilar kanan di ketinggian 3 meter, foto, terus mendarat di tempat | ok | ok | field beda: return_policy |
| J-I1 | Foto kabel penggantung jembatan | ditolak | klarifikasi | Kabel penggantung jembatan mana yang dimaksud: DEK, BALOK_1, BALOK_2, BALOK_3, PILAR_KIRI, atau PILAR_KANAN? |
| K-V2 | Survei baris A dari ketinggian 15 meter, foto setiap pohon, lalu kembali ke HOME | ok | klarifikasi | Baris mana yang dimaksud: baris A atau baris B? |
| K-V3 | Sapu tajuk pohon P04 dari atas di ketinggian 12 meter | ok | klarifikasi | Tajuk pohon mana yang dimaksud: P04? |
| K-I1 | Foto pohon P09 | ditolak | klarifikasi | Pohon mana yang dimaksud: P01, P02, P03, P04, P05, atau P06? |
