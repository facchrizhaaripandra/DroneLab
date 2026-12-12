# Pesan Peran A untuk Peran C (kontrak v0.2.2, 2026-12-12)

Halo C, ada dua hal dari A yang menyentuh adaptor C (`llm/dronelab_adapter.py`).

## 1. Kontrak v0.2.2 disahkan: tiga aksi waypoint baru

Sejak `main` `2f85ff9`, `action` waypoint dari `/plan` boleh juga `pickup`, `land`, dan `takeoff`
(selain `fly`, `spray`, `drop`, `capture`, `hover`). Planner B sudah mengirimnya (`617ee56`). Selama
satu versi, B tetap mengirim `params.op` dengan nilai yang sama.

Dampak ke `plan_waypoints_to_script()` sekarang:

| Aksi | Yang ditulis adaptor sekarang | Yang seharusnya |
|---|---|---|
| `pickup` | hanya `goto(...)`, paket tidak diambil | `goto(...)` lalu `pickup();` |
| `land` | hanya `goto(...)`, lalu `land()`/`return_home()` di akhir | `goto(...)` lalu `land();` (bisa lebih dari sekali, misalnya isi ulang di H) |
| `takeoff` | hanya `goto(...)` | `takeoff(y);` setelah `land` sebelumnya |

Docstring fungsi itu juga menyebut "goto belum punya parameter kecepatan". Perintah `speed(v)`
sudah ada sejak v0.2.1 (0,5–8 m/s, berlaku untuk `goto`/`move` berikutnya), jadi `speed` waypoint
bisa diteruskan dengan menulis `speed(v);` saat nilainya berubah.

## 2. Jawaban pertanyaan B nomor 4 (jalur gateway)

`PLAN_URL` adaptor (`http://127.0.0.1:8000/api/v1/plan`) lewat gateway A. Gateway meneruskan semua
field v0.2.1 dari planner apa adanya: `script`, `scripts` (bagian berisi maksimal 60 pernyataan),
`warnings`, `meta`. Gateway juga menambah peringatan bila skrip planner tidak lolos pemeriksaan DSL.
Field yang tidak dikirim planner tidak muncul di jawaban. Jadi saran B (memakai `scripts` apa adanya,
satu bagian satu skrip) bisa dipakai tanpa perubahan di gateway.

Gateway tetap menolak jawaban planner dengan `action` di luar daftar v0.2.2
(`502 planner_bad_response`).

Rincian kontrak: `backend/contracts/contract-v0.2.md` dan `docs/api.md`.
