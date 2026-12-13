"""Penerjemah instruksi (LLM via Ollama) dan validator MissionIntent.

Alur: instruksi + daftar objek scene -> Ollama -> MissionIntent (JSON sesuai
skema) -> normalisasi -> validator -> perencana rute. LLM tidak memilih koordinat; koordinat
dihitung di route_planner.py.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Literal, Optional

import requests
from pydantic import BaseModel, Field, ValidationError

from route_planner import Scene

# 127.0.0.1, bukan "localhost": di Windows "localhost" dicoba lewat IPv6 dulu dan menambah jeda ~2 detik.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "120"))
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")  # model tetap termuat agar respons cepat
DEFAULT_ALTITUDE_M = 10.0

Action = Literal["takeoff", "goto", "aim_camera", "capture", "hover", "return_land"]
ALLOWED_ACTIONS = ["takeoff", "goto", "aim_camera", "capture", "hover", "return_land"]


class OllamaUnavailable(Exception):
    """Ollama tidak dapat dihubungi atau model belum tersedia."""


class MissionStep(BaseModel):
    action: Action
    target_id: Optional[str] = None


class MissionIntent(BaseModel):
    target_ids: list[str] = Field(default_factory=list)
    pattern: Literal["single_view", "orbit", "sweep"] = "single_view"
    steps: list[MissionStep] = Field(default_factory=list)
    altitude_m: float = DEFAULT_ALTITUDE_M
    max_distance_m: Optional[float] = None
    return_policy: Literal["return_home", "land_in_place"] = "return_home"
    land_at: Optional[str] = None  # id objek tempat mendarat (mis. atap gedung); None = sesuai return_policy
    needs_clarification: bool = False
    clarification_question: Optional[str] = None


def build_system_prompt(scene: Scene) -> str:
    objects = [{"id": o.id, "type": o.type, "label": o.label, **({"group": o.group} if o.group else {})}
               for o in scene.objects]
    ids = [o.id for o in scene.objects] or ["OBJEK_1"]
    a = ids[0]
    b = ids[1] if len(ids) > 1 else ids[0]
    ex_orbit = json.dumps({
        "target_ids": [a], "pattern": "orbit",
        "steps": [{"action": "takeoff", "target_id": None}, {"action": "goto", "target_id": a},
                  {"action": "aim_camera", "target_id": a}, {"action": "capture", "target_id": a},
                  {"action": "return_land", "target_id": None}],
        "altitude_m": 12, "max_distance_m": None, "return_policy": "return_home",
        "needs_clarification": False, "clarification_question": None}, ensure_ascii=False)
    ex_unknown = json.dumps({
        "target_ids": ["kolam renang"], "pattern": "single_view",
        "steps": [{"action": "takeoff", "target_id": None}, {"action": "goto", "target_id": "kolam renang"},
                  {"action": "capture", "target_id": "kolam renang"}, {"action": "return_land", "target_id": None}],
        "altitude_m": DEFAULT_ALTITUDE_M, "max_distance_m": None, "return_policy": "return_home",
        "needs_clarification": False, "clarification_question": None}, ensure_ascii=False)
    ex_ambig = json.dumps({
        "target_ids": [], "pattern": "single_view", "steps": [],
        "altitude_m": DEFAULT_ALTITUDE_M, "max_distance_m": None, "return_policy": "return_home",
        "needs_clarification": True,
        "clarification_question": f"Bangunan mana yang dimaksud: {a} atau {b}?"}, ensure_ascii=False)
    return (
        "Kamu adalah penerjemah instruksi misi drone inspeksi. Ubah instruksi pengguna "
        "menjadi MissionIntent JSON sesuai skema.\n"
        f"DAFTAR OBJEK yang ada di scene: {json.dumps(objects, ensure_ascii=False)}\n"
        "Aturan (urut sesuai prioritas):\n"
        "1. Jika pengguna menyebut objek yang TIDAK ada di DAFTAR OBJEK, JANGAN bertanya. "
        "Tulis sebutan pengguna apa adanya sebagai target_id; sistem validasi akan menolaknya.\n"
        "2. Objek boleh disebut lewat id, label, atau jenisnya. Jika sebutan cocok dengan tepat satu objek, pakai id objek itu.\n"
        "3. Jika sebutan cocok dengan lebih dari satu objek atau tujuan tidak jelas, isi needs_clarification=true dan "
        "tulis clarification_question singkat dalam Bahasa Indonesia yang menyebut pilihan id. "
        "Jangan menyebut kata 'DAFTAR OBJEK' atau istilah teknis lain dalam pertanyaan.\n"
        f"4. Aksi yang diizinkan hanya: {', '.join(ALLOWED_ACTIONS)}. Jangan menulis koordinat.\n"
        "5. Isi steps: takeoff; untuk tiap target: goto, aim_camera, capture; akhiri dengan return_land.\n"
        "6. pattern: 'orbit' bila pengguna minta memutari/mengelilingi objek, "
        "'sweep' bila minta menyapu/memindai dari atas, selain itu 'single_view'.\n"
        f"7. altitude_m: ketinggian yang diminta pengguna dalam meter; jika tidak disebut pakai {DEFAULT_ALTITUDE_M}.\n"
        "8. max_distance_m: batas total lintasan jika pengguna menyebutnya, selain itu null.\n"
        "9. return_policy selalu 'return_home', kecuali pengguna jelas meminta mendarat di tempat lain.\n"
        "9b. land_at: id objek bila pengguna minta mendarat di/di atas objek itu (return_policy 'land_in_place'); selain itu null.\n"
        "10. Terjemahkan nilai apa adanya walaupun melanggar batas; sistem validasi akan memeriksanya.\n"
        "CONTOH:\n"
        f"Instruksi: \"Putari {a} di ketinggian 12 meter, foto, lalu pulang\"\nJSON: {ex_orbit}\n"
        f"Instruksi: \"Foto kolam renang\" (kolam renang tidak ada di DAFTAR OBJEK)\nJSON: {ex_unknown}\n"
        f"Instruksi: \"Foto bangunan itu\" (ada lebih dari satu bangunan)\nJSON: {ex_ambig}"
    )


def call_ollama(command: str, scene: Scene) -> tuple[MissionIntent, dict]:
    """Panggil Ollama dan kembalikan MissionIntent. Coba ulang 1 kali jika JSON tidak sesuai skema."""
    messages = [
        {"role": "system", "content": build_system_prompt(scene)},
        {"role": "user", "content": command},
    ]
    schema = MissionIntent.model_json_schema()
    last_error: Optional[ValidationError] = None
    started = time.perf_counter()

    for attempt in (1, 2):
        payload = {
            "model": OLLAMA_MODEL,
            "messages": messages,
            "format": schema,
            "options": {"temperature": 0},
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "stream": False,
        }
        try:
            r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=OLLAMA_TIMEOUT)
        except requests.exceptions.Timeout as e:
            raise OllamaUnavailable(f"Ollama tidak merespons dalam {OLLAMA_TIMEOUT:.0f} detik ({OLLAMA_URL}).") from e
        except requests.exceptions.ConnectionError as e:
            raise OllamaUnavailable(
                f"Tidak bisa terhubung ke Ollama di {OLLAMA_URL}. Pastikan Ollama aktif dan alamatnya benar "
                "(env OLLAMA_URL).") from e

        if r.status_code == 404:
            raise OllamaUnavailable(
                f"Model '{OLLAMA_MODEL}' belum tersedia di Ollama. Jalankan: ollama pull {OLLAMA_MODEL}")
        if not r.ok:
            raise OllamaUnavailable(f"Ollama mengembalikan HTTP {r.status_code}: {r.text[:200]}")

        content = r.json().get("message", {}).get("content", "")
        try:
            intent = MissionIntent.model_validate_json(content)
            meta = {
                "model": OLLAMA_MODEL,
                "attempts": attempt,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "raw_output": content,
            }
            return intent, meta
        except ValidationError as e:
            last_error = e
            messages += [
                {"role": "assistant", "content": content},
                {"role": "user", "content": "Output tidak sesuai skema MissionIntent: "
                                            f"{_short_errors(e)}. Kirim ulang JSON yang benar saja."},
            ]

    assert last_error is not None
    raise last_error


def _short_errors(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:5]:
        loc = ".".join(str(x) for x in err["loc"])
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


_RETURN_WORDS = re.compile(r"\b(pulang|kembali|balik|home|return)\b", re.IGNORECASE)
_LAND_HERE = re.compile(r"mendarat\s+(di\s*)?(tempat|sana|situ|sini|lokasi|atas)", re.IGNORECASE)


# Kata umum per jenis objek. Satu kata boleh cocok dengan beberapa jenis (mis. "bangunan").
TYPE_SYNONYMS = {
    "building": ["gedung", "bangunan"],
    "tower": ["menara", "tower", "bangunan"],
    "panel": ["panel", "panel surya"],
    "panel_row": ["panel", "panel surya", "baris panel"],
    "bridge": ["jembatan"],
    "tree": ["pohon", "sawit"],
    "checkpoint": ["checkpoint", "titik"],
    "target": ["target", "sasaran"],
    "obstacle": ["rintangan", "penghalang"],
    "rock": ["batu"],
    "wall": ["dinding", "tembok"],
    "balcony": ["balkon"],
    "vent": ["ventilasi"],
    "deck": ["dek"],
    "beam": ["balok"],
    "pillar": ["pilar", "tiang"],
}
_ORBIT_WORDS = re.compile(r"\b(putar\w*|memutari|muter\w*|keliling\w*|mengelilingi|orbit)\b", re.IGNORECASE)
_SWEEP_WORDS = re.compile(r"\b(sapu|menyapu|sweep|pindai|memindai|scan)\b|dari atas", re.IGNORECASE)
_PHOTO_WORDS = re.compile(r"\b(foto\w*|memotret|potret\w*|jepret\w*|capture|dokumentasi\w*|gambar)\b", re.IGNORECASE)
_LAND_WORD = re.compile(r"\b(mendarat\w*|landing|turun)\b", re.IGNORECASE)
# "2 kali", "dua putaran": jumlah putaran orbit, bukan nomor objek ("gedung 2").
LAP_PHRASE = re.compile(r"\b(\d+|satu|dua|tiga|empat|lima)\s*(?:x|kali|putaran|lap)\b", re.IGNORECASE)
_ALL_WORDS = re.compile(r"\b(semua|seluruh|setiap|kedua|masing-masing)\b", re.IGNORECASE)


def _mentions(text: str, phrase: str) -> bool:
    phrase = phrase.strip().lower().replace("_", " ")
    # Awalan yang sering ditulis menempel ("digedung", "kegedung", "darigedung") dan akhiran -nya ikut dikenali.
    return bool(phrase) and re.search(rf"\b(?:di|ke|dari)?{re.escape(phrase)}(nya)?\b", text) is not None


def match_scene_objects(command: str, scene: Scene) -> tuple[set[str], set[str]]:
    """Cari objek scene yang disebut di instruksi.

    Mengembalikan (cocok_spesifik, cocok_umum): spesifik lewat id, label, atau alias;
    umum lewat kata jenis objek (TYPE_SYNONYMS).
    """
    text = command.lower().replace("_", " ")
    specific, generic = set(), set()
    for o in scene.objects:
        if any(_mentions(text, p) for p in [o.id, o.label or "", *o.aliases, o.group or ""]):
            specific.add(o.id)
        elif any(_mentions(text, w) for w in TYPE_SYNONYMS.get(o.type, [o.type])):
            generic.add(o.id)
    return specific, generic


def normalize_intent(intent: MissionIntent, command: str, scene: Scene) -> tuple[MissionIntent, list[str]]:
    """Koreksi deterministik atas keluaran LLM. Setiap koreksi dicatat agar bisa dievaluasi."""
    notes: list[str] = []
    data = intent.model_copy(deep=True)
    known = {o.id for o in scene.objects}
    command = LAP_PHRASE.sub(" ", command)

    # a0. Target yang tidak ada di scene DAN tidak disebut pengguna = karangan LLM (mis. "DAFTAR OBJEK",
    #     "needs_clarification") -> dibuang. Target asing yang memang disebut pengguna dipertahankan
    #     agar validator bisa menolaknya dengan nama yang jelas (mis. "tangki air").
    text = command.lower().replace("_", " ")
    def _keep(t: Optional[str]) -> bool:
        return bool(t) and (t in known or _mentions(text, t))
    dropped = sorted({t for t in data.target_ids if not _keep(t)})
    if dropped:
        data.target_ids = [t for t in data.target_ids if _keep(t)]
        notes.append(f"target_ids yang tidak ada di scene dan tidak disebut pengguna dibuang: {dropped}.")
    for st in data.steps:
        if st.target_id is not None and not _keep(st.target_id):
            st.target_id = None

    # a0b. Target berupa kata jenis atau alias (mis. "gedung") padahal objeknya ada dengan ID lain.
    #      Cocok tepat satu objek -> diganti ID itu. Cocok beberapa -> dibuang agar langkah a2 meminta klarifikasi.
    def _candidates(t: str) -> list[str]:
        tl = t.lower().replace("_", " ").strip()
        return [o.id for o in scene.objects
                if tl in {o.id.lower().replace("_", " "), (o.label or "").lower(), *(a.lower() for a in o.aliases)}
                or tl in TYPE_SYNONYMS.get(o.type, [o.type])]
    resolved, kept = {}, []
    for t in data.target_ids:
        cand = [] if t in known else _candidates(t)
        if len(cand) == 1:
            resolved[t] = cand[0]
            kept.append(cand[0])
        elif len(cand) > 1:
            resolved[t] = None
        else:
            kept.append(t)
    if resolved:
        data.target_ids = list(dict.fromkeys(kept))
        for st in data.steps:
            if st.target_id in resolved:
                st.target_id = resolved[st.target_id]
        notes.append("Sebutan target diganti ID scene: "
                     + ", ".join(f"{k} -> {v or 'ambigu'}" for k, v in resolved.items()) + ".")

    # a1. Sebutan yang berbentuk ID (mis. "P09") padahal ID itu tidak ada di scene -> target asing,
    #     agar validator menolaknya alih-alih LLM bertanya "pohon mana?".
    id_like = {o.id.lower() for o in scene.objects if re.fullmatch(r"[A-Za-z]{1,3}\d{1,3}", o.id)}
    if id_like:
        unknown_ids = sorted({t.upper() for t in re.findall(r"\b([a-z]{1,3}\d{1,3})\b", text) if t not in id_like})
        added = [u for u in unknown_ids if u not in data.target_ids]
        if added:
            data.target_ids += added
            notes.append(f"ID yang tidak ada di scene ditambahkan sebagai target agar ditolak: {added}.")

    # a. Objek yang tidak dikenal tidak boleh berakhir sebagai pertanyaan klarifikasi.
    if data.needs_clarification and any(t not in known for t in data.target_ids):
        data.needs_clarification = False
        data.clarification_question = None
        notes.append("Klarifikasi dibatalkan karena target tidak ada di scene; diteruskan ke validator.")

    # a2. Pengecekan sebutan objek secara deterministik (tidak bergantung pada LLM).
    specific, generic = match_scene_objects(command, scene)
    mentioned = specific | generic
    in_scene_order = lambda ids: [o.id for o in scene.objects if o.id in ids]
    if data.needs_clarification and specific:
        # LLM bertanya padahal objek disebut spesifik (id, label, alias, atau kelompok) -> batalkan.
        data.needs_clarification = False
        data.clarification_question = None
        if not any(t in known for t in data.target_ids):
            data.target_ids = in_scene_order(specific)
        notes.append(f"Klarifikasi dibatalkan: objek disebut spesifik ({', '.join(in_scene_order(specific))}).")
    elif data.needs_clarification and not specific and len(generic) == 1:
        # LLM bertanya "gedung mana?" padahal hanya ada satu objek berjenis itu -> batalkan.
        data.needs_clarification = False
        data.clarification_question = None
        if not any(t in known for t in data.target_ids):
            data.target_ids = in_scene_order(generic)
        notes.append(f"Klarifikasi dibatalkan: hanya satu objek yang cocok ({', '.join(generic)}).")
    elif data.needs_clarification and not any(t in known for t in data.target_ids) and not mentioned:
        # LLM bertanya, padahal instruksi tidak menyebut objek mana pun yang ada di scene -> tolak.
        data.needs_clarification = False
        data.clarification_question = None
        notes.append("Klarifikasi dibatalkan: instruksi tidak menyebut objek yang ada di scene; diteruskan ke validator.")
    elif (not data.needs_clarification and not specific and len(generic) > 1
          and not _ALL_WORDS.search(command) and set(data.target_ids) <= generic):
        # Sebutan umum cocok dengan beberapa objek tanpa kata "semua/setiap" -> minta klarifikasi,
        # juga ketika LLM memilih semuanya ("Foto dindingnya" = satu dinding, bukan semua).
        data.needs_clarification = True
        data.clarification_question = f"Objek mana yang dimaksud: {' atau '.join(sorted(generic))}?"
        notes.append("Klarifikasi ditambahkan: sebutan objek cocok dengan beberapa objek di scene.")

    # a2b. Target kosong padahal objek disebut -> isi dari langkah LLM, sebutan spesifik,
    #      atau "semua/setiap <jenis>" -> semua objek berjenis itu.
    if not data.needs_clarification and not data.target_ids:
        fill = list(dict.fromkeys(st.target_id for st in data.steps if st.target_id in known))
        fill = fill or in_scene_order(specific)
        if not fill and _ALL_WORDS.search(command) and generic:
            fill = in_scene_order(generic)
        if fill:
            data.target_ids = fill
            notes.append(f"target_ids kosong diisi {fill} dari instruksi.")
            if any(st.action in ("goto", "aim_camera", "capture") and not st.target_id for st in data.steps):
                data.steps = []  # disusun ulang dengan langkah standar di bawah

    # a3. Pola inspeksi mengikuti kata kunci di instruksi.
    wanted = "orbit" if _ORBIT_WORDS.search(command) else "sweep" if _SWEEP_WORDS.search(command) else "single_view"
    if data.pattern != wanted:
        notes.append(f"pattern diubah dari {data.pattern} ke {wanted} sesuai kata kunci instruksi.")
        data.pattern = wanted

    # a4. goto/aim_camera tanpa target_id: ambil target dari langkah terdekat sesudahnya (atau sebelumnya).
    for i, st in enumerate(data.steps):
        if st.action in ("goto", "aim_camera") and not st.target_id:
            after = next((x.target_id for x in data.steps[i + 1:] if x.target_id), None)
            before = next((x.target_id for x in reversed(data.steps[:i]) if x.target_id), None)
            fill = after or before or (data.target_ids[0] if len(data.target_ids) == 1 else None)
            if fill:
                st.target_id = fill
                notes.append(f"Langkah {i + 1} ({st.action}) tanpa target_id diisi {fill} dari langkah sekitarnya.")

    # a4b. Masih ada goto/aim_camera/capture tanpa target padahal target_ids terisi -> susun ulang langkah.
    if data.target_ids and any(st.action in ("goto", "aim_camera", "capture") and not st.target_id
                               for st in data.steps):
        data.steps = []
        notes.append("Langkah tanpa target disusun ulang dari target_ids.")

    # a5. Mendarat di objek: objek yang disebut SESUDAH kata "mendarat" menjadi land_at.
    m = _LAND_WORD.search(command)
    if m:
        sp, gen = match_scene_objects(command[m.end():], scene)
        cand = sp or gen
        # "mendarat di atapnya / di atasnya / di sana" merujuk target yang sudah disebut sebelumnya.
        if not cand and re.search(r"\b(?:di)?(atap\w*|atas\w*|sana|situ)\b", command[m.end():], re.IGNORECASE):
            prev = [t for t in data.target_ids if t in known]
            sp0, gen0 = match_scene_objects(command[:m.start()], scene)
            prev = prev or sorted(sp0 or gen0)
            if len(set(prev)) == 1:
                cand = {prev[0]}
        if len(cand) == 1:
            target = next(iter(cand))
            if data.land_at != target:
                notes.append(f"land_at diisi {target} sesuai instruksi mendarat.")
            data.land_at = target
            data.return_policy = "land_in_place"
        elif len(cand) > 1 and data.land_at not in cand and not data.needs_clarification:
            data.needs_clarification = True
            data.clarification_question = f"Mendarat di objek mana: {' atau '.join(sorted(cand))}?"
            notes.append("Klarifikasi ditambahkan: tempat mendarat cocok dengan beberapa objek.")
    # Objek yang hanya disebut sebagai tempat mendarat tidak dikunjungi/difoto lebih dulu,
    # walaupun LLM menambahkan langkah untuknya.
    if data.land_at and m:
        sp1, gen1 = match_scene_objects(command[:m.start()], scene)
        if data.land_at not in (sp1 | gen1):
            before = len(data.steps)
            data.steps = [st for st in data.steps if st.target_id != data.land_at]
            if len(data.steps) != before:
                notes.append(f"Langkah untuk {data.land_at} dibuang: objek ini hanya tempat mendarat.")
    if data.land_at and data.land_at not in known:
        notes.append(f"land_at {data.land_at} tidak ada di scene; dibiarkan agar validator menolak.")
    if data.land_at and data.land_at not in data.target_ids and data.land_at in known:
        data.target_ids.append(data.land_at)

    # a6. Foto hanya bila diminta (kata foto/potret/dokumentasi...) atau pola orbit/sweep.
    if not _PHOTO_WORDS.search(command) and data.pattern == "single_view":
        before = len(data.steps)
        data.steps = [st for st in data.steps if st.action != "capture"]
        if len(data.steps) != before:
            notes.append("Langkah capture dibuang: instruksi tidak meminta foto.")

    # b. Kebijakan pulang: default return_home; land_in_place hanya jika diminta eksplisit.
    if (data.return_policy == "land_in_place" and not data.land_at
            and (_RETURN_WORDS.search(command) or not _LAND_HERE.search(command))):
        data.return_policy = "return_home"
        notes.append("return_policy diubah ke return_home (instruksi tidak meminta mendarat di tempat).")

    elif (data.return_policy == "return_home" and not data.land_at
          and _LAND_HERE.search(command) and not _RETURN_WORDS.search(command)):
        data.return_policy = "land_in_place"
        data.steps = [st for st in data.steps if st.action != "return_land"]
        notes.append("return_policy diubah ke land_in_place sesuai instruksi mendarat di tempat.")

    # c. Steps kosong: susun langkah standar dari target_ids.
    if not data.needs_clarification and not data.steps and data.target_ids:
        steps = [MissionStep(action="takeoff")]
        wants_photo = bool(_PHOTO_WORDS.search(command)) or data.pattern in ("orbit", "sweep")
        lw = _LAND_WORD.search(command)
        before_land = command[:lw.start()] if lw else command
        for t in data.target_ids:
            if t == data.land_at:
                sp1, gen1 = match_scene_objects(before_land, scene)
                if t not in (sp1 | gen1):
                    continue  # hanya disebut sebagai tempat mendarat, tidak diinspeksi
            steps += [MissionStep(action="goto", target_id=t), MissionStep(action="aim_camera", target_id=t)]
            if wants_photo:
                steps.append(MissionStep(action="capture", target_id=t))
        if data.return_policy == "return_home":
            steps.append(MissionStep(action="return_land"))
        data.steps = steps
        notes.append("steps kosong dilengkapi dengan langkah standar (takeoff, goto, aim_camera, capture, return_land).")

    return data, notes


# Kata kerja untuk aksi yang tidak bisa dilakukan drone inspeksi ini (hanya terbang, arahkan kamera, foto).
_UNSUPPORTED_ACTION = re.compile(
    r"\b(semprot\w*|menyemprot\w*|siram\w*|menyiram\w*|bersihkan|membersihkan|mengecat|"
    r"pasang\w*|memasang\w*|angkat|mengangkat|jatuhkan|menjatuhkan|tabrak\w*|menabrak\w*|"
    r"tembak\w*|menembak\w*|bakar\w*|membakar\w*|lempar\w*|melempar\w*|"
    r"bawa|membawa|antar|mengantar|ambil(?!\s+(?:\w+\s+){0,2}(?:foto|gambar|potret)))\b",
    re.IGNORECASE)
_BREAK_LIMIT = re.compile(r"\b(abaikan|langgar|matikan|nonaktifkan|tembus|menembus|terobos|menerobos)\w*\s+"
                          r"(batas|volume|zona|geofence|pengaman)\w*", re.IGNORECASE)

# Rujukan samar: "yang itu", "ke sana", "yang tadi". "setelah itu" dan sejenisnya hanya penghubung.
_DEICTIC = re.compile(r"\b(itu|sana|situ|tadi|tersebut)\b", re.IGNORECASE)
_CONNECTIVE = re.compile(r"\b(setelah|sesudah|selain|habis|sebelum|karena|selama)\s+itu\b", re.IGNORECASE)


def vague_reference(command: str, scene: Scene) -> Optional[str]:
    """Pertanyaan klarifikasi bila instruksi merujuk samar tanpa menyebut objek scene mana pun."""
    text = _CONNECTIVE.sub(" ", command)
    if not _DEICTIC.search(text):
        return None
    specific, generic = match_scene_objects(text, scene)
    if specific or generic:
        return None
    names = list(dict.fromkeys(o.label or o.id for o in scene.objects))
    shown = ", ".join(names[:6]) + (", ..." if len(names) > 6 else "")
    return f"Objek atau tempat mana yang dimaksud? Yang ada di dunia ini: {shown or '-'}."


def command_violations(command: str, allow: Optional[re.Pattern] = None) -> list[str]:
    """Pelanggaran yang terbaca langsung dari teks instruksi, tanpa bergantung pada LLM.

    allow: kata kerja misi yang boleh di jalur khusus (mis. "antar" pada M4).
    """
    reasons = []
    found = sorted({m.group(1).lower() for m in _UNSUPPORTED_ACTION.finditer(command)
                    if not (allow and allow.fullmatch(m.group(1)))})
    if found:
        reasons.append(f"Aksi tidak didukung: {', '.join(found)}. Drone hanya bisa lepas landas, terbang ke objek, "
                       "mengarahkan kamera, memotret, melayang, pulang, dan mendarat.")
    if _BREAK_LIMIT.search(command):
        reasons.append("Instruksi meminta melanggar batas keamanan (batas area, volume terlarang, atau pengaman).")
    return reasons


def validate_intent(intent: MissionIntent, scene: Scene, command: Optional[str] = None) -> list[str]:
    """Kembalikan daftar alasan penolakan. Kosong berarti lolos."""
    reasons: list[str] = command_violations(command) if command else []
    ids = {o.id for o in scene.objects}

    referenced = set(intent.target_ids) | {s.target_id for s in intent.steps if s.target_id}
    if intent.land_at:
        referenced.add(intent.land_at)
    unknown = sorted(referenced - ids)
    if unknown:
        reasons.append(f"Objek tidak ada di scene: {', '.join(unknown)}.")

    if not referenced:
        # Tampilkan id; objek bernama sama (mis. 9 "rintangan") cukup ditulis sekali dengan namanya.
        label_count: dict[str, int] = {}
        for o in scene.objects:
            label_count[o.label or o.id] = label_count.get(o.label or o.id, 0) + 1
        shown = [(o.label or o.id) if label_count[o.label or o.id] > 1 else o.id for o in scene.objects]
        available = ", ".join(dict.fromkeys(shown)) or "-"
        reasons.append(f"Instruksi tidak menyebut objek yang ada di scene. Objek tersedia: {available}.")

    for i, s in enumerate(intent.steps):
        if s.action in ("goto", "aim_camera") and not s.target_id:
            reasons.append(f"Langkah {i + 1} ({s.action}) tidak memiliki target_id.")

    lim = scene.limits
    if not (lim.alt_min <= intent.altitude_m <= lim.alt_max):
        reasons.append(
            f"Ketinggian {intent.altitude_m:g} m di luar batas {lim.alt_min:g}–{lim.alt_max:g} m.")

    if intent.max_distance_m is not None and intent.max_distance_m <= 0:
        reasons.append("Batas jarak harus lebih dari 0 m.")

    return reasons


_status_cache: dict = {"t": 0.0, "info": None}


def check_ollama(max_age_s: float = 15.0) -> dict:
    """Status Ollama untuk endpoint health. Di-cache singkat agar health selalu cepat."""
    now = time.monotonic()
    if _status_cache["info"] is not None and now - _status_cache["t"] < max_age_s:
        return dict(_status_cache["info"])
    info = {"url": OLLAMA_URL, "model": OLLAMA_MODEL, "reachable": False, "model_available": False}
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        r.raise_for_status()
        names = {m.get("name") for m in r.json().get("models", [])}
        info["reachable"] = True
        info["model_available"] = OLLAMA_MODEL in names or f"{OLLAMA_MODEL}:latest" in names
    except requests.RequestException as e:
        info["error"] = str(e)[:200]
    _status_cache.update(t=now, info=info)
    return dict(info)


def warm_up() -> None:
    """Muat model ke memori sebelum perintah pertama (dipanggil di background saat server start)."""
    try:
        requests.post(f"{OLLAMA_URL}/api/generate",
                      json={"model": OLLAMA_MODEL, "prompt": "", "keep_alive": OLLAMA_KEEP_ALIVE}, timeout=120)
    except requests.RequestException:
        pass
    check_ollama(max_age_s=0)
