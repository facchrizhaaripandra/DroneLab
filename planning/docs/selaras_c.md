# Penyelarasan rute dengan Peran C (B11, K2)

Keputusan K2: **B pemilik perencanaan rute** M3 (semprot/pupuk) dan M4 (pengiriman, termasuk baterai dan
multi-paket). Aturan rute milik C (`llm/dronelab_adapter.py`) tetap sebagai **cadangan**: bila planner
offline, atau untuk satu perintah bahasa natural yang tidak butuh perencanaan.

Kode C tidak diubah oleh B. Yang perlu diubah di sisi C ditulis sebagai permintaan di bawah.

## 1. Aturan yang dipakai kedua penghasil rute

| Aturan | Planner B (`/plan`) | C (`llm/dronelab_adapter.py`) | Status |
|---|---|---|---|
| Ketinggian `pickup()`/`drop()` | `min(1,5, near_alt/2)` = **1,5 m** untuk `near_alt` 3 | **1,5 m** (`delivery_script`) | sama |
| Pola turun | `goto(x,z,cruise)` → `goto(x,z,1.5)` → aksi → `goto(x,z,cruise)` | sama | sama |
| Ketinggian jelajah M4 | **20 m**, naik hanya untuk melompati rintangan (`integration/obstacles.py`) | tetap **35 m** (`CARRY_ALT_M`, di atas gedung tertinggi 30 m) | berbeda, keduanya di bawah batas 50 m |
| Pulang ke H | `goto(0, 0, cruise)` lalu `land()` (refill M3 terjadi saat mendarat di H) | `return_home()` | berbeda |
| Kecepatan semprot | `speed(3.5)` sebelum `spray("on")`, `speed(8)` sesudahnya | tidak ada `speed()` | berbeda |
| Batas 60 pernyataan | dipecah menjadi `scripts` | ditolak (`_check_script`) | berbeda |
| Rintangan | kotak `colliders` scene / bangunan config, lompatan naik-seberang-turun | graf visibilitas lewat sudut zona dan bangunan di atas 35 m | berbeda cara |

**Mengapa B tidak memakai 35 m dan `return_home()`.** `return_home()` di simulator (`src/autopilot.js`)
selalu naik dulu ke ≥ 34 m, baru terbang ke H dan mendarat. Untuk M3 (semprot di 3–8 m) dan M4 kota/acak
(rute klasik B di 20 m) itu menambah naik-turun ≥ 14 m tiap kali pulang. Planner B memeriksa tabrakan
segmen demi segmen, jadi tidak perlu ketinggian aman global. Skor resmi M4 dengan pilihan B: 98 dan 97 gold di
kota dan acak (rumus sekarang; 100 gold pada 2026-12-07), 0 tabrakan, 0 s di zona terlarang (`docs/hasil_integrasi.md`).

## 2. Uji: waypoint B yang diterjemahkan ulang oleh aturan C

Untuk M3, C memanggil planner (`request_plan`, `PLAN_URL` = gateway `/api/v1/plan`) tetapi **membuang
`script`/`scripts`** dan menyusun skrip sendiri dari `waypoints` (`plan_waypoints_to_script`). Untuk
melihat akibatnya, aturan fungsi itu disalin apa adanya (tanpa mengimpor `llm/`), diterapkan pada jawaban
`/plan` B untuk keempat dunia, lalu dijalankan dengan `parse()` + `runHeadless` simulator
(`experiments/replay_parts.mjs`). Pembanding: skrip B apa adanya.

Diulang 2026-12-12 dengan planner sekarang (aksi v0.2.2) dan rumus skor sekarang (A `26707f2`, satu run):

| Dunia | Skrip B apa adanya (skor resmi) | Waypoint B → aturan C (skor resmi) |
|---|---|---|
| m3_agri/sawah | **98 gold**, 3 bagian (20, 44, 37), cakupan 98% | 106 pernyataan dalam satu skrip: **ditolak C** (> 60) |
| m3_agri/lahan | **99 gold**, cakupan 100%, envelope 100% | **61 bronze**: cakupan 52%, envelope 29%, 17 L keluar lahan, 1,9 L di noSpray |
| m4_delivery/kota | **98 gold** | **25, tanpa peringkat**: tidak ada `pickup()`, paket tidak dijatuhkan |
| m4_delivery/acak | **97 gold** | **25, tanpa peringkat**: tidak ada `pickup()`, paket tidak dijatuhkan |

Aturan C diambil apa adanya dari `llm/dronelab_adapter.py` (`plan_waypoints_to_script`, `return_home`).
Riwayat 2026-12-07 (rumus lama): sawah 88 pernyataan ditolak, lahan cakupan 50%, kota dan acak 25; skrip
B apa adanya sawah cakupan 99%, lahan 99%, kota dan acak 100 gold.

Sebabnya:

1. **`speed()` hilang.** Waypoint membawa `speed`, tetapi aturan C tidak menulis `speed(v)`, jadi drone
   menyemprot dengan kecepatan bawaan sampai 8 m/s (envelope M3 ≤ 4 m/s).
2. **`pickup` tidak punya aksi di kontrak.** Enum `action` kontrak v0.2.1 hanya `fly/spray/drop/capture/hover`.
   B mengirim pickup sebagai `hover` dengan `params.op = "pickup"`. Aturan C menulis `hover(1)` saja.
   (Sejak kontrak v0.2.2, 2026-12-12, B mengirim `action = "pickup"`; aturan C saat ini menulis `goto` saja
   untuk aksi itu, jadi `pickup()` tetap hilang sampai C membacanya.)
3. **`land()`/`takeoff()` hilang.** Langkah itu di tengah rencana (refill M3) menjadi `fly` lalu `goto`
   biasa. Di replay lahan isi ulang tetap tercatat sekali, jadi ini bukan penyebab utama di sana, tetapi
   perilakunya tidak lagi sama dengan rencana.
4. **Batas 60 pernyataan.** B memecah ke `scripts`; aturan C menyatukan semua waypoint lalu menolak.

## 3. Permintaan

**Ke C:**

1. Pakai `scripts` berurutan (sama dengan `script` bila hanya satu bagian; bila dipecah `script` = `null`) dari jawaban `/plan` apa adanya. `waypoints` hanya
   untuk tampilan dan cadangan. Ini yang membuat "dua penghasil rute tidak memberi skrip berbeda": saat
   planner hidup hanya ada satu penghasil rute.
2. M4: minta rute ke `/plan` dulu (seperti M3). `delivery_script` dipakai hanya bila planner tidak
   terjangkau atau menjawab galat, dan beri `warnings` "rute cadangan C".
3. Bila tetap menerjemahkan `waypoints` sendiri: baca `action` (v0.2.2: `pickup`, `land`, `takeoff`) atau `params.op`,
   tulis `speed(w.speed)` saat berubah, dan pecah per 60 pernyataan.
4. `PLAN_URL` sekarang menunjuk gateway `/api/v1/plan` dan menyebut "kontrak v0.2". Kontrak yang berlaku
   v0.2.1 (`script`, `scripts`, `warnings`, `meta`); pastikan jalur gateway yang dipakai meneruskan field
   itu.

**Ke A (kontrak):** pertimbangkan menambah `pickup` (dan `land`) ke enum `action` di v0.2.x, agar konsumen
waypoint tidak harus membaca `params.op`. **Selesai:** kontrak v0.2.2 (A 2f85ff9) menambah `pickup`, `land`,
`takeoff`; B mengirimnya sejak 2026-12-12 dan tetap mengisi `params.op` selama satu versi.

## 4. Yang belum diuji

`delivery_script` C sendiri belum dijalankan di simulator oleh B. Fungsi itu butuh `pydantic` (model
`Scene`), yang tidak terpasang di lingkungan kerja B. Perbandingan bagian 1 untuk M4 dibaca dari kode,
bukan dari replay.
