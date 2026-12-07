"""Jalur pembelajaran (RL) planner B: lingkungan latih tanpa Three.js (R2) dan uji paritas (R3).

RL memilih URUTAN, bukan geometri (keputusan K5, `docs/rl.md`):
  - M3 (`env_coverage.CoverageEnv`): lajur mana berikutnya dan arahnya. Lajur, ancang-ancang,
    isi ulang, pemotongan zona, kompensasi angin, dan lompatan rintangan tetap dari planner
    klasik (`coverage/sweep.py`, `integration/obstacles.py`).
  - M4 (`env_delivery.DeliveryEnv`): paket mana berikutnya. Jalan memutar zona noFly, turun ke
    1,5 m untuk pickup/drop, dan pulang isi baterai tetap dari `routing/model.py`.

Lingkungan memakai antarmuka gaya Gymnasium (`reset`, `step`, `action_masks`) tetapi hanya
bergantung pada numpy, agar bisa diuji tanpa pustaka RL. Pembungkus Gymnasium dibuat saat
pelatihan (R4) bila pustakanya terpasang.
"""
