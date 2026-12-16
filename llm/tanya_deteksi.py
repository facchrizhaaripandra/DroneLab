"""Menjawab pertanyaan tentang cacat yang sudah dilihat AI ("ada berapa karat di sisi utara?").

Sumbernya hanya context.detections: hasil /detect run itu yang sudah digabung per posisi, dalam
bentuk progress.detections kontrak v0.3 bagian 3 ({world_pos, kind, kind_conf, conf, marked}).
Kunci jawaban penilaian (config.mission.defects) tidak pernah dibaca. Struktur (posisi dan ukuran
gedung atau jembatan) boleh dipakai karena terlihat oleh pemain, untuk menentukan sisi.

Tanpa LLM: jawabannya hitungan, jadi aturan sederhana lebih bisa dipercaya daripada model 3B.
"""

import re

KIND_MIN = 0.5  # jenis dihitung bila kind_conf >= ini (ambang yang sama dengan replan M5)
SURE_MIN = 0.6  # di bawah ini jenisnya disebut "belum pasti"
MAX_LISTED = 6
SIDES = ("utara", "selatan", "timur", "barat")

_DEFECT = re.compile(r"\b(cacat\w*|retak\w*|karat\w*|kerusakan|rusak\w*)\b", re.IGNORECASE)
_ASK = re.compile(
    r"\b(berapa|berapakah|di ?mana|dimanakah|apa saja|sebutkan|daftar\w*|tunjukkan"
    r"|ada (?:\w+ )?(?:tidak|nggak|gak))\b"
    r"|\?\s*$",
    re.IGNORECASE,
)
_SIDE = re.compile(r"\b(utara|selatan|timur|barat)\b", re.IGNORECASE)


def is_question(text):
    """Pertanyaan tentang cacat (bukan perintah terbang)."""
    return bool(_DEFECT.search(text) and _ASK.search(text))


def side_of(pos, structure):
    """Sisi struktur terdekat dari titik, dengan arah simulator: utara = -z, timur = +x."""
    dx = (float(pos[0]) - float(structure["x"])) / max(float(structure["w"]) / 2, 1e-6)
    dz = (float(pos[2]) - float(structure["z"])) / max(float(structure["d"]) / 2, 1e-6)
    if abs(dx) >= abs(dz):
        return "timur" if dx > 0 else "barat"
    return "selatan" if dz > 0 else "utara"


def _kind(d):
    k, c = d.get("kind"), d.get("kind_conf")
    if k in ("retak", "karat") and isinstance(c, int | float) and c >= KIND_MIN:
        return k
    return None


def _unsure(d):
    c = d.get("kind_conf")
    return _kind(d) is None or not isinstance(c, int | float) or c < SURE_MIN


def _valid(dets):
    out = []
    for d in dets:
        p = d.get("world_pos") if isinstance(d, dict) else None
        if isinstance(p, list) and len(p) == 3 and all(isinstance(v, int | float) for v in p):
            out.append(d)
    return out


def _count(items):
    return ", ".join(f"{name} {n}" for name, n in items if n)


def answer(text, detections, structure):
    """Jawaban satu paragraf. detections None = simulator belum mengirim data deteksi."""
    if detections is None:
        return (
            "Data deteksi AI untuk run ini belum dikirim ke asisten, jadi jumlah cacat belum bisa "
            "dijawab. Lihat hasil foto di log editor."
        )
    dets = _valid(detections)
    if not dets:
        return (
            "Belum ada cacat yang terdeteksi AI di run ini. Ambil foto fasad dulu, lalu tanya lagi."
        )

    low = text.lower()
    want_kind = None
    if "karat" in low and "retak" not in low:
        want_kind = "karat"
    elif "retak" in low and "karat" not in low:
        want_kind = "retak"
    m = _SIDE.search(low)
    want_side = m.group(1) if m and structure else None
    want_mark = None
    if re.search(r"\bbelum (di)?tandai|\bbelum ditandai", low):
        want_mark = False
    elif re.search(r"\b(sudah|yang) ditandai", low):
        want_mark = True

    side = {id(d): side_of(d["world_pos"], structure) if structure else None for d in dets}
    sel = [
        d
        for d in dets
        if (want_kind is None or _kind(d) == want_kind)
        and (want_side is None or side[id(d)] == want_side)
        and (want_mark is None or bool(d.get("marked")) == want_mark)
    ]

    label = want_kind or "cacat"
    where = f" di sisi {want_side}" if want_side else ""
    if want_mark is False:
        label += " yang belum ditandai"
    elif want_mark is True:
        label += " yang sudah ditandai"
    out = [f"Menurut deteksi AI di run ini: {len(sel)} {label}{where}"]
    if sel and want_mark is None:
        done = sum(1 for d in sel if d.get("marked"))
        out[0] += f" ({done} sudah ditandai, {len(sel) - done} belum)"
    out[0] += "."
    if sel and want_kind is None:
        kinds = [(k, sum(1 for d in sel if _kind(d) == k)) for k in ("karat", "retak")]
        kinds.append(("jenis belum diketahui", sum(1 for d in sel if _kind(d) is None)))
        out.append(f"Jenis: {_count(kinds)}.")
    if sel and want_side is None and structure:
        out.append(
            f"Sisi: {_count([(s, sum(1 for d in sel if side[id(d)] == s)) for s in SIDES])}."
        )
    if sel:
        y0 = float(structure.get("y0") or 0) if structure else 0.0
        rows = []
        for d in sorted(sel, key=lambda d: (side[id(d)] or "", d["world_pos"][1]))[:MAX_LISTED]:
            parts = [_kind(d) or "jenis belum diketahui"]
            if side[id(d)]:
                parts.append(f"sisi {side[id(d)]}")
            parts.append(f"tinggi {round(float(d['world_pos'][1]) - y0)} m")
            parts.append("ditandai" if d.get("marked") else "belum ditandai")
            rows.append(", ".join(parts))
        more = f" dan {len(sel) - MAX_LISTED} lagi" if len(sel) > MAX_LISTED else ""
        out.append("Rincian: " + "; ".join(rows) + more + ".")
        unsure = sum(1 for d in sel if _unsure(d))
        if unsure:
            out.append(f"{unsure} cacat jenisnya belum pasti; foto lebih dekat untuk memastikan.")
    out.append("Hanya dari foto yang sudah diambil; bagian yang belum difoto tidak terhitung.")
    return " ".join(out)
