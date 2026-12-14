# Contract v0.2.3

> Versi berikutnya: [v0.3](contract-v0.3.md) (disahkan 2026-12-14), hanya tambahan opsional di atas v0.2.3.

**Status: v0.2.3 disahkan 2026-12-14 oleh Peran A, B, dan C** (tag git `contract-v0.2.3`; v0.2.2 disahkan 2026-12-12, tag `contract-v0.2.2`). v0.2 disusun 2026-11-28 oleh Peran A agar sesuai dengan simulator yang sudah ada; v0.2.1 (2026-12-04) dan v0.2.2 (2026-12-12) hanya menambah field atau nilai opsional, tidak ada yang dihapus atau diubah. Kontrak ini menggantikan v0.1 di `ATURAN_A_INFRASTRUKTUR_BACKEND.md`.

Perubahan berikutnya mengikuti aturan perubahan kontrak: Issue berlabel `contract`, persetujuan ketiga peran, tag git, lalu kabari grup. Catatan pengesahan v0.2.2: [`../../docs/koordinasi/2026-12-12-pengesahan-kontrak-v0.2.2.md`](../../docs/koordinasi/2026-12-12-pengesahan-kontrak-v0.2.2.md).

Detail jalur: [`../../docs/api.md`](../../docs/api.md). Skema JSON: [`schemas/`](schemas/).

## Perubahan dari v0.1

| # | Butir | v0.1 | v0.2 | Yang terdampak |
|---|---|---|---|---|
| 1 | Satuan, koordinat | meter, detik, derajat; `world.origin` | meter, derajat, **`t_ms` (milidetik)**; sumbu Three.js tetap; asal dunia selalu titik H (0,0,0), tidak ada field `world.origin` | B |
| 2 | ID skenario | `spray`, `delivery`, `inspection` | `m1_sar`, `m2_foto`, `m3_agri` (spray), `m4_delivery` (delivery), `m5_inspeksi` (inspection). Dua misi baru: SAR dan foto | B, C |
| 3 | Port | 8000, 8001, 8002, 5173 | tidak berubah | |
| 4 | Waypoint | `{id,x,y,z,speed,action,params}` | tidak berubah; gateway menolak jawaban planner yang tidak sesuai | B |
| 5 | Telemetri | `/ws/telemetry/{run_id}`, ±20 Hz; `t, run_id, drone_id, pos, vel, yaw, battery, payload, status` | `/ws/v1/runs/{run_id}`, 10 Hz (20 Hz diterima); `t_ms, pos, vel, yaw, roll, pitch, gimbal, battery, payload_kg, spraying, collision`. `run_id` ada di URL, satu run = satu drone, status dibaca dari `GET /api/v1/runs/{id}` | B |
| 6 | Planner `POST /plan` | request/response v0.1 | tidak berubah. `scenario` = ID misi v0.2; `goal` objek atau array. Dipanggil lewat `POST /api/v1/plan` | B |
| 7 | Detektor `POST /detect` | `{frame_id, image_b64, camera_pose}` | sama, dengan dua penegasan: `camera_pose` boleh `null`; `bbox` dalam **piksel** gambar 640×360. Gateway menerjemahkan ke format simulator | C |
| 8 | Ground truth cacat | `{id, type, pos, normal, size}` | `{id, kind: "retak"\|"karat", face, x, y, z, nx, nz, size}` di `config.mission.defects` | C |
| 9 | Format galat | `{"error": {"code","message"}}` | tidak berubah | |

## Penambahan v0.2.1 (planner dan `/command`)

Semua field baru opsional: planner dan klien v0.2 tetap berfungsi tanpa perubahan.

| Arah | Field | Isi |
|---|---|---|
| Planner → gateway | `script` | skrip DSL untuk editor simulator |
| | `scripts` | rute yang sama dibagi per bagian, masing-masing maksimal 60 pernyataan |
| | `warnings` | daftar pesan teks |
| | `meta` | `{planner: "classical"\|"rl", model_version, seed}` |
| Klien → gateway | `params.run_id` atau `params.variant` | gateway mengisi `world` (bila kosong) dari dunia run atau varian itu |
| Gateway → planner | `params.limits` | selalu diisi gateway, nilai dari klien ditimpa: `near_alt` 3 m, `max_speed` 8 m/s, `spray_env` {`alt_min` 3, `alt_max` 8, `speed_max` 4}, `swath_width` {`factor` 0,8, `min` 2, `max` 7} m, `max_statements` 60, `bounds` {`minX`,`maxX`,`minZ`,`maxZ`} dari peta (`null` bila run atau varian tidak disebut) |
| Klien → gateway → planner | `params.wind` (opsional, R10) | `{speed, dir}` angin run; bila tidak dikirim, gateway mengisinya dari peristiwa `wind` run `run_id` |
| Klien → gateway → planner | `params.progress` (opsional, R10, M3) | `{part_done, elapsed_s, battery, dose_grid: {cell, origin, cols, rows, values}}`: dosis yang sudah jatuh; diteruskan apa adanya, jawaban `meta.method = "patch"` |
| Simulator → gateway | `context.variant` pada `/command` | varian dunia yang sedang dimainkan |
| | `context.run_id` pada `/command` | run resmi yang sedang berjalan |
| Gateway → layanan AI | `context.world` pada `/command` | `{mission_id, variant, seed, limits, config}` dari run atau dunia tersimpan (juga dunia custom tanpa berkas); tidak dikirim di freeroam. Layanan AI memakainya lebih dulu sebelum membaca berkas dunia |
| Gateway → simulator | `warnings` pada `/plan` | gateway menambahkan peringatan bila `script`/`scripts` dari planner tidak lolos pemeriksaan DSL (aturan `src/dsl.js`) |
| Simulator (DSL) | `speed(v)` | perintah baru: batas kecepatan mendatar `goto`/`move` berikutnya, 0,5 sampai 8 m/s, kembali ke penuh di awal skrip. Planner M3 cukup menulis `speed(4)` sebelum menyemprot agar tetap di rentang semprot |
| Semua | `backend/contracts/sim-params.json` | angka simulator dalam satu berkas: kecepatan, tinggi ambil/antar, rentang dan lebar semprot, model semprot, baterai bawaan, batas DSL. `params.limits` diambil dari sini; tes JS dan Python memastikan angkanya sama dengan simulator |

Galat planner: penolakan 4xx dengan bentuk `{"error": {"code","message"}}` (misalnya `unsupported_scenario`) diteruskan apa adanya beserta kode HTTP-nya. Planner yang gagal (5xx) menjadi 502 `planner_error`; planner yang tidak terjangkau tetap 503 `planner_down`.

Galat layanan AI diperlakukan sama: 4xx diteruskan, 5xx menjadi 502 `ai_error`, tidak terjangkau atau 503 menjadi 503 `ai_down`, dan jalur yang belum ada di layanan AI (404/405/501, misalnya `/decide`) menjadi 501 `ai_not_supported`. Galat tak terduga di gateway menjadi 500 `internal_error` dengan format galat yang sama.

## Tambahan baru (v0.2)

- Peristiwa misi lewat `POST /api/v1/runs/{run_id}/events`, termasuk `wind` (angin run itu).
- Layanan C juga boleh menyediakan `POST /command` dan `POST /decide` (opsional) serta wajib `GET /health` agar gateway menampilkan `ai: "ok"`.
- Dunia disimpan per pasangan misi dan varian dengan `limits` (batas peta).

## Pertanyaan terbuka untuk B dan C

1. Setuju ID misi v0.2 menggantikan tiga ID skenario?
2. C: apakah `bbox` piksel dan ukuran 640×360 cocok dengan model deteksi?
3. C: apakah `type/pos/normal` pada data cacat masih dibutuhkan? Gateway bisa menurunkannya dari `kind/x,y,z/nx,nz`.
4. B: apakah planner butuh `goal` dengan bentuk tertentu per misi?

## Penambahan v0.2.2 (aksi waypoint)

`action` waypoint boleh juga `pickup`, `land`, dan `takeoff`, selain `fly`, `spray`, `drop`, `capture`, `hover`. Sebelumnya planner mengirim aksi itu sebagai `hover` dengan `params.op`. Selama satu versi, planner sebaiknya tetap mengirim `params.op` yang sama supaya konsumen lama (adaptor C) tidak rusak. Gateway tetap menolak nilai di luar daftar ini (`502 planner_bad_response`); jangan kirim nilai baru ke gateway yang masih v0.2.1.

## Penambahan v0.2.3 (beban dan baterai lemah memotong laju)

Disahkan 2026-12-14 oleh A, B, dan C. Tidak ada field API yang berubah; yang berubah adalah aturan terbang simulator, dengan angkanya di `sim-params.json` bagian `load` dan penjelasan `_doc.load_model`.

| Butir | Isi | Yang terdampak |
|---|---|---|
| Beban | paket yang dibawa (M4) + air di tangki (M3; tangki penuh `water_kg_full` = 2 kg) | B |
| Batas laju | `max_speed` x faktor kerusakan x (1 - `speed_loss` x min(1, beban / `max_load_kg`)) x faktor baterai; kecepatan naik memakai `climb_loss` | B |
| Faktor baterai | 1 bila baterai >= `sag_from_pct` (30 %), lalu turun lurus ke `sag_min` (0,7) saat 0 % | B |
| Baterai | air tangki ikut dihitung `drain_kg` | B |
| `speed(v)` | tetap berarti v m/s selama v di bawah batas laju | B, C |
| Batas kaki M4 | tidak berubah (dengan paket 1,5 kg batas laju 6,3 m/s, di atas 5 m/s yang diasumsikan) | B |

Planner B dan adaptor C menaikkan `CONTRACT_VERSION` ke `0.2.3` setelah lingkungan RL dan model biaya rute memakai aturan ini (`planning/tests/test_rl.py::test_parity_tool_runs_one_case`).
