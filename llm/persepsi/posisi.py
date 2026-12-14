"""world_pos untuk /detect: kotak piksel + camera_pose -> posisi dunia (meter), tanpa torch.

camera_pose dari simulator: {"pos": [x, y, z], "quat": [x, y, z, w], "fov": derajat}. Sumbu
Three.js: y ke atas, kamera menghadap -z lokal, fov = FOV vertikal setelah zoom (docs/api.md,
src/detector.js).

/detect tidak tahu dunia mana yang sedang diterbangkan, jadi kedalaman diperoleh dari anggapan
tanah datar y = 0 dan objek berdiri tegak di atasnya:
- titik kaki = sinar lewat tengah sisi bawah kotak, dipotong dengan bidang y = 0;
- tinggi = sinar lewat tengah sisi atas kotak pada jarak mendatar yang sama;
- world_pos = pusat objek.
Cacat (menempel di dinding) dan asap (melayang) tidak menyentuh tanah, jadi world_pos-nya None.
Begitu juga kotak yang sisi bawahnya terpotong tepi gambar, sinar yang tidak mengenai tanah, dan
pose yang tidak lengkap. Di scene realistis (tanah tidak rata) hasilnya perkiraan.
"""

import math

NOT_ON_GROUND = {"defect", "smoke"}
MAX_RANGE_M = 500.0
EDGE_PX = 2.0


def _rotate(q, v):
    """Putar vektor v dengan kuaternion q = [x, y, z, w]."""
    qx, qy, qz, qw = q
    vx, vy, vz = v
    tx = 2 * (qy * vz - qz * vy)
    ty = 2 * (qz * vx - qx * vz)
    tz = 2 * (qx * vy - qy * vx)
    return (
        vx + qw * tx + qy * tz - qz * ty,
        vy + qw * ty + qz * tx - qx * tz,
        vz + qw * tz + qx * ty - qy * tx,
    )


def _pose(camera_pose):
    """(pos, quat ternormalisasi, tan(fov/2)) atau None bila pose tidak lengkap."""
    if not isinstance(camera_pose, dict):
        return None
    pos, quat, fov = camera_pose.get("pos"), camera_pose.get("quat"), camera_pose.get("fov")
    try:
        pos = [float(v) for v in pos]
        quat = [float(v) for v in quat]
        fov = float(fov)
    except (TypeError, ValueError):
        return None
    norm = math.sqrt(sum(v * v for v in quat))
    if len(pos) != 3 or len(quat) != 4 or norm == 0 or not 0 < fov < 180:
        return None
    return pos, [v / norm for v in quat], math.tan(math.radians(fov) / 2)


def _ray(q, tan_half, u, v, w, h):
    """Arah dunia sinar kamera lewat piksel (u, v)."""
    nx, ny = 2 * u / w - 1, 1 - 2 * v / h
    return _rotate(q, (nx * tan_half * w / h, ny * tan_half, -1.0))


def project(camera_pose, point, w, h):
    """Piksel (u, v) dari titik dunia; kebalikan _ray. Dipakai tes dan pemeriksaan."""
    pos, q, tan_half = _pose(camera_pose)
    qi = (-q[0], -q[1], -q[2], q[3])
    x, y, z = _rotate(qi, tuple(p - c for p, c in zip(point, pos, strict=True)))
    nx = x / (-z) / (tan_half * w / h)
    ny = y / (-z) / tan_half
    return (nx + 1) * w / 2, (1 - ny) * h / 2


def world_pos(bbox, cls, camera_pose, w, h) -> list | None:
    """[x, y, z] pusat objek (dibulatkan 0,1 m), atau None bila tidak bisa dihitung."""
    if cls in NOT_ON_GROUND:
        return None
    pose = _pose(camera_pose)
    if pose is None:
        return None
    pos, q, tan_half = pose
    x1, y1, x2, y2 = (float(v) for v in bbox)
    if y2 >= h - EDGE_PX or pos[1] <= 0:
        return None
    cu = (x1 + x2) / 2
    foot = _ray(q, tan_half, cu, y2, w, h)
    if foot[1] >= 0:
        return None
    t = -pos[1] / foot[1]
    fx, fz = pos[0] + t * foot[0], pos[2] + t * foot[2]
    dist = math.hypot(fx - pos[0], fz - pos[2])
    if dist > MAX_RANGE_M:
        return None
    top = _ray(q, tan_half, cu, y1, w, h)
    reach = math.hypot(top[0], top[2])
    height = pos[1] + dist / reach * top[1] if reach > 1e-9 else 0.0
    return [round(fx, 1), round(max(height, 0.0) / 2, 1), round(fz, 1)]
