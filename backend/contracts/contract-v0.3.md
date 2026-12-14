# Kontrak v0.3: rencana M5, replan M4 dan M5, jenis cacat dari YOLO

**Status: disahkan 2026-12-14 oleh Peran A, B, dan C** (versi 0.3.0, tag git `contract-v0.3.0`), tanpa perubahan dari usulan A. Pertanyaan di akhir dokumen dijawab masing-masing peran saat mengerjakan bagiannya; jawaban yang mengubah kontrak masuk ke versi berikutnya. Dasarnya v0.2.3 ([`contract-v0.2.md`](contract-v0.2.md)).

Semua tambahan bersifat opsional. Planner, layanan AI, dan simulator yang masih v0.2.3 tetap berjalan tanpa perubahan: tanpa dukungan baru, `/plan` untuk `m5_inspeksi` dijawab `422 unsupported_scenario` seperti sekarang, dan `/detect` tanpa `kind` tetap sah.

Permintaan kerja per peran:
- B: [`../../docs/koordinasi/2026-12-14-permintaan-A-untuk-B-m5-replan.md`](../../docs/koordinasi/2026-12-14-permintaan-A-untuk-B-m5-replan.md)
- C: [`../../docs/koordinasi/2026-12-14-permintaan-A-untuk-C-jenis-cacat.md`](../../docs/koordinasi/2026-12-14-permintaan-A-untuk-C-jenis-cacat.md)

## 1. `POST /plan` untuk `m5_inspeksi` (B)

### Gateway ke planner

- `scenario`: `"m5_inspeksi"`.
- `world`: config dunia run (atau varian), **tanpa `mission.defects`**. Gateway menghapus field itu sebelum meneruskan, karena planner tidak boleh tahu letak cacat. Isi yang tersisa:
  - `mission.structure`: `{x, z, w, d, y0, y1}`, kotak struktur yang diinspeksi;
  - `mission.panels`: 24 panel fasad, `{id, face, nx, nz, x, y, z}`; pusat panel dan arah hadap fasad;
  - `mission.safe`: `{min: 3, max: 8}`, pita jarak aman dari permukaan struktur;
  - `buildings`, `solids`, `obstacles`, `trees`, dan `params.limits.bounds` seperti misi lain.
- `params.limits.inspect` (baru, selalu diisi gateway, angkanya dari bagian `inspection` di `sim-params.json`):

| Field | Nilai | Arti (sama dengan penilai `src/scoring.js`) |
|---|---|---|
| `safe_min`, `safe_max` | 3, 8 m | jarak ke permukaan struktur yang dinilai aman |
| `near_band` | 15 m | di dalam jarak ini waktu terbang ikut dinilai "jarak aman" |
| `panel_range` | 12 m | panel terhitung terfoto bila pusatnya di bingkai, kamera menghadap fasad, dan jarak <= 12 m |
| `mark_range` | 10 m | `mark()` dan `photo()` menghitung cacat di bingkai sampai 10 m |
| `sharp_speed` | 0,5 m/s | foto tajam penuh di bawah laju ini |
| `sharp_yaw_rate` | 10 deg/s | foto tajam penuh di bawah laju putar ini |

### Planner ke gateway

Bentuk jawabannya sama dengan M3/M4: `script` dan/atau `scripts` (tiap bagian maksimal 60 pernyataan), `warnings`, dan `meta` (`planner` `classical` atau `rl`, `method: "inspect"`). Pola yang disarankan untuk tiap panel:

```
goto(x, z, y);          // titik pandang di depan panel, jarak 5 m dari permukaan
look(0);                // kamera lurus ke fasad (atau sudut lain untuk panel tinggi/rendah)
hover(1);               // berhenti dulu: foto tajam butuh laju <= 0,5 m/s
photo();
if (detect("defect")) { mark(); }
```

`detect("defect")` di skrip memakai visi simulator, sehingga deterministik dan sama di peramban dan headless. Sejak v0.3, `detect("defect")` hanya benar untuk cacat sejauh `mark_range` (10 m), sama dengan aturan `mark()` di penilaian; sebelumnya cacat yang terlihat dari jauh juga membuatnya benar. Dengan pola ini, `mark()` hanya dipanggil bila memang ada cacat di bingkai, jadi tidak ada tanda salah (-0,1 per tanda). Hasil YOLO tidak dipakai untuk keputusan di skrip; YOLO dipakai untuk laporan dan replan (bagian 3 dan 4).

### RL (B)

Lingkungan latih `env_inspection` memakai angka yang sama dengan simulator, sama seperti `env_coverage` dan `env_delivery`. A menyediakan kasus paritas M5 dari runner headless (`scripts/make_parity_cases.mjs`), sehingga `planning/tests/test_rl.py` bisa membandingkan waktu, cakupan panel, dan jarak aman.

## 2. Replan M4: `params.progress` untuk `m4_delivery` (B)

Simulator mengirim keadaan nyata ketika pemain menekan **Rencanakan ulang** (tombol "Tambal" M3 diperluas ke M4 dan M5). Gateway meneruskannya apa adanya.

```json
"params": { "run_id": "r_51", "progress": {
  "part_done": 1, "elapsed_s": 142.3, "battery": 48,
  "pos": [31.2, 12.0, -40.5], "carrying": true, "parcel_index": 1,
  "parcels_done": [1],
  "leg": {"kind": "drop", "parcel": 2, "left_s": 21.4} } }
```

| Field | Isi |
|---|---|
| `pos` | posisi drone sekarang (rute baru dimulai dari sini, bukan dari H) |
| `carrying`, `parcel_index` | paket yang sedang dibawa atau yang berikutnya diambil (urutan paket tetap) |
| `parcels_done` | id paket yang sudah diantar |
| `leg` | kaki yang sedang berjalan dan sisa waktunya (negatif = sudah terlambat) |
| `battery`, `elapsed_s`, `part_done` | seperti replan M3 |

Planner menjawab rute dari `pos` untuk sisa paket, lalu pulang ke H, dengan `meta.method: "replan"`. Bila baterai diperkirakan tidak cukup sampai H (model baterai 0.2.3, termasuk beban), planner menjawab rute pulang saja beserta alasannya di `warnings`.

## 3. Replan M5: `params.progress` untuk `m5_inspeksi` (B)

```json
"progress": {
  "part_done": 1, "elapsed_s": 210.0, "battery": 41, "pos": [4.0, 9.0, -8.5],
  "panels_done": [1, 2, 3, 7, 8],
  "detections": [
    {"world_pos": [-0.7, 8.2, -14.4], "kind": "retak", "kind_conf": 0.91, "conf": 0.78, "marked": true},
    {"world_pos": [6.4, 8.1, -14.4], "kind": "karat", "kind_conf": 0.55, "conf": 0.41, "marked": false} ] }
```

| Field | Isi |
|---|---|
| `panels_done` | panel yang sudah terfoto menurut aturan penilai (panel bukan rahasia) |
| `detections` | hasil YOLO dari foto-foto sebelumnya (bagian 4), digabung per posisi (jarak < 1,5 m dianggap cacat yang sama), dengan status sudah ditandai atau belum |

Planner menyusun, dari `pos`, dalam batas baterai:
1. tembakan dekat untuk deteksi yang belum `marked` atau `conf` < 0,5 (jarak 4 m, `hover(1)`, `photo()`, `if (detect("defect")) { mark(); }`);
2. panel yang belum ada di `panels_done`;
3. pulang ke H.

`meta.method: "replan"`. Letak cacat yang sebenarnya tetap tidak pernah dikirim ke planner.

## 4. Jenis cacat dari `/detect` (C)

YOLO tetap 9 kelas (`defect` satu kelas, Dataset beku v3 tidak berubah). Tahap kedua di layanan C mengklasifikasikan potongan kotak tiap deteksi `defect` menjadi `retak` atau `karat`.

| Arah | Field baru (opsional) | Isi |
|---|---|---|
| Layanan C ke gateway, per `Detection` | `kind` | `"retak"`, `"karat"`, atau `null` (bukan `defect`, atau klasifikasi gagal) |
| | `kind_conf` | 0..1, keyakinan klasifikasi |
| Gateway ke simulator, per `DetectedObject` | `kind`, `kind_score` | diteruskan apa adanya |

## 5. Peristiwa `detection` (A)

Simulator mencatat hasil YOLO tiap foto M5 sebagai peristiwa run, supaya replan dan laporan bisa memakainya:

```json
{"t_ms": 33100, "type": "detection", "photo_t_ms": 33000, "pose": {...},
 "objects": [{"label": "defect", "score": 0.78, "kind": "retak", "kind_score": 0.91, "world_pos": [-0.7, 8.2, -14.4]}]}
```

Di v0.3 peristiwa ini **tidak dinilai**: skor M5 tetap dari ground truth seperti sekarang. Laporan inspeksi menampilkan jenis menurut AI di samping jenis sebenarnya, beserta akurasinya. Komponen skor untuk klasifikasi bisa diusulkan di versi berikutnya setelah akurasi C terukur.

## 6. `sim-params.json` bagian `inspection` (A)

Angka di tabel bagian 1 dipindahkan ke `sim-params.json`, dan tes JS serta Python memastikan nilainya sama dengan penilai. Ini sama dengan bagian `spray` untuk M3.

## Pertanyaan untuk B dan C

1. B: apakah pola skrip per panel di bagian 1 cukup, atau planner butuh perintah DSL baru (misalnya `face(x, z)` untuk menghadap titik tertentu)?
2. B: apakah `progress` M4 dan M5 di atas sudah cukup untuk replan, atau perlu field lain?
3. C: berapa akurasi klasifikasi retak/karat yang realistis pada split uji v3? Apakah `kind_conf` bisa dikalibrasi?
4. C: apakah `/detect` boleh menerima foto 640×360 yang sama, atau klasifikasi butuh potongan beresolusi lebih tinggi?
