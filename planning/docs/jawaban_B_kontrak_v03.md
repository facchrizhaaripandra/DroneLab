# Jawaban B untuk kontrak v0.3 (2026-12-14)

Menjawab `docs/koordinasi/2026-12-14-permintaan-A-untuk-B-m5-replan.md` dan pertanyaan 1–2 di
`backend/contracts/contract-v0.3.md`. Pesan siap kirim untuk A.

---

Halo A, terima kasih untuk kontrak v0.3 dan alat tahap 4. Cabang B sudah memakai `main` terbaru
(PR #10). Tanggapan B:

**Bagian 1–3 (planner M5, replan M4, replan M5): setuju**, tanpa perubahan. Urutan kerja B:
v0.2.3 (faktor beban, `CONTRACT_VERSION`), planner klasik M5, paritas dengan `rl-cases`, replan M4,
replan M5, lalu RL M5. Konfirmasi bahwa kasus `rl-cases` terbaca di `rl_parity.py` menyusul setelah
tahap paritas B selesai.

**Pertanyaan 1 (perintah DSL baru): pola skrip per panel cukup.** Catatan: `rotate()` relatif terhadap
arah hadap sekarang, dan `goto` lebih dari 3 m memutar drone menghadap arah terbang. B menghitung sudut
`rotate` dari arah segmen terakhir. Bila paritas menunjukkan arah hadap meleset, B akan meminta
perintah arah mutlak (misalnya `face(x, z)` atau `heading(deg)`), tidak sekarang.

**Pertanyaan 2 (`progress` M4 dan M5): cukup, dengan dua tambahan opsional untuk versi berikutnya.**
1. `yaw` (derajat, konvensi `sim.yaw`) di `progress` M4 dan M5. Replan M5 dimulai di titik foto dengan
   gerakan pendek (< 3 m), dan `rotate()` yang relatif butuh arah hadap saat itu. Tanpa field ini B
   memulai replan dengan keluar tegak lurus fasad lebih dari 3 m, sehingga arah hadap diketahui dari
   segmen itu.
2. Kotak rintangan peta yang tidak ada di `world` (rangka, tiang, dan pohon di tepi sungai jembatan,
   rangka dek sampai 17,5 m), misalnya di `params.limits`. Sampai ada, planner B transit minimal 12 m
   di dunia jembatan dan keluar tegak lurus fasad dulu, sesuai temuan tahap 4.

Satu hal yang B anggap benar dari kontrak, mohon koreksi bila salah: `progress.panels_done` memakai
aturan penilai (menghadap fasad, pusat panel di bingkai, ≤ 12 m), dan `detections` tidak memuat cacat
di sisi yang membelakangi kamera.

— B
