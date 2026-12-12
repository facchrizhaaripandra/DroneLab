# Dronelab 3D AI backend (Peran C)

Folder `llm/` berisi layanan AI Peran C untuk simulator DroneLab: menerjemahkan instruksi bahasa
Indonesia menjadi skrip misi (`/command`) dan mendeteksi objek pada citra kamera (`/detect`).

## Menjalankan dari dalam repo DroneLab (cabang LLM-V.2)

Struktur: simulator dan gateway ada di folder induk (`..`), layanan AI di `llm/`. Data dunia
dibaca otomatis dari `../backend/worlds` dan kotak tabrakan dari `../public/scenes`.

1. Pasang Ollama, lalu `ollama pull qwen2.5:3b`.
2. Dobel-klik `llm\siapkan.bat` sekali (venv AI, venv gateway, `npm ci`). Butuh Python 3.11 dan Node.js.
3. Dobel-klik `llm\jalankan_semua.bat`: AI (8002), gateway (8000), dan simulator (5173) terbuka,
   browser membuka `http://localhost:5173/`.
4. Setelah mengubah kode AI, cukup `llm\restart_ai.bat`.

Bobot YOLO (`yolov8n.pt`) tidak disimpan di repo; Ultralytics mengunduhnya otomatis saat pertama dimuat.
YOLO dimuat di latar belakang saat start. Tanpa `ultralytics`, `opencv`, atau bobotnya, layanan tetap hidup:
`/command` dan `/health` jalan, `/detect` menjawab 501 `detector_unavailable`.

## Perubahan di LLM-V.2

- Orbit beberapa putaran: "kelilingi gedung 2 kali", "dua putaran", "3x" (maks. 10) memakai `repeat(n) { }`
  sehingga skrip tetap di bawah 60 perintah.
- Sebutan jenis objek seperti "gedung" atau "menara" diterjemahkan ke ID scene (`STRUKTUR`) bila hanya
  satu objek yang cocok; bila beberapa cocok, AI meminta klarifikasi. "Gedung mana?" untuk satu-satunya
  gedung tidak ditanyakan lagi. Frasa "2 kali" tidak lagi dibaca sebagai "gedung 2".
- Misi penyiraman/pemupukan (M3): instruksi semprot, siram, dan pupuk dikenali dan divalidasi (zona
  larangan semprot, lahan yang tidak ada, batas ketinggian). Rute diminta ke perencana jalur Peran B lewat
  gateway `POST /api/v1/plan`; bila perencana belum tersedia, dipakai rute cadangan C (lihat "Cara kerja `/command`").
- Pemeriksaan tabrakan memakai collider scene setinggi minimal 0,3 m, sama dengan simulator (atap tipis
  seperti gubuk ikut dihitung).
- `evaluasi_dronelab.py` + `dataset/instruksi_uji_pendahuluan.json`: uji pendahuluan 48 instruksi × 3
  lewat gateway. Hasil di `hasil_evaluasi/20261204-*-dronelab/` (sebelum dan sesudah dukungan semprot).

---

## Catatan umum (berlaku juga di luar repo)

Backend Python untuk navigasi berbasis instruksi bahasa alami (Ollama) dan
deteksi gambar (YOLO). Frontend uji ada di `index.html`.

Alur navigasi:

```
instruksi + daftar objek scene
  -> Ollama (LLM)            : menghasilkan MissionIntent (JSON sesuai skema)
  -> normalisasi             : koreksi aturan pasti (pulang ke HOME, langkah standar)
  -> validator (navigator.py): cek ID objek, aksi, ketinggian, batas jarak
  -> planner (planner.py)    : hitung waypoint, cek area, tabrakan, total jarak
  -> frontend                : pratinjau rute -> pengguna klik "Setujui & Terbang"
```

LLM tidak menghitung koordinat. Koordinat dibuat oleh `planner.py`.

## Struktur file

| File | Isi |
|---|---|
| `main.py` | Endpoint FastAPI (navigasi, vision YOLO, health), CORS, API key, log |
| `navigator.py` | Pemanggilan Ollama, skema `MissionIntent`, validator |
| `planner.py` | Model scene dan perencana rute tahap 1 (garis lurus, tanpa A*) |
| `index.html` | Simulator uji Three.js |
| `dronelab_adapter.py` | Layanan AI "Peran C" untuk simulator teman (`/health`, `/command`, `/detect`) |
| `siapkan.bat`, `jalankan_semua.bat`, `restart_ai.bat`, `jalankan_ai.bat` | Pasang dan jalankan AI, gateway, dan simulator dari dalam repo; jalankan ulang AI saja |
| `evaluasi_dronelab.py`, `jalankan_evaluasi_dronelab.bat` | Uji pendahuluan tiga studi kasus lewat gateway |
| `evaluasi.py` | Evaluasi akhir 48 instruksi berlabel (metrik Bab 3.6), hasil di `hasil_evaluasi/` |
| `dataset/` | `instruksi_pengembangan.json`, `instruksi_uji_v2.json`, `scenes/` (4 studi kasus), panduan dataset v2 |
| `eval_navigator.py` | Uji 10 instruksi contoh langsung ke Ollama, hasil di `eval_result.json` |
| `~/.dronelab3d/logs/navigate.jsonl` | Dibuat otomatis; satu baris per perintah navigasi (lokasi pasti terlihat di `/api/ai/health` → `log_dir`) |

## Menjalankan lokal

Gunakan Python 3.10 atau lebih baru:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Kunjungi `http://localhost:8000/docs` untuk mencoba API interaktif. Pertama kali
model default `yolov8n.pt` dijalankan, Ultralytics akan mengunduh bobot model
sehingga koneksi internet diperlukan.

Buka `index.html` di browser, lalu klik **Koneksi backend → Cek koneksi**.

### Perbaikan bentrok OpenCV

Jika `venv` berisi `opencv-python` dan `opencv-python-headless` sekaligus,
keduanya bisa bentrok pada modul `cv2`. Backend cukup memakai versi headless:

```powershell
.\venv\Scripts\Activate.ps1
python -m pip uninstall -y opencv-python
python -m pip install --force-reinstall --no-deps "opencv-python-headless>=4.9,<6"
python -c "import cv2; print(cv2.__version__)"
```

## Environment variable

Semua opsional. Contoh di PowerShell: `$env:OLLAMA_URL="http://192.168.1.30:11434"`
lalu jalankan uvicorn di jendela yang sama.

| Variabel | Default | Fungsi |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Alamat Ollama (bisa di device lain). Pakai 127.0.0.1, bukan localhost, agar tidak tertunda ~2 detik di Windows |
| `OLLAMA_KEEP_ALIVE` | `30m` | Lama model tetap termuat di memori |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Nama model Ollama |
| `OLLAMA_TIMEOUT` | `120` | Batas tunggu respons Ollama (detik) |
| `ALLOWED_ORIGINS` | `*` | Origin frontend yang diizinkan, pisahkan dengan koma |
| `API_KEY` | kosong | Jika diisi, request wajib mengirim header `X-API-Key` |
| `DRONELAB_WORLDS` | `dronelab\backend\worlds` | Folder data dunia simulator teman |
| `DRONELAB_SCENES` | `dronelab\public\scenes` | Folder scene 3D (kotak tabrakan varian realistis) |
| `DRONELAB_VARIANT` | kosong | Varian dunia bila simulator tidak mengirimnya, mis. `gedung-acak`; kosong = varian pertama |
| `LOG_DIR` | `%USERPROFILE%\.dronelab3d\logs` | Folder log navigasi. Sengaja di luar folder proyek agar penulisan log tidak me-refresh halaman (Live Server) |
| `YOLO_MODEL_PATH` | `yolov8n.pt` | Lokasi bobot YOLO |
| `YOLO_PRELOAD` | `1` | `0` = YOLO baru dimuat saat `/detect` pertama, tidak dipanaskan saat start |

## API navigasi

`POST /api/ai/navigate`

```json
{
  "command": "Terbang memutari GEDUNG_A setinggi 15 meter, foto tiap sisi, lalu pulang",
  "scene": {
    "scene_id": "demo",
    "revision": 1,
    "home": {"x": 25, "y": 0, "z": 25},
    "limits": {"xz_limit": 100, "alt_min": 5, "alt_max": 50},
    "objects": [
      {"id": "GEDUNG_A", "type": "building", "label": "Gedung utama",
       "position": {"x": 0, "y": 10, "z": 0}, "size": {"x": 8, "y": 20, "z": 8}}
    ]
  }
}
```

`scene` boleh dikosongkan; backend memakai scene demo yang sama dengan `index.html`.
`position` adalah titik tengah kotak objek (sama dengan `mesh.position` di Three.js).

Respons:

| HTTP | `status` | Arti |
|---|---|---|
| 200 | `ok` | `intent` dan `route.waypoints` siap dipratinjau |
| 200 | `needs_clarification` | AI bertanya balik; lihat `question` |
| 422 | `rejected` | Melanggar aturan; lihat `reasons` |
| 503 | — | Ollama tidak terjangkau atau model belum di-pull; lihat `detail` |

Pola inspeksi (`pattern`): `single_view` (satu foto), `orbit` (8 titik
mengelilingi objek), `sweep` (menyapu dari atas; ketinggian harus di atas
puncak objek + 2 m). Rute yang menembus objek lain ditolak karena
penyambungan A* belum tersedia di versi ini.

`GET /api/ai/health` menampilkan status YOLO dan Ollama (`reachable`,
`model_available`).

## Simulator teman (DroneLab3D)

Repo simulator (github.com/facchrizhaaripandra/DroneLab) ada di folder `dronelab/` (salinan lokal) atau di folder induk `..` (di dalam repo).
Simulatornya tidak memanggil AI langsung:

```text
simulator (Vite, port 5173) -> gateway teman (port 8000) -> AI kita (main.py, port 8002)
```

Server ini menjadi layanan AI "Peran C" yang dipanggil gateway lewat `DETECTOR_URL`:

| Jalur | Isi |
|---|---|
| `GET /health` | 200 bila Ollama dan model siap, 503 bila tidak (YOLO tidak wajib). Isi: `ollama`, `yolo` (`loaded`, `available`, `error`), `contract` (versi kontrak). HUD: "Server AI terhubung" / "AI offline" |
| `POST /command` | `{"text", "context": {"pose", "battery", "mission_id", "variant"?, "run_id"?, "world"?}}` → `{"script", "scripts"?, "source": "llm", "warnings", "route_source"?}`; varian yang tidak ada → 422 `unknown_world` |
| `POST /detect` | `{"frame_id", "image_b64", "camera_pose"}` → `{"frame_id", "detections", "model"}` (YOLO) |
| `POST /decide` | Belum tersedia: 501 `not_supported` |

Galat ke gateway selalu `{"error": {"code", "message"}}`: `unknown_world` (422), `bad_request` (422), `bad_image` (400),
`llm_down` (503, Ollama mati: gateway menampilkan "AI offline"), `detector_unavailable` dan `not_supported` (501).

Cara menjalankan dengan salinan lokal di folder `dronelab/` (di dalam repo pakai `siapkan.bat` dan `jalankan_semua.bat`, lihat bagian atas):

1. `siapkan_dronelab.bat` sekali saja. Memasang Python 3.11 dan Node.js lewat winget bila belum ada,
   membuat venv gateway di `dronelab\backend\.venv`, dan `npm install`.
2. Pastikan Ollama aktif, lalu `jalankan_dronelab.bat`. Tiga jendela terbuka (AI, gateway, simulator)
   dan browser membuka `http://localhost:5173/`.
3. Di simulator, buka editor perintah (**Enter**), tulis kalimat di kolom bahasa natural.
   Kalimat sederhana ("naik 5 meter", "putar kanan") diterjemahkan parser lokal simulator.
   Kalimat lain dikirim ke AI kita.

Cara kerja `/command`:

- Daftar objek diambil dari `context.world` yang ditambahkan gateway, yaitu dunia yang sedang diterbangkan
  (petak M3 dan paket M4 diacak tiap run). Tanpa itu (mis. memanggil layanan langsung) dipakai
  `backend/worlds/<misi>__<varian>.json`; varian yang tidak dikirim diisi `DRONELAB_VARIANT` atau varian
  pertama, dengan peringatan.
- Objek per misi: M5 struktur (menara/jembatan), M4 depo, klinik, zona terlarang, M3 petak sawah dan gubuk,
  M2 landmark, M1 area pencarian, titik aman, api. Varian `-acak` menambah gedung, rintangan, pohon.
- Posisi korban (M1) dan cacat (M5) adalah kunci jawaban penilaian, jadi tidak diberikan ke AI.
- Alurnya sama dengan `/api/ai/navigate`: LLM → normalisasi → pengaman → validator → `planner.compile_route`.
  Waypoint lalu diubah ke bahasa skrip simulator: `takeoff`, `goto(x, z, alt)`, `rotate`, `look`,
  `photo`, `hover`, `land`, `return_home`.
- Simulator tidak punya A*, jadi jalur diperiksa planner. Varian realistis memakai kotak tabrakan dari
  `dronelab/public/scenes/<scene>/scene.json` (hanya untuk pemeriksaan jalur, tidak masuk prompt LLM).
  Bila jalur menabrak dan pengguna tidak menyebut ketinggian, ketinggian dinaikkan otomatis.
- Bahasa skrip simulator tidak punya komentar. Penolakan dan klarifikasi dikirim sebagai `script` kosong
  plus `warnings`, sehingga muncul di log editor tanpa ada perintah yang dijalankan.
- M3 (semprot/siram/pupuk) dan M4 (antar paket): AI menafsirkan instruksinya, lalu rute diminta ke planner
  Peran B (`POST /api/v1/plan` lewat gateway, dengan `params.run_id` atau `params.variant` dan dunia run itu).
  `scripts` dari planner dipakai apa adanya. Bila rute lebih dari satu bagian (maks. 60 perintah per bagian),
  jawaban berisi `script` = bagian 1 dan `scripts` = semua bagian. Bila planner hanya mengirim waypoint,
  waypoint diterjemahkan (aksi v0.2.2 `pickup`, `drop`, `land`, `takeoff`, dan `speed(v)`) lalu dipecah.
- Rute cadangan C, hanya bila planner tidak terjangkau atau menolak (peringatan "Rute cadangan C"):
  M4 mengambil dan mengantar ketiga paket run itu berurutan (memutari zona terlarang, turun ke 1,5 m di atas
  permukaan titik, termasuk helipad atap); M3 sapuan sederhana (nosel mati di atas gubuk).
- Server AI saja bisa dijalankan ulang dengan `jalankan_ai.bat` (gateway dan simulator tetap terbuka).

Tes tanpa Ollama dan YOLO (butuh `fastapi`, `pydantic`, `requests`, `httpx`, `pytest`), dari folder `llm/`:
`python -m pytest tests -q`

Batasan:

- Maksimal 60 perintah per skrip (batas editor). Sapuan area luas memakai jarak lajur yang lebih lebar.
- Ketinggian `goto` di simulator adalah ketinggian mutlak. Di scene bertanah tidak rata, jarak ke tanah bisa berbeda.
- Panel inspeksi M5 belum dijadikan target satu per satu; target inspeksi adalah struktur utuh.

## Evaluasi akhir

Ada dua dataset di `dataset/`, masing-masing 48 instruksi (24 valid, 12 ambigu, 12 invalid;
6/3/3 per kasus fasad, panel surya, bawah jembatan, kebun sawit):

| File | Peran |
| --- | --- |
| `instruksi_pengembangan.json` | Set pengembangan. Dievaluasi sekali (putaran 1, 27 Nov), lalu kegagalannya dipakai untuk memperbaiki normalisasi. **Bukan** untuk angka akhir. Daftarnya: `DAFTAR_PENGEMBANGAN.md`. |
| `instruksi_uji_v2.json` | Set uji akhir. Diisi tim dengan kalimat baru mengikuti `PANDUAN_DATASET_V2.md`, ditinjau dua anggota tim, lalu dijalankan sekali untuk angka Bab 4. |

```powershell
python evaluasi.py --cek        # periksa dataset v2 tanpa memanggil LLM
python evaluasi.py              # evaluasi dataset v2 (angka akhir)
python evaluasi.py --ulang 3    # tiap instruksi 3 kali (uji konsistensi)
python evaluasi.py --dataset dataset\instruksi_pengembangan.json   # set pengembangan
```

Atau dobel-klik `jalankan_evaluasi.bat` (dataset v2) atau `jalankan_evaluasi_pengembangan.bat`.
Hasil tersimpan di `hasil_evaluasi/<tanggal-jam>/`:

- `ringkasan.md`: indikator utama, kecocokan per field, fail rate per kategori, hasil per
  kasus, dan daftar kegagalan (siap disalin ke Bab 4);
- `hasil.csv`: satu baris per eksekusi (buka di Excel, pemisah titik koma);
- `detail.jsonl`: jawaban mentah LLM, intent akhir, dan alasan untuk tiap eksekusi;
- `konfigurasi.json`: model, kuantisasi, jumlah ulangan, versi dataset.

Setiap hasil dinilai dua kali: **LLM saja** (jawaban mentah) dan **sistem** (setelah
normalisasi, pengaman teks, validator, dan perencana rute).

## Uji penerjemah instruksi

Tanpa menjalankan server, cukup Ollama menyala:

```powershell
.\venv\Scripts\Activate.ps1
python eval_navigator.py
```

Skrip mencetak LULUS/GAGAL per instruksi, koreksi normalisasi yang terjadi,
dan menyimpan detail ke `eval_result.json`. Tambahkan instruksi baru di daftar
`CASES` untuk memperluas pengujian.

## API deteksi gambar

- `POST /api/ai/vision-base64` — JSON dengan `image_base64` (base64 biasa atau
  data URL seperti `data:image/jpeg;base64,...`) dan opsional
  `confidence_threshold` dari `0` sampai `1`.
- `POST /api/ai/vision-upload` — unggah gambar multipart pada field `file`;
  threshold opsional dikirim sebagai query `confidence_threshold`.

Kedua endpoint vision mengembalikan ukuran gambar, jumlah deteksi, label objek,
confidence, posisi horizontal relatif (`left`, `center`, `right`), dan bounding
box dalam piksel. Ukuran gambar maksimum 10 MB.

Model bawaan hanya mengenali 80 kelas objek umum (COCO). Untuk objek khusus
dalam simulator (panel, bercak kotor, retak, tajuk sawit), latih model YOLO
custom lalu set `YOLO_MODEL_PATH` ke lokasi file `.pt` sebelum menjalankan
server. Jangan kirim file bobot besar lewat API; backend memuatnya saat startup.

## Menjalankan di device berbeda

Prinsip: browser hanya berbicara ke FastAPI, dan FastAPI yang berbicara ke
Ollama. Jangan buka port Ollama langsung ke browser, karena Ollama tidak punya
autentikasi.

```
[Device A: browser]  ->  [Device B: FastAPI :8000]  ->  [Ollama :11434 di B atau C]
```

### Satu jaringan WiFi/LAN

1. Di device backend (B), jalankan uvicorn dengan `--host 0.0.0.0` dan izinkan
   port 8000 di Windows Firewall:
   ```powershell
   New-NetFirewallRule -DisplayName "Dronelab API 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```
2. Cek IP device B dengan `ipconfig` (misalnya `192.168.1.20`).
3. Di device A, buka `index.html?api=http://192.168.1.20:8000`, atau isi alamat
   di menu **Koneksi backend**.
4. Jika Ollama berada di device lain (C), di device C set
   `OLLAMA_HOST=0.0.0.0:11434` (Windows: System Properties → Environment
   Variables), restart Ollama, dan izinkan port 11434 di firewall. Di device B:
   `$env:OLLAMA_URL="http://<IP-C>:11434"`.
5. Batasi akses: `$env:API_KEY="isi-rahasia"` di device B, lalu isi kunci yang
   sama di menu **Koneksi backend**.

### Beda jaringan

Pasang [Tailscale](https://tailscale.com) di semua device dan login dengan akun
yang sama. Setiap device mendapat IP tetap `100.x.x.x`. Pakai IP itu pada
langkah di atas; port forwarding tidak diperlukan.

## Batasan versi ini

- Perencana tahap 1: segmen lurus, tanpa A*, tanpa kunjungan ulang.
- Model 3B dapat salah menafsirkan instruksi kompleks. Semua keluaran tetap
  melewati validator sebelum rute dibuat.
