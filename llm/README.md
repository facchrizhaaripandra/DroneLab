# Layanan AI Peran C (`llm/`)

Layanan AI simulator DroneLab di port **8002**, dengan dua bagian:

- **Penerjemah bahasa alami** (`/command`): instruksi bahasa Indonesia → intent (LLM lewat Ollama) →
  validasi → skrip misi untuk editor simulator.
- **Persepsi** (`/detect`): deteksi 9 kelas simulator pada gambar kamera drone, dengan YOLOv8n yang dilatih
  pada Dataset beku v3 (`models/dronelab_v3.onnx`, lihat [Persepsi](#persepsi)).

Simulator tidak memanggil layanan ini langsung:

```text
simulator (Vite, 5173) -> gateway Peran A (8000) -> layanan AI Peran C (8002) -> Ollama (11434)
                                                  -> planner Peran B (8001), untuk rute M3 dan M4
```

LLM tidak menghitung koordinat. Koordinat dibuat oleh aturan C (inspeksi fasad M5, `route_planner.py` untuk
pola foto lain) atau planner Peran B (M3 dan M4).

## Menjalankan

Butuh Python 3.11, Node.js, dan [Ollama](https://ollama.com) dengan modelnya: `ollama pull qwen2.5:3b`.

**Semua layanan sekaligus** (gateway, planner, AI, simulator), dari folder repo:

```powershell
npm run dev:all -- --setup   # sekali: lingkungan Python (.venv) dan paket semua layanan
npm run dev:all
```

**Windows, dobel-klik** (tanpa planner Peran B, jadi M3 dan M4 memakai rute cadangan C):

1. `siapkan.bat` sekali: venv AI (`llm\venv`), venv gateway (`backend\.venv`), `npm ci`.
2. `jalankan_semua.bat`: AI, gateway, dan simulator terbuka; browser membuka `http://localhost:5173/`.
3. Setelah mengubah kode AI: `restart_ai.bat`, atau `jalankan_ai.bat` bila AI belum menyala.

Port AI diambil dari variabel `AI_PORT` (bawaan 8002) di ketiga skrip itu.

**Manual**, dari folder `llm/`:

```powershell
py -3.11 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8002
```

`http://localhost:8002/docs` menampilkan API interaktif.

### Paket

| Berkas | Isi |
|---|---|
| `requirements.txt` | Lengkap: inti + `ultralytics`, `opencv-python-headless`, dan `onnxruntime` untuk `/detect` |
| `requirements-core.txt` | Inti saja (FastAPI, numpy, requests): `/command`, `/health`, tes, dan CI |

Bobot yang dipakai `/detect`, berurutan: `YOLO_MODEL_PATH` bila diisi, lalu `models/dronelab_v3.onnx`
(hasil latih, disimpan di repo, berjalan di CPU lewat onnxruntime), lalu `yolov8n.pt` (COCO, 80 kelas umum,
tidak mengenal kelas simulator; diunduh Ultralytics saat pertama dimuat). YOLO dimuat di latar belakang saat
start. Tanpa `ultralytics`, `opencv`, atau bobotnya, layanan tetap hidup: `/command` dan `/health` jalan,
`/detect` menjawab 501 `detector_unavailable`. `/health` menyebut berkas bobot dan kelasnya di `yolo`.

Bila `venv` berisi `opencv-python` dan `opencv-python-headless` sekaligus, keduanya bentrok pada `cv2`.
Cukup versi headless:

```powershell
python -m pip uninstall -y opencv-python
python -m pip install --force-reinstall --no-deps "opencv-python-headless>=4.9,<6"
```

### Versi yang teruji

Python 3.11.9, Ollama 0.40.21, model `qwen2.5:3b` (ID `357c53fb659c`, 1,9 GB), Windows 11.

## Variabel lingkungan

Semua opsional. Contoh di PowerShell: `$env:OLLAMA_URL="http://192.168.1.30:11434"`, lalu jalankan
layanan di jendela yang sama.

| Variabel | Bawaan | Fungsi |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Alamat Ollama (bisa di device lain). Pakai 127.0.0.1, bukan localhost, agar tidak tertunda ~2 detik di Windows |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Nama model Ollama |
| `OLLAMA_KEEP_ALIVE` | `30m` | Lama model tetap termuat di memori |
| `OLLAMA_TIMEOUT` | `120` | Batas tunggu respons Ollama (detik) |
| `DRONELAB_WORLDS` | `../backend/worlds` | Berkas dunia misi (dipakai bila gateway tidak mengirim `context.world`) |
| `DRONELAB_SCENES` | `../public/scenes` | Scene 3D (kotak tabrakan varian realistis) |
| `DRONELAB_VARIANT` | kosong | Varian bila tidak dikirim, mis. `gedung-acak`; kosong = varian pertama |
| `PLAN_URL` | `http://127.0.0.1:8000/api/v1/plan` | `/plan` Peran B lewat gateway |
| `PLAN_TIMEOUT_S` | `3` | Batas tunggu planner (detik); lewat dari itu dipakai rute cadangan C |
| `YOLO_MODEL_PATH` | `models/dronelab_v3.onnx`, bila tidak ada `yolov8n.pt` | Lokasi bobot YOLO (`.onnx` atau `.pt`) |
| `YOLO_PRELOAD` | `1` | `0` = YOLO baru dimuat saat `/detect` pertama, tidak dipanaskan saat start |
| `AI_PORT` | `8002` | Port layanan di skrip `.bat` |
| `ALLOWED_ORIGINS` | `*` | Origin frontend yang diizinkan, pisahkan dengan koma |
| `API_KEY` | kosong | Bila diisi, `/api/ai/*` wajib mengirim header `X-API-Key` |
| `LOG_DIR` | `%USERPROFILE%\.dronelab3d\logs` | Log perintah (`navigate.jsonl`). Di luar folder proyek agar penulisan log tidak me-refresh halaman |

## Jalur untuk gateway

| Jalur | Isi |
|---|---|
| `GET /health` | 200 bila Ollama dan model siap, 503 bila tidak (YOLO tidak wajib). Isi: `ollama`, `yolo` (`loaded`, `available`, `error`), `kind` (`loaded`, `model`: pengklasifikasi jenis cacat), `contract` (versi kontrak, `0.3.0`). HUD: "Server AI terhubung" / "AI offline" |
| `POST /command` | `{"text", "context": {"pose", "battery", "mission_id", "variant"?, "run_id"?, "world"?, "detections"?}}` → `{"script", "scripts"?, "source": "llm", "warnings", "route_source"?, "mode"?, "answer"?}`. Pertanyaan tentang cacat dijawab dengan `mode: "answer"`, lihat [Pertanyaan tentang cacat](#pertanyaan-tentang-cacat) |
| `POST /detect` | `{"frame_id", "image_b64", "camera_pose"}` → `{"frame_id", "detections": [{"cls", "conf", "bbox" [x1,y1,x2,y2] piksel, "world_pos", "kind"?, "kind_conf"?}], "model"}`. `model` = nama berkas bobot. Ambang keyakinan 0,4. `kind` (`"retak"`/`"karat"`) dan `kind_conf` hanya pada `defect`, lihat [Jenis cacat](#jenis-cacat-retakkarat). `camera_pose` = `{pos, quat [x,y,z,w], fov}` dari simulator; `world_pos` lihat [Persepsi](#persepsi) |
| `POST /decide` | Belum tersedia: 501 `not_supported` |

Galat ke gateway selalu `{"error": {"code", "message"}}`: `unknown_world` (422), `bad_request` (422),
`bad_image` (400), `llm_down` (503, Ollama mati: gateway menampilkan "AI offline"), `detector_unavailable`
dan `not_supported` (501). Kontrak lengkap: `backend/contracts/contract-v0.2.md` dan tambahan
`backend/contracts/contract-v0.3.md` (layanan ini mengikuti v0.3.0).

Di simulator, buka editor perintah (**Enter**) dan tulis kalimat di kolom bahasa natural. Kalimat sederhana
("naik 5 meter", "putar kanan") diterjemahkan parser lokal simulator; kalimat lain dikirim ke layanan ini.

### Cara kerja `/command`

- Daftar objek diambil dari `context.world` yang ditambahkan gateway, yaitu dunia yang sedang diterbangkan
  (petak M3 dan paket M4 diacak tiap run). Tanpa itu (mis. memanggil layanan langsung) dipakai
  `backend/worlds/<misi>__<varian>.json`; varian yang tidak dikirim diisi `DRONELAB_VARIANT` atau varian
  pertama, dengan peringatan. Varian yang tidak ada dijawab 422 `unknown_world`.
- Objek per misi: M5 struktur (menara/jembatan), M4 depo, klinik, zona terlarang, M3 petak sawah dan gubuk,
  M2 landmark, M1 area pencarian, titik aman, api. Varian `-acak` menambah gedung, rintangan, pohon.
- Posisi korban (M1) dan cacat (M5) adalah kunci jawaban penilaian, jadi tidak diberikan ke AI dan tidak
  ditulis ke log.
- M5, kalimat inspeksi ("inspeksi", "periksa", "kelilingi", "cek", "cacat", "retak", "fasad", ...):
  pola inspeksi fasad dari aturan C, tanpa LLM (jadi tetap jalan saat Ollama mati), `route_source` =
  `inspection`. Tiap baris panel, drone menyusuri sisi-sisi struktur 5 m dari dinding sambil menghadapnya,
  berhenti tiap ≤ 8 m untuk `photo()`, dan memanggil `mark()` hanya bila `detect("defect")` benar. Satu putaran
  ditulis sekali dalam `repeat` sehingga muat dalam 60 perintah. Posisi cacat tidak dipakai. Sisi yang
  lintasannya terhalang dilewati dengan peringatan; perpindahan antarsisi yang terhalang lewat atas.
  Ketinggian yang disebut pengguna tidak dipakai (drone terbang di baris panel), dengan peringatan.
  DSL tidak punya arah hadap mutlak dan `goto` lebih dari 3 m memutar drone tergantung luncurannya, jadi rute
  ini hanya memakai `rotate` kelipatan 90° (arah dilacak sejak lepas landas), `move` pada kerangka badan, dan
  `goto` ≤ 3 m untuk menambat posisi. Koreksi kelewatan `rotate` (0,75°) dan `move` (0,3 m) diukur di
  simulator headless.
- Pola foto lain (mis. "foto menara dari ketinggian 25 meter") dan misi lain: LLM → normalisasi → pengaman teks → validator → `route_planner.compile_route`.
  Waypoint lalu diubah ke bahasa skrip simulator: `takeoff`, `goto(x, z, alt)`, `rotate`, `look`, `photo`,
  `hover`, `land`, `return_home`. Orbit beberapa putaran ("2 kali", "dua putaran") memakai `repeat(n) { }`.
- Jalur diperiksa terhadap objek misi dan kotak tabrakan scene 3D (`public/scenes/<scene>/scene.json`, hanya
  untuk pemeriksaan, tidak masuk prompt LLM). Bila jalur menabrak dan pengguna tidak menyebut ketinggian,
  ketinggian dinaikkan otomatis.
- M3 (semprot/siram/pupuk) dan M4 (antar paket): AI menafsirkan instruksinya, lalu rute diminta ke planner
  Peran B (`POST /api/v1/plan` lewat gateway, dengan `params.run_id` atau `params.variant` dan dunia run itu).
  `scripts` dari planner dipakai apa adanya. Bila rute lebih dari satu bagian (maks. 60 perintah per bagian),
  jawaban berisi `script` = bagian 1 dan `scripts` = semua bagian. Bila planner hanya mengirim waypoint,
  waypoint diterjemahkan (aksi v0.2.2 `pickup`, `drop`, `land`, `takeoff`, dan `speed(v)`) lalu dipecah.
- Rute cadangan C, hanya bila planner tidak terjangkau atau menolak (peringatan "Rute cadangan C"):
  M4 mengambil dan mengantar ketiga paket run itu berurutan (memutari zona terlarang, turun ke 1,5 m di atas
  permukaan titik, termasuk helipad atap); M3 sapuan sederhana (nosel mati di atas gubuk).
- Bahasa skrip simulator tidak punya komentar. Penolakan dan klarifikasi dikirim sebagai `script` kosong
  plus `warnings`, sehingga muncul di log editor tanpa ada perintah yang dijalankan.

Batasan:

- Maksimal 60 perintah per skrip (batas editor). Sapuan inspeksi area luas memakai jarak lajur lebih lebar.
- Ketinggian `goto` adalah ketinggian mutlak. Di scene bertanah tidak rata, jarak ke tanah bisa berbeda.
- Inspeksi fasad M5 menganggap struktur berbentuk kotak (`mission.structure`) dengan panel di sisi N/S/E/W.
  Jembatan realistis: kedua ujung dek tertutup kepala jembatan dan pagar, jadi 2 dari 14 panel tidak
  terfoto. Di varian `-acak` simulator tidak menghalangi pandangan oleh dinding, sehingga cacat di sisi
  belakang ikut terdeteksi dan sebagian `mark()` dinilai salah.
- Perencana pola foto lain: segmen lurus; segmen yang terhalang dibelokkan dengan A* di bidang datar (kisi 2 m)
  atau lewat atas penghalang, tanpa kunjungan ulang. Tanpa jalan aman, rute ditolak dengan tinggi penghalangnya.
- Model 3B dapat salah menafsirkan instruksi kompleks. Semua keluaran tetap melewati validator.

## Pertanyaan tentang cacat

"Ada berapa karat di sisi utara?", "cacat apa saja yang belum ditandai?", "di mana saja retaknya?"
dijawab oleh `tanya_deteksi.py`, tanpa LLM dan tanpa skrip (`status: "ok"`, `script: ""`,
`mode: "answer"`, teksnya di `answer` dan di `warnings[0]`, yang sudah tampil di log editor simulator).

- Sumbernya hanya `context.detections`: hasil `/detect` run itu, digabung per posisi, dalam bentuk
  `progress.detections` kontrak v0.3 bagian 3 (`world_pos`, `kind`, `kind_conf`, `conf`, `marked`). Kunci
  jawaban `config.mission.defects` tidak pernah dibaca. Tanpa `context.detections`, jawabannya menyebut
  bahwa data deteksi belum dikirim. Field ini usulan C untuk A (simulator atau gateway yang mengisinya).
- Sisi dihitung dari `world_pos` terhadap struktur di `config.mission.structure`, dengan arah simulator:
  utara = −z, selatan = +z, timur = +x, barat = −x.
- Jenis dihitung bila `kind_conf` >= 0,5; di bawah 0,6 disebut "belum pasti".
- Kalimat dianggap pertanyaan bila menyebut cacat (cacat, retak, karat, kerusakan) dan memakai kata tanya
  (berapa, di mana, apa saja, sebutkan, ...) atau tanda tanya. Tak satu pun dari 105 kalimat di
  `dataset/` terbaca sebagai pertanyaan.

## Persepsi

`/detect` memakai YOLOv8n yang dilatih pada **Dataset beku v3** dari simulator (`?export=1`: 1147 gambar
640×360, seed rencana 7, sidik `ae8cff15`), untuk 9 kelas yang sama dengan `LABELS` di DSL: person, fire,
smoke, landmark, dropzone, defect, building, obstacle, target. Sejak v2 eksportir hanya memberi label objek
yang terlihat (dinding, sisi gedung yang membelakangi kamera, dan gedung umum varian acak ikut menghalangi)
dan kotak dropzone jatuh pada cincin penanda yang digambar. Sejak v3 tiap misi punya gedung di tiap split
(uji 2, validasi 4 per misi), 4 dari 8 foto M5 diarahkan ke cacat, dan 3 dari 8 foto M1 ke api dalam mode
panas.

- Pembagian per gedung dari eksportir (satu dunia = satu split): latih 102 gedung / 776 gambar, validasi
  32 / 248, uji 16 / 123. `persepsi.dataset.check_dataset` memastikan tidak ada gedung di dua split, urutan
  kelas sama, tiap gambar punya label, dan sidik rencana cocok dengan versinya.
- Pelatihan: 100 epoch dari `yolov8n.pt` (COCO), imgsz 640, batch 16, seed 0, `deterministic=True`,
  RTX 2050 (4 GB), 28 menit. Ekspor ONNX berbentuk tetap 1×3×384×640 (cocok untuk gambar 640×360), 12,7 MB,
  sekitar 25 ms per gambar di CPU.
- Hasil lengkap per kelas: `hasil_persepsi/v3.md`. Pada 16 gedung uji, ONNX: **mAP50 0,870, mAP50-95 0,568**
  (fire 0,98, dropzone 0,98, landmark 0,95, building 0,91, person 0,91, obstacle 0,86, **defect 0,78**,
  target 0,74, smoke 0,73). Validasi: mAP50 0,840, defect 0,776.
- Keterbatasan: di uji `dropzone` hanya 6 label, `person` 12, `fire` 14, dan `target` 19, jadi angka kelas
  itu masih kasar. Semua contoh `fire` berasal dari gambar mode panas (di mode normal api tertutup asap).
- Riwayat: v1 (`hasil_persepsi/v1.md`) mAP50 uji 0,541, `defect` dan `dropzone` tidak bermakna karena label
  objek yang tidak tampak; v2 (`v2.md`) mAP50 uji 0,836, tetapi split ujinya tanpa label `defect`. Split uji
  tiap versi berbeda, jadi angkanya tidak dibandingkan langsung. Bobot lama ada di commit `9cb3c48` (v1) dan
  `01e8bf4` (v2).
- `world_pos` = `[x, y, z]` meter pusat objek, dihitung dari kotak dan `camera_pose` (`persepsi/posisi.py`).
  `/detect` tidak tahu dunia mana yang diterbangkan, jadi dipakai anggapan tanah datar y = 0 dan objek berdiri
  tegak: sinar lewat tengah sisi bawah kotak dipotong dengan tanah, tinggi dari sisi atas kotak pada jarak yang
  sama. Untuk gedung, titiknya jatuh di kaki sisi yang menghadap kamera (uji di simulator: gedung di 62,1; −4,7
  terdeteksi di 60,0; −0,3, tinggi pusat 10,2 m dari 10,9 m). `null` untuk `defect` dan `smoke` (tidak menyentuh
  tanah), kotak yang sisi bawahnya terpotong tepi gambar, sinar yang tidak mengenai tanah, jarak di atas 500 m,
  dan `camera_pose` yang tidak ada. Di peta realistis (tanah tidak rata) hasilnya perkiraan.

### Jenis cacat (retak/karat)

Kontrak v0.3 bagian 4. YOLO tetap 9 kelas; tiap deteksi `defect` dipotong dengan margin 20 % lalu
diklasifikasikan oleh `persepsi/jenis.py` (numpy saja, bobot `models/jenis_v3.json`, 2 KB):

- Fitur: piksel gelap di sepanjang diagonal kotak (retak digambar sebagai batang tipis dari sudut ke sudut,
  karat sebagai bercak yang memenuhi kotak), kegelapan, bentuk, ukuran kotak, dan warna (karat `0xb5532a`).
  `/detect` tidak menerima mode kamera, jadi foto panas dikenali dari warna seluruh gambar; di foto panas
  fitur warna dimatikan karena seluruh dinding berwarna jingga.
- Model: regresi logistik L2 pada 218 cacat latih (field `sub` di manifest v3, split gedung v3). L2 dan
  temperature scaling dipilih di 90 cacat validasi; `kind_conf` = peluang jenis yang dipilih sesudah
  kalibrasi (0,5..1), jadi ambang 0,5 bermakna. Validasi: 96,7 % (foto panas 11/12), ECE 0,030.
- Uji (`hasil_persepsi/v3-jenis.md`, 16 gedung uji, dibuka sekali): kotak ground truth **40/40** (selang 95 %
  91–100 %), kotak YOLO 28/28 (12 cacat uji tidak ditemukan YOLO, jadi tidak mendapat jenis). Tambahan
  waktu sekitar 1,3 ms per cacat di CPU.
- Di simulator (M5 gedung acak, rencana jalur B): "jenis menurut AI benar 5 dari 5".
- Tanpa `models/jenis_v3.json`, `/detect` menjawab tanpa `kind`; bila klasifikasi satu kotak gagal,
  `kind` = `null`.

Melatih ulang dan menguji (venv layanan, ZIP v3 sudah diekstrak):

```powershell
python -m persepsi.latih_jenis latih --data D:\yolo\v3
python -m persepsi.latih_jenis uji --data D:\yolo\v3
```

Melatih ulang YOLO, dengan venv terpisah berisi PyTorch CUDA (sekitar 2,8 GB unduhan) dan `ultralytics`,
`onnx`, `onnxslim`, `onnxruntime`. Dari folder `llm/`, setelah ZIP diekstrak:

```powershell
python -m persepsi.latih --data D:\yolo\v3 --runs D:\yolo\runs              # latih, uji, ekspor ONNX
python -m persepsi.latih --data D:\yolo\v3 --runs D:\yolo\runs --tanpa-latih  # uji dan ekspor ulang saja
```

Nama keluaran mengikuti `dataset_version` di manifest: `models/dronelab_v3.onnx`, `hasil_persepsi/v3.json`
dan `v3.md`. Versi dataset baru perlu ditambahkan ke `FROZEN_HASHES` dan `CURRENT_VERSION` di
`persepsi/dataset.py`.

## Tes

Tanpa Ollama, YOLO, dan jaringan. Dari folder `llm/`, dengan `requirements-core.txt` ditambah
`pytest`, `httpx`, dan paket gateway (`..\backend\requirements.txt`, karena tes memakai pemeriksa DSL gateway):

```powershell
python -m pytest tests -q
```

## Evaluasi

Dataset di `dataset/`, masing-masing 48 instruksi:

| Berkas | Peran |
| --- | --- |
| `instruksi_uji_v2.json` | **Set uji akhir**, tiga misi simulator (M3 penyiraman, M4 pengiriman, M5 inspeksi), per misi 8 valid, 4 ambigu, 4 invalid. Templat: diisi tim dengan kalimat baru mengikuti `PANDUAN_DATASET_V2.md`, ditinjau dua anggota tim, lalu dijalankan sekali untuk angka Bab 4. |
| `instruksi_uji_pendahuluan.json` | Set pendahuluan tiga misi (4 Des). Sudah dipakai selama pengembangan, jadi **bukan** untuk angka akhir. |
| `instruksi_pengembangan.json` | Set pengembangan empat kasus lama (fasad, panel, jembatan, sawit), dievaluasi dengan `evaluasi.py`. **Bukan** untuk angka akhir. Daftarnya: `DAFTAR_PENGEMBANGAN.md`. |

Set uji v2 dijalankan lewat gateway, persis seperti simulator mengirim perintah. Sebelumnya, `npm run dev:all` dan Ollama harus menyala.

```powershell
python evaluasi_dronelab.py --cek        # periksa set v2 saja, tanpa layanan
python evaluasi_dronelab.py              # evaluasi set v2 (angka akhir)
python evaluasi_dronelab.py --ulang 3    # tiap instruksi 3 kali (uji konsistensi)
python evaluasi_dronelab.py --nilai-ulang hasil_evaluasi\<folder>   # nilai ulang tanpa layanan
python evaluasi_dronelab.py --dataset dataset\instruksi_uji_pendahuluan.json --paksa   # set pendahuluan
```

Pilihan lain: dobel-klik `jalankan_evaluasi.bat` (set v2) atau `jalankan_evaluasi_dronelab.bat` (set pendahuluan).

Cara kerjanya:
- Sebelum menjalankan, dataset diperiksa:
  - kuota;
  - kalimat ganda atau yang disalin dari set lama;
  - varian dunia;
  - label;
  - objek yang benar-benar ada di dunia itu.
- Satu panggilan pemanasan dikirim lebih dulu dan tidak dinilai. Panggilan pertama ikut menanggung waktu Ollama memuat model, sehingga bisa melewati batas 10 detik gateway.

Aturan penilaian ada di `penilaian.py` dan dites di `tests/test_penilaian.py`:

| Kategori | Lulus bila |
| --- | --- |
| Valid | status `ok`, skrip lolos pemeriksa DSL gateway (`backend/app/dsl.py`, dengan batas peta varian itu), dan semua field cocok |
| Ambigu | `needs_clarification` |
| Invalid | `rejected` |

Field yang dinilai:
- **Jalur LLM:** semua field (sasaran, pola, ketinggian, cara pulang, tempat mendarat, aksi).
- **Jalur aturan** (antar paket M4 dan inspeksi fasad M5, tanpa LLM): hanya aksi dan cara pulang, karena field lain ditentukan aturan.

Hasil tersimpan di `hasil_evaluasi/<tanggal-jam>-v2/`:

- `ringkasan.md`: tabel per misi untuk Bab 4, berisi:
  - kecocokan valid terhadap target 85%;
  - klarifikasi ambigu;
  - invalid ditolak dan diteruskan;
  - skrip valid;
  - median dan p95 latensi;
  - kecocokan per field per jalur;
  - daftar eksekusi yang tidak lulus.
- `hasil.csv`: satu baris per eksekusi (buka di Excel, pemisah titik koma).
- `detail.jsonl`: instruksi, label, dan jawaban gateway lengkap untuk tiap eksekusi.
- `konfigurasi.json`: untuk mengulang run, berisi:
  - model dan digest-nya, versi Ollama, opsi LLM (temperature 0);
  - commit kode, dan apakah ada perubahan yang belum di-commit;
  - status `/health` gateway dan AI;
  - mesin;
  - peninjau dataset.

Ada tiga run pada set pendahuluan:

| Run | Valid | Ambigu dijawab klarifikasi | Invalid diteruskan |
| --- | --- | --- | --- |
| `hasil_evaluasi/20261213-184933-uji_pendahuluan/` (sebelum perbaikan) | 75,0% | 0/12 | 5 dari 12 |
| `hasil_evaluasi/20261213-185955-uji_pendahuluan/` (sesudah perbaikan) | 87,5% | 10/12 | 0 |
| `hasil_evaluasi/20261214-025829-uji_pendahuluan/` (sesudah jalur memutar) | 95,8% | 10/12 | 0 |

Angka sesudah perbaikan (run 2 dan 3) optimistis, karena perbaikannya disusun dari kegagalan di set yang sama. Rinciannya ada di `CATATAN.md` tiap folder.

Set pengembangan empat kasus lama masih bisa dijalankan dengan `python evaluasi.py` (`--cek`, `--ulang 3`). Alat ini memanggil penerjemah langsung, tanpa gateway, dan menilai **LLM saja** dan **sistem**.

Uji cepat penerjemah tanpa server (cukup Ollama menyala): `python eval_navigator.py` mencetak LULUS/GAGAL
per instruksi dan menyimpan detail ke `eval_result.json`. Tambahkan instruksi di daftar `CASES`.

## API untuk halaman uji `index.html`

`index.html` adalah simulator uji Three.js mandiri: buka di browser, lalu **Koneksi backend → Cek koneksi**
(alamat bawaan `http://localhost:8002`). Jalur yang dipakainya:

- `GET /api/ai/health`: status YOLO dan Ollama.
- `POST /api/ai/navigate`: `{"command", "scene"?}` → intent dan rute. `scene` kosong = scene demo
  (`route_planner.default_scene`). `position` objek adalah titik tengah kotak (sama dengan `mesh.position`
  Three.js). Jawaban: 200 `ok` (intent dan `route.waypoints`), 200 `needs_clarification` (lihat `question`),
  422 `rejected` (lihat `reasons`), 503 Ollama tidak siap.
- `POST /api/ai/vision-base64` (`image_base64`, `confidence_threshold` 0–1) dan `POST /api/ai/vision-upload`
  (multipart `file`): label, confidence, posisi relatif (`left`, `center`, `right`), bounding box piksel.
  Maks. 10 MB; tanpa YOLO 503.

Pola inspeksi (`pattern`): `single_view` (satu foto), `orbit` (8 titik mengelilingi objek), `sweep` (menyapu
dari atas; ketinggian harus di atas puncak objek + 2 m). Rute yang menembus objek lain ditolak.

Jalur `vision-*` memakai bobot yang sama dengan `/detect` (lihat [Paket](#paket)).

## Menjalankan di device berbeda

Browser hanya berbicara ke layanan ini, dan layanan ini yang berbicara ke Ollama. Jangan buka port Ollama ke
browser, karena Ollama tidak punya autentikasi.

```text
[Device A: browser]  ->  [Device B: layanan AI :8002]  ->  [Ollama :11434 di B atau C]
```

1. Di device B, jalankan uvicorn dengan `--host 0.0.0.0` dan izinkan port 8002 di Windows Firewall:
   ```powershell
   New-NetFirewallRule -DisplayName "Dronelab AI 8002" -Direction Inbound -Protocol TCP -LocalPort 8002 -Action Allow
   ```
2. Cek IP device B dengan `ipconfig` (misalnya `192.168.1.20`).
3. Di device A, buka `index.html?api=http://192.168.1.20:8002`, atau isi alamat di menu **Koneksi backend**.
4. Bila Ollama di device lain (C): di C set `OLLAMA_HOST=0.0.0.0:11434`, restart Ollama, izinkan port 11434
   di firewall; di B isi `$env:OLLAMA_URL="http://<IP-C>:11434"`.
5. Batasi akses: `$env:API_KEY="isi-rahasia"` di B, lalu isi kunci yang sama di menu **Koneksi backend**.

Beda jaringan: pasang [Tailscale](https://tailscale.com) di semua device dengan akun yang sama, lalu pakai
IP `100.x.x.x` pada langkah di atas.

## Struktur berkas

| Berkas | Isi |
|---|---|
| `main.py` | Aplikasi FastAPI: jalur `/api/ai/*`, YOLO (dimuat saat dibutuhkan), log, CORS, API key |
| `dronelab_adapter.py` | Jalur untuk gateway: `/health`, `/command`, `/detect`, `/decide`; dunia → scene; skrip DSL; rute M3/M4 |
| `navigator.py` | Pemanggilan Ollama, skema `MissionIntent`, normalisasi, validator |
| `route_planner.py` | Model scene dan perencana rute inspeksi (garis lurus, cek tabrakan) |
| `index.html` | Halaman uji Three.js mandiri |
| `persepsi/` | Pemeriksaan Dataset beku (`dataset.py`) dan pelatihan YOLO + ekspor ONNX (`latih.py`) |
| `models/dronelab_v3.onnx` | Bobot YOLOv8n hasil latih pada Dataset beku v3, 9 kelas simulator |
| `hasil_persepsi/` | mAP per kelas (`v3.md`, riwayat `v1.md`, `v2.md`) dan catatan pelatihan lengkap (`.json`) |
| `tests/` | Tes tanpa Ollama dan YOLO |
| `evaluasi_dronelab.py`, `penilaian.py` | Evaluasi set uji v2 tiga misi lewat gateway, dan aturan penilaiannya |
| `evaluasi.py`, `eval_navigator.py` | Evaluasi set pengembangan empat kasus lama, dan uji cepat penerjemah |
| `dataset/` | Set pengembangan, set uji v2, set uji pendahuluan, scene 4 studi kasus, panduan dataset |
| `hasil_evaluasi/` | Hasil evaluasi per putaran |
| `siapkan.bat`, `jalankan_semua.bat`, `jalankan_ai.bat`, `restart_ai.bat` | Pasang dan jalankan (Windows) |
| `jalankan_evaluasi.bat`, `jalankan_evaluasi_pengembangan.bat`, `jalankan_evaluasi_dronelab.bat` | Jalankan evaluasi |
| `requirements.txt`, `requirements-core.txt` | Paket lengkap dan paket inti |
