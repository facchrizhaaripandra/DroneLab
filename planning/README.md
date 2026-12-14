# planning/ — Modul B: Perencanaan Jalur

Perencana jalur untuk skenario **penyiraman/pupuk** (coverage) dan **pengiriman** (routing) dengan satu antarmuka `Planner`.

**Status (2026-12-15):** Kontrak v0.3 Tahap 2–7: planner klasik M5 inspeksi (24 dunia lulus di simulator, skor 99–100), paritas M5 18/18, replan M4 dan M5 dari `params.progress` (20/20 dan 48/48 di simulator), RL M5 urutan titik foto (tidak mengalahkan klasik, 0/24 dunia dipakai; bawaan tetap klasik), dan uji peramban: M5 gedung dengan rencana ulang skor resmi 99, M4 kota dengan rencana ulang 94, pengaman RL M5 menolak RL dan memakai klasik (`docs/replan.md`, `docs/m5_inspeksi.md`). Sebelumnya **(2026-12-12):** Tahap 1–7 selesai (kerangka core, coverage, routing/VRP, integrasi HTTP/JSON, eksperimen & analisis, proposal bagian B), ditambah R1–R10: angin (`params.wind`), replan dari peta dosis (`params.progress`), jeda isi air/ganti baterai di H, dan planner RL beku (`params.planner = "rl"`, `rl_coverage-v3-s2`, `rl_delivery-v1-s0`). Uji simulator memakai runner headless A; pembanding OR-Tools sudah dijalankan (setara dengan usulan). Uji peramban M3 sawah/lahan dan M4 kota/acak: skor 79–97, termasuk 3 run planner RL (`DRONELAB_PLANNER=rl`, skor 90, 89, 79); bawaan tetap klasik (`docs/angin.md`). Belum: review oleh A dan C, dekomposisi sel. Dokumen: `docs/proposal_B.md`, `docs/review_silang.md`, `docs/asumsi.md`, `docs/analisis_eksperimen.md`, `docs/angin.md`, `docs/replan.md`, `docs/rl.md`.

## Menjalankan
Semua perintah di README ini dijalankan **dari folder `planning/`** (`cd planning`).
```bash
pip install -r requirements.txt     # numpy, matplotlib, pytest, ruff (shapely/ortools opsional)
python -m pytest -q
```
Lint dijalankan **dari root repositori**, sama persis dengan CI (aturan backend, line-length 100).
Pengelompokan impor ruff bergantung pada folder tempat ruff dijalankan, jadi jangan jalankan dari `planning/`.
```bash
ruff check --config backend/pyproject.toml planning
```
Kode ada di satu paket, `dronelab_planner/`, supaya tidak bertabrakan dengan paket lain di repositori gabungan
(misalnya paket PyPI `coverage`).

## Pemakaian (contoh)
```python
from dronelab_planner.core.factory import PlannerFactory

planner, problem = PlannerFactory.from_mission(mission_json)   # validasi + pilih perencana
plan = planner.solve(problem)                                  # plan + metrics
print(plan.to_dict())                                          # {"routes", "metrics", "metadata"}
```
Konvensi: meter, y-up, bidang datar (x, z), origin = pad H. Lihat `docs/asumsi.md`.

## Coverage (Tahap 3)
```python
planner = PlannerFactory.create("spray", {"method": "boustrophedon"})   # atau "lawnmower" (baseline)
plan = planner.solve(problem)        # plan.metadata: angle_deg, altitude, speed, swath_width, ...
```
Opsi `config`: `method`, `angle_step` (15), `altitude_min/max/step` (3/8/0.5), `optimize_altitude`, `dose_margin` (0.1),
`optimize_speed` (False), `tank_reserve` (0.02), `min_coverage` (98), `min_dose_ok` (95), `objective` (`energy`|`time`|`distance`).
Eksperimen: `python experiments/run_coverage.py` (sawah polos; `--rumah N` menambah zona no_spray acak) -> `experiments/results/coverage_results.csv` + plot.

## Routing / pengiriman (Tahap 4)
```python
planner = PlannerFactory.create("delivery", {"method": "proposed"})   # atau "clarke_wright", "nearest_neighbor" (baseline)
plan = planner.solve(problem)        # plan.metadata: order, sorties, battery_reserve, infeasible_nodes
```
Satu drone, satu paket per terbang; drone pulang ke H untuk isi ulang bila baterai tak cukup untuk paket berikutnya + pulang.
Zona `no_fly` dihindari (graf visibilitas). Opsi `config`: `method`, `battery_reserve` (5 %), `ls_time_limit` (20 s), `construct` (`clarke_wright`|`nearest_neighbor`).
Eksperimen: `python experiments/run_routing.py` (10/30/60 node x 3 seed; `--cepat` untuk batas waktu pendek) -> `experiments/results/routing_results.csv` + plot.
Pembanding gap bawaan: eksak (n <= 8) atau Simulated Annealing. Pembanding OR-Tools opsional: `pip install ortools`, lalu `python experiments/run_routing.py --ortools --cepat` (hasil ke `routing_results_ortools.csv`; modul `dronelab_planner/routing/ortools_solver.py`).

## Integrasi dengan gateway (Tahap 5)
Planner bisa dipakai dua cara:

**1. Server HTTP/JSON terpisah** (FastAPI + Uvicorn, seperti gateway A), port bawaan **8001**
(ubah dengan `--port` atau variabel lingkungan `PLANNER_PORT`; host dengan `PLANNER_HOST`):
```bash
python -m dronelab_planner.integration.server                 # http://127.0.0.1:8001   (--port, --cors, --verbose, --planner rl)
uvicorn dronelab_planner.integration.server:app --port 8001   # setara; dokumentasi OpenAPI di /docs
curl localhost:8001/health
curl -X POST localhost:8001/plan -H "Content-Type: application/json" \
     -d '{"scenario": "m3_agri", "world": {}, "goal": {}, "params": {"variant": "sawah"}}'
```
**`POST /plan`: kontrak gateway v0.3.0** (`dronelab_planner/integration/contract.py`).
- Masuk: `{scenario, world, goal, params}`. `scenario` = id misi; yang didukung `m3_agri` (semprot), `m4_delivery` (pengiriman),
  dan `m5_inspeksi` (inspeksi, kontrak v0.3 bagian 1; planner `dronelab_planner/inspection/`, `meta.method: "inspect"`,
  lihat `docs/m5_inspeksi.md`). Replan M4 (`params.progress`, kontrak v0.3 bagian 2) didukung (`meta.method: "replan"`, lihat `docs/replan.md`); replan M5 juga didukung (lihat `docs/m5_inspeksi.md`).
  Dunia: `world` bila terisi (gateway mengisinya dari `params.run_id`/`params.variant`); bila kosong, `params.variant`
  dibaca dari `backend/worlds/<scenario>__<variant>.json` (folder bisa diganti dengan `DRONELAB_WORLDS`).
  Batas peta dari `params.limits.bounds` (lalu `limits` berkas dunia), bukan `config.bounds`.
  Dari `params.limits` juga: semprot di `spray_env` dengan `speed(3.5)` sebelum menyemprot (B4), pickup/drop
  turun ke `min(1,5, near_alt/2)` m lalu naik lagi (B3), transit dengan `max_speed`.
  Rintangan (gedung, pohon, kotak `public/scenes/<scene>/scene.json`; folder bisa diganti dengan `DRONELAB_SCENES`)
  dihindari dengan lompatan naik-seberang-turun (`integration/obstacles.py`, lihat `docs/asumsi.md` butir 35–37).
  Cakupan semprot dinilai dengan tiruan model dosis simulator (`core/simdose.py`, `docs/asumsi.md` butir 38–41);
  opsional `params.wind = {speed, dir}` menggeser lajur melawan hanyutan angin.
  Hasil replay di simulator (B8/B9): `docs/hasil_integrasi.md`, ulangi dengan `python experiments/replay_worlds.py`.
  Server memakai FastAPI (`docs/asumsi.md` butir 27); OpenAPI di `/docs` dan `/openapi.json`. Konsumen jawaban sebaiknya
  memakai `script`/`scripts` apa adanya; aksi asli tiap waypoint ada di `params.op` (penyelarasan dengan C: `docs/selaras_c.md`).
  Opsional: `params.planner` (`classical` | `rl`; `rl` jatuh ke klasik dengan peringatan bila bobot tidak ada atau gagal; tanpa field ini dipakai bawaan server: env `DRONELAB_PLANNER` atau `--planner`, selain itu `classical`. Editor simulator tidak mengirim field ini, jadi RL dari peramban memakai `DRONELAB_PLANNER=rl`), `params.method`,
  `params.options`, `params.time_limit_s` (bawaan 8 s, di bawah batas tunggu gateway 10 s).
- Keluar: `waypoints[{id, x, y, z, speed, action, params}]` (aksi `fly`/`spray`/`hover`/`drop`/`pickup`/`takeoff`/`land`,
  kontrak v0.2.2; aksi asli planner tetap juga di `params.op` selama satu versi), `stats{length_m, est_time_s, est_energy, coverage_pct, compute_ms}` (perkiraan model B, bukan skor
  simulator), `script` (hanya bila ≤ 60 pernyataan; bila dipecah `null`), `scripts` (≤ 60 pernyataan per bagian), `warnings`, `meta{planner, model_version, seed, method}`.
- Galat `{"error": {"code", "message"}}`: `bad_json`/`bad_request` 400, `not_found` 404, `method_not_allowed` 405,
  `too_large` 413, `unsupported_scenario`/`unknown_world`/`bad_config`/`bad_problem` 422, `internal` 500,
  `planner_timeout` 504.

**`POST /api/v1/plan`: format lama** (tetap ada sebagai alias): `{"config": <config dunia simulator>}` **atau**
`{"mission": <misi perencana>}`, opsional `"method"` dan `"options"`. Jawaban: `script`, `scripts`, `statements`,
`warnings`, `scenario`, `method`, `metrics`, `plan` (waypoint), `api_version`. Galat berbentuk sama dengan `/plan`.
Contoh berkas: `docs/contoh_integrasi/*_request.json` dan `*_response.json`.

**2. Dipanggil langsung sebagai pustaka** (bila gateway juga Python, tanpa jaringan):
```python
from dronelab_planner.integration.adapter import plan_response, AdapterError
result = plan_response({"config": run_config})      # dict siap dikirim sebagai JSON
```
Klien kecil (tidak pernah melempar galat): `from dronelab_planner.integration.client import request_plan; request_plan("http://localhost:8001", {"config": cfg})`; untuk kontrak gateway tambahkan `path="/plan"`.

Terjemahan config simulator -> misi: `mission.field/noSpray/dose` -> spray; `mission.pickup/drop/noFly/payload_kg` -> delivery (satu paket); `battery.*` -> parameter drain.
Terjemahan rencana -> skrip: `takeoff(h)`, `goto(x, z, y)`, `spray("on"/"off")`, `pickup()`, `drop()`, `land()`; `refill` tidak jadi perintah (tangki terisi otomatis saat `land()` di H).

## Eksperimen & analisis (Tahap 6)
```bash
python experiments/run_coverage.py --variasi --ablasi --seeds 5      # coverage: 3 ukuran x 5 seed x 4 metode
python experiments/run_coverage.py --variasi --rumah 2 --seeds 5     # tambahan: 2 rumah per lahan
python experiments/run_routing.py --seeds 5 --ablasi                 # routing: 10/30/60 node x 5 seed x 4 metode (~7 menit)
python experiments/analyze.py                                        # tabel (.md/.csv) dan grafik (.png)
```
Hasil: `experiments/results/` (`coverage_results_*.csv`, `routing_results_ablasi.csv`, `tabel_*.md`, `ringkasan_*.csv`, `plots/grafik_*.png`).
Analisis tertulis (kapan usulan unggul, keterbatasan): `docs/analisis_eksperimen.md`.

## Target acak per run (main d7d31b9)
Gateway dan simulator mengundi target tiap run dan mengirim config hasil undian ke `/plan`:
M3 sawah memakai 1-2 petak dari 24 calon (`mission.fieldPool`), M4 tiga paket berurutan (`mission.parcels`,
satu bisa di helipad atap `y = 40`). Planner membaca config itu apa adanya:
- M4: paket diterbangkan menurut urutan daftar (`fixed_order`), baterai tidak diisi ulang di H
  (rute tetap utuh + peringatan bila diperkirakan habis), dan titik atap didekati di atas atap
  (`ROOF_CLEAR`) lalu dilayani di `y + 1,5 m`. RL pengiriman tidak dipakai (tidak ada urutan untuk dipilih).
- M3: sebelum mendekati awal lajur, `rotate()` menghadapkan drone ke arah lajur
  (`integration/heading.py`), dan titik ancang-ancang di bawah tajuk pohon tidak dipakai.
```bash
python experiments/random_worlds.py                 # 24 petak + lahan + 10 undian x 2 dunia M4, skor resmi
python experiments/random_worlds.py --only m4 --m4-seeds 30
```
Hasil dan penjelasan: `docs/target_acak.md`.

## Jalur pembelajaran / RL (Tahap 6)
Lingkungan latih tanpa pustaka RL (`dronelab_planner/rl/`): `CoverageEnv` (M3, urutan lajur) dan `DeliveryEnv`
(M4, urutan paket), dunia dari `rl.worlds` (dunia uji `/plan` atau acak ber-seed). Kebijakan beku ada di
`models/` (`.npz` + `.json` berisi `model_version`, seed, sha256). `/plan` memakainya bila
`params.planner = "rl"` (inferensi numpy) dan jatuh ke klasik dengan `warnings` bila gagal.
```bash
python experiments/rl_parity.py                    # lingkungan latih vs replay headless simulator
pip install --index-url https://download.pytorch.org/whl/cpu torch
pip install -r requirements-rl.txt                 # hanya untuk melatih
python experiments/rl_train.py --task coverage --steps 200000 --seed 0   # jangan saat layanan berjalan
python experiments/replay_worlds.py --planner rl   # skor resmi simulator dengan planner RL
python experiments/rl_compare.py                   # R9: tabel RL vs klasik (skor resmi, 3 ulangan)
```
Keputusan, rancangan, paritas, pelatihan, dan tabel RL vs klasik dari skor resmi: `docs/rl.md`.
RL tidak mengalahkan klasik (M3 sedikit lebih buruk, M4 identik), jadi default tetap klasik.

## Format input (spray)
```json
{
  "scenario": "spray",
  "area": {"min": [-30, -68], "max": [0, -40]},
  "constraints": {"speed": 4, "altitude": 4, "cell": 2, "flow": 10, "tank_capacity": 200},
  "zones": {"no_spray": [{"min": [-18, -57], "max": [-12, -49], "kind": "house"}]}
}
```
`area` boleh juga daftar titik `[[x, z], ...]`.

## Format input (delivery)
```json
{
  "scenario": "delivery",
  "nodes": [{"id": 1, "pickup": {"x": -29, "z": 2, "r": 3},
             "drop": {"x": -57, "z": -125, "r": 4}, "payload_kg": 1.5}],
  "constraints": {"speed": 4, "altitude": 20},
  "zones": {"no_fly": [{"min": [-60, -72], "max": [-36, -48]}]}
}
```

## Format output
```json
{
  "routes": [{"vehicle": 0, "waypoints": [
    {"x": 0, "y": 4, "z": 0, "action": "takeoff", "t": 1.0},
    {"x": -30, "y": 4, "z": -66.4, "action": "spray", "arg": "on", "t": 20.0}]}],
  "metrics": {"total_distance": 0, "time": 0, "coverage": 0},
  "metadata": {}
}
```

## Metrik (`dronelab_planner/core/metrics.py`)
Umum: `total_distance, time, energy (%), battery_end, turns, refills, vehicles_used, violations, feasible`.
Spray: `coverage (%), overlap (%), dose_ok (%), spray_liters, passes`. Delivery: `pickups, drops, sorties`; pelanggaran `unserved`, `double_pickup`, `no_fly`, `battery` (semua harus 0).

## Struktur
`dronelab_planner/`: `core/` (planner, factory, geometry, metrics, viz) · `integration/` (adapter, server, client) · `coverage/` · `routing/` (model, nearest_neighbor, clarke_wright, local_search, ortools_ref=pembanding).
Di luar paket: `experiments/` · `tests/` · `docs/`.
