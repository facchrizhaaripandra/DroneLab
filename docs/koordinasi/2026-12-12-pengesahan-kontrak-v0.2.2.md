# Pengesahan kontrak v0.2.2 (2026-12-12)

Teks ini juga dipakai sebagai isi Issue GitHub berlabel `contract`.

**Judul Issue:** Kontrak v0.2.2: pengesahan (v0.2 + v0.2.1 + aksi waypoint)

## Isi

Kontrak antarperan naik dari v0.1 (`ATURAN_A_INFRASTRUKTUR_BACKEND.md`) ke **v0.2.2**. Dokumen lengkap:
`backend/contracts/contract-v0.2.md`, skema JSON di `backend/contracts/schemas/`, jalur di `docs/api.md`.

| Versi | Tanggal | Isi singkat |
|---|---|---|
| v0.2 | 2026-11-28 | `t_ms`, ID misi `m1`–`m5`, telemetri `/ws/v1/runs/{run_id}`, `camera_pose` boleh `null`, ground truth cacat |
| v0.2.1 | 2026-12-04 | field opsional planner (`script`, `scripts`, `warnings`, `meta`), `params.limits`, `params.wind`, `params.progress`, `context` `/command` |
| v0.2.2 | 2026-12-12 | `action` waypoint boleh `pickup`, `land`, `takeoff`; `params.op` tetap dikirim selama satu versi |

Tidak ada field yang dihapus atau diubah artinya; semua tambahan opsional.

## Persetujuan

| Peran | Status | Catatan |
|---|---|---|
| A (infrastruktur) | setuju | penyusun |
| B (planner) | setuju | planner sudah memakai v0.2.2 (`617ee56` di `feature/modul-b-planning`) |
| C (persepsi/LLM) | setuju | adaptor perlu menangani `pickup`/`land`/`takeoff` (`docs/koordinasi/2026-12-12-pesan-A-untuk-C.md`) |

## Langkah

- [x] Persetujuan A, B, C
- [x] Status di `contract-v0.2.md` diperbarui, CHANGELOG
- [ ] Tag git `contract-v0.2.2` di commit pengesahan
- [ ] Kabari grup
