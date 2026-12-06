# planning/ — Modul B: Perencanaan Jalur

Perencana jalur untuk skenario **penyiraman/pupuk** (coverage) dan **pengiriman** (routing) dengan satu antarmuka `Planner`.

**Status:** Tahap 1–7 selesai (kerangka core, coverage, routing/VRP, integrasi HTTP/JSON, eksperimen & analisis, proposal bagian B). Belum: uji di simulator sungguhan, review oleh A dan C, dekomposisi sel, OR-Tools. Dokumen: `docs/proposal_B.md`, `docs/review_silang.md`, `docs/asumsi.md`, `docs/analisis_eksperimen.md`.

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

**1. Server HTTP/JSON terpisah** (hanya pustaka standar Python):
```bash
python -m dronelab_planner.integration.server                 # http://127.0.0.1:8100   (--port, --cors, --verbose)
curl localhost:8100/health
curl -X POST localhost:8100/api/v1/plan -H "Content-Type: application/json" \
     --data @docs/contoh_integrasi/spray_sawah_request.json
```
`POST /api/v1/plan`, isi permintaan: `{"config": <config dunia simulator>}` **atau** `{"mission": <misi perencana>}`, opsional `"method"` dan `"options"`.
Jawaban: `script` (teks perintah simulator), `scripts` (dipecah bila > 60 pernyataan), `statements`, `warnings`, `scenario`, `method`, `metrics`, `plan` (waypoint), `api_version`.
Galat berbentuk `{"code", "message"}` (`bad_json` 400, `bad_request` 400, `bad_config`/`bad_problem`/`unsupported_scenario` 422, `not_found` 404, `method_not_allowed` 405, `too_large` 413, `internal` 500).
Contoh berkas: `docs/contoh_integrasi/*_request.json` dan `*_response.json`.

**2. Dipanggil langsung sebagai pustaka** (bila gateway juga Python, tanpa jaringan):
```python
from dronelab_planner.integration.adapter import plan_response, AdapterError
result = plan_response({"config": run_config})      # dict siap dikirim sebagai JSON
```
Klien kecil (tidak pernah melempar galat): `from dronelab_planner.integration.client import request_plan; request_plan("http://localhost:8100", {"config": cfg})`.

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
