# API Gateway DroneLab3D (contract v0.2.2)

Alamat lokal: `http://localhost:8000`. Dokumentasi interaktif (Swagger) selalu mutakhir di `http://localhost:8000/docs`. Skema JSON ada di `backend/contracts/schemas/`.

## Aturan umum

- Satuan: meter, derajat, `t_ms` (milidetik sejak misi mulai). Sumbu Three.js (Y ke atas), titik H di (0, 0, 0).
- Jawaban berbentuk objek memuat `api_version: "1"`. Daftar (misi, dunia, run, leaderboard) berupa array.
- Galat selalu `{"error": {"code": "STRING", "message": "..."}}`.
- CORS dan WebSocket hanya menerima asal di `ALLOWED_ORIGINS`. Alat tanpa header `Origin` diterima.
- Tidak ada autentikasi. Jalankan hanya di komputer atau jaringan yang Anda percaya.

## Batas

| Batas | Nilai | Bila dilewati |
|---|---|---|
| Ukuran body | 1 MB (2 MB untuk `/detect`) | 413 `payload_too_large` |
| Peristiwa per run | 20.000 | 413 `run_too_large` |
| Bingkai telemetri per run | 200.000 (sekitar 2,8 jam pada 20 Hz) | bingkai berikutnya diabaikan |
| Ukuran satu bingkai telemetri | 16 KB | bingkai diabaikan |
| `t_ms` | 0 sampai 100.000.000 (sekitar 28 jam) | 400 |
| Koordinat dan kecepatan | ±1.000.000 | 400 di WebSocket dan `finish`; peristiwa disimpan tetapi tidak dinilai |
| Angka | `true`/`false` bukan angka | 400 |
| Korban, panel, cacat, zona per dunia | 200 (landmark dan bidikan 50) | 400 |
| `id` objek di `visible` | angka atau teks | objek itu diabaikan |

| Kode galat | HTTP | Arti |
|---|---|---|
| `bad_json` | 400 | body bukan JSON |
| `invalid_request` | 400 | isi tidak sesuai skema |
| `invalid_world` | 400 | config dunia tidak bisa dipakai scorer |
| `read_only` | 403 | dunia atau misi bawaan |
| `not_found`, `method_not_allowed` | 404, 405 | jalur atau metode salah |
| `unknown_run`, `unknown_mission`, `unknown_world` | 404 | data tidak ada |
| `no_report` | 404 | laporan hanya untuk misi inspeksi |
| `conflict` | 409 | id sudah dipakai |
| `payload_too_large` | 413 | body lebih dari 1 MB (2 MB untuk `/detect`) |
| `run_too_large` | 413 | run sudah punya 20.000 peristiwa |
| `run_finished`, `run_not_finished` | 409 | status run tidak cocok |
| `ai_bad_response`, `planner_bad_response` | 502 | jawaban layanan tidak sesuai kontrak |
| `planner_error`, `ai_error` | 502 | planner atau layanan AI gagal (5xx) |
| `ai_not_supported` | 501 | layanan AI belum menyediakan jalur itu (misalnya `/decide`) |
| kode dari layanan AI | 4xx dari layanan AI | penolakan layanan AI diteruskan apa adanya |
| kode dari planner, misalnya `unsupported_scenario` | 4xx dari planner | penolakan planner diteruskan apa adanya |
| `ai_down`, `planner_down` | 503 | layanan tidak aktif atau terlalu lama |
| `internal_error` | 500 | galat tak terduga di gateway; jawaban tetap JSON berformat galat |

## Kesehatan

`GET /health` → `{"status": "ok", "api_version": "1", "ai": "ok" | "down"}`. `ai` adalah keadaan layanan detektor (cek maksimal 0,5 detik).

## Misi

| Jalur | Isi |
|---|---|
| `GET /api/v1/missions` | `[{"id", "title", "variants", "par_time_s"}]` |
| `GET /api/v1/missions/{mission_id}` | definisi lengkap: `scorer`, `weights`, `gugur`, `builtin` |
| `POST /api/v1/missions` | buat misi (201). `scorer`: `sar`, `photo`, `agri`, `delivery`, `inspection`; `weights` memuat semua bobot scorer itu |
| `PUT /api/v1/missions/{mission_id}` | ubah judul, deskripsi, waktu acuan, varian, bobot, `gugur`. Berlaku untuk run berikutnya |
| `DELETE /api/v1/missions/{mission_id}` | hapus misi buatan sendiri beserta dunianya |

Misi bawaan: `m1_sar`, `m2_foto`, `m3_agri`, `m4_delivery`, `m5_inspeksi`. Misi bawaan yang sudah diubah tidak ditimpa saat gateway dinyalakan ulang.

## Dunia

Satu dunia = pasangan `mission_id` + `variant`; id-nya `<mission_id>__<variant>`. 16 dunia bawaan diekspor dari simulator (`node scripts/export_worlds.mjs`) dan hanya-baca.

| Jalur | Isi |
|---|---|
| `GET /api/v1/worlds?mission_id=` | daftar dunia |
| `GET /api/v1/worlds/{world_id}` | satu dunia: `seed`, `limits`, `config`, `builtin` |
| `POST /api/v1/worlds` | `{"mission_id", "variant", "seed", "limits": {"minX","maxX","minZ","maxZ"}, "config"}` (201) |
| `PUT /api/v1/worlds/{world_id}` | ubah `seed`, `limits`, `config` |
| `DELETE /api/v1/worlds/{world_id}` | hapus |

`config.mission` per scorer (lihat `backend/app/models/world.py`):

| Scorer | Kunci wajib |
|---|---|
| `sar` | `area{min,max}`, `victims[{id,x,z}]` |
| `photo` | `landmarks[{id,x,y,z}]`, `sun{az}`, `shots[{id,type,subject}]` (video: `minDur`, `maxDur`) |
| `agri` | `field{min,max,cell}`, `noSpray[]`, `dose{lo,hi,flow,capacity}` |
| `delivery` | `pickup{x,z,r}`, `drop{x,z,r}`, `noFly[]` |
| `inspection` | `structure{x,z,w,d,y0,y1}`, `panels[{id,x,y,z,nx,nz}]`, `defects[{id,x,y,z,size}]`, `safe{min,max}` |

## Run

### `POST /api/v1/runs`

```json
{"mission_id": "m4_delivery", "variant": "kota", "player": "nama"}
```

→ `{"api_version": "1", "run_id": "r_1", "seed": 42, "config": {...}}`. Varian yang tidak dikenal diganti varian pertama.

### `POST /api/v1/runs/{id}/events`

```json
{"t_ms": 12345, "type": "photo", "pose": {"pos": [0, 5, 0], "yaw": 0, "pitch": -10, "roll": 0},
 "visible": [{"label": "landmark", "id": "hotel", "dist": 20, "area": 0.2, "box": [0.3, 0.3, 0.4, 0.4]}],
 "speed": 0.1, "yaw_rate": 0}
```

→ `{"api_version": "1", "ok": true}`

| `type` | Field tambahan |
|---|---|
| `takeoff`, `pickup`, `drop`, `collision`, `record_start`, `record_stop` | `pose` |
| `refill` | `pose`, `added` (liter yang masuk selama jeda di H), `duration_s`; tanpa `added` (log lama) tangki dianggap penuh |
| `battery_swap` | `pose`, `level_before` (% saat mendarat), `duration_s` (M3, baterai diganti di H) |
| `photo` | `pose`, `visible`, `speed`, `yaw_rate` |
| `mark` | `pose`, `visible` |
| `spray` | `pose`, `on` |
| `zone_enter`, `zone_exit` | `pose`, `kind` (`nofly`, `fire`, `checkpoint`) |
| `detection` (v0.3, M5) | `photo_t_ms` (foto yang dideteksi), `pose` (pose foto itu), `objects`: `[{label: "defect", score, box, kind, kind_score, world_pos}]` dari `/detect`; `world_pos` dari layanan C, atau perkiraan simulator (sinar kamera lewat pusat kotak ke kotak struktur). Tidak dinilai |
| `wind` | `wind{speed, dir, gust}`; angin run itu, dipakai skor M3 |

Entri yang tidak punya field wajib bagi scorer diabaikan saat penilaian.

**Jeda di H (M3, R10).** Mendarat di H menahan drone selama max(jeda isi air, jeda ganti baterai). Isi air: 5 s memasang selang, lalu pompa; tangki kosong penuh dalam 15 s, lepas landas lebih cepat menyimpan air yang sudah masuk. Ganti baterai: hanya bila baterai < 60 % saat mendarat, 25 s, semua-atau-tidak, sesudahnya 100 %. Perintah `takeoff()` di skrip menunggu jeda selesai. Angka-angkanya ada di `pad_service` di [`sim-params.json`](../backend/contracts/sim-params.json). Karena jeda ikut menghabiskan waktu, batas waktu run M3 adalah `limit_s` 1200 s (misi lain: 2 × `par_time_s`); efisiensi M3 penuh sampai 360 s, nol di 660 s, dan tiap `battery_swap` memotong 0,25 dari faktor baterai (`m3_score`).

### `WS /ws/v1/runs/{id}`

Klien mengirim 10 bingkai per detik (laju lain juga diterima):

```json
{"t_ms": 1200, "pos": [0, 5, 0], "vel": [1, 0, 0], "yaw": 90, "roll": 0, "pitch": 0,
 "gimbal": -10, "battery": 82, "payload_kg": 0, "spraying": false, "collision": false}
```

Wajib: `t_ms`, `pos`, `vel`, `yaw`. Bingkai rusak diabaikan. Server membalas:

- `{"type": "hint", "text": "Baterai rendah"}` sekali, saat baterai ≤ 20.
- `{"type": "ack", "t_ms": 1200}` untuk tiap bingkai, hanya bila dibuka dengan `?ack=1` (uji latensi).

Koneksi ditutup dengan kode 1008 bila run tidak ada atau asal ditolak.

### `POST /api/v1/runs/{id}/finish`

```json
{"t_ms": 91000, "battery": 41, "reason": "completed"}
```

`reason`: `completed`, `timeout`, `battery`, `crashed`, `drowned`, `out_of_area`. Server mengubah `completed` menjadi `timeout` (waktu > 2× acuan + 1 s) atau `out_of_area` (keluar batas peta lebih dari 1 m).

→ `{"api_version": "1", "score": 78, "grade": "silver", "breakdown": [{"name", "points", "max", "note"}], ...}` ditambah rincian misi (`details` M2, `report` M5, dan lainnya). Panggilan berikutnya mengembalikan hasil yang sama.

### Hasil, log, replay

| Jalur | Isi |
|---|---|
| `GET /api/v1/runs?limit=50` | run terbaru dengan status dan skor |
| `GET /api/v1/runs/{id}` | `state`, `reason`, `transitions`, `result`, `config`, `limits` |
| `GET /api/v1/runs/{id}/telemetry` | `{"log": [...]}`, urut `t_ms` (peristiwa sebelum sampel) |
| `GET /api/v1/runs/{id}/report` | laporan inspeksi M5: `defects` (v0.3: juga `ai_kind`, `ai_kind_score`), `coverage`, `panels`, `wrong_marks`, `ai_kinds` (v0.3: `{right, total}`, jenis menurut AI yang benar dari cacat yang diklasifikasikan) |
| `POST /api/v1/runs/{id}/replay` | hitung ulang dari log: `{"identical": true, "result": {...}}` |
| `GET /api/v1/leaderboard?mission_id=&variant=&limit=10` | `[{"rank", "player", "score"}]`, hanya run selesai |

Status mesin misi: `siap → lepas_landas → menjalankan → kembali → mendarat`, atau `gagal`.

## Penerusan ke layanan B dan C

| Jalur | Diteruskan ke | Isi |
|---|---|---|
| `POST /api/v1/plan` | planner `POST /plan` | lihat di bawah |
| `POST /api/v1/detect` | detektor `POST /detect` | lihat di bawah |
| `POST /api/v1/command` | layanan AI `POST /command` | `{"text", "context": {"pose", "battery", "mission_id", "variant", "run_id", "world"}}`, batas 20 s (`LLM_TIMEOUT_S`); lihat di bawah |
| `POST /api/v1/decide` | layanan AI `POST /decide` | `{"obs": []}`; 501 `ai_not_supported` selama layanan AI belum menyediakannya |

### Perintah bahasa alami (v0.2.1)

Simulator mengirim `context.run_id` saat misi resmi berjalan, dan `context.variant` di luar freeroam. Gateway melengkapi `context.world` (`{"mission_id", "variant", "seed", "limits", "config"}`) sebelum meneruskan ke layanan AI:

- dengan `run_id`: dunia run itu (404 `unknown_run` bila run tidak ada);
- dengan `mission_id` dan `variant`: dunia tersimpan, termasuk dunia buatan sendiri lewat `POST /api/v1/worlds` yang tidak punya berkas di `backend/worlds/`;
- `world` kiriman klien tidak ditimpa; freeroam atau varian tak dikenal dikirim tanpa `world`.

Layanan AI sebaiknya memakai `context.world` bila ada, dan baru membaca berkas dunia bila tidak ada. Galat: layanan AI mati atau terlalu lama → 503 `ai_down`; gagal (5xx) → 502 `ai_error`; penolakan 4xx diteruskan apa adanya.

### Perencanaan jalur (v0.2.1)

Ke gateway: `{"scenario": "<id misi>", "world": {...}, "goal": {...}, "params": {...}}`. Sertakan `params.run_id` (run yang sedang berjalan) atau `params.variant`, maka gateway mengisi `world` yang kosong dengan konfigurasi dunia itu. Run atau varian yang tidak dikenal ditolak 404 (`unknown_run`, `unknown_world`) sebelum planner dipanggil.

Gateway selalu menambahkan `params.limits` dan menimpa nilai dari klien:

```json
{"near_alt": 3, "max_speed": 8,
 "spray_env": {"alt_min": 3, "alt_max": 8, "speed_max": 4},
 "swath_width": {"factor": 0.8, "min": 2, "max": 7},
 "max_statements": 60,
 "inspect": {"panel_range": 12, "mark_range": 10, "near_band": 15,
             "sharp_speed": 0.5, "sharp_speed_span": 2.5, "sharp_yaw_rate": 10, "sharp_yaw_span": 50,
             "safe_min": null, "safe_max": null},
 "bounds": {"minX": -341, "maxX": 55, "minZ": -322, "maxZ": 74}}
```

`inspect` (v0.3) berisi angka penilai M5 (`src/scoring.js` `INSPECT`). `safe_min`/`safe_max` diambil dari `config.mission.safe` dunia yang dikirim; nilainya `null` bila dunia itu tidak punya pita aman (contoh di atas adalah dunia M4).

**M5 (v0.3).** Untuk `scenario: "m5_inspeksi"`, gateway menghapus `mission.defects` dari `world` sebelum meneruskannya ke planner, juga bila `world` dikirim oleh klien. Planner hanya mendapat `structure`, `panels`, `safe`, dan isi dunia lainnya. Run yang tersimpan tetap memuat letak cacat untuk penilaian.

`bounds` berasal dari peta dunia (contoh di atas: `m4_delivery` varian `kota`) dan `null` bila run atau varian tidak disebut. Lebar semprot = `clamp(tinggi × factor, min, max)` meter.

Angka `params.limits` (selain `bounds`) dibaca dari [`backend/contracts/sim-params.json`](../backend/contracts/sim-params.json), berkas yang juga memuat model semprot dan baterai bawaan. Skrip DSL dari planner boleh memakai `speed(v)` (0,5 sampai 8 m/s) untuk membatasi kecepatan `goto` dan `move` berikutnya, misalnya `speed(4)` sebelum `spray("on")` di M3. Simulator memuat `script` (atau `scripts` per bagian) ke editor lewat tombol "Rencanakan jalur"; batas tunggu klien 15 s, di atas `PLANNER_TIMEOUT_S` gateway (10 s).

**Angin dan replan (R10, opsional).** Simulator mengirim `params.wind = {speed, dir}`: angin run ini (m/s; `dir` = arah angin bertiup dalam derajat, konvensi yaw seperti `wind` di config dan peristiwa `wind`). Bila klien tidak mengirimnya tetapi menyebut `run_id`, gateway mengisinya dari peristiwa `wind` terakhir run itu. Varian tanpa run tidak punya angin, jadi tidak diisi.

Di M3, tombol "Tambal" di editor meminta `/plan` lagi dengan `params.progress`, yaitu dosis yang sudah jatuh di lahan. Planner lalu hanya menyusun lajur tambalan untuk sel yang masih kurang dosis, dengan `meta.method = "patch"`; bila tidak ada yang perlu ditambal, `scripts` kosong dan alasannya ada di `warnings`. Tombol ini butuh run resmi (`run_id`).

```json
"progress": {"part_done": 2, "elapsed_s": 410.5, "battery": 35,
             "dose_grid": {"cell": 2, "origin": [52, -112], "cols": 30, "rows": 14,
                           "values": [0.0, 1.6, ...]}}
```

`values` adalah liter per sel dengan tata letak `src/agri.js` (indeks `i * rows + j`, `cols` sel di sumbu x, `rows` di sumbu z), dibulatkan ke 0,001 L; `origin` adalah sudut `min` lahan dan `cell` ukuran sel. `part_done` = jumlah bagian rencana yang sudah dijalankan di run ini, `elapsed_s` = waktu run, `battery` = sisa baterai (%). Gateway meneruskan `progress` apa adanya; grid yang tidak sama dengan lahan run ditolak planner dengan 400 `bad_request`.

**Replan M4 dan M5 (v0.3).** Bentuk `progress`-nya ada di [`contract-v0.3.md`](../backend/contracts/contract-v0.3.md) bagian 2 dan 3: posisi drone sekarang, paket yang dibawa dan sudah diantar (M4), panel yang sudah terfoto dan hasil YOLO (M5). Gateway meneruskannya apa adanya; jawaban planner memakai `meta.method = "replan"`. Di simulator, tombol "Rencanakan ulang" di editor (tempat tombol "Tambal" M3) mengirimnya; tombol ini butuh run resmi. `detections` M5 adalah peristiwa `detection` run itu, digabung per posisi (< 1,5 m), dan `marked` benar bila ada `mark()` dalam 3 s sesudah fotonya dari tempat yang sama. Letak cacat sebenarnya tidak pernah dikirim.

Dari planner: `{"waypoints": [{"id","x","y","z","speed","action","params"}], "stats": {"length_m","est_time_s","est_energy","coverage_pct","compute_ms"}}`, ditambah field opsional `script`, `scripts` (bagian berisi maksimal 60 pernyataan), `warnings`, dan `meta` (`planner`, `model_version`, `seed`). Field opsional yang tidak dikirim planner juga tidak muncul di jawaban gateway. `action` ∈ `fly`, `spray`, `drop`, `capture`, `hover`, `pickup`, `land`, `takeoff` (tiga terakhir sejak v0.2.2; sebelumnya `hover` + `params.op`).

Gateway memeriksa `script` dan setiap bagian `scripts` dengan aturan yang sama seperti `src/dsl.js` (port Python di `backend/app/dsl.py`, batas `goto` = batas peta). Skrip yang tidak lolos tetap diteruskan, tetapi gateway menambahkan peringatan di `warnings`, misalnya `Gateway: skrip bagian 2 tidak lolos pemeriksaan DSL, baris 3: ...`.

Galat: penolakan planner (4xx dengan `{"error": {"code","message"}}`, misalnya 422 `unsupported_scenario`) diteruskan apa adanya. Planner gagal (5xx) → 502 `planner_error`; jawaban tidak sesuai kontrak → 502 `planner_bad_response`; tidak terjangkau → 503 `planner_down`.

### Deteksi

Deteksi dari simulator: `{"image": "<jpeg base64 640x360>", "mode": "normal" | "thermal", "camera_pose": {"pos", "quat", "fov"} (opsional)}`. `quat` = orientasi dunia kamera `[x, y, z, w]` (Three.js, arah pandang = −z), `fov` = FOV vertikal dalam derajat setelah zoom.
Simulator mengirim satu gambar kamera drone setiap kali foto berhasil diambil (tombol F, `photo()` di skrip), bila server AI terhubung dan permintaan sebelumnya sudah dijawab. Kotak hasilnya tampil 3 s di popup kamera (atau layar penuh di mode kamera depan), dan satu baris masuk ke log editor. Hasil detektor tidak dinilai: skor tetap dari daftar `visible`, dan `detect("label")` di skrip tetap dihitung lokal. Di M5 (v0.3) jawaban untuk sebuah foto dicatat sebagai peristiwa `detection`, dipakai untuk replan dan untuk jenis cacat menurut AI di laporan dan layar akhir. Kotak AI dicocokkan dengan cacat di foto yang sama bila IoU >= 0,1.
Ke detektor: `{"frame_id", "image_b64", "camera_pose"}`; `camera_pose` bisa `null`, dan `mode` tidak diteruskan.
Dari detektor: `{"frame_id", "detections": [{"cls", "conf", "bbox": [x1,y1,x2,y2] piksel, "world_pos", "kind", "kind_conf"}]}`. `kind` (`"retak"` | `"karat"` | `null`) dan `kind_conf` (0..1) adalah tambahan opsional v0.3: jenis cacat dari tahap kedua layanan C untuk deteksi `defect`. Nilai di luar itu membuat jawaban ditolak (502 `ai_bad_response`).
Ke simulator: `{"objects": [{"label", "score", "box": [x,y,w,h] 0..1, "world_pos", "kind", "kind_score"}], "latency_ms", "model"}`. `kind` dan `kind_score` bernilai `null` bila detektor tidak mengirimnya.
