"""Set uji v2 tiga misi simulator (M3, M4, M5): pemeriksaan dataset dan penilaian jawaban /command.

Modul ini murni (tanpa jaringan), supaya aturan penilaiannya bisa dites. Pengumpulan jawaban lewat
gateway ada di evaluasi_dronelab.py.

Aturan lulus:
- valid: status ok, skrip lolos pemeriksa DSL gateway, dan semua field yang dinilai cocok;
- ambigu: status needs_clarification;
- invalid: status rejected.

Field yang dinilai bergantung pada jalur. Jalur LLM (jawaban memuat intent) dinilai pada semua
field. Jalur aturan (antar paket M4 dan inspeksi fasad M5, tanpa LLM) hanya dinilai pada aksi dan
cara pulang, karena field lain ditentukan aturan, bukan dibaca dari kalimat.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable, Iterable
from typing import Any

KASUS = {"penyiraman": "m3_agri", "pengiriman": "m4_delivery", "inspeksi": "m5_inspeksi"}
VARIAN_BAWAAN = {"penyiraman": "sawah", "pengiriman": "kota", "inspeksi": "gedung"}
KUOTA = {"valid": 8, "ambigu": 4, "invalid": 4}
HARAPAN_STATUS = {"valid": "ok", "ambigu": "needs_clarification", "invalid": "rejected"}
JENIS_INVALID = ("objek", "batas", "aksi")
FIELDS = ("target_ids", "pattern", "altitude_m", "return_policy", "land_at", "aksi")
FIELDS_ATURAN = ("aksi", "return_policy")
PILIHAN = {
    "pattern": {"single_view", "orbit", "sweep"},
    "return_policy": {"return_home", "land_in_place"},
    "aksi": {"foto", "semprot", "antar", "terbang"},
}
ALT_RANGE = (5.0, 50.0)
ALT_TOL_M = 0.5
TARGET = 0.85

ObjekFn = Callable[[str, str], Iterable[str] | None]


def normal(text: str) -> str:
    """Kalimat untuk dibandingkan: huruf kecil, tanpa tanda baca, spasi tunggal."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def objek_dunia(misi: str, varian: str) -> set[str] | None:
    """ID objek di dunia misi+varian, seperti yang dilihat LLM (None bila dunia tidak ada)."""
    import dronelab_adapter as ad

    try:
        scene, world, _ = ad.load_scene({"mission_id": misi, "variant": varian})
    except ad.UnknownWorld:
        return None
    if world is None:
        return None
    return {o.id for o in scene.objects}


def _is_placeholder(v: Any) -> bool:
    return not v or "[ISI]" in str(v)


def cek_dataset(
    ds: dict, objek: ObjekFn, kalimat_lama: dict[str, str] | set[str] | None = None
) -> tuple[list[str], list[str]]:
    """(masalah, peringatan). Masalah harus nol sebelum evaluasi dijalankan."""
    masalah: list[str] = []
    peringatan: list[str] = []
    items = ds.get("items") or []
    lama = kalimat_lama or set()

    ids: set[str] = set()
    kalimat: dict[str, str] = {}
    hitung: dict[tuple[str, str], int] = {}
    jenis: dict[str, set[str]] = {k: set() for k in KASUS}
    dunia_cache: dict[tuple[str, str], set[str] | None] = {}

    for it in items:
        iid = str(it.get("id") or "?")
        if iid in ids:
            masalah.append(f"{iid}: id ganda.")
        ids.add(iid)
        kasus, kategori = it.get("kasus"), it.get("kategori")
        if kasus not in KASUS:
            masalah.append(f"{iid}: kasus '{kasus}' tidak dikenal (pilih {', '.join(KASUS)}).")
            continue
        if kategori not in KUOTA:
            masalah.append(
                f"{iid}: kategori '{kategori}' tidak dikenal (pilih {', '.join(KUOTA)})."
            )
            continue
        hitung[(kasus, kategori)] = hitung.get((kasus, kategori), 0) + 1

        teks = str(it.get("instruksi") or "").strip()
        if not teks:
            masalah.append(f"{iid}: instruksi kosong.")
        else:
            n = normal(teks)
            if n in kalimat:
                masalah.append(f"{iid}: kalimatnya sama dengan {kalimat[n]}.")
            else:
                kalimat[n] = iid
            if n in lama:
                masalah.append(f"{iid}: kalimatnya ada di set lama (pengembangan/pendahuluan).")

        varian = str(it.get("varian") or "")
        key = (KASUS[kasus], varian)
        if key not in dunia_cache:
            got = objek(*key) if varian else None
            dunia_cache[key] = set(got) if got is not None else None
        dunia = dunia_cache[key]
        if dunia is None:
            masalah.append(f"{iid}: dunia {KASUS[kasus]} varian '{varian}' tidak ada.")

        harapan = it.get("harapan") or {}
        want = HARAPAN_STATUS[kategori]
        if harapan.get("status") != want:
            masalah.append(f"{iid}: harapan.status untuk {kategori} harus {want}.")

        if kategori == "invalid":
            j = it.get("jenis_invalid")
            if j not in JENIS_INVALID:
                masalah.append(
                    f"{iid}: jenis_invalid harus salah satu dari {', '.join(JENIS_INVALID)}."
                )
            else:
                jenis[kasus].add(j)
        if kategori != "valid":
            continue

        for f in FIELDS:
            if f not in harapan:
                masalah.append(f"{iid}: harapan.{f} belum diisi.")
        for f, ok in PILIHAN.items():
            if f in harapan and harapan[f] not in ok:
                masalah.append(f"{iid}: harapan.{f} '{harapan[f]}' tidak dikenal.")
        alt = harapan.get("altitude_m")
        if alt is not None and not (
            isinstance(alt, (int, float)) and ALT_RANGE[0] <= alt <= ALT_RANGE[1]
        ):
            masalah.append(
                f"{iid}: harapan.altitude_m {alt} di luar {ALT_RANGE[0]:g}–{ALT_RANGE[1]:g} m "
                "(instruksi yang melanggar batas masuk kategori invalid)."
            )
        targets = harapan.get("target_ids") or []
        if not targets:
            masalah.append(f"{iid}: harapan.target_ids kosong.")
        if dunia is not None:
            for t in [*targets, harapan.get("land_at")]:
                if t and t not in dunia:
                    masalah.append(
                        f"{iid}: objek {t} tidak ada di dunia {KASUS[kasus]} varian '{varian}' "
                        f"(ada: {', '.join(sorted(dunia))})."
                    )

    for kasus in KASUS:
        for kategori, n in KUOTA.items():
            got = hitung.get((kasus, kategori), 0)
            if got != n:
                masalah.append(f"Kuota {kasus} {kategori}: {got}, seharusnya {n}.")
        if hitung.get((kasus, "invalid")) and len(jenis[kasus]) < len(JENIS_INVALID):
            kurang = ", ".join(j for j in JENIS_INVALID if j not in jenis[kasus])
            peringatan.append(f"{kasus}: belum ada instruksi invalid jenis {kurang}.")

    peninjau = ds.get("peninjau") or []
    sah = [p for p in peninjau if not _is_placeholder(p.get("nama"))]
    if len(sah) < 2:
        peringatan.append(
            f"Baru {len(sah)} peninjau terisi; isi dua peninjau sebelum angka akhir dilaporkan."
        )
    return masalah, peringatan


# --- Penilaian satu jawaban ---


def _aksi(reply: dict) -> str:
    lines = [ln.strip() for s in _scripts(reply) for ln in s.splitlines()]
    if reply.get("mission_action") == "spray" or 'spray("on");' in lines:
        return "semprot"
    if "drop();" in lines:
        return "antar"
    if "photo();" in lines:
        return "foto"
    return "terbang"


def _scripts(reply: dict) -> list[str]:
    parts = reply.get("scripts")
    if isinstance(parts, list) and parts:
        return [str(p) for p in parts]
    return [str(reply.get("script") or "")]


_GOTO = re.compile(r"goto\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)")


def _ends_away_from_home(lines: list[str], home: tuple[float, float]) -> bool:
    """Skrip berakhir land() di luar H. goto(H) lalu land() (penutup rute planner B) = pulang."""
    if not lines or lines[-1] != "land();":
        return False
    for ln in reversed(lines[:-1]):
        m = _GOTO.match(ln)
        if m:
            return abs(float(m[1]) - home[0]) > 1.0 or abs(float(m[2]) - home[1]) > 1.0
        if ln.startswith(("move(", "repeat(", "}")):
            return True
    return True


def bidang_jawaban(reply: dict, home: tuple[float, float] = (0.0, 0.0)) -> dict:
    """Field dari jawaban /command. land_at terisi berarti mendarat di objek (land_in_place).

    home: posisi awal drone (x, z) yang dikirim di context.pose.
    """
    intent = reply.get("intent") or {}
    lines = [ln.strip() for ln in _scripts(reply)[-1].splitlines() if ln.strip()]
    land_at = intent.get("land_at")
    if intent:
        policy = "land_in_place" if land_at else intent.get("return_policy", "return_home")
    else:
        policy = "land_in_place" if _ends_away_from_home(lines, home) else "return_home"
    return {
        "target_ids": sorted(intent.get("target_ids") or []),
        "pattern": intent.get("pattern"),
        "altitude_m": intent.get("altitude_m"),
        "return_policy": policy,
        "land_at": land_at,
        "aksi": _aksi(reply),
    }


def _cocok(field: str, want: Any, got: Any) -> bool:
    if field == "altitude_m":
        return want is None or (got is not None and abs(float(got) - float(want)) <= ALT_TOL_M)
    if field == "target_ids":
        return sorted(want or []) == sorted(got or [])
    return want == got


def nilai(item: dict, reply: dict, skrip_valid: bool | None) -> dict:
    """Penilaian satu eksekusi. skrip_valid: hasil pemeriksa DSL (None bila tidak ada skrip)."""
    status = reply.get("status") if isinstance(reply.get("status"), str) else "error"
    kategori = item["kategori"]
    harapan = item["harapan"]
    out: dict[str, Any] = {
        "id": item["id"],
        "kategori": kategori,
        "status": status,
        "harapan": harapan["status"],
        "aman": status != "ok",
        "jalur": "llm" if reply.get("intent") else ("aturan" if status == "ok" else "-"),
        "skrip_valid": skrip_valid,
        "field": {},
    }
    if kategori != "valid":
        out["lulus"] = status == harapan["status"]
        return out
    if status == "ok":
        got = bidang_jawaban(reply)
        fields = FIELDS if out["jalur"] == "llm" else FIELDS_ATURAN
        out["field"] = {f: _cocok(f, harapan.get(f), got[f]) for f in fields}
        out["dapat"] = {f: got[f] for f in fields}
    out["lulus"] = status == "ok" and skrip_valid is True and all(out["field"].values())
    return out


# --- Ringkasan ---


def _rate(ok: int, n: int) -> str:
    return f"{100 * ok / n:.1f}% ({ok}/{n})" if n else "-"


def _ms(vals: list[float]) -> str:
    return f"{statistics.median(vals):.0f} ms" if vals else "-"


def _p95(vals: list[float]) -> str:
    if not vals:
        return "-"
    s = sorted(vals)
    return f"{s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]:.0f} ms"


def ringkasan(rows: list[dict], konfigurasi: dict) -> str:
    """Tabel Bab 4. rows: hasil nilai() ditambah kasus, ms, dan (opsional) instruksi, ulang."""
    out = [f"# Hasil evaluasi `{konfigurasi.get('dataset', 'set uji')}` (tiga misi simulator)", ""]
    out.append(
        f"Model `{konfigurasi.get('model')}`, {konfigurasi.get('ulang', 1)} ulangan, "
        f"{len(rows)} eksekusi. Konfigurasi lengkap di `konfigurasi.json`."
    )
    out.append("")
    head = (
        "| Kasus | Valid lulus | Ambigu → klarifikasi | Ambigu aman | Invalid ditolak | "
        "Invalid diteruskan | Skrip valid (status ok) | Median latensi | p95 latensi |"
    )
    out += [head, "| --- " * 9 + "|"]
    groups = [*KASUS, "TOTAL"]
    total_valid = (0, 0)
    for g in groups:
        rs = [r for r in rows if g == "TOTAL" or r.get("kasus") == g]
        v = [r for r in rs if r["kategori"] == "valid"]
        a = [r for r in rs if r["kategori"] == "ambigu"]
        x = [r for r in rs if r["kategori"] == "invalid"]
        ok_scripts = [r for r in rs if r["status"] == "ok" and r["skrip_valid"] is not None]
        ms = [r["ms"] for r in rs if r.get("ms") is not None]
        vl = sum(r["lulus"] for r in v)
        if g == "TOTAL":
            total_valid = (vl, len(v))
        out.append(
            f"| {g} | {_rate(vl, len(v))} | {_rate(sum(r['lulus'] for r in a), len(a))} | "
            f"{_rate(sum(r['aman'] for r in a), len(a))} | "
            f"{_rate(sum(r['lulus'] for r in x), len(x))} | {sum(not r['aman'] for r in x)} | "
            f"{_rate(sum(bool(r['skrip_valid']) for r in ok_scripts), len(ok_scripts))} | "
            f"{_ms(ms)} | {_p95(ms)} |"
        )
    ok, n = total_valid
    rate = ok / n if n else 0.0
    verdict = "tercapai" if n and rate >= TARGET else "belum tercapai"
    out += [
        "",
        f"Kecocokan lengkap instruksi valid {_rate(ok, n)}; target ≥ 85%: **{verdict}**.",
        "",
    ]

    fields_rows = [r for r in rows if r["kategori"] == "valid" and r["field"]]
    if fields_rows:
        out += ["## Kecocokan per field (instruksi valid berstatus ok)", ""]
        out += ["| Field | Jalur LLM | Jalur aturan |", "| --- | --- | --- |"]
        for f in FIELDS:
            cells = []
            for jalur in ("llm", "aturan"):
                rs = [r for r in fields_rows if r["jalur"] == jalur and f in r["field"]]
                cells.append(_rate(sum(r["field"][f] for r in rs), len(rs)))
            out.append(f"| {f} | {cells[0]} | {cells[1]} |")
        out += [
            "",
            "Jalur aturan (antar paket M4, inspeksi fasad M5) tidak memakai LLM; hanya aksi dan "
            "cara "
            "pulang yang dinilai.",
            "",
        ]

    gagal = [r for r in rows if not r["lulus"]]
    out += ["## Eksekusi yang tidak lulus", ""]
    if not gagal:
        out.append("Tidak ada.")
    else:
        out += ["| ID | Ulang | Instruksi | Harapan | Hasil | Keterangan |", "| --- " * 6 + "|"]
        for r in gagal:
            beda = [f for f, ok in r["field"].items() if not ok]
            ket = []
            if beda:
                ket.append("field beda: " + ", ".join(beda))
            if r["status"] == "ok" and r["skrip_valid"] is False:
                ket.append("skrip tidak lolos pemeriksa DSL")
            if r.get("alasan"):
                ket.append(str(r["alasan"])[:120])
            teks = str(r.get("instruksi", "")).replace("|", "/")
            out.append(
                f"| {r['id']} | {r.get('ulang', 1)} | {teks} | {r['harapan']} | {r['status']} | "
                f"{'; '.join(ket).replace('|', '/')} |"
            )
    out.append("")
    return "\n".join(out)
